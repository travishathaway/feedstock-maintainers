"""fsm.toml loading, validation, precedence, and the data folder for the existing commands."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from click.testing import CliRunner

from feedstock_maintainers import config as fsm_config
from feedstock_maintainers.cli import main
from feedstock_maintainers.config import (
    CONFIG_TEMPLATE,
    ConfigError,
    build_default_map,
    find_config,
    load_config,
)

# Unset so a developer's own environment can't leak into these tests; wide so rich doesn't wrap.
_CLEAN_ENV = {fsm_config.DATA_DIR_ENV: None, fsm_config.CONFIG_ENV: None, "COLUMNS": "200"}


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _default_map(tmp_path: Path, text: str) -> dict:
    return build_default_map(load_config(_write(tmp_path / "fsm.toml", text)), main)


def _seed_package_inputs(directory: Path) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "maintainers.json").write_text(json.dumps({"foo-feedstock": ["alice"]}))
    (directory / "package-names.json").write_text(json.dumps({"foo-feedstock": ["foo"]}))


def _invoke(args: list[str], **env: str | None):
    return CliRunner().invoke(main, args, env={**_CLEAN_ENV, **env})


# ── discovery and structure ──────────────────────────────────────────────────


def test_find_config_walks_up_to_the_nearest_file(tmp_path):
    config = _write(tmp_path / "fsm.toml", "")
    nested = tmp_path / "a" / "b"
    nested.mkdir(parents=True)
    assert find_config(nested) == config.resolve()


def test_find_config_returns_none_without_a_file(tmp_path):
    assert find_config(tmp_path) is None


def test_no_file_means_empty_config():
    config = load_config(None)
    assert config.path is None
    assert config.data_dir is None
    assert build_default_map(config, main) == {}


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("[data\n", "invalid TOML"),
        ("[pipelines]\n", "unknown section [pipelines]"),
        ("[data]\ndirectory = 'x'\n", "unknown key 'directory'"),
        ("[data]\ndir = 3\n", "`dir` must be a non-empty string"),
        ("[repodata]\nplatforms = 'linux-64'\n", "`platforms` must be a list of strings"),
        ("[repodata]\nplatforms = []\n", "`platforms` must not be empty"),
        ("commands = 3\n", "`commands` must be a table"),
    ],
)
def test_bad_structure_is_reported_with_the_file(tmp_path, text, message):
    path = _write(tmp_path / "fsm.toml", text)
    with pytest.raises(ConfigError, match=re.escape(message)) as excinfo:
        load_config(path)
    assert str(path.resolve()) in str(excinfo.value)


def test_data_paths_are_relative_to_the_config_file(tmp_path):
    config = load_config(_write(tmp_path / "fsm.toml", "[data]\ndir = 'data'\n"))
    assert config.data_dir == tmp_path.resolve() / "data"


# ── [commands] -> click default_map ──────────────────────────────────────────


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("[commands.fetchh.x]\na = 1\n", "no such command group"),
        ("[commands.fetch.maintainer-infos]\na = 1\n", "no such command"),
        ("[commands.fetch.maintainer-info]\nconcurency = 1\n", "has no option 'concurency'"),
        ("[commands.fetch.maintainer-info]\nconcurrency = 'lots'\n", "'lots' is not a valid"),
        ("[commands.fetch.maintainer-info]\ntoken = 'ghp_x'\n", "tokens must not be stored"),
        ("[commands.generate.package-graph]\nplatform = 'noarch'\n", "give a list"),
        ("[commands.fetch.maintainer-info]\nconcurrency = [1]\n", "not a list"),
        ("[commands.fetch.maintainer-info]\noutput = ''\n", "expected a path"),
    ],
)
def test_bad_command_defaults_are_reported(tmp_path, text, message):
    with pytest.raises(ConfigError, match=re.escape(message)):
        _default_map(tmp_path, text)


def test_option_keys_may_use_flag_or_parameter_names(tmp_path):
    default_map = _default_map(
        tmp_path,
        "[commands.fetch.maintainer-info]\nrate-limit = 0.5\nflush_every = 5\n",
    )
    # --rate-limit's parameter is called `requests_per_second`.
    assert default_map["fetch"]["maintainer-info"] == {"requests_per_second": 0.5, "flush_every": 5}


def test_command_path_defaults_are_relative_to_the_config_file(tmp_path):
    default_map = _default_map(tmp_path, "[commands.fetch.open-prs]\noutput = 'out/prs.json'\n")
    assert default_map["fetch"]["open-prs"]["output"] == tmp_path.resolve() / "out" / "prs.json"


def test_platforms_and_site_output_dir_become_command_defaults(tmp_path):
    default_map = _default_map(
        tmp_path,
        "[repodata]\nplatforms = ['noarch', 'linux-64']\n[data]\nsite_output_dir = 'site'\n",
    )
    for group, command in [
        ("generate", "package-graph"),
        ("generate", "transitive-dependencies"),
        ("fetch", "package-about"),
    ]:
        assert default_map[group][command]["platforms"] == ["noarch", "linux-64"]
    assert default_map["generate"]["site-data"]["output_dir"] == tmp_path.resolve() / "site"


def test_explicit_command_platforms_win_over_repodata(tmp_path):
    default_map = _default_map(
        tmp_path,
        "[repodata]\nplatforms = ['noarch']\n"
        "[commands.generate.package-graph]\nplatform = ['win-64']\n",
    )
    assert default_map["generate"]["package-graph"]["platforms"] == ["win-64"]
    assert default_map["fetch"]["package-about"]["platforms"] == ["noarch"]


def test_template_is_valid_including_its_commented_examples(tmp_path):
    _default_map(tmp_path, CONFIG_TEMPLATE)
    examples = "\n".join(
        line.removeprefix("# ")
        for line in CONFIG_TEMPLATE.splitlines()
        if re.match(r"# (\[commands\.|\[pipeline|[a-z_-]+ = )", line)
    )
    assert "[pipeline.steps.fetch-feedstock-health-signals]" in examples
    default_map = _default_map(tmp_path, examples)
    assert default_map["run"] == {"skip": ["prs"], "keep_going": True}
    assert default_map["fetch"]["maintainer-info"]["concurrency"] == 25
    assert default_map["generate"]["feedstock-tiers"]["top_downloads_fraction"] == 0.10


# ── precedence through the CLI: flag > env > fsm.toml > built-in default ─────


def test_config_command_default_is_used_and_a_flag_beats_it(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    _seed_package_inputs(tmp_path)
    _write(tmp_path / "fsm.toml", "[commands.generate.package-maintainers]\noutput = 'cfg.json'\n")

    assert _invoke(["generate", "package-maintainers"]).exit_code == 0
    assert (tmp_path / "cfg.json").exists()

    assert _invoke(["generate", "package-maintainers", "-o", "flag.json"]).exit_code == 0
    assert (tmp_path / "flag.json").exists()


def test_data_dir_precedence_flag_then_env_then_config(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    for name in ("from-flag", "from-env", "from-config"):
        _seed_package_inputs(tmp_path / name)
    _write(tmp_path / "fsm.toml", "[data]\ndir = 'from-config'\n")

    assert _invoke(["generate", "package-maintainers"]).exit_code == 0
    assert (tmp_path / "from-config" / "package-maintainers.json").exists()

    env = {fsm_config.DATA_DIR_ENV: "from-env"}
    assert _invoke(["generate", "package-maintainers"], **env).exit_code == 0
    assert (tmp_path / "from-env" / "package-maintainers.json").exists()

    args = ["--data-dir", "from-flag", "generate", "package-maintainers"]
    assert _invoke(args, **env).exit_code == 0
    assert (tmp_path / "from-flag" / "package-maintainers.json").exists()


def test_config_found_from_a_subdirectory_resolves_against_its_own_folder(tmp_path, monkeypatch):
    _seed_package_inputs(tmp_path / "data")
    _write(tmp_path / "fsm.toml", "[data]\ndir = 'data'\n")
    sub = tmp_path / "web"
    sub.mkdir()
    monkeypatch.chdir(sub)

    assert _invoke(["generate", "package-maintainers"]).exit_code == 0
    assert (tmp_path / "data" / "package-maintainers.json").exists()


def test_no_config_ignores_the_file(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    _seed_package_inputs(tmp_path)
    _write(tmp_path / "fsm.toml", "[data]\ndir = 'elsewhere'\n")

    assert _invoke(["--no-config", "generate", "package-maintainers"]).exit_code == 0
    assert (tmp_path / "package-maintainers.json").exists()
    assert not (tmp_path / "elsewhere").exists()


def test_explicit_config_path_and_invalid_config_stops_every_command(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    bad = _write(tmp_path / "conf" / "bad.toml", "[nope]\n")
    result = _invoke(["--config", str(bad), "generate", "package-maintainers"])
    assert result.exit_code == 1
    assert "unknown section [nope]" in result.output


# ── the data folder for the existing commands ────────────────────────────────


def test_without_a_data_dir_defaults_stay_in_the_current_directory(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    _seed_package_inputs(tmp_path)
    assert _invoke(["generate", "package-maintainers"]).exit_code == 0
    assert (tmp_path / "package-maintainers.json").exists()


def test_data_dir_moves_defaults_but_never_explicit_paths(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    _seed_package_inputs(tmp_path / "d")

    result = _invoke(["--data-dir", "d", "generate", "package-maintainers", "-o", "mine.json"])
    assert result.exit_code == 0, result.output
    assert (tmp_path / "mine.json").exists()
    assert not (tmp_path / "d" / "package-maintainers.json").exists()


def test_data_dir_exists_check_uses_the_moved_path(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    _seed_package_inputs(tmp_path)  # present in cwd, but not in the data folder
    result = _invoke(["--data-dir", "d", "generate", "package-maintainers"])
    assert result.exit_code == 2
    assert "d/package-names.json" in result.output.replace("\\", "/")


def test_data_dir_is_created_for_commands(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    _seed_package_inputs(tmp_path)
    inputs = [
        "--package-names-file",
        "package-names.json",
        "--maintainers-file",
        "maintainers.json",
    ]
    result = _invoke(["--data-dir", "new/data", "generate", "package-maintainers", *inputs])
    assert result.exit_code == 0, result.output
    assert (tmp_path / "new" / "data" / "package-maintainers.json").exists()


def test_repodata_cache_follows_the_data_dir(tmp_path, monkeypatch):
    import rich_click as click

    from feedstock_maintainers.cli import _shared

    monkeypatch.chdir(tmp_path)
    seen = {}

    @click.command()
    def probe() -> None:
        seen["cache"] = _shared.repodata_cache_dir()

    main.add_command(probe, "probe")
    try:
        assert _invoke(["--data-dir", "d", "probe"]).exit_code == 0
        assert seen["cache"] == Path("d") / "repodata_cache"
        assert _invoke(["probe"]).exit_code == 0
        assert seen["cache"] == Path("repodata_cache")
    finally:
        main.commands.pop("probe")


# ── fsm config ... ───────────────────────────────────────────────────────────


def test_config_init_writes_the_template_and_refuses_to_overwrite(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert _invoke(["config", "init"]).exit_code == 0
    assert (tmp_path / "fsm.toml").read_text() == CONFIG_TEMPLATE

    result = _invoke(["config", "init"])
    assert result.exit_code == 1
    assert "already exists" in result.output
    assert _invoke(["config", "init", "--force"]).exit_code == 0


def test_config_validate_and_show(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert "No fsm.toml found" in _invoke(["config", "validate"]).output

    _write(
        tmp_path / "fsm.toml",
        "[data]\ndir = 'data'\n[commands.fetch.maintainer-info]\nconcurrency = 7\n",
    )
    result = _invoke(["config", "validate"])
    assert result.exit_code == 0
    assert "is valid (1 command default(s))" in result.output

    result = _invoke(["config", "show"])
    assert result.exit_code == 0, result.output
    assert "fetch maintainer-info" in result.output
    assert "--concurrency" in result.output
    # `config` only reports: it must not create the data folder.
    assert not (tmp_path / "data").exists()
