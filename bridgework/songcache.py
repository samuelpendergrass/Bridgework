"""What opening a service reads from each song, kept on this Mac so it isn't fetched from Drive again.

A service (or the Library's plan view) reads a lot from every song it plays: the MultiTracks set (a
compressed XML file), the song's lyrics, arrangements and mixes. On Google Drive a song that isn't
downloaded is fetched file by file to be read, so a service of ten songs could mean dozens of downloads
before anything showed.

Here the results are kept with a fingerprint of the song's folder (every file's path, size and modified
time: `libcache.fingerprint`, which Drive answers without downloading anything). While the fingerprint is
the same the kept result is used; when anything in the folder changes, the song is read again. So is
every song after an app update (`READER`): the new version may read the same files differently.

Two kinds of thing are kept:
  * `read_multitracks`: the parsed song, in memory and as a file in Application Support/Bridgework/songs/.
  * `facts`: the small things a service shows about a song (lyrics, arrangements, mixes, file list), as JSON.

This Mac only, never the shared drive. What changes from moment to moment (how much is downloaded) is
not kept: callers work it out from the file list each time.
"""
from __future__ import annotations

import contextlib
import copy
import dataclasses
import hashlib
import json
import logging
import os
import pickle
import threading
from pathlib import Path
from typing import Callable, Optional

from . import __version__, libcache

log = logging.getLogger(__name__)

VERSION = 2                 # bump when what's kept changes shape, so old results are read again
FACTS_FILE = "song-facts.json"


def _reader() -> str:
    """Names the code that read a song: the app's version, plus the source itself when Bridgework runs from
    it (its version never changes there; the packaged app has no source files and is stamped per release)."""
    h = hashlib.sha1(__version__.encode())
    for p in sorted(Path(__file__).parent.glob("*.py")):
        h.update(p.name.encode() + b"\0" + p.read_bytes())
    return h.hexdigest()[:12]


READER = _reader()          # worked out once: the code that is running, even if the files change under it
KEEP_FILES = 300            # parsed songs kept on disk; the oldest go first

_lock = threading.Lock()
_songs: dict = {}           # (folder, set name, edits) -> (fingerprint, Song)
_facts: Optional[dict] = None


def _support() -> Path:
    return libcache.path().parent


def _schema() -> str:
    """Changes with the app (READER), and when the Song, Stem or Section classes gain, lose or rename a
    field, so an older kept song is never loaded into newer code."""
    from . import song_import as si
    parts = [str(VERSION), READER]
    for cls in (si.Song, si.Stem, si.Section):
        parts.append(cls.__name__ + ":" + ",".join(f.name for f in dataclasses.fields(cls)))
    return hashlib.sha1("|".join(parts).encode()).hexdigest()[:12]


_one = threading.local()


@contextlib.contextmanager
def one_look():
    """Within this block (one request), each song folder's fingerprint is worked out once. Opening a service
    asks for it several times a song (its facts, its set read for the checks and again for the preview), and
    each time lists every file in the song's folder on the Drive."""
    outer = getattr(_one, "fps", None)
    if outer is None:
        _one.fps = {}
    try:
        yield
    finally:
        if outer is None:
            _one.fps = None


def fingerprint(folder: Path) -> Optional[str]:
    memo = getattr(_one, "fps", None)
    key = str(folder)
    if memo is not None and key in memo:
        return memo[key]
    try:
        fp = libcache.fingerprint(Path(folder))
    except OSError:
        fp = None
    if memo is not None:
        memo[key] = fp
    return fp


# --- the parsed song ---------------------------------------------------------------

def _song_file(key: tuple) -> Path:
    return _support() / "songs" / (hashlib.sha1(repr(key).encode("utf-8", "surrogateescape")).hexdigest() + ".pkl")


def read_multitracks(folder: Path, als_name: Optional[str], edits: bool, read: Callable):
    """`read()` (the real, slow read of the song), or the kept result while the folder hasn't changed.
    Always a copy: callers change the songs they get."""
    folder = Path(folder)
    fp = fingerprint(folder)
    if fp is None:
        return read()
    key = (str(folder), als_name, bool(edits))
    with _lock:
        hit = _songs.get(key)
    if hit and hit[0] == fp:
        return copy.deepcopy(hit[1])
    schema = _schema()
    f = _song_file(key)
    try:
        with open(f, "rb") as fh:
            got = pickle.load(fh)
        if got.get("schema") == schema and got.get("fp") == fp:
            with _lock:
                _songs[key] = (fp, got["song"])
            return copy.deepcopy(got["song"])
    except Exception:       # missing, half written, or from other code: read the song again
        pass
    song = read()
    with _lock:
        _songs[key] = (fp, copy.deepcopy(song))
    try:
        f.parent.mkdir(parents=True, exist_ok=True)
        tmp = f.with_suffix(".part")
        with open(tmp, "wb") as fh:
            pickle.dump({"schema": schema, "fp": fp, "song": song}, fh, protocol=pickle.HIGHEST_PROTOCOL)
        os.replace(tmp, f)
        _prune(f.parent)
    except Exception:
        log.debug("couldn't keep %s", folder, exc_info=True)
    return song


def _prune(box: Path) -> None:
    try:
        kept = sorted((p for p in box.glob("*.pkl")), key=lambda p: p.stat().st_mtime)
        for p in kept[:max(0, len(kept) - KEEP_FILES)]:
            p.unlink()
    except OSError:
        pass


# --- small facts ---------------------------------------------------------------------

def _facts_path() -> Path:
    return _support() / FACTS_FILE


def _facts_version() -> str:
    return f"{VERSION}-{READER}"


def _load_facts() -> dict:
    global _facts
    if _facts is None:
        try:
            d = json.loads(_facts_path().read_text(encoding="utf-8"))
            _facts = d if isinstance(d, dict) and d.get("v") == _facts_version() else {}
        except (OSError, ValueError):
            _facts = {}
        _facts.setdefault("v", _facts_version())
        _facts.setdefault("songs", {})
    return _facts


def facts(folder: Path, compute: Callable[[], dict]) -> dict:
    """`compute()` (a JSON-friendly dict about one song), or the kept one while the folder hasn't changed."""
    folder = Path(folder)
    fp = fingerprint(folder)
    if fp is None:
        return compute()
    key = str(folder)
    with _lock:
        got = _load_facts()["songs"].get(key)
    if isinstance(got, dict) and got.get("fp") == fp and isinstance(got.get("facts"), dict):
        return got["facts"]
    out = compute()
    with _lock:
        d = _load_facts()
        d["songs"][key] = {"fp": fp, "facts": out}
        _save_facts(d)
    return out


def _save_facts(d: dict) -> None:
    try:
        _facts_path().parent.mkdir(parents=True, exist_ok=True)
        tmp = _facts_path().with_suffix(".part")
        tmp.write_text(json.dumps(d), encoding="utf-8")
        os.replace(tmp, _facts_path())
    except OSError:
        pass


def forget() -> None:
    """Drop everything kept (the next open reads every song again)."""
    global _facts
    with _lock:
        _songs.clear()
        _facts = {"v": _facts_version(), "songs": {}}
        try:
            _facts_path().unlink()
        except OSError:
            pass
        try:
            for p in (_support() / "songs").glob("*.pkl"):
                p.unlink()
        except OSError:
            pass
