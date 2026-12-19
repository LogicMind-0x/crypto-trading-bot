"""Offline smoke test: strategy and risk logic on synthetic prices (no network)."""
import numpy as np
import pandas as pd
import yaml
from pathlib import Path

from bot.strategy import generate_signal
from bot.risk import RiskManager, RiskState

cfg = yaml.safe_load((Path(__file__).parent.parent / "config.yaml").read_text())


def synthetic(n=600, seed=1):
    rng = np.random.default_rng(seed)
    close = 30000 * np.exp(np.cumsum(rng.normal(0.0004, 0.01, n)))
    high = close * (1 + rng.uniform(0, 0.006, n))
    low = close * (1 - rng.uniform(0, 0.006, n))
    return pd.DataFrame({"open": close, "high": high, "low": low, "close": close, "volume": 1.0})


def test_signals_and_sizing():
    df = synthetic()
    actions = [generate_signal(df.iloc[: i + 1], None, cfg["strategy"], False).action
               for i in range(250, len(df))]
    assert set(actions) <= {"buy", "hold"}
    rm = RiskManager(cfg["risk"], cfg["strategy"], RiskState(peak_equity=1150))
    qty = rm.size_position(1150, 1150, 30000, 300)
    # 2% risk / (2 x ATR) = 23 / 600 BTC, capped by 30% max position
    assert qty * 30000 <= 1150 * 0.30 + 1e-6
    assert qty > 0


def test_safety_rails():
    rm = RiskManager(cfg["risk"], cfg["strategy"], RiskState(peak_equity=1000))
    rm.update_equity(1000)
    assert rm.can_open_new(1000)[0]
    assert not rm.can_open_new(940)[0]      # 6% down today -> daily limit
    rm.update_equity(840)                    # 16% drawdown -> halt
    assert rm.state.halted and not rm.can_open_new(840)[0]


if __name__ == "__main__":
    test_signals_and_sizing(); test_safety_rails(); print("all offline tests passed")
