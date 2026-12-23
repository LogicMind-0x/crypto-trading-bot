"""Exchange access. Three modes:

- paper: local simulation with live Bitget prices (no keys, no orders sent)
- demo:  Bitget demo trading via API (virtual funds, header paptrading=1)
- live:  real money on Bitget

With allow_short, demo/live trade USDT-M perpetual futures at 1x isolated margin
(longs and shorts from one wallet). Without it, demo/live trade spot, long only.
"""
import json
import os
from pathlib import Path

import ccxt
import pandas as pd


def make_client(mode: str, futures: bool = False) -> ccxt.bitget:
    params = {"enableRateLimit": True, "options": {"defaultType": "swap" if futures else "spot"}}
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


def fetch_daily(ex, symbol: str, days: int, now_ms: int | None = None) -> pd.DataFrame:
    """Closed UTC daily candles. Bitget returns at most 90 per call, so page through them."""
    day = 86_400_000
    now_ms = now_ms or ex.milliseconds()
    first = (now_ms // day - days) * day
    # older pages leave out the candle at `since` itself, so start early and overlap the pages
    since, rows = first - 2 * day, []
    while since < now_ms:
        batch = ex.fetch_ohlcv(symbol, timeframe="1d", since=since, limit=90)
        if not batch:
            break
        rows += batch
        if batch[-1][0] >= now_ms // day * day:
            break
        since = max(batch[-1][0] - day, since + day)
    df = pd.DataFrame(rows, columns=["ts", "open", "high", "low", "close", "volume"])
    df = df.drop_duplicates("ts").sort_values("ts")
    df = df[(df["ts"] >= first) & (df["ts"] + day <= now_ms)].reset_index(drop=True)
    df["ts"] = pd.to_datetime(df["ts"], unit="ms", utc=True)
    return df


class Broker:
    """Uniform open/close/equity interface over paper or real Bitget accounts.
    Positions themselves (entry, stop, side) are tracked by the risk state in main.py."""

    def __init__(self, ex, mode: str, starting_cash: float, fee_pct: float, state_dir: Path,
                 futures: bool = False):
        self.ex, self.mode, self.fee, self.futures = ex, mode, fee_pct / 100, futures
        self.paper_file = state_dir / "paper_account.json"
        self._prepared: set[str] = set()
        if mode == "paper":
            self.acct = (json.loads(self.paper_file.read_text()) if self.paper_file.exists()
                         else {"USDT": starting_cash})

    # ---- helpers -------------------------------------------------------
    def market(self, symbol: str) -> str:
        return f"{symbol}:USDT" if self.futures and ":" not in symbol else symbol

    def _save(self):
        if self.mode == "paper":
            self.paper_file.write_text(json.dumps(self.acct, indent=2))

    def _prepare(self, sym: str):
        """1x leverage, isolated margin, one-way mode. Done once per symbol."""
        if not self.futures or sym in self._prepared:
            return
        for call in (lambda: self.ex.set_position_mode(False, sym),
                     lambda: self.ex.set_margin_mode("isolated", sym),
                     lambda: self.ex.set_leverage(1, sym)):
            try:
                call()
            except ccxt.BaseError:
                pass  # already set, or not allowed while a position is open
        self._prepared.add(sym)

    # ---- account -------------------------------------------------------
    def cash(self) -> float:
        if self.mode == "paper":
            return self.acct.get("USDT", 0.0)
        bal = self.ex.fetch_balance({"type": "swap"} if self.futures else {})
        return float(bal["free"].get("USDT", 0.0))

    def equity(self, prices: dict, positions: dict) -> float:
        """positions: symbol -> dict(side, qty, entry) from the risk state."""
        if self.mode == "paper":
            total = self.acct.get("USDT", 0.0)
            for sym, p in positions.items():
                px = prices[sym]
                total += p["qty"] * px if p["side"] == "long" else p["qty"] * (2 * p["entry"] - px)
            return total
        if self.futures:
            return float(self.ex.fetch_balance({"type": "swap"})["total"].get("USDT", 0.0))
        bal = self.ex.fetch_balance()["total"]
        total = float(bal.get("USDT", 0.0))
        for sym, px in prices.items():
            total += float(bal.get(sym.split("/")[0], 0.0)) * px
        return total

    def charge(self, amount: float) -> None:
        """Paper only: deduct a cost such as funding. The exchange does this itself otherwise."""
        if self.mode == "paper":
            self.acct["USDT"] -= amount
            self._save()

    # ---- orders --------------------------------------------------------
    def open(self, symbol: str, side: str, qty: float, price: float) -> float:
        """Open a long or short. Returns filled quantity."""
        if self.mode == "paper":
            notional = qty * price
            self.acct["USDT"] -= notional * (1 + self.fee) if side == "long" else notional * (1 + self.fee)
            self._save()
            return qty
        m = self.market(symbol)
        if side == "short" and not self.futures:
            raise RuntimeError("shorts need futures (allow_short: true)")
        self._prepare(m)
        qty = float(self.ex.amount_to_precision(m, qty))
        params = {} if self.futures else {"createMarketBuyOrderRequiresPrice": False}
        if not self.futures:
            params["cost"] = qty * price
        order = self.ex.create_order(m, "market", "buy" if side == "long" else "sell", qty, price, params)
        return float(order.get("filled") or qty)

    def close(self, symbol: str, side: str, qty: float, price: float, entry: float) -> None:
        if self.mode == "paper":
            if side == "long":
                self.acct["USDT"] += qty * price * (1 - self.fee)
            else:  # return margin plus profit/loss of the short
                self.acct["USDT"] += qty * entry + qty * (entry - price) - qty * price * self.fee
            self._save()
            return
        m = self.market(symbol)
        qty = float(self.ex.amount_to_precision(m, qty))
        params = {"reduceOnly": True} if self.futures else {}
        self.ex.create_order(m, "market", "sell" if side == "long" else "buy", qty, None, params)

    # ---- exchange-side protection (demo/live futures) -------------------
    def has_position(self, symbol: str) -> bool:
        """True if the exchange still shows an open position (or coin balance) for symbol."""
        if self.mode == "paper":
            return True
        m = self.market(symbol)
        try:
            if self.futures:
                return any(abs(float(p.get("contracts") or 0)) > 0
                           for p in self.ex.fetch_positions([m]))
            base = symbol.split("/")[0]
            return float(self.ex.fetch_balance()["total"].get(base, 0.0)) > 0
        except ccxt.BaseError:
            return True  # unsure: assume still open rather than forget a position

    def update_stop(self, symbol: str, side: str, qty: float, stop: float) -> None:
        """Keep one reduce-only stop-loss order on the exchange at the bot's current stop, so
        the position is protected between hourly runs. Futures only; failures are logged."""
        if self.mode == "paper" or not self.futures:
            return
        import logging
        log = logging.getLogger("bot")
        m = self.market(symbol)
        try:
            stop = float(self.ex.price_to_precision(m, stop))
            existing = self.ex.fetch_open_orders(m, params={"trigger": True})
            for o in existing:
                if abs(float(o.get("triggerPrice") or o.get("stopPrice") or 0) - stop) < 1e-12:
                    return  # already in place
            for o in existing:
                self.ex.cancel_order(o["id"], m, params={"trigger": True})
            qty = float(self.ex.amount_to_precision(m, qty))
            self.ex.create_order(m, "market", "sell" if side == "long" else "buy", qty, None,
                                 {"stopLossPrice": stop, "reduceOnly": True})
            log.info("exchange stop for %s set at %s", symbol, stop)
        except ccxt.BaseError as e:
            log.warning("could not set exchange stop for %s: %s", symbol, e)
