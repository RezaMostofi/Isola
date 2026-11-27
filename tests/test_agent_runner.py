import os
import time

import pytest

from agent_loader import AgentLoadError, AgentSpec
from agent_runner import (
    KIND_ABORTED,
    KIND_CRASHED,
    KIND_DECISION,
    KIND_ERROR,
    KIND_TIMEOUT,
    AgentRunner,
)
from state import GameState

FIXTURE = "tests/fixtures/agents.py"


@pytest.fixture
def make_runner():
    runners = []

    def make(class_name, player=1, path=None):
        runner = AgentRunner(AgentSpec.parse(f"{path or FIXTURE}:{class_name}"), player=player)
        runners.append(runner)
        return runner

    yield make
    for runner in runners:
        runner.close()


def state(turn=1, player=1):
    return GameState.initial(7, 7).with_turn(turn).snapshot_for(player, turn_count=turn)


def last_action(game, player):
    import coords

    actions = game.with_turn(player).snapshot_for(player, 1).legal_actions()
    return {"move_to": actions[-1][0], "remove": actions[-1][1]}


# ------------------------------------------------------------------ loading
def test_worker_starts_and_can_be_closed(make_runner):
    runner = make_runner("FirstActionAgent")
    runner.start()
    assert runner.is_alive()
    runner.close()
    assert not runner.is_alive()


@pytest.mark.parametrize(
    "path, pattern",
    [
        ("tests/fixtures/no_such_file.py", "not found"),
        ("tests/fixtures/broken_import_agent.py", "ZeroDivisionError"),
        ("tests/fixtures/exiting_agent.py", "sys.exit"),
        ("tests/fixtures/hard_exit_import_agent.py", "stopped while loading"),
    ],
)
def test_agent_that_cannot_be_loaded_is_reported_at_startup(make_runner, path, pattern):
    runner = make_runner("MyAgent", path=path)
    with pytest.raises(AgentLoadError, match=pattern):
        runner.start()
    assert not runner.is_alive()


def test_loading_error_is_reported_as_a_crashed_outcome(make_runner):
    runner = make_runner("MyAgent", path="tests/fixtures/broken_import_agent.py")
    outcome = runner.decide(state(), 2.0)
    assert outcome.kind == KIND_CRASHED
    assert outcome.error_type == "AgentLoadError"
    assert "ZeroDivisionError" in outcome.message


# ---------------------------------------------------------------- decisions
def test_decision_registered_with_action(make_runner):
    outcome = make_runner("FirstActionAgent").decide(state(), 5.0)
    assert outcome.kind == KIND_DECISION
    assert set(outcome.decision) == {"move_to", "remove"}
    assert outcome.decision_time < 5
    assert not outcome.late


def test_decision_returned_by_the_function(make_runner):
    outcome = make_runner("ReturnAgent").decide(state(), 5.0)
    assert outcome.kind == KIND_DECISION
    move_to, remove = outcome.decision
    assert outcome.decision == (move_to, remove)


def test_no_decision_at_all_is_passed_through_for_validation(make_runner):
    outcome = make_runner("NothingAgent").decide(state(), 5.0)
    assert (outcome.kind, outcome.decision) == (KIND_DECISION, None)


def test_last_registered_decision_is_used(make_runner):
    outcome = make_runner("ChangingAgent").decide(state(), 5.0)
    game = GameState.initial(7, 7)
    assert outcome.kind == KIND_DECISION
    assert outcome.decision == last_action(game, 1)


def test_state_reaches_the_agent_in_its_own_frame(make_runner):
    view = GameState.initial(7, 7).with_turn(2).snapshot_for(2, turn_count=9)
    outcome = make_runner("EchoAgent", player=2).decide(view, 5.0)
    echo = outcome.decision["echo"]
    assert outcome.decision["player"] == 2
    assert echo["turn_count"] == 9
    assert echo["my_pos"] == (6, 3)


# --------------------------------------------------------- time and errors
def test_infinite_loop_is_stopped_and_reported_as_timeout(make_runner):
    runner = make_runner("LoopAgent")
    started = time.monotonic()
    outcome = runner.decide(state(), 0.6)
    elapsed = time.monotonic() - started
    assert outcome.kind == KIND_TIMEOUT
    assert 0.6 <= elapsed < 4
    assert not runner.is_alive()
    assert runner.restarts == 0


def test_sleeping_agent_times_out(make_runner):
    outcome = make_runner("SleepAgent").decide(state(), 0.3)
    assert outcome.kind == KIND_TIMEOUT


def test_decision_registered_before_an_endless_loop_is_used(make_runner):
    outcome = make_runner("DecidingLoopAgent").decide(state(), 0.6)
    assert outcome.kind == KIND_DECISION
    assert outcome.decision == last_action(GameState.initial(7, 7), 1)
    assert outcome.late is False or outcome.decision_time < 0.6 + 5


def test_worker_is_really_killed_and_started_again_after_a_timeout(make_runner):
    runner = make_runner("LoopOnceAgent")
    first = runner.decide(state(turn=1), 0.4)
    assert first.kind == KIND_TIMEOUT
    assert not runner.is_alive()
    second = runner.decide(state(turn=2), 5.0)
    assert second.kind == KIND_DECISION
    assert runner.restarts == 1
    assert runner.is_alive()


def test_slow_but_legal_agent_is_not_timed_out(make_runner):
    outcome = make_runner("SlowThenDecideAgent").decide(state(), 5.0)
    assert outcome.kind == KIND_DECISION
    assert 0.3 < outcome.decision_time < 3


def test_exception_inside_the_agent_is_reported_as_an_error(make_runner):
    runner = make_runner("ErrorAgent")
    outcome = runner.decide(state(), 5.0)
    assert outcome.kind == KIND_ERROR
    assert outcome.error_type == "ValueError"
    assert "boom" in outcome.message
    assert runner.is_alive()


def test_agent_that_raises_once_can_play_the_next_turn(make_runner):
    runner = make_runner("ErrorThenDecideAgent")
    assert runner.decide(state(turn=1), 5.0).kind == KIND_ERROR
    assert runner.decide(state(turn=2), 5.0).kind == KIND_DECISION


def test_hard_crash_of_the_agent_process(make_runner):
    runner = make_runner("CrashAgent")
    outcome = runner.decide(state(), 5.0)
    assert outcome.kind == KIND_CRASHED
    assert outcome.error_type == "worker_exited"
    assert not runner.is_alive()
    # The next turn starts a fresh worker instead of crashing the program.
    assert runner.decide(state(turn=2), 5.0).kind == KIND_CRASHED
    assert runner.restarts == 1


def test_sys_exit_inside_make_decision_is_an_error(make_runner):
    outcome = make_runner("ExitAgent").decide(state(), 5.0)
    assert outcome.kind == KIND_ERROR
    assert outcome.error_type == "SystemExit"


def test_unsendable_decision_is_an_error_not_a_crash(make_runner):
    outcome = make_runner("UnpicklableAgent").decide(state(), 5.0)
    assert outcome.kind == KIND_ERROR
    assert outcome.error_type == "invalid_decision"


def test_printing_agent_works(make_runner, capsys):
    outcome = make_runner("PrintingAgent").decide(state(), 5.0)
    assert outcome.kind == KIND_DECISION


def test_abort_from_the_callback_stops_the_wait(make_runner):
    runner = make_runner("LoopAgent")
    ticks = []

    def on_tick(remaining):
        ticks.append(remaining)
        return len(ticks) >= 3

    started = time.monotonic()
    outcome = runner.decide(state(), 30.0, on_tick=on_tick)
    assert outcome.kind == KIND_ABORTED
    assert time.monotonic() - started < 5
    assert not runner.is_alive()
    assert ticks == sorted(ticks, reverse=True)


def test_callback_is_called_while_waiting(make_runner):
    ticks = []
    outcome = make_runner("SlowThenDecideAgent").decide(state(), 5.0, on_tick=lambda remaining: ticks.append(remaining))
    assert outcome.kind == KIND_DECISION
    assert len(ticks) >= 3
    assert all(0 <= remaining <= 5 for remaining in ticks)


def test_closing_kills_a_looping_agent(make_runner):
    runner = make_runner("LoopAgent")
    runner.start()
    proc = runner._proc
    runner.close()
    assert not proc.is_alive()
