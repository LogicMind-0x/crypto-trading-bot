"""Offline tests for the daily momentum strategy (no network)."""
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

from bot.exchange import Broker, fetch_daily
from bot.momentum import run_momentum, target_weights
from bot.risk import RiskManager, RiskState

cfg = yaml.safe_load((Path(__file__).parent.parent / "config.yaml").read_text())
M, OK = cfg["momentum"], {"bias": 0, "event_risk": "normal"}
T0 = datetime(2026, 1, 1, 0, 25, tzinfo=timezone.utc)
SYMS = ["A/USDT", "B/USDT", "C/USDT"]


def series(drift, n=260, seed=0, vol=0.03):
    r = np.random.default_rng(seed).normal(0, vol, n)
    return pd.Series(100 * np.exp(np.cumsum(r - r.mean() + drift)))


def setup():
    b = Broker(None, "paper", 1150, cfg["risk"]["fee_pct"], Path(tempfile.mkdtemp()), True)
    return b, RiskManager(cfg["risk"], cfg["strategy"], RiskState(peak_equity=1150)), []


def go(b, rm, rec, closes, day="d1", news=OK, now=T0, prices=None):
    prices = prices or {s: float(c.iloc[-1]) for s, c in closes.items()}
    run_momentum(cfg, b, rm, closes, day, prices, news, rec.append, now)
    return prices


def test_weights():
    w = target_weights({"A/USDT": series(.01), "B/USDT": series(-.01), "C/USDT": series(0).head(50)}, M)
    assert w["A/USDT"] > 0 > w["B/USDT"] and w["C/USDT"] == 0
    assert abs(w["B/USDT"] + w["A/USDT"] * M["short_scale"]) < 0.01
    calm = target_weights({s: series(.01, vol=.0001) for s in SYMS + ["D/USDT"]}, M)
    assert max(calm.values()) <= M["max_weight"] and sum(calm.values()) <= M["max_gross"] + 1e-9


def test_once_per_day_and_accounting():
    b, rm, rec = setup()
    up = {s: series(.01, seed=i) for i, s in enumerate(SYMS)}
    go(b, rm, rec, up)
    assert len(rec) == 3
    prices = go(b, rm, rec, up, now=T0 + timedelta(hours=1))
    assert len(rec) == 3                                   # same candle: no second rebalance
    down = {s: series(-.01, seed=i) for i, s in enumerate(SYMS)}
    go(b, rm, rec, down, "d2", now=T0 + timedelta(hours=1), prices=prices)   # flips to short
    assert all(p["side"] == "short" for p in rm.state.positions.values())
    closed = sum(r["pnl_usdt"] for r in rec)
    fees_open = sum(p["qty"] * p["entry"] for p in rm.state.positions.values()) * b.fee
    slip = sum(p["qty"] * (prices[s] - p["entry"]) for s, p in rm.state.positions.items())
    funding = sum(r["qty"] * prices[r["symbol"]] for r in rec[:3]) * 0.0001 / 8
    assert abs(b.equity(prices, rm.state.positions) - (1150 + closed - fees_open - slip - funding)) < 0.01


def test_partial_reduce_and_add():
    b, rm, rec = setup()
    up = {s: series(.01, seed=i) for i, s in enumerate(SYMS)}
    prices = go(b, rm, rec, up)
    s, p = SYMS[0], rm.state.positions[SYMS[0]]
    full = p["qty"]
    p["qty"] *= 2; b.acct["USDT"] -= full * p["entry"]     # oversized position gets trimmed
    go(b, rm, rec, up, "d2", prices=prices)
    assert rec[-1]["reason"] == "smaller target" and abs(p["qty"] / full - 1) < 0.02
    b.close(s, "long", p["qty"] / 2, prices[s], p["entry"]); p["qty"] /= 2
    go(b, rm, rec, up, "d3", prices=prices)                # undersized position gets topped up
    assert rec[-1]["action"] == "open" and abs(p["qty"] / full - 1) < 0.02


def test_news_blocks_then_retries():
    b, rm, rec = setup()
    up = {s: series(.01, seed=i) for i, s in enumerate(SYMS)}
    go(b, rm, rec, up, news={"bias": -1, "event_risk": "normal"})
    assert not rec and not rm.state.positions
    go(b, rm, rec, up)                                     # same day, news cleared
    assert len(rec) == 3
    down = {s: series(-.01, seed=i) for i, s in enumerate(SYMS)}
    go(b, rm, rec, down, "d2", news={"bias": 0, "event_risk": "high"})
    assert not rm.state.positions                          # exits are never blocked


def test_rails():
    b, rm, rec = setup()
    up = {s: series(.01, seed=i) for i, s in enumerate(SYMS)}
    rm.update_equity(1250, T0)                             # day started at 1250; now 1150 = -8%
    go(b, rm, rec, up)
    assert not rec                                         # daily pause blocks new exposure
    b, rm, rec = setup()
    go(b, rm, rec, up)
    rm.state.peak_equity = 2000                            # far below peak
    go(b, rm, rec, up, now=T0 + timedelta(hours=1))
    assert rm.state.halted and not rm.state.positions
    go(b, rm, rec, up, "d2", now=T0 + timedelta(days=1))
    assert not rm.state.positions                          # stays out after the halt


def test_fetch_daily_pages_and_drops_open_candle():
    day = 86_400_000

    class Ex:
        def fetch_ohlcv(self, s, timeframe, since, limit):
            # like Bitget: on older pages the candle at `since` is missing
            start = since if since > 910 * day else since + day
            return [[t, 1, 1, 1, 1, 1] for t in range(start, 1000 * day + 1, day)][:limit]
    d = fetch_daily(Ex(), "X", 260, now_ms=1000 * day + 5)
    assert len(d) == 260 and d["ts"].iloc[-1] == pd.Timestamp(999, unit="D", tz="UTC")
    assert (d["ts"].diff().dropna() == pd.Timedelta(days=1)).all()


if __name__ == "__main__":
    for n, f in list(globals().items()):
        if n.startswith("test_"):
            f()
    print("all momentum tests passed")
