"""The steps of the data pipeline, in the order `fsm run` runs them.

Each step is one existing `fsm fetch …`/`fsm generate …` command. The order is the one
`.github/workflows/update.yml` has always used; it is declared here, not computed, because some
steps deliberately read the *previous* run's output of a later step (e.g. `generate
maintainer-graph` uses the last `feedstock-activity.json`). `check_order` verifies that every
required input is made by an earlier step, so the declared order can't silently go wrong.

Every step runs serially: most of them share one GitHub rate limit.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path
from typing import Any

from ..package_about import DEFAULT_PLATFORMS

# Files that must never survive a run, be archived or be published (team membership).
PRIVATE_FILES: tuple[str, ...] = ("team-members.json",)

# The two expensive per-feedstock collectors `--full` can run in full (cold-start.yml's routines).
FULL_ROUTINES: tuple[str, ...] = ("feedstock-activity", "feedstock-health-signals")

# `--since auto` goes back this much further than the last successful start of a step, to cover
# clock skew and changes made while that run was going (the same buffer update.yml uses).
SINCE_BUFFER = timedelta(minutes=10)

# Incremental health-signal fetches are capped per run, so never-fetched or stale feedstocks are
# picked up gradually instead of in one burst.
HEALTH_SIGNALS_LIMIT = 600

TEAM_TOKEN_ENV = "TEAM_READ_TOKEN"


@dataclass(frozen=True)
class Skip:
    """A step that has nothing to do in this run, and why."""

    reason: str


@dataclass(frozen=True)
class RunContext:
    """What a run was asked to do; steps turn it into command-line options."""

    data_dir: Path
    since: Mapping[str, str | None] = field(default_factory=dict)  # step name -> --since value
    force: bool = False  # --force for every step that takes it
    force_steps: frozenset[str] = frozenset()  # ... or only for these steps
    full: frozenset[str] = frozenset()
    platforms: tuple[str, ...] = DEFAULT_PLATFORMS
    site_output_dir: Path | None = None

    def forces(self, step: Step) -> bool:
        return self.force or step.name in self.force_steps


Options = dict[str, Any]


# eq=False: steps are singletons, compared and hashed by identity (their dict fields aren't
# hashable).
@dataclass(frozen=True, eq=False)
class Step:
    name: str  # e.g. "fetch-maintainer-info"
    group: str  # maintainers | packages | health | prs | history | site
    command: tuple[str, str]  # ("fetch", "maintainer-info")
    summary: str
    # Data files (names inside the data folder) the step needs, may read, and writes.
    inputs: tuple[str, ...] = ()
    optional_inputs: tuple[str, ...] = ()
    outputs: tuple[str, ...] = ()
    # Path options always passed explicitly, so the pipeline (not a [commands] default) decides
    # where every file lives: {parameter name: data file name}.
    files: Mapping[str, str] = field(default_factory=dict)
    # Options for this run, or Skip. Keys are click parameter names.
    options: Callable[[RunContext, Step], Options | Skip] | None = None
    # A failure is a warning and the run goes on (the previous output is kept).
    soft: bool = False
    # Written as `{}` if still missing after the step, whether it ran, was skipped or failed
    # softly, so later steps always find them.
    placeholders: tuple[str, ...] = ()
    # Only run when asked for (by name, by a group of only opt-in steps, or by a flag).
    opt_in: bool = False
    # Run with GITHUB_TOKEN set to this variable's value, when it is set.
    token_env: str | None = None

    @property
    def command_line(self) -> str:
        return " ".join(self.command)


def _force(ctx: RunContext, step: Step) -> Options:
    return {"force": True} if ctx.forces(step) else {}


def _since_and_force(ctx: RunContext, step: Step) -> Options:
    return {**_force(ctx, step), "since": ctx.since.get(step.name)}


def _platforms(ctx: RunContext, step: Step) -> Options:
    return {"platforms": list(ctx.platforms)}


def _platforms_and_force(ctx: RunContext, step: Step) -> Options:
    return {**_platforms(ctx, step), **_force(ctx, step)}


def _collector(routine: str, *, incremental_limit: int | None = None):
    """A top-tier per-feedstock collector: in full with `--full`, else only changes since."""

    def options(ctx: RunContext, step: Step) -> Options | Skip:
        if routine in ctx.full:
            return _force(ctx, step)
        since = ctx.since.get(step.name)
        if since is None:
            return Skip(
                f"no --since yet, and a full top-tier fetch is expensive: run with "
                f"`--full {routine}` to collect it"
            )
        options: Options = {"since": since}
        if incremental_limit is not None:
            options["limit"] = incremental_limit
        return options

    return options


def _site_output(ctx: RunContext, step: Step) -> Options:
    return {"output_dir": ctx.site_output_dir} if ctx.site_output_dir is not None else {}


STEPS: tuple[Step, ...] = (
    # ── maintainers ────────────────────────────────────────────────────────────
    Step(
        "fetch-feedstocks",
        "maintainers",
        ("fetch", "feedstocks"),
        "Download every feedstock's recipe",
        outputs=("recipe_cache",),
        files={"cache_dir": "recipe_cache"},
        options=_since_and_force,
    ),
    Step(
        "generate-maintainers",
        "maintainers",
        ("generate", "maintainers"),
        "Extract maintainers, package names and licenses from the recipes",
        inputs=("recipe_cache",),
        outputs=("maintainers.json", "package-names.json", "licenses.json"),
        files={
            "cache_dir": "recipe_cache",
            "output": "maintainers.json",
            "package_names_output": "package-names.json",
            "license_output": "licenses.json",
        },
    ),
    Step(
        "fetch-maintainer-info",
        "maintainers",
        ("fetch", "maintainer-info"),
        "Fetch each maintainer's GitHub profile",
        inputs=("maintainers.json",),
        outputs=("maintainer-info.json", "maintainers-not-found.json"),
        files={
            "maintainers_file": "maintainers.json",
            "output": "maintainer-info.json",
            "not_found_output": "maintainers-not-found.json",
        },
        options=_force,
    ),
    Step(
        "generate-maintainer-countries",
        "maintainers",
        ("generate", "maintainer-countries"),
        "Resolve maintainer locations to countries",
        inputs=("maintainer-info.json",),
        outputs=("maintainer-countries.json",),
        files={
            "maintainer_info_file": "maintainer-info.json",
            "output": "maintainer-countries.json",
        },
    ),
    Step(
        "generate-maintainer-graph",
        "maintainers",
        ("generate", "maintainer-graph"),
        "Build the maintainer collaboration graph",
        inputs=("maintainers.json", "maintainer-info.json"),
        optional_inputs=("feedstock-activity.json",),
        outputs=("maintainer-graph.json",),
        files={
            "maintainers_file": "maintainers.json",
            "maintainer_info_file": "maintainer-info.json",
            "feedstock_activity_file": "feedstock-activity.json",
            "output": "maintainer-graph.json",
        },
    ),
    Step(
        "fetch-team-members",
        "maintainers",
        ("fetch", "team-members"),
        "Look up who is in each team handle (never kept: see PRIVATE_FILES)",
        inputs=("maintainers.json",),
        outputs=("team-members.json",),
        files={"maintainers_file": "maintainers.json", "output": "team-members.json"},
        token_env=TEAM_TOKEN_ENV,
    ),
    Step(
        "generate-listed-maintainer-counts",
        "maintainers",
        ("generate", "listed-maintainer-counts"),
        "Count the people behind each feedstock's maintainer list",
        inputs=("maintainers.json", "team-members.json"),
        outputs=("listed-maintainer-counts.json",),
        files={
            "maintainers_file": "maintainers.json",
            "team_members_file": "team-members.json",
            "output": "listed-maintainer-counts.json",
        },
    ),
    Step(
        "generate-package-maintainers",
        "maintainers",
        ("generate", "package-maintainers"),
        "Link packages to their maintainers",
        inputs=("package-names.json", "maintainers.json"),
        outputs=("package-maintainers.json",),
        files={
            "package_names_file": "package-names.json",
            "maintainers_file": "maintainers.json",
            "output": "package-maintainers.json",
        },
    ),
    # ── packages ───────────────────────────────────────────────────────────────
    Step(
        "generate-package-graph",
        "packages",
        ("generate", "package-graph"),
        "Build the package dependency graph (downloads repodata)",
        outputs=("package-graph.json",),
        files={"output": "package-graph.json"},
        options=_platforms,
    ),
    Step(
        "generate-transitive-dependencies",
        "packages",
        ("generate", "transitive-dependencies"),
        "Count each package's transitive dependents (reuses the repodata)",
        outputs=("transitive-dependencies.json",),
        files={"output": "transitive-dependencies.json"},
        options=_platforms,
    ),
    Step(
        "fetch-package-downloads",
        "packages",
        ("fetch", "package-downloads"),
        "Fetch monthly download counts",
        outputs=("package-downloads.json",),
        files={"output": "package-downloads.json"},
    ),
    Step(
        "fetch-package-about",
        "packages",
        ("fetch", "package-about"),
        "Fetch each package's about metadata",
        inputs=("package-maintainers.json",),
        outputs=("package-about.json",),
        files={
            "package_maintainers_file": "package-maintainers.json",
            "output": "package-about.json",
        },
        options=_platforms_and_force,
    ),
    # ── health ─────────────────────────────────────────────────────────────────
    Step(
        "generate-feedstock-tiers",
        "health",
        ("generate", "feedstock-tiers"),
        "Pick the feedstocks worth the per-repository queries",
        inputs=("package-names.json", "package-downloads.json", "transitive-dependencies.json"),
        outputs=("feedstock-tiers.json",),
        files={
            "package_names_file": "package-names.json",
            "package_downloads_file": "package-downloads.json",
            "transitive_dependencies_file": "transitive-dependencies.json",
            "output": "feedstock-tiers.json",
        },
    ),
    Step(
        "fetch-feedstock-activity",
        "health",
        ("fetch", "feedstock-activity"),
        "Fetch recent PR and review activity for top-tier feedstocks",
        inputs=("feedstock-tiers.json",),
        outputs=("feedstock-activity-raw.json",),
        files={"tiers_file": "feedstock-tiers.json", "output": "feedstock-activity-raw.json"},
        options=_collector("feedstock-activity"),
        placeholders=("feedstock-activity-raw.json",),
    ),
    Step(
        "generate-feedstock-activity",
        "health",
        ("generate", "feedstock-activity"),
        "Summarise feedstock activity",
        inputs=("feedstock-activity-raw.json", "maintainers.json"),
        outputs=("feedstock-activity.json",),
        files={
            "raw_file": "feedstock-activity-raw.json",
            "maintainers_file": "maintainers.json",
            "output": "feedstock-activity.json",
        },
    ),
    Step(
        "fetch-feedstock-health-signals",
        "health",
        ("fetch", "feedstock-health-signals"),
        "Fetch health signals for top-tier feedstocks",
        inputs=("feedstock-tiers.json",),
        outputs=("feedstock-health-signals-raw.json",),
        files={"tiers_file": "feedstock-tiers.json", "output": "feedstock-health-signals-raw.json"},
        options=_collector("feedstock-health-signals", incremental_limit=HEALTH_SIGNALS_LIMIT),
        placeholders=("feedstock-health-signals-raw.json",),
    ),
    Step(
        "generate-feedstock-health",
        "health",
        ("generate", "feedstock-health"),
        "Score feedstock health",
        inputs=(
            "feedstock-health-signals-raw.json",
            "maintainers.json",
            "feedstock-activity-raw.json",
            "feedstock-activity.json",
            "package-names.json",
            "transitive-dependencies.json",
        ),
        optional_inputs=("listed-maintainer-counts.json",),
        outputs=("feedstock-health.json",),
        files={
            "signals_file": "feedstock-health-signals-raw.json",
            "maintainers_file": "maintainers.json",
            "activity_raw_file": "feedstock-activity-raw.json",
            "activity_file": "feedstock-activity.json",
            "package_names_file": "package-names.json",
            "transitive_dependencies_file": "transitive-dependencies.json",
            "listed_counts_file": "listed-maintainer-counts.json",
            "output": "feedstock-health.json",
        },
    ),
    # ── pull requests and CI ───────────────────────────────────────────────────
    Step(
        "fetch-open-prs",
        "prs",
        ("fetch", "open-prs"),
        "Snapshot every open pull request on any feedstock",
        outputs=("open-prs.json",),
        files={"output": "open-prs.json"},
        soft=True,
        placeholders=("open-prs.json",),
    ),
    Step(
        "fetch-main-ci",
        "prs",
        ("fetch", "main-ci"),
        "Snapshot each feedstock's default-branch CI status",
        inputs=("maintainers.json",),
        outputs=("main-ci.json",),
        files={"maintainers_file": "maintainers.json", "output": "main-ci.json"},
        soft=True,
        placeholders=("main-ci.json",),
    ),
    # ── history ────────────────────────────────────────────────────────────────
    Step(
        "fetch-maintainer-history-backfill",
        "history",
        ("fetch", "maintainer-history-backfill"),
        "Rebuild the full maintainer history from GitHub (one-off, slow)",
        outputs=("maintainer-history.json",),
        files={"state_file": "maintainer_history_state.json", "output": "maintainer-history.json"},
        opt_in=True,
    ),
    Step(
        "generate-maintainer-history-append",
        "history",
        ("generate", "maintainer-history-append"),
        "Add this month's maintainer count to the history",
        inputs=("maintainers.json",),
        optional_inputs=("maintainer-history.json",),
        outputs=("maintainer-history.json",),
        files={"maintainers_file": "maintainers.json", "history_file": "maintainer-history.json"},
    ),
    Step(
        "fetch-feedstock-count-history-backfill",
        "history",
        ("fetch", "feedstock-count-history-backfill"),
        "Fill in missing months of the feedstock count history",
        optional_inputs=("feedstock-count-history.json",),
        outputs=("feedstock-count-history.json",),
        files={"output": "feedstock-count-history.json"},
    ),
    Step(
        "generate-feedstock-count-append",
        "history",
        ("generate", "feedstock-count-append"),
        "Add this month's feedstock count to the history",
        inputs=("maintainers.json",),
        optional_inputs=("feedstock-count-history.json",),
        outputs=("feedstock-count-history.json",),
        files={
            "maintainers_file": "maintainers.json",
            "history_file": "feedstock-count-history.json",
        },
    ),
    # ── site ───────────────────────────────────────────────────────────────────
    Step(
        "generate-site-data",
        "site",
        ("generate", "site-data"),
        "Write the web app's data (web/static/data/)",
        inputs=(
            "maintainers.json",
            "maintainer-info.json",
            "maintainer-graph.json",
            "package-names.json",
            "package-maintainers.json",
            "package-downloads.json",
            "package-graph.json",
            "transitive-dependencies.json",
        ),
        optional_inputs=(
            "licenses.json",
            "feedstock-activity.json",
            "listed-maintainer-counts.json",
            "feedstock-health.json",
            "package-about.json",
            "maintainer-history.json",
            "feedstock-count-history.json",
            "maintainer-countries.json",
            "open-prs.json",
            "main-ci.json",
        ),
        files={
            "maintainers_file": "maintainers.json",
            "maintainer_info_file": "maintainer-info.json",
            "maintainer_graph_file": "maintainer-graph.json",
            "package_names_file": "package-names.json",
            "package_maintainers_file": "package-maintainers.json",
            "package_downloads_file": "package-downloads.json",
            "package_graph_file": "package-graph.json",
            "transitive_dependencies_file": "transitive-dependencies.json",
            "license_file": "licenses.json",
            "feedstock_activity_file": "feedstock-activity.json",
            "listed_counts_file": "listed-maintainer-counts.json",
            "feedstock_health_file": "feedstock-health.json",
            "package_about_file": "package-about.json",
            "maintainer_history_file": "maintainer-history.json",
            "feedstock_count_history_file": "feedstock-count-history.json",
            "maintainer_countries_file": "maintainer-countries.json",
            "open_prs_file": "open-prs.json",
            "main_ci_file": "main-ci.json",
        },
        options=_site_output,
        opt_in=True,
    ),
)

STEPS_BY_NAME: dict[str, Step] = {step.name: step for step in STEPS}
GROUPS: tuple[str, ...] = tuple(dict.fromkeys(step.group for step in STEPS))


def producers(steps: tuple[Step, ...] = STEPS) -> dict[str, Step]:
    """{data file: the first step that writes it}, preferring steps that aren't opt-in (so
    pulling in a missing input never drags in e.g. the slow history backfill)."""
    made: dict[str, Step] = {}
    for step in sorted(steps, key=lambda s: s.opt_in):  # stable: declaration order otherwise
        for output in (*step.outputs, *step.placeholders):
            made.setdefault(output, step)
    return made


def check_order(steps: tuple[Step, ...] = STEPS) -> list[str]:
    """Problems with the declared order: a required input made only by a *later* step."""
    problems: list[str] = []
    made = producers(steps)
    seen: set[str] = set()
    for step in steps:
        for name in step.inputs:
            producer = made.get(name)
            if producer is not None and name not in seen and producer is not step:
                problems.append(f"{step.name} needs {name}, which {producer.name} makes later")
        seen.update(step.outputs)
        seen.update(step.placeholders)
    return problems
