"""Which collapsible parts of each portal screen are open (#960), kept on the server so every
browser and device shows a screen the same way.

One small JSON file in the data folder, apart from the preferences: it changes with every tap,
and a tap must never race with a saved setting. Per screen (``planning/builder``): ``parts``,
the parts opened (true) or closed (false) by hand, the latest last, and ``all_open`` when the
screen is switched from Compact to All open. A part that is not listed follows the page's
default; the page ignores a part it no longer has.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import threading
from pathlib import Path
from typing import Any

FILE = "portal-open-parts.json"
SCREEN = re.compile(r"[a-z][a-z0-9_-]{0,31}(/[a-z][a-z0-9_-]{0,31}){0,2}")
MAX_SCREENS = 100
MAX_PARTS = 200  # per screen; the ones touched longest ago go first
MAX_KEY = 200
_lock = threading.Lock()


def load(data_dir: Path) -> dict[str, Any]:
    try:
        stored = json.loads((data_dir / FILE).read_text())
    except (OSError, ValueError):
        return {}
    if not isinstance(stored, dict):
        return {}
    return {screen: entry for screen, entry in stored.items() if isinstance(entry, dict)}


def save(
    data_dir: Path,
    screen: str,
    parts: dict[str, bool] | None = None,
    all_open: bool | None = None,
) -> dict[str, Any]:
    """Merge what changed on one screen; the other screens and parts stay as they are."""
    if not SCREEN.fullmatch(screen):
        raise ValueError("screen: the page and its tab")
    parts = parts or {}
    if len(parts) > MAX_PARTS or any(not 1 <= len(key) <= MAX_KEY for key in parts):
        raise ValueError(f"parts: at most {MAX_PARTS} keys of 1 to {MAX_KEY} characters")
    with _lock:
        screens = load(data_dir)
        entry = screens.pop(screen, {})
        kept = entry.get("parts")
        kept = dict(kept) if isinstance(kept, dict) else {}
        for key, is_open in parts.items():
            kept.pop(key, None)
            kept[key] = is_open
        merged: dict[str, Any] = {"parts": dict(list(kept.items())[-MAX_PARTS:])}
        if entry.get("all_open") is True if all_open is None else all_open:
            merged["all_open"] = True
        screens[screen] = merged
        screens = dict(list(screens.items())[-MAX_SCREENS:])
        data_dir.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile("w", dir=data_dir, delete=False, suffix=".tmp") as tmp:
            json.dump(screens, tmp, indent=2)
        os.replace(tmp.name, data_dir / FILE)
    return screens
