"""A song's album artwork for the Library list: the image its folder holds (a MultiTracks download comes with one).

Finding it only looks at file names and sizes, so nothing is downloaded from Google Drive; it's part of the song's
Library entry, which is cached while the folder doesn't change. The picture itself is read once, made into a small
thumbnail (macOS `sips`) and kept on this Mac, so the list doesn't pull full-size images from Drive again.
"""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Optional, Tuple

IMAGES = (".jpg", ".jpeg", ".png")
SKIP = {"bridgework", "backup", "samples", "sets", "multitracks", "ableton project info", "_deleted songs"}
SIZE = 120                                   # px, the longest side (shown at 40, sharp on a Retina screen)
TYPES = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png"}


def _images(d: Path):
    try:
        with os.scandir(d) as it:
            for e in it:
                if e.is_file() and not e.name.startswith(".") and os.path.splitext(e.name)[1].lower() in IMAGES:
                    yield e
    except OSError:
        return


def find(folder: Path) -> Optional[dict]:
    """{"file": path from the song folder, "v": size-mtime} of its artwork: an image in the folder (or a folder
    beside its files, not Bridgework's or a set's own), one called artwork/cover/album first, else the biggest."""
    folder = Path(folder)
    cands = [(e, e.name) for e in _images(folder)]
    try:
        subs = [Path(e.path) for e in os.scandir(folder) if e.is_dir() and e.name.lower() not in SKIP
                and not e.name.startswith((".", "_"))]
    except OSError:
        subs = []
    for d in subs[:20]:
        cands += [(e, f"{d.name}/{e.name}") for e in _images(d)]
    if not cands:
        return None

    def rank(c):
        e, rel = c
        named = bool(re.search(r"art|cover|album|jacket", e.name, re.I))
        try:
            size = e.stat().st_size
        except OSError:
            size = 0
        return (named, "/" not in rel, size)
    e, rel = max(cands, key=rank)
    try:
        st = e.stat()
    except OSError:
        return None
    return {"file": rel, "v": f"{st.st_size}-{st.st_mtime_ns}"}


def _cache_dir() -> Path:
    return Path.home() / "Library" / "Application Support" / "Bridgework" / "Artwork"


def thumbnail(src: Path) -> Tuple[bytes, str]:
    """(bytes, content type) of a small copy of the image, made once and kept on this Mac. Where `sips` isn't
    there (not a Mac), the image itself."""
    src = Path(src)
    st = src.stat()
    key = hashlib.sha1(f"{src}\0{st.st_size}\0{st.st_mtime_ns}\0{SIZE}".encode("utf-8", "surrogateescape")).hexdigest()
    out = _cache_dir() / f"{key}.jpg"
    if out.is_file():
        return out.read_bytes(), "image/jpeg"
    sips = shutil.which("sips") or ("/usr/bin/sips" if Path("/usr/bin/sips").exists() else None)
    if sips:
        out.parent.mkdir(parents=True, exist_ok=True)
        tmp = out.with_name(f".{out.name}.part")
        try:
            r = subprocess.run([sips, "-s", "format", "jpeg", "-s", "formatOptions", "80", "-Z", str(SIZE),
                                str(src), "--out", str(tmp)], capture_output=True, timeout=30)
            if r.returncode == 0 and tmp.is_file():
                tmp.replace(out)
                return out.read_bytes(), "image/jpeg"
        except (OSError, subprocess.SubprocessError):
            pass
        finally:
            if tmp.exists():
                tmp.unlink()
    if st.st_size > 8 * 1024 * 1024:
        raise ValueError("That image is too big to show.")
    return src.read_bytes(), TYPES.get(src.suffix.lower(), "application/octet-stream")
