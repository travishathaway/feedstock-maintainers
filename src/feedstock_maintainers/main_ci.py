"""Snapshot the CI status of the latest commit on every feedstock's default branch, for the
"failing CI on the default branch" section of each maintainer's profile page.

A red default branch usually means the last merge broke the build, or that the published
packages are stuck on an older build, so it is worth surfacing even when nobody has an open PR.

Unlike `health_signals.py` (a few heavy connections per repo, top tier only), this asks for one
small object per feedstock -- the head commit's `statusCheckRollup` -- so it covers every
feedstock: `batch_size` aliased `repository(...)` objects per GraphQL request, a few requests in
flight at once. Each request costs one GraphQL point; a full sweep of ~30k feedstocks is about a
thousand requests (~15-20 minutes).

`statusCheckRollup` combines check runs (GitHub Actions, Azure Pipelines) and commit statuses on
that commit. A commit with no checks at all (e.g. one pushed with `[ci skip]`) has no rollup and
is recorded with `ci_status: None` -- unknown, not passing.

Every run is a full snapshot that replaces the previous one.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import httpx2

from .activity import _OWNER, _post_graphql
from .github import Cooldown, RatePacer

# Resolving `statusCheckRollup` is what makes these queries slow on GitHub's side: 50 repos take
# ~6 seconds and 100 ~8, uncomfortably close to its 10-second query timeout (an HTML 502).
DEFAULT_BATCH_SIZE = 30

# GitHub's statusCheckRollup states, lower-cased into the values the frontend understands (the
# same mapping as `open_prs.py`). `EXPECTED` -- a required check that hasn't reported -- reads as
# pending to a person.
_CI_STATES = {
    "SUCCESS": "success",
    "FAILURE": "failure",
    "ERROR": "failure",
    "PENDING": "pending",
    "EXPECTED": "pending",
}


def build_main_ci_query(feedstocks: list[str]) -> str:
    """One GraphQL query aliasing a `repository` per feedstock, asking only for its default
    branch's head commit and that commit's combined CI state."""
    aliases = [
        f"  r{index}: repository(owner: {json.dumps(_OWNER)}, "
        f"name: {json.dumps(feedstock + '-feedstock')}) {{\n"
        "    isArchived\n"
        "    defaultBranchRef { name target { ... on Commit {\n"
        "      oid committedDate statusCheckRollup { state }\n"
        "    } } }\n"
        "  }"
        for index, feedstock in enumerate(feedstocks)
    ]
    return "query {\n  rateLimit { cost remaining resetAt }\n" + "\n".join(aliases) + "\n}"


def parse_main_ci(repo_data: dict) -> dict[str, Any] | None:
    """Turn one aliased `repository` object into the record stored per feedstock, or `None` for
    an archived feedstock or one without a default branch (an empty repository): neither has a
    CI status anyone is expected to act on."""
    if repo_data.get("isArchived"):
        return None
    branch = repo_data.get("defaultBranchRef") or {}
    commit = branch.get("target") or {}
    if not commit.get("oid"):
        return None
    state = (commit.get("statusCheckRollup") or {}).get("state")
    return {
        "branch": branch.get("name"),
        "sha": commit["oid"],
        "committed_at": commit.get("committedDate"),
        "ci_status": _CI_STATES.get(state) if state else None,
    }


async def fetch_main_ci_batch(
    client: httpx2.AsyncClient,
    feedstocks: list[str],
    cooldown: Cooldown,
    pacer: RatePacer,
    token: str | None,
    retries: int = 4,
) -> tuple[dict[str, dict[str, Any]], int]:
    """Fetch one batch. Returns `(records, points remaining)`; repos that don't exist (GitHub
    answers `null` for that alias), are archived or are empty are left out of `records`."""
    data = await _post_graphql(
        client, build_main_ci_query(feedstocks), {}, token, retries, cooldown, pacer
    )
    records: dict[str, dict[str, Any]] = {}
    for index, feedstock in enumerate(feedstocks):
        repo_data = data.get(f"r{index}")
        record = parse_main_ci(repo_data) if repo_data else None
        if record is not None:
            records[feedstock] = record
    return records, (data.get("rateLimit") or {}).get("remaining", -1)


async def run_main_ci_fetch(
    feedstocks: list[str],
    token: str | None,
    batch_size: int = DEFAULT_BATCH_SIZE,
    requests_per_second: float = 1.0,
    max_in_flight: int = 3,
    retries: int = 4,
    timeout: float = 60.0,
    now: datetime | None = None,
    client: httpx2.AsyncClient | None = None,
    on_step: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Fetch every feedstock's default-branch CI status and return the `main-ci.json` payload:
    `{"fetched_at": ISO, "feedstocks": {feedstock: {branch, sha, committed_at, ci_status}}}`.

    Raises `FetchError` if any batch ultimately fails -- a partial snapshot would make failures
    silently disappear from profile pages, so callers should keep the previous snapshot instead.
    """
    step = on_step or (lambda _description: None)
    now = (now or datetime.now(UTC)).replace(microsecond=0)
    names = sorted(set(feedstocks))
    batches = [names[i : i + batch_size] for i in range(0, len(names), batch_size)]
    cooldown = Cooldown()
    pacer = RatePacer(requests_per_second)
    in_flight = asyncio.Semaphore(max_in_flight)
    results: dict[str, dict[str, Any]] = {}
    done = 0

    owns_client = client is None
    client = client or httpx2.AsyncClient(timeout=timeout)

    async def run_batch(batch: list[str]) -> None:
        nonlocal done
        async with in_flight:
            records, remaining = await fetch_main_ci_batch(
                client, batch, cooldown, pacer, token, retries
            )
        results.update(records)
        done += 1
        failing = sum(1 for record in results.values() if record["ci_status"] == "failure")
        step(
            f"Batch {done}/{len(batches)}: {len(results)} feedstocks checked, {failing} failing "
            f"({remaining} points left)"
        )

    tasks = [asyncio.ensure_future(run_batch(batch)) for batch in batches]
    try:
        await asyncio.gather(*tasks)
    except BaseException:
        # One batch failed for good: stop the rest before the client is closed under them.
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        raise
    finally:
        if owns_client:
            await client.aclose()

    return {
        "fetched_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "feedstocks": dict(sorted(results.items())),
    }


__all__ = [
    "DEFAULT_BATCH_SIZE",
    "build_main_ci_query",
    "fetch_main_ci_batch",
    "parse_main_ci",
    "run_main_ci_fetch",
]
