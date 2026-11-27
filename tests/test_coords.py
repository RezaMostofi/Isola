import pytest

import coords


def test_column_labels():
    assert coords.column_label(0) == "A"
    assert coords.column_label(6) == "G"
    assert coords.column_label(25) == "Z"
    assert coords.column_label(26) == "AA"
    with pytest.raises(ValueError):
        coords.column_label(-1)


def test_row_numbers_count_from_the_bottom():
    assert coords.row_label(7, 6) == "1"
    assert coords.row_label(7, 0) == "7"


def test_notation_round_trip():
    assert coords.to_notation(7, (3, 3)) == "D4"
    assert coords.from_notation(7, "D4") == (3, 3)
    assert coords.to_notation(7, (6, 0)) == "A1"
    assert coords.from_notation(7, "G7") == (0, 6)
    for row in range(7):
        for col in range(7):
            assert coords.from_notation(7, coords.to_notation(7, (row, col))) == (row, col)


@pytest.mark.parametrize("text", ["", "D", "4", "d4", "D0", "D8", "H1"])
def test_invalid_notation(text):
    with pytest.raises(ValueError):
        coords.from_notation(7, text, cols=7)


def test_notation_accepts_any_column_without_a_board_width():
    assert coords.from_notation(7, "H1") == (6, 7)


def test_player_one_frame_is_the_board():
    assert coords.to_local(1, 7, 7, (6, 3)) == (6, 3)
    assert coords.from_local(1, 7, 7, (6, 3)) == (6, 3)


def test_player_two_frame_is_rotated_180_degrees():
    # Player 2 starts at the top middle (D7) and must see itself at the bottom (D1).
    assert coords.to_local(2, 7, 7, (0, 3)) == (6, 3)
    assert coords.to_local(2, 7, 7, (6, 3)) == (0, 3)
    assert coords.to_local(2, 7, 7, (2, 5)) == (4, 1)
    # Converting back gives the original position.
    for pos in [(0, 3), (6, 3), (2, 5), (4, 1)]:
        assert coords.from_local(2, 7, 7, coords.to_local(2, 7, 7, pos)) == pos


def test_rotated_cells_match_rotated_positions():
    cells = tuple(tuple((r * 7 + c) % 3 == 0 for c in range(7)) for r in range(7))
    rotated = coords.rotate_cells(7, 7, cells)
    for r in range(7):
        for c in range(7):
            local = coords.to_local(2, 7, 7, (r, c))
            assert rotated[local[0]][local[1]] == cells[r][c]


def test_is_coordinate_rejects_other_values():
    assert coords.is_coordinate((1, 2))
    assert coords.is_coordinate([1, 2])
    assert not coords.is_coordinate((1, 2, 3))
    assert not coords.is_coordinate("D3")
    assert not coords.is_coordinate((1, "a"))
    assert not coords.is_coordinate((1, True))
    assert not coords.is_coordinate(None)


def test_describe_out_of_board_coordinates():
    assert coords.describe(7, 7, (0, 25)) == "Z7"
    assert coords.describe(7, 7, (6, 0)) == "A1"
    assert coords.describe(7, 7, (-4, 9)) == "J11"
    assert coords.describe(7, 7, (7, 0)) == "(7, 0)"
    assert coords.describe(7, 7, (3, -2)) == "(3, -2)"
    assert coords.describe(7, 7, "oops") == "('oops')"
    assert coords.describe(7, 7, None) is None
