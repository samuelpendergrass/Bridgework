"""Build one Live set for a whole service from a Planning Center plan.

Layout (all positions in beats, 4/4):
  * Songs play in plan order, each in its Planning Center arrangement, in its own
    group. Songs with no header between them roll straight through with a
    1-bar gap. A header between them (a new part of the service) means a STOP.
  * Every non-song item gets a `[nosong]` locator, a few bars of space and a
    STOP, so whoever runs playback starts it when it's time.
  * One Click, Guide and Sections track (and the lyrics tracks) for the whole
    service; song stems are pitched to the plan's key. Click and Guide are
    never pitched.
  * Tempo automation changes at each song.

The set is written to the Services folder; audio stays in the Library and is
referenced relative to the set file (Services and Library sit side by side).
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional, Tuple

from . import als, arrange, song_lyrics
from . import song_import as si

BAR = 4.0
GAP_BARS = 1
NONSONG_BARS = 4

NOTES = {"C": 0, "C#": 1, "Db": 1, "D": 2, "D#": 3, "Eb": 3, "E": 4, "F": 5, "F#": 6, "Gb": 6,
         "G": 7, "G#": 8, "Ab": 8, "A": 9, "A#": 10, "Bb": 10, "B": 11, "Cb": 11}


def key_root(key: str) -> Optional[int]:
    m = re.match(r"\s*([A-G][b#]?)", key or "")
    return NOTES.get(m.group(1)) if m else None


def transpose_steps(from_key: str, to_key: str) -> int:
    """Smallest move from the library key to the plan key (-5 .. +6 semitones)."""
    a, b = key_root(from_key), key_root(to_key)
    if a is None or b is None:
        return 0
    d = (b - a) % 12
    return d - 12 if d > 6 else d


@dataclass
class PlanItem:
    kind: str                 # song, header, item, media
    title: str
    arrangement: str = ""
    key: str = ""
    sequence: List[str] = field(default_factory=list)
    bpm: Optional[float] = None      # set to play the song at another tempo than its MultiTracks tempo
    stop_before: bool = False        # a STOP between the song before and this one
    folder: Optional[Path] = None    # the song folder, when the service picked one of several versions


@dataclass
class PlacedSong:
    item: PlanItem
    song: si.Song
    placements: List[si.Placement]
    start: float
    transpose: int

    @property
    def end(self) -> float:
        """Where the song really ends, used for spacing: the downbeat of its Ending
        section (the final hit, where the click stops), or the end of its last
        section if it doesn't finish on an Ending."""
        if not self.placements:
            return self.start
        last = self.placements[-1]
        if re.match(r"(ending|outro|end)\b", arrange.normalize(last.name)):
            return self.start + last.dst_start
        return self.start + last.dst_end

    @property
    def bpm(self) -> float:
        """The tempo the song plays at in this service."""
        return self.item.bpm or self.song.bpm

    @property
    def audio_end(self) -> float:
        """Where its audio stops ringing."""
        if not self.placements:
            return self.start
        return self.start + self.placements[-1].dst_end + self.placements[-1].tail

    @property
    def title(self) -> str:
        """The song's name as Planning Center has it (without "(Live)")."""
        return re.sub(r"\s*\(Live[^)]*\)\s*$", "", self.item.title).strip() or self.song.title

    @property
    def label(self) -> str:
        return f"{self.title} - {self.item.arrangement}" if self.item.arrangement else self.title


@dataclass
class Layout:
    songs: List[PlacedSong]
    locators: List[Tuple[float, str]]
    tempo: List[Tuple[float, float]]      # (beat, bpm) steps
    notes: List[str]
    items: List[Tuple[float, int, str]] = field(default_factory=list)   # (beat, playlist position, title)


def _next_bar(t: float) -> float:
    return -(-t // BAR) * BAR


def lay_out(items: List[PlanItem], find_folder, routes=None, gap: float = GAP_BARS,
            gap_before: dict = None) -> Layout:
    """`gap` is the space in bars between a song's real end and the next song's
    Count In; negative overlaps them. `gap_before` sets it per song title."""
    gap_before = {k.lower(): v for k, v in (gap_before or {}).items()}
    songs: List[PlacedSong] = []
    locators: List[Tuple[float, str]] = []
    notes: List[str] = []
    t = 0.0
    last_song_end: Optional[float] = None   # set while songs are rolling
    last_audio_end: Optional[float] = None
    header_since_song = False

    def stop_after_song():
        nonlocal t, last_song_end, last_audio_end
        if last_song_end is not None:
            stop = _next_bar(max(last_song_end, last_audio_end))   # let the ending ring out
            locators.append((stop, "STOP"))
            t = stop + BAR
            last_song_end = None

    playlist: List[Tuple[float, int, str]] = []
    for it in items:
        if it.kind == "header":
            header_since_song = True
            continue
        position = len(playlist) + 1
        if it.kind != "song":
            stop_after_song()
            playlist.append((t, position, it.title))
            locators.append((t, f"{it.title} [nosong]"))
            locators.append((t + NONSONG_BARS * BAR, "STOP"))
            t += (NONSONG_BARS + 1) * BAR
            continue

        folder = it.folder or find_folder(it.title)
        song = si.read_multitracks(folder)
        si.route(song, routes or {})
        notes += [f"{song.title}: {n}" for n in song.notes]
        if song.numerator != 4:
            raise ValueError(f"{song.title} is in {song.numerator}/4; only 4/4 is supported so far")
        if last_song_end is not None:
            if header_since_song or it.stop_before:
                stop_after_song()
            else:
                g = gap_before.get(it.title.lower(), gap)
                t = _next_bar(last_song_end) + g * BAR
        placements = arrange.place(song, it.sequence)[0] if it.sequence else si.straight_through(song)
        steps = transpose_steps(song.key, it.key)
        placed = PlacedSong(it, song, placements, t, steps)
        songs.append(placed)
        locators.append((t, placed.title))
        playlist.append((t, position, placed.title))
        last_song_end, last_audio_end = placed.end, placed.audio_end
        header_since_song = False
        t = placed.end
    stop_after_song()

    tempo = [(s.start if i else 0.0, s.bpm) for i, s in enumerate(songs)]
    return Layout(songs, sorted(locators), tempo, notes, playlist)


# --- writing ---------------------------------------------------------------------

def _set_locators(xml: str, locators: List[Tuple[float, str]]) -> str:
    from xml.sax.saxutils import quoteattr
    body = "".join(
        f'\n\t\t\t\t<Locator Id="{i}">\n\t\t\t\t\t<LomId Value="0" />\n\t\t\t\t\t<Time Value="{t:g}" />\n'
        f'\t\t\t\t\t<Name Value={quoteattr(n)} />\n\t\t\t\t\t<Annotation Value="" />\n'
        f'\t\t\t\t\t<IsSongStart Value="false" />\n\t\t\t\t</Locator>' for i, (t, n) in enumerate(locators))
    block = f"<Locators>\n\t\t\t<Locators>{body}\n\t\t\t</Locators>\n\t\t</Locators>"
    return re.sub(r"<Locators>\s*(?:<Locators />|<Locators>.*?</Locators>)\s*</Locators>", lambda m: block,
                  xml, count=1, flags=re.S)


def _set_tempo_steps(xml: str, steps: List[Tuple[float, float]]) -> str:
    """Tempo automation: one step per song (a hair before the song starts)."""
    m = xml.find("<MasterTrack")
    head, master = xml[:m], xml[m:]
    tempo = master[master.find("<Tempo>"):master.find("</Tempo>")]
    target = re.search(r'<AutomationTarget Id="(\d+)"', tempo).group(1)
    env = re.search(rf'<PointeeId Value="{target}" />.*?<Events>(.*?)</Events>', master, re.S)
    if not env:
        raise ValueError("template has no tempo automation lane")
    events, eid, prev = [], 0, steps[0][1]
    events.append(f'<FloatEvent Id="{eid}" Time="-63072000" Value="{prev:g}" />')
    for t, bpm in steps[1:]:
        if bpm == prev:
            continue
        eid += 1
        events.append(f'<FloatEvent Id="{eid}" Time="{t - 0.01:g}" Value="{prev:g}" />')
        eid += 1
        events.append(f'<FloatEvent Id="{eid}" Time="{t:g}" Value="{bpm:g}" />')
        prev = bpm
    master = master[:env.start(1)] + "\n" + "\n".join(events) + "\n" + master[env.end(1):]
    return head + master


def _to_master(body: str) -> str:
    body = re.sub(r'<TrackGroupId Value="-?\d+" />', '<TrackGroupId Value="-1" />', body, count=1)
    return re.sub(r'(<AudioOutputRouting>\s*<Target Value=")AudioOut/GroupTrack("\s*/>\s*<UpperDisplayString Value=")Group(")',
                  r"\1AudioOut/Master\2Master\3", body, count=1)


def lyrics_for(layout: Layout, want: str):
    """Per song: (version, placed cues) or None, using each song's lyrics.json."""
    from . import lyric_text
    out = []
    for k, ps in enumerate(layout.songs):
        v = song_lyrics.pick(song_lyrics.load(ps.song), want)
        placed = song_lyrics.place(ps.song, ps.placements, v) if v else []
        if not placed:                                       # lyrics from text, timed by tapping
            text = lyric_text.load(ps.song)
            st = lyric_text.steps(ps.song, text, ps.placements, want) if text else None
            if st:
                v, placed = lyric_text.as_cues(st, want)
        nxt = layout.songs[k + 1].start if k + 1 < len(layout.songs) else None
        placed = fit_cues(placed, ps, nxt)[1]
        out.append((v, placed) if placed else None)
    return out


def fit_cues(placed, ps: PlacedSong, next_start: Optional[float]):
    """Keep a song's cues inside its own stretch of the service: ProPresenter
    switches presentations at each song's start (note 18), so a cue before that
    or after the next song starts would land in the wrong song. Cues pushed past
    the edge are pulled in (keeping the last one at each edge)."""
    lo = 0.0                                        # the song's own start (relative)
    hi = None if next_start is None else next_start - ps.start - 0.5
    out = []
    for pc in placed:
        t = max(pc.time, lo + 0.25)
        if hi is not None:
            t = min(t, hi)
        if out and t <= out[-1].time:
            t = out[-1].time + 0.01                          # squeezed at the edge: keep every cue, in order
        out.append(song_lyrics.PlacedCue(t, pc.cue))
    return None, out


def build(layout: Layout, template: Path, out: Path, lyrics_version: str = "1 Line") -> str:
    xml = als.read_als(template)
    ids = si._Ids(xml)
    xml = si._rename_returns(xml)
    xml = si._set_tempo(xml, layout.tempo[0][1] if layout.tempo else 120, 4)
    xml = _set_tempo_steps(xml, layout.tempo) if layout.tempo else xml
    xml = _set_locators(xml, layout.locators)

    own = [t for t in als.tracks(xml) if t.kind in ("MidiTrack", "AudioTrack")]
    bodies = {t.name: t.body(xml) for t in own}
    insert_at = own[0].start
    for t in reversed(own):
        rest = xml[t.end:]
        xml = xml[:t.start] + rest[len(rest) - len(rest.lstrip()):]

    out_dir = Path(os.path.abspath(out)).parent
    clip_id = 0

    def location(ps: PlacedSong, stem: si.Stem) -> si.FileLocation:
        path = Path(os.path.abspath(Path(ps.song.folder) / "MultiTracks" / stem.file))
        rel = os.path.relpath(path, out_dir).replace(os.sep, "/")
        return si.FileLocation(rel, 1, str(path))

    def audio_track(name: str, aux: Optional[str], group_id: Optional[int], clips: List[str]) -> str:
        body = ids.renumber(si._skeleton("audio_track.xml"))
        body = si._set_track_id(body, ids.track())
        body = si._set_name(body, name)
        body = si._into_group(body, group_id) if group_id is not None else _to_master(body)
        body = si._set_sends(body, aux)
        return si._insert_arranger_clips(body, "\n".join(clips))

    def stem_regions(ps: PlacedSong, stem: si.Stem) -> List[si.Placement]:
        return si.stem_regions(stem.name, ps.placements, ps.song.numerator)

    def stem_clips(ps: PlacedSong, stem: si.Stem, pitch: bool, until: Optional[float] = None) -> List[str]:
        """Clips for one song's stem; `until` trims them so a shared track never overlaps itself."""
        nonlocal clip_id
        clips = []
        for r in stem_regions(ps, stem):
            if until is not None:
                over = ps.start + r.dst_start + (r.src_end - r.src_start) - until
                if over > 0:
                    r = si.Placement(r.name, r.src_start, r.src_end - over, r.dst_start)
                if r.src_end <= r.src_start:
                    continue
            clips.append(si._audio_clip(stem, ps.song, clip_id, r, ps.start,
                                        ps.transpose if pitch else 0, location(ps, stem)))
            clip_id += 1
        return clips

    def template_track(name: str, new_name: str = None) -> str:
        body = ids.renumber(bodies[name])
        body = si._set_track_id(body, ids.track())
        if new_name:
            body = si._set_name(body, new_name)
        return si._clear_arranger_clips(body)

    def find(ps: PlacedSong, word: str) -> Optional[si.Stem]:
        return next((s for s in ps.song.stems if re.search(word, s.name, re.I)), None)

    parts = []
    # shared tracks
    # "+CLICK" and "+GUIDE" tell AbleSet which tracks are the click and the guide
    for word, name, aux in (("click", "Click +CLICK", "Click"), ("guide", "Guide +GUIDE", "Guide")):
        clips = []
        for k, ps in enumerate(layout.songs):
            stem = find(ps, word)
            if stem:
                nxt = layout.songs[k + 1] if k + 1 < len(layout.songs) else None
                until = None
                if nxt:
                    nstem = find(nxt, word)
                    until = nxt.start + (stem_regions(nxt, nstem)[0].dst_start if nstem else 0)
                clips += stem_clips(ps, stem, pitch=False, until=until)
        parts.append(audio_track(name, aux, None, clips))
    sections = template_track("Sections")
    sec_clips = []
    for k, ps in enumerate(layout.songs):
        limit = layout.songs[k + 1].start if k + 1 < len(layout.songs) else None
        for n, a, b in si.sections_for_ableset(ps.song, ps.placements):
            a, b = ps.start + a, ps.start + b
            if limit is not None:
                b = min(b, limit)
            if b > a:
                sec_clips.append(si._midi_clip(n, a, b, len(sec_clips)))
    parts.append(si._insert_arranger_clips(sections, "\n".join(sec_clips)) if sec_clips else sections)
    lyrics = next((n for n in bodies if "lyric" in n.lower()), None)
    if lyrics:
        # ProPresenter playlist items: note 18 at every item, velocity = its place in the playlist
        items = template_track(lyrics, "ProPresenter Items")
        item_clips = []
        for k, (t, pos, title) in enumerate(layout.items):
            e = layout.items[k + 1][0] if k + 1 < len(layout.items) else t + BAR
            item_clips.append(song_lyrics.note_clip(t, max(e, t + 0.25), f"{pos} {title}", 18, pos, k))
        parts.append(si._insert_arranger_clips(items, "\n".join(item_clips)) if item_clips else items)

        # one lyrics track for the service; each song's cues number from 1 in its own presentation
        track = template_track(lyrics, f"Lyrics {lyrics_version} +LYRICS")
        clips, per_song = [], lyrics_for(layout, lyrics_version)
        for k, (ps, got) in enumerate(zip(layout.songs, per_song)):
            if not got:
                continue
            v, placed = got
            nxt = next((layout.songs[j].start + per_song[j][1][0].time
                        for j in range(k + 1, len(layout.songs)) if per_song[j]), None)
            end = ps.audio_end if nxt is None else min(nxt, max(ps.audio_end, ps.start + placed[-1].time + BAR))
            clips += song_lyrics.cue_clips(placed, v.multiline, end, ps.start, len(clips))
        parts.append(si._insert_arranger_clips(track, "\n".join(clips)) if clips else track)

    # one group per song
    for ps in layout.songs:
        gid = ids.track()
        group = si._set_track_id(ids.renumber(si._skeleton("group_track.xml")), gid)
        key = f" {ps.item.key}" if ps.item.key else ""
        group = si._set_name(group, f"{ps.label}{key} {ps.bpm:g}bpm")
        parts.append(si._set_sends(group, None))
        for stem in ps.song.stems:
            if re.search(r"click|guide", stem.name, re.I):
                continue
            parts.append(audio_track(stem.name, stem.aux, gid, stem_clips(ps, stem, pitch=True)))

    xml = xml[:insert_at] + "\n\t\t\t".join(parts) + "\n\t\t\t" + xml[insert_at:]
    return ids.finish(xml)


def file_name(date: str, service_type: str, title: str) -> str:
    name = " ".join(x for x in (date, service_type) if x)
    if title:
        name += f" - {title}"
    return re.sub(r'[\\/:*?"<>|]+', "-", name).strip()
