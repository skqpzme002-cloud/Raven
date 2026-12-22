"""The pure decisions of ``scripts/ohhome_deploy.py`` -- shape, health, version
picking and the ledger.

The deploy steps themselves shell out to git/uv/systemctl on oh-home; what is
pinned here is the reasoning that must not be improvised: how a target reads,
what the health contract means, which tag an unattended run picks, and how the
ledger survives a torn write.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from scripts.ohhome_deploy import (
    ci_green,
    ci_status_url,
    classify_ref,
    health_ok,
    is_active_line,
    latest_release_tag,
    load_state,
    nrestarts_zero,
    write_state,
)


@pytest.mark.parametrize(
    ("target", "kind"),
    [
        ("v0.3.0", "tag"),
        ("v1.2.3-rc1", "tag"),
        ("0" * 40, "sha"),
        ("a" * 40, "sha"),
        ("main", "name"),
        ("origin/main", "name"),
        ("not-a-tag-or-sha", "name"),
    ],
)
def test_classify_ref(target: str, kind: str) -> None:
    assert classify_ref(target) == kind


def test_classify_ref_rejects_a_bare_sha_prefix() -> None:
    # A short SHA abbreviation is not a full commit and must go through resolve_sha
    # rather than claiming to be a pinned SHA.
    assert classify_ref("abcdef") == "name"


@pytest.mark.parametrize(
    ("line", "healthy"),
    [
        ("active\n", True),
        ("active", True),
        ("  active  ", True),
        ("inactive\n", False),
        ("failed\n", False),
        ("", False),
        ("\n", False),
    ],
)
def test_is_active_line(line: str, healthy: bool) -> None:
    assert is_active_line(line) is healthy


@pytest.mark.parametrize(
    ("line", "ok"),
    [
        ("NRestarts=0\n", True),
        ("NRestarts=0", True),
        ("  NRestarts=0  ", True),
        ("NRestarts=1\n", False),
        ("NRestarts=12\n", False),
        ("\n", False),
        ("garbage\n", False),
        ("Restart=0\n", False),
    ],
)
def test_nrestarts_zero(line: str, ok: bool) -> None:
    assert nrestarts_zero(line) is ok


def test_health_ok_requires_active_and_no_crash_loop() -> None:
    assert health_ok("active", "NRestarts=0") is True
    assert health_ok("active", "NRestarts=1") is False
    assert health_ok("inactive", "NRestarts=0") is False


def test_latest_release_tag_picks_the_highest_stable() -> None:
    assert latest_release_tag(["v0.3.0", "v0.3.1", "v1.2.3-rc1", "v0.2.9", "v10.0.0"]) == "v10.0.0"


def test_latest_release_tag_is_numeric_not_lexical() -> None:
    assert latest_release_tag(["v0.10.0", "v0.9.9"]) == "v0.10.0"


def test_latest_release_tag_ignores_prerelease_and_noise() -> None:
    assert latest_release_tag(["v1.2.3-rc1", "release", "v0.0.1"]) == "v0.0.1"


def test_latest_release_tag_gives_none_when_nothing_is_stable() -> None:
    assert latest_release_tag(["v1.2.3-rc1", "v2.0.0-beta.2"]) is None


def test_run_works_without_an_explicit_cwd(monkeypatch: pytest.MonkeyPatch) -> None:
    # Regression: restart() runs a system-wide command (sudo systemctl ...) with
    # no git checkout to run it in; _run must accept a missing cwd rather than
    # requiring one for every step.
    import subprocess as sp  # noqa: PLC0415 - local seam, not a module dependency

    from scripts.ohhome_deploy import _run

    captured: list[dict] = []

    class _Result:
        returncode = 0

    def fake_run(argv, *, cwd=None, **_):
        captured.append({"argv": argv, "cwd": cwd})
        return _Result()

    monkeypatch.setattr(sp, "run", fake_run)
    _run(["echo", "x"])
    assert captured == [{"argv": ["echo", "x"], "cwd": None}]


def test_load_state_missing_or_malformed_is_empty(tmp_path: Path) -> None:
    assert load_state(tmp_path / "absent.json") == {}
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    assert load_state(bad) == {}


def test_write_state_roundtrip_and_is_atomic(tmp_path: Path) -> None:
    path = tmp_path / "release-state.json"
    write_state(path, {"tag": "v0.3.2", "sha": "abc123", "result": "accepted"})
    assert load_state(path) == {"tag": "v0.3.2", "sha": "abc123", "result": "accepted"}
    assert not (tmp_path / "release-state.json.tmp").exists()


def test_ci_status_url_shapes_the_commit_status_endpoint() -> None:
    assert ci_status_url("http://127.0.0.1:3200", "skqpzme002-cloud/raven", "abc123") == (
        "http://127.0.0.1:3200/api/v1/repos/skqpzme002-cloud/raven/commits/abc123/status"
    )


@pytest.mark.parametrize(
    ("payload", "green"),
    [
        ('{"state": "success"}', True),
        ('{"state": "pending", "statuses": []}', False),
        ('{"state": "failure"}', False),
        ("not json", False),
        ("{}", False),
    ],
)
def test_ci_green(payload: str, green: bool) -> None:
    assert ci_green(payload) is green
