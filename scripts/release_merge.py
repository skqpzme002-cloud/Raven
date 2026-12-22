"""Autonomous merge queue: squash-merge open PRs whose CI is green, one at a time.

Runs on oh-home against the home Forgejo (``127.0.0.1:3200``). The agent-convoy
rule: no human reviewer -- a PR merges when it is mergeable, not a draft, and its
head commit's combined status is ``success``. Conflicts and lookup failures are
skipped and reported, never fatal, so one broken branch does not stall the queue.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from collections.abc import Mapping, Sequence

DEFAULT_FORGEJO_URL = "http://127.0.0.1:3200"
DEFAULT_REPO = "skqpzme002-cloud/raven"


class MergeError(RuntimeError):
    pass


def pulls_api_url(forgejo_url: str, repo: str) -> str:
    return f"{forgejo_url.rstrip('/')}/api/v1/repos/{repo}/pulls?state=open"


def status_api_url(forgejo_url: str, repo: str, sha: str) -> str:
    return f"{forgejo_url.rstrip('/')}/api/v1/repos/{repo}/commits/{sha}/status"


def merge_api_url(forgejo_url: str, repo: str, index: int) -> str:
    return f"{forgejo_url.rstrip('/')}/api/v1/repos/{repo}/pulls/{index}/merge"


def pr_head_sha(pr: Mapping) -> str | None:
    """The commit CI runs on for this PR, or ``None`` when the payload is opaque."""
    head = pr.get("head")
    if isinstance(head, dict):
        sha = head.get("sha")
        if isinstance(sha, str):
            return sha
    sha = pr.get("sha")
    return sha if isinstance(sha, str) else None


def should_merge(pr: Mapping, status_state: str) -> bool:
    """The merge decision this bot is allowed to make on its own."""
    return (
        not pr.get("draft", False)
        and not pr.get("merged", False)
        and bool(pr.get("mergeable", False))
        and status_state == "success"
    )


def _request(url: str, token: str, *, method: str = "GET", body: bytes | None = None) -> object:
    req = urllib.request.Request(url, data=body, method=method)
    req.add_header("Authorization", f"token {token}")
    req.add_header("Accept", "application/json")
    if body is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=30) as response:
            raw = response.read().decode("utf-8")
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        raise MergeError(f"HTTP {exc.code}: {exc.read().decode('utf-8', 'replace')[:200]}") from exc
    except urllib.error.URLError as exc:
        raise MergeError(f"unreachable: {exc.reason}") from exc


def merge_pr(forgejo_url: str, repo: str, token: str, index: int) -> None:
    """Squash-merge a PR, raising if the server did not confirm the merge."""
    payload = json.dumps({"Do": "squash"}).encode("utf-8")
    result = _request(merge_api_url(forgejo_url, repo, index), token, method="POST", body=payload)
    if not isinstance(result, dict) or not (result.get("merged") or result.get("merged_at")):
        raise MergeError(f"merge not confirmed for PR #{index}")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Squash-merge green PRs one at a time.")
    parser.add_argument("--repo", default=DEFAULT_REPO)
    parser.add_argument("--forgejo-url", default=DEFAULT_FORGEJO_URL)
    parser.add_argument("--dry-run", action="store_true", help="Report decisions, merge nothing.")
    args = parser.parse_args(argv)

    token = os.environ.get("FORGEJO_TOKEN", "").strip()
    if not token:
        print("error: FORGEJO_TOKEN is not set", file=sys.stderr)
        return 1

    merged: list[int] = []
    skipped: list[str] = []
    try:
        pulls = _request(pulls_api_url(args.forgejo_url, args.repo), token)
        if not isinstance(pulls, list):
            raise MergeError("pulls endpoint did not return a list")
    except MergeError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    for pr in pulls:
        if not isinstance(pr, dict):
            continue
        index = pr.get("number")
        sha = pr_head_sha(pr)
        if not isinstance(index, int) or sha is None:
            skipped.append(f"PR#{index}: no head sha")
            continue
        state = ""
        try:
            status = _request(status_api_url(args.forgejo_url, args.repo, sha), token)
            if isinstance(status, dict):
                state = str(status.get("state") or "")
        except MergeError:
            state = ""

        if not should_merge(pr, state):
            skipped.append(f"PR#{index}: skip ({state or 'no status'}, mergeable={pr.get('mergeable')})")
            continue

        if args.dry_run:
            merged.append(index)
            print(f"would merge PR#{index} ({state})", flush=True)
            continue
        try:
            merge_pr(args.forgejo_url, args.repo, token, index)
            merged.append(index)
            print(f"merged PR#{index} ({state})", flush=True)
        except MergeError as exc:
            skipped.append(f"PR#{index}: {exc}")

    print(f"merged {len(merged)}: {merged or '-'}")
    for note in skipped:
        print(f"  {note}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
