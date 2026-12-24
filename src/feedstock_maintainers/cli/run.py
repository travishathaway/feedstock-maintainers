"""`run`, `status` and `steps`: the whole data pipeline in one command."""

from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path

import rich_click as click
from rich.console import Console
from rich.table import Table
from rich.text import Text

from .. import config as fsm_config
from ..pipeline import (
    GROUPS,
    STEPS,
    STEPS_BY_NAME,
    PlanError,
    RunContext,
    State,
    missing_inputs,
    plan_run,
    run_plan,
    select_steps,
    step_overrides,
)
from ..pipeline.report import RichReporter, format_duration, format_size
from ..pipeline.state import STATE_FILENAME, format_time, now, parse_time
from ..pipeline.steps import DEFAULT_PLATFORMS, FULL_ROUTINES, TEAM_TOKEN_ENV, producers
from ._shared import CONFIG_META, DATA_DIR_META

DEFAULT_RUN_DATA_DIR = Path("data")
SINCE_STEPS = ("fetch-feedstocks", "fetch-feedstock-activity", "fetch-feedstock-health-signals")


def _data_dir(ctx: click.Context) -> Path:
    """`fsm run`'s data folder: --data-dir / FSM_DATA_DIR / fsm.toml, else ./data."""
    return ctx.meta.get(DATA_DIR_META) or DEFAULT_RUN_DATA_DIR


class Since(click.ParamType):
    """`auto`, `none` or an ISO-8601 timestamp (normalised to UTC `…Z`)."""

    name = "auto|none|TIMESTAMP"

    def convert(self, value, param, ctx):
        if isinstance(value, str) and value in ("auto", "none"):
            return value
        try:
            return format_time(parse_time(value))
        except (TypeError, ValueError, AttributeError):
            self.fail(f"{value!r} is not auto, none or an ISO-8601 timestamp", param, ctx)


def _since_values(since: str, state: State) -> tuple[dict[str, str | None], str]:
    if since == "auto":
        values = {name: state.since_for(name) for name in SINCE_STEPS}
        if not any(values.values()):
            return values, "auto: no earlier run recorded, so everything is fetched"
        return values, "auto: each step's last success minus 10 min"
    if since == "none":
        return dict.fromkeys(SINCE_STEPS), "none: everything is fetched"
    return dict.fromkeys(SINCE_STEPS, since), since


@click.command("run")
@click.argument("names", nargs=-1, metavar="[STEP|GROUP]...")
@click.option("--from", "from_step", metavar="STEP", help="Start at this step (in pipeline order).")
@click.option("--until", "until_step", metavar="STEP", help="Stop after this step.")
@click.option(
    "--skip", multiple=True, metavar="STEP|GROUP", help="Leave out a step or group. Repeatable."
)
@click.option(
    "--with-deps",
    is_flag=True,
    default=False,
    help="Also run the steps that make any input of the chosen steps that isn't there yet.",
)
@click.option(
    "--since",
    type=Since(),
    default="auto",
    show_default=True,
    help="Only re-fetch what changed since: `auto` (each step's last successful start, from "
    f"{STATE_FILENAME} in the data folder, less 10 minutes), `none` (everything), or an "
    "ISO-8601 timestamp.",
)
@click.option(
    "--full",
    multiple=True,
    type=click.Choice(FULL_ROUTINES),
    help="Collect this top-tier routine in full instead of incrementally (expensive). "
    "Without it and without a --since, these routines are skipped. Repeatable.",
)
@click.option(
    "--force", is_flag=True, default=False, help="Pass --force to every step that takes it."
)
@click.option(
    "--force-step",
    "force_steps",
    multiple=True,
    metavar="STEP",
    help="Pass --force to this step only. Repeatable.",
)
@click.option(
    "--platform",
    "-p",
    "platforms",
    multiple=True,
    help="conda-forge platform for the repodata steps. Repeatable. Default: `[repodata] "
    f"platforms` in fsm.toml, else {' '.join(DEFAULT_PLATFORMS)}.",
)
@click.option(
    "--with-backfill/--no-with-backfill",
    default=False,
    help="Also rebuild the maintainer history from scratch (one-off, slow).",
)
@click.option(
    "--site/--no-site", default=False, help="Also write the web app's data (generate site-data)."
)
@click.option(
    "--keep-going/--stop-on-error",
    default=False,
    help="After a failed step, go on with the steps that don't need its output.",
)
@click.option(
    "--dry-run", is_flag=True, default=False, help="Show the plan and the commands; run nothing."
)
@click.pass_context
def run(
    ctx: click.Context,
    names: tuple[str, ...],
    from_step: str | None,
    until_step: str | None,
    skip: tuple[str, ...],
    with_deps: bool,
    since: str,
    full: tuple[str, ...],
    force: bool,
    force_steps: tuple[str, ...],
    platforms: tuple[str, ...],
    with_backfill: bool,
    site: bool,
    keep_going: bool,
    dry_run: bool,
) -> None:
    """Collect and process all the website's data, one step at a time, in the right order.

    Runs the same `fsm fetch …`/`fsm generate …` commands you can run by hand, in the order
    .github/workflows/update.yml uses, serially (they share GitHub's rate limit). Every file
    goes in the data folder (default ./data). Name steps or groups to run only those; see
    `fsm steps`. A failed step stops the run unless --keep-going; the open-PR and CI snapshots
    only warn and keep their previous file.

    Defaults for these options can be set under [pipeline] in fsm.toml.
    """
    console = Console()
    root = ctx.find_root().command
    assert isinstance(root, click.Group)
    config: fsm_config.Config = ctx.meta[CONFIG_META]
    data_dir = _data_dir(ctx)
    state = State.load(data_dir)

    since_values, since_text = _since_values(since, state)
    run_ctx = RunContext(
        data_dir=data_dir,
        since=since_values,
        force=force,
        force_steps=frozenset(force_steps),
        full=frozenset(full),
        platforms=platforms or config.platforms or DEFAULT_PLATFORMS,
        site_output_dir=config.site_output_dir,
    )
    try:
        unknown = [name for name in force_steps if name not in STEPS_BY_NAME]
        if unknown:
            raise PlanError(f"--force-step: no step called {unknown[0]!r} (see `fsm steps`)")
        overrides = step_overrides(config, root)
        steps = select_steps(
            names,
            from_step=from_step,
            until_step=until_step,
            skip=skip,
            with_backfill=with_backfill,
            site=site,
            with_deps=with_deps,
            data_dir=data_dir,
        )
        plan = plan_run(root, steps, run_ctx, overrides)
    except (PlanError, fsm_config.ConfigError) as exc:
        raise click.UsageError(str(exc)) from exc
    if not plan:
        raise click.UsageError("nothing to run: every chosen step was left out")

    # Each step runs as `fsm <prefix> <group> <command> …`, with the same data folder and
    # config file as this run.
    prefix = ["--data-dir", str(data_dir)]
    prefix += ["--config", str(config.path)] if config.path else ["--no-config"]
    reporter = RichReporter(console, prefix)

    settings = [
        ("data folder", str(data_dir)),
        ("config", str(config.path) if config.path else "none"),
        ("since", since_text),
        ("GitHub token", "set" if _env("GITHUB_TOKEN") else "not set (slow, anonymous limits)"),
        (TEAM_TOKEN_ENV, "set" if _env(TEAM_TOKEN_ENV) else "not set (uses GITHUB_TOKEN)"),
        ("platforms", " ".join(run_ctx.platforms)),
    ]
    if full:
        settings.append(("full", " ".join(full)))
    if force or force_steps:
        settings.append(("force", "every step" if force else " ".join(force_steps)))
    reporter.header(plan, settings=settings, dry_run=dry_run)

    problems = missing_inputs(plan, data_dir)
    if dry_run:
        for problem in problems:
            console.print(f"[yellow]Would fail:[/] {problem}")
        reporter.dry_run(plan)
        return
    if problems:
        raise click.ClickException(
            "some steps can't run, so nothing was started:\n  " + "\n  ".join(problems)
        )

    result = run_plan(
        root,
        plan,
        data_dir=data_dir,
        prefix=prefix,
        reporter=reporter,
        state=state,
        keep_going=keep_going,
    )
    reporter.summary(result, data_dir)
    if result.interrupted:
        ctx.exit(130)
    if not result.ok:
        ctx.exit(1)


def _env(name: str) -> bool:
    return bool(os.environ.get(name))


def _age(moment: datetime) -> str:
    seconds = (now() - moment).total_seconds()
    return "just now" if seconds < 60 else f"{format_duration(seconds)} ago"


@click.command("status")
@click.pass_context
def status(ctx: click.Context) -> None:
    """Show each data file: which step makes it, its size, its age, and how that step last went."""
    console = Console()
    data_dir = _data_dir(ctx)
    state = State.load(data_dir)

    table = Table(title=f"Data in {data_dir}", title_justify="left", show_edge=False)
    table.add_column("Step", style="bold")
    table.add_column("File")
    table.add_column("Size", justify="right")
    table.add_column("Updated")
    table.add_column("Last run")
    for step in STEPS:
        entry = state.step(step.name)
        last = ""
        if entry:
            when = entry.get("started_at")
            last = entry.get("status", "")
            if when:
                last += f", {_age(parse_time(when))}"
        for index, name in enumerate(step.outputs or ("",)):
            path = data_dir / name
            size = format_size(_size(path)) if name else ""
            updated = ""
            if name and path.exists():
                updated = _age(datetime.fromtimestamp(path.stat().st_mtime).astimezone())
            table.add_row(
                step.name if index == 0 else "",
                name or Text("(web/static/data/)", style="dim"),
                Text(size, style="red" if size == "missing" else ""),
                updated,
                last if index == 0 else "",
            )
    console.print(table)
    last_run = state.data.get("last_run")
    if last_run:
        console.print(
            f"\nLast `fsm run`: {last_run['status']}, started "
            f"{_age(parse_time(last_run['started_at']))}."
        )
    else:
        console.print(f"\nNo `fsm run` recorded in {data_dir} yet.")


def _size(path: Path) -> int | None:
    if path.is_file():
        return path.stat().st_size
    if path.is_dir():
        return sum(p.stat().st_size for p in path.rglob("*") if p.is_file())
    return None


@click.command("steps")
@click.option("--graph", is_flag=True, default=False, help="Print a mermaid flowchart instead.")
def steps_cmd(graph: bool) -> None:
    """List the pipeline's steps and groups in the order `fsm run` runs them."""
    console = Console()
    if graph:
        console.print(_mermaid(), markup=False, highlight=False)
        return
    table = Table(show_edge=False)
    table.add_column("#", justify="right", style="dim")
    table.add_column("Step", style="bold")
    table.add_column("Group")
    table.add_column("Reads", overflow="fold")
    table.add_column("Writes", overflow="fold")
    table.add_column("Notes", style="dim")
    for index, step in enumerate(STEPS, start=1):
        notes = []
        if step.opt_in:
            notes.append("opt-in")
        if step.soft:
            notes.append("warns on failure")
        reads = ", ".join([*step.inputs, *(f"({name})" for name in step.optional_inputs)])
        table.add_row(
            str(index), step.name, step.group, reads, ", ".join(step.outputs), ", ".join(notes)
        )
    console.print(table)
    console.print(f"\nGroups: {', '.join(GROUPS)}. (file) = read if present.")


def _mermaid() -> str:
    made = producers()
    lines = ["flowchart TD"]
    for step in STEPS:
        node = step.name.replace("-", "_")
        lines.append(f"  {node}[{step.command_line}]")
    for step in STEPS:
        node = step.name.replace("-", "_")
        for name, arrow in [
            *((name, "-->") for name in step.inputs),
            *((name, "-.->") for name in step.optional_inputs),
        ]:
            producer = made.get(name)
            if producer is not None and producer is not step:
                lines.append(f"  {producer.name.replace('-', '_')} {arrow} {node}")
    return "\n".join(dict.fromkeys(lines))
