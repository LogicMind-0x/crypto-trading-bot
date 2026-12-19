"""Main 24/7 loop. Run with:  python -m bot.main   (add --once for a single pass)"""
import argparse
import csv
import json
import logging
import os
import time
from datetime import datetime, timezone
from pathlib import Path

import yaml
from dotenv import load_dotenv

from .exchange import Broker, fetch_ohlcv, make_client
from .risk import Position, RiskManager, RiskState
from .strategy import generate_signal

ROOT = Path(__file__).resolve().parent.parent
STATE_DIR, LOG_DIR = ROOT / "state", ROOT / "logs"
log = logging.getLogger("bot")


def load_state(start_cap: float) -> RiskState:
    f = STATE_DIR / "risk_state.json"
    if f.exists():
        return RiskState(**json.loads(f.read_text()))
    return RiskState(peak_equity=start_cap)


def save_state(state: RiskState) -> None:
    (STATE_DIR / "risk_state.json").write_text(json.dumps(state.to_dict(), indent=2))


def record_trade(row: dict) -> None:
    f = LOG_DIR / "trades.csv"
    new = not f.exists()
    with f.open("a", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(row))
        if new:
            w.writeheader()
        w.writerow(row)


def run_once(cfg, ex, broker, risk) -> None:
    s_cfg, r_cfg = cfg["strategy"], cfg["risk"]
    data, prices = {}, {}
    for sym in cfg["symbols"]:
        df = fetch_ohlcv(ex, sym, cfg["timeframe"], 300)
        htf = fetch_ohlcv(ex, sym, cfg["trend_timeframe"], 120)
        data[sym], prices[sym] = (df, htf), float(df["close"].iloc[-1])

    equity = broker.equity(prices)
    risk.update_equity(equity)
    st = risk.state

    # 1) manage open positions
    for sym, pdict in list(st.positions.items()):
        pos = Position(**pdict)
        df, htf = data[sym]
        last = df.iloc[-1]
        sig = generate_signal(df, htf, s_cfg, in_position=True)
        reason, px = risk.check_exit(pos, last["high"], last["low"], last["close"], sig.atr)
        if reason is None and (sig.action == "sell" or st.halted):
            reason, px = (sig.reason if sig.action == "sell" else "halt"), float(last["close"])
        if reason:
            broker.sell(sym, pos.qty, px)
            pnl = (px - pos.entry) * pos.qty - (px + pos.entry) * pos.qty * r_cfg["fee_pct"] / 100
            log.info("EXIT %s %s qty=%.6f @ %.2f pnl=%.2f", sym, reason, pos.qty, px, pnl)
            record_trade({"time": datetime.now(timezone.utc).isoformat(), "symbol": sym,
                          "side": "sell", "qty": pos.qty, "price": px, "reason": reason,
                          "pnl_usdt": round(pnl, 4), "mode": broker.mode})
            del st.positions[sym]
        else:
            st.positions[sym] = pos.__dict__

    # 2) look for new entries
    for sym in cfg["symbols"]:
        if sym in st.positions:
            continue
        ok, why = risk.can_open_new(equity)
        if not ok:
            log.info("No new entries: %s", why)
            break
        df, htf = data[sym]
        sig = generate_signal(df, htf, s_cfg, in_position=False)
        if sig.action != "buy":
            continue
        qty = risk.size_position(equity, broker.cash(), sig.price, sig.atr)
        if qty * sig.price < 10:  # below Bitget minimum notional
            continue
        filled = broker.buy(sym, qty, sig.price)
        pos = risk.new_position(sym, filled, sig.price, sig.atr, sig.reason)
        st.positions[sym] = pos.__dict__
        log.info("ENTRY %s %s qty=%.6f @ %.2f stop=%.2f tp=%.2f",
                 sym, sig.reason, filled, sig.price, pos.stop, pos.take_profit)
        record_trade({"time": pos.opened_at, "symbol": sym, "side": "buy", "qty": filled,
                      "price": sig.price, "reason": sig.reason, "pnl_usdt": 0, "mode": broker.mode})

    save_state(st)
    log.info("equity=%.2f USDT cash=%.2f open=%s%s", broker.equity(prices), broker.cash(),
             list(st.positions), " HALTED" if st.halted else "")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true")
    args = ap.parse_args()

    load_dotenv(ROOT / ".env")
    STATE_DIR.mkdir(exist_ok=True)
    LOG_DIR.mkdir(exist_ok=True)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                        handlers=[logging.StreamHandler(), logging.FileHandler(LOG_DIR / "bot.log")])

    cfg = yaml.safe_load((ROOT / "config.yaml").read_text())
    mode = os.getenv("TRADING_MODE", "paper").lower()
    if mode == "live" and os.getenv("I_APPROVE_REAL_MONEY") != "yes":
        raise SystemExit("Live mode needs I_APPROVE_REAL_MONEY=yes in .env")
    log.info("Starting bot in %s mode", mode.upper())

    ex = make_client(mode)
    broker = Broker(ex, mode, cfg["starting_capital_usdt"], cfg["risk"]["fee_pct"], STATE_DIR)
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
