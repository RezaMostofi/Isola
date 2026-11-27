"""Game state and the snapshot that agents receive.

``GameState`` is the authoritative state of the environment.  ``AgentState``
is the independent, read-only view an agent gets: a plain dataclass in the
agent's own local frame, sent to the agent process by value.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Optional

import coords
import rules

Pos = tuple[int, int]
Cells = tuple[tuple[bool, ...], ...]


@dataclass(frozen=True)
class GameState:
    """Complete state of a game.  Immutable: every turn creates a new state."""

    rows: int
    cols: int
    cells: Cells
    p1: Pos
    p2: Pos
    turn: int = coords.PLAYER_ONE
    finished: bool = False
    winner: Optional[int] = None  # None: not decided, 0: no winner

    @classmethod
    def initial(cls, rows: int, cols: int) -> "GameState":
        state = rules.initial_state(rows, cols)
        return cls(
            rows=state.rows, cols=state.cols, cells=state.cells, p1=state.p1, p2=state.p2
        )

    def in_bounds(self, r: int, c: int) -> bool:
        return rules.in_bounds(self.rows, self.cols, (r, c))

    def is_present(self, r: int, c: int) -> bool:
        return self.in_bounds(r, c) and bool(self.cells[r][c])

    def occupied(self, r: int, c: int) -> bool:
        return (r, c) == self.p1 or (r, c) == self.p2

    def pos(self, player: int) -> Pos:
        return self.p1 if player == coords.PLAYER_ONE else self.p2

    def legal_moves(self, player: Optional[int] = None) -> list[Pos]:
        """Legal destinations of ``player`` (default: the player to move)."""
        player = self.turn if player is None else player
        return rules.legal_moves(
            self.rows, self.cols, self.cells, self.pos(player), self.pos(coords.other_player(player))
        )

    def legal_removals(self) -> list[Pos]:
        """Cells that may be removed by the player to move, before its move.

        The destination of the move cannot be removed afterwards, so use
        ``legal_actions()`` to get complete legal turns.
        """
        return rules.legal_removals(self.rows, self.cols, self.cells, self.p1, self.p2)

    def legal_actions(self) -> list[tuple[Pos, Pos]]:
        """All complete legal turns ``(move_to, remove)`` of the player to move."""
        return rules.legal_actions(self.rows, self.cols, self.cells, self.pos(self.turn), self.pos(coords.other_player(self.turn)))

    def has_any_move(self, player: Optional[int] = None) -> bool:
        return len(self.legal_moves(player)) > 0

    def removed_cells(self) -> list[Pos]:
        return [(r, c) for r in range(self.rows) for c in range(self.cols) if not self.cells[r][c]]

    def with_turn(self, turn: int) -> "GameState":
        return replace(self, turn=turn)

    def finish(self, winner: Optional[int]) -> "GameState":
        return replace(self, finished=True, winner=winner)

    def snapshot_for(self, player: int, turn_count: int) -> "AgentState":
        """Build the local, independent view handed to ``player``."""
        rows, cols = self.rows, self.cols
        if player == coords.PLAYER_ONE:
            my_pos, opp_pos, cells = self.p1, self.p2, self.cells
        else:
            my_pos = coords.to_local(player, rows, cols, self.p2)
            opp_pos = coords.to_local(player, rows, cols, self.p1)
            cells = coords.rotate_cells(rows, cols, self.cells)
        return AgentState(
            rows=rows,
            cols=cols,
            cells=cells,
            my_pos=my_pos,
            opp_pos=opp_pos,
            player_number=player,
            turn_player=self.turn,
            turn_count=turn_count,
            finished=self.finished,
            winner=self.winner,
        )


@dataclass(frozen=True)
class AgentState:
    """The state an agent receives, in the agent's own frame of reference.

    ``my_pos`` is always in the lower part of the board from the agent's point
    of view: for player 2 the whole board is rotated by 180 degrees.  The
    environment converts everything back, so no agent needs to care which
    side of the screen it is on.

    Coordinates given to and returned by the agent are in this local frame.
    """

    rows: int
    cols: int
    cells: Cells  # True = the cell still exists
    my_pos: Pos
    opp_pos: Pos
    player_number: int  # real player id: 1 or 2
    turn_player: int  # real id of the player to move
    turn_count: int
    finished: bool
    winner: Optional[int]

    # --- board queries -------------------------------------------------
    def in_bounds(self, r: int, c: int) -> bool:
        return rules.in_bounds(self.rows, self.cols, (r, c))

    def is_present(self, r: int, c: int) -> bool:
        """True if the cell is inside the board and has not been removed."""
        return self.in_bounds(r, c) and bool(self.cells[r][c])

    def occupied(self, r: int, c: int) -> bool:
        return (r, c) == self.my_pos or (r, c) == self.opp_pos

    def pos_of(self, player: int) -> Pos:
        """Position of a real player id as seen from this agent's frame."""
        return self.my_pos if player == self.player_number else self.opp_pos

    # --- legal actions -------------------------------------------------
    def legal_moves(self, player: Optional[int] = None) -> list[Pos]:
        """Legal destinations of ``player`` (default: the player to move).

        ``player`` is a real player id (1 or 2), so both sides of a search
        can be expanded: ``state.legal_moves()`` for the side to move and
        ``state.legal_moves(state.player_number)`` for this agent.
        """
        player = self.turn_player if player is None else player
        mover = self.pos_of(player)
        return rules.legal_moves(
            self.rows, self.cols, self.cells, mover, self.pos_of(coords.other_player(player))
        )

    def legal_removals(self) -> list[Pos]:
        """Cells that may be removed by the player to move, before its move.

        The destination of the move cannot be removed afterwards, so use
        ``legal_actions()`` to get complete legal turns.
        """
        return rules.legal_removals(self.rows, self.cols, self.cells, self.my_pos, self.opp_pos)

    def legal_actions(self) -> list[tuple[Pos, Pos]]:
        """All complete legal turns ``(move_to, remove)`` of the player to move."""
        return rules.legal_actions(
            self.rows, self.cols, self.cells, self.pos_of(self.turn_player), self.pos_of(coords.other_player(self.turn_player))
        )

    def simulate(self, move_to, remove) -> Optional["AgentState"]:
        """Apply a turn of the side to move on a copy of this state.

        Returns the state after the turn (with the other side to move), or
        None when the decision is not legal according to the game rules.
        """
        mover = self.pos_of(self.turn_player)
        ok, _, _ = rules.validate(
            self.rows, self.cols, self.cells, mover, self.pos_of(coords.other_player(self.turn_player)), move_to, remove
        )
        if not ok:
            return None
        new_my = move_to if self.turn_player == self.player_number else self.my_pos
        return AgentState(
            rows=self.rows,
            cols=self.cols,
            cells=rules.remove_cell(self.rows, self.cols, self.cells, remove),
            my_pos=new_my,
            opp_pos=self.opp_pos if self.turn_player == self.player_number else move_to,
            player_number=self.player_number,
            turn_player=coords.other_player(self.turn_player),
            turn_count=self.turn_count + 1,
            finished=False,
            winner=None,
        )

    def to_dict(self) -> dict:
        """A plain dictionary view, handy for debugging."""
        return {
            "rows": self.rows,
            "cols": self.cols,
            "my_pos": self.my_pos,
            "opp_pos": self.opp_pos,
            "player_number": self.player_number,
            "turn_player": self.turn_player,
            "turn_count": self.turn_count,
            "cells": ["".join("#" if c else "." for c in row) for row in self.cells],
        }
