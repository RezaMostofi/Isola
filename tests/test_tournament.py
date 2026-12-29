import json
import shutil
import subprocess
import sys
from pathlib import Path
from threading import Barrier, Event

from tournament import _play_parallel


ROOT = Path(__file__).resolve().parents[1]


def test_tournament_roster_and_round_robin(tmp_path):
    folder = tmp_path / "submissions with spaces"
    initial_player = folder / "Alice" / "agent.py"
    initial_player.parent.mkdir(parents=True)
    shutil.copyfile(ROOT / "agent.py", initial_player)

    def cli(command, *args, expected=0):
        result = subprocess.run(
            [sys.executable, str(ROOT / "isola.py"), "tournament", command, str(folder), *args],
            cwd=tmp_path,
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert result.returncode == expected, result.stderr
        return result

    assert "1 player(s)" in cli("create").stdout
    assert "already exists" in cli("create", expected=1).stderr
    assert "At least two players" in cli("run", expected=1).stderr
    assert "Alice\t" in cli("list").stdout

    external_agent = f"{ROOT / 'greedy_agent.py'}:GreedyAgent"
    cli("add", "Bob", external_agent)
    assert "already exists" in cli("add", "Bob", external_agent, expected=1).stderr
    assert "finite, positive" in cli("run", "--time-limit", "nan", expected=2).stderr
    assert "at least 1" in cli("run", "--jobs", "0", expected=2).stderr
    cli("run", "--jobs", "2", "--trusted-local", "--rows", "4", "--cols", "4")

    summary, = (folder / "tournament-runs").glob("*/standings.json")
    data = json.loads(summary.read_text(encoding="utf-8"))
    assert [(game["p1"], game["p2"]) for game in data["games"]] == [("Alice", "Bob"), ("Bob", "Alice")]
    assert [game["record"] for game in data["games"]] == ["game-0001.json", "game-0002.json"]
    for game in data["games"]:
        record = json.loads(summary.with_name(game["record"]).read_text(encoding="utf-8"))
        assert game["winner"] == {0: None, 1: game["p1"], 2: game["p2"]}[record["result"]["winner"]]
    for row in data["standings"]:
        assert row["wins"] + row["draws"] + row["losses"] == 2
        assert row["points"] == row["wins"] * 3 + row["draws"]

    cli("remove", "Alice")
    assert "not registered" in cli("remove", "Alice", expected=1).stderr
    assert initial_player.is_file() and summary.is_file()
    assert "Alice" not in cli("list").stdout
    cli("add", "Alice", "Alice")
    cli("run", "--trusted-local", "--no-record", "--rows", "4", "--cols", "4")
    second, = [
        path for path in (folder / "tournament-runs").glob("*/standings.json") if path != summary
    ]
    assert list(second.parent.iterdir()) == [second]


def test_parallel_scheduler_runs_overlapping_games_and_preserves_order():
    first_two_games = Barrier(2, timeout=5)
    third_game_started = Event()

    def play_game(number, pair):
        if number <= 2:
            first_two_games.wait()
        if number == 1:
            assert third_game_started.wait(timeout=5)
        if number == 3:
            third_game_started.set()
        return number, pair

    schedule = [(1, ("A", "B")), (2, ("B", "A")), (3, ("A", "C"))]
    assert _play_parallel(iter(schedule), play_game, 2, Event()) == schedule
