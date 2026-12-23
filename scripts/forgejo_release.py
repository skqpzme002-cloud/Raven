"""Create a Forgejo release and attach the built ``dist/`` artifacts.

The release workflow runs this after building the wheels, the served-page
tarball and the constraints file. The token comes from ``FORGEJO_TOKEN`` in the
runner environment; uploads go through the host's curl, so no multipart assembly
lives here. A tag whose release already exists fails loudly rather than silently
double-attaching.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

DEFAULT_FORGEJO_URL = "http://127.0.0.1:3200"
DEFAULT_REPO = "skqpzme002-cloud/raven"


class ReleaseError(RuntimeError):
    pass


def release_api_url(forgejo_url: str, repo_name: str) -> str:
    return f"{forgejo_url.rstrip('/')}/api/v1/repos/{repo_name}/releases"


def asset_api_url(forgejo_url: str, repo_name: str, release_id: str) -> str:
    return f"{release_api_url(forgejo_url, repo_name)}/{release_id}/assets"


def _token() -> str:
    return os.environ.get("FORGEJO_TOKEN", "").strip()


def _curl(argv: list[str]) -> str:
    result = subprocess.run(argv, capture_output=True, text=True)  # noqa: S603 - argv built here
    if result.returncode != 0:
        raise ReleaseError(f"curl failed: {result.stderr.strip()}")
    return result.stdout


def create_release(forgejo_url: str, repo_name: str, token: str, tag: str, body: str, *, prerelease: bool) -> str:
    """Create the release and return its numeric id."""
    payload = json.dumps({"tag_name": tag, "name": f"Raven {tag}", "body": body, "prerelease": prerelease})
    out = _curl(
        [
            "curl",
            "-sS",
            "-X",
            "POST",
            "-H",
            f"Authorization: token {token}",
            "-H",
            "Content-Type: application/json",
            "-d",
            payload,
            release_api_url(forgejo_url, repo_name),
        ]
    )
    data = json.loads(out)
    if not isinstance(data, dict) or "id" not in data:
        raise ReleaseError(f"no release id in response: {out[:200]}")
    return str(data["id"])


def upload_asset(forgejo_url: str, repo_name: str, token: str, release_id: str, path: Path) -> None:
    _curl(
        [
            "curl",
            "-sS",
            "-X",
            "POST",
            "-H",
            f"Authorization: token {token}",
            "-F",
            f"attachment=@{path}",
            f"{asset_api_url(forgejo_url, repo_name, release_id)}?name={path.name}",
        ]
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Create a Forgejo release and attach dist/ artifacts.")
    parser.add_argument("--tag", required=True)
    parser.add_argument("--dist-dir", default="dist")
    parser.add_argument("--repo", default=DEFAULT_REPO)
    parser.add_argument("--forgejo-url", default=DEFAULT_FORGEJO_URL)
    parser.add_argument("--prerelease", action="store_true")
    parser.add_argument("--body", default="")
    args = parser.parse_args(argv)

    token = _token()
    if not token:
        print("error: FORGEJO_TOKEN is not set", file=sys.stderr)
        return 1

    dist = Path(args.dist_dir)
    assets = sorted(p for p in dist.iterdir() if p.is_file())
    if not assets:
        print(f"error: no files in {dist}", file=sys.stderr)
        return 1

    try:
        release_id = create_release(args.forgejo_url, args.repo, token, args.tag, args.body, prerelease=args.prerelease)
    except (ReleaseError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    for asset in assets:
        print(f"Uploading {asset.name}...", flush=True)
        try:
            upload_asset(args.forgejo_url, args.repo, token, release_id, asset)
        except ReleaseError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
    print(f"Release {args.tag} ready ({len(assets)} assets).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
