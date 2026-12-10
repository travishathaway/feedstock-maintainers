"""Tests for `open_prs`: the org-wide open-PR sweep and its parsing.

Network access is mocked via httpx2.MockTransport -- no real requests, no token needed.
"""

from __future__ import annotations

import asyncio
import json
import re
from datetime import UTC, datetime

import httpx2
import pytest

from feedstock_maintainers import open_prs
from feedstock_maintainers.github import FetchError


def _node(repo="widget-feedstock", number=1, author="alice", typename="User", **extra):
    node = {
        "number": number,
        "title": extra.pop("title", "Fix the build"),
        "url": f"https://github.com/conda-forge/{repo}/pull/{number}",
        "isDraft": extra.pop("isDraft", False),
        "createdAt": "2026-11-01T00:00:00Z",
        "updatedAt": extra.pop("updatedAt", "2026-11-02T00:00:00Z"),
        "repository": {"name": repo},
        "author": {"login": author, "__typename": typename} if author else None,
        "labels": {"nodes": []},
        "commits": {"nodes": [{"commit": {"statusCheckRollup": extra.pop("rollup", None)}}]},
    }
    node.update(extra)
    return node


def _parsed(node):
    parsed = open_prs.parse_open_pr(node)
    assert parsed is not None
    return parsed


# --- parse_open_pr -------------------------------------------------------------------------------


def test_parse_open_pr_strips_feedstock_suffix_and_reads_fields():
    feedstock, record = _parsed(_node(rollup={"state": "SUCCESS"}))
    assert feedstock == "widget"
    assert record == {
        "number": 1,
        "title": "Fix the build",
        "author": "alice",
        "author_is_bot": False,
        "kind": "human",
        "created_at": "2026-11-01T00:00:00Z",
        "updated_at": "2026-11-02T00:00:00Z",
        "ci_status": "success",
    }


def test_parse_open_pr_skips_non_feedstock_repos():
    assert open_prs.parse_open_pr(_node(repo="conda-forge.github.io")) is None


def test_parse_open_pr_skips_empty_nodes():
    assert open_prs.parse_open_pr({}) is None


@pytest.mark.parametrize(
    ("state", "expected"),
    [
        ("SUCCESS", "success"),
        ("FAILURE", "failure"),
        ("ERROR", "failure"),
        ("PENDING", "pending"),
        ("EXPECTED", "pending"),
    ],
)
def test_parse_open_pr_maps_ci_states(state, expected):
    _, record = _parsed(_node(rollup={"state": state}))
    assert record["ci_status"] == expected


def test_parse_open_pr_no_checks_is_null_ci_status():
    _, record = _parsed(_node(rollup=None))
    assert record["ci_status"] is None
    _, record = _parsed(_node(commits={"nodes": []}))
    assert record["ci_status"] is None


def test_parse_open_pr_flags_autotick_bot_and_classifies_version_update():
    _, record = _parsed(_node(author="regro-cf-autotick-bot", title="widget v1.2.3"))
    assert record["author_is_bot"] is True
    assert record["kind"] == "version_update"


def test_parse_open_pr_deleted_author_is_null_not_bot():
    _, record = _parsed(_node(author=None))
    assert record["author"] is None
    assert record["author_is_bot"] is False


def test_parse_open_pr_draft_wins():
    _, record = _parsed(_node(isDraft=True))
    assert record["kind"] == "draft"


# --- run_open_prs_fetch: window bisection + paging -----------------------------------------------

_WINDOW_RE = re.compile(r"created:(\S+)\.\.(\S+)")
_NOW = datetime(2026, 12, 1, tzinfo=UTC)


def _parse_window(q: str) -> tuple[datetime, datetime]:
    match = _WINDOW_RE.search(q)
    assert match is not None
    start, end = match.groups()
    return datetime.fromisoformat(start), datetime.fromisoformat(end)


def _fake_github(prs_created: list[datetime], page_size: int = 2, cap: int = 3):
    """A search endpoint over `prs_created` (one PR each, numbered by position) honouring a
    result cap and page size, with the cursor as a plain offset."""
    calls: list[str] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        body = json.loads(request.content)
        q = body["variables"]["q"]
        calls.append(q)
        start, end = _parse_window(q)
        matches = [i for i, created in enumerate(prs_created) if start <= created <= end]
        offset = int(body["variables"]["cursor"] or 0)
        reachable = matches[:cap]
        page = reachable[offset : offset + page_size]
        has_next = offset + page_size < len(reachable)
        return httpx2.Response(
            200,
            json={
                "data": {
                    "rateLimit": {"cost": 1, "remaining": 4000, "resetAt": ""},
                    "search": {
                        "issueCount": len(matches),
                        "pageInfo": {
                            "hasNextPage": has_next,
                            "endCursor": str(offset + page_size) if has_next else None,
                        },
                        "nodes": [_node(number=i) for i in page],
                    },
                }
            },
        )

    return handler, calls


def _run(handler, monkeypatch):
    monkeypatch.setattr(open_prs, "_SEARCH_RESULT_CAP", 3)
    client = httpx2.AsyncClient(transport=httpx2.MockTransport(handler))
    return asyncio.run(
        open_prs.run_open_prs_fetch("token", requests_per_second=0, now=_NOW, client=client)
    )


def test_sweep_pages_through_a_small_window(monkeypatch):
    handler, calls = _fake_github([datetime(2026, 1, 1, tzinfo=UTC)] * 3)
    payload = _run(handler, monkeypatch)

    assert [pr["number"] for pr in payload["feedstocks"]["widget"]] == [0, 1, 2]
    assert len(calls) == 2  # two pages of 2, no bisection (3 <= cap)
    assert payload["fetched_at"] == "2026-12-01T00:00:00Z"


def test_sweep_bisects_windows_over_the_cap_without_losing_or_duplicating(monkeypatch):
    created = [datetime(2016 + i, 6, 1, tzinfo=UTC) for i in range(10)]
    handler, calls = _fake_github(created)
    payload = _run(handler, monkeypatch)

    assert [pr["number"] for pr in payload["feedstocks"]["widget"]] == list(range(10))
    assert len(calls) > 4  # had to split: 10 PRs, cap 3


def test_sweep_windows_never_overlap(monkeypatch):
    # A PR exactly on a bisection boundary must land in exactly one half.
    created = [datetime(2016 + i, 1, 1, tzinfo=UTC) for i in range(8)]
    handler, _ = _fake_github(created)
    payload = _run(handler, monkeypatch)
    assert len(payload["feedstocks"]["widget"]) == 8


def test_sweep_failure_raises_fetch_error(monkeypatch):
    monkeypatch.setattr(asyncio, "sleep", _no_sleep)

    def handler(_request):
        return httpx2.Response(502, text="bad gateway")

    client = httpx2.AsyncClient(transport=httpx2.MockTransport(handler))
    with pytest.raises(FetchError):
        asyncio.run(
            open_prs.run_open_prs_fetch(
                "token", requests_per_second=0, retries=1, now=_NOW, client=client
            )
        )


async def _no_sleep(_seconds):
    return None


def test_search_query_string_is_inclusive_utc_window():
    q = open_prs.search_query_string(
        datetime(2026, 1, 1, tzinfo=UTC), datetime(2026, 1, 2, 12, 30, tzinfo=UTC)
    )
    assert q == (
        "org:conda-forge is:pr is:open archived:false "
        "created:2026-01-01T00:00:00Z..2026-01-02T12:30:00Z"
    )
