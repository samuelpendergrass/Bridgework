"""A guitarist's pedalboard, read from the setlist file they export from Line 6's HX Edit (.hls): its presets in order and
the snapshots in each, by name. Cues pick a sound by name from it ("snapshot" in cues.py), so the board can be laid out any
way, and a newer export changes the numbers that are sent, not the cues.

A board is {"file", "at", "bank", "presets": [{"n": 9, "name": "Angels", "snaps": ["Clean", "Lead", "", ...]}]}: `n` is the
program it answers to (its place in the setlist, from 0), `snaps` its eight snapshots ("" = not used), `bank` the setlist's
own place on the Helix (0 to 7), or None to stay in the one it's on. The one every song uses is Config/Boards/<device>.json;
a service can bring its own (service.json production.boards).

The file: JSON with the setlist in `encoded_data`, base64 of zlib-compressed JSON holding a `presets` list in setlist order.
Written from others' notes on the format and single-preset files, not yet checked with a real setlist export.
"""
from __future__ import annotations

import base64
import binascii
import json
import re
import time
import unicodedata
import zlib
from pathlib import Path
from typing import List, Optional

from . import shared

FOLDER = "Boards"
SNAPSHOTS = 8
SNAPSHOT_CC = 69            # a Helix picks a snapshot by this controller, 0 to 7
LAST = 127
MOST = 64 << 20             # bytes a setlist can unpack to
PLAIN = re.compile(r"snapshot \d", re.I)      # what a snapshot is called until it's named


def _dict(v) -> dict:
    return v if isinstance(v, dict) else {}


def _name(v, most: int = 60) -> str:
    return re.sub(r"\s+", " ", v).strip()[:most] if isinstance(v, str) else ""


def _preset(n: int, p) -> Optional[dict]:
    """One preset of the setlist, or None for an empty slot."""
    p = _dict(p)
    tone = _dict(p.get("tone"))
    if not any(k.startswith("block") for d in ("dsp0", "dsp1") for k in _dict(tone.get(d))):
        return None
    snaps = []
    for k in range(SNAPSHOTS):
        s = _dict(tone.get(f"snapshot{k}"))
        name = _name(s.get("@name"))
        used = bool(name) and (s.get("@valid") is True or not PLAIN.fullmatch(name))
        snaps.append(name if used else "")
    if not any(snaps):
        snaps[0] = "Snapshot 1"
    return {"n": n, "name": _name(_dict(p.get("meta")).get("name")) or f"Preset {slot(n)}", "snaps": snaps}


def read(text: str, file: str = "") -> dict:
    """The board in a .hls file's text. ValueError, in words for the person, when it isn't one."""
    bad = ValueError("That isn't a Helix setlist. In HX Edit, export the whole setlist (a .hls file) and pick that.")
    try:
        data = _dict(json.loads(text))
    except ValueError:
        raise bad
    if "encoded_data" in data:
        try:
            unpack = zlib.decompressobj()
            raw = unpack.decompress(base64.b64decode(data["encoded_data"]), MOST)
            if unpack.unconsumed_tail:
                raise bad
            data = _dict(json.loads(raw.decode("utf-8", "replace").rstrip("\0")))
        except (TypeError, ValueError, binascii.Error, zlib.error):
            raise bad
    if not isinstance(data.get("presets"), list):
        if "tone" in data or "tone" in _dict(data.get("data")):
            raise ValueError("That's one preset. It doesn't say where it sits on the board, so export the whole setlist "
                             "from HX Edit (a .hls file) and pick that.")
        raise bad
    presets = [x for n, p in enumerate(data["presets"][:LAST + 1]) if (x := _preset(n, p))]
    if not presets:
        raise ValueError("Every preset in that setlist is empty.")
    return {"file": _name(file, 120), "at": time.strftime("%Y-%m-%d"), "bank": None, "presets": presets}


def clean(raw) -> Optional[dict]:
    """A board as saved, or None."""
    raw, out, seen = _dict(raw), [], set()
    for p in raw.get("presets") if isinstance(raw.get("presets"), list) else []:
        p = _dict(p)
        n, snaps = p.get("n"), p.get("snaps")
        if type(n) is not int or not 0 <= n <= LAST or n in seen or not isinstance(snaps, list):
            continue
        seen.add(n)
        out.append({"n": n, "name": _name(p.get("name")) or f"Preset {slot(n)}", "snaps": ([_name(s) for s in snaps] + [""] * SNAPSHOTS)[:SNAPSHOTS]})
    bank = raw.get("bank")
    return {"file": _name(raw.get("file"), 120), "at": _name(raw.get("at"), 20), "bank": bank if type(bank) is int and 0 <= bank <= 7 else None,
            "presets": sorted(out, key=lambda p: p["n"])} if out else None


def slot(n: int) -> str:
    """A preset's place as the Helix shows it: 0 is 01A, 5 is 02B."""
    return f"{n // 4 + 1:02d}{'ABCD'[n % 4]}"


# ---- kept with the devices -------------------------------------------------------------

def _path(config: Path, device: str) -> Path:
    return Path(config) / FOLDER / (re.sub(r"[^\w-]", "", device) + ".json")


def load(config: Path, device: str) -> Optional[dict]:
    try:
        return clean(json.loads(_path(config, device).read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return None


def save(config: Path, device: str, board) -> Optional[dict]:
    p, got = _path(config, device), clean(board)
    if got:
        p.parent.mkdir(parents=True, exist_ok=True)
        shared.write_json(p, got, ensure_ascii=False)
    else:
        p.unlink(missing_ok=True)
    return got


# ---- finding a sound by name -----------------------------------------------------------

def _plain(s: str) -> str:
    s = unicodedata.normalize("NFKD", re.sub(r"\(.*?\)|\[.*?\]", " ", str(s or "")))
    return " ".join(re.findall(r"[a-z0-9]+", "".join(c for c in s if not unicodedata.combining(c)).replace("'", "").replace("’", "").lower()))


def by_name(board: dict, name: str, n: int) -> Optional[dict]:
    """The preset with this name; where two have it, the one still in the same place."""
    got = [p for p in board["presets"] if p["name"].lower() == str(name or "").lower()]
    return next((p for p in got if p["n"] == n), got[0] if got else None)


def for_song(board: Optional[dict], title: str) -> Optional[dict]:
    """The preset named for a song, if just one is. A Helix name holds 16 letters, so a long title is cut short."""
    want = _plain(title)
    if not board or not want:
        return None
    names = [(p, _plain(p["name"])) for p in board["presets"]]
    for fits in (lambda n: n == want, lambda n: len(n) >= 5 and (want.startswith(n) or n.startswith(want + " "))):
        got = [p for p, n in names if fits(n)]
        if got:
            return got[0] if len(got) == 1 else None
    return None


def find(board: Optional[dict], v: dict, instead: Optional[dict] = None, song: Optional[dict] = None) -> tuple:
    """(preset, snapshot number, "") for a cue's {preset, snap, p, s}, or (None, None, why it can't be sent). `instead`: the
    preset a service picked for the song, `song`: the one named for it, used when the cue's own isn't there. With no board,
    the numbers it had when it was made."""
    if not board:
        return {"n": v["p"], "name": v["preset"]}, v["s"], ""
    p = instead or by_name(board, v["preset"], v["p"]) or song
    name = v["snap"].lower()
    at = lambda q: [k for k, s in enumerate(q["snaps"]) if s and s.lower() == name]
    if p is None:                                     # a sound with a name of its own, in a board laid out as one long run
        got = [(q, k) for q in board["presets"] for k in at(q)] if not PLAIN.fullmatch(name) else []
        return (*got[0], "") if len(got) == 1 else (None, None, f"the board has no preset called {v['preset']}" if v["preset"] else
                                                          f"the board has no preset for this song, and {'more than one' if got else 'no'} {v['snap']}")
    got = at(p)
    if not got:
        return None, None, f"{slot(p['n'])} {p['name']} has no snapshot called {v['snap'] or 'that'}"
    return p, v["s"] if v["s"] in got else got[0], ""
