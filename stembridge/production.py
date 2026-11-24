"""Production tracks in a service set: LTC, video tracks, trigger enables and transition pads.

The template (Config/Template/Template.als) holds them, the way they were set up by hand:

  PRODUCTIONS (group)
    LTC                      audio, out 25
    Video C / Video D ...    audio, outs 1/2 and 3/4 (the countdown's audio for each video machine)
    Trigger Gates (group)
      Trigger - Kick Enable ...   audio, outs 26-29: a low tone opens the console's drum gates
  Drum Pad                   instrument, played live
  Pad Group (group)
    Pad Clouds, Pad Warm ...  instruments; one held note on the key's root (the instrument fades itself)

A service build keeps those groups where they are and fills them: StemBridge makes the LTC and
tone audio (cached in Config/Production), places the countdown files chosen for each video
track, and writes one note per transition pad. Video tracks come from Settings (so there can be
any number of them); the template's first video track is the model for each.
"""
from __future__ import annotations

import math
import os
import re
import struct
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from xml.sax.saxutils import quoteattr

from . import als, shared
from . import song_import as si

BAR = 4.0
FOLDER = "Production"                  # Config/Production: the LTC and tone audio we make
VIDEOS = "Videos"                      # Config/Videos: countdown files to choose from
MEDIA = (".wav", ".aif", ".aiff", ".mov", ".mp4", ".m4v")
DEFAULT_PAD = "Pad Clouds"
FPS = {"30": (30, 1.0, False), "29.97df": (30, 1001 / 1000, True), "25": (25, 1.0, False), "24": (24, 1.0, False)}
LTC_RATE = 48000
TONE_RATE = 24000
TONE_HZ = 65.41                         # C2, as in the hand-built sets
DEFAULT_FPS = "24"                      # as in the hand-built sets
# What a build is doing right now, for the progress bar: {"step", "done", "total"} (total 0 = no fraction)
PROGRESS: Dict[str, object] = {"step": "", "done": 0, "total": 0}


def progress(step: str, done: float = 0, total: float = 0) -> None:
    PROGRESS.update(step=step, done=done, total=total)


NOTES = {"C": 0, "C#": 1, "Db": 1, "D": 2, "D#": 3, "Eb": 3, "E": 4, "F": 5, "F#": 6, "Gb": 6,
         "G": 7, "G#": 8, "Ab": 8, "A": 9, "A#": 10, "Bb": 10, "B": 11, "Cb": 11}


# ---- LTC ---------------------------------------------------------------------------------

def timecode(n: int, fps: str, start_hour: int = 0) -> Tuple[int, int, int, int]:
    """(h, m, s, f) of the n-th frame after start_hour:00:00:00 (drop frame for 29.97df)."""
    base, _, drop = FPS[fps]
    if drop:                       # frames 0 and 1 are skipped each minute, except every tenth
        d, m = divmod(n, 17982)
        n += 18 * d + (2 * ((m - 2) // 1798) if m > 1 else 0)
    f = n % base
    s = n // base
    return (start_hour + s // 3600) % 24, s // 60 % 60, s % 60, f


def frame_bits(h: int, m: int, s: int, f: int, fps: str) -> List[int]:
    """One 80-bit SMPTE LTC frame (user bits zero)."""
    bits = [0] * 80

    def put(at, value, n):
        for i in range(n):
            bits[at + i] = (value >> i) & 1
    put(0, f % 10, 4)
    put(8, f // 10, 2)
    bits[10] = 1 if FPS[fps][2] else 0
    put(16, s % 10, 4)
    put(24, s // 10, 3)
    put(32, m % 10, 4)
    put(40, m // 10, 3)
    put(48, h % 10, 4)
    put(56, h // 10, 2)
    for i, b in enumerate("0011111111111101"):
        bits[64 + i] = int(b)
    parity = 59 if fps == "25" else 27   # the polarity bit: an even number of zeros per frame
    if bits.count(0) % 2:
        bits[parity] = 1
    return bits


def ltc_audio(seconds: float, fps: str = DEFAULT_FPS, start_hour: int = 1, rate: int = LTC_RATE,
              level: float = 0.5, report=None) -> bytes:
    """Mono 16-bit LTC (biphase mark) from start_hour:00:00:00, `seconds` long."""
    base, slow, _ = FPS[fps]
    frame_len = rate * slow / base                   # samples per frame (may be fractional)
    frames = int(math.ceil(seconds * rate / frame_len))
    hi, lo = struct.pack("<h", int(32767 * level)), struct.pack("<h", -int(32767 * level))
    runs: Dict[Tuple[bool, int], bytes] = {}
    out, level_hi, pos = [], True, 0
    for n in range(frames):
        if report and n % 600 == 0:
            report(n / frames)
        start = n * frame_len
        edges = [int(round(start + k * frame_len / 160)) for k in range(161)]
        for i, b in enumerate(frame_bits(*timecode(n, fps, start_hour), fps)):
            for half in (0, 1):
                if half == 0 or b:                    # a change at every bit start, and mid-bit for a 1
                    level_hi = not level_hi
                k = 2 * i + half
                width = edges[k + 1] - edges[k]
                key = (level_hi, width)
                if key not in runs:
                    runs[key] = (hi if level_hi else lo) * width
                out.append(runs[key])
                pos += width
    return b"".join(out)


def read_ltc(data: bytes, fps: str = DEFAULT_FPS, rate: int = LTC_RATE) -> List[Tuple[int, int, int, int]]:
    """Decode LTC audio made by `ltc_audio` (used by the tests): the timecode of each frame."""
    base, slow, _ = FPS[fps]
    samples = struct.unpack(f"<{len(data) // 2}h", data)
    half = rate * slow / base / 160
    changes, prev = [], samples[0] > 0
    for i, v in enumerate(samples):
        if (v > 0) != prev:
            changes.append(i)
            prev = v > 0
    bits, i = [], 0
    while i + 1 < len(changes):
        gap = changes[i + 1] - changes[i]
        if gap < 1.5 * half and i + 2 < len(changes):
            bits.append(1)
            i += 2
        else:
            bits.append(0)
            i += 1
    sync = [int(c) for c in "0011111111111101"]
    out, k = [], 0
    while k + 80 <= len(bits) + 1:
        if bits[k + 64:k + 80] == sync and k + 80 <= len(bits):
            fr = bits[k:k + 80]
            val = lambda at, n: sum(fr[at + j] << j for j in range(n))
            out.append((val(48, 4) + 10 * val(56, 2), val(32, 4) + 10 * val(40, 3),
                        val(16, 4) + 10 * val(24, 3), val(0, 4) + 10 * val(8, 2)))
            k += 80
        else:
            k += 1
    return out


# ---- the audio files we make ------------------------------------------------------------------

def wav_bytes(samples: bytes, rate: int) -> bytes:
    """A mono 16-bit WAV file."""
    return (b"RIFF" + struct.pack("<I", 36 + len(samples)) + b"WAVEfmt "
            + struct.pack("<IHHIIHH", 16, 1, 1, rate, rate * 2, 2, 16)
            + b"data" + struct.pack("<I", len(samples)) + samples)


def tone_audio(seconds: float, rate: int = TONE_RATE, hz: float = TONE_HZ, level: float = 0.5,
               report=None) -> bytes:
    n = int(math.ceil(seconds * rate))
    out, step = [], rate * 10
    for i0 in range(0, n, step):
        if report:
            report(i0 / n)
        k = min(step, n - i0)
        out.append(struct.pack(f"<{k}h", *(int(32767 * level * math.sin(2 * math.pi * hz * (i0 + i) / rate))
                                            for i in range(k))))
    return b"".join(out)


def _cached(path: Path, seconds: float, make, label: str = "") -> Tuple[Path, float]:
    """A file of at least `seconds` (rounded up to 5 minutes), made again only when too short."""
    have = 0.0
    if path.is_file():
        try:
            frames, rate = si.audio_info(path)
            have = frames / rate
        except ValueError:
            have = 0.0
    if have < seconds:
        want = max(300.0, math.ceil((seconds + 1) / 300.0) * 300.0)
        path.parent.mkdir(parents=True, exist_ok=True)
        step = f"Making {label or path.name} ({int(want // 60)} min)"
        progress(step, 0, 1)
        data = make(want, lambda f: progress(step, f, 1))
        progress(f"Saving {path.name} to the Drive", 1, 1)
        shared.write_bytes(path, data)
        progress("Writing the Live set")
        have = want
    return path, have


def ltc_file(config: Path, hour: int, fps: str, seconds: float) -> Path:
    name = f"LTC {hour:02d}-00-00-00 {fps.replace('.', '')}fps.wav"
    return _cached(Path(config) / FOLDER / name, seconds,
                   lambda s, r: wav_bytes(ltc_audio(s, fps, hour, report=r), LTC_RATE),
                   f"LTC {hour:02d}:00:00:00 at {fps.replace('df', ' drop frame')} fps")[0]


def tone_file(config: Path, seconds: float) -> Path:
    return _cached(Path(config) / FOLDER / "Trigger tone C2.wav", seconds,
                   lambda s, r: wav_bytes(tone_audio(s, report=r), TONE_RATE), "the trigger tone")[0]


# ---- media lengths ---------------------------------------------------------------------------------

_LENGTHS: Dict[Tuple[str, float], Optional[float]] = {}


def _mp4_seconds(path: Path) -> Optional[float]:
    """Duration from a QuickTime/MP4 file's mvhd box."""
    with open(path, "rb") as f:
        def boxes(end):
            while f.tell() + 8 <= end:
                at = f.tell()
                size, kind = struct.unpack(">I4s", f.read(8))
                if size == 1:
                    size = struct.unpack(">Q", f.read(8))[0]
                elif size == 0:
                    size = end - at
                yield at, size, kind
                f.seek(at + size)
        end = os.path.getsize(path)
        for at, size, kind in boxes(end):
            if kind == b"moov":
                f.seek(at + 8)
                for at2, size2, kind2 in boxes(at + size):
                    if kind2 == b"mvhd":
                        f.seek(at2 + 8)
                        version = f.read(1)[0]
                        f.read(3)
                        if version == 1:
                            f.read(16)
                            scale, dur = struct.unpack(">IQ", f.read(12))
                        else:
                            f.read(8)
                            scale, dur = struct.unpack(">II", f.read(8))
                        return dur / scale if scale else None
    return None


def media_seconds(path: Path) -> Optional[float]:
    """Length of an audio or video file, or None if it can't be read."""
    path = Path(path)
    try:
        key = (str(path), path.stat().st_mtime)
    except OSError:
        return None
    if key not in _LENGTHS:
        try:
            if path.suffix.lower() in (".mov", ".mp4", ".m4v"):
                _LENGTHS[key] = _mp4_seconds(path)
            else:
                frames, rate = si.audio_info(path)
                _LENGTHS[key] = frames / rate
        except (OSError, ValueError, struct.error):
            _LENGTHS[key] = None
    return _LENGTHS[key]


def video_files(config: Path) -> List[str]:
    """The files in Config/Videos (paths inside it), for the countdown pickers."""
    base = Path(config) / VIDEOS
    if not base.is_dir():
        return []
    return sorted(p.relative_to(base).as_posix() for p in base.rglob("*")
                  if p.is_file() and p.suffix.lower() in MEDIA and not p.name.startswith("."))


# ---- the template --------------------------------------------------------------------------------

@dataclass
class TTrack:
    kind: str
    name: str
    start: int
    end: int
    id: int
    group: int            # the group it's in, -1 for none

    def body(self, xml: str) -> str:
        return xml[self.start:self.end]


def template_tracks(xml: str) -> List[TTrack]:
    out = []
    for t in als.tracks(xml):
        if t.kind == "ReturnTrack":
            continue
        b = t.body(xml)
        tid = int(re.match(r'<\w+ Id="(\d+)"', b).group(1))
        g = re.search(r'<TrackGroupId Value="(-?\d+)" />', b)
        out.append(TTrack(t.kind, t.name, t.start, t.end, tid, int(g.group(1)) if g else -1))
    return out


def ancestors(t: TTrack, by_id: Dict[int, TTrack]) -> List[TTrack]:
    out, g = [], t.group
    while g != -1 and g in by_id:
        out.append(by_id[g])
        g = by_id[g].group
    return out


def is_ltc(t: TTrack) -> bool:
    return t.kind == "AudioTrack" and re.match(r"\s*LTC\b", t.name, re.I) is not None


def is_video(t: TTrack) -> bool:
    return t.kind == "AudioTrack" and re.match(r"\s*Video\b", t.name, re.I) is not None


def is_trigger(t: TTrack, by_id) -> bool:
    return t.kind == "AudioTrack" and (re.search(r"trigger|enable", t.name, re.I) is not None
                                       or any(re.search(r"trigger", g.name, re.I) for g in ancestors(t, by_id)))


def is_pad(t: TTrack, by_id) -> bool:
    if t.kind != "MidiTrack" or re.search(r"drum", t.name, re.I):
        return False
    return re.search(r"\bpads?\b", t.name, re.I) is not None or \
        any(re.search(r"\bpads?\b", g.name, re.I) and not re.search(r"drum", g.name, re.I) for g in ancestors(t, by_id))


def is_kept(t: TTrack, by_id) -> bool:
    """Tracks a service set keeps where the template has them: everything in a group (and the
    groups), and the Drum Pad."""
    return t.kind == "GroupTrack" or t.group != -1 or re.search(r"drum\s*pad", t.name, re.I) is not None


def output_of(body: str) -> str:
    m = re.search(r'<AudioOutputRouting>\s*<Target Value="([^"]*)" />\s*<UpperDisplayString Value="[^"]*" />'
                  r'\s*<LowerDisplayString Value="([^"]*)" />', body)
    if not m:
        return ""
    return m.group(2) if m.group(1).startswith("AudioOut/External/") else ""


def set_output(body: str, out: str) -> str:
    """Route a track to an output of the audio interface: "1/2" (a stereo pair) or "25" (mono)."""
    out = str(out or "").strip()
    m = re.fullmatch(r"(\d+)/(\d+)", out)
    if m and int(m.group(2)) == int(m.group(1)) + 1 and int(m.group(1)) % 2 == 1:
        target = f"AudioOut/External/S{(int(m.group(1)) - 1) // 2}"
    elif re.fullmatch(r"\d+", out) and int(out) >= 1:
        target = f"AudioOut/External/M{int(out) - 1}"
    else:
        raise ValueError(f"{out!r} isn't an output (use 1/2, 3/4 … or a single number)")
    return re.sub(r'(<AudioOutputRouting>\s*<Target Value=")[^"]*("\s*/>\s*<UpperDisplayString Value=")[^"]*'
                  r'("\s*/>\s*<LowerDisplayString Value=")[^"]*(")',
                  lambda mm: f"{mm.group(1)}{target}{mm.group(2)}Ext. Out{mm.group(3)}{out}{mm.group(4)}", body, count=1)


def dedupe(names: List[str]) -> List[str]:
    seen: Dict[str, int] = {}
    out = []
    for n in names:
        k = n.lower()
        seen[k] = seen.get(k, 0) + 1
        out.append(n if seen[k] == 1 else f"{n} {seen[k]}")
    return out


def info(xml: str) -> dict:
    """What the template holds: {ltc: {name, out} | None, videos: [{name, out}], triggers: [{name, out}],
    pads: [names], drum_pad: bool}."""
    ts = template_tracks(xml)
    by_id = {t.id: t for t in ts}
    ltc = next((t for t in ts if is_ltc(t)), None)
    vids = [t for t in ts if is_video(t)]
    return {"ltc": {"name": ltc.name, "out": output_of(ltc.body(xml))} if ltc else None,
            "videos": [{"name": n, "out": output_of(t.body(xml))} for n, t in zip(dedupe([t.name for t in vids]), vids)],
            "triggers": [{"name": t.name, "out": output_of(t.body(xml))} for t in ts if is_trigger(t, by_id)],
            "pads": [t.name for t in ts if is_pad(t, by_id)],
            "drum_pad": any(re.search(r"drum\s*pad", t.name, re.I) for t in ts)}


_INFO: Dict[Tuple[str, float], dict] = {}


def template_info(template: Path) -> dict:
    try:
        key = (str(template), Path(template).stat().st_mtime)
    except OSError:
        return {"ltc": None, "videos": [], "triggers": [], "pads": [], "drum_pad": False}
    if key not in _INFO:
        try:
            _INFO[key] = info(als.read_als(template))
        except (OSError, ValueError, EOFError):
            _INFO[key] = {"ltc": None, "videos": [], "triggers": [], "pads": [], "drum_pad": False}
    return _INFO[key]


def _track_list(got, fallback: List[dict]) -> List[dict]:
    if isinstance(got, list):
        return [{"name": str(v.get("name") or "").strip(), "out": str(v.get("out") or "").strip(),
                 "file": str(v.get("file") or "").strip()}
                for v in got if isinstance(v, dict) and str(v.get("name") or "").strip()]
    return [dict(v, file="") for v in fallback]


def video_tracks(settings: dict, tinfo: dict) -> List[dict]:
    """The video tracks for every service: Settings' list ({name, out, file}: file = the default
    countdown file in Config/Videos, "" none), else the template's."""
    return _track_list(settings.get("video_tracks"), tinfo["videos"])


def trigger_tracks(settings: dict, tinfo: dict) -> List[dict]:
    """The trigger enables for every service: Settings' list ({name, out, file}: file in
    Config/Production, "" = the tone StemBridge makes), else the template's."""
    return _track_list(settings.get("trigger_tracks"), tinfo["triggers"])


def ltc_track(settings: dict, tinfo: dict) -> dict:
    """{out, file}: out "" = the template's; file "" = LTC made by StemBridge, else a file in
    Config/Production played as it is (one timecode, no hourly restarts)."""
    got = settings.get("ltc") if isinstance(settings.get("ltc"), dict) else {}
    return {"out": str(got.get("out") or "").strip(), "file": str(got.get("file") or "").strip()}


GENERATED = re.compile(r"^(LTC \d\d-00-00-00 [\d.]+(?:df)?fps|Trigger tone C2)\.wav$")


def production_files(config: Path) -> List[str]:
    """Your own files in Config/Production (an LTC recording, a tone), not the ones we make."""
    base = Path(config) / FOLDER
    if not base.is_dir():
        return []
    return sorted(p.relative_to(base).as_posix() for p in base.rglob("*")
                  if p.is_file() and p.suffix.lower() in (".wav", ".aif", ".aiff") and not p.name.startswith(".")
                  and not GENERATED.match(p.name))


def section_keys(names: List[str]) -> List[str]:
    """A key for each section in an arrangement: its name and which time it comes ("Chorus#2")."""
    seen: Dict[str, int] = {}
    out = []
    for n in names:
        seen[n] = seen.get(n, 0) + 1
        out.append(f"{n}#{seen[n]}")
    return out


def tone_regions(start: float, end: float, sections: List[Tuple[str, float, float]], off: List[str]) -> List[Tuple[float, float]]:
    """Where a gate's tone plays in one song: start..end, less the sections switched off
    (sections: (key, start, end) in beats on the set's timeline)."""
    cuts = sorted((a, b) for k, a, b in sections if k in set(off or []))
    out, t = [], start
    for a, b in cuts:
        if a > t:
            out.append((t, min(a, end)))
        t = max(t, b)
    if t < end:
        out.append((t, end))
    return [(a, b) for a, b in out if b - a > 1e-6]


def default_pad(pads: List[str]) -> Optional[str]:
    return next((p for p in pads if p.lower() == DEFAULT_PAD.lower()), pads[0] if pads else None)


# ---- clips -------------------------------------------------------------------------------------------

def file_location(path: Path, out_dir: Path) -> si.FileLocation:
    path = Path(os.path.abspath(path))
    return si.FileLocation(os.path.relpath(path, out_dir).replace(os.sep, "/"), 1, str(path))


def plain_clip(path: Path, loc: si.FileLocation, clip_id: int, start: float, end: float, seconds: float,
               name: str, offset: float = 0.0, color: int = None) -> str:
    """An unwarped clip: from `start` to `end` (beats) it plays `seconds` of the file from `offset`.
    Unwarped, so it runs in real time whatever the tempo does (LTC, tones, videos)."""
    c = si._skeleton("audio_clip.xml")
    c = re.sub(r'<AudioClip Id="\d+" Time="[^"]*"', f'<AudioClip Id="{clip_id}" Time="{start:.10g}"', c, count=1)
    vals = {"CurrentStart": start, "CurrentEnd": end, "LoopStart": offset, "LoopEnd": offset + seconds,
            "StartRelative": 0, "OutMarker": offset + seconds, "HiddenLoopStart": offset,
            "HiddenLoopEnd": offset + seconds}
    for tag, v in vals.items():
        c = re.sub(rf'<{tag} Value="[^"]*" />', f'<{tag} Value="{v:.10g}" />', c, count=1)
    c = re.sub(r'<LoopOn Value="[^"]*" />', '<LoopOn Value="false" />', c, count=1)
    c = re.sub(r'<Name Value="[^"]*" />', f"<Name Value={quoteattr(name)} />", c, count=1)
    c = re.sub(r'<IsWarped Value="[^"]*" />', '<IsWarped Value="false" />', c, count=1)
    if color is not None:
        c = re.sub(r'<Color Value="\d+" />', f'<Color Value="{color}" />', c, count=1)
    c = re.sub(r'<RelativePathType Value="\d+" />', f'<RelativePathType Value="{loc.relative_type}" />', c)
    c = re.sub(r'<RelativePath Value="[^"]*" />', f"<RelativePath Value={quoteattr(loc.relative)} />", c)
    c = re.sub(r'<Path Value="[^"]*" />', f"<Path Value={quoteattr(loc.absolute)} />", c)
    try:
        size = Path(path).stat().st_size
    except OSError:
        size = 0
    try:
        frames, rate = si.audio_info(path)
    except (ValueError, OSError):
        rate = 48000
        frames = int((media_seconds(path) or seconds) * rate)
    c = re.sub(r'<OriginalFileSize Value="\d+" />', f'<OriginalFileSize Value="{size}" />', c, count=1)
    c = re.sub(r'<OriginalCrc Value="\d+" />', '<OriginalCrc Value="0" />', c, count=1)
    c = re.sub(r'<DefaultDuration Value="\d+" />', f'<DefaultDuration Value="{frames}" />', c, count=1)
    c = re.sub(r'<DefaultSampleRate Value="\d+" />', f'<DefaultSampleRate Value="{rate}" />', c, count=1)
    c = re.sub(r'<PitchCoarse Value="[^"]*" />', '<PitchCoarse Value="0" />', c, count=1)
    return re.sub(r"<WarpMarkers>.*?</WarpMarkers>",
                  '<WarpMarkers><WarpMarker Id="0" SecTime="0" BeatTime="0" />'
                  '<WarpMarker Id="1" SecTime="0.015625" BeatTime="0.03125" /></WarpMarkers>', c, flags=re.S)


def pad_clip(start: float, end: float, note: int, name: str, clip_id: int) -> str:
    """One held note from start to end; the pad instrument fades in and out by itself."""
    from . import song_lyrics
    c = song_lyrics.note_clip(start, end, name, note, 100, clip_id)
    return c.replace('Duration="0.25"', f'Duration="{end - start:g}"', 1)


def pad_note(key: str) -> Optional[int]:
    """The pads are sampled in C: C4 (60) plays C, up to B (71)."""
    m = re.match(r"\s*([A-G][b#]?)", key or "")
    return 60 + NOTES[m.group(1)] if m and m.group(1) in NOTES else None


def relink_samples(body: str, template_dir: Path, out_dir: Path, missing: List[str]) -> str:
    """Samples a template instrument loads from the template's own folder ("Samples/…"), pointed at
    there from the service set (which lives in another folder)."""
    def sub(m):
        block = m.group(0)
        rel = re.search(r'<RelativePath Value="([^"]*)" />', block).group(1)
        path = re.search(r'<Path Value="([^"]*)" />', block).group(1)
        inner = rel if rel.startswith("Samples/") else path if path.startswith("Samples/") else None
        if not inner:
            return block
        full = Path(os.path.abspath(Path(template_dir) / inner))
        if not full.exists() and inner not in missing:
            missing.append(inner)
        loc = file_location(full, out_dir)
        block = re.sub(r'<RelativePathType Value="\d+" />', '<RelativePathType Value="1" />', block, count=1)
        block = re.sub(r'<RelativePath Value="[^"]*" />', f"<RelativePath Value={quoteattr(loc.relative)} />", block, count=1)
        return re.sub(r'<Path Value="[^"]*" />', f"<Path Value={quoteattr(loc.absolute)} />", block, count=1)
    return re.sub(r"<FileRef>.*?</FileRef>", sub, body, flags=re.S)


# ---- what a service asks for --------------------------------------------------------------------

@dataclass
class Plan:
    """The production choices for one service build."""
    config: Path                                   # Config folder (videos, the audio we make)
    template_dir: Path
    transitions: Dict[str, dict] = field(default_factory=dict)     # "<id>|<id>" -> {pad: {...}}
    ltc: dict = field(default_factory=dict)        # {start, fps, restart, out, file}
    videos: List[dict] = field(default_factory=list)   # [{name, out, file}] file inside Config/Videos
    triggers: List[dict] = field(default_factory=list)  # [{name, out, file}] file inside Config/Production
    trigger_off: Dict[str, Dict[str, List[str]]] = field(default_factory=dict)   # track -> item id -> section keys
    countdown: str = ""                            # "" = the item titled Countdown, "none", or a plan item's id
    item_pads: Dict[str, dict] = field(default_factory=dict)   # plan item id -> {in, len, track, root}

    def is_countdown(self, item_id, title: str) -> bool:
        return countdown_matches(self.countdown, item_id, title)

    def countdown_seconds(self) -> Optional[float]:
        """The countdown's length: its longest video file."""
        lens = [media_seconds(Path(self.config) / VIDEOS / v["file"]) for v in self.videos if v.get("file")]
        lens = [x for x in lens if x]
        return max(lens) if lens else None


def chosen(override: dict, name: str, default: str) -> str:
    """A service's file for a track: its own choice ("" = none / made by StemBridge), else the default."""
    return str(override[name] or "") if isinstance(override, dict) and name in override else default


def plan_for(root: Path, state: dict, settings: dict, template: Path) -> Plan:
    from . import layout as paths
    tinfo = template_info(template)
    prod = (state or {}).get("production") or {}
    vids = [dict(v, file=chosen(prod.get("videos"), v["name"], v["file"]) or None) for v in video_tracks(settings, tinfo)]
    trigs = [dict(t, file=chosen(prod.get("trigger_files"), t["name"], t["file"]) or None)
             for t in trigger_tracks(settings, tinfo)]
    lt = ltc_track(settings, tinfo)
    ltc = dict(prod.get("ltc") or {})
    ltc = dict(ltc, out=lt["out"], file=(ltc["file"] if "file" in ltc else lt["file"]) or None)
    off = prod.get("trigger_off") if isinstance(prod.get("trigger_off"), dict) else {}
    return Plan(paths.config_dir(root), Path(template).parent, dict((state or {}).get("transitions") or {}),
                ltc, vids, trigs, off, str(prod.get("countdown") or ""),
                dict((state or {}).get("item_pads") or {}))


def is_countdown(title: str) -> bool:
    return re.search(r"count\s*-?\s*down", title or "", re.I) is not None


def countdown_matches(chosen: str, item_id, title: str) -> bool:
    """Is this plan item the countdown? A service can pick one item, or none; otherwise it's the
    item whose title says countdown."""
    if chosen == "none":
        return False
    if chosen:
        return str(item_id) == chosen
    return is_countdown(title)
