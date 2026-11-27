import time

from agent_api import Agent


class LoopAgent(Agent):
    """Never answers: an infinite loop that must really be stopped."""

    def make_decision(self, state, action):
        while True:
            pass


class SleepAgent(Agent):
    """Answers, but only after a long sleep."""

    def make_decision(self, state, action):
        time.sleep(30)
        action.set(*state.legal_actions()[0])


class SlowThenDecideAgent(Agent):
    """Sleeps for a while, then plays a legal turn."""

    def make_decision(self, state, action):
        time.sleep(0.4)
        action.set(*state.legal_actions()[0])


class ChangingAgent(Agent):
    """Registers a decision, then replaces it after a short delay."""

    def make_decision(self, state, action):
        actions = state.legal_actions()
        action.set(actions[0][0], actions[0][1])
        time.sleep(0.4)
        action.set(actions[-1][0], actions[-1][1])


class DecidingLoopAgent(Agent):
    """Registers a decision and then loops forever without returning."""

    def make_decision(self, state, action):
        action.set(*state.legal_actions()[-1])
        while True:
            pass


class LoopOnceAgent(Agent):
    """Loops forever on its first turn only; answers normally afterwards."""

    def make_decision(self, state, action):
        if state.turn_count == 1:
            while True:
                pass
        action.set(*state.legal_actions()[0])


class EchoAgent(Agent):
    """Returns the state it received as a dictionary (for inspection)."""

    def make_decision(self, state, action):
        return {"echo": state.to_dict(), "player": state.player_number}


class ErrorThenDecideAgent(Agent):
    """Raises on its first turn, plays on later turns."""

    def make_decision(self, state, action):
        if state.turn_count == 1:
            raise ValueError("boom")
        action.set(*state.legal_actions()[0])


class ErrorAgent(Agent):
    def make_decision(self, state, action):
        raise ValueError("boom")


class CrashAgent(Agent):
    def make_decision(self, state, action):
        import os

        os._exit(3)


class ExitAgent(Agent):
    def make_decision(self, state, action):
        import sys

        sys.exit(5)


class InvalidAgent(Agent):
    """Plays a destination outside the board."""

    def make_decision(self, state, action):
        action.set((25, 0), (0, 0))


class IncompleteAgent(Agent):
    """Gives only the destination."""

    def make_decision(self, state, action):
        action.move_to = state.legal_moves()[0]


class NothingAgent(Agent):
    """Returns without any decision."""

    def make_decision(self, state, action):
        return None


class ReturnAgent(Agent):
    """Uses the return value instead of action.set()."""

    def make_decision(self, state, action):
        return state.legal_actions()[0]


class PartialThenBrokenAgent(Agent):
    """Legal move with an illegal removal: the whole turn must be rejected."""

    def make_decision(self, state, action):
        move_to = state.legal_moves()[0]
        action.set(move_to, state.opp_pos)


class UnpicklableAgent(Agent):
    def make_decision(self, state, action):
        action.set(lambda: None, (0, 0))


class PrintingAgent(Agent):
    def make_decision(self, state, action):
        print("hello from an agent")
        action.set(*state.legal_actions()[0])


class FirstActionAgent(Agent):
    def make_decision(self, state, action):
        action.set(*state.legal_actions()[0])


class LastActionAgent(Agent):
    def make_decision(self, state, action):
        action.set(*state.legal_actions()[-1])
