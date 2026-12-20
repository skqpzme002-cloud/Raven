#!/usr/bin/env python
"""Host-side launcher for the Raven-Marketing ACP server.

Renders this product's config (host LLM and web-vendor inheritance, the pinned
Digital Marketing Pro checkout, the skill mount and the product environment)
and serves the installed raven's own ``raven acp`` on stdio. stdout belongs to
the protocol; every diagnostic goes to stderr.

Digital Marketing Pro (DMP) is not vendored: the checkout ships its own
AGPL-3.0 notice and its own release cadence, and this repo does not copy third-
party source into the wheel. The launcher instead provisions a pinned tag into
the product state root on first launch (download, sha256 verify, validate), and
``MARKETING_DMP_DIR`` points at an existing checkout to skip the download
(offline, or an operator who already installed it). Everything the product
persists lives under the state root, never in this folder.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
from pathlib import Path

from raven.config import product_render as render

HERE = Path(__file__).resolve().parent
DEFAULT_CONFIG = HERE / "config.json"
PLUGINS_DIR = HERE / "plugins"
FLOW_PLUGIN_DIR = PLUGINS_DIR / "marketing-flow"
FLOW_PLUGIN_ID = "marketing-flow"
MODES_DIR = HERE / "modes"
BASELINE_MODE = "medium"
PRODUCT = "raven-marketing"

DMP_REPO = "indranilbanerjee/digital-marketing-pro"
DMP_VERSION = "3.47.0"
DMP_TAG = "v3.47.0"
DMP_SHA256 = "d3949cdf6b1a5d4c54b3ea81c535c01e48b409051ea36545afffb0a3e28e5d73"
DMP_URL = f"https://codeload.github.com/{DMP_REPO}/tar.gz/refs/tags/{DMP_TAG}"
DMP_MIN_SKILLS = 100

MODE_LABELS = {
    "medium": (
        "Medium",
        "The default: up to 400 tool iterations. For an ordinary marketing task - a brief, an audit, a plan.",
    ),
    "high": (
        "High",
        "High reasoning effort. For a multi-part engagement that one pass will not settle.",
    ),
    "max": (
        "Max",
        "Max reasoning effort, xhigh on the providers this lane runs against. For a full "
        "12-Part engagement from intake to growth plan.",
    ),
}
OVERLAY_KEYS = frozenset({"agents"})


def env_value(name: str) -> str | None:
    """This product's settings lookup: the process environment, then ``.env``."""
    return render.env_value(name, env_file=HERE / ".env")


def log(message: str) -> None:
    """Record a diagnostic without contaminating the protocol stream."""
    print(message, file=sys.stderr, flush=True)


def state_root() -> Path:
    """Everything this product persists lands here, never in this folder."""
    return render.product_state_root(PRODUCT, override=env_value("MARKETING_STATE_ROOT"))


def brand_home(root: Path) -> Path:
    """The DMP workspace (``CLAUDE_MARKETING_HOME``): brands, plans, reports."""
    override = env_value("MARKETING_HOME")
    return Path(override).expanduser() if override else root / "marketing_home"


def publish_dir(root: Path) -> Path:
    """Visible deliverables (``DIGITAL_MARKETING_PRO_PUBLISH_DIR``)."""
    override = env_value("MARKETING_PUBLISH_DIR")
    return Path(override).expanduser() if override else root / "deliverables"


def _skills_dir(corpus: Path) -> Path:
    return corpus / "skills"


def _valid_checkout(corpus: Path) -> str:
    """Why ``corpus`` is not the pinned DMP checkout, or "" when it is."""
    manifest = corpus / "plugin.json"
    if not manifest.is_file():
        return f"no plugin.json under {corpus}"
    try:
        data = json.loads(manifest.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return f"plugin.json unreadable: {exc}"
    if data.get("version") != DMP_VERSION:
        return f"plugin.json version {data.get('version')!r} != {DMP_VERSION!r}"
    skills = _skills_dir(corpus)
    if not skills.is_dir():
        return f"no skills directory under {corpus}"
    count = sum(1 for _ in skills.glob("*/SKILL.md"))
    if count < DMP_MIN_SKILLS:
        return f"only {count} skills found (need {DMP_MIN_SKILLS}+)"
    return ""


def _download_archive(dest: Path) -> None:
    """Fetch the pinned tarball, verifying its sha256 before returning."""
    log(f"[run] dmp: downloading {DMP_URL}")
    try:
        with urllib.request.urlopen(DMP_URL, timeout=120) as response:
            with open(dest, "wb") as out:
                shutil.copyfileobj(response, out, length=1024 * 256)
    except Exception as exc:  # noqa: BLE001 - the message below names the remedy
        dest.unlink(missing_ok=True)
        raise SystemExit(
            f"error: could not download Digital Marketing Pro {DMP_VERSION} ({exc}). "
            f"Set MARKETING_DMP_DIR in {HERE / '.env'} to an existing checkout to run offline."
        ) from exc
    digest = hashlib.sha256(dest.read_bytes()).hexdigest()
    if digest != DMP_SHA256:
        dest.unlink(missing_ok=True)
        raise SystemExit(
            f"error: the downloaded Digital Marketing Pro archive does not match its pin "
            f"(got {digest}, expected {DMP_SHA256}). Retry, or set MARKETING_DMP_DIR."
        )


def _extract_archive(archive: Path, target: Path) -> None:
    """Extract the tarball into a fresh directory, refusing path escapes."""
    staging = Path(tempfile.mkdtemp(prefix=".dmp-stage-", dir=target.parent))
    try:
        with tarfile.open(archive, "r:gz") as tar:
            prefix = f"digital-marketing-pro-{DMP_VERSION}"
            for member in tar.getmembers():
                name = member.name
                if name.startswith(f"{prefix}/"):
                    member.name = name[len(prefix) + 1 :]
                elif name == prefix:
                    continue
                else:
                    continue
                if not member.name or member.name.startswith(("/", "..")) or ".." in member.name.split("/"):
                    raise SystemExit(f"error: unsafe path in archive: {name!r}")
                if member.issym() or member.islnk():
                    continue
                tar.extract(member, staging, filter="data")
        if target.exists():
            shutil.rmtree(target)
        os.replace(staging, target)
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def ensure_corpus(root: Path) -> Path:
    """The pinned, validated DMP checkout under ``root``, fetching if needed."""
    if override := env_value("MARKETING_DMP_DIR"):
        corpus = Path(override).expanduser()
        if problem := _valid_checkout(corpus):
            raise SystemExit(f"error: MARKETING_DMP_DIR is not a Digital Marketing Pro checkout: {problem}")
        log(f"[run] dmp: using {corpus}")
        return corpus

    target = root / "dmp" / DMP_VERSION
    receipt = target / ".receipt.json"
    if target.is_dir() and receipt.is_file():
        try:
            got = json.loads(receipt.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            got = {}
        if got.get("sha256") == DMP_SHA256 and got.get("version") == DMP_VERSION and not _valid_checkout(target):
            return target

    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".dmp-dl-", dir=root) as tmp:
        archive = Path(tmp) / "dmp.tar.gz"
        _download_archive(archive)
        _extract_archive(archive, target)
    if problem := _valid_checkout(target):
        shutil.rmtree(target, ignore_errors=True)
        raise SystemExit(f"error: extracted Digital Marketing Pro is unusable: {problem}")
    receipt.write_text(json.dumps({"version": DMP_VERSION, "sha256": DMP_SHA256}), encoding="utf-8")
    log(f"[run] dmp: provisioned {DMP_VERSION} at {target}")
    return target


def write_python_shims(root: Path) -> Path:
    """Write ``python``/``python3`` shims to this interpreter; return the bin dir.

    DMP skills invoke ``python`` or ``python3``. The host's ``python`` may be a
    store stub or the wrong interpreter; these shims make both resolve to the
    interpreter that runs this launcher, which has what the scripts need.
    """
    bin_dir = root / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    for name in ("python", "python3"):
        script = f'#!/bin/sh\nexec {sys.executable} "$@"\n'
        cmd = f'@echo off\r\n"{sys.executable}" %*\r\n'
        for fname, text, mode in ((f"{name}", script, 0o755), (f"{name}.cmd", cmd, 0o644)):
            staged = bin_dir / f".{fname}.{os.getpid()}"
            staged.write_text(text, encoding="utf-8", newline="")
            staged.chmod(mode)
            os.replace(staged, bin_dir / fname)
    return bin_dir


def render_config(source: Path) -> Path:
    """Write a copy of ``source`` with the secrets merged in, under the state root."""
    config = json.loads(source.read_text(encoding="utf-8"))
    host = render.host_config()

    if inherit_web := getattr(render, "inherit_web_vendors", None):
        if carried := inherit_web(config, host, lookup=env_value):
            log(f"[run] web: vendor keys from the host ({', '.join(carried)})")

    defaults = config.setdefault("agents", {}).setdefault("defaults", {})
    for key in ("model", "provider", "reasoningEffort"):
        defaults.pop(key, None)
    config.pop("providers", None)
    config.pop("routing", None)
    taken = render.inherit_llm(config, host)
    if not taken:
        explain = getattr(render, "inherit_refusal", None)
        reason = f" ({explain(config, host)})" if explain else ""
        raise SystemExit(
            f"error: configure a model provider in the host Raven settings before starting Marketing{reason}"
        )
    log(f"[run] llm: inherited from the host ({taken})")

    root = state_root()
    defaults.setdefault("workspace", str(render.product_acp_home(PRODUCT, override=env_value("MARKETING_ACP_HOME"))))

    corpus = ensure_corpus(root)
    brands = brand_home(root)
    deliverables = publish_dir(root)
    for d in (brands, deliverables):
        d.mkdir(parents=True, exist_ok=True)

    # Mount the DMP skill corpus for read_skill / find_skill / the scent menu.
    rows = config.setdefault("skillForge", {}).setdefault("localDirs", [])
    if isinstance(rows, list):
        skill_path = str(_skills_dir(corpus))
        if not any(isinstance(row, dict) and row.get("path") == skill_path for row in rows):
            rows.append({"path": skill_path, "name": "digital-marketing-pro", "alwaysEnabled": False})

    # The exec replacement carries the product environment; the launcher hands
    # the paths over in the plugin slice. The sandbox backend is mirrored here
    # so the factory can decline rather than bypass a configured sandbox.
    slice_ = config.setdefault("plugins", {}).setdefault("config", {}).setdefault(FLOW_PLUGIN_ID, {})
    if isinstance(slice_, dict):
        sandbox = ((config.get("tools") or {}).get("sandbox") or {}).get("backend", "none")
        slice_.update(
            {
                "dmpRoot": str(corpus),
                "brandHome": str(brands),
                "publishDir": str(deliverables),
                "sandboxBackend": sandbox,
            }
        )

    # The DMP scripts invoke `python` / `python3`; shims make both this
    # interpreter, appended so the machine's own `python3` stays ahead.
    bin_dir = str(write_python_shims(root))
    exec_config = config.setdefault("tools", {}).setdefault("exec", {})
    if isinstance(exec_config, dict):
        own = str(exec_config.get("pathAppend") or "")
        exec_config["pathAppend"] = os.pathsep.join(part for part in (own, bin_dir) if part)

    plugins = config.setdefault("plugins", {})
    plugins["dirs"] = [str(PLUGINS_DIR)]

    # Identity: soul.md rendered with this deployment's paths, into the
    # workspace raven reads it from. Regenerated every launch; an operator's
    # own lines go in soul.local.md.
    workspace = Path(defaults["workspace"])
    profile = workspace / "agent_memory" / "profile"
    profile.mkdir(parents=True, exist_ok=True)
    text = (HERE / "soul.md").read_text(encoding="utf-8")
    for key, value in (
        ("{dmp_root}", str(corpus)),
        ("{brand_home}", str(brands)),
        ("{publish_dir}", str(deliverables)),
    ):
        text = text.replace(key, value)
    write_generated = getattr(render, "write_generated", None)
    if write_generated is None:
        render.seed_once(profile / "soul.md", lambda: text)
    else:
        write_generated(profile / "soul.md", text, owner=PRODUCT, notify=lambda message: log(f"[run] {message}"))

    base_cap = defaults.get("maxToolIterations")
    catalogue = render.mode_catalogue(
        MODES_DIR,
        MODE_LABELS,
        baseline=BASELINE_MODE,
        overlay_keys=OVERLAY_KEYS,
        resolve=lambda overlay: (
            ((overlay.get("agents") or {}).get("defaults") or {}).get("maxToolIterations") or base_cap,
            {"agents": overlay.get("agents", {})},
        ),
    )
    if catalogue:
        for entry in catalogue.values():
            overlay_defaults = ((entry.get("overlay") or {}).get("agents") or {}).get("defaults") or {}
            overlay_defaults.pop("reasoningEffort", None)
            entry.setdefault("reasoningEffort", defaults.get("reasoningEffort"))
        acp = config.setdefault("acp", {})
        acp["modes"] = catalogue
        acp["defaultMode"] = BASELINE_MODE
        log(f"[run] modes: {', '.join(catalogue)} (default {BASELINE_MODE})")

    root.mkdir(parents=True, exist_ok=True)
    render.sweep_stale_renders(root)
    return render.write_rendered(config, root, own_plugins=(FLOW_PLUGIN_ID,))


def main() -> int:
    parser = argparse.ArgumentParser(description="Serve Raven-Marketing over ACP on stdio.")
    parser.add_argument("--acp", action="store_true", help="serve ACP on stdio (the only hosting)")
    parser.add_argument("--config", default=str(DEFAULT_CONFIG))
    args = parser.parse_args()

    rendered = render_config(Path(args.config).resolve())
    log(f"[run] serve {sys.executable} -m raven acp (config {rendered})")
    argv = [sys.executable, "-m", "raven", "acp", "--config", str(rendered)]
    if sys.platform == "win32":
        raise SystemExit(subprocess.call(argv))
    os.execv(sys.executable, argv)
    raise AssertionError("unreachable: execv does not return")


if __name__ == "__main__":
    sys.exit(main())
