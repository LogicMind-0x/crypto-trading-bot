"""Write the news assessment the bot reads on its next pass.
Usage:
  python -m tools.write_news --bias -1 --event-risk normal \
      --summary "one-paragraph summary" --headline "Fed holds rates (Reuters, url)" --headline "..."
"""
import argparse
import json
import os
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

ap = argparse.ArgumentParser()
ap.add_argument("--bias", type=int, required=True, choices=[-2, -1, 0, 1, 2])
ap.add_argument("--event-risk", default="normal", choices=["normal", "high"])
ap.add_argument("--summary", required=True)
ap.add_argument("--headline", action="append", default=[])
a = ap.parse_args()

data = Path(os.getenv("BOT_DATA_DIR", ROOT))
(data / "state").mkdir(parents=True, exist_ok=True)
n = {"generated_at": datetime.now(timezone.utc).isoformat(), "bias": a.bias,
     "event_risk": a.event_risk, "summary": a.summary, "headlines": a.headline}
(data / "state" / "news.json").write_text(json.dumps(n, indent=2))
with (data / "logs").joinpath("news_log.jsonl").open("a") if (data / "logs").mkdir(exist_ok=True) is None else None as fh:
    fh.write(json.dumps(n) + "\n")
print(json.dumps(n, indent=2))
