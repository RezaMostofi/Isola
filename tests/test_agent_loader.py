import os

import pytest

from agent_api import Agent
from agent_loader import AgentLoadError, AgentSpec, load_agent, load_agent_class


# ----------------------------------------------------------------- loader
def test_parse_spec_path_and_class():
    spec = AgentSpec.parse("agent.py:MyAgent")
    assert os.path.isabs(spec.path) and spec.path.endswith("agent.py")
    assert spec.class_name == "MyAgent"
    assert spec.label == "agent.py:MyAgent"


def test_parse_spec_defaults_to_my_agent():
    spec = AgentSpec.parse("greedy_agent.py")
    assert (os.path.basename(spec.path), spec.class_name) == ("greedy_agent.py", "MyAgent")


def test_parse_spec_keeps_windows_drive_letters():
    spec = AgentSpec.parse(r"C:\some\dir\agent.py")
    assert os.path.basename(spec.path) == "agent.py"
    assert spec.class_name == "MyAgent"


def test_parse_spec_with_absolute_path_and_class():
    spec = AgentSpec.parse(r"C:\some\dir\agent.py:Custom")
    assert (os.path.basename(spec.path), spec.class_name) == ("agent.py", "Custom")


def test_relative_paths_are_resolved_from_the_project_root():
    spec = AgentSpec.parse("tests/fixtures/agents.py:LoopAgent")
    assert os.path.isabs(spec.path) and spec.path.endswith(os.path.join("tests", "fixtures", "agents.py"))


def test_load_the_default_agents():
    my_cls = load_agent_class(AgentSpec.parse("agent.py:MyAgent"))
    assert issubclass(my_cls, Agent)
    assert my_cls.__name__ == "MyAgent"
    greedy = load_agent(AgentSpec.parse("greedy_agent.py:GreedyAgent"))
    assert issubclass(type(greedy), Agent)
    assert type(greedy).__name__ == "GreedyAgent"


def test_missing_file_is_reported():
    with pytest.raises(AgentLoadError, match="not found"):
        load_agent_class(AgentSpec.parse("no_such_agent.py:MyAgent"))


def test_non_python_file_is_reported():
    with pytest.raises(AgentLoadError, match="Python"):
        load_agent_class(AgentSpec.parse("README.md"))


def test_missing_class_is_reported():
    with pytest.raises(AgentLoadError, match="NoSuchClass"):
        load_agent_class(AgentSpec.parse("greedy_agent.py:NoSuchClass"))


def test_class_without_make_decision_is_reported():
    with pytest.raises(AgentLoadError, match="make_decision"):
        load_agent_class(AgentSpec.parse("agent_loader.py:AgentSpec"))


def test_broken_import_is_reported_not_raised():
    with pytest.raises(AgentLoadError, match="ZeroDivisionError"):
        load_agent_class(AgentSpec.parse("tests/fixtures/broken_import_agent.py:MyAgent"))


def test_system_exit_while_importing_is_reported():
    with pytest.raises(AgentLoadError, match="sys.exit"):
        load_agent_class(AgentSpec.parse("tests/fixtures/exiting_agent.py:MyAgent"))


def test_failing_constructor_is_reported():
    with pytest.raises(AgentLoadError, match="Could not create an instance"):
        load_agent(AgentSpec.parse("tests/fixtures/bad_constructor_agent.py:MyAgent"))


def test_agent_file_can_import_a_helper_next_to_it():
    agent = load_agent(AgentSpec.parse("tests/fixtures/with_helper_agent.py:HelperAgent"))
    assert agent.helper_value() == 42


def test_several_classes_can_live_in_one_file():
    for name in ("LoopAgent", "ErrorAgent", "InvalidAgent"):
        assert load_agent_class(AgentSpec.parse(f"tests/fixtures/agents.py:{name}")).__name__ == name


def test_empty_path_is_reported():
    with pytest.raises(AgentLoadError, match="empty"):
        AgentSpec.parse("   ")
