"""Desktop app preferences (mode choice, ISO cache path)."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any


def config_dir() -> Path:
    base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    d = base / "mudos-desktop"
    d.mkdir(parents=True, exist_ok=True)
    return d


def cache_dir() -> Path:
    base = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    d = base / "mudos-desktop"
    d.mkdir(parents=True, exist_ok=True)
    return d


def iso_cache_dir() -> Path:
    d = cache_dir() / "isos"
    d.mkdir(parents=True, exist_ok=True)
    return d


def artwork_cache_dir() -> Path:
    d = cache_dir() / "artwork"
    d.mkdir(parents=True, exist_ok=True)
    return d


def prefs_path() -> Path:
    return config_dir() / "prefs.json"


def load_prefs() -> dict[str, Any]:
    try:
        data = json.loads(prefs_path().read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_prefs(prefs: dict[str, Any]) -> None:
    p = prefs_path()
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(prefs, indent=2), encoding="utf-8")
    tmp.replace(p)
