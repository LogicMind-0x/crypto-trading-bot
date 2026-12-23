"""Main 24/7 loop. Run with:  python -m bot.main   (add --once for a single pass)"""
import argparse
import csv
import json
import logging
import os
import time
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import yaml
from dotenv import load_dotenv

from .exchange import Broker, fetch_daily, fetch_ohlcv, make_client
from .momentum import funding_since, run_momentum
from .risk import Position, RiskManager, RiskState
from .news import allows as news_allows, load_news
from .strategy import add_indicators, generate_signal

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.getenv("BOT_DATA_DIR", ROOT))  # hourly runs keep state on a separate git branch
STATE_DIR, LOG_DIR = DATA / "state", DATA / "logs"
log = logging.getLogger("bot")


def load_state(start_cap: float, state_dir: Path | None = None) -> RiskState:
    f = (state_dir or STATE_DIR) / "risk_state.json"
    if f.exists():
        return RiskState(**json.loads(f.read_text()))
    return RiskState(peak_equity=start_cap)


def save_state(state: RiskState, state_dir: Path | None = None) -> None:
    ((state_dir or STATE_DIR) / "risk_state.json").write_text(json.dumps(state.to_dict(), indent=2))


def record_trade(row: dict, log_dir: Path | None = None) -> None:
    f = (log_dir or LOG_DIR) / "trades.csv"
    new = not f.exists()
    with f.open("a", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(row))
        if new:
            w.writeheader()
        w.writerow(row)


def run_momentum_once(cfg, ex, broker, risk) -> None:
    """Daily momentum pass: safe to run hourly, it rebalances once per daily candle."""
    closes, prices, days = {}, {}, set()
    for sym in cfg["symbols"]:
        m = broker.market(sym)
        d = fetch_daily(ex, m, cfg["momentum"]["history_days"])
        yesterday = pd.Timestamp.now(tz="UTC").normalize() - pd.Timedelta(days=1)
        gaps = d["ts"].diff().dropna() != pd.Timedelta(days=1)
        if d.empty or d["ts"].iloc[-1] != yesterday or gaps.any():
            raise RuntimeError(f"daily candles for {sym} are missing or late; no trades this run")
        closes[sym] = d["close"]
        days.add(d["ts"].iloc[-1].date().isoformat())
        prices[sym] = float(fetch_ohlcv(ex, m, "1m", 5)["close"].iloc[-1])
    news = load_news(STATE_DIR, cfg.get("news_max_age_hours", 2.0))
    log.info("news: bias=%s event_risk=%s | %s", news["bias"], news["event_risk"],
             news.get("summary", "")[:160])
    st = risk.state
    try:
        run_momentum(cfg, broker, risk, closes, days.pop(), prices, news, record_trade,
                     rates=funding_since(ex, st, datetime.now(timezone.utc)) if broker.mode == "paper" else None)
    finally:
        save_state(st)  # keep positions in step with the account even if an order failed midway
    log.info("equity=%.2f USDT cash=%.2f open=%s%s", broker.equity(prices, st.positions),
             broker.cash(), {s: p["side"] for s, p in st.positions.items()},
             " HALTED" if st.halted else "")


def run_once(cfg, ex, broker, risk) -> None:
    if cfg.get("strategy_mode") == "daily_momentum":
        return run_momentum_once(cfg, ex, broker, risk)
    s_cfg, r_cfg = cfg["strategy"], cfg["risk"]
    allow_short = bool(cfg.get("allow_short", False))
    data, prices = {}, {}
    for sym in cfg["symbols"]:
        m = broker.market(sym)
        df = fetch_ohlcv(ex, m, cfg["timeframe"], 300)
        htf = fetch_ohlcv(ex, m, cfg["trend_timeframe"], 120)
        data[sym], prices[sym] = (df, htf), float(df["close"].iloc[-1])

    st = risk.state
    equity = broker.equity(prices, st.positions)
    risk.update_equity(equity)

    # 1) manage open positions: replay every closed candle since the last check, so a late or
    #    missed hourly run still honours stop-losses and trailing stops in order
    for sym, pdict in list(st.positions.items()):
        pos = Position(**pdict)
        df, htf = data[sym]
        d = add_indicators(df, s_cfg)
        since = pd.Timestamp(pos.last_bar or pos.opened_at)
        new_bars = d[d["ts"] > since]
        reason = px = None
        for _, bar in new_bars.iterrows():
            reason, px = risk.check_exit(pos, bar["high"], bar["low"], bar["close"], bar["atr"])
            pos.last_bar = bar["ts"].isoformat()
            if reason:
                break
        if reason is None:
            sig = generate_signal(df, htf, s_cfg, True, pos.side, allow_short)
            if sig.action in ("sell", "cover") or st.halted:
                reason = sig.reason if sig.action in ("sell", "cover") else "halt"
                px = float(df["close"].iloc[-1])
        if reason and broker.mode != "paper" and not broker.has_position(sym):
            reason = f"{reason} (already closed on exchange)"
        if reason:
            if "already closed" not in reason:
                broker.close(sym, pos.side, pos.qty, px, pos.entry)
            sgn = 1 if pos.side == "long" else -1
            pnl = sgn * (px - pos.entry) * pos.qty - (px + pos.entry) * pos.qty * r_cfg["fee_pct"] / 100
            log.info("EXIT %s %s %s qty=%.6f @ %.4f pnl=%.2f", pos.side, sym, reason, pos.qty, px, pnl)
            record_trade({"time": datetime.now(timezone.utc).isoformat(), "symbol": sym,
                          "side": pos.side, "action": "close", "qty": pos.qty, "price": px,
                          "reason": reason, "pnl_usdt": round(pnl, 4), "mode": broker.mode})
            del st.positions[sym]
        else:
            if broker.mode != "paper":
                broker.update_stop(sym, pos.side, pos.qty, pos.stop)
            st.positions[sym] = pos.__dict__

    # 2) look for new entries (technical signal first, then the news filter)
    news = load_news(STATE_DIR, cfg.get("news_max_age_hours", 2.0))
    log.info("news: bias=%s event_risk=%s | %s", news["bias"], news["event_risk"],
             news.get("summary", "")[:160])
    for sym in cfg["symbols"]:
        if sym in st.positions:
            continue
        ok, why = risk.can_open_new(equity)
        if not ok:
            log.info("No new entries: %s", why)
            break
        df, htf = data[sym]
        sig = generate_signal(df, htf, s_cfg, False, "long", allow_short)
        if sig.action not in ("buy", "short"):
            continue
        side = "long" if sig.action == "buy" else "short"
        ok, why = news_allows(news, side)
        if not ok:
            log.info("SKIP %s %s %s: %s", side, sym, sig.reason, why)
            continue
        qty = risk.size_position(equity, broker.cash(), sig.price, sig.atr)
        if qty * sig.price < 10:  # below Bitget minimum notional
            continue
        filled = broker.open(sym, side, qty, sig.price)
        pos = risk.new_position(sym, filled, sig.price, sig.atr, sig.reason, side=side)
        pos.last_bar = df["ts"].iloc[-1].isoformat()
        if broker.mode != "paper":
            broker.update_stop(sym, side, filled, pos.stop)
        st.positions[sym] = pos.__dict__
        log.info("ENTRY %s %s %s qty=%.6f @ %.4f stop=%.4f", side, sym, sig.reason, filled,
                 sig.price, pos.stop)
        record_trade({"time": pos.opened_at, "symbol": sym, "side": side, "action": "open",
                      "qty": filled, "price": sig.price, "reason": f"{sig.reason}; news bias {news['bias']}", "pnl_usdt": 0,
                      "mode": broker.mode})

    save_state(st)
    log.info("equity=%.2f USDT cash=%.2f open=%s%s", broker.equity(prices, st.positions),
             broker.cash(), {s: p["side"] for s, p in st.positions.items()},
             " HALTED" if st.halted else "")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true")
    args = ap.parse_args()

    load_dotenv(ROOT / ".env")
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                        handlers=[logging.StreamHandler(), logging.FileHandler(LOG_DIR / "bot.log")])

    cfg = yaml.safe_load((ROOT / "config.yaml").read_text())
    mode = os.getenv("TRADING_MODE", "paper").lower()
    if mode == "live" and os.getenv("I_APPROVE_REAL_MONEY") != "yes":
        raise SystemExit("Live mode needs I_APPROVE_REAL_MONEY=yes in .env")
    log.info("Starting bot in %s mode", mode.upper())

    futures = bool(cfg.get("allow_short", False))
    ex = make_client(mode, futures)
    broker = Broker(ex, mode, cfg["starting_capital_usdt"], cfg["risk"]["fee_pct"], STATE_DIR, futures)
    risk = RiskManager(cfg["risk"], cfg["strategy"], load_state(cfg["starting_capital_usdt"]))

    while True:
        try:
            run_once(cfg, ex, broker, risk)
        except Exception:
            log.exception("loop error, retrying next cycle")
        if args.once:
            break
        time.sleep(cfg["loop_seconds"])


if __name__ == "__main__":
    main()
