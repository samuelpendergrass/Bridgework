"""Tools > Write sections: AbleSet sections from a set's Guide track.

- Which Guide: a set can hold several tracks called Guide (one per song, a second language, a spare one that's
  off). `read` lists them all with their groups and `best` picks: the ones that play, one per stretch of the set.
- A Guide cut into clips named by section ("V1", "CHORUS") is read from the names: no listening.
- A Guide that isn't cut is listened to. Each thing said is compared with the cues in Config/Guide (the same
  recordings MultiTracks' guides are made of), as `rebuild` compares stems: small mono copies, sample by sample. What
  isn't one of them is still found and can be heard, for the person to name; nothing is guessed.
- A section starts on the downbeat after the bar its cue is called in (`lead` bars, 1 unless picked otherwise).

`write` puts what the person kept on the Sections track under each Guide (`homes`; made if there isn't one there), in a
new copy. A Sections track anywhere else in the set is left as it is.
"""
from __future__ import annotations

import bisect
import gzip
import math
import re
import xml.etree.ElementTree as ET
from array import array
from dataclasses import dataclass, field, replace
from itertools import accumulate
from operator import mul
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

from . import als, arrange, made, rebuild, setaudio
from . import song_import as si

GUIDE = re.compile(r"guide|gu[ií]a|\bcues?\b", re.I)
SPARE = re.compile(r"spanish|espa[ñn]ol|\bes\b|gu[ií]a|vocal|old|backup|copy|alt", re.I)     # picked after a plain "Guide"
NOT_BAND = re.compile(r"guide|gu[ií]a|click|\bcues?\b|pad|ltc|timecode|video|bumper|countdown|drone|voice ?over|reference", re.I)
WORDS = {"intro", "verse", "chorus", "pre chorus", "post chorus", "bridge", "tag", "vamp", "interlude", "instrumental", "inst",
         "turnaround", "refrain", "ending", "end", "outro", "breakdown", "break", "build", "channel", "solo", "rap",
         "hook", "coda", "exhortation", "spontaneous", "worship", "worship freely", "link", "hits", "acapella", "big ending",
         "transition", "drop", "reprise", "ad lib", "prayer", "altar"}
LONG = 64.0                # beats: an unnamed clip this long in a cut Guide is a song that wasn't cut, so it's listened to
EPS = 1e-3
RATE = 2400                # samples a second of the small copies: more than `rebuild` needs, a voice has less low end
SAME = 0.85                # how alike a phrase has to be to a cue to be that recording


# --- names -----------------------------------------------------------------------------------------------

def _base(label: str) -> str:
    return re.sub(r" \d+$", "", arrange.normalize(label))


def is_word(label: str) -> bool:
    """A name that plainly is a section's, numbered or not: "V1", "CHORUS 2", "Bridge (2)"."""
    b = _base(re.sub(r"[+x]?\d+x?\b", lambda m: " " + re.sub(r"\D", "", m.group(0)), label))
    return b in WORDS or _base(b) in WORDS


def spell(label: str) -> str:
    """Short names written out, capitals brought down; any other name as it is."""
    label = re.sub(r"\s+", " ", label).strip()
    first = re.match(r"[a-z]+", label.lower())
    if first and first.group(0) in arrange.ALIASES and first.group(0) not in ("outro", "end"):
        return arrange.pretty(label)
    if first and re.fullmatch(r"(?:pre[- ]?ch(?:orus)?)[ \d]*", label.lower()):
        return arrange.pretty(label)
    return label.title() if label.isupper() and len(label) > 1 else label


# --- bars and tempo --------------------------------------------------------------------------------------

def _lane(master, tag: str, event: str) -> List[Tuple[float, float]]:
    """A main-track setting's automation (beat, value), the value before the first event at beat 0."""
    target = master.find(f".//{tag}/AutomationTarget") if master is not None else None
    if target is None:
        return []
    for env in master.iter("AutomationEnvelope"):
        p = env.find("EnvelopeTarget/PointeeId")
        if p is not None and p.get("Value") == target.get("Id"):
            return [(max(0.0, float(e.get("Time"))), float(e.get("Value"))) for e in env.iter(event)]
    return []


class Bars:
    """The set's bars: [(from beat, a bar in beats, that bar's number)], a new one at each time signature change."""

    def __init__(self, root):
        m = setaudio._master(root)
        size = lambda v: (int(v) % 99 + 1) * 4 / 2 ** (int(v) // 99)
        steps = {0.0: setaudio._bar(root)}
        steps.update({t: size(v) for t, v in _lane(m, "TimeSignature", "EnumEvent")})
        self.rows: List[Tuple[float, float, int]] = []
        for t, bar in sorted(steps.items()):
            if self.rows:
                a, b, n = self.rows[-1]
                if b == bar:
                    continue
                self.rows.append((t, bar, n + math.ceil((t - a) / b - EPS)))
            else:
                self.rows.append((t, bar, 1))

    def _at(self, beat: float):
        return self.rows[max(0, bisect.bisect_right([r[0] for r in self.rows], beat + EPS) - 1)]

    def length(self, beat: float) -> float:
        return self._at(beat)[1]

    def start(self, beat: float) -> float:
        """The downbeat of the bar `beat` is in."""
        a, bar, _ = self._at(beat)
        return a + math.floor((beat - a) / bar + EPS) * bar

    def later(self, beat: float, bars: int) -> float:
        for _ in range(bars):
            beat += self.length(beat)
        return beat


class Tempo:
    """Beats and seconds from the set's tempo, which only an unwarped clip needs."""

    def __init__(self, root):
        ev = _lane(setaudio._master(root), "Tempo", "FloatEvent")
        self.ev = ev or [(0.0, setaudio._tempo(root))]

    def after(self, beat: float, secs: float) -> float:
        """The beat `secs` after `beat`."""
        while True:
            k = bisect.bisect_right([e[0] for e in self.ev], beat) - 1
            (b0, v0) = self.ev[max(0, k)]
            nxt = self.ev[k + 1] if k + 1 < len(self.ev) else None
            slope = (nxt[1] - v0) / (nxt[0] - b0) if nxt and nxt[0] > b0 and k >= 0 else 0.0
            v = v0 + slope * (beat - b0)
            if nxt:
                n = nxt[0] - beat
                v1 = v + slope * n
                takes = 60 * n / v if abs(v1 - v) < 1e-9 else 60 * n * math.log(v1 / v) / (v1 - v)
                if secs > takes:
                    beat, secs = nxt[0], secs - takes
                    continue
            return beat + (v * secs / 60 if abs(slope) < 1e-12 else v / slope * (math.exp(slope * secs / 60) - 1))


# --- the set ---------------------------------------------------------------------------------------------

@dataclass
class Clip:
    time: float
    end: float
    label: str                     # the section its name says, "" for none
    path: Optional[Path]
    loop: float                    # where in the audio it starts: beats when warped, else seconds
    warp: List[Tuple[float, float]] = field(default_factory=list)       # (beat, seconds); empty when it isn't warped

    def second(self, beat: float) -> float:
        """Seconds into the audio at a beat of the audio's own (a warped clip)."""
        return _between(beat, self.warp)

    def first(self) -> float:
        return self.second(self.loop) if self.warp else self.loop


@dataclass
class Track:
    id: str
    name: str
    group: str
    on: bool
    clips: List[Clip]

    @property
    def named(self) -> int:
        return sum(1 for c in self.clips if c.label)


@dataclass
class LiveSet:
    path: Path
    tracks: List[Track]                        # every audio track with clips
    bars: Bars
    tempo: Tempo

    def guides(self) -> List[Track]:
        return [t for t in self.tracks if GUIDE.search(t.name)]


def _between(x: float, pts) -> float:
    """`x` on the line through points [(x, y)], carried on past both ends."""
    k = min(max(1, bisect.bisect_right([p[0] for p in pts], x)), len(pts) - 1)
    (a, b), (c, d) = pts[k - 1], pts[k]
    return b + (x - a) * (d - b) / (c - a)


def _find(set_dir: Path, rel: str, absolute: str) -> Optional[Path]:
    for p in ([set_dir / rel, set_dir.parent / rel] if rel else []) + ([Path(absolute)] if absolute else []):
        try:
            if p.is_file():
                return p
        except OSError:
            pass
    return None


def _label(name: str, track: str, file: str) -> str:
    """The section a clip's name says. A clip still called after its track or file says none, unless that name is a
    section's itself: a cue dropped in by hand ("English Female - Verse 1") or consolidated audio."""
    name = setaudio.clean_label(name)
    cue = name.split(" - ")[-1].strip()
    for x in (name, cue):
        if is_word(x) or setaudio._is_count_in(x):
            return "Count In" if setaudio._is_count_in(x) else spell(x)
    stem = Path(file).stem.lower()
    if not name or name.lower() in (track.lower(), stem) or GUIDE.search(name) or re.match(r"english|spanish", name, re.I) \
            or re.fullmatch(r"[\d\W]+", name):
        return ""
    return spell(name)


def read(path: Path) -> LiveSet:
    path = Path(path)
    try:
        root = ET.fromstring(gzip.open(path).read())
    except (OSError, EOFError, ET.ParseError) as e:
        raise ValueError(f"{path.name} couldn't be read ({e})")
    groups, out = {}, []
    for t in root.find("LiveSet/Tracks"):
        name = (setaudio._v(t.find("Name"), "EffectiveName", "") or "").strip()
        on = setaudio._v(t, "DeviceChain/Mixer/Speaker/Manual", "true") != "false"
        parent = groups.get(setaudio._v(t, "TrackGroupId", "-1"))
        on = on and (parent is None or parent[1])              # a track in a group that's off doesn't play
        if t.tag == "GroupTrack":
            groups[t.get("Id")] = (name, on)
        if t.tag != "AudioTrack":
            continue
        clips = []
        for c in t.findall("DeviceChain/MainSequencer/Sample/ArrangerAutomation/Events/AudioClip"):
            if setaudio._v(c, "Disabled", "false") == "true":
                continue
            rel, absolute = setaudio._file_ref(c)
            warp = sorted({float(w.get("BeatTime")): float(w.get("SecTime")) for w in c.iter("WarpMarker")}.items())
            warped = setaudio._v(c, "IsWarped", "true") == "true" and len(warp) > 1
            clips.append(Clip(float(c.get("Time")), setaudio._f(c, "CurrentEnd"),
                              _label(setaudio._v(c, "Name", "") or "", name, rel or absolute) if GUIDE.search(name) else "",
                              _find(path.parent, rel, absolute), setaudio._f(c, "Loop/LoopStart"), warp if warped else []))
        clips = sorted((c for c in clips if c.end - c.time > EPS), key=lambda c: c.time)
        if clips:
            out.append(Track(t.get("Id"), name, parent[0] if parent else "", on, clips))
    return LiveSet(path, out, Bars(root), Tempo(root))


def _overlap(a: Track, b: Track) -> float:
    return sum(max(0.0, min(x.end, y.end) - max(x.time, y.time)) for x in a.clips for y in b.clips)


def best(guides: Sequence[Track]) -> List[str]:
    """The Guides to read unless someone picks others: what plays first, then a plain "Guide", then one that's cut
    into named clips; and each other one only where none picked before it plays (a Guide per song)."""
    order = sorted(guides, key=lambda t: (not t.on, bool(SPARE.search(t.name)), not re.search(r"guide", t.name, re.I), t.named < 2,
                                          -sum(c.end - c.time for c in t.clips)))
    picked: List[Track] = []
    for t in order:
        if picked and (not t.on or SPARE.search(t.name)):
            continue                                          # only when there's nothing better
        if all(_overlap(t, p) < 16 for p in picked):
            picked.append(t)
    return [t.id for t in guides if t in picked]


# --- listening -------------------------------------------------------------------------------------------

@dataclass
class Cue:
    name: str
    low: array                     # from where it starts to be heard


_LOWS: Dict[tuple, array] = {}


def _low(path: Path) -> array:
    """The small copy of a recording, kept while the file doesn't change."""
    st = path.stat()
    key = (str(path), st.st_size, st.st_mtime_ns)
    if key not in _LOWS:
        if len(_LOWS) > 400:
            _LOWS.clear()
        x = rebuild.Recording(path).low(rate=RATE * 2)
        for _ in range(2):             # only what this rate can hold, or the same word looks different a hair later
            acc = list(accumulate(x, initial=0.0))
            x = array("f", [(b - a) / 4 for a, b in zip(acc, acc[4:])])
        _LOWS[key] = x[::2]
    return _LOWS[key]


FRAME = RATE // 100        # a hundredth of a second


def _loudness(low: array) -> List[float]:
    return [(sum(map(mul, x, x)) / FRAME) ** 0.5 for x in (low[i:i + FRAME] for i in range(0, len(low) - FRAME + 1, FRAME))]


def _attack(low: array, at: int) -> int:
    """The first sample from `at` that's a tenth as loud as the start of what's said there gets."""
    x = low[at:at + RATE * 3 // 10]
    top = max(map(abs, x), default=0.0) / 10
    return at + next((i for i, v in enumerate(x) if abs(v) >= top), 0)


def phrases(low: array) -> List[int]:
    """Where something starts to be said after a moment of quiet (samples into the small copy)."""
    env = _loudness(low)
    loud = sorted(v for v in env if v > rebuild.QUIET)
    if not loud:
        return []
    floor = max(rebuild.QUIET, loud[int(len(loud) * 0.95)] * 0.06)
    out, quiet = [], 5
    for i, v in enumerate(env):
        if v < floor:
            quiet += 1
        else:
            if quiet >= 5:
                out.append(_attack(low, max(0, i - 1) * FRAME))
            quiet = 0
    return out


def cues(config: Path) -> List[Cue]:
    """Every voice's cues in Config/Guide, as small copies cut to what's said."""
    base, out = Path(config) / made.GUIDE, []
    for voice in sorted(p.name for p in base.iterdir() if p.is_dir()) if base.is_dir() else []:
        for f in made.cue_library(config, voice).values():
            try:
                low = _low(f)
            except (OSError, ValueError, EOFError):
                continue
            starts = phrases(low)
            if not starts:
                continue
            env = _loudness(low)
            floor = max(env) * 0.06
            end = max(i for i, v in enumerate(env) if v >= floor) + 1
            clip = low[starts[0]:min(end * FRAME, starts[0] + RATE * 3 // 2)]
            if len(clip) >= RATE // 10:
                out.append(Cue(f.stem.split(" - ")[-1].strip(), clip))
    return out


def _like(low: array, at: int, cue: array, slack: int = RATE // 100, step: int = 1) -> float:
    """How alike what's said at `at` and a cue are (1 = the same recording), the two slid to where they fit best."""
    n = len(cue)
    return max((rebuild._alike(x, cue)[0] for d in range(-slack, slack + 1, step) if at + d >= 0
                for x in (low[at + d:at + d + n],) if len(x) == n), default=0.0)


def recognize(low: array, at: int, lib: Sequence[Cue]) -> Optional[Cue]:
    """The cue that's said at `at`, or None. The start narrows it down; the whole cue decides."""
    short = RATE // 5
    few = sorted(lib, key=lambda c: -_like(low, at, c.low[:short], step=2))[:6]
    got = [(s, c) for c in few for s in (_like(low, at, c.low),) if s >= SAME]
    if not got:
        return None
    top = max(s for s, _ in got)
    return max((c for s, c in got if s >= top - 0.08), key=lambda c: len(c.low))        # "Verse 1", not its "Verse"


@dataclass
class Heard:
    beat: float                    # where in the set it's said
    name: str                      # the cue, "" when it isn't one of them
    path: Path
    second: float
    like: int = -1                 # the same number: the same thing said again


def listen(s: LiveSet, clip: Clip, lib: Sequence[Cue], unknown: List[array]) -> List[Heard]:
    """What the Guide says while `clip` plays. `unknown`: what was said before that isn't a cue, to number repeats."""
    low = _low(clip.path)
    back = [(b, a) for a, b in clip.warp]
    out: List[Heard] = []
    begin, done = clip.first(), -1
    for at in phrases(low):
        sec = at / RATE
        if sec < begin - 0.02 or at < done:
            continue
        beat = clip.time + _between(sec, back) - clip.loop if clip.warp else s.tempo.after(clip.time, max(0.0, sec - begin))
        if beat >= clip.end - EPS:
            break
        cue = recognize(low, at, lib)
        h = Heard(beat, cue.name if cue else "", clip.path, sec)
        if cue:
            done = at + len(cue.low) - RATE // 20
        else:
            piece = low[at:at + RATE * 4 // 10]
            h.like = next((i for i, x in enumerate(unknown) if _like(low, at, x) >= SAME), -1)
            if h.like < 0:
                h.like = len(unknown)
                unknown.append(piece)
        out.append(h)
    return out


# --- the sections ----------------------------------------------------------------------------------------

@dataclass
class Mark:
    time: float                    # the downbeat it starts on
    name: str
    on: bool = True
    how: str = "name"              # "name" a clip's, "heard" recognized, "hint" heard but no section, "ask" not recognized
    path: Optional[Path] = None
    second: float = 0.0
    like: int = -1
    track: str = ""                # the Guide it's from


def _spans(clips) -> List[List[float]]:
    out: List[List[float]] = []
    for a, b in sorted((c.time, c.end) for c in clips):
        if out and a <= out[-1][1] + EPS:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return out


def _tidy(beat: float) -> float:
    """Live keeps clip edges with a little float noise."""
    return round(beat * 64) / 64


def _song_starts(s: LiveSet, picked: Sequence[Track], listened: Sequence[Clip]) -> List[float]:
    """Where a song starts: a Guide clip with no band and no Guide just before it, or a Guide file listened to from its
    beginning after another one."""
    ids = {t.id for t in picked}
    busy = _spans([c for t in s.tracks if t.on and (t.id in ids or not NOT_BAND.search(t.name)) for c in t.clips])
    out = []
    for t in picked:
        for k, c in enumerate(t.clips):
            quiet = not any(a <= c.time - 0.5 < b for a, b in busy)
            fresh = c in listened and c.first() < 0.05 and (k == 0 or t.clips[k - 1].path != c.path)
            if quiet or fresh:
                out.append(_tidy(c.time))
    return sorted(set(out))


def find(s: LiveSet, picked: Sequence[str], lib: Sequence[Cue] = (), lead: int = 1, how: str = "auto") -> Tuple[List[Mark], List[str]]:
    """(the marks found, in order, what couldn't be read). `how`: "names", "listen", or "auto" (the names where the
    Guide is cut into named clips, listening where it isn't)."""
    tracks = [t for t in s.tracks if t.id in set(picked)]
    marks: List[Mark] = []
    problems: List[str] = []
    unknown: List[array] = []
    listened: List[Clip] = []
    for t in tracks:
        by_name = how == "names" or (how == "auto" and t.named >= 2)
        said: List[Tuple[Clip, List[Heard]]] = []
        for c in t.clips:
            if by_name and c.label:
                count = setaudio._is_count_in(c.label)
                marks.append(Mark(_tidy(c.time) if count else s.bars.later(_tidy(c.time), lead), c.label, path=c.path, second=c.first(), track=t.id))
            elif how != "names" and (not by_name or c.end - c.time >= LONG):
                if c.path is None:
                    problems.append("Some of the Guide's audio wasn't found, so it couldn't be listened to.")
                    continue
                try:
                    said.append((c, listen(s, c, lib, unknown)))
                    listened.append(c)
                except (OSError, ValueError, EOFError) as e:
                    problems.append(f"Couldn't listen to {c.path.name}: {e}")
        for c, heard in said:
            marks += [replace(m, track=t.id) for m in _place(s, c, heard, lead)]
    marks.sort(key=lambda m: (m.time, m.how == "ask", m.how == "hint"))
    kept: List[Mark] = []
    for m in marks:                                 # two things for one downbeat: the section wins
        if not (kept and abs(kept[-1].time - m.time) < EPS and (m.how in ("ask", "hint") or m.name == kept[-1].name)):
            kept.append(m)
    for at in _song_starts(s, tracks, listened):
        nxt = next((m for m in kept if m.time >= at - EPS and m.on), None)
        if nxt and nxt.time > at + EPS and not setaudio._is_count_in(nxt.name) and not any(at - EPS <= m.time < nxt.time and m.on for m in kept):
            kept.append(Mark(at, "Count In", track=nxt.track))
    return sorted(kept, key=lambda m: m.time), list(dict.fromkeys(problems))


def _place(s: LiveSet, c: Clip, heard: List[Heard], lead: int) -> List[Mark]:
    """Marks for what was heard in one clip. The bars are the set's, or counted from the start of the audio when the
    cues sit better on those (a song that doesn't start on one of the set's downbeats)."""
    if not heard:
        return []
    zero = c.time - (c.loop if c.warp else 0.0)
    sure = [h for h in heard if h.name and not h.name.isdigit()] or heard
    bar = s.bars.length(c.time)
    early = 0.5                                       # beats: a cue can start a little before its bar

    def off(shift: float) -> float:
        return sum(abs((h.beat - shift + bar / 2) % bar - bar / 2) for h in sure) / len(sure)

    shift = (zero - s.bars.start(c.time)) % bar
    shift = 0.0 if shift < EPS or bar - shift < EPS or c.warp == [] and c.loop > EPS or \
        off(s.bars.start(c.time) + shift) > off(s.bars.start(c.time)) - 0.5 else shift
    out = []
    for h in heard:
        if h.name.isdigit():
            continue
        down = s.bars.start(h.beat + early - shift) + shift
        at = _tidy(s.bars.later(down, lead))
        if h.name:
            word = is_word(h.name)
            out.append(Mark(at, spell(h.name), word, "heard" if word else "hint", h.path, h.second))
        elif h.beat - down < 1.0:                     # the counts after it ("2, 3, 4") aren't asked about
            out.append(Mark(at, "", False, "ask", h.path, h.second, h.like))
    return out


# --- writing ---------------------------------------------------------------------------------------------

FLAGS = re.compile(r"\s\+[A-Z]+\b")


def default_out(path: Path) -> Path:
    return Path(path).with_name(Path(path).stem + " + sections.als")


def sections_track(xml: str) -> Optional[als.TrackSpan]:
    return next((t for t in als.tracks(xml) if _is_sections(t)), None)


def _is_sections(t: als.TrackSpan) -> bool:
    return t.kind == "MidiTrack" and t.name.strip().lower() == "sections"


def _id(xml: str, t: als.TrackSpan) -> str:
    return re.match(r'<\w+ Id="(\d+)"', xml[t.start:t.start + 60]).group(1)


def _group(xml: str, t: als.TrackSpan) -> str:
    found = re.search(r'<TrackGroupId Value="(-?\d+)"', t.body(xml))
    return found.group(1) if found else "-1"


def homes(xml: str, guides: Sequence[str]) -> List[Tuple[List[str], str, Optional[als.TrackSpan]]]:
    """Where each Guide's sections go: [(the Guides that share it, the one it's under, the Sections track there or
    None)]. Under a Guide means next below it in its group, past any other Guide or Click."""
    spans, out = list(als.tracks(xml)), []
    k = 0
    while k < len(spans):
        if not (spans[k].kind == "AudioTrack" and _id(xml, spans[k]) in guides):
            k += 1
            continue
        group, n, mine = _group(xml, spans[k]), k, []
        while n < len(spans) and spans[n].kind == "AudioTrack" and _group(xml, spans[n]) == group and \
                (_id(xml, spans[n]) in guides or GUIDE.search(spans[n].name) or re.search("click", spans[n].name, re.I)):
            if _id(xml, spans[n]) in guides:
                mine.append(_id(xml, spans[n]))
            n += 1
        there = spans[n] if n < len(spans) and _is_sections(spans[n]) and _group(xml, spans[n]) == group else None
        out.append((mine, mine[-1], there))
        k = n
    return out


def _clips_there(body: str) -> List[Tuple[float, float, str]]:
    """(start, end, name) of the clips already on a Sections track."""
    try:
        return [(float(c.get("Time")), setaudio._f(c, "CurrentEnd"), setaudio._v(c, "Name", "") or "")
                for c in ET.fromstring(body).iter("MidiClip")]
    except ET.ParseError:
        return []


def _ends(s: LiveSet, rows: List[Tuple[float, str]], stops: Sequence[float]) -> List[Tuple[float, float, str]]:
    """Each section runs to the next one, or to where the music stops, or to a pause."""
    busy = _spans([c for t in s.tracks if t.on and (GUIDE.search(t.name) or not NOT_BAND.search(t.name)) for c in t.clips])
    out = []
    for k, (a, name) in enumerate(rows):
        b = next((z for y, z in busy if y <= a + EPS < z), a)
        b = max(b, a + s.bars.length(a))
        for stop in [r[0] for r in rows[k + 1:k + 2]] + [x for x in stops if x > a + EPS]:
            b = min(b, stop)
        out.append((a, b, name))
    return out


def _fit_sends(body: str, want: int, ids) -> str:
    """A track from another set gets one send for each of this set's returns."""
    have = len(si._SEND.findall(body))
    body = si._SEND.sub(lambda m: "" if int(m.group(1)) >= want else m.group(0), body)
    last = list(si._SEND.finditer(body))
    if have < want and last:
        more = "".join(re.sub(r'(<TrackSendHolder Id=")\d+', rf"\g<1>{k}", ids.renumber(last[-1].group(0)), count=1)
                       for k in range(have, want))
        body = body[:last[-1].end()] + more + body[last[-1].end():]
    return body


def _new_track(xml: str, template: Optional[Path], guide: str) -> str:
    """The set with an empty Sections track right under a Guide, in its group: made from one of its own plain MIDI tracks, else the template's Sections."""
    plain = [t for t in als.tracks(xml) if t.kind == "MidiTrack" and
             re.search(r"<Devices />|<Devices>\s*</Devices>", t.body(xml)) and "<AutomationEnvelope " not in t.body(xml)]
    plain.sort(key=lambda t: (not _is_sections(t), "lyric" not in t.name.lower()))
    ids = si._Ids(xml)
    if plain:
        body = ids.renumber(plain[0].body(xml))
        body = re.sub(r"(<ClipSlot>\s*)<Value>.*?</Value>(\s*</ClipSlot>)", r"\1<Value />\2", body, flags=re.S)
    else:
        other = als.read_als(template) if template and Path(template).is_file() else ""
        span = sections_track(other) if other and ("<MainTrack" in other) == ("<MainTrack" in xml) else None
        if span is None:
            raise ValueError("This set has no MIDI track to make a Sections track from. In Live, add an empty MIDI track called "
                             "Sections, save, and choose the set again.")
        body = _fit_sends(ids.renumber(span.body(other)), sum(1 for t in als.tracks(xml) if t.kind == "ReturnTrack"), ids)
    body = si._clear_arranger_clips(si._set_name(si._set_track_id(body, ids.track()), "Sections"))
    under = next(t for t in als.tracks(xml) if _id(xml, t) == guide)
    body = re.sub(r'<TrackGroupId Value="-?\d+" />', f'<TrackGroupId Value="{_group(xml, under)}" />', body, count=1)
    xml = xml[:under.end] + "\n\t\t\t" + body + xml[under.end:]
    return ids.finish(xml)


def write(path: Path, rows: Sequence[dict], guides: Sequence[str], template: Optional[Path] = None,
          out: Optional[Path] = None) -> Tuple[Path, int]:
    """A new copy of the set with these sections ([{"time", "name", "track": its Guide's id}]) on the Sections track under
    their Guide. Pauses already there stay, and so does a flag like +LOOP on a section that starts where one did.
    Returns (the copy, sections written)."""
    path, out = Path(path), Path(out or default_out(path))
    if out.resolve() == path.resolve():
        raise ValueError("The new copy can't replace the original set.")
    s = read(path)
    xml = si.use_template(als.read_als(path))
    places = homes(xml, guides)
    if not places:
        raise ValueError("Pick the Guide track.")
    where = {g: k for k, (mine, _, _) in enumerate(places) for g in mine}
    named = {round(float(r["time"]), 6): (re.sub(r"\s+", " ", str(r.get("name") or "")).strip(), where.get(str(r.get("track")), 0))
             for r in rows}
    want = sorted((t, n, k) for t, (n, k) in named.items() if n and t >= 0)
    if not want:
        raise ValueError("There are no sections to write.")
    there = [_clips_there(span.body(xml)) if span else [] for _, _, span in places]
    pauses = [[c for c in clips if "+PAUSE" in c[2]] for clips in there]
    stops = [c for p in pauses for c in p]
    want = [(t, n + "".join(f for a, _, old in there[k] if abs(a - t) < 0.01 and "+PAUSE" not in old
                            for f in FLAGS.findall(" " + old) if f.strip() not in n), k) for t, n, k in want
            if not any(a - EPS <= t < b - EPS for a, b, _ in stops)]
    ends = _ends(s, [(t, n) for t, n, _ in want], [p[0] for p in stops])
    for k, (_, guide, span) in enumerate(places):
        clips = sorted([e for e, w in zip(ends, want) if w[2] == k] + pauses[k])
        if not clips and span is None:
            continue
        if span is None:
            xml = _new_track(xml, template, guide)
        span = next(t for _, g, t in homes(xml, guides) if g == guide)
        body = si._clear_arranger_clips(span.body(xml))
        if clips:
            body = si._insert_arranger_clips(body, "\n".join(si._midi_clip(n, a, b, i) for i, (a, b, n) in enumerate(clips)))
        xml = xml[:span.start] + body + xml[span.end:]
    als.write_als(out, xml)
    return out, len(want)
