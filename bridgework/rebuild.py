"""An existing version of a song, rebuilt from the raw multitracks.

A leader's Ableton set often plays audio of its own: stems consolidated or frozen after he cut them. The set can
only be played as it was cut, and it needs its own gigabytes of files. But that audio was made from the MultiTracks
download, so what it plays can be found there by listening:

- `Recording` reads a WAV or AIFF (16/24/32 bit, float too: Live's Freeze files) and `low` makes a small mono copy
  of it, all at one rate, to compare;
- `find_runs` follows the set beat by beat and says where in the download it is (a cut an exact number of beats
  long is found to the half beat, wherever the Guide says the section comes from);
- `to_sequence` writes those runs as an ordinary arrangement of the song's sections: shortened blocks, audio picked
  by hand, cuts a beat or two early (`bleed` with `hard`), a fade at the end;
- `check` lays that arrangement out and compares every stem with what the set plays, beat by beat: what matches,
  and what doesn't, in words. It decides nothing: the person hears both (`play_sides`) and picks.

Only read here, until `save` keeps what the person picked (one song, or two copies becoming one in `library.remove_copies`).
"""
from __future__ import annotations

import io
import os
import re
import struct
import threading
import wave
from array import array
from itertools import accumulate
from operator import add, mul, sub
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from . import arrange, set_arrangements, setaudio
from . import song_import as si

LOW = 1200               # samples a second of the small copies: enough to tell two takes of a chorus apart
QUIET = 0.0006           # about -64 dB: nothing playing
SURE = 0.9               # how alike (1 = the same) a beat has to sound to be the same audio
LEVEL = 1.0              # dB a stem may sit off the download before it counts as his own balance


class Cancelled(Exception):
    pass


# --- reading audio ---------------------------------------------------------------------------------------

class Recording:
    """A WAV or AIFF, read a stretch at a time. `wave` can't open the 32-bit float files Live freezes to."""

    def __init__(self, path: Path):
        self.path = Path(path)
        with open(self.path, "rb") as f:
            head = f.read(12)
            self.big = head[:4] == b"FORM"
            if not (self.big and head[8:12] in (b"AIFF", b"AIFC")) and not (head[:4] in (b"RIFF", b"RF64") and head[8:12] == b"WAVE"):
                raise ValueError(f"{self.path.name} isn't a WAV or AIFF")
            self.at = self.bytes = self.rate = 0
            self.float = False
            while True:
                h = f.read(8)
                if len(h) < 8:
                    break
                cid, size = h[:4], struct.unpack(">I" if self.big else "<I", h[4:])[0]
                here = f.tell()
                if cid == b"fmt ":
                    kind, self.ch, self.rate, _, _, bits = struct.unpack("<HHIIHH", f.read(16))
                    if kind == 0xFFFE:
                        kind = struct.unpack("<H", f.read(10)[8:10])[0]
                    self.width, self.float = (bits + 7) // 8, kind == 3
                    if kind not in (1, 3):
                        raise ValueError(f"{self.path.name} is compressed")
                elif cid == b"COMM":
                    c = f.read(min(size, 22))
                    self.ch, _, bits = struct.unpack(">hIh", c[:8])
                    exp, mant = struct.unpack(">HQ", c[8:18])
                    self.rate = int(round(mant * 2.0 ** ((exp & 0x7FFF) - 16383 - 63)))
                    self.width, kind = (bits + 7) // 8, c[18:22] if head[8:12] == b"AIFC" else b"NONE"
                    if kind not in (b"NONE", b"twos", b"sowt", b"fl32", b"FL32"):
                        raise ValueError(f"{self.path.name} is compressed")
                    self.float, self.swap = kind in (b"fl32", b"FL32"), kind != b"sowt"
                elif cid == b"data":
                    self.at, self.bytes = here, size
                elif cid == b"SSND":
                    skip = struct.unpack(">I", f.read(4))[0]
                    self.at, self.bytes = here + 8 + skip, size - 8 - skip
                f.seek(here + size + (size & 1))
        if not self.big:
            self.swap = False
        if not self.at or not self.rate or self.width not in (2, 3, 4):
            raise ValueError(f"{self.path.name} has no audio Bridgework can read")
        self.frame = self.ch * self.width
        self.frames = min(self.bytes, self.path.stat().st_size - self.at) // self.frame

    @property
    def seconds(self) -> float:
        return self.frames / self.rate

    def _numbers(self, raw: bytes) -> array:
        """Every sample as a 16-bit whole number (or a float up to 32768), channels in turn."""
        if self.float:
            a = array("f", raw)
            if self.swap:
                a.byteswap()
            return array("f", [x * 32768 for x in a])
        w = self.width
        if w > 2 or self.swap:                          # the two high bytes of each sample
            hi, lo = (0, 1) if self.swap else (w - 1, w - 2)
            two = bytearray(len(raw) // w * 2)
            two[0::2], two[1::2] = raw[lo::w], raw[hi::w]
            raw = bytes(two)
        return array("h", raw)

    def low(self, step: Callable[[], None] = None, rate: int = LOW) -> array:
        """The whole file, mono, at `rate` samples a second, each the average of the stretch it stands for."""
        out = array("f")
        cuts = [round(i * self.rate / rate) for i in range(rate + 1)]
        a_, b_ = cuts[:-1], cuts[1:]
        n = [(b - a) * self.ch * 32768 for a, b in zip(a_, b_)]
        with open(self.path, "rb") as f:
            f.seek(self.at)
            left = self.frames
            while left > 0:
                if step:
                    step()
                got = min(left, self.rate)
                raw = f.read(got * self.frame)
                left -= got
                x = self._numbers(raw[:len(raw) // self.frame * self.frame])
                if not x:
                    break
                mono = x
                if self.ch > 1:
                    mono = x[0::self.ch]
                    for c in range(1, self.ch):
                        mono = map(add, mono, x[c::self.ch])
                acc = list(accumulate(mono, initial=0))
                if len(acc) <= self.rate:                # the last, shorter second
                    acc += [acc[-1]] * (self.rate + 1 - len(acc))
                out.extend([(acc[b] - acc[a]) / k for a, b, k in zip(a_, b_, n)])
        return out

    def stretch(self, start: float, end: float) -> bytes:
        """Seconds `start` to `end` as a 16-bit WAV of its own, for the browser."""
        a = min(self.frames, max(0, round(start * self.rate)))
        z = min(self.frames, max(a, round(min(end, start + 120) * self.rate)))
        with open(self.path, "rb") as f:
            f.seek(self.at + a * self.frame)
            x = self._numbers(f.read((z - a) * self.frame))
        if not x:                                       # past the file's end: a moment of silence (no browser plays nothing)
            x = array("h", bytes(2 * self.ch * (self.rate // 100)))
        if self.float:
            x = array("h", [max(-32768, min(32767, int(v))) for v in x])
        out = io.BytesIO()
        with wave.open(out, "wb") as w:
            w.setnchannels(self.ch)
            w.setsampwidth(2)
            w.setframerate(self.rate)
            w.writeframes(x.tobytes())
        return out.getvalue()


def _cut(low: array, sec: float, n: int) -> array:
    """`n` samples of a small copy from `sec` seconds in, between samples where it has to be; silence outside it."""
    pos = sec * LOW
    i = int(pos // 1)
    f = pos - i
    if f > 0.98:
        i, f = i + 1, 0.0
    head = min(n, max(0, -i))
    x = low[max(0, i):max(0, i + n + 1)]
    if f > 0.02 and len(x) > 1:
        x = array("f", [a + (b - a) * f for a, b in zip(x, x[1:])])
    x = x[:n - head]
    return array("f", bytes(4 * head)) + x + array("f", bytes(4 * (n - head - len(x))))


def _alike(a: array, b: array) -> Tuple[float, float, float]:
    """(how alike two stretches sound, how loud each is)."""
    ea, eb = sum(map(mul, a, a)), sum(map(mul, b, b))
    n = max(1, len(a))
    la, lb = (ea / n) ** 0.5, (eb / n) ** 0.5
    if la < QUIET or lb < QUIET:
        return 0.0, la, lb
    return sum(map(mul, a, b)) / (ea * eb) ** 0.5, la, lb


# --- both sides as stems on one clock ---------------------------------------------------------------------

def _word(name: str) -> str:
    return re.sub(r"\s+", " ", setaudio.clean_label(name)).strip().lower()


def is_cue(name: str) -> bool:
    return re.search(r"click|guide", name, re.I) is not None


class Side:
    """What one side plays, stem by stem: clips on its own clock, in beats, and the small copies of their files."""

    def __init__(self, folder: Path, bpm: float):
        self.folder, self.spb = Path(folder), 60 / bpm
        self.stems: Dict[str, dict] = {}            # by lower-case name: {"name", "on", "clips": [clip]}
        self.low: Dict[str, array] = {}

    def add(self, name: str, file: str, at: float, sec: float, length: float, db: float = 0.0, on: bool = True,
            fin: float = 0.0, fout: float = 0.0):
        s = self.stems.setdefault(_word(name), {"name": name, "on": on, "clips": []})
        s["clips"].append({"file": file, "at": at, "sec": sec, "len": length, "gain": db, "fin": fin, "fout": fout})

    def files(self) -> List[str]:
        return list(dict.fromkeys(c["file"] for s in self.stems.values() if s["on"] for c in s["clips"]))

    def heard(self, stem: str, a: float, beats: float) -> array:
        """What a stem plays from beat `a`: its clips at their levels, silence between them (fades aside)."""
        n = round(beats * self.spb * LOW)
        s = self.stems.get(stem)
        out = array("f", bytes(4 * n))
        if s is None or not s["on"]:
            return out
        for c in s["clips"]:
            x0, x1 = max(a, c["at"]), min(a + beats, c["at"] + c["len"])
            if x1 - x0 <= 1e-6 or c["file"] not in self.low:
                continue
            i, k = round((x0 - a) * self.spb * LOW), round((x1 - x0) * self.spb * LOW)
            k = min(k, n - i)
            x = _cut(self.low[c["file"]], c["sec"] + (x0 - c["at"]) * self.spb, k)
            g = 10 ** (c["gain"] / 20)
            if c["fin"] or c["fout"]:
                step = 1 / (self.spb * LOW)
                rise, fall = c["fin"], c["fout"]
                t0, t1 = x0 - c["at"], c["at"] + c["len"] - x0
                x = [v * g * min(1.0, (t0 + j * step) / rise if rise else 1.0, max(0.0, t1 - j * step) / fall if fall else 1.0)
                     for j, v in enumerate(x)]
            elif abs(g - 1) > 1e-6:
                x = [v * g for v in x]
            out[i:i + k] = array("f", x)
        return out


def set_side(song: si.Song, folder: Path, sa: setaudio.SetAudio) -> Side:
    """What the existing set plays, from its start."""
    side = Side(folder, sa.bpm)
    for t in sa.tracks:
        for c in t.clips:
            if not c.file:
                continue
            length = c.end - c.time
            sec = setaudio._sec_at(c.warp, c.start) if c.warped and len(c.warp) > 1 else c.start * (side.spb if c.warped else 1)
            fin, fout = (c.fade_in, c.fade_out) if c.warped else (c.fade_in / side.spb, c.fade_out / side.spb)
            side.add(t.name, c.file, c.time - sa.start, sec, length, t.db + c.gain, t.on, min(fin, length), min(fout, length))
    return side


def raw_side(song: si.Song) -> Side:
    """The download, straight through."""
    side = Side(song.folder, song.bpm)
    for st in song.stems:
        if st.file and not getattr(st, "clips", None):
            side.add(st.name, "MultiTracks/" + st.file, 0.0, 0.0, song.length)
    return side


def rebuilt_side(song: si.Song, sequence: list, raw: Side, mix: dict = None) -> Side:
    """What an arrangement of the download plays, cut and faded as the build does it."""
    placements, _ = arrange.place(song, sequence)
    side = Side(song.folder, song.bpm)
    side.low = raw.low
    for st in song.stems:
        if not st.file or getattr(st, "clips", None):
            continue
        t = (mix or {}).get(st.name) or {}
        for r in si.regions_for(st, placements, song):
            x = r.xin
            side.add(st.name, "MultiTracks/" + st.file, r.dst_start - x, (r.src_start - x) * side.spb, r.src_end - r.src_start + x,
                     float(t.get("db") or 0), t.get("on", True) is not False, x or r.fade_in, max(r.fade, r.xout))
    return side


# --- where in the download the set is -----------------------------------------------------------------------

def _same(his: Side, raw: Side, stems: List[str], t: float, beats: float, src: float) -> Optional[float]:
    """How alike the set at `t` is to the download at `src`: each stem that plays has a say, the louder (against
    its own usual level) the more. None when nothing plays."""
    total = weight = 0.0
    for s in stems:
        h = his.heard(s, t, beats)
        eh = (sum(map(mul, h, h)) / max(1, len(h))) ** 0.5
        if eh < QUIET:
            continue
        like, _, _ = _alike(h, raw.heard(s, src, beats))
        w = eh ** 0.5
        total += w * like
        weight += w
    return total / weight if weight else None


def find_runs(his: Side, raw: Side, stems: List[str], beats: float, length: float, guess: Callable[[float], List[float]],
              step: Callable[[], None] = None) -> List[Tuple[float, float, Optional[float]]]:
    """[(from, to, source start)] over the set's beats: the stretches it plays the download straight on (None where
    it's something else). `guess(t)`: where the set's own labels say it might be, tried first."""
    n = int(beats + 1e-6)
    off: List[Optional[float]] = [None] * n          # source minus set time, for each beat; NaN-like None = unknown
    quiet = [False] * n
    cur: Optional[float] = None

    lost = 0                                         # beats in a row found nowhere

    def scan(t: float) -> Optional[float]:
        for size in (8, 4, 2, 1):
            if t + size > beats + 1e-6:
                continue
            near = [cur] if cur is not None else []
            near += [g - t for g in guess(t)]
            for o in near:                            # straight on, or where the labels say
                if (_same(his, raw, stems, t, size, t + o) or 0) >= SURE:
                    return o
            if lost > 4:                              # it has audio of its own here (that's settled): only the likely places
                continue
            # anywhere in the download, on the half beat: the loudest stem narrows it, all of them decide
            loud = sorted(stems, key=lambda s: -sum(map(mul, *(his.heard(s, t, size),) * 2)))[:3]
            found: Dict[float, float] = {}
            m = round(size * his.spb * LOW)
            for s in loud[:2]:
                h = his.heard(s, t, size)
                if (sum(map(mul, h, h)) / max(1, m)) ** 0.5 < QUIET:
                    continue
                best = []
                for k in range(int(length * 2) - size * 2 + 1):
                    best.append((_alike(h, raw.heard(s, k / 2, size))[0], k / 2))
                for q, src in sorted(best, reverse=True)[:6]:
                    found[src] = max(q, found.get(src, 0))
                if step:
                    step()
            scored = [(_same(his, raw, stems, t, size, src) or 0, src) for src in found]
            good = [x for x in scored if x[0] >= SURE]
            if good:
                top = max(good)[0]
                return min((src - t for q, src in good if q > top - 0.02), key=lambda o: (o < (cur or 0), abs(o - (cur or 0))))
        return None

    for b in range(n):
        if step:
            step()
        if cur is not None:
            q = _same(his, raw, stems, b, 1, b + cur)
            quiet[b] = q is None
            if q is None or q >= SURE:
                off[b] = cur
                continue
        elif all(_same(his, raw, [s], b, 1, 0) is None for s in stems):
            quiet[b] = True                           # silence before anything played: worked out below
            continue
        got = scan(float(b))
        off[b] = got
        lost = 0 if got is not None else lost + 1
        cur = got if got is not None else cur
    first = next((o for o in off if o is not None), None)
    for b in range(n):                                # silence at the start leads into what comes first
        if off[b] is None and quiet[b] and all(quiet[:b + 1]):
            off[b] = first
    # a beat or two that's nothing by itself is the crossfade at a cut: part of what comes after it
    b = 0
    while b < n:
        if off[b] is None:
            z = b
            while z < n and off[z] is None:
                z += 1
            if z - b <= 2 and z < n and b > 0:
                off[b:z] = [off[z]] * (z - b)
            b = z
        else:
            b += 1
    z = n                                             # the last of a fade-out is too faint to tell: it's what came before
    while z > 0 and off[z - 1] is None:
        z -= 1
    if 0 < z and n - z <= 4:
        off[z:] = [off[z - 1]] * (n - z)
    runs: List[list] = []
    for b in range(n):
        if runs and (runs[-1][2] is None) == (off[b] is None) and (off[b] is None or abs(runs[-1][2] - off[b]) < 1e-6):
            runs[-1][1] = b + 1.0
        else:
            runs.append([float(b), b + 1.0, off[b]])
    if runs:
        runs[-1][1] = beats
    for x, y in zip(runs, runs[1:]):
        if x[2] is None or y[2] is None:
            continue
        c = y[0]
        if (_same(his, raw, stems, c, 0.5, c + x[2]) or 0) >= SURE:       # the cut is half a beat later
            c += 0.5
        else:                                         # silence before the cut: it can be anywhere in it
            z = int(c)
            while z - 1 > x[0] and quiet[z - 1]:
                z -= 1
            if z < c:
                c = next((float(t) for t in range(z, int(c) + 1) if any(abs(g - (t + y[2])) < 0.1 for g in guess(float(t)))), c)
        x[1] = y[0] = c
    return [(a, z, None if o is None else a + o) for a, z, o in runs if z - a > 1e-6]


def _fade_at_end(his: Side, raw: Side, stems: List[str], a: float, z: float, src: float, bar: float) -> int:
    """How many bars a stretch fades out over at its end (0 = it doesn't): its level against the download's falls away."""
    def level(t: float) -> Optional[float]:
        got = want = 0.0
        for s in stems:
            h, r = his.heard(s, t, 0.5), raw.heard(s, src + t - a, 0.5)
            got, want = got + sum(map(mul, h, h)), want + sum(map(mul, r, r))
        if want < (QUIET ** 2) * len(stems) * his.spb * LOW / 2:
            return None
        return (got / want) ** 0.5
    first, last = level(a), level(z - 0.5)
    if first is None or last is None or last > first * 0.35:
        return 0
    bars = 1
    while a <= z - (bars + 1) * bar + 1e-6 and (level(z - bars * bar - 0.5) or first) < first * 0.85:
        bars += 1
    return bars


# --- as an arrangement --------------------------------------------------------------------------------------

def to_sequence(song: si.Song, runs: list, labels: List[Tuple[str, float, float]], fades: Dict[int, int] = None) -> dict:
    """{"sequence", "starts"} for those runs, `starts` being where each block begins in the set; or {"reason"}."""
    bar = float(song.numerator)
    secs = [(k, n, a, b) for k, (n, a, b) in enumerate(si.source_sections(song)) if not si.is_count_in(n)]
    if any(r[2] is None for r in runs):
        a, z, _ = next(r for r in runs if r[2] is None)
        where = next((n for n, x, y in labels if x - 1e-6 <= a < y), "")
        return {"reason": f"{'its ' + arrange.pretty(where) if where else 'part of it'} plays something that isn't in the multitracks"}

    # each run starts at a section's downbeat, or up to a bar before or after it (a cut early or late)
    enter: List[Tuple[int, float]] = []               # (index into secs, how much earlier than its downbeat the run starts)
    for k, (d0, d1, s0) in enumerate(runs):
        if k == 0 and s0 <= secs[0][2] + 1e-6:
            enter.append((0, secs[0][2] - s0))
            continue
        near = min(range(len(secs)), key=lambda i: abs(secs[i][2] - s0))
        early = secs[near][2] - s0
        if abs(early) > bar + 0.1 or secs[near][2] >= s0 + (d1 - d0) - 0.1:
            inside = next((n for _, n, a, b in secs if a <= s0 < b), "the song")
            return {"reason": f"it cuts into the middle of {inside}"}
        enter.append((near, early))

    names, pins, bars, extra, starts = [], [], [], [], []
    for k, (d0, d1, s0) in enumerate(runs):
        i, early = enter[k]
        nxt = enter[k + 1][1] if k + 1 < len(runs) else 0.0
        stop = s0 + (d1 - d0) + nxt                    # where this run's blocks end in the download
        first = len(names)
        while i < len(secs) and secs[i][2] < stop - 0.1:
            idx, n, a, b = secs[i]
            dst = d0 + (a - s0)
            whole = stop >= min(b, song.length or b) - 0.1       # (its last section can outlast its audio)
            nb = None if whole else (stop - a) / bar
            if nb is not None and abs(nb - round(nb)) > 0.03:
                if k + 1 < len(runs):
                    return {"reason": f"it leaves {n} partway through a bar"}
                nb = -(-(stop - a) // bar)             # the very end: the whole last bar
            label = next((x for x, p, q in labels if abs(p - dst) <= 0.5), "")
            same = not label or arrange._base(arrange.normalize(label)) == arrange._base(arrange.normalize(n))
            names.append(n if same else arrange.pretty(label))
            pins.append(idx)
            bars.append(int(round(nb)) if nb else None)
            extra.append({})
            starts.append(dst)
            i += 1
        if k and abs(early) > 0.1 and len(names) > first:
            q = int(round(early / (bar / 4)))
            if q > 0:
                extra[first].update(bleed=-q, hard=True)
            elif q < 0 and first:
                extra[first - 1].update(bleed=-q, hard=True)
        if fades and fades.get(k) and len(names) > first:
            extra[-1]["fade"] = fades[k]
    if not names:
        return {"reason": "none of the song's sections could be found in it"}
    items = set_arrangements._items(song, names, pins, bars)
    out = []
    for x, n, more in zip(items, names, extra):
        out.append(dict(x if isinstance(x, dict) else {"name": n}, **more) if more else x)
    return {"sequence": out, "starts": starts}


def straight(song: si.Song, sequence: list) -> bool:
    """The song as downloaded, no more."""
    body = [n for n, _, _ in si.source_sections(song) if not si.is_count_in(n)]
    return sequence == body


# --- how close it is ----------------------------------------------------------------------------------------

def _joined(names: List[str]) -> str:
    n = len(names)
    return ", ".join(names[:3]) + (f" and {n - 3} more" if n > 3 else "")


def check(song: si.Song, his: Side, raw: Side, sequence: list, shift: float, step: Callable[[], None] = None) -> dict:
    """Every stem of the rebuilt arrangement against the set, beat by beat. {"blocks": [{"name", "start", "end",
    "state": "done" or "check", "why"}], "mix": {stem: {"db"} or {"on": False}} his balance where it isn't the
    download's, "only": his tracks the download doesn't have, "missing": the download's stems his set doesn't}."""
    made = rebuilt_side(song, sequence, raw)
    placed = [p for p in arrange.place(song, sequence)[0]]
    names = {k: s["name"] for k, s in raw.stems.items() if not is_cue(k)}
    beats: Dict[str, List[tuple]] = {}
    mix: Dict[str, dict] = {}
    end = placed[-1].dst_end
    for k, nm in names.items():
        if step:
            step()
        if k not in his.stems or not his.stems[k]["on"]:
            mix[nm] = {"on": False}
            continue
        rows = []
        for b in range(int(end + 1e-6)):
            h, m = his.heard(k, b - shift, 1), made.heard(k, b, 1)
            rows.append(_alike(h, m))
        beats[nm] = rows
        ratios = sorted(20 * _log10(h / m) for q, h, m in rows if q >= SURE)
        if ratios:
            g = ratios[len(ratios) // 2]
            if abs(g) >= LEVEL:
                mix[nm] = {"db": round(g * 2) / 2}
    blocks = []
    for p in placed:
        if si.is_count_in(p.name):
            continue
        out, extra, other, level = [], [], [], []
        for nm, rows in beats.items():
            g = (mix.get(nm) or {}).get("db", 0.0)
            seen = {"out": 0, "extra": 0, "other": 0, "level": 0}
            for q, h, m in rows[int(p.dst_start):int(p.dst_end + 1e-6)]:
                floor = QUIET * 4                       # quieter than this and nobody hears which it is
                if h < floor and m < floor:
                    continue
                if h < QUIET * 1.5 and m >= floor:
                    seen["out"] += 1
                elif m < QUIET * 1.5 and h >= floor:
                    seen["extra"] += 1
                elif q < 0.8:
                    seen["other"] += 1
                elif abs(20 * _log10(h / m) - g) > 4:
                    seen["level"] += 1
            for kind, box in (("out", out), ("extra", extra), ("other", other), ("level", level)):
                if seen[kind]:
                    box.append(nm)
        why = []
        if out:
            why.append(f"{_joined(out)} drop{'s' if len(out) == 1 else ''} out in your version")
        if extra:
            why.append(f"{_joined(extra)} play{'s' if len(extra) == 1 else ''} only in your version")
        if other:
            why.append(f"{_joined(other)} sound{'s' if len(other) == 1 else ''} different for a moment")
        if level:
            why.append(f"{_joined(level)} change{'s' if len(level) == 1 else ''} level")
        blocks.append({"name": p.name, "start": p.dst_start, "end": p.dst_end, "state": "check" if why else "done",
                       "why": "; ".join(why)})
    only = [s["name"] for k, s in his.stems.items() if k not in raw.stems and s["on"] and not is_cue(k)]
    missing = [nm for k, nm in names.items() if k not in his.stems]
    return {"blocks": blocks, "mix": mix, "only": only, "missing": missing}


def _log10(x: float) -> float:
    import math
    return math.log10(x) if x > 0 else -9.0


# --- a song's versions -------------------------------------------------------------------------------------

def versions(folder: Path, only: str = "", bar: float = None) -> List[dict]:
    """The Ableton versions a folder has: [{"name", "set", "sets": [(path, key)], "keys"}]. A folder of Live
    projects: each layout, its keys together. A song with its own download: its arrangements that play a set."""
    from . import setsong
    folder = Path(folder)
    cur = si.load_settings(folder)
    named = {a["set"]: a.get("name") for a in cur.get("arrangements") or [] if isinstance(a, dict) and a.get("set")}
    out = []
    if setsong.is_set_song(folder):
        for k, g in enumerate(setsong.layouts(folder, bar)):
            name = next((named[r] for r, _ in g["sets"] if named.get(r)), None) or (cur.get("base_name") if k == 0 else "") \
                or g["variant"] or f"Arrangement {k + 1}"
            out.append({"name": name, "sets": list(g["sets"])})
    else:
        for rel, name in named.items():
            g = setsong.layout_of(folder, rel, bar)
            out.append({"name": name, "sets": list(g["sets"]) if g else [(rel, setsong.key_of(rel))]})
    for v in out:
        v["keys"] = list(dict.fromkeys(k for _, k in v["sets"] if k))
        v["set"] = v["sets"][0][0]
    return [v for v in out if not only or v["name"] == only]


def _pick_set(song: si.Song, folder: Path, sets: list) -> Tuple[str, Optional[setaudio.SetAudio]]:
    """The project to listen to: one in the download's key whose audio is all there, else the first."""
    from .service import key_root
    want = key_root(song.key)
    order = sorted(sets, key=lambda x: (key_root(x[1]) != want if x[1] and want is not None else False))
    first = ("", None)
    for rel, _ in order:
        try:
            sa = setaudio.load(folder, rel, song.numerator, loose=True)
        except ValueError:
            continue
        if first[1] is None:
            first = (rel, sa)
        if not sa.missing:
            return rel, sa
    return first


def _guess(song: si.Song, sa: setaudio.SetAudio) -> Callable[[float], List[float]]:
    """Where the labels say the set may be in the download at a time: its section's namesakes, from the same spot."""
    secs = si.source_sections(song)
    names = [n for n, _, _ in secs]

    def at(t: float) -> List[float]:
        out = [t]
        for n, a, b in sa.sections:
            if a - song.numerator <= t < b:
                try:
                    out += [secs[i][1] + (t - a) for i in arrange.candidates(n, names)]
                except arrange.SectionNotFound:
                    pass
        return [x for x in dict.fromkeys(out) if x >= 0]
    return at


def _real(song: si.Song, folder: Path, file: str) -> Path:
    """The file to listen to for a clip: the download's own when the set just has another copy of it (same name and
    size), so a gigabyte of the same stems isn't read, or fetched from Google Drive, twice."""
    p = Path(os.path.normpath(Path(folder) / file))
    for ext in {p.suffix, p.suffix.lower()}:
        mine = Path(os.path.normpath(Path(song.folder) / "MultiTracks" / (re.sub(r"-\d+$", "", p.stem) + ext)))
        try:
            if mine != p and mine.stat().st_size == p.stat().st_size:
                return mine
        except OSError:
            pass
    return p


def plain(song: si.Song, folder: Path, sa: setaudio.SetAudio, levels: bool = True) -> bool:
    """The set plays the download's own files straight through, at their own levels: it's the song as downloaded, and
    nobody has to listen to know it (its Guide and Click aside: `own_guide`). `levels=False`: at any levels."""
    his, raw = set_side(song, folder, sa), raw_side(song)
    if abs(sa.bpm - song.bpm) > 0.05 or sa.pitch or {k for k, s in his.stems.items() if s["on"] and not is_cue(k)} \
            != {k for k in raw.stems if not is_cue(k)}:
        return False
    bar = song.numerator
    for k, s in his.stems.items():
        if is_cue(k) or not s["on"]:
            continue
        mine = Path(os.path.normpath(Path(song.folder) / raw.stems[k]["clips"][0]["file"]))
        upto = 0.0
        for c in sorted(s["clips"], key=lambda c: c["at"]):
            at = c["at"] + sa.start                   # from the set's beginning, where the download starts
            if _real(song, folder, c["file"]) != mine or abs(c["sec"] - at * his.spb) > 0.01 or (levels and abs(c["gain"]) >= LEVEL) \
                    or max(c["fin"], c["fout"]) > 1 or at - upto > 0.01 + (bar if not upto else 0):
                return False
            upto = at + c["len"]
        if upto < song.length - bar:
            return False
    return not any(c.pitch for t in sa.tracks for c in t.clips if t.on and not is_cue(t.name))


def own_guide(song: si.Song, folder: Path, sa: setaudio.SetAudio) -> bool:
    """The set's Guide is a recording of its own, not the download's (someone added or moved a spoken cue)."""
    theirs = Path(os.path.normpath(Path(song.folder) / "MultiTracks"))       # (the song may play another Guide itself)
    return any(re.search("guide", s.name, re.I) for s in song.stems) and any(c.file and _real(song, folder, c.file).parent != theirs
                                for t in sa.tracks if t.on and re.search("guide", t.name, re.I) for c in t.clips)


def needs(song: si.Song, folder: Path, vs: List[dict]) -> List[Path]:
    """The audio files a look at these versions reads, both sides (none for those that are plainly the download)."""
    out: List[Path] = []
    raw = raw_side(song)
    listen = []
    for v in vs:
        sa = _pick_set(song, folder, v["sets"])[1]
        if sa is not None and not plain(song, folder, sa):
            listen.append(v)
    vs = listen
    if not vs:
        return []
    out += [Path(song.folder) / f for f in raw.files() if not is_cue(Path(f).stem)]
    for v in vs:
        _, sa = _pick_set(song, folder, v["sets"])
        if sa is not None:
            side = set_side(song, folder, sa)
            out += [_real(song, folder, c["file"]) for k, s in side.stems.items() if s["on"] and not is_cue(k) for c in s["clips"]]
    return list(dict.fromkeys(Path(os.path.normpath(p)) for p in out))


def look(song: si.Song, folder: Path, v: dict, lows: Dict[Path, array], step: Callable[[], None] = None) -> dict:
    """One version, rebuilt: {"name", "keys", "set", "state": "same" (the song as downloaded), "rebuilt" or "cant",
    "why", "sequence", "blocks", "labels", "waves", "mix", "only", "missing", "shift", "play"}. `labels`: the set's own
    sections [(name, from, to)] on the rebuilt one's beats, as `blocks` are. `lows`: the small copies, by file."""
    folder = Path(folder)
    row = {"name": v["name"], "keys": v["keys"], "set": v["set"], "state": "cant", "why": "", "sequence": [], "blocks": [],
           "labels": [], "waves": None, "mix": {}, "only": [], "missing": [], "shift": 0.0, "play": None, "heard": "",
           "guide": False}
    rel, sa = _pick_set(song, folder, v["sets"])
    if sa is None:
        return dict(row, why="its Ableton set couldn't be read")
    row.update(set=rel, heard=next((k for r, k in v["sets"] if r == rel), ""), guide=own_guide(song, folder, sa))
    if plain(song, folder, sa):
        return dict(row, state="same", sequence=[n for n, _, _ in si.source_sections(song) if not si.is_count_in(n)])
    if abs(sa.bpm - song.bpm) > 0.05:
        return dict(row, why=f"it plays at {sa.bpm:g} BPM and the multitracks are {song.bpm:g}")
    his, raw = set_side(song, folder, sa), raw_side(song)
    put = lambda side: side.low.update({f: lows[p] for f in side.files()
                                        for p in [_real(song, side.folder, f)] if p in lows})
    put(his), put(raw)
    stems = [k for k in raw.stems if not is_cue(k) and k in his.stems and his.stems[k]["on"]
             and any(c["file"] in his.low for c in his.stems[k]["clips"])]
    if not stems:
        return dict(row, why="none of its tracks have the multitracks' names")
    beats = sa.end - sa.start
    runs = find_runs(his, raw, stems, beats, song.length, _guess(song, sa), step)
    heard = sum(z - a for a, z, s in runs if s is not None)
    if heard < beats / 2:
        other = sa.pitch or (v["keys"] and song.key not in v["keys"])
        return dict(row, why="its audio is in another key, so it can't be matched by ear" if other else
                    "most of its audio isn't in the multitracks (another recording?)")
    fades = {}
    if runs[-1][2] is not None:
        a, z, s = runs[-1]
        at = max(a, z - 4 * song.numerator)
        fades[len(runs) - 1] = _fade_at_end(his, raw, stems, at, z, s + at - a, song.numerator)
    got = to_sequence(song, runs, sa.sections, fades)
    if "reason" in got:
        return dict(row, why=got["reason"])
    seq = got["sequence"]
    placed = [p for p in arrange.place(song, seq)[0] if not si.is_count_in(p.name)]
    shift = placed[0].dst_start - got["starts"][0]
    found = check(song, his, raw, seq, shift, step)
    made = rebuilt_side(song, seq, raw, found["mix"])
    same = straight(song, seq) and not found["mix"] and not found["only"] and all(b["state"] == "done" for b in found["blocks"])
    end = placed[-1].dst_end
    return dict(row, state="same" if same else "rebuilt", sequence=seq, shift=shift, **found,
                labels=_labels(sa, shift, found["blocks"], song.numerator),
                waves=None if same else {"yours": wave_of(his, -shift, end, step), "rebuilt": wave_of(made, 0.0, end, step)},
                play={"yours": _play(his), "rebuilt": _play(made), "length": placed[-1].dst_end * made.spb, "shift": shift * made.spb})


def _labels(sa: setaudio.SetAudio, shift: float, blocks: List[dict], bar: float) -> List[Tuple[str, float, float]]:
    """The set's own sections, to show over the rebuilt one's. A label up to a bar off the block it names (some Guide
    clips are cut a bar early) goes on that block: it would look like a difference, and it isn't one you can hear."""
    end, out = blocks[-1]["end"], []
    for n, a, _ in sa.sections:
        if not n.strip() or si.is_count_in(n) or a + shift >= end - 1e-6:
            continue
        nm, at = arrange.pretty(n), max(0.0, a + shift)
        base = arrange._base(arrange.normalize(nm))
        near = min((b["start"] for b in blocks if arrange._base(arrange.normalize(b["name"])) == base), key=lambda x: abs(x - at), default=at)
        out.append((nm, near if abs(near - at) <= bar + 1e-6 else at))
    return [(n, a, z) for (n, a), z in zip(out, [a for _, a in out[1:]] + [end]) if z > a]


WAVE = 900               # points across a version's waveform


def wave_of(side: Side, start: float, beats: float, step: Callable[[], None] = None) -> List[float]:
    """How loud a side is all along (its stems together, without the Click and Guide), to draw: WAVE levels, 0 to 1."""
    stems = [k for k, s in side.stems.items() if s["on"] and not is_cue(k) and any(c["file"] in side.low for c in s["clips"])]
    wide, out = beats / WAVE, []
    for i in range(WAVE):
        if step and not i % 50:
            step()
        x = array("f", bytes(4 * round(wide * side.spb * LOW)))
        for k in stems:
            x = array("f", map(add, x, side.heard(k, start + i * wide, wide)))
        out.append(round((sum(map(mul, x, x)) / max(1, len(x))) ** 0.5, 5))
    return out


def _play(side: Side) -> List[dict]:
    """A side for the browser to play, in seconds: every stem but the Click and Guide."""
    s = side.spb
    return [{"name": x["name"], "clips": [{"file": c["file"], "at": c["at"] * s, "src": c["sec"], "len": c["len"] * s,
                                           "gain": c["gain"], "fin": c["fin"] * s, "fout": c["fout"] * s} for c in x["clips"]]}
            for k, x in side.stems.items() if x["on"] and not is_cue(k)]


# --- one look at a time, in the background -----------------------------------------------------------------

JOB: dict = {}
_LOCK = threading.Lock()


def _open(keep: Path, src: Path, only: str) -> tuple:
    song = si.read_multitracks(keep)
    if song.set_path or not any(s.file for s in song.stems):
        raise ValueError("The song to rebuild from has to have its MultiTracks download.")
    vs = versions(src, only, song.numerator)
    if not vs:
        raise ValueError("No Ableton versions to rebuild were found.")
    return song, vs, needs(song, src, vs)


def before(keep: Path, src: Path, only: str = "") -> dict:
    """What a look would take: {"versions": [{"name", "keys"}], "files", "bytes", "online_bytes"}."""
    from .app import is_online_only
    _, vs, files = _open(keep, src, only)
    stats = [p.stat() for p in files]
    return {"versions": [{"name": v["name"], "keys": v["keys"]} for v in vs], "files": len(files),
            "bytes": sum(s.st_size for s in stats), "online_bytes": sum(s.st_size for s in stats if is_online_only(s))}


def start(keep: Path, src: Path, only: str = "") -> dict:
    """Listen to every Ableton version in `src` against the download in `keep` (the same folder for a song that has
    both). One at a time: a new look ends the one before it."""
    song, vs, files = _open(keep, src, only)
    with _LOCK:
        if JOB:
            JOB["stop"] = True
        job = {"id": os.urandom(6).hex(), "keep": str(keep), "from": str(src), "done": 0.0, "what": "Getting ready",
               "versions": None, "error": "", "stop": False}
        globals()["JOB"] = job
    threading.Thread(target=_work, args=(job, song, Path(src), vs, files), daemon=True).start()
    return state(job["id"])


def _work(job: dict, song: si.Song, src: Path, vs: list, files: List[Path]) -> None:
    def step():
        if job["stop"]:
            raise Cancelled()
    try:
        lows: Dict[Path, array] = {}
        for k, p in enumerate(files):
            name = re.sub(r"^Freeze | *\[[^\]]*\](-\d+)?$", "", p.stem)      # "Freeze Bass [2025-07-07 073454]-1"
            job.update(what=f"Listening to {name} · {k + 1} of {len(files)}", done=0.85 * k / max(1, len(files)))
            step()
            try:
                lows[p] = Recording(p).low(step)
            except (OSError, ValueError, struct.error) as e:
                raise ValueError(f"{p.name} couldn't be read ({e})")
        out = []
        for k, v in enumerate(vs):
            job.update(what=f"Finding {v['name']} in the multitracks", done=0.85 + 0.15 * k / len(vs))
            out.append(look(song, src, v, lows, step))
        job.update(versions=out, done=1.0, what="")
    except Cancelled:
        job.update(error="Stopped.", what="")
    except Exception as e:                            # said in the window; the log has the rest
        from .applog import log
        log.exception("Rebuilding from the multitracks")
        job.update(error=str(e) or e.__class__.__name__, what="")


def state(job_id: str) -> dict:
    j = JOB
    if not j or j["id"] != job_id:
        raise ValueError("That look at the multitracks isn't running any more.")
    return {k: v for k, v in j.items() if k != "stop"}


def stop(job_id: str) -> None:
    if JOB and JOB["id"] == job_id:
        JOB["stop"] = True


def clip(folder: Path, file: str, start_: float, end: float) -> bytes:
    """A stretch of one of a song's own audio files, to hear it."""
    folder = Path(folder).resolve()
    p = Path(os.path.normpath(folder / file))
    if p.suffix.lower() not in (".wav", ".aif", ".aiff") or folder not in p.resolve().parents or not p.is_file():
        raise ValueError("No such audio in this song.")
    return Recording(p).stretch(start_, end)


# --- keeping it --------------------------------------------------------------------------------------------

def _mark(folder: Path, rel: str) -> Optional[list]:
    try:
        st = (Path(folder) / rel).stat()
        return [st.st_size, int(st.st_mtime)]
    except OSError:
        return None


def settle(folder: Path, rel: str) -> None:
    """Remember that an Ableton set in the song is the song as downloaded, so nobody is asked to rebuild it (until the
    set is saved again)."""
    cur = si.load_settings(folder)
    mark = _mark(folder, rel)
    if mark:
        cur["same"] = dict(cur["same"] if isinstance(cur.get("same"), dict) else {}, **{rel: mark})
        si.save_settings(folder, cur)


def is_same(folder: Path, rel: str, cur: dict) -> bool:
    """Whether a set was found to be the song as downloaded, and hasn't changed since."""
    got = cur.get("same") if isinstance(cur.get("same"), dict) else {}
    return bool(rel) and rel in got and got[rel] == _mark(folder, rel)


def save(folder: Path, picked: List[dict], replace: bool = False) -> List[str]:
    """Save rebuilt versions with the song: [{"name", "sequence", "mix"}]. A name that's taken gets a number, unless
    `replace`: then the arrangement of that name (it played an Ableton set) becomes this one. His balance, where it
    isn't the download's, is kept as a mix of the same name. Returns the names saved."""
    from .editor_arrangements import clean_arrangements
    folder = Path(folder)
    cur = si.load_settings(folder)
    arrs = [a for a in cur.get("arrangements") or [] if isinstance(a, dict)]
    mixes, default = si.clean_mixes(cur.get("mixes"), cur.get("default_mix"))
    done = []
    for v in picked:
        seq = v.get("sequence")
        if not isinstance(seq, list) or not seq:
            raise ValueError("That version wasn't rebuilt.")
        name = re.sub(r'[/\\:*?"<>|]+', " ", str(v.get("name") or "")).strip()[:60] or "Rebuilt"
        at = next((i for i, a in enumerate(arrs) if a.get("name") == name), None)
        if at is not None and replace:
            old = arrs[at]
            if old.get("set"):                        # its set stays in the folder; it isn't added again (setsong.sync)
                cur["rebuilt"] = list(dict.fromkeys(list(cur.get("rebuilt") or []) + [old["set"]]))
            arrs[at] = {"name": name, "sequence": seq, "locked": False}
        else:
            taken = {str(a.get("name", "")).lower() for a in arrs}
            base, n = name[:56], 2
            while name.lower() in taken:
                name, n = f"{base} {n}", n + 1
            arrs.append({"name": name, "sequence": seq, "locked": False})
        done.append(name)
        if v.get("mix"):
            mixes = [m for m in mixes if m["name"].lower() != name.lower()] + [{"name": name, "tracks": v["mix"]}]
    cur["arrangements"] = clean_arrangements(arrs, folder.name)
    cur["mixes"], cur["default_mix"] = si.clean_mixes(mixes, default)
    si.save_settings(folder, cur)
    return done
