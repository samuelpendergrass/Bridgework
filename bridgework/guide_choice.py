"""Your own Guide on a song with its MultiTracks download, or the download's.

A finished set that plays the download straight through often has a Guide of its own: a cue added or moved, then
consolidated in Live. Where there is one the Song tab offers it, so the Ableton version needn't be kept just for
its cues. Picked (song.json "guide_from"), everything the set's Guide track plays is written along the download's
timeline as Bridgework/Your guide.wav, each clip at its own level, and the song uses that wherever it used the
download's Guide. The download isn't changed, and the file stays when the choice goes back, or the set goes.

Only for a set that runs along the download. One that's cut another way has its Guide cut with it: that's its
arrangement's, whose cues Bridgework calls by the parts' names.
"""
from __future__ import annotations

import json
import re
import sys
import wave
from array import array
from pathlib import Path
from typing import Dict, List, Optional

from . import rebuild, setaudio, shared
from . import song_import as si

WAV, SPEC = "Your guide.wav", "own-guide.json"
_seen: Dict[tuple, bool] = {}              # (set, its size and time) -> has it a Guide to offer


def _spec(folder: Path) -> dict:
    """What the written Guide was made from ({} when there is none)."""
    out = Path(folder) / si.OUTPUT_FOLDER
    try:
        d = json.loads((out / SPEC).read_text(encoding="utf-8"))
        return d if isinstance(d, dict) and (out / WAV).is_file() else {}
    except (OSError, ValueError):
        return {}


def _offers(song: si.Song, folder: Path, rel: str) -> bool:
    mark = rebuild._mark(folder, rel)
    if mark is None:
        return False
    key = (str(folder / rel), *mark)
    if key not in _seen:
        try:
            sa = setaudio.load(folder, rel, song.numerator, loose=True)
        except (OSError, ValueError):
            return False
        _seen[key] = rebuild.own_guide(song, folder, sa) and rebuild.plain(song, folder, sa, levels=False)
    return _seen[key]


def info(song: si.Song) -> Optional[dict]:
    """{"sets": [{"set", "name"}] with a Guide of their own, "from": the one picked ("" = the download's)}; None
    when there's nothing to pick."""
    folder = Path(song.folder)
    if not si.main_set(folder):
        return None
    cur, kept = si.load_settings(folder), _spec(folder).get("set")
    names = {a["set"]: a.get("name") for a in cur.get("arrangements") or [] if isinstance(a, dict) and a.get("set")}
    same = cur.get("same") if isinstance(cur.get("same"), dict) else {}
    sets = [{"set": rel, "name": names.get(rel) or Path(rel).stem} for rel in dict.fromkeys([*names, *same, *([kept] if kept else [])])
            if rel == kept or _offers(song, folder, rel)]
    return {"sets": sets, "from": str(cur.get("guide_from") or "") if _spec(folder).get("set") == cur.get("guide_from") else ""} if sets else None


def choose(folder: Path, rel: str) -> List[str]:
    """Use this set's Guide on the song ("" = the download's). Returns notes."""
    folder = Path(folder)
    song = si._read_multitracks(folder)
    if rel and rel not in [s["set"] for s in (info(song) or {"sets": []})["sets"]]:
        raise ValueError("That Ableton set has no Guide of its own for this song.")
    notes = write(folder, rel) if rel else []
    cur = si.load_settings(folder)
    if rel:
        cur["guide_from"] = rel
    else:
        cur.pop("guide_from", None)
    si.save_settings(folder, cur)
    return notes


def stale(folder: Path) -> bool:
    """The set was saved again in Live since its Guide was written."""
    rel = si.load_settings(folder).get("guide_from")
    mark = rebuild._mark(folder, rel) if rel else None
    return bool(mark) and [_spec(folder).get("set"), _spec(folder).get("mark")] != [rel, mark]


def write(folder: Path, rel: str) -> List[str]:
    """Write what a set's Guide plays, along the download's timeline."""
    folder = Path(folder)
    song = si._read_multitracks(folder)
    mark, done = rebuild._mark(folder, rel), _spec(folder)
    if done.get("set") == rel and (mark is None or done.get("mark") == mark):
        return []                                            # as it was: nothing to do
    sa = setaudio.load(folder, rel, song.numerator, loose=True)
    spb = 60 / sa.bpm
    clips = [c for t in sa.tracks if t.on and re.search("guide", t.name, re.I) for c in t.clips if c.file]
    files: Dict[str, rebuild.Recording] = {}
    for f in dict.fromkeys(c.file for c in clips):
        p = rebuild._real(song, folder, f)
        if not p.is_file():
            raise ValueError(f"{Path(f).name}, which the set's Guide plays, isn't in the song's folder.")
        files[f] = rebuild.Recording(p)
    if not files:
        raise ValueError("The set's Guide plays nothing.")
    first = files[clips[0].file]
    rate, ch = first.rate, min(2, max(r.ch for r in files.values()))
    total = int((song.length * 60 / song.bpm + 1) * rate)
    out = array("h", bytes(2 * ch * total))
    upto = 0
    for c in sorted(clips, key=lambda c: c.time):
        r = files[c.file]
        sec = setaudio._sec_at(c.warp, c.start) if c.warped and len(c.warp) > 1 else c.start * (spb if c.warped else 1)
        at, n = round(c.time * spb * rate), round((c.end - c.time) * spb * rate)
        skip = max(0, -at, -round(sec * rate))
        at, sec, n = at + skip, sec + skip / rate, min(n - skip, total - at - skip)
        fin, fout = (round(x * (spb if c.warped else 1) * rate) for x in (c.fade_in, c.fade_out))
        _lay(out, ch, r, at, sec, n, rate, 10 ** (c.gain / 20), at < upto, max(0, fin - skip), fout)
        upto = max(upto, at + n)
    dest = folder / si.OUTPUT_FOLDER
    dest.mkdir(parents=True, exist_ok=True)
    tmp = dest / f".{WAV}.part"
    with wave.open(str(tmp), "wb") as w:
        w.setnchannels(ch)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(out.tobytes() if sys.byteorder == "little" else _swapped(out))
    tmp.replace(dest / WAV)
    shared.write_json(dest / SPEC, {"set": rel, "mark": mark})
    return []


def _swapped(x: array) -> bytes:
    x = array("h", x)
    x.byteswap()
    return x.tobytes()


def _lay(out: array, ch: int, r: "rebuild.Recording", at: int, sec: float, n: int, rate: int, gain: float, add: bool,
         fin: int, fout: int) -> None:
    """Put `n` frames of a recording from `sec` at frame `at`, a second at a time, at its level; on top of what's there
    when `add`. A recording at another rate is read between its samples."""
    step = r.rate / rate
    with open(r.path, "rb") as f:
        for k in range(0, max(0, n), rate):
            m = min(rate, n - k)
            pos = sec * r.rate + k * step
            a = round(pos) if step == 1 else int(pos)
            f.seek(r.at + a * r.frame)
            raw = f.read(max(0, min(int(m * step) + 2, r.frames - a)) * r.frame)
            x = r._numbers(raw)
            have = len(x) // r.ch
            if not have:
                return
            if step == 1:
                at_, part = None, [x[c:m * r.ch:r.ch] for c in range(min(ch, r.ch))]
            else:
                at_ = [(pos - a) + i * step for i in range(m)]
                part = []
                for c in range(min(ch, r.ch)):
                    y = x[c::r.ch]
                    part.append([y[i] + (y[min(i + 1, have - 1)] - y[i]) * (p - i) for p in at_ for i in (int(p),) if i < have])
            for c in range(ch):
                y = part[c % len(part)]
                if gain != 1 or k < fin or k + m > n - fout:
                    edge = lambda i: min(1.0, (i + 1) / fin if fin else 1.0, (n - i) / fout if fout else 1.0)
                    faded = k < fin or k + m > n - fout
                    y = [v * gain * (edge(k + i) if faded else 1) for i, v in enumerate(y)]
                here = slice((at + k) * ch + c, (at + k + len(y)) * ch, ch)
                if add:
                    y = [p + q for p, q in zip(out[here], y)]
                out[here] = array("h", [32767 if v > 32767 else -32768 if v < -32768 else int(v) for v in y])


def use(song: si.Song) -> None:
    """Point the song's Guide at the one picked. Called as the song is read, before the cue folder's cues are added."""
    from . import made
    folder = Path(song.folder)
    rel = si.load_settings(folder).get("guide_from")
    g = made.guide_stem(song)
    if not rel or g is None or _spec(folder).get("set") != rel:
        return
    f = folder / si.OUTPUT_FOLDER / WAV
    try:
        g.frames, g.rate = si.audio_info(f)
        g.size = f.stat().st_size
    except (ValueError, OSError):
        return
    g.file = f"../{si.OUTPUT_FOLDER}/{WAV}"
    song.notes.append(f"the Guide is your own, from {Path(rel).name}")
