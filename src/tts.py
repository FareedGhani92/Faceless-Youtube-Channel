"""Text-to-speech narration — OPEN-SOURCE voice (Kokoro-82M) with pacing.

Default engine is **Kokoro-82M** (Apache-2.0, open weights, runs on CPU) — a
fully open-source voice. edge-tts remains as an automatic fallback (e.g. when the
Kokoro model files aren't present, such as on a fresh cloud runner). 'piper' is a
third fully-offline option.

Narration is synthesized sentence-by-sentence and stitched with real pauses (a
longer beat after the opening line and before the closing line) so it sounds like
a presenter, not a flat recital.
"""
from __future__ import annotations

import asyncio
import re
import subprocess
from pathlib import Path

from . import config

KOKORO_DIR = config.ROOT / "models" / "kokoro"
KOKORO_ONNX = KOKORO_DIR / "kokoro-v1.0.onnx"
KOKORO_VOICES = KOKORO_DIR / "voices-v1.0.bin"
_KOKORO_URLS = {
    KOKORO_ONNX: "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/kokoro-v1.0.onnx",
    KOKORO_VOICES: "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/voices-v1.0.bin",
}
_kokoro_model = None  # lazy singleton


# --------------------------------------------------------------------------
# Sentence splitting + shared helpers
# --------------------------------------------------------------------------
def _split_sentences(text: str) -> list[str]:
    text = " ".join(text.split())
    parts = re.split(r"(?<=[.!?])\s+", text)
    sentences: list[str] = []
    for p in parts:
        p = p.strip()
        if not p:
            continue
        if sentences and len(p.split()) < 3:
            sentences[-1] = sentences[-1] + " " + p
        else:
            sentences.append(p)
    return sentences or [text]


def _rate_to_speed(rate: str) -> float:
    """Map an edge-style rate string ('+8%') to a Kokoro speed multiplier."""
    m = re.match(r"([+-]?\d+(?:\.\d+)?)\s*%", str(rate).strip())
    if not m:
        return 1.0
    return max(0.5, min(2.0, 1.0 + float(m.group(1)) / 100.0))


def _make_silence(path: Path, ms: int) -> None:
    subprocess.run(
        ["ffmpeg", "-y", "-f", "lavfi",
         "-i", "anullsrc=channel_layout=mono:sample_rate=24000",
         "-t", f"{ms/1000:.3f}", "-c:a", "libmp3lame", "-q:a", "9", str(path)],
        check=True, capture_output=True,
    )


def _concat_audio(pieces: list[Path], out_path: Path) -> None:
    inputs: list[str] = []
    for p in pieces:
        inputs += ["-i", str(p.resolve())]
    n = len(pieces)
    filt = "".join(f"[{i}:a]" for i in range(n)) + f"concat=n={n}:v=0:a=1[a]"
    subprocess.run(
        ["ffmpeg", "-y", *inputs, "-filter_complex", filt, "-map", "[a]",
         "-c:a", "libmp3lame", "-q:a", "4", str(out_path.resolve())],
        check=True, capture_output=True,
    )


# --------------------------------------------------------------------------
# Per-sentence synthesizers (each writes an mp3 at `path`)
# --------------------------------------------------------------------------
def _edge_one(text: str, path: Path, rate: str) -> None:
    import edge_tts
    voice = config.get("voice.name", "en-US-ChristopherNeural")
    pitch = config.get("voice.pitch", "+0Hz")

    async def _run():
        await edge_tts.Communicate(text, voice=voice, rate=rate, pitch=pitch).save(str(path))

    asyncio.run(_run())


def _ensure_kokoro():
    """Load the Kokoro model once; auto-download the weights if missing."""
    global _kokoro_model
    if _kokoro_model is not None:
        return _kokoro_model
    if config.get("voice.kokoro_autodownload", True):
        _download_kokoro_if_missing()
    if not (KOKORO_ONNX.exists() and KOKORO_VOICES.exists()):
        raise RuntimeError("Kokoro model files missing (models/kokoro/).")
    from kokoro_onnx import Kokoro
    _kokoro_model = Kokoro(str(KOKORO_ONNX), str(KOKORO_VOICES))
    return _kokoro_model


def _download_kokoro_if_missing() -> None:
    import requests
    KOKORO_DIR.mkdir(parents=True, exist_ok=True)
    for path, url in _KOKORO_URLS.items():
        if path.exists() and path.stat().st_size > 100_000:
            continue
        print(f"[tts] downloading Kokoro model: {path.name} (one-time)...")
        with requests.get(url, stream=True, timeout=600) as r:
            r.raise_for_status()
            with open(path, "wb") as f:
                for chunk in r.iter_content(1 << 16):
                    f.write(chunk)


def _kokoro_one(text: str, path: Path, rate: str) -> None:
    import soundfile as sf
    k = _ensure_kokoro()
    voice = config.get("voice.kokoro_voice", "am_michael")
    samples, sr = k.create(text, voice=voice, speed=_rate_to_speed(rate), lang="en-us")
    wav = path.with_suffix(".wav")
    sf.write(str(wav), samples, sr)
    subprocess.run(["ffmpeg", "-y", "-i", str(wav), "-c:a", "libmp3lame",
                    "-q:a", "4", str(path)], check=True, capture_output=True)
    wav.unlink(missing_ok=True)


# --------------------------------------------------------------------------
# Paced rendering (engine-agnostic)
# --------------------------------------------------------------------------
def _render(text: str, out_path: Path, synth_one) -> None:
    pacing = config.get("voice.pacing", {}) or {}
    body_rate = config.get("voice.rate", "+0%")
    opening_rate = pacing.get("opening_rate", body_rate)

    if not pacing.get("enabled", True):
        synth_one(text, out_path, body_rate)
        return
    sentences = _split_sentences(text)
    if len(sentences) == 1:
        synth_one(text, out_path, body_rate)
        return

    tmp = out_path.parent / "_tts"
    tmp.mkdir(parents=True, exist_ok=True)
    for i, s in enumerate(sentences):
        synth_one(s, tmp / f"s{i:02d}.mp3", opening_rate if i == 0 else body_rate)

    sent_gap = tmp / "gap_s.mp3"
    sec_gap = tmp / "gap_sec.mp3"
    _make_silence(sent_gap, int(pacing.get("sentence_gap_ms", 250)))
    _make_silence(sec_gap, int(pacing.get("section_gap_ms", 480)))

    last = len(sentences) - 1
    pieces: list[Path] = []
    for i in range(len(sentences)):
        pieces.append(tmp / f"s{i:02d}.mp3")
        if i < last:
            pieces.append(sec_gap if (i == 0 or i == last - 1) else sent_gap)
    _concat_audio(pieces, out_path)

    for f in tmp.glob("*.mp3"):
        f.unlink(missing_ok=True)
    try:
        tmp.rmdir()
    except OSError:
        pass


def _synthesize_piper(text: str, out_path: Path) -> None:
    piper_bin = config.env("PIPER_BIN", "piper")
    model = config.env("PIPER_MODEL")
    if not model:
        raise RuntimeError("voice.engine=piper requires PIPER_MODEL in .env")
    wav = out_path.with_suffix(".wav")
    proc = subprocess.run([piper_bin, "--model", model, "--output_file", str(wav)],
                          input=text.encode("utf-8"), capture_output=True)
    if proc.returncode != 0:
        raise RuntimeError(f"piper failed: {proc.stderr.decode(errors='ignore')}")
    subprocess.run(["ffmpeg", "-y", "-i", str(wav), str(out_path)],
                   check=True, capture_output=True)
    wav.unlink(missing_ok=True)


# --------------------------------------------------------------------------
# Public API
# --------------------------------------------------------------------------
def synthesize(text: str, out_path: Path) -> Path:
    """Render narration text to an mp3 at out_path. Returns the path."""
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    engine = config.get("voice.engine", "kokoro")

    try:
        if engine == "piper":
            _synthesize_piper(text, out_path)
        elif engine == "edge":
            _render(text, out_path, _edge_one)
        else:  # kokoro (default, open-source)
            _render(text, out_path, _kokoro_one)
    except Exception as e:  # noqa: BLE001
        if engine != "edge":
            print(f"[tts] {engine} failed ({e}); falling back to edge-tts")
            _render(text, out_path, _edge_one)
        else:
            raise

    if not out_path.exists() or out_path.stat().st_size < 1024:
        raise RuntimeError("TTS produced no/empty audio.")
    return out_path


def audio_duration(path: Path) -> float:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
        capture_output=True, text=True, check=True,
    )
    return float(out.stdout.strip())
