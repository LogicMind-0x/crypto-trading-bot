"""Replay the live daily-momentum code (bot/momentum.py) over past UTC daily candles.
Usage: python -m tools.backtest_momentum --start 2023-12-19 --end 2026-12-19
The account decides just after each daily close and trades at that close, with the same fee,
slippage and funding the paper bot uses. News and intraday moves are not simulated."""
import argparse
import logging
import tempfile
from pathlib import Path

import pandas as pd
import yaml

from bot.exchange import Broker, fetch_daily, make_client
from bot.momentum import run_momentum
from bot.risk import RiskManager, RiskState

ROOT = Path(__file__).resolve().parent.parent
NEUTRAL = {"bias": 0, "event_risk": "normal"}


class MemoryBroker(Broker):
    def _save(self):  # no file writes during a replay
        pass


def replay(cfg, closes: pd.DataFrame, start, end):
    m, cap = cfg["momentum"], cfg["starting_capital_usdt"]
    broker = MemoryBroker(None, "paper", cap, cfg["risk"]["fee_pct"], Path(tempfile.mkdtemp()), True)
    risk = RiskManager(cfg["risk"], cfg["strategy"], RiskState(peak_equity=cap))
    trades, curve = [], {}
    for t in closes.loc[start:end].index:                      # t = candle open; it closes a day later
        hist = {s: closes[s].loc[:t].dropna().tail(m["history_days"]) for s in closes}
        hist = {s: c for s, c in hist.items() if len(c)}         # coins not listed yet are skipped
        prices = {s: float(c.iloc[-1]) for s, c in hist.items()}
        now = (t + pd.Timedelta(days=1)).to_pydatetime()
        run_momentum(cfg, broker, risk, hist, t.date().isoformat(), prices, NEUTRAL, trades.append, now)
        curve[now] = broker.equity(prices, risk.state.positions)
    return pd.Series(curve), pd.DataFrame(trades), risk.state


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", default="2023-12-19")
    ap.add_argument("--end", default="2026-12-18")
    a = ap.parse_args()
    logging.disable(logging.INFO)
    cfg = yaml.safe_load((ROOT / "config.yaml").read_text())
    ex = make_client("paper", True)
    need = (pd.Timestamp.now() - pd.Timestamp(a.start)).days + cfg["momentum"]["history_days"]
    closes = pd.DataFrame({s: fetch_daily(ex, f"{s}:USDT", need).set_index("ts")["close"] for s in cfg["symbols"]})
    gaps = {s: int((closes[s].dropna().index.to_series().diff().dropna() != pd.Timedelta(days=1)).sum()) for s in closes}
    if any(gaps.values()):
        raise SystemExit(f"missing daily candles: {gaps}")
    curve, trades, st = replay(cfg, closes, a.start, a.end)
    cap = cfg["starting_capital_usdt"]
    dd = (1 - curve / curve.cummax().clip(lower=cap)).max() * 100
    print(f"{curve.index[0]:%Y-%m-%d} to {curve.index[-1]:%Y-%m-%d}: {cap} -> {curve.iloc[-1]:.2f} USDT "
          f"({(curve.iloc[-1] / cap - 1) * 100:+.1f}%), worst drop {dd:.1f}%, orders {len(trades)}, halted {st.halted}")
    print("by year:", {y: f"{(g.iloc[-1] / p - 1) * 100:+.1f}%" for (y, g), p in zip(
        curve.groupby(curve.index.year), [cap] + [g.iloc[-1] for _, g in curve.groupby(curve.index.year)][:-1])})
