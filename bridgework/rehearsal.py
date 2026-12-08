"""Rehearsal tracks: which tracks are each player's or singer's part, and the
MP3s made from them.

A part is guessed from the track's name (the parts and the words that mean each
one are set in Settings > Rehearsal) and can be changed or removed in the song
editor. Stems keep their changes in song.json ("rehearsal": {stem name:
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

KINDS = ("focus", "practice")
FOLDER = "Rehearsal"


def _part(name: str, words: str, skip: str = "") -> dict:
    return {"name": name, "words": [w.strip() for w in words.split(",") if w.strip()],
            "skip": [w.strip() for w in skip.split(",") if w.strip()]}


# Settings > Rehearsal can change these. A word matches whole words in a track's name ("eg" matches
# "EG 2"); "=lead" matches only a track named just that.
DEFAULT_PARTS = [
    _part("Drums", "drum, kick, snare, tom, cymbal, overhead, hat, hihat, hi hat, bass drum",
          "pad, loop, perc, percussion, programmed, programming, machine, fx"),
    _part("Bass", "bass, bass di, bass guitar, electric bass", "synth, sub"),
    _part("Piano", "piano, electric piano, rhodes, wurli, wurlitzer", "pad"),
    _part("Acoustic", "acoustic, ag, acoustic guitar, acoustic gtr"),
    _part("Electric", "eg, electric, guitar, gtr, electric guitar"),
    _part("Lead vocal", "=lead, =melody, lead vocal, lead vox, lead voc", "sax"),
    _part("Soprano", "soprano", "sax"),
    _part("Alto", "alto", "sax"),
    _part("Tenor", "tenor", "sax"),
    _part("Bass vocal", "bass vocal, bass vox, bass voc, bass bgv, bgv bass, vocal bass, vox bass"),
]
RULES: List[dict] = [dict(p) for p in DEFAULT_PARTS]
PARTS: List[str] = [p["name"] for p in RULES]
MAX_PARTS = 24


def clean_parts(raw) -> List[dict]:
    """The parts from Settings: named, no repeats, words in lower case."""
    out, seen = [], set()
    for p in raw if isinstance(raw, list) else []:
        p = p if isinstance(p, dict) else {}
        name = re.sub(r'[/\\:*?"<>|\x00-\x1f]+', " ", str(p.get("name") or ""))
        name = re.sub(r"\s+", " ", name).strip(" .")[:30]
        if not name:
            continue
        if name.lower() in seen:
            raise ValueError(f"There are two parts called {name}.")
        seen.add(name.lower())
        lists = {}
        for key in ("words", "skip"):
            v = p.get(key)
            v = v.split(",") if isinstance(v, str) else v if isinstance(v, list) else []
            lists[key] = [w for w in (re.sub(r"\s+", " ", str(x)).strip().lower()[:40] for x in v) if w.strip("=")][:40]
        out.append({"name": name, **lists})
    if not out:
        raise ValueError("Keep at least one part.")
    if len(out) > MAX_PARTS:
        raise ValueError(f"There can be at most {MAX_PARTS} parts.")
    return out


def configure(cfg: dict) -> None:
    """Put the shared settings' parts in place (the built-in ones if there are none, or they're broken)."""
    try:
        rules = clean_parts(cfg["rehearsal_parts"]) if cfg.get("rehearsal_parts") else DEFAULT_PARTS
    except ValueError:
        rules = DEFAULT_PARTS
    RULES[:] = [dict(p) for p in rules]
    PARTS[:] = [p["name"] for p in RULES]


def _matches(name: str, word: str) -> int:
    """How many words of `word` the track's name has (0: it doesn't match)."""
    if word.startswith("="):
        return 1 if re.sub(r" \d+$", "", name) == word[1:].strip() else 0
    word = re.sub(r"[_.\-]+", " ", word)
    return len(word.split()) if re.search(rf"(?<![a-z0-9]){re.escape(word)}s?(?![a-z0-9])", name) else 0


def auto_part(name: str) -> str:
    """The part a track's name says it is, or "" when it doesn't say. The longest match wins
    ("Bass Vocal" over "Bass"), then the part listed first."""
    n = re.sub(r"[_.\-]+", " ", str(name or "").lower())
    n = re.sub(r"\s+", " ", re.sub(r"(?<=[a-z])(?=\d)", " ", n)).strip()           # "EG2" reads as "eg 2"
    if re.search(r"click|guide|reference|count|\bcues?\b", n):
        return ""
    best, found = 0, ""
    for p in RULES:
        if any(_matches(n, w) for w in p["skip"]):
            continue
        score = max((_matches(n, w) for w in p["words"]), default=0)
        if score > best:
            best, found = score, p["name"]
    return found


def clean_tags(raw) -> Dict[str, str]:
    """song.json "rehearsal": the stems whose part was changed by hand. A part that isn't in Settings
    now is kept (it may come back); meanwhile the name decides."""
    return {str(name)[:80]: part[:30] for name, part in (raw.items() if isinstance(raw, dict) else [])
            if isinstance(part, str)}


def custom_part(track: dict) -> str:
    saved = track.get("rehearsal")
    return saved if saved == "" or saved in PARTS else auto_part(track.get("name"))


# ---- custom tracks in a rehearsal mix ------------------------------------------------------------

def custom_clips(song: si.Song, sequence: Optional[list]) -> dict:
    """What each custom track plays, in the song (sequence None) or an arrangement of it.

    {"tracks": [{"name", "part", "auto", "clips": [{"file", "at", "src", "len", "fin", "fout"}]}], "notes": []}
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
        out.append({"name": t["name"], "part": part, "auto": auto_part(t["name"]), "clips": clips})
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
    out = dest / f"{name} - {_safe(part, 'Part')} {kind}.{fmt}"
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
