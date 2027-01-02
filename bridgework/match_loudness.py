"""Tools > Match song loudness: a Live set where each song is a group, turned so the songs are equally loud.

- `read` finds the songs: the set's top-level groups with audio in them, and how each of their tracks is heard.
- The page measures each audio file (`loudPower` in `app_page.html`: K-weighted power and peak, ten times a second);
  this module lays those along the set, with clip gains, faders and their automation, and adds the tracks' power up.
  A song's loudness is the integrated loudness of ITU-R BS.1770 (gated, so quiet stretches don't count).
- `change` turns a song up or down as a whole, so its own balance stays.

What counts is what's heard. In a Bridgework service the song groups are Sends Only and each track feeds an Aux
Return: a track with no send up isn't heard, and **the group's own fader does nothing**, because a track's sends leave
before it. So every track's fader in the song moves by the same amount instead. The group's fader is used only when
the whole song really goes through it. Click and Guide don't count, and don't move.

A service with Match song loudness on (`production.match_loudness` in its service.json) is matched as it's built:
`match_build` turns the songs before the set is written. When it needs audio that hasn't been measured, nothing is
written: `NeedsMeasuring` goes back to the page, which measures and asks for the build again. What was measured is kept
on this Mac, so a song is listened to once.
"""
from __future__ import annotations

import gzip
import hashlib
import math
import os
import re
import struct
import uuid
import xml.etree.ElementTree as ET
from array import array
from bisect import bisect_left, bisect_right
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from . import als
from .build_notes import INFO, Note
from .rebuild import Recording
from .setaudio import REFERENCE, _f, _file_ref, _master, _tempo, _v
from .shared import write_bytes

HOP = 0.1                # seconds each measured power stands for
OFF = 0.00032            # Live's lowest fader or send: -70 dB is off
TOP = 1.99526238         # Live's highest fader: +6 dB
CUE = re.compile(r"click|guide", re.I)
NOT_A_SONG = re.compile(r"^\W*(productions?|pads?|drum pad|click|guide|cues?|ltc|timecode|videos?|lyrics)\b", re.I)


@dataclass
class Clip:
    time: float
    end: float
    file: int                          # which of the set's files, -1 when it couldn't be found
    gain: float                        # its own gain, linear
    warp: List[Tuple[float, float]]    # (clip beat, file second), in order; empty when it isn't warped
    start: float                       # clip beat (warped) or file second where it starts
    loop: Optional[Tuple[float, float]] = None


@dataclass
class Track:
    id: str
    name: str
    kind: str
    parent: str
    fader: float
    target: str                        # the fader's automation id
    auto: List[Tuple[float, float]]    # the fader's automation: (beat, level)
    on: bool
    out: str                           # Audio To
    sends: List[float]
    clips: List[Clip] = field(default_factory=list)
    devices: int = 0
    plays_midi: bool = False

    def level(self, beat: float) -> float:
        a = self.auto
        if not a:
            return self.fader
        k = bisect_right(a, (beat, math.inf))
        if not k or k == len(a):
            return a[min(k, len(a) - 1)][1]
        (t0, v0), (t1, v1) = a[k - 1], a[k]
        return v0 + (v1 - v0) * (beat - t0) / (t1 - t0) if t1 > t0 else v1

    @property
    def highest(self) -> float:
        return max([v for _, v in self.auto] or [self.fader])


@dataclass
class Song:
    id: str
    name: str
    tracks: List[Track]                # every audio and MIDI track in it, in nested groups too
    counted: List[Tuple[Track, List[Track], float]]     # heard: (track, the groups it goes through, send or 1)
    lever: List[Track]                 # whose faders turn the song up or down
    by_group: bool
    notes: List[str]


@dataclass
class LiveSet:
    path: Path
    files: List[Path]
    songs: List[Song]
    tempo: List[Tuple[float, float]]
    missing: List[str]


def _level(t, default: float = 1.0) -> float:
    try:
        return float(_v(t, "DeviceChain/Mixer/Volume/Manual", default))
    except (TypeError, ValueError):
        return default


def _events(holder, target: str) -> List[Tuple[float, float]]:
    """The automation of one control, from the envelopes of the track it's on."""
    for e in holder.findall("AutomationEnvelopes/Envelopes/AutomationEnvelope") if target else []:
        if _v(e, "EnvelopeTarget/PointeeId") == target:
            return [(float(x.get("Time")), float(x.get("Value"))) for x in e.findall("Automation/Events/FloatEvent")]
    return []


def read(path: Path, xml: str = None) -> LiveSet:
    """`xml`: a set that isn't written yet, and will be at `path`."""
    path = Path(path)
    root = ET.fromstring(gzip.open(path).read() if xml is None else xml.encode("utf-8"))
    top = root.find("LiveSet/Tracks")
    if top is None:
        raise ValueError(f"{path.name} isn't a Live set.")
    files: Dict[str, int] = {}
    missing = set()

    def file_of(c) -> int:
        rel, absolute = _file_ref(c)
        # as Live finds it: from the set (a service), from its project (a song set in <song>/Bridgework), by its full path
        bases = [path.parent, *list(path.parent.parents)[:2]] if rel else []
        for cand in [b / rel for b in bases] + ([Path(absolute)] if absolute else []):
            if cand.is_file():
                return files.setdefault(os.path.normpath(cand), len(files))
        missing.add(Path(rel or absolute).name or "a file with no name")
        return -1

    def clip(c) -> Optional[Clip]:
        a, b = float(c.get("Time")), _f(c, "CurrentEnd")
        if _v(c, "Disabled", "false") == "true" or b - a < 1e-3:
            return None
        warped = _v(c, "IsWarped", "true") == "true"
        warp = sorted({float(w.get("BeatTime")): float(w.get("SecTime")) for w in c.iter("WarpMarker")}.items()) if warped else []
        start, loop = _f(c, "Loop/LoopStart"), None
        if warped and _v(c, "Loop/LoopOn", "false") == "true" and _f(c, "Loop/LoopEnd") > start:
            loop, start = (start, _f(c, "Loop/LoopEnd")), start + _f(c, "Loop/StartRelative")
        return Clip(a, b, file_of(c), _f(c, "SampleVolume", 1.0), warp, start, loop)

    tracks: Dict[str, Track] = {}
    returns: List[Track] = []
    for t in top:
        if t.tag not in ("AudioTrack", "MidiTrack", "GroupTrack", "ReturnTrack"):
            continue
        target = t.find("DeviceChain/Mixer/Volume/AutomationTarget")
        target = target.get("Id") if target is not None else ""
        sends = []
        for h in t.findall("DeviceChain/Mixer/Sends/TrackSendHolder"):
            s = _f(h, "Send/Manual")
            sends.append(s if s > OFF and _v(h, "EnabledByUser", "true") != "false" else 0.0)
        x = Track(t.get("Id"), (_v(t, "Name/EffectiveName", "") or "").strip(), t.tag, _v(t, "TrackGroupId", "-1"), _level(t),
                  target, _events(t, target), _v(t, "DeviceChain/Mixer/Speaker/Manual", "true") != "false",
                  _v(t, "DeviceChain/AudioOutputRouting/Target", ""), sends,
                  devices=len(t.findall("DeviceChain/DeviceChain/Devices/*")))
        if t.tag == "ReturnTrack":
            returns.append(x)
            continue
        tracks[x.id] = x
        if t.tag == "MidiTrack":
            x.plays_midi = bool(x.devices and t.find("DeviceChain/MainSequencer/ClipTimeable/ArrangerAutomation/Events/MidiClip") is not None)
        if t.tag == "AudioTrack" and not CUE.search(x.name) and x.parent != "-1":
            got = [clip(c) for c in t.findall("DeviceChain/MainSequencer/Sample/ArrangerAutomation/Events/AudioClip")]
            x.clips = sorted((c for c in got if c), key=lambda c: c.time)
    before = [e.get("Value") == "true" for e in root.findall("LiveSet/SendsPre/SendPreBool")]

    def above(t: Track) -> List[Track]:
        out = []
        while t.parent in tracks and len(out) < 20:
            t = tracks[t.parent]
            out.append(t)
        return out

    def returned(t: Track) -> float:
        """The loudest way out through an Aux Return, from this track's sends."""
        return max([s * r.fader for s, r in zip(t.sends, returns) if r.on and r.out != "AudioOut/None"] or [0.0])

    def ways(t: Track) -> Tuple[List[Track], float]:
        """How a track is mostly heard: (the groups whose faders it passes, the send it goes by or 1). (…, 0): it isn't."""
        groups = above(t)
        best = ([], returned(t))
        passed, at = [], t
        for g in groups:
            if at.out != "AudioOut/GroupTrack":
                break
            passed, at = passed + [g], g
            level = math.prod(x.highest for x in passed)
            if returned(g) * level > best[1] * math.prod(x.highest for x in best[0]):
                best = (list(passed), returned(g))
        if at.out not in ("AudioOut/None", "AudioOut/GroupTrack", "") and \
                math.prod(x.highest for x in passed) >= best[1] * math.prod(x.highest for x in best[0]):
            best = (passed, 1.0)
        return best

    songs: List[Song] = []
    for g in tracks.values():
        if g.kind != "GroupTrack" or g.parent in tracks:
            continue
        mine = [t for t in tracks.values() if t.kind != "GroupTrack" and g in above(t)]
        if not any(t.clips for t in mine):
            continue
        counted, silent, notes = [], [], []
        for t in mine:
            if not t.clips or not t.on or REFERENCE.match(t.name) or not all(x.on for x in above(t)):
                continue
            passed, send = ways(t)
            if send:
                counted.append((t, passed, send))
            else:
                silent.append(t.name)
        loud = [t for t in mine if t.clips or t.plays_midi]
        by_group = bool(counted) and all(g in passed for _, passed, _ in counted) \
            and not any(any(t.sends) for t in loud) and not any(CUE.search(t.name) for t in mine)
        lever = [g] if by_group else loud
        if not counted:
            notes.append("None of its tracks reach an output or an Aux Return, so there's nothing to match.")
        elif silent:
            notes.append("Not heard, so not counted (no Aux Return): " + ", ".join(silent))
        midi = [t.name for t in mine if t.plays_midi and t.on]
        if midi and counted:
            notes.append("MIDI instruments can't be measured. They move with the rest: " + ", ".join(midi))
        if any(t.devices for t, _, _ in counted) or (counted and g.devices):
            notes.append("Measured without its effects.")
        if any(b and k < len(t.sends) and t.sends[k] for t, _, _ in counted for k, b in enumerate(before)):
            notes.append("An Aux Return is set to Pre, so faders don't change what it gets.")
        gone = [t.name for t, _, _ in counted if any(c.file < 0 for c in t.clips)]
        if gone:
            notes.append("Audio is missing, so not counted: " + ", ".join(gone))
        songs.append(Song(g.id, g.name, mine, counted, lever, by_group, notes))
    if not songs:
        raise ValueError(f"{path.name} has no groups with audio in them. Put each song's tracks in a group of its own.")
    master = _master(root)
    target = master.find(".//Tempo/AutomationTarget") if master is not None else None
    steps = _events(master, target.get("Id")) if target is not None else []
    return LiveSet(path, [Path(f) for f in files], songs, steps or [(0.0, _tempo(root))], sorted(missing))


_READ: Dict[tuple, LiveSet] = {}


def load(path: Path) -> LiveSet:
    """The set as it is now; the last one read is kept, so a plan doesn't read it again."""
    st = Path(path).stat()
    key = (str(path), st.st_size, st.st_mtime_ns)
    if key not in _READ:
        got = read(path)
        _READ.clear()
        _READ[key] = got
    return _READ[key]


# --- what the page measured -------------------------------------------------------------------------------

_HEARD: Dict[tuple, Tuple[List[float], List[float]]] = {}      # a file: its power and peak every HOP seconds


def _kept(key: tuple) -> Path:
    name = hashlib.sha1(repr(key).encode("utf-8")).hexdigest()
    return Path.home() / "Library" / "Application Support" / "Bridgework" / "Loudness" / f"{name}.f32"


def _known(f: Path) -> Optional[Tuple[List[float], List[float]]]:
    """What was measured of a file, now or on another day. None when it hasn't been, or the file has changed."""
    key = _key(f)
    if key not in _HEARD:
        try:
            raw = _kept(key).read_bytes()
            a = array("f", raw[:len(raw) // 8 * 8])
        except OSError:
            return None
        if not a:
            return None
        _HEARD[key] = a[:len(a) // 2].tolist(), a[len(a) // 2:].tolist()
    return _HEARD[key]


def _key(f: Path) -> tuple:
    st = f.stat()
    return str(f), st.st_size, st.st_mtime_ns


def files(live: LiveSet, song: Song) -> List[int]:
    return sorted({c.file for t, _, _ in song.counted for c in t.clips if c.file >= 0})


def about(f: Path) -> dict:
    """What the page needs to read a file: its samples as they are, or the whole of it for the browser to decode."""
    out = {"name": f.name, "size": f.stat().st_size, "measured": _known(f) is not None}
    try:
        r = Recording(f)
        return dict(out, rate=r.rate, channels=r.ch, width=r.width, float=r.float, big=r.swap, bytes=r.frames * r.frame)
    except (ValueError, struct.error):          # an MP3, say
        return dict(out, whole=True)


def audio(live: LiveSet, n: int, start: int, end: int) -> bytes:
    if not 0 <= n < len(live.files):
        raise ValueError("The set doesn't play that file.")
    f = live.files[n]
    try:
        r = Recording(f)
    except (ValueError, struct.error):
        return f.read_bytes()
    start = max(0, start)
    with open(f, "rb") as h:
        h.seek(r.at + start)
        return h.read(max(0, min(end, r.frames * r.frame, start + (1 << 25)) - start))


def heard(live: LiveSet, n: int, power: List[float], peak: List[float]) -> None:
    if not 0 <= n < len(live.files) or len(power) != len(peak):
        raise ValueError("The set doesn't play that file.")
    key = _key(live.files[n])
    _HEARD[key] = [float(x) for x in power], [float(x) for x in peak]
    if not power:                       # it couldn't be read: known for now, tried again another day
        return
    try:
        _kept(key).parent.mkdir(parents=True, exist_ok=True)
        write_bytes(_kept(key), array("f", _HEARD[key][0] + _HEARD[key][1]).tobytes())
    except OSError:                     # only kept to save time
        pass


# --- how loud a song is ------------------------------------------------------------------------------------

def integrated(power: List[float]) -> Optional[float]:
    """LUFS of a stretch given as its K-weighted power (channels added) every HOP seconds. None: silence."""
    blocks = [sum(power[i:i + 4]) / 4 for i in range(max(1, len(power) - 3))] if power else []
    gate = 10 ** ((-70 + 0.691) / 10)
    for _ in range(2):
        blocks = [b for b in blocks if b > gate]
        if not blocks:
            return None
        mean = sum(blocks) / len(blocks)
        gate = mean / 10
    return -0.691 + 10 * math.log10(mean)


def _second(c: Clip, beat: float, bpm: float) -> float:
    """Where in its file a clip is at a beat of the set."""
    at = c.start + beat - c.time
    if len(c.warp) < 2:
        return (c.warp[0][1] + (at - c.warp[0][0]) * 60 / bpm) if c.warp else c.start + (beat - c.time) * 60 / bpm
    if c.loop and at > c.loop[1]:
        at = c.loop[0] + (at - c.loop[0]) % (c.loop[1] - c.loop[0])
    k = min(max(bisect_left(c.warp, (at,)), 1), len(c.warp) - 1)
    (b0, s0), (b1, s1) = c.warp[k - 1], c.warp[k]
    return s0 + (at - b0) * (s1 - s0) / (b1 - b0)


def measure(live: LiveSet, song: Song) -> Tuple[Optional[float], Dict[str, float]]:
    """(LUFS, {track: its highest peak, linear}) of a song as the set plays it."""
    clips = [c for t, _, _ in song.counted for c in t.clips if c.file >= 0]
    if not clips:
        return None, {}
    beats, tempo, at, end = [], [], min(c.time for c in clips), max(c.end for c in clips)
    times = [t for t, _ in live.tempo]
    while at < end:
        bpm = live.tempo[max(0, bisect_right(times, at) - 1)][1]
        beats.append(at)
        tempo.append(bpm)
        at += bpm / 60 * HOP
    total, peaks = [0.0] * len(beats), {}
    for t, passed, send in song.counted:
        top = 0.0
        for c in t.clips:
            if c.file < 0:
                continue
            got = _known(live.files[c.file])
            if got is None:
                raise ValueError(f"{live.files[c.file].name} hasn't been measured yet.")
            power, peak = got
            for i in range(bisect_left(beats, c.time), bisect_left(beats, c.end)):
                k = int(_second(c, beats[i], tempo[i]) / HOP + 1e-6)
                if 0 <= k < len(power):
                    g = c.gain * t.level(beats[i])
                    top = max(top, g * peak[k])
                    for x in passed:
                        g *= x.level(beats[i])
                    total[i] += power[k] * (g * send) ** 2
        peaks[t.name] = top
    return integrated(total), peaks


def plan(live: LiveSet, ids: List[str], to: str = None) -> dict:
    """What each song in `ids` is and how far it moves. `to`: the song they match, the quietest when None."""
    got = {s.id: measure(live, s) for s in live.songs if s.id in ids}
    known = {i: m[0] for i, m in got.items() if m[0] is not None}
    if to not in known:
        to = min(known, key=known.get) if known else None
    out = []
    for s in live.songs:
        if s.id not in got:
            continue
        lufs, peaks = got[s.id]
        row = {"id": s.id, "lufs": lufs, "db": 0.0, "warn": ""}
        if lufs is not None:
            want = known[to] - lufs
            high = max(s.lever if s.by_group else [t for t, _, _ in s.counted], key=lambda t: t.highest)
            room = max(0.0, 20 * math.log10(TOP / max(high.highest, OFF)))
            row["db"] = db = round(min(want, room), 2)
            if want > room + 0.05:
                row["warn"] = f"Needs +{want:.1f} dB, but the {high.name} fader only has {room:.1f} dB left."
            else:
                over = [n for n, p in peaks.items() if p <= 1 < p * 10 ** (db / 20)]
                if over:
                    row["warn"] = "Could clip at its loudest: " + ", ".join(over)
        out.append(row)
    return {"to": to, "songs": out}


# --- the new set -------------------------------------------------------------------------------------------

def _turn(body: str, track: Track, gain: float) -> str:
    """One track's fader, and its automation, moved by `gain`."""
    def moved(v: str) -> str:
        x = float(v)
        return v if x <= OFF else f"{min(TOP, max(0.0003162277571, x * gain)):.10g}"

    at = body.index("<Mixer>")
    mixer, n = re.subn(r'(<Volume>\s*(?:<LomId Value="\d+" />\s*)?<Manual Value=")([^"]*)(")',
                       lambda m: m[1] + moved(m[2]) + m[3], body[at:], count=1)
    if not n:
        raise ValueError(f"Couldn't find {track.name}'s fader.")
    body = body[:at] + mixer
    if track.auto:
        body = re.sub(rf'<PointeeId Value="{track.target}" />.*?</AutomationEnvelope>',
                      lambda m: re.sub(r'(<FloatEvent [^>]*?\bValue=")([^"]*)(")', lambda e: e[1] + moved(e[2]) + e[3], m[0]),
                      body, count=1, flags=re.S)
    return body


def change(live: LiveSet, xml: str, moves: Dict[str, float]) -> str:
    """The set's XML with each song ({group id: dB}) turned up or down; nothing else is touched."""
    by = {t.id: (t, 10 ** (moves[s.id] / 20)) for s in live.songs if abs(moves.get(s.id) or 0) >= 0.005 for t in s.lever}
    for span in reversed(list(als.tracks(xml))):
        tid = re.match(r'<\w+ Id="(\d+)"', xml[span.start:span.start + 80])[1]
        if tid in by and span.kind != "ReturnTrack":
            xml = xml[:span.start] + _turn(span.body(xml), *by[tid]) + xml[span.end:]
    return xml


def default_out(path: Path) -> Path:
    return path.with_name(path.stem + " + matched loudness.als")


# --- while a service is built ------------------------------------------------------------------------------

WAITING: Dict[str, LiveSet] = {}         # builds waiting for the page to measure their audio


class NeedsMeasuring(Exception):
    """A build that can't match its songs yet: `build` names it in WAITING, `files` are all the set's files."""

    def __init__(self, build: str, files: List[dict], todo: List[int]):
        super().__init__("Some of the songs haven't been measured yet.")
        self.build, self.files, self.todo = build, files, todo


def match_build(xml: str, out: Path, notes: List[str], turned: Optional[list] = None) -> str:
    """A service's set, about to be written to `out`, with its songs as loud as the quietest. `turned` gets how much each was: {song, db, lufs}."""
    try:
        live = read(out, xml)
    except ValueError:                  # no song has audio of its own
        return xml
    songs = [s for s in live.songs if not NOT_A_SONG.search(s.name) and files(live, s)]
    if len(songs) < 2:
        return xml
    todo = sorted({n for s in songs for n in files(live, s) if _known(live.files[n]) is None})
    if todo:
        build = uuid.uuid4().hex
        while len(WAITING) > 3:
            WAITING.pop(next(iter(WAITING)))
        WAITING[build] = live
        raise NeedsMeasuring(build, [about(f) for f in live.files], todo)
    unread = sorted({live.files[n].name for s in songs for n in files(live, s) if not _known(live.files[n])[0]})
    if unread:
        notes.append(Note("Match song loudness couldn't read " + ", ".join(unread) + ", so the songs with them may be off.", "loudness"))
    got = plan(live, [s.id for s in songs])
    names, rows = {s.id: s.name for s in songs}, [r for r in got["songs"] if r["lufs"] is not None]
    if len(rows) > 1:
        said = ", ".join(f"{names[r['id']]} " + f"{r['db']:+.1f} dB".replace("-", "\u2212") for r in rows if abs(r["db"]) >= 0.05) or "no change needed"
        notes.append(Note(f"Song loudness is matched to {names[got['to']]}: {said}.", INFO))
    if turned is not None:
        turned += [{"song": names[r["id"]], "db": r["db"], "lufs": r["lufs"]} for r in rows]
    return change(live, xml, {r["id"]: r["db"] for r in rows})
