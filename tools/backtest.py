"""Portfolio backtest reusing the live strategy and risk code.
Usage: python -m tools.backtest --days 365"""
import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

from bot import indicators as ind
from bot.risk import Position, RiskManager, RiskState
from bot.strategy import add_indicators, signal_from_rows

ROOT = Path(__file__).resolve().parent.parent
SLIPPAGE = 0.0005  # 0.05% per fill


def load(sym, tf):
    df = pd.read_csv(ROOT / "data" / f"{sym.replace('/', '')}_{tf}.csv")
    df["ts"] = pd.to_datetime(df["ts"], unit="ms", utc=True)
    return df


def prepare(sym, cfg):
    s = cfg["strategy"]
    df = add_indicators(load(sym, cfg["timeframe"]), s)
    htf = load(sym, cfg["trend_timeframe"])
    htf["htf_up"] = (ind.ema(htf["close"], s["ema_fast"]) > ind.ema(htf["close"], s["ema_slow"])) & (
        htf["close"] > ind.ema(htf["close"], s["ema_slow"]))
    tf_h = pd.Timedelta(cfg["timeframe"]); htf_h = pd.Timedelta(cfg["trend_timeframe"])
    df["close_time"] = df["ts"] + tf_h
    htf["close_time"] = htf["ts"] + htf_h  # only use 4h candles that have closed
    df = pd.merge_asof(df.sort_values("close_time"), htf[["close_time", "htf_up"]].sort_values("close_time"),
                       on="close_time", direction="backward")
    df["htf_up"] = df["htf_up"].fillna(False).astype(bool)
    return df.set_index("ts")


def run(cfg, days, end_offset_days=0):
    s_cfg, r_cfg = cfg["strategy"], cfg["risk"]
    fee = r_cfg["fee_pct"] / 100
    data = {sym: prepare(sym, cfg) for sym in cfg["symbols"]}
    end = min(d.index[-1] for d in data.values()) - pd.Timedelta(days=end_offset_days)
    start = end - pd.Timedelta(days=days)
    times = data[cfg["symbols"][0]].loc[start:end].index

    cash = float(cfg["starting_capital_usdt"])
    risk = RiskManager(r_cfg, s_cfg, RiskState(peak_equity=cash))
    positions: dict[str, Position] = {}
    trades, curve = [], []

    def equity_at(t):
        return cash + sum(p.qty * data[s].at[t, "close"] for s, p in positions.items())

    for i, t in enumerate(times):
        if i == 0:
            continue
        prev_t = times[i - 1]
        # exits first, using this bar's range
        for sym, pos in list(positions.items()):
            bar, prevbar = data[sym].loc[t], data[sym].loc[prev_t]
            reason, px = risk.check_exit(pos, bar.high, bar.low, bar.close, bar.atr)
            if reason is None:
                sig = signal_from_rows(bar, prevbar, bool(bar.htf_up), True)
                if sig.action == "sell" or risk.state.halted:
                    reason, px = (sig.reason if sig.action == "sell" else "halt"), bar.close
            if reason:
                px *= (1 - SLIPPAGE)
                cash += pos.qty * px * (1 - fee)
                pnl = pos.qty * (px * (1 - fee) - pos.entry * (1 + fee))
                trades.append({"symbol": sym, "entry_time": pos.opened_at, "exit_time": t.isoformat(),
                               "entry": pos.entry, "exit": px, "qty": pos.qty, "setup": pos.reason,
                               "exit_reason": reason, "pnl": pnl,
                               "ret_pct": (px / pos.entry - 1) * 100})
                del positions[sym]

        eq = equity_at(t)
        risk.update_equity(eq, t.to_pydatetime())
        risk.state.positions = {s: 1 for s in positions}  # for open-position count

        for sym in cfg["symbols"]:
            if sym in positions:
                continue
            ok, _ = risk.can_open_new(eq)
            if not ok:
                break
            bar, prevbar = data[sym].loc[t], data[sym].loc[prev_t]
            if np.isnan(bar.ema_trend) or np.isnan(bar.bb_low):
                continue
            sig = signal_from_rows(bar, prevbar, bool(bar.htf_up), False)
            if sig.action != "buy":
                continue
            px = bar.close * (1 + SLIPPAGE)
            qty = risk.size_position(eq, cash, px, bar.atr)
            if qty * px < 10:
                continue
            cash -= qty * px * (1 + fee)
            positions[sym] = risk.new_position(sym, qty, px, bar.atr, sig.reason, t.to_pydatetime())
            risk.state.positions[sym] = 1
        curve.append({"ts": t, "equity": equity_at(t)})

    # close anything still open at the end, at market
    for sym, pos in positions.items():
        px = data[sym].at[times[-1], "close"]
        pnl = pos.qty * (px * (1 - fee) - pos.entry * (1 + fee))
        cash += pos.qty * px * (1 - fee)
        trades.append({"symbol": sym, "entry_time": pos.opened_at, "exit_time": times[-1].isoformat(),
                       "entry": pos.entry, "exit": px, "qty": pos.qty, "setup": pos.reason,
                       "exit_reason": "end of test", "pnl": pnl, "ret_pct": (px / pos.entry - 1) * 100})

    curve = pd.DataFrame(curve).set_index("ts")["equity"]
    bh = sum((data[s].loc[start:end, "close"] / data[s].loc[start:end, "close"].iloc[0]) for s in cfg["symbols"]) \
        / len(cfg["symbols"]) * cfg["starting_capital_usdt"]
    return pd.DataFrame(trades), curve, bh, risk.state


def summarize(trades, curve, bh, start_cap, state):
    dd = ((curve.cummax() - curve) / curve.cummax()).max() * 100
    bh_dd = ((bh.cummax() - bh) / bh.cummax()).max() * 100
    wins = trades[trades.pnl > 0]; losses = trades[trades.pnl <= 0]
    hourly = curve.pct_change().dropna()
    sharpe = hourly.mean() / hourly.std() * np.sqrt(24 * 365) if hourly.std() > 0 else 0
    return {
        "period": f"{curve.index[0]:%Y-%m-%d} to {curve.index[-1]:%Y-%m-%d}",
        "start_usdt": start_cap,
        "end_usdt": round(float(curve.iloc[-1]), 2),
        "return_pct": round((curve.iloc[-1] / start_cap - 1) * 100, 2),
        "max_drawdown_pct": round(dd, 2),
        "sharpe": round(float(sharpe), 2),
        "trades": int(len(trades)),
        "win_rate_pct": round(len(wins) / max(len(trades), 1) * 100, 1),
        "avg_win_usdt": round(float(wins.pnl.mean()), 2) if len(wins) else 0,
        "avg_loss_usdt": round(float(losses.pnl.mean()), 2) if len(losses) else 0,
        "profit_factor": round(float(wins.pnl.sum() / -losses.pnl.sum()), 2) if len(losses) and losses.pnl.sum() < 0 else None,
        "halted": state.halted,
        "buy_hold_return_pct": round((bh.iloc[-1] / start_cap - 1) * 100, 2),
        "buy_hold_max_drawdown_pct": round(bh_dd, 2),
    }


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=365)
    ap.add_argument("--config", default="config.yaml")
    ap.add_argument("--out", default="backtest_results")
    a = ap.parse_args()
    cfg = yaml.safe_load((ROOT / a.config).read_text())
    trades, curve, bh, state = run(cfg, a.days)
    summary = summarize(trades, curve, bh, cfg["starting_capital_usdt"], state)
    out = ROOT / a.out; out.mkdir(exist_ok=True)
    trades.to_csv(out / "trades.csv", index=False)
    pd.DataFrame({"strategy": curve, "buy_hold": bh.reindex(curve.index)}).to_csv(out / "equity_curve.csv")
    (out / "summary.json").write_text(json.dumps(summary, indent=2))
    print(json.dumps(summary, indent=2))
    if len(trades):
        print(trades.groupby(["setup"]).pnl.agg(["count", "sum", "mean"]).round(2))
        print(trades.groupby(["exit_reason"]).pnl.agg(["count", "sum"]).round(2))
        print(trades.groupby(["symbol"]).pnl.agg(["count", "sum"]).round(2))
