"""Which folders are kept offline on this Mac: Finder's Offline access > Available offline, for Google Drive.

Google Drive keeps these pins in its own database, not on the folder. The com.apple.fileprovider.pinned
attribute some folders carry isn't the pin: a pinned folder can lack it, and setting it by hand pins nothing.
Google doesn't document the database, so anything that can't be read is None (not known), never "not pinned".
It's only ever opened read only.
"""
from __future__ import annotations

import ctypes
import os
import sqlite3
import sys
import urllib.parse
from contextlib import closing
from pathlib import Path
from typing import Optional

ID_ATTR = b"com.google.drivefs.item-id#S"        # a file or folder's Google Drive id, put on it by Drive
PIN_KEY = "explicitly-pinned-folder"             # 1 pinned; 0 or no entry not


def base() -> Path:
    return Path.home() / "Library" / "Application Support" / "Google" / "DriveFS"


def pinned_ids() -> Optional[set]:
    """The Drive ids of every pinned folder, or None when Drive's database isn't here or can't be read."""
    out: set = set()
    try:
        found = sorted(base().glob("*/metadata_sqlite_db"))      # one per signed-in account
        for db in found:
            uri = "file:" + urllib.parse.quote(str(db)) + "?mode=ro"
            with closing(sqlite3.connect(uri, uri=True, timeout=2)) as con:
                out.update(r[0] for r in con.execute(
                    "SELECT i.id FROM item_properties p JOIN items i ON i.stable_id = p.item_stable_id "
                    "WHERE p.key = ? AND CAST(p.value AS TEXT) = '1'", (PIN_KEY,)))
    except (OSError, sqlite3.Error):
        return None
    return out if found else None


def drive_id(path: Path) -> Optional[str]:
    """A folder's Google Drive id, or None when it has none (not in Google Drive, or not uploaded yet)."""
    if sys.platform != "darwin":
        return None
    try:
        get = ctypes.CDLL(None, use_errno=True).getxattr          # Python has no os.getxattr on a Mac
        get.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_uint32, ctypes.c_int]
        get.restype = ctypes.c_ssize_t
        buf = ctypes.create_string_buffer(512)
        n = get(os.fsencode(str(path)), ID_ATTR, buf, len(buf), 0, 0)
    except (OSError, AttributeError):
        return None
    return buf.raw[:n].decode("utf-8", "replace").strip("\0\n ") or None if n > 0 else None


def is_pinned(folder: Path, pins: Optional[set]) -> Optional[bool]:
    """Whether a folder, or any folder above it, is pinned. None when that can't be known.
    `pins` is what pinned_ids() gave, so a list of songs reads the database once."""
    if pins is None:
        return None
    folder = Path(folder).resolve()
    own = drive_id(folder)
    if own in pins or any(drive_id(p) in pins for p in folder.parents):
        return True
    return False if own else None
