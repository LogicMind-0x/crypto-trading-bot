#!/usr/bin/env bash
# Hourly run, part 1: install deps and check out saved bot state (branch "bot-state")
# into ../bot-data. Prints the BOT_DATA_DIR to export.
set -euo pipefail
cd "$(dirname "$0")/.."
pip install -q -r requirements.txt >/dev/null 2>&1 || pip install -q -r requirements.txt
DATA="$(pwd)/../bot-data"
if [ ! -d "$DATA/.git" ] && [ ! -f "$DATA/.git" ]; then
  if git ls-remote --exit-code --heads origin bot-state >/dev/null 2>&1; then
    git fetch -q --depth 50 origin bot-state:bot-state
    git worktree add -q "$DATA" bot-state
  else
    git worktree add -q --orphan -b bot-state "$DATA"
  fi
fi
cd "$DATA" && mkdir -p state logs
echo "export BOT_DATA_DIR=$(pwd)"
