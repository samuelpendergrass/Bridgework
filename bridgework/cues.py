"""Cues: MIDI and OSC sent to other gear while a song plays (a guitar pedalboard, the lighting desk).

They belong to the song, like lyrics: each one is kept against the section it's in, as beats from that section's downbeat
(negative = just before it), in <song>/Bridgework/cues.json. Any arrangement or service lays them wherever that section
lands (`place`). `place` and `tracks` take the list of cues, so a service can come to have a list of its own.

    {"cues": [{"id": "c1", "section": 2, "at": 0, "device": "d1", "do": "program", "v": {"n": 9}, "label": "Lead"}]}

Devices are shared by every song (Config/settings.json "cue_devices"): a cue names one by id, so moving the desk to
another address is one change. A device is a name and MIDI or OSC, nothing about a make of gear: TYPES says what each can be
told, and `message` turns that into what is sent. A "snapshot" is a sound picked by name from the board's own setlist file
(boards.py): {"preset", "snap"}, and the numbers it had then {"p", "s"}; what's sent is looked up when a set is built.

How each thing gets out of Live:
  * MIDI: a clip on a track named for the device, going to the output picked in Settings > Production tracks
    ("midi_out" and "channel"), else to wherever the template's own track of that name goes. One clip carries a program
    change, control changes (clip envelopes on the track's ControllerTargets, laid out as Live 12 saved them) and notes.
  * OSC: a clip named with the command, on a "+OSC [address:port]" track, which AbleSet (Pro) sends.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from xml.sax.saxutils import escape, unescape

from . import boards, cue_numbers, shared, taps
from . import song_import as si

FILE = "cues.json"
MIN_CLIP = 0.25          # beats: the shortest clip, and how far apart two program changes at one spot are sent
FIRST_CC = 2             # a MIDI track's ControllerTargets.0 and .1 are pitch bend and pressure; CC 0 is .2, CC 69 is .71
EARLIEST = -16.0         # beats before its section a cue can be

# type: what it's called, and what it can be told: {do: [(value, lowest, highest, used when missing)]}
TYPES = {
    "midi": {"name": "MIDI",
             "do": {"program": [("n", 0, 127, 0), ("bank", -1, 127, -1)], "cc": [("n", 0, 127, 0), ("value", 0, 127, 127)],
                    "note": [("n", 0, 127, 60), ("velocity", 1, 127, 127)], "snapshot": []}},
    "osc": {"name": "OSC", "osc": True, "port": 8000, "do": {"message": []}},
}


# ---- devices ---------------------------------------------------------------------------

def _text(v, most: int) -> str:
    return re.sub(r"\s+", " ", str(v or "")).strip()[:most]


def _int(v, lo: int, hi: int, default: int) -> int:
    try:
        return max(lo, min(hi, int(float(v))))
    except (TypeError, ValueError, OverflowError):
        return default


def clean_devices(raw) -> List[dict]:
    """The devices as saved. Each name is used once (it names a track), and without the + and [ ] AbleSet reads as
    settings. ValueError when an address can't be one."""
    out, ids, names = [], set(), set()
    for d in raw if isinstance(raw, list) else []:
        if not isinstance(d, dict) or d.get("type") not in TYPES:
            continue
        kind = TYPES[d["type"]]
        name = base = _text(re.sub(r"[+\[\]]", " ", str(d.get("name") or "")), 40) or kind["name"]
        n = 2
        while name.lower() in names:
            name, n = f"{base} {n}", n + 1
        did = re.sub(r"[^\w-]", "", str(d.get("id") or ""))[:24]
        if not did or did in ids:
            did = next(f"d{k}" for k in range(1, 10 ** 6) if f"d{k}" not in ids)
        ids.add(did)
        names.add(name.lower())
        one = {"id": did, "type": d["type"], "name": name}
        if kind.get("osc"):
            host = _text(d.get("host"), 100) or "127.0.0.1"
            if not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?", host):
                raise ValueError(f"{name}: {host} isn't an address. Type it like 192.168.1.25.")
            one.update(host=host, port=_int(d.get("port"), 1, 65535, kind["port"]))
        if d["type"] == "midi":
            one.update(midi_out=_text(d.get("midi_out"), 100), channel=_int(d.get("channel"), 1, 16, 1))
            if taps.clean(d.get("tap")):              # each song's tempo is tapped into it (taps.py)
                one["tap"] = taps.clean(d["tap"])
        if d.get("mode") == "set":                    # its board or cue list is usually built for each service (cue_numbers)
            one["mode"] = "set"
        if isinstance(d.get("set"), dict):
            one["set"] = cue_numbers.clean_set(d["type"], d["set"])
        out.append(one)
    return out


def _root(song_folder: Path) -> Path:
    from . import layout
    return layout.config_for_song(song_folder).parent


def devices(song_folder: Path) -> List[dict]:
    """The devices every song here shares."""
    from . import layout
    try:
        return clean_devices(layout.read_settings(_root(song_folder)).get("cue_devices"))
    except ValueError:
        return []


def with_boards(song_folder: Path, devs: List[dict]) -> List[dict]:
    """The devices, each with its "board" (boards.py) if it has one: the service's own if it's there already, else the shared one."""
    from . import layout
    config = layout.config_for_song(song_folder)
    return [dict(d, board=d.get("board") or boards.load(config, d["id"])) if d["type"] == "midi" else d for d in devs]


def boards_for(song: si.Song) -> Dict[str, dict]:
    """The pedalboards for the Song editor, by device id, each with the preset named for the song ("song", or None)."""
    out = {}
    for d in with_boards(Path(song.folder), devices(Path(song.folder))):
        if d.get("board"):
            out[d["id"]] = dict(d["board"], song=(boards.for_song(d["board"], song.title) or {}).get("n"))
    return out


def save_devices(song_folder: Path, raw) -> List[dict]:
    from . import layout
    got = clean_devices(raw)
    root = _root(song_folder)
    cfg = layout.read_settings(root)
    if got:
        cfg["cue_devices"] = got
    else:
        cfg.pop("cue_devices", None)
    layout.write_settings(root, cfg)
    return got


# ---- a song's cues ---------------------------------------------------------------------

def clean(raw) -> List[dict]:
    """Cues as saved, in the song's order. One that says nothing that can be sent is left out."""
    out, ids = [], set()
    for c in raw if isinstance(raw, list) else []:
        if not isinstance(c, dict):
            continue
        do = str(c.get("do") or "")
        spec = next((t["do"][do] for t in TYPES.values() if do in t["do"]), None)
        try:
            section, at = int(c["section"]), round(float(c.get("at") or 0), 4)
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
        if spec is None or section < 0 or not EARLIEST <= at < 1e5:
            continue
        v = c.get("v") if isinstance(c.get("v"), dict) else {}
        cid = re.sub(r"[^\w-]", "", str(c.get("id") or ""))[:24]
        if not cid or cid in ids:
            cid = next(f"c{k}" for k in range(1, 10 ** 6) if f"c{k}" not in ids)
        ids.add(cid)
        vals = ({"text": _text(v.get("text"), 400)} if do == "message" else
                {"preset": _text(v.get("preset"), 60), "snap": _text(v.get("snap"), 60), "p": _int(v.get("p"), 0, 127, 0),
                 "s": _int(v.get("s"), 0, boards.SNAPSHOTS - 1, 0)} if do == "snapshot" else
                {k: _int(v.get(k), lo, hi, d) for k, lo, hi, d in spec})
        out.append({"id": cid, "section": section, "at": at, "device": _text(c.get("device"), 24), "do": do, "v": vals,
                    "label": _text(c.get("label"), 60)})
    return sorted(out, key=lambda c: (c["section"], c["at"]))


def path_for(song_folder: Path) -> Path:
    return Path(song_folder) / si.OUTPUT_FOLDER / FILE


def load(song_folder: Path) -> List[dict]:
    p = path_for(song_folder)
    try:
        data = shared.upgrade(p, json.loads(p.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return []
    return clean(data.get("cues")) if isinstance(data, dict) else []


def save(song_folder: Path, raw) -> List[dict]:
    got = clean(raw)
    p = path_for(song_folder)
    if got or p.exists():
        p.parent.mkdir(parents=True, exist_ok=True)
        shared.write_json(p, {"cues": got}, ensure_ascii=False)
    return got


def follow(cues: List[dict], old, new, moves: Optional[Dict[int, int]], drop: bool = False) -> List[dict]:
    """The cues after the song's sections changed from `old` to `new` (si.source_sections). `moves`: {old index: new
    index}; None when that isn't known (sections put back): the same place in the list if there are as many, else the same
    beat of the song. A cue keeps its distance from its section's downbeat; one in a section that joined the one before
    it keeps its beat, and one past the end of a section that was split goes to the new half. `drop`: a section that
    isn't in `moves` was deleted, and its cues with it."""
    if moves is None and len(old) == len(new):
        moves = {i: i for i in range(len(new))}
    out = []
    for c in cues:
        i, at = c["section"], c["at"]
        if i >= len(old):
            out.append(c)
            continue
        beat = old[i][1] + at
        if moves is None:
            j = max([k for k, (_, a, _) in enumerate(new) if a <= beat + 1e-6] or [0])
            out.append(dict(c, section=j, at=round(beat - new[j][1], 4)))
            continue
        j = moves.get(i)
        if j is None or not 0 <= j < len(new):
            if not drop:
                out.append(c)
            continue
        if any(moves.get(k) == j for k in range(i)):              # joined the section before it
            at = beat - new[j][1]
        elif at >= new[j][2] - new[j][1] - 1e-6 and j + 1 < len(new) and j + 1 not in moves.values():
            at, j = at - (new[j][2] - new[j][1]), j + 1           # in the half that was split off
        out.append(dict(c, section=j, at=round(at, 4)))
    return sorted(out, key=lambda c: (c["section"], c["at"]))


def place(song: si.Song, placements: List[si.Placement], cues: List[dict]) -> List[Tuple[float, dict]]:
    """(beat, cue) for an arrangement. A cue plays wherever its part of the song plays, as often as it does; one from
    just before a section plays before each place that section starts."""
    secs = si.source_sections(song)
    out = []
    for p in placements:
        for c in cues:
            if c["section"] >= len(secs):
                continue
            _, a, b = secs[c["section"]]
            beat = a + c["at"]
            if c["at"] < 0:
                if abs(p.src_start - a) < 1e-6:
                    out.append((max(0.0, p.dst_start + c["at"]), c))
            elif beat < b - 1e-6 and p.src_start - 1e-6 <= beat < p.src_end - 1e-6:
                out.append((p.dst_start + beat - p.src_start, c))
    return sorted(out, key=lambda x: x[0])


def clean_own(raw) -> Dict[str, Dict[str, List[dict]]]:
    """A service's own cues, {plan item id: {device id: [cue]}}: they play instead of the song's for that device. Each is kept
    by the section as the service plays it ("key": "Chorus#2"), so two choruses can differ."""
    out: Dict[str, Dict[str, List[dict]]] = {}
    for item, devs in raw.items() if isinstance(raw, dict) else []:
        for did, got in devs.items() if isinstance(devs, dict) else []:
            if not isinstance(got, list):
                continue
            mine = []
            for c in got:
                one = clean([dict(c, section=0, device=did)]) if isinstance(c, dict) and isinstance(c.get("key"), str) else []
                mine += [dict(one[0], key=c["key"])] if one else []
            out.setdefault(str(item), {})[str(did)] = mine
    return out


def place_own(placements: List[si.Placement], cues: List[dict]) -> List[Tuple[float, dict]]:
    """(beat, cue) for a service's own cues. One whose section isn't in the arrangement any more is silent."""
    from .production import section_keys
    at = dict(zip(section_keys([p.name for p in placements]), placements))
    got = [(max(0.0, at[c["key"]].dst_start + c["at"]), c) for c in cues
           if c["key"] in at and c["at"] < at[c["key"]].dst_end - at[c["key"]].dst_start - 1e-6]
    return sorted(got, key=lambda x: x[0])


# ---- what's sent -----------------------------------------------------------------------

def describe(cue: dict) -> str:
    """The cue in a few words."""
    v, do = cue["v"], cue["do"]
    return {"program": lambda: f"Program {v['n']}" + (f", bank {v['bank']}" if v["bank"] >= 0 else ""),
            "cc": lambda: f"CC {v['n']} = {v['value']}",
            "note": lambda: f"Note {v['n']}",
            "snapshot": lambda: f"{v['snap']} · {boards.slot(v['p'])} {v['preset']}"}.get(do, lambda: v.get("text", ""))()


def message(device: dict, cue: dict) -> Optional[tuple]:
    """What a cue sends: ("program", bank or None, number), ("note", number, velocity), ("cc", number, value),
    ("sound", bank or None, program, controller, snapshot) or ("osc", command). None when it isn't something this device can be told, or it isn't filled in."""
    do, v = cue["do"], cue["v"]
    if do not in TYPES[device["type"]]["do"]:
        return None
    if do == "program":
        return "program", v["bank"] if v["bank"] >= 0 else None, v["n"]
    if do == "note":
        return "note", v["n"], v["velocity"]
    if do == "cc":
        return "cc", v["n"], v["value"]
    if do == "snapshot":
        return "sound", (device.get("board") or {}).get("bank"), v["p"], boards.SNAPSHOT_CC, v["s"]
    return ("osc", v["text"]) if v["text"].startswith("/") and len(v["text"]) > 1 else None


def why_not(device: Optional[dict], cue: dict) -> str:
    """Why a cue can't be sent, or ""."""
    if device is None:
        return "its device was removed"
    if message(device, cue) is not None:
        return ""
    if cue["do"] not in TYPES[device["type"]]["do"]:
        return f"{device['name']} can't be told that"
    return "an OSC message starts with /" if cue["v"].get("text") else "it's empty"


# ---- tracks for a Live set ---------------------------------------------------------------

def midi_clip(name: str, start: float, end: float, clip_id: int, program, notes, ccs) -> str:
    """`ccs`: {controller: its value, or [(beat, value)] with the value before the clip first}."""
    c = si._midi_clip(name, start, end, clip_id)
    if notes:
        keys = "".join(f'<KeyTrack Id="{i}"><Notes><MidiNoteEvent Time="0" Duration="{min(0.25, end - start):g}" '
                       f'Velocity="{vel}" OffVelocity="64" NoteId="{i + 1}" /></Notes><MidiKey Value="{n}" /></KeyTrack>'
                       for i, (n, vel) in enumerate(sorted(notes.items())))
        c = c.replace("<KeyTracks />", f"<KeyTracks>{keys}</KeyTracks>", 1)
        c = re.sub(r'(<NoteIdGenerator>\s*<NextId Value=")\d+', rf"\g<1>{len(notes) + 1}", c, count=1)
    if ccs:                                           # in_order puts in the track's own id for each controller
        envs = "".join(f'<ClipEnvelope Id="{i}"><EnvelopeTarget><PointeeId Value="cc:{n}" /></EnvelopeTarget><Automation><Events>'
                       + "".join(f'<FloatEvent Id="{k}" Time="{t:g}" Value="{v}" />' if t > -1e6 else f'<FloatEvent Id="{k}" Time="{t}" Value="{v}" />'
                                 for k, (t, v) in enumerate(val if isinstance(val, list) else [(-63072000, val), (0.25, val)])) + '</Events>'
                       f'<AutomationTransformViewState><IsTransformPending Value="false" /><TimeAndValueTransforms />'
                       f'</AutomationTransformViewState></Automation><LoopSlot><Value /></LoopSlot><ScrollerTimePreserver>'
                       f'<LeftTime Value="0" /><RightTime Value="0" /></ScrollerTimePreserver></ClipEnvelope>'
                       for i, (n, val) in enumerate(sorted(ccs.items())))
        c = re.sub(r"(<Envelopes>\s*)<Envelopes />", lambda m: f"{m.group(1)}<Envelopes>{envs}</Envelopes>", c, count=1)
    if program:
        bank, number = program
        if bank is not None:                          # Live's Sub-bank (CC 32); its Bank (CC 0) stays off
            c = re.sub(r'<BankSelectFine Value="[^"]*"', f'<BankSelectFine Value="{bank}"', c, count=1)
        c = re.sub(r'<ProgramChange Value="[^"]*"', f'<ProgramChange Value="{number}"', c, count=1)
    return c


def _clip_end(t: float, end: float, following: Optional[float]) -> float:
    """A cue's clip runs to the next cue, or to the end of its song."""
    return max(t + MIN_CLIP, end if following is None else min(end, following))


def _midi_clips(rows) -> List[str]:
    """Clips for one MIDI device. A clip sends one program change, and one value for each controller and note, so a second
    one at the same spot goes a moment later."""
    spots: List[dict] = []
    for t, name, msg, end in rows:
        t = max(t, spots[-1]["t"]) if spots else t
        last = spots[-1] if spots and t - spots[-1]["t"] < MIN_CLIP - 1e-6 else None
        if last is not None and (last["program"] if msg[0] == "program" else last["program"] or msg[3] in last["cc"] if msg[0] == "sound"
                                 else msg[1] in last[msg[0]]):
            t, last = last["t"] + MIN_CLIP, None
        if last is None:
            last = {"t": t, "end": end, "names": [], "program": None, "note": {}, "cc": {}}
            spots.append(last)
        last["names"].append(name)
        if msg[0] == "program":
            last["program"] = msg[1:]
        elif msg[0] == "sound":                       # a preset and the controller that picks a sound in it, together
            last["program"], last["cc"][msg[3]] = msg[1:3], msg[4]
        else:
            last[msg[0]][msg[1]] = msg[2]
    return [midi_clip(" + ".join(s["names"]), s["t"], _clip_end(s["t"], s["end"], spots[i + 1]["t"] if i + 1 < len(spots) else None), i,
                       s["program"], s["note"], s["cc"]) for i, s in enumerate(spots)]


def _osc_clips(rows) -> List[str]:
    """Clips named with their commands; several at one spot are one clip (AbleSet splits them at the semicolons)."""
    spots: List[list] = []
    for t, _, msg, end in rows:
        if spots and t - spots[-1][0] < MIN_CLIP - 1e-6:
            spots[-1][1].append(msg[1])
        else:
            spots.append([t, [msg[1]], end])
    return [si._midi_clip("; ".join(cmds), t, _clip_end(t, end, spots[i + 1][0] if i + 1 < len(spots) else None), i)
            for i, (t, cmds, end) in enumerate(spots)]


def _sound(part: dict, d: Optional[dict], picks: dict, cue: dict) -> Tuple[dict, str]:
    """A snapshot cue with the preset and snapshot the board has it at now, and why it can't be sent ("")."""
    if cue["do"] != "snapshot" or not d:
        return cue, ""
    board, v = d.get("board"), cue["v"]
    pick = picks.get(d["id"]) if "key" not in cue else None      # (a service's own cues say their preset themselves)
    instead = boards.by_name(board, pick.get("name"), pick.get("n")) if board and isinstance(pick, dict) else None
    if instead is not None:                           # stands in for the song's main preset, not for another it also uses
        mine = [c["v"]["preset"] for c in part["cues"] if c["device"] == d["id"] and c["do"] == "snapshot"]
        if mine and v["preset"] != max(mine, key=mine.count):
            instead = None
    p, k, why = boards.find(board, v, instead, boards.for_song(board, part.get("title") or part["song"].title))
    return (cue if why else dict(cue, v=dict(v, preset=p["name"], p=p["n"], s=k))), why


def fires(parts, devs: List[dict]) -> List[dict]:
    """Every cue as it plays in a set, in order: [{part, t, cue, device, why, msg, what}]. `parts`: one per song, {song,
    placements, cues, start, end}, in beats of the set; nothing plays at or past `end`. A service adds "own" (clean_own, for
    this song), "picks" ({device id: {n, name}}, the board's preset for it) and "title". `devs` come with their boards
    (with_boards). `why`: it won't be sent, and why (`device` is None if it was removed). A snapshot cue has the numbers it's
    sent with. The build and the Service editor both go by this, so what's shown is what's sent. A device built for this set
    (cue_numbers.for_service) gets its numbers there: from its own setlist ("built") or counted ("count").
    A part with "bpm" and "tempo" (tempo.of_song) has it tapped into the devices with `tap`: "taps", or "off" in the service's
    "tempo_off"."""
    by_id, out = {d["id"]: d for d in devs}, []
    for part in parts:
        own = part.get("own") or {}
        got = place(part["song"], part["placements"], [c for c in part["cues"] if c["device"] not in own])
        for cs in own.values():
            got += place_own(part["placements"], cs)
        for t, c in sorted(got, key=lambda x: x[0]):
            t += part["start"]
            if t < part["end"] - 1e-6:
                d = by_id.get(c["device"])
                c, lost = (c, "") if d and d.get("count") else _sound(part, d, part.get("picks") or {}, c)
                why = why_not(d, c) or lost
                out.append({"part": part, "t": t, "cue": c, "device": d, "why": why, "msg": message(d, c) if d and not why else None,
                            "what": describe(c)})
    for d in devs:
        if d.get("count") or d.get("built"):
            mine = [f for f in out if f["device"] is d]
            out = [f for f in out if f["device"] is not d] + (cue_numbers.number(mine, d, describe) if d.get("count") else
                                                             cue_numbers.by_board(mine, d, describe, message))
    for d in devs:
        for part in parts if d.get("tap") else []:
            off = d["id"] in (part.get("tempo_off") or ())
            for t, bpm, n in taps.runs(part["placements"], part["bpm"], *part["tempo"], part["end"] - part["start"]) if part.get("bpm") else []:
                out.append({"part": part, "t": part["start"] + t, "cue": {"device": d["id"], "do": "tempo", "v": {}, "label": ""}, "device": d, "why": "",
                            "msg": ("taps", d["tap"]["cc"], d["tap"]["value"], n), "what": f"Tempo {round(bpm, 2):g}", "taps": n, "off": off})
    return sorted(out, key=lambda f: f["t"])


def tracks(parts, devs: List[dict], notes: Optional[list] = None) -> List[dict]:
    """The cue tracks of a set: [{name, device, midi, out, clips}], in the devices' order. `parts` as for `fires`. `notes`
    collects (part, text) for cues that can't be sent. `midi`: MIDI, not OSC; `out`: its (port, channel), or None for the
    template's."""
    rows: Dict[tuple, list] = {}
    bad: Dict[tuple, int] = {}
    for f in fires(parts, devs):
        k = next(i for i, p in enumerate(parts) if p is f["part"])
        if f.get("off"):
            continue
        if f["why"]:
            bad[k, f["why"]] = bad.get((k, f["why"]), 0) + 1
            continue
        c, what = f["cue"], f["what"]
        rows.setdefault((f["device"]["id"], {"osc": "osc", "taps": "taps"}.get(f["msg"][0], "midi")), []).append(
            (f["t"], f"{c['label']} · {what}" if c["label"] else what, f["msg"], f["part"]["end"]))
    if notes is not None:
        notes += [(parts[k], f"{n} cue{'s' if n > 1 else ''} left out: {why}") for (k, why), n in bad.items()]
    out = []
    for d in devs:
        for kind in ("midi", "osc", "taps"):
            got = sorted(rows.get((d["id"], kind)) or [], key=lambda r: r[0])
            if not got:
                continue
            if kind == "taps":                        # a track of their own, so a cue in the count-in doesn't cut them short
                clips = [taps.clip(what, t, msg[3], i, msg[1], msg[2]) for i, (t, what, msg, _) in enumerate(got)]
            else:
                clips = (_midi_clips if kind == "midi" else _osc_clips)(got)
            name = {"midi": d["name"], "taps": f"{d['name']} tempo"}.get(kind) or f"{d['name']} +OSC [{d['host']}:{d['port']}]"
            out.append({"name": name, "device": d["name"], "midi": kind != "osc",
                        "out": (d["midi_out"], d["channel"]) if d.get("midi_out") else None,
                        "clips": clips})
    return out


def set_output(body: str, port: str, channel: int) -> str:
    """Send a MIDI track to a port, by the name Live gives it, on a channel from 1. "" for nowhere (the track it's copied
    from goes to ProPresenter)."""
    target, upper, lower = ((f"MidiOut/External.Dev:{port}/{channel - 1}", port, f"Ch. {channel}") if port
                            else ("MidiOut/None", "None", ""))
    return re.sub(r'(<MidiOutputRouting>\s*<Target Value=)"[^"]*"(\s*/>\s*<UpperDisplayString Value=)"[^"]*"'
                  r'(\s*/>\s*<LowerDisplayString Value=)"[^"]*"',
                  lambda m: m.group(1) + _attr(target) + m.group(2) + _attr(upper) + m.group(3) + _attr(lower), body, count=1)


def _attr(s: str) -> str:
    return '"' + escape(s, {'"': "&quot;"}) + '"'


def output_of(body: str) -> str:
    """The MIDI output a track goes to, by Live's name for it, or ""."""
    m = re.search(r'<MidiOutputRouting>\s*<Target Value="MidiOut/External\.Dev:([^"]*)/\d+"', body)
    return unescape(m.group(1), {"&quot;": '"', "&apos;": "'"}) if m else ""


def model(track: dict, names) -> Optional[str]:
    """The template's own track for a cue track, by name: it's copied with anything set up on it."""
    return next((n for n in names if track["midi"] and n.strip().lower() == track["name"].lower()), None)


def in_order(tracks_: List[dict], names, lyrics: Optional[str], template_track, insert, notes: list) -> List[str]:
    """The tracks' XML. `template_track(name, new name)` copies a template track without its clips."""
    out = []
    for t in tracks_:
        own = model(t, names) or model(dict(t, name=t["device"]), names)
        if own is None and lyrics is None:
            notes.append(f"The cues for {t['device']} were left out: Template.als has no lyrics track to copy")
            continue
        body = template_track(own or lyrics, t["name"])
        if t.get("out"):
            body = set_output(body, *t["out"])
        elif own is None:
            body = set_output(body, "", 1)
            say = f"The cues for {t['device']} have no MIDI output: pick one in Settings > Production tracks"
            if t["midi"] and say not in notes:
                notes.append(say)
        clips = "\n".join(t["clips"])
        ids = dict(re.findall(r'<ControllerTargets\.(\d+) Id="(\d+)"', body))
        lost = {n for n in re.findall(r'<PointeeId Value="cc:(\d+)"', clips) if str(int(n) + FIRST_CC) not in ids}
        if lost:
            clips = re.sub(r'<ClipEnvelope Id="\d+"><EnvelopeTarget><PointeeId Value="cc:(\d+)".*?</ClipEnvelope>',
                           lambda m: "" if m.group(1) in lost else m.group(0), clips, flags=re.S)
            notes.append(f"The control changes for {t['device']} were left out: the template's {own or lyrics} track can't hold them")
        out.append(insert(body, re.sub(r'<PointeeId Value="cc:(\d+)"',
                                       lambda m: f'<PointeeId Value="{ids[str(int(m.group(1)) + FIRST_CC)]}"', clips)))
    return out
