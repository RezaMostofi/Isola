"""Running one game or one replay in the chosen mode.

``run_game`` and ``run_replay`` never import pygame themselves; the window
mode is imported only when it is really needed (see ``gui.py``).
"""

from __future__ import annotations

import sys
from contextlib import ExitStack, contextmanager
from typing import Callable

from agent_loader import AgentLoadError
from agent_runner import AgentRunner
from config import RunConfig
from match import Match, MatchConfig, format_stat_table, initial_state_dict
from recorder import RecordWriter
from replay import RecordError, ReplayNavigator
from state import GameState

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_USAGE = 2


def run(config: RunConfig, out: Callable[[str], None] = None, error: Callable[[str], None] = None) -> int:
    """Start the game or the replay described by ``config``.  Returns the exit code."""
    out = out or _print
    error = error or _print_error
    if config.replay:
        return run_replay(config, out, error)
    return run_game(config, out, error)


# -------------------------------------------------------------------- game
def run_game(config: RunConfig, out=None, error=None) -> int:
    out = out or _print
    error = error or _print_error
    try:
        with started_agents(config.agents) as runners:
            return _play(config, runners, out, error)
    except AgentLoadError as exc:
        error(str(exc))
        return EXIT_ERROR


@contextmanager
def started_agents(agents, runner_factory=AgentRunner):
    """Start fresh workers and close them even when startup or gameplay fails."""
    runners = {}
    with ExitStack() as cleanup:
        for player, spec in enumerate(agents, start=1):
            runner = runner_factory(spec, player)
            cleanup.callback(runner.close)
            runners[player] = runner
            try:
                runner.start()
            except AgentLoadError as exc:
                raise AgentLoadError(f"Player {player}: {exc}") from exc
        yield runners


def create_match(config: RunConfig, runners: dict) -> Match:
    recorder = None
    if config.record:
        initial = GameState.initial(config.rows, config.cols)
        recorder = RecordWriter(config.record_path(), config.settings_dict(), config.agents_dict(), initial_state_dict(initial))
        recorder.start()  # reports a problem itself and disables recording
    return Match(
        MatchConfig(config.rows, config.cols, config.time_limit, config.max_no_progress),
        runners,
        recorder,
    )


def _play(config: RunConfig, runners: dict, out, error) -> int:
    match = create_match(config, runners)
    if config.headless:
        out(f"{config.agents[0].label} (P1)  vs  {config.agents[1].label} (P2)  on a {config.rows}x{config.cols} board")
        result = match.run(on_update=lambda event: out(event.format()))
        print_summary(result, out)
    else:
        try:
            from gui import GuiError, run_gui  # pygame is only needed for the window

            run_gui(match, delay=config.gui_delay)
        except GuiError as exc:
            error(str(exc))
            return EXIT_ERROR
    recorder = match.recorder
    if recorder is not None and not recorder.failed:
        out(f"Record saved to: {recorder.path}")
    return EXIT_OK


def print_summary(result, out=None) -> None:
    out = out or _print
    out("")
    out(result.summary())
    print_stat_table(result.stat_table(), out)


def print_stat_table(rows, out=None) -> None:
    for line in format_stat_table(rows):
        (out or _print)(line)


# ------------------------------------------------------------------ replay
def run_replay(config: RunConfig, out=None, error=None) -> int:
    out = out or _print
    error = error or _print_error
    try:
        navigator = ReplayNavigator(config.replay)
    except RecordError as exc:
        error(str(exc))
        return EXIT_ERROR
    if config.headless:
        for line in navigator.description():
            out(line)
        out("")
        for step in navigator.steps[1:]:
            out(step.event.format())
        out("")
        out(f"End of record: {navigator.outcome_text()}")
        return EXIT_OK
    from gui_replay import run_replay_gui

    return run_replay_gui(navigator, config.replay_delay)


# ------------------------------------------------------------------ output
def _print(line: str) -> None:
    print(line, flush=True)


def _print_error(line: str) -> None:
    print(line, file=sys.stderr, flush=True)
