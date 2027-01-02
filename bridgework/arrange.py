"""Lay a song out in a Planning Center arrangement's section order.

Planning Center gives a sequence like "Intro / Verse 1 / Chorus / Chorus /
Bridge ...". The MultiTracks download has the song's sections in order (from
its section markers). We pick, for each name in the sequence, one of the
song's sections with that name, choosing the copies that keep the audio
running straight on as much as possible: the fewest cut points. The Count In
always comes first.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

from . import als
from . import song_import as si
from .song_import import Placement, Section, Song, is_count_in, source_sections

# Short names people write on guide clips
ALIASES = {
    "v": "verse", "vs": "verse", "ch": "chorus", "chor": "chorus", "pc": "pre chorus", "pre": "pre chorus",
    "prechorus": "pre chorus", "br": "bridge", "brdg": "bridge", "int": "interlude", "inst": "instrumental",
    "ref": "refrain", "end": "ending", "outro": "ending", "turn": "turnaround", "ta": "turnaround",
}


def normalize(name: str) -> str:
    n = re.sub(r"[^a-z0-9]+", " ", name.lower()).strip()
    n = re.sub(r"^turn around\b", "turnaround", n)
    n = re.sub(r"^pre ?ch(?:or|orus)?\b", "pre chorus", n)          # PreCH, Pre-Chorus, Pre Ch
    m = re.match(r"([a-z]+) ?(\d*)$", n)
    if m and m.group(1) in ALIASES:
        n = (ALIASES[m.group(1)] + " " + m.group(2)).strip()
    return n


def _base(name: str) -> str:
    return re.sub(r" \d+$", "", name)


class SectionNotFound(ValueError):
    pass


def candidates(wanted: str, names: Sequence[str]) -> List[int]:
    """Indexes of song sections that can stand in for `wanted`:
    exact name first, then the same name without a number ("Chorus 1" ~ "Chorus")."""
    same = [i for i, n in enumerate(names) if n.strip().lower() == wanted.strip().lower()]
    if same:            # the song's own name first: "Outro" isn't "Ending" when the song has both
        return same
    w = normalize(wanted)
    norm = [normalize(n) for n in names]
    exact = [i for i, n in enumerate(norm) if n == w]
    if exact:
        return exact
    loose = [i for i, n in enumerate(norm) if _base(n) == _base(w)]
    if loose:
        return loose
    raise SectionNotFound(f"no {wanted!r} section in the song (it has: {', '.join(dict.fromkeys(names))})")


def match(sequence: Sequence[str], names: Sequence[str], fixed: Sequence[Optional[int]] = ()) -> List[int]:
    """For each name in `sequence`, the index of the song section to use.
    Fewest jumps wins; on a tie, prefer moving forward through the song.
    `fixed[i]`, when set, is the section chosen by hand for the i-th name."""
    cands = [[fixed[i]] if i < len(fixed) and fixed[i] is not None else candidates(w, names)
             for i, w in enumerate(sequence)]
    if not cands:
        return []
    cost = [{j: (0.0 if j == 0 else 1.0) for j in cands[0]}]
    back: List[dict] = [{}]
    for i in range(1, len(cands)):
        c, b = {}, {}
        for j in cands[i]:
            c[j], b[j] = min((cost[-1][k] + (0 if j == k + 1 else 1) + (0.01 if j <= k else 0), k)
                             for k in cands[i - 1])
        cost.append(c)
        back.append(b)
    j = min(cost[-1], key=lambda k: (cost[-1][k], k))
    path = [j]
    for i in range(len(cands) - 1, 0, -1):
        j = back[i][j]
        path.append(j)
    return path[::-1]


def item_parts(x) -> Tuple[str, Optional[int], Optional[int]]:
    """(label, audio section, lyrics section) of an arrangement item: a plain section
    name, or {"name", "audio", "lyrics"} where audio is a song section index chosen by
    hand and lyrics is a section index, -1 for none, or missing to follow the audio."""
    if isinstance(x, dict):
        return str(x.get("name") or ""), x.get("audio"), x.get("lyrics")
    return str(x), None, None


def item_bars(x) -> Optional[int]:
    """How many bars of the section a block plays when it has been shortened by hand."""
    v = x.get("bars") if isinstance(x, dict) else None
    return v if isinstance(v, int) and not isinstance(v, bool) and v > 0 else None


def item_swaps(x) -> List[dict]:
    """The bars of a block that play other bars of the song: {"swap": [{"at", "bars", "audio", "from"}]}, for `bars` bars from
    the block's bar `at`, the song section `audio` from its bar `from` (both counted from 0). The rest of the block plays its
    own audio, and its lyrics, Click and Guide stay. The vocal tracks are off there unless it has "vocals": true.
    "in" and "out": crossfades where the bars start and end, in quarter bars, as a block's own "bleed" is: negative is over
    before that downbeat, positive starts on it, and [before, after] is both.
    "track": a stem's name, for that track alone; it goes over what the whole block plays there (track_swaps). Its own audio
    is the block's section itself, and with "off": true the track is silent there."""
    out: List[dict] = []
    whole = lambda v, least: isinstance(v, int) and not isinstance(v, bool) and least <= v <= 1000
    for w in (x.get("swap") if isinstance(x, dict) and isinstance(x.get("swap"), list) else []):
        if isinstance(w, dict) and whole(w.get("at"), 0) and whole(w.get("bars"), 1) and whole(w.get("audio"), 0) and whole(w.get("from"), 0):
            out.append({k: w[k] for k in ("at", "bars", "audio", "from")} | ({"vocals": True} if w.get("vocals") is True else {})
                       | {k: _ends(w[k]) for k in ("in", "out") if _ends(w.get(k))}
                       | ({"track": w["track"][:200]} | ({"off": True} if w.get("off") is True else {})
                          if isinstance(w.get("track"), str) and w["track"].strip() else {}))
    out.sort(key=lambda w: w["at"])
    keep: List[dict] = []
    until: Dict[str, int] = {}
    for w in out:                                      # one bar can't play two things: the first stays
        if w["at"] >= until.get(w.get("track", ""), 0):
            keep.append(w)
            until[w.get("track", "")] = w["at"] + w["bars"]
    return keep[:1000]


def _without(swaps: List[dict], a: int, b: int) -> List[dict]:
    """The swaps with bars a to b (b not included) taken out. A crossfade goes with its end."""
    out = []
    for w in swaps:
        e = w["at"] + w["bars"]
        if w["at"] < a:
            out.append({k: v for k, v in w.items() if k != "out" or e <= a} | {"bars": min(e, a) - w["at"]})
        if e > b:
            by = max(0, b - w["at"])
            out.append({k: v for k, v in w.items() if k != "in" or not by} | {"at": w["at"] + by, "bars": w["bars"] - by, "from": w["from"] + by})
    return out


def track_swaps(x) -> Dict[str, List[dict]]:
    """{track: what it plays from elsewhere in the block}, for the tracks with bars of their own: the whole block's, and
    theirs over it."""
    every, out = item_swaps(x), {}
    for w in every:
        if "track" in w:
            out[w["track"]] = _without(out.get(w["track"], [s for s in every if "track" not in s]), w["at"], w["at"] + w["bars"]) + [w]
    return {t: sorted(s, key=lambda w: w["at"]) for t, s in out.items()}


def swap_bars(x, at: int, bars: int, audio: int, start: int = 0, fill: int = 0, vocals: bool = False) -> dict:
    """The block with `bars` bars from its bar `at` playing section `audio` from that section's bar `start` (from 0). `fill`:
    the block's length in bars, to repeat them until its end. What was borrowed there before makes way."""
    if at < 0 or bars < 1 or start < 0:
        raise ValueError("Those bars don't exist.")
    new = [{"at": k, "bars": min(bars, fill - k) if fill else bars, "audio": audio, "from": start, **({"vocals": True} if vocals else {})}
           for k in (range(at, max(fill, at + 1), bars) if fill else [at])]
    a, b = at, new[-1]["at"] + new[-1]["bars"]
    every = item_swaps(x)                       # one track's own bars stay
    kept = _without([w for w in every if "track" not in w], a, b) + [w for w in every if "track" in w]
    return dict(x if isinstance(x, dict) else {"name": str(x)}, swap=sorted(kept + new, key=lambda w: w["at"]))


def _swaps(swaps: List[dict], length: float, secs: List[tuple], bar: float, end: float) -> List[Tuple[float, float, float, bool, Optional[tuple], Optional[tuple]]]:
    """Swaps in beats, (into the block, how long, where in the song, with vocals, crossfade in, crossfade out), kept inside the block and the song
    and split where the song's next section starts (recorded takes are kept by section)."""
    out = []
    for w in swaps:
        if w["audio"] >= len(secs):
            continue
        at, src = w["at"] * bar, secs[w["audio"]][1] + w["from"] * bar
        left = min(w["bars"] * bar, length - at, end - src)
        beats = lambda k: tuple(v * bar / 4 for v in sides(w[k])) if k in w else None
        fin = beats("in")
        while left > 1e-6:
            n = min([left] + [a - src for _, a, _ in secs if a > src + 1e-6])
            out.append((at, n, src, not w.get("off") if "track" in w else bool(w.get("vocals")), fin, beats("out") if left - n <= 1e-6 else None))
            fin = None
            at, src, left = at + n, src + n, left - n
    return out


def amount(v, most: float):
    """A length given as a number of bars or quarter bars: at most `most` either way, to a thousandth, or None."""
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not -most <= v <= most:
        return None
    v = round(v, 3)
    return (int(v) if v == int(v) else v) or None


def sides(v) -> Optional[Tuple[float, float]]:
    """A crossfade by its two ends, in quarter bars: (how long before the cut, how long after it). Given as [before, after], or as
    one number: negative is before, positive after."""
    if isinstance(v, (list, tuple)):
        if len(v) != 2 or any(not (x == 0 and x is not False) and (amount(x, 64) or 0) <= 0 for x in v):
            return None
        return amount(v[0], 64) or 0, amount(v[1], 64) or 0
    v = amount(v, 64)
    return None if v is None else (-v, 0) if v < 0 else (0, v)


def _ends(v):
    """`sides` as it's kept: one number where it's only on one side. None: no crossfade."""
    before, after = sides(v) or (0, 0)
    return [before, after] if before and after else after or -before or None


def item_cross(x) -> Optional[list]:
    """A block's crossfade with the one before it, by both ends: {"cross": [quarter bars before, after]}. It goes before the two
    blocks' own "bleed" there; [0, 0] is none. With "cut": true the cut moves there instead of a crossfade."""
    got = sides(x["cross"]) if isinstance(x, dict) and isinstance(x.get("cross"), (list, tuple)) else None
    return None if got is None else list(got)


def item_fade(x, length: float, beats_per_bar: int) -> float:
    """Beats a block fades out over at its end: {"fade": bars, or "all"} (whole block)."""
    v = x.get("fade") if isinstance(x, dict) else None
    if v == "all":
        return length
    if (amount(v, 200) or 0) > 0:
        return min(length, amount(v, 200) * beats_per_bar)
    return 0.0


def item_fade_in(x, length: float, beats_per_bar: int) -> Tuple[float, float]:
    """(fade in, pre-fade) in beats: {"fadein": bars, "all" (whole block) or "pre"
    (one bar of the song's audio before the section, fading in, so it's full on the downbeat)}."""
    v = x.get("fadein") if isinstance(x, dict) else None
    if v == "pre":
        return 0.0, float(beats_per_bar)
    if v == "all":
        return length, 0.0
    if (amount(v, 200) or 0) > 0:
        return min(length, amount(v, 200) * beats_per_bar), 0.0
    return 0.0, 0.0


def track_fades(x) -> Dict[str, dict]:
    """One track's own fades in a block, in place of the block's: {"fades": {stem: {"in": bars, "out": bars, "cross": as item_cross}}} (0: none)."""
    out = {}
    got = x.get("fades") if isinstance(x, dict) else None
    for t, f in (got.items() if isinstance(got, dict) else ()):
        if isinstance(t, str) and t.strip() and isinstance(f, dict):
            own = {k: amount(f[k], 200) or 0 for k in ("in", "out") if k in f and (f[k] == 0 and f[k] is not False or (amount(f[k], 200) or 0) > 0)}
            if isinstance(f.get("cross"), (list, tuple)) and sides(f["cross"]):
                own["cross"] = list(sides(f["cross"]))
            if own:
                out[t[:200]] = own
    return dict(list(out.items())[:100])


def item_bleed(x, beats_per_bar: float) -> float:
    """A crossfade in beats, from {"bleed": quarter bars}: negative starts it that far before the part (the part's
    audio from before it fades in under the end of the part before); positive runs it that far past the part's end
    (the part rings on, fading out, under the start of the next). Built as Live's own crossfade between the clips."""
    v = x.get("bleed") if isinstance(x, dict) else None      # ("hard": true with it: a plain cut there, no crossfade)
    if isinstance(v, (int, float)) and not isinstance(v, bool) and v:
        return max(-64, min(64, v)) * beats_per_bar / 4
    return 0.0


def item_cue(x):
    """The Guide cue chosen by hand for a block: a song section index (its Guide plays here), -1 for
    none, or None (automatic: the section the block's name stands for, else its audio's)."""
    v = x.get("cue") if isinstance(x, dict) else None
    return v if isinstance(v, int) and not isinstance(v, bool) and v >= -1 else None


def item_count(x) -> Optional[dict]:
    """Where the Guide counts in for a block, and how: {"at": [[bar, beat], ...], "by"}. A count leads to that bar and beat of the block
    ([1, 1] is its start; beats are the meter's own, six in 6/8). "by" is "full" or the parts of the bar, one count each ("3+3").
    None: nowhere."""
    v = x.get("count") if isinstance(x, dict) else None
    if not isinstance(v, dict) or not re.fullmatch(r"full|\d+(\+\d+)+", str(v.get("by") or "")) or not isinstance(v.get("at"), list):
        return None
    at = sorted({(p[0], p[1]) for p in v["at"] if isinstance(p, (list, tuple)) and len(p) == 2
                 and all(isinstance(k, int) and not isinstance(k, bool) for k in p) and 1 <= p[0] <= 200 and 1 <= p[1] <= 15})
    return {"at": [list(p) for p in at], "by": v["by"]} if at else None


def vocals_off(x) -> bool:
    """A block with the vocal tracks silent: {"vocals": false}. They're muted there, or it plays another section's audio, whose
    words they'd sing. Without it they play, as they did in arrangements saved before there was a choice."""
    return isinstance(x, dict) and x.get("vocals") is False


def wants_audio_guide(x) -> bool:
    """A block with its audio chosen by hand keeps the Guide of its own section, unless it says otherwise."""
    return bool(isinstance(x, dict) and x.get("guide"))


def place(song: Song, sequence: Sequence) -> Tuple[List[Placement], int]:
    """Placements for the arrangement, and how many cut points it has."""
    from . import made, setaudio
    if setaudio.set_of(sequence):              # a set arrangement: where the set itself plays its parts
        return setaudio.placements(song, sequence)
    secs = source_sections(song)
    count_in = [s for s in secs if is_count_in(s[0])][:1]
    body = [s for s in secs if not is_count_in(s[0])]
    items = [item_parts(x) for x in sequence]
    items = [it for it in items if not is_count_in(it[0])]
    seq = [it[0] for it in items]
    pos = {round(a, 6): j for j, (_, a, _) in enumerate(body)}
    fixed = [pos.get(round(secs[it[1]][1], 6)) if isinstance(it[1], int) and 0 <= it[1] < len(secs) else None
             for it in items]
    picks = match(seq, [n for n, _, _ in body], fixed)
    # the sections the names themselves stand for (a block renamed to something the song doesn't have keeps its audio's)
    plain, named = [], []
    for w, f in zip(seq, fixed):
        try:
            candidates(w, [n for n, _, _ in body])
            plain.append(None)
            named.append(True)
        except SectionNotFound:
            plain.append(f)
            named.append(False)
    own = match(seq, [n for n, _, _ in body], plain)
    out: List[Placement] = []
    t = 0.0
    for n, a, b in count_in:
        out.append(Placement("Count In", a, b, t))
        t += b - a
    raw = [x for x in sequence if not is_count_in(item_parts(x)[0])]
    slots = getattr(song, "cue_slots", None) or {}
    for at, (x, (wanted, _, lyr), j, k, has_own) in enumerate(zip(raw, items, picks, own, named)):
        _, a, b = body[j]
        if item_bars(x):
            b = min(b, a + item_bars(x) * song.numerator)       # a shortened section plays its first bars
        guide = (body[k][1], body[k][2]) if j != k and not wants_audio_guide(x) else None
        fin, pre = item_fade_in(x, b - a, song.numerator)
        bleed = item_bleed(x, song.numerator)
        cue = item_cue(x)
        lib = ""
        if cue is not None and 0 <= cue < len(secs) and not is_count_in(secs[cue][0]):
            guide = (secs[cue][1], secs[cue][2]) if abs(secs[cue][1] - a) > 1e-6 else None
        elif cue is None and not has_own and not wants_audio_guide(x) and si.cue_key(wanted) in slots:
            guide, lib = slots[si.cue_key(wanted)], wanted      # the song's Guide has no such cue: the cue folder's
        says = "" if cue == -1 else lib or next((n for n, s, _ in secs if abs(s - (guide[0] if guide else a)) < 1e-6), "")
        if cue is None and not wants_audio_guide(x):
            says = wanted                       # its own name, even where the song's Guide can't say it
        counts = made.counts(song, item_count(x), says, b - a, out[-1] if out else None,
                             seq[at + 1] if at + 1 < len(raw) and item_cue(raw[at + 1]) != -1 else "")
        out.append(Placement(wanted, a, b, t, guide=guide, counts=counts, lyric_src=lyr if isinstance(lyr, int) else None,
                             fade=item_fade(x, b - a, song.numerator), fade_in=fin, pre=pre, xl=max(0.0, -bleed), xr=max(0.0, bleed),
                             hard=("l" if bleed < 0 else "r") if bleed and x.get("hard") else "", cut=isinstance(x, dict) and x.get("cut") is True,
                             cross=tuple(v * song.numerator / 4 for v in item_cross(x)) if item_cross(x) is not None else None,
                             guide_off=cue == -1, guide_lib=lib, no_vocals=vocals_off(x),
                             slow=x.get("slow") if isinstance(x, dict) else None,
                             swap=_swaps([w for w in item_swaps(x) if "track" not in w], b - a, secs, song.numerator, secs[-1][2]),
                             tracks={t: _swaps([w if "track" in w or si.is_vocal(t) else dict(w, vocals=True) for w in s], b - a, secs, song.numerator, secs[-1][2])
                                     for t, s in track_swaps(x).items()},
                             fades={t: tuple(min(b - a, f[k] * song.numerator) if k in f else None for k in ("in", "out"))
                                    + (tuple(v * song.numerator / 4 for v in f["cross"]) if "cross" in f else None,) for t, f in track_fades(x).items()},
                             lyric_alt=x.get("alt") if isinstance(x, dict) and isinstance(x.get("alt"), str) else None))
        t += b - a
    pieces = si.swapped(out)
    cuts = sum(1 for x, y in zip(pieces, pieces[1:]) if abs(x.src_end - y.src_start) > 1e-6)
    from .song_import import add_tail
    return add_tail(song, out), cuts


# --- songs whose download lost its section markers ------------------------------

def pretty(label: str) -> str:
    """A Guide clip label as a section name: V1 -> Verse 1, PreCH -> Pre-Chorus, CH -> Chorus."""
    n = normalize(label)
    return " ".join(w.capitalize() for w in n.split()).replace("Pre Chorus", "Pre-Chorus") if n else label


def _tempo(xml: str) -> float:
    m = xml[max(0, si.main_track_at(xml)):]
    return float(re.search(r"<Tempo>.*?<Manual Value=\"([\d.]+)\"", m, re.S).group(1))


def _source_beat(clip: str, bpm: float):
    """Where in the audio file (in beats at `bpm`) an arrangement clip starts playing."""
    start = float(re.search(r'<LoopStart Value="([-\d.e]+)"', clip).group(1))
    if re.search(r'<IsWarped Value="false"', clip):     # an unwarped clip's start is in seconds
        return start * bpm / 60
    marks = [(float(b), float(t)) for t, b in re.findall(r'<WarpMarker Id="\d+" SecTime="([-\d.e]+)" BeatTime="([-\d.e]+)"', clip)]
    if len(marks) < 2:
        return None
    marks.sort()
    for (b0, t0), (b1, t1) in zip(marks, marks[1:]):
        if start <= b1 or (b1, t1) == marks[-1]:
            sec = t0 + (start - b0) * (t1 - t0) / (b1 - b0)
            return sec * bpm / 60
    return None


def _sections_track(xml: str):
    """(start in beats, name) for each clip of a set's "Sections" MIDI track."""
    try:
        sec = next(t for t in als.tracks(xml) if t.kind == "MidiTrack" and t.name.lower() == "sections")
    except StopIteration:
        return []
    return [(float(t), n) for t, n in
            re.findall(r'<MidiClip Id="\d+" Time="([\d.]+)">.*?<Name Value="([^"]*)"', sec.body(xml), re.S)]


def guide_rows(xml: str, all_rows: bool = False):
    """The Guide track's clips as (time, end, source beat or None, audio file, label), in beats.
    None when the set has no Guide track."""
    try:
        guide = next(t for t in als.tracks(xml) if t.kind == "AudioTrack" and "guide" in t.name.lower())
    except StopIteration:
        return None
    bpm = _tempo(xml)
    rows = []
    for m in re.finditer(r'<AudioClip Id="\d+" Time="([\d.]+)">(.*?)</AudioClip>', guide.body(xml), re.S):
        b = m.group(2)
        end = re.search(r'<CurrentEnd Value="([\d.]+)"', b)
        f = re.search(r'<RelativePath Value="(?:[^"]*/)?([^"/]*)"', b)
        label = re.search(r'<Name Value="([^"]*)"', b)
        rows.append((float(m.group(1)), float(end.group(1)) if end else float(m.group(1)), _source_beat(b, bpm),
                     f.group(1) if f else "", label.group(1) if label else ""))
    unnamed = {guide.name.lower(), "guide"}
    return rows if all_rows else [r for r in rows if r[4].strip().lower() not in unnamed]


def _tiles_whole_song(rows, length) -> bool:
    """Clips that run end to end from the start to the whole length of the original Guide: a set that
    plays the song straight through even though its audio was consolidated (so its source can't be read)."""
    if not rows or not length or abs(rows[0][0]) > 0.01 or abs(rows[-1][1] - length) > 1.0:
        return False
    return all(abs(a[1] - b[0]) <= 0.01 for a, b in zip(rows, rows[1:]))


def original_length(folder: Path) -> float:
    """How long the MultiTracks download's own Guide is, in beats (0 if unknown)."""
    try:
        from . import song_import as si
        rows = guide_rows(als.read_als(Path(folder) / (si.main_set(folder) or si.MAIN_SET)), all_rows=True)
    except (OSError, EOFError, AttributeError):
        return 0.0
    return max((r[1] for r in rows or []), default=0.0)


def sections_from_sets(folder: Path) -> Tuple[List[Section], str]:
    """Read sections from a hand-built set in the song folder: the Guide track's
    clip boundaries, named from the set's Sections track when they line up."""
    best: List[Section] = []
    best_score = (0, False)
    source = ""
    orig_len = original_length(folder)
    # a file called "test" or "copy" only decides the sections when nothing else does
    from . import scan
    for path in sorted(Path(folder).glob("*.als"), key=lambda p: (scan.is_skip_set(p.stem), p.name)):
        try:
            xml = als.read_als(path)
            guide = next(t for t in als.tracks(xml) if t.kind == "AudioTrack" and "guide" in t.name.lower())
        except (StopIteration, OSError, EOFError):
            continue
        bpm = _tempo(xml)
        found = []
        for m in re.finditer(r'<AudioClip Id="\d+" Time="([\d.]+)">(.*?)</AudioClip>', guide.body(xml), re.S):
            found.append((m.group(1), _source_beat(m.group(2), bpm), re.search(r'<Name Value="([^"]*)"', m.group(2)).group(1)))
        # a clip still named after the track or its file (e.g. the tail after the Ending) isn't a section
        unnamed = {guide.name.lower(), "guide"}
        found = [f for f in found if f[2].strip().lower() not in unnamed]
        # only sets that play the song straight through (clip position = its place in the audio)
        if not found:
            continue
        straight = [f for f in found if f[1] is not None and abs(float(f[0]) - f[1]) <= 0.01]
        if len(straight) < len(found) and _tiles_whole_song(guide_rows(xml), orig_len):
            straight = found
        if len(straight) < len(found):
            # A clip or two that isn't the song (a spoken sample dropped in, say) doesn't stop a set
            # that has a Sections track: its clips sit on the real downbeats.
            marks = _sections_track(xml)
            if marks and len(marks) >= 3 and len(straight) >= 0.75 * len(found) and (len(marks), True) > best_score:
                first = marks[0][0]
                best = ([Section("Count Off", 0.0)] if first > 0 else []) + [Section(n, t) for t, n in marks]
                best_score = (len(marks), True)
                source = path.name
            continue
        clips = [(t, n) for t, _, n in found]
        names = [n for _, n in clips]
        named = False
        bar = 4.0
        # The Sections track is the authority when each of its clips starts where a Guide cue says a section
        # does (a bar after the cue). The two can differ in count (a cue for a breakdown the Sections track
        # folds into the section before it), so names are matched by position in time, never by counting.
        marks = _sections_track(xml)
        starts = [float(t) + bar for t, _ in clips]
        aligned = len(marks) >= 2 and all(any(abs(m - st) < 0.01 for st in starts) for m, _ in marks)
        try:
            if aligned:
                raise StopIteration
            sec = next(t for t in als.tracks(xml) if t.kind == "MidiTrack" and t.name.lower() == "sections")
            sec_names = re.findall(r'<MidiClip Id="\d+" Time="[\d.]+">.*?<Name Value="([^"]*)"', sec.body(xml), re.S)
            offset = len(names) - len(sec_names)
            if offset in (0, 1):
                names = names[:offset] + sec_names
                named = True
        except StopIteration:
            pass
        # most sections wins; a set whose Sections track names them beats one with only guide labels
        if (len(clips), named) <= best_score:
            continue
        best_score = (len(clips), named)
        # A hand-built Guide is split a bar early (its cue is in the bar before each
        # section), so the sections themselves start one bar after each split.
        if aligned:
            best = ([Section("Count Off", 0.0)] if marks[0][0] > 0 else []) + [Section(n, t) for t, n in marks]
            named = True
        else:
            best = [Section("Count Off", 0.0) if i == 0 and is_count_in(n) else Section(n if named else pretty(n), float(t) + bar)
                    for i, ((t, _), n) in enumerate(zip(clips, names))]
        source = path.name
    return best, source
