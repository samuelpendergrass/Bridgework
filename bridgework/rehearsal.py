"""Rehearsal tracks: which tracks are each player's or singer's part, and the
MP3s made from them.

A part is guessed from the track's name and can be changed or removed in the
song editor. Stems keep their changes in song.json ("rehearsal": {stem name:
part, or "" for none}); a custom track keeps its own ("rehearsal").

The browser mixes the audio (a "focus" mix with the rest turned down, and a
"practice" mix without the part); this module turns each mix into an MP3 in
<song>/Bridgework/Rehearsal/<Song Name [Arrangement]>/.
"""
from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
import wave
from pathlib import Path
from typing import Dict, List, Optional

from . import custom_tracks as ct
from . import song_import as si

PARTS = ["Drums", "Bass", "Piano", "Acoustic", "Electric",
         "Lead vocal", "Soprano", "Alto", "Tenor", "Bass vocal"]
KINDS = ("focus", "practice")
FOLDER = "Rehearsal"


def auto_part(name: str) -> str:
    """The part a track's name says it is, or "" when it doesn't say."""
    n = re.sub(r"[_.\-]+", " ", str(name or "")).lower().strip()
    if re.search(r"click|guide|reference|count|\bcues?\b|\bsax", n):
        return ""
    if re.search(r"bass (vox|voc|vocal)|(vox|vocal|bgv)s? bass", n):
        return "Bass vocal"
    for word in ("soprano", "alto", "tenor"):
        if re.search(rf"\b{word}\b", n):
            return word.title()
    if re.search(r"lead (vox|voc|vocal)|^lead( \d+)?$|^melody( \d+)?$", n):
        return "Lead vocal"
    if si.VOCAL.search(n):              # BGVs, choir, harmonies: whose part isn't said
        return ""
    if re.search(r"drum|\bkick|snare|\btoms?\b|cymbal|overhead|\bhi ?hats?\b", n):
        return "" if re.search(r"pad|loop|perc|prog|machine|\bfx\b", n) else "Drums"
    if re.search(r"piano|rhodes|wurli", n):
        return "" if "pad" in n else "Piano"
    if re.search(r"synth ?bass|sub ?bass|bass ?synth", n):
        return ""
    if re.search(r"\bbass", n):
        return "Bass"
    if re.search(r"\bag ?\d*\b|acoustic", n):
        return "Acoustic"
    if re.search(r"\beg ?\d*\b|electric|guitar|\bgtr", n):
        return "Electric"
    return ""


def clean_part(value) -> Optional[str]:
    """A part, "" (none), or None when it isn't either."""
    return value if value == "" or value in PARTS else None


def clean_tags(raw) -> Dict[str, str]:
    """song.json "rehearsal": the stems whose part was changed by hand."""
    out = {}
    for name, part in (raw.items() if isinstance(raw, dict) else []):
        if clean_part(part) is not None:
            out[str(name)[:80]] = part
    return out


def custom_part(track: dict) -> str:
    saved = clean_part(track.get("rehearsal"))
    return auto_part(track.get("name")) if saved is None else saved


# ---- custom tracks in a rehearsal mix ------------------------------------------------------------

def custom_clips(song: si.Song, sequence: Optional[list]) -> dict:
    """What each custom track plays, in the song (sequence None) or an arrangement of it.

    {"tracks": [{"name", "part", "clips": [{"file", "at", "src", "len", "fin", "fout"}]}], "notes": []}
    `at` is the beat in the mix, `src` the beats into the take's file. A track that is in no part and
    not in the Live set isn't heard; one recorded in another key can't be moved here, so it's left out."""
    from . import arrange
    placements = arrange.place(song, list(sequence))[0] if sequence else si.straight_through(song)
    out: List[dict] = []
    notes: List[str] = []
    for t in ct.load(Path(song.folder))["tracks"]:
        part = custom_part(t)
        if not part and not t["in_set"]:
            continue
        clips = []
        for take, r in ct.clip_regions(song, t, placements):
            src, at, length = r.src_start - take["start"], r.dst_start, r.src_end - r.src_start
            if src < 0:                          # the take starts after the section does
                at, length, src = at - src, length + src, 0.0
            if length > 0:
                clips.append({"file": take["file"], "at": at, "src": src, "len": length,
                              "fin": r.fade_in, "fout": r.fade})
        if not clips:
            if part:
                notes.append(f"{t['name']} has nothing recorded for this, so it isn't in the mixes.")
            continue
        if t["key"] and song.key and t["key"] != song.key:
            notes.append(f"{t['name']} was recorded in {t['key']} and the song is in {song.key}, so it was left out.")
            continue
        out.append({"name": t["name"], "part": part, "clips": clips})
    return {"tracks": out, "notes": notes}


# ---- files ----------------------------------------------------------------------------------------

def _tool(name: str) -> Optional[str]:
    """A command line tool, also where Homebrew puts it (an app opened from Finder doesn't look there)."""
    found = shutil.which(name)
    if found:
        return found
    for d in ("/opt/homebrew/bin", "/usr/local/bin", "/usr/bin"):
        if Path(d, name).is_file():
            return str(Path(d, name))
    return None


def encoder(fmt: str, src: Path, out: Path) -> Optional[list]:
    """The command that turns a WAV into `fmt`, or None if this Mac can't."""
    ffmpeg = _tool("ffmpeg")
    if fmt == "mp3":
        lame = _tool("lame")
        if lame:
            return [lame, "--quiet", "-b", "320", str(src), str(out)]
        if ffmpeg:
            return [ffmpeg, "-y", "-loglevel", "error", "-i", str(src), "-codec:a", "libmp3lame", "-b:a", "320k", str(out)]
    if fmt == "m4a":
        afconvert = _tool("afconvert")
        if afconvert:
            return [afconvert, "-f", "m4af", "-d", "aac", "-b", "256000", str(src), str(out)]
        if ffmpeg:
            return [ffmpeg, "-y", "-loglevel", "error", "-i", str(src), "-codec:a", "aac", "-b:a", "256k", str(out)]
    return None


def formats() -> Dict[str, bool]:
    return {f: encoder(f, Path("a.wav"), Path("a." + f)) is not None for f in ("mp3", "m4a")}


def _safe(text: str, fallback: str) -> str:
    return re.sub(r'[/\\:*?"<>|\x00-\x1f]+', " ", str(text or "")).strip(" .")[:80] or fallback


def save_mix(song_folder: Path, arrangement: str, part: str, kind: str, fmt: str, wav: bytes) -> Path:
    """Encode one mix. An earlier export of the same one is written over."""
    if part not in PARTS or kind not in KINDS or fmt not in ("mp3", "m4a"):
        raise ValueError("not a rehearsal mix")
    if not wav.startswith(b"RIFF") or wav[8:12] != b"WAVE":
        raise ValueError("a mix must arrive as a WAV")
    song_folder = Path(song_folder)
    name = _safe(arrangement, song_folder.name)          # "Song Name [Arrangement]"
    dest = song_folder / si.OUTPUT_FOLDER / FOLDER / name
    out = dest / f"{name} - {part} {kind}.{fmt}"
    with tempfile.TemporaryDirectory() as tmp:           # made on this Mac, then moved onto the Drive
        src, made = Path(tmp, "mix.wav"), Path(tmp, "mix." + fmt)
        src.write_bytes(wav)
        try:
            with wave.open(str(src)) as w:
                if w.getnframes() <= 0:
                    raise ValueError("the mix is empty")
        except (wave.Error, EOFError) as e:
            raise ValueError(f"couldn't read the mix: {e}")
        cmd = encoder(fmt, src, made)
        if cmd is None:
            raise ValueError("This Mac can't make MP3s yet. In Terminal run: brew install lame")
        run = subprocess.run(cmd, capture_output=True, timeout=600)
        if run.returncode or not made.is_file():
            raise ValueError(f"Couldn't make the {fmt.upper()}: {run.stderr.decode(errors='replace').strip()[-300:]}")
        dest.mkdir(parents=True, exist_ok=True)
        shutil.move(str(made), str(out))
    return out
