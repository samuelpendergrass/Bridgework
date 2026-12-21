"""ProPresenter files from a set's AbleSet lyric regions, for lyrics edited or moved around in Live.

Only the regions' words and their order are taken. Every MIDI velocity is assumed wrong and written again:
  * one slide per region, in time order (an unnamed region is a blank slide); a ' \\ ' in a name is a new line
  * note 19, velocity N: slide N of the song, counted from 1
  * note 18, velocity N: song N of the playlist starts

One song gives a .pro; several give a .proplaylist holding one presentation each. The set is written as a
new copy with the new cues; the original is never changed.

Where songs start: note-18 cues if the set has them (on the lyrics track or another), else its locators,
else it's all one song.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional, Sequence, Tuple
from xml.sax.saxutils import unescape

from . import als, lyric_regions as lr, lyric_translate, pro_build, pro_playlist, shared
from .lyrics import replace_track
from .pro_write import _uuid_msg, encode
from .song_lyrics import VELOCITY_LIMIT, note_clip

SHORTEST = 0.25     # beats given to a song start cue that has to be fitted in


@dataclass
class Clip:
    start: float
    end: float
    text: str
    item: bool = False      # it sends a song start (note 18)
    slide: bool = True      # it's a lyric region, so it gets a slide


@dataclass
class SongSlides:
    name: str
    start: float                                         # where its song start cue goes
    regions: List[Clip] = field(default_factory=list)
    marked: bool = False                                 # the set already has a song start cue for it

    @property
    def two_line(self) -> bool:
        return any("\n" in slide_text(r.text) for r in self.regions)


def slide_text(clip_name: str) -> str:
    """A region's name as the slide's words: AbleSet's ' \\ ' is a new line."""
    return "\n".join(p.strip() for p in clip_name.split("\\") if p.strip())


def lyric_tracks(xml: str) -> List[Tuple[str, int]]:
    """MIDI tracks with named clips, the likeliest first (+LYRICS, Default or 1 Line, most words). Spanish ones are left out."""
    found = []
    for t in als.tracks(xml):
        if t.kind != "MidiTrack" or lyric_translate.is_spanish(t.name) or t.name.strip().lower() == "sections":
            continue
        n = len(lyric_translate.regions(t.body(xml)))
        if n:
            found.append(("+LYRICS" in t.name, ("1 line" in t.name.lower() or "default" in t.name.lower()), n, t.name))
    return [(name, n) for _, _, n, name in sorted(found, reverse=True)]


def read_clips(track_xml: str) -> List[Clip]:
    """The track's enabled clips in time order."""
    out = []
    for m, end in lr._clips(track_xml):
        clip = track_xml[m.start():end]
        if re.search(r'<Disabled Value="true"', clip):
            continue
        found = re.search(r'<Name Value="([^"]*)"', clip)
        text = unescape(found.group(1), {"&quot;": '"', "&apos;": "'", "&#x0A;": " "}).strip() if found else ""
        item = any(c.note == lr.ITEM for c in lr.read_cues(clip)[0])
        a = float(re.search(r'<CurrentStart Value="([^"]*)"', clip).group(1))
        b = float(re.search(r'<CurrentEnd Value="([^"]*)"', clip).group(1))
        out.append(Clip(a, b, text, item, bool(text) or not item))
    return sorted(out, key=lambda c: c.start)


def item_marks(xml: str) -> List[float]:
    """Where any MIDI track sends a song start."""
    beats = set()
    for t in als.tracks(xml):
        if t.kind == "MidiTrack":
            beats |= {c.beat for c in lr.read_cues(t.body(xml))[0] if c.note == lr.ITEM}
    return sorted(beats)


def split(clips: Sequence[Clip], marks: Sequence[float], locators: Sequence[Tuple[float, str]],
          title: str, one_song: bool = False) -> List[SongSlides]:
    """The regions grouped into songs, in order."""
    regions = [c for c in clips if c.slide]
    if not regions:
        raise ValueError("that track has no lyric regions")
    marked = bool(marks) and not one_song
    if one_song:
        starts = [regions[0].start]
    elif marked:
        starts = list(marks)
    else:       # locators that have words after them, before the next one
        at = [b for b, _ in locators]
        starts = [b for i, b in enumerate(at)
                  if any(b <= r.start < (at[i + 1] if i + 1 < len(at) else float("inf")) for r in regions)]
        starts = starts or [regions[0].start]
    if regions[0].start < starts[0]:          # words before the first start belong to the first song
        starts[0] = regions[0].start
        marked_first = False
    else:
        marked_first = marked
    songs = []
    for i, a in enumerate(starts):
        b = starts[i + 1] if i + 1 < len(starts) else float("inf")
        mine = [r for r in regions if a <= r.start < b]
        first = mine[0].start if mine else a
        named = [n for t, n in locators if n.strip() and (starts[i - 1] if i else float("-inf")) < t <= first]
        if len(starts) == 1:
            name = (named[-1] if named and not one_song else title)
        else:
            name = named[-1] if named else f"Song {i + 1}"
        songs.append(SongSlides(name.strip(), a, mine, marked_first if i == 0 else marked))
    return songs


def presentation(title: str, texts: Sequence[str], style1: bytes, style2: bytes) -> Tuple[bytes, str]:
    """A .pro with these slides in this order, and its one arrangement's id. Runs of words become groups
    ("Lyrics 1", "Lyrics 2" ...) with the Blank slide between them, so slide N is the Nth region."""
    s1, s2 = pro_build.load_style(style1, 1), pro_build.load_style(style2, 2)
    blank_style = s1 if s1.blank_group else s2
    cues: List[bytes] = []
    groups: List[bytes] = []
    order: List[str] = []
    blank = None

    def blank_group() -> str:
        if blank_style.blank_group:
            cid, cue = pro_build._copy_slide(blank_style.blank_slide, "")
            template = blank_style.blank_group
        else:
            cid, cue = pro_build._copy_slide(s1.slide, " ")
            template = s1.group
        cues.append(cue)
        gid, entry = pro_build._group(template, pro_build.BLANK, [cid])
        groups.insert(0, entry)
        return gid

    run: List[str] = []
    runs = 0

    def close():
        nonlocal runs
        if run:
            runs += 1
            gid, entry = pro_build._group(s1.group, f"Lyrics {runs}", list(run))
            groups.append(entry)
            order.append(gid)
            run.clear()

    for text in texts:
        if not text.strip():
            close()
            blank = blank or blank_group()
            order.append(blank)
        else:
            cid, cue = pro_build._copy_slide((s2 if "\n" in text else s1).slide, text)
            cues.append(cue)
            run.append(cid)
    close()

    aid = pro_build._new_uuid()
    label = f"{title} {'2L' if any(chr(10) in t for t in texts) else '1L'}"
    arrangement = encode([(1, 2, _uuid_msg(aid)), (2, 2, label.encode())] + [(3, 2, _uuid_msg(g)) for g in order])
    out = []
    for f, w, v in s1.top:
        if f in (10, 11, 12, 13, 14):
            continue
        if f == 2:
            v = _uuid_msg(pro_build._new_uuid())
        elif f == 3:
            v = title.encode()
        out.append((f, w, v))
        if f == 9:
            out += [(10, 2, _uuid_msg(aid)), (11, 2, arrangement)]
            out += [(12, 2, g) for g in groups] + [(13, 2, c) for c in cues]
    return encode(out), aid


def _renumber_items(track_xml: str, number_at: dict) -> str:
    """Another track's note-18 cues, given their new numbers where they are."""
    pieces, last = [], 0
    for m, end in lr._clips(track_xml):
        clip = track_xml[m.start():end]
        at = float(m.group(1))
        loop = float(re.search(r'<LoopStart Value="([^"]*)"', clip).group(1))

        def keytrack(kt):
            if int(float(re.search(r'<MidiKey Value="([^"]*)"', kt.group(0)).group(1))) != lr.ITEM:
                return kt.group(0)

            def note(n):
                t = float(re.search(r'\bTime="([^"]*)"', n.group(0)).group(1))
                no = number_at.get(round(at + t - loop, 6))
                return n.group(0) if no is None else re.sub(r'\bVelocity="[^"]*"', f'Velocity="{no}"', n.group(0))
            return lr._NOTE.sub(note, kt.group(0))

        pieces += [track_xml[last:m.start()], re.sub(r'<KeyTrack Id="\d+">.*?</KeyTrack>', keytrack, clip, flags=re.S)]
        last = end
    return "".join(pieces) + track_xml[last:]


def rewrite(xml: str, track: str, songs: Sequence[SongSlides], clips: Sequence[Clip]) -> str:
    """The set with the lyrics track's cues written again to match the new presentations."""
    playlist = len(songs) > 1
    marks = item_marks(xml)
    own = {c.start: c for c in clips if c.item}
    elsewhere = [b for b in marks if b not in own]
    number_at = {}
    for no, song in enumerate(songs, 1):
        if song.marked:
            number_at[round(song.start, 6)] = no

    # every lyric region: [start, end, name, note, velocity]
    out: List[list] = []
    for no, song in enumerate(songs, 1):
        for n, r in enumerate(song.regions, 1):
            out.append([r.start, r.end, r.text, lr.SLIDE, n])
    # song start cues: the ones on this track stay put; a set without any gets them added just before each song
    for no, song in enumerate(songs, 1):
        if song.marked:
            c = own.get(song.start)
            if c is not None:
                if c.slide:                      # one clip sends both: the start moves just ahead of the words
                    for row in out:
                        if row[0] == c.start:
                            row[0] = c.start + SHORTEST
                    out.append([c.start, c.start + SHORTEST, "", lr.ITEM, no])
                else:
                    out.append([c.start, c.end, "", lr.ITEM, no])
        elif playlist and song.regions:
            first = song.regions[0].start
            at = max(0.0, min(song.start, first - SHORTEST))
            if first - at < SHORTEST:
                for row in out:
                    if row[0] == first and row[3] == lr.SLIDE:
                        row[0] = at + SHORTEST
                first = at + SHORTEST
            for row in out:
                if row[0] < at < row[1]:
                    row[1] = at
            out.append([at, first, "", lr.ITEM, no])
    out.sort(key=lambda r: (r[0], r[3] != lr.ITEM))
    span = als.find_track(xml, track, "MidiTrack")
    body = span.body(xml)
    spans = list(lr._clips(body))
    made = "\n".join(note_clip(a, b, name, note, velocity, i) for i, (a, b, name, note, velocity) in enumerate(out))
    body = body[:spans[0][0].start()] + made + body[spans[-1][1]:]
    xml = replace_track(xml, span, body)
    if elsewhere:
        for name in [t.name for t in als.tracks(xml) if t.kind == "MidiTrack" and t.name != track]:
            t = als.find_track(xml, name, "MidiTrack")
            xml = replace_track(xml, t, _renumber_items(t.body(xml), number_at))
    return xml


@dataclass
class Plan:
    track: str
    songs: List[SongSlides]
    problems: List[str]
    blocked: str = ""        # why nothing can be written

    @property
    def playlist(self) -> bool:
        return len(self.songs) > 1


def plan(set_path: Path, track: Optional[str] = None, one_song: bool = False,
         names: Sequence[str] = ()) -> Tuple[Plan, str, List[Clip]]:
    """What would be written: the songs and their slides, and anything to check first."""
    xml = als.read_als(set_path)
    tracks = [n for n, _ in lyric_tracks(xml)]
    if track is None:
        if not tracks:
            raise ValueError("no MIDI track here has named clips, so there are no words to build slides from")
        track = tracks[0]
    clips = read_clips(als.find_track(xml, track, "MidiTrack").body(xml))
    songs = split(clips, item_marks(xml), lr.locators(xml), Path(set_path).stem, one_song)
    for i, name in enumerate(names[:len(songs)]):
        if str(name).strip():
            songs[i].name = str(name).strip()
    problems, blocked = [], ""
    marks = item_marks(xml)
    first_word = next(c.start for c in clips if c.slide)
    if marks and not one_song and first_word < marks[0]:
        problems.append("lyric regions come before the first song start cue: they're put in the first song, "
                        "so check where that song starts in the new copy")
    if one_song and len(marks) > 1:
        problems.append(f"as one song, the {len(marks)} song start cues no longer apply: remove any left on other tracks")
    for no, s in enumerate(songs, 1):
        if len(s.regions) > VELOCITY_LIMIT:
            blocked = (f"{s.name!r} has {len(s.regions)} regions. A MIDI cue can only count to {VELOCITY_LIMIT}; "
                       "split the song or join some regions.")
        if not s.regions:
            problems.append(f"{s.name!r} (song {no}) has no lyric regions: it gets a blank placeholder, "
                            "so the songs after it keep their numbers")
        elif not any(r.text for r in s.regions):
            problems.append(f"{s.name!r} has only blank regions")
    for t in als.tracks(xml):
        if t.kind == "MidiTrack" and t.name != track and any(c.note == lr.SLIDE for c in lr.read_cues(t.body(xml))[0]):
            problems.append(f"{t.name!r} also sends slide cues with the old numbers: mute or delete it in the new copy")
    return Plan(track, songs, problems, blocked), xml, clips


def _safe(name: str) -> str:
    return re.sub(r'[/\\:*?"<>|]+', " ", name).strip() or "Song"


def outputs(set_path: Path, p: Plan) -> List[Path]:
    set_path = Path(set_path)
    pro = (set_path.with_name(f"{set_path.stem} (from set).proplaylist") if p.playlist
           else set_path.with_name(f"{_safe(p.songs[0].name)} (from set).pro"))
    return [pro, set_path.with_name(f"{set_path.stem} + new cues.als")]


def build(set_path: Path, style1: bytes, style2: bytes, track: Optional[str] = None, one_song: bool = False,
          names: Sequence[str] = (), library_url: str = "", write: bool = True) -> Tuple[Plan, List[Path]]:
    p, xml, clips = plan(set_path, track, one_song, names)
    if p.blocked:
        raise ValueError(p.blocked)
    paths = outputs(set_path, p)
    items, used = [], set()
    for s in p.songs:
        title, n = _safe(s.name), 2
        while title.lower() in used:
            title, n = f"{_safe(s.name)} {n}", n + 1
        used.add(title.lower())
        data, arrangement = presentation(title, [slide_text(r.text) for r in s.regions] or [""], style1, style2)
        items.append(pro_playlist.Item(title, f"{title}.pro", data, arrangement))
    new_xml = rewrite(xml, p.track, p.songs, clips)
    if write:
        if p.playlist:
            library_url = library_url or (Path.home() / "Documents" / "ProPresenter" / "Libraries" / "Default").as_uri()
            pro_playlist.write(paths[0], Path(set_path).stem, items, library_url)
        else:
            shared.write_bytes(paths[0], items[0].pro)
        als.write_als(paths[1], new_xml)
    return p, paths
