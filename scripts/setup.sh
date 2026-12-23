#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$repo_root"

if ! command -v uv >/dev/null 2>&1; then
  echo "uv 0.12.16 is required; install uv and rerun this script." >&2
  exit 1
fi

if [[ ! -f uv.lock ]]; then
  echo "No uv.lock found; resolving the declared dependency ranges from the configured package index."
  if ! uv lock; then
    echo "Dependency resolution failed. Check access to PyPI (or your configured uv index/cache) and rerun." >&2
    exit 1
  fi
  echo "Created uv.lock; keep it in version control to pin future installs."
fi

if ! uv sync --locked --all-groups; then
  echo "Dependency installation failed. Check access to PyPI (or your configured uv cache) and rerun." >&2
  exit 1
fi
uv run --locked observatory setup
