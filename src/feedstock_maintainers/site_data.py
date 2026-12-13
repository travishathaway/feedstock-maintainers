"""Pre-aggregate small, page-ready JSON payloads for the statistics/profile pages.

Mirrors the style of `graph_data.py`: every function here is pure (no file I/O -- the `generate
site-data` CLI command in `cli.py` handles reading inputs and writing outputs) and operates on
the already-parsed contents of the root `*.json` artifacts:

  - `maintainers.json`: {feedstock: [maintainer_login, ...]}
  - `maintainer-info.json`: {login: <GitHub user info>} -- the authoritative "has a profile" set.
    A login absent from this dict never gets a profile page or a profile link, whether it's a
    team handle (contains "/") or a real user whose GitHub fetch 404'd.
  - `maintainer-graph.json`: graphology-format collaboration graph (see `graph_data.build_graph`).
  - `package-names.json`: {feedstock: [package_name, ...]}
  - `package-maintainers.json`: {package_name: [maintainer_login, ...]}
  - `package-downloads.json`: {package_name: {"YYYY-MM": total_downloads}}
  - `package-graph.json`: graphology-format dependency graph (see `graph_data.build_package_graph`
    / `package_graph_to_json`) -- edge direction is package -> dependency.
  - `transitive-dependencies.json`: {"packages": [{name, direct_dependents, transitive_dependents,
    transitive_only_dependents, transitive_only_ratio}, ...]}, on-disk order sorted by
    `transitive_only_dependents` (NOT `transitive_dependents` -- always re-sort before using it
    for a "most depended-on" ranking).
  - `licenses.json`: {feedstock: license} (as produced by `generate maintainers
    --license-output`), omitted for a feedstock whose recipe declares none. Optional -- may not
    exist for an older recipe cache, in which case every package profile's `license` is `None`.
  - `feedstock-activity.json`'s `"feedstocks"` sub-object (as produced by
    `activity.build_feedstock_activity`): {feedstock: {tier, active_maintainers, ...}} for the
    popularity-thresholded tier of feedstocks `activity.py` covers. Optional and partial by
    design -- a feedstock absent from it means "no activity data collected", not "zero active
    maintainers"; every function here distinguishes that `None` from an explicit `0` (see
    `active_maintainer_count_for_feedstocks`).
  - `package-about.json` (as produced by `fetch package-about`, see `package_about.py`):
    {package_name: {status, version, description, summary, home, dev_url, doc_url,
    recipe_maintainers, ...}} -- `info/about.json` metadata for each package's latest version,
    streamed directly from its conda-forge archive via py-rattler. Optional -- a package missing
    from it, or present with `status` other than `"found"`, just means its profile's `about` field
    is `None`, not an error.
  - `open-prs.json` (as produced by `fetch open-prs`, see `open_prs.py`): {"fetched_at": ISO,
    "feedstocks": {feedstock: [{number, title, author, author_is_bot, kind, created_at,
    updated_at, ci_status}, ...]}} -- a snapshot of every open feedstock PR. Optional -- without
    it every maintainer profile's `open_prs` is `None` ("not collected"), distinct from `[]`.
  - `main-ci.json` (as produced by `fetch main-ci`, see `main_ci.py`): {"fetched_at": ISO,
    "feedstocks": {feedstock: {branch, sha, committed_at, ci_status}}} -- the CI state of each
    feedstock's default-branch head commit. Optional -- without it every maintainer profile's
    `main_ci` is `None`.

Design decisions worth calling out (kept consistent across every output so the same number never
looks different on two pages):

  - A "team handle" is any maintainer login containing "/" (e.g. "conda-forge/go"). It is always
    excluded from any *count* of maintainers, but *is* still included in per-entity maintainer
    lists (e.g. a package's `maintainers` array) so the UI can still show it -- just as
    unlinkable plain text, since it has no `maintainer-info.json` entry.
  - Any login missing from `maintainer-info.json` (team handle or unresolved/404'd real user) is
    treated the same way for linking purposes: in every `{"login", "name"}`-shaped entry produced
    here, `name` is `None` exactly when that login has no profile page, and a real display name
    (falling back to the login itself) otherwise. Frontend contract: link to
    `/maintainers/<login>` only when `name` is not `None`.
  - conda's synthetic virtual packages (names starting with "__", e.g. "__glibc", "__unix",
    "__win", "__osx", "__cuda", "__archspec") are solver-injected platform markers, not real
    feedstock-built packages -- they never appear in `package-maintainers.json` and have no
    profile page. They're excluded from every package ranking/list here (`most_depended_on`,
    `transitive_dependencies`, and a package's own `direct_dependencies`/`notable_dependents`)
    since otherwise they'd dominate rankings (e.g. "__glibc" outranks every real package by
    transitive dependents) or show up as an unlinkable, meaningless dependency chip.
  - `IGNORED_PACKAGES` (currently obsolete PyPy pins) are, unlike virtual packages, real
    feedstock-built packages that *do* appear in `package-maintainers.json`/`package-names.json`
    with real maintainers -- they're dropped explicitly (see `is_ignored_package`) everywhere a
    package name could otherwise surface: overview rankings, a package's own profile (none is
    generated), its dependency/dependent chip lists, and a maintainer's `packages` list.
"""

from __future__ import annotations

import bisect
import math
import re
import statistics
import urllib.parse
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Iterator, Mapping
from typing import Any

_TOP_MAINTAINERS_LIMIT = 10
_POPULAR_PACKAGES_LIMIT = 10
_TRANSITIVE_DEPENDENCIES_LIMIT = 6
_CO_MAINTAINERS_LIMIT = 12
_NOTABLE_DEPENDENTS_LIMIT = 8

_FEEDSTOCK_URL_TEMPLATE = "https://github.com/conda-forge/{feedstock}-feedstock"

# Real, feedstock-built packages that are nonetheless excluded from every output here -- unlike
# conda's virtual packages (see `is_virtual_package`), these do have maintainers and would
# otherwise show up in rankings, profile pages, and dependency/dependent chip lists. Currently:
# obsolete PyPy pins with no ongoing maintenance relevance to the site.
IGNORED_PACKAGES = frozenset({"pypy3.6", "pypy3.7", "pypy3.8", "pypy3.9"})


def is_team_handle(login: str) -> bool:
    """A maintainer login is a team handle (e.g. "conda-forge/go"), not an individual user, iff
    it contains "/"."""
    return "/" in login


def is_virtual_package(name: str) -> bool:
    """conda's synthetic virtual packages (solver-injected platform markers such as "__glibc",
    "__unix", "__win") are conventionally named with a leading "__" and never correspond to a
    real, feedstock-built package."""
    return name.startswith("__")


def is_ignored_package(name: str) -> bool:
    """`name` is in `IGNORED_PACKAGES` -- a real package deliberately excluded from every output
    here (see `IGNORED_PACKAGES`), as opposed to `is_virtual_package`'s conda-internal markers."""
    return name in IGNORED_PACKAGES


def team_handles(logins: Iterable[str]) -> set[str]:
    return {login for login in logins if is_team_handle(login)}


def latest_month_downloads(monthly_downloads: dict[str, int]) -> tuple[str | None, int]:
    """Return the (month_key, total) for the most recent "YYYY-MM" key present.

    Months are added incrementally as `fetch package-downloads` runs, so the most recent key
    can't be assumed fixed -- but "YYYY-MM" strings sort correctly as plain strings, so the max
    key is always the most recent month.
    """
    if not monthly_downloads:
        return None, 0
    month = max(monthly_downloads)
    return month, monthly_downloads[month]


def normalize_package_downloads(
    package_downloads: dict[str, dict[str, int]],
) -> dict[str, dict[str, int]]:
    """Decode oddly-encoded keys in `package-downloads.json` into a plain-name lookup.

    Most keys are plain package names, but some are URL-encoded (e.g. "%5flibgcc%5fmutex" for
    "_libgcc_mutex") -- observed *alongside*, not instead of, the plain-string key. Decoding every
    key and keeping the first one seen wins ties; keys are visited already-plain-first (a key
    equal to its own decoded form) so a real plain key always takes precedence over an encoded
    duplicate that decodes to the same name.

    Call once per `generate site-data` run and pass the result to `lookup_package_downloads`,
    rather than decoding on every per-package lookup -- this dataset has ~35k keys, and decoding
    is O(1) work done once here instead of repeated for every one of the ~32k packages looked up.
    """
    normalized: dict[str, dict[str, int]] = {}
    for raw_key in sorted(package_downloads, key=lambda k: (k != urllib.parse.unquote(k), k)):
        name = urllib.parse.unquote(raw_key)
        if name not in normalized:
            normalized[name] = package_downloads[raw_key]
    return normalized


def lookup_package_downloads(
    normalized_package_downloads: dict[str, dict[str, int]], name: str
) -> dict[str, int]:
    """Look up a package's monthly downloads dict by name in an already-normalized dict (see
    `normalize_package_downloads`), defensively falling back to an empty dict (no download data
    yet) rather than raising.
    """
    return normalized_package_downloads.get(name, {})


def _display_name(login: str, maintainer_info: dict[str, dict]) -> str | None:
    """`None` when `login` has no profile page (team handle or unresolved/404'd user); otherwise
    a display name, falling back to the login itself when the GitHub profile has no `name` set.
    """
    info = maintainer_info.get(login)
    if info is None:
        return None
    return info.get("name") or login


_AVATAR_ID_RE = re.compile(r"/u/(\d+)")


def _avatar_id(avatar_url: str | None) -> int | None:
    """GitHub's numeric user id out of an `avatars.githubusercontent.com/u/<id>` URL, or `None`.

    The search index stores just the id (the client rebuilds the URL) to keep it small.
    """
    match = _AVATAR_ID_RE.search(avatar_url or "")
    return int(match.group(1)) if match else None


def build_search_index(
    maintainer_info: dict[str, dict],
    feedstock_counts: dict[str, int],
    package_names: Iterable[str],
    package_downloads: dict[str, dict[str, int]],
) -> dict[str, Any]:
    """Build the site-wide search bar's `search-index.json` payload.

    `maintainers` is `[login, name, avatar_id]` rows (`name` is `""` when the profile has none,
    `avatar_id` is `None` when unknown) ordered by feedstock count, then login; `packages` is the
    package names ordered by last month's downloads, then name. The ordering lets the client break
    score ties by just taking the earlier entry.
    """
    maintainers = [
        [login, info.get("name") or "", _avatar_id(info.get("avatar_url"))]
        for login, info in sorted(
            maintainer_info.items(), key=lambda item: (-feedstock_counts.get(item[0], 0), item[0])
        )
    ]
    normalized_downloads = normalize_package_downloads(package_downloads)
    packages = sorted(
        package_names,
        key=lambda name: (
            -latest_month_downloads(lookup_package_downloads(normalized_downloads, name))[1],
            name,
        ),
    )
    return {"maintainers": maintainers, "packages": packages}


def compute_maintainer_overview(
    maintainers: dict[str, list[str]],
    maintainer_info: dict[str, dict],
    package_maintainers: dict[str, list[str]],
    package_downloads: dict[str, dict[str, int]],
    generated_at: str,
) -> dict[str, Any]:
    """Build the home page's `maintainer-overview.json` payload."""
    package_maintainers = {
        name: logins for name, logins in package_maintainers.items() if not is_ignored_package(name)
    }
    package_downloads = normalize_package_downloads(package_downloads)
    all_logins = {login for names in maintainers.values() for login in names}
    handles = team_handles(all_logins)

    feedstock_count = len(maintainers)
    raw_counts = [len(names) for names in maintainers.values()]
    avg = statistics.mean(raw_counts) if raw_counts else 0.0
    median = statistics.median(raw_counts) if raw_counts else 0
    single_maintainer_count = sum(1 for count in raw_counts if count == 1)
    single_maintainer_pct = (
        (single_maintainer_count / feedstock_count * 100) if feedstock_count else 0.0
    )

    # Per-login feedstock counts, excluding team handles -- used for "top maintainers by
    # feedstocks managed" and as the (defined-but-arbitrary) tiebreak for a package's
    # "top maintainer".
    login_feedstock_counts: Counter[str] = Counter()
    for names in maintainers.values():
        for login in names:
            if login not in handles:
                login_feedstock_counts[login] += 1

    top_maintainer_logins = sorted(
        (login for login in login_feedstock_counts if login in maintainer_info),
        key=lambda login: (-login_feedstock_counts[login], login),
    )[:_TOP_MAINTAINERS_LIMIT]
    top_maintainers = [
        {
            "login": login,
            "name": _display_name(login, maintainer_info),
            "avatar_url": maintainer_info[login].get("avatar_url"),
            "feedstock_count": login_feedstock_counts[login],
        }
        for login in top_maintainer_logins
    ]

    downloads_last_month_by_package = {
        name: latest_month_downloads(lookup_package_downloads(package_downloads, name))[1]
        for name in package_maintainers
    }
    popular_package_names = sorted(
        package_maintainers,
        key=lambda name: (-downloads_last_month_by_package[name], name),
    )[:_POPULAR_PACKAGES_LIMIT]

    popular_packages = []
    for name in popular_package_names:
        package_login_list = package_maintainers[name]
        real_maintainers = [
            m for m in package_login_list if m not in team_handles(package_login_list)
        ]
        profiled_candidates = [m for m in real_maintainers if m in maintainer_info]
        top_maintainer_login = None
        if profiled_candidates:
            top_maintainer_login = min(
                profiled_candidates,
                key=lambda login: (-login_feedstock_counts.get(login, 0), login),
            )
        popular_packages.append(
            {
                "name": name,
                "downloads_last_month": downloads_last_month_by_package[name],
                "maintainer_count": len(real_maintainers),
                "top_maintainer_login": top_maintainer_login,
            }
        )

    return {
        "generated_at": generated_at,
        "stats": {
            "maintainer_count": len(all_logins - handles),
            "feedstock_count": feedstock_count,
            "avg_maintainers_per_feedstock": round(avg, 2),
            "median_maintainers_per_feedstock": median,
            "single_maintainer_feedstock_count": single_maintainer_count,
            "single_maintainer_feedstock_pct": round(single_maintainer_pct, 1),
        },
        "top_maintainers": top_maintainers,
        "popular_packages": popular_packages,
    }


def listed_maintainer_count(
    logins: list[str],
    feedstocks: list[str],
    listed_counts: dict[str, int] | None,
) -> int:
    """People behind a package: its individually listed (non-team) logins, or -- when
    `listed_counts` (feedstock -> head count including team members, see
    `teams.listed_maintainer_counts`) says more -- that larger count. Only a number: who the
    team members are is never available here."""
    handles = team_handles(logins)
    count = len([login for login in logins if login not in handles])
    if listed_counts:
        count = max([count, *(listed_counts.get(fs, 0) for fs in feedstocks)])
    return count


def compute_package_overview(
    package_maintainers: dict[str, list[str]],
    transitive_dependency_records: list[dict],
    package_downloads: dict[str, dict[str, int]],
    generated_at: str,
    package_names: dict[str, list[str]] | None = None,
    listed_counts: dict[str, int] | None = None,
) -> dict[str, Any]:
    """Build the packages page's `package-overview.json` payload. `listed_counts` (optional) adds
    team members to the maintainer counts as a head count only."""
    package_maintainers = {
        name: logins for name, logins in package_maintainers.items() if not is_ignored_package(name)
    }
    package_downloads = normalize_package_downloads(package_downloads)
    package_count = len(package_maintainers)

    feedstocks_by_package = feedstocks_by_package_name(package_names or {})
    maintainer_counts: dict[str, int] = {
        name: listed_maintainer_count(
            logins, feedstocks_by_package.get(name) or [name], listed_counts
        )
        for name, logins in package_maintainers.items()
    }

    le2_count = sum(1 for count in maintainer_counts.values() if count <= 2)
    le2_pct = (le2_count / package_count * 100) if package_count else 0.0

    # The on-disk order in transitive-dependencies.json is sorted by transitive_only_dependents,
    # a different metric -- always re-sort by transitive_dependents before using it for a
    # "most depended-on" / "most depended-on transitive dependencies" ranking. Also restrict to
    # names present in package_maintainers, which excludes conda's virtual packages (see module
    # docstring) -- they have no maintainers and no profile page to link to, and otherwise
    # dominate the top of this ranking.
    ranked_by_transitive_dependents = sorted(
        (
            record
            for record in transitive_dependency_records
            if record["name"] in package_maintainers
        ),
        key=lambda record: (-record["transitive_dependents"], record["name"]),
    )

    most_depended_on = None
    if ranked_by_transitive_dependents:
        top = ranked_by_transitive_dependents[0]
        most_depended_on = {
            "name": top["name"],
            "transitive_dependents": top["transitive_dependents"],
            "maintainer_count": maintainer_counts.get(top["name"], 0),
        }

    transitive_dependencies = [
        {
            "name": record["name"],
            "dependent_feedstocks": record["transitive_dependents"],
            "maintainer_count": maintainer_counts.get(record["name"], 0),
        }
        for record in ranked_by_transitive_dependents[:_TRANSITIVE_DEPENDENCIES_LIMIT]
    ]

    return {
        "generated_at": generated_at,
        "stats": {
            "package_count": package_count,
            "packages_le2_maintainers_count": le2_count,
            "packages_le2_maintainers_pct": round(le2_pct, 1),
            "most_depended_on": most_depended_on,
        },
        "transitive_dependencies": transitive_dependencies,
    }


def _maintainer_graph_adjacency(maintainer_graph: dict) -> dict[str, list[tuple[str, int]]]:
    """Adjacency list keyed by login: [(other_login, shared_feedstock_count), ...], derived from
    `maintainer-graph.json`'s undirected edges (each edge touches both endpoints)."""
    adjacency: dict[str, list[tuple[str, int]]] = defaultdict(list)
    for edge in maintainer_graph.get("edges", []):
        source = edge["source"]
        target = edge["target"]
        weight = edge["attributes"]["weight"]
        adjacency[source].append((target, weight))
        adjacency[target].append((source, weight))
    return adjacency


def build_maintainer_ego_network(
    login: str,
    maintainer_info: dict[str, dict],
    maintainer_graph_adjacency: dict[str, list[tuple[str, int]]],
) -> dict[str, Any]:
    """The center's induced ego subgraph, capped at `_CO_MAINTAINERS_LIMIT` people (the same cap
    and ranking as the "Co-maintainers" list above it) so the rendered graph stays readable --
    an earlier uncapped version was cluttered and unreadable for well-connected maintainers.
    Direct co-maintainers fill the cap first, ranked by shared-feedstock weight (identical
    ranking to `co_maintainers`); any remaining slots are filled with second-degree
    collaborators, ranked by their strongest edge into the direct co-maintainer set. Embedded
    directly into the maintainer's profile payload so the frontend can render (and toggle
    between 1 and 2 degrees of) an ego network without fetching the full
    `maintainer-graph.json`."""
    direct = sorted(
        maintainer_graph_adjacency.get(login, []),
        key=lambda pair: (-pair[1], pair[0]),
    )
    one_hop = [other_login for other_login, _weight in direct[:_CO_MAINTAINERS_LIMIT]]

    visited: dict[str, int] = {login: 0}
    for other_login in one_hop:
        visited[other_login] = 1

    remaining_budget = _CO_MAINTAINERS_LIMIT - len(one_hop)
    if remaining_budget > 0:
        best_weight_by_candidate: dict[str, int] = {}
        for node in one_hop:
            for neighbor, weight in maintainer_graph_adjacency.get(node, []):
                if neighbor in visited:
                    continue
                if weight > best_weight_by_candidate.get(neighbor, -1):
                    best_weight_by_candidate[neighbor] = weight
        two_hop = sorted(
            best_weight_by_candidate,
            key=lambda candidate: (-best_weight_by_candidate[candidate], candidate),
        )[:remaining_budget]
        for other_login in two_hop:
            visited[other_login] = 2

    nodes = [
        {
            "key": node_login,
            "label": _display_name(node_login, maintainer_info) or node_login,
            "distance": distance,
        }
        for node_login, distance in sorted(visited.items(), key=lambda pair: (pair[1], pair[0]))
    ]

    edges_seen: dict[tuple[str, ...], int] = {}
    for node in visited:
        for neighbor, weight in maintainer_graph_adjacency.get(node, []):
            if neighbor in visited:
                lo, hi = sorted((node, neighbor))
                edges_seen[(lo, hi)] = weight
    edges = [
        {"source": source, "target": target, "weight": weight}
        for (source, target), weight in sorted(edges_seen.items())
    ]

    return {"nodes": nodes, "edges": edges}


def build_maintainer_feedstocks_index(
    maintainers: dict[str, list[str]],
) -> dict[str, list[str]]:
    """Invert maintainers.json into {login: [feedstock, ...]} (sorted), for every login that
    appears anywhere, including team handles (callers filter as needed)."""
    by_login: dict[str, list[str]] = defaultdict(list)
    for feedstock, logins in maintainers.items():
        for login in logins:
            by_login[login].append(feedstock)
    return {login: sorted(feedstocks) for login, feedstocks in by_login.items()}


def build_feedstock_priority(
    package_names: dict[str, list[str]],
    normalized_package_downloads: dict[str, dict[str, int]],
    transitive_by_name: dict[str, dict],
) -> Callable[[str], dict[str, Any]]:
    """Return a memoized `feedstock -> {"downloads_last_month", "dependent_feedstock_count"}`
    lookup, used to help a maintainer prioritise among their open PRs.

    A feedstock can build several packages (see `feedstocks_by_package_name`): downloads are
    summed across them, while dependents take the largest single package's
    `transitive_dependents` -- summing would count a feedstock depending on two of its outputs
    twice. `dependent_feedstock_count` is `None` when no output appears in the dependency graph,
    matching package profiles' field of the same name.
    """
    cache: dict[str, dict[str, Any]] = {}

    def lookup(feedstock: str) -> dict[str, Any]:
        if feedstock not in cache:
            names = [
                name
                for name in package_names.get(feedstock) or [feedstock]
                if not is_ignored_package(name)
            ]
            downloads = sum(
                latest_month_downloads(lookup_package_downloads(normalized_package_downloads, n))[1]
                for n in names
            )
            dependents = [
                transitive_by_name[n]["transitive_dependents"]
                for n in names
                if n in transitive_by_name
            ]
            cache[feedstock] = {
                "downloads_last_month": downloads,
                "dependent_feedstock_count": max(dependents) if dependents else None,
            }
        return cache[feedstock]

    return lookup


def open_prs_for_feedstocks(
    feedstocks: Iterable[str],
    open_prs_by_feedstock: dict[str, list[dict]],
    priority: Callable[[str], dict[str, Any]],
) -> list[dict[str, Any]]:
    """Flatten the open PRs on `feedstocks` into profile rows (each PR record plus its
    `feedstock` and that feedstock's `priority` stats), most recently updated first."""
    rows = [
        {"feedstock": feedstock, **pr, **priority(feedstock)}
        for feedstock in feedstocks
        for pr in open_prs_by_feedstock.get(feedstock, [])
    ]
    rows.sort(key=lambda row: (row.get("updated_at") or "", row["feedstock"], row["number"]))
    rows.reverse()
    return rows


HEALTH_TIERS = ("active", "quiet", "needs_attention", "exempt")

# (label, lowest, highest-or-None) buckets for a maintainer's "maintainers per feedstock" chart.
_MAINTAINER_COUNT_BUCKETS: tuple[tuple[str, int, int | None], ...] = (
    ("1", 1, 1),
    ("2", 2, 2),
    ("3", 3, 3),
    ("4-5", 4, 5),
    ("6+", 6, None),
)
_DOWNLOADS_SERIES_MONTHS = 12


def build_feedstock_summary(
    maintainers: dict[str, list[str]],
    package_names: dict[str, list[str]],
    priority: Callable[[str], dict[str, Any]],
    listed_counts: dict[str, int] | None = None,
    feedstock_health: dict[str, dict] | None = None,
    open_prs_by_feedstock: dict[str, list[dict]] | None = None,
    main_ci_by_feedstock: dict[str, dict] | None = None,
) -> Callable[[str], dict[str, Any]]:
    """Return a memoized `feedstock -> row` lookup for the "Feedstocks" table on maintainer
    profiles. Rows hold nothing specific to one maintainer, so a feedstock shared by many people
    is summarised only once.

    Every optional source keeps the "not collected" `None` distinct from a real zero:
    `open_pr_count` is `None` without an open-PR snapshot, `main_ci_status` (`"success"`,
    `"failure"` or `"pending"`, from the `"feedstocks"` sub-object of `main-ci.json`) is `None`
    without a CI snapshot or a CI result on the default branch's head commit, and the
    `health_*`/`last_activity_at` fields are `None` for a feedstock outside the health tier.
    `maintainer_count` counts people the same way package pages do (see
    `listed_maintainer_count`)."""
    cache: dict[str, dict[str, Any]] = {}

    def lookup(feedstock: str) -> dict[str, Any]:
        if feedstock not in cache:
            health = (feedstock_health or {}).get(feedstock)
            cache[feedstock] = {
                "name": feedstock,
                "packages": sorted(
                    name
                    for name in package_names.get(feedstock) or [feedstock]
                    if not is_ignored_package(name)
                ),
                "maintainer_count": listed_maintainer_count(
                    maintainers.get(feedstock, []), [feedstock], listed_counts
                ),
                **priority(feedstock),
                "open_pr_count": (
                    len(open_prs_by_feedstock.get(feedstock, []))
                    if open_prs_by_feedstock is not None
                    else None
                ),
                "main_ci_status": ((main_ci_by_feedstock or {}).get(feedstock) or {}).get(
                    "ci_status"
                ),
                "health_score": health["score"] if health else None,
                "health_tier": health["tier"] if health else None,
                "last_activity_at": health.get("last_activity_at") if health else None,
            }
        return cache[feedstock]

    return lookup


def activity_months(feedstock_activity: dict[str, dict] | None) -> list[str]:
    """Every "YYYY-MM" month that appears in any feedstock's activity window, sorted -- the
    x-axis for a maintainer's monthly activity chart, so quiet months show up as zeros."""
    months: set[str] = set()
    for record in (feedstock_activity or {}).values():
        for activity in record.get("active_maintainers", {}).values():
            months.update(activity.get("monthly", {}))
    return sorted(months)


def feedstock_count_percentiles(counts: Iterable[int]) -> Callable[[int], float]:
    """Return `count -> share of maintainers (0-100, one decimal, floored) maintaining strictly
    fewer feedstocks`, i.e. "maintains more feedstocks than N% of maintainers"."""
    ordered = sorted(counts)

    def percentile(count: int) -> float:
        if not ordered:
            return 0.0
        # Floored, never rounded: the busiest maintainer beats everyone *else*, not 100%.
        return math.floor(bisect.bisect_left(ordered, count) / len(ordered) * 1000) / 10

    return percentile


def _login_activity(
    feedstock: str, login: str, feedstock_activity: dict[str, dict] | None
) -> dict[str, Any] | None:
    """`login`'s activity record on `feedstock`, an empty one when the feedstock is tracked but
    they weren't active, or `None` when the feedstock has no activity data at all."""
    record = (feedstock_activity or {}).get(feedstock)
    if record is None:
        return None
    return record.get("active_maintainers", {}).get(login) or {"total_events": 0, "monthly": {}}


def _feedstock_series(
    monthly_by_feedstock: Mapping[str, Mapping[str, int]], months: list[str]
) -> list[dict[str, Any]]:
    """Every feedstock with something in `months`, largest total first (name breaking ties),
    each with one value per month -- the options a profile's monthly charts can compare.
    Feedstocks with nothing in the window (no downloads, or no PR events) are left out: there
    is nothing of theirs to compare."""
    totals = {
        feedstock: sum(monthly.get(month, 0) for month in months)
        for feedstock, monthly in monthly_by_feedstock.items()
    }
    return [
        {"feedstock": fs, "monthly": [monthly_by_feedstock[fs].get(month, 0) for month in months]}
        for fs in sorted(totals, key=lambda fs: (-totals[fs], fs))
        if totals[fs] > 0
    ]


def _downloads_by_feedstock(
    rows: list[dict[str, Any]], normalized_package_downloads: dict[str, dict[str, int]]
) -> dict[str, Counter[str]]:
    """Monthly downloads per feedstock, crediting each package to one feedstock only: the
    one with the most downloads among those that build it (name breaking ties). The series then
    add up to the deduplicated combined total, as a stacked chart needs."""

    def package_months(name: str) -> dict[str, int]:
        return lookup_package_downloads(normalized_package_downloads, name)

    raw_totals = {
        row["name"]: sum(sum(package_months(pkg).values()) for pkg in row["packages"])
        for row in rows
    }
    claimed: set[str] = set()
    result: dict[str, Counter[str]] = {}
    for row in sorted(rows, key=lambda row: (-raw_totals[row["name"]], row["name"])):
        monthly: Counter[str] = Counter()
        for pkg in row["packages"]:
            if pkg not in claimed:
                claimed.add(pkg)
                monthly.update(package_months(pkg))
        result[row["name"]] = monthly
    return result


def build_maintainer_stats(
    rows: list[dict[str, Any]],
    login_activity: list[dict[str, Any] | None],
    packages: Iterable[str],
    normalized_package_downloads: dict[str, dict[str, int]] | None,
    months: list[str],
    feedstock_count_percentile: float | None,
) -> dict[str, Any]:
    """Aggregate a maintainer's feedstock rows (see `build_feedstock_summary`) into the charts and
    headline numbers of their profile. `login_activity[i]` is their activity on `rows[i]` (see
    `_login_activity`); `months` is the activity chart's x-axis (see `activity_months`).

    Downloads are summed per *package*, not per feedstock, so a package built by two of their
    feedstocks isn't counted twice. `downloads_by_feedstock` and `activity_by_feedstock` split
    the two monthly series by feedstock (see `_feedstock_series`), aligned with
    `downloads_monthly` and `activity_monthly` month by month."""
    monthly_downloads: Counter[str] = Counter()
    if normalized_package_downloads is not None:
        for name in packages:
            monthly_downloads.update(lookup_package_downloads(normalized_package_downloads, name))
    download_months = sorted(monthly_downloads)[-_DOWNLOADS_SERIES_MONTHS:]
    downloads_monthly = [
        {"month": month, "downloads": monthly_downloads[month]} for month in download_months
    ]
    downloads_by_feedstock = (
        _feedstock_series(
            _downloads_by_feedstock(rows, normalized_package_downloads), download_months
        )
        if normalized_package_downloads is not None
        else []
    )

    tracked = [activity for activity in login_activity if activity is not None]
    monthly_events: Counter[str] = Counter()
    for activity in tracked:
        monthly_events.update(activity.get("monthly", {}))
    activity_by_feedstock = _feedstock_series(
        {
            row["name"]: activity.get("monthly", {})
            for row, activity in zip(rows, login_activity, strict=True)
            if activity is not None
        },
        months,
    )

    tier_counts = dict.fromkeys(HEALTH_TIERS, 0) | {"not_scored": 0}
    for row in rows:
        tier_counts[row["health_tier"] or "not_scored"] += 1

    buckets = []
    for label, low, high in _MAINTAINER_COUNT_BUCKETS:
        count = sum(
            1
            for row in rows
            if max(row["maintainer_count"], 1) >= low
            and (high is None or max(row["maintainer_count"], 1) <= high)
        )
        buckets.append({"label": label, "count": count})

    return {
        "downloads_last_month_total": downloads_monthly[-1]["downloads"]
        if downloads_monthly
        else 0,
        "downloads_monthly": downloads_monthly,
        "downloads_by_feedstock": downloads_by_feedstock,
        "activity_monthly": (
            [{"month": month, "events": monthly_events[month]} for month in months]
            if tracked
            else []
        ),
        "activity_by_feedstock": activity_by_feedstock,
        "tracked_feedstock_count": len(tracked),
        "active_feedstock_count": sum(1 for activity in tracked if activity["total_events"] > 0),
        "sole_maintainer_count": sum(1 for row in rows if row["maintainer_count"] == 1),
        "health_tier_counts": tier_counts,
        "maintainer_count_buckets": buckets,
        "feedstock_count_percentile": feedstock_count_percentile,
    }


def main_ci_for_feedstocks(
    feedstocks: Iterable[str],
    main_ci: dict[str, Any],
    priority: Callable[[str], dict[str, Any]],
) -> dict[str, Any]:
    """Summarise the default-branch CI of `feedstocks` from a `main-ci.json` payload:
    `{"fetched_at", "checked", "failing": [row, ...]}`. `checked` counts the feedstocks that have
    a CI result at all (a head commit with no checks says nothing either way); each failing row
    is the feedstock's record plus its `feedstock` name and `priority` stats, sorted by name."""
    records = main_ci.get("feedstocks") or {}
    present = [(feedstock, records[feedstock]) for feedstock in feedstocks if feedstock in records]
    return {
        "fetched_at": main_ci.get("fetched_at"),
        "checked": sum(1 for _, record in present if record.get("ci_status")),
        "failing": [
            {"feedstock": feedstock, **record, **priority(feedstock)}
            for feedstock, record in sorted(present)
            if record.get("ci_status") == "failure"
        ],
    }


def build_maintainer_profile(
    login: str,
    maintainer_info: dict[str, dict],
    maintained_feedstocks: dict[str, list[str]],
    package_names: dict[str, list[str]],
    maintainer_graph_adjacency: dict[str, list[tuple[str, int]]],
    open_prs_by_feedstock: dict[str, list[dict]] | None = None,
    priority: Callable[[str], dict[str, Any]] | None = None,
    *,
    feedstock_summary: Callable[[str], dict[str, Any]] | None = None,
    feedstock_activity: dict[str, dict] | None = None,
    normalized_package_downloads: dict[str, dict[str, int]] | None = None,
    months: list[str] | None = None,
    feedstock_count_percentile: float | None = None,
    main_ci: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build one `maintainers/<login>.json` payload. `login` must be a key of `maintainer_info`.

    `open_prs_by_feedstock` is the `"feedstocks"` sub-object of `open-prs.json`; when it is
    `None` (no snapshot available) the profile's `open_prs` is `None` too, distinct from `[]`
    (snapshot taken, nothing open). `priority` is a `build_feedstock_priority` lookup.

    `feedstock_summary` (see `build_feedstock_summary`) supplies the `feedstocks` table rows;
    without one, rows carry only package names and priority stats (maintainer counts are then 0,
    so `build_maintainer_profiles` always passes one). Each row gains `activity_events`, this
    maintainer's merged-PR events on it in the activity window (`None` when the feedstock isn't
    tracked). See `build_maintainer_stats` for the remaining arguments and the `stats` block.

    `main_ci` is the whole `main-ci.json` payload; without it the profile's `main_ci` is `None`
    (see `main_ci_for_feedstocks`)."""
    info = maintainer_info[login]
    feedstocks = maintained_feedstocks.get(login, [])
    priority = priority or _no_priority
    summary = feedstock_summary or build_feedstock_summary({}, package_names, priority)

    packages: set[str] = set()
    for feedstock in feedstocks:
        effective_names = package_names.get(feedstock) or [feedstock]
        packages.update(name for name in effective_names if not is_ignored_package(name))

    login_activity = [_login_activity(fs, login, feedstock_activity) for fs in feedstocks]
    rows = [
        {**summary(fs), "activity_events": activity["total_events"] if activity else None}
        for fs, activity in zip(feedstocks, login_activity, strict=True)
    ]
    stats = build_maintainer_stats(
        rows,
        login_activity,
        packages,
        normalized_package_downloads,
        months or [],
        feedstock_count_percentile,
    )
    rows.sort(key=lambda row: (-row["downloads_last_month"], row["name"]))

    edges = sorted(
        maintainer_graph_adjacency.get(login, []),
        key=lambda pair: (-pair[1], pair[0]),
    )
    co_maintainers = [
        {
            "login": other_login,
            "name": _display_name(other_login, maintainer_info),
            "shared_feedstocks": weight,
        }
        for other_login, weight in edges[:_CO_MAINTAINERS_LIMIT]
    ]
    most_shared_with = None
    if edges:
        top_login, top_weight = edges[0]
        most_shared_with = {"login": top_login, "shared_feedstocks": top_weight}

    ego_network = build_maintainer_ego_network(login, maintainer_info, maintainer_graph_adjacency)

    return {
        "login": login,
        "name": info.get("name") or login,
        "avatar_url": info.get("avatar_url"),
        "html_url": info.get("html_url"),
        "company": info.get("company"),
        "location": info.get("location"),
        "feedstock_count": len(feedstocks),
        "packages": sorted(packages),
        "co_maintainer_count": len(edges),
        "co_maintainers": co_maintainers,
        "most_shared_with": most_shared_with,
        "ego_network": ego_network,
        "open_prs": (
            open_prs_for_feedstocks(feedstocks, open_prs_by_feedstock, priority)
            if open_prs_by_feedstock is not None
            else None
        ),
        "feedstocks": rows,
        "stats": stats,
        "main_ci": (main_ci_for_feedstocks(feedstocks, main_ci, priority) if main_ci else None),
    }


def _no_priority(_feedstock: str) -> dict[str, Any]:
    return {"downloads_last_month": 0, "dependent_feedstock_count": None}


def build_maintainer_profiles(
    maintainers: dict[str, list[str]],
    maintainer_info: dict[str, dict],
    maintainer_graph: dict,
    package_names: dict[str, list[str]],
    open_prs_by_feedstock: dict[str, list[dict]] | None = None,
    priority: Callable[[str], dict[str, Any]] | None = None,
    *,
    feedstock_activity: dict[str, dict] | None = None,
    feedstock_health: dict[str, dict] | None = None,
    listed_counts: dict[str, int] | None = None,
    normalized_package_downloads: dict[str, dict[str, int]] | None = None,
    main_ci: dict[str, Any] | None = None,
) -> Iterator[tuple[str, dict[str, Any]]]:
    """Yield `(login, profile)` for every login in `maintainer_info` (sorted), the authoritative
    "has a profile" set -- i.e. exactly the logins `maintainers/index.json` should list.
    See `build_maintainer_profile` for `open_prs_by_feedstock`/`priority`/`main_ci`. The
    keyword-only sources are all optional and feed the `feedstocks` rows and `stats` block:
    `feedstock_activity`/`feedstock_health` are the `"feedstocks"` sub-objects of their JSON
    files, `listed_counts` adds team members to head counts, and `normalized_package_downloads`
    (see `normalize_package_downloads`) drives the combined downloads series.
    """
    maintained_feedstocks = build_maintainer_feedstocks_index(maintainers)
    adjacency = _maintainer_graph_adjacency(maintainer_graph)
    priority = priority or _no_priority
    summary = build_feedstock_summary(
        maintainers,
        package_names,
        priority,
        listed_counts,
        feedstock_health,
        open_prs_by_feedstock,
        (main_ci or {}).get("feedstocks"),
    )
    months = activity_months(feedstock_activity)
    percentile = feedstock_count_percentiles(
        len(maintained_feedstocks.get(login, [])) for login in maintainer_info
    )
    for login in sorted(maintainer_info):
        yield (
            login,
            build_maintainer_profile(
                login,
                maintainer_info,
                maintained_feedstocks,
                package_names,
                adjacency,
                open_prs_by_feedstock,
                priority,
                feedstock_summary=summary,
                feedstock_activity=feedstock_activity,
                normalized_package_downloads=normalized_package_downloads,
                months=months,
                feedstock_count_percentile=percentile(len(maintained_feedstocks.get(login, []))),
                main_ci=main_ci,
            ),
        )


def _package_graph_indices(
    package_graph: dict,
) -> tuple[dict[str, list[str]], dict[str, list[str]], dict[str, float]]:
    """Return (successors, predecessors, pagerank_by_name) from a `package-graph.json`-shaped
    graphology graph. An edge {source, target} means source depends on target, so
    `successors[source]` are source's direct dependencies and `predecessors[target]` are
    target's direct dependents.
    """
    pagerank_by_name = {
        node["key"]: node.get("attributes", {}).get("pagerank", 0.0)
        for node in package_graph.get("nodes", [])
    }
    successors: dict[str, list[str]] = defaultdict(list)
    predecessors: dict[str, list[str]] = defaultdict(list)
    for edge in package_graph.get("edges", []):
        successors[edge["source"]].append(edge["target"])
        predecessors[edge["target"]].append(edge["source"])
    return successors, predecessors, pagerank_by_name


def feedstocks_by_package_name(package_names: dict[str, list[str]]) -> dict[str, list[str]]:
    """Invert {feedstock: [package_name, ...]} into {package_name: [feedstock, ...]} (sorted).

    Mirrors `graph_data.build_package_maintainers`'s join exactly: a feedstock missing from
    `package_names` (or mapped to an empty list, e.g. its recipe failed to parse) falls back to
    using the feedstock name itself as the package name, so every feedstock is still reachable
    under some name. A package name produced by more than one feedstock (rare -- e.g. "blas" and
    "lapack" both produce "libblas") lists all of them, sorted, matching how `package-maintainers
    .json` already unions maintainers across such feedstocks rather than picking just one.
    """
    by_package: dict[str, set[str]] = defaultdict(set)
    for feedstock, names in package_names.items():
        for package in names or [feedstock]:
            by_package[package].add(feedstock)
    return {package: sorted(feedstocks) for package, feedstocks in by_package.items()}


def active_maintainer_count_for_feedstocks(
    feedstocks: list[str], feedstock_activity: dict[str, dict] | None
) -> int | None:
    """Number of distinct logins active (declared or not) across `feedstocks` in the trailing
    activity window, or `None` if none of `feedstocks` is covered by `feedstock_activity` (as
    produced by `activity.build_feedstock_activity`) -- distinct from `0`, which means activity
    data exists and says nobody was active. Callers must preserve that
    distinction rather than defaulting a missing feedstock to zero."""
    if not feedstock_activity:
        return None
    covered = [feedstock_activity[fs] for fs in feedstocks if fs in feedstock_activity]
    if not covered:
        return None
    active: set[str] = set()
    for record in covered:
        active.update(record.get("active_maintainers", {}))
    return len(active)


def health_for_feedstocks(
    feedstocks: list[str], feedstock_health: dict[str, dict] | None
) -> dict[str, Any] | None:
    """The health record to show for a package built from `feedstocks`, or `None` if none of them
    has one (health is only collected for the popularity-thresholded tier, so `None` means "not
    collected", never "unhealthy").

    When several feedstocks produce the same package name, the *highest*-scoring covered one is
    used (ties broken by name): giving the benefit of the doubt keeps the label from penalising a
    package because one of its feedstocks happens to be quiet. The chosen feedstock is included
    as `feedstock` so the UI can say where the score came from.
    """
    if not feedstock_health:
        return None
    covered = [(fs, feedstock_health[fs]) for fs in feedstocks if fs in feedstock_health]
    if not covered:
        return None
    feedstock, record = max(covered, key=lambda pair: (pair[1]["score"], pair[0]))
    return {"feedstock": feedstock, **record}


def build_package_list_row(
    profile: dict[str, Any], transitive_record: dict[str, Any] | None
) -> dict[str, Any] | None:
    """One compact row of `packages/list.json`, or `None` for a profile without health data (the
    list only covers packages whose health was collected)."""
    health = profile.get("health")
    if health is None:
        return None
    return {
        "name": profile["name"],
        "downloads_last_month": profile["downloads_last_month"],
        "maintainer_count": profile["maintainer_count"],
        "active_maintainer_count": profile["active_maintainer_count"],
        "last_activity_at": health["last_activity_at"],
        "health_score": health["score"],
        "health_tier": health["tier"],
        "dependent_feedstock_count": profile["dependent_feedstock_count"],
        "transitive_only_ratio": transitive_record["transitive_only_ratio"]
        if transitive_record
        else None,
    }


def build_package_profile(
    name: str,
    maintainer_logins: list[str],
    maintainer_info: dict[str, dict],
    successors: dict[str, list[str]],
    predecessors: dict[str, list[str]],
    pagerank_by_name: dict[str, float],
    transitive_by_name: dict[str, dict],
    normalized_package_downloads: dict[str, dict[str, int]],
    feedstocks: list[str],
    license: str | None,
    feedstock_activity: dict[str, dict] | None = None,
    package_about: dict[str, dict] | None = None,
    feedstock_health: dict[str, dict] | None = None,
    listed_counts: dict[str, int] | None = None,
) -> dict[str, Any]:
    """Build one `packages/<name>.json` payload. `normalized_package_downloads` must already be
    the output of `normalize_package_downloads`. `feedstocks` is the (sorted, non-empty) list of
    feedstock(s) that produce this package name (see `feedstocks_by_package_name`); `license` is
    the declared license of the first of them that has one, or `None`. `feedstock_activity` is the
    optional `"feedstocks"` sub-object of `feedstock-activity.json` (see `activity.py`); omitting
    it (or a package whose feedstock(s) aren't covered) just means `active_maintainer_count` is
    `None`, not an error. `package_about` is the optional `package-about.json` contents (see
    `package_about.py`); omitting it (or a package missing/not `status: "found"` within it) just
    means `about` is `None`. `feedstock_health` is the optional `"feedstocks"` sub-object of
    `feedstock-health.json` (see `feedstock_health.py`); see `health_for_feedstocks` for how
    several feedstocks collapse into one and what `health: None` means."""
    handles = team_handles(maintainer_logins)
    # `maintainer_count` includes team members as a number; `maintainers` never names them.
    maintainer_count = listed_maintainer_count(maintainer_logins, feedstocks, listed_counts)
    maintainers = [
        {"login": login, "name": _display_name(login, maintainer_info)}
        for login in maintainer_logins
        if login not in handles
    ]
    teams = sorted(handles)

    transitive_record = transitive_by_name.get(name)
    dependent_feedstock_count = (
        transitive_record["transitive_dependents"] if transitive_record else None
    )

    # Virtual packages (see module docstring) and IGNORED_PACKAGES are excluded from both lists --
    # they have no profile page to link to and aren't meaningful "dependencies"/"dependents" to a
    # reader.
    direct_dependencies = sorted(
        dep
        for dep in successors.get(name, [])
        if not is_virtual_package(dep) and not is_ignored_package(dep)
    )
    notable_dependents = [
        dependent
        for dependent, _pagerank in sorted(
            (
                (dep, pagerank_by_name.get(dep, 0.0))
                for dep in predecessors.get(name, [])
                if not is_virtual_package(dep) and not is_ignored_package(dep)
            ),
            key=lambda pair: (-pair[1], pair[0]),
        )[:_NOTABLE_DEPENDENTS_LIMIT]
    ]

    monthly = lookup_package_downloads(normalized_package_downloads, name)
    downloads_monthly = [
        {"month": month, "downloads": total} for month, total in sorted(monthly.items())
    ]
    downloads_last_month = downloads_monthly[-1]["downloads"] if downloads_monthly else 0

    feedstock_links = [
        {"name": feedstock, "url": _FEEDSTOCK_URL_TEMPLATE.format(feedstock=feedstock)}
        for feedstock in feedstocks
    ]

    active_maintainer_count = active_maintainer_count_for_feedstocks(feedstocks, feedstock_activity)

    about_record = (package_about or {}).get(name)
    about = (
        {
            "description": about_record.get("description"),
            "summary": about_record.get("summary"),
            "home": about_record.get("home"),
            "dev_url": about_record.get("dev_url"),
            "doc_url": about_record.get("doc_url"),
            "recipe_maintainers": about_record.get("recipe_maintainers", []),
            "version": about_record.get("version"),
        }
        if about_record and about_record.get("status") == "found"
        else None
    )

    return {
        "name": name,
        "maintainers": maintainers,
        "teams": teams,
        "maintainer_count": maintainer_count,
        "active_maintainer_count": active_maintainer_count,
        "dependent_feedstock_count": dependent_feedstock_count,
        "direct_dependencies": direct_dependencies,
        "notable_dependents": notable_dependents,
        "downloads_monthly": downloads_monthly,
        "downloads_last_month": downloads_last_month,
        "feedstocks": feedstock_links,
        "license": license,
        "about": about,
        "health": health_for_feedstocks(feedstocks, feedstock_health),
    }


def build_package_profiles(
    package_maintainers: dict[str, list[str]],
    maintainer_info: dict[str, dict],
    package_graph: dict,
    transitive_dependency_records: list[dict],
    package_downloads: dict[str, dict[str, int]],
    package_names: dict[str, list[str]] | None = None,
    licenses: dict[str, str] | None = None,
    feedstock_activity: dict[str, dict] | None = None,
    package_about: dict[str, dict] | None = None,
    feedstock_health: dict[str, dict] | None = None,
    listed_counts: dict[str, int] | None = None,
) -> Iterator[tuple[str, dict[str, Any]]]:
    """Yield `(name, profile)` for every package in `package_maintainers` (sorted), excluding
    `IGNORED_PACKAGES` -- exactly the names `packages/index.json` should list.

    `package_names` (as produced by `generate maintainers --package-names-output`), `licenses` (as
    produced by `generate maintainers --license-output`), `feedstock_activity` (the `"feedstocks"`
    sub-object of `feedstock-activity.json`, see `activity.py`), and `package_about` (the contents
    of `package-about.json`, see `package_about.py`) are all optional -- omitting them (or passing
    feedstocks/names/packages they don't cover) just means the resulting profile(s) have no known
    feedstock link, license, `active_maintainer_count`, or `about`, rather than raising.
    """
    package_maintainers = {
        name: logins for name, logins in package_maintainers.items() if not is_ignored_package(name)
    }
    successors, predecessors, pagerank_by_name = _package_graph_indices(package_graph)
    transitive_by_name = {record["name"]: record for record in transitive_dependency_records}
    normalized_package_downloads = normalize_package_downloads(package_downloads)
    feedstocks_by_package = feedstocks_by_package_name(package_names or {})
    licenses = licenses or {}
    for name in sorted(package_maintainers):
        feedstocks = feedstocks_by_package.get(name) or [name]
        license = next((licenses[fs] for fs in feedstocks if fs in licenses), None)
        yield (
            name,
            build_package_profile(
                name,
                package_maintainers[name],
                maintainer_info,
                successors,
                predecessors,
                pagerank_by_name,
                transitive_by_name,
                normalized_package_downloads,
                feedstocks,
                license,
                feedstock_activity,
                package_about,
                feedstock_health,
                listed_counts,
            ),
        )
