"""Bring in lyrics that are already done: a .pro file in the song folder plus a hand-made
ProPresenter cue track (a MIDI track sending note 19) in one of the folder's sets.

When the cue track matches the .pro (every cue lands on a slide of its arrangement and
the slide's group fits the section it falls in), the lyric text and the timing go into
the editor's own format (lyrics.json "text"), so the song shows up with lyrics and timing
done. If anything doesn't line up the song is left alone and set up the usual way.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from . import shared
from . import song_import as si, song_lyrics
from .arrange import normalize
from .lyric_text import Block, LyricText, merge_identical, save, load, default_slides
from .propresenter import read_presentation

MIN_MATCH = 0.85          # share of cues that must land in a section of the same name
SAME = 0.05               # beats: offsets closer than this are the same tap
MARKER = "existing-set.json"
VERSION = 3                # bump to look again at songs checked by an older version (3: set arrangements)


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
        blocks.append(Block(name, lines, {"1 Line": slides, "2 Line": default_slides(lines)["2 Line"]}))
        where[g.uuid] = (name, keep)
    return blocks, where


def text_from_version(song: si.Song, v: "song_lyrics.Version", pres, source: str) -> LyricText:
    """The editor's lyric text and timing for a cue track that matches its presentation."""
    secs = si.source_sections(song)
    blocks, where = _blocks(pres)
    by_name = {b.name: b for b in blocks}
    cues = sorted(v.cues, key=lambda c: secs[c.section][1] + c.offset)

    starts = [x[1] for x in secs]

    def containing(t: float) -> int:
        return max([k for k, a in enumerate(starts) if a <= t + 1e-6] or [0])

    # runs of one group's slides in order, each with the beats it's tapped at
    runs: List[dict] = []
    for c in cues:
        t = secs[c.section][1] + c.offset
        if c.group_uuid not in where:                       # a blank
            runs.append({"blank": True})
            continue
        name, keep = where[c.group_uuid]
        pos = keep.index(c.slide) if c.slide in keep else None
        if pos is None:
            raise NotComplete("a cue lands on an empty slide")
        last = runs[-1] if runs else None
        if last and not last.get("blank") and last["block"] == name and pos > last["pos"][-1]:
            last["pos"].append(pos)
            last["t"].append(t)
        else:
            runs.append({"block": name, "pos": [pos], "t": [t]})
    runs = [r for r in runs if not r.get("blank")]
    if not runs:
        raise NotComplete("no lyric cues")

    all_t = [t for r in runs for t in r["t"]]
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
            raise NotComplete(f"{r['block']} runs over more than two song sections")
        r["start"], r["end"] = i, j

    mapping: Dict[str, Optional[str]] = {str(i): None for i, (n, _, _) in enumerate(secs) if not si.is_count_in(n)}
    for r in runs:
        for i in range(r["start"], r["end"] + 1):
            if mapping.get(str(i)) not in (None, r["block"]):
                raise NotComplete("a section has two different lyric sections in it")
            mapping[str(i)] = r["block"]

    timing: Dict[str, dict] = {"blocks": {}}
    default: Dict[str, List[Optional[float]]] = {}
    per_section: Dict[str, List[Optional[float]]] = {}
    seen_in: Dict[Tuple[str, int], int] = {}
    for r in runs:
        b = by_name[r["block"]]
        n = len(b.slides["1 Line"])
        start = secs[r["start"]][1]
        offs: List[Optional[float]] = [None] * n
        for p, t in zip(r["pos"], r["t"]):
            offs[p] = round(t - start, 6)
        key = (r["block"], r["start"])
        seen_in[key] = seen_in.get(key, 0) + 1
        if seen_in[key] > 1:
            raise NotComplete("a lyric section is sung twice inside one song section")
        complete = all(x is not None for x in offs)
        if r["block"] not in default:
            if not complete:
                # the first use is partial: leave it as an override, wait for a full one
                per_section[str(r["start"])] = offs
                default.setdefault("~" + r["block"], offs)
                continue
            default[r["block"]] = offs
            timing["blocks"][r["block"]] = {"offsets": offs, "section": str(r["start"])}
        elif not (complete and all(abs(a - c) <= SAME for a, c in zip(offs, default[r["block"]]))):
            per_section[str(r["start"])] = offs
    for r in runs:
        if r["block"] not in default:
            raise NotComplete(f"{r['block']} is never played in full")
    if per_section:
        timing["slides"] = per_section
    text = LyricText(source, blocks, mapping, True, timing)
    merge_identical(text)
    return text


def _signature(folder: Path) -> list:
    out = []
    from . import setsong
    extra = [Path(folder) / r for r in setsong.projects(folder, "" if setsong.is_set_song(folder) else setsong.SETS)] \
        if (Path(folder) / setsong.SETS).is_dir() or setsong.is_set_song(folder) else []
    for p in sorted(Path(folder).glob("*")) + extra:
        if p.suffix.lower() in (".als", ".pro"):
            try:
                st = p.stat()
                out.append([p.name, st.st_size, int(st.st_mtime)])
            except OSError:
                pass
    return out


def find(song: si.Song) -> Tuple[LyricText, str]:
    """The lyrics for a song folder that holds a matching .pro and cue track, or NotComplete."""
    folder = Path(song.folder)
    pros = sorted(folder.glob("*.pro"))
    if not pros:
        raise NotComplete("no .pro file")
    versions = [v for v in song_lyrics.import_from_sets(song)
                if v.score >= MIN_MATCH and v.name in ("1 Line", "Lyrics")]
    if not versions:
        raise NotComplete("no cue track matches a .pro file")
    v = max(versions, key=lambda x: (x.score, len(x.cues)))
    pres = read_presentation(folder / v.pro)
    source = v.source
    return text_from_version(song, v, pres, source), v.pro


def try_import(folder: Path) -> str:
    """Look once (again whenever the folder's .als / .pro files change) for lyrics that are already
    done and import them if the song has none. Returns "imported", "no" or "skipped"."""
    folder = Path(folder)
    out = folder / si.OUTPUT_FOLDER
    marker = out / MARKER
    sig = _signature(folder)
    before: list = []
    try:
        m = json.loads(marker.read_text(encoding="utf-8"))
        if m.get("files") == sig and m.get("version") == VERSION:
            return "skipped"
        before = list((m.get("arrangements") or {}).get("imported") or [])      # not again, if deleted since
    except (OSError, ValueError):
        pass
    result, why, arrs = "no", "", {}
    try:
        song = si.read_multitracks(folder)
        old = load(song)
        if old and old.blocks:
            result, why = "skipped", "already has lyrics"
        else:
            text, pro = find(song)
            save(song, text)
            result, why = "imported", pro
    except NotComplete as e:
        why = str(e)
    except (OSError, ValueError, KeyError, IndexError, EOFError) as e:
        why = f"{type(e).__name__}: {e}"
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
    shared.write_json(marker, {"version": VERSION, "files": sig, "result": result, "why": why,
                               "arrangements": arrs})
    return result
