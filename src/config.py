"""Central config + path management.

Loads config.yaml and .env once, exposes typed accessors, and defines all
project paths so every module agrees on where things live.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import yaml
from dotenv import load_dotenv

# Windows consoles default to cp1252 and crash on emojis / non-latin script.
# Force UTF-8 so logs and titles never blow up a run.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    except Exception:  # noqa: BLE001
        pass

# --- Paths ------------------------------------------------------------------
ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "config.yaml"
DATA_DIR = ROOT / "data"
OUTPUT_DIR = ROOT / "output"
WORK_DIR = ROOT / "work"          # scratch space per-video (auto-cleaned)
ASSETS_DIR = ROOT / "assets"
MUSIC_DIR = ASSETS_DIR / "music"
FONT_DIR = ASSETS_DIR / "fonts"
LOG_DIR = ROOT / "logs"
CRED_DIR = ROOT / "credentials"
CLIENT_SECRET = CRED_DIR / "client_secret.json"
TOKEN_FILE = CRED_DIR / "token.json"

for _d in (DATA_DIR, OUTPUT_DIR, WORK_DIR, MUSIC_DIR, FONT_DIR, LOG_DIR, CRED_DIR):
    _d.mkdir(parents=True, exist_ok=True)

# --- Load secrets + config --------------------------------------------------
load_dotenv(ROOT / ".env")


def _load_yaml() -> dict:
    if not CONFIG_PATH.exists():
        raise FileNotFoundError(f"Missing config.yaml at {CONFIG_PATH}")
    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


CONFIG: dict = _load_yaml()


def get(path: str, default=None):
    """Dotted-path getter into config.yaml, e.g. get('video.fps', 30)."""
    node = CONFIG
    for part in path.split("."):
        if not isinstance(node, dict) or part not in node:
            return default
        node = node[part]
    return node


def env(key: str, default: str | None = None) -> str | None:
    val = os.getenv(key)
    return val if val not in (None, "") else default
