from agent_api import Agent

import helper_module


class HelperAgent(Agent):
    def helper_value(self):
        return helper_module.HELPER_VALUE

    def make_decision(self, state, action):
        action.set(*state.legal_actions()[0])
