"""Coordinate helpers: board notation and per-player local frames.

Internal coordinates are ``(row, col)`` with row 0 at the top and column 0 at
the left.  Player 1 starts at the bottom of the board, player 2 at the top.
"""

Pos = tuple[int, int]

PLAYER_ONE = 1
PLAYER_TWO = 2


def other_player(player: int) -> int:
    return PLAYER_TWO if player == PLAYER_ONE else PLAYER_ONE


def column_label(col: int) -> str:
    """Letter(s) for a column: 0 -> "A", 25 -> "Z", 26 -> "AA"."""
    if col < 0:
        raise ValueError(f"column index must be non-negative, got {col}")
    letters = ""
    col += 1
    while col > 0:
        col, rem = divmod(col - 1, 26)
        letters = chr(ord("A") + rem) + letters
    return letters


def row_label(rows: int, row: int) -> str:
    """Number for a row, counted from the bottom: bottom row -> "1"."""
    return str(rows - row)


def to_notation(rows: int, pos: Pos) -> str:
    """Display name of a cell, e.g. "D3" (column letter + row number)."""
    return f"{column_label(pos[1])}{row_label(rows, pos[0])}"


def from_notation(rows: int, text: str, cols: int | None = None) -> Pos:
    """Parse a cell name such as "D3" into internal (row, col) coordinates.

    When ``cols`` is given, a column outside the board is rejected too.
    """
    if not isinstance(text, str):
        raise ValueError(f"cell name must be a string, got {text!r}")
    letters = text[: len(text) - len(text.lstrip("ABCDEFGHIJKLMNOPQRSTUVWXYZ"))]
    digits = text[len(letters):]
    if not letters or not digits.isdigit():
        raise ValueError(f"invalid cell name: {text!r}")
    col = 0
    for ch in letters:
        col = col * 26 + (ord(ch) - ord("A") + 1)
    number = int(digits)
    if number < 1 or number > rows:
        raise ValueError(f"row {number} is outside a board with {rows} rows")
    if cols is not None and col > cols:
        raise ValueError(f"column {letters} is outside a board with {cols} columns")
    return (rows - number, col - 1)


def is_coordinate(value: object) -> bool:
    """True for an (row, col) pair of two plain integers."""
    if not isinstance(value, (tuple, list)) or len(value) != 2:
        return False
    return all(isinstance(v, int) and not isinstance(v, bool) for v in value)


def to_local(player: int, rows: int, cols: int, pos: Pos) -> Pos:
    """Convert a board position into the local frame of ``player``.

    Both players see their own pawn at the bottom of the board, so the board
    of player 2 is rotated by 180 degrees; player 1 uses the board as is.
    """
    if player == PLAYER_ONE:
        return (pos[0], pos[1])
    return (rows - 1 - pos[0], cols - 1 - pos[1])


def from_local(player: int, rows: int, cols: int, pos: Pos) -> Pos:
    """Convert a position from the local frame of ``player`` to the board."""
    return to_local(player, rows, cols, pos)


def rotate_cells(rows: int, cols: int, cells) -> tuple[tuple[bool, ...], ...]:
    """Rotate a cell grid by 180 degrees (the local frame of player 2)."""
    return tuple(
        tuple(cells[rows - 1 - r][cols - 1 - c] for c in range(cols))
        for r in range(rows)
    )


def describe(rows: int, cols: int, value: object) -> str | None:
    """Human readable form of a coordinate for logs; raw text if not a cell.

    In-board cells use notation such as "D3".  Coordinates outside the board
    are shown with the same scheme when it applies (e.g. "Z7" for a column to
    the right of the board), otherwise as ``(row, col)``.
    """
    if value is None:
        return None
    if not is_coordinate(value):
        return f"({value!r})"
    r, c = value
    if c >= 0 and r < rows:
        return to_notation(rows, (r, c))
    return f"({r}, {c})"
