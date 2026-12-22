"""The pure decisions of ``scripts/ohhome_deploy.py`` -- shape, health and version
picking.

The deploy steps themselves shell out to git/uv/systemctl on oh-home; what is
pinned here is the reasoning that must not be improvised: how a target reads,
what a probe line means, and which tag an unattended run picks.
"""

from __future__ import annotations

import pytest

from scripts.ohhome_deploy import classify_ref, is_active_line, latest_release_tag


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
    import subprocess as sp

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
