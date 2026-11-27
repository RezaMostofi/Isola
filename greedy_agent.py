"""A simple, deterministic agent used to test the environment.

GreedyAgent plays the turn that looks best right now: after the turn it
wants as many moves as possible for itself and as few as possible for the
opponent.  It has no lookahead and no randomness, and it uses only the
public agent interface.
"""

from agent_api import Agent


class GreedyAgent(Agent):
    def make_decision(self, state, action):
        best = None
        best_key = None
        for move_to, remove in state.legal_actions():
            after = state.simulate(move_to, remove)
            key = self.evaluate(state, after)
            if best_key is None or key > best_key:
                best, best_key = (move_to, remove), key
        if best is None:
            return None
        action.set(best[0], best[1])

    def evaluate(self, state, after):
        """Higher is better: (my moves - opponent moves, my moves)."""
        my_moves = len(after.legal_moves(state.player_number))
        opponent_moves = len(after.legal_moves())
        return (my_moves - opponent_moves, my_moves)
