"""Import a MultiTracks download into the template: step 1 of the roadmap.

The MultiTracks folder stays exactly as downloaded. We read its MultiTrack.als
(stem list and section markers) and the stem .wav headers, and write a new set
built from the template into a "Bridgework" folder inside the song folder:

    <song folder>/
        MultiTrack.als, MultiTracks/...      untouched
        Bridgework/<Song>.als            new

Audio paths are relative to the song folder (the Live project), so the new set
finds the stems the same way the sets in Backup/ do.

The new set has one group for the song with, in order:
    Click, Guide, Sections, every other stem, then the template's own MIDI
    tracks (bass synth), and the lyrics tracks (one per layout the song has, Default first).
Each stem gets a send to its aux return by name rules; anything without a rule
(live instruments: drums, bass, acoustic) keeps its track but isn't routed.
"""
from __future__ import annotations

import json
import os
import posixpath
import re
import wave
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from xml.sax.saxutils import escape, quoteattr

from . import shared
from . import als

SKELETONS = Path(__file__).parent / "skeletons"
OUTPUT_FOLDER = "Bridgework"
OLD_OUTPUT_FOLDER = "StemBridge"     # the app's name before Bridgework
OLDER_OUTPUT_FOLDERS = (OLD_OUTPUT_FOLDER, "Tracks Builder")     # every earlier name, newest first


def move_old_output(folder: Path) -> bool:
    """A song's folder from an earlier name of the app ("StemBridge", or "Tracks Builder" before
    that) becomes its "Bridgework" folder, once. Left alone while someone has the song open, and
    when both exist (an older copy of the app made a new one): then the Bridgework one is used."""
    folder = Path(folder)
    new = folder / OUTPUT_FOLDER
    if new.exists():
        return False
    from . import shared
    for name in OLDER_OUTPUT_FOLDERS:
        old = folder / name
        if not old.is_dir():
            continue
        if shared.Locks(old).current():
            return False
        try:
            old.rename(new)
            return True
        except OSError:
            return False
    return False

# Return tracks in the template, in order (Live adds the A-, B- ... prefix itself)
AUXES = [
    "Percussion", "Drum Pad", "Bass Synth", "Lead Electric", "Rhythm Electric", "Piano",
    "Lead Keys", "Pad Keys", "Strings / Organ", "Background Vocals", "Click", "Guide",
]
# older names still found in saved song settings (and names changed in Settings > Stems)
BUILTIN_ALIASES = {"Strings": "Strings / Organ"}
AUX_ALIASES = dict(BUILTIN_ALIASES)
MAX_AUXES = 12      # Live allows twelve return tracks


def canon_aux(aux) -> Optional[str]:
    """An aux name as it is now, or None if it isn't one."""
    aux = AUX_ALIASES.get(aux, aux)
    return aux if aux in AUXES else None

# Stem name rules, first match wins. None = keep the track, don't route it.
# "check" marks parts that are often arranged differently song to song.
# (Settings > Stems can change both lists; configure() puts the saved ones in place.)
RULES: List[Tuple[str, Optional[str], bool]] = [
    (r"click", "Click", False),
    (r"guide|cues?$", "Guide", False),
    (r"reference", None, False),
    (r"synth ?bass|sub ?bass|bass ?synth", "Bass Synth", False),
    (r"drum|kick|snare|tom|cymbal|overhead", None, False),
    (r"bass", None, False),
    (r"\bag\b|acoustic", None, False),
    (r"perc|shaker|tamb|loop|clap", "Percussion", False),
    (r"piano|rhodes|wurli", "Piano", False),          # before "electric" (Electric Piano)
    (r"\beg\b|electric|guitar|gtr", "Lead Electric", True),
    (r"arp", "Lead Keys", True),
    (r"string|violin|viola|cello|orch", "Strings / Organ", False),
    (r"organ|hammond", "Strings / Organ", False),         # before "keys" (Organ Keys)
    (r"bgv|vocal|vox|choir|harm|alto|tenor|soprano", "Background Vocals", False),
    (r"key|synth|pad|organ", "Pad Keys", True),
]

DEFAULT_AUXES = list(AUXES)
DEFAULT_RULES = list(RULES)


def clean_auxes(raw) -> List[str]:
    """The aux names from Settings: trimmed, no blanks or repeats, at most what Live allows."""
    names = []
    for a in raw or []:
        n = re.sub(r"\s+", " ", str(a or "")).strip()[:40]
        if not n:
            raise ValueError("Every Aux Return needs a name.")
        if n.lower() in (x.lower() for x in names):
            raise ValueError(f"Two Aux Returns are called {n!r}.")
        names.append(n)
    if not names:
        raise ValueError("Keep at least one Aux Return.")
    if len(names) > MAX_AUXES:
        raise ValueError(f"Live allows {MAX_AUXES} return tracks, so there can be at most {MAX_AUXES} Aux Returns.")
    return names


def clean_rules(raw, auxes: List[str]) -> List[Tuple[str, Optional[str], bool]]:
    rules = []
    for r in raw or []:
        pat = str(r.get("pattern") or "").strip()
        aux = r.get("aux") or None
        if not pat:
            raise ValueError("A stem rule has nothing to match. Fill it in or remove it.")
        try:
            re.compile(pat)
        except re.error as e:
            raise ValueError(f"The stem rule {pat!r} isn't a valid pattern ({e}).")
        if aux is not None and aux not in auxes:
            raise ValueError(f"The stem rule {pat!r} goes to {aux!r}, which isn't an Aux Return.")
        rules.append((pat, aux, bool(r.get("check"))))
    return rules


def configure(cfg: dict) -> None:
    """Use the Aux Returns and stem rules saved in Config/settings.json (the built-in ones if none)."""
    try:
        auxes = clean_auxes(cfg.get("auxes")) if cfg.get("auxes") else list(DEFAULT_AUXES)
    except ValueError:
        auxes = list(DEFAULT_AUXES)
    try:
        rules = clean_rules(cfg.get("stem_rules"), auxes) if cfg.get("stem_rules") else list(DEFAULT_RULES)
    except ValueError:
        rules = list(DEFAULT_RULES)
    AUXES[:] = auxes
    RULES[:] = rules
    AUX_ALIASES.clear()
    AUX_ALIASES.update(BUILTIN_ALIASES)
    AUX_ALIASES.update({k: v for k, v in (cfg.get("aux_aliases") or {}).items() if isinstance(v, str)})


# Live's warp modes: 0 Beats, 1 Tones, 2 Texture, 3 Re-Pitch, 4 Complex, 6 Complex Pro
WARP_MODE = 6  # Complex Pro

SEND_ON = "1"
SEND_OFF = "0.0003162277571"


@dataclass
class Stem:
    name: str
    file: str            # file name inside MultiTracks/
    frames: int = 0
    rate: int = 44100
    size: int = 0
    aux: Optional[str] = None
    check: bool = False
    color: Optional[int] = None   # the track's colour in the MultiTracks set (Live's palette, 0-69)
    on: bool = True               # built switched off (a track switched off in the set an arrangement plays)
    db: float = 0.0               # its level in the set an arrangement plays (the song's mixes go on top)
    clips: Optional[List["Placement"]] = None    # its clips as a set cut them (setaudio), instead of the arrangement's


@dataclass
class Section:
    name: str
    time: float          # beats, as in the MultiTracks file


@dataclass
class Song:
    folder: Path
    title: str
    key: str
    bpm: float
    numerator: float     # a bar in quarter-note beats: 4 in 4/4, 3 in 6/8, 4.5 in 9/8 (an int when whole)
    stems: List[Stem]
    sections: List[Section]
    length: float = 0.0  # beats
    notes: List[str] = field(default_factory=list)
    meter: str = ""      # the time signature as written ("6/8"); numerator is its bar in quarter-note beats (3)
    cue_slots: Dict[str, Tuple[float, float]] = field(default_factory=dict)   # cue_key -> where in the Guide file
                         # (beats, past the song's end) a cue from Config/Guide plays: made.use_cue_guide
    set_path: str = ""   # the set whose own clips this song plays (a set arrangement: setaudio.song_for)
    set_reference: Optional["Stem"] = None   # that set's reference recording (a muted "Song"/"MP3" track), its clips


def signature_parts(value: int) -> Tuple[int, int]:
    """Live's time signature value as (numerator, denominator): 99 * log2(denominator) + numerator - 1,
    so 4/4 is 201, 3/4 is 200 and 6/8 is 302."""
    return value % 99 + 1, 2 ** (value // 99)


def signature_value(meter: str) -> int:
    num, den = (int(x) for x in meter.split("/"))
    return 99 * (den.bit_length() - 1) + num - 1


def meter_label(song: "Song") -> str:
    return song.meter or f"{song.numerator}/4"


def check_meter(song: "Song") -> None:
    """Every meter can be laid out: positions are in quarter-note beats, so a 9/8 bar is 4.5 of them. A song's set
    keeps its own meter in Live's ruler; a service set stays 4/4, with a short bar where it takes one for the next song to start on a bar line."""
    return None


# --- reading the MultiTracks download ----------------------------------------

def _folder_info(folder: Path) -> Tuple[str, str, Optional[float]]:
    """'Center (Live)-Church Moments-Ab-66.00bpm' -> ('Center', 'Ab', 66.0)"""
    name = folder.name
    if "-No Tracks-" in name:                  # a song without tracks: its own description says what it is
        from . import made
        spec = made.load(folder)
        if spec:
            return spec["title"], spec["key"], spec["bpm"]
    m = re.match(r"(.+)-([A-G][b#]?m?)-([\d.]+)bpm$", name)
    if not m:
        return name, "", None
    # "<title>-<album>": an unspaced hyphen ends the title; a spaced one belongs to it (a medley,
    # "King of Kings - Angels We Have Heard on High")
    title = re.split(r"(?<=\S)-(?=\S|$)", m.group(1))[0]
    title = re.sub(r"\s*\(Live[^)]*\)\s*$", "", title).strip()
    return title, m.group(2), float(m.group(3))


MAIN_SET = "MultiTrack.als"


def main_set(folder: Path) -> Optional[str]:
    """The set a song is read from: the MultiTracks download's MultiTrack.als, or for a download whose
    MultiTrack.als is gone, one of our own sets beside its MultiTracks folder (scan.classify decides).
    None: not a download (a song made of projects or without tracks, or not a song)."""
    from . import scan
    return scan.classify(Path(folder)).main


def _real_sections(song: "Song") -> list:
    """Indexes (into song.sections) of the sections that are music: named, and not the count-in."""
    return [i for i, s in enumerate(song.sections) if s.name and not is_count_in(s.name)]


def apply_section_edits(song: "Song") -> bool:
    """The song's own corrections to what was detected (Bridgework/song.json "sections": {"base": the starts that
    were detected, "rows": [{name, time}] the sections now}). They apply while the set still detects what they
    were made against; if it changed, they're ignored (and Reset clears them)."""
    ov = load_settings(song.folder).get("sections")
    if not isinstance(ov, dict) or not ov.get("rows"):
        return False
    idx = _real_sections(song)
    try:
        rows = [(str(r["name"]).strip(), float(r["time"])) for r in ov["rows"]]
        base = [float(x) for x in ov.get("base") or []]
    except (KeyError, TypeError, ValueError):
        rows, base = [], []
    here = [song.sections[i].time for i in idx]
    if (not rows or not idx or len(base) != len(here) or any(abs(a - b) > 1e-3 for a, b in zip(base, here))
            or any(not n for n, _ in rows) or any(b <= a for (_, a), (_, b) in zip(rows, rows[1:]))):
        song.notes.append("this song's section edits don't fit what is detected in its set any more; they are ignored")
        return False
    song.sections[idx[0]:idx[-1] + 1] = [Section(n, t) for n, t in rows]
    return True


def section_signature(song: "Song") -> list:
    return [[x.name, round(x.time, 3)] for x in song.sections]


def use_rendered_guide(song: "Song") -> None:
    """After sections were corrected, the set's own Guide (which names the sections it was cut with) no longer
    says the right things; the Guide rendered from the cue library for the corrected sections replaces it."""
    ov = load_settings(song.folder).get("sections") or {}
    f = Path(song.folder) / OUTPUT_FOLDER / "Guide.wav"
    g = next((s for s in song.stems if re.fullmatch(r"\s*guide\s*", s.name, re.I)), None)
    if g is None:
        return
    if ov.get("guide") == section_signature(song) and f.is_file():
        g.file = f"../{OUTPUT_FOLDER}/Guide.wav"
        try:
            g.frames, g.rate = audio_info(f)
            g.size = f.stat().st_size
        except (ValueError, OSError):
            pass
        song.notes.append("the Guide is made from the guide cues for this song's corrected sections")
    else:
        song.notes.append("the Guide is the set's own; the sections were corrected, so it may not match them")


def edit_sections(folder: Path, edit: dict) -> dict:
    """Correct a detected song's sections: {"op": "rename", i, name} | {"op": "resize", i, bars} (the next section
    starts later or earlier; the last can't) | {"op": "merge", i, name?} (section i and the one after it become
    one) | {"op": "add", i, name, bars} (a new section after i, taking the last bars of it) | {"op": "reset"}. Indexes count the music sections, not the count-in. Returns how the old sections map to
    the new: {"map": {old: new}, "renamed": {old name: new name}}."""
    folder = Path(folder)
    cur = load_settings(folder)
    op = edit.get("op")
    if op == "reset":
        cur.pop("sections", None)
        save_settings(folder, cur)
        return {"map": None, "renamed": {}, "split": None}
    if op == "restore":                      # undo / redo: the edits as they were ({base, rows}, or none)
        was = edit.get("sections")
        if was is None:
            cur.pop("sections", None)
        else:
            try:
                rows = [{"name": str(r["name"]).strip()[:60], "time": round(float(r["time"]), 6)} for r in was["rows"]]
                base = [round(float(b), 6) for b in was["base"]]
            except (KeyError, TypeError, ValueError):
                raise ValueError("Those sections can't be put back.")
            if not rows or any(not r["name"] for r in rows) or any(b["time"] <= a["time"] for a, b in zip(rows, rows[1:])):
                raise ValueError("Those sections can't be put back.")
            cur["sections"] = {"base": base, "rows": rows}
        save_settings(folder, cur)
        return {"map": None, "renamed": {}, "split": None}
    song = read_multitracks(folder)
    detected = read_multitracks(folder, edits=False)
    idx, base = _real_sections(song), [detected.sections[i].time for i in _real_sections(detected)]
    rows = [{"name": song.sections[i].name, "time": song.sections[i].time} for i in idx]
    n_old = len(rows)
    try:
        i = int(edit.get("i"))
    except (TypeError, ValueError):
        raise ValueError("Which section?")
    if not 0 <= i < n_old:
        raise ValueError("There's no such section.")
    mapping, renamed, split = {k: k for k in range(n_old)}, {}, None
    if op == "rename":
        name = str(edit.get("name") or "").strip()
        if not name:
            raise ValueError("A section needs a name.")
        rows[i]["name"] = name
    elif op == "resize":
        if i + 1 >= n_old:
            raise ValueError("The last section ends where the song does.")
        rows[i + 1]["time"] = round(rows[i]["time"] + float(edit.get("bars")) * song.numerator, 6)
    elif op == "merge":
        if i + 1 >= n_old:
            raise ValueError("There's no section after it to merge with.")
        gone = rows.pop(i + 1)
        name = str(edit.get("name") or "").strip()
        if name:
            rows[i]["name"] = name
        if gone["name"].strip().lower() != rows[i]["name"].strip().lower():
            renamed[gone["name"]] = rows[i]["name"]
        mapping = {k: (k if k <= i else k - 1) for k in range(n_old)}
    elif op == "add":
        # the audio is fixed, so a new section is carved out of the end of this one: it takes the last `bars` bars
        name = str(edit.get("name") or "").strip()
        try:
            bars = int(float(edit.get("bars")))
        except (TypeError, ValueError):
            bars = 0
        if not name:
            raise ValueError("A section needs a name.")
        end = rows[i + 1]["time"] if i + 1 < n_old else song_end(song)
        at = end - bars * song.numerator
        if bars < 1 or at < rows[i]["time"] + song.numerator - 1e-6:
            raise ValueError(f"{rows[i]['name']} is too short to give {bars} bars to a new section; it has to keep at least one bar.")
        split = {"name": rows[i]["name"], "new": name,
                 "unique": sum(1 for r in rows if r["name"].strip().lower() == rows[i]["name"].strip().lower()) == 1}
        rows.insert(i + 1, {"name": name, "time": round(at, 6)})
        mapping = {k: (k if k <= i else k + 1) for k in range(n_old)}
    else:
        raise ValueError("Unknown edit.")
    if any(b["time"] <= a["time"] + 0.5 for a, b in zip(rows, rows[1:])):
        raise ValueError("Each section needs at least a bar before the next one starts.")
    if rows[-1]["time"] >= song_end(song) - 0.5:
        raise ValueError("The last section has to start before the song ends.")
    if idx and idx[0] > 0 and rows[0]["time"] <= 0:
        raise ValueError("The first section has to start after the count-in begins.")
    if [(r["name"], r["time"]) for r in rows] == [(detected.sections[k].name, detected.sections[k].time) for k in _real_sections(detected)]:
        cur.pop("sections", None)            # back to what was detected: nothing to keep
    else:
        cur["sections"] = {"base": base, "rows": rows}
    save_settings(folder, cur)
    off = 1 if is_count_in(source_sections(song)[0][0]) else 0       # source_sections counts the count-in
    return {"map": {k + off: v + off for k, v in mapping.items()}, "renamed": renamed, "split": split}


def _clip_ends(body: str, bpm: float = None) -> list:
    """Where a track's audio clips end, in beats. An unwarped clip plays its audio at the file's own speed and
    keeps its loop in seconds (MultiTracks' Live 8 sets save CurrentEnd in seconds too: 445.14 for a 979-beat
    song at 132), so with the tempo known its end is its start plus its audio's length in beats."""
    out = []
    for m in re.finditer(r'<AudioClip [^>]*Time="([-\d.e]+)"[^>]*>(.*?)</AudioClip>', body, re.S):
        c = m.group(2)
        end = re.search(r'<CurrentEnd Value="([-\d.e]+)"', c)
        if not end:
            continue
        a, b = re.search(r'<LoopStart Value="([-\d.e]+)"', c), re.search(r'<LoopEnd Value="([-\d.e]+)"', c)
        if bpm and a and b and re.search(r'<IsWarped Value="false"', c):
            out.append(float(m.group(1)) + (float(b.group(1)) - float(a.group(1))) * bpm / 60)
        else:
            out.append(float(end.group(1)))
    return out


def mp3_track_source(folder: Path) -> Optional[str]:
    """The recording a set's track named "MP3" stands for, as a path in the song's folder: that track is
    the song's reference recording. Its clip's own file if it's there; else a file in the folder with the
    clip's name (an .mp3 in "MP3's", say; Live's consolidated copy is named for it plus a timestamp)."""
    folder = Path(folder)
    als_name = main_set(folder)
    if not als_name:
        return None
    try:
        xml = als.read_als(folder / als_name)
    except (OSError, ValueError, EOFError):
        return None
    for t in als.tracks(xml):
        if t.kind != "AudioTrack" or t.name.strip().lower() != "mp3":
            continue
        m = re.search(r'<RelativePath Value="([^"]+)"', t.body(xml))
        if not m:
            return None
        clip = Path(m.group(1))
        base = re.sub(r"\s*\[[\d\- ]+\]\s*$", "", clip.stem).strip().lower()
        audio = (".mp3", ".m4a", ".wav", ".aif", ".aiff")
        found = [p for p in sorted(folder.rglob("*"))
                 if p.is_file() and p.suffix.lower() in audio and p.stem.strip().lower() == base
                 and "Bridgework" not in p.relative_to(folder).parts and "Backup" not in p.relative_to(folder).parts]
        found.sort(key=lambda p: (p.suffix.lower() not in (".mp3", ".m4a"), len(p.parts)))
        if found:
            return found[0].relative_to(folder).as_posix()
        return clip.as_posix() if (folder / clip).is_file() else None
    return None


def is_song(folder: Path) -> bool:
    from . import scan                    # what a folder is: decided in one place
    return scan.classify(Path(folder)).song


def read_multitracks(folder: Path, als_name: str = None, edits: bool = True) -> Song:
    """The song as Bridgework plays it. Kept on this Mac while its folder is unchanged (songcache), so a
    song that is only online in Google Drive isn't fetched again each time it's read."""
    from . import songcache
    return songcache.read_multitracks(folder, als_name, edits, lambda: _read_multitracks_edited(folder, als_name, edits))


def _read_multitracks_edited(folder: Path, als_name: str = None, edits: bool = True) -> Song:
    song = _read_multitracks(folder, als_name, edits)
    song.key_detected = song.key
    if als_name is None and edits:
        from . import guide_choice, made
        if not made.is_made(folder):
            guide_choice.use(song)       # the finished set's own Guide, where it was picked over the download's (Song tab)
        made.use_cue_guide(song)        # cues from Config/Guide for parts the song's own Guide can't call out
        if not made.is_made(folder):
            made.use_set_click(song)     # Bridgework's click, counting what the band wants (Song tab)
            key = clean_song_key(load_settings(folder).get("key"))
            if key:
                song.key = key           # the key corrected on the Song tab (a download's own is only a label)
    return song


def clean_song_key(raw) -> str:
    """A key chosen on the Song tab ("Bb", "F#m"), or "" when it isn't one."""
    from .production import clean_key
    return clean_key(raw)


def cue_key(name: str) -> str:
    """A part's name as the cue-folder Guide knows it ("Pre-Chorus 2" -> "prechorus 2")."""
    n = re.sub(r"[^a-z0-9]+", " ", str(name).lower()).strip()
    return re.sub(r"\bpre chorus\b", "prechorus", n)


def _read_multitracks(folder: Path, als_name: str = None, edits: bool = True) -> Song:
    folder = Path(folder)
    move_old_output(folder)
    if als_name is None and main_set(folder) is None:
        from . import made, setsong
        if made.is_made(folder):
            return made.song(folder)
        if setsong.is_set_song(folder):
            return setsong.song(folder)
    als_name = als_name or main_set(folder) or MAIN_SET
    own = als_name != MAIN_SET
    xml = als.read_als(folder / als_name)
    title, key, bpm = _folder_info(folder)

    tempo = re.search(r"<Tempo>.*?<(?:Manual|FloatEvent)[^>]*Value=\"([\d.]+)\"", xml, re.S)
    if bpm is None and tempo:
        bpm = float(tempo.group(1))
    sig = re.search(r"<TimeSignature>.*?<(?:Manual|EnumEvent)[^>]*Value=\"(\d+)\"", xml[max(0, main_track_at(xml)):], re.S)
    num, den = signature_parts(int(sig.group(1))) if sig else (4, 4)
    q = num * 4 / den                            # a bar in quarter-note beats: 6/8 is 3 beats, 9/8 is 4.5
    numerator = int(q) if q == int(q) else q
    numerator = numerator if numerator > 0 else 1
    meter = f"{num}/{den}" if den != 4 else ""

    stems, ends = [], []
    for t in als.tracks(xml):
        if t.kind != "AudioTrack":
            continue
        body = t.body(xml)
        # Live 9+: <RelativePath Value="MultiTracks/x.wav" />; Live 8: <Name> inside <FileRef>
        f = re.search(r"<RelativePath Value=\"(?:[^\"]*/)?([^\"/]+)\"", body) or \
            re.search(r"<FileRef>(?:(?!</FileRef>).)*?<Name Value=\"([^\"]+)\"", body, re.S)
        if own:
            # a set saved in Live: only the downloaded stems, each once. Live may have consolidated or
            # frozen the clips, so a track whose clip now points elsewhere (Samples/Processed/...) is
            # matched to its download by name: the track "Bass" is MultiTracks/Bass.wav
            # A track whose clips point at Live's consolidated copy (Samples/Processed/Consolidate) holds the
            # song as it was edited in the set, which can be shorter or rearranged against the download:
            # that is the audio that goes with the set's sections, so it wins over the same-named download.
            full = re.search(r'<RelativePath Value="([^"]+)"', body)
            cons = None
            if full and t.name.strip().lower() != "mp3":
                cp = (folder / full.group(1)).resolve()
                if cp.is_file() and cp.suffix.lower() in IN_SET and cp.parent.name == "Consolidate":
                    cons = os.path.relpath(cp, (folder / "MultiTracks").resolve()).replace(os.sep, "/")
            got = next((n for n in (cons, (f.group(1) if f else None), t.name + ".wav")
                        if n and (folder / "MultiTracks" / n).is_file()
                        and not any(s.file == n for s in stems)), None)
            if got:
                c = re.search(r'<Color Value="(\d+)" />', body)
                stems.append(Stem(t.name, got, color=int(c.group(1)) if c else None))
                ends += _clip_ends(body, bpm)
        elif f:
            c = re.search(r'<Color Value="(\d+)" />', body)
            stems.append(Stem(t.name, f.group(1), color=int(c.group(1)) if c else None))
            ends += _clip_ends(body, bpm)

    sections = []
    loc = xml[xml.find("<Locators>"):xml.find("</Locators>\n", xml.find("<Locators>") + 12)]
    for time, name in re.findall(r"<Time Value=\"([\d.]+)\" />\s*<Name Value=\"([^\"]*)\"", loc):
        sections.append(Section(name.strip(), float(time)))     # a blank one marks where the song stops
    sections.sort(key=lambda s: s.time)

    song = Song(folder, title, key, bpm or 120.0, numerator, stems, sections, meter=meter)
    if own and Path(als_name).parent.name.lower() == "backup":
        song.notes.append(f"MultiTrack.als was edited in Live; the download as it came is read from {als_name!r}")
    elif own:
        song.notes.append(f"no MultiTrack.als; read from {als_name!r}")
    if not any(s.name for s in sections):
        from .arrange import sections_from_sets
        song.sections, source = sections_from_sets(folder)
        if song.sections:
            song.notes.append(f"{als_name} has no section markers; using the sections in {source!r}")
    for s in stems:
        path = folder / "MultiTracks" / s.file
        try:
            s.frames, s.rate = audio_info(path)
            s.size = path.stat().st_size
        except (FileNotFoundError, ValueError, OSError) as e:
            song.notes.append(f"couldn't read {s.file}: {e}")
    if song.sections and song.sections[0].time > 0 and not is_count_in(song.sections[0].name):
        # whatever comes before the first section is the count-in (usually the first two bars)
        song.sections.insert(0, Section("Count Off", 0.0))
    if edits and apply_section_edits(song):
        use_rendered_guide(song)
    lengths = [s.frames / s.rate * song.bpm / 60 for s in stems if s.frames]
    song.length = round(max(lengths), 6) if lengths else (sections[-1].time if sections else 0.0)
    if ends and max(ends) > 0 and (not lengths or max(ends) < song.length - 0.5):
        # the files can be padded far past the song (a download's stems all run the same long length);
        # where the set's clips stop is where the song ends
        song.length = round(max(ends), 6)
        song.notes.append(f"song length {song.length:g} beats: where the clips in {als_name} end (the files are longer)")
    return song


SETTINGS = "song.json"


def load_settings(folder: Path) -> dict:
    """Per-song choices made in the song editor (routing, reference track)."""
    p = Path(folder) / OUTPUT_FOLDER / SETTINGS
    try:
        data = shared.upgrade(p, json.loads(p.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return {}
    if isinstance(data, dict):            # aux names saved before a rename read as the new name
        if isinstance(data.get("routes"), dict):
            data["routes"] = {k: AUX_ALIASES.get(v, v) for k, v in data["routes"].items()}
        ref = data.get("reference")         # (before the tracks list: moved there by custom_tracks.load)
        if isinstance(ref, dict) and ref.get("aux"):
            ref["aux"] = AUX_ALIASES.get(ref["aux"], ref["aux"])
        if isinstance(ref, dict) and isinstance(ref.get("file"), str):     # a path saved under an earlier folder name
            for old in OLDER_OUTPUT_FOLDERS:
                if ref["file"].startswith(old + "/"):
                    ref["file"] = OUTPUT_FOLDER + ref["file"][len(old):]
                    break
    return data


def save_settings(folder: Path, data: dict) -> Path:
    p = Path(folder) / OUTPUT_FOLDER / SETTINGS
    p.parent.mkdir(parents=True, exist_ok=True)
    shared.write_json(p, data)
    return p


def route(song: Song, overrides: Dict[str, Optional[str]] = None) -> None:
    """Aux for every stem: overrides given here, then the song's saved routing
    (song editor), then the name rules."""
    saved = load_settings(song.folder).get("routes") or {}
    overrides = {**{k: canon_aux(v) for k, v in saved.items() if v is None or canon_aux(v)},
                 **{k: canon_aux(v) for k, v in (overrides or {}).items()}}
    for s in song.stems:
        if s.name in overrides:
            s.aux, s.check = overrides[s.name], False
            continue
        for pattern, aux, check in RULES:
            if re.search(pattern, s.name, re.I):
                s.aux, s.check = aux, check
                break


@dataclass
class Placement:
    """One section of the song placed in the new arrangement (all in beats)."""
    name: str
    src_start: float
    src_end: float
    dst_start: float
    tail: float = 0.0   # audio that rings on after the song ends (last section only)
    guide: Optional[Tuple[float, float]] = None   # play the Guide of this part of the song here instead of the audio's own
    lyric_src: Optional[int] = None   # whose lyrics play here: None = the audio's own section, -1 = none, else a section index
    fade: float = 0.0   # beats the stems fade out over at the end of this part (0 = none); Click and Guide never fade
    fade_in: float = 0.0   # beats the stems fade in over at its start
    no_vocals: bool = False   # the vocal tracks are silent here (muted, or it plays another section's audio, so they'd sing its words)
    slow: Optional[dict] = None   # the song slows down into this part: {"by": BPM, "bars"} (tempo.py)
    swap: List[tuple] = field(default_factory=list)   # bars played from elsewhere in the song:
                        # (beats into this part, how long, where in the song, with the vocal tracks, crossfades at its start and end); see `swapped`
    tracks: Dict[str, list] = field(default_factory=dict)   # {stem: its own `swap`, in place of that one}: (…, whether it plays there, …)
    fades: Dict[str, tuple] = field(default_factory=dict)   # {stem: (its own fade in, fade out, `cross`)}, None: the part's
    cross: Optional[Tuple[float, float]] = None   # the crossfade with the part before, set as both its ends: (beats before this part, beats into it)
    cut: bool = False   # with `cross`: the cut moves there instead
    guide_off: bool = False   # no Guide cue under this part (chosen by hand)
    lyric_alt: Optional[str] = None   # alternate lyrics chosen for this part ("" = the original; None = the default)
    pre: float = 0.0    # a pre-fade: the stems start this many beats early (the song's audio before the section),
                        # fading in so they're full on the part's downbeat; they replace the end of what came before
    guide_lib: str = ""   # the Guide cue comes from the cue folder (Config/Guide), not the song's own Guide
    counts: List[dict] = field(default_factory=list)   # the Guide counts in here: made.counts
    post: float = 0.0   # the stems ring on this many beats past the part's end, fading out, where nothing follows
                        # straight on (into a gap); they'd replace the start of what comes after
    xl: float = 0.0     # a crossfade with the part before, starting this many beats before this part (Arrangements)
    xr: float = 0.0     # a crossfade with the part after, running this many beats past this part's end
    xout: float = 0.0   # (a clip) Live crossfade at its end: the clip fades out over its last `xout` beats while
                        # the next clip, its partner, fades in over the same stretch with its own audio before its start
    xin: float = 0.0    # (a clip) the partner of the clip before's crossfade, this many beats long
    hard: str = ""      # "l" and/or "r": `xl` / `xr` moves the cut instead of crossfading over it
    pitch: int = 0      # (a clip from a set) its own transposition, on top of the service's
    gain: float = 0.0   # (a clip from a set) its own gain in dB, under the track's fader
    warp: Optional[List[Tuple[float, float]]] = None   # (a clip from a set) its warp markers: (clip beat, file seconds)
    src_stem: Optional["Stem"] = None   # (a clip from a set) the audio file it plays, when not the track's first

    @property
    def dst_end(self) -> float:
        """Where the section (and, for the last one, the song) really ends."""
        return self.dst_start + self.src_end - self.src_start


def is_count_in(name: str) -> bool:
    return bool(re.match(r"count", name, re.I))


def song_end(song: Song) -> float:
    """Where the music ends: the end marker after the last section if there is
    one, otherwise the end of the audio."""
    named = [s.time for s in song.sections if s.name]
    marks = [s.time for s in song.sections if not s.name and (not named or s.time > max(named))]
    return min(marks) if marks else song.length


def source_sections(song: Song) -> List[Tuple[str, float, float]]:
    """The song's sections as (name, start, end); the last ends where the music ends."""
    named = [s for s in song.sections if s.name]
    end = song_end(song)
    if not named:
        return [(song.title, 0.0, end)]
    out = [(s.name, s.time, named[i + 1].time if i + 1 < len(named) else end) for i, s in enumerate(named)]
    if out[0][1] > 0:
        out.insert(0, ("Count In", 0.0, out[0][1]))
    return out


def add_tail(song: Song, placements: List[Placement]) -> List[Placement]:
    """Let the audio ring on after the last section if it's the song's real ending."""
    if placements and abs(placements[-1].src_end - song_end(song)) < 1e-6 and not placements[-1].fade:
        placements[-1].tail = max(0.0, song.length - placements[-1].src_end)    # a faded last part ends silent instead
    return placements


VOCAL = re.compile(r"bgv|vocal|vox|choir|harm|alto|tenor|soprano", re.I)


def is_vocal(name: str) -> bool:
    return VOCAL.search(name) is not None


def unfaded(p: Placement) -> Placement:
    return Placement(p.name, p.src_start, p.src_end, p.dst_start, p.tail, p.guide, p.lyric_src) \
        if p.fade or p.fade_in or p.pre or p.post or p.xl or p.xr else p


def _crossed(placements: List[Placement], track: str) -> List[Placement]:
    """The parts with one stem's own fades in place of the part's, and each `cross` as the `xl` and `xr` of the two parts it joins."""
    out: List[Placement] = []
    for p in placements:
        fin, fout, own = p.fades.get(track) or (None, None, None)
        if fin is not None:
            p = replace(p, fade_in=fin, pre=0.0)
        if fout is not None:
            p = replace(p, fade=fout)
        cross, cut = (p.cross, p.cut) if own is None else (own, False)
        if cross is not None and out:
            hard = lambda had, end: had.replace(end, "") + (end if cut else "")
            out[-1] = replace(out[-1], xr=cross[1], hard=hard(out[-1].hard, "r"))
            p = replace(p, xl=cross[0], hard=hard(p.hard, "l"))
        out.append(p)
    return out


def swapped(placements: List[Placement], vocal: bool = False, track: str = "") -> List[Placement]:
    """The parts as their audio plays: one with bars borrowed from elsewhere (`swap`) becomes a piece for each stretch, with
    its own crossfades where they meet. The part's fades and crossfades stay at its own start and end. Lyrics, cues, the Click
    and the Guide go by the part itself. `vocal`: only what the vocal tracks play; they fade out into bars where they're off.
    `track`: a stem, which may have bars of its own, or be silent for some."""
    out: List[Placement] = []
    quiet: List[bool] = []                  # for each piece, whether this stem is silent there
    seams: Dict[int, Tuple[float, float]] = {}            # the crossfade before piece k: beats before the cut, and after it
    placements = _crossed(placements, track)
    for p in placements:
        alone = p.tracks.get(track)
        hush = vocal and (p.lyric_src == -1 or p.no_vocals)
        if not (p.swap if alone is None else alone):
            out.append(p)
            quiet.append(hush)
            continue
        length, at, runs = p.src_end - p.src_start, 0.0, []            # (into the part, how long, source, silent vocals, its own)
        for a, n, src, sing, fin, fout in p.swap if alone is None else alone:
            if a > at + 1e-6:
                runs.append((at, a - at, p.src_start + at, p.no_vocals, True))
            if fin:                         # two borrowed stretches in a row: the second one's start says
                seams[len(out) + len(runs)] = fin
            runs.append((a, n, src, not sing, False))
            if fout:
                seams[len(out) + len(runs)] = fout
            at = a + n
        if at < length - 1e-6:
            runs.append((at, length - at, p.src_start + at, p.no_vocals, True))
        for k, (a, n, src, silent, own) in enumerate(runs):
            first, last = k == 0, k == len(runs) - 1
            quiet.append(hush if own or abs(src - p.src_start - a) < 1e-6 and not silent else silent and (vocal or alone is not None) or vocal and p.lyric_src == -1)
            out.append(Placement(p.name, src, src + n, p.dst_start + a, tail=p.tail if last and own else 0.0, lyric_src=p.lyric_src,
                                 fade=min(p.fade, n) if last else 0.0, fade_in=min(p.fade_in, n) if first else 0.0, no_vocals=silent,
                                 pre=p.pre if first else 0.0, post=p.post if last else 0.0, xl=p.xl if first else 0.0,
                                 xr=p.xr if last else 0.0, hard=("l" if first and "l" in p.hard else "") + ("r" if last and "r" in p.hard else "")))
    for k, v in seams.items():
        if not 0 < k < len(out):
            continue
        r, nxt = out[k - 1], out[k]
        if abs(nxt.dst_start - r.dst_end) > 1e-6 or abs(nxt.src_start - r.src_end) < 1e-6 and quiet[k - 1] == quiet[k] \
                or r.xr or nxt.xl or nxt.pre or nxt.fade_in or r.fade:      # the part's own crossfade or fade is there
            continue
        out[k - 1], out[k] = replace(r, xr=v[1]), replace(nxt, xl=v[0])
    if not any(quiet):
        return out
    sings = [not q for q in quiet]
    for k, (r, nxt) in enumerate(zip(out, out[1:])):
        if k + 1 in seams and sings[k] and not sings[k + 1] and nxt.xl:
            out[k] = replace(out[k], fade=min(nxt.xl + r.xr, r.src_end - r.src_start + r.xr))
        if k + 1 in seams and sings[k + 1] and not sings[k] and r.xr:
            out[k + 1] = replace(out[k + 1], fade_in=min(r.xr + nxt.xl, nxt.src_end - nxt.src_start + nxt.xl))
    return [p for p, on in zip(out, sings) if on]


def _move_cuts(rs: List[Placement]) -> None:
    """A part cut in early (or ringing on late) with no crossfade: where two clips meet, the cut itself moves."""
    for r, nxt in zip(rs, rs[1:]):
        if abs(nxt.dst_start - r.dst_end) > 1e-6:
            continue
        if "r" in r.hard and r.xr > 0:
            by = min(r.xr, nxt.src_end - nxt.src_start - 1e-6)
            r.xr = 0.0
        elif "l" in nxt.hard and nxt.xl > 0:
            by = -min(nxt.xl, r.src_end - r.src_start - 1e-6, nxt.src_start)
            nxt.xl = 0.0
        else:
            continue
        r.src_end += by
        nxt.src_start += by
        nxt.dst_start += by


def prefaded(regions: List[Placement]) -> List[Placement]:
    """Crossfades, then pre-fades: where two clips meet and a crossfade is asked for, they cross the way Live does
    it (both play across the stretch, one fading out and the other in). A pre-fade starts `pre` beats early with the
    song's audio from before its section, fading in; the region before it is cut short there (it can't overlap)."""
    rs = [Placement(r.name, r.src_start, r.src_end, r.dst_start, fade=r.fade, fade_in=r.fade_in, pre=r.pre, post=r.post,
                    xl=r.xl, xr=r.xr, hard=r.hard) for r in regions]
    _move_cuts(rs)
    for k, r in enumerate(rs):
        nxt = rs[k + 1] if k + 1 < len(rs) else None
        if nxt is not None and (r.xr > 0 or nxt.xl > 0) and abs(nxt.dst_start - r.dst_end) < 1e-6:
            # the cut moves right by the right-hand amount; the crossfade covers both amounts, ending at the new cut
            right = max(0.0, min(r.xr, nxt.src_end - nxt.src_start - 1e-6))
            left = max(0.0, min(nxt.xl, r.src_end - r.src_start, nxt.src_start))
            if right > 0:
                r.src_end += right
                nxt.src_start += right
                nxt.dst_start += right
                nxt.fade = min(nxt.fade, nxt.src_end - nxt.src_start)
            length = min(left + right, r.src_end - r.src_start, nxt.src_end - nxt.src_start)
            if length > 0:
                r.xout = length
                nxt.xin = length
                nxt.fade_in = 0.0          # the crossfade is its fade-in
                nxt.pre = 0.0
            nxt.xl = r.xr = 0.0
        if r.xl > 0:                       # nothing right before it: a pre-fade instead
            r.pre = max(r.pre, r.xl)
        if r.xr > 0:                       # nothing right after it: it rings on into the gap
            r.post = max(r.post, r.xr)
        r.xl = r.xr = 0.0
    out: List[Placement] = []
    for r in rs:
        if r.pre > 0:
            prev = out[-1] if out else None
            room = r.dst_start if prev is None else r.dst_start - prev.dst_end
            pre = min(r.pre, r.src_start)
            if prev is not None and room < pre:
                if abs(room) < 1e-6:           # right after the part before: take its last bar(s)
                    pre = min(pre, prev.src_end - prev.src_start - 1e-6)
                    prev.src_end -= pre
                    prev.fade = min(prev.fade, prev.src_end - prev.src_start)
                else:
                    pre = max(0.0, room)
            elif prev is None:
                pre = min(pre, r.dst_start)
            if pre > 0:
                r.src_start -= pre
                r.dst_start -= pre
                r.fade_in = max(r.fade_in, pre)
            r.pre = 0.0
        out.append(r)
    # ringing on to the right with no crossfade partner: into a gap, or (from a pre-fade's neighbour) over what follows
    for k, r in enumerate(out):
        if r.post <= 0:
            continue
        nxt = out[k + 1] if k + 1 < len(out) else None
        if nxt is None:
            post = 0.0                       # the last part: its own ring-out (the tail) does this
        elif abs(nxt.dst_start - r.dst_end) < 1e-6:
            post = min(r.post, nxt.src_end - nxt.src_start - 1e-6)
            nxt.src_start += post
            nxt.dst_start += post
            nxt.fade_in = max(0.0, nxt.fade_in - post)
            nxt.fade = min(nxt.fade, nxt.src_end - nxt.src_start)
        else:
            post = max(0.0, min(r.post, nxt.dst_start - r.dst_end))      # into a gap: only as far as the gap
        if post > 0:
            r.src_end += post
            r.fade = max(r.fade, post)
        r.post = 0.0
    return out


def stem_regions(name: str, placements: List[Placement], bar: float) -> List[Placement]:
    """Where a stem's clips go: the Guide may come from a different part than the audio and
    switches a bar early at every cut; vocal tracks stay silent under parts with lyrics or vocals turned off."""
    if re.search(r"guide", name, re.I):
        own = [Placement(p.name, p.guide[0], p.guide[0] + min(p.src_end - p.src_start, p.guide[1] - p.guide[0]),
                         p.dst_start, p.tail) if p.guide else unfaded(p) for p in placements if not p.guide_off]
        return counted_in(guide_regions(audio_regions(own), bar), placements, bar)
    if re.search(r"click", name, re.I):
        return audio_regions([unfaded(p) for p in placements])          # the click never fades
    return prefaded(audio_regions(swapped(placements, vocal=is_vocal(name), track=name)))


def is_ending(name: str) -> bool:
    """A section that marks where a song ends: Ending or End (any number, e.g. "Ending 2").
    Not Outro: an Outro is played through, so the song ends after it."""
    return re.match(r"(ending|end)\b", re.sub(r"[^a-z0-9]+", " ", (name or "").lower()).strip()) is not None


def click_end(song: Song, placements: List[Placement]) -> float:
    """Where the click stops (a download's own Click can count on through the ring-out): the downbeat of the End
    the song finishes on (the first, when it finishes on several), or the end of its last section. An End whose
    click was switched on by hand keeps it."""
    from . import made
    k = len(placements)
    while k and is_ending(placements[k - 1].name) and not made.click_chosen(song, placements[k - 1].src_start):
        k -= 1
    if k < len(placements):
        return placements[k].dst_start
    return placements[-1].dst_end if placements else 0.0


def regions_for(stem: Stem, placements: List[Placement], song: Song) -> List[Placement]:
    """A stem's clips: as a set cut them (a set arrangement), else from the arrangement's placements, the Click's
    only up to click_end."""
    if stem.clips is not None:
        return [Placement(r.name, r.src_start, r.src_end, r.dst_start, fade=r.fade, fade_in=r.fade_in,
                          pitch=r.pitch, warp=r.warp, src_stem=r.src_stem, gain=r.gain) for r in stem.clips]
    regions = stem_regions(stem.name, placements, song.numerator)
    if re.search(r"click", stem.name, re.I) and not re.search(r"guide", stem.name, re.I):
        end = click_end(song, placements)
        regions = [r for r in regions if r.dst_start < end - 1e-6]
        for r in regions:
            r.src_end -= max(0.0, r.dst_end - end)
    return regions


def lyric_section(p: Placement, starts: Dict[float, int]) -> Optional[int]:
    """The song section whose lyrics play at this placement (None = no lyrics)."""
    if p.lyric_src is None:
        return starts.get(round(p.src_start, 6))
    return None if p.lyric_src < 0 else p.lyric_src


def straight_through(song: Song) -> List[Placement]:
    out = [Placement(n, a, b, a) for n, a, b in source_sections(song)]
    from . import made
    if made.is_made(song.folder):                  # a song without tracks keeps its fades on its sections
        made.apply_fades(song, out)
    return add_tail(song, out)


def sections_for_ableset(song: Song, placements: List[Placement] = None) -> List[Tuple[str, float, float]]:
    """(name, start, end) in beats, on the real section downbeats: Count In from
    bar 1 to the first section, then each section where it starts. (The Guide is
    what runs a bar ahead, so its cue lands in the bar before each section.)"""
    placements = placements if placements is not None else straight_through(song)
    return [("Count In" if i == 0 and is_count_in(p.name) else p.name, p.dst_start, p.dst_end)
            for i, p in enumerate(placements)]


def audio_regions(placements: List[Placement]) -> List[Placement]:
    """Join placements that continue straight on in the source, so audio is only
    cut where the arrangement actually jumps."""
    out: List[Placement] = []
    for p in placements:
        last = out[-1] if out else None
        # a faded part gets its own clip, so its fades land at its start and end
        if last and not last.fade and not last.post and not last.xr and not p.fade_in and not p.pre and not p.xl \
                and not (last.xl and p.xr and bool(last.hard) != bool(p.hard)) and abs(last.src_end - p.src_start) < 1e-6 \
                and abs(last.dst_end - p.dst_start) < 1e-6:
            out[-1] = Placement(last.name, last.src_start, p.src_end, last.dst_start, fade=p.fade, fade_in=last.fade_in,
                                pre=last.pre, post=p.post, xl=last.xl, xr=p.xr, hard=("l" if "l" in last.hard else "") + ("r" if "r" in p.hard else ""))
        else:
            out.append(Placement(p.name, p.src_start, p.src_end, p.dst_start, fade=p.fade, fade_in=p.fade_in, pre=p.pre,
                                 post=p.post, xl=p.xl, xr=p.xr, hard=p.hard))
    if out and placements[-1].tail:
        out[-1].src_end += placements[-1].tail   # the audio rings on past the end
    return out


def guide_regions(regions: List[Placement], bar: float) -> List[Placement]:
    """The guide calls out the next section in the bar before it, so at every cut
    the guide switches one bar early: you hear the cue for where you're going."""
    out = [Placement(r.name, r.src_start, r.src_end, r.dst_start) for r in regions]
    for prev, cur in zip(out, out[1:]):
        lead = min(bar, cur.src_start, prev.src_end - prev.src_start)
        prev.src_end -= lead
        cur.src_start -= lead
        cur.dst_start -= lead
    return out


COUNT_RING = 0.5            # beats the last number of a count may ring on past the downbeat


def counted_in(regions: List[Placement], placements: List[Placement], bar: float) -> List[Placement]:
    """The Guide's clips with each count put in (`Placement.counts`, made.counts): it takes the place of whatever the
    Guide had in those beats, so the two never talk over each other."""
    for p in placements:
        for c in (x for count in p.counts if count["ok"] for x in count["pieces"]):
            a, src = p.dst_start + c["start"], c["slot"][0] + c["skip"]
            b = a + c["beats"]
            if c["rings"]:                    # (not into the bar that calls the next part)
                b += max(0.0, min(COUNT_RING, p.dst_end - b - bar))
            out = []
            for r in regions:
                if r.dst_end <= a + 1e-6 or r.dst_start >= b - 1e-6:
                    out.append(r)
                    continue
                if r.dst_start < a - 1e-6:
                    out.append(replace(r, src_end=r.src_start + a - r.dst_start))
                if r.dst_end > b + 1e-6:
                    out.append(replace(r, src_start=r.src_start + b - r.dst_start, dst_start=b))
            regions = sorted(out + [Placement(p.name, src, src + b - a, a)], key=lambda r: r.dst_start)
    return regions


# --- writing the set ----------------------------------------------------------

class _Ids:
    """Hands out fresh ids so copied tracks never clash with what's in the set."""

    # AutomationTarget, ModulationTarget, Pointee, ControllerTargets.N, ...
    _POINTEE = re.compile(r'(<[\w.]*(?:Target|Pointee)[\w.]* Id=")(\d+)(")')

    def __init__(self, xml: str):
        self.next_pointee = int(re.search(r'<NextPointeeId Value="(\d+)"', xml).group(1))
        self.next_track = max(int(i) for i in re.findall(
            r'<(?:MidiTrack|AudioTrack|GroupTrack|ReturnTrack) Id="(\d+)"', xml)) + 1

    def track(self) -> int:
        self.next_track += 1
        return self.next_track - 1

    def renumber(self, body: str) -> str:
        mapping: Dict[str, str] = {}

        def sub(m):
            mapping[m.group(2)] = str(self.next_pointee)
            self.next_pointee += 1
            return m.group(1) + mapping[m.group(2)] + m.group(3)

        body = self._POINTEE.sub(sub, body)
        return re.sub(r'(<PointeeId Value=")(\d+)(")',
                      lambda m: m.group(1) + mapping.get(m.group(2), m.group(2)) + m.group(3), body)

    def finish(self, xml: str) -> str:
        return re.sub(r'<NextPointeeId Value="\d+"', f'<NextPointeeId Value="{self.next_pointee}"', xml, count=1)


# Live 12 renamed the master track (MainTrack, "AudioOut/Main") and changed some track and clip
# elements, so tracks and clips are made from Live 12 skeletons when the template is a Live 12 set.
LIVE12 = False


def use_template(xml: str) -> str:
    """Pick the skeletons that match the template's Live version (call at the start of a build)."""
    global LIVE12
    LIVE12 = main_track_at(xml) >= 0 and xml.find("<MainTrack") >= 0
    return xml


def main_track_at(xml: str) -> int:
    """Where the master track starts (MasterTrack before Live 12, MainTrack since)."""
    m = re.search(r"<(?:MasterTrack|MainTrack)\b", xml)
    return m.start() if m else -1


def main_target() -> str:
    return "AudioOut/Main" if LIVE12 else "AudioOut/Master"


def _skeleton(name: str) -> str:
    if LIVE12 and (SKELETONS / "live12" / name).exists():
        return (SKELETONS / "live12" / name).read_text(encoding="utf-8")
    return (SKELETONS / name).read_text(encoding="utf-8")


def _set_track_id(body: str, track_id: int) -> str:
    return re.sub(r'^(<\w+Track) Id="\d+"', rf'\1 Id="{track_id}"', body, count=1)


def _set_name(body: str, name: str) -> str:
    body = re.sub(r'<EffectiveName Value="[^"]*" />', f"<EffectiveName Value={quoteattr(name)} />", body, count=1)
    body = re.sub(r'<UserName Value="[^"]*" />', f"<UserName Value={quoteattr(name)} />", body, count=1)
    return re.sub(r'<MemorizedFirstClipName Value="[^"]*" />', '<MemorizedFirstClipName Value="" />', body, count=1)


def _into_group(body: str, group_id: int) -> str:
    body = re.sub(r'<TrackGroupId Value="-?\d+" />', f'<TrackGroupId Value="{group_id}" />', body, count=1)
    return re.sub(r'(<AudioOutputRouting>\s*<Target Value=")AudioOut/(?:Master|Main)("\s*/>\s*<UpperDisplayString Value=")[^"]*(")',
                  r"\1AudioOut/GroupTrack\2Group\3", body, count=1)


# ---- mixes: per song, which tracks play and how loud (Click and Guide aren't part of them) ----------

MIX_DB = (-60.0, 6.0)          # the volume range a mix can set, in dB (Live's fader tops out at +6 dB)


CUSTOM_MIX = "custom:"         # a custom track in a mix goes by its id ("custom:t1"); a stem goes by its name


def in_mixes(stem_name: str) -> bool:
    """Click and Guide are shared tracks in a service set, so a song's mix leaves them alone."""
    return stem_name.startswith(CUSTOM_MIX) or re.search(r"click|guide", stem_name, re.I) is None


def clean_mixes(raw, default=None) -> Tuple[List[dict], Optional[str]]:
    """[{name, tracks: {stem name: {"on": bool, "db": float}}}] and the default mix's name (or None)."""
    out, seen = [], set()
    for m in raw if isinstance(raw, list) else []:
        name = re.sub(r"\s+", " ", str((m or {}).get("name") or "")).strip()[:40]
        if not name or name.lower() in seen:
            continue
        seen.add(name.lower())
        tracks = {}
        for k, v in ((m.get("tracks") or {}) if isinstance(m.get("tracks"), dict) else {}).items():
            if not isinstance(v, dict) or not in_mixes(str(k)):
                continue
            t = {}
            if v.get("on") is False:
                t["on"] = False
            try:
                db = round(max(MIX_DB[0], min(MIX_DB[1], float(v.get("db") or 0))), 1)
            except (TypeError, ValueError):
                db = 0.0
            if db:
                t["db"] = db
            if t:
                tracks[str(k)[:80]] = t
        out.append({"name": name, "tracks": tracks})
    names = {m["name"] for m in out}
    return out, (default if default in names else None)


def service_mix(raw):
    """A song's "mix" in a service as it's used: a mix's name, "" for none, {"tracks": {...}} for one made for that
    service only (not saved with the song), or None for the song's default."""
    if isinstance(raw, str):
        return raw
    if isinstance(raw, dict) and isinstance(raw.get("tracks"), dict):
        return {"tracks": clean_mixes([{"name": "x", "tracks": raw["tracks"]}])[0][0]["tracks"]}
    return None


def mix_for(settings: dict, name=None) -> dict:
    """The tracks of a song's mix: `name`, or the song's default mix when None ("" = no mix: all on, 0 dB).
    A service's own mix (service_mix) is its tracks as they are."""
    if isinstance(name, dict):
        return dict(name.get("tracks") or {})
    mixes = settings.get("mixes") if isinstance(settings.get("mixes"), list) else []
    by = {m.get("name"): m for m in mixes if isinstance(m, dict)}
    m = by.get(settings.get("default_mix")) if name is None else by.get(name) if name else None
    if name and m is None:             # a mix the service picked that the song no longer has: its default
        m = by.get(settings.get("default_mix"))
    return dict(m.get("tracks") or {}) if m else {}


def set_mixer(body: str, on: bool = True, db: float = 0.0) -> str:
    """A track's activator (on/off) and volume fader (dB; Live stores the fader as a linear gain)."""
    gain = max(0.0003162277571, min(1.99526238, 10 ** (db / 20)))
    body = re.sub(r'(<Speaker>\s*<LomId Value="0" />\s*<Manual Value=")[^"]*(")', rf"\g<1>{'true' if on else 'false'}\2",
                  body, count=1)
    return re.sub(r'(<Volume>\s*<LomId Value="0" />\s*<Manual Value=")[^"]*(")', rf"\g<1>{gain:.10g}\2", body, count=1)


def stem_level(stem: "Stem", mix: Optional[dict]) -> Tuple[bool, float]:
    """A stem's on/off and level (dB): the set's own (a set arrangement starts from how the set was balanced),
    with the song's mix on top for the tracks it names. A track switched off in the set stays off."""
    t = (mix or {}).get(stem.name) if in_mixes(stem.name) else None
    on = stem.on and (t.get("on", True) is not False if t else True)
    return on, float(t.get("db") or 0) if t else float(stem.db or 0)


def stem_mixer(body: str, stem: "Stem", mix: Optional[dict]) -> str:
    """A stem's track with its stem_level on it."""
    t = (mix or {}).get(stem.name) if in_mixes(stem.name) else None
    on, db = stem_level(stem, mix)
    if on and not db and not t:
        return body
    return set_mixer(body, on, db)


def apply_mix(body: str, stem_name: str, mix: Optional[dict]) -> str:
    t = (mix or {}).get(stem_name)
    if not t or not in_mixes(stem_name):
        return body
    return set_mixer(body, t.get("on", True) is not False, float(t.get("db") or 0))


def custom_mixer(body: str, track: dict, mix: Optional[dict]) -> str:
    """A custom track's on/off and level in the song's mix."""
    return apply_mix(body, CUSTOM_MIX + track["id"], mix)


# ---- colours (Settings > Service defaults > Colours) ----------------------------------------------

# The reference set: song groups cycle blue, green, light yellow, red; PRODUCTIONS 40, Pad Group 41, Drum Pad 4
COLORS_DEFAULT = {"tracks": "multitracks", "clips": "multitracks", "songs": [23, 47, 31, 28], "productions": 40, "productions_tracks": "template",
                  "pads": 41, "drum_pad": 4, "click": 19, "guide": 19, "reference": 19}


def clean_colors(raw) -> dict:
    """{"tracks": "multitracks" | "group", "clips": "multitracks" | "group", "productions_tracks": "template" | "group", "songs": [Live colour index...],
    "productions", "pads", "drum_pad", "click", "guide", "reference": index}."""
    out = dict(COLORS_DEFAULT)
    if not isinstance(raw, dict):
        return out
    for k in ("tracks", "clips"):
        if raw.get(k) in ("multitracks", "group"):
            out[k] = raw[k]
    if raw.get("productions_tracks") in ("template", "group"):
        out["productions_tracks"] = raw["productions_tracks"]
    ok = lambda v: isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= 69
    if isinstance(raw.get("songs"), list):
        songs = [v for v in raw["songs"] if ok(v)][:24]
        out["songs"] = songs or list(COLORS_DEFAULT["songs"])
    for k in ("productions", "pads", "drum_pad", "click", "guide", "reference"):
        if ok(raw.get(k)):
            out[k] = raw[k]
    return out


def set_color(body: str, color: Optional[int]) -> str:
    """A track's colour (its first <Color>, the track's own; clips come later)."""
    if color is None:
        return body
    return re.sub(r'<Color Value="\d+" />', f'<Color Value="{int(color)}" />', body, count=1)


def clips_like_track(body: str, color: Optional[int] = None) -> str:
    """Every audio clip on a track takes `color`, else the track's own colour, as Live does when you record or
    drop one (the clip skeleton's own colour was showing: green on every clip)."""
    if color is None:
        m = re.search(r'<Color Value="(\d+)" />', body)
        if m is None:
            return body
        color = int(m.group(1))
    return re.sub(r'(<AudioClip Id="\d+" Time="[^"]*">.*?<Color Value=")\d+(" />)',
                  rf"\g<1>{int(color)}\2", body, flags=re.S)


def clip_color(colors: dict, stem: "Stem", group: int) -> Optional[int]:
    """A song track's clips (Settings > Colors > Clips in a song): the group's colour or the MultiTracks colour,
    whatever the track itself is. Click and Guide clips match their own track (None: the track's colour)."""
    colors = colors or COLORS_DEFAULT
    if re.search(r"click|guide", stem.name, re.I):
        return None
    if colors.get("clips") == "group":
        return group
    return stem.color


def song_color(colors: dict, k: int) -> int:
    songs = (colors or COLORS_DEFAULT).get("songs") or COLORS_DEFAULT["songs"]
    return songs[k % len(songs)]


def track_color(colors: dict, stem: "Stem", group: int) -> Optional[int]:
    """A song's track: Click and Guide always take their own colours (they aren't the song's tracks, even
    inside a song set's group); the rest keep the MultiTracks colour or take the group's."""
    colors = colors or COLORS_DEFAULT
    for word in ("click", "guide"):
        if re.search(word, stem.name, re.I):
            return colors.get(word, COLORS_DEFAULT[word])
    return group if colors.get("tracks") == "group" else stem.color


def _set_sends(body: str, aux: Optional[str]) -> str:
    aux = canon_aux(aux)
    on = AUXES.index(aux) if aux else -1

    def sub(m):
        value = SEND_ON if int(m.group(2)) == on else SEND_OFF
        return m.group(1) + value + m.group(3)

    return re.sub(r'(<TrackSendHolder Id="(\d+)">\s*<Send>\s*<LomId Value="0" />\s*<Manual Value=")[^"]*(")',
                  sub, body)


_ARRANGER_EVENTS = re.compile(r"(<ArrangerAutomation>\s*)(<Events />|<Events>.*?</Events>)", re.S)


def _clear_arranger_clips(body: str) -> str:
    """Empty the track's arrangement (the first ArrangerAutomation is the main sequencer)."""
    return _ARRANGER_EVENTS.sub(r"\1<Events />", body, count=1)


def _insert_arranger_clips(body: str, clips: str) -> str:
    m = _ARRANGER_EVENTS.search(body)
    if m.group(2) != "<Events />" and "Clip " in m.group(2):
        raise ValueError("track already has arrangement clips")
    return body[:m.start(2)] + "<Events>\n" + clips + "\n</Events>" + body[m.end(2):]


@dataclass
class FileLocation:
    """Where a clip's audio lives. Song sets sit inside the song folder (a Live
    project), so paths are project-relative. Service sets sit elsewhere and use
    a path relative to the set file, plus the full path as a fallback."""
    relative: str
    relative_type: int = 3      # 3 = relative to the Live project, 1 = relative to the set file
    absolute: str = ""


def _between(markers: List[Tuple[float, float]]):
    """The file second at a clip beat, by its warp markers (second, beat), going on at the same speed past either end."""
    pts = sorted((b, s) for s, b in markers)

    def seconds(beat: float) -> float:
        i = next((k for k in range(1, len(pts)) if beat <= pts[k][0]), len(pts) - 1)
        (b0, s0), (b1, s1) = pts[i - 1], pts[i]
        return s0 + (beat - b0) * (s1 - s0) / (b1 - b0)
    return seconds


def _audio_clip(stem: Stem, song: Song, clip_id: int, region: Placement = None,
                offset: float = 0.0, transpose: int = 0, location: FileLocation = None,
                audio_offset: float = 0.0, warp_points: List[Tuple[float, float]] = None, bend=None) -> str:
    """An arrangement clip playing `region` of the stem, warped straight at the song tempo.
    Laid out the way Live writes a split clip: the clip's beat 0 is the region start."""
    c = _skeleton("audio_clip.xml")
    total = song.length
    region = region or Placement(stem.name, 0.0, total, 0.0)
    name = stem.name
    if region.src_stem is not None:          # a set's clip playing another file than the track's first
        stem = region.src_stem
    transpose += region.pitch
    if region.warp:                          # a set's own warp markers: (clip beat, file seconds)
        warp_points = region.warp
        total = max(total, region.src_end, max(b for b, _ in region.warp))
    if region.src_end > total and stem.frames and stem.rate:    # e.g. a cue past the song's end in the Guide
        total = max(region.src_end, stem.frames / stem.rate * song.bpm / 60)
    s0, length, dst = region.src_start, region.src_end - region.src_start, region.dst_start + offset
    location = location or FileLocation(posixpath.normpath("MultiTracks/" + stem.file))
    spb = 60 / song.bpm  # seconds per beat
    # a crossfade partner, as Live writes one: the clip's beat 0 stays where the crossfade starts and its start
    # marker moves in, so the audio the crossfade fades in from is inside the clip
    lead = min(region.xin, s0) if region.xin else 0.0
    s0 -= lead
    values = {
        "CurrentStart": dst, "CurrentEnd": dst + length, "LoopStart": lead, "LoopEnd": lead + length,
        "StartRelative": 0, "OutMarker": total - s0, "HiddenLoopStart": -s0, "HiddenLoopEnd": total - s0,
    }
    c = re.sub(r'<AudioClip Id="\d+" Time="[^"]*"', f'<AudioClip Id="{clip_id}" Time="{dst:.10g}"', c, count=1)
    for tag, v in values.items():
        c = re.sub(rf'<{tag} Value="[^"]*" />', f'<{tag} Value="{v:.10g}" />', c, count=1)
    c = re.sub(r'<LoopOn Value="[^"]*" />', '<LoopOn Value="false" />', c, count=1)
    c = re.sub(r'<Name Value="[^"]*" />', f"<Name Value={quoteattr(name)} />", c, count=1)
    c = re.sub(r'<RelativePathType Value="\d+" />', f'<RelativePathType Value="{location.relative_type}" />', c)
    c = re.sub(r'<RelativePath Value="[^"]*" />', f"<RelativePath Value={quoteattr(location.relative)} />", c)
    c = re.sub(r'<Path Value="[^"]*" />', f"<Path Value={quoteattr(location.absolute)} />", c)
    c = re.sub(r'<WarpMode Value="\d+" />', f'<WarpMode Value="{WARP_MODE}" />', c)
    c = re.sub(r'<PitchCoarse Value="[^"]*" />', f'<PitchCoarse Value="{transpose}" />', c)
    if region.gain:
        c = re.sub(r'<SampleVolume Value="[^"]*" />', f'<SampleVolume Value="{10 ** (region.gain / 20):.10g}" />', c, count=1)
    c = re.sub(r'<OriginalFileSize Value="\d+" />', f'<OriginalFileSize Value="{stem.size}" />', c)
    c = re.sub(r'<OriginalCrc Value="\d+" />', '<OriginalCrc Value="0" />', c)
    c = re.sub(r'<DefaultDuration Value="\d+" />', f'<DefaultDuration Value="{stem.frames}" />', c)
    c = re.sub(r'<DefaultSampleRate Value="\d+" />', f'<DefaultSampleRate Value="{stem.rate}" />', c)
    tick = 0.03125
    # audio_offset: where (seconds) the song's beat 0 is in this file (a reference recording)
    if warp_points:       # a recording at its own tempo: (song beat, file seconds) pairs, in clip beats
        markers = [(sec, beat - s0) for beat, sec in warp_points]
    else:
        markers = [(audio_offset, -s0)] if s0 else []
        markers += [(s0 * spb + audio_offset, 0.0), ((s0 + tick) * spb + audio_offset, tick)]
    fout = min(max(region.fade, region.xout), length)
    fin = 0.0 if region.xin else min(region.fade_in, length - fout)        # Live: fade in + fade out fit in the clip
    if bend and dst + length > bend.points[0][0] + 1e-6:
        # the set's tempo changes while this still sounds (service.Bend): markers from there on keep it at its own speed
        old, seconds = markers, _between(markers)
        at = lambda beat: lead + bend.to_set(dst + beat - lead) - bend.to_set(dst)
        cuts = [p - dst + lead for p, _ in bend.points]
        first, last = min(b for _, b in old), max(max(b for _, b in old), cuts[-1])
        beats = sorted({round(b, 9) for b in [b for _, b in old] + [c for c in cuts if c > first] + [last + tick]})
        markers = [(seconds(b), at(b)) for b in beats]
        new = {"CurrentStart": bend.to_set(dst), "CurrentEnd": bend.to_set(dst + length), "LoopEnd": at(lead + length),
               "OutMarker": at(total - s0), "HiddenLoopEnd": at(total - s0)}
        c = re.sub(r'(<AudioClip Id="\d+" Time=)"[^"]*"', rf'\g<1>"{new["CurrentStart"]:.10g}"', c, count=1)
        for tag, v in new.items():
            c = re.sub(rf'<{tag} Value="[^"]*" />', f'<{tag} Value="{v:.10g}" />', c, count=1)
        fout, fin = at(lead + length) - at(lead + length - fout), at(lead + fin) - at(lead)
    xml_markers = "".join(f'<WarpMarker Id="{i}" SecTime="{sec:.17g}" BeatTime="{beat:.17g}" />'
                          for i, (sec, beat) in enumerate(markers))
    c = re.sub(r"<WarpMarkers>.*?</WarpMarkers>", f"<WarpMarkers>{xml_markers}</WarpMarkers>", c, flags=re.S)
    if fout > 0:                 # warped, so fades are in beats
        c = re.sub(r'<FadeOutLength Value="[^"]*" />', f'<FadeOutLength Value="{fout:.10g}" />', c, count=1)
        c = re.sub(r'<IsDefaultFadeOut Value="[^"]*" />', '<IsDefaultFadeOut Value="false" />', c, count=1)
    if region.xin:               # this clip's fade-in is the clip before's crossfade (Live: CrossfadeInState 1)
        c = re.sub(r'<CrossfadeInState Value="[^"]*" />', '<CrossfadeInState Value="1" />', c, count=1)
        c = re.sub(r'<IsDefaultFadeIn Value="[^"]*" />', '<IsDefaultFadeIn Value="false" />', c, count=1)
    if fin > 0:
        c = re.sub(r'<FadeInLength Value="[^"]*" />', f'<FadeInLength Value="{fin:.10g}" />', c, count=1)
        c = re.sub(r'<IsDefaultFadeIn Value="[^"]*" />', '<IsDefaultFadeIn Value="false" />', c, count=1)
    return c


def _midi_clip(name: str, start: float, end: float, clip_id: int, color: Optional[int] = None) -> str:
    c = _skeleton("midi_clip.xml")
    length = end - start
    c = re.sub(r'<MidiClip Id="\d+" Time="[^"]*"', f'<MidiClip Id="{clip_id}" Time="{start:g}"', c, count=1)
    c = re.sub(r'<CurrentStart Value="[^"]*" />', f'<CurrentStart Value="{start:g}" />', c, count=1)
    c = re.sub(r'<CurrentEnd Value="[^"]*" />', f'<CurrentEnd Value="{end:g}" />', c, count=1)
    for tag in ("LoopEnd", "OutMarker"):
        c = re.sub(rf'<{tag} Value="[^"]*" />', f'<{tag} Value="{length:g}" />', c, count=1)
    c = re.sub(r'<Name Value="[^"]*" />', f"<Name Value={quoteattr(name)} />", c, count=1)
    if color is not None:
        c = re.sub(r'<Color Value="\d+" />', f'<Color Value="{color}" />', c, count=1)
    return c


_SEND = re.compile(r'\s*<TrackSendHolder Id="(\d+)">.*?</TrackSendHolder>', re.S)


def _fit_returns(xml: str, ids: "_Ids") -> str:
    """Make the template have one return track per Aux Return: drop the last ones, or copy the
    last one. Every track has a send for each return, so those follow."""
    want = len(AUXES)
    rets = [t for t in als.tracks(xml) if t.kind == "ReturnTrack"]
    have = len(rets)
    if not rets or have == want:
        return xml
    if have > want:
        for t in reversed(rets[want:]):
            rest = xml[t.end:]
            xml = xml[:t.start] + rest[len(rest) - len(rest.lstrip()):]
        return _SEND.sub(lambda m: "" if int(m.group(1)) >= want else m.group(0), xml)
    last = rets[-1]
    copies = ""
    for _ in range(have, want):
        copies += "\n\t\t\t" + _set_track_id(ids.renumber(last.body(xml)), ids.track())
    xml = xml[:last.end] + copies + xml[last.end:]
    return _match_sends(xml, ids)


def _match_sends(xml: str, ids: "_Ids") -> str:
    """Every track gets exactly one send per Aux Return (tracks made from the skeletons start with
    the template's twelve)."""
    want = len(AUXES)
    for t in reversed(list(als.tracks(xml))):
        body = t.body(xml)
        holders = list(_SEND.finditer(body))
        if not holders or len(holders) == want:
            continue
        if len(holders) > want:
            body = _SEND.sub(lambda m: "" if int(m.group(1)) >= want else m.group(0), body)
        else:
            tail, extra = holders[-1], ""
            for k in range(len(holders), want):
                h = ids.renumber(tail.group(0))
                h = re.sub(r'(<TrackSendHolder Id=")\d+', rf"\g<1>{k}", h, count=1)
                extra += re.sub(r'(<Send>\s*<LomId Value="0" />\s*<Manual Value=")[^"]*(")', rf"\g<1>{SEND_OFF}\2", h, count=1)
            body = body[:tail.end()] + extra + body[tail.end():]
        xml = xml[:t.start] + body + xml[t.end:]
    return xml


def _rename_returns(xml: str, ids: "_Ids" = None) -> str:
    if ids is not None:
        xml = _fit_returns(xml, ids)
    returns = [t for t in als.tracks(xml) if t.kind == "ReturnTrack"]
    if len(returns) != len(AUXES):
        raise ValueError(f"template has {len(returns)} return tracks; expected {len(AUXES)}")
    for t, name in reversed(list(zip(returns, AUXES))):
        letter = chr(ord("A") + returns.index(t))
        body = t.body(xml)
        body = re.sub(r'<EffectiveName Value="[^"]*" />', f"<EffectiveName Value={quoteattr(letter + '-' + name)} />", body, count=1)
        body = re.sub(r'<UserName Value="[^"]*" />', f"<UserName Value={quoteattr(name)} />", body, count=1)
        xml = xml[:t.start] + body + xml[t.end:]
    return xml


def _set_tempo(xml: str, bpm: float, numerator: int, meter: str = "") -> str:
    m = main_track_at(xml)
    head, master = xml[:m], xml[m:]
    tempo = master.find("<Tempo>")
    end = master.find("</Tempo>", tempo)
    block = master[tempo:end]
    block = re.sub(r'<Manual Value="[^"]*" />', f'<Manual Value="{bpm:g}" />', block, count=1)
    target = re.search(r'<AutomationTarget Id="(\d+)"', block).group(1)
    master = master[:tempo] + block + master[end:]
    # the tempo automation lane holds the starting value too
    master = re.sub(rf'(<PointeeId Value="{target}" />.*?<FloatEvent Id="\d+" Time="-63072000" Value=")[^"]*(")',
                    rf"\g<1>{bpm:g}\2", master, count=1, flags=re.S)
    # the time signature: the starting value and its automation lane
    value = signature_value(meter or f"{numerator}/4")
    master = re.sub(r'(<TimeSignature>.*?<Manual Value=")\d+(")', rf"\g<1>{value}\2", master, count=1, flags=re.S)
    master = re.sub(r'(<EnumEvent (?:Id="\d+" )?Time="-63072000" Value=")\d+(")', rf"\g<1>{value}\2", master, count=1)
    return head + master


def signature_steps(song: Song, placements: List[Placement]) -> List[Tuple[float, str]]:
    """(set beat, beats per bar) wherever an odd bar of a song without tracks plays in this arrangement (a 5/4
    bar in a 4/4 song), and back to the song's meter after it. [] for any other song."""
    from . import made
    if not made.is_made(song.folder):
        return []
    out: List[Tuple[float, str]] = []
    for at, length, odd, usual in made.odd_bars(song.folder):
        for p in placements:
            if p.src_start - 1e-6 <= at and at + length <= p.src_end + 1e-6:
                d = p.dst_start + (at - p.src_start)
                out += [(d, odd), (d + length, usual)]
    out.sort()
    tidy: List[Tuple[float, str]] = []
    for d, b in out:                      # an odd bar straight after another: one change, not back-and-forth
        if tidy and abs(tidy[-1][0] - d) < 1e-6:
            tidy[-1] = (d, b)
        else:
            tidy.append((d, b))
    return tidy


def _set_signature_steps(xml: str, steps: List[Tuple[float, str]]) -> str:
    """Time signature changes on the main track's automation lane, after its starting value."""
    if not steps:
        return xml
    m = main_track_at(xml)
    head, master = xml[:m], xml[m:]
    first = re.search(r'<EnumEvent (?:Id="\d+" )?Time="-63072000" Value="\d+" />', master)
    if not first:
        return xml
    events = "".join(f'\n<EnumEvent Id="{900000 + i}" Time="{d:g}" Value="{signature_value(m)}" />'
                     for i, (d, m) in enumerate(steps))
    return head + master[:first.end()] + events + master[first.end():]


DEFAULT_LAYOUT = "Default"          # the lyrics layout every song has: its chunks (lyric_text.DEFAULT)


def build(song: Song, template: Path, placements: List[Placement] = None, name: str = None,
          lyric_clips: Dict[str, List[str]] = None, mix: Optional[dict] = None, colors: Optional[dict] = None,
          bpm: Optional[float] = None, cue_tracks: Optional[list] = None, notes: Optional[list] = None, rig: Optional[dict] = None) -> str:
    """lyric_clips: clips for the lyrics tracks, keyed by layout name (Default first), plus "Spanish". mix: the song's mix (mix_for).
    bpm: the set's tempo when it isn't the song's own (the clips are warped, so Live stretches them).
    cue_tracks: cues.tracks; notes: what to tell the user about them and the outputs; rig: rig.load."""
    lyric_clips = lyric_clips or {}
    placements = placements if placements is not None else straight_through(song)
    regions = audio_regions(placements)
    xml = use_template(als.read_als(template))
    ids = _Ids(xml)
    from . import rig as rigs
    said: list = []
    xml = rigs.prepare(_rename_returns(xml, ids), ids, rig, said)
    if notes is not None and lyric_clips:
        notes += [text for text, kind in said if kind == "lyrics-output"]
    check_meter(song)
    xml = _set_tempo(xml, bpm or song.bpm, song.numerator, song.meter)
    from . import tempo
    steps, ramps = tempo.of_song(placements, bpm or song.bpm, song.numerator)
    if steps:                                   # the arrangement slows down partway through
        xml = tempo.write(xml, [(0.0, bpm or song.bpm)] + steps, ramps)
    xml = _set_signature_steps(xml, signature_steps(song, placements))      # odd bars (a 5/4 bar in 4/4)
    xml = re.sub(r"<Locators>\s*<Locators>.*?</Locators>\s*</Locators>",
                 "<Locators>\n\t\t\t<Locators />\n\t\t</Locators>", xml, count=1, flags=re.S)

    # Pull the template's own tracks out; they go into the song group. Its service production
    # tracks (the groups: PRODUCTIONS, Pad Group …, and the Drum Pad) aren't part of a song set.
    from . import production as prod
    tts = prod.template_tracks(xml)
    by_id = {t.id: t for t in tts}
    own = [t for t in tts if t.kind in ("MidiTrack", "AudioTrack") and not prod.is_kept(t, by_id)]
    bodies = {t.name: t.body(xml) for t in own}
    drop = [t for t in tts if t.kind in ("MidiTrack", "AudioTrack", "GroupTrack")]
    for t in reversed(drop):
        rest = xml[t.end:]
        xml = xml[:t.start] + rest[len(rest) - len(rest.lstrip()):]
    insert_at = drop[0].start        # nothing before it changed: the song group goes there

    group_id = ids.track()
    group = _skeleton("group_track.xml")
    group = _set_track_id(ids.renumber(group), group_id)
    group = _set_name(group, name or f"{song.title} {meter_label(song)} {(bpm or song.bpm):g}bpm")
    gcol = song_color(colors or COLORS_DEFAULT, 0)         # a song set's group: the first song colour
    group = set_color(group, gcol)
    group = _set_sends(group, None)
    parts = [group]

    clip_id = 0
    by_name = {s.name.lower(): s for s in song.stems}

    def audio_track(stem: Stem) -> str:
        nonlocal clip_id
        body = ids.renumber(_skeleton("audio_track.xml"))
        body = _set_track_id(body, ids.track())
        body = _set_name(body, stem.name)
        body = _into_group(body, group_id)
        body = _set_sends(body, stem.aux)
        body = stem_mixer(body, stem, mix)
        body = set_color(body, track_color(colors or COLORS_DEFAULT, stem, gcol))
        clips = []
        is_guide = re.search(r"guide", stem.name, re.I) is not None
        for r in regions_for(stem, placements, song):
            clips.append(_audio_clip(stem, song, clip_id, r))
            clip_id += 1
        body = _insert_arranger_clips(body, "\n".join(clips))
        return clips_like_track(body, clip_color(colors, stem, gcol))

    def template_track(name: str, new_name: Optional[str] = None, clear: bool = False) -> str:
        body = ids.renumber(bodies[name])
        body = _set_track_id(body, ids.track())
        if new_name:
            body = _set_name(body, new_name)
        if clear:
            body = _clear_arranger_clips(body)
        return _into_group(body, group_id)

    ordered = [s for s in song.stems if re.search(r"click", s.name, re.I)] + \
              [s for s in song.stems if re.search(r"guide", s.name, re.I)]
    rest = [s for s in song.stems if s not in ordered]
    for s in ordered:
        parts.append(audio_track(s))

    sections = template_track("Sections", clear=True)
    clips = "\n".join(_midi_clip(n, a, b, i) for i, (n, a, b) in enumerate(sections_for_ableset(song, placements)))
    parts.append(_insert_arranger_clips(sections, clips))

    for s in rest:
        parts.append(audio_track(s))

    ref = None if song.set_path else reference_stem(song)      # a set arrangement plays its own audio only
    if song.set_reference is not None:          # the set's own reference recording, as it plays there; built switched off
        rs = song.set_reference
        body = ids.renumber(_skeleton("audio_track.xml"))
        body = _set_track_id(body, ids.track())
        body = _set_name(body, "Reference")
        body = _into_group(body, group_id)
        body = _set_sends(body, None)
        body = set_color(body, (colors or COLORS_DEFAULT).get("reference", COLORS_DEFAULT["reference"]))
        clips = []
        for r in regions_for(rs, placements, song):
            clips.append(_audio_clip(rs, song, clip_id, r))
            clip_id += 1
        parts.append(set_mixer(clips_like_track(_insert_arranger_clips(body, "\n".join(clips))), on=False))
    if ref is not None:
        stem, rel, off, ref_name, ref_aux, ref_warp = ref
        body = ids.renumber(_skeleton("audio_track.xml"))
        body = _set_track_id(body, ids.track())
        body = _set_name(body, ref_name)
        body = _into_group(body, group_id)
        body = _set_sends(body, ref_aux)
        body = set_color(body, (colors or COLORS_DEFAULT).get("reference", COLORS_DEFAULT["reference"]))
        clips = []
        for r, r_off, r_warp in reference_clips(song, ref, stem_regions("Reference", placements, song.numerator)):
            clips.append(_audio_clip(stem, song, clip_id, r, transpose=reference_transpose(song),     # follows the
                                     location=FileLocation(rel), audio_offset=r_off, warp_points=r_warp))  # arrangement
            clip_id += 1
        parts.append(clips_like_track(_insert_arranger_clips(body, "\n".join(clips))))

    for track, clips_for in ([] if song.set_path else custom_tracks_for_set(song, placements)):
        body = ids.renumber(_skeleton("audio_track.xml"))
        body = _set_track_id(body, ids.track())
        body = _set_name(body, track["name"])
        body = _into_group(body, group_id)
        body = custom_mixer(_set_sends(body, track["aux"]), track, mix)
        if (colors or COLORS_DEFAULT).get("tracks") == "group":
            body = set_color(body, gcol)
        clips = []
        for stem, rel, region, transpose, audio_offset, warp in clips_for:
            clips.append(_audio_clip(stem, song, clip_id, region, transpose=transpose,
                                     location=FileLocation(rel), audio_offset=audio_offset, warp_points=warp))
            clip_id += 1
        clip_col = gcol if (colors or COLORS_DEFAULT).get("clips") == "group" else None
        parts.append(clips_like_track(_insert_arranger_clips(body, "\n".join(clips)), clip_col) if clips else body)

    lyrics_template = next((n for n in bodies if "lyric" in n.lower()), None)
    built_ref = song.set_reference is not None or ref is not None
    from . import cues
    filled = {cues.model(t, bodies) for t in cue_tracks or []}        # a cue track takes the place of the template's own
    for n in bodies:
        if n != "Sections" and n != lyrics_template and n not in filled and not (built_ref and n.strip().lower() == "reference"):
            parts.append(template_track(n))           # (the template's empty Reference: one was built above)
    if lyrics_template:
        for version in [DEFAULT_LAYOUT] + [k for k in lyric_clips if k not in (DEFAULT_LAYOUT, "Spanish")]:
            body = template_track(lyrics_template, f"Lyrics {version} +LYRICS", clear=True)
            if lyric_clips.get(version):
                body = _insert_arranger_clips(body, "\n".join(lyric_clips[version]))
            parts.append(body)
        # Spanish on the same clip times, no notes (spanish_lyrics): SundayBridge shows it on phones
        body = template_track(lyrics_template, "Español +LYRICS", clear=True)
        if lyric_clips.get("Spanish"):
            body = _insert_arranger_clips(body, "\n".join(lyric_clips["Spanish"]))
        parts.append(body)
    parts += cues.in_order(cue_tracks or [], bodies, lyrics_template, lambda n, new: template_track(n, new, clear=True),
                           _insert_arranger_clips, notes if notes is not None else [])

    xml = xml[:insert_at] + "\n\t\t\t".join(parts) + "\n\t\t\t" + xml[insert_at:]
    return ids.finish(_match_sends(xml, ids))


def audio_info(path: Path):
    """(frames, sample rate) of a WAV or AIFF file; raises ValueError otherwise."""
    path = Path(path)
    if path.suffix.lower() in (".aif", ".aiff"):
        import struct
        data = path.read_bytes()[:1 << 16]
        if data[:4] != b"FORM" or data[8:12] not in (b"AIFF", b"AIFC"):
            raise ValueError("not an AIFF file")
        i = 12
        while i + 8 <= len(data):
            cid, size = data[i:i + 4], struct.unpack(">I", data[i + 4:i + 8])[0]
            if cid == b"COMM":
                _, frames, _ = struct.unpack(">hIh", data[i + 8:i + 16])
                exp, mant = struct.unpack(">HQ", data[i + 16:i + 26])   # 80-bit extended rate
                rate = mant * 2.0 ** ((exp & 0x7FFF) - 16383 - 63)
                return frames, int(round(rate))
            i += 8 + size + (size & 1)
        raise ValueError("no COMM chunk")
    try:
        with wave.open(str(path)) as w:
            return w.getnframes(), w.getframerate()
    except (wave.Error, EOFError) as e:
        raise ValueError(str(e))


IN_SET = (".wav", ".aif", ".aiff")


def clean_marks(raw) -> List[Tuple[float, float]]:
    """A reference's alignment marks, [(song beat, seconds into the file)], in song order. Both numbers
    must move forward together; a list that doesn't (or isn't numbers) is dropped."""
    out: List[Tuple[float, float]] = []
    try:
        pts = sorted((float(b), float(t)) for b, t in (raw or []))
    except (TypeError, ValueError):
        return []
    for b, t in pts[:64]:
        if b != b or t != t:
            return []
        if out and (b <= out[-1][0] + 1e-6 or t <= out[-1][1] + 1e-6):
            return []
        out.append((round(b, 4), round(t, 4)))
    return out


def reference_map(ref: dict, bpm: float):
    """Where in the reference file each song beat is: a function beat -> seconds, and the marks it
    came from. No marks: one straight line at the song's tempo from `offset`. One mark: the same line
    through it. Two or more: straight pieces between the marks (the recording's own tempo), carried on
    past the first and last with their pieces' pace."""
    spb = 60.0 / bpm
    marks = clean_marks(ref.get("marks"))
    if len(marks) >= 2:
        def at(beat: float) -> float:
            i = 0
            while i < len(marks) - 2 and beat > marks[i + 1][0]:
                i += 1
            (b0, t0), (b1, t1) = marks[i], marks[i + 1]
            return t0 + (beat - b0) * (t1 - t0) / (b1 - b0)
        return at, marks
    if marks:
        offset = marks[0][1] - marks[0][0] * spb
    else:
        offset = float(ref.get("offset") or 0.0)
    return (lambda beat: offset + beat * spb), marks


def clean_ref_map(raw) -> List[Tuple[float, float, Optional[float], Optional[float]]]:
    """A reference's section map: [(song beat from, to, seconds in the file at `from`, at `to`)], in song
    order, the pieces not overlapping. `None` seconds: the recording doesn't have that stretch (nothing of
    it plays there). Each piece runs forward in the file, but a piece may start anywhere in it, so a
    recording laid out differently (a section left out, repeated, moved) still lines up section by
    section. Pieces that don't make sense are dropped one by one, the rest kept."""
    out: list = []
    try:
        items = list(raw or [])[:400]
    except TypeError:
        return []
    pts = []
    for it in items:
        try:
            b0, b1 = float(it[0]), float(it[1])
            s0 = None if it[2] is None else float(it[2])
            s1 = None if it[3] is None else float(it[3])
        except (TypeError, ValueError, IndexError):
            continue
        if not (b1 > b0) or b0 != b0 or b1 != b1 or (s0 is None) != (s1 is None):
            continue
        if s0 is not None and (s0 != s0 or s1 != s1 or not (s1 > s0) or abs(s0) > 1e6 or abs(s1) > 1e6):
            continue
        pts.append((round(b0, 4), round(b1, 4), None if s0 is None else round(s0, 4), None if s1 is None else round(s1, 4)))
    pts.sort(key=lambda x: x[0])
    for p in pts:
        if out and p[0] < out[-1][1] - 1e-6:
            continue
        out.append(p)
    return out


def reference_pieces(ref: dict, bpm: float, length: float):
    """Where each stretch of the song plays from in the reference: [(beat from, to, file seconds at from,
    at to)], merged where one piece carries straight on into the next. With a section map, its pieces
    (missing parts left out); otherwise one piece over the whole song from the offset / marks (the marks'
    own pieces when there are two or more). `length` = the song's length in beats."""
    m = clean_ref_map(ref.get("map"))
    if m:
        pieces = [(b0, b1, s0, s1) for b0, b1, s0, s1 in m if s0 is not None]
    else:
        at, marks = reference_map(ref, bpm)
        cuts = sorted({0.0, float(length), *[b for b, _ in marks if 0 < b < length]})
        pieces = [(a, b, at(a), at(b)) for a, b in zip(cuts, cuts[1:]) if b > a]
    out: list = []
    for p in pieces:
        if out:
            a0, a1, t0, t1 = out[-1]
            r0, r1 = (t1 - t0) / (a1 - a0), (p[3] - p[2]) / (p[1] - p[0])
            if abs(p[0] - a1) < 1e-6 and abs(p[2] - t1) < 0.002 and abs(r0 - r1) < 1e-4 * max(abs(r0), 1e-9):
                out[-1] = (a0, p[1], t0, p[3])
                continue
        out.append(p)
    return out


def map_has_gaps(ref: dict, length: float) -> bool:
    """The section map leaves part of the song (up to `length` beats) without reference audio."""
    m = clean_ref_map(ref.get("map"))
    if not m:
        return False
    b = 0.0
    for b0, b1, s0, _ in m:
        if s0 is None or b0 > b + 1e-6:
            return True
        b = max(b, b1)
    return b < length - 1e-6


def split_reference(region: "Placement", pieces) -> List[Tuple["Placement", List[Tuple[float, float]]]]:
    """A reference clip region cut where the section map's pieces start and end: [(sub-region, its warp
    points (song beat, file seconds))]. A stretch no piece covers plays nothing; a sub-region keeps the
    region's fade-out / crossfade out only if it ends where the region ends, its fade-in only if it starts
    where the region starts. Audio before the file's start is left out."""
    out = []
    a, e = region.src_start, region.src_end
    for b0, b1, s0, s1 in pieces:
        lo, hi = max(a, b0), min(e, b1)
        if hi - lo < 1e-6:
            continue
        rate = (s1 - s0) / (b1 - b0)
        if s0 + (lo - b0) * rate < 0:           # the file starts after this point: begin where it does
            lo = b0 - s0 / rate
            if hi - lo < 1e-6:
                continue
        first, last = abs(lo - a) < 1e-6, abs(hi - e) < 1e-6
        sub = Placement(region.name, lo, hi, region.dst_start + (lo - a),
                        fade=region.fade if last else 0.0, fade_in=region.fade_in if first else 0.0,
                        xout=region.xout if last else 0.0, xin=region.xin if first else 0.0, pitch=region.pitch)
        out.append((sub, [(b0, s0), (b1, s1)]))
    return out


_DURATIONS: dict = {}


def audio_seconds(path: Path) -> Optional[float]:
    """How long an audio file plays: WAV and AIFF by their headers, MP3 and the rest by asking ffprobe or
    afinfo when this machine has one. None if it can't be told."""
    import shutil
    import subprocess
    path = Path(path)
    try:
        key = (str(path), path.stat().st_mtime, path.stat().st_size)
    except OSError:
        return None
    if key in _DURATIONS:
        return _DURATIONS[key]
    secs = None
    try:
        frames, rate = audio_info(path)
        secs = frames / rate if rate else None
    except (OSError, ValueError, ZeroDivisionError):
        cmds = []
        if shutil.which("ffprobe"):
            cmds.append(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)])
        if shutil.which("afinfo") or Path("/usr/bin/afinfo").exists():
            cmds.append(["afinfo", str(path)])
        for cmd in cmds:
            try:
                out = subprocess.run(cmd, capture_output=True, text=True, timeout=20).stdout
            except (OSError, subprocess.SubprocessError):
                continue
            m = re.search(r"estimated duration:\s*([\d.]+)", out) if cmd[0] == "afinfo" else re.match(r"\s*([\d.]+)", out)
            if m:
                secs = float(m.group(1))
                break
    _DURATIONS[key] = secs
    return secs


def song_reference(folder: Path) -> dict:
    """The song's Reference track, in the reference shape (see custom_tracks.reference); {} for none."""
    from . import custom_tracks as ct
    return ct.reference(folder)


def reference_end_beats(folder: Path, bpm: float, ref: dict = None) -> Optional[float]:
    """The song beat where the chosen reference recording (or another file track) ends, lined up as it is now."""
    ref = song_reference(folder) if ref is None else ref
    if not ref.get("file") or not bpm:
        return None
    secs = audio_seconds(Path(folder) / ref["file"])
    if not secs:
        return None
    m = clean_ref_map(ref.get("map"))
    if m:                                   # a section map: the last piece that has audio, carried to the file's end
        last = [p for p in m if p[2] is not None]
        if not last:
            return None
        b0, b1, s0, s1 = last[-1]
        return round(b0 + (secs - s0) * (b1 - b0) / (s1 - s0), 6)
    at, _ = reference_map(ref, bpm)
    lo, hi = -1e4, 1e5                      # at() only grows: find the beat whose file time is the file's end
    for _ in range(60):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if at(mid) < secs else (lo, mid)
    return round(hi, 6)


def reference_stem(song: Song, ref: dict = None, label: str = "reference"):
    """The song's reference recording for the Live set, if one is chosen in the
    song editor and its length can be read (WAV or AIFF):
    (stem, project path, offset, track name, aux, warp): `warp` is None unless the recording is lined
    up with two or more marks (it has its own tempo), then [(song beat, file seconds)] including both ends.
    With a section map, offset and warp are unused: `reference_clips` cuts each region by the map.
    `ref`: another file track (a harmony or instrument file) in the same shape; default the Reference."""
    ref = song_reference(song.folder) if ref is None else ref
    if not ref.get("file") or not ref.get("in_set", True):
        return None
    path = Path(song.folder) / ref["file"]
    if path.suffix.lower() not in IN_SET:
        song.notes.append(f"{label} {ref['file']} isn't WAV or AIFF; not added to the set")
        return None
    try:
        frames, rate = audio_info(path)
    except (OSError, ValueError):
        song.notes.append(f"couldn't read the {label} {ref['file']}; not added to the set")
        return None
    st = Stem("Reference" if label == "reference" else (ref.get("name") or "Track"), path.name, frames, rate,
              path.stat().st_size, None)
    aux = canon_aux(ref.get("aux"))
    at, marks = reference_map(ref, song.bpm)
    warp = None
    if len(marks) >= 2:                   # the recording's tempo isn't the song's: warp between the marks
        warp = [(b, at(b)) for b in sorted({0.0, float(song.length), *[b for b, _ in marks]})]
    return (st, Path(ref["file"]).as_posix(), at(0.0), (ref.get("name") or "Reference").strip() or "Reference", aux, warp)


def reference_clips(song: Song, ref_tuple, regions: List[Placement], ref: dict = None):
    """The reference's clips for these regions: [(region, audio_offset, warp_points)]. Without a section
    map, each region as it is (one offset, or the marks' warp); with one, each region cut by the map's
    pieces, each piece its own warp (and nothing where the recording doesn't have that part)."""
    ref = song_reference(song.folder) if ref is None else ref
    _stem, _rel, off, _name, _aux, warp = ref_tuple
    if not clean_ref_map(ref.get("map")):
        return [(r, off, warp) for r in regions]
    pieces = reference_pieces(ref, song.bpm, song.length)
    return [(sub, 0.0, w) for r in regions for sub, w in split_reference(r, pieces)]


def track_region_name(name: str) -> str:
    """The name an added file's clips are placed by: its own (so a vocal one sits out where the lyrics are off),
    but never one that would make it the Click or the Guide ("Guide vocal"): those never fade and the Guide moves."""
    return "Track" if re.search(r"click|guide", name or "", re.I) else name


def custom_tracks_for_set(song: Song, placements: List[Placement]):
    """The song's tracks that go in the Live set besides the Reference: recorded tracks and added files (a
    harmony or instrument file), each with its clips as (stem, project path, region, transpose, audio
    offset in seconds, warp points or None)."""
    from . import custom_tracks as ct
    from . import rehearsal
    from .service import transpose_steps
    out = []
    for t in ct.load(song.folder)["tracks"]:
        if not t["in_set"] or t["role"] == "reference":
            continue
        if t.get("file"):                  # an added file: lined up like the reference (offset, marks or map)
            ref = ct.as_reference(t)
            got = reference_stem(song, ref, label=t["name"])
            if got is None:
                continue
            stem, rel, _off, _name, _aux, _warp = got
            stem = Stem(t["name"], stem.file, stem.frames, stem.rate, stem.size, t["aux"])
            transpose = 0 if rehearsal.keeps_pitch(t["name"], rehearsal.custom_part(t)) else reference_transpose(song, ref)
            clips = [(stem, rel, r, transpose, off, warp)
                     for r, off, warp in reference_clips(song, got, stem_regions(track_region_name(t["name"]), placements,
                                                                                 song.numerator), ref)]
            out.append((t, clips))
            continue
        transpose = transpose_steps(t["key"], song.key) if t["key"] and song.key else 0
        if rehearsal.keeps_pitch(t["name"], rehearsal.custom_part(t)):
            transpose = 0                 # a percussion take isn't moved to match the key
        clips, stems = [], {}
        for take, region in ct.clip_regions(song, t, placements):
            if take["file"] not in stems:
                path = ct.folder(song.folder) / take["file"]
                try:
                    frames, rate = audio_info(path)
                except (OSError, ValueError):
                    song.notes.append(f"couldn't read the take {take['file']}; left out of {t['name']}")
                    stems[take["file"]] = None
                    continue
                stems[take["file"]] = Stem(t["name"], path.name, frames, rate, path.stat().st_size, t["aux"])
            if stems[take["file"]] is not None:
                rel = f"{OUTPUT_FOLDER}/{ct.FOLDER}/{take['file']}"
                clips.append((stems[take["file"]], rel, region, transpose, -take["start"] * 60 / song.bpm, None))
        out.append((t, clips))
    return out


def reference_transpose(song: Song, ref: dict = None) -> int:
    """Semitones to move the reference (or another file track) so it plays in the song's key (0 if
    either key is unknown)."""
    from .service import transpose_steps
    key = (song_reference(song.folder) if ref is None else ref).get("key") or ""
    return transpose_steps(key, song.key) if key and song.key else 0


def output_path(song: Song) -> Path:
    return song.folder / OUTPUT_FOLDER / f"{song.title}.als"
