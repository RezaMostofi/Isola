import copy
import json
import os
import subprocess
import sys

import pytest

import replay as replay_mod
from agent_runner import KIND_TIMEOUT
from helpers import FakeRunner, decision, fill
from match import Match, MatchConfig, board_dict, initial_state_dict
from recorder import RecordWriter
from replay import RecordError, ReplayNavigator, load_record
from state import GameState

AGENTS = {1: {"file": "agent.py", "class": "MyAgent"}, 2: {"file": "greedy_agent.py", "class": "GreedyAgent"}}


def write_record(folder, name="rec.json", **overrides):
    """Play a match with fake runners and return (path, match)."""
    config = overrides.pop("config", None) or MatchConfig(max_no_progress=20)
    script1 = overrides.pop("script1", [decision((5, 3), (6, 0)), "D4", KIND_TIMEOUT, decision((4, 3), (6, 1))])
    script2 = overrides.pop("script2", [decision((5, 3), (0, 0)), decision((4, 3), (0, 2)), decision((3, 3), (0, 3))])
    state = GameState.initial(config.rows, config.cols)
    writer = RecordWriter(
        os.path.join(str(folder), name),
        {"rows": config.rows, "cols": config.cols, "time_limit": config.time_limit},
        AGENTS,
        initial_state_dict(state),
    )
    assert writer.start()
    match = Match(config, {1: FakeRunner(1, script1), 2: FakeRunner(2, script2)}, writer)
    match.run()
    return writer.path, match


def read(path):
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def dump(data, path):
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(data, handle)


# ------------------------------------------------------------------ loading
def test_complete_record_loads(tmp_path):
    path, _ = write_record(tmp_path)
    data = load_record(path)
    assert data["format_version"] == 1
    assert len(data["events"]) == 7
    assert data["result"] == {"winner": 0, "loser": 0, "reason": "aborted", "turns": 7}


def test_missing_file_is_a_record_error(tmp_path):
    with pytest.raises(RecordError, match="not found"):
        load_record(tmp_path / "nope.json")


def test_truncated_json_is_a_record_error(tmp_path):
    path, _ = write_record(tmp_path)
    text = open(path, encoding="utf-8").read()
    open(path, "w", encoding="utf-8").write(text[: len(text) // 2])
    with pytest.raises(RecordError, match="not valid JSON"):
        load_record(path)


def test_garbage_file_is_a_record_error(tmp_path):
    path = tmp_path / "bad.json"
    path.write_text("hello", encoding="utf-8")
    with pytest.raises(RecordError):
        load_record(path)


def test_wrong_version_is_a_record_error(tmp_path):
    path, _ = write_record(tmp_path)
    data = read(path)
    data["format_version"] = 99
    dump(data, path)
    with pytest.raises(RecordError, match="format version 99"):
        load_record(path)


def test_missing_parts_are_record_errors(tmp_path):
    path = tmp_path / "rec.json"
    dump([1, 2, 3], path)
    with pytest.raises(RecordError, match="top level"):
        load_record(path)
    dump({"format_version": 1, "settings": {}}, path)
    with pytest.raises(RecordError, match="'initial_state' is missing"):
        load_record(path)
    dump({"format_version": 1, "settings": {}, "initial_state": {}, "events": "x"}, path)
    with pytest.raises(RecordError, match="'events' is not a list"):
        load_record(path)


def test_bad_initial_position_is_a_record_error(tmp_path):
    path, _ = write_record(tmp_path)
    data = read(path)
    data["initial_state"]["p1"] = "Z9"
    dump(data, path)
    with pytest.raises(RecordError, match="starting cell"):
        load_record(path)


def test_record_without_optional_parts_still_loads(tmp_path):
    path, _ = write_record(tmp_path)
    data = read(path)
    for key in ("agents", "stats", "started_at", "finished_at"):
        data.pop(key)
    dump(data, path)
    assert ReplayNavigator(path).total == 7


# ---------------------------------------------------------------- rebuilding
def test_replay_rebuilds_every_position(tmp_path):
    path, match = write_record(tmp_path)
    nav = ReplayNavigator(path)
    assert nav.total == 7
    assert len(nav.steps) == 8
    assert nav.step(0).state == GameState.initial(7, 7) and nav.step(0).event is None
    assert nav.step(0).title() == "Initial position"
    assert nav is not match
    # compare each rebuilt board with the board of the match after that turn
    boards = [board_dict(s.state) for s in nav.steps]
    assert boards[1]["p1"] == "D2" and boards[1]["removed"] == ["A1"]
    assert boards[2]["p2"] == "D6" and boards[2]["removed"] == ["A1", "G1"]
    assert boards[3] == boards[2]  # invalid move: nothing changed
    assert boards[4]["p2"] == "D5" and boards[4]["removed"] == ["A1", "E1", "G1"]
    assert boards[5] == boards[4]  # timeout: nothing changed
    assert boards[5]["p2"] == "D5" and boards[5]["removed"] == ["A1", "E1", "G1"]
    assert boards[6]["p2"] == "D4" and boards[6]["removed"] == ["A1", "D1", "E1", "G1"]
    assert boards[7]["p1"] == "D3" and boards[7]["removed"] == ["A1", "B1", "D1", "E1", "G1"]
    assert nav.steps[-1].state.finished and nav.steps[-1].state.winner == 0


def test_turn_player_of_each_position(tmp_path):
    path, match = write_record(tmp_path)
    nav = ReplayNavigator(path)
    assert [s.state.turn for s in nav.steps] == [1, 2, 1, 2, 1, 2, 1, 2]
    assert nav.steps[-1].state.finished  # the aborted turn is not an event, but the match is over


def test_event_text_of_each_step(tmp_path):
    path, _ = write_record(tmp_path)
    nav = ReplayNavigator(path)
    assert nav.step(1).event.format() == "#1 P1: D1 -> D2 | Remove: A1"
    assert nav.step(2).event.format() == "#2 P2: D7 -> D6 | Remove: G1"
    assert nav.step(3).event.type == "invalid_move" and nav.step(3).event.error["code"] == "malformed_action"
    assert nav.step(3).event.raw_decision == "D4"
    assert nav.step(3).event.state_before == board_dict(nav.step(3 - 1).state)
    assert nav.step(4).event.format() == "#4 P2: D6 -> D5 | Remove: E1"
    assert nav.step(5).event.type == "timeout"
    nav.go_to(5)
    assert nav.history_lines() == [
        "#1 P1: D1 -> D2 | Remove: A1",
        "#2 P2: D7 -> D6 | Remove: G1",
        "#3 P1: Invalid: malformed_action",
        "#4 P2: D6 -> D5 | Remove: E1",
        "#5 P1: Timeout (no decision within 3 s)",
    ]
    assert nav.history_lines(2) == nav.history_lines()[:2]


def test_invalid_move_is_inspectable(tmp_path):
    path, _ = write_record(tmp_path, script1=[decision((5, 3), (0, 3))], script2=fill(1))
    nav = ReplayNavigator(path)
    event = nav.go_to(1).event
    assert event.type == "invalid_move"
    assert event.error == {"code": "removal_occupied", "message": "Cell to remove (0, 3) is occupied by a pawn."}
    assert event.to == "D2" and event.remove == "D7"
    assert event.state_before == {"p1": "D1", "p2": "D7", "removed": []}
    assert nav.step(1).state == nav.step(0).state.with_turn(2)


def test_recorded_p2_moves_are_rebuilt_in_the_board_frame(tmp_path):
    path, _ = write_record(tmp_path)
    nav = ReplayNavigator(path)
    assert nav.step(2).state.p2 == (1, 3)  # "D6"
    assert nav.step(2).state.cells[6][6] is False  # "G1"


def test_replay_matches_a_second_run_of_the_same_scripts(tmp_path):
    path, match = write_record(tmp_path)
    nav = ReplayNavigator(path)
    path2, match2 = write_record(tmp_path, name="second.json")
    assert ReplayNavigator(path2).steps == nav.steps


def test_won_game_final_state(tmp_path):
    cells = [[True] * 7 for _ in range(7)]
    for r, c in [(6, 2), (6, 4), (5, 2), (5, 4)]:
        cells[r][c] = False
    state = GameState(7, 7, tuple(tuple(r) for r in cells), (6, 3), (0, 3), turn=2)
    initial = dict(initial_state_dict(state), removed=["C1", "E1", "C2", "E2"])
    writer = RecordWriter(str(tmp_path / "win.json"), {"rows": 7}, AGENTS, initial)
    writer.start()
    match_obj = Match(MatchConfig(), {1: FakeRunner(1, []), 2: FakeRunner(2, [decision((6, 4), (1, 3))])}, writer)
    match_obj.state = state
    result = match_obj.run()
    assert result.winner == 2
    nav = ReplayNavigator(writer.path)
    last = nav.to_end().state
    assert last.finished and last.winner == 2 and last.turn == 1
    assert last.has_any_move(1) is False
    assert nav.outcome_text() == "Player 2 wins: player 1 has no legal move."


# --------------------------------------------------------------- navigation
def test_navigation_controls(tmp_path):
    path, _ = write_record(tmp_path)
    nav = ReplayNavigator(path)
    assert nav.index == 0 and nav.at_start
    assert nav.next().index == 1
    assert nav.next().index == 2
    assert nav.previous().index == 1
    assert nav.to_start().index == 0
    assert nav.previous().index == 0  # no error at the beginning
    assert nav.to_end().index == 7 and nav.at_end
    assert nav.next().index == 7  # no error at the end
    assert nav.go_to(4).index == 4
    assert nav.go_to(-5).index == 0 and nav.go_to(10_000).index == 7


def test_record_without_events(tmp_path):
    writer = RecordWriter(str(tmp_path / "empty.json"), {"rows": 7}, AGENTS, initial_state_dict(GameState.initial(7, 7)))
    writer.start()
    writer.finish({"winner": 0, "reason": "aborted", "turns": 0}, {})
    nav = ReplayNavigator(writer.path)
    assert nav.total == 0 and nav.to_end().index == 0 and nav.next().index == 0
    assert not nav.incomplete and nav.history_lines() == []


# --------------------------------------------------------------- incomplete
def test_incomplete_record_plays_until_its_last_turn(tmp_path):
    path, _ = write_record(tmp_path)
    data = read(path)
    data["result"] = None
    data["stats"] = None
    data["finished_at"] = None
    data["events"] = data["events"][:3]
    dump(data, path)
    nav = ReplayNavigator(path)
    assert nav.incomplete and nav.total == 3
    assert nav.warnings and "no result" in nav.warnings[0]
    assert nav.to_end().state.finished is False
    assert nav.outcome_text() == "Unfinished record"
    assert any("not finished" in line for line in nav.description())


def test_incomplete_record_with_no_events(tmp_path):
    path, _ = write_record(tmp_path)
    data = read(path)
    data["result"], data["stats"], data["events"] = None, None, []
    dump(data, path)
    nav = ReplayNavigator(path)
    assert nav.total == 0 and nav.incomplete


# ------------------------------------------------------------------ corrupt
def test_result_turn_count_must_match_events(tmp_path):
    path, _ = write_record(tmp_path)
    data = read(path)
    data["events"] = data["events"][:4]
    dump(data, path)
    with pytest.raises(RecordError, match="7 turns, but the record has 4 events"):
        ReplayNavigator(path)


def test_recorded_move_that_breaks_the_rules_is_corrupt(tmp_path):
    path, _ = write_record(tmp_path)
    data = read(path)
    data["events"][0]["to"] = "D4"  # not adjacent
    dump(data, path)
    with pytest.raises(RecordError, match="breaks the rules"):
        ReplayNavigator(path)


def test_recorded_move_with_unknown_cells_is_corrupt(tmp_path):
    path, _ = write_record(tmp_path)
    data = read(path)
    data["events"][0]["remove"] = "Z9"
    dump(data, path)
    with pytest.raises(RecordError, match="no readable cells"):
        ReplayNavigator(path)


def test_turns_in_the_wrong_order_are_corrupt(tmp_path):
    path, _ = write_record(tmp_path)
    data = read(path)
    data["events"][1]["player"] = 1
    dump(data, path)
    with pytest.raises(RecordError, match="player 2 was next"):
        ReplayNavigator(path)


def test_board_before_a_turn_must_match(tmp_path):
    path, _ = write_record(tmp_path)
    data = read(path)
    data["events"][2]["state_before"]["removed"] = []
    dump(data, path)
    with pytest.raises(RecordError, match="does not match"):
        ReplayNavigator(path)


def test_unknown_event_type_is_corrupt(tmp_path):
    path, _ = write_record(tmp_path)
    data = read(path)
    data["events"][0]["type"] = "teleport"
    dump(data, path)
    with pytest.raises(RecordError, match="not a consistent turn"):
        ReplayNavigator(path)


def test_event_indexes_must_be_sequential(tmp_path):
    path, _ = write_record(tmp_path)
    data = read(path)
    del data["events"][2]
    dump(data, path)
    with pytest.raises(RecordError, match="not a consistent turn"):
        ReplayNavigator(path)


def test_result_without_winner_is_corrupt(tmp_path):
    path, _ = write_record(tmp_path)
    data = read(path)
    data["result"] = {"reason": "x", "turns": 7}
    dump(data, path)
    with pytest.raises(RecordError, match="needs a winner"):
        ReplayNavigator(path)


# ------------------------------------------------------------- independence
def test_replay_never_touches_the_file_or_the_agents(tmp_path):
    path, _ = write_record(tmp_path)
    data = read(path)
    data["agents"] = {1: {"file": "does_not_exist.py", "class": "Nope"}, 2: {}}
    dump(data, path)
    before = open(path, "rb").read()
    nav = ReplayNavigator(path)
    nav.to_end()
    assert open(path, "rb").read() == before
    assert nav.agent_label(1) == "P1 Nope (does_not_exist.py)"
    assert nav.agent_label(2) == "P2 ? (?)"


def test_description_lines(tmp_path):
    path, _ = write_record(tmp_path)
    lines = ReplayNavigator(path).description()
    assert lines[0] == "Board 7x7 | time limit 3.0 s"
    assert "MyAgent" in lines[1] and "GreedyAgent" in lines[1]
    assert lines[2] == "Match aborted before it ended."


def test_replay_module_does_not_need_pygame(tmp_path):
    path, _ = write_record(tmp_path)
    code = f"""
import sys
sys.modules['pygame'] = None
sys.path.insert(0, {str(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))!r})
import replay
assert 'pygame' not in [m for m in sys.modules if m != 'pygame']
nav = replay.ReplayNavigator({path!r})
assert nav.total == 7
nav.to_end()
print('ok')
"""
    env = dict(os.environ, SDL_VIDEODRIVER="dummy")
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip().endswith("ok")
