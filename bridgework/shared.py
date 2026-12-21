"""Working on the shared drive from several Macs at once.

Google Drive syncs files but doesn't know that two people are editing the same
song: if two Macs change one file it keeps both, and one becomes a conflict copy
("lyrics (1).json") without a warning. So Bridgework looks after this itself:

- **Safe writes:** every file is written to a temporary file next to it and then
  swapped in, so Drive never syncs (and nobody ever reads) a half-written file.
- **Editing locks:** whoever has a song open in the Song editor holds its lock
  (`Bridgework/editing.json`: person, Mac, since when). Everyone else gets a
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
import re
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
REQUEST_FILE = "edit-request.json"   # written only by the Mac asking to edit
REQUEST_LIFE = 10 * 60   # an unanswered request is dropped after this
ANSWER_WAIT = 2 * 60     # no answer this long: the asker may take over anyway
QUIET = 3 * 60           # the holder hasn't refreshed this long (asleep, closed): the same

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


# ---- file format -----------------------------------------------------------------------
# Every JSON file the app writes starts with "format": FORMAT. A copy of the app that finds a
# file with a higher number was written by a newer Bridgework: it may still read it, but
# it never writes over it (it could drop things it doesn't know about). Files without a number
# are from before this was added and count as format 0. When the layout of a file changes,
# raise FORMAT and add an upgrade step in UPGRADES for the files that need it.
FORMAT = 2          # 2: lyric layouts are plain names; the built-in "1 Line" is "Default", "2 Line" an ordinary layout
UPGRADES: dict = {}      # {from_format: function(path, data) -> data}, applied in order on read


class NewerFormat(ValueError):
    """A file was written by a newer Bridgework; this copy won't write over it."""

    def __init__(self, path, version: int):
        super().__init__(f"{Path(path).name} was saved by a newer version of Bridgework, so this Mac "
                         "won't change it. Update this Mac (Settings > About & updates) and try again.")
        self.path, self.version = Path(path), version


_FORMAT_RE = re.compile(rb'"format"\s*:\s*(\d+)')


def file_format(path) -> int:
    """The format number a JSON file was written with (0: none, or no file)."""
    try:
        with open(path, "rb") as f:
            head = f.read(256)            # "format" is written first
    except OSError:
        return 0
    m = _FORMAT_RE.search(head)
    return int(m.group(1)) if m else 0


def newer(path) -> bool:
    """Was this file written by a newer Bridgework?"""
    return file_format(path) > FORMAT


def upgrade(path, data):
    """A file's data brought up to this version's format (unchanged if it's current or newer)."""
    v = file_format(path)
    while isinstance(data, dict) and v < FORMAT:
        step = UPGRADES.get(v)
        if step:
            data = step(path, data)
        v += 1
    return data


def write_json(path, data, **kw) -> Path:
    """Write JSON in one step, stamped with this version's format. Refuses (NewerFormat) to
    write over a file a newer Bridgework wrote."""
    v = file_format(path)
    if v > FORMAT:
        raise NewerFormat(path, v)
    if isinstance(data, dict):
        data = {"format": FORMAT, **{k: x for k, x in data.items() if k != "format"}}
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
    return {"person": person or getpass.getuser(), "mac": _MAC, "mac_id": mac_id()}


_MAC_ID = None


def mac_id() -> str:
    """This Mac's own id, made once and kept in its app.json (not on the shared drive). Computer
    names can repeat ("MacBook Pro"), so locks go by this."""
    global _MAC_ID
    if _MAC_ID is None:
        try:
            from .app import load_config, save_config
            cfg = load_config()
            if not cfg.get("mac_id"):
                cfg["mac_id"] = uuid.uuid4().hex[:12]
                save_config(cfg)
            _MAC_ID = str(cfg["mac_id"])
        except Exception:                   # no config to keep it in: good for this run only
            _MAC_ID = "run-" + APP_ID
    return _MAC_ID


def from_earlier_run(lock: Optional[dict]) -> bool:
    """A lock this Mac left from before Bridgework was last restarted. Only one Bridgework runs on
    a Mac at a time, so it's nobody else's: it counts as let go. Locks written before Macs had an
    id go by the Mac's name and the person."""
    if not lock or lock.get("app") == APP_ID:
        return False
    if lock.get("mac_id"):
        return lock["mac_id"] == mac_id()
    me = whoami()
    return lock.get("mac") == me["mac"] and lock.get("person") == me["person"]


# ---- editing locks ---------------------------------------------------------------------

def _read(p: Path) -> Optional[dict]:
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) and d.get("session") else None
    except (OSError, ValueError):
        return None


def same_mac(lock: Optional[dict]) -> bool:
    """A lock written by this Mac (another window or an earlier page load of this run). It's the
    same person at the same computer, so a new window takes it over instead of waiting on it."""
    return bool(lock) and bool(lock.get("mac_id")) and lock["mac_id"] == mac_id()


def is_live(lock: Optional[dict], now: float = None) -> bool:
    return bool(lock) and (now or time.time()) - float(lock.get("beat") or 0) < STALE and not from_earlier_run(lock)


def holder(lock: dict) -> str:
    """'Jess on Worship Mac (since 7:40 PM)'."""
    t = time.localtime(float(lock.get("since") or 0))
    since = time.strftime("%I:%M %p", t).lstrip("0")
    return f"{lock.get('person') or 'Someone'} on {lock.get('mac') or 'another Mac'} (since {since})"


_HELD: set = set()          # lock files this run has written (let go of when Bridgework stops)


def release_all() -> int:
    """Let go of every lock this run still holds: called when Bridgework stops (Quit, Ctrl-C), so
    nobody waits on a song nobody has open. Returns how many."""
    n = 0
    for p in list(_HELD):
        lock = _read(p)
        if lock and lock.get("app") == APP_ID:
            try:
                p.unlink()
                n += 1
            except OSError:
                pass
        _HELD.discard(p)
    return n


class Locks:
    """The editing lock in one folder (a song's Bridgework folder, or Services)."""

    def __init__(self, folder: Path, name: str = LOCK_FILE):
        self.path = Path(folder) / name
        self.req_path = Path(folder) / REQUEST_FILE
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
            if is_live(lock, now) and lock["session"] != session and not force and not same_mac(lock):
                return {"ok": False, "lock": lock}
            mine = lock if lock and lock.get("session") == session and is_live(lock, now) else None
            new = dict(whoami(), session=session, app=APP_ID, since=(mine or {}).get("since") or now,
                       beat=now, what=what or (mine or {}).get("what") or "")
            if (mine or {}).get("declined"):
                new["declined"] = mine["declined"]          # a "no" stays said
            write_json(self.path, new)
            _HELD.add(self.path)
            if (_read(self.req_path) or {}).get("session") == session:
                try:
                    self.req_path.unlink()                    # got it: the request is done
                except OSError:
                    pass
            took = lock if is_live(lock, now) and lock["session"] != session and not same_mac(lock) else None
            return {"ok": True, "lock": new, "took_over": took}

    def refresh(self, session: str) -> dict:
        """Keep a held lock alive. {"ok": False, "lock": ...} if someone took it over."""
        with self._mutex:
            lock = _read(self.path)
            if lock and lock.get("session") != session and is_live(lock):
                return {"ok": False, "lock": lock}
        return self.acquire(session)

    # ---- asking to edit -------------------------------------------------------------------
    # Only the Mac holding the lock writes editing.json (to refresh it, hand it over, or say no);
    # a Mac that wants the song writes only edit-request.json. Google Drive delivers each Mac's
    # files to the others late, so two Macs never write the same file.

    def request(self, session: str) -> dict:
        """Ask the holder for the lock."""
        req = dict(whoami(), session=session, app=APP_ID, at=time.time())
        write_json(self.req_path, req)
        return req

    def my_request(self, session: str) -> Optional[dict]:
        req = _read(self.req_path)
        return req if req and req.get("session") == session else None

    def cancel_request(self, session: str) -> None:
        if self.my_request(session):
            try:
                self.req_path.unlink()
            except OSError:
                pass

    def pending_request(self, session: str) -> Optional[dict]:
        """For the holder: a request from someone else that hasn't been answered or dropped."""
        lock, req = _read(self.path), _read(self.req_path)
        if not req or not lock or lock.get("session") != session or req.get("session") == session:
            return None
        if time.time() - float(req.get("at") or 0) > REQUEST_LIFE:
            return None
        no = lock.get("declined") or {}
        if no.get("session") == req.get("session") and no.get("at") == req.get("at"):
            return None
        return req

    def hand_over(self, session: str, to_session: str, revs: dict = None) -> dict:
        """The holder gives the lock to the Mac that asked. `revs` are the song files'
        revisions as saved, so the new holder can wait until Google Drive has brought them."""
        with self._mutex:
            lock, req = _read(self.path), _read(self.req_path)
            if not lock or lock.get("session") != session:
                return {"ok": False, "error": "This window isn't editing the song any more."}
            if not req or req.get("session") != to_session:
                return {"ok": False, "error": "That request isn't there any more."}
            now = time.time()
            new = {k: req.get(k) for k in ("person", "mac", "session", "app")}
            new.update(since=now, beat=now, what=lock.get("what") or "", handed_by=holder(lock), revs=revs or {})
            write_json(self.path, new)
            return {"ok": True, "lock": new}

    def decline(self, session: str, req_session: str) -> dict:
        with self._mutex:
            lock, req = _read(self.path), _read(self.req_path)
            if not lock or lock.get("session") != session or not req or req.get("session") != req_session:
                return {"ok": False}
            lock = dict(lock, beat=time.time(), declined={"session": req["session"], "at": req.get("at")})
            write_json(self.path, lock)
            return {"ok": True}

    def asker_state(self, session: str) -> dict:
        """For a Mac that doesn't hold the lock: its request, whether it was turned down, and
        whether it may take over anyway (no answer for a while, or the holder has gone quiet)."""
        now, lock, req = time.time(), _read(self.path), self.my_request(session)
        if not is_live(lock, now) or lock.get("session") == session:
            return {}
        no = lock.get("declined") or {}
        declined = bool(req) and no.get("session") == session and no.get("at") == req.get("at")
        quiet = now - float(lock.get("beat") or 0) > QUIET
        waited = bool(req) and not declined and now - float(req.get("at") or 0) > ANSWER_WAIT
        return {"asked": bool(req) and not declined, "declined": declined, "can_force": quiet or waited,
                "quiet": quiet}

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
