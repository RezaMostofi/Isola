import subprocess
import sys
from pathlib import Path

import pytest

import isola
import sandbox
from agent_loader import AgentSpec
from sandbox_worker import MAX_REPLY
from state import GameState

ROOT = Path(__file__).resolve().parents[1]


def test_tournament_requires_sandbox_before_running_an_agent(tmp_path, monkeypatch, capsys):
    source = tmp_path / "agent.py"
    source.write_text("raise RuntimeError('agent must never be imported')\n", encoding="utf-8")
    args = ["tournament"]
    assert isola.main([*args, "create", str(tmp_path)]) == 0
    assert isola.main([*args, "add", str(tmp_path), "Other", "agent.py"]) == 0
    monkeypatch.setattr(sandbox.shutil, "which", lambda _: None)

    assert isola.main([*args, "run", str(tmp_path)]) == 1
    assert "Docker is required" in capsys.readouterr().err
    assert not (tmp_path / "tournament-runs").exists()


def test_container_command_and_worker_protocol(tmp_path, monkeypatch):
    source = tmp_path / "agent.py"
    source.write_text(
        "from agent_api import Agent\n"
        "print('output during import')\n"
        "class MyAgent(Agent):\n"
        "    def make_decision(self, state, action):\n"
        "        print('output during turn')\n"
        "        action.set(*state.legal_actions()[0])\n",
        encoding="utf-8",
    )
    commands = []

    def docker(executable, *args):
        commands.append(args)
        if args[0] == "info":
            return b"linux\n"
        return b"sha256:example\n"

    popen = subprocess.Popen

    def attach(command, **kwargs):
        assert command[1:3] == ["start", "-ai"]
        return popen(
            [sys.executable, "-I", "-B", str(ROOT / "sandbox_worker.py"), str(source), "MyAgent"],
            **kwargs,
        )

    monkeypatch.setattr(sandbox.shutil, "which", lambda _: "docker")
    monkeypatch.setattr(sandbox, "_docker", docker)
    monkeypatch.setattr(sandbox.subprocess, "Popen", attach)
    spec = AgentSpec(str(source), "MyAgent")
    with sandbox.tournament_sandbox({"student": spec}) as runner_factory:
        runner = runner_factory(spec, 1)
        try:
            runner.start()
            state = GameState.initial(4, 4).snapshot_for(1, 0)
            outcome = runner.decide(state, 2.0)
            assert outcome.kind == "decision"
            move, removal = state.legal_actions()[0]
            assert outcome.decision == {"move_to": list(move), "remove": list(removal)}
        finally:
            runner.close()

    create = next(command for command in commands if command[0] == "create")
    for option, value in {
        "--network": "none", "--cap-drop": "ALL", "--security-opt": "no-new-privileges",
        "--pids-limit": "32", "--user": "65534:65534", "--log-driver": "none", "--pull": "never",
    }.items():
        assert create[create.index(option) + 1] == value
    assert "--read-only" in create
    mounts = [create[index + 1] for index, value in enumerate(create) if value == "--mount"]
    assert len(mounts) == 2 and all(mount.endswith(",readonly") for mount in mounts)
    assert all(str(tmp_path) not in mount for mount in mounts)
    assert commands[-1][:3] == ("rm", "-f", "-v")


def test_untrusted_replies_are_bounded_and_sanitized():
    with pytest.raises(ValueError):
        sandbox._decode_reply(b" " * MAX_REPLY + b"\n")
    assert sandbox._decode_reply(b'["error","test","\\u001b[31mexample"]\n') == ("error", "test", "[31mexample")
    assert sandbox._decode_reply(b'["decision",1,[1,2],{"unexpected":[0]}]\n') == (
        "decision", 0, [1, 2], "invalid coordinate",
    )
