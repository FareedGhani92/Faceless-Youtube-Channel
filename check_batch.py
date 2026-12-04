"""Post-batch report — summarizes the day's autopilot run.

Scans today's produced videos and reports each one's title, style, and live
YouTube link (or flags anything that didn't upload). Writes a report file and
pops it open so you get an at-a-glance confirmation after the 6 PM batch.

Run manually anytime:  python check_batch.py
"""
import glob
import json
import os
import sys
from datetime import datetime

from src import config  # noqa: F401  (forces UTF-8 stdout on Windows)

ROOT = os.path.dirname(os.path.abspath(__file__))
today = datetime.now().strftime("%Y%m%d")
expected = 3
try:
    import yaml
    with open(os.path.join(ROOT, "config.yaml"), encoding="utf-8") as f:
        expected = int((yaml.safe_load(f) or {}).get("schedule", {}).get("videos_per_day", 3))
except Exception:
    pass

rows = []
for fp in sorted(glob.glob(os.path.join(ROOT, "output", "*.json"))):
    try:
        d = json.load(open(fp, encoding="utf-8"))
    except Exception:
        continue
    if str(d.get("created", "")).startswith(today):
        rows.append(d)

uploaded = [r for r in rows if r.get("url")]
lines = [
    f"=========================================",
    f"  FACELESS YOUTUBE — batch report {today}",
    f"  {datetime.now().strftime('%Y-%m-%d %H:%M')} (PKT)",
    f"=========================================",
    f"Produced today : {len(rows)}",
    f"Uploaded LIVE  : {len(uploaded)} / {expected} expected",
    "",
]
if not rows:
    lines.append("No videos produced today yet. (Did the 6 PM task run? Was the PC on?)")
for r in rows:
    status = r.get("url") or ">>> NOT UPLOADED (local only / upload failed)"
    lines.append(f"[{r.get('style','?'):7}] {r.get('title','(untitled)')}")
    lines.append(f"          hook: {r.get('hook','')}")
    lines.append(f"          {status}")
    lines.append("")

if len(uploaded) < expected:
    lines.append(f"WARNING: only {len(uploaded)}/{expected} uploaded. "
                 f"Check logs/run.log for errors, and that the PC stayed on + logged in.")
else:
    lines.append("All expected videos uploaded successfully. ✅")

report = "\n".join(lines)
print(report)

report_path = os.path.join(ROOT, "logs", f"batch_report_{today}.txt")
os.makedirs(os.path.dirname(report_path), exist_ok=True)
with open(report_path, "w", encoding="utf-8") as f:
    f.write(report)

# Pop the report open (best-effort; works when run in the desktop session).
if "--open" in sys.argv:
    try:
        os.startfile(report_path)  # type: ignore[attr-defined]
    except Exception:
        pass
