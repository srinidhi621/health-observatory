#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$repo_root"

if [[ $# -lt 2 || ( "$1" != "install" && "$1" != "remove" ) ]]; then
  echo "Usage: $0 install|remove sync|dashboard|snapshot|mcp|backup|inbox|portal [...]" >&2
  exit 2
fi
if ! command -v uv >/dev/null 2>&1; then
  echo "uv 0.12.16 is required; install uv and rerun this script." >&2
  exit 1
fi

uv run --locked observatory scheduler "$@"
