"""Deploy a tagged Raven checkout to the oh-home gateway (editable install).

The versioned replacement for the un-versioned ``raven-selfupdate.sh``: deploy a
specific tag or SHA, or the highest stable tag (``--latest-tag``) so a cron or
conveyor can run it unattended, with a pre-deploy gate, a post-restart health
probe (active AND zero restarts), rollback to the previous good commit on
failure, a versioned operational ledger, and optional RAG re-index plus a
Semantica decision record.

The gateway runs from an editable checkout, so a deploy is ``git reset --hard`` +
``uv tool install --editable ... --reinstall`` + a service restart, not a wheel
upgrade (that is ``raven upgrade``). Run ON oh-home, in the checkout this script
ships inside; the defaults name that machine's paths but every one is overridable.

Two knowledge layers ride the deploy:

* RAG Raven (:option:`--reindex`) -- re-seed the Forgejo code index and backfill
  EverOS memory after a successful deploy, so retrieval matches the new commit.
* Semantica (:option:`--record`) -- write the acceptance or rollback decision via
  the harness ``oh-trace.py`` so the cycle is auditable.

Exit codes: 0 deployed and healthy (or dry-run), 1 anything else.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Sequence
from datetime import datetime, timezone
from pathlib import Path

# oh-home defaults; override with flags for another editable checkout.
DEFAULT_REPO = "/home/lab/raven"
DEFAULT_SHIM = "/home/lab/.local/bin/raven"
DEFAULT_EXTRAS = "channel-telegram,dev"
DEFAULT_SERVICE = "raven.service"
DEFAULT_PROBE_SECONDS = 30
DEFAULT_CODE_INDEX_SCRIPT = "/opt/oh-home/runtime/canvas-git-code-index.py"
DEFAULT_REINDEX_REPO = "skqpzme002-cloud/raven"
DEFAULT_RECORD_SHIM = "/opt/openhands-custom/harness/oh-trace.py"
# The everos entry point is a dependency of the raven uv tool, so it lands in the
# tool's own bin dir, not in ~/.local/bin (which holds only the raven shim).
DEFAULT_EVEROS_BIN = "/home/lab/.local/share/uv/tools/raven/bin/everos"
DEFAULT_STATE_FILE = "~/.raven/release-state.json"

_TAG_RE = re.compile(r"^v[0-9][0-9A-Za-z.-]*$")
_SHA_RE = re.compile(r"^[0-9a-f]{40}$")
_VERSION_RE = re.compile(r"^v(\d+)\.(\d+)\.(\d+)$")


class DeployError(RuntimeError):
    """A step the deploy cannot proceed past, named for the reader of the log."""


def classify_ref(target: str) -> str:
    """How ``target`` reads, so a mistake is refused before any git happens.

    Returns one of ``"tag"``, ``"sha"`` or ``"name"``. A tag or SHA also has to
    exist (``resolve_sha`` checks that); this is the shape check only.
    """
    if _TAG_RE.fullmatch(target):
        return "tag"
    if _SHA_RE.fullmatch(target):
        return "sha"
    return "name"


def is_active_line(line: str) -> bool:
    """The single ``systemctl is-active`` answer that counts as active."""
    return line.strip() == "active"


def nrestarts_zero(line: str) -> bool:
    """Whether ``systemctl show -p NRestarts`` reports zero restarts.

    A nonzero count means the service crash-looped under systemd, which is the
    exact failure a bare ``is-active`` misses because systemd keeps re-forking it.
    """
    stripped = line.strip()
    if not stripped.startswith("NRestarts="):
        return False
    try:
        return int(stripped.split("=", 1)[1].strip()) == 0
    except ValueError:
        return False


def health_ok(active_line: str, nrestarts_line: str) -> bool:
    """The deploy's health contract: active AND no crash loop."""
    return is_active_line(active_line) and nrestarts_zero(nrestarts_line)


def ci_status_url(forgejo_url: str, repo_name: str, sha: str) -> str:
    """The combined-commit-status endpoint that answers for ``sha``."""
    return f"{forgejo_url.rstrip('/')}/api/v1/repos/{repo_name}/commits/{sha}/status"


def ci_green(text: str) -> bool:
    """Whether a Forgejo combined-status payload answers ``success``."""
    try:
        payload = json.loads(text)
        return isinstance(payload, dict) and payload.get("state") == "success"
    except ValueError:
        return False


def latest_release_tag(tags: Sequence[str]) -> str | None:
    """The highest stable ``vX.Y.Z``, or ``None`` when none is stable.

    A prerelease (``v1.2.3-rc1``) never answers as latest: an unattended deploy
    must not pick it by default, the same rule ``release.yml`` applies to keep
    prereleases off the release channel. Comparison is numeric, not lexical, so
    ``v0.10.0`` outranks ``v0.9.9``.
    """
    best: tuple[int, int, int] | None = None
    best_tag: str | None = None
    for tag in tags:
        stripped = tag.strip()
        match = _VERSION_RE.fullmatch(stripped)
        if match is None:
            continue
        parsed = (int(match.group(1)), int(match.group(2)), int(match.group(3)))
        if best is None or parsed > best:
            best, best_tag = parsed, stripped
    return best_tag


def state_path(raw: str) -> Path:
    """The ledger file, ``~`` expanded."""
    return Path(raw).expanduser()


def load_state(path: Path) -> dict:
    """The last deploy result on disk, or ``{}`` for a missing or torn file."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def write_state(path: Path, state: dict) -> None:
    """Atomically record the latest deploy result for the next unattended run."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(state, indent=2, sort_keys=True), encoding="utf-8")
    os.replace(tmp, path)


def _run(argv: Sequence[str], *, cwd: Path | None = None, check: bool = True) -> int:
    print(f"  $ {' '.join(argv)}", flush=True)
    result = subprocess.run(argv, cwd=cwd)  # noqa: S603 - argv is built here, not from input
    if check and result.returncode != 0:
        raise DeployError(f"command failed ({result.returncode}): {' '.join(argv)}")
    return result.returncode


def capture_good_sha(repo: Path) -> str:
    """The commit to roll back to if the deploy does not come up healthy."""
    git = shutil.which("git") or "git"
    result = subprocess.run(  # noqa: S607 - resolved above
        [git, "rev-parse", "HEAD"], cwd=repo, capture_output=True, text=True
    )
    if result.returncode != 0:
        raise DeployError(f"could not read the current HEAD: {result.stderr.strip()}")
    return result.stdout.strip()


def list_tags(repo: Path) -> list[str]:
    """The ``v*`` tags this checkout knows; empty until the fetch lands them."""
    git = shutil.which("git") or "git"
    result = subprocess.run(  # noqa: S607 - resolved above
        [git, "tag", "--list", "v*"], cwd=repo, capture_output=True, text=True
    )
    if result.returncode != 0:
        raise DeployError(f"could not list tags: {result.stderr.strip()}")
    return [line for line in result.stdout.splitlines() if line.strip()]


def fetch(repo: Path) -> None:
    _run(["git", "fetch", "origin"], cwd=repo)


def resolve_sha(repo: Path, target: str) -> str:
    """The full commit SHA ``target`` names, or raise when nothing does."""
    git = shutil.which("git") or "git"
    result = subprocess.run(  # noqa: S607 - resolved above
        [git, "rev-parse", "--verify", f"{target}^{{commit}}"],
        cwd=repo,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise DeployError(f"unknown ref {target!r}: {result.stderr.strip() or 'not a commit'}")
    return result.stdout.strip()


def fetch_ci_status(forgejo_url: str, repo_name: str, sha: str) -> str:
    """The combined status body for ``sha``, or raise if the call cannot be made."""
    url = ci_status_url(forgejo_url, repo_name, sha)
    try:
        with urllib.request.urlopen(url, timeout=30) as response:
            return response.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        raise DeployError(f"CI status lookup failed for {sha}: HTTP {exc.code}") from exc
    except urllib.error.URLError as exc:
        raise DeployError(f"CI status lookup failed for {sha}: {exc.reason}") from exc


def reset_to(repo: Path, sha: str) -> None:
    _run(["git", "reset", "--hard", sha], cwd=repo)


def reinstall(repo: Path, uv: Path, extras: str) -> None:
    """The editable reinstall that lands the new checkout, with the gateway's extras.

    The extras must cover the same set the gateway's config depends on
    (``channel-telegram`` for the telegram SDK, ``dev`` for the memory plugin);
    a reinstall without them silently drops both.
    """
    _run(
        [str(uv), "tool", "install", "--editable", f"{repo}[{extras}]", "--reinstall"],
        cwd=repo,
    )


def restart(service: str) -> None:
    _run(["sudo", "systemctl", "restart", service])


def probe(service: str, seconds: int) -> bool:
    """Poll the health contract (active + zero restarts) until satisfied or timeout."""
    deadline = time.monotonic() + seconds
    systemctl = shutil.which("systemctl") or "systemctl"
    while time.monotonic() < deadline:
        active = subprocess.run(  # noqa: S607 - resolved above
            [systemctl, "is-active", service], capture_output=True, text=True
        )
        restarts = subprocess.run(  # noqa: S607 - resolved above
            [systemctl, "show", "-p", "NRestarts", service], capture_output=True, text=True
        )
        if health_ok(active.stdout, restarts.stdout):
            return True
        time.sleep(1)
    return False


def reindex(repo: Path, code_index_script: str, repo_name: str, everos_bin: str) -> None:
    """Re-seed the code index (strict) and backfill memory (best-effort)."""
    _run(["python3", code_index_script, "--seed", "--repo", repo_name], cwd=repo)
    try:
        _run([everos_bin, "cascade", "backfill"], cwd=repo)
    except DeployError as exc:
        print(f"  note: memory backfill did not run: {exc}", flush=True)


def record(
    slug: str, summary: str, sha: str, shim: str, repo_name: str, repo: Path, *, decision: str | None = None
) -> None:
    """Write the acceptance/rollback slice into Semantica via the harness tracer, best-effort."""
    argv = ["python3", shim, "--slug", slug, "--repo", repo_name, "--sha", sha, "--summary", summary]
    if decision:
        argv += ["--decision", decision]
    try:
        _run(argv, cwd=repo)
    except DeployError as exc:
        print(f"  note: decision not recorded: {exc}", flush=True)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Deploy a tagged Raven checkout to the oh-home gateway (editable install)."
    )
    parser.add_argument("--target", default=None, help="Tag or SHA to deploy (e.g. v0.3.0).")
    parser.add_argument(
        "--latest-tag", action="store_true", help="Deploy the highest stable v* tag; no version is picked by hand."
    )
    parser.add_argument("--repo-dir", default=DEFAULT_REPO, help=f"Editable checkout (default {DEFAULT_REPO}).")
    parser.add_argument("--shim", default=DEFAULT_SHIM, help=f"Raven shim; uv is its sibling (default {DEFAULT_SHIM}).")
    parser.add_argument(
        "--extras", default=DEFAULT_EXTRAS, help=f"Extras for the reinstall (default {DEFAULT_EXTRAS})."
    )
    parser.add_argument(
        "--service", default=DEFAULT_SERVICE, help=f"systemd unit to restart (default {DEFAULT_SERVICE})."
    )
    parser.add_argument(
        "--probe-seconds", type=int, default=DEFAULT_PROBE_SECONDS, help="Health probe budget in seconds."
    )
    parser.add_argument(
        "--state-file", default=DEFAULT_STATE_FILE, help=f"Operational ledger (default {DEFAULT_STATE_FILE})."
    )
    parser.add_argument("--no-gate", action="store_true", help="Skip the pre-deploy `raven doctor` gate.")
    parser.add_argument(
        "--reindex", action="store_true", help="Re-seed the code index and backfill memory after a success."
    )
    parser.add_argument(
        "--code-index-script", default=DEFAULT_CODE_INDEX_SCRIPT, help="RAG code-index re-seed entry point."
    )
    parser.add_argument("--everos-bin", default=DEFAULT_EVEROS_BIN, help="EverOS backfill entry point.")
    parser.add_argument("--record", metavar="SLUG", help="Record the acceptance/rollback slice under this slug.")
    parser.add_argument(
        "--require-ci", action="store_true", help="Refuse to deploy unless Forgejo CI is green for the target commit."
    )
    parser.add_argument(
        "--forgejo-url", default="http://127.0.0.1:3200", help="Forgejo HTTP base for the CI-status check."
    )
    parser.add_argument("--dry-run", action="store_true", help="Print the step plan, touch nothing.")
    args = parser.parse_args(argv)

    if args.target is not None and args.latest_tag:
        parser.error("--target and --latest-tag are mutually exclusive")
    if args.target is None and not args.latest_tag:
        parser.error("one of --target or --latest-tag is required")

    repo = Path(args.repo_dir)
    uv = Path(args.shim).parent / "uv"
    ledger = state_path(args.state_file)
    label = "the latest stable v* tag" if args.latest_tag else f"{args.target!r} (reads as {classify_ref(args.target)})"

    if args.dry_run:
        print(f"would deploy {label} from {repo}")
        if not args.no_gate:
            print(f"  1. gate: {args.shim} doctor")
        print("  2. capture good SHA (git rev-parse HEAD)")
        print("  3. git fetch origin")
        print("  4. resolve target SHA; git reset --hard <sha>")
        print(f"  5. {uv} tool install --editable {repo}[{args.extras}] --reinstall")
        print(f"  6. sudo systemctl restart {args.service}")
        if args.require_ci:
            print(f"  4b. CI gate: require green for <sha> via {args.forgejo_url}")
        print(f"  7. probe {args.service} (active + NRestarts==0) for {args.probe_seconds}s; rollback on failure")
        print(f"  8. ledger: {ledger}")
        if args.reindex:
            print("  9. reindex code + memory")
        if args.record:
            print(f" 10. record slice {args.record}")
        return 0

    now = lambda: datetime.now(timezone.utc).isoformat()  # noqa: E731 - tiny local helper
    try:
        if not args.no_gate:
            print("Gate: raven doctor", flush=True)
            _run([args.shim, "doctor"], cwd=repo)

        good = capture_good_sha(repo)
        print(f"Current good commit: {good}", flush=True)

        fetch(repo)
        if args.latest_tag:
            target = latest_release_tag(list_tags(repo))
            if target is None:
                raise DeployError("no stable v* tag to deploy")
            print(f"Latest stable tag: {target}", flush=True)
        else:
            target = args.target
        sha = resolve_sha(repo, target)
        if good == sha:
            print(f"Already at {sha}; nothing to deploy.", flush=True)
            return 0
        if args.require_ci:
            print(f"Checking CI for {sha}...", flush=True)
            if not ci_green(fetch_ci_status(args.forgejo_url, DEFAULT_REINDEX_REPO, sha)):
                raise DeployError(f"CI is not green for {sha}; refusing to deploy")
        print(f"Deploying {target} ({sha})...", flush=True)

        reset_to(repo, sha)
        reinstall(repo, uv, args.extras)
        restart(args.service)

        print(f"Probing {args.service} for up to {args.probe_seconds}s...", flush=True)
        if not probe(args.service, args.probe_seconds):
            print("Service did not become healthy; rolling back.", flush=True)
            reset_to(repo, good)
            reinstall(repo, uv, args.extras)
            restart(args.service)
            write_state(ledger, {"tag": target, "sha": good, "result": "rolled_back", "at": now()})
            if args.record:
                record(
                    args.record,
                    f"rolled back to {good}",
                    good,
                    DEFAULT_RECORD_SHIM,
                    DEFAULT_REINDEX_REPO,
                    repo,
                    decision=f"rollback from {sha} to {good}",
                )
            print(f"Rolled back to {good}.", flush=True)
            return 1

        print("Deploy is healthy.", flush=True)
        write_state(ledger, {"tag": target, "sha": sha, "result": "accepted", "at": now()})
        if args.reindex:
            print("Re-indexing code and memory...", flush=True)
            reindex(repo, args.code_index_script, DEFAULT_REINDEX_REPO, args.everos_bin)
        if args.record:
            record(
                args.record,
                f"accepted {sha}",
                sha,
                DEFAULT_RECORD_SHIM,
                DEFAULT_REINDEX_REPO,
                repo,
                decision=f"accepted {sha}",
            )
    except DeployError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    print(f"Deployed {target} ({sha}).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
