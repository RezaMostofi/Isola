"""Public interface for agents.

A student writes a class ``MyAgent`` in ``agent.py``:

    from agent_api import Agent

    class MyAgent(Agent):
        def make_decision(self, state, action):
            move_to, remove = choose_a_turn(state)
            action.set(move_to, remove)

Rules are never enforced here: the environment validates every decision.
"""

from __future__ import annotations

import threading

from state import AgentState  # re-exported for type hints in agent files

__all__ = ["Agent", "Action", "AgentState"]


class Agent:
    """Base class of every agent."""

    def make_decision(self, state: AgentState, action: "Action") -> None:
        """Decide one turn.

        ``state`` is an independent, read-only :class:`AgentState` in the
        agent's own frame of reference.  ``action`` collects the decision.
        """
        raise NotImplementedError("MyAgent must implement make_decision(state, action)")


class Action:
    """Collector for the decision of one turn.

    Register a decision with ``action.set(move_to, remove)`` or by assigning
    ``action.move_to`` and ``action.remove``.  Coordinates are ``(row, col)``
    pairs in the local frame of ``state``.

    As soon as both parts are known the decision is sent to the environment,
    and every later change replaces it: the environment applies the **last**
    decision that reached it before the time limit or the return of
    ``make_decision``.
    """

    def __init__(self, on_submit=None):
        self._on_submit = on_submit
        self._lock = threading.Lock()
        self._seq = 0
        self._active = True
        self._move_to = None
        self._remove = None

    @property
    def move_to(self):
        return self._move_to

    @move_to.setter
    def move_to(self, value):
        self._move_to = value
        self._submit()

    @property
    def remove(self):
        return self._remove

    @remove.setter
    def remove(self, value):
        self._remove = value
        self._submit()

    def set(self, move_to=None, remove=None):
        """Set one or both parts of the decision.  ``None`` keeps the old value."""
        if move_to is not None:
            self._move_to = move_to
        if remove is not None:
            self._remove = remove
        self._submit()

    def is_complete(self):
        return self._move_to is not None and self._remove is not None

    def decision(self):
        return (self._move_to, self._remove)

    def deactivate(self):
        """Stop accepting decisions (called by the environment after the turn)."""
        with self._lock:
            self._active = False

    def _submit(self):
        if self._move_to is None or self._remove is None:
            return
        with self._lock:
            if not self._active or self._on_submit is None:
                return
            self._seq += 1
            seq = self._seq
            move_to, remove = self._move_to, self._remove
        self._on_submit(seq, move_to, remove)

    def __repr__(self):
        return f"Action(move_to={self._move_to!r}, remove={self._remove!r})"
