import json
import os

import pytest

from recorder import (
    FORMAT_VERSION,
    RECORD_PREFIX,
    RecordWriter,
    default_record_path,
    json_safe,
    unique_path,
)
from state import GameState

SETTINGS = {"rows": 7, "cols": 7, "time_limit": 3.0, "max_no_progress": 30}
AGENTS = {1: {"file": "agent.py", "class": "MyAgent"}, 2: {"file": "greedy_agent.py", "class": "GreedyAgent"}}


def make_writer(tmp_path, name="rec.json"):
    initial = GameState.initial(7, 7)
    return RecordWriter(str(tmp_path / name), SETTINGS, AGENTS, {"rows": 7, "p1": "D1", "p2": "D7"})


def event(index=1, **extra):
    return {"index": index, "player": 1, "type": "move", "from": "D1", "to": "D2", "remove": "A1", **extra}


# ------------------------------------------------------------------- paths
def test_default_record_name_has_prefix_and_start_time():
    import datetime

    path = default_record_path("records", datetime.datetime(2026, 11, 27, 14, 30, 0))
    assert path.replace("\\", "/") == f"records/{RECORD_PREFIX}_20261127_143000.json"


def test_default_name_uses_a_fixed_time_format():
    import datetime
    import re

    path = default_record_path("records", datetime.datetime(2026, 1, 2, 3, 4, 5))
    assert re.fullmatch(rf"{RECORD_PREFIX}_\d{{8}}_\d{{6}}\.json", os.path.basename(path))


def test_two_games_in_the_same_second_do_not_share_a_file(tmp_path):
    first = unique_path(str(tmp_path / "isola_env_record_20261127_143000.json"))
    os.makedirs(tmp_path, exist_ok=True)
    open(first, "w").close()
    second = unique_path(str(tmp_path / "isola_env_record_20261127_143000.json"))
    assert first != second
    assert os.path.basename(second) == "isola_env_record_20261127_143000_1.json"
    open(second, "w").close()
    third = unique_path(str(tmp_path / "isola_env_record_20261127_143000.json"))
    assert os.path.basename(third) == "isola_env_record_20261127_143000_2.json"


def test_start_creates_missing_folders(tmp_path):
    target = tmp_path / "a" / "b" / "c"
    writer = RecordWriter(str(target / "rec.json"), SETTINGS, AGENTS, {"rows": 7})
    assert writer.start()
    assert (target / "rec.json").is_file()


def test_existing_file_is_never_overwritten(tmp_path):
    path = tmp_path / "rec.json"
    path.write_text("old", encoding="utf-8")
    writer = make_writer(tmp_path)
    assert writer.start()
    assert writer.path != str(path)
    assert path.read_text(encoding="utf-8") == "old"
    assert os.path.basename(writer.path) == "rec_1.json"


# ------------------------------------------------------------ incremental
def test_start_writes_a_header_at_once(tmp_path):
    writer = make_writer(tmp_path)
    assert writer.start()
    data = json.loads((tmp_path / "rec.json").read_text(encoding="utf-8"))
    assert data["format_version"] == FORMAT_VERSION
    assert data["started_at"]
    assert data["finished_at"] is None
    assert data["settings"] == SETTINGS
    assert data["agents"]["1"]["class"] == "MyAgent"
    assert data["events"] == []
    assert data["result"] is None and data["stats"] is None


def test_every_event_is_on_disk_immediately(tmp_path):
    writer = make_writer(tmp_path)
    writer.start()
    for index in range(1, 4):
        assert writer.append(event(index))
        data = json.loads((tmp_path / "rec.json").read_text(encoding="utf-8"))
        assert len(data["events"]) == index
        assert data["events"][-1]["index"] == index


def test_finish_adds_result_and_stats(tmp_path):
    writer = make_writer(tmp_path)
    writer.start()
    writer.append(event())
    writer.finish({"winner": 1, "reason": "no_legal_moves"}, {"1": {"valid_moves": 1}})
    data = json.loads((tmp_path / "rec.json").read_text(encoding="utf-8"))
    assert data["result"]["winner"] == 1
    assert data["stats"]["1"]["valid_moves"] == 1
    assert data["finished_at"]


def test_no_temporary_file_is_left_behind(tmp_path):
    writer = make_writer(tmp_path)
    writer.start()
    writer.append(event())
    writer.finish({"winner": 0}, {})
    assert [p.name for p in tmp_path.iterdir()] == ["rec.json"]


def test_file_is_utf8(tmp_path):
    folder = tmp_path / "پوشه"
    writer = RecordWriter(str(folder / "رکورد.json"), {"note": "مهره"}, {"1": {"class": "بازیگر"}}, {})
    assert writer.start()
    text = (folder / "رکورد.json").read_text(encoding="utf-8")
    assert "مهره" in text and "بازیگر" in text


# --------------------------------------------------------------- failures
def test_unwritable_path_disables_recording_without_raising(tmp_path, capsys):
    blocked = tmp_path / "blocked.json"
    blocked.mkdir()
    writer = RecordWriter(str(blocked), SETTINGS, AGENTS, {})
    assert writer.start() is False
    assert writer.failed
    assert writer.path is not None
    assert [p.name for p in tmp_path.iterdir()] == ["blocked.json"]  # no blocked.tmp left, no blocked_1.json
    assert writer.append(event()) is False
    assert "Could not write" in capsys.readouterr().out


def test_folder_that_cannot_be_created_disables_recording(tmp_path, capsys):
    blocker = tmp_path / "file.json"
    blocker.write_text("x", encoding="utf-8")
    writer = RecordWriter(str(blocker / "rec.json"), SETTINGS, AGENTS, {})
    assert writer.start() is False
    assert writer.failed and writer.path is None
    assert "Could not write" in capsys.readouterr().out


def test_failure_during_the_match_keeps_the_old_file(tmp_path, capsys):
    writer = make_writer(tmp_path)
    writer.start()
    writer.append(event(1))
    good = (tmp_path / "rec.json").read_text(encoding="utf-8")
    os.replace(tmp_path / "rec.json", tmp_path / "rec.json.bak")
    (tmp_path / "rec.json").mkdir()
    assert writer.append(event(2)) is False
    assert writer.failed
    assert "Could not write" in capsys.readouterr().out
    assert writer.append(event(3)) is False
    assert len(json.loads(good)["events"]) == 1


# ------------------------------------------------------------------ json_safe
def test_json_safe_keeps_plain_data_and_serializes_the_rest():
    class Weird:
        pass

    value = {"a": (1, 2), "b": [None, True, 1.5], "c": {"x", "y"}, "d": float("nan"), "e": Weird()}
    safe = json_safe(value)
    json.dumps(safe)
    assert safe["a"] == [1, 2]
    assert safe["b"] == [None, True, 1.5]
    assert sorted(safe["c"]) == ["x", "y"]
    assert isinstance(safe["d"], str)
    assert "Weird" in safe["e"]


def test_json_safe_limits_deeply_nested_values():
    value = []
    for _ in range(50):
        value = [value]
    json.dumps(json_safe(value))


def test_raw_decision_with_an_unserializable_value_is_recorded(tmp_path):
    class Secret:
        pass

    writer = make_writer(tmp_path)
    writer.start()
    assert writer.append(event(raw_decision={"move_to": Secret(), "remove": [1, 2]}))
    data = json.loads((tmp_path / "rec.json").read_text(encoding="utf-8"))
    assert "Secret" in data["events"][0]["raw_decision"]["move_to"]
    assert data["events"][0]["raw_decision"]["remove"] == [1, 2]
