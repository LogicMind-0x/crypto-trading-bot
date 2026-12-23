"""Short markdown status report from the bot's saved state."""
import csv
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.getenv("BOT_DATA_DIR", ROOT))
state_f, trades_f, news_f = DATA / "state/risk_state.json", DATA / "logs/trades.csv", DATA / "state/news.json"
log_f = DATA / "logs/bot.log"

st = json.loads(state_f.read_text()) if state_f.exists() else {}
news = json.loads(news_f.read_text()) if news_f.exists() else {}
trades = list(csv.DictReader(trades_f.open())) if trades_f.exists() else []
equity_line = next((l for l in reversed(log_f.read_text().splitlines()) if "equity=" in l), "") if log_f.exists() else ""

now = datetime.now(timezone.utc)
day_ago = now - timedelta(hours=24)
recent = [t for t in trades if datetime.fromisoformat(t["time"]) >= day_ago]
closed = [t for t in trades if t.get("action") == "close"]
total_pnl = sum(float(t["pnl_usdt"]) for t in closed)
wins = sum(1 for t in closed if float(t["pnl_usdt"]) > 0)

print(f"# Bot report {now:%Y-%m-%d %H:%M} UTC\n")
print(f"- Status: {equity_line.split('INFO ')[-1] if equity_line else 'no runs yet'}")
print(f"- Halted: {st.get('halted', False)} {st.get('halt_reason', '')}")
print(f"- Closed trades: {len(closed)}, wins {wins}, total P&L {total_pnl:.2f} USDT")
print(f"- News: bias {news.get('bias', 'n/a')}, event risk {news.get('event_risk', 'n/a')}: {news.get('summary', '')}")
print("\n## Open positions")
for sym, p in (st.get("positions") or {}).items():
    print(f"- {p['side']} {sym} qty {p['qty']:.6f} entry {p['entry']:.4f} "
          + (f"stop {p['stop']:.4f} " if p['stop'] else "exits when the trend changes ") + f"({p['reason']})")
if not st.get("positions"):
    print("- none")
print("\n## Trades in the last 24h")
for t in recent:
    print(f"- {t['time'][:16]} {t['action']} {t['side']} {t['symbol']} @ {float(t['price']):.4f} "
          f"{t['reason']} pnl {t['pnl_usdt']}")
if not recent:
    print("- none")
