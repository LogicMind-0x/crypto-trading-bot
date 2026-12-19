"""Signal generation: long-only spot strategy combining two setups.

1. Trend pullback: in an uptrend (fast EMA > slow EMA > trend EMA, and the higher
   timeframe is also up), buy when RSI dips and turns back up.
2. Mean reversion: price closes below the lower Bollinger band with RSI oversold,
   but only while the long-term trend is still up (buy dips, never falling knives).

Exits are handled by the risk/position layer: ATR stop-loss, ATR take-profit,
ATR trailing stop, plus an exit signal when the trend clearly breaks.
"""
from dataclasses import dataclass
import pandas as pd

from . import indicators as ind


@dataclass
class Signal:
    action: str          # "buy", "sell" or "hold"
    reason: str
    price: float
    atr: float


def add_indicators(df: pd.DataFrame, cfg: dict) -> pd.DataFrame:
    df = df.copy()
    c = df["close"]
    df["ema_fast"] = ind.ema(c, cfg["ema_fast"])
    df["ema_slow"] = ind.ema(c, cfg["ema_slow"])
    df["ema_trend"] = ind.ema(c, cfg["ema_trend"])
    df["rsi"] = ind.rsi(c, cfg["rsi_period"])
    df["atr"] = ind.atr(df, cfg["atr_period"])
    df["bb_low"], df["bb_mid"], df["bb_high"] = ind.bollinger(c, cfg["bb_period"], cfg["bb_std"])
    return df


def higher_tf_uptrend(htf: pd.DataFrame, cfg: dict) -> bool:
    if htf is None or len(htf) < cfg["ema_slow"] + 5:
        return False
    e_fast = ind.ema(htf["close"], cfg["ema_fast"]).iloc[-1]
    e_slow = ind.ema(htf["close"], cfg["ema_slow"]).iloc[-1]
    return bool(e_fast > e_slow and htf["close"].iloc[-1] > e_slow)


def signal_from_rows(last, prev, htf_up: bool, in_position: bool) -> Signal:
    """Core rules on two consecutive candles that already carry indicator columns."""
    price, a = float(last["close"]), float(last["atr"])
    uptrend = last["ema_fast"] > last["ema_slow"] > last["ema_trend"]
    long_term_up = last["close"] > last["ema_trend"]

    if in_position:
        # Trend break exit: fast EMA crosses under slow EMA and price below slow EMA
        if last["ema_fast"] < last["ema_slow"] and last["close"] < last["ema_slow"]:
            return Signal("sell", "trend broke", price, a)
        return Signal("hold", "in position", price, a)

    if uptrend and htf_up and prev["rsi"] < 45 <= last["rsi"]:
        return Signal("buy", "trend pullback", price, a)

    if long_term_up and htf_up and last["close"] < last["bb_low"] and last["rsi"] < 30:
        return Signal("buy", "mean reversion dip", price, a)

    return Signal("hold", "no setup", price, a)


def generate_signal(df: pd.DataFrame, htf: pd.DataFrame | None, cfg: dict, in_position: bool) -> Signal:
    """Evaluate the last *closed* candle and return a Signal."""
    d = add_indicators(df, cfg)
    if len(d) < cfg["ema_trend"] + 5:
        return Signal("hold", "not enough data", float(d["close"].iloc[-1]), 0.0)
    htf_up = True if htf is None else higher_tf_uptrend(htf, cfg)
    return signal_from_rows(d.iloc[-1], d.iloc[-2], htf_up, in_position)
