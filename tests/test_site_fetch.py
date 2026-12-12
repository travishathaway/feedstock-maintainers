"""Tests for `fetch site-data`: downloading the deployed site's JSON data."""

from __future__ import annotations

import asyncio
import json
from urllib.parse import unquote

import httpx2
import pytest
from click.testing import CliRunner

from feedstock_maintainers import site_fetch
from feedstock_maintainers.cli import fetch as fetch_module
from feedstock_maintainers.cli import main

BASE = "https://octo.github.io/fsm/"

MAINTAINER_OVERVIEW = {
    "top_maintainers": [{"login": "alice"}],
    "popular_packages": [{"name": "numpy", "top_maintainer_login": "carol"}],
}
PACKAGE_OVERVIEW = {"stats": {"most_depended_on": {"name": "tzdata"}}}
SEARCH_INDEX = {
    "maintainers": [["bob", "Bob", 1], ["dave", "", None], ["erin", "Erin", 2]],
    "packages": ["scipy", "pandas", "rare"],
}
PACKAGE_LIST = {"packages": [{"name": "listed"}]}


def _site(overrides: dict[str, object] | None = None) -> dict[str, bytes]:
    """A fake deployed site: URL path (under /fsm/data/) -> body."""
    files: dict[str, object] = {
        "maintainer-overview.json": MAINTAINER_OVERVIEW,
        "package-overview.json": PACKAGE_OVERVIEW,
        "search-index.json": SEARCH_INDEX,
        "package-list.json": PACKAGE_LIST,
        "feedstock-count-history.json": [],
        "maintainer-history.json": [],
        "maintainer-countries.json": {},
    }
    for login in ("alice", "bob", "carol", "dave", "erin"):
        files[f"maintainers/{login}.json"] = {"login": login}
    for pkg in ("numpy", "tzdata", "scipy", "pandas", "rare", "listed"):
        files[f"packages/{pkg}.json"] = {"name": pkg}
    files["maintainers/index.json"] = ["alice", "bob", "carol", "dave", "erin"]
    files["packages/index.json"] = ["numpy", "tzdata", "scipy", "pandas", "rare", "listed"]
    files.update(overrides or {})
    return {k: json.dumps(v).encode() for k, v in files.items() if v is not None}


def _transport(site: dict[str, bytes], seen: list[str] | None = None) -> httpx2.MockTransport:
    prefix = "/fsm/data/"

    def handler(request: httpx2.Request) -> httpx2.Response:
        path = unquote(request.url.path)
        if seen is not None:
            seen.append(request.url.raw_path.decode())
        if path.startswith(prefix) and path[len(prefix) :] in site:
            return httpx2.Response(200, content=site[path[len(prefix) :]])
        return httpx2.Response(404)

    return httpx2.MockTransport(handler)


def _fetch(tmp_path, site, **kwargs):
    return asyncio.run(
        site_fetch.fetch_site_data(BASE, tmp_path / "data", transport=_transport(site), **kwargs)
    )


def _index(tmp_path, kind):
    return json.loads((tmp_path / "data" / kind / "index.json").read_text())


def test_default_base_url_for_project_and_user_sites():
    assert site_fetch.default_base_url("octo/fsm") == "https://octo.github.io/fsm/"
    assert site_fetch.default_base_url("octo/octo.github.io") == "https://octo.github.io/"


@pytest.mark.parametrize("bad", ["", "nope", "a/b/c", "/name", "owner/", "ow ner/name"])
def test_parse_repo_rejects_malformed_slugs(bad):
    with pytest.raises(site_fetch.SiteFetchError, match="OWNER/NAME"):
        site_fetch.parse_repo(bad)


def test_fetches_top_level_files_and_sampled_profiles(tmp_path):
    result = _fetch(tmp_path, _site(), max_maintainers=1, max_packages=1)

    out = tmp_path / "data"
    assert result.top_level == 7
    for name, _ in site_fetch.TOP_LEVEL_FILES:
        assert (out / name).exists()
    # 1 sampled from the search index (bob), plus everything the overviews link to (alice, carol).
    assert _index(tmp_path, "maintainers") == ["alice", "bob", "carol"]
    # 1 sampled (scipy) + the package-list row + popular package + most depended-on.
    assert _index(tmp_path, "packages") == ["listed", "numpy", "scipy", "tzdata"]
    assert json.loads((out / "maintainers" / "bob.json").read_text()) == {"login": "bob"}
    assert not (out / "maintainers" / "erin.json").exists()
    assert (result.maintainers, result.packages) == (3, 4)
    assert result.warnings == []


def test_all_fetches_everything_listed_in_the_remote_indexes(tmp_path):
    result = _fetch(tmp_path, _site(), fetch_all=True)

    assert _index(tmp_path, "maintainers") == ["alice", "bob", "carol", "dave", "erin"]
    assert len(_index(tmp_path, "packages")) == 6
    assert (result.maintainers, result.packages) == (5, 6)


def test_missing_required_file_explains_the_likely_cause(tmp_path):
    with pytest.raises(site_fetch.SiteFetchError, match="Pages is enabled"):
        _fetch(tmp_path, _site({"maintainer-overview.json": None}))


def test_missing_optional_file_is_a_warning(tmp_path):
    result = _fetch(tmp_path, _site({"package-list.json": None, "maintainer-history.json": None}))

    assert result.top_level == 5
    assert "package-list.json not found, skipping" in result.warnings
    assert not (tmp_path / "data" / "package-list.json").exists()


def test_missing_profile_is_skipped_and_left_out_of_the_index(tmp_path):
    result = _fetch(tmp_path, _site({"maintainers/bob.json": None}), max_maintainers=5)

    assert "bob" not in _index(tmp_path, "maintainers")
    assert "maintainers/bob.json not found, skipping" in result.warnings


def test_unsafe_profile_names_are_never_written(tmp_path):
    site = _site({"search-index.json": {"maintainers": [["../evil", "", None]], "packages": []}})
    result = _fetch(tmp_path, site, max_maintainers=5)

    assert any("unsafe" in w for w in result.warnings)
    assert not (tmp_path / "evil.json").exists()
    assert "../evil" not in _index(tmp_path, "maintainers")


def test_names_are_url_encoded_in_requests(tmp_path):
    seen: list[str] = []
    site = _site({"packages/c++-compiler.json": {"name": "c++-compiler"}})
    site["search-index.json"] = json.dumps(
        {"maintainers": [], "packages": ["c++-compiler"]}
    ).encode()
    asyncio.run(
        site_fetch.fetch_site_data(
            BASE, tmp_path / "data", transport=_transport(site, seen), max_packages=5
        )
    )

    assert "/fsm/data/packages/c%2B%2B-compiler.json" in seen
    assert (tmp_path / "data" / "packages" / "c++-compiler.json").exists()


# ── CLI ───────────────────────────────────────────────────────────────────────


def _patch_transport(monkeypatch, site):
    real = site_fetch.httpx2.AsyncClient

    def client(**kwargs):
        kwargs["transport"] = _transport(site)
        return real(**kwargs)

    monkeypatch.setattr(site_fetch.httpx2, "AsyncClient", client)


def test_cli_prompts_for_the_repository(tmp_path, monkeypatch):
    _patch_transport(monkeypatch, _site())
    out = tmp_path / "data"

    result = CliRunner().invoke(
        main, ["fetch", "site-data", "-o", str(out), "--maintainers", "1"], input="octo/fsm\n"
    )

    assert result.exit_code == 0, result.output
    assert "GitHub repository" in result.output
    assert "https://octo.github.io/fsm/" in result.output
    assert (out / "maintainer-overview.json").exists()


def test_cli_prompt_defaults_to_the_upstream_repository(tmp_path, monkeypatch):
    seen: list[str] = []

    async def fake(base_url, output_dir, **kwargs):
        seen.append(base_url)
        return site_fetch.SiteFetchResult(output_dir=output_dir)

    monkeypatch.setattr(fetch_module.site_fetch, "fetch_site_data", fake)

    result = CliRunner().invoke(main, ["fetch", "site-data", "-o", str(tmp_path)], input="\n")

    assert result.exit_code == 0, result.output
    assert seen == [site_fetch.default_base_url(site_fetch.DEFAULT_REPO)]


def test_cli_repo_option_and_env_var_skip_the_prompt(tmp_path, monkeypatch):
    _patch_transport(monkeypatch, _site())

    result = CliRunner().invoke(
        main,
        ["fetch", "site-data", "-o", str(tmp_path / "a")],
        env={"FSM_SITE_REPO": "octo/fsm"},
    )

    assert result.exit_code == 0, result.output
    assert "GitHub repository" not in result.output


def test_cli_base_url_overrides_the_repo(tmp_path, monkeypatch):
    seen: list[str] = []

    async def fake(base_url, output_dir, **kwargs):
        seen.append(base_url)
        return site_fetch.SiteFetchResult(output_dir=output_dir)

    monkeypatch.setattr(fetch_module.site_fetch, "fetch_site_data", fake)

    args = ["fetch", "site-data", "--repo", "octo/fsm", "--base-url", "https://example.org/x/"]
    result = CliRunner().invoke(main, [*args, "-o", str(tmp_path)])

    assert result.exit_code == 0, result.output
    assert seen == ["https://example.org/x/"]


def test_cli_reports_a_bad_repo_without_a_traceback(tmp_path):
    result = CliRunner().invoke(
        main, ["fetch", "site-data", "--repo", "not-a-repo", "-o", str(tmp_path)]
    )

    assert result.exit_code != 0
    assert "OWNER/NAME" in result.output
    assert "Traceback" not in result.output


def test_cli_reports_a_site_that_is_not_deployed(tmp_path, monkeypatch):
    _patch_transport(monkeypatch, {})

    result = CliRunner().invoke(
        main, ["fetch", "site-data", "--repo", "octo/fsm", "-o", str(tmp_path)]
    )

    assert result.exit_code != 0
    assert "404" in result.output
