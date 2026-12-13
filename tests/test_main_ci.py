"""Tests for `main_ci`: the default-branch CI sweep and its parsing.

Network access is mocked via httpx2.MockTransport -- no real requests, no token needed.
"""

from __future__ import annotations

import asyncio
import json
import re
from datetime import UTC, datetime

import httpx2
import pytest

from feedstock_maintainers import main_ci
from feedstock_maintainers.github import FetchError

_NOW = datetime(2026, 12, 1, tzinfo=UTC)
_ALIAS_RE = re.compile(r'(r\d+): repository\(owner: "conda-forge", name: "([^"]+)-feedstock"\)')


def _repo(state="FAILURE", archived=False, oid="abc1234567", branch="main"):
    rollup = {"state": state} if state else None
    return {
        "isArchived": archived,
        "defaultBranchRef": {
            "name": branch,
            "target": {
                "oid": oid,
                "committedDate": "2026-11-20T10:00:00Z",
                "statusCheckRollup": rollup,
            },
        },
    }


async def _no_sleep(_seconds):
    return None


# --- Query and parsing ---------------------------------------------------------------------------


def test_query_aliases_one_repository_per_feedstock():
    query = main_ci.build_main_ci_query(["widget", "gadget"])
    assert _ALIAS_RE.findall(query) == [("r0", "widget"), ("r1", "gadget")]
    assert "statusCheckRollup { state }" in query
    assert "rateLimit" in query


@pytest.mark.parametrize(
    ("state", "expected"),
    [
        ("SUCCESS", "success"),
        ("FAILURE", "failure"),
        ("ERROR", "failure"),
        ("PENDING", "pending"),
        ("EXPECTED", "pending"),
        (None, None),
    ],
)
def test_parse_maps_rollup_states(state, expected):
    record = main_ci.parse_main_ci(_repo(state))
    assert record is not None
    assert record["ci_status"] == expected


def test_parse_keeps_branch_commit_and_date():
    assert main_ci.parse_main_ci(_repo("FAILURE", branch="master")) == {
        "branch": "master",
        "sha": "abc1234567",
        "committed_at": "2026-11-20T10:00:00Z",
        "ci_status": "failure",
    }


def test_parse_skips_archived_and_empty_repositories():
    assert main_ci.parse_main_ci(_repo(archived=True)) is None
    assert main_ci.parse_main_ci({"isArchived": False, "defaultBranchRef": None}) is None


# --- Sweep ---------------------------------------------------------------------------------------


def _fake_github(repos: dict[str, dict | None]):
    """A GraphQL endpoint answering each aliased repository from `repos` (None = not found)."""
    batches: list[list[str]] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        query = json.loads(request.content)["query"]
        aliases = _ALIAS_RE.findall(query)
        batches.append([name for _, name in aliases])
        data: dict = {"rateLimit": {"cost": 1, "remaining": 4000, "resetAt": ""}}
        for alias, name in aliases:
            data[alias] = repos.get(name)
        return httpx2.Response(200, json={"data": data})

    return handler, batches


def _run(handler, feedstocks, **kwargs):
    client = httpx2.AsyncClient(transport=httpx2.MockTransport(handler))
    return asyncio.run(
        main_ci.run_main_ci_fetch(
            feedstocks, "token", requests_per_second=0, now=_NOW, client=client, **kwargs
        )
    )


def test_sweep_batches_every_feedstock_and_drops_missing_archived_and_empty():
    repos = {
        "a": _repo("FAILURE"),
        "b": _repo("SUCCESS"),
        "c": _repo(None),
        "d": _repo(archived=True),
        "e": None,  # deleted/renamed: GitHub answers null for the alias
    }
    handler, batches = _fake_github(repos)
    payload = _run(handler, ["e", "d", "c", "b", "a", "a"], batch_size=2)

    assert payload["fetched_at"] == "2026-12-01T00:00:00Z"
    assert list(payload["feedstocks"]) == ["a", "b", "c"]
    assert payload["feedstocks"]["a"]["ci_status"] == "failure"
    assert payload["feedstocks"]["c"]["ci_status"] is None
    # De-duplicated, sorted and split into batches of 2.
    assert sorted(batches) == [["a", "b"], ["c", "d"], ["e"]]


def test_sweep_failure_raises_fetch_error(monkeypatch):
    monkeypatch.setattr(asyncio, "sleep", _no_sleep)

    def handler(_request):
        return httpx2.Response(502, text="bad gateway")

    with pytest.raises(FetchError):
        _run(handler, ["a", "b", "c"], batch_size=1, retries=1)
