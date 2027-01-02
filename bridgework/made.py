"""Songs without a MultiTracks download ("no tracks"): an older song, or a tag, that's scheduled in
Planning Center but has no stems. It is a song folder in the Library like any other:

    Library/<Title>-No Tracks-<Key>-<BPM>bpm/
        Bridgework/made.json         what the song is: tempo, key, meter, sections and their bars
        MultiTracks/Click Track.wav  made from Config/Guide/Met (or a plain synthesized click)
        MultiTracks/Guide.wav        made from the guide library in Config/Guide (a count-in, then
                                     each section's name in the bar before it)

So the Song editor plays it (and lyrics can be tapped to it), arrangements, mixes and services work
as for any song, and Planning Center finds it by title. Changing the sections writes the files again.
"""
from __future__ import annotations

import array
import math
import re
import shutil
import subprocess
import sys
import tempfile
import wave
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from . import shared
from . import song_import as si

FILE = "made.json"
RATE = 44100
COUNT_IN_BARS = 2
DEFAULT_BARS = 8
DEFAULT_VOICE = "English - Female"
GUIDE = "Guide"                           # Config/Guide
TAG = "No Tracks"                         # the "album" part of the folder name


# ---- the description ------------------------------------------------------------------------------

def path(folder: Path) -> Path:
    return Path(folder) / si.OUTPUT_FOLDER / FILE


def is_made(folder: Path) -> bool:
    if path(folder).is_file():
        return True
    # a song without tracks has no MultiTrack.als to give it away, so its folder from an earlier
    # name of the app ("StemBridge/") has to be moved here, or it never looks like a song at all
    return si.move_old_output(folder) and path(folder).is_file()


def clean(raw: dict) -> dict:
    """{"title", "key", "bpm", "numerator": 4, "denominator": 4, "count_in": bars, "sections": [{"name", "bars"}],
    "voice", "click_unit"}. The meter is written as it's counted (6/8, 12/8, 5/4, 9/4); "bpm" is in the meter's
    own note (eighths for x/8, as charts give it). The rest of Bridgework counts in quarter notes: `song()` turns
    a 6/8 bar into 3 quarter beats and 180 eighths into 90. "click_unit" is what the click counts (eighths,
    quarters, dotted quarters or halves), whatever the meter.
    A section may also have "beats": its last bar's beats (in the meter's note) when that bar is odd (a 5/4 bar ending a 4/4 Chorus,
    a 2/4 push), "click": false where the click is silent (an Ending, by default), "linked": false when it's
    edited on its own instead of with the sections of the same name.
    Every section has an "id" that stays with it when it's moved, so what points at a section by its place in the
    song (lyrics, timing, an arrangement's part chosen by hand, a take) can follow it (`section_moves`). A section
    without one (new, or from an older made.json) gets the next free "s<n>", in order."""
    raw = raw if isinstance(raw, dict) else {}
    title = re.sub(r"\s+", " ", str(raw.get("title") or "")).strip()[:80]
    if not title:
        raise ValueError("Give the song a title.")
    if re.search(r'[/\\:*?"<>|]', title):
        raise ValueError("A title can't contain / \\ : * ? \" < > |")
    key = str(raw.get("key") or "").strip()
    if key and not re.fullmatch(r"[A-G][b#]?m?", key):
        raise ValueError(f"{key!r} isn't a key (e.g. G, Bb, F#m).")
    try:
        bpm = round(float(raw.get("bpm") or 0) * 100) / 100
    except (TypeError, ValueError):
        bpm = 0
    if not 30 <= bpm <= 240:
        raise ValueError("The tempo should be between 30 and 240 BPM.")
    secs = []
    for s in raw.get("sections") or []:
        name = re.sub(r"\s+", " ", str((s or {}).get("name") or "")).strip()[:40]
        try:
            bars = int(round(float((s or {}).get("bars") or 0)))
        except (TypeError, ValueError):
            bars = 0
        if name and 1 <= bars <= 128:
            sec = {"name": name, "bars": bars}
            f, fi = (s or {}).get("fade"), (s or {}).get("fadein")      # the reference and custom tracks fade here
            if f == "all" or isinstance(f, int) and not isinstance(f, bool) and 0 < f <= 200:
                sec["fade"] = f
            if fi in ("all", "pre") or isinstance(fi, int) and not isinstance(fi, bool) and 0 < fi <= 200:
                sec["fadein"] = fi
            b = (s or {}).get("beats")
            if isinstance(b, (int, float)) and not isinstance(b, bool) and 1 <= int(b) <= 15:
                sec["beats"] = int(b)
            click = (s or {}).get("click")
            if isinstance(click, bool) and click != click_by_default(name):
                sec["click"] = click               # only when it isn't the default (off in an Ending, else on)
            if (s or {}).get("linked") is False:
                sec["linked"] = False
            sid = (s or {}).get("id")
            if isinstance(sid, str) and re.fullmatch(r"[a-z0-9]{1,12}", sid):
                sec["id"] = sid
            secs.append(sec)
    used = set()
    for sec in secs:
        if sec.get("id") in used:
            del sec["id"]                          # a copy keeps its section's id: it gets its own
        elif "id" in sec:
            used.add(sec["id"])
    k = 1
    for sec in secs:
        if "id" not in sec:
            while f"s{k}" in used:
                k += 1
            sec["id"] = f"s{k}"
            used.add(sec["id"])
    if not secs:
        raise ValueError("Add at least one section.")
    meter, den = parse_meter(raw.get("meter") or f"{raw.get('numerator') or 4}/{raw.get('denominator') or 4}")
    for sec in secs:
        if sec.get("beats") == meter:
            del sec["beats"]                       # an ordinary last bar
    count = int(raw.get("count_in", COUNT_IN_BARS)) if str(raw.get("count_in", "")).strip() != "" else COUNT_IN_BARS
    unit = raw.get("click_unit")
    if unit not in click_units(meter, den):
        unit = default_click_unit(meter, den)
    groups = str(raw.get("guide_groups") or "")
    if groups == "eighth":
        groups = "full"
    if groups not in guide_group_options(meter, den):
        groups = default_guide_groups(meter, den)
    return {"title": title, "key": key, "bpm": bpm, "numerator": meter, "denominator": den,
            "count_in": max(0, min(4, count)), "sections": secs[:60], "voice": str(raw.get("voice") or DEFAULT_VOICE)[:80],
            "full_count": bool(raw.get("full_count")), "click_unit": unit,
            **({"guide_groups": groups} if groups else {})}


UNITS = {"eighth": 0.5, "quarter": 1.0, "dotted": 1.5, "half": 2.0}       # in quarter notes


def parse_meter(text) -> Tuple[int, int]:
    """'6/8' -> (6, 8). 2 to 15 beats of quarter or eighth notes."""
    m = re.fullmatch(r"\s*(\d{1,2})\s*/\s*(\d)\s*", str(text or ""))
    num, den = (int(m.group(1)), int(m.group(2))) if m else (0, 0)
    if den not in (4, 8) or not 2 <= num <= 15:
        raise ValueError("Type the meter as beats / note, like 4/4, 5/4, 9/4, 6/8 or 12/8 (2 to 15 beats, /4 or /8).")
    return num, den


def bar_quarters(num: int, den: int) -> float:
    """A bar's length in quarter notes (6/8 -> 3, 7/8 -> 3.5)."""
    return num * 4 / den


def click_units(num: int, den: int) -> List[str]:
    """What the click can count in this meter: units that divide the bar evenly."""
    bar = bar_quarters(num, den)
    return [u for u, q in UNITS.items() if abs(bar / q - round(bar / q)) < 1e-9 and bar / q >= 1
            and not (den == 4 and u == "dotted")]


def default_click_unit(num: int, den: int) -> str:
    """Quarters in x/4; the dotted-quarter pulse in 6/8, 9/8, 12/8; else eighths."""
    if den == 4:
        return "quarter"
    return "dotted" if num % 3 == 0 else "eighth"


# ---- how the Guide counts a bar --------------------------------------------------------------------------------
# Any meter: Full (a count on every beat of the meter's note), or the bar split in 1/2, 1/3 or 1/4 (one count each
# part: 6/8's 1/2 says "1, 2" on eighths 1 and 4, its 1/3 "1, 2, 3" on 1, 3, 5; 4/4's 1/2 "1, 2" on beats 1 and 3).
# A meter that can't split evenly (5/8, 7/8, 5/4) groups its beats in twos and threes instead (7/8: 2+2+3).
# Stored as the parts' sizes ("3+3") or "full". The usual one: x/8 by its dotted-quarter pulse (6/8: 1/2,
# 9/8: 1/3, 12/8: 1/4), an uneven x/8 as 2+2+3, x/4 Full.
FRACTIONS = (2, 3, 4)


def guide_group_options(num: int, den: int) -> List[str]:
    """How the Guide can count this meter's bar, the usual one first."""
    out = [default_guide_groups(num, den)]
    out += ["+".join([str(num // k)] * k) for k in FRACTIONS if num % k == 0 and num // k > 1]
    if not any(num % k == 0 and num // k > 1 for k in FRACTIONS) and num >= 5:   # can't split evenly: twos and a three
        twos = (num - 3) // 2 if num % 2 else 0
        if num % 2:
            for at in range(twos, -1, -1):
                out.append("+".join(["2"] * at + ["3"] + ["2"] * (twos - at)))
    out.append("full")
    return list(dict.fromkeys(out))


def default_guide_groups(num: int, den: int) -> str:
    if den == 8 and num % 3 == 0 and num > 3:
        return "+".join(["3"] * (num // 3))                    # the dotted-quarter pulse
    if den == 8 and num % 2 and num >= 5:
        return "+".join(["2"] * ((num - 3) // 2) + ["3"])      # 2+2+3
    return "full"


def guide_ticks(spec: dict, length: float) -> List[float]:
    """Where the Guide's counts go in a bar of this length (quarter notes from its downbeat): the start of each part
    of the bar (an odd bar's parts stop where it does), or every beat for Full."""
    unit = 4 / (spec.get("denominator") or 4)
    g = spec.get("guide_groups") or default_guide_groups(spec.get("numerator") or 4, spec.get("denominator") or 4)
    sizes = [1] * 64 if g == "full" else [int(x) for x in g.split("+")]
    out, at = [], 0
    for size in sizes:
        if at * unit >= length - 1e-9:
            break
        out.append(at * unit)
        at += size
    return out


def straight_words(k: int) -> List[str]:
    """A bar's `k` counts: "1", "2", "3" and on."""
    return [str(i + 1) for i in range(k)]


def grouped_words(k: int, num: int, den: int) -> List[str]:
    """A bar counted in its groups, for numbers past the ones there are recordings of: 9/8 is "1 2 3, 2 2 3, 3 2 3",
    each group starting with its own number. Groups are the meter's usual ones, else threes, else fours."""
    g = default_guide_groups(num, den)
    if g != "full":
        sizes = [int(x) for x in g.split("+")]
    else:
        sizes = [3] * (num // 3) if num % 3 == 0 else [3, 2] if num == 5 else [4] * (num // 4) + ([num % 4] if num % 4 else [])
    out: List[str] = []
    at = 0
    while len(out) < k:
        out += [str(at + 1)] + [str(i) for i in range(2, sizes[at % len(sizes)] + 1)]
        at += 1
    return out[:k]


def count_words(k: int, num: int, den: int, lib: Dict[str, Path], full: bool = True) -> List[str]:
    """What a bar's `k` counts say with these recordings: straight through, or in groups when a number of a Full
    count has none. Straight when neither can be said."""
    words = straight_words(k)
    if full and not all(w in lib for w in words[1:]):
        grouped = grouped_words(k, num, den)
        if all(w in lib for w in grouped[1:]):
            return grouped
    return words


def count_bar(cue, lib: Dict[str, Path], ticks: List[float], words: List[str]) -> List[Tuple[float, Optional[Path]]]:
    """A full count into something, as (where in the bar, what's said): its name ("Chorus", or "1" when it has none),
    then the bar's other counts."""
    return [(at, lib.get(w) if k else cue or lib.get("1")) for k, (at, w) in enumerate(zip(ticks, words))]


def spec_words(spec: dict, k: int, lib: Dict[str, Path]) -> List[str]:
    """What a bar's `k` counts say in a song without tracks."""
    num, den = spec.get("numerator") or 4, spec.get("denominator") or 4
    return count_words(k, num, den, lib, (spec.get("guide_groups") or default_guide_groups(num, den)) == "full")


def section_moves(old: dict, new: dict) -> Optional[Dict[int, int]]:
    """How the song's sections moved between two versions of made.json, as {old index: new index} in the song's
    own section list (the count-in counts, as in si.source_sections). Sections that were deleted aren't in it.
    None when nothing points anywhere else (only lengths, names or the like changed)."""
    if not old or not new:
        return None
    off_old, off_new = (1 if old.get("count_in") else 0), (1 if new.get("count_in") else 0)
    where = {s["id"]: j for j, s in enumerate(new["sections"])}
    moves = {i + off_old: where[s["id"]] + off_new for i, s in enumerate(old["sections"]) if s["id"] in where}
    if off_old and off_new:
        moves[0] = 0
    if len(moves) == len(old["sections"]) + off_old and all(a == b for a, b in moves.items()):
        return None
    return moves


def click_by_default(name: str) -> bool:
    """The click plays in a section unless it's the song's Ending or Outro (or set otherwise)."""
    return not re.match(r"\s*(ending|end|outro)\b", str(name or ""), re.I)


def click_on(sec: dict) -> bool:
    """Whether the click plays in this section."""
    return bool(sec.get("click", click_by_default(sec.get("name"))))


def click_chosen(song, beat: float) -> bool:
    """Whether the section starting at this beat of a song without tracks had its click switched on by hand where
    it's off by default (an Ending)."""
    spec = load(song.folder) if is_made(song.folder) else None
    if spec is None:
        return False
    secs = song.sections[1 if spec["count_in"] else 0:]
    return any(x.get("click") is True and abs(s.time - beat) < 1e-6 for x, s in zip(spec["sections"], secs))


def section_quarters(spec: dict, sec: dict) -> float:
    """How long a section is in quarter notes: its bars, the last one `beats` long when that's set."""
    num, q = spec["numerator"], 4 / spec.get("denominator", 4)
    return ((sec["bars"] - 1) * num + int(sec.get("beats") or num)) * q


def bars_of(spec: dict) -> List[Tuple[float, float, bool, int]]:
    """Every bar of the song, count-in included, as (start, length, click plays, beats in the meter's note);
    start and length in quarter notes."""
    num, q = spec["numerator"], 4 / spec.get("denominator", 4)
    out, t = [], 0.0
    for _ in range(spec["count_in"]):
        out.append((t, num * q, True, num))
        t += num * q
    for s in spec["sections"]:
        on = click_on(s)
        for k in range(s["bars"]):
            b = int(s.get("beats") or num) if k == s["bars"] - 1 else num
            out.append((t, b * q, on, b))
            t += b * q
    return out


def click_ticks(spec: dict, length: float) -> List[float]:
    """Where the click sounds in a bar of this length (quarter notes from its downbeat): every click unit; an odd
    bar the unit doesn't divide restarts the count on each downbeat."""
    u = UNITS.get(spec.get("click_unit") or "", 1.0)
    out, k = [], 0
    while k * u < length - 1e-9:
        out.append(k * u)
        k += 1
    return out


def meter_label(spec: dict, beats: int = None) -> str:
    return f"{spec['numerator'] if beats is None else beats}/{spec.get('denominator', 4)}"


def odd_bars(folder: Path) -> List[Tuple[float, float, str, str]]:
    """(start, length, its meter, the song's meter) of each odd bar (a 5/4 bar in a 4/4 song), quarter notes,
    for the Live set's time signature."""
    spec = load(folder)
    if spec is None:
        return []
    return [(t, n, meter_label(spec, b), meter_label(spec)) for t, n, _, b in bars_of(spec) if b != spec["numerator"]]


def load(folder: Path) -> Optional[dict]:
    import json
    try:
        data = shared.upgrade(path(folder), json.loads(path(folder).read_text(encoding="utf-8")))
        return clean(data)
    except (OSError, ValueError):
        return None


def folder_name(spec: dict) -> str:
    return f"{spec['title']}-{TAG}-{spec['key'] or 'C'}-{spec['bpm']:.2f}bpm"


def sections_from(sequence: List[str]) -> List[dict]:
    """Planning Center's section order as this song's sections (8 bars each to start with); a name
    played again (a second Chorus) stays one entry each time, so every time through has its bars."""
    return [{"name": n, "bars": DEFAULT_BARS} for n in sequence if str(n).strip()]


def apply_fades(song: si.Song, placements: List[si.Placement]) -> List[si.Placement]:
    """The fades set on each section, put on the song's straight-through placements. They act on the reference
    and the custom tracks; the Click and Guide never fade."""
    from . import arrange
    spec = load(song.folder)
    if spec is None:
        return placements
    body = [p for p in placements if not si.is_count_in(p.name)]
    for p, sec in zip(body, spec["sections"]):
        p.fade = arrange.item_fade(sec, p.src_end - p.src_start, song.numerator)
        p.fade_in, p.pre = arrange.item_fade_in(sec, p.src_end - p.src_start, song.numerator)
    return placements


def song(folder: Path) -> si.Song:
    """The song as the rest of Bridgework reads it."""
    folder = Path(folder)
    spec = load(folder)
    if spec is None:
        raise ValueError(f"{folder.name}: its {FILE} can't be read")
    n = bar_quarters(spec["numerator"], spec["denominator"])
    n = int(n) if n == int(n) else n
    t = float(spec["count_in"] * n)
    sections = [si.Section("Count Off", 0.0)] if t else []
    for s in spec["sections"]:
        sections.append(si.Section(s["name"], t))
        t += section_quarters(spec, s)
    sections.append(si.Section("", t))                      # the end marker
    length = t + n                                          # a bar of room after the last section
    stems = []
    for name in ("Click Track", "Guide"):
        f = folder / "MultiTracks" / f"{name}.wav"
        frames = 0
        try:
            with wave.open(str(f)) as w:
                frames = w.getnframes()
        except (OSError, wave.Error, EOFError):
            pass
        stems.append(si.Stem(name, f.name, frames=frames, rate=RATE, size=f.stat().st_size if f.exists() else 0,
                             color=13))
    s = si.Song(folder, spec["title"], spec["key"], spec["bpm"] * 4 / spec["denominator"], n, stems, sections,
                length=length, meter=meter_label(spec))
    si.route(s, {})
    return s


# ---- audio ------------------------------------------------------------------------------------------

def _decode(src: Path, cache: Path) -> Optional[Path]:
    """An mp3/m4a as a WAV (macOS afconvert, else ffmpeg), cached; None if neither can."""
    out = cache / (src.stem + ".wav")
    if out.exists() and out.stat().st_mtime >= src.stat().st_mtime:
        return out
    cache.mkdir(parents=True, exist_ok=True)
    tools = []
    if shutil.which("afconvert") or Path("/usr/bin/afconvert").exists():
        tools.append(["afconvert", "-f", "WAVE", "-d", "LEI16@44100", str(src), str(out)])
    if shutil.which("ffmpeg"):
        tools.append(["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), "-ar", str(RATE), "-ac", "1",
                      "-sample_fmt", "s16", str(out)])
    for cmd in tools:
        try:
            if subprocess.run(cmd, capture_output=True, timeout=60).returncode == 0 and out.exists():
                return out
        except (OSError, subprocess.SubprocessError):
            continue
    return None


def read_mono(f: Path) -> List[float]:
    """A WAV (16/24/32-bit, any rate, any channels) as mono floats at RATE."""
    with wave.open(str(f)) as w:
        ch, sw, rate, n = w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()
        raw = w.readframes(n)
    if sw == 2:
        a = array.array("h")
        a.frombytes(raw[: len(raw) // 2 * 2])
        vals, scale = a, 32768.0
    elif sw == 3:
        vals = [int.from_bytes(raw[i:i + 3], "little", signed=True) for i in range(0, len(raw) - 2, 3)]
        scale = 8388608.0
    elif sw == 4:
        a = array.array("i")
        a.frombytes(raw[: len(raw) // 4 * 4])
        vals, scale = a, 2147483648.0
    else:
        raise ValueError(f"{f.name}: {sw * 8}-bit audio isn't supported")
    mono = [sum(vals[i:i + ch]) / ch / scale for i in range(0, len(vals) - ch + 1, ch)]
    if rate == RATE or not mono:
        return mono
    step, out, pos = rate / RATE, [], 0.0                      # resample (linear)
    while pos < len(mono) - 1:
        i = int(pos)
        f_ = pos - i
        out.append(mono[i] * (1 - f_) + mono[i + 1] * f_)
        pos += step
    return out


def _synth_click(freq: float) -> List[float]:
    n = int(RATE * 0.03)
    return [math.sin(2 * math.pi * freq * i / RATE) * math.exp(-i / (RATE * 0.006)) * 0.8 for i in range(n)]


def click_sounds(config: Path) -> Tuple[List[float], List[float], str]:
    """(downbeat, other beats, where they came from): Config/Guide/Met's MultiTracks clicks, else synthesized."""
    met = Path(config) / GUIDE / "Met"
    down, beat = met / "Click-downbeat-Multitracks.mp3", met / "Click-quarter-Multitracks.mp3"
    if down.exists() and beat.exists():
        cache = Path(config) / "Production" / "Click sounds"
        d, b = _decode(down, cache), _decode(beat, cache)
        if d and b:
            try:
                return read_mono(d), read_mono(b), "Config/Guide/Met"
            except (OSError, wave.Error, ValueError, EOFError):
                pass
    return _synth_click(1500), _synth_click(1000), "a plain click (Config/Guide/Met couldn't be read)"


def _norm(name: str) -> str:
    n = re.sub(r"[^a-z0-9]+", " ", name.lower()).strip()
    return re.sub(r"\bpre chorus\b", "prechorus", re.sub(r"\bprechorus\b", "prechorus", n))


def cue_library(config: Path, voice: str = DEFAULT_VOICE) -> Dict[str, Path]:
    """{cue name: WAV file} from Config/Guide/<voice> (any folder inside it): "English Female - Verse 1.wav"
    is the cue "verse 1"."""
    base = Path(config) / GUIDE / voice
    out: Dict[str, Path] = {}
    if base.is_dir():
        for f in sorted(base.rglob("*.wav")):
            out.setdefault(_norm(f.stem.split(" - ")[-1]), f)
    return out


ALIASES = {"count off": None, "count in": None, "instrumental": "instrumental", "inst": "instrumental",
           "turn": "turnaround", "ta": "turnaround", "end": "ending", "pre": "prechorus", "pc": "prechorus",
           "v": "verse", "c": "chorus", "ch": "chorus", "b": "bridge", "br": "bridge"}


def cue_for(name: str, lib: Dict[str, Path]) -> Optional[Path]:
    """The cue for a section: its own name ("Verse 2"), else without the number ("Verse")."""
    n = _norm(name)
    m = re.match(r"([a-z ]+?)\s*(\d*)$", n)
    base, num = (m.group(1).strip(), m.group(2)) if m else (n, "")
    base = ALIASES.get(base, base) if base in ALIASES else base
    if base is None:
        return None
    for k in ((f"{base} {num}".strip()), base):
        if k in lib:
            return lib[k]
    return None


def _mix(buf: array.array, at: int, sound: List[float], gain: float = 1.0) -> None:
    for i, v in enumerate(sound):
        j = at + i
        if 0 <= j < len(buf):
            buf[j] = max(-32767, min(32767, buf[j] + int(v * gain * 32767)))


def _write(f: Path, buf: array.array) -> None:
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_name(f".{f.name}.part")
    with wave.open(str(tmp), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(buf.tobytes() if sys.byteorder == "little" else _swapped(buf))
    tmp.replace(f)


def _swapped(buf):
    b = array.array("h", buf)
    b.byteswap()
    return b.tobytes()


def guide_audio(s, n: float, count_in: int, lib: Dict[str, Path], voice: str, total: int, spb: float,
                full_count: bool = False, ticks=None, words=None):
    """(samples, notes) for a Guide track over song `s` (anything with .sections, .length): the count-in's numbers
    on its last bar's beats ("1 2 3 4"), each section's name in the bar before it. With `full_count`, every later
    section is led in by the whole bar ("Chorus, 2, 3, 4"); otherwise it's just its name."""
    notes: List[str] = []
    spec = {"count_in": count_in, "voice": voice}
    # guide: the count-in's numbers on its last bar's beats ("1 2 3 4"), each section's name in the bar before
    guide = array.array("h", bytes(2 * total))
    cache: Dict[Path, List[float]] = {}

    def put(f: Optional[Path], beat_at: float):
        if f is None or beat_at < 0:
            return
        if f not in cache:
            try:
                cache[f] = read_mono(f)
            except (OSError, wave.Error, ValueError, EOFError):
                cache[f] = []
        _mix(guide, int(beat_at * spb * RATE), cache[f])

    if not lib:
        notes.append(f"Guide: no cues in Config/{GUIDE}/{spec['voice']}, so the Guide is silent.")
    # where the counts go in a bar of a given length (quarter notes): each click by default, else every beat
    ticks = ticks or (lambda length: [float(k) for k in range(int(math.ceil(length - 1e-9)))])
    words = words or (lambda k: count_words(k, k, 4, lib))
    unsaid: List[str] = []                                 # numbers there's no recording of

    def number(w: str, beat_at: float):
        if lib and w not in lib:
            unsaid.append(w)
        put(lib.get(w), beat_at)
    named = [x for x in s.sections if x.name and not si.is_count_in(x.name)]
    if spec["count_in"]:
        first = named[0].time if named else n * spec["count_in"]
        # earlier count-in bars: "1" on the downbeat, "2" halfway (1 . 2 .); the last bar: the section's name,
        # then "2 3 4" (so a 2-bar count-in says: 1, 2, chorus, 2, 3, 4)
        for bar in range(max(0, int(spec["count_in"]) - 1)):
            at = first - (spec["count_in"] - bar) * n
            put(lib.get("1"), at)
            put(lib.get("2"), at + n / 2)
        on = ticks(n)
        for k, (at, w) in enumerate(zip(on, words(len(on)))):
            if k or not named:
                number(w, first - n + at)
    missing = []
    bars = getattr(s, "bar_starts", None) or {}           # bar start -> beats in it, when bars differ in length
    for i, x in enumerate(named):
        f = cue_for(x.name, lib)
        if f is None and lib:
            missing.append(x.name)
        prev = next((a for a in sorted(bars, reverse=True) if a < x.time - 1e-6), None) if bars else None
        lead = x.time - prev if prev is not None and 0 < x.time - prev <= 16 else n
        put(f, x.time - lead)                    # the section's name on the downbeat of the bar before it
        if i and full_count:                     # a full count into later sections: name, 2, 3, 4
            on = ticks(lead)
            for at, w in list(zip(on, words(len(on))))[1:]:
                number(w, x.time - lead + at)
    if missing:
        notes.append("Guide: no cue for " + ", ".join(dict.fromkeys(missing)) + ".")
    if unsaid:
        notes.append(f"Guide: Config/{GUIDE}/{voice} has no " + ", ".join(f"“{w}”" for w in dict.fromkeys(unsaid)) + ", so the count is silent there.")
    return guide, notes


def render(folder: Path, config: Path) -> List[str]:
    """Write the song's Click Track.wav and Guide.wav. Returns notes (what couldn't be found)."""
    folder = Path(folder)
    spec = load(folder)
    s = song(folder)
    spb = 60.0 / s.bpm                      # seconds per quarter note
    n = s.numerator
    total = int((s.length * spb + 2.0) * RATE)
    notes = []
    # click: every beat, an accent on the downbeat
    down, beat, src = click_sounds(config)
    if "plain" in src:
        notes.append(f"Click: {src}.")
    click = array.array("h", bytes(2 * total))
    for at, length, on, _b in bars_of(spec):
        if on:
            for k, off in enumerate(click_ticks(spec, length)):
                _mix(click, int((at + off) * spb * RATE), down if k == 0 else beat, 0.8)
    _write(folder / "MultiTracks" / "Click Track.wav", click)
    s.bar_starts = {at: length for at, length, _, _ in bars_of(spec)}
    lib = cue_library(config, spec["voice"])
    guide, gnotes = guide_audio(s, n, spec["count_in"], lib, spec["voice"], total, spb, bool(spec.get("full_count")),
                                ticks=lambda length: guide_ticks(spec, length), words=lambda k: spec_words(spec, k, lib))
    notes += gnotes
    _write(folder / "MultiTracks" / "Guide.wav", guide)
    return notes


# ---- making one -----------------------------------------------------------------------------------------

def create(library: Path, config: Path, raw: dict, inside: str = "") -> Tuple[Path, List[str]]:
    """A new no-tracks song folder in the Library (optionally inside an organizing folder)."""
    spec = clean(raw)
    base = (Path(library) / inside).resolve() if inside else Path(library)
    if Path(library).resolve() not in (base, *base.parents):
        raise ValueError("Not a Library folder")
    folder = base / folder_name(spec)
    if folder.exists():
        raise ValueError(f"There's already a folder called {folder.name}.")
    (folder / "MultiTracks").mkdir(parents=True)
    shared.write_json(path(folder), spec)
    return folder, render(folder, config)


def rename(folder: Path, name: str) -> Path:
    """A new title: made.json, the folder (when it carries the song's name the usual way) and the sets
    and ProPresenter file in its Bridgework folder, which start with the old title. Returns the folder."""
    folder = Path(folder)
    old = load(folder)
    if old is None:
        raise ValueError(f"{folder.name}: its {FILE} can't be read")
    new = clean(dict(old, title=name))
    if new["title"] == old["title"]:
        return folder
    head = old["title"] + "-"       # "<title>-No Tracks-<key>-<bpm>bpm"; a changed key or tempo leaves the rest as it was
    target = folder.with_name(new["title"] + folder.name[len(old["title"]):]) if folder.name.startswith(head) else folder
    if target != folder and target.exists():
        raise ValueError(f"There's already a song called {target.name}.")
    out = folder / si.OUTPUT_FOLDER
    renames = []
    for f in sorted(out.iterdir()) if out.is_dir() else []:
        for suffix in (" [", ".pro", " v"):
            if f.name.startswith(old["title"] + suffix):
                renames.append((f, f.with_name(new["title"] + f.name[len(old["title"]):])))
                break
    for _, dst in renames:
        if dst.exists():
            raise ValueError(f"{dst.name} already exists in the song's Bridgework folder.")
    shared.write_json(path(folder), new)
    for src, dst in renames:
        src.rename(dst)
    if target != folder:
        folder.rename(target)
    return target


def update(folder: Path, config: Path, raw: dict) -> List[str]:
    """New title, tempo, key or sections: the files are written again. The folder keeps its name (an
    open editor and services point at it); the title, key and tempo shown come from made.json."""
    folder = Path(folder)
    old = load(folder)
    base = dict(old or {})
    if old and (raw or {}).get("guide_groups") is None and \
            ((raw or {}).get("numerator"), (raw or {}).get("denominator")) not in ((None, None), (old["numerator"], old.get("denominator"))):
        base.pop("guide_groups", None)                     # a new meter counts the Guide its usual way
    spec = clean(dict(base, **(raw or {})))
    shared.write_json(path(folder), spec)
    def plain(d):
        return {k: v for k, v in d.items() if k != "sections"}, \
            [(x["name"], x["bars"], x.get("beats"), click_on(x)) for x in d["sections"]]
    if old is not None and plain(old) == plain(spec):       # only fades changed: the click and guide are the same
        return []
    return render(folder, config)


def set_ticks(song):
    """Where a full count goes in a download's bars: every quarter, or the meter's usual parts when a bar isn't whole
    quarters (9/8). For guide_audio."""
    num, den = song_meter(song)
    if song.numerator == int(song.numerator):
        return None
    return lambda length: guide_ticks({"numerator": num, "denominator": den}, length)


def render_set_guide(folder: Path, config: Path) -> List[str]:
    """For a detected song whose sections were corrected: render a Guide from the cue library for those sections
    (Bridgework/Guide.wav) and remember which sections it was made for. The song then uses it in place of the set's."""
    folder = Path(folder)
    cur = si.load_settings(folder)
    if not isinstance(cur.get("sections"), dict):
        return []
    song = si.read_multitracks(folder)
    if not any(re.fullmatch(r"\s*guide\s*", s.name, re.I) for s in song.stems):
        return []
    lib = cue_library(config, DEFAULT_VOICE)
    if not lib:
        return [f"Guide: no cues in Config/{GUIDE}/{DEFAULT_VOICE}, so the set's own Guide stays."]
    n = song.numerator
    named = [x for x in song.sections if x.name and not si.is_count_in(x.name)]
    count_in = max(1, round(named[0].time / n)) if named else 1
    spb = 60.0 / song.bpm
    guide, notes = guide_audio(song, n, count_in, lib, DEFAULT_VOICE, int(song.length * spb * RATE), spb,
                               bool(cur.get("guide_full_count")), ticks=set_ticks(song))
    _write(folder / si.OUTPUT_FOLDER / "Guide.wav", guide)
    cur["sections"]["guide"] = si.section_signature(song)
    si.save_settings(folder, cur)
    return notes


# ---- a click Bridgework makes for a download ----------------------------------------------------------
# A download's Click stem counts the way MultiTracks wrote it (often every eighth of a fast 6/8). With a click
# unit chosen on the Song tab (song.json "click_unit"), Bridgework writes Bridgework/Click.wav at the song's tempo,
# counting that unit and accenting each downbeat, and the song uses it in place of the download's Click (the
# download itself is never changed). The bars restart on every section's downbeat, so a corrected section or an
# odd bar keeps the click on the music; it's silent in an Ending/End/Outro, as in a song without tracks. Only for
# a steady tempo: a set with tempo changes keeps its own Click.

SET_CLICK = "Click.wav"
SET_CLICK_SPEC = "click.json"


def click_stem(song):
    """The song's Click stem ("Click Track", "Click"), or None."""
    return next((s for s in song.stems if re.search(r"click", s.name, re.I)
                 and not re.search(r"guide", s.name, re.I)), None)


def song_meter(song) -> Tuple[int, int]:
    """(beats, note) of a song read from its set: its meter label ("6/8"), else beats of quarters."""
    try:
        return parse_meter(getattr(song, "meter", "") or "")
    except ValueError:
        n = song.numerator
        return (int(n), 4) if n == int(n) and 2 <= n <= 15 else (4, 4)


def tempo_changes(folder: Path) -> bool:
    """Does the download's set change tempo along the way (more than one value in its tempo automation)?"""
    name = si.main_set(folder)
    if not name:
        return False
    try:
        from . import als
        xml = als.read_als(Path(folder) / name)
    except (OSError, ValueError):
        return False
    master = xml[max(0, si.main_track_at(xml)):]
    tempo = master.find("<Tempo>")
    if tempo < 0:
        return False
    target = re.search(r'<AutomationTarget Id="(\d+)"', master[tempo:master.find("</Tempo>", tempo)])
    if not target:
        return False
    env = re.search(rf'<PointeeId Value="{target.group(1)}" />(.*?)</AutomationEnvelope>', master, re.S)
    values = {round(float(v), 3) for v in re.findall(r'<FloatEvent[^>]*Value="([\d.]+)"', env.group(1))} if env else set()
    return len(values) > 1


def set_click_unit(folder: Path, song=None) -> str:
    """The click unit chosen for a download ("" for the download's own Click), when it fits the song's meter."""
    unit = str(si.load_settings(folder).get("click_unit") or "")
    if unit not in UNITS:
        return ""
    if song is not None and unit not in click_units(*song_meter(song)):
        return ""
    return unit


def _set_click_sig(song, unit: str) -> dict:
    return {"unit": unit, "bpm": round(song.bpm, 4), "meter": "%d/%d" % song_meter(song),
            "sections": si.section_signature(song), "length": round(song.length, 3)}


def set_click_ticks(song, unit: str) -> List[Tuple[float, bool]]:
    """(quarter-note beat, downbeat) of each click: bars of the song's meter from each section's start, every
    `unit`, up to the next section; none in an Ending/End/Outro or after the song's end marker."""
    num, den = song_meter(song)
    bar, u = bar_quarters(num, den), UNITS[unit]
    secs = sorted(song.sections, key=lambda x: x.time)
    out: List[Tuple[float, bool]] = []
    for i, s in enumerate(secs):
        end = secs[i + 1].time if i + 1 < len(secs) else song.length
        if not s.name and i:                  # the end marker: the song stops here
            break
        if s.name and not si.is_count_in(s.name) and not click_by_default(s.name):
            continue
        b = s.time
        while b < end - 1e-6:
            k = 0
            while k * u < bar - 1e-9 and b + k * u < end - 1e-6:
                out.append((b + k * u, k == 0))
                k += 1
            b += bar
    return out


def render_set_click(folder: Path, config: Path) -> List[str]:
    """Write Bridgework/Click.wav for a download with a click unit chosen (and remember what it was made for);
    with none chosen, nothing. Returns notes."""
    folder = Path(folder)
    if is_made(folder) or not si.main_set(folder):
        return []
    song = si._read_multitracks(folder)          # the corrected sections, the download's own Click
    unit = set_click_unit(folder, song)
    if not unit:
        return []
    if click_stem(song) is None:
        return ["Click: this download has no Click track to replace."]
    if tempo_changes(folder):
        return ["Click: this song changes tempo, so it keeps the download's own Click."]
    spb = 60.0 / song.bpm
    down, beat, src = click_sounds(config)
    buf = array.array("h", bytes(2 * int((song.length * spb + 1.0) * RATE)))
    for at, first in set_click_ticks(song, unit):
        _mix(buf, int(at * spb * RATE), down if first else beat, 0.8)
    _write(folder / si.OUTPUT_FOLDER / SET_CLICK, buf)
    shared.write_json(folder / si.OUTPUT_FOLDER / SET_CLICK_SPEC, _set_click_sig(song, unit))
    return [f"Click: {src}."] if "plain" in src else []


def use_set_click(song) -> None:
    """Point the song's Click at Bridgework/Click.wav when one was made for the unit chosen and the song as it is
    now (its tempo, meter, sections and length). Otherwise the download's own Click plays."""
    folder = Path(song.folder)
    unit = set_click_unit(folder, song)
    c = click_stem(song)
    if not unit or c is None:
        return
    f = folder / si.OUTPUT_FOLDER / SET_CLICK
    try:
        import json
        made_for = json.loads((folder / si.OUTPUT_FOLDER / SET_CLICK_SPEC).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        made_for = None
    if not f.is_file() or not isinstance(made_for, dict) or \
            {k: v for k, v in made_for.items() if k != "format"} != _set_click_sig(song, unit):
        song.notes.append("Bridgework's click is out of date for this song, so the download's Click plays")
        return
    c.file = f"../{si.OUTPUT_FOLDER}/{SET_CLICK}"
    try:
        c.frames, c.rate = si.audio_info(f)
        c.size = f.stat().st_size
    except (ValueError, OSError):
        pass
    song.notes.append(f"the Click is made by Bridgework, counting {UNIT_NAMES[unit]}")


def set_click_stale(folder: Path) -> bool:
    """A click unit is chosen but Bridgework/Click.wav wasn't made for the song as it is now."""
    folder = Path(folder)
    if is_made(folder) or not si.main_set(folder) or not str(si.load_settings(folder).get("click_unit") or ""):
        return False
    song = si.read_multitracks(folder)
    c = click_stem(song)
    return bool(set_click_unit(folder, song)) and c is not None and not c.file.endswith(SET_CLICK) \
        and not tempo_changes(folder)


UNIT_NAMES = {"eighth": "eighths", "quarter": "quarters", "dotted": "dotted quarters", "half": "halves"}


# ---- cues from the cue folder for an arrangement's parts ----------------------------------------------
# A part renamed on the Arrangements tab to something the song's own Guide never says ("Tag", "Vamp") gets
# its cue from Config/Guide, like the Reference tab's corrected sections. The song's Guide is copied to
# Bridgework/Guide cues.wav with each such cue added past the song's end, in a slot of its own: a bar with
# the cue spoken on its downbeat, then two bars of silence. A part's Guide region then points into its slot
# (arrange.place), so song builds, services and the editor's Play all work as they do with the song's own cues.
# Slots are only ever added, never moved, so a set built earlier still finds its cues.

#
# A count into one part of an arrangement ("count" on its block) gets a slot the same way: its bar ("Chorus, 2, 3,
# 4") and a beat of room, laid over the Guide right before the part, or before a later bar of it (si.counted_in). Its key says what's in it, so
# parts that count alike share one.

CUE_WAV = "Guide cues.wav"
CUE_SPEC = "guide-cues.json"
SLOT_BARS = 3


COUNT = "count"
GROUPED = "full/groups"     # in a count's key: Full, said in groups (grouped_words)
COUNT_ROOM = 1.0            # beats after a count's bar, for its last number to ring


def count_key(by: str, beats: float, name: str) -> str:
    return "|".join((COUNT, by, f"{beats:g}", si.cue_key(name) if name else ""))


def counts(song, item: Optional[dict], name: str, length: float, before, after: str) -> List[dict]:
    """The counts of an arrangement's part (si.Placement.counts) from `item` (arrange.item_count): each place one leads to, what it
    says and the pieces of the Guide file it's made of. The numbers are always the beats they fall on: a count to the start of a bar
    is the bar before it ("1, 2, 3, 4"), and one to a beat inside a bar goes on from there to the beat ("1, 2, 3, 4, 1, 2, 3" to beat 4).

    The bar before the part starts with its name (`name`) instead of "1", and is as long as that bar is, or as what's left of a shorter
    part (`before`, None at the very start, where there's nothing to count over). In the part's last bar the Guide already calls the
    next part (`after`) on the first beat: that stays."""
    if item is None:
        return []
    n = float(song.numerator)
    num, den = song_meter(song)
    by = item["by"] if item["by"] in guide_group_options(num, den) else default_guide_groups(num, den)
    slots = getattr(song, "cue_slots", None) or {}

    def piece(start: float, bar: float, upto: float, says: str, skip: bool = False) -> Optional[dict]:
        """One bar's counts up to `upto` beats; `skip`: not its first, which says `after`."""
        ticks = [t for t in guide_ticks({"numerator": num, "denominator": den, "guide_groups": by}, bar) if t < upto - 1e-6]
        how, said = next(((h, x) for x in dict.fromkeys((says, "")) for h in ((by, GROUPED) if by == "full" else (by,))
                          if count_key(h, bar, x) in slots), (by, None))                  # "1" where there's no cue for its name
        words = [after if skip else said or "1"] + (grouped_words(len(ticks), num, den) if how == GROUPED else straight_words(len(ticks)))[1:]
        skipped = (ticks[1] if len(ticks) > 1 else upto) if skip else 0.0
        return {"start": start + skipped, "beats": upto - skipped, "skip": skipped, "bar": bar, "name": says, "words": words,
                "rings": upto == bar, "slot": slots[count_key(how, bar, said)] if said is not None else None, "named": said == says,
                "grouped": how == GROUPED}
    out = []
    for bar, beat in item["at"]:
        down = (bar - 1) * n
        at = down + (beat - 1) * 4 / den
        if at >= length - 1e-6:
            continue
        pieces = []
        if bar > 1:
            pieces.append(piece(down - n, n, n, ""))
        elif before is not None:
            spec = load(song.folder) if is_made(song.folder) else None      # a song without tracks may have an odd bar there
            lead = next((ln for t, ln, _, _ in bars_of(spec) if t < before.src_end - 1e-6 <= t + ln), n) if spec else n
            lead = min(lead, before.src_end - before.src_start)
            pieces.append(piece(-lead, lead, lead, name))
        if beat > 1:
            pieces.append(piece(down, n, at - down, "", skip=bool(after) and down + n >= length - 1e-6))
        if pieces:
            out.append({"bar": bar, "beat": beat, "at": at, "by": by, "says": ", ".join(w for p in pieces for w in p["words"]),
                        "from": min(p["start"] - p["skip"] for p in pieces), "ok": all(p["slot"] for p in pieces if p["beats"] > 0),
                        "named": all(p["named"] for p in pieces if p["slot"]), "grouped": any(p["grouped"] for p in pieces), "name": name, "pieces": [p for p in pieces if p["beats"] > 0]})
    return out


def count_slot(song, key: str, name: str, lib: Dict[str, Path]) -> List[Tuple[float, Optional[Path]]]:
    """What a count's slot says, as (beat in it, sound)."""
    _, by, beats, _ = key.split("|", 3)
    num, den = song_meter(song)
    ticks = guide_ticks({"numerator": num, "denominator": den, "guide_groups": "full" if by == GROUPED else by}, float(beats))
    return count_bar(cue_for(name, lib) if name else None, lib, ticks,
                     grouped_words(len(ticks), num, den) if by == GROUPED else straight_words(len(ticks)))


def wanted_counts(song, sequences, lib: Dict[str, Path]) -> Tuple[Dict[str, str], List[str]]:
    """({key: name} of every count these arrangements need a slot for, what can't be counted)."""
    from . import arrange
    out: Dict[str, str] = {}
    missing = []
    for seq in sequences:
        if not any(arrange.item_count(x) for x in seq or []):
            continue
        try:
            placed = arrange.place(song, list(seq))[0]
        except ValueError:
            continue
        for p in placed:
            for by, c in ((c["by"], x) for c in p.counts for x in c["pieces"]):
                name = c["name"] if c["name"] and cue_for(c["name"], lib) else ""
                key = next((k for k in (count_key(h, c["bar"], name) for h in ((by, GROUPED) if by == "full" else (by,)))
                            if all(f for _, f in count_slot(song, k, name, lib))), None)
                if key:
                    out.setdefault(key, name)
                else:
                    missing.append(p.name)
    return out, missing


def guide_stem(song):
    return next((s for s in song.stems if re.fullmatch(r"\s*guide\s*", s.name, re.I)), None)


def _stem_path(song, stem) -> Path:
    return (Path(song.folder) / "MultiTracks" / stem.file).resolve()


def _sig(f: Path) -> list:
    st = f.stat()
    return [f.name, st.st_size, int(st.st_mtime)]


def _cue_spec(folder: Path) -> dict:
    try:
        import json
        d = json.loads((Path(folder) / si.OUTPUT_FOLDER / CUE_SPEC).read_text())
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def use_cue_guide(song) -> None:
    """Point the song's Guide at Bridgework/Guide cues.wav when it was made from the Guide in use now, and
    tell arrange.place where each cue's slot is (song.cue_slots). Call after song.length is set."""
    g = guide_stem(song)
    if g is None or not song.bpm:
        return
    spec = _cue_spec(song.folder)
    wav = Path(song.folder) / si.OUTPUT_FOLDER / CUE_WAV
    try:
        if not spec.get("slots") or not wav.is_file() or spec.get("base") != _sig(_stem_path(song, g)):
            return
        frames, rate = si.audio_info(wav)
    except (OSError, ValueError):
        return
    g.file, g.frames, g.rate, g.size = f"../{si.OUTPUT_FOLDER}/{CUE_WAV}", frames, rate, wav.stat().st_size
    song.cue_slots = {k: (float(a), float(b)) for k, a, b in spec["slots"] if spec.get("counts") or not _is_count(k)}


def _is_count(key: str) -> bool:
    return key.startswith(COUNT + "|")


def wanted_cues(song, sequences) -> List[str]:
    """Names of parts (in these arrangements' sequences) that the song's own Guide can't call out and
    that have no Guide cue chosen by hand, in order, once each."""
    from . import arrange
    names = [n for n, _, _ in si.source_sections(song) if not si.is_count_in(n)]
    out: Dict[str, str] = {}
    for seq in sequences:
        for x in seq or []:
            name = arrange.item_parts(x)[0]
            if not name or si.is_count_in(name) or arrange.item_cue(x) is not None or arrange.wants_audio_guide(x):
                continue
            try:
                arrange.candidates(name, names)
                continue
            except arrange.SectionNotFound:
                pass
            out.setdefault(si.cue_key(name), name)
    return list(out.values())


def _encode(vals: List[float], ch: int, sw: int) -> bytes:
    if sw == 2:
        a = array.array("h", (max(-32767, min(32767, int(v * 32767))) for v in vals for _ in range(ch)))
        return a.tobytes() if sys.byteorder == "little" else _swapped(a)
    if sw == 3:
        return b"".join(max(-8388607, min(8388607, int(v * 8388607))).to_bytes(3, "little", signed=True) * ch
                        for v in vals)
    if sw == 4:
        a = array.array("i", (max(-2147483647, min(2147483647, int(v * 2147483647))) for v in vals for _ in range(ch)))
        if sys.byteorder != "little":
            a.byteswap()
        return a.tobytes()
    raise ValueError(f"{sw * 8}-bit audio isn't supported")


def _resample(vals: List[float], rate: int) -> List[float]:
    if rate == RATE or not vals:
        return vals
    step, out, pos = RATE / rate, [], 0.0
    while pos < len(vals) - 1:
        i = int(pos)
        f = pos - i
        out.append(vals[i] * (1 - f) + vals[i + 1] * f)
        pos += step
    return out


def ensure_cue_guide(song, config: Path, sequences) -> List[str]:
    """Make sure Bridgework/Guide cues.wav has a slot for every part in `sequences` that needs a cue from
    Config/Guide. Writes only when something is missing (or the song's Guide changed). Returns notes; the
    first starts "Guide: “" when the file was written (cue_written)."""
    g = guide_stem(song)
    if g is None or not song.bpm:
        return []
    want = wanted_cues(song, sequences)
    spec = _cue_spec(song.folder)
    # the Guide the cues are added to: the one in use apart from our own copy
    if g.file == f"../{si.OUTPUT_FOLDER}/{CUE_WAV}":
        from . import guide_choice
        song = si._read_multitracks(song.folder)
        guide_choice.use(song)
        g = guide_stem(song)
    base = _stem_path(song, g)
    try:
        sig = _sig(base)
    except OSError:
        return []
    order = [k for k, _, _ in spec.get("slots") or []]           # keep earlier slots where they were
    lib = cue_library(config, DEFAULT_VOICE)
    missing = [n for n in want if not cue_for(n, lib)]
    counted, uncounted = wanted_counts(song, sequences, lib)
    missing_notes = [f"Guide: no cue for {n} in Config/{GUIDE}/{DEFAULT_VOICE}." for n in missing] + \
        [f"Guide: no count into {n}, as Config/{GUIDE}/{DEFAULT_VOICE} doesn't have the numbers." for n in dict.fromkeys(uncounted)]
    new = [si.cue_key(n) for n in want if cue_for(n, lib) and si.cue_key(n) not in order]
    new += [k for k in counted if k not in order]
    # (an older Bridgework keeps a count's slot but writes it silent, and doesn't say "counts")
    stale = any(_is_count(k) for k in order) and not spec.get("counts")
    if not new and not stale and spec.get("base") == sig and (Path(song.folder) / si.OUTPUT_FOLDER / CUE_WAV).is_file():
        return missing_notes
    keys = order + new
    if not keys:
        return missing_notes
    names = {si.cue_key(n): n for n in want}
    for k, _, _ in spec.get("slots") or []:
        names.setdefault(k, k.rsplit("|", 1)[-1] if _is_count(k) else k)
    names.update(counted)
    full = bool(si.load_settings(song.folder).get("guide_full_count"))
    n = song.numerator
    spb = 60.0 / song.bpm
    try:
        with wave.open(str(base)) as w:
            ch, sw, rate, frames = w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()
            out = Path(song.folder) / si.OUTPUT_FOLDER / CUE_WAV
            out.parent.mkdir(parents=True, exist_ok=True)
            tmp = out.with_name(f".{out.name}.part")
            with wave.open(str(tmp), "wb") as o:
                o.setnchannels(ch)
                o.setsampwidth(sw)
                o.setframerate(rate)
                left = frames
                while left:
                    chunk = w.readframes(min(left, 1 << 18))
                    if not chunk:
                        break
                    o.writeframes(chunk)
                    left -= len(chunk) // (ch * sw)
                written = frames - left
                start = (math.ceil(frames / rate / spb / n) + 1) * n      # a bar of room after the song's Guide
                slots, s0 = [], start
                for k in keys:
                    bars = SLOT_BARS
                    if _is_count(k):
                        beats = float(k.split("|")[2])
                        bars = max(bars, math.ceil((beats + COUNT_ROOM) / n))
                    at = int(round(s0 * spb * rate))
                    if at > written:
                        o.writeframes(_encode([0.0] * (at - written), ch, sw))
                        written = at
                    buf = [0.0] * int(round(bars * n * spb * rate))
                    def put(f, beat):
                        if f is None:
                            return
                        p = int(round(beat * spb * rate))
                        for j, v in enumerate(_resample(read_mono(f), rate)):
                            if p + j < len(buf):
                                buf[p + j] += v
                    for b, f in count_slot(song, k, names[k], lib) if _is_count(k) else [(0, cue_for(names.get(k, k), lib))]:
                        put(f, b)
                    if full and not _is_count(k):
                        on = (set_ticks(song) or (lambda length: [float(b) for b in range(int(length))]))(n)
                        for b, w in list(zip(on, count_words(len(on), len(on), 4, lib)))[1:]:
                            put(lib.get(w), b)
                    o.writeframes(_encode(buf, ch, sw))
                    written += len(buf)
                    slots.append([k, s0, s0 + beats + COUNT_ROOM] if _is_count(k) else [k, s0 + n, s0 + bars * n])
                    s0 += bars * n
        tmp.replace(out)
    except (OSError, wave.Error, ValueError, EOFError) as e:
        return [f"Guide: couldn't add cues from Config/{GUIDE} ({e})"]
    shared.write_json(Path(song.folder) / si.OUTPUT_FOLDER / CUE_SPEC, {"base": sig, "slots": slots, "counts": True})
    notes = [f"Guide: “{names.get(k, k)}” comes from Config/{GUIDE}/{DEFAULT_VOICE}." for k in new if not _is_count(k)]
    return notes + missing_notes


def cue_slots_changed(folder: Path, before: dict) -> bool:
    """Has Bridgework/Guide cues.wav got slots the song (read with `before`) doesn't know about yet?"""
    return {k for k, _, _ in _cue_spec(folder).get("slots") or []} != set(before or {})
