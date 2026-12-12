"""Download the latest `recipe-cache` artifact that `update.yml` uploads, for local use.

`update.yml` runs every few hours and uploads every root artifact (recipe cache, maintainers,
graphs, download stats, health, ...) as a single `recipe_cache.tar.gz` inside the `recipe-cache`
Actions artifact. `pages.yml` builds the site from that same archive, so extracting it into the
repository root and running `fsm generate site-data` reproduces the deployed dataset locally.

Actions artifacts can only be downloaded with a GitHub token (even on public repositories) and
are kept for one day, so the latest successful run is looked up the same way the workflows'
`find-source` jobs do it.
"""

from __future__ import annotations

import asyncio
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import httpx2

DEFAULT_REPO = "travishathaway/feedstock-maintainers"
ARTIFACT_NAME = "recipe-cache"
ARCHIVE_NAME = "recipe_cache.tar.gz"
# Both run the same pipeline (cold-start.yml calls update.yml), so either one's artifact will do.
WORKFLOWS: tuple[str, ...] = ("update.yml", "cold-start.yml")

_API = "https://api.github.com"
_API_VERSION = "2022-11-28"
_REPO_RE = re.compile(r"^(?P<owner>[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?)/(?P<name>[\w.-]+)$")


class SiteFetchError(Exception):
    """The artifact could not be fetched (bad repo, no token, no live artifact, ...)."""


@dataclass(frozen=True)
class ArtifactInfo:
    id: int
    run_id: int
    run_created_at: str
    size_in_bytes: int


@dataclass
class SiteFetchResult:
    artifact: ArtifactInfo
    dest: Path
    extracted: list[str]


def parse_repo(repo: str) -> tuple[str, str]:
    """Split and validate an `OWNER/NAME` GitHub repository slug."""
    match = _REPO_RE.match(repo.strip())
    if not match:
        raise SiteFetchError(f"Invalid repository {repo!r}: expected the form OWNER/NAME.")
    return match["owner"], match["name"]


def resolve_token(token: str | None = None) -> str:
    """The token to use: `token`, else $GITHUB_TOKEN / $GH_TOKEN, else `gh auth token`."""
    for candidate in (token, os.environ.get("GITHUB_TOKEN"), os.environ.get("GH_TOKEN")):
        if candidate and candidate.strip():
            return candidate.strip()
    gh = shutil.which("gh")
    if gh:
        try:
            out = subprocess.run(  # noqa: S603 -- fixed argv, gh resolved via PATH
                [gh, "auth", "token"], capture_output=True, text=True, timeout=10, check=False
            )
        except (OSError, subprocess.SubprocessError):
            out = None
        if out is not None and out.returncode == 0 and out.stdout.strip():
            return out.stdout.strip()
    raise SiteFetchError(
        "Downloading GitHub Actions artifacts requires a GitHub token, even for public "
        "repositories. Pass --token, set GITHUB_TOKEN, or log in with `gh auth login`."
    )


def _headers(token: str) -> dict[str, str]:
    return {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": _API_VERSION,
        "Authorization": f"Bearer {token}",
    }


def _raise_for_status(response: httpx2.Response, what: str) -> None:
    if response.status_code < 400:
        return
    hint = ""
    if response.status_code in (401, 403):
        hint = " Check that the token is valid and can read this repository's Actions."
    elif response.status_code == 404:
        hint = " Check the repository name and that the token can access it."
    raise SiteFetchError(f"HTTP {response.status_code} while {what}.{hint}")


async def _get_json(
    client: httpx2.AsyncClient, url: str, what: str, *, params=None, retries: int = 3
) -> dict:
    """GET a GitHub API URL, retrying transient failures (network errors, 5xx, 429)."""
    last: Exception | None = None
    for attempt in range(retries + 1):
        try:
            response = await client.get(url, params=params)
        except httpx2.HTTPError as exc:
            last = exc
        else:
            if response.status_code < 500 and response.status_code != 429:
                _raise_for_status(response, what)
                try:
                    return response.json()
                except ValueError as exc:
                    raise SiteFetchError(f"Non-JSON response while {what}") from exc
            last = SiteFetchError(f"HTTP {response.status_code}")
        if attempt < retries:
            await asyncio.sleep(0.5 * (2**attempt))
    raise SiteFetchError(f"Failed while {what}: {last}")


async def find_latest_artifact(client: httpx2.AsyncClient, owner: str, name: str) -> ArtifactInfo:
    """The newest live `recipe-cache` artifact across successful runs of `WORKFLOWS`."""
    runs: list[dict] = []
    for workflow in WORKFLOWS:
        url = f"{_API}/repos/{owner}/{name}/actions/workflows/{workflow}/runs"
        try:
            data = await _get_json(
                client,
                url,
                f"listing {workflow} runs",
                params={"status": "success", "per_page": 20},
            )
        except SiteFetchError as exc:
            # A fork may not carry cold-start.yml; only update.yml is essential.
            if workflow != WORKFLOWS[0] and "HTTP 404" in str(exc):
                continue
            raise
        runs.extend(data.get("workflow_runs", []))
    runs.sort(key=lambda run: run["created_at"], reverse=True)

    for run in runs:
        url = f"{_API}/repos/{owner}/{name}/actions/runs/{run['id']}/artifacts"
        data = await _get_json(client, url, f"listing artifacts of run {run['id']}")
        for artifact in data.get("artifacts", []):
            if artifact.get("name") == ARTIFACT_NAME and not artifact.get("expired"):
                return ArtifactInfo(
                    id=artifact["id"],
                    run_id=run["id"],
                    run_created_at=run["created_at"],
                    size_in_bytes=artifact.get("size_in_bytes", 0),
                )

    raise SiteFetchError(
        f"No live '{ARTIFACT_NAME}' artifact found in {owner}/{name}. Artifacts are kept for one "
        f"day, so {WORKFLOWS[0]} must have succeeded recently."
    )


async def download_artifact(
    client: httpx2.AsyncClient,
    owner: str,
    name: str,
    artifact: ArtifactInfo,
    target: Path,
    on_progress: Callable[[int, int | None], None] | None = None,
) -> None:
    """Stream the artifact's zip to `target`. GitHub redirects to blob storage; httpx drops the
    Authorization header on that cross-origin redirect."""
    url = f"{_API}/repos/{owner}/{name}/actions/artifacts/{artifact.id}/zip"
    try:
        async with client.stream("GET", url) as response:
            if response.status_code >= 400:
                await response.aread()
                _raise_for_status(response, f"downloading artifact {artifact.id}")
            length = response.headers.get("content-length")
            total = int(length) if length else (artifact.size_in_bytes or None)
            done = 0
            with target.open("wb") as fh:
                async for chunk in response.aiter_bytes():
                    fh.write(chunk)
                    done += len(chunk)
                    if on_progress:
                        on_progress(done, total)
    except httpx2.HTTPError as exc:
        raise SiteFetchError(f"Failed to download artifact {artifact.id}: {exc}") from exc


def extract_archive(zip_path: Path, dest: Path) -> list[str]:
    """Extract `recipe_cache.tar.gz` from the artifact zip into `dest`; return the top-level names.

    Uses tarfile's "data" filter, which refuses absolute paths, `..` traversal and links that
    point outside `dest`.
    """
    dest.mkdir(parents=True, exist_ok=True)
    try:
        with zipfile.ZipFile(zip_path) as zf:
            if ARCHIVE_NAME not in zf.namelist():
                raise SiteFetchError(f"The artifact does not contain {ARCHIVE_NAME}.")
            with zf.open(ARCHIVE_NAME) as raw, tarfile.open(fileobj=raw, mode="r:gz") as tar:
                members = tar.getmembers()
                tar.extractall(dest, members=members, filter="data")
    except zipfile.BadZipFile as exc:
        raise SiteFetchError("The downloaded artifact is not a valid zip file.") from exc
    except tarfile.TarError as exc:
        raise SiteFetchError(f"Could not extract {ARCHIVE_NAME}: {exc}") from exc
    return sorted({Path(m.name).parts[0] for m in members if Path(m.name).parts})


async def fetch_site_data(
    repo: str,
    dest: Path,
    *,
    token: str,
    timeout: float = 60.0,
    transport: httpx2.AsyncBaseTransport | None = None,
    on_found: Callable[[ArtifactInfo], None] | None = None,
    on_progress: Callable[[int, int | None], None] | None = None,
) -> SiteFetchResult:
    """Find, download and extract the latest `recipe-cache` artifact of `repo` into `dest`."""
    owner, name = parse_repo(repo)
    dest.mkdir(parents=True, exist_ok=True)
    async with httpx2.AsyncClient(
        timeout=timeout, follow_redirects=True, headers=_headers(token), transport=transport
    ) as client:
        artifact = await find_latest_artifact(client, owner, name)
        if on_found:
            on_found(artifact)
        with tempfile.TemporaryDirectory(dir=dest, prefix=".fsm-artifact-") as tmp:
            zip_path = Path(tmp) / f"{ARTIFACT_NAME}.zip"
            await download_artifact(client, owner, name, artifact, zip_path, on_progress)
            extracted = extract_archive(zip_path, dest)
    return SiteFetchResult(artifact=artifact, dest=dest, extracted=extracted)
