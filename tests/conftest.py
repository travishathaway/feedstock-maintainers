"""Shared test setup."""

from __future__ import annotations

import pytest

from feedstock_maintainers import config as fsm_config


@pytest.fixture(autouse=True)
def _isolated_from_project_config(tmp_path, monkeypatch):
    """Run every test in its own empty directory, outside the repository.

    The repository's own fsm.toml (found by walking up from the current directory) would
    otherwise move every command's default files into ./data. A developer's FSM_* variables
    are cleared for the same reason.
    """
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv(fsm_config.CONFIG_ENV, raising=False)
    monkeypatch.delenv(fsm_config.DATA_DIR_ENV, raising=False)
