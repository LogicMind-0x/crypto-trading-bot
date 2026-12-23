"""Short markdown status report from the bot's saved state, for both paper accounts."""
import csv
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.getenv("BOT_DATA_DIR", ROOT))
now = datetime.now(timezone.utc)


def section(data: Path) -> None:
    state_f, trades_f, log_f = data / "state/risk_state.json", data / "logs/trades.csv", data / "logs/bot.log"
    st = json.loads(state_f.read_text()) if state_f.exists() else {}
    trades = list(csv.DictReader(trades_f.open())) if trades_f.exists() else []
    lines = log_f.read_text().splitlines() if log_f.exists() else []
    equity_line = next((l for l in reversed(lines) if "equity=" in l), "")
    recent = [t for t in trades if datetime.fromisoformat(t["time"]) >= now - timedelta(hours=24)]
    closed = [t for t in trades if t.get("action") == "close"]
    wins = sum(1 for t in closed if float(t["pnl_usdt"]) > 0)
    print(f"- Status: {equity_line.split('INFO ')[-1] if equity_line else 'no runs yet'}")
    print(f"- Last run: {equity_line[:16] + ' UTC' if equity_line else 'none'}")
    print(f"- Halted: {st.get('halted', False)} {st.get('halt_reason', '')}")
    print(f"- Closed trades: {len(closed)}, wins {wins}, total P&L "
          f"{sum(float(t['pnl_usdt']) for t in closed):.2f} USDT")
    print("\n### Open positions")
    for sym, p in (st.get("positions") or {}).items():
        print(f"- {p['side']} {sym} qty {p['qty']:.6g} entry {p['entry']:.6g} "
              + (f"stop {p['stop']:.6g} " if p["stop"] else "") + f"({p['reason']})")
    if not st.get("positions"):
        print("- none")
    print("\n### Trades in the last 24h")
    for t in recent:
        print(f"- {t['time'][:16]} {t['action']} {t['side']} {t['symbol']} @ {float(t['price']):.6g} "
              f"{t['reason']} pnl {t['pnl_usdt']}")
    if not recent:
        print("- none")


news_f = DATA / "state/news.json"
news = json.loads(news_f.read_text()) if news_f.exists() else {}
print(f"# Bot report {now:%Y-%m-%d %H:%M} UTC\n")
print(f"- News: bias {news.get('bias', 'n/a')}, event risk {news.get('event_risk', 'n/a')}: {news.get('summary', '')}")
print("\n## Account 1: main bot (3 coins)")
section(DATA)
if (DATA / "combined").exists():
    print("\n## Account 2: combined strategy (paper, 3 coins + 30-coin ranking)")
    section(DATA / "combined")
