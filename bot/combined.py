"""Combined strategy on its own paper account, next to the main bot. Paper money only.
Run with:  python -m bot.combined

Weights = the 3-coin daily momentum strategy + a market-neutral part at half size. The neutral
part ranks the most traded coins each day by momentum, closeness to the 90-day high and funding,
buys the top and shorts the bottom in equal amounts, and averages the last 7 daily targets.
State lives in <data>/combined/, separate from the main account.
"""
import json
import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

import numpy as np
import pandas as pd
import yaml

from . import main as core
from .exchange import Broker, fetch_daily, make_client
from .momentum import funding_since, rebalance, target_weights
from .news import load_news
from .risk import RiskManager, RiskState

log = logging.getLogger("bot")
DIR = core.DATA / "combined"
# stablecoins and gold tokens: no crypto trend to trade
SKIP = {"USDC", "FDUSD", "USDE", "TUSD", "DAI", "USD1", "PYUSD", "XAUT", "PAXG", "XAU", "XAG"}


def neutral_weights(close, high, quote_vol, funding, c: dict) -> pd.DataFrame:
    """Dollar-neutral weights per day (rows) and coin. All inputs are daily panels, one row per
    closed candle; `funding` is the sum of rates paid during that day. Gross exposure is 1."""
    ret = close.pct_change(fill_method=None)
    vol = ret.ewm(halflife=c["vol_halflife_days"], min_periods=30).std()
    liquid = quote_vol.rolling(30, min_periods=30).mean()
    old_enough = (close.notna().cumsum() >= c["min_age_days"]) & close.notna()
    uni = liquid.where(old_enough).rank(axis=1, ascending=False) <= c["coins"]

    def rank(x):
        return x.where(uni).rank(axis=1, pct=True)
    mom = sum(rank(close / close.shift(n) - 1) for n in c["momentum_days"])
    near_high = close / high.rolling(90, min_periods=45).max()
    score = 0.5 * rank(mom) + 0.5 * rank(near_high) + rank(-funding.rolling(c["funding_days"]).mean())
    r = rank(score)
    w = r.sub(r.mean(axis=1), axis=0) / vol
    pos, neg = w.clip(lower=0), w.clip(upper=0)
    w = pos.div(pos.sum(axis=1), axis=0) / 2 + neg.div(-neg.sum(axis=1), axis=0) / 2
    w = w.replace([np.inf, -np.inf], np.nan).fillna(0).rolling(c["smooth_days"]).mean().fillna(0)
    return w.clip(-c["max_weight"], c["max_weight"])


def combine(trend: dict, neutral: pd.Series, c: dict) -> dict:
    out = {s: float(w) * c["neutral_size"] for s, w in neutral.items() if abs(w) > 1e-12}
    for s, w in trend.items():
        out[s] = out.get(s, 0.0) + w
    gross = sum(abs(w) for w in out.values())
    return {s: w / max(1.0, gross / c["max_gross"]) for s, w in out.items()}


def daily_targets(ex, cfg, tickers, today: pd.Timestamp) -> dict:
    """Fetch closed daily candles and funding from Bitget and return today's target weights."""
    c, m, day = cfg["combined"], cfg["momentum"], pd.Timedelta(days=1)
    names = {}
    for name, mk in ex.load_markets().items():
        if (mk.get("swap") and mk.get("linear") and mk["quote"] == "USDT" and mk["active"]
                and mk["info"].get("isRwa") != "YES" and mk["base"] not in SKIP and name in tickers):
            names[f"{mk['base']}/USDT"] = float(tickers[name].get("quoteVolume") or 0)
    cands = sorted(names, key=names.get, reverse=True)[:c["candidates"]]
    cands += [s for s in cfg["symbols"] if s not in cands]
    with ThreadPoolExecutor(4) as pool:
        frames = dict(zip(cands, pool.map(lambda s: fetch_daily(ex, f"{s}:USDT", m["history_days"]), cands)))
    good = {}
    for s, d in frames.items():
        d = d[d["volume"] > 0]
        if len(d) and d["ts"].iloc[-1] == today - day and (d["ts"].diff().dropna() == day).all():
            good[s] = d.set_index("ts")
        else:
            log.info("skipping %s: daily candles missing or late", s)
    if any(s not in good for s in cfg["symbols"]) or len(good) < c["coins"]:
        raise RuntimeError(f"only {len(good)} coins have complete daily candles; no trades this run")
    close, high = (pd.DataFrame({s: d[k] for s, d in good.items()}) for k in ("close", "high"))
    quote_vol = pd.DataFrame({s: d["close"] * d["volume"] for s, d in good.items()})
    liquid = quote_vol.rolling(30, min_periods=30).mean()
    recent = (liquid.rank(axis=1, ascending=False) <= c["coins"] * 1.5).tail(c["smooth_days"]).any()
    need = [s for s in good if recent[s]]
    back = c["smooth_days"] + c["funding_days"] + 1
    fund = pd.DataFrame(0.0, close.index, close.columns)
    with ThreadPoolExecutor(4) as pool:
        for s, rows in zip(need, pool.map(lambda s: funding_rows(ex, s, today - back * day), need)):
            for ts, rate in rows:       # a payment at 00:00 belongs to the day that just ended
                d = (pd.Timestamp(ts, unit="ms", tz="UTC") - pd.Timedelta(milliseconds=1)).normalize()
                if d in fund.index:
                    fund.at[d, s] += rate
    neutral = neutral_weights(close, high, quote_vol, fund, c).iloc[-1]
    trend = target_weights({s: good[s]["close"] for s in cfg["symbols"]}, m)
    return combine(trend, neutral, c)


def funding_rows(ex, sym: str, since: pd.Timestamp) -> list:
    start, rows = since.value // 10**6, []
    for page in range(1, 6):
        batch = ex.fetch_funding_rate_history(f"{sym}:USDT", limit=100, params={"pageNo": page})
        rows += [(b["timestamp"], float(b["fundingRate"])) for b in batch]
        if not batch or min(b["timestamp"] for b in batch) <= start:
            break
    return sorted(set(r for r in rows if r[0] > start))


def run(cfg, ex, now: datetime | None = None) -> None:
    now = now or datetime.now(timezone.utc)
    today = pd.Timestamp(now).normalize()
    bar_day = (today - pd.Timedelta(days=1)).date().isoformat()
    state_dir = DIR / "state"
    cap = cfg["starting_capital_usdt"]
    broker = Broker(ex, "paper", cap, cfg["risk"]["fee_pct"], state_dir, True)
    risk = RiskManager(cfg["risk"], cfg["strategy"], core.load_state(cap, state_dir))
    st, plan_f = risk.state, state_dir / "targets.json"
    plan = json.loads(plan_f.read_text()) if plan_f.exists() else {"day": "", "weights": {}, "prices": {}}

    tickers = ex.fetch_tickers()
    prices = {k.split(":")[0]: float(t["last"]) for k, t in tickers.items() if t.get("last") and k.endswith(":USDT")}
    gone = [s for s in st.positions if s not in prices]      # delisted: leave at the last price seen
    for s in gone:
        prices[s] = plan["prices"][s]

    if plan["day"] != bar_day and not st.halted:
        plan = {"day": bar_day, "weights": daily_targets(ex, cfg, tickers, today), "prices": {}}
    weights = {s: w for s, w in plan["weights"].items() if s in prices and s not in gone}

    # The neutral part needs both sides, so only "high event risk" pauses it, not a news direction.
    news = dict(load_news(core.STATE_DIR, cfg.get("news_max_age_hours", 2.0)), bias=0)
    rates = funding_since(ex, st, now)
    try:
        rebalance(cfg, broker, risk, weights, bar_day, prices, news,
                  lambda row: core.record_trade(row, DIR / "logs"), now, rates, "combined target")
    finally:
        plan["prices"] = {s: prices[s] for s in st.positions}
        core.save_state(st, state_dir)
        plan_f.write_text(json.dumps(plan, indent=2))
    held = [p["side"] for p in st.positions.values()]
    line = (f"equity={broker.equity(prices, st.positions):.2f} USDT cash={broker.cash():.2f} "
            f"long={held.count('long')} short={held.count('short')}{' HALTED' if st.halted else ''}")
    log.info(line)


def main() -> None:
    for d in ("state", "logs"):
        (DIR / d).mkdir(parents=True, exist_ok=True)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                        handlers=[logging.StreamHandler(), logging.FileHandler(DIR / "logs" / "bot.log")])
    cfg = yaml.safe_load((core.ROOT / "config.yaml").read_text())
    if not cfg["combined"]["enabled"]:
        return
    run(cfg, make_client("paper", True))


if __name__ == "__main__":
    main()
