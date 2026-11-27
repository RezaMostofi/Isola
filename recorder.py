"""Saving a match to a JSON record file while it is played.

The record is rewritten from the authoritative match state after every turn
(atomic replace), so the file on disk is always complete up to the last
event even when the program is interrupted.  A record without a ``result``
belongs to a match that was not finished.
"""

from __future__ import annotations

import datetime
import json
import math
import os

FORMAT_VERSION = 1
RECORD_PREFIX = "isola_env_record"
TIME_FORMAT = "%Y%m%d_%H%M%S"


def json_safe(value, depth: int = 0):
    """Convert a raw agent decision into something json.dumps accepts."""
    if depth > 10:
        return repr(value)
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else str(value)
    if isinstance(value, dict):
        return {str(key): json_safe(item, depth + 1) for key, item in list(value.items())[:1000]}
    if isinstance(value, (list, tuple, set)):
        return [json_safe(item, depth + 1) for item in list(value)[:5000]]
    return repr(value)


def default_record_path(records_dir: str, now: datetime.datetime | None = None) -> str:
    """``records_dir/isola_env_record_YYYYMMDD_HHMMSS.json`` for the start time."""
    now = now or datetime.datetime.now()
    return os.path.join(records_dir, f"{RECORD_PREFIX}_{now.strftime(TIME_FORMAT)}.json")


def unique_path(path: str) -> str:
    """A path that does not exist yet: adds ``_1``, ``_2`` ... before the suffix.

    A directory in the way is left alone so that the write fails on it.
    """
    if not os.path.isfile(path):
        return path
    root, ext = os.path.splitext(path)
    counter = 1
    while True:
        candidate = f"{root}_{counter}{ext}"
        if not os.path.exists(candidate):
            return candidate
        counter += 1


class RecordWriter:
    """Writes one record file incrementally.

    Any write problem is reported once on the console and disables the
    recording; the match itself is never stopped by it.
    """

    def __init__(self, path: str, settings: dict, agents: dict, initial, started_at=None):
        self.requested_path = path
        self.settings = json_safe(settings)
        self.agents = {str(k): json_safe(v) for k, v in agents.items()}
        self._failed = False
        self.path = None
        self._data = {
            "format_version": FORMAT_VERSION,
            "started_at": (started_at or datetime.datetime.now()).isoformat(timespec="seconds"),
            "finished_at": None,
            "settings": self.settings,
            "agents": self.agents,
            "initial_state": json_safe(initial),
            "events": [],
            "result": None,
            "stats": None,
        }

    # --- lifecycle -------------------------------------------------------
    def start(self) -> bool:
        """Create the folder and the file.  Returns False when recording is impossible."""
        try:
            folder = os.path.dirname(os.path.abspath(self.requested_path))
            os.makedirs(folder, exist_ok=True)
            self.path = unique_path(self.requested_path)
            return self._write()
        except Exception as exc:
            return self._fail(exc)

    def append(self, event: dict) -> bool:
        self._data["events"].append(json_safe(event))
        return self._write()

    def finish(self, result: dict, stats: dict) -> bool:
        self._data["result"] = json_safe(result)
        self._data["stats"] = json_safe(stats)
        self._data["finished_at"] = datetime.datetime.now().isoformat(timespec="seconds")
        return self._write()

    @property
    def failed(self) -> bool:
        return self._failed

    # --- internals -------------------------------------------------------
    def _write(self) -> bool:
        if self._failed:
            return False
        tmp_path = self.path + ".tmp"
        try:
            text = json.dumps(self._data, indent=2, ensure_ascii=False)
            with open(tmp_path, "w", encoding="utf-8") as handle:
                handle.write(text)
            os.replace(tmp_path, self.path)
            return True
        except Exception as exc:
            try:
                os.remove(tmp_path)
            except OSError:
                pass
            return self._fail(exc)

    def _fail(self, exc: Exception) -> bool:
        self._failed = True
        print(f"[record] Could not write the record file '{self.requested_path}': {exc}. Recording is disabled.")
        return False
