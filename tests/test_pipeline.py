"""`fsm run`: step order, selection, command lines, the runner, state, and the CLI."""

from __future__ import annotations

import json
import os
from datetime import timedelta
from pathlib import Path

import click
import pytest
from click.testing import CliRunner

from feedstock_maintainers import config as fsm_config
from feedstock_maintainers.cli import main
from feedstock_maintainers.pipeline import (
    STEPS,
    STEPS_BY_NAME,
    PlanError,
    RunContext,
    State,
    missing_inputs,
    plan_run,
    run_plan,
    select_steps,
)
from feedstock_maintainers.pipeline import runner as runner_module
from feedstock_maintainers.pipeline.report import RichReporter
from feedstock_maintainers.pipeline.runner import StepFailed
from feedstock_maintainers.pipeline.state import format_time, now, parse_time
from feedstock_maintainers.pipeline.steps import (
    HEALTH_SIGNALS_LIMIT,
    PRIVATE_FILES,
    SINCE_BUFFER,
    check_order,
)

_CLEAN_ENV = {
    fsm_config.DATA_DIR_ENV: None,
    fsm_config.CONFIG_ENV: None,
    "GITHUB_TOKEN": None,
    "TEAM_READ_TOKEN": None,
    "COLUMNS": "200",
}

# The order .github/workflows/update.yml ran the commands in before it switched to `fsm run`.
UPDATE_YML_ORDER = [
    "fetch feedstocks",
    "generate maintainers",
    "fetch maintainer-info",
    "generate maintainer-countries",
    "generate maintainer-graph",
    "fetch team-members",
    "generate listed-maintainer-counts",
    "generate package-maintainers",
    "generate package-graph",
    "generate transitive-dependencies",
    "fetch package-downloads",
    "fetch package-about",
    "generate feedstock-tiers",
    "fetch feedstock-activity",
    "generate feedstock-activity",
    "fetch feedstock-health-signals",
    "generate feedstock-health",
    "fetch open-prs",
    "fetch main-ci",
    "generate maintainer-history-append",
    "fetch feedstock-count-history-backfill",
    "generate feedstock-count-append",
]


def _names(steps) -> list[str]:
    return [step.name for step in steps]


def _plan(*names: str, data_dir: Path = Path("d"), **ctx_kwargs):
    ctx = RunContext(data_dir=data_dir, **ctx_kwargs)
    return plan_run(main, [STEPS_BY_NAME[name] for name in names], ctx)


def _args(planned) -> list[str]:
    assert planned.args is not None, planned.skip_reason
    return list(planned.args)


# ── the step registry ────────────────────────────────────────────────────────


def test_default_order_is_update_yml_order():
    regular = [step.command_line for step in STEPS if not step.opt_in]
    assert regular == UPDATE_YML_ORDER


def test_declared_order_never_needs_a_later_steps_output():
    assert check_order() == []


def test_every_step_points_at_a_real_command_and_real_options():
    # Rendering every step under every mode checks each `files`/options key against the
    # command's actual click options.
    for kwargs in (
        {},
        {"since": dict.fromkeys(STEPS_BY_NAME, "2026-01-01T00:00:00Z"), "force": True},
        {"full": frozenset({"feedstock-activity", "feedstock-health-signals"}), "force": True},
        {"site_output_dir": Path("site")},
    ):
        plan_run(main, STEPS, RunContext(data_dir=Path("d"), **kwargs))


def test_private_files_are_only_read_by_the_step_after_their_producer():
    for name in PRIVATE_FILES:
        readers = [step.name for step in STEPS if name in step.inputs]
        assert readers == ["generate-listed-maintainer-counts"]


# ── choosing steps ───────────────────────────────────────────────────────────


def test_default_selection_leaves_out_opt_in_steps():
    names = _names(select_steps())
    assert "fetch-maintainer-history-backfill" not in names
    assert "generate-site-data" not in names
    assert len(names) == len(UPDATE_YML_ORDER)


def test_flags_add_the_opt_in_steps():
    names = _names(select_steps(with_backfill=True, site=True))
    assert names[-1] == "generate-site-data"
    assert names.index("fetch-maintainer-history-backfill") < names.index(
        "generate-maintainer-history-append"
    )


def test_groups_and_steps_by_name_in_pipeline_order():
    names = _names(select_steps(["fetch-open-prs", "health"]))
    assert names == [
        "generate-feedstock-tiers",
        "fetch-feedstock-activity",
        "generate-feedstock-activity",
        "fetch-feedstock-health-signals",
        "generate-feedstock-health",
        "fetch-open-prs",
    ]
    # A group of only opt-in steps runs them; otherwise opt-in steps need naming.
    assert _names(select_steps(["site"])) == ["generate-site-data"]
    assert "fetch-maintainer-history-backfill" not in _names(select_steps(["history"]))


def test_from_until_and_skip():
    names = _names(
        select_steps(
            from_step="generate-feedstock-tiers",
            until_step="fetch-main-ci",
            skip=["fetch-open-prs", "fetch-feedstock-activity"],
        )
    )
    assert names[0] == "generate-feedstock-tiers"
    assert names[-1] == "fetch-main-ci"
    assert "fetch-open-prs" not in names
    assert "fetch-feedstock-activity" not in names


@pytest.mark.parametrize(
    "kwargs",
    [
        {"names": ["nope"]},
        {"from_step": "health"},  # a group isn't a position
        {"skip": ["fetch-maintainer-infoo"]},
    ],
)
def test_unknown_names_are_rejected_with_a_hint(kwargs):
    names = kwargs.pop("names", ())
    with pytest.raises(PlanError, match="See `fsm steps`"):
        select_steps(names, **kwargs)


def test_with_deps_adds_producers_of_missing_inputs_only(tmp_path):
    (tmp_path / "maintainers.json").write_text("{}")
    names = _names(
        select_steps(["generate-package-maintainers"], with_deps=True, data_dir=tmp_path)
    )
    # package-names.json is missing (made by generate-maintainers, which needs the recipes).
    assert names == ["fetch-feedstocks", "generate-maintainers", "generate-package-maintainers"]


def test_with_deps_never_pulls_in_the_history_backfill(tmp_path):
    (tmp_path / "maintainers.json").write_text("{}")
    names = _names(select_steps(["generate-site-data"], with_deps=True, data_dir=tmp_path))
    assert "fetch-maintainer-history-backfill" not in names
    assert "fetch-team-members" not in names  # listed counts are an optional input of site-data


# ── command lines ────────────────────────────────────────────────────────────


def test_files_are_passed_explicitly_inside_the_data_folder():
    (planned,) = _plan("fetch-maintainer-info")
    assert _args(planned) == [
        "fetch",
        "maintainer-info",
        "--maintainers-file",
        "d/maintainers.json",
        "--output",
        "d/maintainer-info.json",
        "--not-found-output",
        "d/maintainers-not-found.json",
    ]


def test_since_and_force_for_fetch_feedstocks():
    (planned,) = _plan("fetch-feedstocks")
    assert "--since" not in _args(planned)
    (planned,) = _plan(
        "fetch-feedstocks", since={"fetch-feedstocks": "2026-08-01T00:00:00Z"}, force=True
    )
    args = _args(planned)
    assert args[args.index("--since") + 1] == "2026-08-01T00:00:00Z"
    assert "--force" in args


def test_top_tier_collectors_skip_without_since_and_run_in_full_when_asked():
    activity, health = _plan("fetch-feedstock-activity", "fetch-feedstock-health-signals")
    assert activity.skipped and "--full feedstock-activity" in (activity.skip_reason or "")
    assert health.skipped

    since = dict.fromkeys(STEPS_BY_NAME, "2026-08-01T00:00:00Z")
    activity, health = _plan(
        "fetch-feedstock-activity", "fetch-feedstock-health-signals", since=since
    )
    assert "--since" in _args(activity) and "--limit" not in _args(activity)
    health_args = _args(health)
    assert health_args[health_args.index("--limit") + 1] == str(HEALTH_SIGNALS_LIMIT)

    (health,) = _plan(
        "fetch-feedstock-health-signals",
        since=since,
        full=frozenset({"feedstock-health-signals"}),
        force=True,
    )
    assert "--limit" not in _args(health) and "--since" not in _args(health)
    assert "--force" in _args(health)


def test_force_step_forces_only_that_step():
    feedstocks, info = _plan(
        "fetch-feedstocks",
        "fetch-maintainer-info",
        force_steps=frozenset({"fetch-maintainer-info"}),
    )
    assert "--force" not in _args(feedstocks)
    assert "--force" in _args(info)


def test_cold_start_forces_only_the_routine(tmp_path, monkeypatch):
    monkeypatch.setattr(runner_module, "invoke_fsm", _no_commands)
    result = _invoke(
        [
            "run",
            "--dry-run",
            "--full",
            "feedstock-activity",
            "--force-step",
            "fetch-feedstock-activity",
        ]
    )
    assert result.exit_code == 0, result.output
    forced = [line for line in result.output.splitlines() if "--force" in line]
    assert len(forced) == 1 and "fetch feedstock-activity" in forced[0]
    assert _invoke(["run", "--dry-run", "--force-step", "nope"]).exit_code == 2


def test_platforms_and_site_output_dir():
    graph, site = _plan(
        "generate-package-graph",
        "generate-site-data",
        platforms=("noarch", "win-64"),
        site_output_dir=Path("out"),
    )
    assert _args(graph)[-4:] == ["--platform", "noarch", "--platform", "win-64"]
    assert _args(site)[-2:] == ["--output-dir", "out"]


def test_pipeline_step_overrides_from_fsm_toml(tmp_path):
    from feedstock_maintainers.pipeline import step_overrides

    path = tmp_path / "fsm.toml"
    path.write_text("[pipeline.steps.fetch-feedstock-health-signals]\nlimit = 50\n")
    overrides = step_overrides(fsm_config.load_config(path), main)
    ctx = RunContext(data_dir=Path("d"), since={"fetch-feedstock-health-signals": "2026-01-01"})
    (planned,) = plan_run(main, [STEPS_BY_NAME["fetch-feedstock-health-signals"]], ctx, overrides)
    args = _args(planned)
    assert args[args.index("--limit") + 1] == "50"


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("[pipeline.steps.fetch-nope]\nlimit = 1\n", "no step called 'fetch-nope'"),
        ("[pipeline.steps.fetch-open-prs]\nlimit = 1\n", "has no option 'limit'"),
        ("[pipeline.steps.fetch-open-prs]\noutput = 'x.json'\n", "places itself"),
        ("[pipeline]\nskip = ['nope']\n", "no step or group called 'nope'"),
        ("[pipeline]\nsince = 3\n", "[pipeline]"),
        ("[pipeline]\nfull = ['everything']\n", "[pipeline]"),
    ],
)
def test_bad_pipeline_config_stops_every_command(tmp_path, monkeypatch, text, message):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "fsm.toml").write_text(text)
    result = CliRunner().invoke(main, ["config", "validate"], env=_CLEAN_ENV)
    assert result.exit_code == 1
    assert message in result.output


def test_missing_inputs_counts_outputs_and_placeholders_made_earlier(tmp_path):
    plan = _plan("generate-feedstock-activity", data_dir=tmp_path)
    assert [p.split(":")[0] for p in missing_inputs(plan, tmp_path)] == [
        f"generate-feedstock-activity needs {tmp_path / 'feedstock-activity-raw.json'}",
        f"generate-feedstock-activity needs {tmp_path / 'maintainers.json'}",
    ]
    (tmp_path / "maintainers.json").write_text("{}")
    # The skipped collector still guarantees its placeholder.
    plan = _plan("fetch-feedstock-activity", "generate-feedstock-activity", data_dir=tmp_path)
    (tmp_path / "feedstock-tiers.json").write_text("{}")
    assert missing_inputs(plan, tmp_path) == []


def test_private_inputs_must_be_made_in_the_same_run(tmp_path):
    for name in ("maintainers.json", "team-members.json"):
        (tmp_path / name).write_text("{}")
    plan = _plan("generate-listed-maintainer-counts", data_dir=tmp_path)
    assert "team-members.json" in missing_inputs(plan, tmp_path)[0]


# ── the runner ───────────────────────────────────────────────────────────────


class FakeCommands:
    """Stands in for `fsm …`: records each call and writes the step's outputs."""

    def __init__(self, data_dir: Path, fail: dict[str, Exception] | None = None) -> None:
        self.data_dir = data_dir
        self.fail = fail or {}
        self.calls: list[list[str]] = []
        self.names: list[str] = []
        self.tokens: dict[str, str | None] = {}
        self.files_seen: dict[str, set[str]] = {}

    def __call__(self, root: click.Group, args) -> None:
        args = list(args)
        self.calls.append(args)
        at = next(i for i, arg in enumerate(args) if arg in ("fetch", "generate"))
        step = next(s for s in STEPS if s.command == tuple(args[at : at + 2]))
        self.names.append(step.name)
        self.tokens[step.name] = os.environ.get("GITHUB_TOKEN")
        self.files_seen[step.name] = {p.name for p in self.data_dir.iterdir()}
        if step.name in self.fail:
            raise self.fail[step.name]
        for name in step.outputs:
            path = self.data_dir / name
            if name.endswith(".json"):
                path.write_text("{}")
            else:
                path.mkdir(exist_ok=True)

    def ran(self) -> list[str]:
        return self.names


def _run(tmp_path, names, fake, *, keep_going=False, **ctx_kwargs):
    ctx = RunContext(data_dir=tmp_path, **ctx_kwargs)
    plan = plan_run(main, [STEPS_BY_NAME[n] for n in names], ctx)
    state = State.load(tmp_path)
    result = run_plan(
        main,
        plan,
        data_dir=tmp_path,
        prefix=["--data-dir", str(tmp_path)],
        reporter=RichReporter(),
        state=state,
        keep_going=keep_going,
        invoke=fake,
    )
    return result, State.load(tmp_path)


def test_steps_run_in_order_with_the_prefix(tmp_path):
    fake = FakeCommands(tmp_path)
    result, _ = _run(tmp_path, ["fetch-feedstocks", "generate-maintainers"], fake)
    assert result.ok
    assert [call[:2] for call in fake.calls] == [["--data-dir", str(tmp_path)]] * 2
    assert fake.ran() == ["fetch-feedstocks", "generate-maintainers"]


def test_a_failed_step_stops_the_run(tmp_path):
    fake = FakeCommands(tmp_path, fail={"generate-maintainers": StepFailed("boom")})
    names = ["fetch-feedstocks", "generate-maintainers", "fetch-package-downloads"]
    result, state = _run(tmp_path, names, fake)
    assert not result.ok
    assert [r.status for r in result.results] == ["ok", "failed", "not run"]
    assert result.results[1].message == "boom"
    assert state.step("generate-maintainers")["status"] == "failed"
    assert state.data["last_run"]["status"] == "failed"


def test_keep_going_blocks_only_steps_that_need_the_failed_output(tmp_path):
    fake = FakeCommands(tmp_path, fail={"generate-maintainers": StepFailed("boom")})
    names = [
        "fetch-feedstocks",
        "generate-maintainers",
        "generate-package-maintainers",
        "fetch-package-downloads",
    ]
    (tmp_path / "maintainers.json").write_text("{}")  # stale, from an earlier run
    (tmp_path / "package-names.json").write_text("{}")
    result, _ = _run(tmp_path, names, fake, keep_going=True)
    assert [r.status for r in result.results] == ["ok", "failed", "blocked", "ok"]
    assert not result.ok


def test_soft_steps_warn_keep_going_and_leave_a_placeholder(tmp_path):
    fake = FakeCommands(tmp_path, fail={"fetch-open-prs": StepFailed("rate limited")})
    result, _ = _run(tmp_path, ["fetch-open-prs", "fetch-package-downloads"], fake)
    assert [r.status for r in result.results] == ["warned", "ok"]
    assert result.ok
    assert json.loads((tmp_path / "open-prs.json").read_text()) == {}


def test_unexpected_exceptions_are_reported_not_raised(tmp_path):
    fake = FakeCommands(tmp_path, fail={"fetch-package-downloads": RuntimeError("bug")})
    result, _ = _run(tmp_path, ["fetch-package-downloads"], fake)
    assert result.results[0].status == "failed"
    assert result.results[0].message == "RuntimeError: bug"


def test_skipped_collectors_write_their_placeholder(tmp_path):
    (tmp_path / "feedstock-tiers.json").write_text("{}")
    result, _ = _run(tmp_path, ["fetch-feedstock-activity"], FakeCommands(tmp_path))
    assert result.results[0].status == "skipped"
    assert (tmp_path / "feedstock-activity-raw.json").read_text() == "{}\n"


def test_team_members_never_outlive_the_step_that_counts_them(tmp_path, monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "normal")
    monkeypatch.setenv("TEAM_READ_TOKEN", "team")
    (tmp_path / "team-members.json").write_text('{"left": "over"}')  # from a crashed run
    (tmp_path / "maintainers.json").write_text("{}")
    fake = FakeCommands(tmp_path)
    names = [
        "fetch-team-members",
        "generate-listed-maintainer-counts",
        "generate-package-maintainers",
    ]
    (tmp_path / "package-names.json").write_text("{}")
    result, _ = _run(tmp_path, names, fake)
    assert result.ok
    # Deleted before the run, there for the counting step, gone right after it.
    assert "team-members.json" not in fake.files_seen["fetch-team-members"]
    assert "team-members.json" in fake.files_seen["generate-listed-maintainer-counts"]
    assert "team-members.json" not in fake.files_seen["generate-package-maintainers"]
    assert not (tmp_path / "team-members.json").exists()
    # Only the team lookup gets TEAM_READ_TOKEN.
    assert fake.tokens["fetch-team-members"] == "team"
    assert fake.tokens["generate-listed-maintainer-counts"] == "normal"
    assert os.environ["GITHUB_TOKEN"] == "normal"


def test_team_members_are_deleted_even_when_the_counting_step_fails(tmp_path):
    (tmp_path / "maintainers.json").write_text("{}")
    fake = FakeCommands(tmp_path, fail={"generate-listed-maintainer-counts": StepFailed("boom")})
    _run(tmp_path, ["fetch-team-members", "generate-listed-maintainer-counts"], fake)
    assert not (tmp_path / "team-members.json").exists()


def test_since_auto_uses_each_steps_last_success(tmp_path):
    state = State(tmp_path)
    started = now() - timedelta(hours=3)
    state.record_step("fetch-feedstocks", status="ok", started_at=started, duration=5, message=None)
    state.record_step(
        "fetch-feedstock-activity", status="failed", started_at=started, duration=5, message="x"
    )
    assert state.since_for("fetch-feedstocks") == format_time(started - SINCE_BUFFER)
    assert state.since_for("fetch-feedstock-activity") is None
    assert parse_time(format_time(started)) == started.replace(microsecond=0)


def test_damaged_state_file_is_ignored(tmp_path):
    (tmp_path / ".fsm-pipeline-state.json").write_text("{not json")
    assert State.load(tmp_path).since_for("fetch-feedstocks") is None


# ── the CLI ──────────────────────────────────────────────────────────────────


def _invoke(args, **env):
    return CliRunner().invoke(main, args, env={**_CLEAN_ENV, **env})


def _no_commands(root, args):
    raise AssertionError(f"ran {args}")


def test_dry_run_runs_nothing_and_prints_the_commands(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(runner_module, "invoke_fsm", _no_commands)
    result = _invoke(["run", "--dry-run", "--since", "2026-08-01T00:00:00Z"])
    assert result.exit_code == 0, result.output
    assert (
        "fsm --data-dir data --no-config fetch feedstocks --cache-dir data/recipe_cache "
        "--since 2026-08-01T00:00:00Z"
    ) in result.output
    assert "fetch feedstock-health-signals" in result.output and "--limit 600" in result.output
    assert not (tmp_path / "data" / ".fsm-pipeline-state.json").exists()


def test_run_defaults_to_the_data_folder_and_passes_the_config(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "fsm.toml").write_text("[data]\ndir = 'store'\n")
    fake = FakeCommands(tmp_path / "store")
    monkeypatch.setattr(runner_module, "invoke_fsm", fake)
    result = _invoke(["run", "fetch-package-downloads"])
    assert result.exit_code == 0, result.output
    prefix = fake.calls[0][:4]
    assert prefix == [
        "--data-dir",
        str(tmp_path.resolve() / "store"),
        "--config",
        str(tmp_path.resolve() / "fsm.toml"),
    ]
    assert "Done" in result.output


def test_pipeline_section_sets_run_defaults(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "fsm.toml").write_text("[pipeline]\nskip = ['prs', 'history']\nsince = 'none'\n")
    monkeypatch.setattr(runner_module, "invoke_fsm", _no_commands)
    result = _invoke(["run", "--dry-run"])
    assert result.exit_code == 0, result.output
    assert "fetch open-prs" not in result.output
    assert "maintainer-history-append" not in result.output
    assert "none: everything is fetched" in result.output


def test_missing_inputs_stop_the_run_before_it_starts(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(runner_module, "invoke_fsm", _no_commands)
    result = _invoke(["run", "generate-feedstock-tiers"])
    assert result.exit_code == 1
    assert "nothing was started" in result.output
    assert "fetch-package-downloads" in result.output


def test_failed_run_exits_1_and_interrupt_exits_130(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        runner_module,
        "invoke_fsm",
        FakeCommands(tmp_path / "data", fail={"fetch-package-downloads": StepFailed("x")}),
    )
    assert _invoke(["run", "fetch-package-downloads"]).exit_code == 1

    monkeypatch.setattr(
        runner_module,
        "invoke_fsm",
        FakeCommands(
            tmp_path / "data", fail={"fetch-package-downloads": runner_module.Interrupted()}
        ),
    )
    result = _invoke(["run", "fetch-package-downloads", "generate-package-graph"])
    assert result.exit_code == 130
    assert "Interrupted" in result.output


def test_bad_since_is_a_usage_error(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    result = _invoke(["run", "--dry-run", "--since", "yesterday"])
    assert result.exit_code == 2
    assert "not auto, none or an ISO-8601 timestamp" in result.output


def test_real_steps_end_to_end(tmp_path, monkeypatch):
    """No fakes: `fsm run` drives the real commands and records them."""
    monkeypatch.chdir(tmp_path)
    data = tmp_path / "data"
    data.mkdir()
    (data / "maintainers.json").write_text(json.dumps({"foo-feedstock": ["alice"]}))
    (data / "package-names.json").write_text(json.dumps({"foo-feedstock": ["foo"]}))

    result = _invoke(["run", "generate-package-maintainers", "generate-feedstock-count-append"])
    assert result.exit_code == 0, result.output
    assert json.loads((data / "package-maintainers.json").read_text())
    assert (data / "feedstock-count-history.json").exists()
    state = State.load(data)
    assert state.step("generate-package-maintainers")["status"] == "ok"

    status = _invoke(["status"])
    assert status.exit_code == 0
    assert "generate-package-maintainers" in status.output
    assert "Last `fsm run`: ok" in status.output


def test_steps_lists_and_graphs():
    listing = _invoke(["steps"])
    assert listing.exit_code == 0
    assert "fetch-feedstocks" in listing.output and "opt-in" in listing.output
    graph = _invoke(["steps", "--graph"])
    assert graph.output.startswith("flowchart TD")
    assert "generate_maintainers --> fetch_maintainer_info" in graph.output
    assert "generate_feedstock_activity -.-> generate_maintainer_graph" in graph.output
