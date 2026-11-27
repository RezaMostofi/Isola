"""The match: turn loop, events, statistics and result.

The match is the final authority.  Agents only hand in decisions; every
decision is validated here and applied as a whole or not at all.  An
invalid move, a timeout or an error burns the turn of that player and the
game goes on; nobody loses because of a single bad move.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Optional

import coords
import rules
from agent_runner import (
    KIND_ABORTED,
    KIND_CRASHED,
    KIND_DECISION,
    KIND_ERROR,
    KIND_TIMEOUT,
)
from state import GameState

# What the environment did with a turn.
ACTION_APPLIED = "applied"
ACTION_TURN_BURNED = "turn_burned"

# Final status of a player.
STATUS_WINNER = "winner"
STATUS_LOSER = "loser"
STATUS_DRAW = "draw"
STATUS_UNFINISHED = "unfinished"

ERROR_TIMEOUT = "timeout"
ERROR_AGENT = "agent_error"
ERROR_AGENT_CRASHED = "agent_crashed"


@dataclass
class MatchConfig:
    rows: int = 7
    cols: int = 7
    time_limit: float = 3.0
    max_no_progress: int = 30


@dataclass
class PlayerStats:
    """Counters of one player.  The definitions are fixed:

    * ``turns_total``: every turn the environment asked this player for a
      decision (valid, invalid, timeout and error turns alike).
    * ``valid_moves``: turns applied completely (move and removal).
    * ``invalid_moves``: decisions rejected by the rules, counted by error
      code in ``invalid_by_type``.  Exactly one code per rejected decision.
    * ``timeouts`` and ``agent_errors`` are kept apart from invalid moves.
    """

    turns_total: int = 0
    valid_moves: int = 0
    invalid_moves: int = 0
    timeouts: int = 0
    agent_errors: int = 0
    invalid_by_type: dict = field(default_factory=dict)
    status: str = STATUS_UNFINISHED

    def to_dict(self) -> dict:
        return {
            "turns_total": self.turns_total,
            "valid_moves": self.valid_moves,
            "invalid_moves": self.invalid_moves,
            "timeouts": self.timeouts,
            "agent_errors": self.agent_errors,
            "invalid_by_type": dict(sorted(self.invalid_by_type.items())),
            "status": self.status,
        }


@dataclass
class GameResult:
    winner: int  # 0 = no winner
    reason: str
    turns: int
    stats: dict  # {player id: PlayerStats}

    @property
    def loser(self) -> int:
        return coords.other_player(self.winner) if self.winner else 0

    def to_dict(self) -> dict:
        return {
            "winner": self.winner,
            "loser": self.loser,
            "reason": self.reason,
            "turns": self.turns,
        }

    def summary(self) -> str:
        if self.reason == rules.REASON_NO_LEGAL_MOVES:
            return f"Player {self.winner} wins: player {self.loser} has no legal move."
        if self.reason == rules.REASON_NO_PROGRESS:
            return f"No winner: the match stopped after too many turns without a valid move ({self.reason})."
        if self.reason == rules.REASON_ABORTED:
            return "Match aborted before it ended."
        return f"Match over ({self.reason})."

    def stat_table(self) -> list:
        """Rows of (label, player 1 value, player 2 value) for the final summary."""
        one, two = self.stats[1], self.stats[2]
        codes = sorted(set(one.invalid_by_type) | set(two.invalid_by_type))
        rows = [
            ("Total turns", one.turns_total, two.turns_total),
            ("Valid moves", one.valid_moves, two.valid_moves),
            ("Invalid moves", one.invalid_moves, two.invalid_moves),
            ("Timeouts", one.timeouts, two.timeouts),
            ("Agent errors", one.agent_errors, two.agent_errors),
        ]
        for code in codes:
            rows.append((f"  {code}", one.invalid_by_type.get(code, 0), two.invalid_by_type.get(code, 0)))
        rows.append(("Status", one.status, two.status))
        return rows


def format_stat_table(rows: list) -> list:
    """The stat table as text lines (the same table for the console and the window)."""
    lines = [f"{'':24}{'Player 1':>12}{'Player 2':>12}"]
    for label, one, two in rows:
        lines.append(f"{label:24}{str(one):>12}{str(two):>12}")
    return lines


@dataclass
class TurnEvent:
    """One turn of one player, as it really happened.

    ``to`` and ``remove`` use the display notation seen from player 1
    (``D3``); out-of-board or unreadable values are shown as raw text.
    ``raw_decision`` is the decision exactly as the agent gave it, in the
    agent's own frame.
    """

    index: int
    player: int
    type: str  # move | invalid_move | timeout | agent_error
    frm: str  # cell the pawn stood on
    to: Optional[str] = None
    remove: Optional[str] = None
    raw_decision: object = None
    error: Optional[dict] = None
    decision_time: float = 0.0
    action: str = ACTION_TURN_BURNED
    state_before: Optional[dict] = None  # board before a turn that changed nothing

    @property
    def ok(self) -> bool:
        return self.type == rules.EVENT_MOVE

    def to_dict(self) -> dict:
        return {
            "index": self.index,
            "player": self.player,
            "type": self.type,
            "from": self.frm,
            "to": self.to,
            "remove": self.remove,
            "raw_decision": self.raw_decision,
            "error": self.error,
            "decision_time": round(self.decision_time, 4),
            "action": self.action,
            "state_before": self.state_before,
        }

    def format(self) -> str:
        """One readable line, e.g. ``#3 P1: D1 -> D2 | Remove: E3``."""
        head = f"#{self.index} P{self.player}: "
        if self.type == rules.EVENT_MOVE:
            return f"{head}{self.frm} -> {self.to} | Remove: {self.remove}"
        if self.type == rules.EVENT_INVALID_MOVE:
            parts = []
            if self.to is not None:
                parts.append(f"Move {self.frm} -> {self.to}")
            if self.remove is not None:
                parts.append(f"Remove: {self.remove}")
            parts.append(f"Invalid: {self.error['code']}")
            return head + " | ".join(parts)
        if self.type == rules.EVENT_TIMEOUT:
            return f"{head}Timeout ({self.error['message']})"
        kind = "crashed" if self.error["code"] == ERROR_AGENT_CRASHED else "error"
        last_line = (self.error["message"] or "").strip().splitlines()[-1:] or [""]
        return f"{head}Agent {kind}: {self.error['error_type']}: {last_line[0]}"


def initial_state_dict(state: GameState) -> dict:
    """The starting position of a record, in display notation."""
    return {
        "rows": state.rows,
        "cols": state.cols,
        "p1": coords.to_notation(state.rows, state.p1),
        "p2": coords.to_notation(state.rows, state.p2),
        "first_player": state.turn,
    }


def board_dict(state: GameState) -> dict:
    """Pawns and removed cells of a board, in display notation."""
    return {
        "p1": coords.to_notation(state.rows, state.p1),
        "p2": coords.to_notation(state.rows, state.p2),
        "removed": [coords.to_notation(state.rows, cell) for cell in state.removed_cells()],
    }


class Match:
    """Plays one game between two runners.

    A runner needs ``decide(agent_state, time_limit, on_tick)`` returning a
    DecisionOutcome and a display ``name``.
    """

    def __init__(self, config: MatchConfig, runners: dict, recorder=None):
        self.config = config
        self.runners = runners
        self.recorder = recorder
        self.state = GameState.initial(config.rows, config.cols)
        self.events: list[TurnEvent] = []
        self.stats = {1: PlayerStats(), 2: PlayerStats()}
        self.no_progress = 0  # turns in a row without a valid move
        self.reason = rules.REASON_ABORTED  # set by _finish
        self.result: Optional[GameResult] = None

    # ------------------------------------------------------------------ run
    def run(self, on_update: Optional[Callable[[TurnEvent], None]] = None, on_tick=None) -> GameResult:
        """Play until the game is over.  ``on_update(event)`` is called after every turn.

        The result and the record are also written when the loop is broken by
        an exception (such a match counts as aborted).
        """
        try:
            self._play(on_update, on_tick)
        except BaseException:
            self._finish(0, rules.REASON_ABORTED)
            raise
        finally:
            self.result = GameResult(
                winner=self.state.winner or 0,
                reason=self.reason,
                turns=len(self.events),
                stats=self.stats,
            )
            if self.recorder is not None:
                self.recorder.finish(self.result.to_dict(), {p: s.to_dict() for p, s in self.stats.items()})
        return self.result

    def _play(self, on_update, on_tick) -> None:
        while True:
            player = self.state.turn
            if not self.state.has_any_move(player):
                self._finish(coords.other_player(player), rules.REASON_NO_LEGAL_MOVES)
                return
            if self.no_progress >= self.config.max_no_progress:
                self._finish(0, rules.REASON_NO_PROGRESS)
                return

            stats = self.stats[player]
            stats.turns_total += 1
            outcome = self.runners[player].decide(
                self.state.snapshot_for(player, turn_count=len(self.events) + 1),
                self.config.time_limit,
                on_tick,
            )
            if outcome.kind == KIND_ABORTED:
                stats.turns_total -= 1
                self._finish(0, rules.REASON_ABORTED)
                return

            event = self._judge(player, outcome)
            self.events.append(event)
            self._count(stats, event)
            self.state = self.state.with_turn(coords.other_player(player))
            if self.recorder is not None:
                self.recorder.append(event.to_dict())
            if on_update is not None:
                on_update(event)

    def _count(self, stats: PlayerStats, event: TurnEvent) -> None:
        if event.ok:
            stats.valid_moves += 1
            self.no_progress = 0
        elif event.type == rules.EVENT_INVALID_MOVE:
            stats.invalid_moves += 1
            code = event.error["code"]
            stats.invalid_by_type[code] = stats.invalid_by_type.get(code, 0) + 1
            self.no_progress += 1
        elif event.type == rules.EVENT_TIMEOUT:
            stats.timeouts += 1
            self.no_progress += 1
        else:
            stats.agent_errors += 1
            self.no_progress += 1

    # -------------------------------------------------------------- judging
    def _judge(self, player: int, outcome) -> TurnEvent:
        state = self.state
        rows, cols = state.rows, state.cols
        other = coords.other_player(player)
        common = dict(
            index=len(self.events) + 1,
            player=player,
            frm=coords.to_notation(rows, state.pos(player)),
            decision_time=outcome.decision_time,
        )

        if outcome.kind == KIND_TIMEOUT:
            return self._frozen(TurnEvent(
                type=rules.EVENT_TIMEOUT,
                error={"code": ERROR_TIMEOUT, "message": f"no decision within {self.config.time_limit:g} s"},
                **common,
            ))
        if outcome.kind in (KIND_ERROR, KIND_CRASHED):
            return self._frozen(TurnEvent(
                type=rules.EVENT_AGENT_ERROR,
                error={
                    "code": ERROR_AGENT_CRASHED if outcome.kind == KIND_CRASHED else ERROR_AGENT,
                    "error_type": outcome.error_type,
                    "message": outcome.message or "",
                },
                **common,
            ))

        raw = outcome.decision
        parsed = rules.parse_decision(raw)
        if parsed is None:
            return self._invalid(raw, rules.MALFORMED_ACTION, f"The decision {raw!r} has no readable form.", **common)
        move_raw, remove_raw = parsed
        if move_raw is None:
            return self._invalid(raw, rules.MISSING_MOVE, rules.ERROR_DESCRIPTIONS[rules.MISSING_MOVE], **common)
        if remove_raw is None:
            return self._invalid(raw, rules.MISSING_REMOVAL, rules.ERROR_DESCRIPTIONS[rules.MISSING_REMOVAL], **common)
        if not (coords.is_coordinate(move_raw) and coords.is_coordinate(remove_raw)):
            return self._invalid(raw, rules.MALFORMED_ACTION, "The decision is not formed of two (row, col) coordinates.", **common)

        move_to = coords.from_local(player, rows, cols, move_raw)
        remove = coords.from_local(player, rows, cols, remove_raw)
        ok, code, message = rules.validate(rows, cols, state.cells, state.pos(player), state.pos(other), move_to, remove)
        if not ok:
            return self._invalid(raw, code, message, move_to=move_to, remove=remove, **common)

        self.state = rules.apply_turn(state, move_to, remove)
        return TurnEvent(
            type=rules.EVENT_MOVE,
            to=coords.to_notation(rows, move_to),
            remove=coords.to_notation(rows, remove),
            raw_decision=raw,
            action=ACTION_APPLIED,
            **common,
        )

    def _invalid(self, raw, code, message, move_to=None, remove=None, **common) -> TurnEvent:
        state = self.state

        def show(board_pos, part):
            if board_pos is not None:
                return coords.describe(state.rows, state.cols, board_pos)
            return self._raw_text(raw, part)

        event = TurnEvent(
            type=rules.EVENT_INVALID_MOVE,
            to=show(move_to, 0),
            remove=show(remove, 1),
            raw_decision=raw,
            error={"code": code, "message": message},
            **common,
        )
        return self._frozen(event)

    def _raw_text(self, raw, part) -> Optional[str]:
        """Display text of an unreadable part of a decision (``None`` when absent)."""
        parsed = rules.parse_decision(raw)
        value = parsed[part] if parsed is not None else None
        return None if value is None else coords.describe(self.state.rows, self.state.cols, value)

    def _frozen(self, event: TurnEvent) -> TurnEvent:
        event.state_before = board_dict(self.state)
        return event

    # ------------------------------------------------------------------- end
    def _finish(self, winner: int, reason: str) -> None:
        self.state = self.state.finish(winner)
        self.reason = reason
        for player, stats in self.stats.items():
            if reason == rules.REASON_ABORTED:
                stats.status = STATUS_UNFINISHED
            elif winner == 0:
                stats.status = STATUS_DRAW
            else:
                stats.status = STATUS_WINNER if player == winner else STATUS_LOSER
