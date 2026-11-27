from agent_api import Agent


class MyAgent(Agent):
    def __init__(self):
        raise RuntimeError("constructor failure")

    def make_decision(self, state, action):
        pass
