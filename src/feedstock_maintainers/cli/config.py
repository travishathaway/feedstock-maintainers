"""`config`: create, check and show fsm.toml, the project configuration file."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import rich_click as click
from rich.console import Console
from rich.table import Table

from .. import config as fsm_config
from ._shared import CONFIG_META, DATA_DIR_META, DATA_DIR_SOURCE_META

_SOURCE_LABELS = {
    "flag": "--data-dir",
    "environment": fsm_config.DATA_DIR_ENV,
    "config": fsm_config.CONFIG_FILENAME,
}


@click.group(
    "config",
    help=f"Create, check and show {fsm_config.CONFIG_FILENAME}, the project configuration.\n\n"
    "Where a value comes from, highest first: a command-line flag, an environment variable, "
    f"{fsm_config.CONFIG_FILENAME}, the command's built-in default.",
)
def config_group() -> None:
    pass


@config_group.command("init")
@click.argument(
    "path",
    type=click.Path(dir_okay=False, path_type=Path),
    default=Path(fsm_config.CONFIG_FILENAME),
    required=False,
)
@click.option("--force", is_flag=True, default=False, help="Overwrite an existing file.")
def config_init(path: Path, force: bool) -> None:
    """Write a commented starter fsm.toml (default: ./fsm.toml)."""
    console = Console()
    if path.exists() and not force:
        raise click.ClickException(f"{path} already exists (pass --force to overwrite it)")
    path.write_text(fsm_config.CONFIG_TEMPLATE, encoding="utf-8")
    console.print(f"[green]Wrote[/] {path}. Edit it, then check it with `fsm config validate`.")


@config_group.command("validate")
@click.pass_context
def config_validate(ctx: click.Context) -> None:
    """Check fsm.toml: known sections and keys, real commands and options, valid values.

    The file is checked as soon as any `fsm` command starts, so getting here means it is valid;
    a problem stops the run with the file, the section and the key at fault.
    """
    console = Console()
    config: fsm_config.Config = ctx.meta[CONFIG_META]
    if config.path is None:
        console.print(f"No {fsm_config.CONFIG_FILENAME} found (built-in defaults are in effect).")
        return
    count = sum(len(options) for group in config.commands.values() for options in group.values())
    console.print(f"[green]✓[/] {config.path} is valid ({count} command default(s)).")


@config_group.command("show")
@click.pass_context
def config_show(ctx: click.Context) -> None:
    """Show the configuration in effect and where each value comes from."""
    console = Console()
    config: fsm_config.Config = ctx.meta[CONFIG_META]
    data_dir: Path | None = ctx.meta[DATA_DIR_META]
    data_dir_source: str | None = ctx.meta[DATA_DIR_SOURCE_META]

    from_file = fsm_config.CONFIG_FILENAME
    settings = Table(title="Settings", title_justify="left", show_edge=False)
    settings.add_column("Setting", style="bold")
    settings.add_column("Value", overflow="fold")
    settings.add_column("From", style="dim")
    if config.path is None:
        config_source = ""
    elif ctx.find_root().params.get("config_path") is not None:
        config_source = f"--config / {fsm_config.CONFIG_ENV}"
    else:
        config_source = "found in this directory or a parent"
    settings.add_row(
        "config file", str(config.path) if config.path else "(none found)", config_source
    )
    settings.add_row(
        "data folder",
        str(data_dir) if data_dir is not None else "(current directory)",
        _SOURCE_LABELS.get(data_dir_source or "", "built-in default"),
    )
    settings.add_row(
        "site output folder",
        str(config.site_output_dir or "web/static/data"),
        from_file if config.site_output_dir else "built-in default",
    )
    settings.add_row(
        "repodata platforms",
        " ".join(config.platforms) if config.platforms else "(none: pass -p to each command)",
        from_file if config.platforms else "built-in default",
    )
    console.print(settings)

    defaults = Table(
        title=f"Command defaults from {from_file}", title_justify="left", show_edge=False
    )
    defaults.add_column("Command", style="bold")
    defaults.add_column("Option")
    defaults.add_column("Value", overflow="fold")
    rows = [
        (f"{group} {command}", key, value)
        for group, commands in config.commands.items()
        for command, options in commands.items()
        for key, value in options.items()
    ]
    if rows:
        for command, key, value in rows:
            defaults.add_row(command, f"--{key.replace('_', '-')}", _format(value))
        console.print()
        console.print(defaults)
    elif config.path is not None:
        console.print(f"\nNo \\[commands] defaults in {config.path}.")


def _format(value: Any) -> str:
    if isinstance(value, list):
        return " ".join(str(item) for item in value)
    return str(value)
