"""Download the data files of an already-deployed site (GitHub Pages) for local use.

`pages.yml` publishes `web/static/data/**` next to the site itself, so the latest live dataset
is always available at `<pages url>/data/...`. The full dataset is ~170 MB across ~40k files, far
too much for routine local development or CI, so by default this fetches the small top-level
files plus a sample of the most popular maintainer and package profiles (and everything the
overview pages link to), and writes matching `maintainers/index.json` / `packages/index.json`
so `vite build` prerenders exactly what was fetched. `fetch_all=True` mirrors everything.
"""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import quote

import httpx2

DEFAULT_REPO = "travishathaway/feedstock-maintainers"

# (file name, required). A missing required file means the base URL is wrong or the site has
# never been deployed; optional ones are produced independently and may legitimately not exist yet.
TOP_LEVEL_FILES: tuple[tuple[str, bool], ...] = (
    ("maintainer-overview.json", True),
    ("package-overview.json", True),
    ("search-index.json", True),
    ("package-list.json", False),
    ("feedstock-count-history.json", False),
    ("maintainer-history.json", False),
    ("maintainer-countries.json", False),
)

_REPO_RE = re.compile(r"^(?P<owner>[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?)/(?P<name>[\w.-]+)$")


class SiteFetchError(Exception):
    """The site data could not be fetched (bad repo/URL, network failure, ...)."""


@dataclass
class SiteFetchResult:
    output_dir: Path
    top_level: int = 0
    maintainers: int = 0
    packages: int = 0
    warnings: list[str] = field(default_factory=list)


def parse_repo(repo: str) -> tuple[str, str]:
    """Split and validate an `OWNER/NAME` GitHub repository slug."""
    match = _REPO_RE.match(repo.strip())
    if not match:
        raise SiteFetchError(f"Invalid repository {repo!r}: expected the form OWNER/NAME.")
    return match["owner"], match["name"]


def default_base_url(repo: str) -> str:
    """The GitHub Pages URL a repository's site is served from.

    Project sites live at `https://<owner>.github.io/<name>/`; a repository literally named
    `<owner>.github.io` is the user site, served from the domain root.
    """
    owner, name = parse_repo(repo)
    if name.lower() == f"{owner.lower()}.github.io":
        return f"https://{owner}.github.io/"
    return f"https://{owner}.github.io/{name}/"


def _data_url(base_url: str, path: str) -> str:
    return f"{base_url.rstrip('/')}/data/{path}"


def _is_safe_name(name: object) -> bool:
    """Profile names become local file names, so refuse anything that could escape the dir."""
    return (
        isinstance(name, str)
        and bool(name)
        and "/" not in name
        and "\\" not in name
        and "\x00" not in name
        and not name.startswith(".")
    )


def _write_bytes(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(content)
    tmp.replace(path)


def _write_index(path: Path, names: list[str]) -> None:
    _write_bytes(path, (json.dumps(sorted(set(names)), indent=2) + "\n").encode("utf-8"))


async def _get(client: httpx2.AsyncClient, url: str, retries: int = 3) -> httpx2.Response | None:
    """GET `url`; `None` on 404, `SiteFetchError` on anything else that stays wrong."""
    last: Exception | None = None
    for attempt in range(retries + 1):
        try:
            response = await client.get(url)
        except httpx2.HTTPError as exc:
            last = exc
        else:
            if response.status_code == 404:
                return None
            if response.status_code < 400:
                return response
            if response.status_code < 500 and response.status_code != 429:
                raise SiteFetchError(f"HTTP {response.status_code} for {url}")
            last = SiteFetchError(f"HTTP {response.status_code} for {url}")
        if attempt < retries:
            await asyncio.sleep(0.5 * (2**attempt))
    raise SiteFetchError(f"Failed to fetch {url}: {last}")


def _select(
    maintainer_overview: dict,
    package_overview: dict,
    search_index: dict,
    package_list: dict | None,
    max_maintainers: int,
    max_packages: int,
) -> tuple[list[str], list[str]]:
    """Pick the profiles to fetch: the N most popular, plus everything the overviews link to."""
    maintainers: dict[str, None] = {}  # ordered set
    packages: dict[str, None] = {}

    for row in search_index.get("maintainers", [])[:max_maintainers]:
        maintainers[row[0]] = None
    for name in search_index.get("packages", [])[:max_packages]:
        packages[name] = None
    if package_list:
        for row in package_list.get("packages", [])[:max_packages]:
            packages[row["name"]] = None

    for m in maintainer_overview.get("top_maintainers", []):
        maintainers[m["login"]] = None
    for p in maintainer_overview.get("popular_packages", []):
        packages[p["name"]] = None
        if p.get("top_maintainer_login"):
            maintainers[p["top_maintainer_login"]] = None
    most_depended_on = package_overview.get("stats", {}).get("most_depended_on")
    if most_depended_on:
        packages[most_depended_on["name"]] = None

    return list(maintainers), list(packages)


async def fetch_site_data(
    base_url: str,
    output_dir: Path,
    *,
    max_maintainers: int = 50,
    max_packages: int = 50,
    fetch_all: bool = False,
    concurrency: int = 16,
    timeout: float = 30.0,
    transport: httpx2.AsyncBaseTransport | None = None,
    on_progress: Callable[[int, int], None] | None = None,
) -> SiteFetchResult:
    """Download the live site data under `base_url` into `output_dir` (see module docstring)."""
    result = SiteFetchResult(output_dir=output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    async with httpx2.AsyncClient(
        timeout=timeout, follow_redirects=True, transport=transport
    ) as client:
        loaded: dict[str, dict] = {}
        for filename, required in TOP_LEVEL_FILES:
            url = _data_url(base_url, filename)
            response = await _get(client, url)
            if response is None:
                if required:
                    raise SiteFetchError(
                        f"{url} not found (404). Check the repository / --base-url, that GitHub "
                        "Pages is enabled for it, and that its pages.yml workflow has run."
                    )
                result.warnings.append(f"{filename} not found, skipping")
                continue
            try:
                loaded[filename] = response.json()
            except ValueError as exc:
                raise SiteFetchError(f"{url} is not valid JSON") from exc
            _write_bytes(output_dir / filename, response.content)
            result.top_level += 1

        if fetch_all:
            maintainers: list[str] = []
            packages: list[str] = []
            for kind, target in (("maintainers", maintainers), ("packages", packages)):
                url = _data_url(base_url, f"{kind}/index.json")
                response = await _get(client, url)
                if response is None:
                    raise SiteFetchError(f"{url} not found (404); cannot use --all.")
                target.extend(response.json())
        else:
            maintainers, packages = _select(
                loaded["maintainer-overview.json"],
                loaded["package-overview.json"],
                loaded["search-index.json"],
                loaded.get("package-list.json"),
                max_maintainers,
                max_packages,
            )

        jobs = [("maintainers", n) for n in maintainers] + [("packages", n) for n in packages]
        fetched: dict[str, list[str]] = {"maintainers": [], "packages": []}
        semaphore = asyncio.Semaphore(concurrency)
        done = 0

        async def one(kind: str, name: str) -> None:
            nonlocal done
            if not _is_safe_name(name):
                result.warnings.append(f"skipping unsafe {kind} name {name!r}")
                return
            async with semaphore:
                response = await _get(
                    client, _data_url(base_url, f"{kind}/{quote(name, safe='')}.json")
                )
            if response is None:
                result.warnings.append(f"{kind}/{name}.json not found, skipping")
            else:
                _write_bytes(output_dir / kind / f"{name}.json", response.content)
                fetched[kind].append(name)
            done += 1
            if on_progress:
                on_progress(done, len(jobs))

        await asyncio.gather(*(one(kind, name) for kind, name in jobs))

    _write_index(output_dir / "maintainers" / "index.json", fetched["maintainers"])
    _write_index(output_dir / "packages" / "index.json", fetched["packages"])
    result.maintainers = len(fetched["maintainers"])
    result.packages = len(fetched["packages"])
    return result
