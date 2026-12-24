"""`.fsm-pipeline-state.json`: what each step did last time, kept in the data folder.

It is how `--since auto` knows when a step last succeeded, and what `fsm status` reports.
It lives next to the data (and is archived with it in CI), so it always describes that data.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .steps import SINCE_BUFFER

STATE_FILENAME = ".fsm-pipeline-state.json"
_VERSION = 1


def now() -> datetime:
    return datetime.now(UTC)


def format_time(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_time(text: str) -> datetime:
    """An ISO-8601 timestamp (`Z` allowed); naive ones are taken as UTC."""
    moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
    return moment if moment.tzinfo is not None else moment.replace(tzinfo=UTC)


class State:
    def __init__(self, data_dir: Path, data: dict[str, Any] | None = None) -> None:
        self.path = data_dir / STATE_FILENAME
        self.data: dict[str, Any] = data or {"version": _VERSION, "steps": {}}

    @classmethod
    def load(cls, data_dir: Path) -> State:
        path = data_dir / STATE_FILENAME
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return cls(data_dir)
        except (OSError, ValueError):
            # A damaged state file only costs `--since auto` its memory; never block a run.
            return cls(data_dir)
        if not isinstance(data, dict) or data.get("version") != _VERSION:
            return cls(data_dir)
        data.setdefault("steps", {})
        return cls(data_dir, data)

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        tmp.replace(self.path)

    def step(self, name: str) -> dict[str, Any]:
        return self.data["steps"].get(name, {})

    def record_step(
        self,
        name: str,
        *,
        status: str,
        started_at: datetime,
        duration: float,
        message: str | None,
    ) -> None:
        entry = dict(self.step(name))
        entry.update(
            status=status,
            started_at=format_time(started_at),
            duration_seconds=round(duration, 1),
            message=message,
        )
        if status in ("ok", "warned"):
            entry["succeeded_at"] = format_time(started_at)
        self.data["steps"][name] = entry

    def record_run(self, *, started_at: datetime, finished_at: datetime, status: str) -> None:
        self.data["last_run"] = {
            "started_at": format_time(started_at),
            "finished_at": format_time(finished_at),
            "status": status,
        }

    def since_for(self, name: str) -> str | None:
        """`--since` for a step: its last successful start, less a safety buffer."""
        succeeded_at = self.step(name).get("succeeded_at")
        if not succeeded_at:
            return None
        try:
            return format_time(parse_time(succeeded_at) - SINCE_BUFFER)
        except ValueError:
            return None
