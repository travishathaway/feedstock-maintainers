"""What `fsm run` shows while it works.

No outer `rich.live.Live`: every step prints its own progress bars as it always has, and the
reporter only adds a header, a rule per step, a one-line result after it and a summary.
"""

from __future__ import annotations

import os
import shlex
from collections.abc import Sequence
from pathlib import Path

from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from .plan import PlannedStep
from .runner import RunResult, StepResult

_MARKS = {
    "ok": ("✓", "green"),
    "warned": ("⚠", "yellow"),
    "skipped": ("-", "dim"),
    "failed": ("✗", "red"),
    "blocked": ("✗", "red"),
    "not run": ("·", "dim"),
}


def format_duration(seconds: float) -> str:
    seconds = round(seconds)
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f"{hours}h{minutes:02d}m"
    if minutes:
        return f"{minutes}m{secs:02d}s"
    return f"{secs}s"


def format_size(size: int | None) -> str:
    if size is None:
        return "missing"
    value = float(size)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    raise AssertionError("unreachable")


def command_text(prefix: Sequence[str], args: Sequence[str]) -> str:
    return shlex.join(["fsm", *prefix, *args])


class RichReporter:
    def __init__(self, console: Console | None = None, prefix: Sequence[str] = ()) -> None:
        self.console = console or Console()
        self.prefix = tuple(prefix)

    # ── before the run ─────────────────────────────────────────────────────────
    def header(
        self,
        plan: list[PlannedStep],
        *,
        settings: list[tuple[str, str]],
        dry_run: bool,
    ) -> None:
        grid = Table.grid(padding=(0, 2))
        grid.add_column(style="bold")
        grid.add_column(overflow="fold")
        for label, value in settings:
            grid.add_row(label, value)

        steps = Table.grid(padding=(0, 2))
        steps.add_column(justify="right", style="dim")
        steps.add_column()
        steps.add_column(style="dim", overflow="fold")
        for index, planned in enumerate(plan, start=1):
            note = f"skip: {planned.skip_reason}" if planned.skipped else planned.step.summary
            name = Text(planned.step.name, style="dim" if planned.skipped else "")
            steps.add_row(f"{index}", name, note)

        title = "fsm run — dry run" if dry_run else "fsm run"
        self.console.print(Panel.fit(grid, title=title, title_align="left"))
        self.console.print(steps)

    def dry_run(self, plan: list[PlannedStep]) -> None:
        self.console.print("\n[bold]Commands this run would execute, in order:[/]")
        for planned in plan:
            if planned.skipped:
                self.console.print(
                    f"[dim]# {planned.step.name}: skipped ({planned.skip_reason})[/]"
                )
            else:
                assert planned.args is not None
                self.console.print(
                    command_text(self.prefix, planned.args),
                    markup=False,
                    highlight=False,
                    soft_wrap=True,
                )

    # ── during the run ─────────────────────────────────────────────────────────
    def step_started(self, index: int, total: int, planned: PlannedStep) -> None:
        self.console.print()
        self.console.rule(
            f"[bold][{index}/{total}] {planned.step.name}[/]  [dim]{planned.step.summary}[/]",
            align="left",
        )
        if planned.args is not None:
            self.console.print(
                Text(f"$ {command_text(self.prefix, planned.args)}", style="dim"), soft_wrap=True
            )

    def step_finished(self, index: int, total: int, result: StepResult) -> None:
        mark, style = _MARKS[result.status]
        line = Text(f"{mark} {result.step.name}", style=f"bold {style}")
        if result.status in ("ok", "warned", "failed"):
            line.append(f"  {format_duration(result.duration)}", style="dim")
        if result.status == "ok" and result.outputs:
            made = ", ".join(f"{name} ({format_size(size)})" for name, size in result.outputs)
            line.append(f"  → {made}")
        if result.status == "warned":
            line.append(f"  warning, previous output kept: {result.message}", style="yellow")
            if os.environ.get("GITHUB_ACTIONS") == "true":  # an annotation on the workflow run
                print(f"::warning::{result.step.name} failed; keeping the previous output")
        elif result.status in ("failed", "blocked"):
            line.append(f"  {result.message}", style="red")
        elif result.status == "skipped":
            line.append(f"  skipped: {result.message}", style="dim")
        self.console.print(line)

    def exception(self) -> None:
        self.console.print_exception(max_frames=8)

    # ── after the run ──────────────────────────────────────────────────────────
    def summary(self, run: RunResult, data_dir: Path) -> None:
        table = Table(title="Summary", title_justify="left", show_edge=False)
        table.add_column("", width=1)
        table.add_column("Step")
        table.add_column("Status")
        table.add_column("Time", justify="right")
        table.add_column("Note", overflow="fold")
        for result in run.results:
            mark, style = _MARKS[result.status]
            note = result.message or ""
            if result.status == "ok":
                note = ", ".join(name for name, _ in result.outputs)
            time_text = format_duration(result.duration) if result.duration else ""
            table.add_row(
                Text(mark, style=style),
                result.step.name,
                Text(result.status, style=style),
                time_text,
                note,
            )
        self.console.print()
        self.console.print(table)

        total = format_duration((run.finished_at - run.started_at).total_seconds())
        counts = ", ".join(
            f"{run.count(status)} {status}"
            for status in ("ok", "warned", "skipped", "failed", "blocked", "not run")
            if run.count(status)
        )
        if run.interrupted:
            self.console.print(f"\n[bold red]Interrupted[/] after {total} ({counts}).")
        elif run.ok:
            self.console.print(f"\n[bold green]Done[/] in {total} ({counts}). Data in {data_dir}")
        else:
            self.console.print(f"\n[bold red]Failed[/] after {total} ({counts}).")
