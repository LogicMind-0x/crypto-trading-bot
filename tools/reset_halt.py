"""Clear the drawdown halt after a human has reviewed it. Resets peak equity to current equity.
Usage: python -m tools.reset_halt"""
import json
from pathlib import Path

f = Path(__file__).resolve().parent.parent / "state" / "risk_state.json"
s = json.loads(f.read_text())
print("was halted:", s.get("halted"), s.get("halt_reason"))
s["halted"], s["halt_reason"], s["peak_equity"] = False, "", s.get("day_start_equity") or s["peak_equity"]
f.write_text(json.dumps(s, indent=2))
print("halt cleared; bot resumes on its next cycle")
