"""Video assembly via FFmpeg.

Strategy (chosen for reliability over cleverness):
  1. Normalize every visual (image or video clip) into a fixed-length segment
     at the target resolution/fps/codec — images get a subtle Ken Burns zoom,
     videos are scaled/cropped/looped to fit.
  2. Concat the normalized segments (fast, stream copy) into a silent video.
  3. Mux narration + optional ducked background music, burn optional captions,
     and encode the final MP4.

Every segment is encoded with identical parameters so the concat is lossless
and glitch-free.
"""
from __future__ import annotations

import random
import subprocess
from pathlib import Path

from . import config


def _run(args: list[str], cwd: Path | None = None) -> None:
    proc = subprocess.run(args, cwd=str(cwd) if cwd else None,
                          capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(
            "FFmpeg failed:\n  cmd: " + " ".join(args) +
            "\n  stderr(tail):\n" + "\n".join(proc.stderr.splitlines()[-15:])
        )


def _res() -> tuple[int, int]:
    w, h = str(config.get("video.resolution", "1920x1080")).lower().split("x")
    return int(w), int(h)


def _normalize_segment(visual: dict, seg_dur: float, idx: int, work: Path,
                       style: dict | None = None) -> Path:
    style = style or {}
    W, H = _res()
    fps = int(config.get("video.fps", 30))
    out = work / f"seg_{idx:02d}.mp4"
    enc = ["-r", str(fps), "-c:v", "libx264", "-preset", "veryfast",
           "-crf", "20", "-pix_fmt", "yuv420p", "-an", str(out)]
    ken_burns = style.get("ken_burns", config.get("visuals.ken_burns", True))
    draw_in = style.get("draw_in", False)

    if visual["type"] == "image":
        if draw_in:
            # Reveal the sketch left-to-right over white, like it's being drawn.
            reveal = min(1.3, max(0.4, seg_dur * 0.5))
            fc = (
                f"[0:v]scale={W}:{H}:force_original_aspect_ratio=increase,"
                f"crop={W}:{H},setsar=1,fps={fps},format=yuv420p[img];"
                f"[1:v]setsar=1,fps={fps},format=yuv420p[bg];"
                f"[bg][img]xfade=transition=wiperight:duration={reveal:.2f}:offset=0,"
                f"format=yuv420p"
            )
            args = ["ffmpeg", "-y",
                    "-loop", "1", "-t", f"{seg_dur:.3f}", "-i", str(visual["path"]),
                    "-f", "lavfi", "-t", f"{seg_dur:.3f}",
                    "-i", f"color=c=white:s={W}x{H}:r={fps}",
                    "-filter_complex", fc, "-t", f"{seg_dur:.3f}", *enc]
        elif ken_burns:
            frames = int(seg_dur * fps) + 2
            # The opening (hook) shot gets a faster, more energetic push-in so the
            # first seconds feel dynamic; later shots keep the calmer drift.
            zrate, zmax = (0.0013, 1.25) if idx == 0 else (0.0006, 1.2)
            vf = (
                f"scale={2*W}:{2*H}:force_original_aspect_ratio=increase,"
                f"crop={2*W}:{2*H},"
                f"zoompan=z='min(zoom+{zrate},{zmax})':d={frames}"
                f":x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s={W}x{H}:fps={fps},"
                f"format=yuv420p"
            )
            args = ["ffmpeg", "-y", "-i", str(visual["path"]),
                    "-t", f"{seg_dur:.3f}", "-vf", vf, *enc]
        else:
            vf = (f"scale={W}:{H}:force_original_aspect_ratio=increase,"
                  f"crop={W}:{H},format=yuv420p")
            args = ["ffmpeg", "-y", "-loop", "1", "-i", str(visual["path"]),
                    "-t", f"{seg_dur:.3f}", "-vf", vf, *enc]
    else:  # video
        vf = (f"scale={W}:{H}:force_original_aspect_ratio=increase,"
              f"crop={W}:{H},fps={fps},format=yuv420p")
        args = ["ffmpeg", "-y", "-stream_loop", "-1", "-i", str(visual["path"]),
                "-t", f"{seg_dur:.3f}", "-vf", vf, *enc]

    _run(args)
    return out


TRANSITION_DUR = 0.5  # seconds of overlap for scene transitions


def _concat_segments(segments: list[Path], work: Path) -> Path:
    """Hard-cut concat (fast, stream copy) — used when a style has no transitions."""
    listfile = work / "concat.txt"
    listfile.write_text(
        "\n".join(f"file '{p.name}'" for p in segments), encoding="utf-8")
    silent = work / "silent.mp4"
    _run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", "concat.txt",
          "-c", "copy", "silent.mp4"], cwd=work)
    return silent


def _xfade_chain(segments: list[Path], transitions: list[str],
                 seg_dur: float, work: Path) -> Path:
    """Chain segments with a DIFFERENT transition between each pair (xfade)."""
    fps = int(config.get("video.fps", 30))
    silent = work / "silent.mp4"
    if len(segments) == 1:
        _run(["ffmpeg", "-y", "-i", str(segments[0].resolve()),
              "-c", "copy", str(silent.resolve())])
        return silent

    inputs: list[str] = []
    for s in segments:
        inputs += ["-i", str(s.resolve())]

    D = TRANSITION_DUR
    filt, prev = [], "[0:v]"
    for k in range(1, len(segments)):
        tr = transitions[(k - 1) % len(transitions)]
        offset = k * (seg_dur - D)              # start of the k-th transition
        label = f"[v{k}]"
        filt.append(f"{prev}[{k}:v]xfade=transition={tr}:duration={D}:"
                    f"offset={offset:.3f}{label}")
        prev = label

    args = ["ffmpeg", "-y", *inputs,
            "-filter_complex", ";".join(filt), "-map", prev,
            "-r", str(fps), "-c:v", "libx264", "-preset", "veryfast",
            "-crf", "20", "-pix_fmt", "yuv420p", str(silent.resolve())]
    _run(args)
    return silent


def _pick_music() -> Path | None:
    if not config.get("video.background_music", False):
        return None
    tracks = list(config.MUSIC_DIR.glob("*.mp3")) + list(config.MUSIC_DIR.glob("*.m4a"))
    return random.choice(tracks) if tracks else None


def assemble(narration: Path, visuals: list[dict], duration: float,
             captions_ass: Path | None, out_path: Path, work: Path,
             style: dict | None = None) -> Path:
    """Build the final video. Returns out_path."""
    style = style or {}
    n = max(1, len(visuals))
    transitions = style.get("transitions") or []
    # With transitions each pair overlaps by TRANSITION_DUR, so pad segments to
    # keep total video >= narration (then -shortest trims to the audio).
    if transitions and n > 1:
        seg_dur = duration / n + TRANSITION_DUR + 0.3
    else:
        seg_dur = duration / n + 0.35

    # 1) normalize each visual into a uniform segment
    segments = [_normalize_segment(v, seg_dur, i, work, style)
                for i, v in enumerate(visuals)]

    # 2) stitch into a silent base video (varied transitions or hard cuts)
    if transitions and n > 1:
        silent = _xfade_chain(segments, transitions, seg_dur, work)
    else:
        silent = _concat_segments(segments, work)

    # 3) final mux: video (+captions) + narration (+music).
    # Inputs use ABSOLUTE paths (safe). Only the subtitles *filter* needs a bare
    # filename, so we run with cwd=work and require the .ass to live there.
    music = _pick_music()
    hook_sfx = config.ROOT / "assets" / "sfx" / "hook_whoosh.mp3"

    args = ["ffmpeg", "-y",
            "-i", str(silent.resolve()),
            "-i", str(Path(narration).resolve())]
    cur_idx = 2
    music_i = None
    if music:
        args += ["-stream_loop", "-1", "-i", str(music.resolve())]
        music_i = cur_idx
        cur_idx += 1

    sfx_i = None
    if hook_sfx.exists():
        args += ["-i", str(hook_sfx.resolve())]
        sfx_i = cur_idx
        cur_idx += 1

    filterc: list[str] = []
    vlabel = "0:v"
    if captions_ass is not None:
        filterc.append(f"[0:v]subtitles={captions_ass.name}[v]")
        vlabel = "[v]"

    # Audio mixing: narration (1.0), background music (ducked), hook whoosh sfx (frame 0 impact)
    a_inputs = ["[1:a]volume=1.0[anarr]"]
    mix_labels = ["[anarr]"]
    if music_i is not None:
        mv = float(config.get("video.music_volume", 0.12))
        a_inputs.append(f"[{music_i}:a]volume={mv}[amusic]")
        mix_labels.append("[amusic]")
    if sfx_i is not None:
        a_inputs.append(f"[{sfx_i}:a]volume=0.35[asfx]")
        mix_labels.append("[asfx]")

    if len(mix_labels) > 1:
        filterc.append(
            ";".join(a_inputs) + ";" +
            "".join(mix_labels) + f"amix=inputs={len(mix_labels)}:duration=first:dropout_transition=0[a]"
        )
        alabel = "[a]"
    else:
        alabel = "1:a"

    if filterc:
        args += ["-filter_complex", ";".join(filterc)]

    args += ["-map", vlabel, "-map", alabel,
             "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
             "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k",
             "-movflags", "+faststart", "-shortest", str(out_path.resolve())]

    _run(args, cwd=work)  # cwd=work so subtitles={name} resolves
    return out_path
