"""Working on the shared drive from several Macs at once.

Google Drive syncs files but doesn't know that two people are editing the same
song: if two Macs change one file it keeps both, and one becomes a conflict copy
("lyrics (1).json") without a warning. So Tracks Builder looks after this itself:

- **Safe writes:** every file is written to a temporary file next to it and then
  swapped in, so Drive never syncs (and nobody ever reads) a half-written file.
- **Editing locks:** whoever has a song open in the Song editor holds its lock
  (`Tracks Builder/editing.json`: person, Mac, since when). Everyone else gets a
  read-only view. The lock is refreshed while the editor is open; one that hasn't
  been refreshed for STALE seconds counts as abandoned (a Mac crashed, a lid closed).
  Building a service holds a short lock on that service.
- **Revisions:** each source file's revision is remembered when an editor loads it;
  a save is refused when someone else saved that file in between, instead of
  overwriting their work (Drive may take a minute to sync a lock, so this is the
  safety net).
"""
from __future__ import annotations

import getpass
import hashlib
import json
import os
import socket
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Optional

LOCK_FILE = "editing.json"
STALE = 10 * 60          # seconds without a refresh before a lock counts as abandoned
HEARTBEAT = 60           # how often an open editor refreshes its lock
CHECK = 10               # how often an open editor looks at the lock (someone took over, or let go)

# One id per running app (a Mac can run the app once; each editor window gets its own session).
APP_ID = uuid.uuid4().hex[:12]


# ---- safe writes ------------------------------------------------------------------------

def write_bytes(path, data: bytes) -> Path:
    """Write a file in one step: a temporary file beside it, flushed, then swapped in."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tbtmp")
    try:
        with open(tmp, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass
    return path


def write_text(path, text: str, encoding: str = "utf-8") -> Path:
    return write_bytes(path, text.encode(encoding))


def write_json(path, data, **kw) -> Path:
    kw.setdefault("indent", 1)
    return write_text(path, json.dumps(data, **kw))


# ---- who is working --------------------------------------------------------------------

def _computer_name() -> str:
    if sys.platform == "darwin":
        try:
            out = subprocess.run(["scutil", "--get", "ComputerName"], capture_output=True, text=True,
                                 timeout=2).stdout.strip()
            if out:
                return out
        except (OSError, subprocess.SubprocessError):
            pass
    return socket.gethostname().split(".")[0] or "this Mac"


_MAC = None


def whoami(person: str = "") -> dict:
    """The person (from Settings, else the Mac's user name) and this Mac's name."""
    global _MAC
    if _MAC is None:
        _MAC = _computer_name()
    if not person:
        try:
            from .app import load_config
            person = str(load_config().get("person") or "").strip()
        except Exception:
            person = ""
    return {"person": person or getpass.getuser(), "mac": _MAC}


# ---- editing locks ---------------------------------------------------------------------

def _read(p: Path) -> Optional[dict]:
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) and d.get("session") else None
    except (OSError, ValueError):
        return None


def is_live(lock: Optional[dict], now: float = None) -> bool:
    return bool(lock) and (now or time.time()) - float(lock.get("beat") or 0) < STALE


def holder(lock: dict) -> str:
    """'Jess on Worship Mac (since 7:40 PM)'."""
    t = time.localtime(float(lock.get("since") or 0))
    since = time.strftime("%I:%M %p", t).lstrip("0")
    return f"{lock.get('person') or 'Someone'} on {lock.get('mac') or 'another Mac'} (since {since})"


class Locks:
    """The editing lock in one folder (a song's Tracks Builder folder, or Services)."""

    def __init__(self, folder: Path, name: str = LOCK_FILE):
        self.path = Path(folder) / name
        self._mutex = threading.Lock()

    def current(self) -> Optional[dict]:
        """The lock if someone holds it now (abandoned locks count as free)."""
        lock = _read(self.path)
        return lock if is_live(lock) else None

    def other(self, session: str) -> Optional[dict]:
        """The live lock if someone other than `session` holds it."""
        lock = self.current()
        return lock if lock and lock.get("session") != session else None

    def other_app(self) -> Optional[dict]:
        """The live lock if it's held from another Mac (or another copy of the app)."""
        lock = self.current()
        return lock if lock and lock.get("app") != APP_ID else None

    def acquire(self, session: str, force: bool = False, what: str = "") -> dict:
        """Take the lock for `session` (or refresh it). Returns {"ok": True, "lock": ...}
        or {"ok": False, "lock": <the other holder>} when someone else has it and
        `force` isn't set."""
        with self._mutex:
            now = time.time()
            lock = _read(self.path)
            if is_live(lock, now) and lock["session"] != session and not force:
                return {"ok": False, "lock": lock}
            mine = lock if lock and lock.get("session") == session and is_live(lock, now) else None
            new = dict(whoami(), session=session, app=APP_ID, since=(mine or {}).get("since") or now,
                       beat=now, what=what or (mine or {}).get("what") or "")
            write_json(self.path, new)
            took = lock if is_live(lock, now) and lock["session"] != session else None
            return {"ok": True, "lock": new, "took_over": took}

    def refresh(self, session: str) -> dict:
        """Keep a held lock alive. {"ok": False, "lock": ...} if someone took it over."""
        with self._mutex:
            lock = _read(self.path)
            if lock and lock.get("session") != session and is_live(lock):
                return {"ok": False, "lock": lock}
        return self.acquire(session)

    def release(self, session: str) -> None:
        with self._mutex:
            lock = _read(self.path)
            if lock and lock.get("session") == session:
                try:
                    self.path.unlink()
                except OSError:
                    pass


class Busy(Exception):
    """Someone else holds the lock; the message says who."""

    def __init__(self, lock: dict, doing: str):
        super().__init__(f"{holder(lock)} is {doing}. Try again when they're done.")
        self.lock = lock


# ---- revisions -------------------------------------------------------------------------

def revision(path) -> str:
    """A short fingerprint of a file's contents ('' when it doesn't exist)."""
    try:
        return hashlib.sha1(Path(path).read_bytes()).hexdigest()[:12]
    except OSError:
        return ""


class Conflict(Exception):
    """A file changed on disk since this editor loaded it."""

    def __init__(self, kind: str, label: str):
        super().__init__(f"Someone else saved this song's {label} since you opened it, so your change "
                         "wasn't saved (it would have replaced theirs). Reload to see their version.")
        self.kind = kind
