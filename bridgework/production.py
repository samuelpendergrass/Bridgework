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

A service build keeps those groups where they are and fills them: Bridgework makes the LTC and
tone audio (cached in Config/Production), places the countdown files chosen for each video
track, and writes one note per transition pad. Video tracks come from Settings (so there can be
any number of them), each a copy of the template's track of that name, else of its first. A template without
any of these gets them made (rig.add_production).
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
    pads: [names], drum_pad: bool, midi: {MIDI track's name: the MIDI output it goes to}, rig: rig.info}."""
    from . import rig
    from .cues import output_of as midi_out
    ts = template_tracks(xml)
    by_id = {t.id: t for t in ts}
    ltc = next((t for t in ts if is_ltc(t)), None)
    vids = [t for t in ts if is_video(t)]
    return {"ltc": {"name": ltc.name, "out": output_of(ltc.body(xml))} if ltc else None,
            "videos": [{"name": n, "out": output_of(t.body(xml))} for n, t in zip(dedupe([t.name for t in vids]), vids)],
            "triggers": [{"name": t.name, "out": output_of(t.body(xml))} for t in ts if is_trigger(t, by_id)],
            "pads": [t.name for t in ts if is_pad(t, by_id)],
            "rig": rig.info(xml), "drum_pad": any(re.search(r"drum\s*pad", t.name, re.I) for t in ts),
            "midi": {t.name: out for t in ts if t.kind == "MidiTrack" for out in [midi_out(t.body(xml))] if out}}


_INFO: Dict[Tuple[str, float], dict] = {}


def template_info(template: Path) -> dict:
    try:
        key = (str(template), Path(template).stat().st_mtime)
    except OSError:
        return {"ltc": None, "videos": [], "triggers": [], "pads": [], "drum_pad": False, "midi": {}}
    if key not in _INFO:
        try:
            _INFO[key] = info(als.read_als(template))
        except (OSError, ValueError, EOFError):
            _INFO[key] = {"ltc": None, "videos": [], "triggers": [], "pads": [], "drum_pad": False, "midi": {}}
    return _INFO[key]


def clean_db(raw) -> Optional[float]:
    """A track's volume in dB, within Live's fader. None (or anything that isn't a number): as the template has it."""
    try:
        v = float(raw)
    except (TypeError, ValueError):
        return None
    return round(max(si.MIX_DB[0], min(si.MIX_DB[1], v)), 1) if math.isfinite(v) else None


def _track_list(got, fallback: List[dict]) -> List[dict]:
    if isinstance(got, list):
        return [{"name": str(v.get("name") or "").strip(), "out": str(v.get("out") or "").strip(),
                 "file": str(v.get("file") or "").strip(), **({"db": clean_db(v["db"])} if clean_db(v.get("db")) is not None else {})}
                for v in got if isinstance(v, dict) and str(v.get("name") or "").strip()]
    return [dict(v, file="") for v in fallback]


def video_tracks(settings: dict, tinfo: dict) -> List[dict]:
    """The video tracks for every service: Settings' list ({name, out, file}: file = the default
    countdown file in Config/Videos, "" none), else the template's."""
    out = _track_list(settings.get("video_tracks"), tinfo["videos"])
    got = settings.get("video_tracks") if isinstance(settings.get("video_tracks"), list) else []
    pitch = {str(v.get("name") or "").strip(): bool(v.get("pitch")) for v in got if isinstance(v, dict)}
    length = {str(v.get("name") or "").strip(): clean_clock(v.get("length")) for v in got if isinstance(v, dict)}
    part = {str(v.get("name") or "").strip(): v.get("part") for v in got if isinstance(v, dict)}
    first = next((v["file"] for v in out if v.get("file")), "")
    # which countdown file each track plays: 1 = the countdown, 2 = the file that plays with it. Before
    # tracks said so, a track whose own file differed from the first track's played the second file.
    return [dict(v, pitch=pitch.get(v["name"], False), length=length.get(v["name"]),
                 part=part[v["name"]] if part.get(v["name"]) in (1, 2) else (2 if v.get("file") and first and v["file"] != first else 1))
            for v in out]


# ---- countdowns: the files in Config/Videos, and which one each service type plays -----------------
# Settings (Config/settings.json, every Mac):
#   countdowns:      {"<file>": {"length": secs|None, "pitch": bool, "key": "D"|""}}   facts about each file
#   countdown_types: {"<service type id>"|"other": {"default": "<file>"|"", "alternates": ["<file>", ...]}}
# A service records its own choice when it's made (production.countdown_video: "<file>", or "" for none),
# and Video D plays a copy of the countdown unless the service picks another file (production.video_d).

OTHER_TYPE = "other"          # services made in Bridgework (no Planning Center service type)


def _legacy_tracks(settings: dict) -> List[dict]:
    got = settings.get("video_tracks")
    return [v for v in got if isinstance(v, dict)] if isinstance(got, list) else []


def countdown_facts(settings: dict, file: str) -> dict:
    """What's known about one countdown file: {length (its "Ends at", secs or None), pitch (match the
    first song's key), key ("" = from its name or by listening)}. Before countdowns had their own
    settings these lived on the video track that played the file, so that's the fallback."""
    got = (settings.get("countdowns") or {}).get(file) if isinstance(settings.get("countdowns"), dict) else None
    if isinstance(got, dict):
        w = str(got.get("with") or "").strip()
        return {"length": clean_clock(got.get("length")), "pitch": bool(got.get("pitch")), "key": clean_key(got.get("key")),
                "with": w if w != file else ""}
    old = next((v for v in _legacy_tracks(settings) if str(v.get("file") or "").strip() == file), None)
    # before: the first track's file was the countdown, and another track's different file played with it
    files = [str(v.get("file") or "").strip() for v in _legacy_tracks(settings)]
    w = next((f for f in files if f and f != file), "") if files and files[0] == file else ""
    return {"length": clean_clock(old.get("length")) if old else None, "pitch": bool(old and old.get("pitch")), "key": "", "with": w}


def companions(settings: dict, files: List[str]) -> set:
    """The files that play with another countdown (its second file): not countdowns on their own."""
    return {countdown_facts(settings, f)["with"] for f in files} - {""}


def clean_key(raw) -> str:
    """A key typed for a countdown ("D", "Bb", "F#m"): "" when it isn't one."""
    m = re.fullmatch(r"\s*([A-Ga-g])([#b]?)\s*(m|min|minor)?\s*", str(raw or ""))
    if not m:
        return ""
    k = m.group(1).upper() + m.group(2)
    return (k + ("m" if m.group(3) else "")) if k in NOTES else ""


def type_countdowns(settings: dict, type_id: str) -> dict:
    """A service type's countdowns: {default: file ("" = no countdown), alternates: [files]}. A type not
    set up plays what Other plays; before any were set up, what the first video track played (its
    default file), with no alternates."""
    by = settings.get("countdown_types") if isinstance(settings.get("countdown_types"), dict) else {}
    got = by.get(str(type_id or "") or OTHER_TYPE)
    if not isinstance(got, dict):
        got = by.get(OTHER_TYPE)        # a type not set up plays what Other plays
    if isinstance(got, dict):
        alts = [str(f) for f in (got.get("alternates") or []) if isinstance(f, str) and f]
        d = str(got.get("default") or "")
        return {"default": d, "alternates": [f for f in dict.fromkeys(alts) if f != d]}
    first = next((str(v.get("file") or "").strip() for v in _legacy_tracks(settings)), "")
    return {"default": first, "alternates": []}


def service_countdown(state: dict, settings: dict) -> Optional[str]:
    """The countdown a service plays: its own choice, else (made before it had one, with no files of its
    own picked per track) its service type's default. None = it picked files per track (the old way)."""
    prod = (state or {}).get("production") or {}
    if "countdown_video" in prod:
        return str(prod.get("countdown_video") or "")
    if isinstance(prod.get("videos"), dict) and prod["videos"]:
        return None
    return type_countdowns(settings, ((state or {}).get("plan") or {}).get("service_type_id") or "")["default"]


def clean_clock(raw) -> Optional[int]:
    """A length typed as "15:00", "15:30" or seconds -> whole seconds (None = not set)."""
    if raw is None or raw == "":
        return None
    try:
        if isinstance(raw, str) and ":" in raw:
            parts = [float(x) for x in raw.strip().split(":")]
            secs = sum(p * 60 ** (len(parts) - 1 - i) for i, p in enumerate(parts))
        else:
            secs = float(raw)
    except (TypeError, ValueError):
        raise ValueError(f"{raw!r} isn't a length. Use minutes:seconds, like 15:00.")
    if not 1 <= secs <= 6 * 3600:
        raise ValueError("A countdown length must be between 0:01 and 6 hours.")
    return int(round(secs))


def trigger_tracks(settings: dict, tinfo: dict) -> List[dict]:
    """The trigger enables for every service: Settings' list ({name, out, file}: file in
    Config/Production, "" = the tone Bridgework makes), else the template's."""
    return _track_list(settings.get("trigger_tracks"), tinfo["triggers"])


def ltc_track(settings: dict, tinfo: dict) -> dict:
    """{out, file, and name and db when they're set}: out "" = the template's; file "" = LTC made by Bridgework, else a file in
    Config/Production played as it is (one timecode, no hourly restarts)."""
    got = settings.get("ltc") if isinstance(settings.get("ltc"), dict) else {}
    db, name = clean_db(got.get("db")), str(got.get("name") or "").strip()
    return {"out": str(got.get("out") or "").strip(), "file": str(got.get("file") or "").strip(),
            **({"name": name} if name else {}), **({"db": db} if db is not None else {})}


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


def default_pad(pads: List[str], want: str = "") -> Optional[str]:
    """The pad a transition plays unless it picks one: `want` (Settings), else Pad Clouds, else the first."""
    return next((p for w in (want, DEFAULT_PAD) for p in pads if p.lower() == str(w or "").lower()), pads[0] if pads else None)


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


def fade_out(clip: str, length: float) -> str:
    """A fade-out of `length` (the clip's own unit: seconds if unwarped, beats if warped) at the clip's end."""
    clip = re.sub(r'<FadeOutLength Value="[^"]*" />', f'<FadeOutLength Value="{length:.10g}" />', clip, count=1)
    return re.sub(r'<IsDefaultFadeOut Value="[^"]*" />', '<IsDefaultFadeOut Value="false" />', clip, count=1)


def pitched_clip(path: Path, loc: si.FileLocation, clip_id: int, start: float, bpm: float, seconds: float,
                 name: str, steps: int) -> str:
    """The countdown's audio moved `steps` semitones and still in real time: warped, with the
    file's start and end on the beats they fall on at this tempo (so the video stays in sync)."""
    beats = seconds * bpm / 60
    c = plain_clip(path, loc, clip_id, start, start + beats, seconds, name)
    for tag, v in {"LoopStart": 0, "LoopEnd": beats, "OutMarker": beats, "HiddenLoopStart": 0, "HiddenLoopEnd": beats}.items():
        c = re.sub(rf'<{tag} Value="[^"]*" />', f'<{tag} Value="{v:.10g}" />', c, count=1)
    c = re.sub(r'<IsWarped Value="[^"]*" />', '<IsWarped Value="true" />', c, count=1)
    c = re.sub(r'<WarpMode Value="\d+" />', f'<WarpMode Value="{si.WARP_MODE}" />', c)
    c = re.sub(r'<PitchCoarse Value="[^"]*" />', f'<PitchCoarse Value="{steps}" />', c)
    markers = f'<WarpMarker Id="0" SecTime="0" BeatTime="0" /><WarpMarker Id="1" SecTime="{seconds:.17g}" BeatTime="{beats:.17g}" />'
    return re.sub(r"<WarpMarkers>.*?</WarpMarkers>", f"<WarpMarkers>{markers}</WarpMarkers>", c, flags=re.S)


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
    opening: dict = field(default_factory=dict)    # how the countdown leads into the first song (see opening_for)
    countdown_key: str = ""                        # the countdown's key if you say so; else read from the file
    colors: dict = field(default_factory=lambda: dict(si.COLORS_DEFAULT))   # Service defaults > Colours
    loops: Dict[str, List[str]] = field(default_factory=dict)   # plan item id -> section keys AbleSet loops
    output: str = "sends"                          # song groups: "sends" (Sends Only) or "main"
    no_countdown: bool = False                     # the service plays no countdown: the songs' LTC starts at 02
    lyrics_off: Dict[str, List[str]] = field(default_factory=dict)   # plan item id -> section keys with no lyrics
    lyrics_hold: Dict[str, Dict[str, float]] = field(default_factory=dict)   # plan item id -> section key -> beats
    #   its last words stay up past its end, over parts with no lyrics (otherwise lyric_text.hold_after)
    lyric_shift: Dict[str, float] = field(default_factory=dict)  # plan item id -> beats its lyric cues move (+ later)
    cues: dict = field(default_factory=dict)       # plan item id -> device id -> cues this service has instead of the song's
    cue_boards: dict = field(default_factory=dict)   # device id -> the pedalboard this service plays (boards.py)
    cue_presets: dict = field(default_factory=dict)  # plan item id -> device id -> {n, name}: the board's preset for a song
    rig: dict = field(default_factory=dict)        # where the sound and MIDI go (rig.load)
    cue_devices: List[dict] = field(default_factory=list)
    tempo_off: Dict[str, List[str]] = field(default_factory=dict)   # plan item id -> devices its tempo isn't tapped into (taps.py)
    cue_sets: Dict[str, dict] = field(default_factory=dict)   # device id -> this service's {mode, group, lock} (cue_numbers)
    controller: Optional[dict] = None              # the MIDI controller the set is made for (controllers.pick)
    pads_db: float = 0.0                           # every transition's pad, turned up or down together

    def countdown_id(self, pairs):
        return countdown_id(self.countdown, pairs)


    def countdown_seconds(self) -> Optional[float]:
        """The countdown's file length: its longest video file."""
        lens = [media_seconds(Path(self.config) / VIDEOS / v["file"]) for v in self.videos if v.get("file")]
        lens = [x for x in lens if x]
        return max(lens) if lens else None

    def countdown_zero(self, planned: float = 0) -> Tuple[Optional[float], Optional[float]]:
        """(zero point, file length) in seconds: where the countdown's clock reads zero, which is its End,
        and how long its longest file plays. The zero point is the video's own "Ends at" (Production
        tracks), else Planning Center's length for the item, never past the end of the file; with
        neither, the end of the file."""
        timed = [(media_seconds(Path(self.config) / VIDEOS / v["file"]) or 0, v) for v in self.videos if v.get("file")]
        timed = [x for x in timed if x[0]]
        if not timed:
            return None, None
        secs, longest = max(timed, key=lambda x: x[0])
        zero = float(longest.get("length") or planned or 0)
        return (min(zero, secs) if zero > 0 else secs), secs


def chosen(override: dict, name: str, default: str) -> str:
    """A service's file for a track: its own choice ("" = none / made by Bridgework), else the default."""
    return str(override[name] or "") if isinstance(override, dict) and name in override else default


def plan_for(root: Path, state: dict, settings: dict, template: Path) -> Plan:
    from . import controllers, cue_numbers, cues, layout as paths, rig
    tinfo = template_info(template)
    try:
        devices = cues.clean_devices(settings.get("cue_devices"))
    except ValueError:
        devices = []
    prod = (state or {}).get("production") or {}
    vp = prod.get("video_pitch") if isinstance(prod.get("video_pitch"), dict) else {}
    fades = prod.get("video_fade") if isinstance(prod.get("video_fade"), dict) else {}
    cd = service_countdown(state, settings)
    tracks = video_tracks(settings, tinfo)
    vids = []
    for n, v in enumerate(tracks):
        if cd is None:                  # files picked per track, the old way
            f, facts = chosen(prod.get("videos"), v["name"], v["file"]) or None, {"length": v.get("length"), "pitch": v.get("pitch"), "key": ""}
        else:
            # each track plays the countdown (part 1) or the file that plays with it (part 2), unless the
            # service picked another file for that track (production.video_files; video_d: the second track)
            own = prod.get("video_files") if isinstance(prod.get("video_files"), dict) else {}
            if n == 1 and isinstance(prod.get("video_d"), str) and v["name"] not in own:
                own = dict(own, **{v["name"]: prod["video_d"]})
            f = cd if v.get("part") != 2 else countdown_facts(settings, cd)["with"] if cd else ""
            if isinstance(own.get(v["name"]), str):
                f = own[v["name"]]
            f = (f or None) if cd else None
            facts = countdown_facts(settings, f) if f else {"length": None, "pitch": False, "key": ""}
        key = str(prod.get("countdown_key") or "") if f and f == cd else ""
        vids.append(dict(v, file=f, pitch=bool(vp[v["name"]]) if v["name"] in vp else bool(facts["pitch"]),
                         length=facts["length"], key=key or facts["key"], fade=bool(fades.get(v["name"]))))
    trigs = [dict(t, file=chosen(prod.get("trigger_files"), t["name"], t["file"]) or None)
             for t in trigger_tracks(settings, tinfo)]
    lt = ltc_track(settings, tinfo)
    ltc = dict(prod.get("ltc") or {})
    ltc = dict(ltc, out=lt["out"], **{k: lt[k] for k in ("name", "db") if k in lt}, file=(ltc["file"] if "file" in ltc else lt["file"]) or None)
    off = prod.get("trigger_off") if isinstance(prod.get("trigger_off"), dict) else {}
    none = cd == ""
    return Plan(paths.config_dir(root), Path(template).parent, dict((state or {}).get("transitions") or {}),
                ltc, vids, trigs, off, "none" if none else str(prod.get("countdown") or ""),
                dict((state or {}).get("item_pads") or {}),
                opening_for(settings, prod), str(prod.get("countdown_key") or ""), si.clean_colors(settings.get("colors")),
                clean_loops(prod.get("loops")), clean_output(prod.get("output") or settings.get("output")), none,
                clean_loops(prod.get("lyrics_off")), clean_holds(prod.get("lyrics_hold")), clean_shifts(prod.get("lyric_shift")),
                cues.clean_own(prod.get("cues")), *(dict(prod[k]) if isinstance(prod.get(k), dict) else {} for k in ("boards", "cue_presets")),
                rig.load(settings), devices,
                tempo_off=clean_loops(prod.get("tempo_off")), cue_sets=cue_numbers.clean_sets(prod.get("cue_sets")),
                controller=controllers.pick(settings, state), pads_db=clean_db(prod.get("pads_db")) or 0.0)


def clean_holds(raw) -> Dict[str, Dict[str, float]]:
    """How long last words stay up in a service: plan item id -> section key ("Chorus#2") -> beats past its end."""
    out = {}
    for k, v in raw.items() if isinstance(raw, dict) else []:
        mine = {str(s): float(b) for s, b in v.items() if isinstance(b, (int, float)) and not isinstance(b, bool) and b >= 0} \
            if isinstance(v, dict) else {}
        if mine:
            out[str(k)] = mine
    return out


def clean_shifts(raw) -> Dict[str, float]:
    """A service's lyric nudges: plan item id -> beats (eighth notes, within two bars either way)."""
    if not isinstance(raw, dict):
        return {}
    out = {}
    for k, v in raw.items():
        if isinstance(v, (int, float)) and not isinstance(v, bool) and v:
            out[str(k)] = max(-8.0, min(8.0, round(float(v) * 2) / 2))
    return out


def clean_loops(raw) -> Dict[str, List[str]]:
    """A service's looped sections: plan item id -> section keys ("Chorus#2")."""
    if not isinstance(raw, dict):
        return {}
    return {str(k): [str(x) for x in v if isinstance(x, str)] for k, v in raw.items() if isinstance(v, list) and v}


def clean_output(raw) -> str:
    """Where song groups go: "main" or (anything else) "sends"."""
    return "main" if str(raw or "").lower() == "main" else "sends"


COUNTDOWN = re.compile(r"count\s*-?\s*down", re.I)
CALL_TO_WORSHIP = re.compile(r"call\s*(?:to|2)\s*worship", re.I)
OPENING_WORDS = re.compile(r"count\s*-?\s*down|pre\s*-?\s*service|walk\s*-?\s*in|\bvideo\b", re.I)


# an item that is just a video: "Video", "Video - Baptism", "Video | Announcements". "Pre Service Video" is the countdown.
VIDEO_ITEM = re.compile(r"^\s*video\s*(?:[-|\u2013\u2014:].*)?$", re.I)


def is_countdown(title: str) -> bool:
    """Titles found as the countdown on their own: countdown, pre-service, walk-in, video."""
    t = title or ""
    return OPENING_WORDS.search(t) is not None and (COUNTDOWN.search(t) is not None or VIDEO_ITEM.match(t) is None)


def countdown_id(chosen: str, pairs) -> Optional[str]:
    """Which plan item is the countdown. pairs: (id, title) of the items that aren't songs or headers,
    in order. A service can pick one item, or none; otherwise the first titled countdown, else the
    first pre-service, walk-in or video."""
    if chosen == "none":
        return None
    if chosen:
        return next((str(i) for i, _ in pairs if str(i) == chosen), None)
    for rx in (COUNTDOWN, OPENING_WORDS):
        hit = next((str(i) for i, t in pairs if rx.search(t or "") and (rx is COUNTDOWN or is_countdown(t))), None)
        if hit:
            return hit
    return None


# ---- the countdown's key, and leading it into the first song ---------------------------------------

OPENING_DEFAULT = {"mode": "straight", "hold": 180, "pitch": 2, "wait": 3}   # seconds, semitones, seconds
OPENING_MODES = ("straight", "hold", "none")


def opening_for(settings: dict, prod: dict = None) -> dict:
    """The opening preferences: Settings' (Service defaults), each one overridable by a service."""
    out = dict(OPENING_DEFAULT)
    for src in (settings.get("opening"), (prod or {}).get("opening")):
        if not isinstance(src, dict):
            continue
        if src.get("mode") in OPENING_MODES:
            out["mode"] = src["mode"]
        for k, lo, hi in (("hold", 10, 1800), ("pitch", 0, 6), ("wait", 0, 30)):
            try:
                if src.get(k) is not None and src.get(k) != "":
                    out[k] = round(max(lo, min(hi, float(src[k]))) * 2) / 2 if k == "wait" else int(round(max(lo, min(hi, float(src[k])))))
            except (TypeError, ValueError):
                pass
    return out


def clean_opening(raw) -> dict:
    if not isinstance(raw, dict):
        raise ValueError("The opening settings should be a list of choices.")
    out = {}
    if raw.get("mode") is not None:
        if raw["mode"] not in OPENING_MODES:
            raise ValueError("Pick how the countdown leads into the first song.")
        out["mode"] = raw["mode"]
    for k, lo, hi, what in (("hold", 10, 1800, "The pad's length (seconds)"),
                            ("pitch", 0, 6, "The most the countdown is pitched (semitones)"),
                            ("wait", 0, 30, "The pause before a key-change pad (seconds)")):
        if raw.get(k) is None or raw.get(k) == "":
            continue
        try:
            v = float(raw[k])
        except (TypeError, ValueError):
            raise ValueError(f"{what} must be a number.")
        if not lo <= v <= hi:
            raise ValueError(f"{what} must be between {lo} and {hi}.")
        out[k] = round(v * 2) / 2 if k == "wait" else int(round(v))
    return out


KEY_NAME = re.compile(r"(?:[-\u2013_(\[]|\b(?i:in|key|key of)\b)\s*([A-G][#b]?)(m|min|minor)?\s*[)\]]?\s*$")
NAMES = ["C", "Db", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"]


def key_from_name(filename: str) -> Optional[str]:
    """A key written at the end of a file's name: "last song - D", "Countdown (Bb)", "walk-in in Em"."""
    m = KEY_NAME.search(Path(filename).stem)
    if not m or m.group(1) not in NOTES:
        return None
    return m.group(1) + ("m" if m.group(2) else "")


def key_pc(key: str) -> Optional[int]:
    """A key as one of 12 tonal centres; a minor key counts as its relative major."""
    m = re.match(r"\s*([A-G][b#]?)(m(?!aj)|min)?", key or "")
    if not m or m.group(1) not in NOTES:
        return None
    return (NOTES[m.group(1)] + (3 if m.group(2) else 0)) % 12


def key_steps(src: str, dst: str) -> Optional[int]:
    """Semitones to move the key `src` to `dst`: -5 .. +6 (None when either isn't a key)."""
    a, b = key_pc(src), key_pc(dst)
    if a is None or b is None:
        return None
    d = (b - a) % 12
    return d - 12 if d > 6 else d


_MAJOR = [6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88]
_MINOR = [6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17]
_KEYS: Dict[tuple, Optional[str]] = {}


def detect_key(path: Path, windows: int = 36) -> Optional[str]:
    """The key of a WAV recording, by listening: a handful of short stretches spread through the
    file, their pitch-class energy matched against major and minor key profiles. None when it
    can't tell (not a WAV, or nothing clearly tonal). It's a guess; a person can correct it."""
    import array
    import wave
    path = Path(path)
    try:
        st = path.stat()
        memo = (str(path), st.st_mtime_ns, st.st_size)
    except OSError:
        return None
    if memo in _KEYS:
        return _KEYS[memo]
    key = None
    try:
        with wave.open(str(path)) as w:
            n, rate, ch, sw = w.getnframes(), w.getframerate(), w.getnchannels(), w.getsampwidth()
            if sw not in (2, 3, 4) or n < rate * 4:
                raise ValueError("unsupported")
            f = max(1, rate // 4000)
            frame = 2048
            span = frame * f
            chroma = [0.0] * 12
            hann = [0.5 - 0.5 * math.cos(2 * math.pi * i / (frame - 1)) for i in range(frame)]
            sr = rate / f
            coefs = [(m % 12, 2 * math.cos(2 * math.pi * (440.0 * 2 ** ((m - 69) / 12)) / sr)) for m in range(36, 85)]
            for k in range(windows):
                start = int((n - span) * (k + 0.5) / windows)
                w.setpos(max(0, start))
                raw = w.readframes(span)
                if sw == 2:
                    a = array.array("h"); a.frombytes(raw[: len(raw) // 2 * 2])
                    vals = list(a)
                elif sw == 4:
                    a = array.array("i"); a.frombytes(raw[: len(raw) // 4 * 4])
                    vals = [x / 65536 for x in a]
                else:
                    vals = [int.from_bytes(raw[i:i + 3], "little", signed=True) / 256 for i in range(0, len(raw) - 2, 3)]
                if ch > 1:
                    vals = [sum(vals[i:i + ch]) / ch for i in range(0, len(vals) - ch + 1, ch)]
                if len(vals) < span:
                    continue
                x = [sum(vals[i * f:(i + 1) * f]) / f * hann[i] for i in range(frame)]
                if max(abs(v) for v in x) < 8:
                    continue                                    # silence
                for pc, c in coefs:
                    s1 = s2 = 0.0
                    for v in x:
                        s1, s2 = v + c * s1 - s2, s1
                    chroma[pc] += math.sqrt(max(0.0, s1 * s1 + s2 * s2 - c * s1 * s2))
            tot = sum(chroma)
            if tot > 0:
                chroma = [v / tot for v in chroma]
                best = (-2.0, None)
                mean = sum(chroma) / 12
                for tonic in range(12):
                    for prof, minor in ((_MAJOR, False), (_MINOR, True)):
                        p = [prof[(i - tonic) % 12] for i in range(12)]
                        pm = sum(p) / 12
                        num = sum((chroma[i] - mean) * (p[i] - pm) for i in range(12))
                        den = math.sqrt(sum((chroma[i] - mean) ** 2 for i in range(12)) * sum((p[i] - pm) ** 2 for i in range(12)))
                        r = num / den if den else -1
                        if r > best[0]:
                            best = (r, NAMES[tonic] + ("m" if minor else ""))
                if best[0] >= 0.6:
                    key = best[1]
    except OSError:
        return None          # couldn't read it just now (e.g. still downloading from the Drive): try again next time
    except (wave.Error, EOFError, ValueError):
        key = None
    _KEYS[memo] = key
    return key


def file_key(path: Path, named: str = None) -> Tuple[Optional[str], str]:
    """(key, where it came from): written in the file's name, or heard in the audio."""
    k = key_from_name(named or Path(path).name)
    if k:
        return k, "its name"
    k = detect_key(path)
    return (k, "listening to it") if k else (None, "")


def opening_files(plan, song_key: str, op: dict = None):
    """The countdown's video files against the first song's key: ([file info], whether the pad
    into the song is a key change)."""
    op = op or dict(plan.opening or OPENING_DEFAULT)
    files = []
    for v in plan.videos:
        if not v.get("file"):
            continue
        f = Path(plan.config) / VIDEOS / v["file"]
        k, src = (v["key"], "your choice") if v.get("key") else file_key(f, v["file"])
        files.append({"track": v["name"], "file": v["file"], "key": k, "source": src, "pitch": bool(v.get("pitch")),
                      "steps": key_steps(k, song_key) if k else None})
    limit = int(op.get("pitch", 2))
    for fl in files:
        fl["applied"] = fl["steps"] if fl["pitch"] and fl["steps"] is not None and abs(fl["steps"]) <= limit else 0
    # only the videos set to match the key count: they are the ones that carry the music the pad has to
    # blend with. A video left unpitched is none of the pad's business.
    ref = next((fl for fl in files if fl["pitch"] and fl["key"]), None)
    kc = bool(ref and ref["steps"] and ref["steps"] != ref["applied"])
    return files, kc


def countdown_sound(plan, planned: float = 0, opening: Optional[dict] = None) -> Optional[dict]:
    """What the countdown plays, for the Service editor: its files, the semitones the set moves each (`opening`,
    from opening_info, knows the first song's key) and the zero point in them. None when it plays nothing."""
    zero, secs = plan.countdown_zero(planned)
    if not zero:
        return None
    plays = [(f["file"], f["applied"]) for f in (opening or {}).get("files", [])] or [(v["file"], 0) for v in plan.videos if v.get("file")]
    return {"zero": round(zero, 3), "secs": round(secs, 3), "files": [{"file": f, "applied": n} for f, n in dict.fromkeys(plays)]}


def listen_audio(config: Path, name: str, steps: int = 0) -> Optional[Path]:
    """listen_sound, moved by `steps` semitones as the set moves it to the first song's key (made once and kept
    like the rest)."""
    src = listen_sound(config, name)
    if src is None or not steps:
        return src
    import hashlib
    import tempfile
    from . import rehearsal
    st = src.stat()
    tag = hashlib.sha1(f"{src}|{st.st_mtime_ns}|{st.st_size}|{steps}".encode()).hexdigest()[:16]
    out = Path(tempfile.gettempdir()) / "bridgework-countdown" / f"{src.stem}-{tag}.wav"
    if not out.exists():
        data = rehearsal.pitch(src.read_bytes(), steps, fast=True)
        out.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=out.parent, delete=False) as f:      # complete, or not there at all
            f.write(data)
        Path(f.name).replace(out)
    return out


def listen_sound(config: Path, name: str) -> Optional[Path]:
    """A countdown file's sound as a WAV the browser can play, for the Service editor's Listen: a WAV as it is,
    anything else (a .mov, .mp4 or AIFF) made once into a WAV (macOS afconvert, else ffmpeg) and kept until the
    file changes. None when it isn't one of Config/Videos' files or this Mac can't read it."""
    import hashlib
    import shutil
    import subprocess
    import tempfile
    if name not in video_files(Path(config)):
        return None
    src = Path(config) / VIDEOS / name
    if src.suffix.lower() == ".wav":
        return src if src.is_file() else None
    try:
        tag = hashlib.sha1(f"{src}|{src.stat().st_mtime_ns}|{src.stat().st_size}".encode()).hexdigest()[:16]
    except OSError:
        return None
    out = Path(tempfile.gettempdir()) / "bridgework-countdown" / f"{src.stem}-{tag}.wav"
    if out.exists():
        return out
    out.parent.mkdir(parents=True, exist_ok=True)
    tools = []
    if shutil.which("afconvert") or Path("/usr/bin/afconvert").exists():
        tools.append(["afconvert", "-f", "WAVE", "-d", "LEI16@44100", str(src), str(out)])
    if shutil.which("ffmpeg"):
        tools.append(["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), "-vn", "-ar", "44100", "-c:a", "pcm_s16le", str(out)])
    for cmd in tools:
        try:
            if subprocess.run(cmd, capture_output=True, timeout=300).returncode == 0 and out.exists():
                return out
        except (OSError, subprocess.SubprocessError):
            continue
        out.unlink(missing_ok=True)
    return None


PAD_SECONDS = 150            # of a pad's recording kept for Listen; the page loops it for a longer pad


def pad_sample(template: Path, name: str = "", default: str = "") -> Optional[Tuple[Path, int]]:
    """(recording, the note it's recorded at) of one of the template's pads: `name`, or the default pad when the
    template has no such pad. None when that pad's instrument plays no audio file that's there."""
    from html import unescape
    try:
        xml = als.read_als(template)
    except (OSError, ValueError, EOFError):
        return None
    ts = template_tracks(xml)
    by_id = {t.id: t for t in ts}
    pads = [t for t in ts if is_pad(t, by_id)]
    want = name if name in [t.name for t in pads] else default_pad([t.name for t in pads], default)
    track = next((t for t in pads if t.name == want), None)
    for part in re.findall(r"<MultiSamplePart\b.*?</MultiSamplePart>", track.body(xml), re.S) if track else []:
        ref = re.search(r"<FileRef>.*?</FileRef>", part, re.S)
        root = re.search(r'<RootKey Value="(\d+)" />', part)
        if not ref or not root:
            continue
        places = [re.search(rf'<{k} Value="([^"]*)" />', ref.group(0)) for k in ("RelativePath", "Path")]
        for m in places:
            if m and m.group(1):
                f = Path(template).parent / unescape(m.group(1))          # an absolute path stands as it is
                if f.is_file():
                    return f, int(root.group(1))
    return None


def _pad_cache() -> Path:
    return Path.home() / "Library" / "Application Support" / "Bridgework" / "Pads"


def _wav_start(src: Path, out: Path) -> bool:
    """Copy the first PAD_SECONDS of a WAV; False when it isn't one Python can read."""
    import wave
    try:
        with wave.open(str(src)) as r, wave.open(str(out), "wb") as w:
            w.setnchannels(r.getnchannels())
            w.setsampwidth(r.getsampwidth())
            w.setframerate(r.getframerate())
            w.writeframes(r.readframes(PAD_SECONDS * r.getframerate()))
        return True
    except (wave.Error, EOFError):
        return False


def pad_audio(template: Path, name: str = "", default: str = "") -> Optional[Tuple[Path, int]]:
    """(WAV, its note) for Listen: the start of the recording the Live set's pad plays. The recordings are long
    and on Google Drive, so a short copy is made once and kept on this Mac until the file changes. None when
    there's none or it can't be read (the page then plays its own soft synth)."""
    import hashlib
    import shutil
    import subprocess
    import tempfile
    got = pad_sample(template, name, default)
    if not got:
        return None
    src, root = got
    try:
        st = src.stat()
        tag = hashlib.sha1(f"{src}|{st.st_mtime_ns}|{st.st_size}|{PAD_SECONDS}".encode()).hexdigest()[:16]
        out = _pad_cache() / f"{tag}.wav"
        if out.is_file():
            return out, root
        out.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="bridgework-pad-") as d:
            whole, short = Path(d) / "whole.wav", Path(d) / "short.wav"
            done = _wav_start(src, short)
            tool = shutil.which("afconvert") or ("/usr/bin/afconvert" if Path("/usr/bin/afconvert").exists() else None)
            cmds = [[tool, "-f", "WAVE", "-d", "LEI16@44100", str(src), str(whole)]] if tool else []
            if shutil.which("ffmpeg"):
                cmds.append(["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), "-vn", "-ar", "44100",
                             "-c:a", "pcm_s16le", str(whole)])
            for cmd in cmds:
                if done:
                    break
                try:
                    done = subprocess.run(cmd, capture_output=True, timeout=300).returncode == 0 and _wav_start(whole, short)
                except subprocess.SubprocessError:
                    continue
            if not done:
                return None
            part = out.with_name(f".{Path(d).name}.part")          # complete, or not there at all
            try:
                shutil.copyfile(short, part)
                part.replace(out)
            finally:
                part.unlink(missing_ok=True)
        return out, root
    except OSError:
        return None


def opening_info(plan, segs) -> Optional[dict]:
    """How the countdown leads into the first song for this service: the countdown item and the
    song after it, the countdown's key against the song's, and the pad to bridge them."""
    items = [sg for sg in segs if not sg.song]
    cid = plan.countdown_id([(sg.item.id, sg.item.title) for sg in items])
    if cid is None:
        return None
    i = next((n for n, sg in enumerate(segs) if str(sg.item.id) == cid), None)
    if i is None or i + 1 >= len(segs):
        return None
    cd, via = segs[i], None
    if segs[i + 1].song:
        first = segs[i + 1]
    elif i + 2 < len(segs) and segs[i + 2].song and CALL_TO_WORSHIP.search(segs[i + 1].item.title):
        # Planning Center lists the call to worship: it is the pad's hold, whatever the default says
        via, first = segs[i + 1], segs[i + 2]
    else:
        return None
    op = dict(plan.opening or OPENING_DEFAULT)
    if via:
        op["mode"] = "hold"
    song_key = first.item.key or first.song.song.key or ""
    files, kc = opening_files(plan, song_key, op)
    limit = int(op.get("pitch", 2))
    # The countdown's End is its zero point: where the clock reads zero (the video's "Ends at", else Planning
    # Center's length). The song and the pad are timed from there; whatever the file plays after it is the
    # tail, which the pad (same key) plays under. The tail is shown, never used for timing.
    overlap, vsecs, cd_len, zero = 0.0, 0.0, 0, None
    if first.song:
        zero, vsecs = plan.countdown_zero(getattr(cd.item, "seconds", 0) or 0)
        vsecs = vsecs or 0.0
        timed = [v for v in plan.videos if v.get("file")]
        lv = max(timed, key=lambda v: media_seconds(Path(plan.config) / VIDEOS / v["file"]) or 0) if timed else {}
        cd_len = (lv.get("length") or getattr(cd.item, "seconds", 0) or 0) if vsecs else 0
        tail = getattr(cd, "tail_end", None)
        if tail is not None:
            overlap = max(0.0, min(64.0, round((tail - cd.end) / 4 * 8) / 8))
    pad = None
    if op.get("mode") in ("straight", "hold"):
        pad = ({"in": 0, "out": 2, "fade": "short", "root": "next"} if kc else
               {"in": 0, "out": 2, "fade": "slow", "root": "next"})
    return {"countdown": cid, "first": str(first.item.id), "via": str(via.item.id) if via else None,
            "key": f"{cid}|{(via or first).item.id}", "mode": op.get("mode"),
            "song_key": song_key, "files": files, "kc": kc, "pad": pad, "limit": limit, "overlap": overlap,
            "zero": round(zero, 3) if zero else 0, "video_secs": round(vsecs), "cd_len": round(cd_len or 0), "room": round((cd.end - cd.start) * 60 / first.song.bpm) if first.song and first.song.bpm else 0}
