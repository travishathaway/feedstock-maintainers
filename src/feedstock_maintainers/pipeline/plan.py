"""Choosing steps for a run and turning each into its exact `fsm …` command line."""

from __future__ import annotations

import difflib
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import click

from .. import config as fsm_config
from .steps import GROUPS, PRIVATE_FILES, STEPS, STEPS_BY_NAME, RunContext, Skip, Step, producers


class PlanError(Exception):
    """The requested run can't be planned (unknown step, missing input, ...)."""


@dataclass(frozen=True)
class PlannedStep:
    step: Step
    args: tuple[str, ...] | None  # after `fsm --data-dir … `; None when skipped
    skip_reason: str | None = None

    @property
    def skipped(self) -> bool:
        return self.args is None


# ── choosing steps ───────────────────────────────────────────────────────────


def _resolve_names(names: Iterable[str], what: str) -> list[Step]:
    chosen: list[Step] = []
    for name in names:
        if name in STEPS_BY_NAME:
            chosen.append(STEPS_BY_NAME[name])
        elif name in GROUPS:
            group = [step for step in STEPS if step.group == name]
            # A group's opt-in steps only come along when the group has nothing else (`site`).
            regular = [step for step in group if not step.opt_in]
            chosen.extend(regular or group)
        else:
            close = difflib.get_close_matches(name, [*STEPS_BY_NAME, *GROUPS], n=3)
            hint = f" Did you mean: {', '.join(close)}?" if close else ""
            raise PlanError(
                f"unknown {what} {name!r}.{hint} See `fsm steps` for the steps and groups."
            )
    return chosen


def select_steps(
    names: Iterable[str] = (),
    *,
    from_step: str | None = None,
    until_step: str | None = None,
    skip: Iterable[str] = (),
    with_backfill: bool = False,
    site: bool = False,
    with_deps: bool = False,
    data_dir: Path | None = None,
) -> tuple[Step, ...]:
    """The steps to run, in pipeline order.

    No names: every step that isn't opt-in, plus the backfill/site steps when asked for. Named
    steps and groups run on their own; `with_deps` adds the steps that make any of their inputs
    not yet in `data_dir`.
    """
    names = list(names)
    if names:
        wanted = set(_resolve_names(names, "step or group"))
    else:
        wanted = {step for step in STEPS if not step.opt_in}
    if with_backfill:
        wanted.add(STEPS_BY_NAME["fetch-maintainer-history-backfill"])
    if site:
        wanted.add(STEPS_BY_NAME["generate-site-data"])

    if with_deps:
        made = producers()
        pending = list(wanted)
        while pending:
            step = pending.pop()
            for name in step.inputs:
                producer = made.get(name)
                on_disk = data_dir is not None and (data_dir / name).exists()
                if producer is None or producer in wanted:
                    continue
                if on_disk and name not in PRIVATE_FILES:
                    continue
                wanted.add(producer)
                pending.append(producer)

    order = [step for step in STEPS if step in wanted]
    for bound, position in (("--from", from_step), ("--until", until_step)):
        if position is not None and position not in STEPS_BY_NAME:
            close = difflib.get_close_matches(position, STEPS_BY_NAME, n=3)
            hint = f" Did you mean: {', '.join(close)}?" if close else ""
            raise PlanError(
                f"{bound} takes a step name, not {position!r}.{hint} See `fsm steps` for the steps."
            )
    if from_step is not None:
        start = STEPS.index(STEPS_BY_NAME[from_step])
        order = [step for step in order if STEPS.index(step) >= start]
    if until_step is not None:
        end = STEPS.index(STEPS_BY_NAME[until_step])
        order = [step for step in order if STEPS.index(step) <= end]

    skipped = set(_resolve_names(skip, "--skip step or group"))
    return tuple(step for step in order if step not in skipped)


# ── command lines ────────────────────────────────────────────────────────────


def command_for(root: click.Group, step: Step) -> click.Command:
    group_name, command_name = step.command
    group = root.commands[group_name]
    assert isinstance(group, click.Group)
    return group.commands[command_name]


def _long_flag(param: click.Option) -> str:
    return next((opt for opt in param.opts if opt.startswith("--")), param.opts[0])


def render_args(command: click.Command, step: Step, values: Mapping[str, Any]) -> tuple[str, ...]:
    """`values` ({parameter name: value}) as the command's command-line arguments."""
    params = {p.name: p for p in command.params if isinstance(p, click.Option)}
    args: list[str] = list(step.command)
    for name, value in values.items():
        param = params.get(name)
        if param is None:
            raise PlanError(f"{step.name}: `fsm {step.command_line}` has no option for {name!r}")
        if value is None:
            continue
        if param.is_flag and not param.count:
            if value:
                args.append(_long_flag(param))
            elif param.secondary_opts:
                args.append(param.secondary_opts[0])
            continue
        for item in value if param.multiple else [value]:
            args += [_long_flag(param), str(item)]
    return tuple(args)


def plan_run(
    root: click.Group,
    steps: Iterable[Step],
    ctx: RunContext,
    overrides: Mapping[str, Mapping[str, Any]] | None = None,
) -> list[PlannedStep]:
    """Each step's command line for this run (or why it has nothing to do)."""
    planned: list[PlannedStep] = []
    for step in steps:
        options = step.options(ctx, step) if step.options is not None else {}
        if isinstance(options, Skip):
            planned.append(PlannedStep(step, None, options.reason))
            continue
        values: dict[str, Any] = {name: ctx.data_dir / file for name, file in step.files.items()}
        values.update(options)
        values.update((overrides or {}).get(step.name, {}))
        planned.append(PlannedStep(step, render_args(command_for(root, step), step, values)))
    return planned


def missing_inputs(plan: list[PlannedStep], data_dir: Path) -> list[str]:
    """Required inputs that neither exist yet nor are made earlier in this run."""
    problems: list[str] = []
    made_in_run: set[str] = set()
    made_by = producers()
    for planned in plan:
        step = planned.step
        if not planned.skipped:
            for name in step.inputs:
                # Private files are deleted when a run starts, so they must be made in it.
                exists = (data_dir / name).exists() and name not in PRIVATE_FILES
                if name in made_in_run or exists:
                    continue
                producer = made_by.get(name)
                fix = (
                    f"run `fsm run {producer.name}` first, or add --with-deps"
                    if producer is not None
                    else "it is not made by any step"
                )
                problems.append(f"{step.name} needs {data_dir / name}: {fix}")
            made_in_run.update(step.outputs)
        made_in_run.update(step.placeholders)
    return problems


# ── [pipeline.steps.<step>] in fsm.toml ──────────────────────────────────────


def step_overrides(config: fsm_config.Config, root: click.Group) -> dict[str, dict[str, Any]]:
    """Check `[pipeline.steps.*]` (and `[pipeline] skip`) against the steps and their commands."""
    where = f"{config.path}: [pipeline]"
    skip = config.pipeline.get("skip", [])
    for name in skip if isinstance(skip, list) else []:
        if name not in STEPS_BY_NAME and name not in GROUPS:
            raise fsm_config.ConfigError(f"{where}: skip: no step or group called {name!r}")

    base = config.path.parent if config.path is not None else Path.cwd()
    checked: dict[str, dict[str, Any]] = {}
    for name, options in config.pipeline_steps.items():
        step = STEPS_BY_NAME.get(name)
        if step is None:
            close = difflib.get_close_matches(name, STEPS_BY_NAME, n=3)
            hint = f" (did you mean {', '.join(close)}?)" if close else ""
            raise fsm_config.ConfigError(f"{where}: steps: no step called {name!r}{hint}")
        values = fsm_config.check_command_options(
            command_for(root, step),
            options,
            base,
            f"{config.path}: [pipeline.steps.{name}]",
            f"fsm {step.command_line}",
        )
        clash = sorted(set(values) & set(step.files))
        if clash:
            raise fsm_config.ConfigError(
                f"{config.path}: [pipeline.steps.{name}]: {clash[0]!r} is a data file the "
                "pipeline places itself; change the data folder instead"
            )
        checked[name] = values
    return checked
