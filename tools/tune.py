"""Walk-forward check: pick settings on the first half of the year, confirm on the second half."""
import copy, itertools, json
from pathlib import Path
import yaml
from tools.backtest import run, summarize

ROOT = Path(__file__).resolve().parent.parent
base = yaml.safe_load((ROOT / "config.yaml").read_text())
grid = {
    "timeframe": [("1h", "4h"), ("4h", "1d")],
    "stop_atr_mult": [2.0, 3.0],
    "take_profit_atr_mult": [3.0, 6.0],
    "trail_atr_mult": [2.5, 4.0],
}
rows = []
for (tf, htf), sm, tp, tr in itertools.product(*grid.values()):
    cfg = copy.deepcopy(base)
    cfg["timeframe"], cfg["trend_timeframe"] = tf, htf
    cfg["strategy"].update(stop_atr_mult=sm, take_profit_atr_mult=tp, trail_atr_mult=tr)
    res = {}
    for name, off in (("train", 182), ("test", 0)):
        t, c, bh, st = run(cfg, 182, off)
        s = summarize(t, c, bh, cfg["starting_capital_usdt"], st)
        res[name] = (s["return_pct"], s["max_drawdown_pct"], s["trades"], s["win_rate_pct"], s["buy_hold_return_pct"])
    rows.append(((tf, sm, tp, tr), res))
rows.sort(key=lambda r: r[1]["train"][0], reverse=True)
for k, r in rows:
    print(k, "train", r["train"], "| test", r["test"])
