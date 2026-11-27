"""Game rules of Isola.

This module is the only place where the rules live.  Every other part of the
environment (match loop, GUI, record, replay) calls these functions.

Coordinates are ``(row, col)``; row 0 is the top row and column 0 the left
column.  ``cells`` is a rows x cols grid of booleans where True means the
cell still exists.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import coords

if TYPE_CHECKING:
    from state import GameState

# Invalid-move error codes (stable identifiers used in logs and records).
MALFORMED_ACTION = "malformed_action"
MISSING_MOVE = "missing_move"
MISSING_REMOVAL = "missing_removal"
MOVE_OUT_OF_BOUNDS = "move_out_of_bounds"
DESTINATION_OCCUPIED = "destination_occupied"
DESTINATION_REMOVED = "destination_removed"
MOVE_NOT_ADJACENT = "move_not_adjacent"
REMOVAL_OUT_OF_BOUNDS = "removal_out_of_bounds"
REMOVAL_OCCUPIED = "removal_occupied"
CELL_ALREADY_REMOVED = "cell_already_removed"

# Fixed order in which a decision is checked.  Exactly one code is reported.
ERROR_CODES = (
    MALFORMED_ACTION,
    MISSING_MOVE,
    MISSING_REMOVAL,
    MOVE_OUT_OF_BOUNDS,
    DESTINATION_OCCUPIED,
    DESTINATION_REMOVED,
    MOVE_NOT_ADJACENT,
    REMOVAL_OUT_OF_BOUNDS,
    REMOVAL_OCCUPIED,
    CELL_ALREADY_REMOVED,
)

ERROR_DESCRIPTIONS = {
    MALFORMED_ACTION: "The decision is not in a readable format.",
    MISSING_MOVE: "No destination was given for the pawn.",
    MISSING_REMOVAL: "No cell was chosen for removal.",
    MOVE_OUT_OF_BOUNDS: "The destination is outside the board.",
    DESTINATION_OCCUPIED: "The destination is occupied by a pawn.",
    DESTINATION_REMOVED: "The destination cell was already removed.",
    MOVE_NOT_ADJACENT: "The destination is not one of the 8 neighbouring cells.",
    REMOVAL_OUT_OF_BOUNDS: "The cell to remove is outside the board.",
    REMOVAL_OCCUPIED: "The cell to remove is occupied by a pawn.",
    CELL_ALREADY_REMOVED: "The cell to remove was already removed.",
}

# Reasons a game can end.
REASON_NO_LEGAL_MOVES = "no_legal_moves"
REASON_NO_PROGRESS = "no_progress_limit"
REASON_ABORTED = "aborted"

# Event types of a turn.
EVENT_MOVE = "move"
EVENT_INVALID_MOVE = "invalid_move"
EVENT_TIMEOUT = "timeout"
EVENT_AGENT_ERROR = "agent_error"
EVENT_TYPES = (EVENT_MOVE, EVENT_INVALID_MOVE, EVENT_TIMEOUT, EVENT_AGENT_ERROR)

# Neighbour offsets in a fixed order (rows first, then columns).
NEIGHBOURS = tuple(
    (dr, dc) for dr in (-1, 0, 1) for dc in (-1, 0, 1) if (dr, dc) != (0, 0)
)


def in_bounds(rows: int, cols: int, pos) -> bool:
    return 0 <= pos[0] < rows and 0 <= pos[1] < cols


def legal_moves(rows: int, cols: int, cells, pos, other) -> list[tuple[int, int]]:
    """All cells ``pos`` may move to (8 neighbours that exist and are free)."""
    moves = []
    for dr, dc in NEIGHBOURS:
        r, c = pos[0] + dr, pos[1] + dc
        if 0 <= r < rows and 0 <= c < cols and cells[r][c] and (r, c) != other:
            moves.append((r, c))
    return moves


def has_any_move(rows: int, cols: int, cells, pos, other) -> bool:
    return len(legal_moves(rows, cols, cells, pos, other)) > 0


def legal_removals(rows: int, cols: int, cells, p1, p2) -> list[tuple[int, int]]:
    """All cells that may be removed: existing cells without a pawn on them."""
    removals = []
    for r in range(rows):
        for c in range(cols):
            if cells[r][c] and (r, c) != p1 and (r, c) != p2:
                removals.append((r, c))
    return removals


def legal_actions(rows: int, cols: int, cells, mover, other) -> list[tuple[tuple[int, int], tuple[int, int]]]:
    """All complete legal turns ``(move_to, remove)`` for the pawn at ``mover``.

    The destination cannot be removed (the pawn will stand on it), while the
    cell the pawn leaves can be.
    """
    actions = []
    for move_to in legal_moves(rows, cols, cells, mover, other):
        for cell in legal_removals(rows, cols, cells, mover, other):
            if cell != move_to:
                actions.append((move_to, cell))
    return actions


def parse_decision(raw):
    """Split a raw decision into ``(move_to, remove)``.

    Accepts a mapping with keys ``move_to`` and ``remove``, or a pair of two
    items.  Returns None when the decision has no readable shape at all.
    """
    if isinstance(raw, dict):
        return (raw.get("move_to"), raw.get("remove"))
    if isinstance(raw, (tuple, list)) and len(raw) == 2:
        return (raw[0], raw[1])
    return None


def validate(rows: int, cols: int, cells, mover, other, move_to, remove):
    """Check a complete decision.  Returns ``(ok, error_code, message)``.

    The removal is checked against the board as it will be after the move:
    the cell just left by the pawn can be removed, the destination cannot.
    """
    if not coords.is_coordinate(move_to):
        return False, MALFORMED_ACTION, f"The destination {move_to!r} is not an (row, col) pair."
    if not coords.is_coordinate(remove):
        return False, MALFORMED_ACTION, f"The cell to remove {remove!r} is not an (row, col) pair."
    r, c = move_to
    if not in_bounds(rows, cols, (r, c)):
        return False, MOVE_OUT_OF_BOUNDS, f"Destination ({r}, {c}) is outside the {rows}x{cols} board."
    if (r, c) == other:
        return False, DESTINATION_OCCUPIED, f"Destination ({r}, {c}) is occupied by the other pawn."
    if not cells[r][c]:
        return False, DESTINATION_REMOVED, f"Destination ({r}, {c}) was already removed."
    if max(abs(r - mover[0]), abs(c - mover[1])) != 1:
        return False, MOVE_NOT_ADJACENT, f"Destination ({r}, {c}) is not a neighbouring cell of {mover}."
    rr, rc = remove
    if not in_bounds(rows, cols, (rr, rc)):
        return False, REMOVAL_OUT_OF_BOUNDS, f"Cell to remove ({rr}, {rc}) is outside the {rows}x{cols} board."
    if (rr, rc) in (other, (r, c)):
        return False, REMOVAL_OCCUPIED, f"Cell to remove ({rr}, {rc}) is occupied by a pawn."
    if not cells[rr][rc]:
        return False, CELL_ALREADY_REMOVED, f"Cell to remove ({rr}, {rc}) was already removed."
    return True, None, None


def remove_cell(rows: int, cols: int, cells, cell) -> tuple[tuple[bool, ...], ...]:
    """Return a new grid with ``cell`` removed (the input grid is not changed)."""
    grid = [list(row) for row in cells]
    grid[cell[0]][cell[1]] = False
    return tuple(tuple(row) for row in grid)


def apply_turn(state: "GameState", move_to, remove) -> "GameState":
    """Apply an already validated move of the player to move and pass the turn."""
    cells = remove_cell(state.rows, state.cols, state.cells, remove)
    player = state.turn
    p1, p2 = (move_to, state.p2) if player == coords.PLAYER_ONE else (state.p1, move_to)
    return type(state)(
        rows=state.rows,
        cols=state.cols,
        cells=cells,
        p1=p1,
        p2=p2,
        turn=coords.other_player(player),
    )


def initial_state(rows: int, cols: int) -> "GameState":
    """Standard starting position: both pawns in the middle of their own row."""
    from state import GameState

    if rows < 2 or cols < 2:
        raise ValueError(f"board must be at least 2x2, got {rows}x{cols}")
    cells = tuple(tuple(True for _ in range(cols)) for _ in range(rows))
    return GameState(
        rows=rows,
        cols=cols,
        cells=cells,
        p1=(rows - 1, cols // 2),
        p2=(0, cols // 2),
        turn=coords.PLAYER_ONE,
    )
