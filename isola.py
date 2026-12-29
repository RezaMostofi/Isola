"""Isola game environment: the entry point.

    python isola.py                    play one game with a window
    python isola.py --headless          ... printed on the console
    python isola.py --replay RECORD    show a saved record again
    python isola.py tournament --help manage and run tournaments

Students only write ``MyAgent`` in ``agent.py``; see docs/README.md for
everything else.  Edit DEFAULTS below to change the standard setup; options
given on the command line always win over DEFAULTS.
"""

from __future__ import annotations

import sys

import config as config_module
from agent_loader import AgentLoadError

DEFAULTS = {
    # agents: "file.py:ClassName" (a plain path means class MyAgent)
    "agent1": "agent.py:MyAgent",
    "agent2": "greedy_agent.py:GreedyAgent",
    # seconds each agent may think per turn
    "time_limit": 3.0,
    # board size
    "rows": 7,
    "cols": 7,
    # turns in a row without a valid move before the game ends without a winner
    "max_no_progress": 30,
    # recording (records/isola_env_record_<start time>.json by default)
    "no_record": False,
    "record_file": None,
    "records_dir": "records",
    # modes
    "headless": False,
    "replay": None,
    "replay_delay": 0.8,
    # seconds a finished turn stays highlighted in the window
    "gui_delay": 1.0,
}


def main(argv=None, defaults=None) -> int:
    """Run the program; returns the exit code (0 ok, 1 error, 2 usage)."""
    defaults = DEFAULTS if defaults is None else defaults
    argv = sys.argv[1:] if argv is None else list(argv)
    if argv[:1] == ["tournament"]:
        from tournament import run_cli

        return run_cli(argv[1:], defaults)
    try:
        run_config = config_module.resolve(argv, defaults)
    except config_module.UsageError as exc:
        print(f"Error: {exc.message}", file=sys.stderr)
        return 2
    except AgentLoadError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2

    from app import run  # keeps the import of this file light (worker processes)

    return run(run_config)


if __name__ == "__main__":
    sys.exit(main())
