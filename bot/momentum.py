"""Daily momentum strategy.

Once a day, after the UTC daily candle closes, each coin gets one vote per lookback: is the
last close above or below the close N days ago? The average vote (-1..+1) sets direction and
size, shorts are scaled down, and calmer coins get bigger positions. No leverage.
There is no per-trade stop: positions shrink, close or flip when the votes change. The
account-level rails (daily pause, drawdown halt) are checked on every run.
"""
import logging
from datetime import datetime, timezone

import pandas as pd

from .news import allows as news_allows
from .risk import Position, RiskManager

log = logging.getLogger("bot")
MIN_NOTIONAL = 6.0  # USDT; Bitget futures minimum is 5


def target_weights(closes: dict[str, pd.Series], m: dict) -> dict[str, float]:
    """Signed share of equity per coin, from closed daily candles (oldest first)."""
    out = {}
    for sym, c in closes.items():
        if len(c) <= max(m["lookbacks"]):
            out[sym] = 0.0
            continue
        last = c.iloc[-1]
        votes = [(last > c.iloc[-1 - n]) * 1 - (last < c.iloc[-1 - n]) * 1 for n in m["lookbacks"]]
        score = sum(votes) / len(votes)
        if score < 0:
            score *= m["short_scale"]
        vol = c.pct_change().ewm(halflife=m["vol_halflife_days"], min_periods=30).std().iloc[-1] * 365 ** 0.5
        w = score * m["target_vol"] / vol / len(closes) if vol > 0 else 0.0
        out[sym] = float(max(-m["max_weight"], min(m["max_weight"], w)))
    gross = sum(abs(w) for w in out.values())
    if gross > m["max_gross"]:
        out = {s: w * m["max_gross"] / gross for s, w in out.items()}
    return out


def _signed(p: dict | None) -> float:
    return 0.0 if p is None else (p["qty"] if p["side"] == "long" else -p["qty"])


def run_momentum(cfg, broker, risk: RiskManager, closes: dict, bar_day: str, prices: dict,
                 news: dict, record, now: datetime | None = None) -> None:
    """One pass. `closes` are closed daily candles, `bar_day` the date of the newest one.
    Each coin is rebalanced once per daily candle. Increases blocked by news or the daily
    pause are retried on later runs of the same day; reductions are never blocked."""
    now = now or datetime.now(timezone.utc)
    m, st, fee = cfg["momentum"], risk.state, cfg["risk"]["fee_pct"] / 100
    slip = m["paper_slippage_pct"] / 100 if broker.mode == "paper" else 0.0

    if broker.mode == "paper":  # longs pay funding; shorts are assumed to receive nothing
        if st.last_funding:
            hours = max(0.0, (now - datetime.fromisoformat(st.last_funding)).total_seconds() / 3600)
            longs = sum(p["qty"] * prices[s] for s, p in st.positions.items() if p["side"] == "long")
            broker.charge(longs * cfg.get("funding_pct_per_8h", 0.01) / 100 * hours / 8)
        st.last_funding = now.isoformat()

    equity = broker.equity(prices, st.positions)
    risk.update_equity(equity, now)

    def close(sym, qty, reason):
        p = st.positions[sym]
        px = prices[sym] * (1 - slip if p["side"] == "long" else 1 + slip)
        broker.close(sym, p["side"], qty, px, p["entry"])
        sgn = 1 if p["side"] == "long" else -1
        pnl = sgn * (px - p["entry"]) * qty - (px + p["entry"]) * qty * fee
        log.info("REDUCE %s %s %s qty=%.6f @ %.4f pnl=%.2f", p["side"], sym, reason, qty, px, pnl)
        record({"time": now.isoformat(), "symbol": sym, "side": p["side"], "action": "close", "qty": qty,
                "price": px, "reason": reason, "pnl_usdt": round(pnl, 4), "mode": broker.mode})
        p["qty"] -= qty
        if p["qty"] * prices[sym] < 0.01:
            del st.positions[sym]

    def add(sym, side, qty, reason):
        px = prices[sym] * (1 + slip if side == "long" else 1 - slip)
        filled = broker.open(sym, side, qty, px)
        p = st.positions.get(sym)
        if p:
            p["entry"] = (p["entry"] * p["qty"] + px * filled) / (p["qty"] + filled)
            p["qty"] += filled
        else:
            st.positions[sym] = Position(sym, filled, px, 0.0, 0.0, px, now.isoformat(), "daily momentum",
                                         side, bar_day).__dict__
        log.info("ADD %s %s qty=%.6f @ %.4f %s", side, sym, filled, px, reason)
        record({"time": now.isoformat(), "symbol": sym, "side": side, "action": "open", "qty": filled,
                "price": px, "reason": f"{reason}; news bias {news['bias']}", "pnl_usdt": 0, "mode": broker.mode})

    if st.halted:
        for sym in list(st.positions):
            close(sym, st.positions[sym]["qty"], "halt")
        log.info("No trading: HALTED %s", st.halt_reason)
        return

    weights = target_weights(closes, m)
    for sym, w in weights.items():
        if st.rebalanced.get(sym) == bar_day:
            continue
        px, target = prices[sym], w * equity                 # signed USDT
        held = _signed(st.positions.get(sym)) * px
        if held and (target == 0 or target * held < 0):
            close(sym, st.positions[sym]["qty"], "trend changed")
            held = 0.0
        diff = target - held
        if abs(diff) <= m["rebalance_band"] * abs(target) or abs(diff) < MIN_NOTIONAL:
            st.rebalanced[sym] = bar_day
            continue
        if held and abs(target) < abs(held):
            close(sym, abs(diff) / px, "smaller target")
            st.rebalanced[sym] = bar_day
            continue
        side = "long" if target > 0 else "short"
        ok, why = risk.can_add(equity)
        if ok:
            ok, why = news_allows(news, side)
        if not ok:
            log.info("WAIT %s %s: %s", side, sym, why)       # retried next run
            continue
        add(sym, side, abs(diff) / px, "momentum target")
        st.rebalanced[sym] = bar_day
    log.info("targets for %s: %s", bar_day, {s: f"{w:+.1%}" for s, w in weights.items()})
