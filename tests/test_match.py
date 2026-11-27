import json

import pytest

import rules
from agent_runner import KIND_ABORTED, KIND_CRASHED, KIND_ERROR, KIND_TIMEOUT, DecisionOutcome
from helpers import FakeRunner, decision, fill
from match import (
    ACTION_APPLIED,
    ACTION_TURN_BURNED,
    STATUS_DRAW,
    STATUS_LOSER,
    STATUS_UNFINISHED,
    STATUS_WINNER,
    Match,
    MatchConfig,
)
from recorder import RecordWriter
from state import GameState



def play(script1, script2, config=None, recorder=None, **kwargs):
    runners = {1: FakeRunner(1, script1), 2: FakeRunner(2, script2)}
    match = Match(config or MatchConfig(max_no_progress=100), runners, recorder)
    result = match.run(**kwargs)
    return match, result, runners


def read(path):
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


# ------------------------------------------------------------ valid moves
def test_valid_move_passes_the_turn_and_updates_the_board():
    match, result, runners = play([decision((5, 3), (6, 0))], [])
    assert runners[1].requests[0].turn_player == 1
    assert result.turns == 1
    seen = runners[2].requests[0]
    assert seen.turn_player == 2 and seen.turn_count == 2
    assert seen.my_pos == (6, 3) and seen.opp_pos == (1, 3)  # P2 sees itself at the bottom, P1 on D2
    assert seen.cells[0][6] is False and seen.cells[6][0] is True  # A1 removed
    assert match.state.turn == 2
    assert result.stats[1].valid_moves == 1
    assert result.stats[1].to_dict()["turns_total"] == 1


def test_second_player_sees_a_rotated_board_and_its_decision_is_converted():
    match, result, runners = play([decision((5, 3), (6, 0))], [decision((5, 3), (0, 0))])
    seen = runners[2].requests[0]
    assert seen.my_pos == (6, 3) and seen.opp_pos == (1, 3)
    assert seen.occupied(1, 3) and seen.cells[0][6] is False
    assert result.stats[2].valid_moves == 1
    assert match.state.p2 == (1, 3)  # local (5, 3) is board (1, 3) = D6
    assert match.state.cells[6][6] is False  # local (0, 0) is board (6, 6) = G1


def test_turn_count_and_player_alternate():
    script1 = [decision((5, 3), (6, 0)), decision((4, 3), (6, 1))]
    script2 = [decision((5, 3), (0, 0)), decision((4, 3), (0, 1))]
    _, result, runners = play(script1, script2)
    assert [s.turn_count for s in runners[1].requests] == [1, 3, 5]  # the 5th request was aborted
    assert [s.turn_count for s in runners[2].requests] == [2, 4]
    assert all(s.turn_player == 2 for s in runners[2].requests)
    assert result.turns == 4


def test_decision_as_a_pair_is_accepted():
    _, result, _ = play([((5, 3), (6, 0))], [])
    assert result.stats[1].valid_moves == 1


# ---------------------------------------------------------- invalid moves
def test_invalid_move_burns_the_turn_and_leaves_the_board_unchanged():
    match, result, runners = play([decision((5, 1), (6, 0))], [])  # two columns away
    assert result.stats[1].invalid_by_type == {rules.MOVE_NOT_ADJACENT: 1}
    seen = runners[2].requests[0]
    assert seen.opp_pos == (0, 3)  # P1 pawn is still on D1
    assert seen.cells[0][6] is True  # nothing removed: board A1 is (0, 6) for P2
    assert result.stats[1].valid_moves == 0
    assert result.stats[1].turns_total == 1
    assert match.state.turn == 2
    assert match.events[0].action == ACTION_TURN_BURNED


def test_missing_removal_is_rejected_and_nothing_changes():
    _, result, runners = play([decision((5, 3), None)], [])
    assert result.stats[1].invalid_by_type == {rules.MISSING_REMOVAL: 1}
    seen = runners[2].requests[0]
    assert seen.opp_pos == (0, 3) and seen.cells[0][0]


def test_removal_occupied_is_all_or_nothing():
    _, result, runners = play([decision((5, 3), (0, 3))], [])  # remove the other pawn's cell
    assert result.stats[1].invalid_by_type == {rules.REMOVAL_OCCUPIED: 1}
    assert runners[2].requests[0].opp_pos == (0, 3)


def test_pawn_can_remove_the_cell_it_just_left():
    _, result, _ = play([decision((5, 3), (6, 3))], [])
    assert result.stats[1].valid_moves == 1


def test_second_player_decision_is_converted_to_the_board_frame():
    # P2 says (5, 3) locally == (1, 3) on the board: a legal step towards P1
    _, result, _ = play([decision((5, 3), (6, 0))], [decision((5, 3), (0, 0))])
    assert result.stats[2].valid_moves == 1


@pytest.mark.parametrize("bad, code", [
    ("D4", rules.MALFORMED_ACTION),
    (None, rules.MALFORMED_ACTION),
    ([1, 2, 3], rules.MALFORMED_ACTION),
    (decision("D4", (6, 0)), rules.MALFORMED_ACTION),
    (decision(None, (6, 0)), rules.MISSING_MOVE),
    (decision((5, 3), (7, 0)), rules.REMOVAL_OUT_OF_BOUNDS),
    (decision((5, 3), (5, 3)), rules.REMOVAL_OCCUPIED),  # the destination after the move
    (decision((99, 99), (6, 0)), rules.MOVE_OUT_OF_BOUNDS),
    (decision((3, 3), (6, 0)), rules.MOVE_NOT_ADJACENT),
])
def test_every_rejection_has_exactly_one_error_code(bad, code):
    _, result, _ = play([bad], [])
    assert result.stats[1].invalid_by_type == {code: 1}, bad
    assert result.stats[1].invalid_moves == 1


def test_each_invalid_turn_increments_by_type():
    script = [decision((5, 3), None), decision((5, 3), None), "D4", decision((99, 0), (0, 0))]
    _, result, _ = play(script, fill(3))
    assert result.stats[1].invalid_by_type == {
        rules.MISSING_REMOVAL: 2, rules.MALFORMED_ACTION: 1, rules.MOVE_OUT_OF_BOUNDS: 1,
    }
    assert result.stats[1].invalid_moves == 4
    assert result.stats[1].turns_total == 4


def test_game_goes_on_after_invalid_moves():
    script = ["D4", decision((5, 3), (6, 0))]
    _, result, runners = play(script, fill(1))
    assert result.stats[1].invalid_moves == 1 and result.stats[1].valid_moves == 1
    assert len(runners[1].requests) == 2
    assert runners[2].requests[1].opp_pos == (1, 3)  # the second P1 turn was applied


# --------------------------------------------------- timeouts, errors, stats
def test_timeout_and_errors_are_counted_separately():
    script1 = [KIND_TIMEOUT, KIND_ERROR, KIND_CRASHED, decision((5, 3), (6, 0))]
    match, result, _ = play(script1, fill(3))
    s1 = result.stats[1]
    assert s1.timeouts == 1 and s1.agent_errors == 2 and s1.invalid_moves == 0 and s1.valid_moves == 1
    assert s1.turns_total == 4
    assert [e.type for e in match.events if e.player == 1] == ["timeout", "agent_error", "agent_error", "move"]
    own = [e for e in match.events if e.player == 1]
    assert [e.error and e.error["code"] for e in own] == ["timeout", "agent_error", "agent_crashed", None]
    assert [e.action for e in own] == [ACTION_TURN_BURNED] * 3 + [ACTION_APPLIED]
    assert all(e.state_before is not None for e in own[:3])
    assert own[3].state_before is None


def test_totals_are_the_sum_of_their_parts():
    script1 = ["D4", KIND_TIMEOUT, decision((5, 3), (6, 0))]
    script2 = [KIND_ERROR, decision((5, 3), (0, 0)), "D4"]
    _, result, _ = play(script1, script2)
    for stats in result.stats.values():
        assert stats.turns_total == stats.valid_moves + stats.invalid_moves + stats.timeouts + stats.agent_errors
    assert result.turns == 6
    assert result.stats[2].agent_errors == 1 and result.stats[2].invalid_by_type == {"malformed_action": 1}


def test_error_details_are_kept():
    outcome = DecisionOutcome(KIND_ERROR, error_type="ZeroDivisionError", message="division by zero")
    match, _, _ = play([outcome], [])
    event = match.events[0]
    assert event.error == {"code": "agent_error", "error_type": "ZeroDivisionError", "message": "division by zero"}
    assert event.raw_decision is None and event.to is None and event.remove is None


def test_event_lines_are_readable():
    outcome = DecisionOutcome(KIND_ERROR, error_type="ValueError", message="Traceback\nValueError: bad")
    match, _, _ = play([decision((5, 3), (6, 0)), "D4", KIND_TIMEOUT, outcome], fill(3))
    lines = [e.format() for e in match.events if e.player == 1]
    assert lines[0] == "#1 P1: D1 -> D2 | Remove: A1"
    assert lines[1] == "#3 P1: Invalid: malformed_action"
    assert lines[2] == "#5 P1: Timeout (no decision within 3 s)"
    assert lines[3] == "#7 P1: Agent error: ValueError: ValueError: bad"


def test_invalid_event_shows_attempted_cells():
    match, _, _ = play([decision((5, 3), (0, 3))], [])
    assert match.events[0].format() == "#1 P1: Move D1 -> D2 | Remove: D7 | Invalid: removal_occupied"
    assert match.events[0].to == "D2" and match.events[0].remove == "D7"


def test_off_board_attempt_is_shown_as_raw_text():
    match, _, _ = play([decision((99, 99), (6, 0))], [])
    assert match.events[0].to == "(99, 99)"
    assert match.events[0].raw_decision == {"move_to": (99, 99), "remove": (6, 0)}


def test_raw_decision_is_kept_in_the_agents_own_frame():
    match, _, _ = play([decision((5, 3), (6, 0))], [decision((5, 3), (0, 0))])
    assert match.events[1].raw_decision == {"move_to": (5, 3), "remove": (0, 0)}
    assert match.events[1].to == "D6" and match.events[1].remove == "G1"


# ---------------------------------------------------------------- game end
def test_player_without_a_move_loses():
    # P1 pawn on D1 with every neighbour removed except D2; P2 to move
    cells = [[True] * 7 for _ in range(7)]
    for r, c in [(6, 2), (6, 4), (5, 2), (5, 4)]:
        cells[r][c] = False
    # P2 moves D7 -> C7 and removes D2; both cells in its rotated local frame
    runners = {1: FakeRunner(1, []), 2: FakeRunner(2, [decision((6, 4), (1, 3))])}
    match = Match(MatchConfig(), runners)
    match.state = GameState(7, 7, tuple(tuple(r) for r in cells), (6, 3), (0, 3), turn=2)
    result = match.run()
    assert result.winner == 2 and result.reason == rules.REASON_NO_LEGAL_MOVES
    assert result.loser == 1
    assert result.stats[1].status == STATUS_LOSER and result.stats[2].status == STATUS_WINNER
    assert result.stats[1].turns_total == 0
    assert result.summary() == "Player 2 wins: player 1 has no legal move."
    assert match.state.finished and match.state.winner == 2


def test_no_progress_limit_ends_the_game_without_a_winner():
    _, result, runners = play(["D4"] * 40, ["D4"] * 40, config=MatchConfig(max_no_progress=5))
    assert result.reason == rules.REASON_NO_PROGRESS and result.winner == 0
    assert result.turns == 5  # five wasted turns in a row, then the stop
    assert result.stats[1].status == STATUS_DRAW and result.stats[2].status == STATUS_DRAW
    assert "No winner" in result.summary()
    assert len(runners[1].requests) == 3 and len(runners[2].requests) == 2


def test_valid_move_resets_the_no_progress_counter():
    script1 = ["D4", decision((5, 3), (6, 0))] + ["D4"] * 3
    _, result, _ = play(script1, fill(5), config=MatchConfig(max_no_progress=3))
    assert result.reason == rules.REASON_NO_PROGRESS and result.turns == 6  # 3 + 3 wasted turns


def test_abort_ends_the_match_as_unfinished():
    match, result, _ = play([decision((5, 3), (6, 0)), DecisionOutcome(KIND_ABORTED)], fill(1))
    assert result.reason == rules.REASON_ABORTED and result.winner == 0
    assert result.turns == 2
    assert result.stats[2].status == STATUS_UNFINISHED
    assert result.summary() == "Match aborted before it ended."
    assert match.state.finished and match.state.winner == 0


def test_exception_inside_the_loop_still_produces_a_result():
    def boom(event):
        raise RuntimeError("gui broke")

    with pytest.raises(RuntimeError):
        play([decision((5, 3), (6, 0))], [], on_update=boom)

    runners = {1: FakeRunner(1, [decision((5, 3), (6, 0))]), 2: FakeRunner(2, [])}
    match = Match(MatchConfig(), runners)
    with pytest.raises(KeyboardInterrupt):
        match.run(on_update=lambda event: (_ for _ in ()).throw(KeyboardInterrupt()))
    assert match.result is not None and match.result.reason == rules.REASON_ABORTED
    assert match.result.stats[1].status == STATUS_UNFINISHED


def test_stat_table_rows():
    script1 = ["D4", KIND_TIMEOUT, decision((5, 3), (6, 0))]
    _, result, _ = play(script1, fill(2))
    table = {row[0]: row[1:] for row in result.stat_table()}
    one, two = result.stats[1], result.stats[2]
    assert table["Total turns"] == (one.turns_total, two.turns_total) == (3, 2)
    assert table["Valid moves"] == (1, 0)
    assert table["Timeouts"] == (1, 0)
    assert table["  malformed_action"] == (1, 2)
    assert table["Status"] == (one.status, two.status)


def test_on_update_receives_every_event_in_order():
    seen = []
    script1 = [decision((5, 3), (6, 0)), "D4"]
    match, _, _ = play(script1, fill(1), on_update=seen.append)
    assert seen == match.events and [e.index for e in seen] == [1, 2, 3]


# ------------------------------------------------------------------ record
def recorder_for(tmp_path, name="rec.json"):
    writer = RecordWriter(str(tmp_path / name), {"rows": 7}, {1: {"class": "A"}}, {"rows": 7})
    assert writer.start()
    return writer


def test_record_contains_every_event_with_its_details(tmp_path):
    writer = recorder_for(tmp_path)
    play([decision((5, 3), (6, 0)), "D4", KIND_TIMEOUT], fill(2), recorder=writer)
    data = read(writer.path)
    assert [e["index"] for e in data["events"]] == [1, 2, 3, 4, 5]
    assert [e["type"] for e in data["events"]] == ["move", "invalid_move", "invalid_move", "invalid_move", "timeout"]
    assert data["events"][0] == {
        "index": 1, "player": 1, "type": "move", "from": "D1", "to": "D2", "remove": "A1",
        "raw_decision": {"move_to": [5, 3], "remove": [6, 0]}, "error": None,
        "decision_time": 0.05, "action": "applied", "state_before": None,
    }
    assert data["events"][2]["error"]["code"] == "malformed_action"
    assert data["events"][2]["raw_decision"] == "D4"
    assert data["events"][2]["state_before"]["p1"] == "D2"
    assert data["events"][4]["error"]["code"] == "timeout"
    assert data["result"]["reason"] == "aborted" and data["stats"]["1"]["timeouts"] == 1


def test_record_ends_with_result_and_stats(tmp_path):
    writer = recorder_for(tmp_path)
    play(["D4"] * 10, ["D4"] * 10, config=MatchConfig(max_no_progress=3), recorder=writer)
    data = read(writer.path)
    assert data["result"]["reason"] == "no_progress_limit" and data["result"]["winner"] == 0
    assert data["result"]["turns"] == 3
    assert data["stats"]["1"]["invalid_moves"] == 2
    assert data["stats"]["2"]["status"] == "draw"
    assert data["finished_at"]


def test_recorder_failure_does_not_stop_the_match(tmp_path, capsys):
    writer = recorder_for(tmp_path)
    (tmp_path / "rec.json").unlink()
    (tmp_path / "rec.json").mkdir()
    match, result, _ = play([decision((5, 3), (6, 0)), "D4"], fill(1), recorder=writer)
    assert writer.failed and result.turns == 3
    assert match.result is result
    assert "Could not write" in capsys.readouterr().out
