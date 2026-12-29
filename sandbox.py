"""Run untrusted tournament agents in separate, restricted Docker containers."""

from __future__ import annotations

import csv
import io
import json
import os
import queue
import shutil
import stat
import subprocess
import threading
from contextlib import contextmanager
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from agent_loader import PROJECT_ROOT, AgentLoadError, AgentSpec
from agent_runner import AgentRunner, KILL_JOIN_TIMEOUT
from rules import parse_decision
from sandbox_worker import MAX_REPLY

IMAGE = "python:3.12-slim"
ENGINE_FILES = ("sandbox_worker.py", "agent_runner.py", "agent_loader.py", "agent_api.py", "state.py", "coords.py", "rules.py")
PROXY_NAMES = ("HTTP_PROXY", "HTTPS_PROXY", "FTP_PROXY", "ALL_PROXY", "NO_PROXY")


def _docker(executable, *args):
    try:
        return subprocess.run([executable, *args], capture_output=True, timeout=15, check=True).stdout
    except subprocess.CalledProcessError as exc:
        reason = exc.stderr.decode("utf-8", errors="replace").strip()
        raise AgentLoadError(f"Docker {args[0]} failed: {reason}") from exc
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise AgentLoadError(f"Docker {args[0]} failed: {exc}") from exc


def _mount(source: Path, target: str) -> str:
    fields = ("type=bind", f"source={source}", f"target={target}", "readonly")
    output = io.StringIO()
    csv.writer(output).writerow(fields)
    return output.getvalue().removesuffix("\r\n")


def _stage_submission(source: Path, target: Path) -> None:
    if source.resolve(strict=True) != source:
        raise AgentLoadError(f"Agent path must not use a symbolic link: '{source}'.")
    expected = source.lstat()
    if not stat.S_ISREG(expected.st_mode) or expected.st_size > 1024 * 1024:
        raise AgentLoadError(f"Agent must be a regular Python file of at most 1 MiB: '{source}'.")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
    with os.fdopen(os.open(source, flags), "rb") as stream:
        if not os.path.samestat(expected, os.fstat(stream.fileno())) or source.resolve(strict=True) != source:
            raise AgentLoadError(f"Agent file changed while staging: '{source}'.")
        data = stream.read(1024 * 1024 + 1)
    if len(data) > 1024 * 1024:
        raise AgentLoadError(f"Agent file exceeds 1 MiB: '{source}'.")
    target.write_bytes(data)
    target.chmod(0o644)


@contextmanager
def tournament_sandbox(players: dict[str, AgentSpec]):
    executable = shutil.which("docker")
    if not executable:
        raise AgentLoadError("Docker is required to run tournament agents. Install Docker and start its Linux engine.")
    if _docker(executable, "info", "--format", "{{.OSType}}").strip() != b"linux":
        raise AgentLoadError("Tournament isolation requires Docker's Linux engine.")
    try:
        image_id = _docker(executable, "image", "inspect", "--format", "{{.Id}}", IMAGE).decode("ascii").strip()
    except AgentLoadError as exc:
        raise AgentLoadError(f"Prepare the sandbox image with 'docker pull {IMAGE}'. {exc}") from exc

    with TemporaryDirectory(prefix="isola-sandbox-") as directory:
        root = Path(directory)
        engine = root / "engine"
        engine.mkdir()
        engine.chmod(0o755)
        for filename in ENGINE_FILES:
            target = engine / filename
            shutil.copyfile(PROJECT_ROOT / filename, target)
            target.chmod(0o644)
        copies = {}
        for index, spec in enumerate(players.values()):
            if spec not in copies:
                # Stage only the registered source file. Do not mount the source
                # directory, which could contain other submissions or secrets.
                copy = root / f"submission-{index}.py"
                _stage_submission(Path(spec.path), copy)
                copies[spec] = copy

        def runner_factory(spec, player):
            return DockerAgentRunner(spec, player, executable, image_id, engine, copies[spec])

        yield runner_factory


def _text(value: str) -> str:
    return "".join(char for char in value[:2048] if char.isprintable() or char in "\n\t")


def _coordinate(value):
    if value is None:
        return None
    if isinstance(value, list) and len(value) == 2 and all(type(n) is int and abs(n) <= 2**31 for n in value):
        return value
    return "invalid coordinate"


def _decode_reply(line: bytes):
    """Convert untrusted bytes to bounded, plain values for the game engine."""
    if not line.endswith(b"\n") or len(line) > MAX_REPLY:
        raise ValueError("Invalid agent frame.")
    message = json.loads(line)
    match message:
        case ["ready", int()]:
            return ("ready",)
        case ["load_error", str() as error]:
            return ("load_error", _text(error))
        case ["error", str() as kind, str() as error]:
            return ("error", _text(kind), _text(error))
        case ["decision", int(), move, remove]:
            return ("decision", 0, _coordinate(move), _coordinate(remove))
        case ["done", None]:
            return ("done", None)
        case ["done", decision]:
            parts = parse_decision(decision)
            return ("done", [_coordinate(part) for part in parts] if parts is not None else "invalid decision")
        case _:
            raise ValueError("Unknown agent response.")


class _DockerConnection:
    """Keep attacker-controlled pipe traffic bounded and off the match thread."""

    def __init__(self, process):
        self.process = process
        self.incoming = queue.Queue(maxsize=32)
        self.outgoing = queue.Queue(maxsize=1)
        self.closed = threading.Event()
        self.next_message = None
        threading.Thread(target=self._read, daemon=True).start()
        threading.Thread(target=self._write, daemon=True).start()

    def _read(self):
        try:
            while not self.closed.is_set():
                line = self.process.stdout.readline(MAX_REPLY + 1)
                if not line:
                    break
                self._enqueue(_decode_reply(line))
        except (OSError, ValueError, RecursionError):
            pass
        self._enqueue(("eof",))

    def _enqueue(self, message):
        while not self.closed.is_set():
            try:
                self.incoming.put(message, timeout=0.1)
                return
            except queue.Full:
                continue

    def _write(self):
        while not self.closed.is_set():
            try:
                frame = self.outgoing.get(timeout=0.1)
            except queue.Empty:
                continue
            try:
                self.process.stdin.write(frame)
                self.process.stdin.flush()
            except OSError:
                return

    def send(self, message):
        if message[0] == "state":
            message = ("state", asdict(message[1]))
        frame = json.dumps(message, separators=(",", ":")).encode("ascii") + b"\n"
        try:
            self.outgoing.put_nowait(frame)
        except queue.Full as exc:
            raise OSError("Agent is not accepting requests.") from exc

    def poll(self, timeout):
        if self.next_message is None:
            try:
                self.next_message = self.incoming.get(timeout=timeout)
            except queue.Empty:
                return False
        return True

    def recv(self):
        message, self.next_message = self.next_message, None
        return message

    def close(self):
        self.closed.set()
        self.process.stdin.close()
        self.process.stdout.close()


class _AttachedProcess:
    def __init__(self, process):
        self.process = process

    def is_alive(self):
        return self.process.poll() is None

    def join(self, timeout):
        try:
            self.process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            pass

    @property
    def exitcode(self):
        return self.process.poll()


class DockerAgentRunner(AgentRunner):
    def __init__(self, spec, player, executable, image_id, engine, submission):
        super().__init__(spec, player)
        self.executable = executable
        self.image_id = image_id
        self.engine = engine
        self.submission = submission
        self.container = None

    def _launch_worker(self):
        name = f"isola-agent-{uuid4().hex}"
        # Docker can otherwise inject proxy credentials from the client config.
        empty_proxies = [
            value
            for name in PROXY_NAMES
            for value in ("--env", f"{name}=", "--env", f"{name.lower()}=")
        ]
        _docker(
            self.executable, "create", "--name", name, "--interactive", "--pull", "never",
            "--network", "none", "--read-only", "--cap-drop", "ALL",
            "--security-opt", "no-new-privileges", "--user", "65534:65534",
            "--memory", "256m", "--memory-swap", "256m", "--cpus", "1",
            "--pids-limit", "32", "--ipc", "none", "--log-driver", "none",
            "--ulimit", "core=0", "--tmpfs", "/tmp:rw,noexec,nosuid,nodev,size=16m",
            *empty_proxies,
            "--mount", _mount(self.engine, "/engine"),
            "--mount", _mount(self.submission, "/submission.py"),
            "--entrypoint", "python", self.image_id, "-I", "-B", "/engine/sandbox_worker.py",
            "/submission.py", self.spec.class_name,
        )
        self.container = name
        try:
            process = subprocess.Popen(
                [self.executable, "start", "-ai", name],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            )
        except OSError as exc:
            raise AgentLoadError(f"Could not attach to Docker container '{name}': {exc}") from exc
        return _AttachedProcess(process), _DockerConnection(process)

    def _stop_worker(self):
        proc, self._proc = self._proc, None
        try:
            if self.container is not None:
                _docker(self.executable, "rm", "-f", "-v", self.container)
                self.container = None
        finally:
            if proc is not None:
                proc.join(0.5)
                if proc.is_alive():
                    proc.process.kill()
                    proc.join(KILL_JOIN_TIMEOUT)
        return proc.exitcode if proc is not None else None
