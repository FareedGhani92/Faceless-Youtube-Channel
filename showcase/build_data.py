"""Refresh the numbers baked into showcase/index.html.

Run from anywhere:  python3 showcase/build_data.py
Reads the main project's data/ and output/ folders (never credentials) and
writes a public-safe JSON block into index.html: channel totals, results by
topic, top and recent Shorts, a saved Trend Radar snapshot and a saved Title
Lab example (shown when the live /api functions are not available).
"""
import glob
import importlib.util
import json
import re
import statistics as st
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
DATA = ROOT / "data"

LABELS = {
    "football": "Football history", "sports_facts": "Sports records",
    "spiderman": "Spider-Man lore", "wildlife": "Wildlife", "space_science": "Space",
    "unsolved_mysteries": "Unsolved mysteries", "strange_history": "Strange history",
    "history_stories": "World history", "ai_tech_stories": "AI & tech",
    "gta6": "GTA 6", "business_cases": "Business cases", "comics_lore": "Comics lore",
}
CHANNEL = {"name": "FACT-FACTORY", "handle": "@FACT-FACTORY-j2d",
           "url": "https://www.youtube.com/@FACT-FACTORY-j2d"}
AUTHOR = {"name": "", "link": ""}   # optional: your name and GitHub/LinkedIn URL


def _clean(title: str) -> str:
    return re.sub(r"\s*#\w+", "", title).strip()


def _title_lab_sample() -> dict:
    """Latest real Title Lab result from a produced Short, else a computed one."""
    for path in sorted(glob.glob(str(ROOT / "output" / "*.json")), reverse=True):
        try:
            meta = json.loads(Path(path).read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        lab = meta.get("title_lab")
        if lab and lab.get("candidates"):
            return {"subject": meta.get("source_title", ""), "searches": lab.get("searches", []),
                    "previous": lab["previous"], "previous_score": lab["previous_score"],
                    "chosen": lab["title"], "chosen_score": lab["score"],
                    "candidates": lab["candidates"][:6], "real": True}
    spec = importlib.util.spec_from_file_location("tl", HERE / "api" / "title_lab.py")
    tl = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tl)
    subject = "Greenland shark lifespan"
    drafts = ["Greenland Shark", "Why the Greenland Shark Can Live Over 400 Years",
              "THE OLDEST ANIMAL ALIVE!!!", "How Old Is the Oldest Greenland Shark?"]
    scored = sorted((tl.score(t, subject, []) for t in drafts), key=lambda s: -s["score"])
    return {"subject": subject, "searches": [], "previous": drafts[0],
            "previous_score": next(s["score"] for s in scored if s["title"] == drafts[0]),
            "chosen": scored[0]["title"], "chosen_score": scored[0]["score"],
            "candidates": [{"title": s["title"], "score": s["score"]} for s in scored],
            "real": False}


def build() -> dict:
    snap = json.loads((DATA / "stats_snapshot.json").read_text(encoding="utf-8"))
    vids = snap["videos"]
    by = defaultdict(list)
    for v in vids:
        by[v.get("niche") or "other"].append(v["views"])
    niches = sorted(({"key": k, "label": LABELS.get(k, k.replace("_", " ").title()),
                      "count": len(l), "median": round(st.median(l)), "total": sum(l)}
                     for k, l in by.items() if len(l) >= 10), key=lambda n: -n["median"])
    pick = lambda v: {"id": v["id"], "title": _clean(v["title"]), "views": v["views"],
                      "niche": LABELS.get(v.get("niche"), v.get("niche") or ""),
                      "published": v["published"][:10]}
    trends = []
    tpath = DATA / "trends_latest.json"
    if tpath.exists():
        t = json.loads(tpath.read_text(encoding="utf-8"))
        trends = {"fetched": t.get("fetched", ""),
                  "items": [{"title": i["title"], "source": i.get("source", "")}
                            for i in t.get("items", [])[:16]]}
    return {
        "channel": CHANNEL, "author": AUTHOR,
        "totals": {"shorts": len(vids), "views": sum(v["views"] for v in vids),
                   "likes": sum(v.get("likes", 0) for v in vids),
                   "since": min(v["published"] for v in vids)[:10],
                   "snapshot": snap.get("taken", "")[:10]},
        "niches": niches,
        "top": [pick(v) for v in sorted(vids, key=lambda v: -v["views"])[:8]],
        "recent": [pick(v) for v in sorted(vids, key=lambda v: v["published"], reverse=True)[:6]],
        "trends": trends,
        "title_lab": _title_lab_sample(),
    }


def main():
    data = build()
    page = HERE / "index.html"
    html = page.read_text(encoding="utf-8")
    block = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    new, n = re.subn(r'(<script id="site-data" type="application/json">)(.*?)(</script>)',
                     lambda m: m.group(1) + block + m.group(3), html, flags=re.S)
    if n != 1:
        raise SystemExit("site-data block not found in index.html")
    page.write_text(new, encoding="utf-8")
    t = data["totals"]
    print(f"index.html updated: {t['shorts']} Shorts, {t['views']:,} views (snapshot {t['snapshot']})")


if __name__ == "__main__":
    main()
