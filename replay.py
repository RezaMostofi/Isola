"""Replaying a saved record without running any agent.

``load_record`` reads and checks a record file; ``ReplayNavigator`` rebuilds
every board of the match from the recorded valid moves with the same rule
module the environment uses, so a replay is exactly the game that was played.
This module knows nothing about pygame (see ``gui_replay.py`` for the viewer).
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from typing import Optional

import coords
import match as match_mod
import rules
from match import TurnEvent, board_dict
from recorder import FORMAT_VERSION
from state import GameState

EVENT_TYPES = (
    rules.EVENT_MOVE,
    rules.EVENT_INVALID_MOVE,
    rules.EVENT_TIMEOUT,
    rules.EVENT_AGENT_ERROR,
)


class RecordError(Exception):
    """A record file is missing, unreadable, incomplete in its structure or inconsistent."""


@dataclass
class ReplayStep:
    """One position of the replay: ``index`` 0 is the initial position."""
    index: int
    state: GameState
    event: Optional[TurnEvent] = None

    def title(self) -> str:
        if self.event is None:
            return "Initial position"
        return self.event.format()


def load_record(path) -> dict:
    """Read a record file and check its overall structure (raises RecordError)."""
    if not os.path.isfile(path):
        raise RecordError(f"Record file not found: {path}")
    try:
        with open(path, encoding="utf-8-sig") as handle:
            text = handle.read()
    except OSError as exc:
        raise RecordError(f"Record file '{path}' could not be read: {exc}") from exc
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise RecordError(f"Record file '{path}' is not valid JSON (interrupted or damaged): {exc}") from exc
    _check_structure(data, path)
    return data


def _check_structure(data, path) -> None:
    def fail(detail):
        raise RecordError(f"Record file '{path}' is damaged: {detail}.")

    if not isinstance(data, dict):
        fail("the top level is not an object")
    version = data.get("format_version")
    if version != FORMAT_VERSION:
        raise RecordError(
            f"Record file '{path}' has format version {version!r}; this program reads version {FORMAT_VERSION}."
        )
    for key in ("settings", "initial_state", "events"):
        if key not in data:
            fail(f"'{key}' is missing")
    if not isinstance(data["events"], list):
        fail("'events' is not a list")
    if "result" in data and data["result"] is not None and not isinstance(data["result"], dict):
        fail("'result' is not an object")
    for key in ("started_at", "finished_at", "result", "stats", "agents"):
        data.setdefault(key, None)
    if data["agents"] is not None and not isinstance(data["agents"], dict):
        fail("'agents' is not an object")
    _initial_game_state(data["initial_state"], path)


def _initial_game_state(initial, path="<record>") -> GameState:
    def fail(detail):
        raise RecordError(f"Record file '{path}' is damaged: {detail}")

    if not isinstance(initial, dict) or not all(k in initial for k in ("rows", "cols", "p1", "p2")):
        fail("'initial_state' needs rows, cols, p1 and p2.")
    rows, cols = initial["rows"], initial["cols"]
    if not (isinstance(rows, int) and isinstance(cols, int) and rows >= 2 and cols >= 2):
        fail("the board size is not usable.")
    first = initial.get("first_player", 1)
    if first not in (coords.PLAYER_ONE, coords.PLAYER_TWO):
        fail("'first_player' must be 1 or 2.")

    def cell(text, what):
        try:
            return coords.from_notation(rows, text, cols)
        except (TypeError, ValueError) as exc:
            fail(f"{what} {text!r} is not a cell of the board.")

    grid = [[True] * cols for _ in range(rows)]
    p1, p2 = cell(initial["p1"], "the starting cell of player 1"), cell(initial["p2"], "the starting cell of player 2")
    removed = initial.get("removed", [])
    if not isinstance(removed, list):
        fail("'removed' is not a list.")
    for text in removed:
        r, c = cell(text, "a removed cell")
        grid[r][c] = False
    if p1 == p2 or not grid[p1[0]][p1[1]] or not grid[p2[0]][p2[1]]:
        fail("a pawn starts on a removed cell.")
    return GameState(
        rows=rows,
        cols=cols,
        cells=tuple(tuple(row) for row in grid),
        p1=p1,
        p2=p2,
        turn=first,
    )


def _event_from_record(raw, expected_index) -> TurnEvent:
    if not isinstance(raw, dict):
        raise RecordError(f"Record is damaged: event {expected_index} is not an object.")
    try:
        index, player, kind = raw["index"], raw["player"], raw["type"]
    except KeyError as exc:
        raise RecordError(f"Record is damaged: event {expected_index} has no {exc.args[0]}.") from exc
    if index != expected_index or player not in (1, 2) or kind not in EVENT_TYPES:
        raise RecordError(f"Record is damaged: event {expected_index} is not a consistent turn.")
    return TurnEvent(
        index=index,
        player=player,
        type=kind,
        frm=raw.get("from"),
        to=raw.get("to"),
        remove=raw.get("remove"),
        raw_decision=raw.get("raw_decision"),
        error=raw.get("error"),
        decision_time=raw.get("decision_time", 0.0),
        action=raw.get("action", match_mod.ACTION_TURN_BURNED),
        state_before=raw.get("state_before"),
    )


def rebuild(record: dict):
    """Rebuild all positions of a record.  Returns ``(steps, result, warnings)``.

    Raises RecordError when the events contradict each other or the board.
    """
    warnings = []
    initial = _initial_game_state(record["initial_state"])
    events = record["events"]
    steps = [ReplayStep(0, initial)]
    state = initial
    for number, raw in enumerate(events, start=1):
        event = _event_from_record(raw, number)
        if event.player != state.turn:
            raise RecordError(
                f"Record is damaged: event {number} is a turn of player {event.player}, "
                f"but player {state.turn} was next."
            )
        if event.state_before is not None and event.state_before != board_dict(state):
            raise RecordError(f"Record is damaged: the board before event {number} does not match the events before it.")
        if event.type == rules.EVENT_MOVE:
            state = _apply_recorded_move(state, event, number)
        else:
            state = state.with_turn(coords.other_player(event.player))
        steps.append(ReplayStep(number, state, event))

    result = record.get("result")
    if result is None:
        warnings.append("The record has no result: the match was not finished, the replay stops at the last recorded turn.")
    else:
        _check_result(result, len(events))
        state = state.finish(result["winner"])
        steps[-1] = ReplayStep(steps[-1].index, state, steps[-1].event)
    return steps, result, warnings


def _apply_recorded_move(state: GameState, event: TurnEvent, number: int) -> GameState:
    rows, cols = state.rows, state.cols
    try:
        move_to = coords.from_notation(rows, event.to, cols)
        remove = coords.from_notation(rows, event.remove, cols)
    except (TypeError, ValueError) as exc:
        raise RecordError(f"Record is damaged: event {number} (a move) has no readable cells.") from exc
    player = event.player
    ok, code, _ = rules.validate(rows, cols, state.cells, state.pos(player), state.pos(coords.other_player(player)), move_to, remove)
    if not ok:
        raise RecordError(f"Record is damaged: event {number} is recorded as a move but breaks the rules ({code}).")
    return rules.apply_turn(state.with_turn(player), move_to, remove)


def _check_result(result, event_count: int) -> None:
    if not isinstance(result.get("winner"), int) or not isinstance(result.get("reason"), str):
        raise RecordError("Record is damaged: 'result' needs a winner and a reason.")
    if result.get("turns") != event_count:
        raise RecordError(
            f"Record is damaged: the result speaks of {result.get('turns')!r} turns, but the record has {event_count} events."
        )


class ReplayNavigator:
    """Moves through the positions of one record; position 0 is the initial position."""

    def __init__(self, record, path: Optional[str] = None):
        """``record`` is a path or an already loaded record dictionary."""
        if isinstance(record, (str, os.PathLike)):
            path, record = os.fspath(record), load_record(record)
        elif not isinstance(record, dict) or "events" not in record:
            raise RecordError("A replay needs a record file.")
        else:
            _check_structure(record, path or "<record>")
        self.path = path
        self.record = record
        self.settings = record.get("settings") or {}
        self.steps, self.result, self.warnings = rebuild(record)
        self.stats = record.get("stats")
        self.index = 0

    # --- information -----------------------------------------------------
    @property
    def total(self) -> int:
        """Number of recorded turns (the last valid position index)."""
        return len(self.steps) - 1

    @property
    def incomplete(self) -> bool:
        """True when the match was not finished when the record was written."""
        return self.result is None

    @property
    def at_start(self) -> bool:
        return self.index == 0

    @property
    def at_end(self) -> bool:
        return self.index >= self.total

    def agent_label(self, player: int) -> str:
        info = (self.record.get("agents") or {}).get(str(player)) or (self.record.get("agents") or {}).get(player) or {}
        return f"P{player} {info.get('class', '?')} ({info.get('file', '?')})"

    def step(self, index: Optional[int] = None) -> ReplayStep:
        return self.steps[self.index if index is None else index]

    def description(self) -> list:
        """Short header lines: settings, agents, outcome."""
        rows = self.settings.get("rows", self.steps[0].state.rows)
        cols = self.settings.get("cols", self.steps[0].state.cols)
        lines = [f"Board {rows}x{cols} | time limit {self.settings.get('time_limit', '?')} s"]
        lines.append(self.agent_label(1) + "  vs  " + self.agent_label(2))
        if self.result is not None:
            lines.append(self.outcome_text())
        for warning in self.warnings:
            lines.append(warning)
        return lines

    def outcome_text(self) -> str:
        if self.result is None:
            return "Unfinished record"
        return match_mod.GameResult(
            self.result["winner"], self.result["reason"], self.result.get("turns", self.total), {}
        ).summary()

    def history_lines(self, upto: Optional[int] = None) -> list:
        """Text of the events up to the current position (or ``upto``)."""
        last = self.index if upto is None else min(upto, self.total)
        return [step.event.format() for step in self.steps[1:last + 1]]

    # --- navigation ------------------------------------------------------
    def go_to(self, index: int) -> ReplayStep:
        self.index = max(0, min(int(index), self.total))
        return self.steps[self.index]

    def next(self) -> ReplayStep:
        return self.go_to(self.index + 1)

    def previous(self) -> ReplayStep:
        return self.go_to(self.index - 1)

    def to_start(self) -> ReplayStep:
        return self.go_to(0)

    def to_end(self) -> ReplayStep:
        return self.go_to(self.total)
