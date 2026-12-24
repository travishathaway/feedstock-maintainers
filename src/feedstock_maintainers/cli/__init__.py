"""CLI: `fetch` caches feedstock recipes to disk, `generate` builds artifacts from that cache."""

from __future__ import annotations

from pathlib import Path

import rich_click as click
from click.core import ParameterSource

from .. import config as fsm_config
from ..pipeline import step_overrides

# Imported as modules, not `from .fetch import fetch`, so that
# `feedstock_maintainers.cli.fetch`/`.generate` keep referring to the submodules (which
# tests/test_cli.py monkeypatches network-fetch functions on) rather than being shadowed by the
# `fetch`/`generate` click.Group objects defined inside them.
from . import config as _config
from . import fetch as _fetch
from . import generate as _generate
from . import run as _run
from ._shared import CONFIG_META, DATA_DIR_META, DATA_DIR_SOURCE_META


@click.group()
@click.option(
    "--config",
    "config_path",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    envvar=fsm_config.CONFIG_ENV,
    default=None,
    help=f"Configuration file. Default: the nearest {fsm_config.CONFIG_FILENAME} in the current "
    f"directory or a parent. Also read from {fsm_config.CONFIG_ENV}.",
)
@click.option(
    "--no-config",
    is_flag=True,
    default=False,
    help=f"Ignore any {fsm_config.CONFIG_FILENAME}.",
)
@click.option(
    "--data-dir",
    type=click.Path(file_okay=False, path_type=Path),
    envvar=fsm_config.DATA_DIR_ENV,
    default=None,
    help="Folder that every command's default data files and caches live in. Overrides `[data] "
    f"dir` in {fsm_config.CONFIG_FILENAME}; also read from {fsm_config.DATA_DIR_ENV}. Default: "
    "the current directory. Paths you pass explicitly (e.g. --output) are used as given.",
)
@click.pass_context
def main(
    ctx: click.Context, config_path: Path | None, no_config: bool, data_dir: Path | None
) -> None:
    """Track conda-forge feedstock maintainers: fetch recipes, then generate artifacts from them."""
    if no_config:
        config_path = None
    elif config_path is None:
        config_path = fsm_config.find_config(Path.cwd())
    try:
        config = fsm_config.load_config(config_path)
        default_map = fsm_config.build_default_map(config, main)
        step_overrides(config, main)  # [pipeline.steps.*]: checked now, used by `fsm run`
    except fsm_config.ConfigError as exc:
        raise click.ClickException(str(exc)) from exc
    ctx.default_map = fsm_config.merge_default_maps(ctx.default_map, default_map)

    source: str | None = None
    if data_dir is not None:
        param_source = ctx.get_parameter_source("data_dir")
        source = "environment" if param_source is ParameterSource.ENVIRONMENT else "flag"
    elif config.data_dir is not None:
        data_dir, source = config.data_dir, "config"

    ctx.meta[CONFIG_META] = config
    ctx.meta[DATA_DIR_META] = data_dir
    ctx.meta[DATA_DIR_SOURCE_META] = source

    # Commands write straight into the data folder, so make sure it is there. The reporting
    # commands only look at it, and `--help` shouldn't touch the disk.
    reporting = ctx.invoked_subcommand in ("config", "status", "steps")
    if data_dir is not None and not reporting and not ctx.resilient_parsing:
        data_dir.mkdir(parents=True, exist_ok=True)


main.add_command(_fetch.fetch)
main.add_command(_generate.generate)
main.add_command(_run.run)
main.add_command(_run.status)
main.add_command(_run.steps_cmd)
main.add_command(_config.config_group)


if __name__ == "__main__":
    main()
