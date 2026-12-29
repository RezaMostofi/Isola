"""Persistent tournament rosters and headless round-robin games."""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from contextlib import closing
from dataclasses import replace
from datetime import datetime
from itertools import combinations, islice
from pathlib import Path
from tempfile import mkdtemp
from threading import Event

from agent_loader import AgentLoadError, AgentSpec
from agent_runner import AgentRunner
from app import EXIT_ERROR, EXIT_OK, EXIT_USAGE, create_match, started_agents
from config import RunConfig, UsageError, validate_match_settings

ROSTER_FILE = ".isola-tournament.sqlite3"
RUNS_DIR = "tournament-runs"


class TournamentError(Exception):
    """The tournament could not be created, updated, or played."""


def _player_spec(source: str, folder: Path) -> AgentSpec:
    spec = AgentSpec.parse(source, base_dir=folder)
    path = Path(spec.path)
    if path.is_dir():
        path /= "agent.py"
    if path.suffix != ".py" or not path.is_file():
        raise TournamentError(f"Expected an agent directory or Python file, got '{path}'.")
    path = Path(os.path.abspath(path))
    if path.resolve(strict=True) != path:
        raise TournamentError(f"Agent path must not use a symbolic link: '{path}'.")
    return AgentSpec(str(path), spec.class_name)


def _add_player(db: sqlite3.Connection, folder: Path, name: str, spec: AgentSpec) -> None:
    path = Path(spec.path)
    if path.is_relative_to(folder):
        path = path.relative_to(folder)
    try:
        db.execute("INSERT INTO players VALUES (?, ?, ?)", (name, str(path), spec.class_name))
    except sqlite3.IntegrityError as exc:
        raise TournamentError(f"Player '{name}' already exists.") from exc


def _create(folder: Path) -> None:
    roster = folder / ROSTER_FILE
    with closing(sqlite3.connect(roster)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        exists = db.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'players'")
        if exists.fetchone():
            raise TournamentError(f"A tournament already exists in '{folder}'.")
        db.execute("CREATE TABLE players (name TEXT NOT NULL PRIMARY KEY, path TEXT NOT NULL, class TEXT NOT NULL)")
        if (folder / "agent.py").is_file():
            _add_player(db, folder, "agent.py", _player_spec("agent.py", folder))
        for directory in sorted(folder.iterdir()):
            if directory.name.startswith(".") or directory.name == RUNS_DIR:
                continue
            entry = directory / "agent.py"
            if entry.is_file():
                _add_player(db, folder, directory.name, _player_spec(str(entry), folder))
        count = db.execute("SELECT count(*) FROM players").fetchone()[0]
    print(f"Created tournament in '{folder}' with {count} player(s).")


def _players(db: sqlite3.Connection, folder: Path) -> dict[str, AgentSpec]:
    return {
        name: AgentSpec(str(folder / path), class_name)
        for name, path, class_name in db.execute("SELECT name, path, class FROM players ORDER BY name")
    }


def _run(folder: Path, players: dict[str, AgentSpec], args, defaults: dict) -> None:
    if len(players) < 2:
        raise TournamentError("At least two players are required to run a tournament.")
    config = RunConfig(
        headless=True,
        rows=args.rows,
        cols=args.cols,
        time_limit=args.time_limit,
        max_no_progress=int(defaults["max_no_progress"]),
        record=not args.no_record,
    )
    validate_match_settings(config.rows, config.cols, config.time_limit, config.max_no_progress)
    for name, spec in players.items():
        if not Path(spec.path).is_file():
            raise TournamentError(f"Agent file for '{name}' not found: '{spec.path}'.")

    if args.trusted_local:
        _play_tournament(folder, players, config, args.jobs)
    else:
        from sandbox import tournament_sandbox

        with tournament_sandbox(players) as runner_factory:
            _play_tournament(folder, players, config, args.jobs, runner_factory)


def _play_tournament(folder, players, config, jobs, runner_factory=AgentRunner):
    runs_dir = folder / RUNS_DIR
    runs_dir.mkdir(exist_ok=True)
    run_dir = Path(mkdtemp(prefix=datetime.now().strftime("%Y%m%d_%H%M%S_"), dir=runs_dir))
    total = len(players) * (len(players) - 1)
    stopped = Event()
    schedule = enumerate((game for pair in combinations(players, 2) for game in (pair, pair[::-1])), start=1)

    def play_game(number, pair):
        first, second = pair
        label = f"[{number}/{total}]"
        print(f"{label} {first} (P1) vs {second} (P2)", flush=True)
        game_config = replace(
            config,
            agents=(players[first], players[second]),
            record_file=str(run_dir / f"game-{number:04}.json"),
        )
        try:
            with started_agents(game_config.agents, runner_factory) as runners:
                match = create_match(game_config, runners)
                result = match.run(on_tick=lambda _: stopped.is_set())
        except AgentLoadError as exc:
            raise AgentLoadError(f"{label} {first} vs {second}: {exc}") from exc

        winner = pair[result.winner - 1] if result.winner else None
        outcome = f"Winner: {winner}" if winner is not None else result.summary()
        print(f"{label} {outcome}", flush=True)
        recorder = match.recorder
        return {
            "p1": first,
            "p2": second,
            "winner": winner,
            "reason": result.reason,
            "record": Path(recorder.path).name if recorder and not recorder.failed else None,
        }

    workers = min(jobs, total)
    if workers == 1:
        games = [play_game(*game) for game in schedule]
    else:
        games = _play_parallel(schedule, play_game, workers, stopped)

    standings = {name: dict(wins=0, draws=0, losses=0, points=0) for name in players}
    for game in games:
        first, second = game["p1"], game["p2"]
        winner = game["winner"]
        if winner is None:
            for name in (first, second):
                standings[name]["draws"] += 1
                standings[name]["points"] += 1
        else:
            loser = second if winner == first else first
            standings[winner]["wins"] += 1
            standings[winner]["points"] += 3
            standings[loser]["losses"] += 1

    ranking = [
        {"player": name, **standings[name]}
        for name in sorted(standings, key=lambda name: (-standings[name]["points"], name))
    ]
    summary = run_dir / "standings.json"
    data = {"settings": config.settings_dict(), "standings": ranking, "games": games}
    pending_summary = summary.with_suffix(".tmp")
    pending_summary.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    pending_summary.replace(summary)
    print("\nPoints   W   D   L  Player")
    for row in ranking:
        print(f"{row['points']:>6} {row['wins']:>3} {row['draws']:>3} {row['losses']:>3}  {row['player']}")
    print(f"Standings saved to: {summary}")


def _play_parallel(schedule, play_game, workers, stopped):
    completed = {}
    with ThreadPoolExecutor(max_workers=workers) as pool:
        pending = {}
        try:
            for number, pair in islice(schedule, workers):
                pending[pool.submit(play_game, number, pair)] = number
            while pending:
                finished, _ = wait(pending, return_when=FIRST_COMPLETED)
                for future in finished:
                    completed[pending.pop(future)] = future.result()
                for number, pair in islice(schedule, len(finished)):
                    pending[pool.submit(play_game, number, pair)] = number
        finally:
            stopped.set()
            for future in pending:
                future.cancel()
    return [completed[number] for number in sorted(completed)]


def run_cli(argv: list[str], defaults: dict) -> int:
    parser = argparse.ArgumentParser(prog="isola.py tournament", description="Manage and play an Isola tournament.")
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("create", help="create a tournament and discover agent.py submissions")
    add = commands.add_parser("add", help="register a player")
    remove = commands.add_parser("remove", help="remove a player from the roster")
    show = commands.add_parser("list", help="list registered players")
    play = commands.add_parser("run", help="play a double round-robin tournament")
    for command in (create, add, remove, show, play):
        command.add_argument("folder", type=Path, help="tournament folder")
    add.add_argument("name", help="unique player name")
    add.add_argument("agent", help="submission folder or PATH[:CLASS], relative to the tournament folder or absolute")
    remove.add_argument("name", help="registered player name")
    play.add_argument("--rows", type=int, default=int(defaults["rows"]))
    play.add_argument("--cols", type=int, default=int(defaults["cols"]))
    play.add_argument("--time-limit", type=float, default=float(defaults["time_limit"]))
    play.add_argument("--jobs", type=int, default=1, help="maximum number of simultaneous games (default: 1)")
    play.add_argument("--no-record", action="store_true", default=defaults["no_record"], help="skip individual replay files")
    play.add_argument("--trusted-local", action="store_true", help="run your own trusted agents locally without Docker")
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        if exc.code == EXIT_USAGE:
            return EXIT_USAGE
        raise
    try:
        if args.command == "run" and args.jobs < 1:
            raise UsageError("--jobs must be at least 1.")
        folder = args.folder.resolve(strict=True)
        if not folder.is_dir():
            raise TournamentError(f"Expected a tournament folder, got '{folder}'.")
        if args.command == "create":
            _create(folder)
            return EXIT_OK

        roster = folder / ROSTER_FILE
        if not roster.is_file():
            raise TournamentError(f"No tournament in '{folder}'. Run the create command first.")
        with closing(sqlite3.connect(roster.as_uri() + "?mode=rw", uri=True)) as db, db:
            if args.command == "add":
                name = args.name.strip()
                if not name or not name.isprintable():
                    raise UsageError("Player name must be nonempty and printable.")
                _add_player(db, folder, name, _player_spec(args.agent, folder))
            elif args.command == "remove":
                removed = db.execute("DELETE FROM players WHERE name = ?", (args.name,))
                if not removed.rowcount:
                    raise TournamentError(f"Player '{args.name}' is not registered.")
            else:
                players = _players(db, folder)
        if args.command == "add":
            print(f"Added player '{name}'.")
        elif args.command == "remove":
            print(f"Removed player '{args.name}'.")
        elif args.command == "list":
            if not players:
                print("No registered players.")
            for name, spec in players.items():
                print(f"{name}\t{spec.path}:{spec.class_name}")
        else:
            _run(folder, players, args, defaults)
    except UsageError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return EXIT_USAGE
    except (TournamentError, AgentLoadError, OSError, sqlite3.Error) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return EXIT_ERROR
    except KeyboardInterrupt:
        print("Tournament interrupted.", file=sys.stderr)
        return 130
    return EXIT_OK
