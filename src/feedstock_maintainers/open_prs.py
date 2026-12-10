"""Snapshot every open pull request across conda-forge's feedstocks, for the "open pull requests"
section of each maintainer's profile page.

Per-feedstock querying (as `activity.py`/`health_signals.py` do for a popularity tier) doesn't
scale to all ~29k feedstocks, but the set of *open* PRs is small enough (~20k across the whole
org) to pull in one sweep with GitHub's GraphQL `search` connection:
`org:conda-forge is:pr is:open archived:false`.

GitHub search caps every query at 1,000 reachable results, so the sweep is split into `created:`
time windows, split recursively until each window reports at most 1,000 matches (`issueCount`).
Each window is then paged through 25 PRs at a time (larger pages time out). Windows are swept
concurrently, but with few requests in flight and a shared `RatePacer`: search trips GitHub's
secondary rate limits easily. A full sweep is roughly a thousand cheap requests (~15-20
minutes), fine for the 3-hourly update workflow.

Every run is a full snapshot that replaces the previous one: closed/merged PRs simply drop out.
"""

from __future__ import annotations

import asyncio
import math
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx2

from .activity import _OWNER, _post_graphql
from .github import Cooldown, RatePacer
from .health_signals import classify_open_pr, is_bot_actor

_FEEDSTOCK_SUFFIX = "-feedstock"
_SEARCH_RESULT_CAP = 1000  # GitHub search never returns more than this many results per query
# Well under GraphQL's 100-per-connection maximum on purpose: resolving `statusCheckRollup` for
# 50-100 PRs regularly runs past GitHub's 10-second query timeout (an HTML 502), while 25 takes
# 2-5 seconds.
_PAGE_SIZE = 25
# conda-forge's first feedstocks date from 2015; nothing open can predate the org.
_EARLIEST = datetime(2015, 1, 1, tzinfo=UTC)

# GitHub's statusCheckRollup states, lower-cased into the values the frontend understands.
# `EXPECTED` (a required check that hasn't reported yet) reads as pending to a person.
_CI_STATES = {
    "SUCCESS": "success",
    "FAILURE": "failure",
    "ERROR": "failure",
    "PENDING": "pending",
    "EXPECTED": "pending",
}


def _fmt(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def search_query_string(start: datetime, end: datetime) -> str:
    """The search query for open feedstock PRs created in the inclusive window [start, end]."""
    return f"org:{_OWNER} is:pr is:open archived:false created:{_fmt(start)}..{_fmt(end)}"


def build_open_prs_query(page_size: int = _PAGE_SIZE) -> str:
    return (
        "query($q: String!, $cursor: String) {\n"
        "  rateLimit { cost remaining resetAt }\n"
        f"  search(query: $q, type: ISSUE, first: {page_size}, after: $cursor) {{\n"
        "    issueCount\n"
        "    pageInfo { hasNextPage endCursor }\n"
        "    nodes {\n"
        "      ... on PullRequest {\n"
        "        number title url isDraft createdAt updatedAt\n"
        "        repository { name }\n"
        "        author { login __typename }\n"
        "        labels(first: 10) { nodes { name } }\n"
        "        commits(last: 1) { nodes { commit { statusCheckRollup { state } } } }\n"
        "      }\n"
        "    }\n"
        "  }\n"
        "}"
    )


def parse_open_pr(node: dict) -> tuple[str, dict[str, Any]] | None:
    """Turn one search node into `(feedstock, record)`, or `None` for a PR on a repo that isn't a
    feedstock (conda-forge also hosts infrastructure repos) or an empty/non-PR node."""
    repo = (node.get("repository") or {}).get("name") or ""
    if not repo.endswith(_FEEDSTOCK_SUFFIX) or "number" not in node:
        return None
    feedstock = repo[: -len(_FEEDSTOCK_SUFFIX)]

    author = node.get("author")
    commits = (node.get("commits") or {}).get("nodes") or []
    rollup = ((commits[0] or {}).get("commit") or {}).get("statusCheckRollup") if commits else None
    ci_state = (rollup or {}).get("state")

    return feedstock, {
        "number": node["number"],
        "title": node.get("title") or "",
        "author": (author or {}).get("login"),  # None for a deleted ("ghost") account
        "author_is_bot": is_bot_actor(author),
        "kind": classify_open_pr(node),
        "created_at": node.get("createdAt"),
        "updated_at": node.get("updatedAt"),
        "ci_status": _CI_STATES.get(ci_state) if ci_state else None,
    }


@dataclass
class OpenPrSweep:
    """Accumulates parsed PRs across windows and pages, de-duplicated by (feedstock, number) --
    adjacent windows share no second, but a PR can still be reported twice if search results
    shift while a window is being paged."""

    prs: dict[str, dict[int, dict[str, Any]]]
    # Caps requests in flight: search is CPU-heavy on GitHub's side, and concurrency is what
    # trips its secondary rate limits, independently of the steady requests/second pacing.
    in_flight: asyncio.Semaphore
    requests: int = 0
    last_remaining: int = -1

    def add(self, nodes: list[dict]) -> None:
        for node in nodes:
            parsed = parse_open_pr(node or {})
            if parsed is not None:
                feedstock, record = parsed
                self.prs[feedstock][record["number"]] = record

    def by_feedstock(self) -> dict[str, list[dict[str, Any]]]:
        return {
            feedstock: [records[number] for number in sorted(records)]
            for feedstock, records in sorted(self.prs.items())
        }


async def _search_page(
    client: httpx2.AsyncClient,
    sweep: OpenPrSweep,
    query: str,
    search: str,
    cursor: str | None,
    token: str | None,
    retries: int,
    cooldown: Cooldown,
    pacer: RatePacer,
) -> dict[str, Any]:
    async with sweep.in_flight:
        data = await _post_graphql(
            client, query, {"q": search, "cursor": cursor}, token, retries, cooldown, pacer
        )
    sweep.requests += 1
    sweep.last_remaining = (data.get("rateLimit") or {}).get("remaining", sweep.last_remaining)
    return data["search"]


async def _sweep_window(
    client: httpx2.AsyncClient,
    sweep: OpenPrSweep,
    query: str,
    start: datetime,
    end: datetime,
    token: str | None,
    retries: int,
    cooldown: Cooldown,
    pacer: RatePacer,
    on_step: Callable[[str], None],
) -> None:
    search = search_query_string(start, end)
    page = await _search_page(client, sweep, query, search, None, token, retries, cooldown, pacer)

    # Too many matches to reach by paging: split the window into enough equal parts that each
    # would fit if PRs were spread evenly (they aren't -- recent ones are denser -- so a part can
    # still split again), and sweep the parts concurrently; `pacer` still caps the overall rate.
    # Parts are cut on whole seconds and never overlap. A window under two seconds can't be split;
    # take whatever is reachable rather than looping forever.
    span = int((end - start).total_seconds())
    if page["issueCount"] > _SEARCH_RESULT_CAP and span >= 1:
        parts = min(span + 1, max(2, math.ceil(page["issueCount"] / (_SEARCH_RESULT_CAP * 0.75))))
        bounds = [start + timedelta(seconds=span * i // parts) for i in range(parts + 1)]
        windows = [(bounds[0], bounds[1])] + [
            (bounds[i] + timedelta(seconds=1), bounds[i + 1]) for i in range(1, parts)
        ]
        await asyncio.gather(
            *(
                _sweep_window(
                    client, sweep, query, lo, hi, token, retries, cooldown, pacer, on_step
                )
                for lo, hi in windows
                if lo <= hi
            )
        )
        return

    sweep.add(page.get("nodes") or [])
    while page["pageInfo"]["hasNextPage"]:
        page = await _search_page(
            client,
            sweep,
            query,
            search,
            page["pageInfo"]["endCursor"],
            token,
            retries,
            cooldown,
            pacer,
        )
        sweep.add(page.get("nodes") or [])
    on_step(
        f"{sum(len(v) for v in sweep.prs.values())} open PRs so far "
        f"({sweep.requests} requests, {sweep.last_remaining} points left)"
    )


async def run_open_prs_fetch(
    token: str | None,
    requests_per_second: float = 1.0,
    max_in_flight: int = 3,
    retries: int = 4,
    timeout: float = 60.0,
    now: datetime | None = None,
    client: httpx2.AsyncClient | None = None,
    on_step: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Sweep every open feedstock PR and return the `open-prs.json` payload:
    `{"fetched_at": ISO, "feedstocks": {feedstock: [record, ...]}}` (records sorted by number).

    Raises `FetchError` if any request ultimately fails -- a partial sweep would make PRs vanish
    from profile pages, so callers should keep the previous snapshot instead.
    """
    step = on_step or (lambda _description: None)
    now = (now or datetime.now(UTC)).replace(microsecond=0)
    sweep = OpenPrSweep(prs=defaultdict(dict), in_flight=asyncio.Semaphore(max_in_flight))
    query = build_open_prs_query()
    cooldown = Cooldown()
    pacer = RatePacer(requests_per_second)

    owns_client = client is None
    client = client or httpx2.AsyncClient(timeout=timeout)
    try:
        await _sweep_window(
            client, sweep, query, _EARLIEST, now, token, retries, cooldown, pacer, step
        )
    finally:
        if owns_client:
            await client.aclose()

    return {"fetched_at": _fmt(now), "feedstocks": sweep.by_feedstock()}
