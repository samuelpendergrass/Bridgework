"""Lyrics that belong to the song, not to one arrangement.

Each lyric cue is stored against the song section it's sung in, with its offset
from that section's downbeat (negative for a pickup sung just before it). Any
arrangement or service then gets its lyrics by laying each section's cues at
wherever that section lands, and a ProPresenter arrangement is built to match
so the cues number 1, 2, 3 ... straight through.

Stored in <song folder>/Bridgework/lyrics.json, one entry per version
("1 Line", "2 Line", or a single "Lyrics" version when a song has one file).

Where the timing comes from:
  * an existing hand-made cue track (a set in the song folder with a MIDI
    track sending ProPresenter cues), read with `lyrics-import`;
  * later: tapping along in the app (quantized to the grid).
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple
from xml.sax.saxutils import quoteattr

from . import shared
from . import als, lyrics, pro_write
from .arrange import normalize
from .propresenter import read_presentation
from . import song_import as si

FILE = "lyrics.json"
PICKUP_BEATS = 4.0       # a cue this close before a section can belong to it
VELOCITY_LIMIT = 127


@dataclass
class Cue:
    section: int          # index into song_import.source_sections(song)
    offset: float         # beats from that section's downbeat
    group: str            # ProPresenter group name
    group_uuid: str
    slide: int            # slide number within the group (0-based)
    text: str


@dataclass
class Version:
    name: str             # "1 Line", "2 Line", "Lyrics"
    pro: str              # .pro file name in the song folder
    multiline: bool
    source: str = ""      # where the timing came from
    cues: List[Cue] = field(default_factory=list)
    score: float = 0.0    # how well an imported cue track matched its .pro (0-1)


# --- reading hand-made cue tracks -------------------------------------------------

def _base(name: str) -> str:
    return re.sub(r" \d+$", "", normalize(name))


def _is_blank(group: str, text: str) -> bool:
    return not text.strip() or normalize(group) == "blank"


def assign(song: si.Song, times: Sequence[float], groups: Sequence[str],
           first_slides: Sequence[bool] = None) -> List[Tuple[int, float]]:
    """(section index, offset) for each cue. A cue just before a section is that
    section's pickup when its group matches the next section and either doesn't
    match the current one or is the group's first slide (Chorus into Chorus)."""
    secs = si.source_sections(song)
    first_slides = first_slides or [False] * len(times)
    out = []
    for t, g, starts in zip(times, groups, first_slides):
        i = max([k for k, (_, a, _) in enumerate(secs) if a <= t + 1e-6] or [0])
        nxt = i + 1
        if nxt < len(secs) and secs[nxt][1] - t <= PICKUP_BEATS and _base(g) != "blank":
            here, there = _base(secs[i][0]), _base(secs[nxt][0])
            if _base(g) == there and (_base(g) != here or starts):
                i = nxt
        # cues in the Count In belong to the first real section
        if si.is_count_in(secs[i][0]) and i + 1 < len(secs):
            i += 1
        out.append((i, t - secs[i][1]))
    return out


def _score(song: si.Song, times, slides) -> float:
    secs = si.source_sections(song)
    pairs = assign(song, times, [s.group for s in slides])
    good = sum(1 for (i, _), s in zip(pairs, slides)
               if _is_blank(s.group, s.text) or _base(s.group) == _base(secs[i][0]))
    return good / max(1, len(slides))


def song_sets(folder: Path) -> List[str]:
    """Every set of the song that could hold its lyrics (paths from the song folder): scan.song_sets (a
    download's sets beside it; a song made of projects, all of its projects and its recording's download),
    plus sets that joined it from a leader's projects (Sets/)."""
    from . import scan, setsong
    folder = Path(folder)
    out = scan.song_sets(folder)
    if (folder / setsong.SETS).is_dir():
        out += [r for r in setsong.projects(folder, setsong.SETS) if r not in out]
    return out


def pro_files(folder: Path) -> List[Path]:
    """The song's ProPresenter files: in its folder, and beside any of its sets (a download nested in it
    keeps its own), not Bridgework's own."""
    folder = Path(folder)
    from . import setsong
    sets = song_sets(folder)
    dirs = {folder} | {(folder / r).parent for r in sets}
    dirs |= {folder / Path(*Path(r).parts[:2]) for r in sets if r.startswith(setsong.SETS + "/") and r.count("/") > 1}   # (a copy that joined it)
    out = []
    for d in sorted(dirs, key=lambda d: (d != folder, str(d))):
        out += [p for p in sorted(d.glob("*.pro")) if not p.name.startswith(".") and p not in out]
    return out


def _cue_tracks(folder: Path, any_midi: bool = False):
    """(set, track name, cues) for every lyric cue track in the song's sets: a MIDI track with slide cues
    (note 19), however it's routed (any_midi: every MIDI track with notes)."""
    from . import setaudio
    for rel in song_sets(folder):
        for name, cues in setaudio.cue_tracks(Path(folder) / rel, all_notes=any_midi):
            yield rel, name, cues


def read_cue_track(song: si.Song, set_name: str, track: str, cues, pro_files: Sequence[Path],
                   min_score: float = 0.6, only_arrangement: str = "") -> Optional[Version]:
    """Work out which .pro file and arrangement a cue track was made for, and
    turn its cues into song-section cues."""
    best = None
    times = [t for t, _ in cues]
    top = max(int(float(v)) for _, v in cues)
    for pro in pro_files:
        pres = read_presentation(pro)
        for arr in pres.arrangements:
            if only_arrangement and arr.name != only_arrangement:
                continue
            slides = pres.slides(arr.name)
            if top > len(slides):
                continue
            picked = [slides[int(float(v)) - 1] for _, v in cues]   # Live sends the whole number
            score = _score(song, times, picked)
            if not best or score > best[0]:
                best = (score, pro, arr.name, picked, pres)
    if not best or best[0] < min_score:
        return None
    score, pro, arr, picked, pres = best
    uuid_of = {g.name: g.uuid for g in pres.groups}
    multiline = any(len([l for l in s.text.splitlines() if l.strip()]) > 1 for s in picked)
    name = "2 Line" if re.search(r"2 ?line", f"{track} {pro.name}", re.I) else \
        "1 Line" if re.search(r"1 ?line", f"{track} {pro.name}", re.I) else "Lyrics"
    rel = os.path.relpath(pro, song.folder).replace(os.sep, "/")
    v = Version(name, rel, multiline, f"{set_name} / {track} ({arr}, {score:.0%} matched)", score=score)
    # slide index within its group, as ProPresenter numbers them in the arrangement
    arr_obj = pres.arrangement(arr)
    groups = {g.uuid: g for g in pres.groups}
    position = []
    for gu in arr_obj.group_uuids:
        for k in range(len(groups[gu].cue_uuids)):
            position.append((gu, k))
    slots = [position[int(float(vel)) - 1] for _, vel in cues]
    pairs = assign(song, times, [p.group for p in picked], [k == 0 for _, k in slots])
    for (i, off), (gu, k), s in zip(pairs, slots, picked):
        v.cues.append(Cue(i, round(off, 6), s.group, gu, k, s.text))
    return v


def link_options(folder: Path) -> dict:
    """What can be linked by hand: every MIDI track with notes in the folder's sets, and every
    .pro file with its arrangements."""
    folder = Path(folder)
    sets: Dict[str, list] = {}
    for set_name, track, cues in _cue_tracks(folder, any_midi=True):
        sets.setdefault(set_name, []).append({"name": track, "cues": len(cues)})
    pros = []
    for p in pro_files(folder):
        try:
            pros.append({"file": os.path.relpath(p, folder).replace(os.sep, "/"),
                         "arrangements": [a.name for a in read_presentation(p).arrangements]})
        except Exception:                 # not a presentation we can read
            continue
    return {"sets": [{"file": k, "tracks": v} for k, v in sets.items()], "pros": pros}


def link_version(song: si.Song, set_name: str, track: str, pro_name: str, arrangement: str = "") -> Version:
    """The lyrics cue track picked by hand, read against the .pro (and arrangement) picked by hand,
    however well it matches; ValueError if the cues can't be laid on that .pro at all."""
    folder = Path(song.folder)
    pro = folder / pro_name
    if pro not in pro_files(folder):
        raise ValueError(f"No {pro_name} in the song's folder.")
    for s_name, t_name, cues in _cue_tracks(folder, any_midi=True):
        if s_name == set_name and t_name == track:
            v = read_cue_track(song, set_name, track, cues, [pro], min_score=0.0, only_arrangement=arrangement)
            if v is None:
                raise ValueError(f"The cues on {track} go past the last slide of every arrangement in {pro_name}.")
            return v
    raise ValueError(f"No MIDI track called {track} with notes in {set_name}.")


def import_from_sets(song: si.Song, min_score: float = 0.6) -> List[Version]:
    """The best lyric version of each kind ("1 Line", "2 Line", "Lyrics") the song's sets hold. Each cue
    track is read twice, as it is and moved through its set's own sections (a rearranged set, one of his
    projects), and whichever lines up better with the song wins."""
    from . import setaudio
    pros = pro_files(song.folder)
    found: Dict[str, Version] = {}
    for set_name, track, cues in _cue_tracks(song.folder):
        tries = [cues]
        moved = setaudio.to_song_times(song, set_name, [t for t, _ in cues])
        if moved is not None:
            tries.append([(t, v) for t, (_, v) in zip(moved, cues) if t is not None])
        for cs in tries:
            if len(cs) < 4:
                continue
            v = read_cue_track(song, set_name, track, cs, pros, min_score=min_score)
            if v and (v.name not in found or (v.score, len(v.cues)) > (found[v.name].score, len(found[v.name].cues))):
                found[v.name] = v
    return list(found.values())


# --- storage -------------------------------------------------------------------------

def path_for(song: si.Song) -> Path:
    return Path(song.folder) / si.OUTPUT_FOLDER / FILE


def save(song: si.Song, versions: List[Version]) -> Path:
    p = path_for(song)
    p.parent.mkdir(parents=True, exist_ok=True)
    secs = si.source_sections(song)
    data = {"song": song.title,
            "sections": [{"name": n, "start": a, "end": b} for n, a, b in secs],
            "versions": [asdict(v) for v in versions]}
    shared.write_json(p, data, ensure_ascii=False)
    return p


def load(song: si.Song) -> List[Version]:
    p = path_for(song)
    if not p.exists():
        return []
    data = json.loads(p.read_text(encoding="utf-8"))
    return [Version(v["name"], v["pro"], v["multiline"], v.get("source", ""), [Cue(**c) for c in v["cues"]])
            for v in data["versions"]]


def pick(versions: List[Version], want: str) -> Optional[Version]:
    """The version asked for ("1 Line" / "2 Line"), else the song's only one."""
    by = {v.name.lower(): v for v in versions}
    return by.get(want.lower()) or by.get("lyrics") or (versions[0] if len(versions) == 1 else None)


# --- laying lyrics into an arrangement ----------------------------------------------

@dataclass
class PlacedCue:
    time: float
    cue: Cue


def place(song: si.Song, placements: List[si.Placement], version: Version, off=(), hold=None) -> List[PlacedCue]:
    """`off` and `hold`: a service's own choices, as in lyric_text.steps."""
    secs = si.source_sections(song)
    by_section: Dict[int, List[Cue]] = {}
    for c in version.cues:
        by_section.setdefault(c.section, []).append(c)
    starts = {round(a, 6): k for k, (_, a, _) in enumerate(secs)}
    blank = next((c for c in version.cues if not c.text.strip()), None)
    out: List[PlacedCue] = []
    showing, until = False, None        # until: where the service clears the last words

    def clear(t):
        if blank is not None:
            out.append(PlacedCue(t, blank))

    for n, p in enumerate(placements):
        # whose lyrics play here: the audio's own section, another section's chosen by hand, or none
        # (Lyrics turned off on the part: no cues, so neither AbleSet nor ProPresenter shows them)
        idx = si.lyric_section(p, starts)
        mine = [PlacedCue(p.dst_start + c.offset, c) for c in (by_section.get(idx, []) if idx is not None else [])]
        if not off and not hold:                    # as the cue track has it
            out += mine
            continue
        words = any(pc.cue.text.strip() for pc in mine)
        if until is not None:
            if not words and n not in off:
                continue                            # the service says how long the words stay, not the cues here
            if until < p.dst_start - 1e-6:
                clear(until)
                showing = False
            until = None
        if n in off:
            if showing:
                clear(p.dst_start)
            showing = False
            continue
        out += mine
        if mine:
            showing = bool(mine[-1].cue.text.strip())
        if words and n in (hold or {}):
            while not out[-1].cue.text.strip():
                out.pop()
            showing, until = True, p.dst_end + max(0.0, float(hold[n]))
    if until is not None and until < placements[-1].dst_end - 1e-6:
        clear(until)
    out.sort(key=lambda pc: pc.time)
    return out


NOTES = {"slide": 19, "item": 18}     # the MIDI notes ProPresenter listens for (Settings > ProPresenter)


def note_clip(t: float, e: float, name: str, note: int, velocity: int, clip_id: int) -> str:
    """A MIDI clip from t to e holding one note (NOTES: slide, playlist item)."""
    c = re.sub(r'<MidiClip Id="\d+" Time="[\d.]+"', f'<MidiClip Id="{clip_id}" Time="{t:g}"',
               si._skeleton("cue_clip.xml"), count=1)
    for tag, val in [("CurrentStart", t), ("CurrentEnd", e), ("LoopStart", t), ("LoopEnd", e),
                     ("OutMarker", e), ("HiddenLoopStart", t), ("HiddenLoopEnd", e),
                     ("StartRelative", 0), ("LeftTime", t), ("RightTime", e)]:
        c = re.sub(rf'<{tag} Value="[^"]*" />', f'<{tag} Value="{val:g}" />', c, count=1)
    c = c.replace('<Name Value="CLIP" />', f"<Name Value={quoteattr(name)} />", 1)
    c = c.replace('<MidiKey Value="19" />', f'<MidiKey Value="{note}" />', 1)
    c = c.replace("<Notes>NOTE</Notes>",
                  f'<Notes><MidiNoteEvent Time="{t:g}" Duration="0.25" Velocity="{velocity}" '
                  'OffVelocity="64" NoteId="1" /></Notes>', 1)
    return re.sub(r"(<NoteIdGenerator>\s*<NextId Value=\")\d+", r"\g<1>2", c, count=1)


def cue_clips(placed: List[PlacedCue], multiline: bool, end: float, offset: float = 0.0,
              first_id: int = 0, velocity_start: int = 1) -> List[str]:
    """One +LYRICS clip per cue (named with the slide text), playing note 19
    with velocities numbered straight through."""
    clips = []
    for i, pc in enumerate(placed):
        t = pc.time + offset
        e = (placed[i + 1].time + offset) if i + 1 < len(placed) else end
        clips.append(note_clip(t, e, lyrics.clip_name(pc.cue.text, multiline), NOTES["slide"], velocity_start + i,
                               first_id + i))
    return clips


def presentation(song: si.Song, version: Version, placed: List[PlacedCue], arrangement: str,
                 title: str = None) -> pro_write.Result:
    """A copy of the song's .pro with a new arrangement listing the slides in the
    order they're cued (selected), so cue n shows slide n. With `title`, the copy
    gets that name and its own id (so it can live next to the original)."""
    pro = (Path(song.folder) / version.pro).read_bytes()
    result = pro_write.rebuild_from_slides(pro, [(pc.cue.group_uuid, pc.cue.slide) for pc in placed], arrangement)
    if title:
        result.pro = pro_write.retitle(result.pro, title)
    return result
