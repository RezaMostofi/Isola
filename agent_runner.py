"""Running each agent in its own process with a real time limit.

A thread cannot be interrupted, so an agent that loops forever would keep
running after its time is over.  Every agent therefore lives in a separate
worker process: when the time limit is over the process is really killed.

Protocol between the environment (parent) and the worker (child):

* child -> parent ``("ready", pid)`` once the agent file is loaded
* parent -> child ``("state", agent_state)`` to ask for a decision
* child -> parent ``("decision", seq, move_to, remove)`` on every complete
  registration, ``("error", type, traceback)`` when the agent raised,
  ``("done", return_value)`` when ``make_decision`` returned normally
* parent -> child ``("close",)`` to let the worker exit

The environment applies the LAST decision that reached it, so an agent may
replace its decision until its time is over.
"""

from __future__ import annotations

import multiprocessing
import os
import sys
import threading
import time
import traceback
from dataclasses import dataclass
from typing import Any, Callable, Optional

from agent_api import Action
from agent_loader import PROJECT_ROOT, AgentLoadError, AgentSpec, load_agent

# Outcome kinds of one decision request.
KIND_DECISION = "decision"
KIND_TIMEOUT = "timeout"
KIND_ERROR = "error"
KIND_CRASHED = "crashed"
KIND_ABORTED = "aborted"

STARTUP_TIMEOUT = 30.0
POLL_INTERVAL = 0.05
KILL_JOIN_TIMEOUT = 5.0


@dataclass
class DecisionOutcome:
    """What came back from an agent for one turn."""

    kind: str
    decision: Any = None  # raw decision when kind is KIND_DECISION
    error_type: Optional[str] = None
    message: Optional[str] = None
    decision_time: float = 0.0  # seconds between the request and the last decision
    late: bool = False  # the decision arrived after the time limit


# ------------------------------------------------------------------ worker
def _worker_main(conn, spec: AgentSpec, project_root: str) -> None:
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w")
    if project_root not in sys.path:
        sys.path.insert(0, project_root)
    try:
        agent = load_agent(spec)
    except BaseException as exc:  # the agent file may do anything while loading
        if isinstance(exc, AgentLoadError):
            message = str(exc)
        else:
            message = f"Agent worker failed while loading:\n{traceback.format_exc()}"
        try:
            conn.send(("load_error", message))
        except Exception:
            pass
        return
    conn.send(("ready", os.getpid()))
    while True:
        try:
            message = conn.recv()
        except (EOFError, OSError):
            break
        if message[0] == "close":
            break
        if message[0] == "state":
            _run_turn(conn, agent, message[1])
    conn.close()


def _run_turn(conn, agent, state) -> None:
    send_lock = threading.Lock()

    def send(message) -> bool:
        try:
            with send_lock:
                conn.send(message)
            return True
        except Exception as exc:
            try:
                with send_lock:
                    conn.send(("error", "invalid_decision", f"The decision could not be sent to the environment: {exc!r}"))
            except Exception:
                pass
            return False

    def on_submit(seq, move_to, remove):
        send(("decision", seq, move_to, remove))

    action = Action(on_submit=on_submit)
    try:
        result = agent.make_decision(state, action)
    except BaseException as exc:
        action.deactivate()
        send(("error", type(exc).__name__, traceback.format_exc()))
        return
    action.deactivate()
    if not send(("done", result)):
        send(("done", f"<return value of type {type(result).__name__} that could not be sent>"))


# ----------------------------------------------------------------- runner
class AgentRunner:
    """One agent of one player, running in a separate process."""

    def __init__(self, spec: AgentSpec, player: int):
        self.spec = spec
        self.player = player
        self.name = spec.class_name
        self._ctx = multiprocessing.get_context("spawn")
        self._proc = None
        self._conn = None
        self._started = False
        self.restarts = 0  # how often a killed or crashed worker was started again

    # --- lifecycle -------------------------------------------------------
    def start(self) -> None:
        """Start the worker process and wait until the agent is loaded."""
        try:
            self._stop_worker()
        finally:
            self._drop()
        try:
            self._proc, self._conn = self._launch_worker()
            self._wait_until_ready()
        except BaseException:
            try:
                self._stop_worker()
            finally:
                self._drop()
            raise

    def _launch_worker(self):
        parent_conn, child_conn = self._ctx.Pipe(duplex=True)
        proc = self._ctx.Process(
            target=_worker_main,
            args=(child_conn, self.spec, str(PROJECT_ROOT)),
            daemon=True,
            name=f"isola-agent-p{self.player}-{self.name}",
        )
        try:
            proc.start()
        except BaseException:
            parent_conn.close()
            raise
        finally:
            child_conn.close()
        return proc, parent_conn

    def close(self) -> None:
        """Stop the worker process."""
        if self._proc is not None:
            try:
                if self._proc.is_alive():
                    self._conn.send(("close",))
                    self._proc.join(0.5)
            except Exception:
                pass
        try:
            self._stop_worker()
        finally:
            self._drop()

    def is_alive(self) -> bool:
        return self._proc is not None and self._proc.is_alive()

    # --- decisions -------------------------------------------------------
    def decide(self, agent_state, time_limit: float, on_tick: Optional[Callable[[float], bool]] = None) -> DecisionOutcome:
        """Ask the agent for one decision and wait at most ``time_limit`` seconds.

        ``on_tick(remaining_seconds)`` is called about every 50 ms while
        waiting; when it returns True the wait is abandoned (the outcome is
        ``aborted``) so a GUI can be closed at any time.
        """
        started = time.monotonic()
        try:
            self._ensure_worker()
        except AgentLoadError as exc:
            return DecisionOutcome(KIND_CRASHED, error_type="AgentLoadError", message=str(exc))
        started = time.monotonic()
        try:
            self._conn.send(("state", agent_state))
        except (OSError, EOFError) as exc:
            self._stop_worker()
            self._drop()
            return DecisionOutcome(
                KIND_CRASHED, error_type="worker_exited",
                message=f"The agent worker did not accept the game state ({exc!r}).",
                decision_time=time.monotonic() - started,
            )

        deadline = started + time_limit
        latest, latest_time, error = None, 0.0, None
        timed_out = aborted = lost = False
        while True:
            if on_tick is not None and on_tick(max(0.0, deadline - time.monotonic())):
                aborted = True
                break
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                timed_out = True
                break
            if self._poll(min(remaining, POLL_INTERVAL)):
                message = self._recv()
                kind = message[0]
                if kind == "decision":
                    latest = {"move_to": message[2], "remove": message[3]}
                    latest_time = time.monotonic() - started
                    continue
                if kind == "error":
                    # make_decision ended with an exception: the turn is over.
                    error = (message[1], message[2])
                    break
                if kind == "done":
                    # A returned value is only used when nothing was registered.
                    if latest is None and message[1] is not None:
                        latest, latest_time = message[1], time.monotonic() - started
                elif kind == "eof":
                    # The pipe closed under our hands: the worker is dying.
                    lost = True
                break
            elif not self._proc.is_alive():
                lost = True
                break

        if aborted:
            self._stop_worker()
            self._drop()
            return DecisionOutcome(KIND_ABORTED, decision_time=time.monotonic() - started)
        worker_gone = timed_out or lost or not self._proc.is_alive()
        exitcode = None
        if worker_gone:
            # On a timeout the process is killed first; what it sent before
            # dying is still in the pipe and counts as its final decision.
            if lost and not timed_out:
                self._proc.join(0.5)  # let a dying worker report its exit code
            exitcode = self._stop_worker()
            latest, latest_time, error = self._drain(latest, latest_time, error, started)
            self._drop()
        return self._finish(started, time_limit, latest, error, exitcode, timed_out, latest_time)

    # --- internals -------------------------------------------------------
    def _finish(self, started, time_limit, latest, error, exitcode, timed_out, latest_time):
        now = time.monotonic() - started
        if latest is not None:
            return DecisionOutcome(KIND_DECISION, decision=latest, decision_time=latest_time, late=latest_time > time_limit)
        if error is not None:
            return DecisionOutcome(KIND_ERROR, error_type=error[0], message=error[1], decision_time=now)
        if timed_out:
            return DecisionOutcome(KIND_TIMEOUT, decision_time=now)
        if exitcode is not None:
            return DecisionOutcome(
                KIND_CRASHED, error_type="worker_exited",
                message=f"Agent worker exited during make_decision (exit code {exitcode}).",
                decision_time=now,
            )
        return DecisionOutcome(KIND_DECISION, decision=None, decision_time=now)

    def _drain(self, latest, latest_time, error, started):
        """Read whatever the worker managed to send before it stopped."""
        while self._conn is not None and self._poll(0.05):
            message = self._recv()
            if message[0] == "decision":
                latest = {"move_to": message[2], "remove": message[3]}
                latest_time = time.monotonic() - started
            elif message[0] == "error":
                error = (message[1], message[2])
        return latest, latest_time, error

    def _poll(self, timeout: float) -> bool:
        """Like Connection.poll, but a closed pipe counts as "nothing to read"."""
        try:
            return self._conn.poll(timeout)
        except OSError:
            return False

    def _recv(self):
        try:
            return self._conn.recv()
        except (EOFError, OSError):
            return ("eof",)

    def _ensure_worker(self):
        if self._proc is not None and self._proc.is_alive():
            return
        if self._started:
            self.restarts += 1
        self._started = True
        self.start()

    def _wait_until_ready(self):
        deadline = time.monotonic() + STARTUP_TIMEOUT
        while True:
            if self._poll(POLL_INTERVAL):
                message = self._recv()
                if message[0] == "ready":
                    return
                if message[0] == "load_error":
                    raise AgentLoadError(message[1])
                if message[0] == "eof":
                    raise AgentLoadError(self._startup_failure("without a message"))
                raise AgentLoadError(f"Unexpected message from the agent worker: {message!r}")
            if not self._proc.is_alive():
                raise AgentLoadError(self._startup_failure(f"with exit code {self._proc.exitcode}"))
            if time.monotonic() > deadline:
                raise AgentLoadError(f"Agent '{self.spec.label}' did not finish loading within {STARTUP_TIMEOUT:.0f} seconds.")

    def _startup_failure(self, detail: str) -> str:
        return f"Agent worker for '{self.spec.label}' stopped while loading ({detail})."

    def _stop_worker(self):
        """Kill the worker process and return its exit code (the pipe stays open)."""
        proc, exitcode = self._proc, None
        if proc is not None:
            try:
                if proc.is_alive():
                    proc.kill()
                proc.join(KILL_JOIN_TIMEOUT)
                exitcode = proc.exitcode if not proc.is_alive() else None
            except Exception:
                exitcode = None
        self._proc = None
        return exitcode

    def _drop(self):
        conn, self._conn = self._conn, None
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass
