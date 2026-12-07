"""AbleSet lyric regions for a whole service, from its ProPresenter cues and playlist.

A service set can already have its ProPresenter cue track (one MIDI track):
  * note 18, velocity N: playlist item N starts (a song, a video ...)
  * note 19, velocity N: slide N of that item's arrangement

`combine-lyrics` does this for one song and one .pro. Here the playlist is the source: each item names
its .pro and the arrangement it plays, so every song's slides are known without telling Bridgework
which file goes where.

The track becomes one clip per cue, the same clips the Song and Service builds make (`note_clip`):
a slide cue's clip is named with the slide's text (what AbleSet shows), an item cue's clip is left
unnamed so the last line of the song before it clears, and every clip keeps its note, so Live still
sends the same MIDI to ProPresenter. The track gets the +LYRICS flag AbleSet looks for.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional, Tuple
from xml.sax.saxutils import quoteattr

from . import als, pro_playlist
from .lyrics import clip_name, replace_track
from .propresenter import Presentation, parse_presentation
from .song_lyrics import NOTES, note_clip

SLIDE, ITEM = NOTES["slide"], NOTES["item"]
FLAG = "+LYRICS"
_NOTE = re.compile(r"<MidiNoteEvent ([^>]*?)/?>")
_ATTR = re.compile(r'(\w+)="([^"]*)"')
_CLIP = re.compile(r'<MidiClip Id="\d+" Time="([^"]*)">')


@dataclass
class Cue:
    beat: float
    note: int
    velocity: str          # as written: Live sometimes stores 84.8, and what's sent isn't changed

    @property
    def number(self) -> int:
        return int(float(self.velocity))     # Live sends the whole number


@dataclass
class Region:
    start: float
    end: float
    note: int
    velocity: str
    name: str              # the clip's name: a slide's text, "" for an item cue
    label: str             # "Center / slide 12", for messages


@dataclass
class Entry:
    """One playlist item, ready to look slides up in."""
    name: str
    presentation: Optional[Presentation]
    arrangement: str                       # its name, "" without a presentation
    slides: List[str] = field(default_factory=list)
    multiline: bool = False


@dataclass
class Result:
    track: str
    regions: List[Region]
    problems: List[str]
    xml: str = ""
    out: Optional[Path] = None

    @property
    def named(self) -> int:
        return sum(1 for r in self.regions if r.note == SLIDE and r.name)


def _clips(track_xml: str):
    for m in _CLIP.finditer(track_xml):
        yield m, track_xml.index("</MidiClip>", m.start()) + len("</MidiClip>")


def read_cues(track_xml: str) -> Tuple[List[Cue], float]:
    """Every enabled note 18 and 19 on the track, placed in the set's beats, and where the last clip ends.
    Note times are clip-relative in Live, so each is placed by its clip (clip start + note time - loop
    start), as `setaudio.cue_tracks` does; muted notes, disabled clips and notes outside the part of a clip that plays (between its start
    and end markers; Live's Split keeps every note in both halves) don't count."""
    cues: List[Cue] = []
    extent = 0.0
    for m, end in _clips(track_xml):
        clip = track_xml[m.start():end]
        extent = max(extent, float(re.search(r'<CurrentEnd Value="([^"]*)"', clip).group(1)))
        if re.search(r'<Disabled Value="true"', clip):
            continue
        at = float(m.group(1))
        loop = float(re.search(r'<LoopStart Value="([^"]*)"', clip).group(1))
        found = re.search(r'<LoopEnd Value="([^"]*)"', clip)
        loop_end = float(found.group(1)) if found else float("inf")
        stop = float(re.search(r'<CurrentEnd Value="([^"]*)"', clip).group(1))
        for kt in re.finditer(r'<KeyTrack Id="\d+">(.*?)</KeyTrack>', clip, re.S):
            key = int(float(re.search(r'<MidiKey Value="([^"]*)"', kt.group(1)).group(1)))
            if key not in (ITEM, SLIDE):
                continue
            for n in _NOTE.finditer(kt.group(1)):
                a = dict(_ATTR.findall(n.group(1)))
                if a.get("IsEnabled", "true") == "false":
                    continue
                nt = float(a.get("Time", 0))
                if nt < loop - 1e-6 or nt >= loop_end - 1e-6:
                    continue                      # outside the part of the clip that plays (a split clip keeps every note)
                t = at + nt - loop
                if t < stop + 1e-6:
                    cues.append(Cue(round(t, 6), key, a.get("Velocity", "0")))
    # at one beat a song's start comes before its first slide
    cues.sort(key=lambda c: (c.beat, c.note != ITEM))
    return cues, extent


def is_two_line(arrangement: str) -> bool:
    """Arrangements are named "<arrangement> 1L" / "<arrangement> 2L" (or 1 Line / 2 Line)."""
    return bool(re.search(r"\b2\s*l(ine)?s?\b", arrangement, re.I))


def entries(playlist: Path, pro_dir: Optional[Path] = None, lines: str = "auto") -> Tuple[List[Entry], List[str]]:
    """The playlist's items with their slides. lines: "auto" (an arrangement named 2L / 2 Line joins a
    slide's lines with ' \\ ' for AbleSet), "1" or "2"."""
    problems: List[str] = []
    out: List[Entry] = []
    for no, it in enumerate(pro_playlist.items(playlist), 1):
        data = it.pro
        if not data and it.file_name and pro_dir and (Path(pro_dir) / it.file_name).is_file():
            data = (Path(pro_dir) / it.file_name).read_bytes()
        if not it.file_name:
            out.append(Entry(it.name, None, ""))      # not a presentation: it keeps its number
            continue
        if not data:
            problems.append(f"item {no} {it.name!r}: {it.file_name} isn't in the playlist"
                            + ("" if pro_dir else " (use --pro-dir to look for it in a folder)"))
            out.append(Entry(it.name, None, ""))
            continue
        try:
            pres = parse_presentation(data)
            slides = [s.text for s in pres.slides_by_uuid(it.arrangement_uuid)]
            arr = next((a.name for a in pres.arrangements if a.uuid == it.arrangement_uuid), "")
            if not arr:
                arr = next((a.name for a in pres.arrangements if a.uuid == pres.selected_arrangement), "")
        except (ValueError, IndexError, KeyError) as e:
            problems.append(f"item {no} {it.name!r}: can't read {it.file_name} ({e})")
            out.append(Entry(it.name, None, ""))
            continue
        multiline = (lines == "2") or (lines == "auto" and is_two_line(arr))
        out.append(Entry(it.name, pres, arr, slides, multiline))
    return out, problems


def regions_for(cues: List[Cue], items: List[Entry], end: float) -> Tuple[List[Region], List[str]]:
    """One region per cue: it runs to the next cue (the last to `end`)."""
    problems: List[str] = []
    marks: List[Tuple[Cue, str, str]] = []        # cue, clip name, label
    cur: Optional[Entry] = None
    cur_no = 0
    used = {}
    for c in cues:
        if c.note == ITEM:
            cur_no = c.number
            if 1 <= cur_no <= len(items):
                cur = items[cur_no - 1]
            else:
                cur = None
                problems.append(f"beat {c.beat:g}: playlist item {cur_no} doesn't exist (the playlist has {len(items)})")
            marks.append((c, "", f"item {cur_no}" + (f" {cur.name}" if cur else "")))
            continue
        label = f"{cur.name if cur else '?'} / slide {c.number}"
        text = ""
        if cur is None:
            if cur_no == 0:
                problems.append(f"beat {c.beat:g}: a slide cue before any playlist item cue")
        elif 1 <= c.number <= len(cur.slides):
            text = clip_name(cur.slides[c.number - 1], cur.multiline)
            used.setdefault(cur_no, set()).add(c.number)
        elif cur.slides:
            problems.append(f"beat {c.beat:g}: slide {c.number} is past the end of {cur.name!r} ({len(cur.slides)} slides)")
        marks.append((c, text, label))

    started = {m[0].number for m in marks if m[0].note == ITEM}
    for no, e in enumerate(items, 1):
        if no not in started:
            if e.slides and any(e.slides):
                problems.append(f"playlist item {no} {e.name!r} has no note-{ITEM} cue in the track")
            continue
        seen = used.get(no)
        if seen and len(seen) < len(e.slides):
            gone = [i for i in range(1, len(e.slides) + 1) if i not in seen and e.slides[i - 1].strip()]
            if gone:
                shown = ", ".join(str(i) for i in gone[:10]) + (" ..." if len(gone) > 10 else "")
                problems.append(f"{e.name!r}: {len(gone)} slide(s) with words are never cued ({shown})")

    regions = []
    for i, (c, name, label) in enumerate(marks):
        stop = marks[i + 1][0].beat if i + 1 < len(marks) else max(end, c.beat + 4)
        if stop <= c.beat:
            stop = c.beat + 0.25
        regions.append(Region(c.beat, stop, c.note, c.velocity, name, label))
    return regions, problems


def rebuild_track(track_xml: str, new_name: str, regions: List[Region]) -> str:
    """The track with one clip per region, in place of the clips it had."""
    spans = list(_clips(track_xml))
    if not spans:
        raise ValueError("the cue track has no clips")
    first, last = spans[0][0].start(), spans[-1][1]
    clips = [note_clip(r.start, r.end, r.name, r.note, r.velocity, i) for i, r in enumerate(regions)]
    out = track_xml[:first] + "\n".join(clips) + track_xml[last:]
    out = re.sub(r'<EffectiveName Value="[^"]*" />', f"<EffectiveName Value={quoteattr(new_name)} />", out, count=1)
    return re.sub(r'<UserName Value="[^"]*" />', f"<UserName Value={quoteattr(new_name)} />", out, count=1)


def find_cue_track(xml: str, name: Optional[str] = None) -> als.TrackSpan:
    """The MIDI track to rewrite: the one called `name`, else the one with the most slide cues."""
    midi = [t for t in als.tracks(xml) if t.kind == "MidiTrack"]
    if name:
        for t in midi:
            if t.name == name:
                return t
        raise KeyError(f"no MIDI track called {name!r}. MIDI tracks: " + ", ".join(repr(t.name) for t in midi))
    best, most = None, 0
    for t in midi:
        n = sum(1 for c in read_cues(t.body(xml))[0] if c.note == SLIDE)
        if n > most:
            best, most = t, n
    if best is None:
        raise KeyError(f"no MIDI track sends note {SLIDE} (slide cues); name the track with --track")
    return best


def convert(set_path: Path, playlist: Path, out: Optional[Path] = None, track: Optional[str] = None,
            pro_dir: Optional[Path] = None, lines: str = "auto", name: Optional[str] = None,
            write: bool = True) -> Result:
    xml = als.read_als(set_path)
    span = find_cue_track(xml, track)
    body = span.body(xml)
    cues, extent = read_cues(body)
    if not any(c.note == ITEM for c in cues):
        raise ValueError(f"track {span.name!r} has no note-{ITEM} cues, so there's nothing to tell which playlist "
                         "item a slide belongs to")
    items, problems = entries(playlist, pro_dir, lines)
    regions, more = regions_for(cues, items, extent)
    new_name = name or (span.name if FLAG in span.name else f"{span.name} {FLAG}".strip())
    new_xml = replace_track(xml, span, rebuild_track(body, new_name, regions))
    res = Result(span.name, regions, problems + more, new_xml)
    if write:
        res.out = Path(out) if out else Path(set_path).with_name(Path(set_path).stem + " + AbleSet lyrics.als")
        als.write_als(res.out, new_xml)
    return res
