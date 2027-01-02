"""Build one Live set for a whole service from a Planning Center plan.

Layout (all positions in beats, 4/4):
  * Songs play in plan order, each in its Planning Center arrangement, in its own
    group. Songs with no header between them roll straight through with a
    short gap that puts the next song's first downbeat on a beat of the song before. A header between them (a new part of the service) means a pause.
  * Locators only mark Planning Center items (headers are ignored): a song's title, or
    "<item> [nosong]" for anything else. Nothing stops playback by locator; a pause is a
    clip named "Pause +PAUSE" on the Sections track, so whoever runs playback starts the
    next part when it's time.
  * One Click, Guide and Sections track (and the lyrics tracks) for the whole
    service; song stems are pitched to the plan's key. Click and Guide are
    never pitched.
  * Tempo automation changes at each song's count-in, in the silent gap before it (join_steps), and inside a song
    whose arrangement slows down (tempo.py). What still
    rings then keeps its own speed (Bend).

The set is written to the Services folder; audio stays in the Library and is
referenced relative to the set file (Services and Library sit side by side).
"""
from __future__ import annotations

import math
import os
import re
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Dict, List, Optional, Tuple, Union

from . import als, arrange, controllers, song_lyrics, spanish_lyrics, tempo as tempo_lane
from . import rehearsal
from . import song_import as si
from .build_notes import Note, song_kind, song_note

BAR = 4.0
GAP_BARS = 1
SAME_KEY_GAP_BARS = 0  # songs in the same key: the next count-in starts on the Ending downbeat
NONSONG_BARS = 4
PAD_LEAD_BARS = 1      # after the countdown, a key-change pad plays alone this long before the first song's count-in;
                       # between songs the count-in starts once the pad is in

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
    id: str = ""                     # Planning Center item id (transitions are keyed by these)
    seconds: float = 0               # its length in Planning Center
    gap_after: Optional[float] = None    # bars of space after a non-song item before the next song (set by hand)
    mix: Union[str, dict, None] = None   # the song's mix for this service: a name, "" for none, None for its default,
                                         # {"tracks": {...}} for one made here (si.service_mix)
    layout: Optional[str] = None         # the song's lyrics layout for this service: a name, None for the service's pick
    gap_before: Optional[float] = None   # bars of space between the song before and this one's count-in (set by hand)
    land_before: Optional[float] = None  # beats of the song before, from its End to this song's first downbeat (set by hand)
    land_on: str = "beat"                # where it lands when nothing is set: the song before's next "beat" or "bar"
    steady: bool = False                 # one tempo all through, whatever its arrangement says (the rehearsal mixes)


@dataclass
class PlacedSong:
    item: PlanItem
    song: si.Song
    placements: List[si.Placement]
    start: float
    transpose: int
    laid: int = 0          # how many of the layout's tempo steps there are once its own are in: the rest come after it

    @property
    def end(self) -> float:
        """Where the song really ends, used for spacing: the downbeat of its Ending
        section (the final hit, where the click stops), or the end of its last
        section if it doesn't finish on an Ending."""
        if not self.placements:
            return self.start
        last = self.placements[-1]
        if is_ending(last.name):
            return self.start + last.dst_start
        return self.start + last.dst_end

    @property
    def bpm(self) -> float:
        """The tempo the song plays at in this service."""
        return self.item.bpm or self.song.bpm

    @property
    def pulse(self) -> float:
        """One beat as it's counted, in quarter notes: one and a half in 6/8, 9/8 and 12/8."""
        return 1.5 if re.fullmatch(r"(6|9|12)/8", self.song.meter or "") else 1.0

    @property
    def slows(self) -> Tuple[List[Tuple[float, float]], List[float]]:
        """Where its arrangement slows it down: (steps, ramps) in beats from its start (tempo.of_song)."""
        return ([], []) if self.item.steady else tempo_lane.of_song(self.placements, self.bpm, self.song.numerator or BAR)

    @property
    def end_bpm(self) -> float:
        """The tempo it ends at: its own, unless it slows down on the way."""
        steps = self.slows[0]
        return steps[-1][1] if steps else self.bpm

    def seconds(self, a: float, b: float) -> float:
        """Real time between two beats of the song, from its start."""
        steps, ramps = self.slows
        return tempo_lane.seconds([(0.0, self.bpm)] + steps, ramps, a, b)

    @property
    def count_in(self) -> float:
        """The beats of count-in before its first downbeat (only the band hears them)."""
        first = self.placements[0] if self.placements else None
        return first.dst_end if first is not None and si.is_count_in(first.name) else 0.0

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
class Segment:
    """One playable item of the plan in the set: a song, or another item's stretch up to its STOP."""
    item: PlanItem
    start: float
    end: float
    song: Optional[PlacedSong] = None
    stop: Optional[float] = None          # the pause after it, if one comes before the next item
    tail_end: Optional[float] = None      # where its file stops playing, when that's past its End (the countdown)

    @property
    def kind(self) -> str:
        return "song" if self.song else "item"


@dataclass
class Join:
    """How a song follows the one before without a pause. Beats are the first song's, from its End."""
    land: float                 # where the next song's first downbeat lands
    gap: float                  # seconds from the End to the next count-in (negative: it starts before the End)
    count: float                # the next song's count-in, in its own beats
    bpm: float                  # the first song's tempo, where it ends
    next_bpm: float
    beat: float                 # where it lands by itself, on the next beat
    bar: float                  # and on the next bar
    pulse: float                # one beat of the first song as it's counted: 1, or 1.5 in 6/8 and 9/8
    measure: float              # and one bar of it
    hand: str = ""              # what was set by hand: "land", "gap" (the count-in's place, in bars) or nothing


class Bend:
    """Where a song's beats are in the set once the tempo isn't its own any more: its last notes ring on in real
    time while the set moves to the next song's tempo. `points`: (beat had the tempo stayed, beat in the set)."""

    def __init__(self, points: List[Tuple[float, float]], slope: float):
        self.points, self.slope = points, slope         # `slope`: set beats per own beat after the last point

    def _map(self, x: float, a: int) -> float:
        b, pts = 1 - a, self.points
        if x <= pts[0][a]:
            return x - pts[0][a] + pts[0][b]
        for p, q in zip(pts, pts[1:]):
            if x <= q[a]:
                return p[b] + (x - p[a]) * (q[b] - p[b]) / (q[a] - p[a])
        k = self.slope if a == 0 else 1 / self.slope
        return pts[-1][b] + (x - pts[-1][a]) * k

    def to_set(self, x: float) -> float:
        return self._map(x, 0)

    def from_set(self, x: float) -> float:
        return self._map(x, 1)


@dataclass
class Layout:
    songs: List[PlacedSong]
    locators: List[Tuple[float, str]]
    tempo: List[Tuple[float, float]]      # (beat, bpm) steps
    notes: List[str]
    items: List[Tuple[float, int, str]] = field(default_factory=list)   # (beat, playlist position, title)
    segments: List[Segment] = field(default_factory=list)
    pauses: List[float] = field(default_factory=list)    # where playback pauses (a "+PAUSE" clip on the Sections track)
    stretched: dict = field(default_factory=dict)        # "<id>|<id>" -> (bars of space it would have had, bars it got)
    cramped: dict = field(default_factory=dict)          # "<id>|<id>" -> (bars set by hand, bars a key-change pad wanted)
    joins: Dict[str, Join] = field(default_factory=dict)  # "<id>|<id>" -> how a song follows the song before
    meters: List[Tuple[float, str]] = field(default_factory=list)    # (beat, meter): a short bar, so a song starts on a bar line
    ramps: List[float] = field(default_factory=list)     # the beats of the tempo steps that ease into the next one (tempo.py)

    def seconds(self, a: float, b: float) -> float:
        """Real time from beat a to beat b under the tempo steps."""
        return tempo_lane.seconds(self.tempo or [(0.0, 120.0)], self.ramps, a, b)

    def bend(self, ps: PlacedSong) -> Optional[Bend]:
        """How `ps` keeps its own speed past where the set's tempo changes for the next song (None: it needn't)."""
        seg = next((g for g in self.segments if g.song is ps), None)
        if seg is None or seg.stop is not None:         # it has rung out before the next one starts
            return None
        own = at = self.tempo[ps.laid - 1][0]           # from the last of its own steps it plays at the tempo it ends at
        last = now = self.tempo[ps.laid - 1][1]
        points: List[Tuple[float, float]] = []
        for t, bpm in self.tempo[ps.laid:]:
            own, at = own + (t - at) * last / now, t
            if points or abs(bpm - last) > 1e-6:
                points.append((own, at))
            now = bpm
        return Bend(points, now / last) if points else None


def group_stems(ps: PlacedSong) -> list:
    """The song's own tracks in its group (Click and Guide have tracks of their own)."""
    return [s for s in ps.song.stems if not re.search(r"click|guide", s.name, re.I)]


def group_custom(ps: PlacedSong) -> list:
    """The recorded and added tracks in the song's group; a set of its own has none."""
    return [] if ps.song.set_path else list(si.custom_tracks_for_set(ps.song, ps.placements))


def _has_custom(ps: PlacedSong) -> bool:
    """Whether group_custom has anything, without reading any audio (a file that's online only would download)."""
    from . import custom_tracks as ct
    if ps.song.set_path:
        return False
    return any(t["in_set"] and t["role"] != "reference"
               and (not t.get("file") or (Path(t["file"]).suffix.lower() in si.IN_SET
                                          and (Path(ps.song.folder) / t["file"]).is_file()))
               for t in ct.load(ps.song.folder)["tracks"])


def group_order(layout) -> dict:
    """{item id: which song group it is in the Live set, from 0}, for its color (song_color). A song with
    nothing to group isn't in it, as in the build: it doesn't use up a color."""
    ids = [str(ps.item.id) for ps in layout.songs if group_stems(ps) or _has_custom(ps)]
    return {x: k for k, x in enumerate(ids)}


is_ending = si.is_ending


def _next_bar(t: float) -> float:
    return -(-t // BAR) * BAR


def key_change_pad_start(end: float, bpm: float, wait: float, pad_in: float = 0.0) -> float:
    """Where a key-change pad comes in: `wait` seconds after the End (zero point) of what came before
    (a song's Ending downbeat), never measured from the end of its file, whose ring-out varies."""
    return end + float(wait) * bpm / 60 + float(pad_in or 0) * BAR


SNAP = 0.06         # seconds: a gap this short can't be a beat of its own (Live's tempo stops at 999)


def join_steps(end: float, bpm: float, gap: float, count: float, next_bpm: float) -> Tuple[float, List[Tuple[float, float]]]:
    """(the beat the next song starts on, tempo steps up to its first downbeat) for a count-in that starts
    `gap` seconds after `end`, the last song's End. Songs start on whole beats from there: the silent stretch
    gets the tempo that makes it come out even. Nobody hears that: the last song's audio is laid out against it
    (Bend), and its click has stopped."""
    beats = gap * bpm / 60
    whole = round(beats * 2) / 2                        # (half beats: a 6/8 song's beat is one and a half)
    if abs(beats - whole) < 1e-6:
        return end + whole, [(end + whole, next_bpm)]
    if gap >= SNAP:
        k = round(end + beats) - end
        k = k if k >= 1 else k + 1
        return end + k, [(end, k * 60 / gap), (end + k, next_bpm)]
    if gap > -SNAP and count:                # as good as on the End: the count-in takes up the difference
        return end, [(end, count * 60 / (count * 60 / next_bpm + gap)), (end + count, next_bpm)]
    # it starts over the last song: the beat it comes in on is stretched or squeezed to end right there
    low = end + math.floor(beats)
    part = beats - math.floor(beats)                    # of a beat, from `low` to the count-in
    if part >= 0.25:
        return low + 1, [(low, bpm / part), (low + 1, next_bpm)]
    return low, [(low - 1, bpm / (1 + part)), (low, next_bpm)]


CALL_TO_WORSHIP = "Call to Worship"     # the locator for the pad held before the first song


def _too_tight(a, b, had: float, wants: float) -> str:
    more = max(1, math.ceil((wants - had) * 4 - 0.01))
    return f"{a.title} into {b.title} needs {more} more beat{'' if more == 1 else 's'} for the pad."


def lay_out(items: List[PlanItem], find_folder, routes=None, gap: float = GAP_BARS,
            gap_before: dict = None, item_seconds: dict = None, item_extra: dict = None,
            key_change=None, item_tail: dict = None, same_key_gap: float = None) -> Layout:
    """`gap` is the space in bars between a song's real end and the next song's
    Count In; negative overlaps them. From song to song that is only the least of it: what people hear is the
    next song's first downbeat, so that lands on the next beat of the song before (or the next bar: a PlanItem's
    `land_on`; or `land_before` beats after its End, set by hand). `same_key_gap` is used instead when both songs are known to be
    in the same key (None: `gap` for them too). A PlanItem's own `gap_before` replaces it for that one
    transition; `gap_before` here does by song title (the command line's --gap-before).
    `key_change(prev, item, song)` says whether the join from the segment `prev` into the song is a
    key change with a pad: None, or (wait seconds, pad in bars). Then the song's count-in waits until the pad
    is in (after the countdown, for the first bar line PAD_LEAD_BARS later, so that gap only ever grows).
    `item_tail` gives an item (by id) a file that plays on past its End: then `item_seconds` is its
    End (the countdown's zero point), exactly, and the tail is only drawn, or waited for by a pause.
    `item_seconds` gives a non-song item (by id) more room than the usual few bars, e.g. the
    countdown as long as its video; it's counted at the tempo it plays at (the song before it,
    or the first song's)."""
    gap_before = {k.lower(): v for k, v in (gap_before or {}).items()}
    item_seconds = item_seconds or {}
    item_extra = item_extra or {}      # more room after an item (the pad's time before the first song)
    item_tail = item_tail or {}
    read: dict = {}
    tempo: List[Tuple[float, float]] = []
    ramps: List[float] = []
    joins: Dict[str, Join] = {}
    meters: List[Tuple[float, str]] = []
    line = 0.0                         # a bar line: the bars count from the last song that needed a short bar before it

    def next_bar(b: float) -> float:
        return line + _next_bar(b - line)

    def follow(last: PlacedSong, ps: PlacedSong, gap_given: Optional[float], kc) -> float:
        """The beat a song starts on after `last`, with no pause between: its count-in is placed so that its first
        downbeat lands on a beat of `last`. Adds the tempo steps, and the short bar if it takes one."""
        nonlocal line
        it, bpm = ps.item, last.end_bpm
        count = ps.count_in * bpm / ps.bpm                # its count-in, in the last song's beats
        same = (last.item.key or last.song.key) and (last.item.key or last.song.key) == (it.key or ps.song.key)
        wait = key_change_pad_start(0, bpm, *kc) if kc else None
        least = wait if kc else (same_key_gap if same_key_gap is not None and same else gap) * BAR
        early = 0.05 * bpm / 60                           # beats: a count-in this much over the Ending isn't heard
        measure, pulse = float(last.song.numerator or BAR), last.pulse
        beat, bar = (max(0.0, math.ceil((least + count - early) / x) * x) for x in (pulse, measure))
        given = it.gap_before if it.gap_before is not None else gap_given
        if it.land_before is not None:
            land, hand = it.land_before, "land"
        elif given is not None:                           # from the bar line its End is on, or the next one, by its own bars
            size = last.end - last.start
            land, hand = _next_bar(size) - size + given * BAR + count, "gap"
        else:
            land, hand = (bar if it.land_on == "bar" else beat), ""
        secs = (land - count) * 60 / bpm
        tkey = f"{last.item.id}|{it.id}"
        joins[tkey] = Join(land, secs, ps.count_in, bpm, ps.bpm, beat, bar, pulse, measure, hand)
        if kc and hand and land - count < wait - early:
            cramped[tkey] = (round((land - count) / BAR * 8) / 8, round(wait / BAR * 8) / 8)
            notes.append(Note(f"{last.item.title} → {it.title}: the key-change pad comes in after {it.title}'s count-in "
                              f"starts, because the time between was set by hand.", "pad-late", between=tkey,
                              line=_too_tight(last.item, it, *cramped[tkey])))
        start, steps = join_steps(last.end, bpm, secs, ps.count_in, ps.bpm)
        if ramps and steps[0][0] < tempo[-1][0]:           # it comes in while the song before is still slowing down
            tempo[:], ramps[:] = tempo_lane.cut(tempo, ramps, steps[0][0])
            last.laid = len(tempo)
        tempo.extend(steps)
        over = (start - line) % BAR
        if min(over, BAR - over) > 1e-6:
            den = next((d for d in (4, 8, 16) if abs(over * d / 4 - round(over * d / 4)) < 1e-6), None)
            if den:
                meters.extend([(start - over, f"{round(over * den / 4)}/{den}"), (start, "4/4")])
                line = start
        return start

    def song_for(it: PlanItem) -> si.Song:
        folder = it.folder or find_folder(it.title)
        if folder not in read:
            read[folder] = si.read_multitracks(folder)
        return read[folder]
    first_bpm = None
    if any(it.id in item_seconds or it.id in item_extra or it.id in item_tail for it in items if it.kind not in ("song", "header")):
        first = next((it for it in items if it.kind == "song"), None)
        first_bpm = (first.bpm or song_for(first).bpm) if first else 120.0
    segments: List[Segment] = []
    songs: List[PlacedSong] = []
    locators: List[Tuple[float, str]] = []
    pauses: List[float] = []
    notes: List[str] = []
    stretched: dict = {}
    cramped: dict = {}      # "<id>|<id>" -> (bars set by hand, bars the key-change pad wanted)
    t = 0.0
    last_song_end: Optional[float] = None   # set while songs are rolling
    last_audio_end: Optional[float] = None
    header_since_song = False

    def stop_after_song():
        nonlocal t, last_song_end, last_audio_end
        if last_song_end is not None:
            stop = next_bar(max(last_song_end, last_audio_end))   # let the ending ring out
            pauses.append(stop)
            if segments:
                segments[-1].stop = stop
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
            bars = NONSONG_BARS
            bpm = (songs[-1].end_bpm if songs else first_bpm) or 120.0
            end = tail = None
            if item_tail.get(it.id) and item_seconds.get(it.id):
                # the countdown: its End is where the clock reads zero; the file plays on under what follows
                end = t + item_seconds[it.id] * bpm / 60
                tail = max(end, t + item_tail[it.id] * bpm / 60)
            elif item_seconds.get(it.id):
                bars = max(bars, int(-(-item_seconds[it.id] * bpm / 60 // BAR)))
            if end is None:
                end = tail = t + bars * BAR
            playlist.append((t, position, it.title))
            locators.append((t, f"{it.title} [nosong]"))
            runs_on = it.id in item_extra      # the countdown leading straight into the first song: no pause
            stop = None if runs_on else next_bar(tail)        # a pause waits for the file to finish
            if stop is not None:
                pauses.append(stop)
            segments.append(Segment(it, t, end, stop=stop, tail_end=tail if tail > end else None))
            # timed from the End itself: "1 bar" after the countdown is one bar after its clock reads zero
            t = stop if stop is not None else (end if tail > end else next_bar(end))
            if it.gap_after is not None:
                t += max(0.0, it.gap_after) * BAR          # chosen by hand: replaces the usual bar and any hold
                continue
            if item_extra.get(it.id):
                # Call to worship: a pad held before the first song. It gets its own locator, where the
                # countdown's clock has run out, so AbleSet shows it; Straight in has none
                locators.append((t, f"{CALL_TO_WORSHIP} [nosong]"))
                t += BAR
                t += int(-(-item_extra[it.id] * (songs[-1].end_bpm if songs else first_bpm) / 60 // BAR)) * BAR
                continue
            t += BAR
            continue

        song = song_for(it)
        si.route(song, routes or {})
        si.check_meter(song)        # the set stays 4/4 in Live's ruler; every position is in beats, so other meters play right
        by_hand = False         # a space picked for this transition: it stands, even when a key-change pad wants more
        last = segments[-1].song if segments and last_song_end is not None else None
        if last is not None and (header_since_song or it.stop_before):
            stop_after_song()
            last = None
        prev = segments[-1] if segments else None
        if prev is not None and prev.song is None and prev.item.gap_after is not None:
            by_hand = True
        rolling = prev is not None and (prev.song is None and prev.stop is None or last is not None)
        kc = key_change(prev, it, song) if key_change and rolling else None
        if kc and last is None:              # the countdown, into the first song
            wait, pad_in = kc
            bpm = songs[-1].end_bpm if songs else (first_bpm or it.bpm or song.bpm)
            # whole bars after the zero point (which may not be on a bar line)
            lead = key_change_pad_start(prev.end, bpm, wait, pad_in) + PAD_LEAD_BARS * BAR - prev.end
            need = prev.end + -(-lead // BAR) * BAR
            tkey = f"{prev.item.id}|{it.id}"
            had, wants = (t - prev.end) / BAR, (need - prev.end) / BAR
            if need > t and by_hand:
                cramped[tkey] = (round(had * 8) / 8, round(wants * 8) / 8)
                notes.append(Note(f"{prev.item.title} → {it.title}: the key-change pad comes in after {it.title}'s count-in "
                                  f"starts, because the space was set to {had:g} bars (it needs {wants:g}).", "pad-late",
                                  between=tkey, line=_too_tight(prev.item, it, *cramped[tkey])))
            elif need > t:
                stretched[tkey] = (round(had * 8) / 8, round(wants * 8) / 8)
                notes.append(Note(f"{prev.item.title} → {it.title}: the key-change pad needs room to come in before the "
                                  f"count-in, so the space grew from {had:g} to {wants:g} bars.", "info", between=tkey))
                t = need
        said = list(song.notes)
        if it.sequence or song.set_path:
            from . import setaudio
            # a set arrangement plays the set's own clips, from its project in the service's key if it has one
            download = not song.set_path
            song = setaudio.song_for(song, it.sequence, it.key)
            if download and song.set_path:      # the set's own clips play: what the download is missing doesn't matter
                said = [n for n in song.notes if n not in said or song_kind(n) == "info"]
            else:
                said = list(song.notes)
            si.route(song, routes or {})
        notes += [song_note(song.title, n, it.id) for n in said]
        seq = it.sequence
        if seq:                         # a section the song doesn't have (Planning Center's "Ending") is left out, not fatal
            names = [n for n, _, _ in si.source_sections(song)]
            keep, lost = [], []
            for x in seq:
                try:
                    arrange.candidates(arrange.item_parts(x)[0], names)
                    keep.append(x)
                except arrange.SectionNotFound:
                    lost.append(arrange.item_parts(x)[0])
            if lost and keep:
                names = list(dict.fromkeys(lost))
                notes.append(Note(f"{song.title}: no {', '.join(map(repr, names))} section in the song, so it's left out of the arrangement.",
                                  "section-missing", it.id, line=f"The plan has {', '.join(names)}, but {song.title} doesn't."))
                seq = keep
        placements = arrange.place(song, seq)[0] if seq else si.straight_through(song)
        steps = transpose_steps(song.key, it.key)
        placed = PlacedSong(it, song, placements, t, steps)
        if last is not None:
            t = follow(last, placed, gap_before.get(it.title.lower()), kc)
            placed.start = t
        else:
            tempo.append((t if songs else 0.0, placed.bpm))
        steps, eased = placed.slows
        tempo.extend((t + b, v) for b, v in steps)
        ramps.extend(t + b for b in eased)
        placed.laid = len(tempo)
        songs.append(placed)
        segments.append(Segment(it, t, placed.end, placed))
        locators.append((t, placed.title))
        playlist.append((t, position, placed.title))
        last_song_end, last_audio_end = placed.end, placed.audio_end
        header_since_song = False
        t = placed.end
    stop_after_song()
    notes += past_shortcuts(songs)

    return Layout(songs, sorted(locators), tempo, notes, playlist, segments, sorted(pauses), stretched, cramped, joins, meters, ramps)


PAUSE_NAME = "Pause +PAUSE"
LOOP_FLAG = "+LOOP"         # AbleSet loops a section whose name carries it (flags are all caps)
OUTPUTS = ("sends", "main")  # tracks that feed the aux returns: "Sends Only" or also the Main/Master
OUTPUT_DEFAULT = "sends"


def group_output(body: str, output: str) -> str:
    """Audio To for anything that feeds the aux returns (song groups, Click, Guide, Reference): Sends Only
    (the normal setup) or the Main, to hear it on the computer's speakers."""
    if output == "main":
        target, label = si.main_target(), "Master"
    else:
        target, label = "AudioOut/None", "Sends Only"
    return re.sub(r'(<AudioOutputRouting>\s*<Target Value=")[^"]*("\s*/>\s*<UpperDisplayString Value=")[^"]*(")',
                  lambda m: m.group(1) + target + m.group(2) + label + m.group(3), body, count=1)


# --- writing ---------------------------------------------------------------------

def locator_mappings(layout: Layout, controller: Optional[dict] = None) -> List[Optional[Tuple[str, Optional[dict]]]]:
    """(computer key, the controller's pad or button) for each of the layout's locators, None where it has neither. Songs
    go by their number in the service order (the numbered circles in the app), which other items don't add to: 1 to 9,
    nothing after that (past_shortcuts says so). The Call to Worship is 0."""
    pads = controllers.sent(controller)
    numbers = {(ps.start, ps.title): n for n, ps in enumerate(layout.songs, 1)}
    out: List[Optional[Tuple[str, Optional[dict]]]] = []
    for t, name in layout.locators:
        n = numbers.get((t, name))
        key = "0" if n is None and name == f"{CALL_TO_WORSHIP} [nosong]" else str(n) if n and n <= controllers.SONGS else ""
        out.append((key, pads.get(key)) if key else None)
    return out


def without_pad(songs: List[PlacedSong], controller: Optional[dict]) -> List[Note]:
    """What to say when the chosen controller has no pad or button for some of the service's songs."""
    if not controller:
        return []
    pads = controllers.sent(controller)
    left = [(n, ps) for n, ps in enumerate(songs[:controllers.SONGS], 1) if str(n) not in pads]
    if not left:
        return []
    line = f"{controller['name']} has nothing set for: {', '.join(f'{n}. {ps.title}' for n, ps in left)}."
    return [Note(line, "no-pad", left[0][1].item.id, line=line)]


def past_shortcuts(songs: List[PlacedSong]) -> List[Note]:
    """What to say when a service has more songs than there are keys and notes for."""
    most = controllers.SONGS
    left = [f"{n}. {ps.title}" for n, ps in enumerate(songs, 1) if n > most]
    if not left:
        return []
    line = f"Keys and controllers only go to song {most}. Without one: {', '.join(left)}."
    return [Note(f"This service has {len(songs)} songs. {line}", "no-shortcut", songs[most].item.id, line=line)]


def _mapping(key: str, pad: Optional[dict], tag: str = "Mapping", depth: int = 5) -> str:
    """A key and a controller's message that do something in Live, laid out as a set saved by Live 12.4."""
    pre = "\n" + "\t" * depth
    values = (("PersistentKeyString", key), ("IsNote", "false" if pad and pad["type"] == "cc" else "true"),
              ("Channel", pad["channel"] - 1 if pad else -1), ("NoteOrController", pad["number"] if pad else -1),
              ("LowerRangeNote", -1), ("UpperRangeNote", -1), ("ControllerMapMode", 0))
    return f"{pre}<{tag}>" + "".join(f'{pre}\t<{k} Value="{v}" />' for k, v in values) + f"{pre}</{tag}>"


def _set_transport(xml: str, controller: Optional[dict]) -> str:
    """Live's Play and Stop on the controller's pads. One the controller doesn't have stays as the template has it, with
    its key either way."""
    pads = controllers.sent(controller)
    m = re.search(r"<Transport>.*?</Transport>", xml, re.S)
    if not m:
        return xml
    body = m.group(0)
    for does, tag in (("stop", "StopKeyMidi"), ("play", "StartKeyMidi")):        # Live keeps Play before Stop
        if does not in pads:
            continue
        old = re.search(rf"\s*<{tag}>.*?</{tag}>", body, re.S)
        key = re.search(r'<PersistentKeyString Value="([^"]*)"', old.group(0)) if old else None
        new = _mapping(key.group(1) if key else "", pads[does], tag, 3)
        if old:
            body = body[:old.start()] + new + body[old.end():]
        else:
            body = re.sub(r"<MetronomeTickDuration [^>]*/>", lambda t: t.group(0) + new, body, count=1)
    return xml[:m.start()] + body + xml[m.end():]


def _set_locators(xml: str, locators: List[Tuple[float, str]], mappings=None) -> str:
    """Replace the set's locators. Its keys for the next and previous locator, kept beside them, stay."""
    from xml.sax.saxutils import quoteattr
    mappings = mappings or [None] * len(locators)
    body = "".join(
        f'\n\t\t\t\t<Locator Id="{i}">\n\t\t\t\t\t<LomId Value="0" />\n\t\t\t\t\t<Time Value="{t:g}" />\n'
        f'\t\t\t\t\t<Name Value={quoteattr(n)} />\n\t\t\t\t\t<Annotation Value="" />'
        f'{_mapping(*m) if m else ""}\n'
        f'\t\t\t\t\t<IsSongStart Value="false" />\n\t\t\t\t</Locator>' for i, ((t, n), m) in enumerate(zip(locators, mappings)))
    block = f"<Locators>\n\t\t\t<Locators>{body}\n\t\t\t</Locators>"
    return re.sub(r"<Locators>\s*(?:<Locators />|<Locators>.*?</Locators>)", lambda m: block,
                  xml, count=1, flags=re.S)


def _to_master(body: str) -> str:
    body = re.sub(r'<TrackGroupId Value="-?\d+" />', '<TrackGroupId Value="-1" />', body, count=1)
    return re.sub(r'(<AudioOutputRouting>\s*<Target Value=")AudioOut/GroupTrack("\s*/>\s*<UpperDisplayString Value=")Group(")',
                  lambda m: m.group(1) + si.main_target() + m.group(2) + "Master" + m.group(3), body, count=1)


def song_cues(ps: PlacedSong, want: str, off=None, hold=None):
    """(version, placed cues) for one song in its arrangement: beats from the song's start, each cue's slide text.
    off, hold: the service's lyrics_off and lyrics_hold."""
    from . import lyric_text
    choices = screen_choices(ps, off, hold)
    text0 = lyric_text.load(ps.song)
    imported = "2 Line" if want == "2 Line" else "1 Line"   # cue tracks read from a set made elsewhere keep their own names
    want = lyric_text.resolve_layout(text0, want)         # a layout this song doesn't have: its own default
    v = None if lyric_text.has_alternates(text0) else song_lyrics.pick(song_lyrics.load(ps.song), imported)
    placed = song_lyrics.place(ps.song, ps.placements, v, **choices) if v else []   # alternates: the tapped lyrics, below
    if not placed:                                       # lyrics from text, timed by tapping
        text = text0
        st = lyric_text.steps(ps.song, text, ps.placements, want, **choices) if text else None
        if st:
            v, placed = lyric_text.as_cues(st, want)
    return v, placed


def pick_for(item, want: str) -> str:
    """The layout asked for one song: its own pick in this service, else the service's."""
    own = getattr(item, "layout", None)
    return own if isinstance(own, str) and own.strip() else want


def track_layout_name(pick: str) -> str:
    """What a service's lyrics track calls the layout it was asked for."""
    return "Song Default" if pick == "@default" else pick


def lyrics_for(layout: Layout, want: str, off=None, hold=None):
    """Per song: (version, placed cues) or None, using each song's lyrics.json."""
    from . import lyric_text
    out = []
    for k, ps in enumerate(layout.songs):
        v, placed = song_cues(ps, pick_for(ps.item, want), off, hold)
        nxt = layout.songs[k + 1].start if k + 1 < len(layout.songs) else None
        placed = fit_cues(placed, ps, nxt)[1]
        out.append((v, placed) if placed else None)
    return out


def screen_choices(ps: PlacedSong, off=None, hold=None) -> dict:
    """What this service says about a song's lyrics (production.lyrics_off and lyrics_hold), by part number, for
    lyric_text.steps and song_lyrics.place. Everything made from the song's cues has to pass it on: ProPresenter's
    slides are numbered through its arrangement, so the set and the presentation must leave out the same ones."""
    from . import production as prod
    me = str(getattr(getattr(ps, "item", None), "id", ""))
    mine, stay = set((off or {}).get(me) or []), (hold or {}).get(me) or {}
    if not mine and not stay:
        return {}
    keys = prod.section_keys([p.name for p in ps.placements])
    return {"off": {i for i, k in enumerate(keys) if k in mine}, "hold": {i: stay[k] for i, k in enumerate(keys) if k in stay}}


def shift_cues(placed, beats):
    """Every cue `beats` later (earlier when negative), none before the song's start."""
    if not beats:
        return placed
    return [song_lyrics.PlacedCue(max(0.25, pc.time + beats), pc.cue) for pc in placed]


def spanish_for(layout: Layout, svc_want: str, per_song, ends: Dict[int, float], off=None, shifts=None,
                hold=None) -> List[str]:
    """The service's Spanish clips: for each song whose lyrics come from tapped timing, its Spanish beside
    each English cue (`per_song` from lyrics_for, `ends` where each song's last English clip ends)."""
    from . import lyric_text
    out: List[str] = []
    for k, (ps, got) in enumerate(zip(layout.songs, per_song)):
        if not got or k not in ends:
            continue
        v, placed = got
        text = lyric_text.load(ps.song)
        if text is None or not spanish_lyrics.realign(text) or getattr(v, "source", "") != "tapped":
            continue
        want = pick_for(getattr(ps, "item", None), svc_want)
        choices = screen_choices(ps, off, hold)
        if spanish_lyrics.has_layout(text):             # Español with slides and cues of its own
            st = lyric_text.steps(ps.song, spanish_lyrics.layout_text(text), ps.placements, lyric_text.ES, **choices)
            if not st:
                continue
            nxt = layout.songs[k + 1].start if k + 1 < len(layout.songs) else None
            own = fit_cues(lyric_text.as_cues(st, lyric_text.ES)[1], ps, nxt)[1]
            sh = (shifts or {}).get(str(getattr(ps.item, "id", ""))) if shifts else 0
            es = [pc.cue.text for pc in own]
            out += spanish_lyrics.clips([pc.time for pc in shift_cues(own, sh)], es, ends[k], ps.start, len(out), None, True)
            continue
        st = lyric_text.steps(ps.song, text, ps.placements, want, **choices)
        if not st or len(st) != len(placed):
            continue
        es = spanish_lyrics.texts_for_steps(ps.song, text, st, want)
        sh = (shifts or {}).get(str(getattr(ps.item, "id", ""))) if shifts else 0
        out += spanish_lyrics.clips([pc.time for pc in shift_cues(placed, sh)], es, ends[k], ps.start, len(out),
                                    lyric_text.rules_for(ps.song), lyric_text.resolve_layout(text, want) != lyric_text.DEFAULT)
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


def cue_parts(layout: Layout, production=None) -> List[dict]:
    """The songs with cues, as cues.fires takes them: each song's own cues, or the ones this service has instead, where it
    plays in the service. Every song, when a device has its tempo tapped."""
    from . import cues
    own, picks = getattr(production, "cues", None) or {}, getattr(production, "cue_presets", None) or {}
    parts, tapped = [], any(d.get("tap") for d in cue_devices(layout, production))
    off = getattr(production, "tempo_off", None) or {}
    for k, ps in enumerate(layout.songs):
        folder = getattr(ps.song, "folder", None)
        if not folder and not tapped:
            continue
        item = str(ps.item.id)
        got, mine = cues.load(Path(folder)) if folder else [], (own.get(item) or {}) if folder else {}
        if got or any(mine.values()) or tapped:
            end = layout.songs[k + 1].start if k + 1 < len(layout.songs) else ps.audio_end
            parts.append({"song": ps.song, "placements": ps.placements, "cues": got, "start": ps.start,
                          "end": min(end, max(ps.audio_end, ps.end)), "ps": ps, "title": ps.title, "own": mine,
                          "picks": picks.get(item) or {}, "bpm": ps.bpm, "tempo": ps.slows, "tempo_off": off.get(item)})
    return parts


def cue_devices(layout: Layout, production=None) -> List[dict]:
    """The devices cues go to, as this service uses them (cue_numbers.for_service), with their boards."""
    from . import cue_numbers, cues
    folder = next((Path(ps.song.folder) for ps in layout.songs if getattr(ps.song, "folder", None)), None)
    return cues.with_boards(folder, cue_numbers.for_service(cues.devices(folder), getattr(production, "cue_sets", None),
                                                            getattr(production, "cue_boards", None))) if folder else []


def cue_tracks(layout: Layout, notes: List[str], spans: dict, production=None) -> List[dict]:
    """The service's MIDI and OSC cue tracks (cues.tracks)."""
    from . import cues
    parts = cue_parts(layout, production)
    if not parts:
        return []
    for p in parts:
        spans.setdefault("cues", []).append((p["ps"].start, p["ps"].end))
    bad: list = []
    devs = cue_devices(layout, production)
    out = cues.tracks(parts, devs, bad)
    for part, text in bad:
        notes.append(Note(f"{part['ps'].label}: {text}", "cue-unsent", part["ps"].item.id))
    for d in devs:
        if (d.get("count") or {}).get("lock") is not None:
            new = {f["sound"]: f for f in cues.fires(parts, [d]) if f.get("new")}
            for f in new.values():
                notes.append(Note(f"{f['part']['ps'].label}: {f['cue']['label'] or 'a cue'} ({f['what']}) was added after {d['name']}'s numbers were kept",
                                  "cue-new", f["part"]["ps"].item.id))
    return out


def build(layout: Layout, template: Path, out: Path, lyrics_version: str = "Default",
          production=None, notes: List[str] = None, spans: dict = None) -> str:
    """`production` (production.Plan) fills the template's production tracks (LTC, videos,
    trigger enables, pads); without it they're left empty. `notes` collects what to tell the user,
    and `spans` where each lane has something playing (build_notes.picture)."""
    from . import production as prod
    notes = notes if notes is not None else []
    spans = spans if spans is not None else {}
    xml = si.use_template(als.read_als(template))
    ids = si._Ids(xml)
    from . import rig
    said: list = []
    xml = rig.prepare(si._rename_returns(xml, ids), ids, getattr(production, "rig", None), said)
    xml, made_tracks = rig.add_production(xml, ids, production)
    notes += [Note(text, kind) for text, kind in said]
    if production and production.rig:
        notes += [Note(text, "midi-port") for text in rig.missing_ports(production.rig, _devices_used(layout, production))]
    xml = si._set_tempo(xml, layout.tempo[0][1] if layout.tempo else 120, 4)
    xml = tempo_lane.write(xml, layout.tempo, layout.ramps) if layout.tempo else xml
    xml = si._set_signature_steps(xml, layout.meters)
    # (the mappings' layout is known from Live 12 only)
    controller = production.controller if production else controllers.pick({}, None)
    xml = _set_locators(xml, layout.locators, locator_mappings(layout, controller) if si.LIVE12 else None)
    if si.LIVE12:
        xml = _set_transport(xml, controller)
        notes += without_pad(layout.songs, controller)
    out_dir = Path(os.path.abspath(out)).parent

    # The template's groups (PRODUCTIONS, Pad Group …) and the Drum Pad stay where they are and are
    # filled in place; its other tracks (Sections, Lyrics …) are models for the tracks built below.
    tts = prod.template_tracks(xml)
    by_id = {t.id: t for t in tts}
    kept = [t for t in tts if prod.is_kept(t, by_id)]
    own = [t for t in tts if t.kind in ("MidiTrack", "AudioTrack") and not prod.is_kept(t, by_id)]
    bodies = {t.name: t.body(xml) for t in own}
    filled = _production_tracks(layout, kept, by_id, xml, ids, out_dir, production, notes, spans, made_tracks)
    edits = []                                 # (start, end, new text), applied back to front
    for t in kept:
        if t.id in filled:
            edits.append((t.start, t.end, filled[t.id]))
    insert_at = own[0].start
    for t in own:
        rest = xml[t.end:]
        edits.append((t.start, t.end + len(rest) - len(rest.lstrip()), "\x00" if t is own[0] else ""))

    clip_id = 0
    bends = {id(ps): layout.bend(ps) for ps in layout.songs}      # the songs that ring on over a change of tempo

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
        return si.regions_for(stem, ps.placements, ps.song)

    def stem_clips(ps: PlacedSong, stem: si.Stem, pitch: bool, until: Optional[float] = None) -> List[str]:
        """Clips for one song's stem; `until` trims them so a shared track never overlaps itself."""
        nonlocal clip_id
        clips, bend = [], bends[id(ps)]
        if until is not None and bend:
            until = bend.from_set(until)
        for r in stem_regions(ps, stem):
            if until is not None:
                over = ps.start + r.dst_start + (r.src_end - r.src_start) - until
                if over > 0:
                    r = replace(r, src_end=r.src_end - over, fade=max(0.0, r.fade - over) if r.fade else 0.0,
                                xout=max(0.0, r.xout - over))      # (a set's clip keeps its own file, pitch and gain)
                if r.src_end <= r.src_start:
                    continue
            clips.append(si._audio_clip(stem, ps.song, clip_id, r, ps.start,
                                        ps.transpose if pitch else 0, location(ps, r.src_stem or stem), bend=bend))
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

    colors = getattr(production, "colors", None) or si.COLORS_DEFAULT
    output = getattr(production, "output", None) or OUTPUT_DEFAULT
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
                    first = stem_regions(nxt, nstem)[:1] if nstem else []
                    until = nxt.start + (first[0].dst_start if first else 0)
                clips += stem_clips(ps, stem, pitch=False, until=until)
        parts.append(group_output(si.clips_like_track(si.set_color(audio_track(name, aux, None, clips), colors.get(word))), output))
    sections = template_track("Sections")
    sec_clips = []
    loops = getattr(production, "loops", None) or {}
    for k, ps in enumerate(layout.songs):
        looped = set(loops.get(str(ps.item.id)) or [])
        keys = prod.section_keys([p.name for p in ps.placements])
        limit = layout.songs[k + 1].start if k + 1 < len(layout.songs) else None
        seg = next((g for g in layout.segments if g.song is ps), None)
        if seg and seg.stop is not None:
            limit = seg.stop if limit is None else min(limit, seg.stop)     # the pause clip takes over there
        for key, (n, a, b) in zip(keys, si.sections_for_ableset(ps.song, ps.placements)):
            a, b = ps.start + a, ps.start + b
            if limit is not None:
                b = min(b, limit)
            if key in looped:
                n = f"{n} {LOOP_FLAG}"
            if b > a:
                sec_clips.append(si._midi_clip(n, a, b, len(sec_clips)))
    for pt in layout.pauses:
        sec_clips.append(si._midi_clip(PAUSE_NAME, pt, pt + BAR, len(sec_clips)))
    parts.append(si._insert_arranger_clips(sections, "\n".join(sec_clips)) if sec_clips else sections)
    lyrics = next((n for n in bodies if "lyric" in n.lower()), None)
    if lyrics:
        # ProPresenter playlist items: note 18 at every item, velocity = its place in the playlist
        items = template_track(lyrics, "ProPresenter Items")
        item_clips = []
        for k, (t, pos, title) in enumerate(layout.items):
            e = layout.items[k + 1][0] if k + 1 < len(layout.items) else t + BAR
            item_clips.append(song_lyrics.note_clip(t, max(e, t + 0.25), f"{pos} {title}", song_lyrics.NOTES["item"], pos, k))
        parts.append(si._insert_arranger_clips(items, "\n".join(item_clips)) if item_clips else items)

        # one lyrics track for the service; each song's cues number from 1 in its own presentation
        track = template_track(lyrics, f"Lyrics {track_layout_name(lyrics_version)} +LYRICS")
        off, hold = getattr(production, "lyrics_off", None) or {}, getattr(production, "lyrics_hold", None) or {}
        clips, per_song, ends = [], lyrics_for(layout, lyrics_version, off, hold), {}
        shifts = getattr(production, "lyric_shift", None) or {}
        for k, (ps, got) in enumerate(zip(layout.songs, per_song)):
            if not got:
                continue
            v, placed = got
            placed = shift_cues(placed, shifts.get(str(ps.item.id)))
            if not placed:
                continue
            nxt = next((layout.songs[j].start + per_song[j][1][0].time
                        for j in range(k + 1, len(layout.songs)) if per_song[j]), None)
            end = ps.audio_end if nxt is None else min(nxt, max(ps.audio_end, ps.start + placed[-1].time + BAR))
            clips += song_lyrics.cue_clips(placed, v.multiline, end, ps.start, len(clips))
            ends[k] = end
            spans.setdefault("lyrics", []).append((ps.start, ps.end))
        parts.append(si._insert_arranger_clips(track, "\n".join(clips)) if clips else track)

        # Spanish on the English clips' times, no notes (spanish_lyrics): SundayBridge shows it on phones
        track = template_track(lyrics, spanish_lyrics.NAME)
        clips = spanish_for(layout, lyrics_version, per_song, ends, off, shifts, hold)
        parts.append(si._insert_arranger_clips(track, "\n".join(clips)) if clips else track)

    # cues for other gear (cues.py), one track per device for the whole service
    from . import cues
    cue_notes: List[str] = []
    parts += cues.in_order(cue_tracks(layout, notes, spans, production), bodies, lyrics, template_track, si._insert_arranger_clips, cue_notes)
    notes += [Note(n, "cue-output") for n in cue_notes]

    # one Reference track for the service, under the lyrics (like Click and Guide): each song's reference
    # recording (Song editor: "add it to the song's set"), trimmed where the next song's starts
    refs = []
    for ps in layout.songs:
        if ps.song.set_reference is not None:        # a set's own reference recording, as it plays there
            refs.append((ps, None))
            continue
        ref = None if ps.song.set_path else si.reference_stem(ps.song)
        for n in ps.song.notes:
            if n.startswith("reference ") or n.startswith("couldn't read the reference"):
                notes.append(song_note(ps.label, n, ps.item.id))
        if ref is not None:
            refs.append((ps, ref))
    if refs:
        clips = []
        def ref_regions(p):
            rs = p.song.set_reference
            return si.regions_for(rs, p.placements, p.song) if rs is not None else \
                si.stem_regions("Reference", p.placements, p.song.numerator)
        for k, (ps, got) in enumerate(refs):
            nxt = refs[k + 1][0] if k + 1 < len(refs) else None
            until = nxt.start + ref_regions(nxt)[0].dst_start if nxt and ref_regions(nxt) else None
            bend = bends[id(ps)]
            if until is not None and bend:
                until = bend.from_set(until)
            if got is None:                            # the set's own reference: its clips where it has them
                rs = ps.song.set_reference
                for r in ref_regions(ps):
                    if until is not None and ps.start + r.dst_start + (r.src_end - r.src_start) > until:
                        r = si.Placement(r.name, r.src_start, r.src_end - (ps.start + r.dst_start + r.src_end - r.src_start - until),
                                         r.dst_start, fade=r.fade, fade_in=r.fade_in, pitch=r.pitch, warp=r.warp, src_stem=r.src_stem, gain=r.gain)
                        if r.src_end <= r.src_start:
                            continue
                    clips.append(si._audio_clip(rs, ps.song, clip_id, r, ps.start, ps.transpose, location(ps, r.src_stem or rs),
                                                bend=bend))
                    clip_id += 1
                continue
            stem, rel, off, _name, _aux, warp = got
            path = Path(os.path.abspath(Path(ps.song.folder) / rel))
            loc = si.FileLocation(os.path.relpath(path, out_dir).replace(os.sep, "/"), 1, str(path))
            for r, r_off, r_warp in si.reference_clips(ps.song, got, si.stem_regions("Reference", ps.placements, ps.song.numerator)):
                if until is not None:
                    over = ps.start + r.dst_start + (r.src_end - r.src_start) - until
                    if over > 0:
                        r = si.Placement(r.name, r.src_start, r.src_end - over, r.dst_start,
                                         fade=max(0.0, r.fade - over) if r.fade else 0.0, fade_in=r.fade_in)
                    if r.src_end <= r.src_start:
                        continue
                clips.append(si._audio_clip(stem, ps.song, clip_id, r, ps.start,
                                            si.reference_transpose(ps.song) + ps.transpose, loc,
                                            audio_offset=r_off, warp_points=r_warp, bend=bend))
                clip_id += 1
        aux = next((x[1][4] for x in refs if x[1] and x[1][4]), None)
        body = group_output(si.clips_like_track(si.set_color(audio_track("Reference", aux, None, clips), colors.get("reference"))), output)
        parts.append(si.set_mixer(body, on=False))      # off until someone turns it on in Live

    # one group per song, each its own colour (Service defaults > Colours); its tracks keep their
    # MultiTracks colours or take the group's
    made = 0                            # the colours cycle over the groups actually built (a countdown
    for ps in layout.songs:             # or a song with no tracks was using one up)
        said = len(ps.song.notes)
        stems, custom = group_stems(ps), group_custom(ps)
        notes += [song_note(ps.label, n, ps.item.id) for n in ps.song.notes[said:]]
        if not stems and not custom:
            continue                    # Live rejects a group with nothing in it (a "No Tracks" song)
        gid = ids.track()
        gcol = si.song_color(colors, made)
        made += 1
        group = si.set_color(si._set_track_id(ids.renumber(si._skeleton("group_track.xml")), gid), gcol)
        key = f" {ps.item.key}" if ps.item.key else ""
        group = si._set_name(group, f"{ps.label}{key} {ps.bpm:g}bpm")
        parts.append(group_output(si._set_sends(group, None), output))
        song_settings = si.load_settings(ps.song.folder)
        mix = si.mix_for(song_settings, ps.item.mix)
        for stem in stems:
            # drums and percussion stay at their own pitch whatever key the service is in (Settings > Rehearsal)
            keep = rehearsal.keeps_pitch(stem.name, rehearsal.stem_part(stem.name, song_settings.get("rehearsal")))
            body = audio_track(stem.name, stem.aux, gid, stem_clips(ps, stem, pitch=not keep))
            parts.append(si.clips_like_track(si.set_color(si.stem_mixer(body, stem, mix), si.track_color(colors, stem, gcol)),
                                             si.clip_color(colors, stem, gcol)))
        # custom tracks ticked for the Live set (Song editor > Custom tracks), in the song's group
        for track, clips_for in custom:
            clips = []
            keep = rehearsal.keeps_pitch(track["name"], rehearsal.custom_part(track))
            for stem, rel, region, transpose, audio_offset, warp in clips_for:
                path = Path(os.path.abspath(Path(ps.song.folder) / rel))
                loc = si.FileLocation(os.path.relpath(path, out_dir).replace(os.sep, "/"), 1, str(path))
                clips.append(si._audio_clip(stem, ps.song, clip_id, region, ps.start, 0 if keep else transpose + ps.transpose, loc,
                                            audio_offset=audio_offset, warp_points=warp, bend=bends[id(ps)]))
                clip_id += 1
            body = si.custom_mixer(audio_track(track["name"], track["aux"], gid, clips), track, mix)
            parts.append(si.clips_like_track(si.set_color(body, gcol if colors.get("tracks") == "group" else None),
                                             gcol if colors.get("clips") == "group" else None))

    block = "\n\t\t\t".join(parts) + "\n\t\t\t"
    for a, b, text in sorted(edits, key=lambda e: e[0], reverse=True):
        xml = xml[:a] + (block if text == "\x00" else text) + xml[b:]
    xml = color_template_tracks(xml, colors)
    xml = route_template_tracks(xml, output)
    return ids.finish(si._match_sends(xml, ids))


TEMPLATE_COLORS = (("productions", "GroupTrack", r"productions"), ("pads", "GroupTrack", r"pad"),
                   ("drum_pad", None, r"drum ?pad"))


def color_template_tracks(xml: str, colors: dict) -> str:
    """Settings > Colors for the template's own groups: PRODUCTIONS, the Pad Group and the Drum Pad
    (the tracks inside PRODUCTIONS keep the template's colours, or take the group's)."""
    for key, kind, rx in TEMPLATE_COLORS:
        t = next((t for t in als.tracks(xml) if (kind is None or t.kind == kind)
                  and re.fullmatch(rx + r"( group)?", t.name.strip(), re.I)), None)
        if t is not None and colors.get(key) is not None:
            xml = xml[:t.start] + si.set_color(xml[t.start:t.end], colors[key]) + xml[t.end:]
    if colors.get("productions_tracks") == "group" and colors.get("productions") is not None:
        from . import production as prod
        tts = prod.template_tracks(xml)
        by_id = {t.id: t for t in tts}
        top = next((t for t in tts if t.kind == "GroupTrack" and re.fullmatch(r"productions( group)?", t.name.strip(), re.I)), None)
        if top is not None:
            for t in sorted(tts, key=lambda t: t.start, reverse=True):      # back to front: the offsets stay valid
                if t is not top and any(a.id == top.id for a in prod.ancestors(t, by_id)):
                    xml = xml[:t.start] + si.set_color(xml[t.start:t.end], colors["productions"]) + xml[t.end:]
    return xml


def route_template_tracks(xml: str, output: str) -> str:
    """The template's Pad Group and Drum Pad feed the aux returns too, so they follow Sends only / Main."""
    for key, kind, rx in TEMPLATE_COLORS:
        if key not in ("pads", "drum_pad"):
            continue
        t = next((t for t in als.tracks(xml) if (kind is None or t.kind == kind)
                  and re.fullmatch(rx + r"( group)?", t.name.strip(), re.I)), None)
        if t is not None:
            xml = xml[:t.start] + group_output(xml[t.start:t.end], output) + xml[t.end:]
    return xml


def pad_wait(plan, pad: dict) -> float:
    """Seconds a key-change pad waits after the End: set on the transition, else Service defaults."""
    if pad and pad.get("wait") is not None:
        return float(pad["wait"])
    return float((getattr(plan, "opening", None) or {}).get("wait", 3))


def key_change_rule(plan, items: List[PlanItem]):
    """For lay_out: which joins into a song are key changes with a pad, and their (wait, pad in).
    The same rules the build uses to place the pads."""
    if plan is None:
        return None
    from . import production as prod
    cid = plan.countdown_id([(it.id, it.title) for it in items if it.kind not in ("song", "header")])

    def rule(prev: Segment, item: PlanItem, song) -> Optional[Tuple[float, float]]:
        tkey = f"{prev.item.id}|{item.id}"
        t = (plan.transitions or {}).get(tkey) or {}
        bkey = item.key or song.key
        if prev.song:
            pad = t.get("pad")
            akey = prev.item.key or prev.song.song.key
            if not (pad and akey and bkey and akey != bkey):
                return None
        else:
            op = dict(plan.opening or prod.OPENING_DEFAULT)
            if cid is None or str(prev.item.id) != str(cid) or op.get("mode") not in ("straight", "hold"):
                return None
            if not prod.opening_files(plan, bkey)[1]:
                return None
            pad = t.get("pad") if "pad" in t else {"in": 0}
            if not pad:
                return None
        return pad_wait(plan, pad), float(pad.get("in") or 0)
    return rule


def _beats_for(layout: Layout, a: float, seconds: float) -> float:
    """How many beats from beat a take `seconds` of real time."""
    lo, hi = 0.0, max(1.0, seconds * 10)
    while layout.seconds(a, a + hi) < seconds:
        hi *= 2
    for _ in range(60):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if layout.seconds(a, a + mid) < seconds else (lo, mid)
    return hi


@dataclass
class PadSpan:
    """One pad: a held note, from beat to beat of the set."""
    start: float
    end: float
    note: int
    key: str
    track: str                 # the template's pad track it plays on
    segment: int               # its place in layout.segments: the item it's on, or the one it comes after
    between: bool = False      # it belongs to the join after `segment`, not to the item itself


def pad_spans(layout: Layout, plan, pads: List[str], opening: Optional[dict], notes: List[str]) -> List[PadSpan]:
    """Every pad of the service, where the Live set plays it. The build writes these as notes and the rehearsal
    export mixes them, so they can't differ. `pads` are the template's pad tracks; `opening` is
    production.opening_info (None leaves out the pad the countdown gets by default)."""
    from . import production as prod
    segs, out = layout.segments, []

    # pads: one held note per transition that has one
    want = (getattr(plan, "rig", None) or {}).get("pad_default")
    pad_default = prod.default_pad(pads, want) if want else prod.default_pad(pads)
    if plan and pads:
        for i, a in enumerate(segs):
            b = segs[i + 1] if i + 1 < len(segs) else None
            tkey = f"{a.item.id}|{b.item.id if b else ''}"
            if not (a.song or (b and b.song)) and not (opening and opening["key"] == tkey):
                continue
            t = (plan.transitions or {}).get(tkey) or {}
            pad = t.get("pad") if "pad" in t else (opening["pad"] if opening and opening["key"] == tkey else None)
            if not pad:
                continue
            start = a.end + float(pad.get("in") or 0) * BAR
            # a key change: the pad comes in a few seconds after the End (Ending downbeat) of what came
            # before; lay_out has already moved the next song so its count-in starts after the pad is in
            akey = a.item.key or (a.song.song.key if a.song else "")
            bkey = (b.item.key or b.song.song.key) if b is not None and b.song else ""
            is_open = bool(opening and opening["key"] == tkey)
            if (is_open and opening["kc"]) or (a.song and b is not None and b.song and akey and bkey and akey != bkey):
                bpm_at = a.song.end_bpm if a.song else next((bp for tt, bp in reversed(layout.tempo) if tt <= a.end), layout.tempo[0][1] if layout.tempo else 120)
                start = key_change_pad_start(a.end, bpm_at, pad_wait(plan, pad), pad.get("in"))
            bend = layout.bend(a.song) if a.song else None
            if bend:
                start = bend.to_set(start)
            if opening and opening["key"] == tkey and opening.get("via"):
                end = next(g for g in segs if str(g.item.id) == opening["first"]).start + float(pad.get("out") or 0) * BAR
            elif b is not None:
                end = b.start + float(pad.get("out") or 0) * BAR
            else:
                end = (a.stop or _next_bar(a.song.audio_end if a.song else a.end) + BAR)
            if end <= start:
                end = start + BAR
            if pad.get("root") == "prev" and a.song:
                key = a.item.key or a.song.song.key
            elif b is not None and b.song:
                key = b.item.key or b.song.song.key
            elif opening and opening["key"] == tkey:
                key = opening["song_key"]
            else:
                key = (a.item.key or a.song.song.key) if a.song else ""
            note = prod.pad_note(key)
            if note is None:
                notes.append(Note(f"Pad after {a.item.title}: no key to play, so it was left out.", "pad-no-key", between=tkey,
                                  line=f"After {a.item.title}: there's no key to play.", fix=("Open the transition", "join")))
                continue
            track = pad.get("track") or pad_default
            if track not in pads:
                notes.append(Note(f"Pad after {a.item.title}: the template has no {track!r} pad, so it plays on {pad_default}.",
                                  "pad-sound", between=tkey, fix=("Open the transition", "join")))
                track = pad_default
            out.append(PadSpan(start, end, note, key, track, i, True))

    # pads on plan items (not songs): they start (and may reach back under the item before) where
    # the service says, last as long as it says, and play the next song's key (else the last song's)
    if plan and pads and getattr(plan, "item_pads", None):
        for i, a in enumerate(segs):
            pad = plan.item_pads.get(str(a.item.id))
            if not pad:
                continue
            nxt = next((sg for sg in segs[i + 1:] if sg.song), None)
            prv = next((sg for sg in reversed(segs[:i]) if sg.song), None)
            order = (prv, nxt) if pad.get("root") == "prev" else (nxt, prv)
            if a.song:                       # on a song: its own key, unless you chose the next one
                order = (nxt, a) if pad.get("root") == "next" else (a, nxt)
            src = next((sg for sg in order if sg is not None), None)
            key = (src.item.key or src.song.song.key) if src else ""
            note = prod.pad_note(key)
            if note is None:
                notes.append(Note(f"Pad on {a.item.title}: no song to take a key from, so it was left out.", "pad-no-key", a.item.id,
                                  line=f"On {a.item.title}: there's no song to take a key from.", fix=("Open the item", "item")))
                continue
            start = max(0.0, a.start + float(pad.get("in") or 0) * BAR)
            end = start + max(1.0, float(pad.get("len") or 8)) * BAR
            track = pad.get("track") or pad_default
            if track not in pads:
                notes.append(Note(f"Pad on {a.item.title}: the template has no {track!r} pad, so it plays on {pad_default}.",
                                  "pad-sound", a.item.id, fix=("Open the item", "item")))
                track = pad_default
            out.append(PadSpan(start, end, note, key, track, i))
    return out


def _production_tracks(layout: Layout, kept, by_id, xml: str, ids, out_dir: Path, plan, notes: List[str],
                       spans: dict = None, made_tracks=frozenset()) -> dict:
    """New bodies for the template's kept tracks (by track id): every clip the template had is
    cleared, its samples are pointed at the template folder, and with a plan the LTC, video,
    trigger and pad tracks get this service's clips. The video and trigger tracks become Settings' lists.
    `made_tracks`: the ids of tracks the template didn't have (rig.add_production)."""
    from . import production as prod
    out = {}
    spans = spans if spans is not None else {}
    clip_id = [10000]

    def next_id():
        clip_id[0] += 1
        return clip_id[0]
    missing: List[str] = []
    tdir = plan.template_dir if plan else None
    segs = layout.segments
    pairs = [(sg.item.id, sg.item.title) for sg in segs if sg.kind == "item"]
    cdid = plan.countdown_id(pairs) if plan else prod.countdown_id("", pairs)
    countdown = next((sg for sg in segs if sg.kind == "item" and str(sg.item.id) == cdid), None)
    opening = prod.opening_info(plan, segs) if plan else None
    songs = [sg for sg in segs if sg.song]

    def clean(t) -> str:
        body = t.body(xml)
        if t.kind != "GroupTrack":
            body = si._clear_arranger_clips(body)
        return prod.relink_samples(body, tdir, out_dir, missing) if tdir else body

    def with_clips(body: str, clips: List[str]) -> str:
        return si._insert_arranger_clips(body, "\n".join(clips)) if clips else body

    # LTC: from the countdown (or the first song), restarting an hour later at each song
    ltc_clips: List[str] = []
    L = (plan.ltc or {}) if plan else {}
    if plan and songs and L.get("file"):
        # your own LTC file: played as it is from the countdown (one timecode, no restarts)
        f = Path(plan.config) / prod.FOLDER / L["file"]
        a = countdown.start if countdown and countdown.start < songs[0].start else songs[0].start
        b = songs[-1].song.audio_end
        have = prod.media_seconds(f)
        if not have:
            notes.append(Note(f"LTC: can't read {L['file']} in Config/{prod.FOLDER}, so there's no LTC.", "ltc-file", span=(a, b),
                              line=f"Bridgework can't read {L['file']}."))
        else:
            secs = layout.seconds(a, b)
            if have < secs:
                stop = a + _beats_for(layout, a, have)
                notes.append(Note(f"LTC: {L['file']} is {have / 60:.0f} min, shorter than the service ({secs / 60:.0f} min).",
                                  "ltc-short", span=(stop, b),
                                  line=f"{L['file']} is {have / 60:.0f} min. The service is {secs / 60:.0f}."))
                b = stop
                secs = have
            ltc_clips.append(prod.plain_clip(f, prod.file_location(f, out_dir), next_id(), a, b, secs, Path(L["file"]).stem))
            spans["ltc"] = [(a, b)]
    elif plan and songs:
        fps = L.get("fps") if L.get("fps") in prod.FPS else prod.DEFAULT_FPS
        try:
            hour = int(str(L.get("start") or "01").split(":")[0])
        except ValueError:
            hour = 1
        end = songs[-1].song.audio_end
        if plan.no_countdown:
            hour += 1                   # the 01 hour is the countdown's (Resolume plays it there): skip it
        starts = ([countdown.start] if countdown and countdown.start < songs[0].start else [])
        starts += [sg.start for sg in songs] if L.get("restart", True) is not False else []
        if not starts:
            starts = [songs[0].start]
        starts = sorted(set(starts))
        for i, a in enumerate(starts):
            b = starts[i + 1] if i + 1 < len(starts) else end
            if b <= a:
                continue
            secs = layout.seconds(a, b)
            f = prod.ltc_file(plan.config, (hour + i) % 24, fps, secs)
            ltc_clips.append(prod.plain_clip(f, prod.file_location(f, out_dir), next_id(), a, b, secs,
                                             f"LTC {(hour + i) % 24:02d}:00:00:00"))
            spans.setdefault("ltc", []).append((a, b))

    # trigger enables: the tone plays while each song plays, except in sections switched off
    song_spans = []                     # (segment, start, end, [(section key, start, end)])
    for k, sg in enumerate(songs):
        a, b = sg.start, sg.song.audio_end
        if k + 1 < len(songs):
            b = min(b, songs[k + 1].start)
        ps = sg.song
        keys = prod.section_keys([p.name for p in ps.placements])
        song_spans.append((sg, a, b, [(key, ps.start + p.dst_start, ps.start + p.dst_end)
                                      for key, p in zip(keys, ps.placements)]))

    def tone_clips(trig: dict) -> List[str]:
        off = (plan.trigger_off or {}).get(trig["name"]) or {}
        regions = [r for sg, a, b, secs in song_spans for r in prod.tone_regions(a, b, secs, off.get(sg.item.id) or [])]
        if not regions:
            return []
        if trig.get("file"):
            f = Path(plan.config) / prod.FOLDER / trig["file"]
            have = prod.media_seconds(f)
            if not have:
                notes.append(Note(f"{trig['name']}: can't read {trig['file']} in Config/{prod.FOLDER}, so it has no tone.", "gate-file",
                                  span=(regions[0][0], regions[-1][1])))
                return []
        else:
            f = prod.tone_file(plan.config, max(layout.seconds(a, b) for a, b in regions))
            have = None
        loc, clips = prod.file_location(f, out_dir), []
        for a, b in regions:
            secs = layout.seconds(a, b)
            if have is not None and have < secs:
                stop = a + _beats_for(layout, a, have)
                notes.append(Note(f"{trig['name']}: {trig['file']} is shorter than a stretch it has to cover; it stops early there.",
                                  "gate-short", span=(stop, b)))
                b, secs = stop, have
            clips.append(prod.plain_clip(f, loc, next_id(), a, b, secs, "Gate open"))
            spans.setdefault("gates", []).append((a, b))
        return clips

    # pads: one held note each
    from . import rig
    pads = [t.name for t in kept if prod.is_pad(t, by_id)]
    pad_clips: dict = {}
    item_clips: dict = {}               # the pads on items and songs, when the transitions' are turned on their own
    turn = getattr(plan, "pads_db", 0) if plan else 0
    for p in pad_spans(layout, plan, pads, opening, notes) if plan and pads else []:
        (pad_clips if p.between or not turn else item_clips).setdefault(p.track, []).append(prod.pad_clip(p.start, p.end, p.note, p.key, next_id()))
        spans.setdefault("pads", []).append((p.start, p.end))

    def copier(have, what: str, kind: str):
        """Makes each track of a Settings list: a copy of the template's track of that name (its volume, color and effects
        come along), else of its first one, with the list's own output and volume."""
        models = dict(reversed(list(zip(prod.dedupe([t.name for t in have]), have))))

        def copy(v: dict) -> str:
            t = models.get(v["name"]) or have[0]
            body = si._set_name(si._set_track_id(ids.renumber(clean(t)), ids.track()), v["name"])
            return settle(body, v, kind, t.id, what)
        return copy

    def settle(body: str, v: dict, kind: str, tid: int, item="") -> str:
        """A track's output and volume, as Settings has them."""
        if v.get("out"):
            try:
                body = prod.set_output(body, v["out"])
            except ValueError as e:
                notes.append(Note(f"{v['name']}: {e}", kind, item))
        elif tid in made_tracks:
            notes.append(Note(f"{v['name']} has no output: pick one in Settings > Production tracks", kind, item))
        return si.set_mixer(body, on=_is_on(body), db=v["db"]) if v.get("db") is not None else body

    # video tracks: Settings' list
    vids = [t for t in kept if prod.is_video(t)]
    if plan and vids:
        copy = copier(vids, countdown.item.id if countdown else "", "video-output")
        made = []
        for v in plan.videos:
            body = copy(v)
            clips = []
            if v.get("file"):
                f = Path(plan.config) / prod.VIDEOS / v["file"]
                secs = prod.media_seconds(f)
                if not countdown:
                    notes.append(Note(f"{v['name']}: this plan has no countdown item (pick one in the service), so {v['file']} wasn't placed.",
                                      "video-no-countdown", segs[0].item.id if segs else "",
                                      line=f"This plan has no countdown for {v['file']}. Click the item that is one and pick it."))
                elif not secs:
                    notes.append(Note(f"{v['name']}: can't read the length of {v['file']}, so it wasn't placed.", "video-file",
                                      countdown.item.id, line=f"Bridgework can't read {v['file']}."))
                else:
                    a = countdown.start
                    bpm = next((bp for tt, bp in reversed(layout.tempo) if tt <= a), layout.tempo[0][1] if layout.tempo else 120)
                    fl = next((x for x in (opening or {}).get("files", []) if x["track"] == v["name"]), None)
                    if fl and fl["pitch"] and not fl["key"]:
                        notes.append(Note(f"{v['name']}: couldn't tell the key of {v['file']} (put it in the name, like "
                                          f"\"Countdown - D.wav\", or set it in the countdown's inspector), so it isn't matched "
                                          f"and the pad overlaps as if the keys agreed.", "video-key", countdown.item.id,
                                          line=f"{v['file']} might clash with the first song. Set its key in the countdown."))
                    steps = fl["applied"] if fl else 0
                    # off unless asked for on that video (the video usually fades itself): where the pad
                    # comes in under its tail it fades out over it
                    fade = 0.0
                    if opening and v.get("fade"):
                        tr = (plan.transitions or {}).get(opening["key"]) or {}
                        pd = tr.get("pad") if "pad" in tr else opening["pad"]
                        if pd:              # the pad comes in at (or near) the zero point, under the file's tail
                            fade = min(secs, (a + secs * bpm / 60 - (countdown.end + float(pd.get("in") or 0) * BAR)) * 60 / bpm)
                    if steps:
                        c = prod.pitched_clip(f, prod.file_location(f, out_dir), next_id(), a, bpm, secs,
                                              Path(v["file"]).stem, steps)
                        clips.append(prod.fade_out(c, fade * bpm / 60) if fade > 0 else c)
                        notes.append(Note(f"{v['name']}: {v['file']} is in {fl['key']} ({fl['source']}); moved {steps:+d} to "
                                          f"{opening['song_key']} to match the first song.", "info", countdown.item.id))
                    else:
                        c = prod.plain_clip(f, prod.file_location(f, out_dir), next_id(), a, a + secs * bpm / 60, secs,
                                            Path(v["file"]).stem)
                        clips.append(prod.fade_out(c, fade) if fade > 0 else c)
                    spans.setdefault("video", []).append((a, a + secs * bpm / 60))
            made.append(with_clips(body, clips))
        out[vids[0].id] = "\n\t\t\t".join(made) if made else ""
        for t in vids[1:]:
            out[t.id] = ""

    # trigger enables: Settings' list
    trigs = [t for t in kept if prod.is_trigger(t, by_id)]
    if plan and trigs:
        copy = copier(trigs, "", "gate-output")
        made = []
        for trig in plan.triggers:
            made.append(with_clips(copy(trig), tone_clips(trig) if songs else []))
        out[trigs[0].id] = "\n\t\t\t".join(made)
        for t in trigs[1:]:
            out[t.id] = ""

    for t in kept:
        if t.id in out:
            continue
        body = clean(t)
        if prod.is_ltc(t):
            body = settle(body, dict(L, name="LTC"), "ltc-output", t.id)
            if L.get("name"):
                body = si._set_name(body, L["name"])
            body = with_clips(body, ltc_clips)
        elif t.name in pad_clips:
            own = body
            db = rig.level_of(body) if turn else None
            if db is not None:
                body = si.set_mixer(body, on=_is_on(body), db=db + turn)
            body = with_clips(body, pad_clips[t.name])
            if t.name in item_clips:    # these stay at the template's level, so they play on a copy of the track
                body += "\n\t\t\t" + with_clips(si._set_name(si._set_track_id(ids.renumber(own), ids.track()), f"{t.name} (items)"),
                                               item_clips[t.name])
        elif t.name in item_clips:
            body = with_clips(body, item_clips[t.name])
        out[t.id] = body
    while True:                         # Live won't open a set with an empty group, like the gates' when Settings has none
        empty = [t.id for t in kept if t.kind == "GroupTrack" and out[t.id] and not any(c.group == t.id and out[c.id] for c in kept)]
        if not empty:
            break
        out.update(dict.fromkeys(empty, ""))
    if missing:
        notes.append(Note(f"{len(missing)} sample{'s' if len(missing) != 1 else ''} the template's instruments use "
                          f"{'aren' if len(missing) != 1 else 'isn'}'t in {tdir} (e.g. {missing[0]}), so "
                          f"{'they' if len(missing) != 1 else 'it'} won't load in the service set. Open Template.als in Live "
                          "and use File > Collect All and Save.", "samples",
                          line="Open Template.als in Live and use File > Collect All and Save, then build again."))
    return out


def _is_on(body: str) -> bool:
    m = re.search(r'<Speaker>\s*<LomId Value="0" />\s*<Manual Value="([^"]*)"', body)
    return not m or m.group(1) != "false"


def _devices_used(layout: Layout, plan) -> List[dict]:
    """The MIDI cue devices that have something to send in this service."""
    from . import cues
    used = {f["cue"]["device"] for f in cues.fires(cue_parts(layout, plan), cue_devices(layout, plan)) if not f["why"] and not f.get("off")}
    return [d for d in plan.cue_devices if d["id"] in used]


def file_name(date: str, service_type: str, title: str) -> str:
    name = " ".join(x for x in (date, service_type) if x)
    if title:
        name += f" - {title}"
    return re.sub(r'[\\/:*?"<>|]+', "-", name).strip()
