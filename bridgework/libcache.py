"""What the Library knew about each song when it last opened, kept on this Mac.

Opening the Library reads every song's sets, settings and lyrics. On Google Drive a file that isn't on
this Mac is downloaded to be read, so with most of the Library online only, opening it again after the
app restarts meant fetching all of that again. Here each song's Library entry is kept with a fingerprint
of its folder: every file's path, size and modified time, which Drive answers without downloading
anything. While the fingerprint is the same, the entry is used as it is.

Kept in ~/Library/Application Support/Bridgework/library-cache.json (this Mac only, never the shared
drive). What changes from moment to moment isn't kept: whether the files are on this Mac, who has the
song open, a download or a lyrics import in progress.
"""
from __future__ import annotations

import hashlib
import json
import os
import threading
from pathlib import Path
from typing import Optional

VERSION = 2                 # bump when a Library entry changes shape, so old entries are read again
FILE = "library-cache.json"
# written while a song is open or while the editor draws it; they don't change what the Library shows
SKIP_FILES = {"editing.json", "edit-request.json", ".DS_Store"}
SKIP_DIRS = {"peaks", "Logs", ".git"}
LIVE = ("folder", "group", "borrowed", "files", "pinned", "editing", "downloading", "importing", "added")    # worked out every time

_lock = threading.Lock()
_mem: Optional[dict] = None


def path() -> Path:
    return Path.home() / "Library" / "Application Support" / "Bridgework" / FILE


def fingerprint(folder: Path) -> str:
    """Every file under the song's folder by path, size and modified time (metadata only: nothing is read)."""
    folder = Path(folder)
    h = hashlib.sha1()
    rows = []
    for root, dirs, files in os.walk(folder):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        for f in files:
            if f in SKIP_FILES:
                continue
            p = os.path.join(root, f)
            try:
                st = os.stat(p)
            except OSError:
                continue
            rows.append(f"{os.path.relpath(p, folder)}\0{st.st_size}\0{st.st_mtime_ns}")
    for r in sorted(rows):
        h.update(r.encode("utf-8", "surrogateescape"))
        h.update(b"\n")
    return h.hexdigest()


def _load() -> dict:
    global _mem
    if _mem is None:
        try:
            d = json.loads(path().read_text(encoding="utf-8"))
            _mem = d if isinstance(d, dict) and d.get("v") == VERSION else {}
        except (OSError, ValueError):
            _mem = {}
        _mem.setdefault("v", VERSION)
        _mem.setdefault("songs", {})
    return _mem


def get(key: str, fp: str) -> Optional[dict]:
    """The kept entry for a song (its folder path in the Library), if its fingerprint still matches."""
    with _lock:
        got = _load()["songs"].get(key)
    if isinstance(got, dict) and got.get("fp") == fp and isinstance(got.get("entry"), dict):
        return got
    return None


def put(key: str, fp: str, entry: dict, extra: dict) -> None:
    keep = {k: v for k, v in entry.items() if k not in LIVE}
    with _lock:
        _load()["songs"][key] = {"fp": fp, "entry": keep, **extra}


def memo(kind: str, key: str, value=None):
    """A small fact about one file kept by its path, size and modified time (a set's tempo): with `value`,
    keep it; without, the kept one or None. Saved with the rest at the end of a Library read."""
    with _lock:
        box = _load().setdefault(kind, {})
        if value is None:
            return box.get(key)
        box[key] = value
        return value


def mark_checked(key: str) -> None:
    """The folder's sets were looked at for lyrics to import (kept until the folder changes)."""
    with _lock:
        got = _load()["songs"].get(key)
        if not isinstance(got, dict) or got.get("checked"):
            return
        got["checked"] = True
        _write(_load())


def save(keys) -> None:
    """Write the cache, keeping only the songs the Library has now."""
    with _lock:
        d = _load()
        d["songs"] = {k: v for k, v in d["songs"].items() if k in set(keys)}
        _write(d)


def _write(d: dict) -> None:
    try:
        path().parent.mkdir(parents=True, exist_ok=True)
        tmp = path().with_name(FILE + ".part")
        tmp.write_text(json.dumps(d), encoding="utf-8")
        os.replace(tmp, path())
    except OSError:
        pass


def forget() -> None:
    """Drop what's kept (the next Library read starts over)."""
    global _mem
    with _lock:
        _mem = {"v": VERSION, "songs": {}}
        try:
            path().unlink()
        except OSError:
            pass
