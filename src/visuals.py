"""Fetch B-roll visuals for each narration segment.

Source chain (config.yaml -> visuals.sources):
    pexels       : real stock VIDEO footage (free key)      -> best quality
    pixabay      : real stock VIDEO footage (free key)      -> backup
    nasa         : NASA Image Library, public domain (keyless; space keywords only)
    openverse    : real Creative Commons photos (keyless; credited in description)
    pollinations : keyless AI-generated IMAGES              -> always-available fallback
NASA + Openverse were ported from YAAS (MIT, raunakpatil/youtube-agentic-ai-studio).
Each result carries a `credit` dict that the description turns into attribution.
Anything that fails falls through to the next source. A gradient placeholder is
generated as an absolute last resort so assembly never crashes.
"""
from __future__ import annotations

import random
import re
import urllib.parse
from pathlib import Path

import requests

from . import config

TIMEOUT = 60
_HEADERS = {"User-Agent": "faceless-youtube/0.1"}


def _download(url: str, dest: Path, headers: dict | None = None) -> bool:
    try:
        with requests.get(url, stream=True, timeout=TIMEOUT,
                          headers={**_HEADERS, **(headers or {})}) as r:
            r.raise_for_status()
            with open(dest, "wb") as f:
                for chunk in r.iter_content(chunk_size=1 << 16):
                    f.write(chunk)
        return dest.exists() and dest.stat().st_size > 2048
    except Exception as e:  # noqa: BLE001
        print(f"[visuals] download failed {url[:60]}...: {e}")
        return False


# --------------------------------------------------------------------------
# Sources
# --------------------------------------------------------------------------
def _pexels(keyword: str, dest_base: Path) -> dict | None:
    key = config.env("PEXELS_API_KEY")
    if not key:
        return None
    w, h = _resolution()
    orientation = "portrait" if h > w else "landscape"
    r = requests.get(
        "https://api.pexels.com/videos/search",
        headers={"Authorization": key},
        params={"query": keyword, "per_page": 8, "orientation": orientation},
        timeout=TIMEOUT,
    )
    r.raise_for_status()
    videos = r.json().get("videos", [])
    if not videos:
        return None
    video = random.choice(videos[: min(5, len(videos))])
    # pick the largest file width <= 1920 (else the smallest available)
    files = sorted(video.get("video_files", []), key=lambda f: f.get("width") or 0)
    hd = [f for f in files if (f.get("width") or 0) <= 1920 and f.get("link")]
    chosen = (hd[-1] if hd else (files[0] if files else None))
    if not chosen:
        return None
    dest = dest_base.with_suffix(".mp4")
    if _download(chosen["link"], dest):
        return {"type": "video", "path": dest,
                "credit": {"source": "Pexels",
                           "author": (video.get("user") or {}).get("name", ""),
                           "link": video.get("url", "")}}
    return None


def _pixabay(keyword: str, dest_base: Path) -> dict | None:
    key = config.env("PIXABAY_API_KEY")
    if not key:
        return None
    r = requests.get(
        "https://pixabay.com/api/videos/",
        params={"key": key, "q": keyword, "per_page": 8},
        timeout=TIMEOUT,
    )
    r.raise_for_status()
    hits = r.json().get("hits", [])
    if not hits:
        return None
    hit = random.choice(hits[: min(5, len(hits))])
    streams = hit.get("videos", {})
    url = (streams.get("large") or streams.get("medium") or {}).get("url")
    if not url:
        return None
    dest = dest_base.with_suffix(".mp4")
    if _download(url, dest):
        return {"type": "video", "path": dest,
                "credit": {"source": "Pixabay", "author": hit.get("user", ""),
                           "link": hit.get("pageURL", "")}}
    return None


def _pollinations(keyword: str, dest_base: Path, prompt_suffix: str = "") -> dict | None:
    w, h = _resolution()
    text = f"{keyword}{prompt_suffix or ', high quality photo, cinematic'}"
    prompt = urllib.parse.quote(text)
    seed = random.randint(1, 10_000_000)
    url = (f"https://image.pollinations.ai/prompt/{prompt}"
           f"?width={w}&height={h}&nologo=true&seed={seed}")
    dest = dest_base.with_suffix(".jpg")
    if _download(url, dest):
        _strip_pollinations_logo(dest)
        return {"type": "image", "path": dest,
                "credit": {"source": "Pollinations AI", "author": "AI-generated",
                           "link": "https://pollinations.ai"}}
    return None


def _strip_pollinations_logo(path: Path) -> None:
    """Pollinations' free tier can stamp a logo bottom-right even with
    nologo=true; crop that strip off (YAAS fix)."""
    try:
        from PIL import Image
        with Image.open(path) as im:
            w, h = im.size
            cropped = im.convert("RGB").crop((0, 0, w, int(h * 0.94)))
        cropped.save(path, "JPEG", quality=94)
    except Exception as e:  # noqa: BLE001
        print(f"[visuals] could not clean AI image: {e}")


_SPACE_WORDS = re.compile(
    r"\b(space|galax|star|planet|nebula|black hole|moon|mars|jupiter|saturn|"
    r"venus|mercury|neptune|uranus|pluto|astronaut|rocket|cosm|universe|orbit|"
    r"solar|sun\b|telescope|nasa|comet|asteroid|meteor|supernova|eclipse|"
    r"satellite|hubble|webb|apollo|iss\b|space station|exoplanet)", re.I)


def _image_ok(dest: Path, min_side: int = 700) -> bool:
    try:
        from PIL import Image
        with Image.open(dest) as im:
            return min(im.size) >= min_side
    except Exception:  # noqa: BLE001
        return False


def _nasa(keyword: str, dest_base: Path) -> dict | None:
    if not _SPACE_WORDS.search(keyword):
        return None          # superb for space, useless for anything else
    r = requests.get("https://images-api.nasa.gov/search",
                     params={"q": keyword, "media_type": "image", "page_size": 20},
                     timeout=TIMEOUT, headers=_HEADERS)
    r.raise_for_status()
    items = [i for i in r.json().get("collection", {}).get("items", []) if i.get("links")][:8]
    random.shuffle(items)
    dest = dest_base.with_suffix(".jpg")
    for item in items[:3]:
        href = item["links"][0].get("href", "")
        data = (item.get("data") or [{}])[0]
        for url in (re.sub(r"~(thumb|small|medium)\.", "~large.", href), href):
            if url and _download(url, dest) and _image_ok(dest, 500):
                return {"type": "image", "path": dest,
                        "credit": {"source": "NASA", "author": data.get("center") or "NASA",
                                   "license": "Public domain",
                                   "link": "https://images.nasa.gov/details/"
                                           + data.get("nasa_id", "")}}
    return None


def _openverse(keyword: str, dest_base: Path) -> dict | None:
    w, h = _resolution()
    r = requests.get("https://api.openverse.org/v1/images/", params={
        "q": keyword, "page_size": 20, "license_type": "commercial,modification",
        "aspect_ratio": "tall" if h > w else "wide", "size": "large",
        "mature": "false", "extension": "jpg,png"}, timeout=TIMEOUT, headers=_HEADERS)
    r.raise_for_status()
    results = [x for x in r.json().get("results", []) if x.get("url")][:8]
    random.shuffle(results)
    dest = dest_base.with_suffix(".jpg")
    for x in results[:3]:
        if _download(x["url"], dest) and _image_ok(dest):
            lic = f"CC {(x.get('license') or '').upper()} {x.get('license_version') or ''}"
            return {"type": "image", "path": dest,
                    "credit": {"source": "Openverse",
                               "author": x.get("creator") or "Unknown",
                               "title": x.get("title") or "",
                               "license": lic.strip(),
                               "link": x.get("foreign_landing_url") or x["url"]}}
    return None


_SOURCES = {"pexels": _pexels, "pixabay": _pixabay, "nasa": _nasa,
            "openverse": _openverse, "pollinations": _pollinations}


# --------------------------------------------------------------------------
# Fallback placeholder
# --------------------------------------------------------------------------
def _placeholder(keyword: str, dest_base: Path) -> dict:
    from PIL import Image, ImageDraw
    w, h = _resolution()
    img = Image.new("RGB", (w, h))
    draw = ImageDraw.Draw(img)
    # simple vertical gradient
    top = (random.randint(10, 40), random.randint(10, 40), random.randint(40, 90))
    bot = (random.randint(0, 20), random.randint(0, 20), random.randint(10, 40))
    for y in range(h):
        t = y / h
        draw.line([(0, y), (w, y)], fill=(
            int(top[0] + (bot[0] - top[0]) * t),
            int(top[1] + (bot[1] - top[1]) * t),
            int(top[2] + (bot[2] - top[2]) * t),
        ))
    dest = dest_base.with_suffix(".jpg")
    img.save(dest, quality=88)
    return {"type": "image", "path": dest, "placeholder": True}


def _resolution() -> tuple[int, int]:
    res = str(config.get("video.resolution", "1920x1080"))
    w, h = res.lower().split("x")
    return int(w), int(h)


# --------------------------------------------------------------------------
# Public API
# --------------------------------------------------------------------------
def fetch_visual(keyword: str, dest_base: Path, sources: list[str] | None = None,
                 prompt_suffix: str = "") -> dict:
    """Return {'type': 'video'|'image', 'path': Path} for a keyword.

    `sources` overrides the source order (e.g. the sketch style uses only
    pollinations). `prompt_suffix` styles AI-generated images.
    """
    order = sources or config.get("visuals.sources", ["pexels", "pixabay", "pollinations"])
    for name in order:
        try:
            if name == "pollinations":
                result = _pollinations(keyword, dest_base, prompt_suffix)
            else:
                fn = _SOURCES.get(name)
                result = fn(keyword, dest_base) if fn else None
            if result:
                print(f"[visuals] '{keyword}' -> {name} ({result['type']})")
                return result
        except Exception as e:  # noqa: BLE001
            print(f"[visuals] {name} error for '{keyword}': {e}")
    print(f"[visuals] '{keyword}' -> placeholder")
    return _placeholder(keyword, dest_base)


def fetch_all(keywords: list[str], work_dir: Path, sources: list[str] | None = None,
              prompt_suffix: str = "") -> list[dict]:
    work_dir.mkdir(parents=True, exist_ok=True)
    from concurrent.futures import ThreadPoolExecutor

    def fetch_indexed(item):
        i, kw = item
        base = work_dir / f"clip_{i:02d}"
        return fetch_visual(kw, base, sources=sources, prompt_suffix=prompt_suffix)

    # Downloads are independent; map preserves narration order.
    with ThreadPoolExecutor(max_workers=4) as executor:
        return list(executor.map(fetch_indexed, enumerate(keywords)))
