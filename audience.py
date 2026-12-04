#!/usr/bin/env python3
"""Where your viewers actually are: country, device, traffic source.

Uses the YouTube Analytics API, which is separate from the Data API — it needs
the yt-analytics.readonly scope. If you get a 403, run `python authorize.py`
once to re-consent with the wider scope list.

  python audience.py               # last 90 days
  python audience.py --days 28
"""
from __future__ import annotations

import argparse
from datetime import date, timedelta

# ISO-3166 alpha-2 -> readable name for the countries most likely to show up.
_NAMES = {
    "PK": "Pakistan", "IN": "India", "US": "United States", "GB": "United Kingdom",
    "CA": "Canada", "AU": "Australia", "DE": "Germany", "FR": "France",
    "BR": "Brazil", "ID": "Indonesia", "PH": "Philippines", "BD": "Bangladesh",
    "NG": "Nigeria", "EG": "Egypt", "SA": "Saudi Arabia", "AE": "UAE",
    "MX": "Mexico", "ES": "Spain", "IT": "Italy", "TR": "Turkey",
    "RU": "Russia", "JP": "Japan", "KR": "South Korea", "VN": "Vietnam",
    "TH": "Thailand", "MY": "Malaysia", "ZA": "South Africa", "NL": "Netherlands",
    "PL": "Poland", "AR": "Argentina", "CO": "Colombia", "PE": "Peru",
}


def _service():
    """YouTube Analytics client, reusing the stored OAuth token."""
    from googleapiclient.discovery import build
    from src.youtube_upload import get_service  # ensures/refreshes credentials

    get_service()  # validates + refreshes the token file
    from google.oauth2.credentials import Credentials
    from src import config
    creds = Credentials.from_authorized_user_file(str(config.TOKEN_FILE))
    return build("youtubeAnalytics", "v2", credentials=creds)


def _report(svc, start: str, end: str, dimension: str, sort: str,
            metrics: str = "views,estimatedMinutesWatched", limit: int = 15):
    return svc.reports().query(
        ids="channel==MINE", startDate=start, endDate=end,
        metrics=metrics, dimensions=dimension, sort=sort,
        maxResults=limit,
    ).execute()


def _table(title: str, rows: list, label_fn, total_views: int) -> None:
    print(f"\n=== {title} ===")
    if not rows:
        print("  (no data yet — needs a few days of views)")
        return
    print(f"  {'':22} {'views':>8} {'share':>7} {'watch min':>10}")
    for r in rows:
        views = int(r[1])
        share = (views / total_views * 100) if total_views else 0
        mins = int(r[2]) if len(r) > 2 else 0
        print(f"  {label_fn(r[0])[:22]:22} {views:>8} {share:>6.1f}% {mins:>10}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=90)
    args = ap.parse_args()

    end = date.today()
    start = end - timedelta(days=args.days)
    s, e = start.isoformat(), end.isoformat()

    try:
        svc = _service()
        geo = _report(svc, s, e, "country", "-views")
    except Exception as ex:  # noqa: BLE001
        msg = str(ex)
        if "accessNotConfigured" in msg or "SERVICE_DISABLED" in msg:
            print("YouTube Analytics API is disabled in your Google Cloud project.\n"
                  "Enable it in Google Cloud Console -> APIs & Services -> Library "
                  "-> YouTube Analytics API, then retry. No reauthorization needed.")
            return
        if "insufficient" in msg.lower() or "scope" in msg.lower():
            print("Analytics access denied — your token predates the "
                  "yt-analytics.readonly scope.\n"
                  "Run once:  python authorize.py\n"
                  "(Meanwhile: YouTube Studio -> Analytics -> Audience -> "
                  "Top geographies)")
            return
        raise

    rows = geo.get("rows", []) or []
    total = sum(int(r[1]) for r in rows)
    print(f"\nAudience report — {s} to {e}   (total views: {total:,})")

    _table("TOP COUNTRIES", rows, lambda c: f"{_NAMES.get(c, c)} ({c})", total)

    for dim, title, fmt in [
        ("deviceType", "DEVICE", lambda x: str(x).title()),
        ("insightTrafficSourceType", "TRAFFIC SOURCE", lambda x: str(x).replace("_", " ").title()),
    ]:
        try:
            rep = _report(svc, s, e, dim, "-views", limit=10)
            rrows = rep.get("rows", []) or []
            _table(title, rrows, fmt, sum(int(r[1]) for r in rrows))
        except Exception:  # noqa: BLE001 - secondary reports are best-effort
            pass

    if rows:
        top, tv = rows[0][0], int(rows[0][1])
        print(f"\nBiggest audience: {_NAMES.get(top, top)} "
              f"({tv/total*100:.0f}% of views)" if total else "")


if __name__ == "__main__":
    main()
