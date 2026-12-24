"""`fsm.toml`: project configuration for the data collector and processor.

The file is optional. Without it (and without `--data-dir`/FSM_DATA_DIR) every command behaves
exactly as before: files are read from and written to the current directory.

Where a value comes from, highest first: a command-line flag, an environment variable,
fsm.toml, the command's built-in default. Click gives this order for free once fsm.toml is
turned into a `default_map` (see `build_default_map`), so no command needs to know about the file.

Relative paths in the file are relative to the file's own directory, so the same fsm.toml works
from any subdirectory of the project.

Tokens never belong here: options named `token` are refused. Set GITHUB_TOKEN instead.
"""

from __future__ import annotations

import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import click

CONFIG_FILENAME = "fsm.toml"
CONFIG_ENV = "FSM_CONFIG"
DATA_DIR_ENV = "FSM_DATA_DIR"

_SECTIONS: dict[str, frozenset[str]] = {
    "data": frozenset({"dir", "site_output_dir"}),
    "repodata": frozenset({"platforms"}),
    # Defaults for `fsm run` (checked against its options), plus [pipeline.steps.<step>].
    "pipeline": frozenset(),
    "commands": frozenset(),  # checked against the click command tree instead
}
_SECRET_OPTIONS = frozenset({"token"})


class ConfigError(Exception):
    """fsm.toml could not be read, or says something the CLI can't honour."""


@dataclass(frozen=True)
class Config:
    """fsm.toml as written, with paths made absolute. All fields None/empty without a file."""

    path: Path | None = None
    data_dir: Path | None = None
    site_output_dir: Path | None = None
    platforms: tuple[str, ...] | None = None
    # group -> command -> option -> value, keys exactly as written in the file.
    commands: Mapping[str, Mapping[str, Mapping[str, Any]]] = field(default_factory=dict)
    # [pipeline] without `steps`: defaults for `fsm run`'s own options.
    pipeline: Mapping[str, Any] = field(default_factory=dict)
    # [pipeline.steps.<step>]: option -> value, passed to that step's command by `fsm run`.
    pipeline_steps: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)


def find_config(start: Path) -> Path | None:
    """The nearest `fsm.toml` in `start` or one of its parents, or None."""
    start = start.resolve()
    for directory in (start, *start.parents):
        candidate = directory / CONFIG_FILENAME
        if candidate.is_file():
            return candidate
    return None


def load_config(path: Path | None) -> Config:
    """Parse and check the structure of `path` (None -> an empty `Config`)."""
    if path is None:
        return Config()
    path = path.resolve()
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ConfigError(f"{path}: cannot be read ({exc.strerror or exc})") from exc
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"{path}: invalid TOML: {exc}") from exc

    def where(*keys: str) -> str:
        return f"{path}: [{'.'.join(keys)}]" if keys else str(path)

    for section, value in raw.items():
        if section not in _SECTIONS:
            known = ", ".join(f"[{name}]" for name in _SECTIONS)
            raise ConfigError(f"{where()}: unknown section [{section}] (known: {known})")
        if not isinstance(value, dict):
            raise ConfigError(f"{where()}: `{section}` must be a table, like [{section}]")
        allowed = _SECTIONS[section]
        if allowed:
            unknown = sorted(set(value) - allowed)
            if unknown:
                raise ConfigError(
                    f"{where(section)}: unknown key {unknown[0]!r} "
                    f"(known: {', '.join(sorted(allowed))})"
                )

    base = path.parent
    data = raw.get("data", {})
    repodata = raw.get("repodata", {})

    platforms = repodata.get("platforms")
    if platforms is not None:
        if not isinstance(platforms, list) or not all(isinstance(p, str) for p in platforms):
            raise ConfigError(f"{where('repodata')}: `platforms` must be a list of strings")
        if not platforms:
            raise ConfigError(f"{where('repodata')}: `platforms` must not be empty")

    commands = raw.get("commands", {})
    for group, group_commands in commands.items():
        if not isinstance(group_commands, dict):
            raise ConfigError(f"{where('commands')}: `{group}` must be a table")
        for name, options in group_commands.items():
            if not isinstance(options, dict):
                raise ConfigError(
                    f"{where('commands', group)}: `{name}` must be a table, like "
                    f"[commands.{group}.{name}]"
                )

    pipeline = dict(raw.get("pipeline", {}))
    pipeline_steps = pipeline.pop("steps", {})
    if not isinstance(pipeline_steps, dict) or not all(
        isinstance(options, dict) for options in pipeline_steps.values()
    ):
        raise ConfigError(
            f"{where('pipeline')}: `steps` must hold one table per step, like "
            "[pipeline.steps.fetch-feedstock-health-signals]"
        )

    return Config(
        path=path,
        data_dir=_path_setting(data, "dir", base, where("data")),
        site_output_dir=_path_setting(data, "site_output_dir", base, where("data")),
        platforms=tuple(platforms) if platforms is not None else None,
        commands=commands,
        pipeline=pipeline,
        pipeline_steps=pipeline_steps,
    )


def _path_setting(table: Mapping[str, Any], key: str, base: Path, where: str) -> Path | None:
    value = table.get(key)
    if value is None:
        return None
    if not isinstance(value, str) or not value:
        raise ConfigError(f"{where}: `{key}` must be a non-empty string (a path)")
    return base / Path(value).expanduser()


def build_default_map(config: Config, root: click.Group) -> dict[str, Any]:
    """Turn `config` into a click `default_map` for `root`, checking every name and value.

    `[commands.<group>.<command>]` keys may be written as the long option (`rate-limit`, or
    `rate_limit`) or as the parameter name. `[repodata] platforms` becomes the default of every
    command's `--platform` option and `[data] site_output_dir` that of `generate site-data
    --output-dir`, unless `[commands]` sets those explicitly.
    """
    where = str(config.path)
    default_map: dict[str, Any] = {}

    def command_defaults(group_name: str, command_name: str) -> dict[str, Any]:
        return default_map.setdefault(group_name, {}).setdefault(command_name, {})

    for group_name, command, params in _iter_commands(root):
        if config.platforms is not None and "platforms" in params:
            command_defaults(group_name, command.name or "")["platforms"] = list(config.platforms)
        if (
            config.site_output_dir is not None
            and (group_name, command.name) == ("generate", "site-data")
            and "output_dir" in params
        ):
            command_defaults(group_name, "site-data")["output_dir"] = config.site_output_dir

    base = config.path.parent if config.path is not None else Path.cwd()
    for group_name, group_commands in config.commands.items():
        group = root.commands.get(group_name)
        if not isinstance(group, click.Group):
            known = ", ".join(
                sorted(n for n, c in root.commands.items() if isinstance(c, click.Group))
            )
            raise ConfigError(
                f"{where}: [commands.{group_name}]: no such command group (known: {known})"
            )
        for command_name, options in group_commands.items():
            command = group.commands.get(command_name)
            if command is None:
                raise ConfigError(
                    f"{where}: [commands.{group_name}.{command_name}]: no such command "
                    f"(run `fsm {group_name} --help` for the list)"
                )
            command_defaults(group_name, command_name).update(
                check_command_options(
                    command,
                    options,
                    base,
                    f"{where}: [commands.{group_name}.{command_name}]",
                    f"fsm {group_name} {command_name}",
                )
            )

    run = root.commands.get("run")
    if config.pipeline and run is not None and not isinstance(run, click.Group):
        default_map.setdefault("run", {}).update(
            check_command_options(run, config.pipeline, base, f"{where}: [pipeline]", "fsm run")
        )
    return default_map


def check_command_options(
    command: click.Command,
    options: Mapping[str, Any],
    base: Path,
    where: str,
    usage: str,
) -> dict[str, Any]:
    """Check `options` (as written in fsm.toml) against `command`; return {param name: value}.

    Keys may be the long option (`rate-limit` or `rate_limit`) or the parameter name. Path
    values are made absolute against `base`; other values are converted the way click would
    convert them from the command line, so a bad value is reported with its file and key.
    """
    lookup = _option_lookup(command)
    checked: dict[str, Any] = {}
    for key, value in options.items():
        param = lookup.get(_normalise(key))
        if param is None or param.name is None:
            raise ConfigError(f"{where}: `{usage}` has no option {key!r} (see `{usage} --help`)")
        if param.name in _SECRET_OPTIONS:
            raise ConfigError(
                f"{where}: tokens must not be stored in fsm.toml; set the GITHUB_TOKEN "
                "environment variable instead"
            )
        checked[param.name] = _check_value(param, value, base, f"{where}: {key}")
    return checked


def merge_default_maps(base: Mapping[str, Any] | None, extra: Mapping[str, Any]) -> dict[str, Any]:
    """Deep-merge two default maps, `base` winning (it was set by whoever invoked the CLI)."""
    merged: dict[str, Any] = dict(extra)
    for key, value in (base or {}).items():
        if isinstance(value, Mapping) and isinstance(merged.get(key), Mapping):
            merged[key] = merge_default_maps(value, merged[key])
        else:
            merged[key] = value
    return merged


def _iter_commands(root: click.Group):
    for group_name, group in root.commands.items():
        if not isinstance(group, click.Group):
            continue
        for command in group.commands.values():
            yield group_name, command, {p.name for p in command.params}


def _normalise(name: str) -> str:
    return name.lstrip("-").replace("_", "-")


def _option_lookup(command: click.Command) -> dict[str, click.Option]:
    lookup: dict[str, click.Option] = {}
    for param in command.params:
        if not isinstance(param, click.Option) or param.name is None:
            continue
        for opt in param.opts:
            if opt.startswith("--"):
                lookup[_normalise(opt)] = param
        lookup.setdefault(_normalise(param.name), param)
    return lookup


def _check_value(param: click.Option, value: Any, base: Path, where: str) -> Any:
    """Validate `value` for `param` (and make path values absolute against `base`)."""
    if isinstance(value, dict):
        raise ConfigError(f"{where}: expected a value, not a table")
    if param.multiple:
        if not isinstance(value, list):
            raise ConfigError(f"{where}: `{param.opts[0]}` can be repeated, so give a list")
        items = value
    else:
        if isinstance(value, list):
            raise ConfigError(f"{where}: `{param.opts[0]}` takes a single value, not a list")
        items = [value]

    if isinstance(param.type, click.Path):
        resolved = []
        for item in items:
            if not isinstance(item, str) or not item:
                raise ConfigError(f"{where}: expected a path (a non-empty string)")
            resolved.append(base / Path(item).expanduser())
        return resolved if param.multiple else resolved[0]

    # Let click convert the value the same way it would a command-line value, so a typo
    # (`concurrency = "lots"`) is reported now, with the file and key, not mid-run.
    ctx = click.Context(click.Command("fsm"))
    for item in items:
        try:
            param.type.convert(item, param, ctx)
        except click.BadParameter as exc:
            raise ConfigError(f"{where}: {exc.format_message()}") from exc
    return value


CONFIG_TEMPLATE = """\
# fsm.toml -- configuration for `fsm` (feedstock-maintainers).
#
# Where a value comes from, highest first: a command-line flag, an environment variable, this
# file, the command's built-in default. Relative paths are relative to this file's directory.
# Never put tokens here: set GITHUB_TOKEN (and TEAM_READ_TOKEN) in the environment instead.
# Check this file with `fsm config validate`; see what is in effect with `fsm config show`.

[data]
# Folder every data file and cache is read from and written to (maintainers.json,
# recipe_cache/, repodata_cache/, ...). Overridden by `fsm --data-dir` and FSM_DATA_DIR.
# Without it, files live in the current directory.
dir = "data"

# Where `fsm generate site-data` writes the web app's data.
site_output_dir = "web/static/data"

[repodata]
# conda-forge platforms downloaded by `generate package-graph`, `generate
# transitive-dependencies` and `fetch package-about` (the default for their --platform).
platforms = ["noarch", "linux-64", "osx-arm64", "win-64"]

# Defaults for `fsm run` (see `fsm run --help`), and options `fsm run` passes to one step
# (step names: `fsm steps`). For example:
#
# [pipeline]
# skip = ["prs"]
# keep_going = true
#
# [pipeline.steps.fetch-feedstock-health-signals]
# limit = 600

# Defaults for individual commands: [commands.<group>.<command>], keys are the command's long
# options without the leading dashes (see `fsm <group> <command> --help`). For example:
#
# [commands.fetch.maintainer-info]
# concurrency = 25
# rate-limit = 1.2
#
# [commands.generate.feedstock-tiers]
# top-downloads-fraction = 0.10
"""
