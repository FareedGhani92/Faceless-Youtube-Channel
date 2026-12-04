"""GET /api/trends — live Trend Radar (Vercel Python serverless function).

Merges what people are searching for right now: Google Trends daily RSS for
Pakistan and the US, plus yesterday's most-read English Wikipedia articles.
Keyless, standard library only. Same sources the FACT-FACTORY pipeline uses
to tie Shorts to live interest (src/trends.py in the main project).
"""
import json
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler

UA = {"User-Agent": "fact-factory-showcase/1.0 (portfolio demo)"}
HT = {"ht": "https://trends.google.com/trending/rss"}
WIKI_SKIP = ("Main_Page", "Special:", "Wikipedia:", "Portal:", "File:",
             "Deaths_in_", "List_of_")


def _get(url: str, timeout: float = 8) -> bytes:
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def google_trends(geo: str, limit: int = 12) -> list:
    root = ET.fromstring(_get(f"https://trends.google.com/trending/rss?geo={geo}"))
    out = []
    for item in root.iter("item"):
        title = (item.findtext("title") or "").strip()
        if not title:
            continue
        news = item.find("ht:news_item", HT)
        out.append({
            "title": title,
            "traffic": (item.findtext("ht:approx_traffic", namespaces=HT) or "").strip(),
            "headline": ((news.findtext("ht:news_item_title", namespaces=HT) or "")
                         if news is not None else "").strip(),
        })
    return out[:limit]


def wikipedia_most_read(limit: int = 12) -> list:
    day = datetime.now(timezone.utc) - timedelta(days=1)
    d = json.loads(_get("https://en.wikipedia.org/api/rest_v1/feed/featured/"
                        f"{day:%Y/%m/%d}"))
    out = []
    for a in d.get("mostread", {}).get("articles", []):
        if a.get("title", "").startswith(WIKI_SKIP):
            continue
        out.append({"title": a.get("normalizedtitle") or a["title"].replace("_", " "),
                    "views": a.get("views", 0),
                    "headline": a.get("description", "")})
    return out[:limit]


def collect() -> dict:
    jobs = {"google_pk": lambda: google_trends("PK"),
            "google_us": lambda: google_trends("US"),
            "wikipedia": wikipedia_most_read}
    sources, errors = {}, {}

    def run(item):
        key, fn = item
        try:
            return key, fn(), None
        except Exception as e:  # noqa: BLE001 - one dead source must not sink the rest
            return key, [], str(e)[:160]

    with ThreadPoolExecutor(max_workers=3) as ex:
        for key, items, err in ex.map(run, jobs.items()):
            sources[key] = items
            if err:
                errors[key] = err
    return {"fetched": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "sources": sources, "errors": errors}


class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        body = json.dumps(collect(), ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "s-maxage=900, stale-while-revalidate=3600")
        self.end_headers()
        self.wfile.write(body)
