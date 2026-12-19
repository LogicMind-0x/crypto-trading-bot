"""Position sizing and account-level safety rails."""
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone


@dataclass
class Position:
    symbol: str
    qty: float
    entry: float
    stop: float
    take_profit: float
    highest: float
    opened_at: str
    reason: str


@dataclass
class RiskState:
    peak_equity: float
    day: str = ""
    day_start_equity: float = 0.0
    halted: bool = False          # max drawdown hit: needs human review
    halt_reason: str = ""
    positions: dict = field(default_factory=dict)  # symbol -> Position as dict

    def to_dict(self):
        return asdict(self)


class RiskManager:
    def __init__(self, cfg: dict, strat_cfg: dict, state: RiskState):
        self.cfg, self.s, self.state = cfg, strat_cfg, state

    # ---- account level -------------------------------------------------
    def update_equity(self, equity: float, now: datetime | None = None) -> None:
        today = (now or datetime.now(timezone.utc)).strftime("%Y-%m-%d")
        if self.state.day != today:
            self.state.day, self.state.day_start_equity = today, equity
        self.state.peak_equity = max(self.state.peak_equity, equity)
        dd = (self.state.peak_equity - equity) / self.state.peak_equity * 100
        if dd >= self.cfg["max_drawdown_pct"] and not self.state.halted:
            self.state.halted = True
            self.state.halt_reason = f"max drawdown {dd:.1f}% reached"

    def can_open_new(self, equity: float) -> tuple[bool, str]:
        if self.state.halted:
            return False, f"HALTED: {self.state.halt_reason}"
        if self.state.day_start_equity:
            day_loss = (self.state.day_start_equity - equity) / self.state.day_start_equity * 100
            if day_loss >= self.cfg["daily_loss_limit_pct"]:
                return False, f"daily loss limit hit ({day_loss:.1f}%)"
        if len(self.state.positions) >= self.cfg["max_open_positions"]:
            return False, "max open positions"
        return True, "ok"

    # ---- trade level ---------------------------------------------------
    def size_position(self, equity: float, cash: float, price: float, atr: float) -> float:
        stop_dist = atr * self.s["stop_atr_mult"]
        if stop_dist <= 0 or price <= 0:
            return 0.0
        risk_amt = equity * self.cfg["risk_per_trade_pct"] / 100
        qty = risk_amt / stop_dist
        max_notional = min(equity * self.cfg["max_position_pct"] / 100, cash * 0.98)
        return max(0.0, min(qty, max_notional / price))

    def new_position(self, symbol, qty, price, atr, reason, now: datetime | None = None) -> Position:
        return Position(
            symbol=symbol, qty=qty, entry=price,
            stop=price - atr * self.s["stop_atr_mult"],
            take_profit=price + atr * self.s["take_profit_atr_mult"],
            highest=price,
            opened_at=(now or datetime.now(timezone.utc)).isoformat(),
            reason=reason,
        )

    def check_exit(self, pos: Position, high: float, low: float, close: float, atr: float):
        """Return (exit_reason, exit_price) or (None, None). Updates trailing stop."""
        if low <= pos.stop:
            return "stop-loss", pos.stop
        if high >= pos.take_profit:
            return "take-profit", pos.take_profit
        pos.highest = max(pos.highest, high)
        if pos.highest > pos.entry + atr:  # in profit by 1 ATR: start trailing
            pos.stop = max(pos.stop, pos.highest - atr * self.s["trail_atr_mult"], pos.entry)
        return None, None
