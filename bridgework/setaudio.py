"""A Live set as a song's audio.

Some arrangements can't be rebuilt from the MultiTracks download's sections: a set cut by hand with
hits on half beats, stems transposed partway, his own rendered (frozen or consolidated) audio. Those
play the set's own clips exactly as they were cut. This module reads such a set:

- every audio track that plays (not muted, not a reference recording) and its arrangement clips:
  file, position, where in the file it starts, warp markers, transposition, fades;
- where the song starts (the Guide's Count In clip, else its first section clip);
- the sections, from the Guide's clips named by section: each clip starts one bar before its section's
  downbeat (the Guide calls the section out a bar early), as in hand-built sets;
- the tempo, from the warped audio rather than the set's tempo box (someone can save a set at the wrong
  tempo; the clips' warp markers still say how fast their audio is);
- how far it's transposed against the download (most clips' transposition).

The set and its audio are only read, never changed.
"""
from __future__ import annotations

import gzip
import math
import os
import re
import statistics
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

REFERENCE = re.compile(r"^(mp3|song|reference|ref|reference mp3|original)\b", re.I)
FREEZE_TAG = re.compile(r"\s*\((freeze|consolidated?)\)\s*$", re.I)


@dataclass
class SetClip:
    time: float            # where it starts in the set (beats)
    end: float             # where it ends in the set (beats)
    start: float           # where in its audio it starts: clip beats when warped, seconds when not
    warped: bool
    warp: List[Tuple[float, float]]    # (clip beat, file seconds) when warped
    pitch: int = 0
    fade_in: float = 0.0   # beats when warped, seconds when not (as Live keeps them)
    fade_out: float = 0.0
    name: str = ""
    file: str = ""         # the audio, relative to the song folder ("" when it couldn't be found)
    gain: float = 0.0      # the clip's own gain (dB): Live turns a consolidated file up as far as it goes and the clip down to match


@dataclass
class SetTrack:
    name: str
    clips: List[SetClip]
    color: Optional[int] = None
    on: bool = True        # switched off in the set: built switched off too (kept, like a mix's muted track)
    db: float = 0.0        # its fader in the set: the arrangement's default level (the song's mixes go on top)


@dataclass
class SetAudio:
    path: Path                         # the .als
    set_bpm: float                     # what the set's tempo box says
    bpm: float                         # how fast its audio is (warp markers), else the set's tempo
    bar: float                         # a bar in quarter-note beats
    start: float                       # where the song starts in the set (beats)
    end: float                         # where its last clip ends (beats)
    sections: List[Tuple[str, float, float]]    # (label, start, end) from the song's start, on downbeats
    tracks: List[SetTrack]             # audio that plays (the Guide and Click included)
    pitch: int = 0                     # how far most of its audio is transposed (semitones)
    reference: Optional[SetTrack] = None   # the recording he played along to (a muted "Song"/"MP3" track)
    missing: List[str] = field(default_factory=list)   # audio files that couldn't be found
    notes: List[str] = field(default_factory=list)


def _v(e, tag: str, default=None):
    x = e.find(tag)
    return default if x is None or x.get("Value") is None else x.get("Value")


def _f(e, tag: str, default: float = 0.0) -> float:
    try:
        return float(_v(e, tag, default))
    except (TypeError, ValueError):
        return default


def _file_ref(clip) -> Tuple[str, str]:
    """(relative path, absolute path) of a clip's audio, as the set keeps them (Live 9+ and Live 8/10)."""
    fr = clip.find("SampleRef/FileRef")
    if fr is None:
        return "", ""
    rel = _v(fr, "RelativePath", "")
    if not rel:
        parts = [e.get("Dir") for e in fr.findall("RelativePath/RelativePathElement")]
        name = _v(fr, "Name", "")
        if name:
            rel = "/".join([p if p else ".." for p in parts] + [name])
    absolute = _v(fr, "Path", "")
    if not absolute:
        parts = [e.get("Dir") for e in fr.findall("SearchHint/PathHint/RelativePathElement")]
        name = _v(fr, "Name", "")
        if parts and name:
            absolute = "/" + "/".join(parts + [name])
    return rel or "", absolute or ""


def _locate(set_dir: Path, song_dir: Path, rel: str, absolute: str) -> Optional[Path]:
    """The clip's audio: relative to the set (how Live finds it in a moved project), else the full path,
    else a file of that name somewhere in the song folder (a project copied without its old drive)."""
    for cand in ([set_dir / rel] if rel else []) + ([Path(absolute)] if absolute else []):
        try:
            if cand.is_file():
                return cand
        except OSError:
            pass
    name = Path(rel or absolute).name
    if name:
        for p in song_dir.rglob(name):
            if p.is_file() and "Backup" not in p.parts:
                return p
    return None


def _master(root):
    ls = root.find("LiveSet")
    return ls.find("MainTrack") if ls.find("MainTrack") is not None else ls.find("MasterTrack")


def _tempo(root) -> float:
    m = _master(root)
    t = m.find(".//Tempo") if m is not None else None
    x = None
    if t is not None:
        x = t.find("Manual")
        if x is None:                        # Live 8: the tempo is its automation's first event
            x = t.find(".//FloatEvent")
    try:
        return float(x.get("Value")) if x is not None else 120.0
    except (TypeError, ValueError):
        return 120.0


def _bar(root) -> float:
    m = _master(root)
    x = m.find(".//TimeSignature/Manual") if m is not None else None
    if x is None:
        return 4.0
    v = int(x.get("Value"))
    num, den = v % 99 + 1, 2 ** (v // 99)
    return num * 4 / den


def audio_bpm(warp: List[Tuple[float, float]]) -> Optional[float]:
    """How fast a warped clip's audio is: beats per minute over its longest stretch between warp markers
    (a ritardando at the end, warped by hand, doesn't count)."""
    spans = [(b1 - b0, (b1 - b0) / (s1 - s0) * 60) for (b0, s0), (b1, s1) in zip(warp, warp[1:])
             if s1 > s0 and b1 > b0]
    return max(spans)[1] if spans else None


def audio_tempo(clips, fallback: float) -> float:
    """The tempo a set's audio plays at: the rate its warped clips play at, weighted by how long each plays
    (hundreds of short chopped clips with their own warp markers don't outvote the stems that run the
    whole song). The set's tempo box only when nothing is warped."""
    weight: Dict[float, float] = {}
    rates: Dict[float, List[float]] = {}
    for c in clips:
        r = audio_bpm(c.warp) if c.warped else None
        if not r:
            continue
        k = round(r, 1)
        weight[k] = weight.get(k, 0.0) + max(0.0, c.end - c.time)
        rates.setdefault(k, []).append(r)
    if not weight:
        return fallback
    best = max(weight, key=lambda k: (weight[k], -abs(k - fallback)))
    return round(statistics.median(rates[best]), 2)


def clean_label(name: str) -> str:
    return FREEZE_TAG.sub("", (name or "").strip()).strip()


def _is_count_in(label: str) -> bool:
    return bool(re.match(r"count", label, re.I))


def _gain_db(value, digits: int = 2) -> float:
    """A linear gain, as Live keeps faders and clip gains, in dB."""
    try:
        g = float(value)
    except (TypeError, ValueError):
        return 0.0
    return round(20 * math.log10(g), digits) if g > 0 else -60.0


def _db(t) -> float:
    """A track's fader in dB."""
    return _gain_db(_v(t, "DeviceChain/Mixer/Volume/Manual", "1"), 1)


def chosen_reference(song_dir: Path, path: Path) -> str:
    """The track picked on the Song tab as this set's reference (song.json "set_reference", by the set's
    path in the song folder), or "" to find it by name as usual."""
    from . import song_import as si
    try:
        rel = Path(path).resolve().relative_to(Path(song_dir).resolve()).as_posix()
    except (OSError, ValueError):
        return ""
    got = (si.load_settings(song_dir).get("set_reference") or {})
    v = got.get(rel) if isinstance(got, dict) else None
    return v.strip() if isinstance(v, str) else ""


def read(path: Path, song_dir: Path = None, bar: float = None, loose: bool = False) -> SetAudio:
    """Read a set's audio, sections, start, tempo and transposition. Raises ValueError when the set has no
    Guide clips named by section (nothing to place the song's sections or lyrics by). `bar`: a bar in
    quarter-note beats when the song's own meter is known (a 6/8 song in a set left at 4/4).
    `loose`: a set with no Guide or no sections is still read (it can still play as it was cut): its
    sections are left empty, for `parts` to work out from the song, and it starts at its first clip."""
    path = Path(path)
    song_dir = Path(song_dir or path.parent)
    picked = chosen_reference(song_dir, path)      # a track picked by hand wins over one found by its name
    try:
        root = ET.fromstring(gzip.open(path).read())
    except (OSError, EOFError, ET.ParseError) as e:
        raise ValueError(f"{path.name} couldn't be read ({e})")
    set_bpm, bar = _tempo(root), bar or _bar(root)
    tracks: List[SetTrack] = []
    guide: Optional[SetTrack] = None
    reference: Optional[SetTrack] = None
    missing: List[str] = []
    for t in root.find("LiveSet/Tracks"):
        if t.tag != "AudioTrack":
            continue
        name = (_v(t.find("Name"), "EffectiveName", "") or "").strip()
        on = _v(t, "DeviceChain/Mixer/Speaker/Manual", "true") != "false"
        clips = []
        for c in t.findall("DeviceChain/MainSequencer/Sample/ArrangerAutomation/Events/AudioClip"):
            if _v(c, "Disabled", "false") == "true":
                continue
            warped = _v(c, "IsWarped", "true") == "true"
            warp = [(float(w.get("BeatTime")), float(w.get("SecTime"))) for w in c.iter("WarpMarker")]
            rel, absolute = _file_ref(c)
            found = _locate(path.parent, song_dir, rel, absolute)
            if found is None:
                missing.append(Path(rel or absolute).name or "?")
            pitch = int(round(_f(c, "PitchCoarse") + _f(c, "PitchFine") / 100))
            clips.append(SetClip(float(c.get("Time")), _f(c, "CurrentEnd"), _f(c, "Loop/LoopStart"), warped, warp,
                                 pitch, _f(c, "Fades/FadeInLength"), _f(c, "Fades/FadeOutLength"),
                                 clean_label(_v(c, "Name", "")),
                                 os.path.relpath(found, song_dir).replace(os.sep, "/") if found else "",
                                 _gain_db(_v(c, "SampleVolume", "1"))))
        if not clips:
            continue
        col = _v(t, "Color") or _v(t, "ColorIndex")
        track = SetTrack(name, sorted(clips, key=lambda c: c.time), int(col) if col and col.isdigit() else None)
        if re.search(r"guide", name, re.I) and guide is None:
            guide = track
        track.on = on
        track.db = _db(t)
        if picked and name == picked:
            reference = track            # picked on the Song tab: the set's reference, not a stem
            continue
        if REFERENCE.match(name):
            if reference is None and not picked:
                reference = track        # the recording he played along to: not a stem, the song's reference
            continue
        tracks.append(track)
    if guide is None and not loose:
        raise ValueError(f"{path.name} has no Guide track")
    named = [c for c in (guide.clips if guide else []) if c.name and c.name.lower() not in ("guide", guide.name.lower())
             and not re.match(r"english (fe)?male", c.name, re.I)]
    marks = sorted((_f(l, "Time"), (_v(l, "Name", "") or "").strip()) for l in root.iter("Locator"))
    by_markers = len(named) < 2
    bare = by_markers and len([n for _, n in marks if n]) < 2      # nothing in the set names its sections
    if bare and not loose:
        raise ValueError(f"{path.name}'s Guide isn't cut into sections and it has no section markers")
    if not tracks:
        raise ValueError(f"{path.name} has no audio")
    if bare:
        named, marks = [], []
        start = min(c.time for tr in tracks for c in tr.clips)
        start = 0.0 if start < 1e-6 else start
    else:
        start = 0.0 if by_markers else named[0].time
    for tr in tracks + ([reference] if reference else []):   # clips parked before the song (or empty) aren't part of it
        tr.clips = [c for c in tr.clips if c.end > start + 1e-6 and c.end - c.time > 1e-3]
    tracks = [tr for tr in tracks if tr.clips]
    if reference is not None and not reference.clips:
        reference = None
    ends = [c.end for tr in tracks for c in tr.clips if c.end > start]
    end = max(ends) if ends else (named[-1].end if named else start)
    # sections: each named clip one bar before its section's downbeat; a Count In clip is the count-in
    sections: List[Tuple[str, float, float]] = []
    body = [c for c in named if not _is_count_in(c.name)]
    q = lambda x: round(x * 64) / 64          # Live keeps clip edges with a little float noise
    if by_markers and not bare:               # a MultiTracks download as it came: its section markers, on downbeats
        body = []
        pts = [(t, n) for t, n in marks if n]
        stops = [t for t, n in marks if not n and t > pts[-1][0]]
        for k, (t, n) in enumerate(pts):
            b = pts[k + 1][0] if k + 1 < len(pts) else (min(stops) if stops else end)
            if not _is_count_in(n):
                sections.append((n, q(t), q(b)))
    for k, c in enumerate(body):
        a = q(c.time + bar - start)
        b = q(body[k + 1].time + bar - start) if k + 1 < len(body) else max(a, q(end - start))
        sections.append((c.name, a, b))
    if sections and sections[0][1] > 0:
        sections.insert(0, ("Count In", 0.0, sections[0][1]))
    # tempo: what the warped audio says (the Click and stems agree), else the set's
    bpm = audio_tempo([c for tr in tracks for c in tr.clips], set_bpm)
    # its key against the download: drums and loops are left alone when stems are transposed, so the
    # transposition the pitched tracks share (a third of the tracks or more) is the set's
    per = [statistics.mode([c.pitch for c in tr.clips]) for tr in tracks if not re.search(r"click|guide", tr.name, re.I)]
    moved = [x for x in per if x]
    pitch = statistics.mode(moved) if moved and len(moved) * 3 >= len(per) else 0
    sa = SetAudio(path, set_bpm, bpm, bar, start, end, sections, tracks, pitch, reference, sorted(set(missing)))
    if abs(bpm - set_bpm) > 1:
        sa.notes.append(f"This set is saved at {set_bpm:g} BPM, but its audio is {bpm:g} BPM. Using {bpm:g}.")
    if missing:
        sa.notes.append(f"{len(sa.missing)} audio file(s) the set uses weren't found: {', '.join(sa.missing[:3])}")
    return sa


# --- a set arrangement: the song as the set plays it -------------------------------------------------

SET_KEY = "set"          # a set arrangement's items carry {"name": label, "set": <the .als, from the song folder>}


def set_of(sequence) -> str:
    """The set a sequence plays, if it's a set arrangement ("" otherwise)."""
    for x in sequence or []:
        if isinstance(x, dict) and isinstance(x.get(SET_KEY), str) and x[SET_KEY]:
            return x[SET_KEY]
    return ""


_CACHE: Dict[tuple, SetAudio] = {}


def load(song_dir: Path, rel: str, bar: float = None, loose: bool = False) -> SetAudio:
    """The set (by its path in the song folder), read once while it doesn't change. `loose`: see `read`."""
    p = (Path(song_dir) / rel)
    try:
        st = p.stat()
    except OSError:
        raise ValueError(f"{rel} isn't in the song's folder any more")
    k = (str(p), st.st_mtime, st.st_size, bar, loose, chosen_reference(song_dir, p))
    if k not in _CACHE:
        _CACHE[k] = read(p, song_dir, bar, loose)
    return _CACHE[k]


def audio_key(f: str) -> str:
    """A file's name without its folder, extension or Live's Collect All "-1" suffix, lower case."""
    return re.sub(r"-\d+$", "", Path(f or "").stem).strip().lower()


AUDIO_EXT = {".wav", ".aif", ".aiff", ".mp3", ".m4a", ".flac"}


def song_files(song) -> set:
    """The download's own stem files, by `audio_key`: the song's stems and the audio in its MultiTracks folder."""
    out = {audio_key(s.file) for s in song.stems if s.file}
    try:
        out |= {audio_key(f.name) for f in (Path(song.folder) / "MultiTracks").iterdir() if f.suffix.lower() in AUDIO_EXT}
    except OSError:
        pass
    return out


def src_at(c: SetClip, t: float, bpm: float) -> float:
    """Where in its audio a clip plays at set time `t` (beats of the download, when it's the download's)."""
    base = c.start if c.warped else c.start * bpm / 60
    return base + (t - c.time)


def segments(song, sa: SetAudio, vocal: bool = False) -> List[Tuple[float, float, float]]:
    """[(from, to, source start)] from the song's start: where the set plays the download's audio, by its
    spine (the track playing the most of the download, the Guide when it's even). Empty when the set's
    audio isn't the download's (rendered stems). `vocal`: only the vocal tracks count (lyrics follow the
    singers: where they drop out, as under hits, there are no lyrics), empty when it has none."""
    from . import song_import as si
    own = song_files(song)
    best, best_len = None, 0.0
    for tr in sa.tracks:
        if re.search(r"click", tr.name, re.I) or (vocal and not si.is_vocal(tr.name)):
            continue
        n = sum(c.end - c.time for c in tr.clips if c.file and audio_key(c.file) in own)
        n += 0.5 if re.search(r"guide", tr.name, re.I) else 0
        if n > best_len:
            best, best_len = tr, n
    if best is None:
        return []
    return [(c.time - sa.start, c.end - sa.start, src_at(c, c.time, sa.bpm)) for c in best.clips
            if c.file and audio_key(c.file) in own]


def source_pos(song, sa: SetAudio, t: float, vocal: bool = False) -> Optional[float]:
    """Where in the download the set plays at `t` (from the song's start), None where it isn't the download."""
    for a, b, src in segments(song, sa, vocal):
        if a - 1e-6 <= t < b:
            return src + (t - a)
    return None


def source_at(song, sa: SetAudio, t: float, vocal: bool = False) -> Optional[int]:
    """The song section (an index into `source_sections`) the set plays at `t` (from the song's start)."""
    from . import song_import as si
    x = source_pos(song, sa, t, vocal)
    if x is None:
        return None
    return next((i for i, (_, s0, s1) in enumerate(si.source_sections(song)) if s0 - 1e-6 <= x < s1), None)


def parts(song, sa: SetAudio) -> List[Tuple[str, float, float]]:
    """The set's sections: its own (Guide clips or markers), else worked out from which of the download's
    sections its audio plays, else the whole set as one part named for the song."""
    from . import song_import as si
    if sa.sections:
        return list(sa.sections)
    secs = si.source_sections(song)
    out: List[Tuple[str, float, float, int, float]] = []          # name, from, to, section, source at `to`
    for a, b, src in segments(song, sa):
        t = a
        while t < b - 1e-6:
            x = src + (t - a)
            k = next((i for i, (_, s0, s1) in enumerate(secs) if s0 - 1e-6 <= x < s1), None)
            if k is None:
                break
            stop = min(b, a + (secs[k][2] - src))
            if out and out[-1][3] == k and abs(out[-1][2] - t) < 1e-6 and abs(out[-1][4] - x) < 0.05:
                out[-1] = (out[-1][0], out[-1][1], stop, k, src + (stop - a))     # carries straight on
            else:
                out.append((secs[k][0], t, stop, k, src + (stop - a)))
            t = stop
    out = [x for x in out if x[2] - x[1] > 0.5]
    if out:
        res = [(n, a, b) for n, a, b, _, _ in out]
        res[-1] = (res[-1][0], res[-1][1], max(res[-1][2], sa.end - sa.start))
        return res
    return [(song.title or "Song", 0.0, max(0.0, sa.end - sa.start))]


def _match(labels: List[str], names: List[str]) -> List[Optional[int]]:
    """For each Guide label, the song section it is (by name, moving forward through the song), or None."""
    from . import arrange
    out, last = [], -1
    for lab in labels:
        try:
            cands = arrange.candidates(lab, names)
        except arrange.SectionNotFound:
            out.append(None)
            continue
        nxt = [c for c in cands if c > last]
        pick = nxt[0] if nxt else cands[0]
        out.append(pick)
        last = pick
    return out


def placements(song, sequence) -> Tuple[list, int]:
    """The parts of a set arrangement where the set plays them (its own positions, half bars included).
    Each part takes the lyrics of the song section its Guide label names; when the label isn't one of the
    song's (or the set has no labels), the section its audio plays, if it's the download's (none if neither,
    or the part says so)."""
    from . import song_import as si
    sa = load(song.folder, set_of(sequence), song.numerator, loose=True)
    secs = si.source_sections(song)
    body = [(k, n) for k, (n, _, _) in enumerate(secs) if not si.is_count_in(n)]
    mine = parts(song, sa)
    labels = [n for n, _, _ in mine if not si.is_count_in(n)]
    picks = _match(labels, [n for _, n in body])
    own = {str(x.get("name")): x for x in sequence if isinstance(x, dict)}
    by_label = iter(picks)
    out = []
    for n, a, b in mine:
        if si.is_count_in(n):
            ci = next((s for s in secs if si.is_count_in(s[0])), None)
            src = ci[1] if ci else 0.0
            out.append(si.Placement("Count In", src, src + (b - a), a))
            continue
        k = next(by_label)
        item = own.get(n) or {}
        lyr = item.get("lyrics") if isinstance(item.get("lyrics"), int) else None
        heard = source_at(song, sa, a + min(1.0, (b - a) / 2), vocal=True) if k is None else None
        if k is None and (heard is None or si.is_count_in(secs[heard][0])):
            out.append(si.Placement(n, a, b, a, lyric_src=-1 if lyr is None else lyr))
        elif k is None:
            src = secs[heard][1]
            out.append(si.Placement(n, src, src + (b - a), a, lyric_src=heard if lyr is None else lyr,
                                    lyric_alt=item.get("alt") if isinstance(item.get("alt"), str) else None))
        else:
            idx, _ = body[k]
            src = secs[idx][1]
            out.append(si.Placement(n, src, src + (b - a), a, lyric_src=idx if lyr is None else lyr,
                                    lyric_alt=item.get("alt") if isinstance(item.get("alt"), str) else None))
    if out:
        out[-1].tail = max(0.0, (sa.end - sa.start) - out[-1].dst_end)
    return out, sum(1 for p in out[1:] if p.lyric_src is None)


_SONGS: Dict[tuple, object] = {}
KEY_NAMES = ["C", "Db", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"]


def song_for(song, sequence, key: str = None):
    """The song as a set arrangement plays it: the set's tracks and clips instead of the download's stems,
    in the key and at the tempo the set's audio is (the song itself is untouched). With `key` (a service's),
    the arrangement's project in that key, else the one needing the least transposing. Other sequences:
    the song (a song made of projects: its project in that key)."""
    from . import setsong
    rel = set_of(sequence)
    if not rel:
        if song.set_path and key:            # a song made of projects, as itself: its project in that key
            v = setsong.variant(song.folder, song.set_path, key)
            if v != song.set_path:
                return setsong.song(song.folder, v)
        return song
    if key:
        rel = setsong.variant(song.folder, rel, key, song.numerator)
    from copy import copy
    from . import song_import as si
    from .service import key_root
    sa = load(song.folder, rel, song.numerator, loose=True)
    k = (id(song), str(sa.path), id(sa), song.key)
    if k in _SONGS:
        return _SONGS[k]
    out = copy(song)
    out.set_path = rel
    out.notes = list(song.notes) + [f"[{Path(rel).stem}] {n}" for n in sa.notes]
    out.cue_slots = {}
    if abs(sa.bpm - song.bpm) > 0.5:
        out.bpm = sa.bpm                      # audio rendered at another tempo
    named = setsong.key_of(rel)              # a project named for its key ("(C) Center 66bpm")
    root = key_root(song.key)
    if named:
        out.key = named
    elif root is not None and sa.pitch:
        r = (root + sa.pitch) % 12
        out.key = KEY_NAMES[r] + ("m" if song.key.rstrip().endswith("m") else "")
    stems = stems_of(sa, Path(song.folder), out.bpm)
    out.set_reference = reference_of(sa, Path(song.folder), out.bpm)
    out.stems = stems
    out.length = sa.end - sa.start
    _SONGS[k] = out
    return out


def reference_name(folder: Path, rel: str) -> str:
    """The name of a set's own reference track (a muted Song / MP3 / Reference track), "" when it has none
    or can't be read. A custom .als only ever plays its own reference, never the song's main one."""
    try:
        sa = load(folder, rel, loose=True)
    except (OSError, ValueError, EOFError):
        return ""
    return sa.reference.name if sa.reference is not None else ""


def audio_track_names(folder: Path, rel: str) -> list:
    """The set's audio tracks that play something, by name (Click and Guide left out), for picking its
    reference by hand. [] when it can't be read."""
    try:
        sa = load(folder, rel, loose=True)
    except (OSError, ValueError, EOFError):
        return []
    names = [t.name for t in sa.tracks] + ([sa.reference.name] if sa.reference is not None else [])
    out = []
    for n in names:
        if n and n not in out and not re.search(r"click|guide", n, re.I):
            out.append(n)
    return out


def reference_of(sa: SetAudio, folder: Path, bpm: float):
    """The set's reference recording as a stem with its clips (None if it has none)."""
    if sa.reference is None:
        return None
    one = SetAudio(sa.path, sa.set_bpm, sa.bpm, sa.bar, sa.start, sa.end, sa.sections, [sa.reference])
    got = stems_of(one, folder, bpm)
    if got:
        got[0].on = False
    return got[0] if got else None


def stems_of(sa: SetAudio, folder: Path, bpm: float) -> list:
    """The set's tracks as stems that play its own clips (from the song's start), each clip with its file,
    warp markers, transposition and fades. Files are kept relative to the song's MultiTracks folder, as
    the builds expect (e.g. "../(C) Center Project/Samples/Processed/Freeze/Bass.wav")."""
    from . import song_import as si
    song_folder = Path(folder)
    mt = song_folder / "MultiTracks"
    files: Dict[str, si.Stem] = {}

    def stem_of(name: str, rel_file: str, color, on: bool) -> si.Stem:
        f = os.path.relpath(song_folder / rel_file, mt).replace(os.sep, "/")
        if rel_file not in files:
            st = si.Stem(name, f, color=color, on=on)
            path = song_folder / rel_file
            try:
                st.frames, st.rate = si.audio_info(path)
                st.size = path.stat().st_size
            except (ValueError, OSError):
                pass
            files[rel_file] = st
        return files[rel_file]

    stems = []
    for tr in sa.tracks:
        clips = [c for c in tr.clips if c.file]
        if not clips:
            continue
        stem = si.Stem(tr.name, stem_of(tr.name, clips[0].file, tr.color, tr.on).file, color=tr.color, on=tr.on,
                       db=tr.db)
        first = files[clips[0].file]
        stem.frames, stem.rate, stem.size = first.frames, first.rate, first.size
        regions = []
        for c in clips:
            dst, length = c.time - sa.start, c.end - c.time
            if c.warped:
                src, warp = c.start, list(c.warp) or None
                fin, fout = c.fade_in, c.fade_out
            else:                              # seconds into the file: beats at the song's tempo
                spb = bpm / 60
                src, warp = c.start * spb, None
                fin, fout = c.fade_in * spb, c.fade_out * spb
            regions.append(si.Placement(tr.name, src, src + length, dst, fade=min(fout, length),
                                        fade_in=min(fin, length), pitch=c.pitch, warp=warp, gain=c.gain,
                                        src_stem=stem_of(tr.name, c.file, tr.color, tr.on)))
        stem.clips = regions
        stems.append(stem)
    return stems


# --- lyric cue tracks: the MIDI tracks that send ProPresenter slide cues ----------------------------------

SLIDE_NOTE = 19                # ProPresenter: velocity = slide number in the selected arrangement


def cue_tracks(path: Path, all_notes: bool = False) -> List[Tuple[str, List[Tuple[float, str]]]]:
    """[(track name, [(time in the set's beats, velocity as written)])] for each MIDI track in a set with
    slide cues (note 19), whatever it's routed to. Note times are clip-relative in Live, so each is placed
    by its clip (clip start + note time - loop start); muted notes and disabled clips don't count.
    `all_notes`: every MIDI track with notes, any pitch (for linking a track by hand)."""
    try:
        root = ET.fromstring(gzip.open(Path(path)).read())
    except (OSError, EOFError, ET.ParseError):
        return []
    out = []
    for t in root.find("LiveSet/Tracks") or []:
        if t.tag != "MidiTrack":
            continue
        name = (_v(t.find("Name"), "EffectiveName", "") or "").strip()
        cues: List[Tuple[float, str]] = []
        for c in t.iter("MidiClip"):
            if _v(c, "Disabled", "false") == "true" or c.get("Time") is None:
                continue
            at, loop = float(c.get("Time")), _f(c, "Loop/LoopStart")
            end = _f(c, "CurrentEnd", float("inf"))
            for kt in c.iter("KeyTrack"):
                key = int(float(_v(kt, "MidiKey", "-1")))
                if not all_notes and key != SLIDE_NOTE:
                    continue
                for n in kt.iter("MidiNoteEvent"):
                    if n.get("IsEnabled", "true") == "false":
                        continue
                    tm = at + float(n.get("Time", 0)) - loop
                    if tm < end + 1e-6:
                        cues.append((round(tm, 6), n.get("Velocity", "0")))
        if len(cues) >= (1 if all_notes else 4):
            out.append((name, sorted(cues)))
    return out


def to_song_times(song, rel: str, times: List[float]) -> Optional[List[Optional[float]]]:
    """Where a set's cue times fall in the song: each time is moved with the set section it's in (by its
    Guide label: the set's Verse 2 is the song's Verse 2), so a cue track in a rearranged set, or in one of
    his projects, lines up with the song's own sections. A cue just before a section moves with that
    section. None when the set's sections can't be read; None for a time whose section the song lacks."""
    from . import song_import as si
    try:
        sa = load(Path(song.folder), rel, song.numerator, loose=True)
    except ValueError:
        return None
    secs = si.source_sections(song)
    body = [(k, n) for k, (n, _, _) in enumerate(secs) if not si.is_count_in(n)]
    mine = parts(song, sa)
    labels = [n for n, _, _ in mine if not si.is_count_in(n)]
    picks = iter(_match(labels, [n for _, n in body]))
    where: List[Optional[float]] = []            # where each of the set's sections starts in the song
    for n, a, b in mine:
        if si.is_count_in(n):
            ci = next((s for s in secs if si.is_count_in(s[0])), None)
            where.append(ci[1] if ci else 0.0)
        else:
            k = next(picks)
            if k is not None:
                where.append(secs[body[k][0]][1])
            else:                                    # not one of the song's names: where its audio comes from
                where.append(source_pos(song, sa, a, vocal=True))
    out: List[Optional[float]] = []
    PICKUP = 4.0
    for t in times:
        rt = t - sa.start
        k = max([i for i, (_, a, _) in enumerate(mine) if a <= rt + 1e-6] or [0])
        if k + 1 < len(mine) and mine[k + 1][1] - rt <= PICKUP and where[k + 1] is not None:
            out.append(where[k + 1] - (mine[k + 1][1] - rt))         # a pickup into the next section
        elif where[k] is not None:
            out.append(where[k] + (rt - mine[k][1]))
        else:
            out.append(None)
    return out


def _sec_at(warp, beat: float) -> float:
    """Seconds into the audio file at a clip beat, between the warp markers (beyond them at the nearest slope)."""
    pts = sorted(warp)
    if len(pts) == 1:
        return pts[0][1] + (beat - pts[0][0]) * (60.0 / 120.0)
    if beat <= pts[0][0]:
        (b0, s0), (b1, s1) = pts[0], pts[1]
    elif beat >= pts[-1][0]:
        (b0, s0), (b1, s1) = pts[-2], pts[-1]
    else:
        k = next(i for i in range(1, len(pts)) if pts[i][0] >= beat)
        (b0, s0), (b1, s1) = pts[k - 1], pts[k]
    return s0 + (beat - b0) * (s1 - s0) / (b1 - b0) if b1 != b0 else s0


def play_plan(song) -> dict:
    """What a set song (from `song_for`) plays, for the browser to cut together like the build does:
    {"tracks": [{"name", "on", "db", "clips": [{"file", "at", "src", "len", "fin", "fout", "gain"}]}], "notes": []}.
    `file` is "set:" + the audio's path from the MultiTracks folder, `at` the beat in the song, `src` the beats
    (at the song's tempo) into the file, `len` beats, `gain` the clip's own dB (under the track's `db`). A pitched clip plays at its own pitch and a clip warped at
    another tempo than the song's plays at the song's: both are said in the notes."""
    spb = 60.0 / song.bpm
    tracks, pitched, off_tempo = [], set(), set()
    for st in song.stems:
        clips = []
        for r in getattr(st, "clips", None) or []:
            ref = r.src_stem if getattr(r, "src_stem", None) is not None else st
            if not ref.file:
                continue
            length = r.src_end - r.src_start
            if length <= 0:
                continue
            if r.warp:
                src = _sec_at(r.warp, r.src_start) / spb
                far = _sec_at(r.warp, r.src_end) / spb - src
                if abs(far - length) > 0.02 * length:
                    off_tempo.add(st.name)
            else:
                src = r.src_start
            if r.pitch:
                pitched.add(st.name)
            clips.append({"file": "set:" + ref.file, "at": r.dst_start, "src": max(0.0, src), "len": length,
                          "fin": r.fade_in or 0.0, "fout": r.fade or 0.0, "gain": r.gain})
        if clips:
            tracks.append({"name": st.name, "on": bool(getattr(st, "on", True)), "db": float(getattr(st, "db", 0.0) or 0.0),
                           "clips": clips})
    notes = []
    if pitched:
        notes.append("Transposed in the set, but played here at the audio's own pitch: " + ", ".join(sorted(pitched)) + ".")
    if off_tempo:
        notes.append("Warped to another tempo in the set, played here at the song's: " + ", ".join(sorted(off_tempo)) + ".")
    return {"tracks": tracks, "notes": notes}
