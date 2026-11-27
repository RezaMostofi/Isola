"""Student agent file.  Replace the body of MyAgent with your own logic.

Keep the class name MyAgent.  You do not need to touch any other file.

    from agent_api import Agent

    class MyAgent(Agent):
        def make_decision(self, state, action):
            ...

Quick reference (see docs/agent-guide.md for the full contract):

* ``state`` is a read-only AgentState in YOUR frame of reference: your pawn
  (``state.my_pos``) is always at the bottom of the board, even when you are
  player 2.  The environment converts your coordinates back.
* Coordinates are ``(row, col)`` with row 0 at the top of your view.
* Register your turn with ``action.set(move_to, remove)`` where ``move_to``
  is one of the 8 neighbouring cells and ``remove`` is any existing cell
  without a pawn.  You may call it again to replace your decision; the last
  decision before the time limit is used.
* Helpers: ``state.legal_actions()`` gives every legal ``(move_to, remove)``
  pair, ``state.legal_moves()`` and ``state.legal_removals()`` the parts, and
  ``state.simulate(move_to, remove)`` applies a turn on a copy.
"""

from agent_api import Agent, AgentState, Action

class MyAgent(Agent):
    def make_decision(self, state: AgentState, action: Action):
        # Placeholder: play the first legal turn.  Replace this with your AI.
        actions = state.legal_actions()
        if actions:
            move_to, remove = actions[0]
            action.set(move_to, remove)
