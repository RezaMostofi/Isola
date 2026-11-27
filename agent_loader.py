"""Loading an agent class from a file path.

Agents are addressed as ``PATH[:CLASS]``, for example ``agent.py:MyAgent``.
When no class name is given, ``MyAgent`` is used.
"""

from __future__ import annotations

import inspect
import os
import sys
import traceback
from dataclasses import dataclass
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
DEFAULT_CLASS_NAME = "MyAgent"


class AgentLoadError(Exception):
    """An agent file or class could not be loaded."""


@dataclass(frozen=True)
class AgentSpec:
    """Where an agent class lives: an absolute file path and a class name."""

    path: str
    class_name: str

    @classmethod
    def parse(cls, text, base_dir=PROJECT_ROOT) -> "AgentSpec":
        text = str(text).strip()
        head, sep, tail = text.rpartition(":")
        if sep and head and tail.isidentifier():
            path_part, class_name = head, tail
        else:
            path_part, class_name = text, DEFAULT_CLASS_NAME
        if not path_part:
            raise AgentLoadError("Agent path is empty.")
        path = Path(path_part)
        if not path.is_absolute():
            path = Path(base_dir) / path
        return cls(path=str(path), class_name=class_name)

    @property
    def filename(self) -> str:
        return os.path.basename(self.path)

    @property
    def label(self) -> str:
        return f"{self.filename}:{self.class_name}"


def load_agent_class(spec: AgentSpec) -> type:
    """Import the agent file and return the requested class."""
    path = spec.path
    if not os.path.isfile(path):
        raise AgentLoadError(f"Agent file not found: '{path}'")
    if not path.endswith(".py"):
        raise AgentLoadError(f"Agent file must be a Python (.py) file: '{path}'")
    if not spec.class_name.isidentifier():
        raise AgentLoadError(f"Invalid agent class name: '{spec.class_name}'")

    import importlib.util

    agent_dir = os.path.dirname(path)
    if agent_dir and agent_dir not in sys.path:
        sys.path.insert(0, agent_dir)
    module_name = "isola_agent_" + "".join(ch if ch.isalnum() else "_" for ch in Path(path).stem)
    try:
        import_spec = importlib.util.spec_from_file_location(module_name, path)
        if import_spec is None or import_spec.loader is None:
            raise AgentLoadError(f"Could not read agent file: '{path}'")
        module = importlib.util.module_from_spec(import_spec)
        sys.modules[module_name] = module
        import_spec.loader.exec_module(module)
    except SystemExit as exc:
        raise AgentLoadError(f"Agent file '{path}' called sys.exit() while being imported (code {exc.code}).") from None
    except AgentLoadError:
        raise
    except BaseException:
        raise AgentLoadError(f"Error while importing agent file '{path}':\n{traceback.format_exc(limit=-3)}") from None

    cls = getattr(module, spec.class_name, None)
    if not inspect.isclass(cls):
        raise AgentLoadError(f"Class '{spec.class_name}' was not found in agent file '{path}'.")
    if not callable(getattr(cls, "make_decision", None)):
        raise AgentLoadError(f"Class '{spec.label}' does not define a make_decision(state, action) method.")
    return cls


def load_agent(spec: AgentSpec):
    """Load the agent class and create one instance of it."""
    cls = load_agent_class(spec)
    try:
        return cls()
    except AgentLoadError:
        raise
    except BaseException:
        raise AgentLoadError(f"Could not create an instance of '{spec.label}':\n{traceback.format_exc(limit=-3)}") from None
