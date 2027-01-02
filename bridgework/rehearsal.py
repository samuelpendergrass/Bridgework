"""Rehearsal tracks: which tracks are each player's or singer's part, and the
MP3s made from them.

A part is guessed from the track's name (the parts and the words that mean each
one are set in Settings > Rehearsal) and can be changed or removed in the song
editor. Stems keep their changes in song.json ("rehearsal": {stem name:
part, or "" for none}); a custom track keeps its own ("rehearsal").

The browser mixes the audio (a "focus" mix with the rest turned down, and a
"practice" mix without the part); this module turns each mix into an MP3 in
<song>/Bridgework/Rehearsal/<Song Name [Arrangement]>/.

What keeps its pitch (drums, percussion: keeps_pitch) is the same in an export,
in a service set and in a custom take. Changing key here uses the `rubberband`
command line tool. It and `lame` (MP3) can be
installed with Homebrew from Settings > Rehearsal.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import threading
import wave
from pathlib import Path
from typing import Dict, List, Optional

from . import custom_tracks as ct
from . import song_import as si

KINDS = ("focus", "practice")
WHOLE = {"full": "Full band", "recording": "Recording"}       # the two Reference exports
FOLDER = "Rehearsal"


def _part(name: str, words: str, skip: str = "", transpose: bool = True) -> dict:
    return {"name": name, "words": [w.strip() for w in words.split(",") if w.strip()],
            "skip": [w.strip() for w in skip.split(",") if w.strip()], "transpose": transpose}


# Settings > Rehearsal can change these. A word matches whole words in a track's name ("eg" matches
# "EG 2"); "=lead" matches only a track named just that.
DEFAULT_PARTS = [
    _part("Drums", "drum, kick, snare, tom, cymbal, overhead, hat, hihat, hi hat, bass drum",
          "pad, loop, perc, percussion, programmed, programming, machine, fx", transpose=False),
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
# other tracks that never change key, by words in their name (Click and Guide never do either)
DEFAULT_KEEP_PITCH = ["drum", "kick", "snare", "tom", "cymbal", "overhead", "hat", "hihat", "hi hat",
                      "perc", "percussion", "shaker", "tamb", "tambourine", "clap", "conga", "bongo", "cajon", "djembe"]
KEEP_PITCH: List[str] = list(DEFAULT_KEEP_PITCH)


def clean_words(raw) -> List[str]:
    """A list of words, or one typed with commas, in lower case."""
    v = raw.split(",") if isinstance(raw, str) else raw if isinstance(raw, list) else []
    return [w for w in (re.sub(r"\s+", " ", str(x)).strip().lower()[:40] for x in v) if w.strip("=")][:40]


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
        out.append({"name": name, "words": clean_words(p.get("words")), "skip": clean_words(p.get("skip")),
                    "transpose": p.get("transpose", True) is not False})
    if not out:
        raise ValueError("Keep at least one part.")
    if len(out) > MAX_PARTS:
        raise ValueError(f"There can be at most {MAX_PARTS} parts.")
    return out


def configure(cfg: dict) -> None:
    """Put the shared settings' parts and keep-pitch words in place (the built-in ones if there are none, or they're broken)."""
    try:
        rules = clean_parts(cfg["rehearsal_parts"]) if cfg.get("rehearsal_parts") else DEFAULT_PARTS
    except ValueError:
        rules = DEFAULT_PARTS
    RULES[:] = [dict(p) for p in rules]
    PARTS[:] = [p["name"] for p in RULES]
    keep = cfg.get("rehearsal_keep_pitch")
    KEEP_PITCH[:] = clean_words(keep) if keep is not None else DEFAULT_KEEP_PITCH


def _matches(name: str, word: str) -> int:
    """How many words of `word` the track's name has (0: it doesn't match)."""
    if word.startswith("="):
        return 1 if re.sub(r" \d+$", "", name) == word[1:].strip() else 0
    word = re.sub(r"[_.\-]+", " ", word)
    return len(word.split()) if re.search(rf"(?<![a-z0-9]){re.escape(word)}s?(?![a-z0-9])", name) else 0


def _norm(name: str) -> str:
    """A track name as the words match it: "EG2" reads as "eg 2"."""
    n = re.sub(r"[_.\-]+", " ", str(name or "").lower())
    return re.sub(r"\s+", " ", re.sub(r"(?<=[a-z])(?=\d)", " ", n)).strip()


def auto_part(name: str) -> str:
    """The part a track's name says it is, or "" when it doesn't say. The longest match wins
    ("Bass Vocal" over "Bass"), then the part listed first."""
    n = _norm(name)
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


# ---- key ------------------------------------------------------------------------------------------

def unpitched(name: str) -> bool:
    """Whether a track's name says it keeps its pitch when the key changes: Click, Guide and the words in
    Settings > Rehearsal. A pad ("Drum Pad") has pitch whatever else its name says. A part can also be
    set not to change key (Drums), which goes by the track's tag, not its name."""
    n = _norm(name)
    if re.search(r"click|guide|\bcues?\b|count", n):
        return True
    return not re.search(r"\bpads?\b", n) and any(_matches(n, w) for w in KEEP_PITCH)


def keep_pitch_parts() -> List[str]:
    return [p["name"] for p in RULES if not p.get("transpose", True)]


def keeps_pitch(name: str, part: str = None) -> bool:
    """Whether a track stays at its own pitch when a song changes key: by its name, or because the part it
    is tagged as doesn't change key (`part` None: the part the name says)."""
    return unpitched(name) or (auto_part(name) if part is None else part) in keep_pitch_parts()


def stem_part(name: str, tags: Optional[dict]) -> str:
    """A stem's part: picked by hand (song.json "rehearsal"), else by its name."""
    saved = (tags or {}).get(name)
    return saved if saved == "" or saved in PARTS else auto_part(name)


def pitch(wav: bytes, semitones: float, vocal: bool = False, fast: bool = False) -> bytes:
    """The audio moved by `semitones`, at the same length. `vocal` keeps a voice sounding like itself.
    `fast`: the quicker engine (the Service editor's Listen, a preview), not the finer one exports use."""
    if not -12 <= semitones <= 12:
        raise ValueError("that is more than an octave")
    tool = _tool("rubberband")
    if not tool:
        raise ValueError("This Mac can't change key yet. Install the transposer in Settings > Rehearsal.")
    if not wav.startswith(b"RIFF") or wav[8:12] != b"WAVE":
        raise ValueError("audio must arrive as a WAV")
    with tempfile.TemporaryDirectory() as tmp:
        src, out = Path(tmp, "in.wav"), Path(tmp, "out.wav")
        src.write_bytes(wav)
        args = ["-q", "-p", str(semitones), *(["-F"] if vocal else []), str(src), str(out)]
        run = subprocess.run([tool, *([] if fast else ["-3"]), *args], capture_output=True, timeout=1800)   # -3: the finer engine
        if not fast and (run.returncode or not out.is_file()):                                              # an older rubberband has no -3
            run = subprocess.run([tool, *args], capture_output=True, timeout=1800)
        if run.returncode or not out.is_file():
            raise ValueError(f"Couldn't change the key: {run.stderr.decode(errors='replace').strip()[-300:]}")
        return out.read_bytes()


# ---- the tools, installed with Homebrew -----------------------------------------------------------

TOOLS = {"lame": "MP3 files", "rubberband": "Changing key"}
_JOB: dict = {"tool": "", "running": False, "error": "", "line": ""}
_JOB_LOCK = threading.Lock()


def tool_status() -> dict:
    return {"brew": _tool("brew") is not None,
            "tools": {"lame": encoder("mp3", Path("a.wav"), Path("a.mp3")) is not None,
                      "rubberband": _tool("rubberband") is not None},
            "job": dict(_JOB)}


def _run_install(brew: str, name: str) -> None:
    env = {**os.environ, "NONINTERACTIVE": "1",
           "PATH": os.pathsep.join([str(Path(brew).parent), os.environ.get("PATH", "/usr/bin:/bin")])}
    tail: List[str] = []
    try:
        with subprocess.Popen([brew, "install", name], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, env=env, text=True, errors="replace") as p:
            for line in p.stdout:
                if line.strip():
                    tail = (tail + [line.strip()])[-4:]
                    _JOB["line"] = tail[-1][:200]
        if p.returncode or not _tool(name):
            _JOB["error"] = "It didn't install. " + " ".join(tail)[-400:]
    except OSError as e:
        _JOB["error"] = f"It didn't install: {e}"
    finally:
        _JOB["running"] = False


def install(name: str) -> dict:
    """Start `brew install <tool>` for one of TOOLS; tool_status() follows it."""
    if name not in TOOLS:
        raise ValueError("not a tool Bridgework uses")
    brew = _tool("brew")
    if not brew:
        raise ValueError("Homebrew isn't on this Mac. Install it from brew.sh first.")
    with _JOB_LOCK:
        if _JOB["running"]:
            raise ValueError("Something is already installing.")
        _JOB.update(tool=name, running=True, error="", line="Starting…")
    threading.Thread(target=_run_install, args=(brew, name), daemon=True).start()
    return tool_status()


# ---- custom tracks in a rehearsal mix ------------------------------------------------------------

def custom_clips(song: si.Song, sequence: Optional[list], any_key: bool = False) -> dict:
    """What each custom track plays, in the song (sequence None) or an arrangement of it.

    {"tracks": [{"id", "name", "part", "auto", "in_set", "steps", "vocal", "unpitched", "clips": [{"file", "at", "src", "len", "fin", "fout"}]}], "notes": []}
    `at` is the beat in the mix, `src` the beats into the take's file, `steps` the semitones from the key
    it was recorded in to the song's. A track that is in no part and not in the Live set isn't heard; one
    recorded in another key is left out when this Mac can't change key (unless `any_key`)."""
    from . import arrange
    from .service import transpose_steps
    can_pitch = any_key or _tool("rubberband") is not None
    placements = arrange.place(song, list(sequence))[0] if sequence else si.straight_through(song)
    out: List[dict] = []
    notes: List[str] = []
    for t in ct.load(Path(song.folder))["tracks"]:
        if t["role"] == "reference":
            continue                             # the reference is mixed on its own (Export > Reference)
        part = custom_part(t)
        if not part and not t["in_set"]:
            continue
        if t.get("file"):                        # an added file: each clip starts where its offset or map says
            clips = _file_clips(song, t, placements)
            if not clips:
                notes.append(f"{t['name']} can't be read, so it isn't in the mixes.")
                continue
            keep = keeps_pitch(t["name"], part)
            steps = 0 if keep else si.reference_transpose(song, ct.as_reference(t))
            if steps and not can_pitch:
                notes.append(f"{t['name']} is in {t['key']} and the song is in {song.key}, so it was left out. "
                             "Install the transposer in Settings > Rehearsal to include it.")
                continue
            out.append({"id": t["id"], "name": t["name"], "part": part, "auto": auto_part(t["name"]), "in_set": t["in_set"], "steps": steps,
                        "vocal": si.is_vocal(t["name"]) or si.is_vocal(part), "unpitched": keep, "clips": clips})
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
        keep = keeps_pitch(t["name"], part)
        steps = 0 if keep or not (t["key"] and song.key) else transpose_steps(t["key"], song.key)
        if steps and not can_pitch:
            notes.append(f"{t['name']} was recorded in {t['key']} and the song is in {song.key}, so it was left out. "
                         "Install the transposer in Settings > Rehearsal to include it.")
            continue
        out.append({"id": t["id"], "name": t["name"], "part": part, "auto": auto_part(t["name"]), "in_set": t["in_set"], "steps": steps,
                    "vocal": si.is_vocal(t["name"]) or si.is_vocal(part), "unpitched": keep,
                    "clips": clips})
    return {"tracks": out, "notes": notes}


def _file_clips(song: si.Song, t: dict, placements) -> list:
    """An added file's clips for a mix, as recorded takes give them: `file` "ref:<path in the song folder>",
    and `src` the beats (at the song's tempo) into the file where each clip starts, from its offset, marks or
    section map. A stretch the map says the file doesn't have plays nothing."""
    ref = ct.as_reference(t)
    if not ref.get("file") or not (Path(song.folder) / ref["file"]).is_file():
        return []
    spb = 60.0 / song.bpm
    at, _ = si.reference_map(ref, song.bpm)
    out = []
    for r in si.stem_regions(si.track_region_name(t["name"]), placements, song.numerator):
        pieces = si.split_reference(r, si.reference_pieces(ref, song.bpm, song.length)) if si.clean_ref_map(ref.get("map")) \
            else [(r, None)]
        for sub, w in pieces:
            if w:
                (b0, s0), (b1, s1) = w
                sec = s0 + (sub.src_start - b0) * (s1 - s0) / (b1 - b0)
            else:
                sec = at(sub.src_start)
            length = sub.src_end - sub.src_start
            if sec < 0:                          # the file starts after this point
                sub_at, length, sec = sub.dst_start - sec / spb, length + sec / spb, 0.0
            else:
                sub_at = sub.dst_start
            if length > 0:
                out.append({"file": "ref:" + ref["file"], "at": sub_at, "src": sec / spb, "len": length,
                            "fin": sub.fade_in, "fout": sub.fade})
    return out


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


STEMS = "Stems"


def save_stem(song_folder: Path, arrangement: str, name: str, aiff: bytes) -> Path:
    """One track of Export > Stems: <song>/Bridgework/Stems/<Song [Arrangement]>/<track>.aif.
    An earlier export of the same track is written over."""
    if len(aiff) <= 54 or aiff[:4] != b"FORM" or aiff[8:12] != b"AIFF":
        raise ValueError("a stem must arrive as an AIFF")
    song_folder = Path(song_folder)
    folder = _safe(arrangement, song_folder.name)
    dest = song_folder / si.OUTPUT_FOLDER / STEMS / folder
    out = dest / f"{_safe(name, 'Track')}.aif"
    with tempfile.TemporaryDirectory() as tmp:           # made on this Mac, then moved onto the Drive
        made = Path(tmp, "stem.aif")
        made.write_bytes(aiff)
        dest.mkdir(parents=True, exist_ok=True)
        shutil.move(str(made), str(out))
    return out


def save_mix(song_folder: Path, arrangement: str, part: str, kind: str, fmt: str, wav: bytes) -> Path:
    """Encode one mix: a part's focus or practice file, or (no part) the full band or the recording.
    An earlier export of the same one is written over."""
    if (kind in WHOLE and part) or (kind not in WHOLE and (part not in PARTS or kind not in KINDS)) \
            or fmt not in ("mp3", "m4a"):
        raise ValueError("not a rehearsal mix")
    if not wav.startswith(b"RIFF") or wav[8:12] != b"WAVE":
        raise ValueError("a mix must arrive as a WAV")
    song_folder = Path(song_folder)
    name = _safe(arrangement, song_folder.name)          # "Song Name [Arrangement]"
    dest = song_folder / si.OUTPUT_FOLDER / FOLDER / name
    out = dest / f"{name} - {WHOLE.get(kind) or _safe(part, 'Part') + ' ' + kind}.{fmt}"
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
            raise ValueError("This Mac can't make MP3s yet. Install the MP3 maker in Settings > Rehearsal.")
        run = subprocess.run(cmd, capture_output=True, timeout=600)
        if run.returncode or not made.is_file():
            raise ValueError(f"Couldn't make the {fmt.upper()}: {run.stderr.decode(errors='replace').strip()[-300:]}")
        dest.mkdir(parents=True, exist_ok=True)
        shutil.move(str(made), str(out))
    return out


def spare_tracks(song: si.Song, settings: dict, sequence: Optional[list] = None, mix=None) -> List[dict]:
    """The tracks an export's Mute / Play is about, as [{"part", "name"}] in the order of the parts: untagged ones
    whose name says they're an instrument that has a tagged track (the Song editor page's rhSpares finds the same
    ones). Left out are stems the mix turns off, which don't play either way, and an arrangement that plays a Live
    set's own clips, where the choice does nothing."""
    from . import setaudio
    if sequence and setaudio.set_of(sequence):
        return []
    levels = si.mix_for(settings, mix)
    tracks = [(s.name, stem_part(s.name, settings.get("rehearsal")), auto_part(s.name),
               (levels.get(s.name) or {}).get("on") is not False) for s in song.stems]
    if any(t["role"] != "reference" for t in ct.load(Path(song.folder))["tracks"]):
        tracks += [(t["name"] + " (custom)", t["part"], t["auto"],
                    (levels.get(si.CUSTOM_MIX + t["id"]) or {}).get("on") is not False) for t in custom_clips(song, sequence)["tracks"]]
    tagged = {part for _name, part, _auto, _on in tracks if part}
    return [{"part": p, "name": name} for p in PARTS if p in tagged
            for name, part, auto, on in tracks if not part and auto == p and on]
