#!/usr/bin/env bash
# Hourly run, part 2 (after Claude has written the news file): one bot pass, a report,
# then save state back to the "bot-state" branch.
# Mode: TRADING_MODE if set, else "demo" when BITGET_API_KEY is present, else "paper".
# This script never runs live mode.
set -euo pipefail
cd "$(dirname "$0")/.."
: "${BOT_DATA_DIR:?run tools/hourly_prepare.sh first and export BOT_DATA_DIR}"
MODE="${TRADING_MODE:-}"
if [ -z "$MODE" ]; then
  if [ -n "${BITGET_API_KEY:-}" ]; then MODE=demo; else MODE=paper; fi
fi
if [ "$MODE" = "live" ]; then echo "hourly_run.sh refuses live mode" >&2; exit 1; fi
TRADING_MODE="$MODE" python -m bot.main --once
# second paper account; a failure here must not stop the main bot's state from being saved
python -m bot.combined || echo "WARNING: combined strategy run failed" >&2
python -m tools.report > "$BOT_DATA_DIR/latest_report.md"
cat "$BOT_DATA_DIR/latest_report.md"
cd "$BOT_DATA_DIR"
git add -A
git -c user.name="trading-bot" -c user.email="noreply@anthropic.com" \
  commit -q -m "hourly run $(date -u +%Y-%m-%dT%H:%MZ) ($MODE)" || true
git push -q origin bot-state 2>&1 | grep -v "push negotiation" || true
