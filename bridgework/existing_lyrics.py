"""Bring in lyrics that are already done: a .pro file in the song folder plus a hand-made
ProPresenter cue track (a MIDI track sending note 19) in one of the folder's sets.

When the cue track matches the .pro (every cue lands on a slide of its arrangement and
the slide's group fits the section it falls in), the lyric text and the timing go into
the editor's own format (lyrics.json "text"), so the song shows up with lyrics and timing
done. If anything doesn't line up the song is left alone and set up the usual way.

A song that already has lyrics keeps them: `set_lyrics` fills in the timing they're missing and keeps
the parts where they and the set disagree as questions.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from . import shared
from . import set_lyrics, song_import as si, song_lyrics
from .arrange import normalize
from .lyric_text import Block, LyricText, merge_identical, save, load, DEFAULT
from .propresenter import read_presentation

MIN_MATCH = 0.75          # share of cues that must land in a section of the same name (the rest is left to tap)
SAME = 0.05               # beats: offsets closer than this are the same tap
AGAIN_NEAR = 1.0          # beats: how much a repeat's taps may drift from the first time through and still be it
MARKER = "existing-set.json"
VERSION = 8                # bump to look again at songs checked by an older version (5: edited MultiTrack.als with its original in Backup/;
                           # 6: every readable set plays, as cut when its stems don't follow its Guide;
                           # 7: a song with lyrics is compared with its finished set: set_lyrics;
                           # 8: words sung again inside one section are kept: timing["again"])


class NotComplete(Exception):
    """The folder isn't a complete, matching set; the reason is shown nowhere but kept in the marker."""


def _blocks(pres) -> Tuple[List[Block], Dict[str, Tuple[str, List[int]]]]:
    """Lyric sections from a presentation (the same ones lyric_text.from_presentation makes) and,
    for each group uuid, its block name and which of the group's slides have words."""
    blocks: List[Block] = []
    where: Dict[str, Tuple[str, List[int]]] = {}
    for g in pres.groups:
        texts = [pres.cue_text.get(c, "").strip() for c in g.cue_uuids]
        keep = [i for i, t in enumerate(texts) if t]
        if not keep or normalize(g.name) == "blank":
            continue
        # a slide with two lines stays one slide (the editor merges slides the same way)
        slides = ["\n".join(l.strip() for l in texts[i].splitlines() if l.strip()) for i in keep]
        lines = [l for t in slides for l in t.splitlines()]
        name, n = g.name.upper(), 2
        while any(b.name == name for b in blocks):
            name = f"{g.name.upper()} ({n})"
            n += 1
        blocks.append(Block(name, lines, {DEFAULT: slides}))
        where[g.uuid] = (name, keep)
    return blocks, where


def text_from_version(song: si.Song, v: "song_lyrics.Version", pres, source: str) -> LyricText:
    """The editor's lyric text and timing for a cue track that matches its presentation (what doesn't line
    up is left to tap: `text_and_left`)."""
    return text_and_left(song, v, pres, source)[0]


def text_and_left(song: si.Song, v: "song_lyrics.Version", pres, source: str) -> Tuple[LyricText, List[str]]:
    """The lyric text (every lyric section of the .pro) and the timing of each lyric section whose cues
    line up with the song; the rest is listed, to tap in the Lyrics tab. NotComplete only when nothing
    lines up at all."""
    secs = si.source_sections(song)
    blocks, where = _blocks(pres)
    by_name = {b.name: b for b in blocks}
    cues = sorted(v.cues, key=lambda c: secs[c.section][1] + c.offset)
    left: List[str] = []

    starts = [x[1] for x in secs]

    def containing(t: float) -> int:
        return max([k for k, a in enumerate(starts) if a <= t + 1e-6] or [0])

    # runs of one group's slides in order, each with the beats it's tapped at
    runs: List[dict] = []
    empty = 0
    for c in cues:
        t = secs[c.section][1] + c.offset
        if c.group_uuid not in where:                       # a blank
            runs.append({"blank": True})
            continue
        name, keep = where[c.group_uuid]
        pos = keep.index(c.slide) if c.slide in keep else None
        if pos is None:
            empty += 1                                      # a cue on an empty slide: left out
            continue
        last = runs[-1] if runs else None
        if last and not last.get("blank") and last["block"] == name and pos > last["pos"][-1]:
            last["pos"].append(pos)
            last["t"].append(t)
        else:
            runs.append({"block": name, "pos": [pos], "t": [t]})
    if empty:
        left.append(f"{empty} cue(s) land on an empty slide")
    runs = [r for r in runs if not r.get("blank")]
    if not runs:
        raise NotComplete("no lyric cues")

    all_t = [t for r in runs for t in r["t"]]
    placed = []
    for r in runs:
        first, base = r["t"][0], song_lyrics._base(r["block"])
        i = containing(first)
        nxt = i + 1
        if nxt < len(secs) and starts[nxt] - first <= song_lyrics.PICKUP_BEATS:
            here, there = song_lyrics._base(secs[i][0]), song_lyrics._base(secs[nxt][0])
            only_pickups = not any(starts[i] - 1e-6 <= t < starts[nxt] - song_lyrics.PICKUP_BEATS for t in all_t)
            if (base == there and (base != here or r["pos"][0] == 0)) or only_pickups:
                i = nxt
        if si.is_count_in(secs[i][0]) and i + 1 < len(secs):
            i += 1
        j = max(i, containing(r["t"][-1]))
        if j > i + 1:
            left.append(f"{r['block']} at {secs[i][0]}: runs over more than two song sections")
            continue
        r["start"], r["end"] = i, j
        placed.append(r)
    runs = placed

    mapping: Dict[str, Optional[str]] = {str(i): None for i, (n, _, _) in enumerate(secs) if not si.is_count_in(n)}
    kept = []
    for r in runs:
        span = range(r["start"], r["end"] + 1)
        if any(mapping.get(str(i)) not in (None, r["block"]) for i in span):
            left.append(f"{r['block']} at {secs[r['start']][0]}: that section already has {mapping[str(r['start'])] or 'other lyrics'}")
            continue
        for i in span:
            mapping[str(i)] = r["block"]
        kept.append(r)
    runs = kept

    timing: Dict[str, dict] = {"blocks": {}}
    per_section: Dict[str, List[Optional[float]]] = {}
    uses: Dict[str, List[Tuple[str, List[Optional[float]]]]] = {}
    seen_in: Dict[Tuple[str, int], List[Optional[float]]] = {}
    for r in runs:
        b = by_name[r["block"]]
        n = len(b.slides[DEFAULT])
        start = secs[r["start"]][1]
        offs: List[Optional[float]] = [None] * n
        for p, t in zip(r["pos"], r["t"]):
            offs[p] = round(t - start, 6)
        key = (r["block"], r["start"])
        first = seen_in.setdefault(key, offs)
        if first is not offs:                                # sung again in the same section: the same timing, later
            more = _again(first, offs)
            if more is None:
                left.append(f"{r['block']} is sung again in {secs[r['start']][0]} with other timing: only the first is kept")
            else:
                timing.setdefault("again", {}).setdefault(str(r["start"]), []).append(more)
            continue
        uses.setdefault(r["block"], []).append((str(r["start"]), offs))
    for name, us in uses.items():
        # the lyric section's timing: its first full time through, else the one with the most taps
        full = [u for u in us if all(x is not None for x in u[1])]
        sec, offs = full[0] if full else max(us, key=lambda u: sum(x is not None for x in u[1]))
        if not full:
            left.append(f"{name}: some lines never cued, to tap")
        timing["blocks"][name] = {"offsets": offs, "section": sec}
        for s2, o2 in us:
            if s2 != sec and not (len(o2) == len(offs) and all(
                    a is not None and c is not None and abs(a - c) <= SAME for a, c in zip(o2, offs))):
                per_section[s2] = o2
    for b in blocks:
        if b.name not in uses:
            left.append(f"{b.name}: no cues, to tap")
    if not uses:
        raise NotComplete("no lyric section lines up with the song")
    left = list(dict.fromkeys(left))                     # each problem once
    if per_section:
        timing["slides"] = per_section
    text = LyricText(source, blocks, mapping, True, timing)
    merge_identical(text)
    return text, left


def _again(first: List[Optional[float]], offs: List[Optional[float]]) -> Optional[dict]:
    """A lyric section's second time through inside one song section, as its first one moved later
    (timing["again"]); None when it isn't sung with the same timing."""
    later = [b - a for a, b in zip(first, offs) if a is not None and b is not None]
    if not later or any(a is None and b is not None for a, b in zip(first, offs)) or min(later) <= 0 \
            or max(later) - min(later) > AGAIN_NEAR:
        return None
    only = [k for k, x in enumerate(offs) if x is not None]
    return {"beats": round(later[0], 6), **({"slides": only} if len(only) < len(offs) else {})}


def _signature(folder: Path) -> list:
    out = []
    folder = Path(folder)
    paths = [folder / r for r in song_lyrics.song_sets(folder)] + song_lyrics.pro_files(folder)
    for p in sorted(set(paths)):
        if p.suffix.lower() in (".als", ".pro"):
            try:
                st = p.stat()
                out.append([p.relative_to(folder).as_posix(), st.st_size, int(st.st_mtime)])
            except OSError:
                pass
    from . import scan
    ign = scan.ignored(folder)
    if ign:                                  # look again when that changes, or the song's sections do
        out.append(["ignored", len(ign), " ".join(sorted(ign))])
    rows = (si.load_settings(folder).get("sections") or {}).get("rows") or []
    if rows:
        out.append(["sections", len(rows), " ".join(f"{r.get('name')}@{r.get('time')}" for r in rows)])
    return out


def find(song: si.Song) -> Tuple[LyricText, str]:
    """The lyrics for a song whose sets hold a cue track that matches one of its .pro files (anywhere in
    the song: beside a nested download or in a project too), or NotComplete. What doesn't line up is left
    to tap (`find_with_left`)."""
    return find_with_left(song)[:2]


def find_with_left(song: si.Song) -> Tuple[LyricText, str, List[str]]:
    folder = Path(song.folder)
    if not song_lyrics.pro_files(folder):
        raise NotComplete("no .pro file")
    versions = [v for v in song_lyrics.import_from_sets(song) if v.score >= MIN_MATCH]
    if not versions:
        raise NotComplete("no cue track matches a .pro file")
    # a track named 1 Line (or a single "Lyrics" one) first: its slides are the chunks; a 2 Line track still works
    v = max(versions, key=lambda x: (x.name != "2 Line", x.score, len(x.cues)))
    pres = read_presentation(folder / v.pro)
    text, left = text_and_left(song, v, pres, v.source)
    for two in (x for x in versions if x.name == "2 Line" and x is not v):
        _add_layout(song, text, two, "2 Line")        # the 2 Line track comes in as a layout of its own
        break
    return text, v.pro, left


def _key(name: str) -> str:
    return normalize(re.sub(r"^[12]\s*l(ine)?\s+", "", name.strip(), flags=re.I))


def _add_layout(song: si.Song, text: LyricText, v: "song_lyrics.Version", name: str) -> None:
    """Another track's slides as a layout, section by section: only where they hold the same lines, in the
    same order, as the chunks (a section that doesn't match just has none, and shows its chunks there)."""
    try:
        other, _ = text_and_left(song, v, read_presentation(Path(song.folder) / v.pro), v.source)
    except NotComplete:
        return
    theirs = {_key(b.name): b for b in other.blocks}
    for b in text.blocks:
        o = theirs.get(_key(b.name))
        if o is None:
            continue
        mine = [normalize(l) for t in b.slides[DEFAULT] for l in t.splitlines() if l.strip()]
        got = [normalize(l) for t in o.slides[DEFAULT] for l in t.splitlines() if l.strip()]
        if mine and mine == got:
            b.slides[name] = list(o.slides[DEFAULT])


def try_import(folder: Path) -> str:
    """Look once (again whenever the folder's .als / .pro files change) for lyrics that are already
    done: import them if the song has none, else fill in what its own are missing and note what has to be
    asked (set_lyrics.look). Returns "imported", "no" or "skipped"."""
    folder = Path(folder)
    out = folder / si.OUTPUT_FOLDER
    marker = out / MARKER
    sig = _signature(folder)
    before: list = []
    came = ""                                 # where this song's lyrics came from, if an earlier look brought them in
    try:
        m = json.loads(marker.read_text(encoding="utf-8"))
        if m.get("files") == sig and m.get("version") == VERSION:
            return "skipped"
        before = list((m.get("arrangements") or {}).get("imported") or [])      # not again, if deleted since
        came = m.get("why", "") if m.get("result") == "imported" else ""
    except (OSError, ValueError):
        pass
    result, why, arrs = "no", "", {}
    try:
        song = si.read_multitracks(folder)
        old = load(song)
        if old and old.blocks:
            result, why = "skipped", "already has lyrics"
            theirs, pro, _ = find_with_left(song)
            if shared.Locks(out).current():          # opened in the Song editor meanwhile: another time
                return "skipped"
            set_lyrics.look(song, old, theirs, pro)
        else:
            text, pro, left = find_with_left(song)
            save(song, text)
            result, why = "imported", pro + (f"; left to tap: {'; '.join(left)}" if left else "")
    except NotComplete as e:
        why = why or str(e)
    except (OSError, ValueError, KeyError, IndexError, EOFError) as e:
        why = why or f"{type(e).__name__}: {e}"
    try:
        from . import arrange, set_arrangements
        song = si.read_multitracks(folder)
        used = re.search(r"using the sections in '([^']*)'", " ".join(song.notes))
        arrs = set_arrangements.import_all(song, folder, used.group(1) if used else "", before)
        from . import setsong
        if (folder / setsong.SETS).is_dir() or song.set_path:
            setsong.sync(folder)              # arrangements from Live projects (his key copies, Sets/)
    except (OSError, ValueError, KeyError, IndexError, EOFError, AttributeError) as e:
        arrs = {"imported": [], "skipped": [], "error": f"{type(e).__name__}: {e}"}
    out.mkdir(parents=True, exist_ok=True)
    kept = came and result == "skipped"
    shared.write_json(marker, {"version": VERSION, "files": sig, "result": "imported" if kept else result,
                               "why": came if kept else why,
                               "arrangements": arrs})
    return result
