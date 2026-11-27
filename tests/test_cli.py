import datetime
import json
import os
import subprocess
import sys

import pytest

import isola
from config import UsageError, resolve
from recorder import RECORD_PREFIX

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOOP_AGENT = "tests/fixtures/agents.py:LoopAgent"
BROKEN_AGENT = "tests/fixtures/broken_import_agent.py"


def defaults(**changes):
    values = dict(isola.DEFAULTS)
    values.update(changes)
    return values


def run_main(argv, **changes):
    return isola.main(argv, defaults(**changes))


def read(path):
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


# ------------------------------------------------------------ option parsing
def test_without_options_everything_comes_from_defaults():
    config = resolve([], isola.DEFAULTS)
    assert config.headless is False and config.replay is None
    assert [spec.label for spec in config.agents] == ["agent.py:MyAgent", "greedy_agent.py:GreedyAgent"]
    assert (config.rows, config.cols) == (7, 7)
    assert config.time_limit == 3.0 and config.max_no_progress == 30
    assert config.record is True and config.record_file is None and config.records_dir == "records"
    assert config.replay_delay == 0.8 and config.gui_delay == 1.0


def test_options_win_over_defaults():
    config = resolve(
        ["--headless", "--agent1", LOOP_AGENT, "--time-limit", "0.5", "--rows", "5", "--cols", "6",
         "--record-file", "x.json", "--replay-delay", "0.2", "--gui-delay", "1.5", "--records-dir", "recs"],
        defaults(),
    )
    assert config.headless is True
    assert config.agents[0].class_name == "LoopAgent" and config.agents[0].filename == "agents.py"
    assert config.time_limit == 0.5 and (config.rows, config.cols) == (5, 6)
    assert config.record_file == "x.json" and config.records_dir == "recs"
    assert config.replay_delay == 0.2 and config.gui_delay == 1.5
    assert config.max_no_progress == 30  # not touched
    assert config.agents[1].label == "greedy_agent.py:GreedyAgent"


def test_edited_defaults_are_used():
    config = resolve([], defaults(time_limit=9.5, max_no_progress=4, agent2="agent.py:MyAgent"))
    assert config.time_limit == 9.5 and config.max_no_progress == 4
    assert config.agents[1].label == "agent.py:MyAgent"


def test_agent_paths_are_relative_to_the_project_root():
    config = resolve(["--agent1", "agent.py"], defaults())
    assert os.path.samefile(config.agents[0].path, os.path.join(ROOT, "agent.py"))


def test_default_record_path_has_prefix_and_start_time():
    config = resolve([], defaults())
    expected = os.path.join("records", f"{RECORD_PREFIX}_20261127_143000.json")
    assert config.record_path(datetime.datetime(2026, 11, 27, 14, 30, 0)) == expected


def test_record_file_wins_over_the_records_folder():
    config = resolve(["--record-file", "custom_records/my_game.json", "--records-dir", "other"], defaults())
    assert config.record_path(datetime.datetime(2026, 11, 27)) == "custom_records/my_game.json"


def test_no_record_disables_the_record():
    config = resolve(["--no-record"], defaults(record_file=None))
    assert config.record is False and config.record_path() is None
    config = resolve(["--no-record"], defaults(record_file="from_defaults.json"))
    assert config.record is False and config.record_path() is None


def test_record_file_given_in_defaults_is_used():
    config = resolve([], defaults(record_file="default_game.json"))
    assert config.record_path(datetime.datetime(2026, 1, 1)) == "default_game.json"


def test_replay_needs_no_agents_and_no_board():
    config = resolve(["--replay", "records/game.json"], defaults(agent1="", rows=0))
    assert config.replay == "records/game.json" and config.agents == ()


def test_settings_and_agent_dictionaries():
    config = resolve([], defaults())
    assert config.settings_dict() == {"rows": 7, "cols": 7, "time_limit": 3.0, "max_no_progress": 30}
    assert config.agents_dict() == {
        1: {"file": "agent.py", "class": "MyAgent"},
        2: {"file": "greedy_agent.py", "class": "GreedyAgent"},
    }


@pytest.mark.parametrize("argv, message", [
    (["--no-record", "--record-file", "a.json"], "cannot be used together"),
    (["--record-file", "a.json", "--no-record"], "cannot be used together"),  # order does not matter
    (["--rows", "1"], "between 2 and 26"),
    (["--cols", "27"], "between 2 and 26"),
    (["--time-limit", "0"], "positive"),
    (["--replay-delay", "-1"], "negative"),
    (["--gui-delay", "-1"], "negative"),
    (["--max-no-progress", "5"], "Use --help"),  # not a command line option
    (["--rows", "seven"], "Use --help"),
    (["--bogus"], "Use --help"),
])
def test_broken_command_lines_are_usage_errors(argv, message):
    with pytest.raises(UsageError, match=message):
        resolve(argv, defaults())


def test_help_exits_with_zero():
    with pytest.raises(SystemExit) as exc:
        resolve(["--help"], defaults())
    assert exc.value.code in (0, None)


# ----------------------------------------------------------- headless games
def test_headless_game_needs_neither_pygame_nor_a_display(tmp_path):
    code = (
        "import sys\n"
        "sys.modules['pygame'] = None\n"  # any import of pygame would now fail
        f"sys.path.insert(0, {ROOT!r})\n"
        "import isola\n"
        "assert not any(m.startswith('pygame') for m in sys.modules if m != 'pygame')\n"
        "sys.exit(isola.main(['--headless', '--no-record']))\n"
    )
    env = {k: v for k, v in os.environ.items() if k not in ("DISPLAY", "SDL_VIDEODRIVER")}
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, timeout=120)
    assert result.returncode == 0, result.stderr
    assert "Traceback" not in result.stderr
    assert "#1 P1: D1 -> " in result.stdout
    assert "wins: player" in result.stdout
    assert "Total turns" in result.stdout and "Status" in result.stdout


def test_loop_agent_against_the_greedy_agent(tmp_path, capsys):
    code = run_main(
        ["--headless", "--no-record", "--agent1", LOOP_AGENT, "--time-limit", "0.2", "--records-dir", str(tmp_path)],
        max_no_progress=5,
    )
    out = capsys.readouterr().out
    assert code == 0
    timeouts = [line for line in out.splitlines() if ": Timeout (" in line]
    assert len(timeouts) == 5 and all(line.split(" ")[1] == "P1:" for line in timeouts)  # only the looping agent
    assert "Player 2 wins" in out and "Timeouts" in out  # greedy traps the pawn that never moves
    assert list(tmp_path.iterdir()) == []  # --no-record wrote nothing
    assert "Traceback" not in capsys.readouterr().err


def test_default_record_is_written_in_the_records_folder(tmp_path, capsys):
    run_main(["--headless", "--records-dir", str(tmp_path)])
    files = sorted(os.listdir(tmp_path))
    assert len(files) == 1 and files[0].startswith(f"{RECORD_PREFIX}_") and files[0].endswith(".json")
    data = read(os.path.join(tmp_path, files[0]))
    assert data["format_version"] == 1 and data["started_at"] and data["finished_at"]
    assert data["settings"]["rows"] == 7 and data["agents"]["1"]["class"] == "MyAgent"
    assert data["initial_state"] == {"rows": 7, "cols": 7, "p1": "D1", "p2": "D7", "first_player": 1}
    assert data["events"] and data["events"][0]["type"] == "move"
    assert data["result"]["turns"] == len(data["events"])
    assert data["stats"]["1"]["turns_total"] == data["stats"]["2"]["turns_total"] + data["result"]["turns"] % 2
    assert data["stats"]["2"]["status"] == "winner"
    assert os.path.basename(files[0]) in capsys.readouterr().out


def test_a_second_game_in_the_same_folder_never_overwrites(tmp_path):
    run_main(["--headless", "--records-dir", str(tmp_path)])
    run_main(["--headless", "--records-dir", str(tmp_path)])
    files = sorted(os.listdir(tmp_path))
    assert len(files) == 2 and len(set(files)) == 2
    assert files[1].startswith(f"{RECORD_PREFIX}_") and files[1].endswith(".json")


def test_custom_record_file_creates_its_folder(tmp_path, capsys):
    target = tmp_path / "custom_records" / "my_game.json"
    run_main(["--headless", "--record-file", str(target)])
    assert target.is_file() and read(target)["result"] is not None
    assert str(target) in capsys.readouterr().out


def test_invalid_agent_decisions_are_recorded(tmp_path):
    target = tmp_path / "invalid.json"
    run_main(["--headless", "--record-file", str(target), "--agent1", "tests/fixtures/agents.py:InvalidAgent"])
    data = read(target)
    invalid = [e for e in data["events"] if e["type"] == "invalid_move"]
    assert invalid and invalid[0]["error"]["code"]
    assert data["stats"]["1"]["invalid_moves"] == len(invalid)
    assert data["stats"]["1"]["turns_total"] == len(invalid) + data["stats"]["1"]["valid_moves"]


def test_agent_that_cannot_be_loaded_exits_with_1(tmp_path, capsys):
    code = run_main(["--agent1", BROKEN_AGENT, "--no-record"])
    assert code == 1
    err = capsys.readouterr().err
    assert "Player 1" in err and "Error while importing" in err
    assert "Traceback (most recent call last): isola.py" not in err
    assert list(tmp_path.iterdir()) == []


def test_usage_error_exits_with_2(capsys):
    code = run_main(["--no-record", "--record-file", "a.json"])
    assert code == 2
    assert "cannot be used together" in capsys.readouterr().err


# ------------------------------------------------------------------- replay
def test_headless_replay_prints_the_record(tmp_path, capsys):
    target = tmp_path / "game.json"
    run_main(["--headless", "--record-file", str(target)])
    played = capsys.readouterr().out
    before = target.read_bytes()

    code = run_main(["--headless", "--replay", str(target)])
    out = capsys.readouterr().out
    assert code == 0
    played_lines = [line for line in played.splitlines() if line.startswith("#")]
    replayed_lines = [line for line in out.splitlines() if line.startswith("#")]
    assert replayed_lines == played_lines
    assert "P1 MyAgent (agent.py)" in out and "wins: player" in out
    assert out.rstrip().endswith("End of record: " + [line for line in played.splitlines() if "wins" in line][0])
    assert target.read_bytes() == before  # the record itself is never changed


def test_replay_of_a_missing_or_damaged_record_exits_with_1(tmp_path, capsys):
    assert run_main(["--replay", str(tmp_path / "nope.json")]) == 1
    assert "not found" in capsys.readouterr().err
    broken = tmp_path / "broken.json"
    broken.write_text("{not json", encoding="utf-8")
    assert run_main(["--replay", str(broken)]) == 1
    assert "not valid JSON" in capsys.readouterr().err
