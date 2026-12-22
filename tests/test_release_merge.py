"""The pure merge decisions and URL contract of ``scripts/release_merge.py``."""

from __future__ import annotations

from scripts.release_merge import (
    merge_api_url,
    pr_head_sha,
    pulls_api_url,
    should_merge,
    status_api_url,
)


def test_pulls_api_url() -> None:
    assert pulls_api_url("http://127.0.0.1:3200", "skqpzme002-cloud/raven") == (
        "http://127.0.0.1:3200/api/v1/repos/skqpzme002-cloud/raven/pulls?state=open"
    )


def test_status_and_merge_urls() -> None:
    assert status_api_url("http://x/", "o/r", "abc") == "http://x/api/v1/repos/o/r/commits/abc/status"
    assert merge_api_url("http://x/", "o/r", 7) == "http://x/api/v1/repos/o/r/pulls/7/merge"


def test_pr_head_sha_prefers_head_then_falls_back() -> None:
    assert pr_head_sha({"head": {"sha": "a1"}}) == "a1"
    assert pr_head_sha({"sha": "a2"}) == "a2"
    assert pr_head_sha({"head": {"ref": "x"}}) is None


def test_should_merge_requires_green_and_mergeable_and_not_draft() -> None:
    base = {"draft": False, "merged": False, "mergeable": True}
    assert should_merge(base, "success") is True
    assert should_merge({**base, "mergeable": False}, "success") is False
    assert should_merge({**base, "draft": True}, "success") is False
    assert should_merge(base, "pending") is False
    assert should_merge(base, "") is False
    assert should_merge({**base, "merged": True}, "success") is False
