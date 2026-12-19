"""Exchange access. Three modes:

- paper: local simulation with live Bitget prices (no keys, no orders sent)
- demo:  Bitget demo trading via API (virtual funds, header paptrading=1)
- live:  real money on Bitget
"""
import json
import os
from pathlib import Path

import ccxt
import pandas as pd


def make_client(mode: str) -> ccxt.bitget:
    params = {"enableRateLimit": True, "options": {"defaultType": "spot"}}
    if mode in ("demo", "live"):
        params.update(
            apiKey=os.environ["BITGET_API_KEY"],
            secret=os.environ["BITGET_API_SECRET"],
            password=os.environ["BITGET_API_PASSPHRASE"],
        )
    ex = ccxt.bitget(params)
    # ccxt ignores the standard proxy env vars, so pass them through if set
    proxy = os.getenv("HTTPS_PROXY") or os.getenv("https_proxy")
    if proxy:
        ex.https_proxy = proxy
    ca = os.getenv("REQUESTS_CA_BUNDLE") or os.getenv("SSL_CERT_FILE")
    if ca and hasattr(ex, "session"):
        ex.session.verify = ca
    if mode == "demo":
        ex.set_sandbox_mode(True)  # sends paptrading: 1
    return ex


def fetch_ohlcv(ex, symbol: str, timeframe: str, limit: int = 300) -> pd.DataFrame:
    rows = ex.fetch_ohlcv(symbol, timeframe=timeframe, limit=limit)
    df = pd.DataFrame(rows, columns=["ts", "open", "high", "low", "close", "volume"])
    df["ts"] = pd.to_datetime(df["ts"], unit="ms", utc=True)
    return df.iloc[:-1].reset_index(drop=True)  # drop the still-forming candle


class Broker:
    """Uniform buy/sell/balance interface over paper or real Bitget accounts."""

    def __init__(self, ex, mode: str, starting_cash: float, fee_pct: float, state_dir: Path):
        self.ex, self.mode, self.fee = ex, mode, fee_pct / 100
        self.paper_file = state_dir / "paper_account.json"
        if mode == "paper":
            if self.paper_file.exists():
                self.acct = json.loads(self.paper_file.read_text())
            else:
                self.acct = {"USDT": starting_cash}

    def _save(self):
        if self.mode == "paper":
            self.paper_file.write_text(json.dumps(self.acct, indent=2))

    def cash(self) -> float:
        if self.mode == "paper":
            return self.acct.get("USDT", 0.0)
        return float(self.ex.fetch_balance()["free"].get("USDT", 0.0))

    def equity(self, prices: dict) -> float:
        if self.mode == "paper":
            total = self.acct.get("USDT", 0.0)
            for sym, p in prices.items():
                total += self.acct.get(sym.split("/")[0], 0.0) * p
            return total
        bal = self.ex.fetch_balance()["total"]
        total = float(bal.get("USDT", 0.0))
        for sym, p in prices.items():
            total += float(bal.get(sym.split("/")[0], 0.0)) * p
        return total

    def buy(self, symbol: str, qty: float, price: float) -> float:
        if self.mode == "paper":
            base = symbol.split("/")[0]
            self.acct["USDT"] -= qty * price * (1 + self.fee)
            self.acct[base] = self.acct.get(base, 0.0) + qty
            self._save()
            return qty
        qty = float(self.ex.amount_to_precision(symbol, qty))
        order = self.ex.create_order(symbol, "market", "buy", qty, price,
                                     params={"createMarketBuyOrderRequiresPrice": False,
                                             "cost": qty * price})
        return float(order.get("filled") or qty)

    def sell(self, symbol: str, qty: float, price: float) -> None:
        if self.mode == "paper":
            base = symbol.split("/")[0]
            self.acct[base] = max(0.0, self.acct.get(base, 0.0) - qty)
            self.acct["USDT"] += qty * price * (1 - self.fee)
            self._save()
            return
        qty = float(self.ex.amount_to_precision(symbol, qty))
        self.ex.create_order(symbol, "market", "sell", qty)
