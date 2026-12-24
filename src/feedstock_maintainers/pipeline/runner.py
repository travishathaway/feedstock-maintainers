"""Running a planned pipeline: one step at a time, in order."""

from __future__ import annotations

import os
import time
from collections.abc import Callable, Iterator, Sequence, Set
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import click

from .plan import PlannedStep
from .state import State, now
from .steps import PRIVATE_FILES, Step

# ok: ran and succeeded · warned: a soft step failed, the previous output is kept ·
# skipped: nothing to do this run · failed: a step failed · blocked: an input is missing
# because an earlier step failed (--keep-going) · not run: the run stopped before it.
STATUSES = ("ok", "warned", "skipped", "failed", "blocked", "not run")


class StepFailed(Exception):
    """A step's command failed; the message says how."""


class Interrupted(Exception):
    """The user stopped the run (Ctrl-C)."""


@dataclass
class StepResult:
    step: Step
    status: str
    duration: float = 0.0
    message: str | None = None
    outputs: list[tuple[str, int | None]] = field(default_factory=list)  # (name, size)


@dataclass
class RunResult:
    started_at: datetime
    finished_at: datetime
    results: list[StepResult]
    interrupted: bool = False

    @property
    def ok(self) -> bool:
        return not self.interrupted and all(
            r.status in ("ok", "warned", "skipped") for r in self.results
        )

    def count(self, status: str) -> int:
        return sum(1 for r in self.results if r.status == status)


def invoke_fsm(root: click.Group, args: Sequence[str]) -> None:
    """Run `fsm <args>` in-process, turning every way it can fail into `StepFailed`."""
    try:
        rv = root.main(args=list(args), prog_name="fsm", standalone_mode=False)
    except click.exceptions.Abort as exc:  # Ctrl-C, as click reports it
        raise Interrupted from exc
    except KeyboardInterrupt as exc:
        raise Interrupted from exc
    except click.ClickException as exc:
        raise StepFailed(exc.format_message()) from exc
    except SystemExit as exc:
        if exc.code not in (0, None):
            raise StepFailed(f"exited with status {exc.code}") from exc
        return
    if isinstance(rv, int) and rv != 0:  # an explicit ctx.exit(n) under standalone_mode=False
        raise StepFailed(f"exited with status {rv}")


@contextmanager
def _token_from(env_name: str | None) -> Iterator[None]:
    """Run with GITHUB_TOKEN taken from `env_name`, when that variable is set."""
    value = os.environ.get(env_name) if env_name else None
    if not value:
        yield
        return
    previous = os.environ.get("GITHUB_TOKEN")
    os.environ["GITHUB_TOKEN"] = value
    try:
        yield
    finally:
        if previous is None:
            os.environ.pop("GITHUB_TOKEN", None)
        else:
            os.environ["GITHUB_TOKEN"] = previous


def _remove_private(data_dir: Path, keep: Set[str] = frozenset()) -> None:
    for name in PRIVATE_FILES:
        if name not in keep:
            (data_dir / name).unlink(missing_ok=True)


def _size(path: Path) -> int | None:
    if path.is_file():
        return path.stat().st_size
    if path.is_dir():
        return sum(p.stat().st_size for p in path.rglob("*") if p.is_file())
    return None


def run_plan(
    root: click.Group,
    plan: list[PlannedStep],
    *,
    data_dir: Path,
    prefix: Sequence[str],
    reporter,
    state: State,
    keep_going: bool = False,
    invoke: Callable[[click.Group, Sequence[str]], None] | None = None,
) -> RunResult:
    """Run every planned step in order; `prefix` goes before each step's arguments."""
    invoke = invoke or invoke_fsm
    data_dir.mkdir(parents=True, exist_ok=True)
    started_at = now()
    results: list[StepResult] = []
    interrupted = False
    stopped = False
    failed_outputs: set[str] = set()

    # PRIVACY: team membership never outlives the steps that need it, nor a failed run.
    _remove_private(data_dir)
    try:
        for index, planned in enumerate(plan, start=1):
            step = planned.step
            if stopped:
                results.append(StepResult(step, "not run"))
                continue
            reporter.step_started(index, len(plan), planned)

            if planned.skipped:
                result = StepResult(step, "skipped", message=planned.skip_reason)
            elif missing := [
                name
                for name in step.inputs
                if name in failed_outputs or not (data_dir / name).exists()
            ]:
                result = StepResult(step, "blocked", message=f"missing {', '.join(missing)}")
            else:
                assert planned.args is not None
                step_started = now()
                clock = time.monotonic()
                try:
                    with _token_from(step.token_env):
                        invoke(root, [*prefix, *planned.args])
                    status, message = "ok", None
                except Interrupted:
                    interrupted = True
                    status, message = "failed", "interrupted"
                except StepFailed as exc:
                    status, message = ("warned" if step.soft else "failed"), str(exc)
                except Exception as exc:  # a bug in a step must not lose the run summary
                    reporter.exception()
                    status = "warned" if step.soft else "failed"
                    message = f"{type(exc).__name__}: {exc}"
                duration = time.monotonic() - clock
                result = StepResult(step, status, duration, message)
                state.record_step(
                    step.name,
                    status=status,
                    started_at=step_started,
                    duration=duration,
                    message=message,
                )

            if result.status in ("ok", "warned", "skipped"):
                for name in step.placeholders:
                    path = data_dir / name
                    if not path.exists():
                        path.write_text("{}\n", encoding="utf-8")
            if result.status in ("failed", "blocked"):
                failed_outputs.update(step.outputs)
                stopped = interrupted or not keep_going
            result.outputs = [(name, _size(data_dir / name)) for name in step.outputs]

            # Delete private files as soon as no later step needs them.
            later = {name for p in plan[index:] if not p.skipped for name in p.step.inputs}
            _remove_private(data_dir, keep=later)

            results.append(result)
            reporter.step_finished(index, len(plan), result)
    finally:
        _remove_private(data_dir)
        finished_at = now()
        run = RunResult(started_at, finished_at, results, interrupted)
        state.record_run(
            started_at=started_at,
            finished_at=finished_at,
            status="ok" if run.ok else ("interrupted" if interrupted else "failed"),
        )
        state.save()
    return run
