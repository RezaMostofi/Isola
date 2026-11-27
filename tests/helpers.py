"""Shared test doubles."""

from agent_runner import KIND_ABORTED, KIND_DECISION, DecisionOutcome

KINDS = {"timeout", "error", "crashed"}


class FakeRunner:
    """Plays queued outcomes; decisions are in the runner player's local frame.

    An exhausted script aborts the match, so a test only needs the turns it
    cares about (``fill(n)`` fills the other player's turns).
    """

    def __init__(self, player, script):
        self.player = player
        self.script = list(script)
        self.requests = []
        self.closed = False
        self.name = f"Fake{player}"

    def decide(self, agent_state, time_limit, on_tick=None):
        self.requests.append(agent_state)
        if not self.script:
            return DecisionOutcome(KIND_ABORTED, decision_time=0.0)
        item = self.script.pop(0)
        if isinstance(item, DecisionOutcome):
            return item
        if isinstance(item, str) and item in KINDS:  # an outcome without a decision
            return DecisionOutcome(item, decision_time=0.05)
        return DecisionOutcome(KIND_DECISION, decision=item, decision_time=0.05)

    def close(self):
        self.closed = True


def decision(move, remove):
    return {"move_to": move, "remove": remove}


def fill(count):
    return ["D4"] * count
