"""Command line options on top of the ``DEFAULTS`` of ``isola.py``.

Every option has the same key in ``DEFAULTS``; an option given on the
command line wins, otherwise the ``DEFAULTS`` value is used.
"""

from __future__ import annotations

import argparse
import datetime
import math
import os
from dataclasses import dataclass, field
from typing import Optional

from agent_loader import AgentLoadError, AgentSpec, PROJECT_ROOT
from recorder import RECORD_PREFIX, TIME_FORMAT

OPTION_HELP = {
    "headless": "run without a window and print every turn",
    "replay": "replay a record file instead of playing (PATH)",
    "agent1": "file[:class] of player 1 (bottom)",
    "agent2": "file[:class] of player 2 (top)",
    "time_limit": "seconds each agent may think per turn",
    "rows": "board height",
    "cols": "board width",
    "no_record": "do not save a record",
    "record_file": "full path of the record file",
    "records_dir": "folder for automatically named records",
    "replay_delay": "seconds between turns in a replay",
    "gui_delay": "seconds a finished turn stays on the screen in the window",
}


class UsageError(Exception):
    """The command line is not usable (exit code 2)."""

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


def build_parser(defaults: dict) -> argparse.ArgumentParser:
    """The parser for the given ``defaults``; nothing is written into it twice."""
    parser = argparse.ArgumentParser(
        prog="isola.py",
        description="Isola game environment: play one game between two agents or replay a record.",
        epilog="Run isola.py tournament --help to manage and run tournaments.",
    )
    given = argparse.SUPPRESS  # only explicit options end up in the namespace
    parser.add_argument("--headless", action="store_true", default=given, help=OPTION_HELP["headless"])
    parser.add_argument("--replay", metavar="PATH", default=given, help=OPTION_HELP["replay"])
    parser.add_argument("--agent1", "--p1", metavar="PATH[:CLASS]", default=given, help=OPTION_HELP["agent1"])
    parser.add_argument("--agent2", "--p2", metavar="PATH[:CLASS]", default=given, help=OPTION_HELP["agent2"])
    parser.add_argument("--time-limit", type=float, metavar="SEC", default=given, help=OPTION_HELP["time_limit"])
    parser.add_argument("--rows", type=int, metavar="N", default=given, help=OPTION_HELP["rows"])
    parser.add_argument("--cols", type=int, metavar="N", default=given, help=OPTION_HELP["cols"])
    parser.add_argument("--no-record", action="store_true", default=given, help=OPTION_HELP["no_record"])
    parser.add_argument("--record-file", metavar="PATH", default=given, help=OPTION_HELP["record_file"])
    parser.add_argument("--records-dir", metavar="DIR", default=given, help=OPTION_HELP["records_dir"])
    parser.add_argument("--replay-delay", type=float, metavar="SEC", default=given, help=OPTION_HELP["replay_delay"])
    parser.add_argument("--gui-delay", type=float, metavar="SEC", default=given, help=OPTION_HELP["gui_delay"])
    parser.set_defaults(_defaults=defaults)
    return parser


def parse_args(argv, defaults: dict) -> argparse.Namespace:
    """Parse ``argv``; a broken command line raises SystemExit(2) like argparse."""
    return build_parser(defaults).parse_args(argv)


def resolve(argv, defaults: dict) -> "RunConfig":
    """Combine the command line with ``defaults`` into a checked RunConfig.

    Raises UsageError (the caller exits with code 2) or AgentLoadError for a
    bad agent specification.
    """
    try:
        namespace = parse_args(list(argv), defaults)
    except SystemExit as exc:  # argparse printed its usage text already
        if exc.code in (0, None):  # --help
            raise
        raise UsageError("Use --help to see all options.") from exc

    values = dict(defaults)
    given_keys = set()
    for key, value in vars(namespace).items():
        if key != "_defaults" and value is not argparse.SUPPRESS:
            values[key] = value
            given_keys.add(key)

    if "no_record" in given_keys and "record_file" in given_keys and values["no_record"] and values["record_file"]:
        raise UsageError("--no-record and --record-file cannot be used together.")
    if float(values["replay_delay"]) < 0:
        raise UsageError("--replay-delay must not be negative.")
    if float(values["gui_delay"]) < 0:
        raise UsageError("--gui-delay must not be negative.")
    if values["replay"]:
        agents = ()
    else:
        validate_match_settings(
            int(values["rows"]), int(values["cols"]), float(values["time_limit"]), int(values["max_no_progress"])
        )
        agents = tuple(AgentSpec.parse(values[key]) for key in ("agent1", "agent2"))

    return RunConfig(
        headless=bool(values["headless"]),
        replay=values["replay"],
        agents=agents,
        rows=int(values["rows"]),
        cols=int(values["cols"]),
        time_limit=float(values["time_limit"]),
        max_no_progress=int(values["max_no_progress"]),
        record=not values["no_record"],
        record_file=values.get("record_file"),
        records_dir=values["records_dir"],
        replay_delay=float(values["replay_delay"]),
        gui_delay=float(values["gui_delay"]),
    )


def validate_match_settings(rows: int, cols: int, time_limit: float, max_no_progress: int) -> None:
    if not 2 <= rows <= 26 or not 2 <= cols <= 26:
        raise UsageError("--rows and --cols must be between 2 and 26.")
    if not math.isfinite(time_limit) or time_limit <= 0:
        raise UsageError("--time-limit must be a finite, positive number of seconds.")
    if max_no_progress < 1:
        raise UsageError("DEFAULTS['max_no_progress'] must be at least 1.")


@dataclass
class RunConfig:
    headless: bool = False
    replay: Optional[str] = None
    agents: tuple = ()  # (AgentSpec of player 1, AgentSpec of player 2)
    rows: int = 7
    cols: int = 7
    time_limit: float = 3.0
    max_no_progress: int = 30
    record: bool = True
    record_file: Optional[str] = None
    records_dir: str = "records"
    replay_delay: float = 0.8
    gui_delay: float = 1.0
    extra: dict = field(default_factory=dict)

    @property
    def board_size(self) -> tuple:
        return self.rows, self.cols

    def record_path(self, now: Optional[datetime.datetime] = None) -> Optional[str]:
        """Where the record goes (None when recording is off)."""
        if not self.record:
            return None
        if self.record_file:
            return self.record_file
        now = now or datetime.datetime.now()
        return os.path.join(self.records_dir, f"{RECORD_PREFIX}_{now.strftime(TIME_FORMAT)}.json")

    def settings_dict(self) -> dict:
        return {
            "rows": self.rows,
            "cols": self.cols,
            "time_limit": self.time_limit,
            "max_no_progress": self.max_no_progress,
        }

    def agents_dict(self) -> dict:
        """The agents of the record: file path (relative to the project when possible) and class."""
        info = {}
        for player, spec in enumerate(self.agents, start=1):
            path = os.path.relpath(spec.path, PROJECT_ROOT) if _under(spec.path, PROJECT_ROOT) else spec.path
            info[player] = {"file": path.replace("\\", "/"), "class": spec.class_name}
        return info


def _under(path, folder) -> bool:
    try:
        return not os.path.relpath(os.path.abspath(path), os.path.abspath(folder)).startswith("..")
    except ValueError:  # different drives on Windows
        return False
