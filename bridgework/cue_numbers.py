"""What a cue sends when its device has "Service cues" in a service (the app's words; "Song cues" are sent as saved).

A device either calls what's saved with each song ("song", the same numbers every week), or has sounds or looks made for one
service, in order ("set"). Then the numbers belong to the service: the cues stay on the same sections, and each different
one gets the next number. A device says which it usually does, and how it counts (Config/settings.json cue_devices: `mode`,
`set`); a service can say otherwise (service.json production.cue_sets: {device id: {mode, group, lock}}).

`set` for MIDI:
    how    "snap": a program change picks the preset and a controller (`cc`, from 0) one of the `per` sounds in it
           "program": every sound has a program of its own (`per` in a row belong together)
           "note": every one has a note
    group  "song": each song starts a new preset, its sounds in order inside it, or "run": one long run through the set
    first, bank    the first program or note, and a bank (CC 32; -1: none)
for OSC: `text`, a command with {n} where the number goes, and the `first` number.
`reuse`: a cue that comes back in its song with the same label (or, without one, saved as the same thing) keeps its number.

`lock` keeps the numbers once the board is built: {"set": the counting then, "at": {sound: place}}. What's in it stays put
when songs move; anything new goes after, in its song's own preset if there's room.

A service that brings its board's own setlist (boards.py; service.json production.boards) is built for the set too, but has
nothing to count: each cue finds its sound there by name (`by_board`).
"""
from __future__ import annotations

from typing import Dict, List, Optional

from . import boards

MIDI = {"how": "snap", "group": "song", "per": 8, "cc": 69, "first": 0, "bank": -1, "reuse": True}
OSC = {"text": "", "first": 1, "reuse": True}
LIMITS = {"per": (1, 128), "cc": (0, 127), "first": (0, 127), "bank": (-1, 127)}
MODES = ("song", "set")
HOWS = {"snap": "program", "program": "program", "note": "note"}     # how -> the kind of cue that's counted


def _dict(v) -> dict:
    return v if isinstance(v, dict) else {}


def clean_set(kind: str, raw) -> dict:
    """How a "midi" or "osc" device counts, whole."""
    raw = _dict(raw)
    out = dict(OSC if kind == "osc" else MIDI)
    for k in out:
        v = raw.get(k)
        if k == "how" and v in HOWS or k == "group" and v in ("song", "run"):
            out[k] = v
        elif k == "text" and isinstance(v, str):
            out[k] = " ".join(v.split())[:400]
        elif k == "reuse" and isinstance(v, bool):
            out[k] = v
        elif k in LIMITS:
            lo, hi = (0, 99999) if kind == "osc" else LIMITS[k]
            try:
                out[k] = max(lo, min(hi, int(float(v))))
            except (TypeError, ValueError, OverflowError):
                pass
    return out


def clean_sets(raw) -> Dict[str, dict]:
    """A service's choices, {device id: {mode, group, lock}}."""
    out = {}
    for did, v in _dict(raw).items():
        v, one = _dict(v), {}
        if v.get("mode") in MODES:
            one["mode"] = v["mode"]
        if v.get("group") in ("song", "run"):
            one["group"] = v["group"]
        lock = _dict(v.get("lock"))
        at = {str(k): n for k, n in _dict(lock.get("at")).items() if type(n) is int and 0 <= n < 10 ** 5}
        if at:
            one["lock"] = {"set": _dict(lock.get("set")), "at": at}
        if one:
            out[str(did)] = one
    return out


def for_service(devs: List[dict], choices: Optional[dict], own: Optional[dict] = None) -> List[dict]:
    """The devices as a service uses them: one built for the set gets "count", how it counts here (and its lock, or None), or
    "built" and its "board" when the service has the board's setlist (`own`: {device id: board})."""
    out = []
    for d in devs:
        mine = _dict((choices or {}).get(d["id"]))
        board = boards.clean((own or {}).get(d["id"])) if d["type"] == "midi" else None
        built = (mine.get("mode") or ("set" if board else d.get("mode"))) == "set"
        if built and board:
            d = dict(d, board=board, built=True)
        elif built:
            lock = mine.get("lock")
            how = clean_set(d["type"], lock["set"] if lock else dict(_dict(d.get("set")), **({"group": mine["group"]} if "group" in mine else {})))
            if d["type"] == "osc":                    # (the command can still be changed: it isn't one of the numbers)
                how["text"] = clean_set("osc", d.get("set"))["text"]
            d = dict(d, count=dict(how, lock=lock["at"] if lock else None))
        out.append(d)
    return out


def _counts(d: dict, cue: dict) -> bool:
    """Whether this cue is one of the numbers that are counted (anything else is sent as it's saved)."""
    c = d["count"]
    return cue["do"] == "message" if d["type"] == "osc" else \
        cue["do"] == HOWS[c["how"]] or c["how"] != "note" and cue["do"] == "snapshot" or \
        c["how"] == "snap" and (cue["do"] == "cc" and cue["v"]["n"] == c["cc"])


def places(sounds: List[str], per: int, group: str, lock: Optional[dict]) -> Dict[str, int]:
    """{sound: its place from 0}, for sounds ("<song>|<what>") in the order they're first needed."""
    at = dict(lock or {})
    used = set(at.values())
    for s in sounds:
        if s in at:
            continue
        end = max(used, default=-1) + 1
        if group == "song":
            song = s.partition("|")[0]
            mine = {n // per for k, n in at.items() if k.partition("|")[0] == song}
            end = next((n for p in sorted(mine) for n in range(p * per, (p + 1) * per) if n not in used), -(-end // per) * per)
        at[s] = end
        used.add(end)
    return at


def _sent(d: dict, n: int) -> tuple:
    """(message, what it says, why it can't be sent) for the sound at place n."""
    c = d["count"]
    if d["type"] == "osc":
        text = c["text"].replace("{n}", str(c["first"] + n))
        why = "" if "{n}" in c["text"] and text.startswith("/") else "its service cue command isn't typed in Settings"
        return ("osc", text), f"Cue {c['first'] + n}", why
    bank = c["bank"] if c["bank"] >= 0 else None
    if c["how"] == "note":
        k = c["first"] + n
        return ("note", k, 127), f"Note {k}", "" if k <= 127 else "there are only notes up to 127"
    if c["how"] == "snap":
        k = c["first"] + n // c["per"]
        msg, what = ("sound", bank, k, c["cc"], n % c["per"]), f"Program {k}, CC {c['cc']} = {n % c['per']}"
    else:
        k = c["first"] + n
        msg, what = ("program", bank, k), f"Program {k}"
    return msg, what, "" if k <= 127 else "there are only programs up to 127"


def _spots(fired: List[dict], ours) -> tuple:
    """(the cues `ours` says are sounds, one for each spot with its "cues" and "label"; the rest)."""
    spots: List[dict] = []
    rest = []
    for f in fired:
        last = spots[-1] if spots else None
        if not ours(f["cue"]):
            rest.append(f)
        elif last and last["part"] is f["part"] and abs(last["t"] - f["t"]) < 1e-6:
            last["cues"].append(f["cue"])
        else:
            spots.append(dict(f, cues=[f["cue"]]))
    for s in spots:
        s["label"] = " + ".join(dict.fromkeys(c["label"] for c in s["cues"] if c["label"]))
    return spots, rest


def number(fired: List[dict], d: dict, describe) -> List[dict]:
    """cues.fires for one device that's built for the set: what's counted at one spot becomes one cue, with its "sound", its
    place "n", and "new" if the numbers were locked without it. A cue that isn't filled in yet counts too."""
    spots, out = _spots(fired, lambda c: _counts(d, c))
    saved = lambda c: f"{c['v']['snap']} · {c['v']['preset']}" if c["do"] == "snapshot" else describe(c) or c["id"]
    times: Dict[str, int] = {}
    for s in spots:
        song = getattr(s["part"]["song"], "folder", None)
        s["sound"] = f"{getattr(song, 'name', '') or s['part']['song'].title}|{s['label'].lower() or ' + '.join(map(saved, s['cues']))}"
        s["label"] = s["label"] or next((c["v"]["snap"] for c in s["cues"] if c["do"] == "snapshot"), "")
        if not d["count"]["reuse"]:
            times[s["sound"]] = times.get(s["sound"], 0) + 1
            s["sound"] += f"|{times[s['sound']]}"
    lock = d["count"]["lock"]
    at = places([s["sound"] for s in spots], d["count"].get("per", 1), d["count"].get("group", "run"), lock)
    for s in spots:
        msg, what, why = _sent(d, at[s["sound"]])
        out.append({"part": s["part"], "t": s["t"], "cue": dict(s["cue"], label=s["label"]), "device": d, "why": why, "what": what,
                    "msg": None if why else msg, "sound": s["sound"], "n": at[s["sound"]], "new": lock is not None and s["sound"] not in lock})
    return sorted(out, key=lambda f: f["t"])


def by_board(fired: List[dict], d: dict, describe, message) -> List[dict]:
    """cues.fires for one device whose board was built for the set and imported: a song's saved preset numbers mean nothing
    on it, so each looks for the sound with its label, in the song's preset. (Cues that name a sound have found it already.)"""
    board = d["board"]
    spots, out = _spots(fired, lambda c: c["do"] == "program" or c["do"] == "cc" and c["v"]["n"] == boards.SNAPSHOT_CC)
    for s in spots:
        part, cue = s["part"], dict(s["cue"], label=s["label"])
        pick = (part.get("picks") or {}).get(d["id"])
        pick = boards.by_name(board, pick.get("name"), pick.get("n")) if isinstance(pick, dict) else None
        p, k, why = boards.find(board, {"preset": "", "snap": s["label"], "p": 0, "s": 0}, pick,
                                boards.for_song(board, part.get("title") or part["song"].title)) if s["label"] else \
            (None, None, "it has no label to find on the board")
        if not why:
            cue.update(do="snapshot", v={"preset": p["name"], "snap": p["snaps"][k], "p": p["n"], "s": k}, label="")
        out.append({"part": part, "t": s["t"], "cue": cue, "device": d, "why": why, "what": " + ".join(map(describe, s["cues"])) if why else describe(cue),
                    "msg": None if why else message(d, cue)})
    return sorted(out, key=lambda f: f["t"])
