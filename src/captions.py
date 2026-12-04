"""Auto-captions: transcribe the narration audio and emit a styled .ass subtitle.

Uses faster-whisper (CPU, int8) to get word-level timestamps from the exact
voiceover we generated, groups words into short punchy on-screen chunks, and
writes an Advanced SubStation (.ass) file that FFmpeg burns into the video.

If faster-whisper isn't installed or anything fails, returns None and the
pipeline simply renders without captions.
"""
from __future__ import annotations

from pathlib import Path
import re

from . import config

# Shorts read best with only a few words on screen at a time.
MAX_WORDS_PER_CHUNK = int((config.get("video.caption_style", {}) or {}).get("words_per_chunk", 3))
MAX_CHUNK_SECONDS = 1.8


def _fmt_ts(t: float) -> str:
    """seconds -> H:MM:SS.cc (ASS timestamp)."""
    if t < 0:
        t = 0
    h = int(t // 3600)
    m = int((t % 3600) // 60)
    s = t % 60
    return f"{h}:{m:02d}:{s:05.2f}"


def _ass_header(st: dict) -> str:
    font = st.get("font", "Arial")
    size = st.get("fontsize", 22)
    primary = st.get("primary_color", "&H00FFFFFF")
    outline_col = st.get("outline_color", "&H00000000")
    outline_w = st.get("outline", 3)
    shadow = st.get("shadow", 1)
    alignment = st.get("alignment", 2)
    margin_v = st.get("margin_v", 90)
    # The opening hook card: a big, bold, centered question shown on frame 1
    # (before the karaoke captions kick in) so a scroller has an instant reason
    # to stop. Larger than the body captions, dead-center, heavy outline.
    hook_size = int(size * 1.35)
    mark_size = max(24, int(size * 0.55))
    mark_margin = int(st.get("watermark_margin_v", 230))
    w, h = str(config.get("video.resolution", "1920x1080")).lower().split("x")
    return f"""[Script Info]
ScriptType: v4.00+
PlayResX: {w}
PlayResY: {h}
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Caption,{font},{size},{primary},&H000000FF,{outline_col},&H64000000,-1,0,0,0,100,100,0,0,1,{outline_w},{shadow},{alignment},60,60,{margin_v},1
Style: Hook,{font},{hook_size},&H00FFFFFF,&H000000FF,&H00000000,&H96000000,-1,0,0,0,100,100,0,0,1,6,2,5,90,90,60,1
Style: Mark,{font},{mark_size},&H60FFFFFF,&H000000FF,&H90000000,&H00000000,-1,0,0,0,100,100,2,0,1,2,0,8,60,60,{mark_margin},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


def _inline_color(ass_color: str) -> str:
    """Convert a style color '&H00BBGGRR' (with alpha) to an inline '&HBBGGRR&'."""
    hex6 = ass_color.replace("&H", "").replace("&", "")[-6:]
    return f"&H{hex6}&"


def _dialogue(start: float, end: float, text: str) -> str:
    return f"Dialogue: 0,{_fmt_ts(start)},{_fmt_ts(end)},Caption,,0,0,0,,{text}"


def _animated_lines(chunks: list[list[dict]], st: dict) -> list[str]:
    """One event per spoken word: the phrase stays up, active word highlighted."""
    primary = _inline_color(st.get("primary_color", "&H00FFFFFF"))
    highlight = _inline_color(st.get("highlight_color", "&H0000D7FF"))
    lines = []
    for ci, chunk in enumerate(chunks):
        # keep the phrase on screen until the next chunk starts (no blank gaps)
        if ci + 1 < len(chunks):
            chunk_end = chunks[ci + 1][0]["start"]
        else:
            chunk_end = chunk[-1]["end"] + 0.3
        for i, w in enumerate(chunk):
            start = w["start"]
            end = chunk[i + 1]["start"] if i + 1 < len(chunk) else chunk_end
            parts = []
            for j, cw in enumerate(chunk):
                t = cw["text"]
                if j == i:
                    parts.append(f"{{\\1c{highlight}}}{t}{{\\1c{primary}}}")
                else:
                    parts.append(t)
            lines.append(_dialogue(start, end, " ".join(parts)))
    return lines


def _static_lines(chunks: list[list[dict]]) -> list[str]:
    lines = []
    for chunk in chunks:
        start = chunk[0]["start"]
        end = chunk[-1]["end"]
        text = " ".join(c["text"] for c in chunk).replace("\n", " ")
        lines.append(_dialogue(start, end, text))
    return lines


def _clean_hook(h: str | None) -> str:
    return (h or "").strip().replace("{", "").replace("}", "").replace("\n", " ")


def _wrap_hook(text: str, per: int = 3) -> str:
    """Break the hook into short stacked lines (~3 words) for a bold centered card."""
    ws = text.split()
    lines = [" ".join(ws[i:i + per]) for i in range(0, len(ws), per)]
    return "\\N".join(lines)


def _hook_end(words: list[dict], hook: str) -> tuple[float, int]:
    """Where the spoken opening question ends: (end_time, last_word_index).

    Prefers the first sentence-ending punctuation in the opening; falls back to
    the hook's own word count, then to the first ~6 words.
    """
    for i, w in enumerate(words[:12]):
        if w["text"].strip()[-1:] in "?!.":
            t = w["end"]
            if 1.0 <= t <= 5.0:
                return t + 0.12, i
    n = len(hook.split())
    if 2 <= n <= 12 and n <= len(words):
        return words[n - 1]["end"] + 0.12, n - 1
    idx = min(6, len(words)) - 1
    return words[idx]["end"] + 0.12, idx


def _hook_event(hook: str, end: float) -> str:
    text = "{\\fad(150,150)}" + _wrap_hook(hook)
    return f"Dialogue: 0,{_fmt_ts(0.0)},{_fmt_ts(end)},Hook,,0,0,0,,{text}"


def _merge_decimal_words(words: list[dict]) -> list[dict]:
    """Keep split recognition tokens such as '9' and '.58' together."""
    merged = []
    for word in words:
        if (merged and re.fullmatch(r"\d+", merged[-1]["text"])
                and re.fullmatch(r"\.\d+[.,!?]?", word["text"])):
            merged[-1] = {**merged[-1], "text": merged[-1]["text"] + word["text"],
                          "end": word["end"]}
        else:
            merged.append(dict(word))
    return merged


def _chunk_words(words: list[dict]) -> list[dict]:
    chunks, cur = [], []
    for w in words:
        if not cur:
            cur = [w]
            continue
        span = w["end"] - cur[0]["start"]
        if len(cur) >= MAX_WORDS_PER_CHUNK or span > MAX_CHUNK_SECONDS:
            chunks.append(cur)
            cur = [w]
        else:
            cur.append(w)
    if cur:
        chunks.append(cur)
    return chunks


def generate(audio_path: Path, out_path: Path, overrides: dict | None = None,
             hook: str | None = None) -> Path | None:
    if not config.get("video.captions", True):
        return None
    st = {**(config.get("video.caption_style", {}) or {}), **(overrides or {})}
    try:
        from faster_whisper import WhisperModel
    except Exception as e:  # noqa: BLE001
        print(f"[captions] faster-whisper unavailable, skipping captions: {e}")
        return None

    try:
        model = WhisperModel("base", device="cpu", compute_type="int8")
        segments, _ = model.transcribe(str(audio_path), word_timestamps=True)
        words = []
        for seg in segments:
            for w in (seg.words or []):
                text = (w.word or "").strip()
                if text:
                    words.append({"start": w.start, "end": w.end, "text": text})
        words = _merge_decimal_words(words)
        if not words:
            return None

        # Opening hook card: show the full question big + centered from frame 1,
        # and let the karaoke captions take over only once the hook is spoken.
        hook_events: list[str] = []
        body_words = words
        hclean = _clean_hook(hook)
        if hclean:
            hend, hidx = _hook_end(words, hclean)
            if hidx + 1 < len(words) and len(words[hidx + 1:]) >= 3:
                hook_events = [_hook_event(hclean, hend)]
                body_words = words[hidx + 1:]

        chunks = _chunk_words(body_words)
        animate = st.get("animate", True)
        body = _animated_lines(chunks, st) if animate else _static_lines(chunks)

        # Channel watermark for the whole Short (YAAS branding idea): faint,
        # top-centre, below YouTube's top bar so it never covers captions.
        mark = str(config.get("branding.watermark", "") or "").strip()
        mark_events = ([f"Dialogue: 1,{_fmt_ts(0.0)},{_fmt_ts(words[-1]['end'] + 10)},"
                        f"Mark,,0,0,0,,{mark}"] if mark else [])

        out_path.write_text(_ass_header(st) + "\n".join(hook_events + body + mark_events),
                            encoding="utf-8")
        style = "animated word-by-word" if animate else "static"
        card = " + hook card" if hook_events else ""
        print(f"[captions] wrote {len(words)} words ({style}{card}) -> {out_path.name}")
        return out_path
    except Exception as e:  # noqa: BLE001
        print(f"[captions] failed, continuing without captions: {e}")
        return None
