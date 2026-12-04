"""End-to-end orchestration: topic -> script -> voice -> visuals -> captions ->
assembled MP4 -> thumbnail -> (optional) YouTube upload.

`produce_one()` makes a single finished video. `daily.py` calls it N times.
"""
from __future__ import annotations

import json
import random
import re
import shutil
import traceback
from datetime import datetime

from . import assemble, captions, config, thumbnail, topics, tts, visuals


def _resolve_style(name: str | None) -> dict:
    """Resolve a content style (footage / sketch) into effective settings."""
    styles = config.get("content_styles", {}) or {}
    active = styles.get("active", ["footage"]) or ["footage"]
    if not name:
        name = random.choice(active)
    base = styles.get(name, {}) or {}
    return {
        "name": name,
        "visual_sources": base.get("visual_sources",
                                   config.get("visuals.sources", ["pollinations"])),
        "image_prompt_suffix": base.get("image_prompt_suffix", ""),
        "ken_burns": base.get("ken_burns", config.get("visuals.ken_burns", True)),
        "draw_in": base.get("draw_in", False),
        "transitions": base.get("transitions", []),
        "caption_primary": base.get("caption_primary"),
        "caption_outline": base.get("caption_outline"),
    }


def _slug(text: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9]+", "-", text.lower()).strip("-")
    return s[:60] or "video"


def _log(msg: str) -> None:
    line = f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] {msg}"
    print(line, flush=True)
    # Never let a log-file write abort a run. A run.log created by the desktop
    # (Full Disk Access) context is EPERM-un-appendable from a launchd-spawned
    # process; stdout already carries everything, so swallow the failure.
    try:
        with open(config.LOG_DIR / "run.log", "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass


def produce_one(title: str | None = None, niche: str | None = None,
                do_upload: bool | None = None, keep_work: bool = False,
                style: str | None = None, publish_at: str | None = None,
                schedule_day: str | None = None, schedule_slot: int | None = None,
                schedule_batch: str | None = None) -> dict:
    """Produce (and optionally upload) one video. Returns a result dict."""
    if title is None:
        title, niche = topics.next_topic(force_niche=niche)
    niche = niche or "ai_tech_stories"
    if do_upload is None:
        do_upload = bool(config.get("upload.enabled", False))
    style_cfg = _resolve_style(style)

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    slug = f"{stamp}-{style_cfg['name']}-{_slug(title)}"
    work = config.WORK_DIR / slug
    work.mkdir(parents=True, exist_ok=True)
    _log(f"=== PRODUCING [{style_cfg['name']}]: {title!r} (niche={niche}) ===")

    try:
        # 1) Script
        _log("writing script...")
        from . import script_writer
        script = script_writer.write_script(title, niche)
        _rel = _religion_hits(f"{script.get('title','')} {script.get('narration','')}")
        if len(_rel) >= 2:
            raise RuntimeError(
                "religious content detected in the script "
                f"({', '.join(_rel[:4])}) — channel policy excludes religion; "
                "skipping this video.")
        if script.get("is_fallback"):
            # Every LLM provider was down, so the "script" is a content-free
            # placeholder with no facts in it. Publishing that damages the
            # channel far more than skipping a day, so fail loudly instead.
            raise RuntimeError(
                "no usable script (AI reply failed twice or every provider "
                "was down) — refusing to build/publish an empty video. Reason: "
                + str(script.get("fallback_reason", "unknown")))
        from .quality import validate_script
        validate_script(script)
        _log(f"script ok — title: {script['title']!r}, "
             f"{len(script['narration'].split())} words, "
             f"{len(script['visual_keywords'])} visual cues")

        # 1b) Title Lab (YAAS): 6 alternative titles built from real YouTube
        # searches, scored; the best replaces the current title only if it wins.
        if config.get("seo.title_lab", False):
            try:
                from . import seo
                lab = seo.title_lab(script, title)
                if lab["title"] != script["title"]:
                    _log(f"title lab: {script['title']!r} ({lab['previous_score']}) "
                         f"-> {lab['title']!r} ({lab['score']})")
                    script["title"] = lab["title"]
                else:
                    _log(f"title lab kept title (score {lab['score']})")
                script["title_lab"] = lab
            except Exception as e:  # noqa: BLE001
                _log(f"title lab skipped: {e}")

        # 2) Narration
        _log("synthesizing voiceover...")
        narration = tts.synthesize(script["narration"], work / "narration.mp3")
        duration = tts.audio_duration(narration)
        from .quality import validate_duration
        validate_duration(duration)
        _log(f"voiceover ok — {duration:.1f}s")

        # 3) Visuals (style-aware: footage vs sketch)
        _log(f"fetching visuals ({style_cfg['name']})...")
        clips = visuals.fetch_all(
            script["visual_keywords"], work / "media",
            sources=style_cfg["visual_sources"],
            prompt_suffix=style_cfg["image_prompt_suffix"])

        from .quality import validate_visuals
        validate_visuals(clips)
        script["credits"] = [c["credit"] for c in clips if c.get("credit")]

        # 4) Captions (optional, colored per style)
        _log("generating captions...")
        cap_overrides = {}
        if style_cfg.get("caption_primary"):
            cap_overrides["primary_color"] = style_cfg["caption_primary"]
        if style_cfg.get("caption_outline"):
            cap_overrides["outline_color"] = style_cfg["caption_outline"]
        subs = captions.generate(narration, work / "subs.ass",
                                  overrides=cap_overrides, hook=script.get("hook"))

        # 5) Assemble
        _log("assembling video (ffmpeg)...")
        out_mp4 = config.OUTPUT_DIR / f"{slug}.mp4"
        assemble.assemble(narration, clips, duration, subs, out_mp4, work,
                          style=style_cfg)
        _log(f"video ready -> {out_mp4}")

        # 6) Thumbnail
        _log("creating thumbnail...")
        thumb = thumbnail.generate(out_mp4, script["title"],
                                   config.OUTPUT_DIR / f"{slug}.jpg")

        # 7) Metadata sidecar (+ real YouTube search phrases as tags)
        if config.get("trends.seo_autocomplete", False):
            try:
                from . import trends
                extra = config.get("upload.tags_extra", []) or []
                budget = 450 - len(", ".join(extra))
                script["tags"] = trends.seo_tags(script["title"], script["tags"],
                                                 char_budget=max(budget, 0))
            except Exception as e:  # noqa: BLE001
                _log(f"seo tags skipped: {e}")
        description = _build_description(script)
        seo_report = None
        try:
            from . import seo
            seo_report = seo.score(script["title"], description,
                                   list(script["tags"]) + list(config.get("upload.tags_extra", []) or []),
                                   keyword=title)
            _log(f"seo score {seo_report['score']}/100 ({seo_report['grade']})"
                 + (f" — fix: {'; '.join(seo_report['failed'][:3])}" if seo_report["failed"] else ""))
        except Exception as e:  # noqa: BLE001
            _log(f"seo score skipped: {e}")
        meta = {
            "title": script["title"],
            "description": description,
            "seo": seo_report,
            "title_lab": script.get("title_lab"),
            "credits": script.get("credits", []),
            "tags": script["tags"],
            "hook": script["hook"],
            "narration": script["narration"],
            "engagement_question": script.get("engagement_question"),
            "sources": script.get("sources", []),
            "source_title": title,
            "niche": niche,
            "style": style_cfg["name"],
            "video": str(out_mp4),
            "thumbnail": str(thumb) if thumb else None,
            "duration_s": round(duration, 1),
            "created": stamp,
            "publish_at": publish_at,
            "schedule_day": schedule_day,
            "schedule_slot": schedule_slot,
            "schedule_batch": schedule_batch or "main",
        }
        (config.OUTPUT_DIR / f"{slug}.json").write_text(
            json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")

        topics.mark_used(title, niche)

        # 8) Upload (optional)
        if do_upload:
            _log("uploading to YouTube...")
            from . import youtube_upload
            vid = youtube_upload.upload(out_mp4, meta, thumb, publish_at=publish_at)
            meta["uploaded_at"] = datetime.now().strftime("%Y%m%d-%H%M%S")
            meta["youtube_id"] = vid
            meta["url"] = f"https://youtu.be/{vid}"

            # Persist acceptance before cleanup so retries see the video ID.
            (config.OUTPUT_DIR / f"{slug}.json").write_text(
                json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")

            # The MP4 is only an intermediate once YouTube has it. This runs
            # AFTER upload() returns a video id — if the upload raises, we jump
            # to the except block and the local file is left untouched.
            if config.get("upload.delete_local_after_upload", False):
                size_mb = out_mp4.stat().st_size / 1e6 if out_mp4.exists() else 0
                out_mp4.unlink(missing_ok=True)
                meta["video"] = None
                meta["local_deleted"] = True
                _log(f"local MP4 deleted after upload — freed {size_mb:.0f} MB "
                     f"(live at https://youtu.be/{vid})")

            (config.OUTPUT_DIR / f"{slug}.json").write_text(
                json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
        else:
            _log("upload disabled (upload.enabled=false) — saved locally only")

        if not keep_work:
            shutil.rmtree(work, ignore_errors=True)

        _log(f"=== DONE: {out_mp4.name} ===")
        return {"ok": True, **meta}

    except Exception as e:  # noqa: BLE001
        _log(f"!!! FAILED: {e}")
        _log(traceback.format_exc())
        return {"ok": False, "title": title, "error": str(e)}


# Religion is off-limits for this channel (user policy). Matching the TITLE is
# not enough: a secular title can drift into religious content when research
# resolves to the wrong page — "Aaron Davis the Prowler" once produced an Old
# Testament script about Moses' brother. So the finished NARRATION is checked.
#
# Two distinct markers are required. A single hit is usually idiom, not religion
# — "The Hand of God Goal" (Maradona) must not be blocked.
_RELIGION_MARKERS = (
    r"old testament", r"new testament", r"bible", r"biblical", r"gospel",
    r"scripture", r"jesus", r"christ\b", r"christian", r"christianity",
    r"islam", r"muslim", r"quran", r"koran", r"hindu", r"buddhis[tm]",
    r"jewish", r"judaism", r"torah", r"talmud", r"synagogue", r"mosque",
    r"\bchurch\b", r"\bpope\b", r"papal", r"vatican", r"crusade",
    r"monaster(y|ies)", r"\bmonk\b", r"apostle", r"high priest",
    r"\bprophet\b", r"missionar(y|ies)", r"caliph", r"\bsermon\b",
    r"\bworship\b", r"\bdeity\b", r"\bdivine\b", r"holy scripture",
)


def _religion_hits(text: str) -> list[str]:
    """Distinct religion markers found in text (see _RELIGION_MARKERS)."""
    import re as _re
    found = []
    for pat in _RELIGION_MARKERS:
        if _re.search(pat, text, _re.I):
            found.append(pat.strip("\\b"))
    return found


_DESC_STOP = {"the", "a", "an", "of", "to", "and", "why", "how", "for", "in",
              "on", "is", "was", "from", "with", "that", "this", "it", "its",
              "did", "do", "really", "story", "behind"}

_NICHE_HASHTAG = {
    "ai_tech_stories": ["#AI", "#tech"],
    "business_cases": ["#business", "#startup"],
    "history_stories": ["#history", "#facts"],
    "football": ["#football", "#soccer"],
    "sports_facts": ["#sports"],
    "wildlife": ["#wildlife", "#animals"],
    "strange_history": ["#history", "#truestory"],
    "unsolved_mysteries": ["#mystery", "#unsolved"],
    "space_science": ["#space", "#science"],
    "comics_lore": ["#comics", "#marvel"],
    "spiderman": ["#spiderman", "#marvel"],
    "gaming": ["#gaming", "#GTA6"],
    "gta6": ["#GTA6", "#gaming"],
}


def _hashtags(subject: str, niche: str) -> list[str]:
    """3-4 targeted hashtags. YouTube surfaces the first 3 above the title, so a
    topic-specific set (not a generic pile) improves how/where it's shown."""
    tags = ["#Shorts"]
    for w in re.findall(r"[A-Za-z0-9]+", subject):
        if w.lower() not in _DESC_STOP and len(w) > 2:
            tag = "#" + w
            if tag not in tags:
                tags.append(tag)
        if len(tags) >= 3:
            break
    for t in _NICHE_HASHTAG.get(niche, ["#knowledge"]):
        if t not in tags and len(tags) < 5:
            tags.append(t)
    return tags


def _build_description(script: dict) -> str:
    tmpl = config.get("upload.description_template", "{hook}")
    # Use the real subject (source_title) for {title}, not the clickbait SEO title.
    subject = script.get("source_title") or script.get("title", "")
    hook = script.get("hook", "")
    try:
        body = tmpl.format(hook=hook, title=subject)
    except Exception:  # noqa: BLE001
        body = script.get("description", "") or hook

    # SEO: lead with a keyword-rich sentence (indexed for search), THEN the hook.
    seo = (script.get("description") or "").strip()
    if seo and seo != hook.strip():
        desc = seo + "\n\n" + body
    else:
        desc = body

    # Engagement question to drive comment section activity (boosts YouTube algorithm distribution)
    eq = (script.get("engagement_question") or "").strip()
    if eq:
        desc += f"\n\n💬 {eq}"

    from . import engagement
    niche_key = script.get("niche", "")
    series = config.get(f"series.{niche_key}", {}) or {}
    name = engagement.series_name(niche_key)
    if name:
        desc += "\n\nSeries: " + name
    playlist = series.get("playlist_url")
    if not playlist:
        pid = series.get("playlist_id") or engagement._read(engagement.PLAYLISTS, {}).get(niche_key)
        if pid:
            playlist = f"https://www.youtube.com/playlist?list={pid}"
    if playlist:
        desc += "\n▶ Watch the whole series: " + playlist
    sub = engagement.subscribe_url()
    if sub:
        desc += "\n🔔 Subscribe for new fact Shorts daily at 6 PM PKT: " + sub

    # Cite sources for credibility + policy friendliness.
    sources = script.get("sources") or []
    if sources:
        desc += "\n\nSources:\n" + "\n".join(f"• {u}" for u in sources[:3])

    # Visual credits (YAAS). Creative Commons photos must be attributed
    # individually; other sources are named once.
    credits = script.get("credits") or []
    if credits:
        names = sorted({c.get("source", "") for c in credits if c.get("source")})
        desc += "\n\nVisuals: " + ", ".join(names)
        seen = set()
        for c in credits:
            if c.get("source") != "Openverse":
                continue
            key = (c.get("author"), c.get("link"))
            if key in seen:
                continue
            seen.add(key)
            name = f"\u201c{c['title']}\u201d by " if c.get("title") else ""
            desc += f"\n• {name}{c.get('author', 'Unknown')} — {c.get('license', 'CC')} — {c.get('link', '')}"
        if any(c.get("source") == "NASA" for c in credits):
            desc += "\nSpace imagery courtesy of NASA."
        if any(c.get("source") == "Pollinations AI" for c in credits):
            desc += "\nSome visuals are AI-generated."

    # Targeted hashtags (topic + niche) for discovery.
    tags = _hashtags(subject, script.get("niche", ""))
    if tags:
        desc += "\n\n" + " ".join(tags)

    # Transparent AI-narration disclosure (YouTube policy friendly).
    if config.get("upload.disclose_ai", True):
        desc += ("\n\n—\nThis video uses an AI-generated voiceover. Facts are "
                 "researched from public sources and edited for this channel.")
    return desc
