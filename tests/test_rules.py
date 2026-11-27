import pickle

import pytest

import coords
import rules
from state import AgentState, GameState


def cells_of(rows, cols, removed=()):
    grid = [[True] * cols for _ in range(rows)]
    for r, c in removed:
        grid[r][c] = False
    return tuple(tuple(row) for row in grid)


def state(removed=(), p1=(6, 3), p2=(0, 3), turn=1):
    return GameState(
        rows=7, cols=7, cells=cells_of(7, 7, removed), p1=p1, p2=p2, turn=turn
    )


# ---------------------------------------------------------------- legal moves
def test_initial_position_of_a_7x7_board():
    game = GameState.initial(7, 7)
    assert (game.p1, game.p2) == ((6, 3), (0, 3))
    assert game.turn == 1
    assert all(all(row) for row in game.cells)
    assert coords.to_notation(7, game.p1) == "D1"
    assert coords.to_notation(7, game.p2) == "D7"


def test_initial_position_of_other_board_sizes():
    game = GameState.initial(8, 6)
    assert (game.p1, game.p2) == ((7, 3), (0, 3))


def test_moves_include_diagonals_and_skip_removed_or_occupied_cells():
    game = state(removed=[(4, 4)], p1=(5, 3), p2=(3, 3))
    moves = set(game.legal_moves(1))
    assert moves == {(4, 2), (4, 3), (5, 2), (5, 4), (6, 2), (6, 3), (6, 4)}


def test_corner_has_only_three_moves():
    game = state(p1=(6, 0))
    assert set(game.legal_moves(1)) == {(5, 0), (5, 1), (6, 1)}


def test_trapped_player_has_no_move():
    game = state(removed=[(5, 0), (5, 1), (6, 1)], p1=(6, 0))
    assert game.legal_moves(1) == []
    assert not game.has_any_move(1)


def test_legal_removals_exclude_pawns_and_removed_cells():
    game = state(removed=[(0, 0)], p1=(6, 3), p2=(0, 3))
    removals = set(game.legal_removals())
    assert len(removals) == 46
    assert (0, 0) not in removals
    assert (6, 3) not in removals
    assert (0, 3) not in removals


# --------------------------------------------------------------- validation
def check(state, player, move_to, remove):
    return rules.validate(
        state.rows, state.cols, state.cells, state.pos(player), state.pos(3 - player), move_to, remove
    )


def test_valid_decision():
    ok, code, _ = check(state(), 1, (5, 3), (0, 0))
    assert (ok, code) == (True, None)


def test_vacated_cell_can_be_removed_but_destination_cannot():
    game = state()
    assert check(game, 1, (5, 3), (6, 3))[0] is True
    assert check(game, 1, (5, 3), (5, 3))[1] == rules.REMOVAL_OCCUPIED


@pytest.mark.parametrize(
    "move_to, remove, code",
    [
        (("D3"), (0, 0), rules.MALFORMED_ACTION),
        ((1, 2, 3), (0, 0), rules.MALFORMED_ACTION),
        ((-1, 0), (0, 0), rules.MOVE_OUT_OF_BOUNDS),
        ((7, 3), (0, 0), rules.MOVE_OUT_OF_BOUNDS),
        ((0, 3), (1, 1), rules.DESTINATION_OCCUPIED),
        ((5, 3), (5, 3), rules.REMOVAL_OCCUPIED),
        ((4, 3), (0, 0), rules.MOVE_NOT_ADJACENT),
        ((6, 3), (0, 0), rules.MOVE_NOT_ADJACENT),
        ((5, 3), (7, 0), rules.REMOVAL_OUT_OF_BOUNDS),
        ((5, 3), (0, 0), rules.CELL_ALREADY_REMOVED),
        ((3, 3), (1, 1), rules.MOVE_NOT_ADJACENT),
    ],
)
def test_error_codes(move_to, remove, code):
    game = state(removed=[(0, 0), (5, 4)], p1=(6, 3))
    ok, found, message = check(game, 1, move_to, remove)
    assert (ok, found) == (False, code)
    assert isinstance(message, str) and message
    assert code in rules.ERROR_CODES


def test_removed_destination_is_reported_as_destination_removed():
    game = state(removed=[(5, 3)])
    assert check(game, 1, (5, 3), (0, 0))[1] == rules.DESTINATION_REMOVED


def test_every_error_code_has_a_description():
    assert set(rules.ERROR_DESCRIPTIONS) == set(rules.ERROR_CODES)
    assert len(set(rules.ERROR_CODES)) == len(rules.ERROR_CODES)


def test_validation_order_is_fixed():
    # Out of bounds destination wins over a removal that is already gone.
    game = state(removed=[(0, 0)])
    assert check(game, 1, (-1, 0), (0, 0))[1] == rules.MOVE_OUT_OF_BOUNDS
    # Destination errors are reported before removal errors.
    assert check(game, 1, (4, 3), (0, 0))[1] == rules.MOVE_NOT_ADJACENT
    assert check(game, 1, (0, 3), (5, 3))[1] == rules.DESTINATION_OCCUPIED


def test_parse_decision_shapes():
    assert rules.parse_decision({"move_to": (1, 2), "remove": (3, 4)}) == ((1, 2), (3, 4))
    assert rules.parse_decision([(1, 2), (3, 4)]) == ((1, 2), (3, 4))
    assert rules.parse_decision({"remove": (3, 4)}) == (None, (3, 4))
    assert rules.parse_decision(None) is None
    assert rules.parse_decision("D3") is None
    assert rules.parse_decision((1, 2, 3)) is None


# ------------------------------------------------------------------- apply
def test_apply_turn_moves_pawn_removes_cell_and_switches_turn():
    game = state()
    after = rules.apply_turn(game, (5, 3), (6, 6))
    assert after.p1 == (5, 3)
    assert after.p2 == (0, 3)
    assert after.turn == 2
    assert not after.cells[6][6]
    assert sum(sum(row) for row in after.cells) == 48


def test_apply_turn_for_player_two():
    game = state(turn=2)
    after = rules.apply_turn(game, (1, 3), (6, 6))
    assert (after.p1, after.p2, after.turn) == ((6, 3), (1, 3), 1)


def test_apply_turn_does_not_change_the_previous_state():
    game = state()
    before = (game.cells, game.p1, game.turn)
    rules.apply_turn(game, (5, 3), (6, 6))
    assert (game.cells, game.p1, game.turn) == before


def test_game_state_is_immutable_and_picklable():
    game = GameState.initial(7, 7)
    clone = pickle.loads(pickle.dumps(game))
    assert clone == game
    with pytest.raises(AttributeError):
        game.turn = 2


# ---------------------------------------------------------- agent snapshot
def test_snapshot_for_player_one_keeps_the_board():
    game = state(removed=[(2, 2)], turn=1)
    view = game.snapshot_for(1, turn_count=5)
    assert isinstance(view, AgentState)
    assert (view.my_pos, view.opp_pos) == ((6, 3), (0, 3))
    assert view.cells == game.cells
    assert (view.player_number, view.turn_player, view.turn_count) == (1, 1, 5)


def test_snapshot_for_player_two_is_rotated():
    game = state(removed=[(2, 5)], turn=2)
    view = game.snapshot_for(2, turn_count=1)
    assert view.player_number == 2
    # Player 2's pawn (D7) appears at the bottom in its own frame.
    assert view.my_pos == (6, 3)
    # Player 1's pawn (D1) appears at the top.
    assert view.opp_pos == (0, 3)
    assert view.cells[2][5] is True
    assert view.cells[4][1] is False
    # Converting a local position back gives the real position.
    assert coords.from_local(2, 7, 7, view.my_pos) == (0, 3)


def test_agent_cannot_change_the_real_state_through_the_snapshot():
    game = state()
    view = game.snapshot_for(1, 1)
    with pytest.raises((TypeError, AttributeError)):
        view.cells[0][0] = False
    with pytest.raises(AttributeError):
        view.my_pos = (0, 0)
    assert all(all(row) for row in game.cells) and game.p1 == (6, 3)


def test_agent_state_is_picklable():
    view = GameState.initial(7, 7).snapshot_for(2, 3)
    clone = pickle.loads(pickle.dumps(view))
    assert clone == view


def test_agent_state_helpers_in_local_frame():
    game = state(removed=[(5, 3)], turn=2)
    view = game.snapshot_for(2, 1)
    # The removed cell (D2 on the board) is D6 in player 2's frame.
    assert view.is_present(1, 3) is False
    assert view.is_present(4, 3) is True
    assert set(view.legal_moves()) == {coords.to_local(2, 7, 7, m) for m in game.legal_moves(2)}
    assert set(view.legal_removals()) == {coords.to_local(2, 7, 7, c) for c in game.legal_removals()}


def test_agent_state_simulate_applies_a_turn():
    game = state()
    view = game.snapshot_for(1, 1)
    after = view.simulate((5, 3), (6, 6))
    assert after is not None
    assert after.my_pos == (5, 3)
    assert after.turn_player == 2
    assert after.turn_count == 2
    assert not after.cells[6][6]
    assert all(all(row) for row in view.cells)
    assert view.simulate((4, 3), (6, 6)) is None
    assert view.simulate((5, 3), (0, 3)) is None


def test_agent_state_simulate_follows_the_game_rules():
    game = state()
    view = game.snapshot_for(1, 1)
    after = view.simulate((5, 3), (6, 6))
    real = rules.apply_turn(game, (5, 3), (6, 6))
    assert after.cells == real.cells
    assert after.legal_moves() == real.legal_moves(2)
    assert after.legal_moves(1) == real.legal_moves(1)


def test_agent_state_can_expand_either_side():
    game = state(turn=2)
    view = game.snapshot_for(2, 1)
    assert set(view.legal_moves()) == {coords.to_local(2, 7, 7, m) for m in game.legal_moves(2)}
    mine = set(view.legal_moves(2))
    theirs = set(view.legal_moves(1))
    assert mine & theirs == set()
    assert len(mine) == len(game.legal_moves(2))
    assert len(theirs) == len(game.legal_moves(1))


def test_agent_state_opponent_moves_after_our_move():
    # After our move the opponent is to move, so its moves are the default.
    view = state().snapshot_for(1, 1)
    after = view.simulate((5, 3), (6, 6))
    assert after.legal_moves() == after.legal_moves(2)


def test_legal_actions_exclude_the_destination_cell():
    game = state()
    actions = game.legal_actions()
    # Player 1 starts on the bottom row: 5 destinations, each with 46 removable cells.
    assert len(actions) == 5 * 46
    assert all(ok for ok, _, _ in (rules.validate(7, 7, game.cells, game.p1, game.p2, m, c) for m, c in actions))
    assert all(c != m for m, c in actions)
    # The same set is seen by the agent in its own frame.
    assert set(game.snapshot_for(1, 1).legal_actions()) == set(actions)
    player2 = game.with_turn(2)
    assert set(player2.snapshot_for(2, 1).legal_actions()) == {
        (coords.to_local(2, 7, 7, m), coords.to_local(2, 7, 7, c)) for m, c in player2.legal_actions()
    }


def test_minimax_style_walk_over_two_plies():
    view = GameState.initial(7, 7).snapshot_for(1, 1)
    nodes = 0
    for move, remove in view.legal_actions()[:120]:
        nxt = view.simulate(move, remove)
        assert nxt is not None
        for move2, remove2 in nxt.legal_actions()[:100]:
            assert nxt.simulate(move2, remove2) is not None
            nodes += 1
    assert nodes == 120 * 100
