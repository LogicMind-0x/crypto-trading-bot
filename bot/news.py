"""Global news factor.

Each hourly run, Claude reads the important global news (central banks, inflation data,
regulation, ETF flows, exchange hacks, geopolitics, big crypto-specific events) and writes
<data>/state/news.json with tools/write_news.py. The bot reads it here:

- bias  -2..+2  (strongly bearish .. strongly bullish for crypto)
    bias <= -1  -> no NEW longs      bias >= +1 -> no NEW shorts
- event_risk "high" (e.g. Fed decision or CPI within ~2h, major hack in progress)
    -> no new entries at all; open positions keep their stops
A missing or stale file (older than max_age_hours) counts as neutral, so the bot never
depends on news to function.
"""
import json
from datetime import datetime, timezone
from pathlib import Path

NEUTRAL = {"bias": 0, "event_risk": "normal", "summary": "no fresh news assessment"}


def load_news(state_dir: Path, max_age_hours: float = 2.0) -> dict:
    f = state_dir / "news.json"
    if not f.exists():
        return dict(NEUTRAL)
    try:
        n = json.loads(f.read_text())
        age = datetime.now(timezone.utc) - datetime.fromisoformat(n["generated_at"])
        if age.total_seconds() > max_age_hours * 3600:
            return dict(NEUTRAL, summary=f"news assessment is stale ({age})")
        n["bias"] = max(-2, min(2, int(n.get("bias", 0))))
        return n
    except (ValueError, KeyError):
        return dict(NEUTRAL, summary="news file unreadable")


def allows(news: dict, side: str) -> tuple[bool, str]:
    if news.get("event_risk") == "high":
        return False, "news: high event risk, no new entries"
    if side == "long" and news["bias"] <= -1:
        return False, "news: bearish bias blocks new longs"
    if side == "short" and news["bias"] >= 1:
        return False, "news: bullish bias blocks new shorts"
    return True, "ok"
