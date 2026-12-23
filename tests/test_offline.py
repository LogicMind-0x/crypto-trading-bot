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
    low = 1000 * (1 - cfg["risk"]["max_drawdown_pct"] / 100) - 1   # just past the halt level
    rm.update_equity(low)
    assert rm.state.halted and not rm.can_open_new(low)[0]




def test_short_exits_and_paper_accounting(tmp_path=None):
    import tempfile
    from bot.exchange import Broker
    rm = RiskManager(cfg["risk"], cfg["strategy"], RiskState(peak_equity=1000))
    pos = rm.new_position("ETH/USDT", 1.0, 100.0, 2.0, "breakdown", side="short")
    assert pos.stop > 100 and pos.take_profit < 100
    assert rm.check_exit(pos, 107, 99, 100, 2.0)[0] == "stop-loss"
    d = Path(tempfile.mkdtemp())
    b = Broker(None, "paper", 1000, 0.0, d)
    b.open("ETH/USDT", "short", 1.0, 100.0)
    p = {"ETH/USDT": {"side": "short", "qty": 1.0, "entry": 100.0}}
    assert abs(b.equity({"ETH/USDT": 90.0}, p) - 1010) < 1e-9   # price fell 10 -> +10
    b.close("ETH/USDT", "short", 1.0, 90.0, 100.0)
    assert abs(b.cash() - 1010) < 1e-9


def test_news_filter():
    from bot.news import allows
    assert allows({"bias": 0, "event_risk": "normal"}, "long")[0]
    assert not allows({"bias": -1, "event_risk": "normal"}, "long")[0]
    assert allows({"bias": -1, "event_risk": "normal"}, "short")[0]
    assert not allows({"bias": 2, "event_risk": "normal"}, "short")[0]
    assert not allows({"bias": 0, "event_risk": "high"}, "long")[0]


def test_missed_candles_still_hit_stop():
    """A position opened 5 candles ago whose stop was crossed 3 candles ago must close at the stop."""
    import os, tempfile, importlib
    os.environ["BOT_DATA_DIR"] = tempfile.mkdtemp()
    import bot.main as bm
    importlib.reload(bm)
    bm.STATE_DIR.mkdir(parents=True); bm.LOG_DIR.mkdir(parents=True)
    df = synthetic(400)
    df["ts"] = pd.date_range("2026-01-01", periods=400, freq="h", tz="UTC")
    entry = float(df["close"].iloc[-6])
    df.loc[df.index[-3], "low"] = entry * 0.5  # crash through the stop 3 candles ago

    class FakeEx:
        def fetch_ohlcv(self, sym, timeframe, limit):
            rows = df.copy(); rows["ts"] = [int(x.timestamp() * 1000) for x in rows["ts"]]
            return rows[["ts", "open", "high", "low", "close", "volume"]].values.tolist() + [[0, 1, 1, 1, 1, 1]]

    from bot.exchange import Broker
    c = dict(cfg, symbols=["ETH/USDT"], allow_short=False, strategy_mode="hourly_breakout")
    broker = Broker(FakeEx(), "paper", 1000, 0.0, bm.STATE_DIR)
    rm = RiskManager(c["risk"], c["strategy"], RiskState(peak_equity=1000))
    pos = rm.new_position("ETH/USDT", 0.001, entry, entry * 0.02, "test", side="long")
    pos.last_bar = df["ts"].iloc[-6].isoformat()
    broker.open("ETH/USDT", "long", 0.001, entry)
    rm.state.positions["ETH/USDT"] = pos.__dict__
    bm.run_once(c, FakeEx(), broker, rm)
    assert "ETH/USDT" not in rm.state.positions
    log = (bm.LOG_DIR / "trades.csv").read_text()
    assert "stop-loss" in log
    os.environ.pop("BOT_DATA_DIR")


if __name__ == "__main__":
    test_signals_and_sizing(); test_safety_rails(); test_short_exits_and_paper_accounting()
    test_news_filter(); test_missed_candles_still_hit_stop(); print("all offline tests passed")
