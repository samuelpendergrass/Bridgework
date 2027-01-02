"""Saved MIDI controllers (Settings > Controllers): what each pad or button sends and what it does in a service's Live set.

Config/settings.json "controllers": {"list": [controller, ...], "default": its id, or "none"}. A controller is
{"id", "name", "model", "controls": [{"id", "type": "note" or "cc", "channel": 1 to 16, "number": 0 to 127 or None while it
isn't known, "does"}]}. `does` is a song's number ("1" to "9", the same as its key), "0" for the Call to Worship (its key
too), "play", "stop", or "" for nothing; one control each. A model is a ready-made one (MODELS, drawn by controllers.js),
"grid" (pads laid out "across" and "down") or "photo" ("picture", a file in Config/Controllers, and each control's x and y
on it, 0 to 1). A service picks one in service.json `production.controller` (an id, or "none" for the keyboard only);
without that it's the default. service.build writes it into the set.
"""
from __future__ import annotations

import copy
import hashlib
import re
from pathlib import Path
from typing import Dict, List, Optional

SONGS = 9                           # keys and controls stop at song 9
DOES = [str(n) for n in range(1, SONGS + 1)] + ["play", "stop", "0"]
NONE = "none"                       # no controller: the computer's keyboard only
FOLDER = "Controllers"              # Config/Controllers: photos of controllers
MOST = 128                          # controls on one controller
PICTURE_SIZE = 8 << 20


def _pads(banks: Dict[str, int], count: int, channel: int, does: Dict[int, str]) -> List[dict]:
    return [{"id": f"{b}{i + 1}", "type": "note", "channel": channel, "number": first + i, "does": does.get(first + i, "")}
            for b, first in banks.items() for i in range(count)]


# songs 1 to 4 on one row and 5 to 8 on the row below, as in the Christmas Eve 2026 set
_ROWS = {40: "1", 41: "2", 42: "3", 43: "4", 36: "5", 37: "6", 38: "7", 39: "8", 44: "9", 48: "play", 49: "stop"}
_NANO = [("S", 32, 8), ("M", 48, 8), ("R", 64, 8)]
_NANO_DOES = {**{32 + i: str(i + 1) for i in range(8)}, 48: "9", 41: "play", 42: "stop"}
_NANO_KEYS = {"play": 41, "stop": 42, "rew": 43, "ff": 44, "rec": 45, "cycle": 46, "tprev": 58, "tnext": 59, "mset": 60,
              "mprev": 61, "mnext": 62}

# what each sends as it comes out of the box
MODELS = {
    "mpd218": {"name": "Akai MPD218", "controls": _pads({"A": 36, "B": 52, "C": 68}, 16, 10, _ROWS)},
    "mpkmini3": {"name": "Akai MPK mini", "sub": "mk3 or IV", "controls": _pads({"A": 36, "B": 44}, 8, 10, _ROWS)},
    "mpkmini2": {"name": "Akai MPK mini", "sub": "mk2", "controls": _pads({"A": 44, "B": 32}, 8, 1, {
        48: "1", 49: "2", 50: "3", 51: "4", 44: "5", 45: "6", 46: "7", 47: "8", 32: "9", 36: "play", 37: "stop"})},
    "nanokontrol2": {"name": "Korg nanoKONTROL2", "controls": [
        {"id": i, "type": "cc", "channel": 1, "number": n, "does": _NANO_DOES.get(n, "")}
        for i, n in [(f"{r}{k + 1}", first + k) for r, first, count in _NANO for k in range(count)] + list(_NANO_KEYS.items())]},
}


def says(does: str) -> str:
    return {"play": "Play", "stop": "Stop", "0": "Call to Worship"}.get(does, f"Song {does}")


def _whole(v, low: int, high: int, what: str) -> int:
    try:
        n = int(str(v).strip())
    except ValueError:
        n = low - 1
    if isinstance(v, bool) or not low <= n <= high:
        raise ValueError(f"{what} must be a number from {low} to {high}.")
    return n


def clean_one(raw) -> dict:
    """One controller, checked; ValueError says what's wrong."""
    if not isinstance(raw, dict) or not isinstance(raw.get("controls"), list):
        raise ValueError("That controller can't be read.")
    name = re.sub(r"\s+", " ", str(raw.get("name") or "")).strip()[:40]
    if not name:
        raise ValueError("Give every controller a name.")
    model = raw.get("model")
    if model not in MODELS and model not in ("grid", "photo"):
        raise ValueError(f"{name}: unknown kind of controller.")
    cid = str(raw.get("id") or "")
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,40}", cid) or cid == NONE:
        raise ValueError(f"{name} has no valid id.")
    out = {"id": cid, "name": name, "model": model}
    if model == "grid":
        out.update(across=_whole(raw.get("across"), 1, 16, f"{name}: across"), down=_whole(raw.get("down"), 1, 8, f"{name}: down"))
    if model == "photo":
        out["picture"] = str(raw.get("picture") or "")
        if not re.fullmatch(r"[0-9a-f]{16}\.(jpg|png)", out["picture"]):
            raise ValueError(f"{name} has no picture.")
    if len(raw["controls"]) > MOST:
        raise ValueError(f"{name} has more than {MOST} pads and buttons.")
    controls, ids, does, sends = [], set(), {}, {}
    for c in raw["controls"]:
        if not isinstance(c, dict) or not re.fullmatch(r"[A-Za-z0-9]{1,12}", str(c.get("id") or "")) or c["id"] in ids:
            raise ValueError(f"{name} can't be read.")
        ids.add(c["id"])
        number = c.get("number")
        number = None if number is None or not str(number).strip() else _whole(number, 0, 127, f"{name}: the number a pad sends")
        one = {"id": c["id"], "type": "cc" if c.get("type") == "cc" else "note",
               "channel": _whole(c.get("channel"), 1, 16, f"{name}: the MIDI channel"), "number": number,
               "does": str(c.get("does") or "")}
        if model == "photo":
            try:
                one.update({k: round(min(max(float(c[k]), 0.0), 1.0), 4) for k in "xy"})
            except (KeyError, TypeError, ValueError):
                raise ValueError(f"{name} can't be read.") from None
        if one["does"]:
            if one["does"] not in DOES:
                raise ValueError(f"{name} can't be read.")
            if one["does"] in does:
                raise ValueError(f"{name}: two pads are set to {says(one['does'])}.")
            does[one["does"]] = True
            sent = (one["type"], one["channel"], number)
            if number is not None and sent in sends:
                raise ValueError(f"{name}: {says(sends[sent])} and {says(one['does'])} are on pads that send the same "
                                 f"{'CC' if one['type'] == 'cc' else 'note'}, {number}.")
            sends[sent] = one["does"]
        controls.append(one)
    return {**out, "controls": controls}


def clean(raw) -> dict:
    """The saved setting, checked: {"list": [...], "default": an id in it or "none"}."""
    if not isinstance(raw, dict) or not isinstance(raw.get("list"), list):
        raise ValueError("The controllers can't be read.")
    got = [clean_one(c) for c in raw["list"]]
    names = [c["name"].lower() for c in got]
    for c in got:
        if names.count(c["name"].lower()) > 1:
            raise ValueError(f"Two controllers are called {c['name']}. Give one another name.")
    if len({c["id"] for c in got}) < len(got):
        raise ValueError("The controllers can't be read.")
    default = str(raw.get("default") or "")
    if default != NONE and default not in [c["id"] for c in got]:
        default = got[0]["id"] if got else NONE
    return {"list": got, "default": default}


def new(model: str) -> dict:
    m = MODELS[model]
    return {"id": model, "name": m["name"], "model": model, "controls": copy.deepcopy(m["controls"])}


def built_in(song_notes=None) -> dict:
    """Before any are saved: the MPD218, with the song notes typed in an earlier version's Settings > Controllers."""
    pad = new("mpd218")
    notes = song_notes.get("notes") if isinstance(song_notes, dict) else None
    if isinstance(notes, list) and len(notes) == SONGS:
        was = {c["does"]: c for c in pad["controls"] if c["does"]}
        by = {c["number"]: c for c in pad["controls"]}
        for c in pad["controls"]:
            c["channel"] = song_notes.get("channel")
            c["does"] = "" if c["does"] in DOES[:SONGS] else c["does"]
        for i, n in enumerate(notes, 1):
            if n is not None:
                c = by.get(n)
                if c is None:               # a note this one's pads don't send: on the song's usual pad
                    c = was[str(i)]
                    c["number"] = n
                c["does"] = str(i)
    return {"list": [pad], "default": pad["id"]}


def load(settings: dict) -> dict:
    """What's saved, or the built-in one. A file broken by hand gives the built-in one too."""
    for get in (lambda: settings["controllers"], lambda: built_in(settings.get("song_notes"))):
        try:
            return clean(get())
        except (KeyError, TypeError, ValueError):
            pass
    return built_in()


def pick(settings: dict, state: Optional[dict]) -> Optional[dict]:
    """The controller a service's set is made for; None for the keyboard only. One that's gone is the default."""
    got = load(settings)
    want = ((state or {}).get("production") or {}).get("controller")
    by = {c["id"]: c for c in got["list"]}
    if want == NONE:
        return None
    return by.get(want) or by.get(got["default"])


def sent(controller: Optional[dict]) -> Dict[str, dict]:
    """What it does -> the control that does it, for those whose message is known."""
    return {c["does"]: c for c in (controller or {}).get("controls", []) if c["does"] and c["number"] is not None}


def save_picture(config: Path, data: bytes) -> str:
    """Keep a photo in Config/Controllers, named by what's in it; the name."""
    kind = "jpg" if data[:3] == b"\xff\xd8\xff" else "png" if data[:8] == b"\x89PNG\r\n\x1a\n" else ""
    if not kind or len(data) > PICTURE_SIZE:
        raise ValueError("That isn't a picture Bridgework can use. Try a JPEG or PNG.")
    name = f"{hashlib.sha256(data).hexdigest()[:16]}.{kind}"
    f = Path(config) / FOLDER / name
    if not f.exists():
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(data)
    return name


def picture(config: Path, name: str) -> Optional[Path]:
    f = Path(config) / FOLDER / name
    return f if re.fullmatch(r"[0-9a-f]{16}\.(jpg|png)", name) and f.is_file() else None
