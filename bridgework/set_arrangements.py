"""Arrangements from the old hand-built sets in a song's folder.

Before the app, each arrangement was its own Ableton set ("Multitrack with Lyrics MIDI
(students).als"). The app keeps the arrangements itself, so those sets are read once: the order
of their Guide clips (and how long each plays) becomes an arrangement of the song's sections.
A set is only imported when what it plays can be laid out again from the song's own sections and
lines up with it; anything else (another tempo, extra audio, a section the song doesn't have, a
cut that starts partway in) is listed with the reason and left alone. The old files aren't touched.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Dict, List, Optional

from . import als, arrange
from . import song_import as si

TOL = 0.01


def arrangement_name(path: Path, song: si.Song) -> str:
    """"Multitrack with Lyrics MIDI (Landen edit).als" -> "Landen edit"."""
    stem = path.stem
    if path.name == si.MAIN_SET and si.main_set(path.parent) != si.MAIN_SET:
        return "Custom edit"              # MultiTrack.als edited in Live; the download is read from its backup
    parens = [p.strip() for p in re.findall(r"\(([^()]*)\)", stem) if p.strip()]
    if parens:
        return parens[-1][:60]
    stem = re.sub(r"multitrack with lyrics midi|multitrack|\d+(\.\d+)?\s*bpm|[-_]+", " ", stem, flags=re.I)
    title = re.sub(r"\([^)]*\)", "", song.title).strip()
    stem = re.sub(re.escape(title), "", stem, flags=re.I) if title else stem
    return re.sub(r"\s+", " ", stem).strip()[:60] or "Finished set"


def _items(song: si.Song, names: List[str], pins: List[Optional[int]], bars: List[Optional[int]]) -> list:
    """The arrangement's sequence: plain names where the song's own matching lands on the right audio,
    the section picked by hand where it doesn't, and shortened blocks with their bars."""
    plain, _ = arrange.place(song, names)
    secs = si.source_sections(song)
    body = [x for x in plain if x.name != "Count In"]
    items = []
    for n, pin, nb, pl in zip(names, pins, bars, body):
        it: object = n
        if pin is not None and abs(secs[pin][1] - pl.src_start) > TOL:
            it = {"name": n, "audio": pin}
        if nb:
            it = dict(it if isinstance(it, dict) else {"name": n}, bars=nb)
        items.append(it)
    return items


def _offset(times: List[float], section_starts: List[float], bar: float) -> float:
    """How far after a hand-built Guide clip's start its section's downbeat falls (the Guide is split
    early): whichever of the usual values makes the most clip starts land on the song's sections."""
    options = [bar, 4.0, 3.0, 2.0, 0.0, 1.0]
    def hits(off):
        return sum(1 for t in times[1:] if any(abs(t + off - a) <= 0.05 for a in section_starts))
    return max(options, key=lambda o: (hits(o), o == bar))


def _plan(label_names: List[str], lengths: List[Optional[float]], pins: List[Optional[int]], body: list, bar: float):
    """For each clip, which song section it starts at (an index into `body`), how many consecutive
    sections it covers and, when shortened, how many bars. Fewest jumps through the song wins."""
    n = len(body)
    names = [b[1][0] for b in body]
    cands: List[list] = []
    for label, L, pin in zip(label_names, lengths, pins):
        try:
            ks = arrange.candidates(label, names)
        except arrange.SectionNotFound:
            return f"has a section the song doesn't ({label})"
        # hand labels number sections their own way (V2 for what the song calls Verse 3): any section
        # with the same base name can stand in, and the fewest jumps decides
        base = arrange._base(arrange.normalize(label))
        ks = sorted(set(ks) | {i for i, n in enumerate(names) if arrange._base(arrange.normalize(n)) == base})
        if pin is not None:
            ks = [k for k in ks if body[k][0] == pin] or ks
        opts = []
        for k in ks:
            full = body[k][1][2] - body[k][1][1]
            if L is None or abs(L - full) <= TOL:
                opts.append((k, 1, None))
            elif L < full and abs(L / bar - round(L / bar)) <= TOL and round(L / bar) >= 1:
                opts.append((k, 1, int(round(L / bar))))
            else:
                cum, m = full, 1
                while cum < L - TOL and k + m < n:
                    cum += body[k + m][1][2] - body[k + m][1][1]
                    m += 1
                if abs(cum - L) <= TOL and m > 1:
                    opts.append((k, m, None))
        if not opts:
            return f"{label} plays {L / bar:g} bars, which doesn't fit the song's {label}"
        cands.append(opts)
    cost = [{o: (0.0 if o[0] == 0 else 1.0) for o in cands[0]}]
    back: List[dict] = [{}]
    for i in range(1, len(cands)):
        c, bk = {}, {}
        for o in cands[i]:
            c[o], bk[o] = min((cost[-1][q] + (0 if o[0] == q[0] + q[1] else 1) + (0.01 if o[0] < q[0] + q[1] else 0), q)
                              for q in cands[i - 1])
        cost.append(c)
        back.append(bk)
    o = min(cost[-1], key=lambda x: (cost[-1][x], x))
    path = [o]
    for i in range(len(cands) - 1, 0, -1):
        o = back[i][o]
        path.append(o)
    return path[::-1]


def analyze(song: si.Song, path: Path) -> dict:
    """{"sequence": [...]} for a set that can be imported, else {"reason": why not}."""
    from . import scan, setaudio
    if scan.is_skip_set(path.stem, song.title):
        return {"reason": "looks like a test or copy"}
    try:
        xml = als.read_als(path)
        rows = arrange.guide_rows(xml)
    except (OSError, EOFError, AttributeError, ValueError):
        return {"reason": "couldn't be read"}
    try:                     # the tempo its audio plays at, not the tempo box (sets get saved at 129 by mistake)
        bpm = setaudio.read(path, Path(song.folder), song.numerator).bpm
    except ValueError:
        bpm = arrange._tempo(xml)
    if abs(bpm - song.bpm) > 0.05:
        return {"reason": f"plays at {bpm:g} bpm, not the song's {song.bpm:g}"}
    if not rows:
        return {"reason": "has no Guide clips"}
    bar = float(song.numerator)
    secs = si.source_sections(song)
    body = [(i, x) for i, x in enumerate(secs) if not si.is_count_in(x[0])]
    guide_file = next((s.file for s in song.stems if s.name.lower() == "guide"), "")
    clips = [r for r in rows if not si.is_count_in(r[4])]
    if len(clips) < 2:
        return {"reason": "has fewer than two sections"}
    counted_in = len(clips) < len(rows) and si.is_count_in(rows[0][4])

    off = _offset([r[0] for r in clips], [x[1][1] for x in body], bar)
    starts = [r[0] + off for r in clips]
    if not counted_in and clips[0][0] < 0.5:
        starts[0] = body[0][1][1]                           # the first clip holds the song's own count-in too
    lengths: List[Optional[float]] = [starts[i + 1] - starts[i] for i in range(len(clips) - 1)] + [None]
    pins: List[Optional[int]] = []
    for r in clips:
        k = None
        if r[2] is not None and r[3] == guide_file:         # the song's own Guide audio: say where it comes from
            k = next((i for i, x in body if abs(x[1] - (r[2] + off)) <= 0.05), None)
            if k is None and abs(r[2]) <= 0.05 and not counted_in and r is clips[0]:
                k = body[0][0]
        pins.append(k)
    labels = [arrange.pretty(r[4]) for r in clips]
    plan = _plan(labels, lengths, pins, body, bar)
    if isinstance(plan, str):
        return {"reason": plan}

    names, audio, bars, first = [], [], [], []
    for label, (k, m, nb) in zip(labels, plan):
        first.append(len(names))
        for j in range(m):
            names.append(label if j == 0 else body[k + j][1][0])
            audio.append(body[k + j][0])
            bars.append(nb if j == 0 else None)
    try:
        items = _items(song, names, audio, bars)
        placed, _ = arrange.place(song, items)
    except arrange.SectionNotFound:
        return {"reason": "can't be laid out from the song's sections"}
    got = [x for x in placed if x.name != "Count In"]
    for i, (a, n) in enumerate(zip(starts, labels)):
        if abs(got[first[i]].dst_start - a) > TOL:
            return {"reason": f"lines up differently from {n} on"}
    if len(items) == len(body) and all(isinstance(i, str) for i in items) and \
            all(abs(g.src_start - b[1][1]) <= TOL for g, b in zip(got, body)):
        return {"reason": "is the song as imported"}
    return {"sequence": items}


def set_arrangement(song: si.Song, folder: Path, p: Path) -> Optional[dict]:
    """A set that can't be laid out from the song's sections (hits, half bars, transposed partway, its own
    rendered audio) still plays as it was cut: a set arrangement, its parts named by its Guide clips.
    None when it can't (no Guide cut into sections, or most of its audio missing)."""
    from . import setaudio
    try:
        sa = setaudio.read(p, folder, song.numerator)
    except ValueError:
        return None
    clips = [c for t in sa.tracks for c in t.clips]
    if not clips or sum(1 for c in clips if c.file) < len(clips) / 2:
        return None
    rel = p.relative_to(folder).as_posix()
    return {"set": rel, "sequence": [{"name": n, "set": rel} for n, _, _ in sa.sections if not si.is_count_in(n)],
            "locked": True}


def import_all(song: si.Song, folder: Path, straight: str = "", before: List[str] = None) -> dict:
    """Add every other set in the folder that can be laid out as an arrangement, else as a set arrangement
    (it plays its own clips). Returns {"imported": [names], "skipped": [{"file", "reason"}]} for the Library
    to show. `before`: names imported by an earlier look, not added again (they may have been deleted since)."""
    from . import scan
    folder = Path(folder)
    result: dict = {"imported": [], "skipped": []}
    secs = [x for x in si.source_sections(song) if not si.is_count_in(x[0])]
    skip = set(scan.ignored(folder))
    main = si.main_set(folder) or si.MAIN_SET     # MultiTrack.als too, unless the song is read from its backup
    sets = [p for p in sorted(folder.glob("*.als")) if p.name not in (main, straight)
            and not p.name.startswith(".") and p.name not in skip]
    if not sets:
        return result
    if len(secs) < 3:
        result["skipped"] = [{"file": p.name, "reason": "the song's sections couldn't be found"} for p in sets]
        return result
    from .editor import clean_arrangements
    cur = si.load_settings(folder)
    arrs = list(cur.get("arrangements") or [])
    have = {str(a.get("name", "")).lower() for a in arrs}
    before = {n.lower() for n in (before or [])}
    for p in sets:
        a = analyze(song, p)
        name = arrangement_name(p, song)
        if "reason" in a:
            sa = None if a["reason"] == "is the song as imported" or scan.is_skip_set(p.stem, song.title) else \
                set_arrangement(song, folder, p)
            if sa is None:
                result["skipped"].append({"file": p.name, "reason": a["reason"]})
                continue
            a = sa
        if name.lower() in have or name.lower() in before:
            result["skipped"].append({"file": p.name, "reason": f"there's already an arrangement called {name}"})
            result.setdefault("from", []).append({"file": p.name, "name": name})
            continue
        # an ordinary custom arrangement of the song (same audio, same sections): editable;
        # or a set arrangement: plays the set's own clips (its parts can't be moved here)
        arrs.append({"name": name, **a} if "set" in a else {"name": name, "sequence": a["sequence"], "locked": False})
        have.add(name.lower())
        result["imported"].append(name)
        result.setdefault("from", []).append({"file": p.name, "name": name})
        if "set" in a:
            result.setdefault("sets", []).append(name)
    if result["imported"]:
        cur["arrangements"] = clean_arrangements(arrs, folder.name)
        si.save_settings(folder, cur)
    return result
