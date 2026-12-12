"""Async artwork loader with disk caching for GTK4 Picture widgets."""

from __future__ import annotations

import concurrent.futures
import hashlib
import urllib.error
import urllib.request
from pathlib import Path
from typing import Callable

from gi.repository import Gdk, GLib

from .config import artwork_cache_dir

_POOL = concurrent.futures.ThreadPoolExecutor(max_workers=6, thread_name_prefix="mudos-art")
_MEM_CACHE: dict[str, Gdk.Texture] = {}


def _cache_path(url: str) -> Path:
    h = hashlib.sha256(url.encode("utf-8")).hexdigest()[:24]
    return artwork_cache_dir() / f"{h}.img"


def load_texture(url: str, on_ready: Callable[[Gdk.Texture | None], None]) -> None:
    """Fetch `url` (local path or http(s)) asynchronously and deliver a Gdk.Texture on the main loop."""
    if not url:
        return
    if cached := _MEM_CACHE.get(url):
        on_ready(cached)
        return

    def work() -> None:
        local: Path | None = None
        if url.startswith("file://"):
            p = Path(url[7:])
            if p.is_file():
                local = p
        elif url.startswith("/"):
            p = Path(url)
            if p.is_file():
                local = p
        elif url.startswith(("http://", "https://")):
            dst = _cache_path(url)
            if dst.is_file() and dst.stat().st_size > 128:
                local = dst
            else:
                try:
                    req = urllib.request.Request(url, headers={"User-Agent": "mudos-desktop/0.2"})
                    with urllib.request.urlopen(req, timeout=15) as resp:
                        data = resp.read(10 * 1024 * 1024)
                    if len(data) > 128:
                        tmp = dst.with_suffix(".tmp")
                        tmp.write_bytes(data)
                        tmp.replace(dst)
                        local = dst
                except (urllib.error.URLError, OSError, ValueError):
                    local = None

        tex: Gdk.Texture | None = None
        if local:
            try:
                tex = Gdk.Texture.new_from_filename(str(local))
            except Exception:  # noqa: BLE001
                tex = None
        if tex is not None:
            if len(_MEM_CACHE) > 400:
                _MEM_CACHE.clear()
            _MEM_CACHE[url] = tex
        GLib.idle_add(on_ready, tex)

    _POOL.submit(work)
