"""Auto-thumbnail: grab a frame from the finished video and overlay the title.

Produces a 1280x720 JPG with a darkened lower band and large bold headline text
with an outline for readability — the faceless-channel thumbnail formula.
"""
from __future__ import annotations

import subprocess
import textwrap
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from . import config

_FONT_CANDIDATES = [
    "/System/Library/Fonts/Supplemental/Impact.ttf",      # macOS Impact (viral standard)
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",  # macOS Arial Bold
    "C:/Windows/Fonts/impact.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/System/Library/Fonts/Helvetica.ttc",                # macOS fallback
]


def _res() -> tuple[int, int]:
    w, h = str(config.get("video.resolution", "1080x1920")).lower().split("x")
    return int(w), int(h)


def _load_font(size: int) -> ImageFont.FreeTypeFont:
    for path in _FONT_CANDIDATES:
        if Path(path).exists():
            try:
                return ImageFont.truetype(path, size)
            except Exception:  # noqa: BLE001
                continue
    return ImageFont.load_default()


def _grab_frame(video: Path, dest: Path) -> bool:
    W, H = _res()
    try:
        subprocess.run(
            ["ffmpeg", "-y", "-ss", "2.5", "-i", str(video), "-frames:v", "1",
             "-vf", f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H}",
             str(dest)],
            check=True, capture_output=True,
        )
        return dest.exists()
    except Exception:  # noqa: BLE001
        return False


def generate(video: Path, title: str, out_path: Path) -> Path | None:
    W, H = _res()
    base = out_path.with_suffix(".frame.jpg")
    if not _grab_frame(video, base):
        img = Image.new("RGB", (W, H), (18, 18, 32))
    else:
        img = Image.open(base).convert("RGB")

    draw = ImageDraw.Draw(img, "RGBA")

    # Clean title for thumbnail display: remove #Shorts, emojis, and trim
    clean_title = title.replace("#Shorts", "").replace("#shorts", "").strip()
    import re
    # Remove leading/trailing emojis and symbols from thumbnail text for clarity
    clean_title = re.sub(r"[^\w\s\$\%\'\-]", "", clean_title).strip().upper()

    font_size = int(W * 0.082)  # ~88px on 1080w
    font = _load_font(font_size)
    lines = textwrap.wrap(clean_title, width=16)[:3]

    line_h = int(font_size * 1.25)
    total_text_h = len(lines) * line_h

    # Position in the upper-middle safe zone (avoids YouTube bottom UI overlays and top status bar)
    center_y = int(H * 0.42)
    start_y = center_y - total_text_h // 2

    # Draw semi-transparent dark backdrop box behind text for maximum readability
    pad_y = 40
    pad_x = 30
    draw.rectangle(
        [(0, max(0, start_y - pad_y)), (W, min(H, start_y + total_text_h + pad_y))],
        fill=(0, 0, 0, 190)
    )

    # Draw centered text with thick outline
    for i, line in enumerate(lines):
        y = start_y + i * line_h
        # Calculate horizontal center
        try:
            bbox = font.getbbox(line)
            tw = bbox[2] - bbox[0]
        except Exception:
            tw = len(line) * int(font_size * 0.6)
        x = max(20, (W - tw) // 2)

        # Thick black outline (4-6px)
        outline_range = 5
        for dx in range(-outline_range, outline_range + 1):
            for dy in range(-outline_range, outline_range + 1):
                if dx != 0 or dy != 0:
                    draw.text((x + dx, y + dy), line, font=font, fill=(0, 0, 0, 255))
        # High-contrast golden yellow text
        draw.text((x, y), line, font=font, fill=(255, 215, 0, 255))

    img.save(out_path, quality=92)
    base.unlink(missing_ok=True)
    return out_path
