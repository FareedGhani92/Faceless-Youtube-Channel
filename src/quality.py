"""Local editorial checks before expensive rendering or publication."""
import math
import re

from . import config


def validate_script(script: dict) -> None:
    narration = script.get("narration", "").strip()
    target = int(config.get("script.words_target", 80))
    count = len(narration.split())
    if not max(40, target - 20) <= count <= target + 35:
        raise ValueError(f"Script has {count} words; revise towards {target} words.")
    hook = script.get("hook", "").strip()
    normalize = lambda s: re.sub(r"\W+", " ", s.casefold()).strip()
    if not hook or not normalize(narration).startswith(normalize(hook)):
        raise ValueError("Hook must match the opening narration so captions and audio agree.")
    if len(script.get("title", "")) > 100:
        raise ValueError("Title exceeds YouTube's 100-character limit.")
    if config.get("quality.require_research", True) and not script.get("sources"):
        raise ValueError("Script needs research sources before production.")


def validate_duration(duration: float) -> None:
    low = float(config.get("video.min_seconds", 18))
    high = float(config.get("video.max_seconds", 45))
    if not math.isfinite(duration) or not low <= duration <= high:
        raise ValueError(f"Narration is {duration:.1f}s; revise script/pacing to fit {low}-{high}s.")


def validate_visuals(clips: list[dict]) -> None:
    if not clips:
        raise ValueError("No visuals available.")
    ratio = sum(bool(c.get("placeholder")) for c in clips) / len(clips)
    maximum = float(config.get("quality.max_placeholder_ratio", 0))
    if ratio > maximum:
        raise ValueError(f"Placeholder footage is {ratio:.0%}; retry media downloads before publishing.")
