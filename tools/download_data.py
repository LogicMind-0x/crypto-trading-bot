"""Download historical OHLCV from Bitget into data/<SYMBOL>_<TF>.csv.
Usage: python -m tools.download_data --days 365"""
import argparse
import time
from pathlib import Path

import pandas as pd
import yaml

from bot.exchange import make_client

ROOT = Path(__file__).resolve().parent.parent


def download(ex, symbol, tf, days):
    ms = ex.parse_timeframe(tf) * 1000
    since = ex.milliseconds() - days * 86_400_000
    rows = []
    while since < ex.milliseconds() - ms:
        batch = ex.fetch_ohlcv(symbol, tf, since=since, limit=200)
        if not batch:
            break
        rows += batch
        nxt = batch[-1][0] + ms
        if nxt <= since:
            break
        since = nxt
        time.sleep(ex.rateLimit / 1000)
    df = pd.DataFrame(rows, columns=["ts", "open", "high", "low", "close", "volume"])
    return df.drop_duplicates("ts").sort_values("ts").reset_index(drop=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=365)
    a = ap.parse_args()
    cfg = yaml.safe_load((ROOT / "config.yaml").read_text())
    ex = make_client("paper")
    out = ROOT / "data"
    out.mkdir(exist_ok=True)
    # extra 60 days of warm-up for the 200 EMA
    for sym in cfg["symbols"]:
        for tf in (cfg["timeframe"], cfg["trend_timeframe"]):
            df = download(ex, sym, tf, a.days + 60)
            f = out / f"{sym.replace('/', '')}_{tf}.csv"
            df.to_csv(f, index=False)
            print(f, len(df), pd.to_datetime(df.ts.iloc[0], unit="ms"), pd.to_datetime(df.ts.iloc[-1], unit="ms"))
