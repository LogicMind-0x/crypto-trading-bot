"""Offline tests for the combined paper strategy (no network)."""
import numpy as np
import pandas as pd

from bot.combined import combine, neutral_weights
from tests.test_momentum import T0, cfg, go, series, setup, SYMS
from bot.momentum import rebalance

CB = cfg["combined"]


def panel(n=40, days=200, seed=0):
    g = np.random.default_rng(seed)
    ix = pd.date_range("2026-01-01", periods=days, tz="UTC")
    drift = np.linspace(-.01, .01, n)                       # later columns trend up
    close = pd.DataFrame(100 * np.exp(np.cumsum(g.normal(0, .02, (days, n)) + drift, axis=0)), ix)
    vol = pd.DataFrame(np.tile(np.arange(n, 0, -1.0), (days, 1)), ix)
    return close, close * 1.01, vol, pd.DataFrame(0.0, ix, close.columns)


def test_neutral_part():
    c, h, v, f = panel()
    w = neutral_weights(c, h, v, f, CB).iloc[-1]
    assert (w[30:] == 0).all()                              # only the 30 most traded coins
    assert abs(w).max() <= CB["max_weight"] and abs(w).sum() <= 1 + 1e-9
    assert w[20:30].sum() > 0 > w[:10].sum()                # buys strong, shorts weak
    loose = neutral_weights(c, h, v, f, dict(CB, max_weight=1)).iloc[-1]
    assert abs(loose.sum()) < 1e-9                          # equal longs and shorts
    f2 = f.copy(); f2[25] = .01                             # longs pay a lot here
    assert neutral_weights(c, h, v, f2, CB).iloc[-1][25] < w[25]


def test_no_lookahead():
    c, h, v, f = panel()
    full = neutral_weights(c, h, v, f, CB)
    cut = neutral_weights(c[:150], h[:150], v[:150], f[:150], CB)
    assert np.allclose(full.iloc[149], cut.iloc[-1])


def test_combine_never_uses_leverage():
    w = combine({"A": .3, "B": .3, "C": .3}, pd.Series({"A": -.4, "D": .5, "E": -.5}), CB)
    assert abs(sum(abs(x) for x in w.values())) <= 1 + 1e-9 and w["D"] > 0 > w["E"]


def test_dropped_coin_is_closed_and_real_funding_charged():
    b, rm, rec = setup()
    prices = go(b, rm, rec, {s: series(.01, seed=i) for i, s in enumerate(SYMS)})
    before, held = b.cash(), rm.state.positions[SYMS[0]]["qty"] * prices[SYMS[0]]
    rebalance(cfg, b, rm, {s: 0.3 for s in SYMS}, "d1", prices, {"bias": 0}, rec.append, T0, {SYMS[0]: .001})
    assert abs(before - b.cash() - held * .001) < 1e-9      # longs pay a positive rate
    rebalance(cfg, b, rm, {SYMS[1]: .3}, "d2", prices, {"bias": 0}, rec.append, T0, {})
    assert list(rm.state.positions) == [SYMS[1]]


if __name__ == "__main__":
    for n, f in list(globals().items()):
        if n.startswith("test_"):
            f()
    print("all combined tests passed")
