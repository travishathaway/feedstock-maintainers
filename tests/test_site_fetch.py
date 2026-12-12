"""Tests for `fetch site-data`: downloading the latest `recipe-cache` Actions artifact."""

from __future__ import annotations

import asyncio
import io
import tarfile
import zipfile

import httpx2
import pytest
from click.testing import CliRunner

from feedstock_maintainers import site_fetch
from feedstock_maintainers.cli import main

REPO = "octo/fsm"
API = "https://api.github.com/repos/octo/fsm/actions"
BLOB = "https://blob.example.net/artifact.zip"


def _tarball(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for name, content in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(content)
            tar.addfile(info, io.BytesIO(content))
    return buf.getvalue()


def _artifact_zip(files: dict[str, bytes] | None = None, *, archive_name=None) -> bytes:
    files = files or {
        "maintainers.json": b"{}",
        "recipe_cache/numpy/recipe.yaml": b"package: numpy\n",
    }
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(archive_name or site_fetch.ARCHIVE_NAME, _tarball(files))
    return buf.getvalue()


def _run(run_id: int, created_at: str) -> dict:
    return {"id": run_id, "created_at": created_at}


def _art(artifact_id: int, *, name="recipe-cache", expired=False) -> dict:
    return {"id": artifact_id, "name": name, "expired": expired, "size_in_bytes": 123}


DEFAULT_RUNS = {
    "update.yml": [_run(1, "2026-12-12T00:00:00Z"), _run(2, "2026-12-11T21:00:00Z")],
    "cold-start.yml": [_run(3, "2026-12-12T01:00:00Z")],
}
DEFAULT_ARTIFACTS = {
    1: [_art(10)],
    2: [_art(20)],
    3: [_art(30, expired=True), _art(31, name="something-else")],
}


def _transport(
    runs=None,
    artifacts=None,
    zip_bytes: bytes | None = None,
    seen: list[httpx2.Request] | None = None,
    status: int | None = None,
) -> httpx2.MockTransport:
    runs = DEFAULT_RUNS if runs is None else runs
    artifacts = DEFAULT_ARTIFACTS if artifacts is None else artifacts
    zip_bytes = _artifact_zip() if zip_bytes is None else zip_bytes

    def handler(request: httpx2.Request) -> httpx2.Response:
        if seen is not None:
            seen.append(request)
        if status is not None:
            return httpx2.Response(status)
        url = str(request.url).split("?")[0]
        for workflow, workflow_runs in runs.items():
            if url == f"{API}/workflows/{workflow}/runs":
                assert request.url.params["status"] == "success"
                return httpx2.Response(200, json={"workflow_runs": workflow_runs})
        for run_id, run_artifacts in artifacts.items():
            if url == f"{API}/runs/{run_id}/artifacts":
                return httpx2.Response(200, json={"artifacts": run_artifacts})
        if url.startswith(f"{API}/artifacts/") and url.endswith("/zip"):
            return httpx2.Response(302, headers={"location": BLOB})
        if url == BLOB:
            return httpx2.Response(200, content=zip_bytes)
        return httpx2.Response(404)

    return httpx2.MockTransport(handler)


def _fetch(tmp_path, **kwargs):
    return asyncio.run(
        site_fetch.fetch_site_data(REPO, tmp_path, token="tok", transport=_transport(**kwargs))
    )


@pytest.mark.parametrize("bad", ["", "nope", "a/b/c", "/name", "owner/", "ow ner/name"])
def test_parse_repo_rejects_malformed_slugs(bad):
    with pytest.raises(site_fetch.SiteFetchError, match="OWNER/NAME"):
        site_fetch.parse_repo(bad)


def test_downloads_and_extracts_the_newest_live_artifact(tmp_path):
    seen: list[httpx2.Request] = []
    result = asyncio.run(
        site_fetch.fetch_site_data(REPO, tmp_path, token="tok", transport=_transport(seen=seen))
    )

    # Run 3 (cold-start) is newest but its recipe-cache artifact expired, so run 1 wins.
    assert result.artifact == site_fetch.ArtifactInfo(10, 1, "2026-12-12T00:00:00Z", 123)
    assert result.extracted == ["maintainers.json", "recipe_cache"]
    assert (tmp_path / "maintainers.json").read_text() == "{}"
    assert (tmp_path / "recipe_cache" / "numpy" / "recipe.yaml").exists()
    # The temporary download dir is cleaned up.
    assert sorted(p.name for p in tmp_path.iterdir()) == ["maintainers.json", "recipe_cache"]

    api = [r for r in seen if r.url.host == "api.github.com"]
    assert all(r.headers["authorization"] == "Bearer tok" for r in api)
    # The token is never forwarded to the blob storage host.
    blob = [r for r in seen if r.url.host == "blob.example.net"]
    assert blob and all("authorization" not in r.headers for r in blob)


def test_missing_cold_start_workflow_is_tolerated(tmp_path):
    result = _fetch(tmp_path, runs={"update.yml": [_run(2, "2026-12-11T21:00:00Z")]})
    assert result.artifact.id == 20


def test_no_live_artifact_explains_the_retention(tmp_path):
    with pytest.raises(site_fetch.SiteFetchError, match="kept for one day"):
        _fetch(tmp_path, artifacts={1: [], 2: [_art(20, expired=True)], 3: []})


def test_auth_failure_is_explained(tmp_path):
    with pytest.raises(site_fetch.SiteFetchError, match=r"HTTP 401.*token"):
        _fetch(tmp_path, status=401)


def test_artifact_without_the_archive_is_rejected(tmp_path):
    with pytest.raises(site_fetch.SiteFetchError, match="does not contain"):
        _fetch(tmp_path, zip_bytes=_artifact_zip(archive_name="other.tar.gz"))


def _fetch_into(dest, files):
    return asyncio.run(
        site_fetch.fetch_site_data(
            REPO, dest, token="tok", transport=_transport(zip_bytes=_artifact_zip(files))
        )
    )


def test_path_traversal_in_the_archive_is_refused(tmp_path):
    with pytest.raises(site_fetch.SiteFetchError, match="Could not extract"):
        _fetch_into(tmp_path / "dest", {"../evil.json": b"{}"})
    assert not (tmp_path / "evil.json").exists()


def test_absolute_paths_in_the_archive_stay_inside_dest(tmp_path):
    dest = tmp_path / "dest"
    _fetch_into(dest, {str(tmp_path / "evil.json"): b"{}"})
    assert not (tmp_path / "evil.json").exists()
    assert (dest / str(tmp_path / "evil.json").lstrip("/")).exists()


# ── Token resolution ──────────────────────────────────────────────────────────


def test_resolve_token_prefers_the_explicit_value_then_env(monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "env-tok")
    monkeypatch.setenv("GH_TOKEN", "gh-tok")
    assert site_fetch.resolve_token("explicit") == "explicit"
    assert site_fetch.resolve_token(None) == "env-tok"
    monkeypatch.delenv("GITHUB_TOKEN")
    assert site_fetch.resolve_token(None) == "gh-tok"


def test_resolve_token_without_any_source_fails_clearly(monkeypatch):
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.delenv("GH_TOKEN", raising=False)
    monkeypatch.setattr(site_fetch.shutil, "which", lambda _: None)
    with pytest.raises(site_fetch.SiteFetchError, match="gh auth login"):
        site_fetch.resolve_token(None)


# ── CLI ───────────────────────────────────────────────────────────────────────


@pytest.fixture
def patched_client(monkeypatch):
    real = site_fetch.httpx2.AsyncClient

    def client(**kwargs):
        kwargs["transport"] = _transport()
        return real(**kwargs)

    monkeypatch.setattr(site_fetch.httpx2, "AsyncClient", client)


def test_cli_prompts_for_the_repository(tmp_path, patched_client):
    result = CliRunner().invoke(
        main,
        ["fetch", "site-data", "--dest", str(tmp_path), "--token", "tok"],
        input="octo/fsm\n",
    )

    assert result.exit_code == 0, result.output
    assert "GitHub repository" in result.output
    assert "from run 1" in result.output
    # Rich wraps at the terminal width (and the tmp path length varies), so compare with
    # whitespace collapsed rather than depending on where the line breaks fall.
    assert "fsm generate site-data" in " ".join(result.output.split())
    assert (tmp_path / "maintainers.json").exists()


def test_cli_prompt_defaults_to_the_upstream_repository(tmp_path, monkeypatch):
    seen: list[str] = []

    async def fake(repo, dest, **kwargs):
        seen.append(repo)
        return site_fetch.SiteFetchResult(
            artifact=site_fetch.ArtifactInfo(1, 1, "now", 0), dest=dest, extracted=[]
        )

    monkeypatch.setattr(site_fetch, "fetch_site_data", fake)

    result = CliRunner().invoke(
        main, ["fetch", "site-data", "--dest", str(tmp_path), "--token", "t"], input="\n"
    )

    assert result.exit_code == 0, result.output
    assert seen == [site_fetch.DEFAULT_REPO]


def test_cli_repo_and_token_env_vars_skip_the_prompt(tmp_path, patched_client):
    result = CliRunner().invoke(
        main,
        ["fetch", "site-data", "--dest", str(tmp_path)],
        env={"FSM_SITE_REPO": REPO, "GITHUB_TOKEN": "tok"},
    )

    assert result.exit_code == 0, result.output
    assert "GitHub repository" not in result.output


def test_cli_reports_a_bad_repo_without_a_traceback(tmp_path):
    result = CliRunner().invoke(
        main, ["fetch", "site-data", "--repo", "not-a-repo", "--dest", str(tmp_path)]
    )

    assert result.exit_code != 0
    assert "OWNER/NAME" in result.output
    assert "Traceback" not in result.output


def test_cli_reports_a_missing_artifact(tmp_path, monkeypatch):
    real = site_fetch.httpx2.AsyncClient
    monkeypatch.setattr(
        site_fetch.httpx2,
        "AsyncClient",
        lambda **kw: real(**{**kw, "transport": _transport(artifacts={1: [], 2: [], 3: []})}),
    )

    result = CliRunner().invoke(
        main, ["fetch", "site-data", "--repo", REPO, "--token", "t", "--dest", str(tmp_path)]
    )

    assert result.exit_code != 0
    assert "No live 'recipe-cache' artifact" in " ".join(result.output.replace("│", " ").split())
