import pytest

import coords
from agent_api import Action, Agent, AgentState
from greedy_agent import GreedyAgent
from rules import validate
from state import GameState


def collected():
    calls = []
    action = Action(on_submit=lambda seq, move, remove: calls.append((seq, move, remove)))
    return action, calls


# ------------------------------------------------------------------ Action
def test_action_set_sends_a_complete_decision_once():
    action, calls = collected()
    action.set((1, 2), (3, 4))
    assert calls == [(1, (1, 2), (3, 4))]
    assert action.is_complete()
    assert action.decision() == ((1, 2), (3, 4))


def test_action_attribute_assignment_waits_for_both_parts():
    action, calls = collected()
    action.move_to = (1, 2)
    assert calls == []
    action.remove = (3, 4)
    assert calls == [(1, (1, 2), (3, 4))]


def test_action_set_with_one_argument_keeps_the_other():
    action, calls = collected()
    action.set(remove=(3, 4))
    action.set(move_to=(1, 2))
    assert calls == [(1, (1, 2), (3, 4))]


def test_later_changes_replace_the_decision():
    action, calls = collected()
    action.set((1, 2), (3, 4))
    action.set((5, 6), (7, 8))
    action.remove = (9, 9)
    assert calls == [(1, (1, 2), (3, 4)), (2, (5, 6), (7, 8)), (3, (5, 6), (9, 9))]


def test_action_can_be_used_without_a_collector():
    action = Action()
    action.set((1, 2), (3, 4))
    assert action.decision() == ((1, 2), (3, 4))


def test_deactivated_action_ignores_changes():
    action, calls = collected()
    action.set((1, 2), (3, 4))
    action.deactivate()
    action.set((5, 6), (7, 8))
    assert len(calls) == 1


def test_incomplete_decision_is_never_submitted():
    action, calls = collected()
    action.set(move_to=(1, 2))
    assert calls == []
    assert not action.is_complete()


def test_base_agent_is_abstract():
    with pytest.raises(NotImplementedError):
        Agent().make_decision(None, Action())


def test_agent_state_is_reexported():
    import state

    assert AgentState is state.AgentState


# ------------------------------------------------------------ greedy agent
def decide(agent, game, player):
    """Run the agent as ``player`` to move; returns its decision in local coordinates."""
    action = Action()
    agent.make_decision(game.with_turn(player).snapshot_for(player, 1), action)
    return action.decision()


def decide_on_board(agent, game, player):
    move_to, remove = decide(agent, game, player)
    return coords.from_local(player, game.rows, game.cols, move_to), coords.from_local(player, game.rows, game.cols, remove)


@pytest.mark.parametrize("rows, cols", [(7, 7), (6, 6), (8, 5), (2, 2)])
def test_greedy_agent_returns_a_legal_decision(rows, cols):
    agent = GreedyAgent()
    game = GameState.initial(rows, cols)
    for player in (1, 2):
        move_to, remove = decide_on_board(agent, game, player)
        ok, code, _ = validate(game.rows, game.cols, game.cells, game.pos(player), game.pos(3 - player), move_to, remove)
        assert (ok, code) == (True, None)


def test_greedy_agent_plays_whole_games_that_end():
    import rules

    agent = GreedyAgent()
    game = GameState.initial(7, 7)
    turns = 0
    while game.has_any_move() and turns < 300:
        player = game.turn
        move_to, remove = decide_on_board(agent, game, player)
        assert validate(game.rows, game.cols, game.cells, game.pos(player), game.pos(3 - player), move_to, remove)[0]
        game = rules.apply_turn(game, move_to, remove)
        turns += 1
    assert not game.has_any_move()
    assert turns > 5


def test_greedy_agent_removes_a_cell_next_to_the_opponent():
    game = GameState.initial(7, 7)
    move_to, remove = decide_on_board(GreedyAgent(), game, 1)
    assert max(abs(remove[0] - game.p2[0]), abs(remove[1] - game.p2[1])) == 1
    assert remove not in (game.p1, game.p2, move_to)


def test_greedy_evaluation_prefers_fewer_opponent_moves():
    state = GameState.initial(7, 7).snapshot_for(1, 1)
    squeezing = state.simulate((5, 3), (1, 3))
    far_away = state.simulate((5, 3), (6, 6))
    assert len(squeezing.legal_moves()) == 4
    assert len(far_away.legal_moves()) == 5
    assert GreedyAgent().evaluate(state, squeezing) > GreedyAgent().evaluate(state, far_away)


def test_greedy_agent_is_deterministic():
    game = GameState.initial(7, 7)
    assert decide(GreedyAgent(), game, 1) == decide(GreedyAgent(), game, 1)


def test_greedy_agent_sees_the_same_game_from_either_side():
    # Player 2 to move on the real board sees exactly the view player 1 had,
    # so it picks the same decision in its own local coordinates.
    game = GameState.initial(7, 7)
    assert decide(GreedyAgent(), game, 2) == decide(GreedyAgent(), game, 1)
