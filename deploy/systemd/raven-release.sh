#!/usr/bin/env bash
set -euo pipefail
# Serialized releaser: deploy the newest stable tag that CI has passed.
# Installed to /etc/systemd/system/raven-release.service; keep cwd/paths stable.
REPO="${RAVEN_REPO_DIR:-/home/lab/raven}"
cd "$REPO"
slug="release-$(date +%Y%m%d-%H%M%S)"
/usr/bin/python3 "$REPO/scripts/ohhome_deploy.py" \
  --latest-tag --require-ci --reindex --record "$slug"