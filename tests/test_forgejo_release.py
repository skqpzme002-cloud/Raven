"""The pure URL contract of ``scripts/forgejo_release.py``."""

from __future__ import annotations

from scripts.forgejo_release import asset_api_url, release_api_url


def test_release_api_url() -> None:
    assert release_api_url("http://127.0.0.1:3200", "skqpzme002-cloud/raven") == (
        "http://127.0.0.1:3200/api/v1/repos/skqpzme002-cloud/raven/releases"
    )


def test_asset_api_url() -> None:
    assert asset_api_url("http://127.0.0.1:3200", "skqpzme002-cloud/raven", "42") == (
        "http://127.0.0.1:3200/api/v1/repos/skqpzme002-cloud/raven/releases/42/assets"
    )
