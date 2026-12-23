"""The song editor, in the browser on this Mac.

    python3 -m bridgework lyrics-editor "<song folder>"

Opens http://127.0.0.1:<port>/ (only this Mac can reach it) for that one song.
Lyrics belong to the song: they're saved in its Bridgework/lyrics.json and
reused by every arrangement and service. The page can import them from the
song's Planning Center arrangements (read only), map them to the song's
sections, and split, merge, edit and add slides for the layouts. The app (app.py) shows this same page in its Song editor tab, served
at /song/<song folder>/, so the page's own requests use relative URLs.
"""
from __future__ import annotations
from typing import Optional

import base64
import json
import os
import re
import subprocess
import sys
import threading
import wave
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import shared
from . import lyric_text as lt
from . import layout as paths
from . import spanish_lyrics, spanish_engine
from . import themes
from . import planning_center as pc
from . import song_import as si
from . import made as made_mod
from . import custom_tracks as ct
from . import rehearsal


AUDIO = (".wav", ".aif", ".aiff", ".mp3", ".m4a")


def clean_map_auto(raw) -> dict:
    """What the Reference tab's Find sections worked out, kept with the map so the tab can show how sure
    it was: {"scores": [0..1 or None per song section], "tempo": the file's BPM, "steps": semitones}."""
    if not isinstance(raw, dict) or not isinstance(raw.get("scores"), list):
        return {}
    out = {"scores": [round(float(v), 3) if isinstance(v, (int, float)) and 0 <= v <= 1 else None
                      for v in raw["scores"][:400]]}
    for k, lo, hi in (("tempo", 20, 400), ("steps", -11, 11)):
        if isinstance(raw.get(k), (int, float)) and lo <= raw[k] <= hi:
            out[k] = round(float(raw[k]), 3)
    return out


ADDED = "Audio"           # files added on the Tracks tab for a harmony or instrument (Bridgework/Audio)


def references(folder: Path) -> list:
    """Audio files kept with the song that a track can play: in the song folder itself, Bridgework/Reference
    or Bridgework/Audio (never the MultiTracks stems)."""
    found = []
    for d in (folder, folder / si.OUTPUT_FOLDER / "Reference", folder / si.OUTPUT_FOLDER / ADDED):
        if d.is_dir():
            found += [f for f in sorted(d.iterdir()) if f.is_file() and f.suffix.lower() in AUDIO]
    return found


def peaks(path: Path, buckets: int = 400, song_folder: Path = None) -> list:
    """A waveform overview (0..1 per bucket) of a 16/24-bit WAV, cached next to
    the song's other Bridgework files (never inside a Live project's own folders)."""
    import array
    import wave
    path = Path(os.path.normpath(path))      # a stem may live outside MultiTracks ("MultiTracks/../Samples/...")
    if song_folder is not None and path.parent.parent != Path(song_folder):
        rel = os.path.relpath(path, song_folder).replace(os.sep, "/")
        cache = Path(song_folder) / si.OUTPUT_FOLDER / "peaks" / (re.sub(r"[/\\:]+", " · ", rel) + ".json")
    else:
        cache = path.parent.parent / si.OUTPUT_FOLDER / "peaks" / (path.name + ".json")
    try:
        if cache.stat().st_mtime >= path.stat().st_mtime:
            return json.loads(cache.read_text())
    except OSError:
        pass
    out = []
    try:
        src = path
        if path.suffix.lower() in (".aif", ".aiff"):
            import io
            src = io.BytesIO(aiff_as_wav(path))
        with wave.open(src if not isinstance(src, Path) else str(src)) as w:
            n, ch, width = w.getnframes(), w.getnchannels(), w.getsampwidth()
            per = max(1, n // buckets)
            for _ in range(buckets):
                raw = w.readframes(per)
                if not raw:
                    break
                if width == 2:
                    a = array.array("h", raw)
                    top = max(max(a), -min(a)) / 32768 if a else 0
                elif width == 3:       # 24-bit: look at the high bytes only
                    hi = array.array("b", raw[2::3])
                    top = max(max(hi), -min(hi)) / 128 if hi else 0
                else:
                    top = 0
                out.append(round(min(1.0, top), 3))
    except (OSError, wave.Error, EOFError, ValueError):
        return []
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(out))
    return out


def peaks_seconds(path: Path, buckets: int = 400):
    """How many seconds of the file peaks() covers, so the waveform can be drawn to the
    song's timeline (a stem rarely ends exactly where the song does). None if unknown."""
    import wave
    path = Path(os.path.normpath(path))
    try:
        if path.suffix.lower() in (".aif", ".aiff"):
            import io
            w = wave.open(io.BytesIO(aiff_as_wav(path)))
        else:
            w = wave.open(str(path))
        with w:
            n, rate = w.getnframes(), w.getframerate()
    except (OSError, wave.Error, EOFError, ValueError):
        return None
    per = max(1, n // buckets)
    return min(n, per * buckets) / rate if rate else None


def aiff_as_wav(path: Path) -> bytes:
    """An uncompressed AIFF as WAV bytes, for browsers that can't play AIFF (Chrome)."""
    import io
    import struct
    import wave
    data = Path(path).read_bytes()
    if data[:4] != b"FORM" or data[8:12] not in (b"AIFF", b"AIFC"):
        raise ValueError("not an AIFF file")
    i, comm, ssnd = 12, None, None
    while i + 8 <= len(data):
        cid, size = data[i:i + 4], struct.unpack(">I", data[i + 4:i + 8])[0]
        if cid == b"COMM":
            comm = data[i + 8:i + 8 + size]
        elif cid == b"SSND":
            off = struct.unpack(">I", data[i + 8:i + 12])[0]
            ssnd = data[i + 16 + off:i + 8 + size]
        i += 8 + size + (size & 1)
    if comm is None or ssnd is None:
        raise ValueError("AIFF file without audio")
    ch, frames, bits = struct.unpack(">hIh", comm[:8])
    exp, mant = struct.unpack(">HQ", comm[8:18])
    rate = int(round(mant * 2.0 ** ((exp & 0x7FFF) - 16383 - 63)))
    kind = comm[18:22] if data[8:12] == b"AIFC" else b"NONE"
    width = (bits + 7) // 8
    if kind not in (b"NONE", b"sowt", b"twos") or width not in (2, 3, 4):
        raise ValueError("compressed AIFF isn't supported")
    pcm = bytearray(ssnd[:frames * ch * width])
    if kind != b"sowt":                       # big-endian samples -> little-endian
        for k in range(width):
            pcm[k::width] = ssnd[width - 1 - k:len(pcm):width]
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(ch)
        w.setsampwidth(width)
        w.setframerate(rate)
        w.writeframes(bytes(pcm))
    return out.getvalue()


def rule_label(name: str, settings: dict) -> str:
    """Why a stem goes where it goes, in words: set by hand, or the name rule that matched."""
    if name in (settings.get("routes") or {}):
        return "set by hand"
    for pattern, aux, _ in si.RULES:
        m = re.search(pattern, name, re.I)
        if m:
            word = m.group(0).strip() or pattern
            return f'name has "{word}"' + ("" if aux else " · played live")
    return "no rule matched · not routed"


def template_for(song_folder: Path) -> Path:
    """Config/Template/Template.als (or the older Template/Template.als) next to the Library,
    however deep in organizing folders the song is."""
    from . import layout
    d = Path(song_folder).resolve().parent
    for _ in range(8):
        if d.name == "Library":
            return layout.template_als(d.parent)
        d = d.parent
    return layout.template_als(Path(song_folder).parent.parent)


def config_for(song_folder: Path) -> Path:
    """The Tracks folder's Config, however deep in organizing folders the song is."""
    from . import layout
    return layout.config_for_song(song_folder)


def save_reference(song_folder: Path, name: str, data: bytes, sub: str = "Reference") -> Path:
    """Copy an uploaded recording into the song's Bridgework/Reference folder (Bridgework/Audio for a
    harmony or instrument file), never over an existing file."""
    base = re.sub(r"[^\w .()&'-]+", "_", Path(name).name).strip(" .") or "Reference"
    stem, suffix = Path(base).stem, Path(base).suffix.lower()
    if suffix not in AUDIO:
        raise ValueError(f"{name} isn't a .wav, .aif or .mp3 file")
    folder = Path(song_folder) / si.OUTPUT_FOLDER / sub
    folder.mkdir(parents=True, exist_ok=True)
    out, n = folder / f"{stem}{suffix}", 2
    while out.exists():
        out, n = folder / f"{stem} {n}{suffix}", n + 1
    shared.write_bytes(out, data)
    return out


def _to_trash(f: Path) -> str:
    """Move a file to the Trash (or delete it where there is none); how it went, for a message."""
    import shutil
    trash = Path.home() / ".Trash"
    if trash.is_dir():
        out, n = trash / f.name, 2
        while out.exists():
            out, n = trash / f"{f.stem} {n}{f.suffix}", n + 1
        shutil.move(str(f), str(out))
        return "moved to the Trash"
    f.unlink()
    return "deleted"


def convert_reference(song_folder: Path, rel: str) -> str:
    """An MP3 or M4A reference as a WAV, so it can go in the Live set: written in Bridgework/Reference
    (macOS afconvert, else ffmpeg), and the song's reference switches to it with its alignment, name,
    aux and key kept. A copy Bridgework made is moved to the Trash; a file you put in the song's
    folder yourself stays where it is."""
    import shutil
    import subprocess
    song_folder = Path(song_folder)
    src = (song_folder / rel).resolve()
    if song_folder.resolve() not in src.parents or not src.is_file():
        raise ValueError("That reference file isn't in the song's folder.")
    if src.suffix.lower() in si.IN_SET:
        raise ValueError(f"{src.name} is already a WAV or AIFF file.")
    folder = src.parent if src.parent.name == ADDED and src.parent.parent.name == si.OUTPUT_FOLDER \
        else song_folder / si.OUTPUT_FOLDER / "Reference"
    folder.mkdir(parents=True, exist_ok=True)
    out, n = folder / f"{src.stem}.wav", 2
    while out.exists():
        out, n = folder / f"{src.stem} {n}.wav", n + 1
    tools = []
    if shutil.which("afconvert") or Path("/usr/bin/afconvert").exists():
        tools.append(["afconvert", "-f", "WAVE", "-d", "LEI16", str(src), str(out)])
    if shutil.which("ffmpeg"):
        tools.append(["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), "-c:a", "pcm_s16le", str(out)])
    done = False
    for cmd in tools:
        try:
            done = subprocess.run(cmd, capture_output=True, timeout=600).returncode == 0 and out.is_file() and out.stat().st_size > 44
        except (OSError, subprocess.SubprocessError):
            done = False
        if done:
            break
        out.unlink(missing_ok=True)
    if not done:
        raise ValueError(f"Couldn't convert {src.name}: this Mac has no afconvert or ffmpeg that could read it. "
                         "Export it as a WAV from Music or QuickTime and add that instead.")
    data = ct.load(song_folder)
    for tr in data["tracks"]:
        if tr.get("file") == Path(rel).as_posix():
            tr.update(file=out.relative_to(song_folder).as_posix(), in_set=True)
    ct.save(song_folder, data)
    where = ""
    if src.parent == folder.resolve():
        where = f"; {src.name} {_to_trash(src)}"
    return f"Converted to {out.name}{where}."


def fix_section_references(song_folder: Path, res: dict) -> list:
    """After sections were merged: arrangements that named the absorbed section use the surviving one's name, blocks
    and takes that point at a section by number follow it, and any arrangement that still can't be laid out is listed."""
    from . import arrange
    song_folder = Path(song_folder)
    mapping, renamed = res.get("map"), {k.strip().lower(): v for k, v in (res.get("renamed") or {}).items()}
    cur = si.load_settings(song_folder)
    changed = False
    for a in cur.get("arrangements") or []:
        for n, w in enumerate(a.get("sequence") or []):
            nm = arrange.item_parts(w)[0].strip().lower()
            if isinstance(w, dict):
                if nm in renamed:
                    w["name"], changed = renamed[nm], True
                if mapping and isinstance(w.get("audio"), int) and w["audio"] in mapping and mapping[w["audio"]] != w["audio"]:
                    w["audio"], changed = mapping[w["audio"]], True
            elif nm in renamed and str(w).strip().lower() == nm:
                a["sequence"][n], changed = renamed[nm], True
    split, extra = res.get("split"), []
    if split:
        # a section was split in two: an arrangement that plays it plays both halves, so the new one follows it
        old = split["name"].strip().lower()
        for a in cur.get("arrangements") or []:
            seq, out = a.get("sequence") or [], []
            for w in seq:
                out.append(w)
                if arrange.item_parts(w)[0].strip().lower() == old and split["unique"]:
                    nxt = {"name": split["new"]}
                    if isinstance(w, dict) and "fade" in w:      # a fade-out belongs at the end of the whole section
                        nxt["fade"] = w.pop("fade")
                    out.append(nxt if "fade" in nxt else split["new"])
                    changed = True
                elif arrange.item_parts(w)[0].strip().lower() == old and a["name"] not in extra:
                    extra.append(a["name"])
            if split["unique"]:
                a["sequence"] = out
        extra = [f"{n} (plays {split['name']} in more than one place; check each)" for n in extra]
    if changed:
        si.save_settings(song_folder, cur)
    if mapping:
        custom = ct.load(song_folder)
        moved = False
        for tr in ct.recorded(custom):
            for tk in (tr.get("takes") or {}).values():
                if isinstance(tk.get("section"), int) and mapping.get(tk["section"], tk["section"]) != tk["section"]:
                    tk["section"], moved = mapping[tk["section"]], True
        if moved:
            ct.save(song_folder, custom)
    song = si.read_multitracks(song_folder)
    broken = list(extra)
    for a in si.load_settings(song_folder).get("arrangements") or []:
        if a.get("sequence"):
            try:
                arrange.place(song, list(a["sequence"]))
            except Exception:
                broken.append(a.get("name") or "an arrangement")
    return broken


def follow_made_moves(song_folder: Path, moves: dict, before: si.Song) -> list:
    """A song without tracks had sections moved, deleted or added ({old index: new index}, made.section_moves):
    what points at a section by its place in the song follows it. Lyrics and their timing per section, an
    arrangement's part chosen by hand, recorded takes, and the lining up of a file track by sections (its map
    pieces move with their section). A deleted section's lyrics and pieces go; a new one's lyrics are matched by
    its name. Returns the arrangements that need a look (fix_section_references)."""
    song_folder = Path(song_folder)
    after = si.read_multitracks(song_folder)
    # arrangements' parts chosen by hand: a deleted section's goes back to being found by name; words taken from
    # another section (`lyrics`, -1 for none) follow that section
    cur = si.load_settings(song_folder)
    gone = False
    for a in cur.get("arrangements") or []:
        for w in a.get("sequence") or []:
            if not isinstance(w, dict):
                continue
            if isinstance(w.get("audio"), int) and w["audio"] not in moves:
                del w["audio"]
                gone = True
            ly = w.get("lyrics")
            if isinstance(ly, int) and not isinstance(ly, bool) and ly >= 0 and moves.get(ly) != ly:
                if ly in moves:
                    w["lyrics"] = moves[ly]
                else:
                    del w["lyrics"]
                gone = True
    if gone:
        si.save_settings(song_folder, cur)
    broken = fix_section_references(song_folder, {"map": moves, "renamed": {}, "split": None})
    # lyrics: the words and timing for each section by its place in the song
    text = lt.load(after)
    if text is not None:
        new_n = len(si.source_sections(after))
        remap = lambda d: {str(moves[int(k)]): v for k, v in (d or {}).items()
                           if str(k).isdigit() and int(k) in moves and moves[int(k)] < new_n}
        mapping = remap(text.mapping)
        fresh = lt.auto_map(after, text.blocks)              # a section that's new: its words by its name
        for k, v in fresh.items():
            if int(k) not in moves.values():
                mapping[k] = v
        text.mapping = mapping
        for key in ("slides", "blank", "alt_at"):
            if isinstance(text.timing.get(key), dict):
                text.timing[key] = remap(text.timing[key])
        lt.save(after, text)
    # file tracks lined up by sections: each piece moves with the section it's in
    old_secs, new_secs = si.source_sections(before), si.source_sections(after)
    data = ct.load(song_folder)
    moved = False
    for tr in data["tracks"]:
        m = si.clean_ref_map(tr.get("map")) if tr.get("file") else []
        if not m:
            continue
        out = []
        for b0, b1, s0, s1 in m:
            k = next((i for i, (_, a, b) in enumerate(old_secs) if a - 1e-6 <= b0 and b1 <= b + 1e-6), None)
            if k is None:
                out.append((b0, b1, s0, s1))            # across sections: left where it is
            elif k in moves and moves[k] < len(new_secs):
                d = new_secs[moves[k]][1] - old_secs[k][1]
                out.append((b0 + d, b1 + d, s0, s1))
        out.sort(key=lambda r: r[0])
        new = [list(r) for r in si.clean_ref_map(out)]
        if new != [list(r) for r in m]:
            tr["map"], moved = new, True
            if not new:
                tr.pop("map", None)
                tr.pop("map_auto", None)
    if moved:
        ct.save(song_folder, data)
    return broken


def use_set_mp3(song_folder: Path) -> str:
    """The set's "MP3" track is the song's reference: copy its recording into Bridgework/Reference, make it
    the reference (alignment starts at the song's start) and convert an MP3 or M4A to WAV."""
    import shutil
    song_folder = Path(song_folder)
    rel = si.mp3_track_source(song_folder)
    if not rel:
        raise ValueError("This song's set has no track named MP3, or its recording isn't in the song's folder.")
    src = song_folder / rel
    dest = song_folder / si.OUTPUT_FOLDER / "Reference"
    dest.mkdir(parents=True, exist_ok=True)
    out, n = dest / src.name, 2
    while out.exists():
        out, n = dest / f"{src.stem} {n}{src.suffix}", n + 1
    shutil.copyfile(src, out)
    rel_out = out.relative_to(song_folder).as_posix()
    ct.set_reference(song_folder, {"file": rel_out, "offset": 0, "in_set": out.suffix.lower() in si.IN_SET,
                                   "key": None, "name": "Reference"})
    if out.suffix.lower() not in si.IN_SET:
        return f"Loaded {src.name} from the set's MP3 track. " + convert_reference(song_folder, rel_out)
    return f"Loaded {src.name} from the set's MP3 track."


def delete_reference(song_folder: Path, rel: str) -> str:
    """Remove a reference recording Bridgework copied in (Bridgework/Reference
    only; files you put in the song's folder yourself are left alone). It goes to
    the Trash when there is one, so it can be put back."""
    out = (Path(song_folder) / si.OUTPUT_FOLDER).resolve()
    f = (Path(song_folder) / rel).resolve()
    if f.parent not in (out / "Reference", out / ADDED) or not f.is_file():
        raise ValueError("Only references added here (in Bridgework/Reference) can be deleted. "
                         "Move other files out of the song's folder in Finder.")
    where = _to_trash(f)
    if ct.reference(song_folder).get("file") == Path(rel).as_posix():
        ct.set_reference(song_folder, None)
    return f"{f.name} {where}."


def has_lyric_timing(text) -> bool:
    """True once at least one lyric section has been tapped on the Lyrics tab."""
    blocks = ((text.timing or {}).get("blocks") or {}) if text is not None else {}
    return any(x is not None for b in blocks.values() if isinstance(b, dict) for x in (b.get("offsets") or []))


# ---- arrangements kept with the song (settings.json "arrangements") ----------------

def clean_bpm(v):
    """A tempo between 30 and 240 BPM (to the half beat), or None."""
    try:
        v = round(float(v) * 2) / 2
    except (TypeError, ValueError):
        return None
    return v if 30 <= v <= 240 else None


def _safe_set(rel: str) -> str:
    """A set's path inside the song folder (no way out of it), or ""."""
    rel = str(rel).replace("\\", "/").strip()
    parts = [p for p in rel.split("/") if p not in ("", ".")]
    return "/".join(parts) if parts and ".." not in parts and rel.lower().endswith(".als") else ""


def clean_arrangements(items, imported: str = "") -> list:
    """[{name, sequence}] as saved: names trimmed, usable in a file name, unique;
    sequences are lists of section names (as Planning Center writes them)."""
    out, seen = [], set()
    for a in items or []:
        if not isinstance(a, dict):
            raise ValueError("bad arrangement")
        name = re.sub(r"\s+", " ", str(a.get("name") or "")).strip()[:60]
        if not name:
            raise ValueError("every arrangement needs a name")
        if re.search(r'[/\\:*?"<>|]', name):
            raise ValueError(f"{name!r}: a name can't contain / \\ : * ? \" < > |")
        if imported and name.lower() == imported.lower():
            raise ValueError(f"{name!r} is the song as downloaded (Complete Multitracks); pick another name")
        if name.lower() in seen:
            raise ValueError(f"two arrangements are called {name!r}")
        seen.add(name.lower())
        seq = []
        for x in (a.get("sequence") or []):
            if isinstance(x, dict):             # a block with its audio and/or lyrics chosen by hand
                nm = re.sub(r"\s+", " ", str(x.get("name") or "")).strip()[:60]
                item = {"name": nm}
                for k in ("audio", "lyrics"):
                    v = x.get(k)
                    if isinstance(v, int) and not isinstance(v, bool) and (v >= 0 or k == "lyrics" and v == -1):
                        item[k] = v
                if x.get("guide") is True and "audio" in item:      # use the audio's own Guide too
                    item["guide"] = True
                if isinstance(x.get("bars"), int) and not isinstance(x.get("bars"), bool) and 0 < x["bars"] <= 200:
                    item["bars"] = x["bars"]                         # a shortened section
                f = x.get("fade")
                if f == "all" or isinstance(f, int) and not isinstance(f, bool) and 0 < f <= 200:
                    item["fade"] = f                                 # the stems fade out at its end
                if isinstance(x.get("alt"), str):                   # alternate lyrics chosen ("" = the original)
                    item["alt"] = re.sub(r"\s+", " ", x["alt"]).strip()[:40]
                if isinstance(x.get("cue"), int) and not isinstance(x.get("cue"), bool) and x["cue"] >= -1:
                    item["cue"] = x["cue"]                           # the Guide cue chosen by hand (-1: none)
                f = x.get("fadein")
                if f in ("all", "pre") or isinstance(f, int) and not isinstance(f, bool) and 0 < f <= 200:
                    item["fadein"] = f                               # ... and in at its start (or a bar early)
                f = x.get("bleed")
                if isinstance(f, int) and not isinstance(f, bool) and f and -64 <= f <= 64:
                    item["bleed"] = f                                # crossfade: quarter bars into the part before (−) or after (+)
                if isinstance(x.get("set"), str) and _safe_set(x["set"]):
                    item["set"] = _safe_set(x["set"])                # a set arrangement's part
                if nm:
                    seq.append(item if len(item) > 1 else nm)
            elif str(x).strip():
                seq.append(str(x).strip()[:60])
        arr = {"name": name, "sequence": seq[:200], "locked": bool(a.get("locked"))}
        if isinstance(a.get("set"), str) and _safe_set(a["set"]):
            arr["set"], arr["locked"] = _safe_set(a["set"]), True      # plays the set's own clips: not rearranged here
            if a.get("named") is False:
                arr["named"] = False                 # named from its file: asked once, on first use
        bpm = clean_bpm(a.get("bpm"))
        if bpm:
            arr["bpm"] = bpm                     # plays at this tempo instead of the song's own
        out.append(arr)
    return out


def arrangement_layout(song: si.Song, sequence) -> dict:
    """Where each section of an arrangement comes from in the song, and the cuts."""
    from . import arrange
    if not [w for w in sequence if not si.is_count_in(arrange.item_parts(w)[0])]:
        return {"blocks": [], "cuts": 0, "beats": 0.0}
    from . import setaudio
    set_rel = setaudio.set_of(sequence)
    try:
        placements, cuts = arrange.place(song, list(sequence))
    except ValueError as e:                # a set arrangement whose set is gone or can't be read
        return {"blocks": [], "cuts": 0, "beats": 0.0, "error": str(e)}
    secs = si.source_sections(song)
    index = {round(a, 6): i for i, (_, a, _) in enumerate(secs)}
    names = [n for n, _, _ in secs if not si.is_count_in(n)]

    items = [w for w in sequence if not si.is_count_in(arrange.item_parts(w)[0])]

    def has_cue(name: str) -> bool:      # the song has a section by that name, so its Guide says it
        try:
            arrange.candidates(name, names)
            return True
        except arrange.SectionNotFound:
            return False

    def says(p):                         # the section whose Guide cue plays before this part
        if p.guide_off:
            return None
        if p.guide_lib:                  # a cue from Config/Guide (made.ensure_cue_guide)
            return p.guide_lib
        k = index.get(round(p.guide[0] if p.guide else p.src_start, 6))
        return secs[k][0] if k is not None else None
    blocks = [{"name": p.name, "index": index.get(round(p.src_start, 6)), "src_start": p.src_start,
               "src_end": p.src_end, "start": p.dst_start, "end": p.dst_end,
               "lyrics": (lambda v: -1 if v is None else v)(si.lyric_section(p, index)),
               "no_lyrics": p.lyric_src == -1,
               "guide": [p.guide[0], p.guide[1]] if p.guide else None,
               "guide_off": p.guide_off, "guide_says": says(p), "alt": p.lyric_alt, "guide_lib": bool(p.guide_lib),
               "guide_missing": not p.guide_off and not p.guide_lib and w is not None and not has_cue(p.name)
               and arrange.item_cue(w) is None,
               "count_in": i == 0 and si.is_count_in(p.name)}
              for i, (p, w) in enumerate(zip(placements, [None] * (len(placements) - len(items)) + items))]
    # what the stems actually play, with the pre-fades and bleeds worked out, for listening in the browser
    def play(ps):
        out = []
        for r in si.prefaded(si.audio_regions(ps)):
            x = r.xin if out else 0.0       # a crossfade partner starts early, fading in under the clip before
            out.append({"s0": r.src_start - x, "s1": r.src_end, "d0": r.dst_start - x, "d1": r.dst_end,
                        "fin": x or r.fade_in, "fout": max(r.fade, r.xout)})
        return out
    beats = placements[-1].dst_end if placements else 0.0
    if set_rel:                          # plays the set's own clips: not something the browser can cut together
        ss = setaudio.song_for(song, sequence)
        for b in blocks:
            b["guide_missing"] = False
        return {"blocks": blocks, "cuts": 0, "beats": beats, "regions": None,
                "set": {"file": set_rel, "key": ss.key, "bpm": ss.bpm,
                        "notes": [n.split("] ", 1)[-1] for n in ss.notes if n.startswith("[")]},
                "plan": setaudio.play_plan(ss)}
    regions = {"stems": play(placements), "vocal": play([p for p in placements if p.lyric_src != -1])}
    return {"blocks": blocks, "cuts": cuts, "beats": beats, "regions": regions}


def _set_refs(folder: Path, settings: dict) -> list:
    """Each custom .als the song can play and its own reference track, for the Reference tab:
    [{"arrangement", "set", "key", "reference"}] ("" reference: none plays with it). Every key copy counts."""
    from . import setaudio, setsong
    named = []
    try:
        if setsong.is_set_song(folder):
            ls = setsong.layouts(folder)
            chosen = settings.get("set_main")
            main = chosen if any(chosen == r for g in ls for r, _ in g["sets"]) else (ls[0]["sets"][0][0] if ls else "")
            if main:
                named.append(("The song itself", main))
    except (OSError, ValueError):
        pass
    for a in settings.get("arrangements") or []:
        rel = setaudio.set_of(a.get("sequence")) if isinstance(a, dict) else ""
        rel = rel or (a.get("set") if isinstance(a, dict) and isinstance(a.get("set"), str) else "")
        if rel and _safe_set(rel):
            named.append((a.get("name") or Path(rel).stem, rel))
    out, seen = [], set()
    for name, rel in named:
        try:
            g = setsong.layout_of(folder, rel)
        except (OSError, ValueError):
            g = None
        for r, k in (g["sets"] if g else [(rel, setsong.key_of(rel))]):
            if (name, r) in seen:
                continue
            seen.add((name, r))
            out.append({"arrangement": name, "set": r, "key": k or "", "reference": setaudio.reference_name(folder, r),
                        "picked": setaudio.chosen_reference(folder, folder / r),
                        "tracks": setaudio.audio_track_names(folder, r)})
    return out


def _lib_path(folder: Path) -> str:
    """The song folder from the Library ("Victorville/How Great Thou Art ..."), else its name."""
    lib = next((d for d in folder.parents if d.name == "Library"), None)
    return folder.relative_to(lib).as_posix() if lib else folder.name


def _played(folder: Path, settings: dict) -> dict:
    """The files each set the song plays from: its main set ("" key) and each set arrangement's own set."""
    from . import scan
    out = {}
    main = scan.classify(folder).main
    if not main:                         # a song made of Live projects: the project it plays as itself
        from . import setsong
        try:
            if setsong.is_set_song(folder):
                ls = setsong.layouts(folder)
                chosen = settings.get("set_main")
                main = chosen if any(chosen == r for g in ls for r, _ in g["sets"]) else (ls[0]["sets"][0][0] if ls else "")
        except (OSError, ValueError):
            main = ""
    if main:
        out[""] = scan.played_files(folder, main)
    for a in settings.get("arrangements") or []:
        rel = a.get("set") if isinstance(a, dict) else None
        if isinstance(rel, str) and rel and rel not in out and _safe_set(rel):
            out[rel] = scan.played_files(folder, rel)
    return {k: v for k, v in out.items() if v}


def _set_names(song: si.Song, write: bool):
    """A song with Live projects as arrangements (a folder of his key copies, or sets that joined it): the
    names to ask for once (setsong.naming); its new layouts are added as arrangements first."""
    from . import setsong
    try:
        folder = Path(song.folder)
        if not (song.set_path or (folder / setsong.SETS).is_dir()):
            return None
        if write:
            setsong.sync(folder)
        return setsong.naming(folder)
    except (OSError, ValueError, shared.NewerFormat):
        return None


def custom_view(data: dict) -> dict:
    """Custom tracks as the page gets them: with the rehearsal part each name suggests."""
    return {**data, "tracks": [{**t, "part_auto": rehearsal.auto_part(t["name"])} for t in ct.recorded(data)]}


def song_payload(song: si.Song, write: bool = True) -> dict:
    """Everything the editor shows. `write` is False for a read-only view (someone
    else is editing the song): tidying the lyrics is then left to them."""
    text = lt.load(song)
    if text is not None and lt.merge_identical(text) and write:   # e.g. CHORUS 1 and CHORUS 2 with the same words
        lt.save(song, text)
    if text is not None:
        # sections changed since the lyrics were matched (e.g. a song without markers
        # now read from its Guide's labels): match them again by name
        want = {str(i) for i, (n, _, _) in enumerate(si.source_sections(song)) if not si.is_count_in(n)}
        if set(text.mapping) != want or not any(text.mapping.values()):
            fresh = lt.auto_map(song, text.blocks)
            if fresh != text.mapping and any(fresh.values()):
                text.mapping = fresh
                if write:
                    lt.save(song, text)
    secs = [{"index": i, "name": n, "bar": a / song.numerator + 1, "bars": (b - a) / song.numerator,
             "start": a, "end": b}
            for i, (n, a, b) in enumerate(si.source_sections(song)) if not si.is_count_in(n)]
    si.route(song)
    ref = ct.reference(Path(song.folder))          # (moves an old song.json reference into the tracks first)
    settings = dict(si.load_settings(song.folder), reference=ref)       # the page reads it here
    chosen = ref.get("file")
    found = [str(f.relative_to(song.folder)) for f in references(Path(song.folder))]
    stems = [{"name": f"Reference: {Path(chosen).stem}", "file": "ref:" + chosen, "reference": True}] if chosen in found else []
    stems += [{"name": st.name, "file": st.file, "aux": st.aux, "check": st.check,
               "rule": rule_label(st.name, settings), "vocal": si.is_vocal(st.name),
              "part_auto": rehearsal.auto_part(st.name), "unpitched": rehearsal.unpitched(st.name)} for st in song.stems]
    template = template_for(Path(song.folder))
    made_spec = __import__("bridgework.made", fromlist=["load"]).load(song.folder)
    # a song without tracks has a bar of room after its last section in its audio; the editor shows only the song
    return {"title": song.title, "key": song.key, "key_detected": getattr(song, "key_detected", song.key), "bpm": song.bpm, "numerator": song.numerator, "meter": si.meter_label(song),
            "length": max(si.song_end(song) if made_spec else song.length,
                          si.reference_end_beats(Path(song.folder), song.bpm) or 0), "sections": secs, "stems": stems, "auxes": si.AUXES,
            "settings": settings, "folder": Path(song.folder).name, "set_names": _set_names(song, write),
            "made": made_spec, "sections_edited": bool(settings.get("sections")),
            "set_click": _set_click_info(song) if not made_spec else None,
            "origin": list(__import__("bridgework.scan", fromlist=["origin"]).origin(song.folder, song)),
            "files": _played(Path(song.folder), settings),
            "set_refs": _set_refs(Path(song.folder), settings),
            "ref_end": si.reference_end_beats(Path(song.folder), song.bpm) if chosen in found else None,
            "folder_path": _lib_path(Path(song.folder)),
            "lyric_rules": lt.load_rules(config_for(Path(song.folder))),
            "lyric_snap": lt.load_snap(config_for(Path(song.folder))),
            "template": template.name if template.exists() else None,
            "reference_files": found if chosen not in found else [],
            "set_mp3": si.mp3_track_source(Path(song.folder)) if not chosen else None,
            "ref_id": next((t["id"] for t in ct.load(Path(song.folder))["tracks"] if t["role"] == "reference"), None),
            "file_tracks": [dict(ct.as_reference(t), id=t["id"], role=t["role"], part_auto=rehearsal.auto_part(t["name"]),
                                 **({"rehearsal": t["rehearsal"]} if "rehearsal" in t else {}))
                            for t in ct.files(ct.load(Path(song.folder)))],
            "custom": custom_view(ct.load(Path(song.folder))), "parts": rehearsal.PARTS, "keep_parts": rehearsal.keep_pitch_parts(),
            "cores": [{"name": n, "sections": idx} for n, idx in ct.cores(song, text.mapping if text else {})],
            "builds": [p.name for p in sorted((Path(song.folder) / si.OUTPUT_FOLDER).glob("*.als"),
                                               key=lambda p: p.stat().st_mtime)],
            "text": None if text is None else {"source": text.source, "edited": text.edited, "mapping": text.mapping,
                                               "blocks": [b.__dict__ for b in text.blocks],
                                               "timing": text.timing, "alternates": text.alternates,
                                               "spanish": spanish_lyrics.realign(text) or {"slides": {}}},
            "spanish_engine": spanish_engine.engine_ready(), "spanish_model": spanish_engine.model_ready()}


def _text_from_body(t: dict, saved):
    """The lyrics as the page has them (unsaved edits included), for the Spanish to line up with."""
    if not t.get("blocks"):
        if saved is None:
            raise ValueError("This song has no lyrics yet.")
        return saved
    blocks = [lt.Block(str(b["name"]), list(b.get("lines", [])),
                       {v: [str(x) for x in sl] for v, sl in {lt.DEFAULT: [], **(b.get("slides") or {})}.items()}) for b in t["blocks"]]
    alts = lt.clean_alternates(t.get("alternates") or {}, {b.name: len(b.slides.get(lt.DEFAULT) or []) for b in blocks})
    return lt.LyricText(str(t.get("source") or ""), blocks, dict(t.get("mapping") or {}), True, dict(t.get("timing") or {}),
                        alts, spanish_lyrics.clean(t.get("spanish")))


def _key(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", re.sub(r"\([^)]*\)", "", title.lower())).strip()


def pc_sequences(song: si.Song) -> list:
    """(arrangement name, section order) for this song's Planning Center arrangements."""
    client = pc.Client()
    want = _key(song.title)
    found = client.get("/songs", **{"where[title]": want, "per_page": 25}).get("data", [])
    exact = [s for s in found if _key(s["attributes"].get("title", "")) == want]
    out = []
    for s in (exact or found)[:1]:
        for a, _ in client.all(f"/songs/{s['id']}/arrangements"):
            seq = a["attributes"].get("sequence") or []
            if seq:
                out.append((a["attributes"].get("name", "Arrangement"), list(seq)))
    return out


def pc_arrangements(song: si.Song, title: Optional[str] = None) -> list:
    """Planning Center songs matching this song's title (or `title`), with their arrangements (read only)."""
    client = pc.Client()
    want = _key(title or song.title)
    found = client.get("/songs", **{"where[title]": want, "per_page": 25}).get("data", [])
    exact = [s for s in found if _key(s["attributes"].get("title", "")) == want]
    out = []
    for s in exact or found:
        for a, _ in client.all(f"/songs/{s['id']}/arrangements"):
            lyrics = a["attributes"].get("lyrics") or ""
            out.append({"song_id": s["id"], "song": s["attributes"].get("title", ""), "id": a["id"],
                        "name": a["attributes"].get("name", ""),
                        "lines": len([l for l in lyrics.splitlines() if l.strip()]),
                        "sections": pc.section_headings(lyrics)})
    return out


# ---- several people: the editing lock and the files each save changes ------------------

# the song's source files, by kind (each checked against the revision the editor loaded)
SOURCES = {"settings": si.SETTINGS, "lyrics": "lyrics.json", "custom": "Custom/custom.json"}
SOURCE_LABELS = {"settings": "routing, reference and arrangements", "lyrics": "lyrics and timing",
                 "custom": "custom tracks"}
# what each request changes: source files it writes ([] = builds and exports, which only need the lock)
WRITES = {"/api/song": ["lyrics"], "/api/import/pro": ["lyrics"], "/api/import/text": ["lyrics"],
          "/api/import/link": ["lyrics"],
          "/api/pc/import": ["lyrics"], "/api/settings": ["settings", "custom"], "/api/arrangements": ["settings"], "/api/names": ["settings"],
          "/api/reference/upload": ["settings", "custom"], "/api/reference/delete": ["settings", "custom"], "/api/reference/convert": ["settings", "custom"], "/api/reference/from-set": ["settings", "custom"], "/api/key": ["settings"], "/api/tracks/add": ["custom"], "/api/tracks/use": ["custom"],
          "/api/tracks/role": ["custom"], "/api/tracks/delete": ["custom"], "/api/set-reference": ["settings"], "/api/sections": ["settings"], "/api/guide-count": ["settings"],
          "/api/custom": ["custom"], "/api/custom/take": ["custom"],
          "/api/sets/add": ["settings"], "/api/colors": ["settings"], "/api/build": [], "/api/arrangement/build": [], "/api/export": [], "/api/made": ["settings", "lyrics", "custom"], "/api/rehearsal/save": [], "/api/stems/save": []}
# requests whose answer is the whole song again (the page replaces what it had)
RELOADS = {"/api/sets/add", "/api/made", "/api/tracks/add", "/api/import/pro", "/api/import/text", "/api/import/link", "/api/pc/import", "/api/reference/upload",
           "/api/reference/delete"}


def _set_click_info(song) -> Optional[dict]:
    """For a download: what Bridgework's click can count, what's chosen, and whether it's playing."""
    if not si.main_set(Path(song.folder)) or made_mod.click_stem(song) is None:
        return None
    num, den = made_mod.song_meter(song)
    c = made_mod.click_stem(song)
    return {"units": made_mod.click_units(num, den), "unit": made_mod.set_click_unit(Path(song.folder), song),
            "bar": made_mod.bar_quarters(num, den), "meter": f"{num}/{den}",
            "steady": not made_mod.tempo_changes(Path(song.folder)),
            "playing": c.file.endswith(made_mod.SET_CLICK)}


def revisions(song_folder: Path) -> dict:
    out = Path(song_folder) / si.OUTPUT_FOLDER
    return {k: shared.revision(out / f) for k, f in SOURCES.items()}


def make_handler(song_folder: Path):
    def song():
        return si.read_multitracks(song_folder)

    def cue_guide(s, extra=()) -> list:
        """Add cues from Config/Guide to Bridgework/Guide cues.wav for parts of the saved arrangements (and
        `extra` sequences) that the song's own Guide can't call out. Returns notes; [] if nothing changed."""
        seqs = [a.get("sequence") for a in si.load_settings(song_folder).get("arrangements") or []] + list(extra)
        try:
            return made_mod.ensure_cue_guide(s, config_for(song_folder), seqs)
        except (OSError, ValueError) as e:
            return [f"Guide: couldn't add cues from the cue folder ({e})"]

    locks = shared.Locks(Path(song_folder) / si.OUTPUT_FOLDER)
    mutex = threading.RLock()          # one save at a time for this song
    seen: dict = {}                    # editor session -> {kind: revision it has}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):  # quiet
            pass

        def _session(self) -> str:
            return str(self.headers.get("X-Editor-Session") or "")[:64]

        def _send(self, code: int, body, kind="application/json"):
            after = getattr(self, "_after", None)
            if after is not None:           # a request that may have written files
                self._after = None
                path, pre = after
                sid = self._session()
                if code == 200 and sid:
                    now = revisions(song_folder)
                    if path in RELOADS:     # the page takes the whole song again
                        seen[sid] = now
                    else:                   # it has what it just wrote: every file it was in step with before the
                        have = seen.setdefault(sid, {})     # request and that the request then changed (a section
                        for k in SOURCES:                   # edit also rewrites the lyrics and custom tracks)
                            if k in WRITES.get(path, []) or have.get(k) == pre.get(k):
                                have[k] = now[k]
            data = body if isinstance(body, bytes) else json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            sid = self._session()
            if sid and sid in seen:
                self.send_header("X-Revs", json.dumps(seen[sid]))
            self.end_headers()
            self.wfile.write(data)

        def _baseline(self, sid: str) -> dict:
            """The revisions this editor session has: remembered here, or (after the
            app restarted) what the page says it has."""
            if sid in seen:
                return seen[sid]
            try:
                got = json.loads(self.headers.get("X-Revs") or "null")
            except ValueError:
                got = None
            if isinstance(got, dict):
                seen[sid] = {k: str(got.get(k) or "") for k in SOURCES}
                return seen[sid]
            return {}

        def _lock_api(self, path: str, body: dict):
            sid = self._session()
            if not sid:
                return self._send(400, {"error": "no editor session"})
            if path == "/api/lock/release":
                locks.release(sid)
                return self._send(200, {"ok": True})
            if body.get("check"):           # only look; nothing is written
                lock, other = locks.current(), locks.other(sid)
                now = revisions(song_folder)
                out = {"ok": other is None, "holder": shared.holder(other) if other else "", "changed": [],
                       "revs": now}
                if other is None:
                    # has another Mac saved this song since this window loaded it? (a late takeover)
                    base = self._baseline(sid)
                    out["changed"] = [SOURCE_LABELS[k] for k in SOURCES if base.get(k) and base[k] != now[k]]
                if lock and lock.get("session") == sid:
                    req = locks.pending_request(sid)
                    if req:
                        out["request"] = {"session": req["session"],
                                          "who": f"{req.get('person') or 'Someone'} on {req.get('mac') or 'another Mac'}"}
                    if lock.get("revs"):
                        out["handed_revs"], out["handed_by"] = lock["revs"], lock.get("handed_by") or ""
                else:
                    out.update(locks.asker_state(sid))
                return self._send(200, out)
            if body.get("ask"):
                locks.request(sid)
                return self._send(200, {"ok": True})
            if body.get("cancel"):
                locks.cancel_request(sid)
                return self._send(200, {"ok": True})
            if body.get("handover"):
                with mutex:                   # no save is half-done while the song changes hands
                    res = locks.hand_over(sid, str(body["handover"]), revisions(song_folder))
                return self._send(200 if res["ok"] else 409, res if res["ok"] else {"error": res["error"]})
            if body.get("decline"):
                return self._send(200, locks.decline(sid, str(body["decline"])))
            if body.get("force") and locks.other(sid) and not locks.asker_state(sid).get("can_force"):
                return self._send(409, {"error": "Ask to edit first. Take over is for when nobody answers."})
            res = locks.refresh(sid) if body.get("refresh") else locks.acquire(sid, bool(body.get("force")))
            out = {"ok": res["ok"], "holder": shared.holder(res["lock"]), "lock": res["lock"],
                   "heartbeat": shared.HEARTBEAT, "check": shared.CHECK}
            if res.get("took_over"):
                out["took_over"] = shared.holder(res["took_over"])
            return self._send(200, out)

        def do_GET(self):
            path = urllib.parse.urlsplit(self.path).path
            try:
                if path == "/":
                    return self._send(200, page(song_folder).encode(), "text/html; charset=utf-8")
                if path == "/api/song":
                    sid = self._session()
                    newer = [SOURCE_LABELS[k] for k, f in SOURCES.items()
                             if shared.newer(song_folder / si.OUTPUT_FOLDER / f)]
                    with mutex:
                        if locks.other(sid) is None and made_mod.set_click_stale(song_folder):
                            try:
                                made_mod.render_set_click(song_folder, config_for(song_folder))
                            except (OSError, ValueError, wave.Error):
                                pass
                        payload = song_payload(song(), write=locks.other(sid) is None and not newer)
                        if sid:
                            seen[sid] = revisions(song_folder)
                    payload["editing"] = None if not locks.other(sid) else shared.holder(locks.other(sid))
                    payload["newer"] = ("This song's " + " and ".join(newer) + " were saved by a newer version of "
                                        "Bridgework, so this Mac can show them but won't change them. Update this "
                                        "Mac (Settings > About & updates).") if newer else ""
                    return self._send(200, payload)
                if path == "/api/link/options":
                    from . import song_lyrics as sl
                    return self._send(200, sl.link_options(song_folder))
                if path == "/api/pc/sequences":
                    try:
                        return self._send(200, [{"name": n, "sequence": q} for n, q in pc_sequences(song())])
                    except (pc.NotSignedIn, ConnectionError) as e:
                        return self._send(400, {"error": str(e)})
                if path == "/favicon.ico":
                    return self._send(204, b"", "image/x-icon")
                if path == "/audio":
                    name = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(self.path).query)).get("file", "")
                    if name.startswith("ref:"):
                        refs = {"ref:" + str(f.relative_to(song_folder)): f for f in references(song_folder)}
                        f = refs.get(name)
                    elif name.startswith("set:"):       # a clip of a Live set's arrangement: any audio inside this song's folder
                        f = Path(os.path.normpath(song_folder / "MultiTracks" / name[4:]))
                        root = os.path.realpath(song_folder)
                        if f.suffix.lower() not in (".wav", ".aif", ".aiff", ".mp3", ".m4a", ".flac") or os.path.commonpath([root, os.path.realpath(f)]) != root:
                            f = None
                    elif name.startswith("custom:"):
                        rel = ct._safe_rel(song_folder, name[7:])
                        f = ct.folder(song_folder) / rel if rel else None
                    else:
                        f = Path(os.path.normpath(song_folder / "MultiTracks" / name)) \
                            if name in {st.file for st in song().stems} else None      # a project's audio: ../(C) …
                    if f is None or not f.is_file():
                        return self._send(404, {"error": "no such audio"})
                    if f.suffix.lower() in (".aif", ".aiff"):
                        try:
                            return self._send(200, aiff_as_wav(f), "audio/wav")
                        except ValueError as e:
                            return self._send(415, {"error": f"{f.name}: {e}"})
                    kind = {".mp3": "audio/mpeg", ".m4a": "audio/mp4"}.get(f.suffix.lower(), "audio/wav")
                    return self._send(200, f.read_bytes(), kind)
                if path == "/api/peaks":
                    name = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(self.path).query)).get("file", "")
                    if name not in {st.file for st in song().stems}:
                        return self._send(404, {"error": "no such stem"})
                    f = Path(os.path.normpath(song_folder / "MultiTracks" / name))
                    return self._send(200, {"p": peaks(f, song_folder=song_folder), "s": peaks_seconds(f)})
                if path == "/api/pc/arrangements":
                    return self._send(200, pc_arrangements(song()))
            except (pc.NotSignedIn, ConnectionError) as e:
                return self._send(400, {"error": str(e)})
            self._send(404, {"error": "not found"})

        def do_POST(self):
            path = urllib.parse.urlsplit(self.path).path
            if self.headers.get("Origin", "").split("//")[-1] not in ("", self.headers.get("Host")):
                return self._send(403, {"error": "refused"})
            if path in ("/api/lock", "/api/lock/release"):
                try:
                    body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
                except ValueError:
                    body = {}
                return self._lock_api(path, body if isinstance(body, dict) else {})
            if path not in WRITES:
                sid = self._session()
                if not sid:
                    return self._post(path)
                self._after = (path, revisions(song_folder))
                try:
                    return self._post(path)
                finally:
                    self._after = None
            sid = self._session()
            other = locks.other(sid)
            if other:
                return self._send(423, {"error": f"{shared.holder(other)} is editing this song, so nothing can "
                                                 "be changed here until they're done (or you take over).",
                                        "lock": shared.holder(other)})
            with mutex:
                base, now = self._baseline(sid), revisions(song_folder)
                for k in WRITES[path]:
                    if k in base and base[k] != now[k]:
                        return self._send(409, {"error": str(shared.Conflict(k, SOURCE_LABELS[k])),
                                                "conflict": k})
                if sid:
                    locks.acquire(sid)
                    seen.setdefault(sid, dict(now))
                self._after = (path, now)
                try:
                    return self._post(path)
                finally:
                    self._after = None

        def _post(self, path: str):
            if path == "/api/rehearsal/save":
                size = int(self.headers.get("Content-Length", 0))
                if not 0 < size <= 1 << 29:
                    return self._send(400, {"error": "That mix is empty or too big."})
                q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(self.path).query))
                try:
                    out = rehearsal.save_mix(song_folder, q.get("arr", ""), q.get("part", ""), q.get("kind", ""),
                                             q.get("format", "mp3"), self.rfile.read(size))
                except (ValueError, OSError, subprocess.SubprocessError) as e:
                    return self._send(400, {"error": str(e)})
                return self._send(200, {"file": out.name, "folder": str(out.parent),
                                        "rel": out.parent.relative_to(song_folder).as_posix()})
            if path == "/api/stems/save":
                size = int(self.headers.get("Content-Length", 0))
                if not 0 < size <= 1 << 30:
                    return self._send(400, {"error": "That track is empty or too big."})
                q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(self.path).query))
                try:
                    out = rehearsal.save_stem(song_folder, q.get("arr", ""), q.get("name", ""), self.rfile.read(size))
                except (ValueError, OSError) as e:
                    return self._send(400, {"error": str(e)})
                return self._send(200, {"file": out.name, "folder": str(out.parent),
                                        "rel": out.parent.relative_to(song_folder).as_posix()})
            if path == "/api/rehearsal/pitch":
                size = int(self.headers.get("Content-Length", 0))
                if not 0 < size <= 1 << 29:
                    return self._send(400, {"error": "That audio is empty or too big."})
                q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(self.path).query))
                try:
                    out = rehearsal.pitch(self.rfile.read(size), float(q.get("semitones", "")), q.get("vocal") == "1",
                                          fast=q.get("fast") == "1")
                except (ValueError, OSError, subprocess.SubprocessError) as ex:
                    return self._send(400, {"error": str(ex)})
                return self._send(200, out, "audio/wav")
            if path == "/api/custom/take":
                size = int(self.headers.get("Content-Length", 0))
                if not 0 < size <= 1 << 30:
                    return self._send(400, {"error": "That take is empty or too big."})
                q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(self.path).query))
                try:
                    start = float(q["start"])
                    spans = [(str(c), int(i)) for c, i in json.loads(q["cores"])]
                    data = ct.load(song_folder)
                    track = next(t for t in data["tracks"] if t["id"] == q["track"])
                    if q.get("full"):           # Complete: the whole song in one take, replacing the section takes
                        rel = ct.save_take(song_folder, track["id"], "Complete", self.rfile.read(size))
                        end = start + ct.take_beats(song_folder, rel, song().bpm)
                        track["full"] = {"file": rel, "start": start, "end": min(end, float(q.get("end") or end))}
                        track["takes"] = {}
                        return self._send(200, {"custom": custom_view(ct.save(song_folder, data))})
                    rel = ct.save_take(song_folder, track["id"], " + ".join(c for c, _ in spans), self.rfile.read(size))
                    for core, idx in spans:
                        track["takes"][core] = {"file": rel, "start": start, "section": idx}
                    return self._send(200, {"custom": custom_view(ct.save(song_folder, data))})
                except StopIteration:
                    return self._send(400, {"error": "Save the track first."})
                except (KeyError, ValueError, TypeError, OSError) as e:
                    return self._send(400, {"error": str(e)})
            if path == "/api/tracks/add":            # a harmony or instrument file, copied into Bridgework/Audio
                size = int(self.headers.get("Content-Length", 0))
                if not 0 < size <= 1 << 30:
                    return self._send(400, {"error": "That file is empty or too big."})
                q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(self.path).query))
                try:
                    out = save_reference(song_folder, q.get("name", ""), self.rfile.read(size), ADDED)
                except (ValueError, OSError) as e:
                    return self._send(400, {"error": str(e)})
                ct.add_file(song_folder, out.relative_to(song_folder).as_posix(), out.stem[:60], q.get("role", ""))
                return self._send(200, song_payload(song()))
            if path == "/api/reference/upload":
                size = int(self.headers.get("Content-Length", 0))
                if not 0 < size <= 1 << 30:
                    return self._send(400, {"error": "That file is empty or too big."})
                name = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(self.path).query)).get("name", "")
                try:
                    out = save_reference(song_folder, name, self.rfile.read(size))
                except (ValueError, OSError) as e:
                    return self._send(400, {"error": str(e)})
                old = ct.reference(song_folder)
                if old.get("file") and old["file"].startswith(si.OUTPUT_FOLDER + "/Reference/") and \
                        (song_folder / old["file"]).is_file():
                    try:
                        delete_reference(song_folder, old["file"])     # one reference per song
                    except (ValueError, OSError):
                        pass
                ct.set_reference(song_folder, {"file": out.relative_to(song_folder).as_posix(), "offset": 0.0,
                                               "in_set": out.suffix.lower() in si.IN_SET,
                                               "name": old.get("name") or "Reference", "aux": old.get("aux")})
                return self._send(200, song_payload(song()))
            try:
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
                s = song()
                if path == "/api/song":
                    blocks = [lt.Block(b["name"], list(b.get("lines", [])),
                                       {v: [str(x) for x in sl] for v, sl in {lt.DEFAULT: [], **(b.get("slides") or {})}.items()})
                              for b in body["blocks"]]
                    names = {b.name for b in blocks}
                    mapping = {str(k): (v if v in names else None) for k, v in body["mapping"].items()}
                    old = lt.load(s)
                    timing = body.get("timing") if isinstance(body.get("timing"), dict) else (old.timing if old else {})
                    clean = {"blocks": {str(k): {"offsets": [None if x is None else float(x) for x in (v.get("offsets") or [])],
                                                 "section": str(v.get("section", ""))}
                                        for k, v in (timing.get("blocks") or {}).items() if isinstance(v, dict)},
                             "slides": {str(k): [float(x) for x in v] for k, v in (timing.get("slides") or {}).items()},
                             "blank": {str(k): float(v) for k, v in (timing.get("blank") or {}).items()},
                             "extend": {str(k): float(v) for k, v in (timing.get("extend") or {}).items() if float(v or 0)},
                             "reference_offset": float(timing.get("reference_offset") or 0.0),
                             "read_ahead": float(timing.get("read_ahead") or 0.0)}
                    # cues a made layout keeps for a section of its own (when its slides don't start at chunks)
                    own = {}
                    for lay, per in (timing.get("own") or {}).items():
                        if not isinstance(per, dict) or lay == lt.DEFAULT or not any(lay in b.slides for b in blocks):
                            continue
                        for bn, o in per.items():
                            if bn in names and isinstance(o, dict) and isinstance(o.get("offsets"), list):
                                own.setdefault(str(lay), {})[str(bn)] = {
                                    "offsets": [None if x is None else float(x) for x in o["offsets"]],
                                    "section": str(o.get("section", ""))}
                    if own:
                        clean["own"] = own
                    # alternates (an older copy of the app doesn't send them: keep what's saved)
                    alts = lt.clean_alternates(body["alternates"] if "alternates" in body else (old.alternates if old else {}),
                                               {b.name: len(b.slides.get(lt.DEFAULT) or []) for b in blocks})
                    have = {(p, a["name"]) for p, xs in alts.items() for a in xs}
                    clean["alt_at"] = {str(k): str(v) for k, v in (timing.get("alt_at") or {}).items()
                                       if isinstance(v, str) and (mapping.get(str(k)), v) in have}
                    if not clean["alt_at"]:
                        del clean["alt_at"]
                    # the layout used unless a service picks another (Default when unset or gone)
                    dl = str(timing.get("default_layout") or "")
                    if dl and dl != lt.DEFAULT and any(dl in b.slides for b in blocks):
                        clean["default_layout"] = dl
                    # Spanish (an older copy of the app doesn't send it: keep what's saved)
                    sp = spanish_lyrics.clean(body["spanish"] if "spanish" in body else (old.spanish if old else {}))
                    lt.save(s, lt.LyricText(old.source if old else "typed", blocks, mapping, True, clean, alts, sp))
                    note = ""
                    try:                    # lyric timing goes straight into the song's set
                        from .cli import update_song_lyrics
                        target, why = update_song_lyrics(song_folder)
                        if target is not None:
                            note = f"lyric timing written into {target.name}"
                    except Exception as e:  # saving the lyrics still counts
                        note = f"couldn't update the song set: {e}"
                    return self._send(200, {"saved": True, "note": note})
                if path == "/api/reveal":        # the Files chip: open a folder the set plays from in Finder
                    rel = str(body.get("path") or "")
                    lib = next((d for d in song_folder.parents if d.name == "Library"), None)
                    target = (lib / rel[len("Library/"):]) if rel.startswith("Library/") and lib else song_folder / rel
                    target = target.resolve()
                    base = (lib or song_folder).resolve()
                    if target != base and base not in target.parents or not target.is_dir():
                        raise ValueError(f"{rel or 'That folder'} isn't a folder in the Library.")
                    if sys.platform == "darwin":
                        subprocess.run(["open", str(target)], check=False)
                        return self._send(200, {"message": ""})
                    return self._send(200, {"message": str(target)})
                if path == "/api/made":          # a song without tracks: its tempo, key and sections
                    from . import made
                    if not made.is_made(song_folder):
                        raise ValueError("This song has its MultiTracks download; its sections come from there.")
                    old, before = made.load(song_folder), song()
                    notes = made.update(song_folder, config_for(song_folder), body.get("song") or {})
                    moves = made.section_moves(old, made.load(song_folder))
                    broken = follow_made_moves(song_folder, moves, before) if moves else []
                    if broken:
                        notes.append("These arrangements need a look after that change: " + ", ".join(broken) + ".")
                    return self._send(200, {"notes": notes, "song": song_payload(song())})
                if path == "/api/settings":
                    cur = si.load_settings(song_folder)
                    routes = {str(k): si.canon_aux(v) for k, v in (body.get("routes") or {}).items()}
                    cur["routes"] = routes
                    ref = body.get("reference") or {}
                    refs = {str(f.relative_to(song_folder)) for f in references(song_folder)}
                    marks = si.clean_marks(ref.get("marks"))
                    offset = si.reference_map({"offset": ref.get("offset"), "marks": marks}, s.bpm)[0](0.0)
                    newref = ({"file": Path(ref["file"]).as_posix(), "offset": round(offset, 4),
                                         **({"marks": [list(m) for m in marks]} if marks else {}),
                                         **({"map": [list(m) for m in si.clean_ref_map(ref.get("map"))]}
                                            if si.clean_ref_map(ref.get("map")) else {}),
                                         **({"map_auto": clean_map_auto(ref.get("map_auto"))}
                                            if clean_map_auto(ref.get("map_auto")) and si.clean_ref_map(ref.get("map")) else {}),
                                         "in_set": bool(ref.get("in_set", True)),
                                         "name": str(ref.get("name") or "Reference")[:60],
                                         "aux": si.canon_aux(ref.get("aux")),
                                         "key": ref["key"] if re.fullmatch(r"[A-G][b#]?m?", str(ref.get("key") or "")) else None}
                                        if ref.get("file") in refs else {})
                    cur.pop("reference", None)
                    if newref != ct.reference(song_folder):
                        ct.set_reference(song_folder, newref)
                    have = {x["id"]: x for x in ct.files(ct.load(song_folder))}
                    for ft in body.get("file_tracks") or []:
                        if not isinstance(ft, dict) or ft.get("id") not in have:
                            continue
                        marks = si.clean_marks(ft.get("marks"))
                        offset = si.reference_map({"offset": ft.get("offset"), "marks": marks}, s.bpm)[0](0.0)
                        m = si.clean_ref_map(ft.get("map"))
                        fields = {"offset": round(offset, 4), "marks": [list(x) for x in marks] or None,
                                  "map": [list(x) for x in m] or None,
                                  "map_auto": (clean_map_auto(ft.get("map_auto")) or None) if m else None,
                                  "in_set": bool(ft.get("in_set", True)), "aux": si.canon_aux(ft.get("aux")),
                                  "name": str(ft.get("name") or have[ft["id"]]["name"])[:60],
                                  "key": ft["key"] if re.fullmatch(r"[A-G][b#]?m?", str(ft.get("key") or "")) else ""}
                        if isinstance(ft.get("rehearsal"), str):
                            fields["rehearsal"] = ft["rehearsal"][:30]
                        ct.update(song_folder, ft["id"], fields)
                    if "mixes" in body:              # an older copy of the app doesn't send them: keep them
                        cur["mixes"], cur["default_mix"] = si.clean_mixes(body.get("mixes"), body.get("default_mix"))
                    if "rehearsal" in body:          # likewise
                        cur["rehearsal"] = rehearsal.clean_tags(body.get("rehearsal"))
                    si.save_settings(song_folder, cur)
                    return self._send(200, {"saved": True})
                if path == "/api/reference/convert":
                    msg = convert_reference(song_folder, str(body["file"]))
                    return self._send(200, {"message": msg, "song": song_payload(song())})
                if path == "/api/sections":
                    res = si.edit_sections(song_folder, body)
                    broken = fix_section_references(song_folder, res)
                    from . import made
                    try:
                        gnotes = made.render_set_guide(song_folder, config_for(song_folder))   # the Guide follows the new names
                    except (OSError, ValueError, wave.Error) as e:
                        gnotes = [f"Guide: couldn't be remade ({e})"]
                    try:
                        gnotes += made.render_set_click(song_folder, config_for(song_folder))  # and Bridgework's click
                    except (OSError, ValueError, wave.Error) as e:
                        gnotes.append(f"Click: couldn't be remade ({e})")
                    cue_guide(song())             # the cue-folder cues follow the new Guide
                    return self._send(200, {"song": song_payload(song()), "broken": broken, "guide_notes": gnotes})
                if path == "/api/click-unit":           # a download: Bridgework's click, or "" for the download's own
                    from . import made
                    unit = str(body.get("unit") or "")
                    s0 = si._read_multitracks(song_folder)
                    if unit and unit not in made.click_units(*made.song_meter(s0)):
                        raise ValueError("The click can't count that in this song's meter.")
                    cur = si.load_settings(song_folder)
                    if unit:
                        cur["click_unit"] = unit
                    else:
                        cur.pop("click_unit", None)
                    si.save_settings(song_folder, cur)
                    gnotes = made.render_set_click(song_folder, config_for(song_folder))
                    return self._send(200, {"song": song_payload(song()), "guide_notes": gnotes})
                if path == "/api/guide-count":
                    from . import made
                    cur = si.load_settings(song_folder)
                    cur["guide_full_count"] = bool(body.get("on"))
                    si.save_settings(song_folder, cur)
                    gnotes = made.render_set_guide(song_folder, config_for(song_folder))
                    cue_guide(song())
                    return self._send(200, {"song": song_payload(song()), "guide_notes": gnotes})
                if path == "/api/reference/from-set":
                    return self._send(200, {"message": use_set_mp3(song_folder), "song": song_payload(song())})
                if path == "/api/tracks/use":           # a file already in the song's folder, as a track
                    rel = Path(str(body.get("file") or "")).as_posix()
                    if rel not in {f.relative_to(song_folder).as_posix() for f in references(song_folder)}:
                        raise ValueError("That file isn't in the song's folder.")
                    if any(x.get("file") == rel for x in ct.load(song_folder)["tracks"]):
                        raise ValueError(f"{Path(rel).name} is already a track.")
                    ct.add_file(song_folder, rel, Path(rel).stem[:60], str(body.get("role") or ""))
                    return self._send(200, {"song": song_payload(song())})
                if path == "/api/tracks/role":
                    ct.set_role(song_folder, str(body.get("id") or ""), str(body.get("role") or ""))
                    return self._send(200, {"song": song_payload(song())})
                if path == "/api/tracks/delete":         # an added file goes to the Trash if Bridgework copied it in
                    gone = ct.remove(song_folder, str(body.get("id") or ""))
                    msg = ""
                    if gone and gone.get("file") and not any(x.get("file") == gone["file"] for x in ct.load(song_folder)["tracks"]):
                        try:
                            msg = delete_reference(song_folder, gone["file"])
                        except ValueError:
                            msg = f"{Path(gone['file']).name} stays in the song's folder."
                    return self._send(200, {"message": msg, "song": song_payload(song())})
                if path == "/api/set-reference":        # a Live set's reference, picked from its own tracks
                    from . import setaudio
                    rel = _safe_set(str(body.get("set") or ""))
                    track = str(body.get("track") or "").strip()
                    if not rel or not (song_folder / rel).is_file():
                        raise ValueError("That set isn't in the song's folder.")
                    if track and track not in setaudio.audio_track_names(song_folder, rel):
                        raise ValueError(f"{Path(rel).stem} has no audio track named {track}.")
                    cur = si.load_settings(song_folder)
                    picks = dict(cur.get("set_reference") or {})
                    if track:
                        picks[rel] = track
                    else:
                        picks.pop(rel, None)                 # back to finding it by name (Song, MP3, Reference)
                    if picks:
                        cur["set_reference"] = picks
                    else:
                        cur.pop("set_reference", None)
                    si.save_settings(song_folder, cur)
                    return self._send(200, {"song": song_payload(song())})
                if path == "/api/key":                  # the key corrected on the Song tab (not a song without tracks)
                    if made_mod.is_made(song_folder):
                        raise ValueError("A Bridgework song keeps its key with its sections.")
                    key = si.clean_song_key(body.get("key"))
                    if not key:
                        raise ValueError("Pick a key, e.g. Bb or F#m.")
                    cur = si.load_settings(song_folder)
                    if key == song().key_detected:
                        cur.pop("key", None)                 # back to what was read from the folder
                    else:
                        cur["key"] = key
                    si.save_settings(song_folder, cur)
                    return self._send(200, {"song": song_payload(song())})
                if path == "/api/reference/delete":
                    msg = delete_reference(song_folder, str(body["file"]))
                    return self._send(200, {"message": msg, "song": song_payload(song())})
                if path == "/api/rehearsal/plan":
                    seq = body.get("sequence")
                    if seq:
                        seq = clean_arrangements([{"name": "x", "sequence": seq}])[0]["sequence"]
                    out = rehearsal.custom_clips(song(), seq or None)
                    return self._send(200, {**out, "formats": rehearsal.formats(), "pitch": rehearsal.tool_status()["tools"]["rubberband"]})
                if path == "/api/custom":
                    files = [x for x in ct.load(song_folder)["tracks"] if x.get("file")]
                    sent = [x for x in ((body.get("custom") or {}).get("tracks") or []) if isinstance(x, dict) and not x.get("file")]
                    return self._send(200, {"custom": custom_view(ct.save(song_folder, {"tracks": files + sent}))})
                if path == "/api/names":                # the first-use names of a song made of Live projects
                    from . import setsong
                    setsong.set_names(song_folder, body.get("base"), {str(k): str(v) for k, v in (body.get("names") or {}).items()})
                    return self._send(200, {"song": song_payload(song())})
                if path == "/api/colors":               # a section name's own colour (all sections of that name)
                    from . import pro_build
                    key = pro_build.color_key(str(body.get("name") or ""))
                    c = body.get("color")
                    if not key:
                        raise ValueError("Which section?")
                    if c is not None and not (isinstance(c, str) and re.fullmatch(r"#[0-9A-Fa-f]{6}", c)):
                        raise ValueError("That isn't a colour.")
                    cur = si.load_settings(song_folder)
                    cols = {k: v for k, v in (cur.get("colors") or {}).items() if k != key}
                    if c:
                        cols[key] = c.upper()
                    if cols:
                        cur["colors"] = cols
                    else:
                        cur.pop("colors", None)
                    si.save_settings(song_folder, cur)
                    return self._send(200, {"colors": cols})
                if path == "/api/sets/pick":             # Arrangements › Add Ableton set: the Mac's file window
                    from . import tools
                    return self._send(200, tools.pick_file("set"))
                if path == "/api/sets/check":
                    from . import ableton_import
                    return self._send(200, ableton_import.check_set(song_folder, body.get("path")))
                if path == "/api/sets/add":
                    from . import ableton_import
                    r = ableton_import.add_set(song_folder, body.get("path"), str(body.get("name") or ""))
                    return self._send(200, dict(r, song=song_payload(song())))
                if path == "/api/arrangements":
                    cur = si.load_settings(song_folder)
                    cur["arrangements"] = clean_arrangements(body.get("arrangements"), song_folder.name)
                    si.save_settings(song_folder, cur)
                    cue_guide(s)                    # cues from Config/Guide for renamed parts
                    return self._send(200, {"saved": True, "arrangements": cur["arrangements"]})
                if path == "/api/arrangement/layout":
                    from . import arrange
                    seq = clean_arrangements([{"name": "x", "sequence": body.get("sequence") or []}])[0]["sequence"]
                    if locks.other(self._session()) is None:      # (only the Mac editing the song writes the cues)
                        with mutex:
                            before = s.cue_slots
                            cue_guide(s, [seq])
                            if made_mod.cue_slots_changed(song_folder, before):
                                s = song()
                    try:
                        out = arrangement_layout(s, seq)
                    except arrange.SectionNotFound as e:
                        out = {"error": str(e), "blocks": [], "cuts": 0, "beats": 0.0}
                    g = made_mod.guide_stem(s)
                    out["guide_file"] = g.file if g else None
                    return self._send(200, out)
                if path == "/api/arrangement/build":
                    from .cli import build_song
                    from . import arrange
                    if body.get("default"):         # the song as imported: straight through, named after its folder
                        a = {"name": None, "sequence": None}
                    else:
                        a = clean_arrangements([body], song_folder.name)[0]
                        if not a["sequence"]:
                            return self._send(400, {"error": "Add some sections first."})
                    template = template_for(song_folder)
                    if not template.exists():
                        return self._send(400, {"error": f"No template at {template}"})
                    cue_notes = cue_guide(s, [a["sequence"]] if a["sequence"] else [])
                    import contextlib
                    import io
                    log = io.StringIO()
                    try:
                        with contextlib.redirect_stdout(log):
                            out = build_song(song_folder, template, sequence=a["sequence"], arrangement=a["name"],
                                             show_stems=False, bpm=a.get("bpm"))
                    except arrange.SectionNotFound as e:
                        return self._send(400, {"error": str(e)})
                    return self._send(200, {"message": f"Built {out.name} in Bridgework.",
                                            "log": "".join(n + "\n" for n in cue_notes) + log.getvalue()})
                if path == "/api/build":
                    from .cli import build_song
                    template = template_for(song_folder)
                    if not template.exists():
                        return self._send(400, {"error": f"No template at {template}"})
                    if not has_lyric_timing(lt.load(s)):
                        return self._send(400, {"error": "Tap the lyric timing on the Lyrics tab first, then build."})
                    import contextlib
                    import io
                    log = io.StringIO()
                    with contextlib.redirect_stdout(log):
                        out = build_song(song_folder, template, show_stems=False)
                    return self._send(200, {"message": f"Built {out.name} in Bridgework.", "log": log.getvalue()})
                if path == "/api/export":
                    from . import pro_build
                    # the .pro mirrors the Arrangements tab: the song as imported, then each saved arrangement
                    seqs = [(a["name"], a["sequence"]) for a in (si.load_settings(song_folder).get("arrangements") or [])
                            if a.get("sequence")]
                    try:
                        out, notes = pro_build.export_song(s, song_folder.parent, seqs)
                    except OSError as e:                # no style file, a Drive file not there yet …
                        return self._send(400, {"error": str(e)})
                    msg = f"Saved {out.name} in Bridgework with arrangements: {song_folder.name}" + \
                          "".join(f", {n}" for n, _ in seqs) + " (each as 1L and 2L)."
                    if notes:
                        msg += " Skipped: " + "; ".join(notes)
                    return self._send(200, {"message": msg})
                if path == "/api/spanish/match":       # a published Spanish song laid over the English (not saved)
                    cur = _text_from_body(body.get("text") or {}, lt.load(s))
                    if body.get("pdf"):
                        found = spanish_lyrics.blocks_from_text(spanish_lyrics.pdf_text(base64.b64decode(body["pdf"])))
                    elif body.get("data"):
                        found = spanish_lyrics.blocks_from_pro(base64.b64decode(body["data"]))
                    elif body.get("pc"):              # a Planning Center arrangement's lyrics (read only)
                        a = pc.Client().get(f"/songs/{int(body['pc']['song_id'])}/arrangements/{int(body['pc']['id'])}")
                        found = spanish_lyrics.blocks_from_text(a["data"]["attributes"].get("lyrics") or "")
                    else:
                        found = spanish_lyrics.blocks_from_text(str(body.get("words") or ""))
                    if not found:
                        return self._send(400, {"error": "No words found in that."})
                    if body.get("meaning") and not body.get("back"):     # the page back-translates these, then asks again
                        lines = []
                        for b, _o in found:
                            lines += [l.strip() for l in b.lines if l.strip() and l.strip() not in lines]
                        return self._send(200, {"need": lines})
                    back = {str(k): str(v) for k, v in (body.get("back") or {}).items()} or None
                    m = spanish_lyrics.match_published(cur, found, back)
                    return self._send(200, dict(m, spanish=spanish_lyrics.apply_match(
                        cur, m, "Published: " + (str(body.get("name") or "pasted")), bool(body.get("keep", True)))))
                if path == "/api/spanish/pc":          # Planning Center songs to take Spanish from (read only)
                    return self._send(200, pc_arrangements(s, str(body.get("q") or "").strip() or None))
                if path == "/api/spanish/translate":   # the slides with no Spanish, on this Mac's model (tools' job)
                    from . import tools
                    return self._send(200, tools.translate_start({"lines": body.get("lines") or [], "known": body.get("known") or {},
                                                                  "path": str(song_folder), "direction": body.get("direction") or ""}))
                if path == "/api/spanish/progress":
                    from . import tools
                    return self._send(200, tools.translate_progress({}))
                if path == "/api/spanish/review":      # a sheet beside the song for a Spanish speaker to check
                    cur = _text_from_body(body.get("text") or {}, lt.load(s))
                    out = song_folder / si.OUTPUT_FOLDER / f"{s.title} Español review.csv"
                    out.parent.mkdir(parents=True, exist_ok=True)
                    out.write_text(spanish_lyrics.review_csv(cur), encoding="utf-8")
                    if sys.platform == "darwin":
                        subprocess.run(["open", "-R", str(out)], check=False)
                    return self._send(200, {"wrote": str(out), "name": out.name})
                if path == "/api/spanish/checked":     # the sheet read back (not saved)
                    cur = _text_from_body(body.get("text") or {}, lt.load(s))
                    sp, changed, checked = spanish_lyrics.read_review(cur, str(body.get("csv") or ""), str(body.get("by") or "").strip(), s.title)
                    return self._send(200, {"spanish": sp, "changed": changed, "checked": checked})
                if path == "/api/import/pro":
                    from .propresenter import parse_presentation
                    pres = parse_presentation(base64.b64decode(body["data"]))
                    blocks = lt.from_presentation(pres)
                    if not blocks:
                        return self._send(400, {"error": "No lyrics found in that ProPresenter file."})
                    lt.save(s, lt.import_blocks(s, blocks, f"ProPresenter: {body.get('name', pres.name)}", True))
                    return self._send(200, song_payload(s))
                if path == "/api/import/link":     # a finished set's lyrics MIDI track + a .pro, picked by hand
                    from . import song_lyrics as sl, existing_lyrics
                    from .propresenter import read_presentation
                    v = sl.link_version(s, str(body["set"]), str(body["track"]), str(body["pro"]),
                                        str(body.get("arrangement") or ""))
                    pres = read_presentation(song_folder / v.pro)
                    lt.save(s, existing_lyrics.text_from_version(s, v, pres, v.source))
                    out = song_payload(s)
                    out["note"] = f"Linked {body['track']} to {v.pro} ({v.score:.0%} of the cues line up with the sections)."
                    return self._send(200, out)
                if path == "/api/import/text":
                    blocks = lt.parse_lyrics(str(body["text"]))
                    if not blocks:
                        return self._send(400, {"error": "No lyrics found in that text."})
                    text = lt.import_blocks(s, blocks, ("Pasted from the clipboard" if body.get("name") == "clipboard" else f"Text file: {body.get('name', 'pasted')}"), True)
                    lt.save(s, text)
                    out = song_payload(s)
                    out["note"] = lt.link_report(s, text)
                    return self._send(200, out)
                if path == "/api/pc/import":
                    client = pc.Client()
                    a = client.get(f"/songs/{int(body['song_id'])}/arrangements/{int(body['id'])}")["data"]["attributes"]
                    text = lt.import_text(s, a.get("lyrics") or "",
                                          f"Planning Center: {body.get('song', '')} / {a.get('name', '')}", True)
                    lt.save(s, text)
                    return self._send(200, song_payload(s))
            except (pc.NotSignedIn, ConnectionError) as e:
                return self._send(400, {"error": str(e)})
            except (KeyError, ValueError, IndexError, TypeError) as e:
                return self._send(400, {"error": str(e)})
            self._send(404, {"error": "not found"})

    return Handler


def serve(song_folder: Path, port: int = 8765, open_browser: bool = True) -> None:
    song_folder = Path(song_folder)
    if not si.is_song(song_folder):
        raise SystemExit(f"{song_folder} isn't a song folder (no MultiTrack.als, and no set beside a MultiTracks folder)")
    server = ThreadingHTTPServer(("127.0.0.1", port), make_handler(song_folder))
    url = f"http://127.0.0.1:{server.server_address[1]}/"
    print(f"Song editor · Lyrics: {url}  (Ctrl-C to stop)")
    if open_browser:
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


def page(song_folder: Path) -> str:
    """The editor's page, with this Mac's theme and the church's section colours."""
    from .app import load_config
    from .pro_build import section_colors
    cfg = paths.read_settings(paths.config_for_song(song_folder).parent)
    return (PAGE.replace("__GC__", json.dumps(section_colors(cfg)))
            .replace("__THEME__", themes.css(load_config().get("theme"), "editor")))


PAGE = r"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>Bridgework · Lyrics</title>
<style>
*{box-sizing:border-box}.embed .crumb{display:none}.embed main{padding-top:10px}.embed header{top:-10px;padding:10px 0 0;margin-bottom:14px;border-bottom:1px solid var(--line);flex-wrap:wrap}.embed .band{top:43px}.embed .rrow.rhead{top:43px}.embed header .tabs{margin:0;border-bottom:0;align-self:flex-end}.embed header .tabs span{padding:10px 12px 12px}.howto{margin:4px 0 14px}.howto summary{cursor:pointer;color:var(--dim);font-size:12px;width:max-content}.howto summary:hover{color:var(--text)}.howto .hint{margin:8px 0 4px}body{margin:0;font:14px/1.4 -apple-system,BlinkMacSystemFont,"Helvetica Neue",sans-serif;background:var(--bg);color:var(--text);display:flex;height:100vh}
main{flex:1;overflow:auto;padding:20px 28px 60px;max-width:1500px;margin:0 auto}
.crumb{font-size:11px;letter-spacing:.1em;text-transform:uppercase;color:var(--dim)}
.tabs{display:flex;gap:4px;margin:4px 0 14px;border-bottom:1px solid var(--line)}
.tabs span{padding:8px 12px;color:var(--dim);font-size:13px;border-bottom:2px solid transparent;cursor:pointer}.tabs span:hover{color:var(--text)}
.tabs span.on{color:var(--text);border-bottom-color:var(--accent)}
.tabs span{display:inline-flex;align-items:center;gap:7px}
.tmark{display:inline-grid;place-items:center;width:15px;height:15px;border-radius:50%;font-style:normal;font-size:10px;font-weight:800;line-height:1;flex:none}
.tmark.ok{background:var(--green-strong);color:var(--green-lt)}.tmark.ok::before{content:"✓"}
.tmark.miss{background:transparent;border:1.5px solid var(--attn);color:var(--attn)}.tmark.miss::before{content:"!"}
.tmark.opt{border:1.5px solid var(--n32);opacity:.8}.tabs span.on .tmark.opt{border-color:var(--n46)}
.menu{position:relative}.menu.barmenu{position:fixed;top:0;z-index:50}.menu.barmenu .items{top:4px}.menu .items{display:none;position:absolute;right:0;top:calc(100% + 6px);background:var(--pop);border:1px solid var(--line);border-radius:10px;padding:5px;z-index:5;min-width:260px;box-shadow:0 10px 30px rgba(0,0,0,.4)}
.menu .items.rules{min-width:380px;padding:10px}.menu .items.rules .rule{display:flex;gap:8px;align-items:center;padding:5px 2px;white-space:normal}.tile{user-select:none}.warn2{display:flex;gap:10px;align-items:center;margin:8px 0;padding:8px 12px;border:1px solid var(--attn-line);background:var(--attn-bg);border-radius:8px;color:var(--attn-soft)}.selbar{display:inline-flex;gap:6px;align-items:center}.secplay2.going{background:var(--accent);color:#fff}.menu.open .items{display:block}.menu .items button{display:block;width:100%;text-align:left;border:0;background:none;padding:8px 10px;border-radius:7px}
.menu .items button:hover{background:var(--n22)}
.pcpanel{background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:12px 14px;margin-bottom:16px}
.pcpanel .arr{display:flex;align-items:center;gap:12px;padding:8px 0;border-top:1px solid var(--line)}
.pcpanel .cliptext{width:100%;box-sizing:border-box;background:var(--bg);color:var(--text);border:1px solid var(--line);border-radius:8px;padding:10px;font:13px/1.5 ui-monospace,Menlo,monospace;resize:vertical}
.pcpanel .arr:first-of-type{border-top:0}.pcpanel .arr div{flex:1}.pcpanel small{color:var(--dim)}
header{display:flex;align-items:center;gap:12px;margin-bottom:6px;position:sticky;top:-20px;background:var(--bg);padding:14px 0 10px;z-index:10}
header h2{margin:0;font-size:22px;flex:1}
button{background:var(--panel);color:var(--text);border:1px solid var(--line);border-radius:8px;padding:6px 12px;font:inherit;cursor:pointer}
button:hover{border-color:var(--dim)}button.primary{background:var(--accent);color:var(--accent-ink);border-color:var(--accent);font-weight:600}
.seg{display:flex}.seg button{border-radius:0}.seg button:first-child{border-radius:8px 0 0 8px}.seg button:last-child{border-radius:0 8px 8px 0;border-left:0}
.seg button.on{background:var(--n25);border-color:var(--n32)}
.status{color:var(--dim);font-size:12px}.hint{color:var(--dim);font-size:12px;margin:0 0 18px}
kbd{font:11px ui-monospace,Menlo,monospace;background:var(--panel2);border:1px solid var(--line);border-radius:4px;padding:1px 5px;color:var(--text)}
.section{background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:12px 14px 14px;margin-bottom:12px}
.section.blank{opacity:.72}
.shead{display:flex;align-items:center;gap:10px;margin-bottom:10px}
.section.group{transition:padding .3s cubic-bezier(.4,0,.2,1)}.section.group.collapsed{padding-bottom:12px}
.section.group .shead{transition:margin .3s cubic-bezier(.4,0,.2,1)}.section.group.collapsed .shead{margin-bottom:0;cursor:pointer}
.shead .hx{display:contents}.section.collapsed .shead .hx{display:none}
.shead .chev{flex:none;width:30px;height:30px;padding:0;display:inline-flex;align-items:center;justify-content:center;background:rgb(var(--accent-rgb)/.14);border:1px solid var(--accent);color:var(--accent);border-radius:8px}
.shead .chev .cv{font-size:16px;line-height:1;transition:transform .3s cubic-bezier(.4,0,.2,1)}.shead .chev:hover{background:var(--accent);border-color:var(--accent);color:var(--accent-ink)}
.section.group:not(.collapsed) .shead .chev .cv{transform:rotate(90deg)}
.shead .mini{display:none;flex:1;min-width:0;align-items:center;gap:8px}.section.collapsed .shead .mini{display:flex}
.lyown,.lyfollow,.lywarn{font-size:12px;font-weight:600;padding:2px 8px;border-radius:10px;white-space:nowrap}.lyown{background:var(--green-bg2);color:var(--green2)}.lyfollow{color:var(--dim);font-weight:500}.lywarn{background:var(--attn-bg2);color:var(--attn-lt)}
.layoutbar{gap:6px}.layoutbar .menu{position:relative}.layoutbar .menu .items{right:0;left:auto}.verhint{color:var(--dim);font-size:12px;margin:0 0 8px}.secbar{display:flex;gap:8px;justify-content:flex-end;margin:4px 0 10px}.menu .items button:disabled{opacity:.45;cursor:default}
.shead .mini .smap{height:30px;min-width:240px}.shead .mini .smap .sm{top:4px}.shead .mini .smap button.sm.on{font-size:11px;flex-direction:row;align-items:center;gap:6px}.shead .mini .smap button.sm.on .mono{font-size:10px}
.sbody{display:grid;grid-template-rows:1fr;transition:grid-template-rows .3s cubic-bezier(.4,0,.2,1),opacity .3s cubic-bezier(.4,0,.2,1)}.sinner{min-height:0;overflow:hidden}
.section.collapsed .sbody{grid-template-rows:0fr;opacity:0;pointer-events:none}.section.ready .sinner{overflow:visible}
@media (prefers-reduced-motion:reduce){.sbody,.section.group,.section.group .shead,.shead .chev{transition:none}}
.altstrip{display:flex;flex-direction:column;gap:8px;margin:-2px 0 12px}.altstrip>.mixchips{flex:none}button.mixchip.altchip{color:#fff}
.pair.wide{grid-template-columns:minmax(0,1fr) minmax(400px,56%)}
.altbtns{display:flex;gap:6px}.altbtns .sbtn{height:30px;padding:0 12px;font-size:12.5px}.althint{margin-left:12px}
.altrows{display:flex;flex-direction:column;gap:6px}.alttag{font-size:11px;padding:2px 8px;border-radius:10px;background:var(--n17);color:var(--dim);white-space:nowrap}.alttag:empty{display:none}
.alttag.ch{background:var(--attn-bg2);color:var(--attn-lt)}.altrow.changed{border-color:var(--attn-line2)}
.altrow{display:flex;align-items:center;gap:10px;padding:6px 10px;border:1px solid var(--line);border-radius:7px;background:var(--bg)}
.altrow .txt{flex:1;min-width:0}.altrow.out{border-style:dashed;color:var(--dim)}.altrow.out s{flex:1}.altrow.picked{border-color:var(--violet-strong)}
.mono{font-family:ui-monospace,Menlo,monospace}.lbl.caps{text-transform:uppercase;letter-spacing:.04em;font-size:11px}
.dot{width:10px;height:10px;border-radius:50%;flex:none}
.shead b{font-size:14px}.shead small{color:var(--dim)}
.shead select{background:var(--bg);color:var(--text);border:1px solid var(--line);border-radius:7px;padding:4px 6px;font:inherit;max-width:220px}
.repeat{color:var(--dim);font-size:12px;margin-left:4px}
.tiles{display:flex;flex-wrap:wrap;gap:10px}
.tile{position:relative;width:170px;aspect-ratio:16/9;background:var(--n04);border:1px solid var(--line);border-radius:10px;display:flex;align-items:center;justify-content:center;padding:18px 10px 10px}

.tile .n{position:absolute;top:5px;left:8px;font-size:10px;color:var(--dim);font-variant-numeric:tabular-nums}
.tile .x{position:absolute;top:3px;right:5px;border:0;background:none;color:var(--dim);padding:0 4px;font-size:13px;display:none}
.tile:hover .x{display:block}.tile .x:hover{color:var(--text)}

.add{width:60px;aspect-ratio:auto;align-self:stretch;min-height:60px;border:1px dashed var(--line);border-radius:10px;background:none;color:var(--dim);font-size:20px}
.add:hover{color:var(--text);border-color:var(--dim)}
.empty{color:var(--dim);padding:40px 0}
.chips{display:flex;gap:8px;margin-bottom:14px}.tlist{display:flex;flex-direction:column;padding:4px 14px 10px}.trow{display:grid;grid-template-columns:120px minmax(0,1.2fr) minmax(0,1.6fr) auto auto auto;gap:12px;align-items:center;padding:10px 0;border-bottom:1px solid var(--line)}.trow:last-child{border-bottom:0}.trow.open{background:rgb(var(--attn-rgb)/.07)}.titem{border:1px solid var(--accent);border-radius:10px;margin:6px 0;overflow:hidden}.titem>.trow{padding:10px 12px;border-bottom:1px solid rgb(var(--attn-rgb)/.35)}.lineup{background:rgb(var(--attn-rgb)/.03)}.lineup>.card{background:transparent;border:0;border-radius:0;margin:0;box-shadow:none}.lineup>.card+.card{border-top:1px solid var(--line)}.lineup>.card>.cardhead{background:transparent}.tname{display:flex;flex-direction:column;gap:2px;min-width:0}.tname b,.tname span{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.tstat{font-size:12px}.rolechip{font-size:12px;font-weight:600;padding:3px 10px;border-radius:999px;justify-self:start;background:var(--tint1);color:var(--blue3)}.rolechip.reference{background:var(--accent);color:var(--n12)}.rolechip.instrument{background:var(--green-bg2);color:var(--green2)}.srcbox{display:flex;flex-direction:column;gap:6px;padding:12px 16px 14px}.dgrid{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:16px;padding:12px 16px 16px}.dfield{display:flex;flex-direction:column;gap:6px;min-width:0}.dnote{color:var(--dim);font-size:12px;line-height:1.4}.dro{display:flex;align-items:center;gap:8px;min-height:36px;padding:0 10px;border:1px dashed var(--line);border-radius:8px}.dro.edit{border-style:solid;padding:0 6px}.dro.edit input.txt{width:80px}.lock{color:var(--dim);display:inline-flex}.chipinfo{background:var(--panel);border:1px solid var(--line);border-radius:9px;padding:7px 12px;display:flex;gap:8px;font-size:13px}.chipinfo span{color:var(--dim)}.chipinfo b{font-family:ui-monospace,Menlo,monospace}.chipinfo.chiplink{cursor:pointer}.chipinfo.chiplink:hover,.chipinfo.chiplink:focus-visible{border-color:var(--accent)}
.card{background:var(--panel);border:1px solid var(--line);border-radius:14px;margin-bottom:16px}
.cardhead{display:flex;align-items:baseline;gap:12px;padding:12px 14px;border-bottom:1px solid var(--line)}.card.folded>.cardhead{border-bottom:0}.cardhead .foldbtn{align-self:center;white-space:nowrap}.cardhead.subhead{border-top:1px solid var(--line)}.cardhead.subhead h3{font-size:13px}.cardhead h3{margin:0;font-size:15px;letter-spacing:0;text-transform:none;color:var(--text)}
.madecard{padding-bottom:12px}.madecard>*:not(.cardhead){margin-left:14px;margin-right:14px}.madecard>.mgrid{margin-top:12px}.madecard .mgrid{display:flex;flex-wrap:wrap;gap:14px;align-items:center}.madecard .mrow{display:flex;align-items:center;gap:8px;margin:3px 0}
.madecard .mrow .txt{width:220px;flex:none}.madecard .txt.mbars,.madecard .mrow .txt.mbars{width:70px;flex:none}.madecard .lbl.caps{text-transform:uppercase;letter-spacing:.04em;font-size:11px}
.routing{display:flex;flex-direction:column}.rrow{display:grid;grid-template-columns:190px 190px 44px 150px minmax(0,1fr);gap:12px;align-items:center;padding:6px 14px;border-top:1px solid var(--line)}
.rrow.rhead{border-top:0;background:var(--panel2);color:var(--dim);font-size:12px}
.routing.withmix .rrow{grid-template-columns:190px 190px 44px 150px 150px minmax(0,1fr)}.rrow.mixoff .sname,.rrow.mixoff .wavebox{opacity:.4}
.cardhead.mixhead{gap:14px;flex-wrap:wrap;align-items:center}.mixhead h3{margin-right:10px}
.mixchips{display:flex;align-items:center;gap:6px;flex-wrap:wrap;flex:1;min-width:0}.mixsep{width:1px;height:20px;background:var(--line);margin:0 4px}
button.mixchip{white-space:nowrap;flex:none;width:auto;height:30px;min-width:0;font-size:12.5px;padding:0 12px;border-radius:7px;border:1px solid var(--blue-line2);background:var(--blue-strong);color:var(--blue-hi);font-weight:600;transition:box-shadow .12s,filter .12s}
button.mixchip:hover{filter:brightness(1.12)}button.mixchip.def{border-color:var(--green-line2);background:var(--green-bg3);color:var(--green-lt)}
button.mixchip.cur{box-shadow:0 0 0 2px var(--bg),0 0 0 4px #fff}
button.mixchip.none{border:1px solid var(--line);background:transparent;color:var(--dim);font-weight:500}button.mixchip.none.cur{color:var(--text)}
button.mixchip.newmix{border:1px dashed var(--n46);background:transparent;color:var(--text);font-weight:500}button.mixchip.newmix:hover{border-color:var(--text);filter:none}
.mixacts{display:flex;align-items:center;gap:6px;margin-left:auto}
button.mixbtn{height:30px;padding:0 12px;font-size:12.5px;border-radius:7px;white-space:nowrap}button.mixbtn.more{width:34px;padding:0;font-size:16px;line-height:1}
button.mixbtn:disabled{opacity:.4;cursor:default}button.mixbtn.isdef{background:var(--green-bg3);border-color:var(--green-line2);color:var(--green-lt)}
.mixacts .menu .items{min-width:210px}.mixacts .menu .items button.danger{color:var(--red)}
.rpcell{display:inline-flex;align-items:center;gap:3px}.rptag{min-width:104px;white-space:nowrap}.rptag.on{background:var(--violet-bg2);border-color:var(--violet)}button.rpmore{padding:5px 7px;color:var(--dim)}
.rpmenu .items.rpitems{min-width:150px}.rpmenu.open .items{display:flex;flex-direction:column}.rpitems button{text-align:left;border-color:transparent;background:transparent}.rpitems button.on{background:var(--violet-bg2)}
.exportmenu .items{min-width:250px}.menu .items button small{display:block;font-size:11px;color:var(--dim);white-space:normal}.menu .items button[disabled]{opacity:.5;cursor:default}
.prog{display:flex;flex-direction:column;gap:6px}.progtop{display:flex;gap:10px;font-size:13px;align-items:baseline}.progtop b{font-family:ui-monospace,Menlo,monospace;color:var(--accent)}.progtrack{height:10px;border-radius:6px;background:var(--bg);border:1px solid var(--line);overflow:hidden}.progfill{height:100%;width:0;border-radius:6px;background:linear-gradient(90deg,var(--accent-dim),var(--accent));transition:width .35s ease}.runlog{display:flex;flex-direction:column;gap:4px;font-size:12px;color:var(--dim);max-height:220px;overflow:auto;word-break:break-word}.runlog:empty{display:none}
.rhover{position:fixed;inset:0;z-index:40;background:rgba(0,0,0,.6);display:flex;align-items:center;justify-content:center;padding:16px}.rhbox{width:640px;max-width:100%;max-height:100%;overflow:auto;background:var(--pop);border:1px solid var(--line);border-radius:14px;padding:16px 18px;display:flex;flex-direction:column;gap:12px}.rhbox h3{margin:0}
.rhrow{display:grid;grid-template-columns:120px minmax(0,1fr);gap:10px;align-items:center}.rhrow.top{align-items:start}.rhchips{display:flex;flex-wrap:wrap;gap:6px}.rhchip.on{background:var(--blue-strong);border-color:var(--blue-line2);color:var(--blue-hi)}.rhparts{display:flex;flex-direction:column;gap:6px}.rhpart{display:grid;grid-template-columns:110px minmax(0,1fr);gap:8px;align-items:center}.rhdone{border:1px solid var(--green-bg3);border-radius:8px;padding:8px 12px}.rhpath{word-break:break-all;user-select:all}
.mixcell{display:inline-flex;align-items:center;gap:6px}.mixon{min-width:42px}.mixon.on{background:var(--green-bg3);border-color:var(--green-bg3)}.mixdb{width:64px}.mixh{color:var(--text)}.rrow.soloed{background:var(--n17)}.sname{font-weight:500}
.lbl.warn{color:var(--attn2)}select.aux{background:var(--bg);color:var(--text);border:1px solid var(--line);border-radius:7px;padding:5px 6px;font:inherit;font-size:13px;width:100%}select.aux.off{color:var(--dim);border-style:dashed}
button.solo{width:40px;height:32px;padding:0}button.solo.on,button.solo-ref.on{background:var(--accent);color:var(--accent-ink);border-color:var(--accent)}button.solo-ref{min-width:116px}button.solo.loading,button.solo-ref.loading{opacity:.65;cursor:progress}
.wavebox{position:relative;height:36px;background:var(--bg);border-radius:5px;overflow:hidden}.wave{width:100%;height:36px;display:block}
.playhead{position:absolute;top:0;bottom:0;width:2px;background:#fff;left:0;pointer-events:none}
.timeline{position:relative;height:18px}.tsecb{position:absolute;top:0;height:18px;border-radius:3px;font-size:10px;font-weight:600;color:#fff;padding:2px 4px;overflow:hidden;white-space:nowrap;box-sizing:border-box;border-right:1px solid var(--panel2)}
.tlwrap{position:relative}.tlwrap .timeline{cursor:pointer}.tltime{position:absolute;right:0;top:20px}
.rrow.rhead{position:sticky;top:44px;z-index:3;height:44px}.wavebox{cursor:pointer}
.mapcard .maprows{padding:8px 14px 12px;display:flex;flex-direction:column;gap:3px}.maprow{display:flex;align-items:center;gap:8px;padding:3px 6px;border-radius:6px;cursor:pointer;flex-wrap:wrap}
.maprow:hover{background:var(--n15)}.maprow.viewing{background:var(--accent-bg)}.maprow b{min-width:110px}.maprow .swatch{width:10px;height:18px;border-radius:3px}
.mapstate{font-size:12px;color:var(--dim)}.mapstate.warn{color:var(--attn-soft)}.maprow button.mini{padding:2px 7px;font-size:12px}.notice.warn{border-color:var(--attn-line2)}
.refbody{display:flex;flex-wrap:wrap;gap:18px;padding:12px 14px}.refleft{flex:999 1 560px;min-width:0;display:flex;flex-direction:column;gap:10px}
.refright{flex:0 0 330px;display:grid;grid-template-columns:90px 1fr;gap:8px 10px;align-items:center;align-content:start}
.rsec.viewing{box-shadow:inset 0 0 0 2px #fff}.rsec.movable{cursor:grab}.rsec.moving{opacity:.55;cursor:grabbing}.rsins{position:absolute;top:0;bottom:0;width:4px;margin-left:-2px;background:#fff;border-radius:2px;z-index:6;pointer-events:none;box-shadow:0 0 0 1px rgba(0,0,0,.5)}.rsins.same{opacity:.35}.secwrap{padding:12px 14px 4px}.rsedge{position:absolute;top:0;bottom:0;right:0;width:9px;cursor:ew-resize;z-index:3}.rsedge::after{content:"";position:absolute;top:22%;bottom:22%;left:4px;width:2px;border-radius:2px;background:rgba(255,255,255,.55);opacity:0}.rsec:hover .rsedge::after,.rsec.dragging .rsedge::after{opacity:1}.rsec.dragging{box-shadow:inset 0 0 0 2px #fff}.secstrip2{position:relative;display:flex;height:70px;border-radius:8px;overflow:hidden;background:var(--n14)}.rsec{position:relative;min-width:0;box-sizing:border-box;padding:8px 8px;display:flex;flex-direction:column;justify-content:space-between;font-size:12px;font-weight:600;color:#fff;cursor:pointer;user-select:none;border:2px solid transparent;border-right:1px solid rgba(0,0,0,.45);overflow:hidden;white-space:nowrap}.rsec.ci{background:var(--n25);cursor:default}.rsec small{font-weight:400;opacity:.8}.rsec.sel{border-color:#fff}.rsec span{overflow:hidden;text-overflow:ellipsis;padding-right:22px}button.secplay{position:absolute;top:4px;right:4px;width:22px;height:22px;padding:0;font-size:10px;line-height:1;border-radius:50%;background:rgba(0,0,0,.35);color:#fff;border:0}button.secplay.on{background:var(--accent);color:var(--accent-ink)}button.secplay.loading{opacity:.65;cursor:progress}.secedit{margin:6px 14px 12px}.sheetsw{border:0;padding:0;cursor:pointer}.colorpop{position:absolute;z-index:60;background:var(--n12);border:1px solid var(--n25);border-radius:10px;padding:10px;display:flex;flex-direction:column;gap:8px;box-shadow:0 8px 24px rgba(0,0,0,.5)}.colorgrid{display:grid;grid-template-columns:repeat(7,26px);gap:6px}.colorsw{width:26px;height:26px;border-radius:6px;border:2px solid transparent;padding:0}.colorsw.on{border-color:#fff}.colorpop input[type=color]{width:36px;height:26px;padding:0;border:1px solid var(--n25);background:none}.pickbtn.on{background:var(--accent);border-color:var(--accent);color:var(--n12);font-weight:600}
#busy{position:fixed;inset:0 0 auto 0;z-index:80;pointer-events:none;opacity:0;transition:opacity .15s}#busy.on{opacity:1}
.busybar{height:3px;background:linear-gradient(90deg,transparent,var(--accent),transparent);background-size:40% 100%;background-repeat:no-repeat;animation:busyslide 1.1s linear infinite}
.busypill{position:fixed;top:10px;left:50%;transform:translateX(-50%);display:flex;align-items:center;gap:10px;padding:8px 16px;border-radius:999px;background:var(--n14);border:1px solid var(--accent);color:var(--text);font-size:14px;box-shadow:0 6px 20px rgba(0,0,0,.45);max-width:80vw}
.busyspin{width:14px;height:14px;border-radius:50%;border:2px solid rgb(var(--attn-rgb)/.3);border-top-color:var(--accent);animation:busyspin .8s linear infinite;flex:none}
@keyframes busyslide{from{background-position:-40% 0}to{background-position:140% 0}}@keyframes busyspin{to{transform:rotate(360deg)}}
@media (prefers-reduced-motion:reduce){.busybar{animation:none;background:var(--accent);opacity:.6}.busyspin{animation:none;border-top-color:rgb(var(--attn-rgb)/.3);background:var(--accent)}}
.songwave{position:relative;height:52px;margin-top:6px;border-radius:8px;overflow:hidden;background:var(--n10);cursor:pointer}.songwave canvas{position:absolute;inset:0;width:100%;height:100%}.waveline{position:absolute;top:0;bottom:0;width:1px;background:rgba(255,255,255,.18);pointer-events:none}.wavesel{position:absolute;top:0;bottom:0;background:rgba(255,255,255,.07);box-shadow:inset 0 2px 0 rgba(255,255,255,.5);pointer-events:none}.wavepick{position:absolute;top:4px;left:4px;z-index:4;font-size:11px;padding:2px 8px;border-radius:6px;background:rgba(20,21,25,.8);border:1px solid var(--n25);color:var(--soft)}.wavelist{gap:2px;max-height:320px;overflow:auto}.wavelist button{text-align:left;background:transparent;border:0;padding:6px 10px;border-radius:6px;font-size:13px}.wavelist button:hover{background:var(--n17)}.wavelist button.on{color:var(--accent)}.playnote{font-size:12px;color:var(--dim);padding:3px 9px;border:1px solid var(--n25);border-radius:999px;white-space:nowrap}.playnote.warn{color:var(--n12);background:var(--attn);border-color:var(--attn)}.fitbox{padding:12px 14px;display:flex;flex-direction:column;gap:10px}.sheet{margin:10px 14px 14px;border:1px solid var(--line);border-radius:10px;overflow:hidden}.sheetrow{display:grid;gap:8px;align-items:center;padding:4px 10px;border-bottom:1px solid var(--n15)}.sheetrow.sel{background:var(--n15)}.sheetrow.draft{background:var(--green-bg0)}.sheethead{background:var(--n10);font-size:11px;letter-spacing:.06em;color:var(--dim);padding:7px 10px}.sheetsw{width:8px;height:24px;border-radius:3px}.sheetname{display:flex;align-items:center;gap:8px;min-width:0}.sheetin{width:100%;box-sizing:border-box;background:transparent;border:1px solid transparent;font-size:14px;padding:6px 8px;min-height:34px}.sheetin:hover{border-color:var(--n20)}.sheetin:focus{border-color:var(--accent);background:var(--n14);outline:none}.sheetin:disabled{opacity:.6}.sheetchip{font-size:12px;padding:2px 8px;border-radius:999px;white-space:nowrap;background:var(--n17);border:1px solid var(--n25);color:var(--soft)}.sheetchip.own{color:var(--attn2);border-color:var(--attn-line2)}.sheettog{font-size:12px;padding:4px 8px;white-space:nowrap;color:var(--dim);background:transparent;border:1px solid var(--n25)}.sheettog.on{color:var(--n12);background:var(--green);border-color:var(--green)}.sheetacts{display:flex;gap:2px;justify-content:flex-end}.sheetacts .ib{min-width:32px;min-height:32px;padding:0 6px;background:transparent;border:1px solid transparent;color:var(--soft)}.sheetacts .ib:hover{background:var(--n17);border-color:var(--n20)}.sheetfoot{display:flex;gap:10px;align-items:center;flex-wrap:wrap;padding:8px 10px;background:var(--n10)}.sheetkeys kbd{font:inherit;font-size:11px;padding:1px 5px;border:1px solid var(--n25);border-bottom-width:2px;border-radius:4px;background:var(--n17);color:var(--soft)}.playbar{margin:0 0 4px}button.barstep{padding:3px 8px}.seclane{position:relative;overflow:hidden;cursor:pointer}.seclbl{position:absolute;top:0;bottom:0;box-sizing:border-box;padding:9px 6px;font-size:11px;font-weight:600;color:#fff;border-right:1px solid rgba(0,0,0,.55);overflow:hidden;white-space:nowrap;text-overflow:ellipsis;pointer-events:none}.seclbl small{opacity:.7;font-weight:400}.notice.stretch{margin-top:6px}.lanes{display:grid;grid-template-columns:70px minmax(0,1fr);gap:6px 10px;align-items:center}.lane{height:36px}
.refcard.drop{border-color:var(--accent);background:var(--accent-bg0)}button.addref{border-style:dashed}
input.txt{background:var(--bg);color:var(--text);border:1px solid var(--line);border-radius:7px;padding:5px 7px;font:inherit;font-size:13px;width:100%}
.refleft button.del{color:var(--dim)}.refleft button.del:hover{color:var(--red);border-color:var(--red)}button:disabled{opacity:.45;cursor:default}.row.nowrap{flex-wrap:nowrap;white-space:nowrap}.seg.small button{padding:3px 9px;font-size:12px}.refleft select.aux{width:auto;max-width:420px}.rrow.refrow{background:var(--accent-bg0)}
.chips{align-items:center;flex-wrap:wrap}.chipinfo.warn b{color:var(--attn2)}.buildline{font-size:13px;max-width:560px}.buildline summary{cursor:pointer;color:var(--text)}
.buildline summary.warn{color:var(--attn2)}.buildline summary.nolog{list-style:none;cursor:default}.buildline .buildlog{margin:6px 0 0;max-height:300px}.row{display:flex;gap:8px;align-items:center;flex-wrap:wrap}
.buildlog{margin:0 14px 14px;color:var(--dim);font-size:12px;white-space:pre-wrap;max-height:240px;overflow:auto}.buildlog:empty{display:none}
.tapbar{display:flex;align-items:center;gap:10px;background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:10px 12px}
.tapbar .pos{font:600 22px/1 ui-monospace,Menlo,monospace;min-width:90px;color:var(--accent)}
.lbl{color:var(--dim);font-size:12px}.num{width:80px;background:var(--bg);color:var(--text);border:1px solid var(--line);border-radius:6px;padding:5px 7px;font:inherit}.stems{display:flex;flex-wrap:wrap;gap:6px 14px;margin-bottom:12px}
.stems label{display:flex;gap:5px;align-items:center;font-size:13px;color:var(--dim)}.stems label.ref{color:var(--accent);font-weight:600}
.recall{color:var(--red);font-weight:600}.recall.on{background:var(--red-strong);border-color:var(--red-strong);color:#fff}.recbtn{color:var(--red)}
.none{color:var(--dim);font-size:12px;padding:2px 0}
.pair{display:grid;grid-template-columns:minmax(0,1fr) 400px;gap:18px;align-items:start}
.group.unused{opacity:.75}.shead .gname{background:transparent;border:0;color:var(--accent);font-family:inherit;font-weight:600;font-size:12px;letter-spacing:.1em;padding:2px 0;min-width:0;flex:none;box-sizing:content-box}
.shead .del{margin-left:auto;padding:3px 9px;font-size:12px;color:var(--dim)}
.strip{display:flex;flex-wrap:wrap;gap:8px;margin-bottom:8px}
.chip{background:var(--panel);border:1px solid var(--line);border-left-width:4px;border-radius:10px;padding:7px 9px;min-width:118px}
.chip.blank{opacity:.7}.chip .cn{font-weight:600;font-size:13px}
.chip .cb{color:var(--dim);font-size:11px;margin:1px 0 5px}.chip select{width:100%;font-size:12px;padding:2px 4px;background:var(--bg);color:var(--text);border:1px solid var(--line);border-radius:6px}
.tile .txt{white-space:pre-wrap;text-align:center;color:#fff;font-weight:600;font-size:12.5px;line-height:1.35;overflow:hidden;max-height:100%}
.tile{cursor:pointer}.tile.editing{border-color:var(--blue2);box-shadow:0 0 0 2px rgb(var(--blue-rgb)/.35)}.tile.sel{border-color:var(--blue2);box-shadow:0 0 0 2px rgb(var(--blue-rgb)/.35)}
.rows{background:var(--bg);border:1px solid var(--line);border-radius:10px;padding:6px 0}
.rows .bh{display:flex;align-items:center;gap:8px;padding:10px 14px 4px;font-size:11px;letter-spacing:.1em;color:var(--accent);font-weight:600}
.rows .bh .dot{width:8px;height:8px}
.rows .r{display:flex;gap:8px;padding:2px 14px 2px 10px;align-items:flex-start}
.rows .r .n{width:20px;text-align:right;color:var(--dim);font-size:11px;padding-top:6px;font-variant-numeric:tabular-nums}
.rows .r textarea{flex:1;background:var(--panel2);color:var(--text);border:1px solid transparent;border-radius:6px;padding:5px 8px;font:inherit;font-size:13px;resize:none;overflow:hidden}
.rows .r textarea:focus{outline:0;border-color:var(--blue2);box-shadow:0 0 0 1px var(--blue2)}
.rows .r:hover textarea{border-color:var(--line)}
.rows .addrow{margin:4px 0 0 38px;padding:2px 8px;font-size:12px;color:var(--dim);background:none;border:0}
h3{font-size:12px;letter-spacing:.1em;text-transform:uppercase;color:var(--dim);margin:26px 0 10px}
.songbar{position:relative;height:30px;background:var(--panel);border:1px solid var(--line);border-radius:8px;overflow:hidden;cursor:pointer;margin-bottom:14px}
.songbar .sb{position:absolute;top:0;bottom:0;background:var(--n17);border-right:1px solid var(--bg);font-size:10px;font-weight:600;color:var(--dim);padding:3px 4px;overflow:hidden;white-space:nowrap}
.songbar .sb.core{color:#fff}.songbar .mk{position:absolute;bottom:0;height:9px;width:2px;margin-left:-1px;background:rgba(255,255,255,.85);pointer-events:none}
.songbar .playhead{background:var(--accent)}
select.occ{background:var(--bg);color:var(--text);border:1px solid var(--line);border-radius:6px;padding:2px 4px;font:inherit;font-size:12px}
.slidebar{position:relative;height:46px;margin-top:10px;background:var(--bg);border:1px solid var(--line);border-radius:8px;overflow:hidden;cursor:pointer}
.slidebar .wave{position:absolute;inset:0;width:100%;height:100%}.slidebar .lead{position:absolute;left:0;top:0;bottom:0;background:rgba(255,255,255,.04);border-right:1px dashed var(--line)}
.slidebar .bl{position:absolute;top:0;bottom:0;width:1px;background:var(--n20)}.slidebar .bl.down{background:var(--n32)}
.slidebar .bl span{position:absolute;top:1px;left:3px;font:9px ui-monospace,Menlo,monospace;color:var(--dim)}
.slidebar .smk{position:absolute;top:12px;bottom:0;width:0;border-left:2px solid;cursor:pointer}
.slidebar .smk span{position:absolute;top:-1px;left:0;font:600 10px ui-monospace,Menlo,monospace;color:#fff;background:var(--n04);border-radius:3px;padding:0 3px}
.slidebar .smk.sel{border-color:var(--blue2)!important}.slidebar .smk.sel span{background:var(--blue2);color:var(--n10)}
.slidebar .smk.cur span{background:var(--accent);color:var(--accent-ink)}.slidebar .smk::before{content:"";position:absolute;left:-7px;right:-7px;top:0;bottom:0}
.stemwrap{position:relative}.stempop{display:none;position:absolute;right:0;top:calc(100% + 6px);z-index:6;background:var(--pop);border:1px solid var(--line);border-radius:10px;padding:10px 12px;width:360px;box-shadow:0 10px 30px rgba(0,0,0,.4)}
.stempop.open{display:block}.stempop .stems{display:grid;grid-template-columns:1fr 1fr;gap:6px 12px;margin:0}button.mini{padding:1px 7px;font-size:11px}
.notice{display:flex;align-items:center;gap:12px;background:var(--attn-bg);border:1px solid var(--attn-line);color:var(--attn-lt);border-radius:10px;padding:10px 14px;margin:0 0 14px;font-size:13px}
.section{scroll-margin-top:215px}.section.playing{border-color:var(--accent-line)}.shead .nowat{display:none;color:var(--accent);font-size:12px;font-weight:600}
.section.playing .shead .nowat{display:inline}.tile.now{border-color:var(--accent);box-shadow:0 0 0 2px rgb(var(--accent-rgb)/.35)}.rows .r.now{background:var(--accent-bg2)}.rows .r.now .t{color:var(--accent)}
.lyrpanel.recsticky{position:sticky;top:37px;z-index:3}.embed .lyrpanel.recsticky{top:43px}.lyrbody{padding:12px 14px 8px}.lyrbody .verhint{margin:8px 0 0}.lyrbody .recplan{margin:8px 0 4px}.lyrbody .songbar{margin:8px 0 6px}.lyrbody .howto{margin:0 0 4px}.lyrpanel{margin-bottom:12px}
.band{position:sticky;top:37px;z-index:3;background:var(--bg);padding:8px 0 2px}.band .songbar{margin:8px 0 0}
.rows .r .t.moved::after{content:"•";color:var(--blue2);margin-left:2px}.slidebar .smk.moved span{outline:1px dashed var(--blue2)}
.slidebar .after{position:absolute;top:0;bottom:0;right:0;background:repeating-linear-gradient(135deg,rgba(0,0,0,.35) 0 6px,rgba(0,0,0,.15) 6px 12px);border-left:2px solid var(--dim);pointer-events:none}
.slidebar .endh{position:absolute;top:0;bottom:0;width:12px;margin-left:-6px;cursor:ew-resize;z-index:2}.slidebar .endh::after{content:"";position:absolute;left:4px;top:8px;bottom:8px;width:4px;border-radius:2px;background:var(--text);opacity:.7}
.slidebar .endh:hover::after{opacity:1;background:var(--accent)}.slidebar .endlbl{position:absolute;right:12px;bottom:2px;font:600 10px ui-monospace,Menlo,monospace;color:var(--dim);white-space:nowrap}
.slidebar .smk.out{opacity:.35}.rows .r.out textarea{opacity:.45}.rows .r.out .t{text-decoration:line-through}.tile.out{opacity:.35}
.smap{position:relative;flex:1;min-width:320px;max-width:900px;height:40px;background:var(--bg);border:1px solid var(--line);border-radius:6px;overflow:hidden}
.smap .sm{position:absolute;top:9px;height:20px;border:2px solid var(--bg);border-radius:7px;background:var(--n19);background-clip:padding-box;cursor:pointer;overflow:hidden;white-space:nowrap;font-size:9px;line-height:16px;padding-left:5px;color:var(--dim)}
.smap .sm.other{background:repeating-linear-gradient(135deg,var(--n19) 0 4px,var(--n15) 4px 8px)}.smap .sm:hover{box-shadow:inset 0 0 0 1px var(--text);z-index:1}
.smap button.sm.on{top:2px;bottom:2px;height:auto;padding:0 6px;border-radius:7px;border:0;background-clip:border-box;color:#fff;font:inherit;font-size:11px;line-height:1.15;display:flex;flex-direction:column;align-items:flex-start;justify-content:center;z-index:1}
.smap button.sm.on .mono{font-size:9px;opacity:.85}.smap button.sm.on b{font-weight:600}.smap button.sm.on:hover{filter:brightness(1.15);outline:0}.smap .sm.on.here,.smap .sm.on.here:hover{box-shadow:inset 0 0 0 2px #fff}
.smap .smext{position:absolute;top:0;bottom:0;pointer-events:none}.songbar .sbext{position:absolute;top:0;bottom:0;pointer-events:none}.slidebar .ext{position:absolute;top:0;bottom:0;pointer-events:none}
.smap .smh{position:absolute;top:0;bottom:0;width:12px;margin-left:-6px;cursor:ew-resize;z-index:2}.smap .smh::after{content:"";position:absolute;left:5px;top:10px;bottom:10px;width:3px;border-radius:2px;background:var(--text);opacity:0;transition:opacity .12s}.smap:hover .smh::after{opacity:.75}.smap .smh:hover::after{background:var(--accent)}

.slidebar .sname{position:absolute;bottom:2px;margin-left:3px;font:600 9px -apple-system,sans-serif;color:var(--dim);pointer-events:none;white-space:nowrap}
.rows .r .send{display:none;flex:none;width:96px;margin-left:4px;background:var(--bg);color:var(--text);border:1px solid var(--line);border-radius:6px;font-size:11px;padding:2px}.rows .r.out .send{display:inline-block}
.lenbox{display:inline-flex;align-items:center;gap:5px;margin-right:12px}.lenbox .nb{padding:1px 0;width:24px}.lenbox b{font-size:12px;font-variant-numeric:tabular-nums}
.links{display:flex;flex-wrap:wrap;align-items:center;gap:8px;margin:-4px 0 10px 20px}
.lchip{display:inline-flex;align-items:center;gap:4px;background:var(--panel2);border:1px solid var(--line);border-left-width:4px;border-radius:7px;padding:2px 4px 2px 8px;font-size:12px}
.lchip button{border:0;background:none;color:var(--dim);padding:0 4px;font-size:11px}.lchip button:hover{color:var(--text)}
.rows .r .cut{flex:none;width:26px;border:0;background:none;color:var(--dim);padding:4px 0 0;font-size:12px;visibility:hidden}.rows .r:hover .cut{visibility:visible}.rows .r .cut:hover{color:var(--accent)}
#playbtn.going{background:var(--green-strong);border-color:var(--green-strong);color:#fff;font-weight:600}
.verbar{display:flex;align-items:center;gap:12px;padding:8px 0 4px}
.verbar{flex-wrap:wrap}.esrows{display:flex;flex-direction:column}.esrow{display:grid;grid-template-columns:32px minmax(0,1fr) minmax(0,1fr) 112px;gap:12px;align-items:center;padding:4px 6px;border-radius:8px}.esrow.eshead{font-size:11px;color:var(--dim);padding-bottom:2px}.esrow.warn{background:rgb(var(--attn-rgb)/.07)}.esn{color:var(--dim);font-variant-numeric:tabular-nums;font-size:12px}.esen{color:var(--n74)}.esin{width:100%;background:var(--bg);color:var(--text);border:1px solid var(--line);border-radius:7px;padding:6px 9px;font-size:14px}.esin:focus{border-color:var(--accent);outline:none}.esrow.warn .esin{border-color:var(--attn-line)}.eschip{font-size:12px;padding:2px 10px;border-radius:999px;border:0;justify-self:start;white-space:nowrap}.eschip.none{background:var(--n17);color:var(--dim)}.esstatus{display:flex;align-items:center;gap:14px;flex-wrap:wrap;padding:9px 14px;margin:0 0 12px;border:1px solid var(--line);border-radius:10px;background:var(--panel);font-size:13px}.esamber{color:var(--attn-soft)}.esgrid{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1.3fr);gap:18px}.esleft,.esright{display:flex;flex-direction:column;gap:10px;min-width:0}.esleft>button{align-self:flex-start}.espaste{min-height:300px;background:var(--bg);color:var(--text);border:1px solid var(--line);border-radius:8px;padding:10px 12px;font:13px/1.55 ui-monospace,Menlo,monospace;resize:vertical}.esmatch{display:grid;grid-template-columns:120px 18px 120px minmax(0,1fr);gap:10px;align-items:center;padding:8px 12px;border:1px solid var(--line);border-radius:9px;font-size:13px}.esmatch.warn{border-color:var(--attn-line);background:rgb(var(--attn-rgb)/.06);color:var(--attn-soft)}.esmatch.miss{color:var(--dim)}.esfoot{display:flex;align-items:center;gap:12px;margin-top:14px}.esload{border-color:var(--n32)}.eswarn{align-items:flex-start}.eswarn p{margin:4px 0 0;line-height:1.45}.eswarnbtns{display:flex;gap:8px;flex:none;margin-left:auto}.esq{display:flex;gap:8px}.espc{display:flex;flex-direction:column;align-items:flex-start;gap:2px;text-align:left}.espc small{color:var(--dim)}
.shead .sbtn{padding:3px 9px;font-size:12px}.shead .del{margin-left:0}.shead .tdone{color:var(--green);font-size:12px}
.rows .r .t{width:52px;flex:none;border:0;background:none;padding:6px 0 0;text-align:right;color:var(--dim);font:11px ui-monospace,Menlo,monospace}
.rows .r input.t{background:transparent;border:1px solid transparent;border-radius:5px;outline:0;padding:5px 3px 4px;margin-top:1px;cursor:text}.rows .r input.t:hover{border-color:var(--line)}.rows .r input.t:focus{border-color:var(--blue2);background:var(--panel2);color:var(--text)}.rows .r .t.set{color:var(--text)}.rows .r .t:focus{outline:0}
.rows .r.next{box-shadow:inset 3px 0 var(--accent-line)}
.rows .r.chunkrow{display:flex;gap:6px;align-items:flex-start;padding:4px 8px 4px 0}.rows .r.chunkrow .t{padding-top:10px}

.rows .r.chunkrow,.chunk{user-select:none;-webkit-user-select:none}
.chunk{display:flex;align-items:center;gap:8px;padding:5px 9px;border:1px solid var(--line);border-left:3px solid var(--c);border-radius:7px;background:var(--panel2);cursor:grab;font-size:13px;line-height:1.35}
.chunk.dragging{opacity:.4}.chunk.dropok{outline:2px dashed var(--accent);outline-offset:1px}.chunk .ctx{flex:1;min-width:0;white-space:pre-line}
.tiles.apart{outline:2px dashed var(--accent);outline-offset:3px;border-radius:10px}
.tile.cslide{padding:20px 8px 8px;border:1px solid var(--line)}.tile.cslide.multi{border:2px solid rgba(255,255,255,.32)}
.tile.cslide .cstack{display:flex;flex-direction:column;gap:3px;width:100%;align-items:stretch}
.tile.cslide .chunk{background:none;border:0;border-radius:5px;color:#fff;font-weight:600;font-size:var(--cf,13px);line-height:1.3;padding:2px 4px;justify-content:center;text-align:center;cursor:grab}
.tile.cslide.multi .chunk+.chunk{border-top:1px dashed rgba(255,255,255,.25);border-radius:0 0 5px 5px}.tile.cslide .chunk:hover{background:rgba(255,255,255,.08)}
.tile.cslide .chunk .ctx{flex:none}
.rows .r.chunkrow .cwords{flex:1;min-width:0;white-space:pre-line;font-size:13px;line-height:1.35;padding:6px 0 0;color:var(--text)}
.rows .r.chunkrow .cjoin{flex:none;border:0;background:none;color:var(--dim);font-size:11px;padding:6px 2px 0;opacity:.35;white-space:nowrap}.rows .r.chunkrow:hover .cjoin,.rows .r.chunkrow .cjoin:focus{opacity:1}
.chunkhint{font-size:11px;color:var(--dim);padding:2px 10px 6px}
.rows .r.sel{background:var(--n17)}.rows .r.sel .t{color:var(--blue2)}.tile.cur{border-color:var(--accent);box-shadow:0 0 0 2px rgb(var(--accent-rgb)/.35)}
.arrside{margin-bottom:12px}.arrnote{margin:0;padding:8px 14px}.arrside .pcbody{padding:8px 14px 12px;border-top:1px solid var(--line)}
.arrlist{padding:6px;display:flex;flex-direction:column;gap:2px}.arritem{display:flex;justify-content:space-between;align-items:center;gap:8px;padding:8px 10px;border-radius:8px;cursor:pointer}
.arritem:hover{background:var(--panel2)}.arritem.on{background:var(--n22);font-weight:600}.arritem small{color:var(--dim);font-weight:400}.arritem.pc{cursor:default}
.arrside h4{margin:12px 16px 2px;font-size:11px;letter-spacing:.1em;text-transform:uppercase;color:var(--dim)}button.addarr{border-style:dashed;margin-top:6px}button.mini{padding:3px 9px;font-size:12px}
.arrhead{display:flex;align-items:center;gap:12px;flex-wrap:wrap;margin-bottom:12px}input.arrname{font-size:18px;font-weight:700;width:300px;padding:6px 10px}
.arrhead button.del{color:var(--dim)}.arrhead button.del:hover{color:var(--red);border-color:var(--red)}
.palette{display:flex;flex-wrap:wrap;gap:6px;margin:6px 0 16px}.pchip{border-left-width:5px;background:var(--panel2);padding:7px 10px;cursor:grab;font-weight:600;font-size:13px}
.pchip small{font-weight:400;color:var(--dim);margin-left:6px;font-family:ui-monospace,Menlo,monospace;font-size:11px}
.astrip{position:relative;padding:8px;background:var(--bg);border:1px solid var(--line);border-radius:10px;overflow-x:auto;margin-top:6px}
.arow{position:relative;display:flex;gap:3px;min-height:58px}.arow.dropend{box-shadow:inset -4px 0 0 var(--accent);border-radius:6px}
.ablock{position:relative;flex:1 1 0;min-width:0;container-type:inline-size;border-radius:7px;padding:6px 6px;display:flex;flex-direction:column;justify-content:space-between;font-size:12px;font-weight:600;color:#fff;cursor:grab;user-select:none;border:2px solid transparent;overflow:hidden;text-shadow:0 1px 2px rgba(0,0,0,.45)}
.ablock span{white-space:nowrap;overflow:hidden;text-overflow:ellipsis;padding-right:10px}.ablock small{font-weight:400;opacity:.8;font-family:ui-monospace,Menlo,monospace;font-size:10.5px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
@container (max-width:90px){.ablock small{display:none}}@container (max-width:44px){.ablock span{font-size:10px;padding-right:0}}
.ablock.sel{border-color:#fff;box-shadow:0 0 0 2px rgb(var(--blue-rgb)/.6)}.ablock.lock{cursor:default;opacity:.65}.ablock.ro{cursor:default}
.alyr span.early{color:var(--accent)}.alyr span.pin{color:var(--accent)}button.del[disabled]{opacity:.4}
.ablock.cut{border-left:2px dashed var(--accent)}
.ablock .afade{position:absolute;right:0;top:0;bottom:0;pointer-events:none;background:linear-gradient(to bottom left,transparent 49%,rgba(0,0,0,.45) 51%)}
.ablock .afadein{position:absolute;left:0;top:0;bottom:0;pointer-events:none;background:linear-gradient(to bottom right,transparent 49%,rgba(0,0,0,.45) 51%)}
.ablock .afadein.pre{border-left:2px dotted rgba(255,255,255,.8)}
.ablock.hasbleed{overflow:visible}
.ablock .ableed{position:absolute;z-index:5;top:-2px;bottom:-2px;pointer-events:none;border-radius:7px;opacity:.95}
.ablock .ableed.l{right:100%;background:linear-gradient(to left,var(--c) 0%,transparent 100%)}
.ablock .ableed.r{left:100%;background:linear-gradient(to right,var(--c) 0%,transparent 100%)}
.ablock .bleedarrow{position:absolute;top:50%;transform:translateY(-50%);pointer-events:auto;cursor:ew-resize;font-size:12px;color:#fff;text-shadow:0 0 3px #000;padding:0 2px}
.ablock .ableed.l .bleedarrow{left:-2px}.ablock .ableed.r .bleedarrow{right:-2px}
.ablock .bleedgrip{position:absolute;top:50%;transform:translateY(-50%);cursor:ew-resize;font-size:11px;color:#fff;opacity:.75;padding:0 1px;z-index:3}
.ablock .bleedgrip:hover{opacity:1}.ablock .bleedgrip.l{left:1px}.ablock .bleedgrip.r{right:10px}
.seg.bleed .bleedv{display:inline-flex;flex-direction:column;align-items:center;justify-content:center;line-height:1.05;padding:0 8px;min-width:84px;text-align:center}
.seg.bleed .bleedv b{font-weight:600;opacity:.75}.seg.bleed .bleedv small{font-size:10.5px;color:var(--accent)}.seg.bleed .bleedv.on b{opacity:1}
.ablock>span:not(.bleedgrip),.ablock>small{position:relative;z-index:6}
.ablock small.aplays{opacity:1;font-weight:600}.ablock small.gwarn{opacity:1;font-weight:700;color:var(--attn2)}
.arrtools label.gwarn{color:var(--attn2)}
.arrright{margin-left:auto;display:inline-flex;gap:8px}
.pwrap{display:inline-flex;align-items:stretch}.pwrap .pplay{border-radius:6px 0 0 6px;padding:0 8px;font-size:11px;min-width:28px}.pwrap .pplay.on{background:var(--green-bg3);border-color:var(--green-bg3)}
.pwrap .pchip{border-top-left-radius:0;border-bottom-left-radius:0}
.fadeset button{margin-left:3px}.fadeset button.on{background:var(--green-bg3);border-color:var(--green-bg3)}
.arrtools.one{flex-wrap:nowrap;gap:8px}.arrtools.one .lbl{white-space:nowrap}.arrtools.one .arrright{gap:6px}.arrtools.one .arrright button,.arrtools.one>button{padding:5px 10px}.arrtools.one select{max-width:150px}
.seg{display:inline-flex;margin-left:4px}.seg button{margin:0 0 0 -1px;border-radius:0;padding:4px 7px;font-size:12px}.seg button:first-child{border-radius:7px 0 0 7px;margin-left:0}.seg button:last-child{border-radius:0 7px 7px 0}.seg button.on{position:relative;z-index:1}
.ablock .x{position:absolute;top:1px;right:2px;border:0;background:none;color:#fff;padding:0 4px;display:none;font-size:13px}.ablock:hover .x{display:block}
.ablock .rz{position:absolute;right:0;top:0;bottom:0;width:9px;cursor:ew-resize}.ablock:hover .rz{background:rgba(255,255,255,.35)}
.rzhint{position:fixed;z-index:50;background:#111;color:#fff;border:1px solid var(--line);border-radius:6px;padding:3px 8px;font-size:12px;pointer-events:none}
.ablock.dropb{box-shadow:-5px 0 0 var(--accent)}.ablock.dropon{outline:3px dashed #fff;outline-offset:-3px}.arrtools button.on{background:var(--green-bg3);border-color:var(--green-bg3)}
.alyrlbl{margin:8px 0 2px}.alyr{display:flex;gap:3px}.alyr span{flex:1 1 0;min-width:0;font-size:11px;color:var(--dim);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;padding:0 4px}
.atrans{display:flex;align-items:center;gap:12px;margin:0 0 12px}.atrans button.on{background:var(--green-bg3);border-color:var(--green-bg3)}.atrans .lbl{font-family:ui-monospace,Menlo,monospace;min-width:92px}
.abar{position:relative;flex:1;display:flex;gap:1px;height:20px;border-radius:5px;overflow:hidden;cursor:pointer;background:var(--bg)}.abar span{display:block;height:100%;opacity:.8}
.aph,.aph2{position:absolute;top:0;bottom:0;width:2px;background:#fff;box-shadow:0 0 4px rgba(255,255,255,.8);pointer-events:none}.aph2{bottom:auto;background:var(--accent2)}.arow+.alyr{margin-bottom:8px}.alyr{min-height:14px}
.arrtools{display:flex;align-items:center;gap:10px;flex-wrap:wrap;margin:0 0 12px;padding:8px 10px;background:var(--panel2);border:1px solid var(--line);border-radius:10px}
.arrtools label{display:flex;align-items:center;gap:6px}
.warnbox{background:var(--attn-bg);border:1px solid var(--attn-line);color:var(--attn-lt);border-radius:8px;padding:8px 12px;margin:10px 0;font-size:13px}
.ctbar{flex-wrap:wrap}.tapbar{flex-wrap:wrap;row-gap:8px}.tapbar button,.tapbar .lbl{white-space:nowrap;flex:none}.ctbar button.on,.lmode button.on{background:var(--green-bg3);border-color:var(--green-bg3)}.follows{font-size:12px;color:var(--green2);background:var(--green-bg);border:1px solid var(--green-line);border-radius:6px;padding:3px 8px}.recplan{color:var(--soft);font-size:12px;margin:6px 0 4px}.ctsong{height:22px}.ctsong .tsecb{height:22px;padding-top:4px}
.cttrack{border-top:1px solid var(--line);padding:10px 14px 12px;border-left:3px solid transparent}.cttrack.armed{border-left-color:var(--accent);background:rgb(var(--accent-rgb)/.04)}.cttrack.rec{background:var(--red-bg)}
.cthead{display:flex;align-items:center;gap:8px;flex-wrap:wrap}.cthead .aux{width:auto}input.ctname{width:180px;font-weight:600;font-size:14px}
.cthead button.del{color:var(--dim)}.cthead button.del:hover{color:var(--red);border-color:var(--red)}
.ctlane{position:relative;height:14px;margin:10px 0 8px;background:var(--bg);border-radius:4px}.ctclip{position:absolute;top:2px;bottom:2px;background:var(--violet);border-radius:3px;opacity:.85}
.ctchips{display:flex;flex-wrap:wrap;gap:8px}.cchip{background:var(--panel2);border:1px solid var(--line);border-left-width:5px;border-radius:9px;padding:6px 8px;min-width:150px}
.cchip .cn{font-weight:600;font-size:13px}.cchip .cs{font-size:11px;color:var(--dim);margin:1px 0 5px}.cchip .row{gap:4px}
.cchip.done .cs{color:var(--green2)}.cchip.full .cs{color:var(--green2)}.cchip.need .cs{color:var(--attn2)}.cchip.skip{opacity:.55;border-style:dashed}.cchip.now{border-color:var(--red);box-shadow:0 0 0 2px rgb(var(--red-rgb)/.35)}
#lockbar{position:fixed;left:0;right:0;bottom:0;z-index:50;display:flex;align-items:center;gap:12px;padding:10px 18px;background:var(--attn-bg2);border-top:1px solid var(--attn-line);color:var(--attn-lt);font-size:13px}
#lockbar[hidden]{display:none}#lockbar.conflict{background:var(--red-bg2);border-top-color:var(--red-line2);color:var(--red-lt)}#lockbar.ask{background:var(--blue-bg);border-top-color:var(--blue-strong);color:var(--blue-lt)}#lockbar span{flex:1}
#lockbar button{flex:none}
</style>
<style id="theme">__THEME__</style></head><body>
<main id="main"><p class="empty">Loading…</p></main>
<div id="lockbar" role="status" aria-live="polite" hidden></div>
<script>
// ProPresenter group colours (the church's defaults, as in pro_build.GROUP_COLORS);
// numbered sections not listed use their base colour ("Verse 7" -> Verse)
const GROUP_COLORS=__GC__;
// a colour of the theme (themes.py), for a canvas, which can't use var(--name)
const tok=n=>getComputedStyle(document.documentElement).getPropertyValue("--"+n).trim();
const colorKey=n=>(n||"").trim().toLowerCase().replace(/\s*\([^)]*\)\s*$/,"").replace(/^[12]l\s+/,"").replace(/\bpre[\s-]*chorus/,"prechorus").replace(/[^a-z0-9 ]/g," ").replace(/\s+/g," ").trim();
function secColor(n){const k=colorKey(n),own=(S&&S.settings&&S.settings.colors)||{};
 if(own[k])return own[k];if(own[k.replace(/ \d+$/,"")])return own[k.replace(/ \d+$/,"")];
 if(GROUP_COLORS[k])return GROUP_COLORS[k];const base=k.replace(/ \d+$/,"");if(GROUP_COLORS[base])return GROUP_COLORS[base];
 const w=Object.keys(GROUP_COLORS).find(w=>base.replace(/ /g,"").startsWith(w));return w?GROUP_COLORS[w]:"var(--n32)"}
const DEF="Default",ES="Español";
let S=null, ver=DEF, dirty=false, pcList=null, pcMsg="";
const $=(t,a={},...k)=>{const e=document.createElement(t);for(const[x,y]of Object.entries(a)){if(x.startsWith("on"))e[x]=y;else if(x==="text")e.textContent=y;else if(x==="value")e.value=y;else e.setAttribute(x,y)}k.forEach(c=>c!==""&&c!=null&&e.append(c));return e};
const sep=()=>ver!==DEF?"\n":" ";
// slide layouts: Default is the smallest chunks, the ones that are tapped, and layouts made here group them any way. A slide in a layout shows when the chunk its first line comes from was tapped.
const BASE_LAYOUTS=[DEF],isCustom=v=>v!==DEF;
const customNames=()=>{const o=[];S.text.blocks.forEach(b=>Object.keys(b.slides).forEach(k=>{if(isCustom(k)&&k!==ES&&!o.includes(k))o.push(k)}));return o};      // Español is the Spanish track's own layout, not one to pick
const defaultLayout=()=>{const d=((S.text&&S.text.timing)||{}).default_layout;return d&&(BASE_LAYOUTS.includes(d)||customNames().includes(d))?d:DEF};
function setDefaultLayout(v){histPush();S.text.timing=S.text.timing||{};if(v===DEF)delete S.text.timing.default_layout;else S.text.timing.default_layout=v;mark();draw()}
// timing a made layout keeps for a section of its own (a section whose slides don't start where a chunk starts)
const ownKey=(v,b,i)=>"@"+JSON.stringify([v,b.name,i]);
const ownKeysOf=b=>Object.keys(taps).filter(k=>{if(k[0]!=="@")return false;try{return JSON.parse(k.slice(1))[1]===b.name}catch(e){return false}});
const shiftOwn=(b,d)=>ownKeysOf(b).forEach(k=>{if(taps[k]!=null)taps[k]+=d});
const ownEntries=(v,b)=>(b.slides[v]||[]).map((t,i)=>t.trim()?{b,i,key:ownKey(v,b,i)}:null).filter(Boolean);
const ownHas=(b,v)=>ownEntries(v,b).some(e=>taps[e.key]!=null);
// for each slide of a layout: the chunk its first line starts at (-1: it doesn't start at one; -2: a blank slide)
function chunkMatches(b,v){const fl=chunkLines(b,v).map(firstLine);let k=0;
 return (b.slides[v]||[]).map(t=>{if(!t.trim())return -2;const f=firstLine(t);let j=-1;if(f)for(let i=k;i<fl.length;i++)if(fl[i]===f){j=i;break}if(j>=0)k=j+1;return j})}
const layoutAligned=(b,v)=>chunkMatches(b,v).every(j=>j!==-1);
const layoutTimes=(b,v)=>{const t1=(b.slides[DEF]||[]).map((t,i)=>{const k=keyFor(b,i);return k&&taps[k]!=null?taps[k]:null});return chunkMatches(b,v).map(j=>j>=0?t1[j]:null)};
const layoutName=v=>v===DEF?"Default":v;
const layoutLabel=v=>v===DEF?"Default":v;
const firstLine=t=>norm((t||"").split("\n").find(l=>l.trim())||"");
function block(n){return S.text.blocks.find(b=>b.name===n)}
async function load(){S=await (await fetch("api/song")).json();taps=null;dirty=false;LOCK.newer=S.newer||"";lockBar();draw();
 if(S.set_names&&S.set_names.ask&&!namesSeen){namesSeen=true;namesAsk()}}
// a song made of Live projects (his key copies, or sets that joined it): name its arrangements once, on first
// use. Projects with the same sections in different keys are one arrangement, so there's one name per layout.
let namesSeen=false;
function namesAsk(){const N=S.set_names;if(!N)return;
 const chip=t=>$("span",{style:"display:inline-block;padding:1px 7px;margin:0 3px 3px 0;border:1px solid var(--line);border-radius:9px;font-size:11px",text:t});
 const keys=ks=>ks&&ks.length?$("span",{style:"flex:none;width:130px",title:(ks.length>1?"Keys: ":"Key: ")+ks.join(", ")},...ks.map(chip)):$("span",{style:"flex:none;width:130px"});
 const rows=[],inputs={};let baseIn=null;
 if(N.base){baseIn=$("input",{class:"txt",style:"flex:1",value:N.base.name||"","aria-label":"The song's own arrangement"});
  rows.push($("div",{style:"display:flex;gap:10px;align-items:center"},$("span",{class:"lbl",style:"width:170px",title:"The layout most of the song's Ableton sets share",text:"The song itself"+(N.base.sets>1?" ("+N.base.sets+" sets)":"")}),baseIn,keys(N.base.keys)))}
 N.others.forEach(o=>{const i=$("input",{class:"txt",style:"flex:1",value:o.name,"aria-label":"Arrangement from "+o.set});inputs[o.set]=i;
  rows.push($("div",{style:"display:flex;gap:10px;align-items:center"},$("span",{class:"lbl",style:"width:170px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap",title:"From "+o.set,text:"From “"+o.set.split("/").pop().replace(/\.als$/i,"")+"”"}),i,keys(o.keys)))});
 const close=()=>sc.remove();
 const box=$("div",{class:"card",style:"width:min(640px,calc(100vw - 32px));padding:18px 20px;display:flex;flex-direction:column;gap:12px",role:"dialog","aria-modal":"true"},
  $("h3",{style:"margin:0",text:"These Live sets are arrangements of "+(S.title||"this song")}),
  $("p",{class:"lbl",style:"margin:0",text:"Bridgework found Live sets for this song and made each layout an arrangement you can pick in a service. Sets with the same parts in different keys are one arrangement, with their keys to choose from."}),
  $("p",{class:"lbl",style:"margin:0",text:"Give each one a name. These are guesses from the file names. Nothing in the sets is changed, and you can rename them any time in Arrangements."}),
  ...rows,
  $("div",{style:"display:flex;gap:8px;justify-content:flex-end"},$("button",{onclick:close,title:"Keep these names for now; this window comes back next time"},"Later"),
   $("button",{class:"primary",onclick:async()=>{const names={};Object.entries(inputs).forEach(([k,i])=>names[k]=i.value.trim());
    const r=await fetch("api/names",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({base:baseIn?baseIn.value.trim():null,names})});
    const j=await r.json().catch(()=>({}));if(!r.ok){alert(j.error||"Couldn't save the names");return}close();S=j.song;arrs=null;draw();tellApp()}},"Use these names")));
 const sc=$("div",{style:"position:fixed;inset:0;background:rgba(0,0,0,.55);display:flex;align-items:center;justify-content:center;z-index:50",onclick:e=>{if(e.target===sc)close()}},box);
 document.body.append(sc);const f=box.querySelector("input");if(f)f.focus()}
async function pcFind(){pcList=[];pcMsg="Looking in Planning Center…";draw();
 const r=await fetch("api/pc/arrangements");const j=await r.json();if(!r.ok){pcMsg=j.error;pcList=[];draw();return}
 pcList=j;pcMsg=j.length?"":"No song with this title in Planning Center.";draw()}
async function pcImport(a){if(S.text&&!confirm("Replace this song's lyrics with the "+a.name+" arrangement from Planning Center? Your edits will be lost."))return;
 const r=await fetch("api/pc/import",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(a)});const j=await r.json();
 if(!r.ok){pcMsg=j.error;draw();return}S=j;taps=null;pcList=null;pcMsg="";dirty=false;draw();document.getElementById("status").textContent="Imported from Planning Center"}
function importMenu(){const wrap=$("div",{class:"menu"});
 const pick=(accept,handler)=>{const f=$("input",{type:"file",accept,style:"display:none"});f.onchange=()=>{if(f.files[0])handler(f.files[0])};document.body.append(f);f.click()};
 const items=$("div",{class:"items"},
  $("button",{onclick:()=>{wrap.classList.remove("open");pcFind()}},"From Planning Center…"),
  $("button",{onclick:()=>{wrap.classList.remove("open");pick(".pro",fromPro)}},"From a ProPresenter file (.pro)…"),
  $("button",{onclick:()=>{wrap.classList.remove("open");clipOpen()}},"From the clipboard…"),
  $("button",{onclick:()=>{wrap.classList.remove("open");linkOpen()}},"From a finished set: link its lyrics track to a .pro…"),
  $("button",{...(S.text?{}:{disabled:"",title:"No lyrics yet"}),onclick:()=>{wrap.classList.remove("open");esLoadOpen()}},"Published Español (text, PDF, clipboard…)…"),
  $("button",{...(S.text?{}:{disabled:"",title:"No lyrics yet"}),onclick:()=>{wrap.classList.remove("open");esCheckedOpen()}},"Checked Español sheet…"),
  $("button",{...(S.text?{title:"The Español for each Default slide, line by line: type or check it here"}:{disabled:"",title:"No lyrics yet"}),onclick:()=>{wrap.classList.remove("open");esTransOpen()}},"Español translation, line by line…"),
  $("button",{...(S.text&&S.spanish_engine?{title:"Fills only the slides with no Español, on this Mac. Only when no published Español version exists."}:{disabled:"",title:S.text?"Install the translation model in Settings › Lyrics first.":"No lyrics yet"}),onclick:()=>{wrap.classList.remove("open");esTranslateOpen()}},"Translate empty Español slides…"));
 wrap.append($("button",{onclick:e=>{e.stopPropagation();wrap.classList.toggle("open")}},"Import lyrics ▾"),items);return wrap}
document.addEventListener("click",()=>document.querySelectorAll(".menu.open,.stempop.open").forEach(m=>m.classList.remove("open")));
async function importFile(url,payload){if(S.text&&!confirm("Replace this song's lyrics with the imported ones? Your edits will be lost."))return;
 const r=await fetch(url,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(payload)});const j=await r.json();
 if(!r.ok){alert(j.error);return}S=j;taps=null;pcList=null;dirty=false;draw();document.getElementById("status").textContent="Imported"}
// Show in Finder: a folder of this song (off a Mac, say where it is)
function showBtn(rel){return $("button",{onclick:async e=>{e.stopPropagation();try{const j=await rhPost("api/reveal",{path:rel});if(j.message)alert(j.message)}catch(x){alert(x.message)}}},"Show in Finder")}
// a small summary window for an export that has no window of its own
function exportDone(title,text){const box=$("div",{class:"rhover",id:"bwdone"});
 box.append($("div",{class:"rhbox",role:"dialog","aria-label":title},$("h3",{text:title}),$("div",{text,style:"word-break:break-word"}),
  $("div",{class:"row"},$("span",{style:"flex:1"}),showBtn("Bridgework"),$("button",{class:"primary",onclick:()=>box.remove()},"Close"))));
 document.body.append(box)}
async function exportPro(){if(dirty&&!confirm("Export the last saved lyrics? (You have unsaved changes.)"))return;
 const st=document.getElementById("status");st.textContent="Exporting…";
 const r=await fetch("api/export",{method:"POST",headers:{"Content-Type":"application/json"},body:"{}"});const j=await r.json();
 st.textContent=r.ok?"Exported":"Export failed";if(r.ok)exportDone("ProPresenter file",j.message);else alert(j.error)}
async function fromPro(file){const buf=new Uint8Array(await file.arrayBuffer());let bin="";for(let i=0;i<buf.length;i+=32768)bin+=String.fromCharCode.apply(null,buf.subarray(i,i+32768));
 importFile("api/import/pro",{name:file.name,data:btoa(bin)})}
// link a finished set's lyrics MIDI track to a .pro by hand (when the automatic import didn't)
let LINK=null,CLIP=null;
// paste lyrics: filled from the clipboard when the browser allows it, otherwise paste (⌘V) into the box
async function clipOpen(){CLIP={text:"",msg:""};draw();
 try{const t=await navigator.clipboard.readText();if(CLIP&&t&&t.trim()){CLIP.text=t;CLIP.msg="Filled from your clipboard."}}catch(e){}
 if(CLIP&&!CLIP.text)CLIP.msg="Paste the lyrics here (⌘V).";draw();const ta=document.getElementById("cliptext");if(ta)ta.focus()}
function clipPanel(){const ta=$("textarea",{id:"cliptext",class:"cliptext",rows:"12",spellcheck:"false",placeholder:"VERSE 1\nLine one\nLine two\n\nCHORUS\n…",oninput:e=>{CLIP.text=e.target.value;CLIP.msg="";const n=document.getElementById("clipn");if(n)n.textContent=""},value:CLIP.text});
 ta.value=CLIP.text;
 return $("div",{class:"pcpanel"},$("div",{class:"shead"},$("b",{text:"Import lyrics from the clipboard"}),$("small",{text:"headings like VERSE 1, [Chorus] or Bridge: start a section; a blank line inside a section splits 2-line slides"}),
   $("button",{style:"margin-left:auto",onclick:()=>{CLIP=null;draw()}},"Close")),
  ta,$("div",{class:"arr"},$("div",{},$("small",{id:"clipn",text:CLIP.msg})),
   $("button",{onclick:async()=>{try{const t=await navigator.clipboard.readText();ta.value=CLIP.text=t;CLIP.msg=t.trim()?"Filled from your clipboard.":"The clipboard is empty.";document.getElementById("clipn").textContent=CLIP.msg}catch(e){document.getElementById("clipn").textContent="The browser won't let Bridgework read the clipboard. Paste into the box with ⌘V.";ta.focus()}}},"Paste from clipboard"),
   $("button",{class:"primary",onclick:async()=>{if(!CLIP.text.trim()){document.getElementById("clipn").textContent="Nothing to import yet.";return}
     if(S.text&&!confirm("Replace this song's lyrics with the pasted ones? Your edits will be lost."))return;
     const r=await fetch("api/import/text",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({name:"clipboard",text:CLIP.text})});const j=await r.json();
     if(!r.ok){document.getElementById("clipn").textContent=j.error;return}
     const note=j.note;S=j;taps=null;pcList=null;CLIP=null;dirty=false;draw();document.getElementById("status").textContent=note?"Imported from the clipboard. "+note:"Imported from the clipboard"}},"Import")))}
async function linkOpen(){LINK={busy:true};draw();try{const r=await fetch("api/link/options");LINK=await r.json();LINK.sel={}}catch(e){LINK={error:"Couldn't read the song's sets."}}draw()}
function linkPanel(){const p=$("div",{class:"pcpanel"},$("div",{class:"shead"},$("b",{text:"Link a lyrics track to a ProPresenter file"}),
  $("small",{text:"for a finished set whose lyrics weren't picked up by themselves"}),
  $("button",{style:"margin-left:auto",onclick:()=>{LINK=null;draw()}},"Close")));
 if(LINK.busy){p.append($("div",{class:"none",text:"Reading the song's sets…"}));return p}
 if(LINK.error){p.append($("div",{class:"none",text:LINK.error}));return p}
 if(!LINK.sets.length||!LINK.pros.length){p.append($("div",{class:"none",text:!LINK.sets.length?"No MIDI track with notes in this song's sets.":"No .pro file in this song's folder."}));return p}
 const sel=LINK.sel,tracks=[];LINK.sets.forEach(s=>s.tracks.forEach(t=>tracks.push({set:s.file,track:t.name,cues:t.cues})));
 if(sel.t==null)sel.t=0;if(sel.p==null)sel.p=0;
 const pro=LINK.pros[sel.p]||LINK.pros[0];
 const tSel=$("select",{onchange:e=>{sel.t=+e.target.value}},...tracks.map((t,i)=>$("option",{value:i,selected:i===sel.t?"":null,text:t.set+" / "+t.track+" ("+t.cues+" cues)"})));
 const pSel=$("select",{onchange:e=>{sel.p=+e.target.value;sel.a="";draw()}},...LINK.pros.map((x,i)=>$("option",{value:i,selected:i===sel.p?"":null,text:x.file})));
 const aSel=$("select",{onchange:e=>{sel.a=e.target.value}},$("option",{value:"",text:"Whichever arrangement fits best"}),...pro.arrangements.map(a=>$("option",{value:a,selected:sel.a===a?"":null,text:a})));
 p.append($("div",{class:"arr"},$("div",{},$("small",{text:"Lyrics MIDI track"}),$("br"),tSel)),
  $("div",{class:"arr"},$("div",{},$("small",{text:"ProPresenter file and arrangement it was made for"}),$("br"),pSel," ",aSel)),
  $("div",{class:"arr"},$("div",{}),$("button",{class:"primary",onclick:async()=>{const t=tracks[sel.t];
    if(S.text&&!confirm("Replace this song's lyrics with the ones from "+t.track+"? Your edits will be lost."))return;
    const r=await fetch("api/import/link",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({set:t.set,track:t.track,pro:pro.file,arrangement:sel.a||""})});
    const j=await r.json();if(!r.ok){alert(j.error);return}
    const note=j.note;S=j;taps=null;LINK=null;dirty=false;draw();document.getElementById("status").textContent=note||"Imported"}},"Import")));
 return p}
function pcPanel(){const p=$("div",{class:"pcpanel"},$("div",{class:"shead"},$("b",{text:"Import from Planning Center"}),$("small",{text:"read only"}),
  $("button",{style:"margin-left:auto",onclick:()=>{pcList=null;pcMsg="";draw()}},"Close")));
 if(pcMsg)p.append($("div",{class:"none",text:pcMsg}));
 (pcList||[]).forEach(a=>p.append($("div",{class:"arr"},$("div",{},$("b",{text:S.title+" ["+a.name+"]"}),$("br"),
  $("small",{text:a.lines?`${a.lines} lines · ${a.sections.join(" / ")||"no section headings"}`:"no lyrics"})),
  a.lines?$("button",{onclick:()=>pcImport(a)},"Import"):"")));return p}
function mark(){dirty=true;const st=document.getElementById("status");if(st)st.textContent="Unsaved changes";histSoon();tellState()}
// ---- undo: snapshots of the lyrics page (slides, links, taps, stretches) ----
let hist=[],hpos=-1,histT=null;
function snap(){return JSON.stringify({text:S.text,taps,occ})}
function histReset(){clearTimeout(histT);histT=null;hist=[snap()];hpos=0;updUndo()}
function histPush(){clearTimeout(histT);histT=null;if(rec||!S||!S.text||!taps||hpos<0)return;const v=snap();if(hist[hpos]===v)return;
 hist=hist.slice(0,hpos+1);hist.push(v);if(hist.length>100)hist.shift();hpos=hist.length-1;updUndo()}
function histSoon(){if(rec)return;clearTimeout(histT);histT=setTimeout(histPush,400)}         // quick changes (typing, taps) count as one
function restore(v){const o=JSON.parse(v);S.text=o.text;taps=o.taps;occ=o.occ;sel=null;dirty=true;draw();
 const st=document.getElementById("status");if(st)st.textContent="Unsaved changes";updUndo()}
function undo(){if(rec)stopRecording();histPush();if(hpos<=0)return;hpos--;restore(hist[hpos])}
function redo(){if(hpos>=hist.length-1)return;hpos++;restore(hist[hpos])}
function updUndo(){const u=document.getElementById("undobtn"),r=document.getElementById("redobtn");if(u)u.disabled=hpos<=0&&!histT;if(r)r.disabled=hpos>=hist.length-1}
function focusTile(bname,i,pos){requestAnimationFrame(()=>{const t=document.querySelector(`.rows textarea[data-b="${CSS.escape(bname)}"][data-i="${i}"]`);if(t){t.focus();t.setSelectionRange(pos,pos);t.scrollIntoView({block:"nearest"})}})}
function editing(bname,i){document.querySelectorAll(".tile.editing").forEach(t=>t.classList.remove("editing"));
 document.querySelectorAll(`.tile[data-b="${CSS.escape(bname)}"][data-i="${i}"]`).forEach(t=>t.classList.add("editing"))}
function tile(b,i){const sl=b.slides[ver];
 const t=$("div",{class:"tile","data-b":b.name,"data-i":i,title:"Click to select (← / → moves it) · drag across slides to select several · double-click to edit",onclick:ev=>select(b,i,ev),
  onmousedown:ev=>{if(ev.button===0&&!ev.shiftKey&&!ev.metaKey&&!ev.ctrlKey){dragSel={b:b.name,i,v:ver};dragMoved=false;ev.preventDefault()}},ondblclick:()=>focusTile(b.name,i,(sl[i]||"").length)},
  $("span",{class:"n",text:i+1}),tileText(b,i));return t}
// a slide made of several chunks shows a thin line between them
function tileText(b,i){const sl=b.slides[ver],txt=$("div",{class:"txt",style:"white-space:pre-line",text:ruleText(sl[i])});
 if(!isCustom(ver))return txt;const runs=chunkRuns(b,ver),n=runs?slideIdx(b,ver).indexOf(i):-1;
 if(!runs||n<0||runs[n].length<2)return txt;const ch=chunkList(b,ver);txt.textContent="";txt.classList.add("multi");
 runs[n].forEach((j,k)=>txt.append($("div",{class:"tchunk"+(k?" cdiv":""),text:ruleText(ch[j])})));return txt}
// the export rules (Text rules menu), shown on the slide tiles; the text boxes keep what was typed
function ruleText(t){const R=S.lyric_rules||{};t=t||"";if(!R.comma_break&&!R.strip)return t;
 if(R.strip)t=t.split("\n").map(l=>[...l].filter(c=>!R.strip.includes(c)).join("").replace(/[ \t]{2,}/g," ").trim()).join("\n");
 if(R.comma_break&&!t.includes("\n")&&t.split(",").length===2){const [a,b]=t.split(",");if(a.trim()&&b.trim())t=a.replace(/\s+$/,"")+"\n"+b.replace(/^\s+/,"")}return t}
function editorRow(b,i){const sl=b.slides[ver];
 const ta=$("textarea",{"data-b":b.name,"data-i":i,rows:1,value:ruleText(sl[i]),spellcheck:"false"});    // as it will export; what was typed while you edit
 const fit=()=>{ta.style.height="auto";ta.style.height=ta.scrollHeight+"px"};requestAnimationFrame(fit);
 ta.onfocus=()=>{if(ta.value!==sl[i]){ta.value=sl[i];fit()}editing(b.name,i)};
 ta.onblur=()=>{document.querySelectorAll(".tile.editing").forEach(t=>t.classList.remove("editing"));const r=ruleText(sl[i]);if(ta.value!==r){ta.value=r;fit()}};
 ta.oninput=()=>{fit();sl[i]=ta.value;
  mark();
  document.querySelectorAll(`.tile[data-b="${CSS.escape(b.name)}"][data-i="${i}"] .txt`).forEach(o=>o.textContent=ruleText(ta.value))};
 ta.onkeydown=e=>{
  if(e.key==="Enter"&&e.altKey){e.preventDefault();const p=ta.selectionStart,a=ta.value.slice(0,p).replace(/\s+$/,""),c=ta.value.slice(p).replace(/^\s+/,"");
   const idx=k=>k,o0=sl.map((_,k)=>k);editSlides(b,[...sl.slice(0,i),a,c,...sl.slice(i+1)],[...o0.slice(0,i),i,-1,...o0.slice(i+1)],[...o0.slice(0,i),i,i,...o0.slice(i+1)]);storeTaps();mark();draw();focusTile(b.name,i+1,0);return}
  if(e.key==="Backspace"&&ta.selectionStart===0&&ta.selectionEnd===0&&i>0){e.preventDefault();const prev=sl[i-1],cur=sl[i];
   const joined=cur?(prev?prev+sep()+cur:cur):prev,o0=sl.map((_,k)=>k);editSlides(b,[...sl.slice(0,i-1),joined,...sl.slice(i+1)],[...o0.slice(0,i-1),i-1,...o0.slice(i+1)]);storeTaps();mark();draw();focusTile(b.name,i-1,cur&&prev?prev.length+1:prev.length);return}
  if(e.key==="Backspace"&&i===0&&!ta.value&&sl.length>1){e.preventDefault();const o0=sl.map((_,k)=>k);editSlides(b,sl.slice(1),o0.slice(1));storeTaps();mark();draw();focusTile(b.name,0,0);return}
  if(e.key==="ArrowDown"&&ta.selectionStart===ta.value.length){const n=document.querySelectorAll(".rows textarea"),k=[...n].indexOf(ta);if(n[k+1]){e.preventDefault();n[k+1].focus()}}
  if(e.key==="ArrowUp"&&ta.selectionStart===0){const n=document.querySelectorAll(".rows textarea"),k=[...n].indexOf(ta);if(k>0){e.preventDefault();n[k-1].focus()}}};
 const badge=$("input",{class:"t",type:"text",size:6,placeholder:"—","aria-label":"Bar where this slide shows",title:(ver===DEF?"When this slide shows (bar.beat).":"When this slide shows (follows the chunks).")+" Click to select it (← / → moves it), or type a bar like 5 or 5.3 and press Return.",
  onclick:ev=>select(b,i,ev),onkeydown:ev=>{if(ev.key==="Enter"){ev.preventDefault();ev.target.blur()}else if(ev.key==="Escape"){ev.target.dataset.skip="1";ev.target.blur()}ev.stopPropagation()},
  onblur:ev=>{const el=ev.target;if(el.dataset.skip){delete el.dataset.skip;refreshTaps();return}const x=parseBar(el.value);if(x!=null&&!(blockTimes(b,ver)[i]===x))setCueAt(b,i,x);else refreshTaps()}});
 const cut=i>0?$("button",{class:"cut",title:"Start a new lyric section with this slide (and the ones after it)",onclick:()=>splitAt(b,i)},"✂"):
  $("button",{class:"cut",title:"Join these slides onto the end of the lyric section above",onclick:()=>joinUp(b)},"⤒");
 const send=$("select",{class:"send",title:"Send this slide, and the ones after it, to another lyric section",onchange:e=>{const v=e.target.value;e.target.value="";
   if(v==="__new")splitAt(b,i);else if(v)sendTo(b,i,block(v))}},
  $("option",{value:"",text:"Send to…"}),...S.text.blocks.filter(x=>x!==b).map(x=>$("option",{value:x.name,text:x.name})),$("option",{value:"__new",text:"New section…"}));
 return $("div",{class:"r","data-b":b.name,"data-i":i},badge,ta,...(isCustom(ver)?[]:[send,cut]))}      // cutting a lyric section is for the Default chunks
// ---- chunk slides: in a made layout a slide is a run of Default chunks, kept in the song's order ----
// the words each chunk (Default slide) has in layout v: its own, or the Spanish for it in Español
const esLinesAll=b=>{const en=b.slides[DEF]||[],L=esList(b.name,en);return en.map((t,i)=>t.trim()?((L[i]||{}).es||"").trim():"")};
const chunkLines=(b,v)=>v===ES?esLinesAll(b):(b.slides[DEF]||[]);
const chunkList=(b,v=ver)=>v===ES?(b.slides[DEF]||[]).map((t,i)=>t.trim()?esLinesAll(b)[i]:null).filter(x=>x!==null):(b.slides[DEF]||[]).filter(t=>t.trim());
// the slides of layout v as runs of chunk numbers, or null when a slide isn't made of whole chunks in order (reworded, or out of order)
function runsOf(ch,slides,tail){const sl=(slides||[]).map((t,i)=>({t,i})).filter(x=>x.t.trim()),runs=[];let k=0;
 for(const x of sl){const want=norm(x.t);const acc=[];let found=false;
  for(let j=k;j<ch.length;j++){acc.push(j);if(norm(acc.map(n=>ch[n]).join("\n"))===want){found=true;k=j+1;break}}
  if(!found)return null;runs.push(acc)}
 if(tail&&runs.length)while(k<ch.length&&!(ch[k]||"").trim())runs[runs.length-1].push(k++);       // chunks with no Español yet at the end ride along
 return k===ch.length?runs:null}
function chunkRuns(b,v){return runsOf(chunkList(b,v),b.slides[v],v===ES)}
const slideIdx=(b,v)=>(b.slides[v]||[]).map((t,i)=>t.trim()?i:-1).filter(i=>i>=0);
// rewrite the layout from runs; a slide's own cues stay with the chunk it starts at
function setRuns(b,v,runs){const ch=chunkList(b,v),old=chunkRuns(b,v)||[],oi=slideIdx(b,v),by={};
 old.forEach((r,n)=>{const x=taps[ownKey(v,b,oi[n])];if(x!=null)by[r[0]]=x});
 (b.slides[v]||[]).forEach((_,i)=>delete taps[ownKey(v,b,i)]);
 b.slides[v]=runs.map(r=>r.map(j=>ch[j]).join("\n"));
 runs.forEach((r,n)=>{if(by[r[0]]!=null)taps[ownKey(v,b,n)]=by[r[0]]});
 storeTaps();mark();draw()}
// slides are runs of chunks; a run starts where a slide starts. Dragging a chunk onto another makes one slide of everything from the
// one to the other (the chunks between join in, the slides they cut through keep what is left over); dropping a chunk on
// the empty space sets it apart as a slide of its own.
const runsFromStarts=(starts,n)=>{const st=[...starts].filter(x=>x>=0&&x<n).sort((a,b)=>a-b);if(st[0]!==0)st.unshift(0);
 return st.map((x,k)=>Array.from({length:(k+1<st.length?st[k+1]:n)-x},(_,i)=>x+i))};
function groupChunks(b,v,a,c){const runs=chunkRuns(b,v);if(!runs||a===c)return;const n=chunkList(b,v).length,st=new Set(runs.map(r=>r[0])),ra=runs.find(r=>r.includes(a)),rc=runs.find(r=>r.includes(c));
 if(!ra||!rc||ra===rc)return;
 // the dragged chunk leaves its slide (the others stay together) and joins the slide it was dropped on, with any chunks in between
 const lo=a<c?a:rc[0],hi=a<c?rc[rc.length-1]:a;
 histPush();[...st].forEach(x=>{if(x>lo&&x<=hi)st.delete(x)});st.add(lo);if(hi+1<n)st.add(hi+1);setRuns(b,v,runsFromStarts(st,n))}
// pulled out: the slide splits where the chunk was (the first chunk of a slide just comes off by itself)
function setChunkApart(b,v,c){const runs=chunkRuns(b,v);if(!runs)return;const run=runs.find(r=>r.includes(c));if(!run||run.length<2)return;
 const n=chunkList(b,v).length,st=new Set(runs.map(r=>r[0]));histPush();st.add(c);if(c===run[0]&&c+1<n)st.add(c+1);setRuns(b,v,runsFromStarts(st,n))}
let dragChunk=null;
function endChunkDrag(){dragChunk=null;document.querySelectorAll(".chunk.dragging").forEach(x=>x.classList.remove("dragging"));
 document.querySelectorAll(".chunk.dropok,.rows.apart").forEach(x=>x.classList.remove("dropok","apart"));
 try{getSelection().removeAllRanges()}catch(e){}}
document.addEventListener("dragend",endChunkDrag);document.addEventListener("drop",()=>setTimeout(endChunkDrag,0));
// the slide viewer for a made layout: one tile per chunk, with a frame around the chunks that are one slide
// the words of a slide shrink to fit its box
function fitChunkTile(fr){const st=fr.querySelector(".cstack");if(!st)return;let f=14;fr.style.setProperty("--cf",f+"px");
 while(f>6.5&&(st.scrollHeight>fr.clientHeight-26||st.scrollWidth>fr.clientWidth-14)){f-=0.5;fr.style.setProperty("--cf",f+"px")}}
function chunkTiles(b,v,runs){const ch=chunkList(b,v),idx=slideIdx(b,v),box=$("div",{class:"tiles chunktiles","data-tb":b.name,"data-v":""});
 runs.forEach((run,s)=>{const fr=$("div",{class:"tile cslide"+(run.length>1?" multi":""),"data-b":b.name,"data-i":idx[s],style:`width:${Math.min(170+45*(run.length-1),340)}px`,title:"Click to select this slide (← / → moves it)",onclick:ev=>select(b,idx[s],ev)},
   $("span",{class:"n",text:s+1}),$("div",{class:"cstack"},...run.map(j=>{const el=$("div",{class:"chunk",draggable:"true","data-j":j,style:`--c:${secColor(b.name)}`,
    title:"Drag onto another chunk to join its slide; drop on empty space to pull it out of its slide"},$("span",{class:"ctx",text:ruleText(ch[j])}));
   el.ondragstart=e=>{dragChunk={b,v,j};el.classList.add("dragging");e.dataTransfer.effectAllowed="move";try{e.dataTransfer.setData("text/plain",ch[j])}catch(x){}};
   el.ondragend=endChunkDrag;
   el.ondragover=e=>{if(!dragChunk||dragChunk.b!==b||dragChunk.v!==v||dragChunk.j===j)return;e.preventDefault();e.stopPropagation();e.dataTransfer.dropEffect="move";el.classList.add("dropok")};
   el.ondragleave=()=>el.classList.remove("dropok");
   el.ondrop=e=>{e.preventDefault();e.stopPropagation();const d=dragChunk;endChunkDrag();if(!d||d.b!==b||d.v!==v||d.j===j)return;
    setTimeout(()=>groupChunks(b,v,d.j,j),0)};      // after the drag has ended: redrawing inside the drop leaves the drag picture behind
   return el})));
  box.append(fr)});
 requestAnimationFrame(()=>box.querySelectorAll(".cslide").forEach(fitChunkTile));
 box.ondragover=e=>{if(!dragChunk||dragChunk.b!==b||dragChunk.v!==v)return;e.preventDefault();e.dataTransfer.dropEffect="move";box.classList.add("apart")};
 box.ondragleave=e=>{if(!box.contains(e.relatedTarget))box.classList.remove("apart")};
 box.ondrop=e=>{e.preventDefault();const d=dragChunk;endChunkDrag();if(!d||d.b!==b||d.v!==v)return;setTimeout(()=>setChunkApart(b,v,d.j),0)};
 return box}
// beside it, one row a slide: when it shows, and its words as one slide
function chunkRows(b,v,runs){const idx=slideIdx(b,v),rows=$("div",{class:"rows"});
 runs.forEach((run,s)=>rows.append(editorRow(b,idx[s])));       // the words are always text you can edit: ⌥ Return splits a slide wherever the cursor is
 rows.append($("div",{class:"chunkhint",text:(v===ES?"In the slide viewer, every box is the Español for one chunk (Default slide) and a frame is one slide.":"In the slide viewer, every box is a chunk of the Default and a frame is one slide.")+" Drag a chunk onto another to join that slide (it leaves the one it was on). Drop a chunk on empty space to pull it out: the slide splits there. The words on the right are always editable: put the cursor where a slide should split and press ⌥ Return."}));
 return rows}
function groupBox(b,used){b.slides[ver]=b.slides[ver]||(isCustom(ver)?[...(b.slides[DEF]||[])]:[]);const sl=b.slides[ver];
 const cruns=isCustom(ver)?chunkRuns(b,ver):null;
 const tiles=cruns?chunkTiles(b,ver,cruns):$("div",{class:"tiles","data-tb":b.name,"data-v":""});
 if(!cruns){sl.forEach((_,i)=>tiles.append(tile(b,i)));if(!sl.length)tiles.append($("div",{class:"none",text:"No slides"}))}

 const rows=cruns?chunkRows(b,ver,cruns):$("div",{class:"rows"});
 if(!cruns){sl.forEach((_,i)=>rows.append(editorRow(b,i)));
  rows.append($("button",{class:"addrow",onclick:()=>{sl.push("");mark();draw();focusTile(b.name,sl.length-1,0)}},"+ slide"))}
 const name=$("input",{class:"gname",value:b.name,style:`width:${Math.max(6,b.name.length*1.25+1)}ch`,oninput:e=>{e.target.style.width=Math.max(6,e.target.value.length*1.25+1)+"ch"},onchange:e=>{const old=b.name,n=e.target.value.trim();if(!n||block(n)){e.target.value=old;return}
  for(const k in taps)if(k.startsWith(old+":")){taps[n+k.slice(old.length)]=taps[k];delete taps[k]}
  const ex=(S.text.timing||{}).extend||{};if(ex[old]!=null){ex[n]=ex[old];delete ex[old]}if(occ[old]!=null){occ[n]=occ[old];delete occ[old]}
  const AL=S.text.alternates||{};if(AL[old]){AL[n]=AL[old];delete AL[old]}if(altTab[old]!==undefined){altTab[n]=altTab[old];delete altTab[old]}
  b.name=n;for(const k in S.text.mapping)if(S.text.mapping[k]===old)S.text.mapping[k]=n;storeTaps();mark();draw()}});
 const core=coreList().includes(b),o=occurrences(b),lead=core&&leader(b),cand=core&&!lead&&leader(b,true);
 const where=!core?$("small",{text:used?"no lyrics on Default yet":"not matched to a section yet",title:used?"":"Not matched to a section yet. Select a section below to link these lyrics."}):
  o.length>1&&!lead?$("select",{class:"occ",title:"Which time through the song to tap along with",onchange:ev=>{
    const old=occOf(b);occ[b.name]=+ev.target.value;const nu=occOf(b);
    tapEntries().filter(x=>x.b===b).forEach(x=>{if(taps[x.key]!=null)taps[x.key]+=nu.start-old.start});
    shiftOwn(b,nu.start-old.start);storeTaps();mark();
    const el=document.querySelector(`.slidebar[data-b="${CSS.escape(b.name)}"]`);if(el)el.replaceWith(slideBar(b));refreshTaps()}},
    ...o.map((s,j)=>{const op=$("option",{value:j,text:`at bar ${Math.round(s.bar*100)/100}`});if(j===(occ[b.name]||0))op.selected=true;return op})):
  $("small",{text:"at bar "+Math.round(o[0].bar*100)/100});
 const tapUI=core&&!lead&&!isCustom(ver),open=secOpen(b.name),linked=S.sections.some(s=>S.text.mapping[s.index]===b.name);
 return $("div",{class:"section group"+(used?"":" unused")+(open?" ready":" collapsed"),"data-sec":b.name,onmouseenter:()=>{hoverPanel=b.name}},
  $("div",{class:"shead",title:open?"":"Click to open this section",onclick:e=>{if(e.target.closest("button,input,select,textarea,a,.smap,.menu"))return;setSecOpen(b.name,!secOpen(b.name))}},
   $("button",{class:"chev",title:"Open or close this section","aria-expanded":String(open),onclick:()=>setSecOpen(b.name,!secOpen(b.name))},$("span",{class:"cv",text:"▸"})),
   $("span",{class:"dot",style:`background:${secColor(b.name)}`}),
   core?$("button",{class:"sbtn secplay2","data-b":b.name,title:"Play this section from a bar before it, with its slides, to check the timing",onclick:()=>playPanel(b)},"▶"):"",name,
   core?$("span",{class:"tdone","data-b":b.name}):"",core?$("span",{class:"nowat"}):"",...(core&&isCustom(ver)?layoutTiming(b):[]),
   tapUI?$("button",{class:"sbtn",title:"Clear this section's taps and length change",onclick:()=>resetBlock(b)},"Reset"):"",
   $("span",{class:"hx"},where,$("small",{text:o.length>1?`used ${o.length}× in the song`:""})),
   $("span",{class:"mini"},$("span",{class:"lbl",text:"Plays at"}),songMap(b),linked?"":$("span",{class:"lbl",text:"nowhere yet"})),
   $("span",{class:"hx"},$("span",{style:"flex:1"}),
   core&&lead?$("span",{class:"follows",title:"Its lyrics are mostly the same as "+lead.name+"’s, so it uses that timing (moved to its own time through)"},"Timing follows "+lead.name):"",
   core&&lead?$("button",{class:"sbtn",title:"Tap this section on its own",onclick:()=>{histPush();separate().push(b.name);storeTaps();mark();draw()}},"Time separately"):"",
   core&&!lead&&cand?$("button",{class:"sbtn",title:"Use "+cand.name+"’s timing instead of its own taps",onclick:()=>{histPush();S.text.timing.separate=separate().filter(n=>n!==b.name);storeTaps();mark();draw()}},"Use "+cand.name+"’s timing"):"",
   core?selBar(b):"",
   tapUI?$("button",{class:"sbtn",title:"Move every slide in this section earlier by the snap distance",onclick:()=>shiftAll(b,-1)},"←"):"",
   tapUI?$("button",{class:"sbtn",title:"Move every slide in this section later by the snap distance",onclick:()=>shiftAll(b,1)},"→"):"",
   tapUI?$("button",{class:"sbtn",title:"Space this section's slides evenly on downbeats",onclick:()=>autofill(b)},"Autofill"):"",
   tapUI?$("button",{class:"sbtn",title:"Each slide that isn't tapped yet comes 1 bar after the one before it (start by tapping the first)",onclick:()=>autoStep(b,1)},"Auto 1 bar"):"",
   tapUI?$("button",{class:"sbtn",title:"Each slide that isn't tapped yet comes 2 bars after the one before it (start by tapping the first)",onclick:()=>autoStep(b,2)},"Auto 2 bar"):"",
   tapUI?$("button",{class:"sbtn",title:"Each slide that isn't tapped yet comes 4 bars after the one before it (start by tapping the first)",onclick:()=>autoStep(b,4)},"Auto 4 bar"):"",
   tapUI?$("button",{class:"sbtn recbtn","data-b":b.name,onclick:()=>{stopRecording();recordSection(b)}},"● Record"):"",
   core&&!alts(b).length?altAdd(b):"",
   ),moreMenu(b)),
  $("div",{class:"sbody"},$("div",{class:"sinner"},
  core?altStrip(b):"",
  ...(altTab[b.name]&&curAlt(b)?[linkRow(b),$("div",{class:"pair wide"},altTiles(b),altRows(b)),core?slideBar(b):""]:
   [linkRow(b),$("div",{class:"pair"+(core&&alts(b).length?" wide":"")},tiles,rows),core?slideBar(b):""]))))}
// ---- open / closed lyric sections: closed shows one bar (dot, play, name, tapped, where it plays) ----
// Every section starts closed. Recording opens the section it's recording and closes the one it opened before.
let openSecs=new Set(),recOpened=new Set(),recOpenName=null;
const secOpen=n=>openSecs.has(n)||recOpened.has(n);
function setSecOpen(n,on,auto){if(!auto){recOpened.delete(n);if(on)openSecs.add(n);else openSecs.delete(n)}
 else if(on)recOpened.add(n);else recOpened.delete(n);
 const c=secCard(n);if(!c)return;const open=secOpen(n);if(auto)c.dataset.anim=Date.now();if(c.classList.contains("collapsed")!==open)return updOpenAll();
 c.classList.remove("ready");c.classList.toggle("collapsed",!open);
 const ch=c.querySelector(".shead .chev");if(ch)ch.setAttribute("aria-expanded",String(open));c.querySelector(".shead").title=open?"":"Click to open this section";
 if(open){const body=c.querySelector(".sbody"),done=()=>{if(secOpen(n))c.classList.add("ready")};
  body.addEventListener("transitionend",e=>{if(e.target===body)done()},{once:true});setTimeout(done,400)}
 updOpenAll()}
function setAllOpen(on){recOpened.clear();document.querySelectorAll(".section.group[data-sec]").forEach(c=>setSecOpen(c.dataset.sec,on))}
function updOpenAll(){const b=document.getElementById("openall");if(!b)return;const any=[...document.querySelectorAll(".section.group[data-sec]")].some(c=>!c.classList.contains("collapsed"));
 b.textContent=any?"Close all":"Open all";b.dataset.on=any?"1":""}
// recording opens the section being recorded; it stays open when recording stops
// When playback should move to a lyric section's card: LEAD beats before its first tap (lyrics often come in before the section starts).
const FOLLOW_LEAD=2;
function followWant(beats){const core=coreList();let want=null,at=-Infinity;
 for(const x of S.sections){const b=block(S.text.mapping[x.index]);if(!b||!core.includes(b)||runOf(x,b)[0]<x.start-1e-6)continue;      // same lyrics straight on: not a new start
  const ts=blockTimes(b,DEF).filter(t=>t!=null),first=ts.length?anchor(x,b)+(Math.min(...ts)-occOf(b).start):x.start,t=first-FOLLOW_LEAD;
  if(t<=beats+1e-6&&t>=at){at=t;want=b.name}}
 return want}
// keep the card that's taking over at a steady place on screen while the one before it closes and it opens
let followTok=0,followUntil=0;
function followCard(name){const tok=++followTok,m=document.getElementById("main"),t0=performance.now();followUntil=t0+700;
 if(/^(TEXTAREA|INPUT)$/.test((document.activeElement||{}).tagName||""))return;
 const step=now=>{if(tok!==followTok)return;const c=secCard(name);if(!c)return;
  const band=document.querySelector(".band"),top=(band?band.getBoundingClientRect().bottom:m.getBoundingClientRect().top)+12,d=c.getBoundingClientRect().top-top;
  if(Math.abs(d)>1)m.scrollTop+=d*0.22;
  if(now-t0<650||Math.abs(d)>2)requestAnimationFrame(step)};
 requestAnimationFrame(step)}
document.addEventListener("wheel",()=>{followTok++},{passive:true});document.addEventListener("touchmove",()=>{followTok++},{passive:true});
// recording opens the section being recorded, and playing follows the section it's in; each hands over to the next at one pace
function syncRecOpen(){let want=rec&&rec.b?rec.b.name:null;
 if(!want&&(playing||starting)&&!rec){if(panelPlay&&block(panelPlay))want=panelPlay;else if(playing)want=followWant(beatsNow())}      // playing: follow the lyrics
 if(want===recOpenName||(!want&&(playing||starting)&&!rec))return;const prev=recOpenName;recOpenName=want;
 if(!want)return;if(prev&&prev!==want&&recOpened.has(prev))setSecOpen(prev,false,true);
 if(!secOpen(want))setSecOpen(want,true,true);
 if(rec||playing||starting)followCard(want)}
// ---- alternate lyrics: other slides for a section, for a time through that sings it differently ----
// Each alternate's slides point at the original chunk they come from, so they keep its timing.
let altTab={};                               // lyric section -> the alternate open on its card (absent: Original)
const alts=b=>((S.text.alternates=S.text.alternates||{})[b.name]=S.text.alternates[b.name]||[]);
const altAt=()=>((S.text.timing=S.text.timing||{}).alt_at=S.text.timing.alt_at||{});
function altOne(b){return (b.slides[DEF]||[])}
function altName(b,start,title){const n=(prompt(title,start||"")||"").trim().slice(0,40);if(!n)return null;
 if(n.includes("·")){alert("Leave out the “·” in the name.");return null}
 if(alts(b).some(a=>a.name.toLowerCase()===n.toLowerCase()&&a.name!==start)){alert("“"+b.name+"” already has an alternate called “"+n+"”.");return null}return n}
function altAdd(b,chip){const L=alts(b),cur=altTab[b.name]||null;
 return $("button",{class:chip?"mixchip newmix":"sbtn",title:"Other slides for this section, for a time through that sings it differently. It starts as a copy of "+(cur?"“"+cur+"”":"the original")+".",onclick:()=>{
   const n=altName(b,"",cur?"Name the new alternate (copied from “"+cur+"”)":"Name the alternate (e.g. Last time)");if(!n)return;histPush();
   const from=cur&&L.find(a=>a.name===cur);
   L.push({name:n,slides:from?JSON.parse(JSON.stringify(from.slides)):altOne(b).map((t,i)=>({src:i,text:t})).filter(x=>x.text.trim())});
   altTab[b.name]=n;mark();keepSection(b.name,draw)}},"+ Alternate")}
// version colours: the Original grey, each alternate its own (chips and the where-it-plays track match)
// (alternates skip colours too close to the section's own, so they never look like the Original)
const ALTC=["#b9771f","#23806f","#a83f6c","#3d6fb0","#6d3fc4","#7a8a2a"];
const rgbOf=h=>{const m=/^#?([0-9a-f]{6})$/i.exec(String(h||"").trim());if(!m)return null;const n=parseInt(m[1],16);return[n>>16,(n>>8)&255,n&255]};
function altColor(b,v){const own=secColor(b.name);if(!v)return own;const o=rgbOf(own);
 const pal=ALTC.filter(c=>{const q=rgbOf(c);return !o||Math.hypot(q[0]-o[0],q[1]-o[1],q[2]-o[2])>110});
 const i=alts(b).findIndex(a=>a.name===v);return (pal.length?pal:ALTC)[Math.max(0,i)%(pal.length||ALTC.length)]}
// the versions as chips (like Stem Mix's mixes), then the song with each time through these lyrics play
function altStrip(b){const L=alts(b),cur=altTab[b.name]||null;if(!L.length)return null;
 const o=occurrences(b),uses=v=>o.filter(s=>versionAt(b,s)===v).length;
 const chip=(v,label)=>{const on=(cur||"")===v,n=uses(v),c=altColor(b,v);
  return $("button",{class:"mixchip altchip"+(on?" cur":""),"aria-pressed":on?"true":"false",style:`background:${c};border-color:${c}`,
   title:(v?"Open “"+v+"”":"Open the original slides")+(n?" · plays "+n+"×":" · not played anywhere yet"),
   onclick:()=>{if(!on)keepSection(b.name,()=>{altTab[b.name]=v||null;draw()})}},label+(n?" · "+n+"×":""))};
 return $("div",{class:"altstrip"},
  $("div",{class:"mixchips"},$("span",{class:"lbl",text:"Lyrics"}),chip("","Original"),...L.map(a=>chip(a.name,a.name)),altAdd(b,true),
   cur?$("span",{class:"mixsep"}):"",cur?altButtons(b):"",
   $("span",{class:"lbl althint",title:"An arrangement can still pick another version for a part.",text:"Click a time through in the song strip below to give it "+(cur?"“"+cur+"”":"the Original")+"."})))}
const curAlt=b=>{const a=alts(b).find(x=>x.name===altTab[b.name]);if(!a)altTab[b.name]=null;return a||null};
// the alternate's slides as they'll show (its own chunks). On Default each tile
// lights up with the original slide it takes its timing from.
function altTiles(b){const a=curAlt(b),box=$("div",{class:"tiles alttiles","data-tb":b.name,"data-v":a.name});box.append(...altTileEls(b,a));return box}
// an alternate's slides as tiles (data-ai: its own slide number)
function altTileEls(b,a){const kept=a.slides.filter(x=>(x.text||"").trim()),out=[];
 const tl=(i,txt)=>$("div",{class:"tile alt","data-b":b.name,"data-ai":i,title:"“"+a.name+"”"},$("span",{class:"n",text:i+1}),$("div",{class:"txt",style:"white-space:pre-line",text:ruleText(txt)}));
 kept.forEach((x,i)=>out.push(tl(i,x.text)));
 if(!kept.length)out.push($("div",{class:"none",text:"No slides"}));return out}
// which version a time through plays in the editor: the default set under Plays at ("" = the original)
function versionAt(b,s){const v=((S.text.timing||{}).alt_at||{})[s.index]||"";return v&&alts(b).some(a=>a.name===v)?v:""}
// the alternate's slide showing when the original's slide i is up: the last one it keeps at or before i
// (a slide it leaves out holds the one before it, as the export does)
function altIndex(b,v,i){const a=alts(b).find(x=>x.name===v);if(!a||i<0)return -1;let j=-1;
 a.slides.filter(x=>(x.text||"").trim()).forEach((x,k)=>{if(x.src<=i)j=k});return j<0?-1:j}
// show version v's slides in a card's tile viewer (playback switches it to the version playing)
function showTiles(b,v){document.querySelectorAll(".tiles[data-tb]").forEach(box=>{if(box.dataset.tb!==b.name||box.dataset.v===v)return;
 const a=v&&alts(b).find(x=>x.name===v);box.innerHTML="";box.dataset.v=v;
 if(a)box.append(...altTileEls(b,a));else{(b.slides[ver]||[]).forEach((_,i)=>box.append(tile(b,i)));refreshTaps()}})}
// Rename / Delete for the open alternate, at the right end of the song strip's row
function altButtons(b){const a=curAlt(b);if(!a)return null;const AT=altAt(),L=alts(b);
 return $("span",{class:"altbtns"},
  $("button",{class:"sbtn",onclick:()=>{const nn=altName(b,a.name,"Rename the alternate");if(!nn||nn===a.name)return;histPush();
    for(const k in AT)if(AT[k]===a.name&&S.text.mapping[k]===b.name)AT[k]=nn;a.name=nn;altTab[b.name]=nn;mark();keepSection(b.name,draw)}},"Rename"),
  $("button",{class:"sbtn del",onclick:()=>{if(!confirm("Delete the “"+a.name+"” alternate of "+b.name+"? Times through that use it go back to the original."))return;histPush();
    S.text.alternates[b.name]=L.filter(z=>z!==a);for(const k in AT)if(AT[k]===a.name&&S.text.mapping[k]===b.name)delete AT[k];altTab[b.name]=null;mark();keepSection(b.name,draw)}},"Delete alternate"))}
// an alternate's slides where the reflow editor sits: edit the words, Leave out / Put back
function altRows(b){const a=curAlt(b),one=altOne(b),byi={};a.slides.forEach(x=>byi[x.src]=x);
 const toggle=i=>{histPush();if(byi[i])a.slides=a.slides.filter(x=>x.src!==i);else{a.slides.push({src:i,text:one[i]});a.slides.sort((p,q)=>p.src-q.src)}mark();keepSection(b.name,draw)};
 const kept=a.slides.map(x=>x.src),lastKept=kept.length?Math.max(...kept):-1;
 const tagOf=(i,x)=>!x?["left out","out"]:norm(x.text)!==norm(one[i])?["words changed","ch"]:i===lastKept&&lastKept<one.length-1?["held until the next section",""]:["",""];
 const box=$("div",{class:"rows altrows"});
 one.forEach((t,i)=>{if(!t.trim())return;const x=byi[i],[tg,tc]=tagOf(i,x);
  const tag=$("span",{class:"alttag "+tc,text:tg});
  const row=$("div",{class:"altrow"+(x?"":" out")+(tc==="ch"?" changed":"")},
   $("span",{class:"lbl mono",text:String(i+1)}),
   x?$("input",{class:"txt",value:x.text,"aria-label":"Slide "+(i+1)+" in "+a.name,onchange:e=>{x.text=e.target.value;mark();
     const [g,c]=tagOf(i,x);tag.textContent=g;tag.className="alttag "+c;row.classList.toggle("changed",c==="ch");
     const tb=document.querySelector(`.tiles[data-tb="${CSS.escape(b.name)}"]`);if(tb&&tb.dataset.v===a.name){tb.innerHTML="";tb.append(...altTileEls(b,a))}}}):$("s",{text:t}),
   tag,$("button",{class:"sbtn",onclick:()=>toggle(i)},x?"Leave out":"Put back"));
  box.append(row)});
 box.append($("div",{class:"lbl",text:"Every slide keeps the original's timing, so nothing needs tapping."}));
 return box}
// what each tab still needs: ok (green ✓), miss (amber !), opt (optional, nothing needed). Read from the song as edited.
function tabState(k){const ok=n=>({st:"ok",note:n}),miss=n=>({st:"miss",note:n}),opt=n=>({st:"opt",note:n});
 if(k==="song"){const sr=S.set_refs||[],none=sr.filter(x=>!x.reference);
  if(!S.sections.length)return miss("No sections yet");
  if(sr.length&&sr[0].arrangement==="The song itself"&&none.length)      // a song made of Live projects: each plays its own reference
   return miss(none.length+" of its sets ha"+(none.length>1?"ve":"s")+" no reference track");
  return ok((S.origin&&S.origin[0]?S.origin[0]+" · ":"")+S.sections.length+" section"+(S.sections.length>1?"s":""))}
 if(k==="tracks"){const r=refChoice(),sr=S.set_refs||[],n=((S.custom&&S.custom.tracks)||[]).length,more=n?" · "+n+" custom track"+(n>1?"s":""):"";
  if(sr.length&&sr[0].arrangement==="The song itself"&&!r.file)return ok("Each set plays its own reference track"+more);
  return r.file?ok("Reference: "+String(r.file).split("/").pop()+more):miss("No reference recording chosen yet"+more)}
 if(k==="stems"){const real=(S.stems||[]).filter(x=>!x.reference);
  if(!S.made&&!real.length)return miss("No stems in the MultiTracks folder");
  const ms=(S.settings&&S.settings.mixes)||[],def=S.settings&&S.settings.default_mix;
  if(!ms.length)return miss("No mix yet. Every song should have one: + New mix");
  if(!def||!ms.some(m=>m.name===def))return miss("No default mix: services that don't pick one play it with none");
  return ok(ms.length+" mix"+(ms.length>1?"es":"")+" · ★ "+def)}
 if(k==="lyrics"){const bl=S.text&&S.text.blocks||[];
  if(!bl.length)return miss("No lyrics yet");
  if(!hasTiming())return miss("Lyric timing not tapped, so no lyric cues");
  return ok("Lyrics and timing done")}
 if(k==="arrange"){const n=((S.settings&&S.settings.arrangements)||[]).length;
  return n?ok(n+" arrangement"+(n>1?"s":"")+" besides the song as downloaded"):opt("Optional: the song as downloaded is always there")}
 return opt("")}
// each tab opens small: the line-up closed, the section sheet on one row, How recording works closed
function goTab(k){if(k===tab||!S)return;stop();stopSolo();solo=null;alStop();LINE_T=null;lineOpen=null;sheetAll=false;songOpen={};howtoOpen=false;if(ctRec)ctFinishRun(false,true);ctStop(true);tab=k;draw()}
// the app's banner asks for a tab (Song setup → the tab that needs work)
window.addEventListener("message",e=>{const d=e.data;if(e.source!==window.parent||!d||d.tb!=="goTab")return;
 const k=tabId(d.tab);if(k)goTab(k)});
// tab names: "reference" and "custom" (before the Song and Tracks tabs) open Tracks, where the reference and custom tracks are now
const TABS=[["song","Song"],["tracks","Tracks"],["stems","Stem Mix"],["lyrics","Lyrics"],["arrange","Arrangements"]];
function tabId(k){k={reference:"tracks",custom:"tracks"}[k]||k;return TABS.some(x=>x[0]===k)?k:null}
const onRefTab=()=>tab==="song"||tab==="tracks";
function header(m){m.append($("div",{class:"crumb",text:"Song editor"}));
 const lyr=tab==="lyrics",emb=document.documentElement.classList.contains("embed");
 const tabs=$("div",{class:"tabs"},...TABS.map(([k,l])=>
  {const t=tabState(k);return $("span",{class:tab===k?"on":"",title:l+": "+t.note,onclick:()=>goTab(k)},
   $("i",{class:"tmark "+t.st,"aria-label":t.st==="ok"?"done":t.st==="miss"?"needs something":"optional"}),l)}));
 // in the app, the title bar above holds Import, Export, Save and Save & build; this row is the tabs, then
 // undo and redo, always in the same place (greyed out on a tab with nothing to undo)
 if(emb){const u=undoFor(),ids=lyr?["undobtn","redobtn"]:onRefTab()?["refundo","refredo"]:["tbundo","tbredo"];
  m.append($("header",{},tabs,$("span",{style:"flex:1"}),
   $("span",{class:"status",id:"status",text:(tab==="arrange"?arrDirty:(dirty||settingsDirty))?"Unsaved changes":""}),
   $("button",{id:ids[0],title:"Undo (⌘Z)",onclick:u.undo||(()=>{}),...(u.canUndo?{}:{disabled:""})},"↶"),
   $("button",{id:ids[1],title:"Redo (⇧⌘Z)",onclick:u.redo||(()=>{}),...(u.canRedo?{}:{disabled:""})},"↷")));
  m.append(songStrip());tellState();return}
 m.append($("header",{},emb?tabs:$("h2",{text:S.title}),emb?$("span",{style:"flex:1"}):"",
  lyr?importMenu():"",
  tab==="arrange"?$("button",{title:"Undo (⌘Z)",onclick:arrUndo,...(arrPos<=0?{disabled:""}:{})},"↶"):"",
  tab==="arrange"?$("button",{title:"Redo (⇧⌘Z)",onclick:arrRedo,...(arrPos>=arrHist.length-1?{disabled:""}:{})},"↷"):"",
  onRefTab()?$("button",{id:"refundo",title:"Undo (⌘Z)",onclick:()=>refGo(-1),...(refPos<=0?{disabled:""}:{})},"↶"):"",
  onRefTab()?$("button",{id:"refredo",title:"Redo (⇧⌘Z)",onclick:()=>refGo(1),...(refPos>=refHist.length-1?{disabled:""}:{})},"↷"):"",
  lyr&&S.text?$("button",{id:"undobtn",title:"Undo (⌘Z)",onclick:undo,...(hpos<=0?{disabled:""}:{})},"↶"):"",
  lyr&&S.text?$("button",{id:"redobtn",title:"Redo (⇧⌘Z)",onclick:redo,...(hpos>=hist.length-1?{disabled:""}:{})},"↷"):"",
  songMenu(),
  $("span",{class:"status",id:"status",text:(tab==="arrange"?arrDirty:(dirty||settingsDirty))?"Unsaved changes":""}),
  exportMenu(),
  $("button",{onclick:saveAll,title:"Save everything in this song (⌘S)"},"Save"),
  $("button",{class:"primary",...(canBuild()?{}:{disabled:""}),onclick:buildAll,title:canBuild()?"Save, then build the Live sets and the ProPresenter file":buildWhy()},"Save & build")));
 if(!emb)m.append(tabs);
 if(tab!=="song")m.append(songStrip())}
// this tab's undo and redo, for the tab row
function undoFor(){if(tab==="arrange")return {undo:arrUndo,redo:arrRedo,canUndo:arrPos>0,canRedo:arrPos<arrHist.length-1};
 if(onRefTab())return {undo:()=>refGo(-1),redo:()=>refGo(1),canUndo:refPos>0,canRedo:refPos<refHist.length-1};
 if(tab==="lyrics"&&S.text)return {undo,redo,canUndo:hpos>0,canRedo:hpos<hist.length-1};
 return {}}
// what the app's title bar shows for this song: unsaved changes, whether it can build, the last build
let toldState="";
function tellState(){if(window.parent===window)return;
 const st={tb:"edState",dirty:!!(tab==="arrange"?arrDirty:(dirty||settingsDirty)),canBuild:canBuild(),why:canBuild()?"":buildWhy(),template:!!S.template,
  built:S.builds&&S.builds.length?S.builds[S.builds.length-1]:"",made:!!S.made,hasText:!!S.text,tab};
 const k=JSON.stringify(st);if(k===toldState)return;toldState=k;try{parent.postMessage(st,"*")}catch(e){}}
// the app's title bar asks for Import, Export, Save, Save & build, or ⋯ (Rename song)
let barMenu=null;
function openBarMenu(which,right){if(barMenu)barMenu.remove();
 const wrap=which==="import"?importMenu():which==="more"?songMenu():exportMenu();if(!wrap)return;
 wrap.classList.add("barmenu");wrap.style.right=(right||16)+"px";barMenu=wrap;document.body.append(wrap);
 const b=wrap.querySelector(":scope>button");if(b)b.style.display="none";wrap.classList.add("open")}
window.addEventListener("message",async e=>{const d=e.data;if(e.source!==window.parent||!d)return;
 if(d.tb==="look"){document.getElementById("theme").textContent=d.css;Object.assign(GROUP_COLORS,d.colors);if(S)draw();return}    // Settings > Colors
 if(d.tb==="barMenu"){if(d.which==="import"&&tab!=="lyrics")goTab("lyrics");openBarMenu(d.which,d.right)}
 else if(d.tb==="save")saveAll().then(()=>tellState());
 else if(d.tb==="build"){if(canBuild())buildAll()}});
// the same facts about the song at the top of every tab
function songStrip(){const n=S.numerator||4,chip=(k,v,t)=>$("div",t?{class:"chipinfo",title:t}:{class:"chipinfo"},$("span",{text:k}),$("b",{text:v}));
 const bars=S.made?S.made.sections.reduce((t,x)=>t+x.bars,0):Math.round(S.length/n);
 return $("div",{class:"chips songstrip"},chip("Key",S.key||"?"),chip("BPM",S.made&&(S.made.denominator||4)===8?S.made.bpm+" ♪":String(S.bpm)),chip("Meter",S.meter||n+"/4"),chip("Bars",String(bars)),filesChip(chip),
)}
// Files: where the audio the set plays lives (the open arrangement's own set, on Arrangements; else the song's set)
function filesChip(chip){const F=S.files||{},a=tab==="arrange"&&typeof arrSel==="number"?(allArrs()[arrSel]||{}):{};
 const f=a.set&&F[a.set]||F[""];
 if(!f)return chip("Files",S.made?"Made in Bridgework":"—",S.made?"A click and guide Bridgework makes from the sections you set":(S.origin&&S.origin[1])||"");
 const top=[...f.folders].sort((x,y)=>y[1]-x[1])[0];
 const where=f.folder||(top?top[0]+" + "+(f.folders.length-1)+" more":"No audio");
 const tip="Library/"+S.folder_path+"\n"+f.set+" plays "+f.files+" file"+(f.files===1?"":"s")+(f.missing?", "+f.missing+" missing":"")+":\n"+f.folders.map(([d,n])=>"• "+d+" ("+n+")").join("\n")+
  (S.origin&&S.origin[0]?"\n\n"+S.origin[0]+": "+S.origin[1]:"");
 const last=f.folders.length?f.folders[f.folders.length-1][0]:"";       // the last folder in the list above
 const c=chip("Files",where+(f.missing?" · "+f.missing+" missing":""),tip+(last?"\n\nClick to open "+last+" in Finder":""));
 const open=last;
 if(last){c.classList.add("chiplink");c.setAttribute("role","button");c.tabIndex=0;
  const go=async()=>{try{const r=await fetch("api/reveal",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({path:open})});
   const j=await r.json();if(!r.ok)throw new Error(j.error||"Couldn't open it");if(j.message)alert(j.message)}catch(e){alert(e.message)}};
  c.onclick=go;c.onkeydown=e=>{if(e.key==="Enter"||e.key===" "){e.preventDefault();go()}}}
 return c}
// the ⋯ menu at the end of the banner: things that apply to the whole song but aren't needed often
function songMenu(){if(!S.made)return "";const wrap=$("div",{class:"menu"});
 wrap.append($("button",{class:"sbtn",title:"More",onclick:e=>{e.stopPropagation();wrap.classList.toggle("open")}},"⋯"),
  $("div",{class:"items"},$("button",{onclick:()=>{wrap.classList.remove("open");renameSong()},title:"Its title, folder and built sets"},"Rename song…")));return wrap}
// a custom song's title is the song's name everywhere, so the app renames its folder and sets too
async function renameSong(name){if(!S.made||!(await saveAll()))return;
 if(window.parent!==window)parent.postMessage({tb:"renameSong",name:name||null},"*");
 else{const v=name||(prompt("New name for this song:",S.title)||"").trim();if(v&&v!==S.title)madeApply(E=>{E.title=v})}}
// Export: one thing at a time. (Save & build makes the lot.)
function exportMenu(){const wrap=$("div",{class:"menu exportmenu"});
 const item=(label,why,go)=>$("button",{...(why?{disabled:"",title:why}:{}),onclick:e=>{e.stopPropagation();wrap.classList.remove("open");go()}},label,why?$("small",{text:why}):"");
 const real=S.stems.some(x=>!x.reference),noAudio=real?"":"This song has no tracks";
 wrap.append($("button",{title:"Make one of this song's files","aria-haspopup":"true",onclick:e=>{e.stopPropagation();const was=wrap.classList.contains("open");document.querySelectorAll(".menu.open").forEach(x=>x.classList.remove("open"));if(!was)wrap.classList.add("open")}},"Export ▾"),
  $("div",{class:"items"},
   item("Reference: full band…",noAudio,()=>rhOpen("full")),
   item("Reference: your recording…",refChoice().file?"":"No recording on the Tracks tab",()=>rhOpen("recording")),
   item("Rehearsal tracks…",noAudio,()=>rhOpen("rehearsal")),
   item("Stems (AIFF)…",noAudio,()=>rhOpen("stems")),
   item("Lyrics (ProPresenter)",S.text?"":"No lyrics yet",exportPro),
   item("Español review sheet",S.text?"":"No lyrics yet",esReviewOpen),
   item("Live sets (.als)",canBuild()?"":buildWhy(),buildSets)));
 return wrap}
function canBuild(){return !!S.template&&(hasTiming()||(S.settings.arrangements||[]).some(a=>(a.sequence||[]).length)||!!S.made)}
function buildWhy(){return S.template?"Tap the lyric timing on the Lyrics tab, or add an arrangement with sections, first":"No Template.als found, so it can't build"}
// Save is the same on every tab: everything in this song
async function saveAll(){const st=document.getElementById("status");
 if(S.text&&dirty)await save();
 if(settingsDirty)await saveSettings();
 if(arrs&&arrDirty&&!(await saveArrs()))return false;
 await ctFlush();
 if(st)st.textContent="Saved";tellState();return true}
// Save & build: the whole song (once its lyric timing is tapped) and each arrangement as Live sets, and the
// ProPresenter file. Rehearsal tracks take too long for this: they're made from Export.
// Export > Live sets (.als) makes the sets alone.
const buildAll=()=>makeFiles(true),buildSets=()=>makeFiles(false);
let making=null;
// a progress bar: made once, then moved, so it slides rather than jumps
function progBar(){const fill=$("div",{class:"progfill"}),text=$("span",{}),pct=$("b",{}),time=$("span",{class:"lbl"}),
  track=$("div",{class:"progtrack",role:"progressbar","aria-valuemin":"0","aria-valuemax":"100"},fill),t0=Date.now();
 const el=$("div",{class:"prog"},$("div",{class:"progtop"},text,$("span",{style:"flex:1"}),pct),track,time);
 const clock=()=>{const s=Math.round((Date.now()-t0)/1000);time.textContent=Math.floor(s/60)+":"+String(s%60).padStart(2,"0")+" so far"};
 const timer=setInterval(clock,1000);clock();
 return {el,set(f,t){const p=Math.round(Math.max(0,Math.min(1,f))*100);fill.style.width=p+"%";pct.textContent=p+"%";track.setAttribute("aria-valuenow",p);if(t!=null)text.textContent=t},stop(){clearInterval(timer);time.textContent=time.textContent.replace("so far","in all")}}}
async function makeFiles(all){if(making||(rh&&rh.busy))return;if(soloPlay){stopSolo();solo=null}stop();apStop(true);ctStop(true);
 if(!(await saveAll()))return;arrInit();
 const jobs=[];
 if(hasTiming())jobs.push({label:arrLabel({default:true}),url:"api/build",body:{}});
 else if(S.made&&S.sections.length)jobs.push({label:arrLabel({default:true}),url:"api/arrangement/build",body:{default:true}});
 arrs.forEach(a=>{if(a.sequence.length)jobs.push({label:arrLabel(a),url:"api/arrangement/build",body:a})});
 if(!jobs.length)return;
 const bar=progBar(),title=$("h3",{text:all?"Save & build":"Live sets"}),result=$("div",{class:"runlog"});
 const hint=$("div",{class:"lbl",text:"Stay on this song until it finishes."});
 const btn=$("button",{onclick:()=>{if(!making){box.remove();return}making.stop=true;btn.disabled=true;btn.textContent="Stopping…"}},"Stop");
 const box=$("div",{id:"bwrun",class:"rhover"},$("div",{class:"rhbox",role:"dialog","aria-label":"Building"},title,bar.el,hint,result,$("div",{class:"row"},$("span",{style:"flex:1"}),btn)));
 document.body.append(box);making={stop:false};
 const log=[];let bad=0,sets=0,done=0;
 if(!S.made&&!hasTiming())log.push("No Live set for "+arrLabel({default:true})+": tap its lyric timing on the Lyrics tab first.");
 const total=jobs.length+(all&&S.text?1:0);
 const at=(f,t)=>bar.set((done+f)/total,t);
 try{for(const [i,j] of jobs.entries()){if(making.stop)break;at(0,"Building set "+(i+1)+" of "+jobs.length+": "+j.label);
   try{const x=await rhPost(j.url,j.body);sets++;log.push(x.message||("Built "+j.label))}catch(e){bad++;log.push(j.label+": "+e.message)}done++}
  if(all&&S.text&&!making.stop){at(0,"Writing the ProPresenter file");
   try{log.push((await rhPost("api/export",{})).message)}catch(e){bad++;log.push("ProPresenter file: "+e.message)}done++}
  S=await (await fetch("api/song")).json()}
 catch(e){bad++;log.push(e.message)}
 const stopped=making.stop;making=null;bar.stop();
 if(!stopped)bar.set(1,"Done");
 const made=sets+(sets===1?" set":" sets");
 const msg=stopped?"Stopped after building "+made:bad?"Built "+made+"; "+bad+(bad===1?" step failed":" steps failed"):"Built "+made;
 title.textContent=msg;hint.remove();result.append(...[...new Set(log)].map(t=>$("div",{text:t})));btn.disabled=false;btn.textContent="Close";
 if(sets)btn.before(showBtn("Bridgework"));
 lastBuild=arrBuild={msg,log:log.join("\n"),ok:!bad&&!stopped};
 draw();tellApp();const s2=document.getElementById("status");if(s2)s2.textContent=msg}
function draw(){const m=document.getElementById("main");if(onRefTab())refInit();const y=m.scrollTop;
 if(tab==="stems"||tab==="song"){drawStems();return}
 m.innerHTML="";header(m);
 if(tab==="arrange"){drawArrange(m);m.scrollTop=y;return}
 if(tab==="tracks"){drawCustom(m);m.scrollTop=y;return}
 if(pcList!==null)m.append(pcPanel());
 if(LINK)m.append(linkPanel());
 if(CLIP)m.append(clipPanel());
 if(!S.text){m.append($("p",{class:"empty",text:"No lyrics yet. Use Import to bring in this song's lyrics."}));return}
 drawLyrics(m);m.scrollTop=y}
// ---- the lyric editor: tap timing on top, then the song, then the slides ---------
let howtoOpen=false;             // the Lyrics tab's How recording works: for this visit to the tab
let PRE=2;try{PRE=+localStorage.getItem("tb.preroll")||2}catch(e){}
// Quick: record only the lyric sections that still need taps; straight on only into the very next
// part, otherwise stop and jump there with the pre-roll. Complete: straight through from the playhead.
let LMODE="quick";try{LMODE=localStorage.getItem("tb.lyrmode")==="complete"?"complete":"quick"}catch(e){}
function separate(){const t=S.text.timing=S.text.timing||{};return t.separate=t.separate||[]}
// A lyric section that's a variant of an earlier one (as many slides, at least half of them the same:
// CHORUS 1 / CHORUS 2 with a changed first line) uses that one's timing, unless it's timed separately.
function leader(b,evenIfSeparate){if(!b||(!evenIfSeparate&&separate().includes(b.name)))return null;
 const words=x=>(x.slides[DEF]||[]).filter(t=>t.trim()).map(norm),mine=words(b);if(!mine.length)return null;
 const core=coreList(),i=core.indexOf(b);
 for(let j=0;j<i;j++){const a=core[j],theirs=words(a);if(theirs.length!==mine.length)continue;
  if(mine.filter((t,k)=>t===theirs[k]).length*2>=mine.length)return leader(a)||a}
 return null}
// copy each leader's taps onto its followers, measured from their own time through
function syncFollowers(){coreList().forEach(b=>{const a=leader(b);if(!a)return;const d=occOf(b).start-occOf(a).start;
 (b.slides[DEF]||[]).forEach((t,i)=>{const kb=keyFor(b,i);if(!kb)return;const ka=a.name+kb.slice(b.name.length);if(taps[ka]!=null)taps[kb]=taps[ka]+d;else delete taps[kb]});
})}
let Q=null, taps=null, sel=null, ptr=0, AC=null, chosen=null, chosenKey="", playing=null, posBeats=0, mix=null, mixKey="", refBuf={}, out=null;
let occ={};   // lyric section -> index (into its occurrences) of the one being tapped
function coreList(){const order=[];S.sections.forEach(s=>{const n=S.text.mapping[s.index];const b=block(n);
  if(b&&(b.slides[DEF]||[]).some(t=>t.trim())&&!order.includes(b))order.push(b)});return order}
function occurrences(b){return S.sections.filter(s=>S.text.mapping[s.index]===b.name)}
function occOf(b){const o=occurrences(b);return o[Math.min(occ[b.name]||0,o.length-1)]}
function tapEntries(){const out=[];coreList().filter(b=>!leader(b)).forEach(b=>{const sec=occOf(b);
  (b.slides[DEF]||[]).filter(t=>t.trim()).forEach((t,k)=>out.push({b,sec,k,text:t,key:b.name+":"+k}))});return out}
// the tap key of chunk i of block b (empty slides aren't tapped)
function keyFor(b,i){const sl=b.slides[DEF]||[];if(!(sl[i]||"").trim())return null;let k=0;for(let j=0;j<i;j++)if((sl[j]||"").trim())k++;return b.name+":"+k}
const norm=t=>(t||"").toLowerCase().replace(/[^a-z0-9 ]/g,"").replace(/\s+/g," ").trim();
// when each slide of version v shows (beats in the tapped occurrence; null = not tapped).
// the times a layout's slides show: the chunks' (Default), a layout's own cues where it has them, else the chunks' times it starts at
function blockTimes(b,v){const one=b.slides[DEF]||[];const t1=one.map((t,i)=>{const k=keyFor(b,i);return k&&taps[k]!=null?taps[k]:null});
 if(v===DEF)return t1;
 if(ownHas(b,v))return (b.slides[v]||[]).map((_,k)=>{const x=taps[ownKey(v,b,k)];return x!=null?x:null});return layoutTimes(b,v)}      // its own cues, else the chunks' times; none: needs timing
const sl=b=>b.slides[ver]||[];
function loadTaps(){taps={};const bt=(S.text.timing||{}).blocks||{};
 coreList().forEach(b=>{const t=bt[b.name];if(!t)return;const o=occurrences(b);const i=Math.max(0,o.findIndex(s=>String(s.index)===String(t.section)));
  occ[b.name]=i;const sec=o[i];(t.offsets||[]).forEach((x,k)=>{if(x!=null)taps[b.name+":"+k]=sec.start+x})});
 const ow=(S.text.timing||{}).own||{};for(const v in ow)for(const bn in ow[v]){const b=block(bn);if(!b||!coreList().includes(b)||!b.slides[v])continue;const sec=occOf(b);
  (ow[v][bn].offsets||[]).forEach((x,k)=>{if(x!=null)taps[ownKey(v,b,k)]=sec.start+x})}
 syncFollowers()}
function storeTaps(){histSoon();syncFollowers();const blocks={};const sep=separate().filter(n=>block(n));
 const E=coreList().flatMap(b=>(b.slides[DEF]||[]).map((t,i)=>keyFor(b,i)).filter(Boolean).map(key=>({b,key})));
 coreList().forEach(b=>{const mine=E.filter(e=>e.b===b);if(mine.length&&mine.some(e=>taps[e.key]!=null)){const sec=occOf(b);
  blocks[b.name]={offsets:mine.map(e=>taps[e.key]!=null?taps[e.key]-sec.start:null),section:String(sec.index)}}});
 const own={};Object.keys(taps).forEach(k=>{if(k[0]!=="@"||taps[k]==null)return;let a;try{a=JSON.parse(k.slice(1))}catch(e){return}
  const [v,bn,i]=a,b=block(bn);if(!b||!b.slides[v]||!coreList().includes(b))return;const sec=occOf(b);
  const o=(own[v]=own[v]||{})[bn]=own[v][bn]||{offsets:b.slides[v].map(()=>null),section:String(sec.index)};if(i<o.offsets.length)o.offsets[i]=taps[k]-sec.start});
 const dflt=(S.text.timing&&S.text.timing.default_layout)||null,at=(S.text.timing&&S.text.timing.alt_at)||null;          // which version each time through plays (Plays at)
 S.text.timing={blocks,slides:{},blank:{},extend:(S.text.timing&&S.text.timing.extend)||{},reference_offset:refOff(),read_ahead:readAhead(),separate:sep};
 if(at&&Object.keys(at).length)S.text.timing.alt_at=at;if(dflt)S.text.timing.default_layout=dflt;if(Object.keys(own).length)S.text.timing.own=own}
function readAhead(){return (S.text.timing&&S.text.timing.read_ahead)||0}
function refOff(){const r=(S.settings&&S.settings.reference)||{};return r.offset!=null&&r.file?r.offset:((S.text&&S.text.timing&&S.text.timing.reference_offset)||0)}
const fmt=b=>{if(b==null)return"—";const n=S.numerator||4,bar=Math.floor(b/n)+1,beat=b-(bar-1)*n;return bar+"."+(Math.floor(beat)+1)+(beat%1?"½":"")};
function beatsNow(){if(!playing)return posBeats;const t=playing.offset+(AC.currentTime-playing.at)-(AC.outputLatency||0);return Math.max(0,t*S.bpm/60)}
// Stems are summed into one buffer as they load (32 stems would not fit in memory
// one by one); the reference recording stays separate so it can be offset.
// Every file gets a minute: one that's missing, unreadable or stuck (Google Drive still
// fetching it) is skipped with a note, and playback goes on without it.
const LOAD_TIMEOUT=60000;
const stemName=f=>f.replace(/^ref:(Bridgework\/Reference\/)?/,"").replace(/^custom:/,"").split("/").pop().replace(/\.(wav|aiff?|mp3|m4a|flac)$/i,"");
async function decode(f){const ac=new AbortController(),t=setTimeout(()=>ac.abort(),LOAD_TIMEOUT);let x;
 try{const r=await fetch("audio?file="+encodeURIComponent(f),{signal:ac.signal});
  if(!r.ok){let m="";try{m=(await r.json()).error}catch(e){}throw new Error(r.status===404?"file not found":m||"error "+r.status)}
  x=await r.arrayBuffer()}
 catch(e){throw e.name==="AbortError"?new Error("didn't load within a minute (still downloading from Google Drive?)"):e}
 finally{clearTimeout(t)}
 try{return await AC.decodeAudioData(x)}catch(e){throw new Error("not an audio file the browser can read")}}
// where loading progress and problems show: the tab's own status line
function loadStatus(t){const el=["tapstatus","ctstatus","status"].map(i=>document.getElementById(i)).find(Boolean);if(el)el.textContent=t}
let stemFails=[];
// one load at a time: pressing Play again while the stems load must not start a second copy
let loadP=null,starting=false,playGen=0;
function loadAudio(){if(!loadP)loadP=loadAudioNow().finally(()=>{loadP=null});return loadP}
async function loadAudioNow(){if(!AC)AC=new (window.AudioContext||window.webkitAudioContext)();
 if(!out){const comp=AC.createDynamicsCompressor();comp.threshold.value=-6;comp.ratio.value=8;out=AC.createGain();out.connect(comp);comp.connect(AC.destination)}
 if(AC.state==="suspended")AC.resume();
 const stems=chosen.filter(f=>!f.startsWith("ref:")).sort();const key=stems.join("|");
 if(key!==mixKey){mix=null;mixKey="";stemFails=[];let n=0;
  for(const f of stems){n++;loadStatus(`Loading stems ${n} of ${stems.length}: ${stemName(f)}…`);let buf;
   try{buf=await decode(f)}catch(e){stemFails.push(stemName(f)+" ("+e.message+")");continue}
   if(!mix)mix=AC.createBuffer(2,buf.length,buf.sampleRate);
   for(let c=0;c<2;c++){const src=buf.getChannelData(Math.min(c,buf.numberOfChannels-1)),dst=mix.getChannelData(c);const L=Math.min(src.length,dst.length);for(let i=0;i<L;i++)dst[i]+=src[i]}}
  mixKey=key}
 const fails=[...stemFails];
 for(const f of chosen.filter(f=>f.startsWith("ref:")))if(!refBuf[f]){loadStatus("Loading the reference: "+stemName(f)+"…");
  try{refBuf[f]=await getBuf(f)}catch(e){fails.push("the reference "+stemName(f)+" ("+e.message+")")}}
 out.gain.value=stems.length>1?Math.min(1,1.6/Math.sqrt(stems.length)):1;
 loadStatus(fails.length?"Playing without "+fails.join(", ")+". Reload the song to try again.":"")}
// play from fromBeats; with clickTo, count in (a click a beat) through the last bar before it
let panelPlay=null,panelStop=null;       // a section's own Play: which one, and the beat it stops at
async function play(fromBeats,clickTo,until,owner){stop();panelPlay=owner||null;panelStop=until==null?null:until;const my=++playGen;starting=true;refreshTaps();
 try{await loadAudio()}finally{if(my===playGen)starting=false}
 if(my!==playGen)return;                         // stopped (or started again) while the stems loaded
 const off=Math.max(0,fromBeats*60/S.bpm);const at=AC.currentTime+0.08;
 if(clickTo!=null)countIn(at,fromBeats,clickTo);
 const bufs=[];if(mix&&mixKey)bufs.push([mix,off]);
 chosen.filter(f=>f.startsWith("ref:")).forEach(f=>bufs.push([refBuf[f],off+refEff()]));
 const gaps=fillGaps()?refGaps():null;
 const srcs=bufs.map(([b,o],k)=>{const s=AC.createBufferSource();s.buffer=b;
  if(gaps&&k===0&&mixKey){const g=AC.createGain(),inGap=t=>gaps.some(([a,z])=>t>=a&&t<z);g.gain.setValueAtTime(inGap(off)?1:0,at);       // the stems only where the
   for(const [a,z] of gaps){if(z<=off)continue;if(a>off){g.gain.setValueAtTime(0,at+a-off-0.03);g.gain.linearRampToValueAtTime(1,at+a-off)}       // reference has nothing
    g.gain.setValueAtTime(1,at+z-off-0.03);g.gain.linearRampToValueAtTime(0,at+z-off)}s.connect(g);g.connect(out)}else s.connect(out);
  if(o>=0)s.start(at,o);else s.start(at-o,0);return s});
 playing={srcs,at,offset:off};
 // when the audio runs out by itself (end of the song), stop for real so Play doesn't stay green
 if(srcs[0])srcs[0].onended=()=>{if(playing&&playing.srcs===srcs){if(rec&&!rec.ending)endSection(false);else{stop();if(posBeats>=S.length-0.5){posBeats=0;tick()}}}};
 tick();refreshTaps()}
let clicks=[];
function stop(){playGen++;if(starting){starting=false;refreshTaps()}clicks.forEach(o=>{try{o.stop()}catch(e){}});clicks=[];if(playing){posBeats=beatsNow();playing.srcs.forEach(s=>{try{s.stop()}catch(e){}});playing=null;refreshTaps();moveSlideHeads(posBeats)}}
function tick(){const el=document.getElementById("pos");const b=beatsNow();
 if(panelStop!=null&&playing&&b>=panelStop){panelStop=null;panelPlay=null;stop();return}if(el)el.textContent=fmt(Math.floor(b*2)/2);
 const h=document.getElementById("songhead");if(h)h.style.left=(100*Math.min(1,b/(S.length||1)))+"%";moveSlideHeads(b);
 if(rec&&playing&&!rec.ending){
  if(rec.auto&&rec.next){if(b>=rec.at-1e-6)continueInto(rec.next)}   // the next section's pre-roll: back to recording
  else if(b>=recEnd(rec.b)+0.5)endSection(false)}      // may run on into a back-to-back repeat
 if(playing)requestAnimationFrame(tick)}
let rec=null, lastTap=-1;     // rec: the section being recorded
function tapOwn(){const E=ownEntries(rec.lay,rec.b);if(ptr>=E.length||!playing)return;
 const q=Math.round(beatsNow()/Q)*Q;taps[E[ptr].key]=q;lastTap=ptr;ptr++;mark();storeTaps();refreshTaps();nowKey="";
 if(ptr>=E.length)setTimeout(()=>{if(!rec||!rec.own)return;const nm=rec.b.name,lay=rec.lay;stop();rec=null;histPush();
  const st=document.getElementById("tapstatus");if(st)st.textContent="Timed "+nm+" in "+layoutName(lay)+". Save to keep it.";refreshTaps()},700)}
// time one section of a made layout by itself: its slides tapped here, for a section whose slides don't start at chunks
async function recordOwn(b){const v=ver;if(!isCustom(v))return;if(rec)stopRecording();histPush();
 if(document.activeElement&&document.activeElement.blur)document.activeElement.blur();
 const O=ownEntries(v,b);if(!O.length)return;O.forEach(e=>delete taps[e.key]);storeTaps();
 rec={b,own:true,lay:v,ending:false};ptr=0;lastTap=-1;sel=null;const sec=occOf(b);refreshTaps();
 await play(Math.max(0,sec.start-PRE*(S.numerator||4)),sec.start);
 const st=document.getElementById("tapstatus");if(st&&rec&&rec.b===b)st.textContent="Timing "+b.name+" in "+layoutName(v)}
function tapNow(){if(rec&&rec.own)return tapOwn();const E=tapEntries();if(ptr>=E.length||!playing||(rec&&rec.auto))return;if(rec&&E[ptr].b!==rec.b)return;
 const q=Math.round(beatsNow()/Q)*Q;taps[E[ptr].key]=q;lastTap=ptr;ptr++;mark();storeTaps();refreshTaps();nowKey="";
 if(rec&&(ptr>=E.length||E[ptr].b!==rec.b)){const f=followOn(rec.b);if(f)continueInto(f);else endSection(true)}}
// The lyric section the song plays next, if it still needs taps (past at most 8 bars
// without lyrics): recording carries straight on into it instead of stopping and jumping.
// Back-to-back song sections with the same lyrics (e.g. two Choruses the Guide calls
// separately): when a lyric section's taps run past the end of the section they were
// tapped in, they carry on into the next one, and the pair counts as one stretch.
const near=(a,b)=>Math.abs(a-b)<1e-6;
function runOf(s,b){let a=S.sections.indexOf(s),z=a;
 while(a>0&&S.text.mapping[S.sections[a-1].index]===b.name&&near(S.sections[a-1].end,S.sections[a].start))a--;
 while(z<S.sections.length-1&&S.text.mapping[S.sections[z+1].index]===b.name&&near(S.sections[z].end,S.sections[z+1].start))z++;
 return [S.sections[a].start,S.sections[z].end]}
// extra bars a lyric section runs on past the end of its song section (set with Length)
function extendOf(b){return ((S.text.timing||{}).extend||{})[b.name]||0}
// the stretch after the time through that s is in: only over parts with no lyrics of their
// own (it stops where the next lyrics start, so elsewhere it may be shorter or none)
function extAt(s,b){const ex=extendOf(b);if(ex<=0)return ex;const z=runOf(s,b)[1],core=coreList();let room=0;
 for(const x of S.sections){if(x.start<z-1e-6)continue;const m=block(S.text.mapping[x.index]);if(m&&core.includes(m))break;room=x.end-z}
 return Math.min(ex,room)}
function recEnd(b){return runOf(occOf(b),b)[1]+extendOf(b)}
function spills(b){const end=runOf(occOf(b),b)[0]===occOf(b).start&&runOf(occOf(b),b)[1]>occOf(b).end+1e-6?occOf(b).end:Infinity;return blockTimes(b,DEF).some(t=>t!=null&&t>=end-1e-6)}
// where song section s's copy of b's taps is measured from
function anchor(s,b){return spills(b)?runOf(s,b)[0]+(occOf(b).start-runOf(occOf(b),b)[0]):s.start}
function afterIdx(b){return spills(b)?S.sections.findIndex(x=>near(x.end,recEnd(b))):S.sections.indexOf(occOf(b))}
function followOn(b){const core=coreList();
 for(let k=afterIdx(b)+1;k<S.sections.length;k++){const s=S.sections[k],nb=block(S.text.mapping[s.index]);
  if(nb&&core.includes(nb)&&nb!==b&&!sectionDone(nb))return {b:nb,s};
  if(LMODE==="quick")return null}        // Quick: a repeat or a part with no lyrics next means stop and jump
 return null}
function continueInto(f){const o=occurrences(f.b),old0=occOf(f.b);occ[f.b.name]=Math.max(0,o.indexOf(f.s));shiftOwn(f.b,occOf(f.b).start-old0.start);        // tap along with this time through
 tapEntries().filter(e=>e.b===f.b).forEach(e=>delete taps[e.key]);
 rec={b:f.b,ending:false};ptr=firstOf(f.b);lastTap=-1;storeTaps();
 const y=document.getElementById("main").scrollTop;draw();document.getElementById("main").scrollTop=y;
 const st=document.getElementById("tapstatus");if(st)st.textContent="Recording "+f.b.name}
function untap(){if(rec&&rec.own){const O=ownEntries(rec.lay,rec.b);if(ptr<=0)return;ptr--;delete taps[O[ptr].key];lastTap=ptr-1;mark();storeTaps();refreshTaps();return}
 const E=tapEntries();if(ptr<=0||(rec&&rec.auto))return;if(rec&&E[ptr-1].b!==rec.b)return;ptr--;delete taps[E[ptr].key];lastTap=ptr-1;mark();storeTaps();refreshTaps()}
// Recording: one section at a time, a one-bar count-in, a short pause, then the next section that still needs taps.
function firstOf(b){return tapEntries().findIndex(e=>e.b===b)}
function sectionDone(b){if(leader(b))return true;const mine=tapEntries().filter(e=>e.b===b);return mine.length>0&&mine.every(e=>taps[e.key]!=null)}
// Record from the playhead: the lyric section under it (or the next one), 2 bars of pre-roll
// with a count-in; taps before the playhead are kept and the rest are recorded again.
async function recordFrom(beats){histPush();const n=S.numerator||4,st=()=>document.getElementById("tapstatus")||{};
 let at=playingAt(beats),b=at&&at.b,s=at&&at.s,start=beats;if(b&&leader(b)){at=null;b=null}
 if(!b){const nx=S.sections.find(x=>x.start>=beats-1e-6&&coreList().includes(block(S.text.mapping[x.index])));
  if(!nx){st().textContent="No lyrics after the playhead. Move it back by clicking the song bar.";return}if(leader(block(S.text.mapping[nx.index])))ownTiming(block(S.text.mapping[nx.index]));
  b=block(S.text.mapping[nx.index]);s=nx;start=nx.start;at=null}
 stop();if(ver!==DEF||esTrans){ver=DEF;esTrans=false;draw()}
 if(document.activeElement&&document.activeElement.blur)document.activeElement.blur();
 const o=occurrences(b),i=o.indexOf(s);
 if(i>=0&&o[i]!==occOf(b)){const old=occOf(b);occ[b.name]=i;const d=s.start-old.start;      // tap along with this time through
  shiftOwn(b,d);tapEntries().filter(e=>e.b===b).forEach(e=>{if(taps[e.key]!=null)taps[e.key]+=d});draw()}
 const from=at?beats-anchor(s,b)+occOf(b).start:occOf(b).start;        // the playhead, in the stretch these taps are on
 tapEntries().filter(e=>e.b===b).forEach(e=>{if(taps[e.key]!=null&&taps[e.key]>=from-1e-6)delete taps[e.key]});storeTaps();
 rec={b,ending:false};ptr=tapEntries().findIndex(e=>e.b===b&&taps[e.key]==null);if(ptr<0){rec=null;st().textContent=b.name+" has no slides after the playhead.";refreshTaps();return}
 lastTap=-1;sel=null;refreshTaps();await play(Math.max(0,start-PRE*n),start);if(rec&&rec.b===b)st().textContent="Recording "+b.name+" from bar "+fmt(start).split(".")[0]}
function ownTiming(b){if(leader(b)){separate().push(b.name);storeTaps();mark()}}
async function recordSection(b){ownTiming(b);histPush();if(ver!==DEF||esTrans){ver=DEF;esTrans=false;draw()}      // taps go on the chunks
 if(document.activeElement&&document.activeElement.blur)document.activeElement.blur();
 const E=tapEntries();E.filter(e=>e.b===b).forEach(e=>delete taps[e.key]);storeTaps();
 rec={b,ending:false};ptr=firstOf(b);lastTap=-1;sel=null;const sec=occOf(b);
 refreshTaps();await play(Math.max(0,sec.start-PRE*(S.numerator||4)),sec.start);
 const st=document.getElementById("tapstatus");if(st&&rec&&rec.b===b)st.textContent="Recording "+b.name}
function endSection(complete){if(!rec||rec.ending)return;rec.ending=true;const done=rec.b;
 setTimeout(()=>{stop();const st=document.getElementById("tapstatus")||{};
  if(!complete&&!sectionDone(done)){rec=null;histPush();st.textContent=done.name+" ended before every slide was tapped. Record it again.";refreshTaps();return}
  const order=coreList().filter(b=>!leader(b)),i=order.indexOf(done);const next=[...order.slice(i+1),...order.slice(0,i)].find(b=>!sectionDone(b));
  if(!next){rec=null;histPush();st.textContent="Every section is tapped. Save to keep it.";refreshTaps();return}
  st.textContent="Next: "+next.name+"…";refreshTaps();setTimeout(()=>{if(tab==="lyrics"&&rec)recordSection(next)},1200)},complete?700:0)}
function recordNext(){const nx=coreList().find(b=>!leader(b)&&!sectionDone(b));
 if(!nx){const st=document.getElementById("tapstatus");if(st)st.textContent="Every section is tapped. Use ● Record on a section to record it again.";return}recordSection(nx)}
// what Quick will record, in order: runs straight through, a jump (with pre-roll) between runs
function planText(){if(LMODE==="complete")return "Complete: plays straight through from the playhead and records each section that still needs taps as it comes.";
 const todo=coreList().filter(b=>!leader(b)&&!sectionDone(b)).sort((x,y)=>occOf(x).start-occOf(y).start);
 const follow=coreList().filter(b=>leader(b)).map(b=>b.name+" uses "+leader(b).name+"’s timing");
 if(!todo.length)return "Every section is tapped."+(follow.length?" "+follow.join(" · ")+".":"");
 const runs=[];todo.forEach(b=>{const r=runs[runs.length-1],prev=r&&r[r.length-1];
  if(prev&&S.sections[afterIdx(prev)+1]===occOf(b))r.push(b);else runs.push([b])});
 return "Quick records "+runs.map(r=>r.map(b=>b.name).join(" → ")).join(", then ")+"."+(follow.length?" "+follow.join(" · ")+".":"")}
function stopRecording(){const was=!!rec;rec=null;if(was)histPush();stop();const st=document.getElementById("tapstatus");if(st)st.textContent="";refreshTaps()}
function autofill(b){const n=S.numerator||4,sec=occOf(b),mine=tapEntries().filter(e=>e.b===b);if(!mine.length)return;
 const bars=Math.max(1,Math.floor(Math.round((sec.end-sec.start)/n)/mine.length));
 mine.forEach((e,k)=>taps[e.key]=sec.start+k*bars*n);mark();storeTaps();refreshTaps()}
// each slide that isn't tapped follows the one before it by 1 or 2 bars; with nothing tapped yet the first goes on the section's downbeat
function autoStep(b,bars){if(leader(b))return;if(rec&&rec.b===b){if(!rec.auto&&!rec.ending)autoRec(b,bars);return}
 const n=S.numerator||4,one=b.slides[DEF]||[],keys=one.map((_,i)=>keyFor(b,i)).filter(Boolean);if(!keys.length)return;
 let prev=keys.some(k=>taps[k]!=null)?null:occOf(b).start-bars*n,changed=false;histPush();
 keys.forEach(k=>{if(taps[k]!=null){prev=taps[k];return}if(prev==null)return;taps[k]=prev+bars*n;prev=taps[k];changed=true});
 if(changed){mark();storeTaps();refreshTaps()}}
// Auto 1 / 2 / 4 bar on the section being recorded: its remaining slides are filled in, recording turns into
// playback for the rest of it (Space doesn't tap), and recording picks up again when the next section's
// pre-roll starts. If the next section isn't straight on (Quick), it jumps there with the pre-roll as usual.
function autoRec(b,bars){const n=S.numerator||4,mine=tapEntries().filter(e=>e.b===b);
 let prev=null;mine.forEach(e=>{if(taps[e.key]!=null){prev=taps[e.key];return}taps[e.key]=prev==null?occOf(b).start:prev+bars*n;prev=taps[e.key]});
 ptr=firstOf(b)+mine.length;lastTap=-1;storeTaps();mark();
 const f=followOn(b),st=document.getElementById("tapstatus");
 rec={b,ending:false,auto:true,next:f,at:f?Math.max(beatsNow(),f.s.start-PRE*n):null};
 if(st)st.textContent="Playing "+b.name+" back"+(f?" · recording "+f.b.name+" from bar "+fmt(f.s.start).split(".")[0]:"");
 refreshTaps()}
function autofillAll(){coreList().filter(b=>!sectionDone(b)).forEach(autofill)}
// selected slides (blue): a list of {b, v, i}. Click picks one; ⌘/Ctrl-click adds or
// removes one; shift-click picks the run from the last one clicked in the same section.
let selFrom=null;
function select(b,i,ev){if(dragMoved){dragMoved=false;return}hoverPanel=b.name;const one={b:b.name,v:ver,i};
 const list=(sel||[]).filter(x=>x.v===ver),has=list.some(x=>x.b===b.name&&x.i===i);
 if(ev&&(ev.metaKey||ev.ctrlKey))sel=has?list.filter(x=>!(x.b===b.name&&x.i===i)):[...list,one];
 else if(ev&&ev.shiftKey&&selFrom&&selFrom.b===b.name&&selFrom.v===ver){const lo=Math.min(selFrom.i,i),hi=Math.max(selFrom.i,i);
  const run=[];for(let k=lo;k<=hi;k++)run.push({b:b.name,v:ver,i:k});
  sel=[...list.filter(x=>!(x.b===b.name&&x.i>=lo&&x.i<=hi)),...run]}
 else sel=has&&list.length===1?[]:[one];
 if(!(ev&&ev.shiftKey))selFrom=one;if(!sel.length)sel=null;
 if(document.activeElement&&document.activeElement.blur)document.activeElement.blur();refreshTaps()}
function isSel(b,i){return !!sel&&sel.some(x=>x.b===b.name&&x.v===ver&&x.i===i)}
// ---- selecting slides in bulk: drag across them, ⌘A, copy / paste into another section, delete, shift a whole section ----
let slideClip=[],dragSel=null,dragMoved=false,hoverPanel=null;
const selIn=b=>(sel||[]).filter(x=>x.b===b.name&&x.v===ver).map(x=>x.i).sort((a,c)=>a-c);
const lastSel=b=>{const l=selIn(b);return l.length?l[l.length-1]:null};
function selectAll(b){const n=(b.slides[ver]||[]).length;sel=n?Array.from({length:n},(_,i)=>({b:b.name,v:ver,i})):null;selFrom=sel?sel[0]:null;hoverPanel=b.name;
 if(document.activeElement&&document.activeElement.blur)document.activeElement.blur();refreshTaps()}
function selBar(b){const w=$("span",{class:"selbar","data-b":b.name,style:"display:none"});
 w.append($("span",{class:"lbl selcount"}),$("button",{class:"sbtn",title:"Copy the selected slides (⌘C)",onclick:copySel},"Copy"),
  $("button",{class:"sbtn pastebtn",title:"Paste the copied slides after the selected one, or at the end of this section (⌘V)",onclick:()=>pasteInto(b,lastSel(b))},"Paste"),
  $("button",{class:"sbtn",title:"Delete the selected slides (Delete)",onclick:deleteSel},"Delete"));return w}
function updSelBar(){document.querySelectorAll(".selbar[data-b]").forEach(w=>{const b=block(w.dataset.b);if(!b)return;const n=selIn(b).length,bt=w.querySelectorAll(".sbtn");
  w.style.display=n||slideClip.length?"":"none";w.querySelector(".selcount").textContent=n?n+" selected":"";
  bt[0].style.display=n?"":"none";bt[2].style.display=n?"":"none";bt[1].style.display=slideClip.length?"":"none";bt[1].textContent="Paste "+slideClip.length})}
function copySel(){const list=(sel||[]).filter(x=>x.v===ver);if(!list.length)return;
 const order=S.text.blocks.map(x=>x.name);list.sort((a,c)=>order.indexOf(a.b)-order.indexOf(c.b)||a.i-c.i);
 slideClip=list.map(x=>{const b=block(x.b);return b?(b.slides[ver]||[])[x.i]||"":""}).filter(t=>t.trim());
 try{navigator.clipboard&&navigator.clipboard.writeText(slideClip.join("\n\n"))}catch(e){}
 const st=document.getElementById("tapstatus");if(st)st.textContent="Copied "+slideClip.length+" slide"+(slideClip.length===1?"":"s")+". Select a slide in another section and press ⌘V.";updSelBar()}
// change a section's slides (this layout) and keep each slide's cues with it: origin[k] = where the new slide k was before (-1: new)
function editSlides(b,ns,origin,grp){const old=b.slides[ver]||[];
 if(ver===DEF){const oldT=old.map((t,i)=>{const k=keyFor(b,i);return k&&taps[k]!=null?taps[k]:null});
  Object.keys(taps).forEach(k=>{if(k.startsWith(b.name+":"))delete taps[k]});b.slides[DEF]=ns;let n=0;
  ns.forEach((t,i)=>{if(!t.trim())return;const o=origin[i];if(o>=0&&oldT[o]!=null)taps[b.name+":"+n]=oldT[o];n++});b.lines=ns.filter(t=>t.trim())}
 else{const oldO=old.map((_,i)=>taps[ownKey(ver,b,i)]);old.forEach((_,i)=>delete taps[ownKey(ver,b,i)]);b.slides[ver]=ns;
  origin.forEach((from,i)=>{if(from>=0&&oldO[from]!=null)taps[ownKey(ver,b,i)]=oldO[from]})}}
function deleteSel(){const list=(sel||[]).filter(x=>x.v===ver);if(!list.length)return;const by={};list.forEach(x=>(by[x.b]=by[x.b]||new Set()).add(x.i));histPush();
 for(const bn in by){const b=block(bn);if(!b)continue;const old=b.slides[ver]||[],keep=old.map((_,i)=>i).filter(i=>!by[bn].has(i));editSlides(b,keep.map(i=>old[i]),keep)}
 sel=null;selFrom=null;storeTaps();mark();draw()}
// the panel the pointer is over (a selection may still be in the panel it was copied from)
function panelUnder(){const el=document.querySelector(".section.group:hover"),n=el&&el.querySelector(".gname");return (n&&block(n.value))||block(hoverPanel)}
function pasteInto(b,after){if(!slideClip.length||rec)return;const old=b.slides[ver]||[],at=after==null?old.length:after+1;histPush();
 const origin=[...old.slice(0,at).map((_,i)=>i),...slideClip.map(()=>-1),...old.slice(at).map((_,i)=>at+i)];
 editSlides(b,[...old.slice(0,at),...slideClip,...old.slice(at)],origin);
 sel=slideClip.map((_,k)=>({b:b.name,v:ver,i:at+k}));selFrom=sel[0];storeTaps();mark();draw()}
function shiftAll(b,dir){if(rec||leader(b))return;const d=dir*Q,ks=Object.keys(taps).filter(k=>k.startsWith(b.name+":"));if(!ks.length)return;
 if(Math.min(...ks.map(k=>taps[k]))+d<0)return;histPush();ks.forEach(k=>taps[k]+=d);
 storeTaps();mark();refreshTaps()}
function playPanel(b){if(rec)return;if(panelPlay===b.name&&(playing||starting)){panelPlay=null;panelStop=null;stop();return}
 const o=occOf(b);if(!o)return;play(Math.max(0,o.start-(S.numerator||4)),undefined,secEnd(b),b.name)}
document.addEventListener("mousemove",e=>{if(!dragSel)return;const el=document.elementFromPoint(e.clientX,e.clientY),t=el&&el.closest&&el.closest(".tile[data-b]");
 if(!t||t.dataset.b!==dragSel.b||dragSel.v!==ver)return;const j=+t.dataset.i;if(j===dragSel.i&&!dragMoved)return;dragMoved=true;
 const lo=Math.min(dragSel.i,j),hi=Math.max(dragSel.i,j);sel=[];for(let k=lo;k<=hi;k++)sel.push({b:dragSel.b,v:ver,i:k});selFrom={b:dragSel.b,v:ver,i:dragSel.i};refreshTaps()});
document.addEventListener("mouseup",()=>{if(dragSel){dragSel=null;setTimeout(()=>{dragMoved=false},80)}});
// dragging from empty space draws a box; every slide tile it touches is selected (⌘ or shift keeps what was selected)
let marq=null;
document.addEventListener("mousedown",e=>{if(tab!=="lyrics"||!S||!S.text||e.button!==0||rec)return;const main=document.getElementById("main");
 if(!main||!main.contains(e.target)||e.target.closest("button,input,textarea,select,a,label,.tile,.slidebar,.songbar,.smap,.menu,.stempop,.band,[contenteditable]"))return;
 marq={x:e.clientX,y:e.clientY+main.scrollTop,cx:e.clientX,cy:e.clientY,on:false,base:(e.shiftKey||e.metaKey||e.ctrlKey)&&sel?sel.slice():[],box:null,raf:0}});
function marqTick(){if(!marq)return;const main=document.getElementById("main"),r=main.getBoundingClientRect();
 if(marq.on){if(marq.cy<r.top+60)main.scrollTop-=18;else if(marq.cy>r.bottom-60)main.scrollTop+=18}
 const x0=marq.x,y0=marq.y-main.scrollTop,x1=marq.cx,y1=marq.cy,L=Math.min(x0,x1),T=Math.min(y0,y1),W=Math.abs(x1-x0),H=Math.abs(y1-y0);
 if(!marq.on&&W<5&&H<5){marq.raf=requestAnimationFrame(marqTick);return}
 if(!marq.on){marq.on=true;marq.box=$("div",{style:"position:fixed;pointer-events:none;z-index:50;border:1px solid var(--blue);background:rgb(var(--blue-rgb)/.15)"});document.body.append(marq.box);
  document.body.style.userSelect="none";if(document.activeElement&&document.activeElement.blur)document.activeElement.blur()}
 Object.assign(marq.box.style,{left:L+"px",top:T+"px",width:W+"px",height:H+"px"});
 const hit=[];document.querySelectorAll(".tile[data-b]").forEach(t=>{const q=t.getBoundingClientRect();
  if(q.right>=L&&q.left<=L+W&&q.bottom>=T&&q.top<=T+H)hit.push({b:t.dataset.b,v:ver,i:+t.dataset.i})});
 const have=new Set(marq.base.map(x=>x.b+"|"+x.i));sel=[...marq.base,...hit.filter(x=>!have.has(x.b+"|"+x.i))];if(!sel.length)sel=null;
 selFrom=sel?sel[0]:null;refreshTaps();marq.raf=requestAnimationFrame(marqTick)}
document.addEventListener("mousemove",e=>{if(!marq)return;marq.cx=e.clientX;marq.cy=e.clientY;if(!marq.raf)marq.raf=requestAnimationFrame(marqTick)});
document.addEventListener("mouseup",()=>{if(!marq)return;cancelAnimationFrame(marq.raf);if(marq.box)marq.box.remove();document.body.style.userSelect="";marq=null});
document.addEventListener("keydown",e=>{if(tab!=="lyrics"||!S||!S.text||!(e.metaKey||e.ctrlKey)||e.altKey||rec)return;
 if(/^(TEXTAREA|INPUT|SELECT)$/.test(e.target.tagName))return;const k=e.key.toLowerCase();
 if(k==="a"){const b=panelUnder()||(sel&&sel.length?block(sel[sel.length-1].b):null)||coreList()[0];if(b){e.preventDefault();selectAll(b)}}
 else if(k==="c"&&sel){e.preventDefault();copySel()}
 else if(k==="v"&&slideClip.length){const b=panelUnder()||(sel&&sel.length?block(sel[sel.length-1].b):null);if(b){e.preventDefault();pasteInto(b,lastSel(b))}}});
const NUDGE=1;      // ← / → move slides one beat (a quarter note), whatever the snap
function nudge(dir){if(!sel)return;let moved=false;
 // work out every new time first, so moving one slide can't shift another's
 const plan=sel.filter(x=>x.v===ver).map(x=>{const b=block(x.b);if(!b||leader(b))return null;const t=blockTimes(b,ver)[x.i];return t==null?null:{x,b,t:Math.max(0,t+dir*NUDGE)}}).filter(Boolean);
 plan.forEach(({x,b,t})=>{if(x.v===DEF){const k=keyFor(b,x.i);if(k&&taps[k]!=null){taps[k]=t;moved=true}}
  else{if(!ownHas(b,x.v)){const t0=layoutTimes(b,x.v);ownEntries(x.v,b).forEach(e=>{if(t0[e.i]!=null)taps[e.key]=t0[e.i]})}      // moving a slide gives the section cues of its own
   taps[ownKey(x.v,b,x.i)]=t;moved=true}});
 if(moved){mark();storeTaps();refreshTaps()}}
// a slide's cue put at a chosen spot (clicking the section's bar, or typing its bar in the row): in the Default it is the chunk's tap; in a layout
// the section keeps cues of its own
function setCueAt(b,i,beats,v=ver){if(rec||leader(b))return false;beats=Math.max(0,beats);
 if(v===DEF){const k=keyFor(b,i);if(!k)return false;taps[k]=beats}
 else{if(!ownHas(b,v)){const t0=layoutTimes(b,v);ownEntries(v,b).forEach(e=>{if(t0[e.i]!=null)taps[e.key]=t0[e.i]})}taps[ownKey(v,b,i)]=beats}
 mark();storeTaps();refreshTaps();return true}
// "5" is bar 5; "5.3" is bar 5, beat 3 (and "5.3½" half a beat on)
function parseBar(t){const n=S.numerator||4,m=/^\s*(\d+)(?:\.(\d+)(½)?)?\s*$/.exec(t||"");if(!m)return null;const bar=+m[1],bt=m[2]?+m[2]:1;
 if(bar<1||bt<1||bt>n)return null;return (bar-1)*n+(bt-1)+(m[3]?0.5:0)}
function unmove(){return false}
function countIn(at,from,to){const n=S.numerator||4,spb=60/S.bpm;
 for(let bt=Math.ceil(Math.max(from,to-n)-1e-6);bt<to-1e-6;bt++){const o=AC.createOscillator(),g=AC.createGain(),t=at+(bt-from)*spb;
  o.frequency.value=((bt%n)+n)%n===0?1600:1100;clicks.push(o);
  g.gain.setValueAtTime(0,t);g.gain.linearRampToValueAtTime(0.6,t+0.002);g.gain.exponentialRampToValueAtTime(0.001,t+0.06);
  o.connect(g);g.connect(AC.destination);o.start(t);o.stop(t+0.08)}}
function seekTap(beats){const n=S.numerator||4;posBeats=Math.max(0,Math.round(beats/n)*n);
 if(playing&&!rec)play(posBeats);else tick()}
// the whole song: every section, lyric sections in their group colour, a mark for each slide change
// a stretched part: the section's colour in diagonal stripes with dark lines
const stripes=c=>`background:repeating-linear-gradient(135deg,${c} 0 6px,rgba(0,0,0,.55) 6px 10px)`;
function songBar(){const L=S.length||1;const bar=$("div",{class:"songbar",title:"Click to move the playhead here"});
 S.sections.forEach(s=>{const b=block(S.text.mapping[s.index]);const core=b&&(b.slides[DEF]||[]).some(t=>t.trim());
  bar.append($("div",{class:"sb"+(core?" core":""),style:`left:${100*s.start/L}%;width:${100*(s.end-s.start)/L}%;`+(core?`background:${secColor(b.name)}`:""),
   title:`${s.name} · bar ${Math.round(s.bar*100)/100}`+(b?` · ${b.name}`:" · no lyrics")},s.name))});
 coreList().forEach(b=>S.sections.filter(s=>S.text.mapping[s.index]===b.name).forEach(s=>{const z=runOf(s,b)[1];if(!near(z,s.end))return;   // once, after the run
  const ex=extAt(s,b);if(ex>0)bar.append($("div",{class:"sbext",style:`left:${100*z/L}%;width:${100*ex/L}%;${stripes(secColor(b.name))}`,title:`${b.name} runs on ${ex/(S.numerator||4)} bar(s)`}))}));
 bar.append($("div",{id:"songmarks"}),$("div",{class:"playhead",id:"songhead"}));
 bar.onclick=e=>{const r=bar.getBoundingClientRect();seekTap(Math.max(0,Math.min(1,(e.clientX-r.left)/r.width))*L)};return bar}
function drawSongMarks(){const box=document.getElementById("songmarks");if(!box)return;box.innerHTML="";const L=S.length||1;
 S.sections.forEach(s=>{const b=block(S.text.mapping[s.index]);if(!b||!coreList().includes(b))return;const base=occOf(b).start;
  blockTimes(b,ver).forEach(t=>{if(t==null)return;const at=anchor(s,b)+(t-base);if(at<s.start-0.01||at>s.end+(near(runOf(s,b)[1],s.end)?extAt(s,b):0)+0.01)return;
   box.append($("div",{class:"mk",style:`left:${100*at/L}%`}))})})}
// under each lyric section: the time through the song it's tapped against (from a bar
// before, for pickups), with bar lines, a mark per slide change and the reference
function baseEnd(b){const sec=occOf(b);return spills(b)?runOf(sec,b)[1]:sec.end}
function secEnd(b){return baseEnd(b)+extendOf(b)}
let dragging=null;
// always the section's own length plus 2 bars before it and 2 bars after it
function barSpan(b){const sec=occOf(b),n=S.numerator||4,end=secEnd(b);
 return [Math.max(0,sec.start-2*n),Math.max(end,Math.min(S.length,end+2*n)),sec,end]}
function slideBar(b){const [a,z,sec,end]=barSpan(b),n=S.numerator||4,W=z-a,pc=x=>100*(x-a)/W;
 const box=$("div",{class:"slidebar","data-b":b.name,"data-z":z,title:"Click to move the playhead here. With a slide selected (blue), click to put its cue here."});
 if(sec.start>a)box.append($("div",{class:"lead",style:`width:${pc(sec.start)}%`}));
 const rc=refChoice();if(rc.file){const cv=$("canvas",{width:1200,height:46,class:"wave"});box.append(cv);
  getBuf("ref:"+rc.file).then(buf=>drawLane(cv,buf,refEff(),a*60/S.bpm,z*60/S.bpm,`rgb(${tok("accent-rgb")}/.55)`,false)).catch(()=>{})}
 for(let t=Math.ceil(a/n)*n;t<z-0.01;t+=n)box.append($("div",{class:"bl"+(t===sec.start?" down":""),style:`left:${pc(t)}%`},$("span",{text:String(Math.round(t/n)+1)})));
 S.sections.forEach(x=>{if(x.start>=a-1e-6&&x.start<z-1e-6)box.append($("div",{class:"sname",style:`left:${pc(x.start)}%`},x.name))});
 if(end>baseEnd(b)+1e-6)box.append($("div",{class:"ext",style:`left:${pc(baseEnd(b))}%;width:${pc(end)-pc(baseEnd(b))}%;${stripes(secColor(b.name))};opacity:.45`}));
 box.append($("div",{class:"after",style:`left:${pc(end)}%`}),$("div",{class:"marks"}),$("div",{class:"playhead",style:"display:none"}));
 // drag the end to make the section longer or shorter (whole bars); slides past it are left out
 const lbl=$("span",{class:"endlbl"}),hd=$("div",{class:"endh",style:`left:${pc(end)}%`,title:"Drag to change where these lyrics end"},lbl);box.append(hd);
 const base=baseEnd(b),show=e=>{lbl.textContent=`${Math.round((e-sec.start)/n*100)/100} bars`};show(end);
 hd.onmousedown=ev=>{ev.preventDefault();ev.stopPropagation();const r=box.getBoundingClientRect();dragging=b.name;
  const move=m=>{let e=a+W*(m.clientX-r.left)/r.width;e=Math.max(sec.start+n,Math.min(S.length,Math.round(e/n)*n));
   S.text.timing=S.text.timing||{};const ex=S.text.timing.extend=S.text.timing.extend||{};if(e-base)ex[b.name]=e-base;else delete ex[b.name];
   hd.style.left=Math.min(100,pc(e))+"%";box.querySelector(".after").style.left=Math.min(100,pc(e))+"%";show(e);refreshTaps()};
  const up=()=>{document.removeEventListener("mousemove",move);document.removeEventListener("mouseup",up);dragging=null;box.dataset.dragged="1";storeTaps();mark();draw()};
  document.addEventListener("mousemove",move);document.addEventListener("mouseup",up)};
 box.onclick=e=>{if(e.target.closest(".smk,.endh"))return;const r=box.getBoundingClientRect(),at=a+W*Math.max(0,Math.min(1,(e.clientX-r.left)/r.width));
  const one=selIn(b);if(one.length===1&&!rec&&(!sel||sel.length===1)){const q=Q||(S.numerator||4)/2;if(setCueAt(b,one[0],Math.round(at/q)*q))return}     // a slide is selected: its cue goes here
  seekTap(at)};
 return box}
function drawSlideMarks(){const E=tapEntries();document.querySelectorAll(".slidebar[data-b]").forEach(box=>{const b=block(box.dataset.b);if(!b)return;
 if(dragging!==b.name&&+box.dataset.z!==barSpan(b)[1]){const nb=slideBar(b);box.replaceWith(nb);box=nb}      // its span changed
 const [a,z]=barSpan(b),W=z-a,marks=box.querySelector(".marks");marks.innerHTML="";
 blockTimes(b,ver).forEach((t,i)=>{if(t==null)return;const k=ver===DEF?keyFor(b,i):null,n=k?E.findIndex(e=>e.key===k):-1;
  const m=$("div",{class:"smk"+(t>=secEnd(b)-1e-6?" out":"")+(isSel(b,i)?" sel":"")+(n>=0&&n===lastTap&&rec?" cur":""),style:`left:${100*(Math.min(z,Math.max(a,t))-a)/W}%;border-color:${secColor(b.name)}`,
   title:`Slide ${i+1} · ${fmt(t)}`+" · click, then ← / → to move it"},$("span",{text:String(i+1)}));
  m.onclick=e=>{e.stopPropagation();select(b,i,e)};
  marks.append(m)})})}
// where the song is: the section playing, its lyric section, and the same moment in the
// time through that section is tapped against (repeats reuse that timing)
function playingAt(beats){let s=S.sections.find(x=>beats>=x.start&&beats<x.end);if(!s)return null;
 let b=block(S.text.mapping[s.index]);
 if(!b||!coreList().includes(b)){const i=S.sections.indexOf(s);                       // in the bars a section before runs on into?
  for(let k=i-1;k>=0;k--){const p=S.sections[k],pb=block(S.text.mapping[p.index]);if(pb&&coreList().includes(pb)){if(beats<runOf(p,pb)[1]+extAt(p,pb)){s=p;b=pb}break}}}
 if(!b||!coreList().includes(b))return {s,b:null,local:null};
 return {s,b,local:beats-anchor(s,b)+occOf(b).start}}
let nowKey="";
// the slide up now: {b, s (the time through), i (its chunk by the original's timing)}.
// A section's first slide may come before its downbeat (a pickup): then it's up already.
function slideNow(beats,at){const n=S.numerator||4,core=coreList(),last=(b,local,v)=>{let i=-1;blockTimes(b,v||ver).forEach((t,k)=>{if(t!=null&&t<=local+1e-6)i=k});return i};
 for(const x of S.sections){if(x.start<=beats+1e-6)continue;if(x.start-beats>2*n)break;
  const b2=block(S.text.mapping[x.index]);if(!b2||!core.includes(b2))continue;
  if(runOf(x,b2)[0]<x.start-1e-6)break;                       // the same lyrics straight on: not a new start
  const loc=beats-anchor(x,b2)+occOf(b2).start,i=last(b2,loc);if(i>=0)return {b:b2,s:x,i,i1:last(b2,loc,DEF)};break}
 if(!at||!at.b)return null;return {b:at.b,s:at.s,i:last(at.b,at.local),i1:last(at.b,at.local,DEF)}}
function moveSlideHeads(beats){syncRecOpen();const at=playingAt(beats);
 document.querySelectorAll(".slidebar[data-b]").forEach(box=>{const b=block(box.dataset.b);if(!b)return;const [a,z]=barSpan(b);
  let t=null;const n=S.numerator||4,base=occOf(b).start;
  for(const o of occurrences(b))if(beats>=o.start-2*n&&beats<Math.max(o.end,runOf(o,b)[1]+extAt(o,b))){t=beats-anchor(o,b)+base;if(beats>=o.start)break}
  const h=box.querySelector(".playhead"),on=t!=null&&t>=a&&t<=z&&(playing||beats>0);h.style.display=on?"":"none";if(on)h.style.left=(100*(t-a)/(z-a))+"%"});
 // the slide showing now (by time, not while recording: then the taps are highlighted)
 let key="",now=playing?slideNow(beats,at):null;
 if(now){const v=versionAt(now.b,now.s);key=now.b.name+"|"+now.i+"|"+now.s.index+"|"+v+"|"+now.i1}
 if(key===nowKey)return;const prevSec=nowKey.split("|")[2];nowKey=key;
 document.querySelectorAll(".now").forEach(e=>e.classList.remove("now"));
 document.querySelectorAll(".section.playing").forEach(e=>e.classList.remove("playing"));
 // tile viewers: the version playing in the card that's playing, each other card its own tab's
 document.querySelectorAll(".tiles[data-tb]").forEach(t=>{const b=block(t.dataset.tb);if(!b)return;
  showTiles(b,now&&now.b===b?versionAt(b,now.s):(altTab[b.name]&&curAlt(b)?altTab[b.name]:""))});
 if(!key)return;const [bn,i,,v,i1]=key.split("|"),q=`[data-b="${CSS.escape(bn)}"][data-i="${i}"]`,nb=block(bn);
 document.querySelectorAll(`.rows .r${q}`+(v?"":`,.tile${q}`)).forEach(e=>e.classList.add("now"));
 if(v){const j=altIndex(nb,v,+i1);if(j>=0)document.querySelectorAll(`.tile.alt[data-b="${CSS.escape(bn)}"][data-ai="${j}"]`).forEach(e=>e.classList.add("now"))}
 const box=document.querySelector(`.slidebar[data-b="${CSS.escape(bn)}"]`),sec=box&&box.closest(".section");
 if(sec){sec.classList.add("playing");const lbl=sec.querySelector(".nowat");if(lbl)lbl.textContent=`▶ bar ${Math.round(now.s.bar*100)/100}`+(v?" · "+v:"");
  }}
// keep everything that shows taps or playback in step, without redrawing the editor
function refreshTaps(){if(tab!=="lyrics"||!S||!S.text||!taps)return;{const lp=document.querySelector(".lyrpanel");if(lp)lp.classList.toggle("recsticky",!!rec)}{const rp=document.getElementById("recplan");if(rp&&rp.textContent!==planText())rp.textContent=planText()}const E=tapEntries();const idx={};E.forEach((e,i)=>idx[e.key]=i);
 document.querySelectorAll(".rows .r[data-b]").forEach(r=>{const b=block(r.dataset.b);if(!b)return;const i=+r.dataset.i;
  const t=blockTimes(b,ver)[i];const k=ver===DEF?keyFor(b,i):null;const n=k!=null&&idx[k]!=null?idx[k]:-1;
  const badge=r.querySelector(".t");if(badge.tagName==="INPUT"){if(document.activeElement!==badge)badge.value=t!=null?fmt(t):""}else badge.textContent=t!=null?fmt(t):"—";badge.classList.toggle("set",t!=null);
  const core=coreList().includes(b),any=core&&blockTimes(b,ver).some(x=>x!=null),out=core&&(t!=null?t>=secEnd(b)-1e-6:any&&(sl(b)[i]||"").trim()!=="");
  const nx=rec&&rec.own&&ver===rec.lay&&rec.b===b?ownEntries(rec.lay,b)[ptr]:null;
  r.classList.toggle("next",(n>=0&&n===ptr&&!!rec&&!rec.auto&&!rec.own)||(!!nx&&nx.i===i));r.classList.toggle("sel",isSel(b,i));r.classList.toggle("out",out);
  badge.title=out?(t!=null?"Past the end of this section: not included. Drag the section's end out to include it.":isCustom(ver)?"Needs timing: this slide doesn't start where a chunk starts, so it has no tap to follow. Use Record on this section to give the layout its own timing.":"Not tapped: not included."):badge.title;
  document.querySelectorAll(`.tile[data-b="${CSS.escape(b.name)}"][data-i="${i}"]`).forEach(tl=>{tl.classList.toggle("sel",isSel(b,i));tl.classList.toggle("out",out)})});
 document.querySelectorAll(".tdone[data-b]").forEach(d=>{const b=block(d.dataset.b);d.textContent=b&&sectionDone(leader(b)||b)?"✓ tapped":""});
 document.querySelectorAll(".recbtn[data-b]").forEach(d=>{const b=block(d.dataset.b);d.textContent=b&&sectionDone(b)?"● Record again":"● Record"});
 drawSongMarks();drawSlideMarks();syncRecOpen();
 const cur=document.querySelector(".rows .r.next")||document.querySelector(".rows .r.now");if(cur&&(playing||rec)&&!cur.closest(".collapsed")&&performance.now()>followUntil)cur.scrollIntoView({block:"nearest",behavior:"smooth"});
 document.querySelectorAll(".secplay2[data-b]").forEach(x=>{const on=panelPlay===x.dataset.b&&!!(playing||starting);x.textContent=on?(starting&&!playing?"…":"■"):"▶";x.classList.toggle("going",on)});
 updSelBar();
 const pb=document.getElementById("playbtn");if(pb){pb.textContent=starting&&!rec?"… Loading":playing&&!rec?"❚❚ Pause":"▶ Play";pb.classList.toggle("going",!!playing&&!rec)}
 const ra=document.querySelector(".recall");if(ra){ra.textContent=rec?"■ Stop recording":"● Record sections";ra.classList.toggle("on",!!rec)}}
function noCoreReason(){return S.sections.filter(s=>!/^count/i.test(s.name)).length<2?
 "This song has no section markers and no labelled Guide clips, so its lyrics can't be matched to parts of the song yet.":
 "None of these lyric sections is matched to a section of the song. Their names have to match the song's (VERSE 1 ↔ Verse 1, PRE CHORUS ↔ Pre-Chorus)."}
// ---- which slides belong to which section ------------------------------------------
const barOf=s=>Math.round(s.bar*100)/100;
// change which song sections lyric sections play at, keeping each one's taps on the
// time through it was tapped against (or moving them to its first one if that's gone)
function relink(fn,stay){if(stay){keepSection(stay,()=>relink(fn));return}const keep={};coreList().forEach(b=>keep[b.name]=occOf(b));fn();
 coreList().forEach(b=>{const was=keep[b.name];if(!was)return;const o=occurrences(b);let i=o.indexOf(was);
  if(i<0){i=0;const d=o[0].start-was.start;shiftOwn(b,d);tapEntries().filter(e=>e.b===b).forEach(e=>{if(taps[e.key]!=null)taps[e.key]+=d});}
  occ[b.name]=i});storeTaps();mark();draw()}
function linkRow(b){const linked=S.sections.filter(s=>S.text.mapping[s.index]===b.name);
 const n=S.numerator||4,occ0=linked.length&&coreList().includes(b)?occOf(b):null;
 const len=occ0?$("span",{class:"lenbox",title:"How long these lyrics run. Drag the end of the bar under the slides to change it."},
  $("span",{class:"lbl",text:"Length"}),$("b",{text:`${Math.round((secEnd(b)-occ0.start)/n*100)/100} bars`}),
  extendOf(b)?$("span",{class:"lbl",text:`(${extendOf(b)>0?"+":"−"}${Math.abs(extendOf(b))/n} ${extendOf(b)>0?"past":"before the end of"} ${occ0.name})`}):"",
  extendOf(b)?$("button",{class:"mini",title:"Back to the song section's own length",onclick:()=>{delete S.text.timing.extend[b.name];storeTaps();mark();draw()}},"✕"):""):"";
 return $("div",{class:"links"},len,$("span",{class:"lbl",text:"Plays at"}),songMap(b),
  $("span",{class:"lbl",text:linked.length?`${linked.length}×`:"nowhere yet"}))}
// the whole song in a strip: click a part to play these lyrics there (or not); shift-click
// links every part from the last one linked before it
// with alternates, each time through is coloured by the version it plays; clicking one gives it the version open
// on the card (one that already plays it goes back to the Original; the Original's click takes the lyrics off, as before)
function songMap(b){const L=S.length||1,map=$("div",{class:"smap"});
 const occ0=coreList().includes(b)?occOf(b):null,hasAlt=alts(b).length>0,open=hasAlt?(altTab[b.name]||""):"";
 S.sections.forEach((s,i)=>{const cur=S.text.mapping[s.index],mine=cur===b.name,v=mine?versionAt(b,s):"",here=mine&&v===open;
  const tip=!mine?(cur?`plays ${cur}: click to repeat these here instead`:"no lyrics: click to repeat these lyrics here"):
   !hasAlt?"repeats these lyrics: click to take them off":
   here?(open?`plays “${open}”: click to play the Original here`:"plays the Original: click to take these lyrics off"):`plays ${v?"“"+v+"”":"the Original"}: click to play ${open?"“"+open+"”":"the Original"} here`;
  const seg=$(mine?"button":"div",{class:"sm"+(mine?" on":"")+(here?" here":"")+(cur&&!mine?" other":""),style:`left:${100*s.start/L}%;width:${100*(s.end-s.start)/L}%;`+(mine?`background:${altColor(b,v)}`:""),
   title:`${s.name} · bar ${barOf(s)} · ${tip} · shift-click: every part from the last linked one · to carry the slides on into the next parts, drag the white handle`},
   ...(mine?[$("span",{class:"mono",text:"bar "+barOf(s)+(occ0&&s===occ0?" · tapped":"")}),$("b",{text:hasAlt?(v||"Original"):s.name})]:[$("span",{text:s.name})]));
  seg.onclick=ev=>{if(mine&&hasAlt&&!(here&&!open)){histPush();const AT=altAt();if(here||!open)delete AT[s.index];else AT[s.index]=open;mark();keepSection(b.name,draw);return}
   relink(()=>{if(ev.shiftKey&&!mine){let k=i-1;while(k>=0&&S.text.mapping[S.sections[k].index]!==b.name)k--;
    for(let j=Math.max(0,k+1);j<=i;j++)S.text.mapping[S.sections[j].index]=b.name}else S.text.mapping[s.index]=mine?null:b.name},b.name)};
  map.append(seg)});
 if(occ0){
  // drag the end of the stretch across the parts after it: the slides carry on into them
  const n=S.numerator||4,base=baseEnd(b),ends=[...new Set(S.sections.map(x=>x.end))].filter(e=>e>=occ0.start+n);
  const ov=$("div",{class:"smext",style:`left:${100*base/L}%;width:${100*Math.max(0,extendOf(b))/L}%;${stripes(secColor(b.name))}`});
  const h=$("div",{class:"smh",style:`left:${100*secEnd(b)/L}%`,title:"Drag to stretch these lyrics across the parts after them (the slides carry on into them)"});
  h.onmousedown=ev=>{ev.preventDefault();ev.stopPropagation();const r=map.getBoundingClientRect();dragging=b.name;
   const move=m=>{const x=L*(m.clientX-r.left)/r.width;const e=ends.reduce((p,c)=>Math.abs(c-x)<Math.abs(p-x)?c:p,ends[0]);
    S.text.timing=S.text.timing||{};const ex=S.text.timing.extend=S.text.timing.extend||{};if(e-base)ex[b.name]=e-base;else delete ex[b.name];
    h.style.left=100*e/L+"%";ov.style.width=100*Math.max(0,e-base)/L+"%";refreshTaps()};
   const up=()=>{document.removeEventListener("mousemove",move);document.removeEventListener("mouseup",up);dragging=null;storeTaps();mark();draw()};
   document.addEventListener("mousemove",move);document.addEventListener("mouseup",up)};
  map.append(ov,h)}
 return map}
// the slides of a made layout that start inside chunks a..z (none made yet: the chunks themselves), for splitting and sending sections
function slidesFor(b,a,z,key){const src=b.slides[key],ch=(b.slides[DEF]||[]).slice(a,z);
 if(!src)return ch.filter(t=>t.trim());const inside=new Set(ch.map(firstLine));return src.filter(t=>inside.has(firstLine(t)))}
function resetBlock(b){if(!confirm(`Reset ${b.name}? Its taps and length change are cleared; its slides stay.`))return;
 Object.keys(taps).forEach(k=>{if(k.startsWith(b.name+":"))delete taps[k]});
 if(S.text.timing&&S.text.timing.extend)delete S.text.timing.extend[b.name];if(rec&&rec.b===b)stopRecording();storeTaps();mark();draw()}
function moreMenu(b){const wrap=$("div",{class:"menu"});
 wrap.append($("button",{class:"sbtn",title:"More",onclick:e=>{e.stopPropagation();wrap.classList.toggle("open")}},"⋯"),
  $("div",{class:"items"},coreList().includes(b)?$("button",{title:"The slides stay; link them to a song section again from the song map or the section list",onclick:()=>{wrap.classList.remove("open");
    if(!confirm("Unlink "+b.name+" from the song? Its slides stay here, with no song section to play at."))return;histPush();
    relink(()=>{for(const k in S.text.mapping)if(S.text.mapping[k]===b.name)S.text.mapping[k]=null})}},"Unlink these lyrics"):"",
   $("button",{onclick:()=>{wrap.classList.remove("open");if(!confirm("Delete "+b.name+"? Its slides go too."))return;
   S.text.blocks=S.text.blocks.filter(x=>x!==b);for(const k in S.text.mapping)if(S.text.mapping[k]===b.name)S.text.mapping[k]=null;
   Object.keys(taps).forEach(k=>{if(k.startsWith(b.name+":"))delete taps[k]});storeTaps();mark();draw()}},"Delete these lyrics")));
 return wrap}
function sendTo(b,i,t){if(!t)return;if(ver!==DEF){alert("Send slides on Default.");return}
 const one=b.slides[DEF]||[],moving=one.slice(i);if(!moving.length)return;
 const ta=(occurrences(t)[0]||{}).start,ba=(occurrences(b)[0]||{}).start;const ahead=ta==null||ba==null||ta>ba;   // later in the song: they go first
 if(!confirm(`Move ${moving.filter(x=>x.trim()).length} slide(s) to the ${ahead?"start":"end"} of ${t.name}?`))return;
 esForget(b);esForget(t);
 const keep=one.slice(0,i).filter(x=>x.trim()).length,m=moving.filter(x=>x.trim()).length;
 Object.keys(taps).forEach(k=>{if(k.startsWith(b.name+":")&&+k.slice(b.name.length+1)>=keep)delete taps[k]});
 if(ahead){const tk=Object.keys(taps).filter(k=>k.startsWith(t.name+":")).map(k=>[+k.slice(t.name.length+1),taps[k]]);
  tk.forEach(([k])=>delete taps[t.name+":"+k]);tk.forEach(([k,v])=>taps[t.name+":"+(k+m)]=v)}
 const tOld=(t.slides[DEF]||[]).filter(x=>x.trim());
 t.slides[DEF]=ahead?[...moving,...(t.slides[DEF]||[])]:[...(t.slides[DEF]||[]),...moving];
 const cu=customNames().filter(k=>b.slides[k]||t.slides[k]),mvC={},restC={};cu.forEach(k=>{mvC[k]=slidesFor(b,i,one.length,k);restC[k]=slidesFor(b,0,i,k);
  const base=t.slides[k]||tOld;t.slides[k]=ahead?[...mvC[k],...base]:[...base,...mvC[k]]});
 b.slides={[DEF]:one.slice(0,i)};cu.forEach(k=>b.slides[k]=restC[k]);
 b.lines=b.slides[DEF].filter(x=>x.trim());t.lines=t.slides[DEF].filter(x=>x.trim());storeTaps();mark();draw()}
function splitAt(b,i){const one=b.slides[DEF]||[];if(ver!==DEF){alert("Split on Default: switch to Default and use ✂ on the slide that starts the new section.");return}
 if(i<=0||i>=one.length)return;
 // suggest the next song section after this one that has no lyrics yet (e.g. REFRAIN after the BRIDGE)
 const mine=S.sections.filter(s=>S.text.mapping[s.index]===b.name);const after=mine.length?S.sections.find(s=>s.start>=mine[0].end&&!S.text.mapping[s.index]):null;
 const name=(prompt("Name for the new lyric section, starting at this slide:",after?after.name.toUpperCase():"")||"").trim();if(!name)return;
 if(block(name)){alert("There's already a lyric section called "+name+".");return}
 const keepTaps=one.slice(0,i).filter(t=>t.trim()).length;
 esForget(b);
 Object.keys(taps).forEach(k=>{if(k.startsWith(b.name+":")&&+k.slice(b.name.length+1)>=keepTaps)delete taps[k]});
const rest1=one.slice(i),cu=customNames().filter(k=>b.slides[k]),firstC={},restC={};
 cu.forEach(k=>{firstC[k]=slidesFor(b,0,i,k);restC[k]=slidesFor(b,i,one.length,k)});
 b.slides={[DEF]:one.slice(0,i)};cu.forEach(k=>b.slides[k]=firstC[k]);b.lines=b.slides[DEF].filter(t=>t.trim());
 const nb={name,lines:rest1.filter(t=>t.trim()),slides:{[DEF]:rest1}};cu.forEach(k=>nb.slides[k]=restC[k]);openSecs.add(name);
 S.text.blocks.splice(S.text.blocks.indexOf(b)+1,0,nb);
 // link it to the song sections with its name that have no lyrics yet
 const want=norm(name).replace(/ \d+$/,"");
 relink(()=>S.sections.forEach(s=>{if(!S.text.mapping[s.index]&&norm(s.name).replace(/ \d+$/,"")===want)S.text.mapping[s.index]=name}))}
function joinUp(b){if(ver!==DEF){alert("Join on Default: switch to Default and use ⤒ on the first slide.");return}
 const order=[...document.querySelectorAll(".section .gname")].map(e=>e.value);const k=order.indexOf(b.name);const prev=k>0?block(order[k-1]):null;
 if(!prev){alert("There's no lyric section above this one.");return}
 if(!confirm(`Join ${b.name}'s slides onto the end of ${prev.name}? ${b.name} goes away, and the song sections it played at are left without lyrics.`))return;
 Object.keys(taps).forEach(t=>{if(t.startsWith(b.name+":")||t.startsWith(prev.name+":"))delete taps[t]});
 esForget(b);esForget(prev);
 customNames().filter(k=>prev.slides[k]||b.slides[k]).forEach(k=>{const ch=x=>(x.slides[DEF]||[]).filter(t=>t.trim());prev.slides[k]=[...(prev.slides[k]||ch(prev)),...(b.slides[k]||ch(b))]});
 prev.slides[DEF]=[...(prev.slides[DEF]||[]),...(b.slides[DEF]||[])];
 prev.lines=prev.slides[DEF].filter(t=>t.trim());
 relink(()=>{S.text.blocks=S.text.blocks.filter(x=>x!==b);for(const m in S.text.mapping)if(S.text.mapping[m]===b.name)S.text.mapping[m]=null})}
function tapBar(){const N=S.numerator||4;if(Q==null)Q=(S.lyric_snap||0.5)*N;      // the default snap is a fraction of a bar (Settings > Lyrics)      // snap: ½ bar by default
 const qsel=$("div",{class:"seg"},...[[N,"Bar"],[N/2,"1/2"],[1,"1/4"],[0.5,"1/8"]].map(([v,l])=>$("button",{class:Q===v?"on":"",onclick:()=>{Q=v;draw()}},l)));
 const ra=$("select",{class:"occ",title:"In the exported ProPresenter cues, slides show this much before the beat you tapped, so people can read ahead. Taps stay on the grid.",
   onchange:e=>{S.text.timing=S.text.timing||{};S.text.timing.read_ahead=parseFloat(e.target.value);mark()}},
   ...[[0,"on the beat"],[0.5,"½ beat early"],[1,"1 beat early"],[2,"2 beats early"]].map(([v,l])=>{const o=$("option",{value:v,text:l});if(readAhead()===v)o.selected=true;return o}));
 const stemLabel=()=>{const st=S.stems.filter(s=>!s.reference).map(s=>s.file),rf=S.stems.filter(s=>s.reference).map(s=>s.file);
  const allSt=st.length&&st.every(f=>chosen.includes(f)),anySt=st.some(f=>chosen.includes(f)),hasRf=rf.some(f=>chosen.includes(f));
  if(fillGaps())return "Play: reference (stems where it's missing) ▾";
  return "Play: "+(!chosen.length?"nothing":hasRf&&!anySt?"reference":allSt&&!hasRf?"all stems":allSt&&hasRf?"reference + all stems":`${chosen.length} of ${S.stems.length}`)+" ▾"};
 const sbtn=$("button",{title:"Which stems play here",onclick:e=>{e.stopPropagation();pop.classList.toggle("open")}},stemLabel());
 const boxes=S.stems.map(s=>{const c=$("input",{type:"checkbox"});c.checked=chosen.includes(s.file);
  c.onchange=()=>{chosen=c.checked?[...chosen,s.file]:chosen.filter(f=>f!==s.file);sbtn.textContent=stemLabel();if(playing)play(beatsNow())};return [s.file,c,$("label",{class:s.reference?"ref":""},c,s.name)]});
 const setAll=on=>{chosen=on?S.stems.map(s=>s.file):[];boxes.forEach(([f,c])=>c.checked=on);sbtn.textContent=stemLabel();if(playing)on?play(beatsNow()):stop()};
 const setOnly=list=>{chosen=list.map(s=>s.file);boxes.forEach(([f,c])=>c.checked=chosen.includes(f));sbtn.textContent=stemLabel();if(playing)chosen.length?play(beatsNow()):stop()};
 const pop=$("div",{class:"stempop",onclick:e=>e.stopPropagation()},$("div",{class:"row",style:"margin-bottom:8px"},$("span",{class:"lbl",text:"Play these stems"}),
   S.stems.some(s=>s.reference)?$("button",{class:"mini",onclick:()=>setOnly(S.stems.filter(s=>s.reference))},"Reference"):"",
   $("button",{class:"mini",onclick:()=>setOnly(S.stems.filter(s=>!s.reference))},"All stems"),$("button",{class:"mini",onclick:()=>setAll(false)},"None")),
  $("div",{class:"stems"},...boxes.map(x=>x[2])));
 const stems=$("div",{class:"stemwrap"},sbtn,pop);
 return [$("div",{class:"tapbar"},
  $("div",{class:"seg lmode",title:"Quick: record only the sections that still need taps, straight on into the very next part, otherwise a jump with the pre-roll. Complete: straight through from the playhead."},
   ...[["complete","Complete"],["quick","Quick"]].map(([v,l])=>$("button",{class:LMODE===v?"on":"",...(rec?{disabled:""}:{}),onclick:()=>{LMODE=v;try{localStorage.setItem("tb.lyrmode",v)}catch(e){}draw()}},l))),
  $("button",{class:"recall",title:LMODE==="quick"?"Record the sections that still need taps, from the first one, each with the pre-roll and a count-in":"Record from the playhead, straight through (pre-roll with a count-in). Move the playhead by clicking the song bar.",onclick:()=>{if(rec){stopRecording();return}
   if(!coreList().length){const st=document.getElementById("tapstatus");if(st)st.textContent=noCoreReason();return}LMODE==="quick"?recordNext():recordFrom(playing?beatsNow():posBeats)}},rec?"■ Stop recording":"● Record sections"),
  $("button",{id:"playbtn",onclick:()=>{rec=null;playing||starting?stop():play(posBeats)}},"▶ Play"),
  $("button",{title:"Back to the start",onclick:()=>{stop();posBeats=0;refreshTaps();tick()}},"⏮"),$("span",{class:"pos",id:"pos",text:fmt(posBeats)}),
  $("span",{class:"lbl",text:"Pre-roll"}),$("select",{class:"occ",title:"How long recording plays before the slides to tap, with a count-in in the last bar",
   onchange:e=>{PRE=+e.target.value;try{localStorage.setItem("tb.preroll",PRE)}catch(x){}}},...[0.5,1,1.5,2,2.5,3].map(v=>{const o=$("option",{value:v,text:(v===0.5?"½":String(v).replace(".5","½"))+(v>1?" bars":" bar")});if(v===PRE)o.selected=true;return o})),
  $("span",{class:"lbl",text:"Snap"}),qsel,$("span",{class:"lbl",text:"Export shift"}),ra,
  $("button",{title:"Space the slides of every section that isn't tapped yet evenly, on downbeats",onclick:autofillAll},"Autofill"),stems,
  $("span",{class:"status",id:"tapstatus"}))]}
// Play uses the reference recording when the song has one, otherwise all the full stems.
// With a section map that leaves parts out, the stems play there (fillGaps).
function defaultStems(){const r=S.stems.filter(s=>s.reference);if(r.length&&refGaps().length)return S.stems.map(s=>s.file);return (r.length?r:S.stems).map(s=>s.file)}
function fillGaps(){if(!refGaps().length||!chosen||!chosen.some(f=>f.startsWith("ref:")))return false;const d=defaultStems();return d.length===chosen.length&&d.every(f=>chosen.includes(f))}
// keep a lyric section's card where it is on screen through a redraw (changing layout changes the cards' heights;
// linking can move a card to another place in the song order)
const secCard=n=>n==null?null:[...document.querySelectorAll(".section.group[data-sec]")].find(e=>e.dataset.sec===n)||null;
function topSection(){const m=document.getElementById("main").getBoundingClientRect(),band=document.querySelector(".band"),top=band?band.getBoundingClientRect().bottom:m.top;
 const y=top+Math.min(160,(m.bottom-top)/4),cs=[...document.querySelectorAll(".section.group[data-sec]")];      // the card a little below the pinned bar
 const c=cs.find(e=>e.getBoundingClientRect().bottom>y)||cs[cs.length-1];return c?c.dataset.sec:null}
function keepSection(name,fn){const m=document.getElementById("main"),el=secCard(name),y0=el?el.getBoundingClientRect().top:null;fn();
 if(y0==null)return;const fix=()=>{const nu=secCard(name);if(nu)m.scrollTop+=nu.getBoundingClientRect().top-y0};
 fix();requestAnimationFrame(fix)}          // and again once the slide text boxes have grown to fit (next frame)
// ---- Español: one Español slide beside each English chunk, on the same timing --------------
// Kept in S.text.spanish = {source, slides: {"<lyric section>": [{en, es, state, by, at, split}]}} (spanish_lyrics.py).
// Published versions come first (CCLI covers translating only when there's none); Translate fills empty slides only.
let esTrans=false,esLoad=null,esJob=null,esMsg="",esWarn=false;
const esNorm=t=>(t||"").toLowerCase().replace(/[^\p{L}\p{N}]+/gu," ").trim();
function esSp(){return S.text.spanish=S.text.spanish&&typeof S.text.spanish==="object"?S.text.spanish:{slides:{}}}
function esSections(order){const out=[];order.forEach(b=>{out.push({name:b.name,b,en:b.slides[DEF]||[]});
 ((S.text.alternates||{})[b.name]||[]).forEach(a=>out.push({name:b.name+" · "+a.name,b,alt:a.name,en:(a.slides||[]).map(x=>x.text||"")}))});return out}
// the saved list put back beside the English it was written for (slides added, removed or moved since)
function esList(name,en){const sp=esSp(),old=sp.slides[name]||[];
 if(old.length===en.length&&old.every((e,i)=>esNorm(e.en)===esNorm(en[i])))return old;
 const used=new Set(),out=en.map(t=>{const k=old.findIndex((e,j)=>!used.has(j)&&esNorm(e.en)===esNorm(t));if(k<0)return {en:t,es:""};used.add(k);return Object.assign({},old[k],{en:t})});
 out.forEach((e,i)=>{if(!e.es&&old[i]&&!used.has(i)&&old[i].es&&!en.some(t=>esNorm(t)===esNorm(old[i].en))){out[i]=Object.assign({},old[i],{en:en[i]});used.add(i)}});
 if(out.some(e=>e.es))sp.slides[name]=out;else delete sp.slides[name];return out}
// ---- the Español layout: a section's Spanish slides, made of whole chunks' Spanish or typed by hand ----
// Until someone groups, rewords or retaps them they are made fresh from the translation (and the song's default layout) every time, and
// aren't saved: only a section that was changed by hand keeps its Español slides.
const esSeen={},esCache={};
const esJoin=p=>p.length&&p.every(x=>x)?p.join("\n"):"";
function esDerive(b,lines){const dl=defaultLayout(),def=b.slides[DEF]||[];if(dl===DEF||!(b.slides[dl]||[]).length)return lines.slice();
 const st=chunkMatches(b,dl);return st.map((j,n)=>{if(j<0)return "";const nx=st.slice(n+1).find(x=>x>=0),end=nx==null?def.length:nx,idx=[];
  for(let i=j;i<end;i++)if((def[i]||"").trim())idx.push(i);return esJoin(idx.map(i=>lines[i]))})}
function esSync(b){const cur=esLinesAll(b),old=esSeen[b.name]||cur;esSeen[b.name]=cur;const sl=b.slides[ES];
 if(!sl||(JSON.stringify(sl)===esCache[b.name]&&!ownHas(b,ES))){b.slides[ES]=esDerive(b,cur);esCache[b.name]=JSON.stringify(b.slides[ES]);return}   // not changed by hand: follows the words
 if(old.length!==cur.length||old.every((x,i)=>x===cur[i]))return;
 const idx=(b.slides[DEF]||[]).map((t,i)=>t.trim()?i:-1).filter(i=>i>=0),runs=runsOf(idx.map(i=>old[i]),sl,true);
 if(!runs)return;const oi=slideIdx(b,ES);runs.forEach((r,n)=>{sl[oi[n]]=esJoin(r.map(j=>cur[idx[j]]))})}                  // whole chunks: they take the new words; reworded ones stay
function esEnsure(){if(S.text)S.text.blocks.forEach(esSync)}
function esForget(b){delete b.slides[ES];delete esCache[b.name];Object.keys(taps).forEach(k=>{if(k[0]==="@"&&k.includes('"'+ES+'"')&&k.includes(JSON.stringify(b.name)))delete taps[k]})}
function esStrip(){if(S.text)S.text.blocks.forEach(b=>{if(b.slides[ES]&&JSON.stringify(b.slides[ES])===esCache[b.name]&&!ownHas(b,ES))delete b.slides[ES]})}
function esCounts(order){const c={slides:0,filled:0,published:0,translated:0,checked:0,split:0};
 esSections(order).forEach(s=>{const L=esList(s.name,s.en);s.en.forEach((t,i)=>{if(!t.trim())return;c.slides++;const e=L[i]||{};if(e.es){c.filled++;c[e.state||"translated"]++;if(e.split)c.split++}})});return c}
function esSet(name,en,i,v){const sp=esSp();let L=esList(name,en);if(!sp.slides[name]){L=en.map(t=>({en:t,es:""}));sp.slides[name]=L}
 const e=L[i],was=e.es;e.es=v.replace(/\s+/g," ").trim();delete e.split;
 if(!e.es){delete e.state;delete e.by;delete e.at}else if(!was||e.state==="checked"&&was!==e.es){e.state=e.state==="published"&&was?"published":"translated";delete e.by;delete e.at}
 mark()}
const ES_CHIP={published:["Published","var(--green-bg2)","var(--green2)","From the published Español version"],translated:["Translated","var(--tint1)","var(--blue3)","Not checked by someone who speaks Español yet. Click once someone has checked it."],
 checked:["Checked","var(--green-bg2)","var(--green2)",""],split:["Check split","var(--attn-bg2)","var(--attn-soft)","Lines were joined or split to fit the English slides. Click when it reads right."]};
function esChip(name,en,i){const L=esList(name,en),e=L[i]||{};if(!e.es)return $("span",{class:"eschip none",text:"Empty"});
 const k=e.split?"split":e.state||"translated",[label,bg,fg,tip]=ES_CHIP[k];
 const t=k==="checked"?("Checked"+(e.by?" by "+e.by:"")+(e.at?" on "+e.at:"")+". Click to mark it not checked."):tip;
 return $("button",{class:"eschip",style:`background:${bg};color:${fg}`,title:t,onclick:()=>{
  if(k==="split")delete e.split;else if(k==="translated"){e.state="checked";e.at=new Date().toLocaleDateString("en-CA")}else if(k==="checked"){e.state="translated";delete e.by;delete e.at}else return;
  esSp().slides[name]=L;mark();draw()}},label)}
function esBox(s){const en=s.en;if(!en.some(t=>t.trim()))return null;const L=esList(s.name,en);
 const rows=$("div",{class:"esrows"},$("div",{class:"esrow eshead"},$("span",{text:"#"}),$("span",{text:"English (Default)"}),$("span",{text:"Español"}),$("span")));
 en.forEach((t,i)=>{if(!t.trim())return;const e=L[i]||{};
  rows.append($("div",{class:"esrow"+(e.split?" warn":"")},$("span",{class:"esn",text:String(i+1)}),$("span",{class:"esen",text:t.replace(/\n/g," / ")}),
   $("input",{class:"esin",lang:"es",value:e.es||"",placeholder:"No Español yet","aria-label":"Español for "+s.name+" slide "+(i+1),onchange:ev=>{esSet(s.name,en,i,ev.target.value);draw()}}),esChip(s.name,en,i)))});
 return $("div",{class:"section group"},$("div",{class:"shead"},$("span",{class:"dot",style:`background:${secColor(s.b.name)}`}),$("b",{text:s.name}),
  $("span",{style:"flex:1"}),$("small",{text:s.alt?"Alternate":""})),rows)}
function esStatusBar(order){const c=esCounts(order),src=(esSp().source||"");
 const kids=[];if(src)kids.push($("span",{class:"eschip",style:"background:var(--green-bg2);color:var(--green2)",text:"From "+src.replace(/^Published: /,"")}));
 kids.push($("span",{text:c.filled+" of "+c.slides+" slides have Español"}));
 if(c.translated)kids.push($("span",{class:"esamber",text:c.translated+" translated, not checked yet"}));
 if(c.split)kids.push($("span",{class:"esamber",text:c.split+" to check where lines were joined or split"}));
 if(esJob)kids.push($("span",{class:"esamber",text:esJob.msg||"Translating…"}));
 kids.push($("span",{style:"flex:1"}),$("span",{class:"lbl",text:"Every build adds an Español +LYRICS track"}));
 const out=[$("div",{class:"esstatus"},...kids)];if(esMsg)out.push($("div",{class:"notice"},$("span",{text:esMsg}),$("span",{style:"flex:1"}),$("button",{onclick:()=>{esMsg="";draw()}},"OK")));return out}
// Español import/export lives in the top Import and Export menus; each one shows the Español view so its result is seen
function esShow(){if(!S.text||rec)return false;tab="lyrics";ver=DEF;esTrans=true;sel=null;return true}
function esTransOpen(){if(!esShow())return;draw()}
function esLoadOpen(){if(!esShow())return;esLoad={mode:"paste",words:"",keep:true,meaning:!!S.spanish_engine};esWarn=false;esClip();draw()}
function esTranslateOpen(){if(!esShow())return;esWarn=true;esLoad=null;draw()}
function esReviewOpen(){if(!esShow())return;draw();esReview()}
function esCheckedOpen(){if(!esShow())return;draw();esChecked()}
async function esPost(url,body){const r=await fetch(url,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)});const j=await r.json().catch(()=>({}));if(!r.ok)throw new Error(j.error||("HTTP "+r.status));return j}
function esLoadCard(){const L=esLoad;const mode=(m,label)=>$("button",{class:L.mode===m?"on":"",onclick:()=>{L.mode=m;L.result=null;L.err="";if(m==="paste")esClip();if(m==="pc"&&!L.pc)esPcFind("");draw()}},label);
 const pick=(accept,fn)=>{const f=$("input",{type:"file",accept,style:"display:none",onchange:async ev=>{const file=ev.target.files[0];if(file)await fn(file)}});document.body.append(f);f.click();setTimeout(()=>f.remove(),60000)};
 const b64=async file=>{const buf=new Uint8Array(await file.arrayBuffer());let bin="";for(let i=0;i<buf.length;i+=32768)bin+=String.fromCharCode.apply(null,buf.subarray(i,i+32768));return btoa(bin)};
 const run=async body=>{L.busy=true;L.err="";L.prog="";L.last=body;draw();try{
   const meaning=!!(L.meaning&&S.spanish_engine),base=Object.assign({text:S.text,keep:L.keep,meaning},body);
   let r=await esPost("api/spanish/match",base);
   if(r.need){L.back=await esBack(r.need,L);r=await esPost("api/spanish/match",Object.assign({},base,{back:L.back}))}
   L.result=r}catch(e){L.err=e.message}L.busy=false;L.prog="";draw()};
 const busy=L.busy?{disabled:"true"}:{};
 const left=$("div",{class:"esleft"},$("div",{class:"seg"},mode("paste","Clipboard"),mode("txt","Text file"),mode("pdf","PDF"),mode("pc","Planning Center"),mode("pro","ProPresenter")));
 if(L.mode==="paste"){const ta=$("textarea",{class:"espaste",placeholder:"Paste the Español song with its section names (Verso 1, Coro, Puente…). SongSelect's lyrics copy straight in.",oninput:ev=>{L.words=ev.target.value}});ta.value=L.words||"";
  left.append(ta,$("button",Object.assign({class:"primary",onclick:()=>run({words:L.words,name:"pasted words"})},busy),"Line them up"))}
 else if(L.mode==="pc"){const q=$("input",{class:"esin",placeholder:"Español title, if it's its own song in Planning Center",value:L.q||"",oninput:ev=>{L.q=ev.target.value},onkeydown:ev=>{if(ev.key==="Enter")esPcFind(L.q)}});
  left.append($("div",{class:"esq"},q,$("button",{onclick:()=>esPcFind(L.q)},"Search")),$("p",{class:"hint",text:L.pcMsg||"Arrangements of this song (a Español arrangement shows here), or search for the Español title."}));
  (L.pc||[]).forEach(a=>left.append($("button",Object.assign({class:"espc",onclick:()=>run({pc:{song_id:a.song_id,id:a.id},name:"Planning Center: "+a.song+" / "+a.name})},busy),
   $("b",{text:a.song+" · "+a.name}),$("small",{text:a.lines+" lines"+(a.sections&&a.sections.length?" · "+a.sections.slice(0,6).join(", "):"")}))))}
 else{const what={txt:[".txt,.text","Choose a text file"],pdf:[".pdf","Choose a PDF (SongSelect's lyrics or chord sheet)"],pro:[".pro","Choose a ProPresenter file"]}[L.mode];
  left.append($("button",Object.assign({class:"primary",onclick:()=>pick(what[0],async file=>{
   if(L.mode==="pdf")run({pdf:await b64(file),name:file.name});else if(L.mode==="pro")run({data:await b64(file),name:file.name});else run({words:await file.text(),name:file.name})})},busy),what[1]))}
 const right=$("div",{class:"esright"},$("span",{class:"lbl",text:"How it lines up with the English"}));
 if(L.err)right.append($("div",{class:"notice warn",text:L.err}));
 if(L.busy)right.append($("p",{class:"hint",text:L.prog||"Lining up…"}));
 if(L.result){L.result.rows.forEach(r=>right.append($("div",{class:"esmatch"+(/check|order/.test(r.what)?" warn":r.lines?"":" miss")},$("b",{text:r.es||"—"}),$("span",{text:"→"}),$("b",{text:r.en}),$("span",{text:r.what}))));
  if(L.result.unused.length)right.append($("p",{class:"hint",text:"Not used: "+L.result.unused.join(", ")}))}
 else if(!L.busy)right.append($("p",{class:"hint",text:"Sections pair by name (Verso → Verse, Coro → Chorus, Puente → Bridge). Then the Español words are spread over the English slides: each slide gets about its English share of the words, breaking at the end of an Español line where it can, else at punctuation. Slides that had to break inside an Español line, or join lines, are marked Check split. A section the Español song doesn't have stays empty."}));
 const keep=$("input",{type:"checkbox",onchange:ev=>{L.keep=ev.target.checked;L.result=null;draw()}});keep.checked=L.keep;
 const mean=$("input",{type:"checkbox",onchange:ev=>{L.meaning=ev.target.checked;L.result=null;draw()}});mean.checked=L.meaning&&!!S.spanish_engine;if(!S.spanish_engine)mean.disabled=true;
 return $("div",{class:"section esload"},$("div",{class:"shead"},$("b",{text:"Load published Español"}),$("span",{style:"flex:1"}),$("button",{onclick:()=>{esLoad=null;draw()}},"Cancel")),
  $("div",{class:"esgrid"},left,right),$("div",{class:"esfoot"},$("label",{},keep," Keep Español already typed"),
   $("label",{title:S.spanish_engine?"Puts each Español line into English on this Mac, and matches sections and slides by what they say, not by their names. It never comes back word for word, but it gets close. Takes a minute.":"Needs the translation model: install it in Settings › Lyrics."},mean," Match by meaning (needs the translation model)"),$("span",{style:"flex:1"}),
   $("button",Object.assign({class:"primary",onclick:()=>{S.text.spanish=L.result.spanish;esLoad=null;esMsg="Published Español loaded. Look over any slide marked Check split.";mark();draw()}},L.result?{}:{disabled:"true"}),"Use these")))}
// the Español lines put into English on this Mac, to match sections and slides by what they say
async function esBack(lines,L){const have=L.back||{},want=lines.filter(l=>!have[l]);if(!want.length)return have;
 L.prog="Reading the Español into English… 0 of "+want.length;draw();
 await esPost("api/spanish/translate",{lines:want,known:{},direction:"en"});
 for(;;){await new Promise(r=>setTimeout(r,800));const d=await esPost("api/spanish/progress",{});
  L.prog="Reading the Español into English… "+Math.min(d.done||0,want.length)+" of "+want.length;if(esLoad===L)draw();
  if(!d.running){if(d.error)throw new Error("The translation model stopped: "+d.error);const out=Object.assign({},have);want.forEach(l=>{if(d.spanish&&d.spanish[l])out[l]=d.spanish[l]});return out}}}
async function esClip(){if(!esLoad||esLoad.words)return;try{const t=await navigator.clipboard.readText();if(esLoad&&t&&t.trim()&&!esLoad.words){esLoad.words=t;draw()}}catch(e){}}
async function esPcFind(q){const L=esLoad;if(!L)return;L.pcMsg="Looking in Planning Center…";L.pc=[];draw();
 try{L.pc=await esPost("api/spanish/pc",{q:q||""});L.pcMsg=L.pc.length?"":"Nothing with that title in Planning Center."}catch(e){L.pcMsg=e.message}draw()}
async function esTranslate(){const order=esOrder(),want=[],known={};
 esSections(order).forEach(s=>{const L=esList(s.name,s.en);s.en.forEach((t,i)=>{if(!t.trim())return;const e=L[i]||{};if(e.es)known[t]=e.es;else if(!want.includes(t))want.push(t)})});
 if(!want.length){esMsg="Every slide already has Español.";draw();return}
 esJob={msg:"Translating "+want.length+" lines…"};draw();
 try{await esPost("api/spanish/translate",{lines:want,known})}catch(e){esJob=null;esMsg=e.message;draw();return}
 const poll=async()=>{let d;try{d=await esPost("api/spanish/progress",{})}catch(e){setTimeout(poll,2000);return}
  let n=0;esSections(esOrder()).forEach(s=>{const L=esList(s.name,s.en);s.en.forEach((t,i)=>{const es=d.spanish&&d.spanish[t];if(es&&t.trim()&&!(L[i]||{}).es){esSet(s.name,s.en,i,es);n++}})});
  esJob={msg:"Translating: "+(d.done||0)+" of "+(d.total||want.length)};
  if(d.running){if(tab==="lyrics"&&esTrans&&!(document.activeElement&&document.activeElement.classList.contains("esin")))draw();setTimeout(poll,1000);return}
  esJob=null;esMsg=d.error?"Translation stopped: "+d.error:"Translated. It's a machine translation of song words: have someone who speaks Español check it (Send for review).";draw()};
 setTimeout(poll,800)}
function esOrder(){const order=[];S.sections.forEach(s=>{const b=block(S.text.mapping[s.index]);if(b&&!order.includes(b))order.push(b)});S.text.blocks.forEach(b=>{if(!order.includes(b))order.push(b)});return order}
async function esReview(){try{const r=await esPost("api/spanish/review",{text:S.text});
 esMsg="Wrote “"+r.name+"” in the song's Bridgework folder. Send it to someone who speaks Español: they fix the Español column and put an x under OK for each line that's right. Then use Import lyrics › Checked Español sheet."}catch(e){esMsg=e.message}draw()}
function esChecked(){const f=$("input",{type:"file",accept:".csv,text/csv",style:"display:none",onchange:async ev=>{const file=ev.target.files[0];if(!file)return;
  const by=(prompt("Who checked it?",localStorage.getItem("esCheckedBy")||"")||"").trim();if(by)localStorage.setItem("esCheckedBy",by);
  try{const r=await esPost("api/spanish/checked",{text:S.text,csv:await file.text(),by});S.text.spanish=r.spanish;mark();
   esMsg=r.checked+" slides marked checked"+(r.changed?", "+r.changed+" changed":"")+"."}catch(e){esMsg=e.message}draw()}});
 document.body.append(f);f.click();setTimeout(()=>f.remove(),60000)}
function esWarnCard(){return $("div",{class:"notice eswarn"},$("div",{},$("b",{text:"Translate only when there's no published Español version."}),
  $("p",{text:"CCLI's licence covers translating a song only when no published version exists, and the translation stays in your own services. Check SongSelect and MultiTracks first. If there is one, use Load published Español instead. Translated slides stay marked Translated until someone who speaks Español checks them."})),
 $("div",{class:"eswarnbtns"},$("button",{onclick:()=>{esWarn=false;draw()}},"Cancel"),$("button",{class:"primary",onclick:()=>{esWarn=false;esTranslate()}},"No published version: translate")))}
function esDraw(m,order){m.append(...esStatusBar(order));if(esWarn)m.append(esWarnCard());if(esLoad)m.append(esLoadCard());esSections(order).forEach(s=>{const x=esBox(s);if(x)m.append(x)})}
// ---- made layouts: add, rename, chunks per slide, back to Default, delete (every lyric section carries each one) ----
function addLayout(){if(rec)return;histPush();let n=1;while(customNames().includes("Layout "+n)||BASE_LAYOUTS.includes("Layout "+n))n++;
 const name="Layout "+n;S.text.blocks.forEach(b=>b.slides[name]=[...(b.slides[DEF]||[])]);ver=name;esTrans=false;sel=null;mark();draw()}
// a made layout, one section: it follows the chunks' timing, or keeps cues of its own (needed when its slides don't start at chunks)
function layoutTiming(b){const v=ver,own=ownHas(b,v),al=layoutAligned(b,v),out=[],runs=chunkRuns(b,v);
 const wordBtn=!runs?$("button",{class:"sbtn",title:"Put this section's slides back to whole chunks of the Default (slides you reworded start over from the chunks)",onclick:()=>{
   if(!confirm("Put “"+b.name+"” in “"+v+"” back to the Default chunks, one chunk to a slide? Your rewording in this layout is replaced."))return;
   histPush();(b.slides[v]||[]).forEach((_,i)=>delete taps[ownKey(v,b,i)]);b.slides[v]=[...chunkList(b,v)];storeTaps();mark();draw()}},"Back to chunks"):"";
 const clear=()=>{histPush();ownKeysOf(b).filter(k=>{try{return JSON.parse(k.slice(1))[0]===v}catch(e){return false}}).forEach(k=>delete taps[k]);storeTaps();mark();draw()};
 if(own){out.push($("span",{class:"lyown",title:"This section keeps its own cues in this layout. They don't follow the chunks."},"Own timing"),
   $("button",{class:"sbtn recbtn",title:"Tap this layout's slides for this section again",onclick:()=>{stopRecording();recordOwn(b)}},"● Record"),
   $("button",{class:"sbtn",...(al?{title:"Go back to the chunks' timing"}:{disabled:"",title:"Some slides don't start at a chunk, so they need cues of their own"}),onclick:clear},"Use chunk timing"))}
 else if(al){out.push($("span",{class:"lyfollow",title:"Every slide starts at a chunk, so it follows the chunks' timing"},"Follows chunks"),
   $("button",{class:"sbtn",title:"Start from the chunks' times, then tap or move them for this layout only",onclick:()=>{histPush();const t=layoutTimes(b,v);ownEntries(v,b).forEach(e=>{if(t[e.i]!=null)taps[e.key]=t[e.i]});storeTaps();mark();draw()}},"Time separately"))}
 else out.push($("span",{class:"lywarn",title:"Some slides don't start where a chunk starts, so they can't follow the chunks' timing. Tap them here."},"Needs its own timing"),
   $("button",{class:"sbtn recbtn",onclick:()=>{stopRecording();recordOwn(b)}},"● Record"));
 if(wordBtn)out.push(wordBtn);return out}
function layoutMenu(){const name=ver,es=ver===ES,more=$("div",{class:"menu"}),made=!es&&isCustom(name),shown=es?"Español":layoutLabel(name),dl=defaultLayout();
 more.append($("button",{class:"mixbtn more",title:"More for “"+shown+"”",onclick:e=>{e.stopPropagation();more.classList.toggle("open")}},"⋯"));
 const all=f=>{histPush();S.text.blocks.forEach(b=>{b.slides[name]=f(b)});mark();draw()},close=()=>more.classList.remove("open");
 const built=es?"Español is a language, not a layout":"Default is built in: builds use its name";
 const item=(label,on,fn,o={})=>$("button",{class:o.danger?"danger":"",title:on?(o.title||""):(o.why||built),...(on?{}:{disabled:""}),onclick:()=>{close();fn()}},label);
 const isDef=!es&&dl===name;
 more.append($("div",{class:"items"},
  item(isDef?"★ Default layout (click to clear)":"Set “"+shown+"” as the default layout",!es&&!rec,()=>setDefaultLayout(isDef?DEF:name),{title:"The layout used unless a service picks another",why:"Español follows a layout; pick the layout it goes with"}),
  item("Rename “"+shown+"”…",made,()=>{const n=(prompt("Rename the layout",name)||"").trim().slice(0,30);if(!n||n===name)return;
    if(BASE_LAYOUTS.includes(n)||customNames().includes(n)||/^(default|español|espanol)$/i.test(n)){alert("There's already a layout called “"+n+"”.");return}
    histPush();S.text.blocks.forEach(b=>{if(b.slides[name]){b.slides[n]=b.slides[name];delete b.slides[name]}});if(dl===name)S.text.timing.default_layout=n;ver=n;mark();draw()}),
  item("Chunks per slide…",made||es,()=>{const n=parseInt(prompt("How many chunks on each slide? Every section of “"+name+"” is regrouped, and its changes in this layout are replaced.","2"),10);if(!(n>=1&&n<=8))return;
    all(b=>{const o=chunkList(b,name),p=[];for(let i=0;i<o.length;i+=n)p.push(o.slice(i,i+n).join("\n"));return p})},{title:"Make every slide in this layout hold this many chunks of the Default"}),
  item("Match Default…",made,()=>{if(confirm("Start “"+name+"” over as a copy of Default? Your changes to this layout are replaced."))all(b=>[...(b.slides[DEF]||[])])},{title:"Start this layout over as a copy of Default"}),
  item("Start Español over…",es,()=>{if(!confirm("Start the Español slides over, grouped like the song's default layout? Its changes and its own cues are replaced."))return;
    histPush();S.text.blocks.forEach(esForget);storeTaps();mark();draw()},{title:"Make the Español slides again from the translation"}),
  item("Delete “"+shown+"”…",made,()=>{if(!confirm("Delete the layout “"+name+"”? The Default slides and their timing stay."))return;
    histPush();S.text.blocks.forEach(b=>delete b.slides[name]);if(dl===name)delete S.text.timing.default_layout;ver=DEF;mark();draw()},{danger:true})));
 return more}
function drawLyrics(m){if(!taps){loadTaps();histReset();openSecs.clear();recOpened.clear();recOpenName=null}nowKey="";const stemKey=S.stems.map(s=>s.file).join("|")+"#"+JSON.stringify(refGaps());if(!chosen||chosenKey!==stemKey){chosen=defaultStems();chosenKey=stemKey}   // the reference if there is one, else every stem
 const E=tapEntries();if(ptr>E.length)ptr=0;
 const counts={};Object.values(S.text.mapping).forEach(v=>{if(v)counts[v]=(counts[v]||0)+1});
 const order=[];S.sections.forEach(s=>{const b=block(S.text.mapping[s.index]);if(b&&!order.includes(b))order.push(b)});
 S.text.blocks.forEach(b=>{if(!order.includes(b))order.push(b)});
 if(!esTrans&&ver!==DEF&&ver!==ES&&!customNames().includes(ver))ver=DEF;
 esEnsure();
 const layoutTitle=v=>v===DEF?"The smallest chunks of lyrics. These are the ones you tap; every other layout follows their timing.":v===ES?"The Spanish slides. They start as the Spanish for each chunk, grouped like the song's default layout, and follow the Default timing until you group, reword or retap them.":"Your own grouping of the lyrics. Each slide shows when the first words on it were tapped.";
 const goLayout=v=>()=>{if(rec||(v===ver&&!esTrans))return;keepSection(topSection(),()=>{ver=v;esTrans=false;sel=null;draw()})};
 const lchip=(v,label,cls,title,on)=>$("button",{class:"mixchip "+cls+(on?" cur":""),"aria-pressed":on?"true":"false",title,onclick:goLayout(v)},label);
 const dl=defaultLayout(),dstar=v=>v===dl?"★ ":"";
 const esMiss=ver===ES&&!esTrans?S.text.blocks.reduce((n,b)=>n+esLinesAll(b).filter((x,i)=>!x&&(b.slides[DEF]||[])[i]&&(b.slides[DEF][i]||"").trim()).length,0):0;
 const hintTxt=esTrans?"The Español translation, one line for each Default slide. Pick a layout above to go back to the slides.":ver===ES?"Español has slides of its own, built like a layout from the Spanish for each chunk. It follows the Default timing until you retap it."+(esMiss?" "+esMiss+" chunk"+(esMiss>1?"s have":" has")+" no Español yet: Import lyrics ▾ › Español translation… (or type its slide below).":""):isCustom(ver)?"A layout is built from the Default chunks and follows their timing. A section whose slides don't start where a chunk starts needs its own timing: use Record on that section.":(S.text.source?"From "+S.text.source+(S.text.edited?" · edited":""):"");
 const vbar=$("div",{class:"cardhead mixhead layoutbar"},$("h3",{text:"Layouts"}),
  $("button",{class:"mixchip newmix",title:"Make another way of grouping the lyrics into slides. It starts as a copy of Default and follows its timing.",...(rec?{disabled:""}:{}),onclick:addLayout},"+ New layout"),
  $("span",{class:"mixsep"}),
  lchip(DEF,dstar(DEF)+"Default",dl===DEF?"def":"",layoutTitle(DEF)+(dl===DEF?" This is the song's default layout.":""),ver===DEF&&!esTrans),
  lchip(ES,"Español","",layoutTitle(ES),ver===ES&&!esTrans),
  ...customNames().map(v=>lchip(v,dstar(v)+v,dl===v?"def":"",layoutTitle(v)+(dl===v?" This is the song's default layout.":""),v===ver&&!esTrans)),
  $("span",{style:"flex:1"}),
  layoutMenu());
 const vhint=hintTxt?$("div",{class:"verhint",text:hintTxt}):"";
 const secbar=esTrans?"":$("div",{class:"secbar"},ver===ES?"":$("button",{onclick:()=>{const n=(prompt("Name for the new section (e.g. TAG)")||"").trim();if(!n||block(n))return;
   S.text.blocks.push({name:n,lines:[],slides:{[DEF]:[""]}});openSecs.add(n);mark();draw();focusTile(n,0,0)}},"+ New section"),
  $("button",{id:"openall",title:"Open or close every lyric section",onclick:e=>setAllOpen(!e.currentTarget.dataset.on)},"Open all"));
 const panel=$("div",{class:"card lyrpanel"+(rec?" recsticky":"")});       // like the Stem mix card: layouts on top, then the recording bar, the tips and the section bar
 panel.append(vbar);
 const hint=$("p",{class:"hint"});hint.innerHTML=`<b>Record sections</b> records from the playhead (click the song bar to move it) after the pre-roll, with a count-in, then carries on into the next sections that need taps; press <kbd>Space</kbd> each time the next slide should appear and <kbd>Backspace</kbd> to undo a tap. Otherwise <kbd>Space</kbd> plays / pauses. Each section is recorded once and reused every time the song comes back to it. Click a slide, its time or its marker (<kbd>⌘</kbd>-click or <kbd>Shift</kbd>-click for more), then <kbd>←</kbd> <kbd>→</kbd> moves them a beat (in another layout that slide gets a time of its own). Double-click a slide to edit its text. In the text: <kbd>⌥ Option</kbd> + <kbd>Return</kbd> splits a slide at the cursor, <kbd>Backspace</kbd> at its start joins it to the one above.`;
 const howto=$("details",{class:"howto"},$("summary",{text:"How recording works"}),hint);
 howto.open=howtoOpen;howto.ontoggle=()=>{howtoOpen=howto.open};
 panel.append($("div",{class:"lyrbody"},...tapBar(),$("div",{class:"recplan",id:"recplan",text:planText()}),howto,vhint,songBar()));
 m.append(panel);
 if(!coreList().length)m.append($("div",{class:"notice",text:noCoreReason()}));
 if(refLooksOff()&&chosen.some(f=>f.startsWith("ref:")))m.append($("div",{class:"notice warn"},$("span",{text:refOffText()+" Taps made against it can land in the wrong place."}),
  $("button",{class:"primary",onclick:()=>{stop();tab="tracks";draw();if(canFind())findSections()}},canFind()?"Find its sections →":"Check it on the Tracks tab →")));
 if(esTrans)esDraw(m,order);else{m.append(secbar);order.forEach(b=>m.append(groupBox(b,counts[b.name]||0)))}
 updOpenAll();refreshTaps();tick()}
document.addEventListener("keydown",e=>{if(tab!=="lyrics"||!S||!S.text||e.metaKey||e.ctrlKey||e.altKey)return;
 const t=e.target.tagName;if(/^(TEXTAREA|INPUT|SELECT)$/.test(t)&&!rec)return;     // typing in the slides
 if(e.code==="Space"){e.preventDefault();if(rec)tapNow();else playing||starting?stop():play(posBeats)}
 else if(e.key==="Backspace"||e.key==="Delete"){if(rec){if(e.key==="Backspace"){e.preventDefault();untap()}}else if(e.key==="Backspace"&&unmove())e.preventDefault();else if(sel&&t!=="BUTTON"){e.preventDefault();deleteSel()}}
 else if(e.key==="Enter"){if(t==="BUTTON")return;e.preventDefault();if(rec)stopRecording();else playing||starting?stop():play(posBeats)}
 else if(e.key==="Escape"){if(sel){sel=null;refreshTaps()}else if(rec)stopRecording()}
 else if(sel&&(e.key==="ArrowLeft"||e.key==="ArrowRight")){e.preventDefault();nudge(e.key==="ArrowLeft"?-1:1)}});

// ---- stems & routing ---------------------------------------------------------
let tab="song", peaksCache={}, solo=null, soloBuf={}, soloPlay=null, soloGen=0, soloLoad=false, scrubBeats=0, settingsDirty=false;

function markSettings(){settingsDirty=true;const st=document.getElementById("status");if(st)st.textContent="Unsaved changes";if(onRefTab())refPush();tellState()}
// ---- undo on the Reference tab: the reference's file settings (offset, marks, output) and a song without tracks' sections/fades ----
let refHist=[],refPos=-1,refBusy=false;
const refSnapStr=()=>JSON.stringify({r:(S.settings||{}).reference||null,f:S.file_tracks||[],m:S.made||null,d:S.made?null:((S.settings||{}).sections||null)});
function refInit(){if(refPos<0&&S){refHist=[refSnapStr()];refPos=0}}
function refPush(){if(refBusy||!S)return;refInit();const v=refSnapStr();if(refHist[refPos]===v)return;
 const cur=JSON.parse(refHist[refPos]),nx=JSON.parse(v);
 if(((cur.r||{}).file||null)!==((nx.r||{}).file||null)){refHist=[v];refPos=0;updRefUndo();return}      // another file: start over, its history is its own
 refHist=refHist.slice(0,refPos+1);refHist.push(v);if(refHist.length>200)refHist.shift();refPos=refHist.length-1;updRefUndo()}
function updRefUndo(){const u=document.getElementById("refundo"),r=document.getElementById("refredo");if(u)u.disabled=refPos<=0;if(r)r.disabled=refPos>=refHist.length-1}
async function refGo(d){if(refBusy||madeBusy||!S)return;refInit();refPush();const i=refPos+d;if(i<0||i>=refHist.length)return;
 refBusy=true;try{const o=JSON.parse(refHist[i]);
  if(S.made&&o.m&&JSON.stringify(o.m)!==JSON.stringify(S.made))await madeApply(F=>{for(const k of Object.keys(F))delete F[k];Object.assign(F,o.m)});
  if(!S.made&&JSON.stringify(o.d||null)!==JSON.stringify((S.settings||{}).sections||null))await secSave({op:"restore",sections:o.d||null});
  if(o.r)S.settings.reference=o.r;else delete S.settings.reference;
  S.file_tracks=o.f||[];LINE_T=lineOpen&&lineOpen!=="@ref"?S.file_tracks.find(x=>x.id===lineOpen)||null:null;
  refPos=i;dropRefBufs();markSettings();draw()}
 finally{refBusy=false;updRefUndo()}}
function auxSelect(s){const sel=$("select",{class:"aux"+(s.aux?"":" off"),onchange:e=>{s.aux=e.target.value||null;s.check=false;s.rule="set by hand";
  S.settings.routes=S.settings.routes||{};S.settings.routes[s.name]=s.aux;markSettings();drawStems()}},
  $("option",{value:"",text:"Not routed"}),...S.auxes.map((a,i)=>{const o=$("option",{value:a,text:(i+1)+" · "+a});if(a===s.aux)o.selected=true;return o}));return sel}
// drawn to the song's timeline: the lane spans the song (S.length beats), and the stem's file
// time is song time, so a file longer or shorter than the song isn't stretched to fit
async function loadPeaks(s,canvas){if(!peaksCache[s.file]){peaksCache[s.file]=fetch("api/peaks?file="+encodeURIComponent(s.file)).then(r=>r.json())}
 const j=await peaksCache[s.file],p=Array.isArray(j)?j:(j.p||[]);const c=canvas.getContext("2d"),w=canvas.width,h=canvas.height;c.clearRect(0,0,w,h);if(!p.length)return;
 const song=(S.length||1)*60/S.bpm,span=(!Array.isArray(j)&&j.s)?j.s/song:1;
 c.fillStyle=tok(solo===s.file?"accent":s.aux?"n46":"n32");const bw=w*span/p.length;
 p.forEach((v,i)=>{const x=i*bw;if(x>w)return;const bh=Math.max(1,v*h*0.9);c.fillRect(x,(h-bh)/2,Math.max(1,bw-0.5),bh)})}
function stemTime(){if(!soloPlay)return scrubBeats;const t=soloPlay.offset+(AC.currentTime-soloPlay.at);return t*S.bpm/60}
// stopSolo also cancels a play that is still loading its audio (soloGen), so a second click never leaves two playing
function stopSolo(){soloGen++;if(soloLoad){soloLoad=false;const st=document.getElementById("status");if(st&&/^Loading/.test(st.textContent))st.textContent=settingsDirty?"Unsaved changes":""}
 if(soloPlay){scrubBeats=stemTime();ctPos=scrubBeats;soloPlay.srcs.forEach(x=>{try{x.stop()}catch(e){}});soloPlay=null}}
// playback reached the end of its range: stop, and park the playhead at the start of the range
function endSolo(){const r=soloPlay?soloPlay.start:0;stopSolo();solo=null;soloSec=null;soloRange=null;scrubBeats=r*S.bpm/60;ctPos=scrubBeats;updateSoloButtons();stemTick()}
// ---- what the editor is busy with, shown where it can't be missed: loading audio for a play (the first play of a
// song reads each track, so it says which and how many), remaking the Click and Guide after an edit, saving
// sections, listening to a recording. Checked a few times a second, and only redrawn when the words change.
let loadTxt="",madeSaving=false,ctLoading=false,busyShown="";
function busyNow(){if(fitBusy)return "Listening to the recording…";
 if(soloLoad||ctLoading||apBusy)return loadTxt||"Loading the audio…";
 if(secBusy)return "Saving the sections and remaking the Guide…";
 if(madeSaving)return "Saving and remaking the Click and Guide…";
 if(mapBusy)return "Finding the sections in your reference…";return ""}
setInterval(()=>{const tx=busyNow();if(tx===busyShown)return;busyShown=tx;let el=document.getElementById("busy");
 if(!el){el=$("div",{id:"busy",role:"status","aria-live":"polite"},$("div",{class:"busybar"}),$("div",{class:"busypill"},$("span",{class:"busyspin","aria-hidden":"true"}),$("span",{class:"busytxt"})));document.body.append(el)}
 el.classList.toggle("on",!!tx);if(tx)el.querySelector(".busytxt").textContent=tx},120);
let heardOld=false;           // a Bridgework song was changed while it played: what's playing is the old Click and Guide
async function playStems(files,offsets){stopSolo();if(ctPlay)ctStop();if(heardOld){heardOld=false;if(tab==="song")setTimeout(draw,0)}if(!AC)AC=new (window.AudioContext||window.webkitAudioContext)();
 const my=soloGen,st=document.getElementById("status");const bufs=[];alStop();alShow();soloLoad=true;updateSoloButtons();
 if(AC.state==="suspended")AC.resume();
 const fails=[],offs=[];let n=0;
 const cold=files.filter(f=>!soloBuf[f]).length;loadTxt=cold?"Loading the audio for the first play…":"";
 for(const [i,f] of files.entries()){n++;if(!soloBuf[f]){st.textContent=`Loading ${files.length>1?n+" of "+files.length+": ":""}${stemName(f)}…`;loadTxt=`Loading the audio: ${stemName(f)}${files.length>1?" ("+n+" of "+files.length+")":""}`+(cold===files.length?". The first play reads each track, then it's quick.":"…")}
  try{bufs.push(await getBuf(f));offs.push(offsets[i])}catch(e){fails.push(stemName(f)+" ("+e.message+")")}
  if(my!==soloGen)return}               // stopped (or something else started) while loading
 offsets=offs;soloLoad=false;loadTxt="";
 st.textContent=fails.length?"Playing without "+fails.join(", "):settingsDirty?"Unsaved changes":"";
 // playback runs from the start of what the reference lanes show to the end of the song (or the file, if it is longer);
 // a section played on its own stops at its end
 const [r0,r1]=solo==="ref"?(soloRange||[laneSpan()[0],S.length*60/S.bpm]):[0,S.length*60/S.bpm];
 let off=scrubBeats*60/S.bpm;if(off>=r1-0.05||(solo==="ref"&&off<r0))off=r0;
 const at=AC.currentTime+0.05,stopAt=at+(r1-off);
 const srcs=bufs.map((b,i)=>{const x=AC.createBufferSource();x.buffer=b;x.connect(AC.destination);const o=off+(offsets[i]||0);if(o>=0)x.start(at,o);else x.start(at-o,0);x.stop(stopAt);return x});
 soloPlay={srcs,at,offset:off,start:r0,stopAt};updateSoloButtons();
 if(srcs[0])srcs[0].onended=()=>{if(soloPlay&&soloPlay.srcs===srcs&&AC.currentTime>=stopAt-0.1)endSolo()};stemTick()}
// the playhead is one thing on the Tracks tab: the Tracks transport (ctPos) and the lanes' play (scrubBeats) keep the same
// position when stopped, and whichever is sounding drives every playhead on the page
function stemTick(){const ph=document.querySelectorAll(".playhead"),b=ctPlay?ctBeats():stemTime(),L=S.length||1,sec=b*60/S.bpm;
 if(((soloPlay&&solo==="ref")||ctPlay)&&refZoom==="sec"){          // the 12-bar view follows the section the playhead is in
  const at=S.sections.findIndex(x=>b>=x.start&&b<x.end);if(at>=0&&at!==refSecView&&!secBusy&&!madeBusy){refSecView=at;draw()}}
 ph.forEach(p=>{if(p.dataset.t0!=null){const a=+p.dataset.t0,z=+p.dataset.t1,f=(sec-a)/(z-a);p.style.left=(100*f)+"%";p.style.display=f<0||f>1?"none":""}else p.style.left=(100*b/L)+"%"});
 const t=document.getElementById("stemtime");if(t)t.textContent=fmt(Math.floor(b));
 if(soloPlay){if(AC.currentTime>=soloPlay.stopAt)endSolo();else requestAnimationFrame(stemTick)}}
// The line-up tools (Reference card, Sections in your file) work on refChoice(): the Reference, or the added
// file whose Line up is open on the Tracks tab (LINE_T). What must always be the Reference reads S.settings.reference.
let LINE_T=null,lineOpen=null;
function refChoice(){return LINE_T||S.settings.reference||{}}
function putRef(nx){if(LINE_T){for(const k of Object.keys(LINE_T))delete LINE_T[k];Object.assign(LINE_T,nx)}else S.settings.reference=nx}
function openLine(id){stop();stopSolo();solo=null;lineOpen=lineOpen===id?null:id;
 LINE_T=lineOpen&&lineOpen!=="@ref"?(S.file_tracks||[]).find(x=>x.id===lineOpen)||null:null;mapMsg="";draw()}
const IN_SET=/\.(wav|aiff?)$/i;
let lastBuild=null, refZoom="start", refSecView=0, bufP={};
let rawP={};
function rawBuf(f){if(!AC)AC=new (window.AudioContext||window.webkitAudioContext)();
 if(!rawP[f])rawP[f]=decode(f).catch(e=>{delete rawP[f];throw e});return rawP[f]}
function getBuf(f){if(!AC)AC=new (window.AudioContext||window.webkitAudioContext)();
 if(!bufP[f])bufP[f]=(f.startsWith("ref:")?rawBuf(f).then(conform):decode(f)).then(b=>soloBuf[f]=b,e=>{delete bufP[f];throw e});   // a failure can be tried again later
 return bufP[f]}
// ---- reference alignment: marks = [[song beat, seconds in your file], ...]
function refMarks(){const m=(refChoice().marks||[]).filter(x=>Array.isArray(x)&&x.length===2).map(x=>[+x[0],+x[1]]);m.sort((a,b)=>a[0]-b[0]);return m}
function marksOk(m){for(let i=1;i<m.length;i++)if(!(m[i][0]>m[i-1][0]&&m[i][1]>m[i-1][1]))return false;return true}
// seconds in the file at a song beat (same rule as the build: one tempo, or the line through the marks)
function refAt(beat,m,off){m=m||refMarks();const spb=60/S.bpm;if(!m.length)return (off==null?(refChoice().offset||0):off)+beat*spb;
 if(m.length===1)return m[0][1]+(beat-m[0][0])*spb;
 let i=1;while(i<m.length-1&&beat>m[i][0])i++;const a=m[i-1],b=m[i];return a[1]+(beat-a[0])*(b[1]-a[1])/(b[0]-a[0])}
// the song beat at a time in the file (the inverse of refAt)
function refBeatAt(sec,m){m=m||refMarks();const spb=60/S.bpm;if(m.length<2)return (m.length?m[0][0]:0)+(sec-(m.length?m[0][1]:(refChoice().offset||0)))/spb;
 let i=1;while(i<m.length-1&&sec>m[i][1])i++;const a=m[i-1],b=m[i];return a[0]+(sec-a[1])*(b[0]-a[0])/(b[1]-a[1])}
function refEff(){const r=refChoice();return r.file&&(refMap().length||refMarks().length>=2)?0:refOff()}      // offset of the buffers getBuf gives
function dropRefBufs(){const r=refChoice();if(!r.file)return;const f="ref:"+r.file;delete bufP[f];delete soloBuf[f];delete refBuf[f]}
async function conform(b){const pm=refChoice().file?refMap():[];
 if(pm.length){const spb=60/S.bpm,L=S.length*spb,oc=new OfflineAudioContext(b.numberOfChannels,Math.max(1,Math.ceil(L*b.sampleRate)),b.sampleRate);
  for(const p of pm){if(p[2]==null)continue;const t0=p[0]*spb,t1=p[1]*spb,s0=p[2],s1=p[3];if(!(t1>t0)||!(s1>s0)||s1<=0||s0>=b.duration)continue;
   const rate=(s1-s0)/(t1-t0),from=Math.max(0,s0),lead=(from-s0)/rate,g=oc.createGain(),src=oc.createBufferSource(),a=t0+lead,z=Math.min(t1,a+(b.duration-from)/rate);
   src.buffer=b;src.playbackRate.value=rate;src.connect(g);g.connect(oc.destination);       // 10 ms fades where one piece meets the next
   g.gain.setValueAtTime(0,a);g.gain.linearRampToValueAtTime(1,a+0.01);g.gain.setValueAtTime(1,Math.max(a+0.01,z-0.01));g.gain.linearRampToValueAtTime(0,z);
   src.start(a,from);src.stop(t1)}
  return oc.startRendering()}
 const m=refMarks();if(m.length<2)return b;
 const L=S.length*60/S.bpm,spb=60/S.bpm,pts=[...new Set([0,S.length,...m.map(x=>x[0])])].sort((a,c)=>a-c);
 const oc=new OfflineAudioContext(b.numberOfChannels,Math.max(1,Math.ceil(L*b.sampleRate)),b.sampleRate);
 for(let i=0;i+1<pts.length;i++){const t0=pts[i]*spb,t1=pts[i+1]*spb,s0=refAt(pts[i],m),s1=refAt(pts[i+1],m);
  if(!(t1>t0)||!(s1>s0)||s1<=0||s0>=b.duration)continue;const rate=(s1-s0)/(t1-t0),from=Math.max(0,s0),lead=(from-s0)/rate;
  const src=oc.createBufferSource();src.buffer=b;src.playbackRate.value=rate;src.connect(oc.destination);src.start(t0+lead,from);src.stop(t1)}
 return oc.startRendering()}
function guideStem(){return S.stems.find(s=>!s.reference&&/guide/i.test(s.name))}
function refLabel(){return (refChoice().name||"Reference").trim()||"Reference"}
// the span (seconds of song time) the reference lanes show
// what the reference lanes show: a window (12 bars) at the start of the song (where the file gets lined up), 12 bars around a section
// (it starts 2 bars in, so an 8-bar section has 2 bars on either side), or the whole song. Playback doesn't depend on it.
function laneSpan(){const spb=60/S.bpm,n=S.numerator||4,L=S.length*spb;if(refZoom==="whole")return [0,L];
 const sec=refZoom==="sec"?S.sections[refSecView]:null,first=S.sections[0];
 const t0=Math.max(0,sec?(sec.start-2*n)*spb:((first?first.start:0)-n)*spb);return [t0,Math.min(L,t0+(sec?viewBars():12)*n*spb)]}
// a section view is 12 bars, or the longest section plus 2 bars either side when a song has sections longer than 8 (the start view stays 12)
function viewBars(){const n=S.numerator||4;return Math.max(12,Math.ceil(Math.max(0,...S.sections.map(x=>(x.end-x.start)/n)))+4)}
// draw a waveform of buf onto canvas: song time t is file time t+off
function drawLane(cv,buf,off,t0,t1,color,bars){const c=cv.getContext("2d"),w=cv.width,h=cv.height;c.clearRect(0,0,w,h);
 if(bars){const spb=60/S.bpm,n=S.numerator||4;c.fillStyle=tok("n20");for(let b=Math.ceil(t0/(spb*n));b*spb*n<=t1;b++){const x=(b*spb*n-t0)/(t1-t0)*w;c.fillRect(Math.round(x),0,1,h)}}
 if(!buf)return;const d=buf.getChannelData(0),sr=buf.sampleRate,vals=new Float32Array(w);let top=0;
 for(let i=0;i<w;i++){const a=Math.floor((t0+(t1-t0)*i/w+off)*sr),z=Math.floor((t0+(t1-t0)*(i+1)/w+off)*sr);
  let m=0;const st=Math.max(1,Math.floor((z-a)/2000));for(let k=Math.max(0,a);k<Math.min(d.length,z);k+=st){const v=Math.abs(d[k]);if(v>m)m=v}vals[i]=m;if(m>top)top=m}
 c.fillStyle=color;for(let i=0;i<w;i++){const bh=Math.max(vals[i]>0?1:0,vals[i]/(top||1)*h*0.9);c.fillRect(i,(h-bh)/2,1,bh)}}
function drawRefCanvases(){const rc=refChoice();if(!rc.file)return;const g=guideStem(),[t0,t1]=laneSpan();
 document.querySelectorAll("canvas[data-lane]").forEach(cv=>{const k=cv.dataset.lane;
  if(k==="guide"&&g)getBuf(g.file).then(b=>drawLane(cv,b,0,t0,t1,tok("n46"),true)).catch(()=>{});
  if(k==="ref")getBuf("ref:"+rc.file).then(b=>{drawLane(cv,b,refEff(),t0,t1,tok("accent"),true);return rawBuf("ref:"+rc.file).then(refInfo)}).catch(e=>{const i=document.getElementById("refinfo");if(i)i.textContent=e.message});
  if(k==="row")getBuf("ref:"+rc.file).then(b=>drawLane(cv,b,refEff(),0,S.length*60/S.bpm,tok(solo==="refonly"?"accent":rc.aux?"n46":"n32"),false)).catch(()=>{})})}
// ---- key of the reference -------------------------------------------------
const KEYNAMES=["C","Db","D","Eb","E","F","F#","G","Ab","A","Bb","B"];
const KEYIDX={C:0,"C#":1,Db:1,D:2,"D#":3,Eb:3,E:4,F:5,"F#":6,Gb:6,G:7,"G#":8,Ab:8,A:9,"A#":10,Bb:10,B:11,Cb:11};
function keyRoot(k){const m=/^\s*([A-G][b#]?)/.exec(k||"");return m&&KEYIDX[m[1]]!=null?KEYIDX[m[1]]:null}
function isMinor(k){return /^\s*[A-G][b#]?m(?!aj)/.test(k||"")}
function steps(from,to){const a=keyRoot(from),b=keyRoot(to);if(a==null||b==null)return 0;const d=((b-a)%12+12)%12;return d>6?d-12:d}
let keyGuess={};
function fft(re,im){const n=re.length;for(let i=1,j=0;i<n;i++){let bit=n>>1;for(;j&bit;bit>>=1)j^=bit;j^=bit;if(i<j){[re[i],re[j]]=[re[j],re[i]];[im[i],im[j]]=[im[j],im[i]]}}
 for(let len=2;len<=n;len<<=1){const a=-2*Math.PI/len,wr=Math.cos(a),wi=Math.sin(a);for(let i=0;i<n;i+=len){let cr=1,ci=0;
  for(let k=0;k<len/2;k++){const u=i+k,v=u+len/2,tr=re[v]*cr-im[v]*ci,ti=re[v]*ci+im[v]*cr;re[v]=re[u]-tr;im[v]=im[u]-ti;re[u]+=tr;im[u]+=ti;const t=cr*wr-ci*wi;ci=cr*wi+ci*wr;cr=t}}}}
// how much of each pitch class the recording has (12 numbers)
function chroma(buf){const step=Math.max(1,Math.floor(buf.sampleRate/11025)),sr=buf.sampleRate/step,N=8192;
 const chs=[...Array(Math.min(2,buf.numberOfChannels)).keys()].map(c=>buf.getChannelData(c)),len=Math.floor(buf.length/step);
 const x=new Float32Array(len);for(let i=0;i<len;i++){let v=0;for(const d of chs)for(let k=0;k<step;k++)v+=d[i*step+k]||0;x[i]=v}
 const frames=Math.floor(len/N),use=Math.min(frames,240),out=new Float64Array(12),re=new Float64Array(N),im=new Float64Array(N);
 const pcOf=new Int8Array(N/2).fill(-1);for(let b=1;b<N/2;b++){const f=b*sr/N;if(f>=55&&f<=1760)pcOf[b]=((Math.round(12*Math.log2(f/440))+9)%12+12)%12}
 for(let u=0;u<use;u++){const at=Math.floor(u*frames/use)*N;let e=0;
  for(let i=0;i<N;i++){const w=0.5-0.5*Math.cos(2*Math.PI*i/N);re[i]=x[at+i]*w;im[i]=0;e+=x[at+i]*x[at+i]}if(e<1e-6)continue;
  fft(re,im);const fr=new Float64Array(12);let tot=0;for(let b=1;b<N/2;b++){const pc=pcOf[b];if(pc<0)continue;const m=Math.hypot(re[b],im[b]);fr[pc]+=m;tot+=m}
  if(tot>0)for(let k=0;k<12;k++)out[k]+=fr[k]/tot}
 return out}
const MAJ=[6.35,2.23,3.48,2.33,4.38,4.09,2.52,5.19,2.39,3.66,2.29,2.88],MIN=[6.33,2.68,3.52,5.38,2.60,3.53,2.54,4.75,3.98,2.69,3.34,3.17];
function corr(a,b){const n=a.length,ma=a.reduce((x,y)=>x+y)/n,mb=b.reduce((x,y)=>x+y)/n;let s=0,sa=0,sb=0;for(let i=0;i<n;i++){s+=(a[i]-ma)*(b[i]-mb);sa+=(a[i]-ma)**2;sb+=(b[i]-mb)**2}return s/Math.sqrt(sa*sb||1)}
// the most likely key; the song's own key settles major vs minor
function detectKey(buf){const c=chroma(buf),modes=S.key?[isMinor(S.key)]:[false,true],scores=[];
 for(const minor of modes)for(let r=0;r<12;r++){const prof=minor?MIN:MAJ;scores.push({key:KEYNAMES[r]+(minor?"m":""),v:corr([...c],prof.map((_,i)=>prof[(i-r+12)%12]))})}
 scores.sort((a,b)=>b.v-a.v);const gap=scores[0].v-scores[1].v;return {key:scores[0].key,sure:gap>0.08?"sure":gap>0.03?"fairly sure":"not sure",v:scores[0].v}}
function keyText(){const rc=refChoice();if(!rc.key)return "Pick the key your file is in";if(!S.key)return "The song's key isn't known, so it won't be pitched";
 const n=steps(rc.key,S.key);return n?`Built ${n>0?"up":"down"} ${Math.abs(n)} semitone${Math.abs(n)>1?"s":""} to ${S.key} (not while listening here)`:"Same key as the song"}
// ---- the file's tempo, when it isn't known: found from the beats in the audio, then either the song follows it
// (a song without tracks) or the file is stretched to the song's grid
let tempoOf={};          // file -> BPM typed or detected
// loudness jumps (onsets), then the tempo whose beat spacing lines them up best (70-180 BPM)
function roundTempo(T){const w=Math.round(T),h=Math.round(T*2)/2;return h!==w&&Math.abs(T-h)<=0.1?h:w}
function detectTempo(buf){const sr=buf.sampleRate,d=buf.getChannelData(0),hop=Math.round(sr/100),n=Math.min(Math.floor(d.length/hop),100*120);   // up to two minutes at 100 frames a second
 const env=new Float32Array(n);for(let i=0;i<n;i++){let e=0;const a=i*hop,z=Math.min(d.length,a+2*hop);for(let k=a;k<z;k+=2)e+=d[k]*d[k];env[i]=Math.sqrt(e/Math.max(1,(z-a)/2))}
 const on=new Float32Array(n);let mean=0;for(let i=1;i<n;i++){on[i]=Math.max(0,env[i]-env[i-1]);mean+=on[i]}mean/=n;for(let i=0;i<n;i++)on[i]=Math.max(0,on[i]-mean);
 // how steadily the onsets repeat at this tempo, over the whole stretch (a Fourier sum at the beat's period, plus its half),
 // which stays sharp over minutes, so a steady recording gives its tempo to a hundredth
 const score=bpm=>{let t=0;for(const h of [1,2]){const w=2*Math.PI*bpm*h/6000;let re=0,im=0;for(let i=0;i<n;i++){if(on[i]>0){const a=w*i;re+=on[i]*Math.cos(a);im+=on[i]*Math.sin(a)}}t+=Math.hypot(re,im)/h}return t};
 let best=0,bb=0;for(let b=70;b<=180;b+=0.1){const v=score(b);if(v>best){best=v;bb=b}}
 let fine=bb,fv=0;for(let b=bb-0.15;b<=bb+0.15;b+=0.01){const v=score(b);if(v>fv){fv=v;fine=b}}
 return Math.round(fine*100)/100}
// ---- the first downbeat -------------------------------------------------------------------------
// Where a steady recording's first downbeat is, given its tempo (quarter notes) and the bar's length in quarters.
// The beat grid's phase is where the onsets line up best; the bar's phase is the beat of the bar with the most bass
// on it (how loud the low end gets there, not how sharply it rises: a snare's bit of bass rises sharply too),
// as songs usually have a kick or bass note on beat one; the first downbeat is the first one at or after
// the music starts (a pickup before it doesn't count). {t: seconds, sure: whether the bar's phase stood out}.
function findDownbeat(x,sr,bpm,barQ){const fps=100,hs=Math.max(1,Math.round(sr/fps)),n=Math.min(Math.floor(x.length/hs),fps*90);
 const env=new Float32Array(n),low=new Float32Array(n),a=1-Math.exp(-2*Math.PI*150/sr);let y=0;
 for(let i=0;i<n;i++){let s=0,l=0;for(let k=i*hs;k<(i+1)*hs;k++){const v=x[k];s+=v*v;y+=a*(v-y);l+=y*y}env[i]=Math.sqrt(s/hs);low[i]=Math.sqrt(l/hs)}
 const rise=e=>{const o=new Float32Array(n);for(let i=1;i<n;i++)o[i]=Math.max(0,Math.log(1e-4+e[i])-Math.log(1e-4+e[i-1]));return o};
 const on=rise(env),lo=new Float32Array(n);for(let i=1;i<n;i++)lo[i]=Math.max(0,low[i]-low[i-1]);
 const at=(o,f)=>{const i=Math.floor(f),w=f-i;return i<0||i+1>=n?0:o[i]*(1-w)+o[i+1]*w};
 // the beat grid: the unit is a quarter, or an eighth when the bar isn't whole quarters (6/8, 7/8)
 const unit=Number.isInteger(barQ)?1:0.5,per=fps*60/bpm*unit,B=Math.round(barQ/unit);
 let ph=0,best=-1;for(let f=0;f<per;f+=0.25){let s=0;for(let k=f;k<n;k+=per)s+=Math.max(at(on,k-1),at(on,k),at(on,k+1));if(s>best){best=s;ph=f}}
 const sc=[];for(let j=0;j<B;j++){let s=0;for(let k=ph+j*per;k<n;k+=per*B)s+=Math.max(at(lo,k-1),at(lo,k),at(lo,k+1),at(lo,k+2));sc.push(s)}
 const order=[...sc.keys()].sort((p,q)=>sc[q]-sc[p]),j=order[0],sure=B<2||sc[order[1]]<0.8*sc[j];
 // the music starts where it first gets to a tenth of its loud parts
 const loud=[...env].sort((p,q)=>p-q)[Math.floor(n*0.95)]||0;let s0=0;while(s0<n&&env[s0]<0.1*loud)s0++;
 let f=ph+j*per;while(f-per*B>=s0-per*0.5)f-=per*B;while(f<s0-per*0.5)f+=per*B;
 return {t:Math.round(f/fps*1000)/1000,sure}}
// ---- end of the first downbeat
// ---- section matching: where each song section is in a reference recording -------------------
// Pure functions on mono signals (Float32Array at `sr`), so they can be checked outside the page.
// smFeatures: pitch classes (chroma) and loudness every `hop` seconds. smMatch: for each song section,
// the place in the recording that sounds most like it, choosing the whole layout at once (a section
// may be missing, sections usually follow straight on, a jump costs a little), so a chorus that
// repeats lands on the right time through. smPieces: each section's exact start, on finer features.
function smFeatures(x,sr,hop){const N=2048,hs=Math.max(1,Math.round(hop*sr)),F=Math.max(0,Math.floor((x.length-N)/hs)+1);
 const c=new Float32Array(F*12),e=new Float32Array(F),re=new Float64Array(N),im=new Float64Array(N),win=new Float64Array(N);
 for(let i=0;i<N;i++)win[i]=0.5-0.5*Math.cos(2*Math.PI*i/N);
 const pc=new Int8Array(N/2).fill(-1);for(let b=1;b<N/2;b++){const f=b*sr/N;if(f>=80&&f<=2500)pc[b]=((Math.round(12*Math.log2(f/440))+9)%12+12)%12}
 for(let f=0;f<F;f++){const at=f*hs;let en=0;for(let i=0;i<N;i++){const v=x[at+i];en+=v*v;re[i]=v*win[i];im[i]=0}
  e[f]=Math.sqrt(en/N);if(en<1e-9)continue;fft(re,im);
  for(let b=1;b<N/2;b++){const p=pc[b];if(p>=0)c[f*12+p]+=Math.sqrt(Math.hypot(re[b],im[b]))}}
 return {c,e,F,hop:hs/sr}}
// the signal's onsets (rises in loudness), 100 a second
function smOnsets(x,sr){const hs=Math.max(1,Math.round(sr/100)),n=Math.floor(x.length/hs),env=new Float32Array(n),on=new Float32Array(n);
 for(let i=0;i<n;i++){let s=0;for(let k=i*hs;k<(i+1)*hs;k++)s+=x[k]*x[k];env[i]=Math.log(1e-6+Math.sqrt(s/hs))}
 for(let i=1;i<n;i++)on[i]=Math.max(0,env[i]-env[i-1]);return on}
// semitones to move the recording's pitch classes so they line up with the song's (its key against the song's)
function smRotation(a,b){const pa=new Float64Array(12),pb=new Float64Array(12);
 for(let f=0;f<a.F;f++)for(let k=0;k<12;k++)pa[k]+=a.c[f*12+k];for(let f=0;f<b.F;f++)for(let k=0;k<12;k++)pb[k]+=b.c[f*12+k];
 let best=0,bv=-2;for(let r=0;r<12;r++){const q=[...Array(12)].map((_,k)=>pb[(k+r)%12]);const v=corr([...pa],q);if(v>bv){bv=v;best=r}}return best}
// unit vectors with the recording's average sound taken out (so only what changes from part to part counts);
// a frame much quieter than the rest is silent (all zeros)
function smPrep(ft,rot){const {c,e,F}=ft,out=new Float32Array(F*12),loud=[...e].filter(v=>v>0).sort((p,q)=>p-q),med=loud.length?loud[Math.floor(loud.length*0.6)]:0;
 const on=new Uint8Array(F),mean=new Float64Array(12);let n=0;
 for(let f=0;f<F;f++){if(!(e[f]>med*0.08))continue;let s=0;for(let k=0;k<12;k++)s+=c[f*12+k];if(s<=0)continue;on[f]=1;n++;
  for(let k=0;k<12;k++){const v=c[f*12+(k+rot)%12]/s;out[f*12+k]=v;mean[k]+=v}}
 for(let k=0;k<12;k++)mean[k]/=Math.max(1,n);
 for(let f=0;f<F;f++){if(!on[f])continue;let s=0;for(let k=0;k<12;k++){const v=out[f*12+k]-mean[k];out[f*12+k]=v;s+=v*v}s=Math.sqrt(s)||1;for(let k=0;k<12;k++)out[f*12+k]/=s}
 return {v:out,on,F,hop:ft.hop}}
// sections: [{start,end}] in song beats; spb: song seconds a beat; ratio: the recording's tempo over the song's.
// Returns {at:[recording seconds at each section's downbeat, or null = not in the recording], score:[0..1|null], cost}
function smMatch(song,ref,sections,spb,ratio){const H=ref.hop,MISS=0.72,JUMP=3,SIL=0.6;
 const n=sections.length,T=ref.F,step=0.5*spb/ratio/H;
 // each section's half-beats in the song (feature frame), and whether it has enough sound to go by
 const samp=sections.map(s=>{const out=[];for(let b=s.start;b<s.end-1e-6;b+=0.5){const f=Math.round(b*spb/song.hop);out.push(f>=0&&f<song.F&&song.on[f]?f:-1)}return out});
 const silent=samp.map(a=>a.filter(f=>f<0).length>a.length*SIL);
 const cost=(i,t)=>{const a=samp[i];let c=0;for(let k=0;k<a.length;k++){const sf=a[k];if(sf<0){c+=MISS;continue}const rf=Math.round(t+k*step);
   if(rf>=T){c+=1.3;continue}if(!ref.on[rf]){c+=1;continue}let d=0;for(let q=0;q<12;q++)d+=song.v[sf*12+q]*ref.v[rf*12+q];c+=1-d}return c*0.5};
 const len=i=>(sections[i].end-sections[i].start)*spb/ratio/H;
 const idx=[...Array(n).keys()].filter(i=>!silent[i]),m=idx.length;
 const M=[],X=[],fromM=[],fromX=[];let prevNext=null,prevMin=0,prevArg=null;
 for(let j=0;j<m;j++){const i=idx[j],beats=sections[i].end-sections[i].start,dm=new Float64Array(T),dx=new Float64Array(T),bm=new Int32Array(T),bx=new Int32Array(T);
  // straight on (within a frame), or a jump forward over part of the recording; never back into audio already used
  const entry=t=>{if(!prevNext)return [0,-1];let v=Infinity,w=-1;for(let d=-1;d<=1;d++){const u=t+d;if(u>=0&&u<T&&prevNext[0][u]<v){v=prevNext[0][u];w=prevNext[1][u]}}
   return v<=prevNext[2][t]+JUMP?[v,w]:[prevNext[2][t]+JUMP,prevNext[3][t]]};
  for(let t=0;t<T;t++){const [v,w]=entry(t);dm[t]=v+cost(i,t);bm[t]=w;dx[t]=v+MISS*beats;bx[t]=w}
  M.push(dm);X.push(dx);fromM.push(bm);fromX.push(bx);
  // where the next section would start straight on: after this one played (t+len) or after it was left out (t)
  const nv=new Float64Array(T).fill(Infinity),nw=new Int32Array(T).fill(-1),L=len(i);
  for(let t=0;t<T;t++){if(dx[t]<nv[t]){nv[t]=dx[t];nw[t]=2*t+1}const u=Math.round(t+L);if(u<T&&dm[t]<nv[u]){nv[u]=dm[t];nw[u]=2*t}}
  const pv=new Float64Array(T),pw=new Int32Array(T);let bv=Infinity,bw=-1;for(let t=0;t<T;t++){if(nv[t]<bv){bv=nv[t];bw=nw[t]}pv[t]=bv;pw[t]=bw}
  prevNext=[nv,nw,pv,pw];prevMin=Infinity;for(let t=0;t<T;t++){if(dm[t]<prevMin){prevMin=dm[t];prevArg=2*t}if(dx[t]<prevMin){prevMin=dx[t];prevArg=2*t+1}}}
 // back from the best end: each state is 2t (played starting at t) or 2t+1 (left out, the recording at t)
 const at=Array(n).fill(null),score=Array(n).fill(null);if(!m)return {at,score,cost:0,silent};
 let s=prevArg;const total=prevMin;
 for(let j=m-1;j>=0;j--){const i=idx[j],t=s>>1,played=!(s&1);
  if(played){at[i]=t*H;const a=samp[i];let d=0,c=0;for(let k=0;k<a.length;k++){const sf=a[k],rf=Math.round(t+k*step);if(sf<0||rf>=T||!ref.on[rf])continue;let x=0;for(let q=0;q<12;q++)x+=song.v[sf*12+q]*ref.v[rf*12+q];d+=x;c++}score[i]=c?Math.max(0,Math.min(1,d/c)):0}
  const w=(played?fromM:fromX)[j][t];if(j===0)break;
  s=w}
 return {at,score,cost:total/Math.max(1,sections.reduce((a,x)=>a+x.end-x.start,0)),silent}}
// the layout as pieces [song beat from, to, file seconds at from, at to] (null: not in the recording). Each section's
// start is fine-tuned within 0.4 s on finer features (sF, rF: smPrep at a short hop), since a different performance
// of the song pushes and pulls; one that ends up within 30 ms of following straight on from the section before is
// made to (it plays on as one piece). A section too quiet to match (a count-in) carries on the section next to it.
function smPieces(sections,res,spb,ratio,sF,rF){const n=sections.length,rate=spb/ratio,s0=res.at.slice();
 if(sF&&rF){const H=rF.hop,W=Math.round(0.4/H);
  for(let i=0;i<n;i++){if(s0[i]==null||res.silent[i])continue;const f0=Math.round(sections[i].start*spb/sF.hop),K=Math.round((sections[i].end-sections[i].start)*spb/sF.hop),c=Math.round(s0[i]/H);
   const fit=t=>{let v=0;for(let k=0;k<K;k+=2){const sf=f0+k,rf=Math.round(t/H+k*sF.hop/H/ratio);if(sf>=sF.F||rf<0||rf>=rF.F||!sF.on[sf]||!rF.on[rf])continue;
     for(let q=0;q<12;q++)v+=sF.v[sf*12+q]*rF.v[rf*12+q]}return v};
   let best=-1e9,bt=s0[i];for(let d=-W;d<=W;d++){const v=fit((c+d)*H);if(v>best){best=v;bt=(c+d)*H}}
   // straight on from the section before, when that fits about as well (a repeated part sounds alike a beat apart)
   const on=i>0&&s0[i-1]!=null&&!res.silent[i-1]&&Math.abs(sections[i-1].end-sections[i].start)<1e-6?s0[i-1]+(sections[i-1].end-sections[i-1].start)*rate:null;
   s0[i]=on!=null&&Math.abs(on-bt)<0.45&&fit(on)>=best-Math.abs(best)*0.04?on:bt}}
 const touch=(i,j)=>Math.abs(sections[i].end-sections[j].start)<1e-6,len=i=>(sections[i].end-sections[i].start)*rate;
 for(let i=1;i<n;i++)if(s0[i]!=null&&s0[i-1]!=null&&!res.silent[i]&&!res.silent[i-1]&&touch(i-1,i)&&Math.abs(s0[i]-(s0[i-1]+len(i-1)))<0.03)s0[i]=s0[i-1]+len(i-1);
 for(let i=n-1;i>=0;i--)if(res.silent[i]&&i+1<n&&s0[i+1]!=null&&!res.silent[i+1]&&touch(i,i+1))s0[i]=s0[i+1]-len(i);     // a quiet count-in
 for(let i=0;i<n;i++)if(res.silent[i]&&s0[i]==null&&i>0&&s0[i-1]!=null&&touch(i-1,i))s0[i]=s0[i-1]+len(i-1);              // a quiet tail
 const r3=v=>Math.round(v*1000)/1000;
 return sections.map((x,i)=>s0[i]==null?[x.start,x.end,null,null]:[x.start,x.end,r3(s0[i]),r3(s0[i]+len(i))])}
// the whole search: song and recording as mono signals at sr; refBpm: the recording's tempo if known (else the
// song's and, when it differs, a detected one are both tried); steps: semitones from the recording up to the song
// (null: found from the sound). Returns {map, scores, tempo, steps}. onStep(text) reports progress.
async function smFind(songX,refX,sr,sections,bpm,refBpm,steps,onStep){const spb=60/bpm,say=async t=>{if(onStep)onStep(t);await new Promise(r=>setTimeout(r,0))};
 await say("Listening to the stems…");const sc=smFeatures(songX,sr,0.1);await say("Listening to your file…");const rc=smFeatures(refX,sr,0.1);
 const rot=steps==null?smRotation(sc,rc):((-steps%12)+12)%12;
 const a=smPrep(sc,0),b=smPrep(rc,rot);
 const tempos=[...new Set([bpm,...(refBpm>0?[refBpm]:[])].map(t=>Math.round(t*100)/100))];
 let best=null;for(const t of tempos){await say("Matching the sections"+(tempos.length>1?" at "+t+" BPM":"")+"…");const res=smMatch(a,b,sections,spb,t/bpm);if(!best||res.cost<best.res.cost)best={res,t}}
 await say("Fine-tuning where each section starts…");
 const map=smPieces(sections,best.res,spb,best.t/bpm,smPrep(smFeatures(songX,sr,0.025),0),smPrep(smFeatures(refX,sr,0.025),rot));
 return {map,scores:best.res.score,tempo:best.t,steps:((12-rot)%12+18)%12-6}}
// ---- end of section matching
async function detectRefTempo(){const f=refChoice().file;if(!f)return;const m=document.getElementById("tempomsg");if(m)m.textContent="Listening…";
 try{const b=await rawBuf("ref:"+f);await new Promise(r=>setTimeout(r,30));tempoOf[f]=roundTempo(detectTempo(b));drawStems()}catch(e){if(m)m.textContent="Couldn't listen to it: "+e.message}}
// stretch the file so its tempo T sits on the song's grid: its start stays where it is, and the song's end meets the file's
function warpToSong(T){const f=refChoice().file;if(!f||!(T>30))return;const end=S.sections.length?S.sections[S.sections.length-1].end:S.length,o=refAt(0);
 if(Math.abs(T-S.bpm)<0.02){setRef({marks:[],offset:o},true);return}
 setRef({marks:[[0,Math.round(o*1000)/1000],[end,Math.round((o+end*60/T)*1000)/1000]]},true)}
function songToTempo(T){if(!S.made||!(T>=30&&T<=240))return;if((refChoice().marks||[]).length)setRef({marks:[]});madeApply(F=>{F.bpm=Math.round(T*(F.denominator||4)/4*100)/100})}      // T is in quarter notes; an x/8 song's tempo is in eighths
function showKeyGuess(){const g=keyGuess[refChoice().file],e=document.getElementById("keyguess");if(e)e.textContent=g?(g.busy?"Listening for the key…":`Sounds like ${g.key} · ${g.sure}`):"";
 const t=document.getElementById("keytext");if(t)t.textContent=keyText();const sel=document.getElementById("refkey");if(sel)sel.value=refChoice().key||""}
async function guessKey(force){const rc=refChoice();if(!rc.file)return;
 const have=keyGuess[rc.file];if(have&&!force){if(have.key&&!rc.key){putRef({...rc,key:have.key});markSettings();drawStems();return}return showKeyGuess()}const f=rc.file;keyGuess[f]={busy:true};showKeyGuess();
 try{const b=await getBuf("ref:"+f);await new Promise(r=>setTimeout(r,30));const g=detectKey(b);keyGuess[f]=g;
  if(refChoice().file===f&&(force||!refChoice().key)){putRef({...refChoice(),key:g.key});markSettings();drawStems();return}}
 catch(e){keyGuess[f]=null}showKeyGuess()}
function refInfo(b){const i=document.getElementById("refinfo");if(!i)return;const rc=refChoice(),ext=(rc.file.split(".").pop()||"").toUpperCase(),t=Math.round(b.duration);
 i.textContent=ext+" · "+Math.floor(t/60)+":"+String(t%60).padStart(2,"0")}
function setRef(patch,redraw){const old=refChoice();let nx={...old,...patch};
 if("offset" in patch&&!("marks" in patch)&&(old.marks||[]).length){const d=(patch.offset||0)-refAt(0);nx.marks=refMarks().map(x=>[x[0],Math.round((x[1]+d)*1000)/1000])}
 if(nx.marks&&!nx.marks.length)delete nx.marks;
 if("marks" in patch||"offset" in patch)nx.offset=Math.round(refAt(0,(nx.marks||[]).map(x=>[+x[0],+x[1]]).sort((a,b)=>a[0]-b[0]),nx.offset)*1000)/1000;
 putRef(nx);if("marks" in patch||("offset" in patch&&(nx.marks||[]).length>=2)){dropRefBufs();redraw=true}markSettings();
 {const ts=document.getElementById("tstat-"+(LINE_T?LINE_T.id:"@ref"));if(ts)ts.textContent=lineStatus(refChoice())}
 if(redraw)drawStems();else{const o=document.getElementById("refoff");if(o)o.value=offBars();
  const t=document.getElementById("offtext");if(t)t.textContent=offText();drawRefRow();drawRefCanvases();
  if(soloPlay&&(solo==="ref"||solo==="refonly")){const args=soloArgs();stopSolo();playStems(...args)}}}
function offBars(){const o=refAt(0);return Math.round(o*S.bpm/60/(S.numerator||4)*100)/100}
function offText(){const b=offBars(),n=Math.abs(b),w=n+(n===1?" bar":" bars");return b>0?"Song starts "+w+" into your file":b<0?"Your file starts "+w+" into the song":"Song starts at the start of your file"}
async function uploadRef(file){if(!file)return;const st=document.getElementById("status");
 if(!/\.(wav|aiff?|mp3|m4a)$/i.test(file.name)){alert(file.name+" isn't a .wav, .aif or .mp3 file");return}
 const old=refChoice().file;if(old&&!confirm(`Replace the reference with ${file.name}?\n\nA song has one reference track. `+(old.startsWith("Bridgework/Reference/")?`${old.split("/").pop()} goes to the Trash.`:`${old.split("/").pop()} stays in the song's folder but isn't used any more.`)))return;
 if(old&&soloPlay&&(solo==="ref"||solo==="refonly")){stopSolo();solo=null}
 if(settingsDirty)await saveSettings();st.textContent="Copying "+file.name+" into the song's folder…";
 const r=await fetch("api/reference/upload?name="+encodeURIComponent(file.name),{method:"POST",body:file});const j=await r.json();
 if(!r.ok){st.textContent="";alert(j.error);return}if(old){delete bufP["ref:"+old];delete soloBuf["ref:"+old];delete keyGuess[old]}S=j;st.textContent=(old?"Replaced the reference with ":"Added ")+file.name;mapMsg="";drawStems();maybeFind();
 const nf=refChoice().file;if(nf&&/\.(mp3|m4a)$/i.test(nf))await convertRef(nf)}
// pick (or stop using) a file already in the song's folder, then reload so every tab sees it
async function useRef(f){if(soloPlay&&(solo==="ref"||solo==="refonly")){stopSolo();solo=null}
 S.settings.reference=f?{file:f,offset:0,in_set:IN_SET.test(f),key:null,name:"Reference"}:{};await saveSettings();
 S=await (await fetch("api/song")).json();mapMsg="";drawStems();if(f&&/\.(mp3|m4a)$/i.test(f))convertRef(f);else maybeFind()}
// the set's own MP3 track is the reference: copy it in, line it up at the song's start, and convert it to WAV
async function useSetMp3(){const b=document.getElementById("setmp3"),st=document.getElementById("status");if(b){b.disabled=true;b.textContent="Loading and converting…"}
 try{if(settingsDirty)await saveSettings();
  const r=await fetch("api/reference/from-set",{method:"POST",headers:{"Content-Type":"application/json"},body:"{}"});const j=await r.json();
  if(!r.ok){alert(j.error);if(b){b.disabled=false;b.textContent="Use it as the reference"}return}
  S=j.song;mapMsg="";drawStems();if(st)st.textContent=j.message;maybeFind()}
 catch(e){alert(e.message);if(b){b.disabled=false;b.textContent="Use it as the reference"}}}
async function deleteRef(f){const name=f.split("/").pop();
 if(!confirm(`Delete ${name}?\n\nIt goes to the Trash, and this song stops using a reference until you add or pick another.`))return;
 if(soloPlay&&(solo==="ref"||solo==="refonly")){stopSolo();solo=null}
 if(settingsDirty)await saveSettings();
 const r=await fetch("api/reference/delete",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({file:f})});const j=await r.json();
 if(!r.ok){alert(j.error);return}delete bufP["ref:"+f];delete soloBuf["ref:"+f];delete keyGuess[f];S=j.song;drawStems();
 const st=document.getElementById("status");if(st)st.textContent=j.message}
// ---- Line up by listening: the whole file, a playhead, and marks that pin song positions to it
let refMix="click";             // Play defaults to the Guide and Click
let soloSec=null,soloRange=null;   // a section being heard, and its range (seconds); null: the lanes' bars
let al={open:false,src:null,from:0,t0:0,tick:null,pos:0,buf:null,target:"0"};
// Line up's own play, the Tracks Play, and the stem Play are one playback: starting any stops the others, and the
// space bar stops whichever is running (so two never sound at once).
function stopLineUp(){const was=!!(al.src||soloPlay||soloLoad);if(al.src){al.pos=alNow();alStop();alShow()}if(soloPlay||soloLoad){stopSolo();solo=null;updateSoloButtons();stemTick()}return was}
function alStop(){if(al.src){try{al.src.stop()}catch(e){}al.src=null}if(al.tick){clearInterval(al.tick);al.tick=null}}
function alNow(){return al.src?al.from+(AC.currentTime-al.t0):al.pos}
function alSeek(t){const was=!!al.src;alStop();al.pos=Math.max(0,Math.min(al.buf?al.buf.duration:0,t));if(was)alPlay();alShow()}
function alPlay(){if(!al.buf)return;if(ctPlay)ctStop();if(!AC)AC=new (window.AudioContext||window.webkitAudioContext)();if(AC.state==="suspended")AC.resume();
 if(soloPlay||soloLoad){stopSolo();solo=null;updateSoloButtons()}
 alStop();const s=AC.createBufferSource();s.buffer=al.buf;s.connect(AC.destination);al.from=al.pos;al.t0=AC.currentTime;s.start(0,al.pos);
 s.onended=()=>{if(al.src===s){al.pos=al.buf.duration;alStop();alShow()}};al.src=s;al.tick=setInterval(alShow,60);alShow()}
function alShow(){const t=alNow(),ph=document.getElementById("alph"),tx=document.getElementById("altime"),pb=document.getElementById("alplay");
 if(ph&&al.buf)ph.style.left=(t/al.buf.duration*100)+"%";if(tx)tx.textContent=fmtT(t);if(pb)pb.textContent=al.src?"❚❚ Pause":"▶ Play"}
function fmtT(t){const m=Math.floor(t/60);return m+":"+(t-m*60).toFixed(2).padStart(5,"0")}
function alTargets(){const secs=(S.sections||[]).map((x,i)=>[String(x.start),(x.name||("Section "+(i+1)))+" · bar "+(Math.round(x.start/(S.numerator||4)*100)/100+1)]);
 return [["0","Song start"],...secs.filter(x=>x[0]!=="0"),[String(S.length),"End of the song"]]}
function alLabel(beat){const t=alTargets().find(x=>Math.abs(+x[0]-beat)<1e-6);return t?t[1]:"Beat "+beat}
function alMsg(t){const e=document.getElementById("almsg");if(e)e.textContent=t||""}
let alQ=1;       // snap, in beats like the lyric taps: 0 = off
function alMark(){const beat=+al.target;let sec=alNow();
 const old=refMarks().filter(x=>Math.abs(x[0]-beat)>1e-6);
 if(alQ>0){const k=Math.round((refBeatAt(sec,old)-beat)/alQ)*alQ;sec=refAt(beat+k,old)}
 sec=Math.round(sec*1000)/1000;const m=[...old];m.push([beat,sec]);m.sort((a,b)=>a[0]-b[0]);
 if(!marksOk(m)){alMsg("That mark would run the song backwards in your file. Marks have to go forward in both the song and the file.");return}
 setRef({marks:m},true)}
function alTempo(m){if(m.length<2)return "";const a=m[0],b=m[m.length-1],bpm=(b[0]-a[0])/(b[1]-a[1])*60,r=bpm/S.bpm;
 return "Your file runs at about "+bpm.toFixed(1)+" BPM; the song is "+S.bpm+". "+(Math.abs(r-1)<0.005?"They match.":"Live stretches it by "+((r-1)*100).toFixed(1)+"% to keep it on the grid.")}
function alignPanel(){const rc=refChoice(),m=refMarks(),box=$("div",{class:"card",style:"margin:0 14px 14px;padding:10px 12px"});
 box.append($("div",{class:"row"},$("b",{text:"Line up by listening"}),$("span",{class:"lbl",text:"For a recording that's longer, a different tempo, or drifts. Play it, then mark where parts of the song happen."}),$("span",{style:"flex:1"}),
  $("button",{onclick:()=>{al.open=!al.open;if(!al.open)alStop();drawStems()}},al.open?"Hide":m.length?"Show ("+m.length+" mark"+(m.length>1?"s":"")+")":"Open")));
 if(!al.open)return box;
 const wrap=$("div",{style:"position:relative;margin:8px 0;cursor:pointer"}),cv=$("canvas",{width:1400,height:64,class:"wave",style:"width:100%;display:block"}),
  ph=$("div",{id:"alph",style:"position:absolute;top:0;bottom:0;width:2px;background:#fff;left:0;pointer-events:none"});wrap.append(cv,ph);
 wrap.onclick=e=>{const r=cv.getBoundingClientRect();if(al.buf)alSeek((e.clientX-r.left)/r.width*al.buf.duration)};
 box.append(wrap,$("div",{class:"row",id:"alrow"},$("span",{class:"lbl",text:"Loading the whole file…"})));
 rawBuf("ref:"+rc.file).then(b=>{al.buf=b;drawLane(cv,b,0,0,b.duration,tok("accent"),false);
  m.forEach(x=>{const d=$("div",{style:"position:absolute;top:0;bottom:0;width:2px;background:var(--blue);pointer-events:none;left:"+(x[1]/b.duration*100)+"%",title:alLabel(x[0])});wrap.append(d)});
  const tg=$("select",{class:"aux",style:"width:auto",onchange:e=>{al.target=e.target.value}},...alTargets().map(([v,l])=>{const o=$("option",{value:v,text:l});if(v===al.target)o.selected=true;return o}));
  const row=document.getElementById("alrow");if(!row)return;row.textContent="";
  row.append($("button",{id:"alplay",onclick:()=>al.src?(al.pos=alNow(),alStop(),alShow()):alPlay()},"▶ Play"),$("span",{class:"lbl",id:"altime",text:fmtT(al.pos)}),
   $("button",{onclick:()=>alSeek(alNow()-5)},"−5 s"),$("button",{onclick:()=>alSeek(alNow()+5)},"+5 s"),$("span",{style:"flex:1"}),
   $("span",{class:"lbl",text:"Snap"}),$("div",{class:"seg small"},...[[0,"Off"],[S.numerator||4,"Bar"],[(S.numerator||4)/2,"1/2"],[1,"1/4"],[0.5,"1/8"]].map(([v,l])=>$("button",{class:alQ===v?"on":"",title:v?"Snap the mark to this part of the bar, measured from the song's tempo (or the marks you already have)":"Mark exactly where the playhead is",onclick:()=>{alQ=v;drawStems()}},l))),
   $("span",{class:"lbl",text:"This is where"}),tg,$("button",{class:"primary",onclick:alMark},"Mark here"));alShow()}).catch(e=>{const r=document.getElementById("alrow");if(r)r.textContent=e.message});
 box.append($("div",{class:"lbl",id:"almsg",style:"color:var(--attn)"}));
 if(m.length){const tb=$("div",{style:"display:grid;grid-template-columns:1fr auto auto auto;gap:4px 12px;align-items:center;margin-top:6px"});
  m.forEach((x,i)=>tb.append($("span",{text:alLabel(x[0])}),$("span",{class:"lbl",text:fmtT(x[1])+" in your file"}),
   $("button",{title:"Play from here",onclick:()=>{al.pos=Math.max(0,x[1]-1);alPlay()}},"▶"),
   $("button",{title:"Remove this mark",onclick:()=>setRef({marks:m.filter((_,k)=>k!==i)},true)},"✕")));
  box.append(tb,$("div",{class:"row",style:"margin-top:6px"},$("span",{class:"lbl",text:alTempo(m)||(m.length===1?"One mark sets the start; add a second to fit the tempo.":"")}),$("span",{style:"flex:1"}),
   $("button",{onclick:()=>setRef({marks:[]},true)},"Clear marks")))}
 else box.append($("div",{class:"lbl",style:"margin-top:6px",text:"Mark the song start first. A second mark later (such as the end) fits the tempo; add one per section to follow a band that speeds up and slows down."}));
 return box}
async function convertRef(f){const b=document.getElementById("convertref"),m=document.getElementById("convertmsg");
 if(b)b.disabled=true;if(m)m.textContent="Converting…";
 if(soloPlay&&(solo==="ref"||solo==="refonly")){stopSolo();solo=null}
 try{if(settingsDirty)await saveSettings();
  const r=await fetch("api/reference/convert",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({file:f})});const j=await r.json();
  if(!r.ok){alert(j.error);if(b)b.disabled=false;if(m)m.textContent="Couldn't convert it";return}
  delete bufP["ref:"+f];delete soloBuf["ref:"+f];delete refBuf["ref:"+f];delete keyGuess[f];S=j.song;drawStems();
  const st=document.getElementById("status");if(st)st.textContent=j.message;maybeFind()}
 catch(e){alert(e.message);if(b)b.disabled=false;if(m)m.textContent="Couldn't convert it"}}
function refAuxSelect(){const rc=refChoice();const sel=$("select",{class:"aux"+(rc.aux?"":" off"),onchange:e=>setRef({aux:e.target.value||null},true)},
 $("option",{value:"",text:"Not routed"}),...S.auxes.map((a,i)=>{const o=$("option",{value:a,text:(i+1)+" · "+a});if(a===rc.aux)o.selected=true;return o}));return sel}
function laneBox(kind){const [t0,t1]=laneSpan(),L=S.length||1,spb=60/S.bpm;const box=$("div",{class:"wavebox lane"},$("canvas",{width:1000,height:36,class:"wave","data-lane":kind}),
  $("div",{class:"playhead lanehead","data-t0":t0,"data-t1":t1}));
 box.onclick=e=>{const r=box.getBoundingClientRect();seek((t0+(t1-t0)*Math.max(0,Math.min(1,(e.clientX-r.left)/r.width)))/spb)};box.title="Click to move the playhead here";return box}
// the song's sections laid along the same bars as the lanes above them, so the reference can be checked against them
function secLane(){const [t0,t1]=laneSpan(),spb=60/S.bpm,box=$("div",{class:"wavebox lane seclane",title:"The song's sections. Click to move the playhead here"});
 const items=[];const first=S.sections[0];if(first&&first.start>0)items.push({name:"Count In",a:0,z:first.start,c:"var(--n25)"});
 S.sections.forEach(x=>items.push({name:x.name,a:x.start,z:x.end,c:secColor(x.name),bars:x.bars}));
 items.forEach(x=>{const a=x.a*spb,z=x.z*spb;if(z<=t0+1e-6||a>=t1-1e-6)return;const l=Math.max(a,t0),r=Math.min(z,t1);
  box.append($("div",{class:"seclbl",style:`left:${100*(l-t0)/(t1-t0)}%;width:${100*(r-l)/(t1-t0)}%;background:${x.c}`,title:x.name+(x.bars?" · "+x.bars+" bars":"")},x.name,x.bars?$("small",{text:" "+x.bars}):""))});
 box.append($("div",{class:"playhead lanehead","data-t0":t0,"data-t1":t1}));
 box.onclick=e=>{const r=box.getBoundingClientRect();seek((t0+(t1-t0)*Math.max(0,Math.min(1,(e.clientX-r.left)/r.width)))/spb)};return box}
// the Reference tab's Sections card: the song as blocks sized by bars, a playhead over them, a ▶ on each to hear it
// over the reference, and (for a song without tracks) the tools to build them in order
let refSel=null,secBusy=false;
// a song read from a set: correct what was detected (names, and where a section ends). Saved with the song, so the
// built set and every arrangement see it. Adding and removing sections isn't offered: arrangements refer to them in order.
async function secSave(body){if(secBusy)return;secBusy=true;draw();
 try{const r=await fetch(body.op==="guide-count"?"api/guide-count":body.op==="click-unit"?"api/click-unit":"api/sections",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)});const j=await r.json();
  if(!r.ok)alert(j.error);else{S=j.song;
   for(const k of Object.keys(bufP))if(/(Guide|Click)\.wav$/i.test(k)){delete bufP[k];delete soloBuf[k]}       // the Guide or click may have been remade
   if(j.guide_notes&&j.guide_notes.length)alert(j.guide_notes.join("\n"));
   if(body.op==="merge"&&refSel!=null)refSel=Math.min(body.i,S.sections.length-1);
   if(refSel!=null&&refSel>=S.sections.length)refSel=S.sections.length-1;
   refPush();                                    // a download's section edits are undone like the rest
   if(refZoom==="sec"&&refSecView>=S.sections.length)refSecView=Math.max(0,S.sections.length-1);
   if(j.broken&&j.broken.length)alert("These arrangements need a look after that change: "+j.broken.join(", ")+".\n\nOpen them in Arrangements and check the blocks that name a section that was merged or split.")}}
 catch(e){alert(e.message)}
 secBusy=false;draw()}
function secReset(){if(confirm("Go back to the sections Bridgework found in the set? Your corrections to names, lengths and merges are dropped."))secSave({op:"reset",i:0})}
const SEC_NAMES=["Intro","Verse","Verse 1","Verse 2","Pre-Chorus","Chorus","Bridge","Tag","Interlude","Instrumental","Ending"];
function playSection(i){const x=S.sections[i];if(!x)return;
 if(solo==="ref"&&soloSec===i&&(soloPlay||soloLoad)){stopSolo();solo=null;soloSec=null;updateSoloButtons();return}
 const spb=60/S.bpm,n=S.numerator||4;solo="ref";soloSec=i;soloRange=[Math.max(0,(x.start-n)*spb),x.end*spb];     // from a bar before it
 scrubBeats=soloRange[0]/spb;playStems(...soloArgs())}
// ---- the Song tab: where the song comes from, its details, then its sections and the Click and Guide ----
function lockIcon(tip){const s=$("span",{class:"lock",role:"img","aria-label":"Locked",title:tip});
 s.innerHTML='<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="5" y="11" width="14" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/></svg>';return s}
function sourceCard(){const o=S.origin||["",""],E=S.made,stems=(S.stems||[]).filter(x=>!x.reference).length,n=S.numerator||4,first=S.sections[0];
 const facts=E?["Click and Guide made by Bridgework"]:[stems+" stem"+(stems===1?"":"s"),
  first&&first.start>0?"count-in "+first.start/n+" bar"+(first.start/n===1?"":"s"):"no count-in"];
 const f=E&&refChoice().file,open=!!songOpen.src;
 const card=$("div",{class:"card"+(open?"":" folded")},$("div",{class:"cardhead"},$("h3",{text:"Where the song comes from"}),
   $("span",{class:"lbl",text:(o[0]||"Song")+(E?f?" · built to "+f.split("/").pop():" · no recording yet":" · "+facts.join(" · "))}),$("span",{style:"flex:1"}),
   foldBtn("src",E?"From a recording":"Details")));
 if(!open)return card;
 card.append($("div",{class:"srcbox"},$("b",{text:o[0]||"Song"}),$("span",{class:"lbl",text:o[1]||""}),
   $("span",{class:"lbl mono",text:facts.join(" · ")})));
 const rec=recordingCard();if(rec){rec.classList.add("subcard");card.append(...rec.childNodes)}
 return card}
// A Bridgework song built to a recording: the reference (an MP3, say) gives the song its tempo and the place its
// first section starts, so the click lines up with it. Find does both (the song follows the file's tempo; the
// file is lined up so the song's first downbeat lands on the recording's), Listen plays it with the click, and the
// buttons move the downbeat, or halve or double the tempo (a guess can be off by that), keeping the downbeat put.
let fitMsg="",fitBusy=false;
// The Song tab's cards open folded on each visit, like a track's Line up: the title bar says what's set, and its
// button opens the rest. songOpen holds the open ones (src, guide) until the tab is left; Sections uses sheetAll.
let songOpen={};
const foldBtn=(key,label,shut="Hide")=>{const on=key==="sec"?sheetAll:!!songOpen[key];return $("button",{class:"foldbtn"+(on?" on":""),"aria-expanded":on?"true":"false",
 onclick:()=>{if(key==="sec")sheetAll=!on;else songOpen[key]=!on;draw()}},on?shut+" ▴":label+" ▾")};
const clockOf=s=>{const neg=s<0,a=Math.abs(s),m=Math.floor(a/60);return (neg?"−":"")+m+":"+(a-m*60).toFixed(2).padStart(5,"0")};
function recordingCard(){const E=S.made;if(!E)return "";const rc=refChoice(),f=rc.file;
 const head=$("div",{class:"cardhead subhead"},$("h3",{text:"From a recording"}),
  $("span",{class:"lbl",text:f?"The song's tempo and first downbeat come from your reference, "+f.split("/").pop():"Building the song to an MP3? Add it: Bridgework finds its tempo and first downbeat so the click lines up with it, then you type the sections below"}));
 const card=$("div",{class:"card"},head);
 if(!f){const inp=$("input",{type:"file",accept:".mp3,.m4a,.wav,.aif,.aiff",style:"display:none",onchange:async e=>{const x=e.target.files[0];e.target.value="";if(!x)return;await uploadRef(x);if(refChoice().file)fitRecording()}});
  card.append($("div",{class:"row",style:"padding:12px 14px;gap:10px"},$("button",{class:"primary",onclick:()=>inp.click()},"Add the recording…"),inp,
   $("span",{class:"lbl",text:"It becomes the song's Reference (on the Tracks tab). Steady tempos only: a recording that speeds up or slows down won't stay with a click."})));return card}
 if(hasMap()||refMarks().length>=2){card.append($("div",{class:"lbl",style:"padding:12px 14px",text:"Your reference is lined up "+(hasMap()?"section by section":"by marks")+" on the Tracks tab, so it follows its own timing there. Clear that on the Tracks tab to line it up from here."}));return card}
 const spb=60/S.bpm,ciQ=(E.count_in||0)*madeBar(E),down=refAt(0)+ciQ*spb,dis=fitBusy||madeBusy?{disabled:""}:{};
 const move=d=>setRef({offset:Math.round((refAt(0)+d)*1000)/1000},true);
 const tempoTo=q=>{const keep=down;songToTempo(q);setRef({offset:Math.round((keep-ciQ*60/q)*1000)/1000},true)};
 const nb=(d,l,tip)=>$("button",{...dis,title:tip,onclick:()=>move(d)},l);
 const on=solo==="ref"&&soloSec==null&&(soloPlay||soloLoad);
 const listen=$("button",{class:"solo-ref"+(on&&soloPlay?" on":"")+(on&&soloLoad?" loading":""),title:"Plays your recording from the start with the Click and Guide",
  onclick:()=>{if(on){stopSolo();solo=null;updateSoloButtons();return}refZoom="start";refMix="click";solo="ref";soloSec=null;soloRange=null;playStems(...soloArgs())}},
  on&&soloLoad?"… Loading":on&&soloPlay?"❚❚ Stop":"▶ Listen with the click");listen.dataset.idle="▶ Listen with the click";
 card.append($("div",{class:"fitbox"},
  $("div",{class:"row",style:"gap:10px;flex-wrap:wrap"},
   $("span",{class:"lbl",text:"Tempo"}),$("b",{text:(Math.round(S.bpm*100)/100)+" BPM"+(E.denominator===8?" ("+E.bpm+" eighths)":"")}),
   $("button",{...dis,title:"Half the tempo, if the guess counted twice too many beats",onclick:()=>tempoTo(S.bpm/2)},"½"),
   $("button",{...dis,title:"Double the tempo, if the guess counted half the beats",onclick:()=>tempoTo(S.bpm*2)},"×2"),
   $("span",{class:"lbl",style:"margin-left:12px",text:"First downbeat"}),$("b",{text:clockOf(down)+" in the file"}),
   $("span",{style:"flex:1"}),
   $("button",{class:"primary",...dis,title:"Listen to the recording: its tempo, then where the first downbeat is. The song's tempo follows it.",onclick:fitRecording},fitBusy?"Listening…":"Find tempo and downbeat")),
  $("div",{class:"row",style:"gap:6px;flex-wrap:wrap"},listen,
   $("span",{class:"lbl",style:"margin-left:10px",text:"Move the downbeat"}),
   nb(-spb,"− beat","A beat earlier"),nb(-0.1,"−0.1 s","A little earlier"),nb(-0.01,"−0.01 s","A touch earlier"),
   nb(0.01,"+0.01 s","A touch later"),nb(0.1,"+0.1 s","A little later"),nb(spb,"+ beat","A beat later")),
  $("div",{class:"lbl",text:fitMsg||"Listen with the click. If it drifts, the tempo's off (try ½ or ×2, or type it in Song details); if it's steady but early or late, move the downbeat."})));
 return card}
async function fitRecording(){const f=refChoice().file,E=S.made;if(!f||!E||fitBusy)return;
 fitBusy=true;fitMsg="Listening for the tempo, then the first downbeat…";drawStems();
 try{const b=await rawBuf("ref:"+f);await new Promise(r=>setTimeout(r,30));
  const raw=detectTempo(b),T=roundTempo(raw),d=findDownbeat(b.getChannelData(0),b.sampleRate,raw,madeBar(E));
  tempoOf[f]=T;songToTempo(T);
  setRef({offset:Math.round((d.t-(E.count_in||0)*madeBar(E)*60/T)*1000)/1000},true);await saveSettings();
  fitMsg="Found "+T+" BPM and the first downbeat at "+clockOf(d.t)+(d.sure?".":" (not sure which beat is beat one: listen, and use − beat / + beat if it's off).")+" Listen with the click to check."}
 catch(e){fitMsg="Couldn't listen to it: "+e.message}
 fitBusy=false;drawStems()}
// how the Guide counts a bar (the count-in, and a full count into a section), any meter: Full (every beat), or the
// bar in 1/2, 1/3 or 1/4 (6/8's 1/2: "1, 2" on eighths 1 and 4); a meter that can't split evenly (7/8) in twos and
// threes (2+2+3). The same list as made.guide_group_options, usual one first.
function guideDefault(n,d){if(d===8&&n%3===0&&n>3)return Array(n/3).fill(3).join("+");if(d===8&&n%2&&n>=5)return [...Array((n-3)/2).fill(2),3].join("+");return "full"}
function guideGroupOpts(n,d){const out=[guideDefault(n,d)],fr=[2,3,4].filter(k=>n%k===0&&n/k>1);
 fr.forEach(k=>out.push(Array(k).fill(n/k).join("+")));
 if(!fr.length&&n>=5&&n%2){const tw=(n-3)/2;for(let at=tw;at>=0;at--)out.push([...Array(at).fill(2),3,...Array(tw-at).fill(2)].join("+"))}
 out.push("full");return [...new Set(out)]}
function guideNow(E){const n=E.numerator||4,d=E.denominator||4;return E.guide_groups||guideDefault(n,d)}
function guideLabel(g,n,d){if(g==="full")return ["Full",d===8?"every eighth":"every beat"];const sz=g.split("+").map(Number);let at=1;const on=sz.map(s=>{const a=at;at+=s;return a});
 return [sz.every(s=>s===sz[0])?"1/"+sz.length:g,"on "+on.join(", ")]}
// the words a full count into a section says: its name, then the bar's other counts
function fullCountWords(E){const n=E.numerator||4,g=guideNow(E),k=g==="full"?n:g.split("+").length;
 return ["Chorus",...Array.from({length:Math.max(0,k-1)},(_,i)=>String(i+2))].join(", ")}
function guideCounts(E,dis){const n=E.numerator||4,d=E.denominator||4,opts=guideGroupOpts(n,d),cur=guideNow(E);if(opts.length<2)return [];
 return [$("div",{class:"lbl",style:"margin-top:10px",text:"Guide counts"}),
  $("div",{class:"row",style:"gap:6px;flex-wrap:wrap"},...opts.map(g=>{const on=g===cur,[a,b]=guideLabel(g,n,d);
   return $("button",{class:"pickbtn"+(on?" on":""),"aria-pressed":on?"true":"false",...dis,title:g==="full"?"A count on "+b:"The bar in "+g.split("+").length+" parts, one count each: "+b,
    onclick:()=>{if(!on)madeApply(F=>{F.guide_groups=g})}},(on?"✓ ":"")+a)})),
  $("span",{class:"dnote",text:"How the Guide counts the count-in (and a full count into a section) in "+n+"/"+d+"."})]}
function detailsCard(){const E=S.made,dis=madeBusy?{disabled:""}:{},n=S.numerator||4;
 const bars=E?E.sections.reduce((t,x)=>t+x.bars,0):Math.round(S.length/n);       // as the chips on the other tabs count it
 const projects=S.origin&&S.origin[0]==="Ableton song",from=projects?"the Ableton sets' audio":"the download";
 const lock=()=>lockIcon("Read from "+from);
 const field=(label,ctl,note)=>$("div",{class:"dfield"},$("span",{class:"lbl",text:label}),ctl,$("span",{class:"dnote",text:note}));
 const ro=(v)=>$("div",{class:"dro"},$("span",{text:v}),$("span",{style:"flex:1"}),lock());
 const keySel=$("select",{class:"occ",...dis,"aria-label":"Key",onchange:e=>setKey(e.target.value)},
  ...(KEYS_ALL.includes(S.key)?[]:[$("option",{value:S.key||"",selected:"",text:S.key||"?"})]),
  ...KEYS_ALL.map(k=>$("option",{value:k,...(k===S.key?{selected:""}:{}),text:k})));
 const fixed=!E&&S.key_detected&&S.key!==S.key_detected;
 const keyNote=E?"Used for pads, countdown key matching and the song's name.":
  fixed?"Corrected here. The folder says "+S.key_detected+".":"Read from the folder name. Change it if it's wrong: it's the key the stems are in, for pads, countdowns and changing key.";
 const keyBox=$("div",{class:"dro edit"},keySel,fixed?$("button",{...dis,onclick:()=>setKey(S.key_detected)},"Use "+S.key_detected):"");
 const tempo=E?$("input",{class:"txt",type:"number",min:"30",max:"240",step:"0.5",value:String(E.bpm),...dis,"aria-label":"Tempo",
   onchange:e=>{const v=+e.target.value;if(!(v>=30&&v<=240)){e.target.value=String(E.bpm);return}madeApply(F=>{F.bpm=Math.round(v*2)/2})}}):ro(S.bpm+" BPM");
 const meter=E?$("input",{class:"txt",style:"width:80px",value:(E.numerator||4)+"/"+(E.denominator||4),placeholder:"4/4",...dis,"aria-label":"Meter",
   onchange:e=>{const m=String(e.target.value).match(/^\s*(\d{1,2})\s*\/\s*(4|8)\s*$/),k=m?+m[1]:0;
    if(!m||k<2||k>15){alert("Type the meter as beats / note, like 4/4, 5/4, 9/4, 6/8 or 12/8 (2 to 15 beats, /4 or /8).");e.target.value=(E.numerator||4)+"/"+(E.denominator||4);return}
    const d=+m[2];madeApply(F=>{if(d!==(F.denominator||4))F.bpm=Math.round(F.bpm*d/(F.denominator||4)*100)/100;   // the same speed, counted in the new note
     F.numerator=k;F.denominator=d;F.click_unit=d===4?"quarter":k%3===0?"dotted":"eighth";delete F.guide_groups;      // a new meter starts from its usual count
     for(const s of F.sections)if(s.beats>15)delete s.beats})}}):ro(S.meter||n+"/4");
 return $("div",{class:"card"},$("div",{class:"cardhead"},$("h3",{text:"Song details"}),
   $("span",{class:"lbl",text:E?"A Bridgework song: you set these, and its click and guide follow them":"Tempo and meter come from the audio, so they're locked here"})),
  $("div",{class:"dgrid"},
   field("Key",keyBox,keyNote),
   field("Tempo",E?$("div",{class:"dro edit"},tempo,$("span",{class:"lbl",text:(E.denominator||4)===8?"BPM (eighths)":"BPM"})):tempo,E?((E.denominator||4)===8?"In eighth notes, as charts give it (Live counts quarters: "+Math.round(E.bpm/2*100)/100+"). ":"")+"The click and guide are made at this tempo. An arrangement can still have its own.":
    "Measured from "+from+". The stems were recorded at it, so it can't change here; an arrangement can have its own tempo."),
   field("Meter",E?$("div",{class:"dro edit"},meter):meter,E?"Type it as it's counted: 4/4, 5/4, 9/4, 6/8, 12/8. What the click counts is under Click and Guide.":"Read from "+from+"."),
   field("Bars",$("div",{class:"dro"},$("span",{text:String(bars)})),"The sections below add up to this. Change a section's length to change it.")))}
async function setKey(k){if(S.made){madeApply(F=>{F.key=k});return}
 try{const r=await fetch("api/key",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({key:k})});const j=await r.json();
  if(!r.ok){alert(j.error);draw();return}S=j.song;tellApp()}catch(e){alert("Couldn't save the key: "+e.message)}draw()}
function guideCard(){const E=S.made,dis=madeBusy?{disabled:""}:{},n=S.numerator||4,first=S.sections[0];
 const fullTip="Off: the Guide just says the next section's name a bar early. On: it counts the whole bar (Chorus, 2, 3, 4).";
 const col=(title,...body)=>$("div",{class:"dfield"},$("b",{text:title}),...body);
 const fold=(sum,body)=>{const open=!!songOpen.guide;return $("div",{class:"card"+(open?"":" folded")},$("div",{class:"cardhead"},$("h3",{text:"Click and Guide"}),
   $("span",{class:"lbl",text:sum}),$("span",{style:"flex:1"}),foldBtn("guide","Settings")),...(open?[body]:[]))};
 const bars=k=>k?k+" bar"+(k===1?"":"s")+" count-in":"no count-in";
 if(E){const cu=CLICK_UNITS.find(x=>x[0]===E.click_unit),[gl]=guideLabel(guideNow(E),E.numerator||4,E.denominator||4);
  return fold([bars(E.count_in),"click "+(cu?cu[2]:"on the beat"),...(guideGroupOpts(E.numerator||4,E.denominator||4).length>1?["guide counts "+gl]:[]),...(E.full_count?["full count into sections"]:[])].join(" · "),
  $("div",{class:"dgrid"},
   col("Count-in",$("div",{class:"dro edit"},$("input",{class:"txt",type:"number",min:"0",max:"4",value:String(E.count_in),...dis,"aria-label":"Count-in bars",
    onchange:e=>{const v=Math.round(+e.target.value);if(!(v>=0&&v<=4)){e.target.value=String(E.count_in);return}madeApply(F=>{F.count_in=v})}}),$("span",{class:"lbl",text:"bars"})),
    $("span",{class:"dnote",text:"Played before the first section of every arrangement."})),
   col("Click counts",$("div",{class:"row",style:"gap:6px;flex-wrap:wrap"},...clickUnits(E).map(([u,q,l])=>{const on=(E.click_unit||"")===u,per=Math.round(madeBar(E)/q);
     return $("button",{class:"pickbtn"+(on?" on":""),"aria-pressed":on?"true":"false",...dis,title:per+" a bar",onclick:()=>madeApply(F=>{F.click_unit=u})},(on?"✓ ":"")+l)})),
    $("span",{class:"dnote",text:"Half or double the click without changing the song: its sections, lyrics and arrangements stay where they are."})),
   col("Guide",$("label",{class:"lbl",title:fullTip},$("input",{type:"checkbox",...(E.full_count?{checked:""}:{}),...dis,onchange:e=>madeApply(F=>{F.full_count=e.target.checked})})," Full count into each section ("+fullCountWords(E)+")"),
    $("span",{class:"dnote",text:"Calls each section a bar early, from the cues in Config/Guide."}),
    ...guideCounts(E,dis))))}
 const ci=first&&first.start>0?first.start/n:0;
 const C=S.set_click,cl=C&&C.unit?(CLICK_UNITS.find(x=>x[0]===C.unit)||[,,C.unit])[2]:"as downloaded";
 return fold([bars(ci),"click "+cl,"guide "+(S.sections_edited?"cut by Bridgework":"as downloaded"),...(S.sections_edited&&S.settings.guide_full_count?["full count into sections"]:[])].join(" · "),
  $("div",{class:"dgrid"},
   col("Count-in",$("div",{class:"dro"},$("span",{text:ci?ci+" bar"+(ci===1?"":"s"):"None"}),$("span",{style:"flex:1"}),lockIcon("From the download")),
    $("span",{class:"dnote",text:"From the download, before the first section."})),
   setClickCol(col),
   col("Guide",S.sections_edited?$("label",{class:"lbl",title:fullTip},$("input",{type:"checkbox",...(S.settings.guide_full_count?{checked:""}:{}),...(secBusy?{disabled:""}:{}),onchange:e=>secSave({op:"guide-count",on:e.target.checked})})," Full count into each section (Chorus, 2, 3, 4)"):"",
    $("span",{class:"dnote",text:S.sections_edited?"Your corrected sections have their own Guide, cut at the new downbeats.":
     "The download's Guide calls each section. Where it can't call a part, cues from Config/Guide fill in; changing the sections makes Bridgework cut its own."}))))}
// A song without tracks: drag a section along the strip to move it. A line shows where it will go; dropping it
// there moves it (only it: sections linked to it stay where they are). Lyrics, timing and parts chosen by hand
// follow it (the save, made.section_moves). A click without a drag still selects it.
let secMoved=false;
function secMove(e,i,blk){if(e.button||e.target.closest("button,.rsedge"))return;const strip=blk.parentNode,x0=e.clientX;let go=false,g=i;
 const tot=(S.sections.length?S.sections[S.sections.length-1].end:S.length)||1,R=()=>strip.getBoundingClientRect();
 const gaps=[...S.sections.map(s=>s.start),S.sections.length?S.sections[S.sections.length-1].end:tot];
 const line=$("div",{class:"rsins"});
 const mv=ev=>{if(!go){if(Math.abs(ev.clientX-x0)<6)return;go=true;blk.classList.add("moving");strip.append(line);try{blk.setPointerCapture(e.pointerId)}catch(_){}}
  const r=R(),at=(ev.clientX-r.left)/r.width*tot;g=gaps.reduce((b,v,k)=>Math.abs(v-at)<Math.abs(gaps[b]-at)?k:b,0);
  line.style.left=100*gaps[g]/tot+"%";line.style.marginLeft=g===0?"0":g===gaps.length-1?"-4px":"";line.classList.toggle("same",g===i||g===i+1)};
 const up=()=>{window.removeEventListener("pointermove",mv);window.removeEventListener("pointerup",up);window.removeEventListener("pointercancel",up);
  line.remove();blk.classList.remove("moving");if(!go)return;secMoved=true;setTimeout(()=>{secMoved=false},0);
  if(g===i||g===i+1)return;const to=g>i?g-1:g;refSel=to;refSecView=to;madeApply(F=>{F.sections.splice(to,0,F.sections.splice(i,1)[0])})};
 window.addEventListener("pointermove",mv);window.addEventListener("pointerup",up);window.addEventListener("pointercancel",up)}
// A download's click: its own Click stem, or one Bridgework makes counting what the band wants (eighths, dotted
// quarters...), at the song's tempo from each section's downbeat. Not for a song that changes tempo.
function setClickCol(col){const C=S.set_click;if(!C)return "";const dis=secBusy?{disabled:""}:{};
 const tip="Bridgework writes its own click at the song's tempo and uses it in place of the download's Click. The download isn't changed.";
 if(!C.steady)return col("Click counts",$("div",{class:"dro"},$("span",{text:"As downloaded"}),$("span",{style:"flex:1"}),lockIcon("This song changes tempo")),
  $("span",{class:"dnote",text:"This song changes tempo, so it keeps the download's own Click."}));
 const btn=(u,label,on)=>$("button",{class:"pickbtn"+(on?" on":""),"aria-pressed":on?"true":"false",...dis,title:u?tip:"The download's own Click track",onclick:()=>{if(!on)secSave({op:"click-unit",unit:u})}},(on?"✓ ":"")+label);
 const names=Object.fromEntries(CLICK_UNITS.map(([u,,l])=>[u,l])),q={eighth:0.5,quarter:1,dotted:1.5,half:2};
 return col("Click counts",$("div",{class:"row",style:"gap:6px;flex-wrap:wrap"},btn("","As downloaded",!C.unit),
   ...C.units.map(u=>{const b=btn(u,names[u],C.unit===u);b.title=Math.round(C.bar/q[u])+" a bar. "+tip;return b})),
  $("span",{class:"dnote",text:C.unit?(C.playing?"Bridgework's click ("+C.meter+"), accented on each downbeat and silent in the Ending. Sections, lyrics and arrangements stay where they are.":
    "Bridgework's click couldn't be made, so the download's Click plays."):"The click that came with the download. Pick a count to have Bridgework make one instead."}))}
// Drag a section's right edge in whole bars. A song without tracks: the section (and the ones linked to it) gets
// longer or shorter. A download: the next section starts earlier or later (its audio can't change length).
function secDrag(e,i,blk){e.preventDefault();e.stopPropagation();const strip=blk.parentNode,E=S.made,n=S.numerator||4;
 const W=strip.getBoundingClientRect().width,tot=(S.sections.length?S.sections[S.sections.length-1].end:S.length)||1,x0=e.clientX;
 const sec=S.sections[i],nxt=S.sections[i+1],orig=E?E.sections[i].bars:Math.round(sec.bars);
 const max=E?128:Math.round(sec.bars+(nxt.end-nxt.start)/n)-1,lab=blk.querySelector(".rlen"),was=lab.textContent;let nb=orig;
 const ed=e.currentTarget;ed.setPointerCapture(e.pointerId);blk.classList.add("dragging");
 const peers=E?peersOf(E,i):[i];
 const layout=()=>{const out={};let at=E?(E.count_in||0)*n:0;
  S.sections.forEach((s,j)=>{let len;if(E){const b=peers.includes(j)?nb:E.sections[j].bars;len=madeSecLen(E,{...E.sections[j],bars:b})}
   else len=j===i?nb*n:j===i+1?(nxt.end-(sec.start+nb*n)):s.end-s.start;const a=E?at:(j===i+1?sec.start+nb*n:s.start);out[j]=[a,a+len];at+=len});return out};
 const show=()=>{const L=layout(),T=E?Math.max(...Object.values(L).map(v=>v[1])):tot;
  for(const el of strip.querySelectorAll(".rsec[data-i]")){const [a,b]=L[+el.dataset.i]||[0,0];el.style.left=100*a/T+"%";el.style.width=100*(b-a)/T+"%"}
  lab.textContent=orig===nb?was:orig+" → "+nb+" bars"+(peers.length>1?" (×"+peers.length+")":"")};
 ed.onpointermove=ev=>{const v=Math.max(1,Math.min(max,orig+Math.round((ev.clientX-x0)/W*tot/n)));if(v!==nb){nb=v;show()}};
 ed.onpointerup=ed.onpointercancel=()=>{ed.onpointermove=ed.onpointerup=ed.onpointercancel=null;blk.classList.remove("dragging");
  if(nb===orig){draw();return}
  if(E)madeEdit(i,s=>{s.bars=nb});else secSave({op:"resize",i,bars:nb})}}
// ---- the space bar: play / stop on every tab, wherever the focus is (a clicked button doesn't take it), except
// while typing in a field. While lyrics are being recorded it's the tap. It never starts a recording: record
// buttons are clicked. On the Song tab it plays from a bar before the selected section (the Guide's count-in).
// ← → on the Song tab make the selected section a bar shorter or longer when the focus isn't in a field.
const typing=t=>!!t&&(t.isContentEditable||t.tagName==="TEXTAREA"||t.tagName==="SELECT"||(t.tagName==="INPUT"&&!/^(checkbox|radio|button|submit|reset|range|color|file)$/i.test(t.type||"")));
window.addEventListener("keydown",e=>{const sp=e.code==="Space"||e.key===" ";if(!S||e.metaKey||e.ctrlKey)return;
 if(sp&&!e.altKey){
  if(tab==="lyrics"&&rec){e.preventDefault();e.stopPropagation();if(!e.repeat)tapNow();return}
  if(typing(e.target))return;
  e.preventDefault();e.stopPropagation();if(!e.repeat)spaceToggle();return}
 if((e.key==="ArrowLeft"||e.key==="ArrowRight")&&!e.altKey&&!e.shiftKey&&tab==="song"&&refSel!=null&&!typing(e.target)){e.preventDefault();e.stopPropagation();barStep(refSel,e.key==="ArrowRight"?1:-1)}
 if((e.key==="Backspace"||e.key==="Delete")&&!e.altKey&&tab==="song"&&refSel!=null&&!typing(e.target)){e.preventDefault();e.stopPropagation();removeSec(refSel)}},true);
// remove a section: a Bridgework song's goes (its bars with it); a download's audio stays, so its bars go to the
// section before (or, for the first, to the one after)
function removeSec(i){const E=S.made,n=E?E.sections.length:S.sections.length;if(n<2||!(i>=0&&i<n))return;
 if(E){if(madeBusy)return;refSel=Math.max(0,i-1);madeDel(i);return}
 if(secBusy)return;refSel=Math.max(0,i-1);secSave(i>0?{op:"merge",i:i-1}:{op:"merge",i:0,name:S.sections[1].name})}
window.addEventListener("keyup",e=>{if((e.code==="Space"||e.key===" ")&&!typing(e.target)&&!(e.metaKey||e.ctrlKey))e.preventDefault()},true);
function spaceToggle(){
 if(tab==="lyrics"){if(!S.text)return;playing||starting?stop():play(posBeats);return}
 if(tab==="arrange"){apPlay();return}
 if(tab==="tracks"){if(ctRec){ctFinishRun(false,true);return}if(stopLineUp())return;ctPlay?ctStop():ctStart(ctPos).then(draw);return}
 if(tab!=="song"&&tab!=="stems")return;
 if(al.src||soloPlay||soloLoad){stopLineUp();return}
 if(tab==="song"){playFrom(refSel??0);return}
 if(!solo||solo==="refonly"){solo="ref";refMix="all";soloSec=null;soloRange=null}      // nothing picked yet: the whole mix
 playStems(...soloArgs());updateSoloButtons()}
// from a bar before section i (the Guide calls it) to the end of the song
function playFrom(i){const x=S.sections[i]||S.sections[0];if(!x)return;const spb=60/S.bpm,n=S.numerator||4,end=Math.max(S.length,S.sections[S.sections.length-1].end);
 solo="ref";soloSec=null;soloRange=[Math.max(0,(x.start-n)*spb),end*spb];scrubBeats=soloRange[0]/spb;playStems(...soloArgs());updateSoloButtons()}
// the selected section a bar longer (+1) or shorter (−1): a Bridgework song's own length (and its linked ones);
// a download's moves where the next one starts, and the last one ends where the song does
function barStep(i,d){const E=S.made;
 if(E){const x=E.sections[i];if(!x||madeBusy)return;const b=x.bars+d;if(b<1||b>128)return;madeEdit(i,s=>{s.bars=b});return}
 const x=S.sections[i],nx=S.sections[i+1],n=S.numerator||4;if(!x||!nx||secBusy)return;const b=Math.round(x.bars)+d;
 if(b<1||(nx.end-nx.start)/n-d<1)return;secSave({op:"resize",i,bars:b})}
// ---- a section name's colour: the song's own (song.json "colors", by name, so every Chorus shares it, and its
// ProPresenter group too), picked from the church's group colours or any colour; Default goes back to the usual one
const PICKS=["#3375C6","#245894","#BB274F","#8C1A3C","#6C12C4","#BC3988","#BB3A33","#B1A840","#978F37","#56B158","#2E8A7A","#CC298B","#E07B39","#4A505C"];
function colorPick(btn,name){document.querySelectorAll(".colorpop").forEach(x=>x.remove());const key=colorKey(name);if(!key)return;
 const own=((S.settings||{}).colors||{})[key],set=async c=>{pop.remove();
  const r=await fetch("api/colors",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({name,color:c})});const j=await r.json();
  if(!r.ok){alert(j.error);return}S.settings.colors=j.colors;draw()};
 const custom=$("input",{type:"color",value:own||(/^#/.test(secColor(name))?secColor(name):"#4a505c"),"aria-label":"Any colour",onchange:e=>set(e.target.value)});
 const pop=$("div",{class:"colorpop",role:"dialog","aria-label":"Colour of "+name},
  $("div",{class:"lbl",text:"Every “"+name+"” section"}),
  $("div",{class:"colorgrid"},...PICKS.map(c=>$("button",{class:"colorsw"+(c===secColor(name)?" on":""),style:`background:${c}`,"aria-label":c,title:c,onclick:()=>set(c)}))),
  $("div",{class:"row",style:"gap:8px"},$("label",{class:"lbl",style:"display:flex;align-items:center;gap:6px"},"Any colour",custom),
   own?$("button",{onclick:()=>set(null),title:"Back to the usual colour for this name"},"Default"):""));
 const b=btn.getBoundingClientRect();pop.style.left=Math.round(b.left+window.scrollX)+"px";pop.style.top=Math.round(b.bottom+window.scrollY+6)+"px";
 document.body.append(pop);setTimeout(()=>document.addEventListener("mousedown",function off(e){if(!pop.contains(e.target)){pop.remove();document.removeEventListener("mousedown",off)}}),0)}
// ---- the section sheet (Song tab): a row per section, typed like the lyric editor's lines ----------------------
// Name, bars and (a Bridgework song's) odd last bar are typed; Tab goes name → bars → last bar, Return to the next
// section (or a new one after the last), ⌥ Return adds a section under the one you're in, ↑ ↓ previous / next,
// ⌫ in an empty name deletes it. Only the selected section's row shows until "Show all". A Bridgework song's new
// section starts as long as the one above it; a download's splits the one it's typed in (its audio can't grow), and
// its bars move where the next section starts. Linked sections (the same name) change together, as on the strip.
// A new section is a draft row until it has a name (a nameless section isn't kept), then it's added.
let sheetAll=false;              // "Show all": for this visit to the tab
let sheetFocus=null,sheetDraft=null;       // where the cursor goes after the next draw; {at, bars} of a new row
function sheetKeep(){if(sheetFocus)return sheetFocus;const a=document.activeElement;    // a move asked for (Tab, Return) wins
 if(a&&a.dataset&&a.dataset.sheet)return {k:a.dataset.sheet,v:a.value,s:a.selectionStart,e:a.selectionEnd,dirty:a.value!==a.defaultValue};
 return sheetFocus}
function sheetRestore(k){if(!k)return;const el=document.querySelector(`[data-sheet="${k.k}"]`);if(!el||el.disabled)return;
 sheetFocus=null;if(k.dirty&&k.v!=null)el.value=k.v;el.focus();
 try{if(k.all)el.select();else{const p=k.s!=null?Math.min(k.s,el.value.length):el.value.length;el.setSelectionRange(p,k.e!=null?Math.min(k.e,el.value.length):p)}}catch(e){}}
function sheetGo(k,all){sheetFocus={k,all:!!all}}
function lastBar(text,E){const t=String(text||"").trim(),nm=E.numerator||4,dn=E.denominator||4;if(!t)return nm;
 const m=t.match(/^(\d{1,2})(?:\s*\/\s*(\d))?$/);if(!m||(m[2]&&+m[2]!==dn))return null;const k=+m[1];return k>=1&&k<=15?k:null}
function secSheet(){const E=S.made,count=E?E.sections.length:S.sections.length,n=S.numerator||4;if(!count)return "";
 const busy=E?madeBusy:secBusy,dis=busy?{disabled:""}:{},D=sheetDraft;
 if(refSel==null||refSel>=count)refSel=Math.min(refSel==null?0:refSel,count-1);
 // the rows in order, a draft among them
 const list=[];let bar=E?(E.count_in||0)+1:0;
 for(let i=0;i<count;i++){
  const x=E?E.sections[i]:S.sections[i],bars=E?x.bars:Math.round(x.bars),start=E?bar:Math.round(S.sections[i].bar);
  list.push({i,x,bars,start});if(E)bar+=x.bars;
  if(D&&D.at===i+1)list.push({draft:true,i:i+1,bars:D.bars,start:E?bar:D.above?Math.round(S.sections[i+1].bar):start+bars-D.bars})}
 if(D&&D.at===0)list.unshift({draft:true,i:0,bars:D.bars,start:E?(E.count_in||0)+1:1});
 const shown=sheetAll?list:list.filter(r=>D?r.draft:r.i===refSel);
 const cols=E?"34px 10px minmax(150px,1fr) 80px 96px 84px 84px 132px":"34px 10px minmax(150px,1fr) 80px 84px 100px";
 const row=r=>{const key=f=>(r.draft?"d":r.i)+":"+f,x=r.x,i=r.i;
  const fields=E?["name","bars","last"]:["name","bars"];
  // move the cursor: another row (same field, or its name), or a new draft after this row
  const toRow=(j,f)=>{if(j<0||j>=count)return false;sheetDraft=null;refSel=j;sheetGo(j+":"+f);draw();return true};
  const addAfter=()=>addAt(i+1,"",false);
  // this section and the one before become one, with this one's name and both lengths, in the one before's place
  const mergeUp=(i,nm)=>{const at=i-1;refSel=at;sheetFocus={k:at+":name",s:0,e:0};
   if(E){const p0=E.sections[at];if(p0.beats){alert(p0.name+" ends on an odd bar, so it can't be joined to "+nm+". Make its last bar whole first.");sheetFocus=null;return}
    const linked=E.sections.some((y,j)=>j!==i&&j!==at&&secKey(y)===secKey({...E.sections[i],name:nm}));madeApply(F=>{const p=F.sections[at],c=F.sections[i];c.name=nm;c.bars+=p.bars;if(linked)c.linked=false;F.sections.splice(at,1)},[at]);return}
   secSave({op:"merge",i:at,name:nm})};
  // a new section's draft at `at` (above this one, or after it): a Bridgework song's starts as long as this one;
  // a download's takes half of this one (the start of it when above, the end when after)
  const addAt=(at,nm,above)=>{const b=E?x.bars:Math.floor(x.bars/2);
   if(!E&&b<1){alert(x.name+" is too short to split.");return}
   sheetDraft={at,bars:b,name:nm||"",above:!!above&&!E};sheetGo("d:name");draw()};
  const commit=(f,v)=>{                                     // true when something is being saved (it redraws then)
   v=String(v).trim();
   if(r.draft){if(!sheetDraft)return false;                // (already added: the field's change event after a key)
    if(f==="bars"){const b=Math.round(+v),from=S.sections[D.above?D.at:D.at-1];if(b>=1&&b<=(E?128:Math.round(from.bars)-1))sheetDraft.bars=b;return false}
    if(f!=="name"||!v)return false;
    const at=D.at,b=D.bars,above=D.above;sheetDraft=null;refSel=at;
    if(E){const g=E.sections.find(y=>y.linked!==false&&secKey(y)===secKey({name:v}));      // "Chorus": as long as the other Choruses
     madeApply(F=>{F.sections.splice(at,0,g?{name:v,bars:g.bars,...(g.beats?{beats:g.beats}:{}),...("click" in g?{click:g.click}:{})}:{name:v,bars:b})},[at])}
    else if(above){const x0=S.sections[at];      // the section keeps its name on its later bars; the new one takes its first bars
     secSave({op:"add",i:at,name:x0.name,bars:Math.round(x0.bars)-b}).then(()=>{if(S.sections[at]&&S.sections[at+1]&&S.sections[at+1].name===x0.name)return secSave({op:"rename",i:at,name:v})})}
    else secSave({op:"add",i:at-1,name:v,bars:b});
    return true}
   if(E){
    if(f==="name"){if(!v||v===x.name)return false;const g=x.linked===false?null:E.sections.find((y,j)=>j!==i&&y.linked!==false&&secKey(y)===secKey({name:v}));
     madeApply(F=>{const s=F.sections[i];s.name=v;if(g){s.bars=g.bars;if(g.beats)s.beats=g.beats;else delete s.beats;if("click" in g)s.click=g.click;else delete s.click}});return true}      // only this one: a new name is how it stops being linked (Chorus → Chorus 2)
    if(f==="bars"){const b=Math.round(+v);if(!(b>=1&&b<=128)||b===x.bars)return false;madeEdit(i,s=>{s.bars=b});return true}
    if(f==="last"){const k=lastBar(v,E);if(k==null){alert("Type the last bar as beats, like 2 or 2/"+(E.denominator||4)+". Leave it empty for an ordinary bar.");return false}
     if(k===(x.beats||E.numerator||4))return false;madeEdit(i,s=>{if(k===(E.numerator||4))delete s.beats;else s.beats=k});return true}
    return false}
   if(f==="name"){if(!v||v===x.name)return false;secSave({op:"rename",i,name:v});return true}
   if(f==="bars"){const b=Math.round(+v),last=i===count-1,nx=S.sections[i+1];
    if(b===r.bars)return false;
    if(last||!(b>=1)||!(nx&&(nx.end-nx.start)/n-(b-r.bars)>=1)){alert(last?"The last section ends where the song does.":"There isn't room: the next section would have no bars left.");return false}
    secSave({op:"resize",i,bars:b});return true}
   return false};
  const keys=f=>e=>{const k=e.key,v=e.target.value,fi=fields.indexOf(f);
   if(["Enter","Tab","ArrowUp","ArrowDown","Escape"].includes(k))e.target.dataset.done=v;      // saved by the key: not again by the change event
   if(k==="Enter"&&e.altKey){e.preventDefault();if(r.draft){commit(f,v);return}
    const pos=e.target.selectionStart,txt=v.trim();
    if(f==="name"&&txt&&pos===0){addAt(i,"",true);return}                                   // cursor before the name: above
    if(f==="name"&&txt&&pos<v.length){const left=v.slice(0,pos).trim(),right=v.slice(pos).trim();
     if(!left){addAt(i,right,true);return}
     if(left!==x.name){if(E)madeApply(F=>{F.sections[i].name=left});else{sheetDraft={at:i+1,bars:Math.floor(x.bars/2),name:right};sheetGo("d:name");secSave({op:"rename",i,name:left});return}}
     addAt(i+1,right,false);return}
    const saved=commit(f,v);if(saved&&!E)return;addAfter();return}
   if(k==="Enter"){e.preventDefault();if(r.draft){if(f==="name"&&v.trim()){sheetGo((D.at)+":bars",true);commit(f,v)}return}
    const j=i+1;if(j<count){sheetGo(j+":name");refSel=j;if(!commit(f,v))draw()}else{if(!commit(f,v)||E)addAfter()}return}
   if(k==="Tab"){const g=fields[fi+(e.shiftKey?-1:1)];if(!g)return;e.preventDefault();
    if(r.draft){if(f==="name"&&v.trim()){sheetGo(D.at+":"+g,true);commit(f,v)}else{commit(f,v);sheetGo(key(g),true);draw()}return}
    sheetGo(key(g),true);if(!commit(f,v))draw();return}
   if(k==="ArrowDown"||k==="ArrowUp"){if(k==="ArrowDown"&&e.target.selectionStart!==v.length)return;if(k==="ArrowUp"&&e.target.selectionStart!==0)return;
    if(r.draft)return;e.preventDefault();const j=i+(k==="ArrowDown"?1:-1);if(j<0||j>=count)return;sheetGo(j+":"+f);refSel=j;if(!commit(f,v))draw();return}
   if(k==="Escape"&&r.draft){e.preventDefault();sheetDraft=null;refSel=Math.max(0,D.at-1);sheetGo(refSel+":name");draw();return}
   if(k==="Backspace"&&f==="name"&&v.trim()&&!r.draft&&i>0&&e.target.selectionStart===0&&e.target.selectionEnd===0){
    e.preventDefault();e.target.dataset.done=v;mergeUp(i,v.trim());return}
   if(k==="Backspace"&&f==="name"&&!v){
    if(r.draft){e.preventDefault();sheetDraft=null;refSel=Math.max(0,D.at-1);sheetGo(refSel+":name");draw();return}
    if(E&&count>1){e.preventDefault();const j=Math.max(0,i-1);sheetGo(j+":name");refSel=j;madeDel(i)}}};
  const inp=(f,val,attrs)=>{const el=$("input",{class:"txt sheetin","data-sheet":key(f),value:String(val??""),...dis,...attrs,onkeydown:keys(f),
   onfocus:()=>{if(!r.draft&&refSel!==i){refSel=i;document.querySelectorAll(".rsec[data-i]").forEach(b=>b.classList.toggle("sel",+b.dataset.i===i))}},
   onchange:e=>{const v=e.target.value;if(e.target.dataset.done===v)return;setTimeout(()=>commit(f,v),0)}});
   el.defaultValue=String(val??"");return el};       // what's saved, so typed-but-unsaved text can be told apart
  const name=inp("name",r.draft?(D.name||""):x.name,{list:"secnames",placeholder:r.draft?"New section's name":"Name","aria-label":"Section name"});
  const bars=inp("bars",r.bars,{inputmode:"numeric","aria-label":"Bars",style:"text-align:right",...(!E&&!r.draft&&i===count-1?{disabled:"",title:"The last section ends where the song does"}:{})});
  const cells=[$("span",{class:"lbl",text:String(i+1)}),r.draft?$("span",{class:"sheetsw",style:"background:var(--n25)"}):
   $("button",{class:"sheetsw",tabindex:"-1",style:`background:${secColor(x.name)}`,title:"The colour of every "+x.name+" section (and its ProPresenter group). Click to change it.","aria-label":"Colour of "+x.name,onclick:e=>colorPick(e.currentTarget,x.name)})];
  let chip="";
  if(E&&!r.draft){const others=sameName(E,i),ps=peersOf(E,i).length;
   chip=x.linked===false?(others?$("button",{class:"sheetchip own",tabindex:"-1",title:"Edited on its own. Click to change with the other "+x.name+" sections again (it takes their length and settings).",...dis,onclick:()=>linkSec(i)},"own"):""):
    ps>1?$("button",{class:"sheetchip",tabindex:"-1",title:"Linked: the "+ps+" "+x.name+" sections change length together. Click to edit this one on its own.",...dis,onclick:()=>unlinkSec(i)},"⛓ ×"+ps):""}
  cells.push($("div",{class:"sheetname"},name,chip),bars);
  if(E){cells.push(r.draft?$("span"):inp("last",x.beats?x.beats+"/"+(E.denominator||4):"",{placeholder:(E.numerator||4)+"/"+(E.denominator||4),"aria-label":"Last bar, when it's odd",title:"An odd last bar: 5/4 ending a 4/4 section, or a 2/4 push. Empty is an ordinary bar.",...(x.beats?{style:"color:var(--attn2)"}:{})}));
   const on=r.draft?true:clickOn(x);
   cells.push(r.draft?$("span"):$("button",{class:"sheettog"+(on?" on":""),"aria-pressed":on?"true":"false",tabindex:"-1",...dis,title:on?"The click plays in this section":"No click in this section",onclick:()=>madeEdit(i,s=>{s.click=!on})},on?"Click on":"No click"))}
  cells.push($("span",{class:"lbl",text:"bar "+r.start}));
  const acts=$("div",{class:"sheetacts"});
  if(!r.draft){acts.append($("button",{class:"ib",tabindex:"-1",title:"Hear this section","aria-label":"Play "+x.name,onclick:()=>playSection(i)},"▶"));
   if(E)acts.append($("button",{class:"ib",tabindex:"-1",title:"Copy it in after itself","aria-label":"Copy "+x.name,...dis,onclick:()=>{refSel=i+1;madeApply(F=>{F.sections.splice(i+1,0,secCopy(F.sections[i]))})}},"⧉"),
    $("button",{class:"ib",tabindex:"-1",title:"Delete this section","aria-label":"Delete "+x.name,...dis,...(count>1?{}:{disabled:""}),onclick:()=>{refSel=Math.max(0,i-1);madeDel(i)}},"✕"));
   else if(count>1){const into=i>0?i-1:0;
    acts.append($("button",{class:"ib",tabindex:"-1",...dis,title:i>0?"Merge into "+S.sections[i-1].name+", the section before":"Merge "+S.sections[1].name+" into this one","aria-label":"Merge "+x.name,
     onclick:()=>{const keep=S.sections[into].name,gone=S.sections[into+1].name;if(confirm("Merge "+keep+" and "+gone+" into one section called "+keep+"?\n\nArrangements that name "+gone+" will use "+keep+" instead.")){refSel=into;secSave({op:"merge",i:into})}}},i>0?"⤒":"⤓"))}}
  else acts.append($("span",{class:"lbl",text:E?"new":"split"}));
  cells.push(acts);
  return $("div",{class:"sheetrow"+(!r.draft&&i===refSel?" sel":"")+(r.draft?" draft":""),style:`grid-template-columns:${cols}`},...cells)};
 const head=$("div",{class:"sheetrow sheethead",style:`grid-template-columns:${cols}`},$("span",{text:"#"}),$("span"),$("span",{text:"SECTION"}),$("span",{text:"BARS"}),
  ...(E?[$("span",{text:"LAST BAR"}),$("span",{text:"CLICK"})]:[]),$("span",{text:"STARTS"}),$("span"));
 const foot=$("div",{class:"sheetfoot"},
  E?$("button",{...dis,onclick:()=>{sheetDraft={at:count,bars:E.sections[count-1].bars};sheetGo("d:name");draw()}},"+ Add section"):"",
  !E&&S.sections_edited?$("button",{...dis,onclick:secReset,title:"Go back to the sections Bridgework found in the set"},"Reset to detected"):"",
  $("span",{class:"lbl sheetkeys"},$("kbd",{text:"⌥ Return"}),E?" adds a section where the cursor is (before the name: above) · ":" splits this section where the cursor is · ",$("kbd",{text:"← →"})," bars (section selected) · ",$("kbd",{text:"Return"})," next · ",$("kbd",{text:"Tab"})," name → bars"+(E?" → last bar":"")+" · ",$("kbd",{text:"↑ ↓"})," previous / next"+(E?" · ":""),E?$("kbd",{text:"⌫"}):"",E?" in an empty name deletes it, at the start of a name joins it to the one before; with a section selected, removes it":""));
 return $("div",{class:"sheet"},head,...shown.map(row),foot)}
function refSectionsCard(){const E=S.made,dis=madeBusy?{disabled:""}:{},n=S.numerator||4,first=S.sections[0];
 if(refSel!=null&&!madeBusy&&refSel>=(E?E.sections.length:S.sections.length))refSel=null;        // (while saving, the new section isn't in S yet)
 const card=$("div",{class:"card secscard"},$("div",{class:"cardhead"},$("h3",{text:"Sections"}),
  $("span",{class:"lbl",text:E?"Build the song's sections in order. ▶ plays one with the Guide and Click"+(refChoice().file?" and your reference":""):"From "+(S.origin&&S.origin[0]==="Ableton song"?"the Ableton sets":"the MultiTracks download")+". ▶ plays a section with the Guide and Click"+(refChoice().file?" and your reference":"")}),$("span",{style:"flex:1"}),
  E?$("span",{class:"playnote"+(heardOld?" warn":""),title:"Edits save and remake the Click and Guide straight away. What's playing carries on with the old ones until you stop (space) and play again.",
    text:heardOld?"Changed while playing: stop and play again to hear it":"Playing keeps the old Click and Guide until you stop and play again"}):"",
  foldBtn("sec","Show all "+(E?E.sections.length:S.sections.length)+" sections","Only the selected one"),
  $("datalist",{id:"secnames"},...SEC_NAMES.map(v=>$("option",{value:v})))));
 const strip=$("div",{class:"secstrip2"}),tot=(S.sections.length?S.sections[S.sections.length-1].end:S.length)||1;
 // blocks are placed by percentage, not flex: flex gives short ones a minimum width and shoves the rest out from under the playhead
 const at=(a,b)=>`position:absolute;top:0;bottom:0;overflow:hidden;left:${100*a/tot}%;width:${100*(b-a)/tot}%`;
 if(first&&first.start>0)strip.append($("div",{class:"rsec ci",style:at(0,first.start),title:"The count-in"},$("span",{text:"Count In"}),$("small",{text:first.start/n+" bar"+(first.start/n===1?"":"s")})));
 S.sections.forEach((x,i)=>{const on=solo==="ref"&&soloSec===i,ms=E&&E.sections[i];
  const label=ms?ms.bars+" bars"+(ms.beats?" · ends "+ms.beats+"/"+(E.denominator||4):"")+(clickOn(ms)?"":" · no click")+(ms.linked===false?" · own":""):x.bars+" bars";
  const canDrag=E?!!ms:(i<S.sections.length-1&&!secBusy);
  const blk=$("div",{class:"rsec"+(ms?" movable":"")+(refSel===i?" sel":"")+(refZoom==="sec"&&refSecView===i?" viewing":""),"data-i":String(i),style:at(x.start,x.end)+`;background:${secColor(x.name)}`,title:x.name+" · "+label+" · click to look at it below and edit it"+(ms?" · drag it to move it":"")+(canDrag?" · drag its right edge to change its length":""),
   onclick:()=>{if(secMoved){secMoved=false;return}if(!madeBusy&&!secBusy){refSel=i;sheetDraft=null}refZoom="sec";refSecView=i;draw()},
   ...(ms&&!madeBusy?{onpointerdown:e=>secMove(e,i,blk)}:{})},
   $("span",{text:x.name}),$("small",{class:"rlen",text:label}),
   $("button",{class:"secplay"+(on&&soloPlay?" on":"")+(on&&soloLoad?" loading":""),"data-i":String(i),title:on&&soloLoad?"Loading… click to cancel":on&&soloPlay?"Stop":"Hear this section",
    onclick:e=>{e.stopPropagation();playSection(i)}},on&&soloLoad?"…":on&&soloPlay?"❚❚":"▶"));
  if(canDrag)blk.append($("div",{class:"rsedge",role:"separator","aria-label":"Drag to change the length of "+x.name,onpointerdown:e=>secDrag(e,i,blk)}));
  strip.append(blk)});
 strip.append($("div",{class:"playhead","data-t0":"0","data-t1":String((S.sections.length?S.sections[S.sections.length-1].end:S.length)*60/S.bpm)}));
 card.append($("div",{class:"secwrap"},strip,songWave(tot)));
 card.append(secSheet());
 if(E&&madeMsg)card.append($("div",{class:"lbl",style:"padding:0 14px 12px",text:madeMsg}));
 return card}
// ---- the Song tab's waveform: one track of the song under the section blocks, on the same timeline, so each
// section's edge lines up with the audio. Faint lines mark the sections, the selected one is lit, and the playhead
// runs through it. A click moves the playhead there (to the beat) and plays from it. The label in its corner picks
// the track: the reference by default (else the Guide), or any stem.
let waveTrack=null;        // a stem's file, or null for the reference (or the Guide when there's none)
function waveChoices(){const rc=refChoice(),out=[];if(rc.file)out.push({f:"ref:"+rc.file,name:"Reference"});
 (S.stems||[]).filter(x=>!x.reference).forEach(x=>out.push({f:x.file,name:x.name}));return out}
function waveNow(){const all=waveChoices();return all.find(x=>x.f===waveTrack)||all.find(x=>x.f.startsWith("ref:"))||all.find(x=>/guide/i.test(x.name))||all[0]||null}
function songWave(tot){const spb=60/S.bpm,t1=tot*spb,w=waveNow();if(!w)return "";
 const cv=$("canvas",{width:1600,height:52,class:"wave","aria-hidden":"true"});
 const box=$("div",{class:"songwave",title:"Click to play from here"},cv);
 const pct=b=>100*b/tot;
 S.sections.forEach((x,i)=>{if(i===refSel)box.append($("div",{class:"wavesel",style:`left:${pct(x.start)}%;width:${pct(x.end-x.start)}%`}));
  if(x.start>0)box.append($("div",{class:"waveline",style:`left:${pct(x.start)}%`}))});
 box.append($("div",{class:"playhead","data-t0":"0","data-t1":String(t1)}));
 const pick=$("button",{class:"wavepick",title:"Which track the waveform shows",onclick:e=>{e.stopPropagation();wavePick(pick)}},w.name+" ▾");
 box.append(pick);
 box.onclick=e=>{const r=box.getBoundingClientRect(),b=Math.max(0,Math.min(tot,Math.round(tot*(e.clientX-r.left)/r.width)));playAt(b)};
 const color=tok(w.f.startsWith("ref:")?"accent":"n59");
 getBuf(w.f).then(b=>{if(cv.isConnected)drawLane(cv,b,w.f.startsWith("ref:")?refEff():0,0,t1,color,false)}).catch(()=>{});
 return box}
function wavePick(btn){document.querySelectorAll(".colorpop").forEach(x=>x.remove());const cur=waveNow();
 const pop=$("div",{class:"colorpop wavelist",role:"listbox","aria-label":"Track to show"},
  ...waveChoices().map(x=>$("button",{class:x.f===(cur&&cur.f)?"on":"",role:"option","aria-selected":x.f===(cur&&cur.f)?"true":"false",onclick:()=>{pop.remove();waveTrack=x.f.startsWith("ref:")?null:x.f;draw()}},x.name)));
 const r=btn.getBoundingClientRect();pop.style.left=Math.round(r.left+window.scrollX)+"px";pop.style.top=Math.round(r.bottom+window.scrollY+4)+"px";document.body.append(pop);
 setTimeout(()=>document.addEventListener("mousedown",function off(e){if(!pop.contains(e.target)){pop.remove();document.removeEventListener("mousedown",off)}}),0)}
// play the song (Guide, Click and reference, as the Song tab plays) from beat b to the end; while it plays, jump there
function playAt(b){const spb=60/S.bpm,end=Math.max(S.length,S.sections.length?S.sections[S.sections.length-1].end:0);
 if(!(soloPlay||soloLoad)||solo!=="ref"){solo="ref";soloSec=null}soloRange=[0,end*spb];scrubBeats=b;
 if(soloPlay||soloLoad){const args=soloArgs();stopSolo();scrubBeats=b;playStems(...args)}else playStems(...soloArgs());updateSoloButtons()}
// custom .als arrangements and Live projects play their own reference track, never the song's main one.
// Found by name (a muted Song, MP3 or Reference track); when it isn't, pick one of the set's own tracks.
let setRefBusy=false;
function setRefsCard(){const card=$("div",{class:"card"},$("div",{class:"cardhead"},$("h3",{text:"Each set's reference"}),
  $("span",{class:"lbl",text:"Each set plays its own reference track (a muted Song, MP3 or Reference track), never the song's main one. If Bridgework didn't find it, pick the track that is the recording."})));
 const body=$("div",{class:"cardbody",style:"display:grid;grid-template-columns:auto auto minmax(0,1fr) auto;gap:8px 16px;align-items:center;padding:12px 16px"});
 (S.set_refs||[]).forEach(x=>{const file=x.set.split("/").pop(),tracks=x.tracks||[],dis=setRefBusy?{disabled:""}:{};
  const sel=$("select",{class:"occ","aria-label":"Reference track in "+file,...dis,...(tracks.length?{}:{disabled:""}),onchange:e=>pickSetRef(x.set,e.target.value)},
   $("option",{value:"",...(x.picked?{}:{selected:""}),text:x.picked?"Find it by name again":(x.reference?"Found: "+x.reference:"Pick a track…")}),
   ...tracks.map(n=>$("option",{value:n,...(x.picked===n?{selected:""}:{}),text:n})));
  body.append($("span",{text:x.arrangement}),$("span",{class:"lbl mono",text:x.key||""}),
   $("span",{title:x.set,style:x.reference?"":"color:var(--attn-soft)",text:(x.reference?"✓ "+x.reference+(x.picked?" (picked)":""):"No reference track")+" · "+file}),sel)});
 card.append(body);return card}
async function pickSetRef(set,track){if(setRefBusy)return;setRefBusy=true;draw();
 try{const r=await fetch("api/set-reference",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({set,track})});const j=await r.json();
  if(!r.ok)alert(j.error);else{S=j.song;tellApp()}}catch(e){alert("Couldn't save: "+e.message)}
 setRefBusy=false;draw()}
function refCard(){const rc=refChoice(),has=!!rc.file;
 const fileIn=$("input",{type:"file",accept:".wav,.aif,.aiff,.mp3,.m4a",style:"display:none",onchange:e=>uploadRef(e.target.files[0])});
 const card=$("div",{class:"card refcard"},LINE_T?$("div",{class:"cardhead"},$("h3",{text:"Line up: "+(rc.name||"")}),
   $("span",{class:"lbl",text:"Line this file up with the song, as you would the reference: by the bar and nudges, by listening, or section by section below"})):
  $("div",{class:"cardhead"},$("h3",{text:"Line up: the reference"}),
  $("span",{class:"lbl",text:has?"One per song · drop a file here to replace it":"A recording of the song, lined up with the stems · one per song · drop a file here or"}),$("span",{style:"flex:1"}),
  fileIn,$("button",{class:"addref",onclick:()=>fileIn.click()},has?"Replace…":"+ Add .wav, .aif or .mp3")));
 if(!LINE_T){card.ondragover=e=>{e.preventDefault();card.classList.add("drop")};card.ondragleave=()=>card.classList.remove("drop");
  card.ondrop=e=>{e.preventDefault();e.stopPropagation();card.classList.remove("drop");uploadRef(e.dataTransfer.files[0])}}
 if(!has){const found=S.reference_files||[];
  card.append($("div",{class:"lbl",style:"padding:14px",text:"No reference yet. Add the album or live recording you're matching; it's copied into Bridgework/Reference in the song's folder."}));
  if(S.set_mp3)card.append($("div",{class:"row",style:"padding:0 14px 14px"},$("span",{class:"lbl",text:"This set has an MP3 track ("+S.set_mp3.split("/").pop()+")."}),
   $("button",{class:"addref",id:"setmp3",onclick:useSetMp3},"Use it as the reference")));
  if(found.length)card.append($("div",{class:"row",style:"padding:0 14px 14px"},$("span",{class:"lbl",text:"Or use a file already in the song's folder:"}),
   ...found.map(f=>$("button",{onclick:()=>useRef(f)},f.split("/").pop()))));
  return card}
 const left=$("div",{class:"refleft"}),right=$("div",{class:"refright"});
 const ours=/^Bridgework\/(Reference|Audio)\//.test(rc.file);
 left.append($("div",{class:"row"},$("b",{class:"sname",text:rc.file.split("/").pop()}),$("span",{class:"lbl",id:"refinfo",text:"Loading…"}),
  LINE_T?$("button",{class:"del",title:ours?"Move this file to the Trash and take the track out":"Take the track out (the file stays in the song's folder)",onclick:()=>deleteTrack(LINE_T)},ours?"Delete":"Remove"):
  ours?$("button",{class:"del",title:"Move this file to the Trash and stop using it",onclick:()=>deleteRef(rc.file)},"Delete"):
   $("button",{class:"del",title:"Stop using this file (it stays in the song's folder)",onclick:()=>useRef(null)},"Remove")));
 if(rc.file){const g=guideStem();
  const listen=$("button",{class:"solo-ref"+(solo==="ref"&&soloSec==null&&soloPlay?" on":"")+(solo==="ref"&&soloSec==null&&soloLoad?" loading":""),title:"Plays from the start of the bars shown below to the end of the song, with the Guide and Click",onclick:()=>{
    if(solo==="ref"&&soloSec==null&&(soloPlay||soloLoad)){stopSolo();solo=null;updateSoloButtons();return}
    solo="ref";soloSec=null;soloRange=null;playStems(...soloArgs())}},solo==="ref"&&soloSec==null&&soloLoad?"… Loading":solo==="ref"&&soloSec==null&&soloPlay?"❚❚ Stop":"▶ Play");
  const mix=$("select",{class:"aux",style:"width:auto",title:"What plays with your file, to check it's lined up",onchange:e=>{refMix=e.target.value;if(soloPlay&&solo==="ref"){const a=soloArgs();stopSolo();playStems(...a)}}},
   ...[["guide","Guide"],["click","Guide + Click"],["all","All tracks"]].map(([v,l])=>{const o=$("option",{value:v,text:l});if(v===refMix)o.selected=true;return o}));
  left.append($("div",{class:"row playbar"},listen,mix,$("span",{class:"lbl",text:"plays with your file from the start of the bars shown below, to the end"})));
  left.append($("div",{class:"lanes"},$("span",{class:"lbl",text:g?"Guide":"(no Guide stem)"}),laneBox("guide"),$("span",{class:"lbl",text:hasMap()?"Your file (by sections)":refMarks().length>=2?"Your file (stretched)":"Your file"}),laneBox("ref"),
   $("span",{class:"lbl",text:"Sections"}),secLane(),
   $("span",{}),$("div",{class:"row"},$("div",{class:"seg small"},...[["start","Start (12 bars)"],["sec","Section ("+viewBars()+" bars)"],["whole","Whole song"]].map(([k,l])=>$("button",{class:refZoom===k?"on":"",
      title:k==="sec"?"Look at the selected section (click a section above to pick one)":"",...(k==="sec"&&!S.sections.length?{disabled:""}:{}),
      onclick:()=>{refZoom=k;if(k==="sec"&&S.sections[refSecView]==null)refSecView=0;drawStems()}},l))),
    $("span",{class:"lbl",id:"offtext",text:hasMap()?"":offText()}))));
  const off=$("input",{type:"number",step:"0.25",class:"num",id:"refoff",value:offBars(),onchange:e=>setRef({offset:(parseFloat(e.target.value)||0)*(S.numerator||4)*60/S.bpm})});
  // the buttons on the right move the file right (later in the song), the ones on the left move it left
  const nud=d=>$("button",{title:"Move the file "+(d>0?"right":"left")+" by "+Math.abs(d)+" s",onclick:()=>setRef({offset:Math.round((refAt(0)-d)*1000)/1000})},(d>0?"+":"−")+Math.abs(d));
  const barStep=d=>$("button",{class:"barstep",title:d>0?"Move the file one bar right":"Move the file one bar left",
   onclick:()=>setRef({offset:Math.round((refAt(0)-d*(S.numerator||4)*60/S.bpm)*1000)/1000})},d>0?"+ bar":"− bar");
  if(!hasMap())left.append($("div",{class:"row"},$("span",{class:"lbl",text:"Song starts at bar"}),off,barStep(-1),barStep(1),$("span",{class:"lbl",text:"of your file · nudge the file left / right (s)"}),nud(-0.1),nud(-0.01),nud(0.01),nud(0.1)),
   hasMap()?null:$("div",{class:"lbl",text:"Set the bar (− bar / + bar move the file a whole bar left / right), then nudge until the two sound like one recording. Use Line up by listening below if you can't tell where the song starts."}));
  if(hasMap())left.append($("div",{class:"lbl",text:"Lined up section by section (Sections in your file, below). Clear that to line the whole file up with one offset again."}));
  else{const T=tempoOf[rc.file],ok=T>=30&&T<=240,same=ok&&Math.abs(T-S.bpm)<0.02;
   const ti=$("input",{type:"number",step:"0.1",min:"30",max:"240",class:"num",id:"reftempo",value:T?String(T):"",placeholder:"?","aria-label":"The file's tempo",onchange:e=>{const v=parseFloat(e.target.value);if(v>=30&&v<=240)tempoOf[rc.file]=v;else delete tempoOf[rc.file];drawStems()}});
   left.append($("div",{class:"row tempo"},$("span",{class:"lbl",text:"Your file's tempo"}),ti,$("span",{class:"lbl",text:"BPM"}),$("button",{title:"Listen to the file and work out its tempo (a guess: check it by ear, and half or double is common)",onclick:detectRefTempo},"Detect"),
    S.made?$("button",{class:"primary",...(ok&&!same?{}:{disabled:""}),title:"Change the song's tempo to the file's, so the grid, click and Guide follow it",onclick:()=>songToTempo(T)},ok&&!same?"Set the song to "+T+" BPM":"Song follows the file"):null,
    $("button",{...(ok&&!same?{}:{disabled:""}),title:"Stretch your file to the song's "+S.bpm+" BPM grid (a Warp in Live)",onclick:()=>warpToSong(T)},ok&&!same?"Stretch the file to "+S.bpm+" BPM":"File matches the song"),
    $("span",{class:"lbl",id:"tempomsg",text:ok?(same?"Same as the song":"The song is "+S.bpm+" BPM"):"Not sure of its tempo? Detect it, or type it if you know it."})))}
  if(!hasMap()&&refMarks().length>=2)left.append($("div",{class:"notice stretch"},$("span",{text:"Your file is stretched. With two or more marks, Bridgework warps it between the marks so it follows its own tempo. "+alTempo(refMarks())+" The bar and nudge buttons move all the marks together."}),
   $("button",{onclick:()=>setRef({marks:[]},true)},"Clear marks")));
  const name=$("input",{class:"txt",value:LINE_T?rc.name||"":refLabel(),onchange:e=>setRef({name:e.target.value.trim()||(LINE_T?rc.name:"Reference")},true)});
  const can=IN_SET.test(rc.file);       // whether it goes in the Live set is the track row's "Live set" checkbox
  const kopts=(S.key&&isMinor(S.key))?KEYNAMES.map(k=>k+"m"):KEYNAMES;
  const ksel=$("select",{class:"aux",id:"refkey",style:"width:auto",onchange:e=>{putRef({...refChoice(),key:e.target.value||null});markSettings();showKeyGuess();drawRefRow()}},
   $("option",{value:"",text:"?"}),...[...new Set([...kopts,...(rc.key?[rc.key]:[])])].map(k=>{const o=$("option",{value:k,text:k});if(rc.key===k)o.selected=true;return o}));
  right.append($("label",{class:"lbl",text:"Track name"}),name,$("label",{class:"lbl",text:"Send to aux"}),refAuxSelect(),
   $("label",{class:"lbl",text:"Key"}),$("div",{class:"row nowrap"},ksel,$("button",{onclick:()=>guessKey(true),title:"Listen to the file and pick its key"},"Detect"),$("span",{class:"lbl",id:"keyguess"})),
   $("span",{}),$("span",{class:"lbl",id:"keytext",text:keyText()}),
   ...(can?[]:[$("label",{class:"lbl",text:"Live set"}),
    $("div",{class:"row nowrap"},$("button",{id:"convertref",title:"Make a WAV copy of this file and use that, so it can go in the set",onclick:()=>convertRef(rc.file)},"Convert to WAV"),
     $("span",{class:"lbl",id:"convertmsg",text:"MP3 and M4A can't go in the set as they are"}))]))}
 card.append($("div",{class:"refbody"},left,right));if(has&&!hasMap())card.append(alignPanel());return card}
 
// ---- the section map: where each section of the song is in your file, or that your file doesn't have it ----
// map = [[song beat from, to, seconds in your file at from, at to | null, null]]: each piece plays on its own, so a
// recording laid out differently (a part left out, an extra chorus, an edit) still lines up section by section
let mapBusy=false,mapMsg="";
function refMap(){const m=(refChoice().map||[]).filter(x=>Array.isArray(x)&&x.length===4&&+x[1]>+x[0]).map(x=>[+x[0],+x[1],x[2]==null?null:+x[2],x[3]==null?null:+x[3]]);m.sort((a,b)=>a[0]-b[0]);return m}
function hasMap(){return !!refChoice().file&&refMap().length>0}
// the stretches of the song (seconds of song time, up to the end of its last section) with none of your file under them
function refGaps(){if(!hasMap())return [];const spb=60/S.bpm,end=S.sections.length?S.sections[S.sections.length-1].end:S.length,raw=[];let b=0;
 for(const p of refMap()){if(p[0]>b+1e-6)raw.push([b,p[0]]);if(p[2]==null)raw.push([p[0],p[1]]);b=Math.max(b,p[1])}if(b<end-1e-6)raw.push([b,end]);
 const g=[];for(const x of raw){const y=[Math.max(0,x[0]),Math.min(end,x[1])];if(!(y[1]>y[0]))continue;if(g.length&&y[0]<=g[g.length-1][1]+1e-6)g[g.length-1][1]=Math.max(g[g.length-1][1],y[1]);else g.push(y)}
 const first=S.sections[0];return g.filter(x=>!(first&&x[1]<=first.start+1e-6)).map(x=>[x[0]*spb,x[1]*spb])}      // (a count-in doesn't count)
function mapRate(){const a=refChoice().map_auto;return 60/((a&&a.tempo)||S.bpm)}          // seconds of your file a song beat
function pieceFor(x){return refMap().find(p=>Math.abs(p[0]-x.start)<1e-6&&Math.abs(p[1]-x.end)<1e-6)}
function setMap(m,auto){const r={...refChoice()};
 if(m&&m.length){r.map=m.map(p=>p.map(v=>v==null?null:Math.round(v*1000)/1000));if(auto!==undefined)r.map_auto=auto}else{delete r.map;delete r.map_auto}
 putRef(r);dropRefBufs();refBuf={};markSettings();drawStems()}
// put section i at s0 seconds of your file (null: not in your file); its pace stays what it was
function setPiece(i,s0){const x=S.sections[i],old=pieceFor(x),rate=old&&old[2]!=null?(old[3]-old[2])/(old[1]-old[0]):mapRate();
 const m=refMap().filter(p=>!(p[0]<x.end-1e-6&&p[1]>x.start+1e-6));m.push(s0==null?[x.start,x.end,null,null]:[x.start,x.end,s0,s0+(x.end-x.start)*rate]);
 m.sort((a,b)=>a[0]-b[0]);setMap(m)}
// where your file would be if section i followed straight on from the last part before it that plays
function straightOn(i){const x=S.sections[i],prev=refMap().filter(p=>p[1]<=x.start+1e-6&&p[2]!=null).pop();return prev?prev[3]:null}
function shiftMap(d){setMap(refMap().map(p=>p[2]==null?p:[p[0],p[1],p[2]+d,p[3]+d]))}
const fmtS=t=>{const neg=t<0;t=Math.abs(t);const m=Math.floor(t/60);return (neg?"−":"")+m+":"+(t-m*60).toFixed(2).padStart(5,"0")};
// the reference ends well before or after the song (as lined up now): probably laid out differently
function refLooksOff(){const rc=refChoice();if(LINE_T||!rc.file||hasMap()||!(S.ref_end>0)||!S.sections.length)return false;      // (S.ref_end is the reference's)
 const end=S.sections[S.sections.length-1].end,bar=S.numerator||4;return S.ref_end<end-2*bar||S.ref_end>end+12*bar}
function refOffText(){const end=S.sections[S.sections.length-1].end,d=Math.abs(S.ref_end-end)*60/S.bpm,mm=Math.floor(d/60)+":"+String(Math.round(d%60)).padStart(2,"0");
 return "Your reference recording "+(S.ref_end<end?"ends "+mm+" before":"runs "+mm+" past")+" the song, so it's probably laid out differently (a section left out or added). Lined up in one piece, it drifts away from the stems after that point."}
function canFind(){return S.stems.some(s=>!s.reference&&!/click|guide/i.test(s.name))}
function mapStems(){const all=S.stems.filter(s=>!s.reference&&!/click|guide|count/i.test(s.name)),
  tonal=all.filter(s=>!/drum|perc|kick|snare|cymbal|hat|tom|loop|fx|sfx|clap|shaker|tamb/i.test(s.name));return (tonal.length?tonal:all).slice(0,12)}
async function findSections(){const rc=refChoice();if(mapBusy||!rc.file)return;
 if(!canFind()){mapMsg="Finding sections needs the song's stems to compare with.";drawStems();return}
 if(soloPlay||soloLoad){stopSolo();solo=null}
 const f=rc.file;mapBusy=true;const say=t=>{mapMsg=t;const e=document.getElementById("mapmsg");if(e)e.textContent=t};say("Loading…");drawStems();
 try{const SR=11025,low=new OfflineAudioContext(1,1,SR);
  const get=async file=>{const ac=new AbortController(),tm=setTimeout(()=>ac.abort(),LOAD_TIMEOUT);let x;
   try{const r=await fetch("audio?file="+encodeURIComponent(file),{signal:ac.signal});if(!r.ok)throw new Error(r.status===404?"file not found":"error "+r.status);x=await r.arrayBuffer()}
   catch(e){throw e.name==="AbortError"?new Error("didn't load within a minute"):e}finally{clearTimeout(tm)}
   const b=await low.decodeAudioData(x),o=new Float32Array(b.length);for(let c=0;c<b.numberOfChannels;c++){const d=b.getChannelData(c);for(let i=0;i<o.length;i++)o[i]+=d[i]}return o};
  const use=mapStems(),fails=[];let mix=null,k=0;
  for(const st of use){k++;say(`Loading stems ${k} of ${use.length}: ${st.name}…`);let x;try{x=await get(st.file)}catch(e){fails.push(st.name);continue}
   if(!mix)mix=new Float32Array(Math.ceil((S.length*60/S.bpm+2)*SR));const L=Math.min(x.length,mix.length);for(let i=0;i<L;i++)mix[i]+=x[i]}
  if(!mix)throw new Error("none of the stems would load");
  say("Loading your file…");const rx=await get("ref:"+f);
  let T=tempoOf[f];if(!(T>0)){say("Listening for your file's tempo…");await new Promise(r=>setTimeout(r,0));T=detectTempo({sampleRate:SR,length:rx.length,getChannelData:()=>rx})}
  while(T>S.bpm*1.25)T/=2;while(T<S.bpm*0.8)T*=2;if(Math.abs(T/S.bpm-1)<0.003)T=S.bpm;
  const first=S.sections[0],lead=first&&first.start>0?[{start:0,end:first.start}]:[];
  const secs=[...lead,...S.sections.map(x=>({start:x.start,end:x.end}))];
  const r=await smFind(mix,rx,SR,secs,S.bpm,T,rc.key&&S.key?steps(rc.key,S.key):null,say);
  if(refChoice().file!==f){mapBusy=false;return}
  const scores=S.sections.map((_,i)=>r.scores[i+lead.length]==null?null:Math.round(r.scores[i+lead.length]*1000)/1000);
  const gone=S.sections.filter((x,i)=>r.map[i+lead.length][2]==null).map(x=>x.name);
  mapBusy=false;
  mapMsg=(gone.length?`Found ${S.sections.length-gone.length} of ${S.sections.length} sections in your file. Not in it: ${[...new Set(gone)].map(n=>{const c=gone.filter(g=>g===n).length;return c>1?n+" ×"+c:n}).join(", ")}.`:
   "Found every section in your file.")+(fails.length?" (Couldn't load "+fails.join(", ")+".)":"")+" Play a few to check, and fix any by hand.";
  if(!refChoice().key&&S.key&&r.steps!=null){const ki=keyRoot(S.key);if(ki!=null)putRef({...refChoice(),key:KEYNAMES[((ki-r.steps)%12+12)%12]+(isMinor(S.key)?"m":"")})}
  setMap(r.map,{scores,tempo:r.tempo,steps:r.steps})}
 catch(e){mapBusy=false;mapMsg="Couldn't finish: "+e.message;drawStems()}}
function mapCard(){const rc=refChoice();if(!rc.file)return null;const m=refMap(),has=m.length>0,dis=mapBusy?{disabled:""}:{},n=S.numerator||4,auto=rc.map_auto||{};
 const card=$("div",{class:"card mapcard"},$("div",{class:"cardhead"},$("h3",{text:"Sections in your file"}),
  $("span",{class:"lbl",text:has?"Each section plays from its own place in your file, here, on the Lyrics tab and in Live":"Matches each section of the song to your file, for a recording laid out differently (an album or radio version, an edit)"}),$("span",{style:"flex:1"}),
  $("button",{class:has?"":"primary",...dis,...(canFind()?{}:{disabled:"",title:"Needs the song's stems to compare with"}),onclick:findSections},mapBusy?"Finding…":has?"Find again":"Find sections"),
  has?$("button",{...dis,title:"Go back to lining up the whole file with one offset",onclick:()=>{if(confirm("Stop lining up your file section by section?\n\nIt goes back to one offset for the whole file."))setMap(null)}},"Clear"):null));
 if(refLooksOff())card.append($("div",{class:"notice warn",style:"margin:10px 14px 0"},$("span",{text:refOffText()})));
 card.append($("div",{class:"lbl",id:"mapmsg",style:"padding:8px 14px 0",text:mapMsg||(has?"":"Your file plays in one piece, lined up by the offset above.")}));
 if(!has)return card;
 const rate=mapRate(),tb=$("div",{class:"maprows"});
 tb.append($("div",{class:"row",style:"padding:4px 0 8px"},$("span",{class:"lbl",text:"Move everything"}),
  ...[[-n*rate,"− bar"],[-rate,"− beat"],[-0.02,"−0.02 s"],[0.02,"+0.02 s"],[rate,"+ beat"],[n*rate,"+ bar"]].map(([d,l])=>$("button",{class:"mini",...dis,onclick:()=>shiftMap(d)},l)),
  auto.tempo&&Math.abs(auto.tempo-S.bpm)>0.01?$("span",{class:"lbl",text:"Your file runs at about "+auto.tempo+" BPM (the song is "+S.bpm+"); each section is stretched to fit."}):null));
 S.sections.forEach((x,i)=>{const p=pieceFor(x),sc=(auto.scores||[])[i],on=solo==="ref"&&soloSec===i,isIn=!!(p&&p[2]!=null),so=straightOn(i);
  const jump=isIn&&so!=null&&Math.abs(p[2]-so)>0.05,weak=isIn&&sc!=null&&sc<0.3;
  const state=!p?["Not set","warn"]:!isIn?["Not in your file","warn"]:weak?["Check by ear","warn"]:jump?["From another place in your file",""]:["✓",""];
  const nudge=(d,l,t)=>$("button",{class:"mini",title:t,...dis,...(isIn?{}:{disabled:""}),onclick:e=>{e.stopPropagation();setPiece(i,p[2]+d)}},l);
  tb.append($("div",{class:"maprow"+(refZoom==="sec"&&refSecView===i?" viewing":""),title:"Click to look at it in the lanes above",onclick:()=>{refZoom="sec";refSecView=i;drawStems()}},
   $("span",{class:"swatch",style:`background:${secColor(x.name)}`}),$("b",{text:x.name}),$("span",{class:"lbl mono",text:"bar "+(x.start/n+1)}),
   $("button",{class:"mini"+(on&&soloPlay?" on":""),title:"Hear it with your file, the Guide and Click (from a bar before)",onclick:e=>{e.stopPropagation();playSection(i)}},on&&soloPlay?"❚❚":"▶"),
   $("span",{class:"mono",style:"min-width:70px",text:isIn?fmtS(p[2]):"—"}),
   $("span",{class:"mapstate"+(state[1]?" "+state[1]:""),text:state[0]+(isIn&&sc!=null?" · "+Math.round(sc*100)+"%":""),title:sc!=null?"How alike the stems and your file sound here":""}),
   $("span",{style:"flex:1"}),
   nudge(-n*rate,"− bar","Earlier in your file by a bar"),nudge(-rate,"− beat","Earlier by a beat"),nudge(-0.02,"−.02 s","Earlier by 0.02 s"),nudge(0.02,"+.02 s","Later by 0.02 s"),nudge(rate,"+ beat","Later by a beat"),nudge(n*rate,"+ bar","Later by a bar"),
   so!=null&&(!isIn||jump)?$("button",{class:"mini",...dis,title:"Play on from where the part before it ends in your file",onclick:e=>{e.stopPropagation();setPiece(i,so)}},"Straight on"):null,
   isIn?$("button",{class:"mini del",...dis,title:"Your file doesn't have this part: nothing of it plays here (the Lyrics tab plays the stems)",onclick:e=>{e.stopPropagation();setPiece(i,null)}},"Not in file"):
    $("button",{class:"mini",...dis,title:"Your file has this part: put it back",onclick:e=>{e.stopPropagation();setPiece(i,so!=null?so:(p&&p[2]!=null?p[2]:x.start*rate))}},"In file")))});
 card.append(tb);return card}
async function maybeFind(){if(refLooksOff()&&canFind()&&!mapBusy)findSections()}
function refRowText(){const rc=refChoice(),o=rc.offset||0,n=rc.key&&S.key?steps(rc.key,S.key):0;
 return "your reference · "+(o?(o>0?"+":"")+o.toFixed(3)+" s":"no offset")+(rc.key?" · in "+rc.key+(n?` (${n>0?"+":""}${n})`:""):"")+(IN_SET.test(rc.file)&&rc.in_set!==false?"":" · not in the set")}
function drawRefRow(){const e=document.getElementById("reflbl");if(e)e.textContent=refRowText()}
function buildLine(){const d=$("details",{class:"buildline",id:"buildline"});
 if(lastBuild){d.append($("summary",{class:lastBuild.ok===false?"warn":"",text:lastBuild.msg}));if(lastBuild.log)d.append($("pre",{class:"buildlog",text:lastBuild.log}))}
 else d.append($("summary",{class:"lbl nolog",text:S.builds&&S.builds.length?"Last built: "+S.builds[S.builds.length-1]:"Not built yet",title:(S.builds||[]).join("\n")}));return d}
// at least one lyric section tapped (building needs it)
function hasTiming(){const b=(S.text&&S.text.timing&&S.text.timing.blocks)||{};return Object.values(b).some(v=>v&&(v.offsets||[]).some(x=>x!=null))}
async function buildSong(){if(!hasTiming())return;if(soloPlay){stopSolo();solo=null}if(dirty)await save();await saveSettings();lastBuild={msg:"Building…"};const old=document.getElementById("buildline");if(old)old.replaceWith(buildLine());
 try{const r=await fetch("api/build",{method:"POST",headers:{"Content-Type":"application/json"},body:"{}"});const j=await r.json();
  lastBuild=r.ok?{msg:j.message,log:j.log,ok:true}:{msg:j.error,ok:false}}catch(e){lastBuild={msg:"Build failed: "+e.message,ok:false}}
 S=await (await fetch("api/song")).json();drawStems()}
function drawStems(){if(tab!=="stems"&&tab!=="song"){draw();return}      // the reference's own redraws, called from the Tracks tab
 const m=document.getElementById("main");const y=m.scrollTop,keep=tab==="song"?sheetKeep():null;m.innerHTML="";header(m);
 const chip=(k,v,warn)=>$("div",{class:"chipinfo"+(warn?" warn":"")},$("span",{text:k}),$("b",{text:v}));
 if(!document.documentElement.classList.contains("embed"))m.append($("div",{class:"chips"},S.template?"":chip("Template","missing — can't build",true),$("span",{style:"flex:1"}),buildLine()));
 if(tab==="song"){m.append(detailsCard(),sourceCard(),refSectionsCard(),guideCard());if((S.set_refs||[]).length)m.append(setRefsCard());m.scrollTop=y;sheetRestore(keep);stemTick();return}      // its own tab
 // sections timeline + routing
 const L=S.length||1;const tl=$("div",{class:"timeline"});
 S.sections.forEach(s=>tl.append($("div",{class:"tsecb",style:`left:${100*s.start/L}%;width:${100*(s.end-s.start)/L}%;background:${secColor(s.name)}`,title:`${s.name} · bar ${s.bar}`},s.name)));
 // a track's own lane: while one plays, clicking another track's lane switches playback to it there
 const seekBox=(el,f)=>{el.onclick=e=>{const r=el.getBoundingClientRect(),at=Math.max(0,Math.min(1,(e.clientX-r.left)/r.width))*L;
   if(f&&!soloPlay&&!soloLoad){const n=S.numerator||4;scrubBeats=Math.round(at/n)*n;solo=f;playStems(...soloArgs());return}   // stopped: play this track from here
   if(f&&soloPlay&&solo!==f){solo=f;updateSoloButtons()}seek(at)};
  el.title=f?"Click to play this track from here":"Click to move the playhead here";return el};
 const card=$("div",{class:"card"});
 if(mixSel===undefined)mixSel=S.settings.default_mix||null;
 if(mixSel&&!curMix())mixSel=null;
 const M=curMix();
 card.append($("div",{class:"cardhead mixhead"},$("h3",{text:"Stem mix"}),...mixBar()));
 const grid=$("div",{class:"routing"+(M?" withmix":"")});
 grid.append($("div",{class:"rrow rhead"},$("span",{text:"Stem"}),$("span",{text:"Send to aux"}),$("span",{}),
  M?$("span",{class:"mixh",text:"In “"+M.name+"”"}):null,
  $("span",{text:"Rehearsal",title:"Whose part each track is, for rehearsal tracks"}),
  $("div",{class:"tlwrap"},seekBox(tl),$("div",{class:"playhead"}),$("span",{id:"stemtime",class:"lbl tltime",text:fmt(scrubBeats)}))));
 const soloBtn=f=>$("button",{class:"solo"+(solo===f&&soloPlay?" on":"")+(solo===f&&soloLoad?" loading":""),"data-f":f,onclick:()=>{if(solo===f&&(soloPlay||soloLoad)){stopSolo();solo=null;updateSoloButtons()}else{solo=f;playStems(...soloArgs())}}},solo===f&&soloPlay?"❚❚":"▶");
 S.stems.filter(s=>!s.reference).forEach(s=>{const cv=$("canvas",{width:800,height:36,class:"wave"});
  grid.append($("div",{class:"rrow"+(solo===s.file?" soloed":""),"data-f":s.file},
   $("div",{},$("div",{class:"sname",text:s.name}),$("div",{class:"lbl"+(s.check?" warn":""),text:s.check?"check: lead / rhythm or lead / pads":(s.rule||"")})),
   auxSelect(s),soloBtn(s.file),M?mixCell(s.name):null,
   /click|guide/i.test(s.name)?$("span",{class:"lbl",text:"—",title:"Click and Guide aren't anyone's part"}):partCell(s.name,stemPart(s),s.part_auto||"",p=>setStemPart(s,p)),seekBox($("div",{class:"wavebox"},cv,$("div",{class:"playhead"})),s.file)));
  if(M&&mixTrack(s.name).on===false)grid.lastChild.classList.add("mixoff");
  loadPeaks(s,cv)});
 const rc=refChoice();
 if(rc.file){const cv=$("canvas",{width:800,height:36,class:"wave","data-lane":"row"});const o=refEff();
  grid.append($("div",{class:"rrow refrow"+(solo==="refonly"?" soloed":""),"data-f":"refonly"},
   $("div",{},$("div",{class:"sname",text:refLabel()}),$("div",{class:"lbl",id:"reflbl",text:refRowText()})),
   refAuxSelect(),soloBtn("refonly"),M?$("span",{class:"lbl",text:"—",title:"The reference isn't part of mixes"}):null,$("span",{class:"lbl",text:"—"}),seekBox($("div",{class:"wavebox"},cv,$("div",{class:"playhead"})),"refonly")))}
 card.append(grid);m.append(card);m.scrollTop=y;drawRefCanvases();stemTick()}
// ---- mixes: each song keeps its own (which tracks play and how loud); a service picks one per song ----
let mixSel;                                   // the mix being edited (null: none, as downloaded)
const mixes=()=>(S.settings.mixes=S.settings.mixes||[]);
const curMix=()=>mixes().find(m=>m.name===mixSel)||null;
const inMixes=n=>!/click|guide/i.test(n);
function mixTrack(n){const m=curMix();return (m&&m.tracks&&m.tracks[n])||{}}
function setMixTrack(n,patch){const m=curMix();if(!m)return;m.tracks=m.tracks||{};const t=Object.assign({},m.tracks[n]||{},patch);
 if(t.on!==false)delete t.on;if(!t.db)delete t.db;if(Object.keys(t).length)m.tracks[n]=t;else delete m.tracks[n];markSettings();drawStems()}
function mixName(title,start){const n=(prompt(title,start||"")||"").trim();if(!n)return null;
 if(mixes().some(m=>m.name.toLowerCase()===n.toLowerCase()&&m.name!==start)){alert("There's already a mix called “"+n+"”.");return null}return n.slice(0,40)}
// your folder (Settings > Profile > My folders) names a new mix: the one this song sits in, else the first.
// Only the app knows it; the editor on its own just asks for a name.
// asked each time: it changes when you change your folders in Settings
async function loadMyFolder(){try{const r=await fetch("api/my-folder");return r.ok?((await r.json()).name||""):""}catch(e){return ""}}
async function newMix(){const have=n=>mixes().some(m=>m.name.toLowerCase()===n.toLowerCase());
 const f=(await loadMyFolder()).slice(0,40);
 const n=f&&!have(f)?f:mixName("Name the new mix",f?f+" 2":"");if(!n)return;addMix(n,{})}
function dupMix(){const M=curMix();if(!M)return;const n=mixName("Name the copy of “"+M.name+"”",uniqueMix(M.name+" copy"));if(!n)return;
 addMix(n,JSON.parse(JSON.stringify(M.tracks||{})))}
function uniqueMix(base){const have=n=>mixes().some(m=>m.name.toLowerCase()===n.toLowerCase());base=base.slice(0,36);if(!have(base))return base;let k=2;while(have(base+" "+k))k++;return base+" "+k}
function addMix(n,tracks){mixes().push({name:n,tracks});
 if(mixes().length===1)S.settings.default_mix=n;          // the song's first mix is its default
 mixSel=n;markSettings();drawStems()}
// the header: Stem mix · + New mix · the mixes (blue; the default green ★; the one shown outlined) … Duplicate · Default · ⋯
function mixBar(){const M=curMix(),def=S.settings.default_mix||null;
 const chip=(name,label,cls,title)=>{const on=(M?M.name:null)===name;
  return $("button",{class:"mixchip "+cls+(on?" cur":""),"aria-pressed":on?"true":"false",title,onclick:()=>{if(on)return;mixSel=name;drawStems()}},label)};
 const more=$("div",{class:"menu"});
 more.append($("button",{class:"mixbtn more",title:M?"More for “"+M.name+"”":"Pick a mix first",...(M?{}:{disabled:""}),onclick:e=>{e.stopPropagation();more.classList.toggle("open")}},"⋯"));
 if(M)more.append($("div",{class:"items"},
   $("button",{onclick:()=>{more.classList.remove("open");const n=mixName("Rename the mix",M.name);if(!n||n===M.name)return;if(def===M.name)S.settings.default_mix=n;M.name=n;mixSel=n;markSettings();drawStems()}},"Rename “"+M.name+"”…"),
   $("button",{class:"danger",onclick:()=>{more.classList.remove("open");if(!confirm("Delete the “"+M.name+"” mix? Services that picked it go back to the song's default."))return;
    S.settings.mixes=mixes().filter(m=>m!==M);if(def===M.name)S.settings.default_mix=null;mixSel=null;markSettings();drawStems()}},"Delete “"+M.name+"”…")));
 const isDef=M&&M.name===def,dis=M?{}:{disabled:""};
 return [
  $("div",{class:"mixchips"},
   $("button",{class:"mixchip newmix",title:"A new mix with every track on at 0 dB",onclick:newMix},"+ New mix"),
   mixes().length?$("span",{class:"mixsep"}):null,
   ...mixes().map(m=>chip(m.name,(m.name===def?"★ ":"")+m.name,m.name===def?"def":"","Show and edit “"+m.name+"”"+(m.name===def?" (the default: used unless a service picks another)":". A service can pick it."))),
   mixes().length?chip(null,"Original","none","Every track on at 0 dB, as MultiTracks made it. Not a mix: nothing to edit here."):null),
  mixes().length?$("div",{class:"mixacts"},
   $("button",{class:"mixbtn",title:M?"A copy of “"+M.name+"” to change":"Pick a mix to copy",...dis,onclick:dupMix},"Duplicate"),
   $("button",{class:"mixbtn"+(isDef?" isdef":""),...dis,title:!M?"Pick a mix first":isDef?"Used unless a service picks another. Click to stop using it by default.":"Use this mix unless a service picks another (also in the song's own set)",
    onclick:()=>{S.settings.default_mix=isDef?null:M.name;markSettings();drawStems()}},isDef?"★ Default":"Set as default"),
   more):null]}
function mixCell(n){if(!inMixes(n))return $("span",{class:"lbl",text:"—",title:"Click and Guide aren't part of mixes (they're shared by every song in a service)"});
 const t=mixTrack(n),on=t.on!==false;
 return $("span",{class:"mixcell"},
  $("button",{class:"mixon"+(on?" on":""),title:on?"Plays in this mix. Click to mute it (the track stays in the set, muted).":"Muted in this mix. Click to turn it on.",onclick:()=>setMixTrack(n,{on:!on})},on?"On":"Off"),
  $("input",{class:"txt mixdb",type:"number",step:"0.5",min:"-60",max:"6",value:String(t.db||0),title:"Volume in this mix (dB; 0 = as downloaded)",
   onchange:e=>{const v=parseFloat(e.target.value);setMixTrack(n,{db:isNaN(v)?0:Math.max(-60,Math.min(6,Math.round(v*2)/2))})}}),$("span",{class:"lbl",text:"dB"}))}
// ---- rehearsal tracks: whose part each track is, and the focus and practice mixes made from them ----
// a part picked by hand wins while Settings still has it ("" = none); else the name decides
const partNow=(saved,auto)=>saved===""||(saved!=null&&(S.parts||[]).includes(saved))?saved:(auto||"");
const stemPart=s=>partNow((S.settings.rehearsal||{})[s.name],s.part_auto);
const ctPart=t=>partNow(t.rehearsal,t.part_auto);
function setStemPart(s,p){const tags=S.settings.rehearsal=S.settings.rehearsal||{};
 if(p===(s.part_auto||""))delete tags[s.name];else tags[s.name]=p;markSettings();drawStems()}
function setCtPart(t,p){if(p===(t.part_auto||""))delete t.rehearsal;else t.rehearsal=p;ctChanged()}
// the tag: click it to take the track out of its part (or put it back); ▾ picks another part
function partCell(name,cur,auto,set){const menu=$("div",{class:"menu rpmenu"});
 const open=e=>{e.stopPropagation();const was=menu.classList.contains("open");document.querySelectorAll(".menu.open").forEach(x=>x.classList.remove("open"));if(!was)menu.classList.add("open")};
 menu.append($("button",{class:"rpmore",title:"Pick whose part "+name+" is","aria-label":"Pick the rehearsal part for "+name,onclick:open},"▾"),
  $("div",{class:"items rpitems"},...[...(S.parts||[]),""].map(p=>$("button",{class:p===cur?"on":"",onclick:e=>{e.stopPropagation();menu.classList.remove("open");set(p)}},p||"None"))));
 const back=cur||auto;
 return $("span",{class:"rpcell"},
  $("button",{class:"rptag"+(cur?" on":""),"aria-pressed":cur?"true":"false",
   title:cur?name+" is the "+cur+" part. Click to take it out.":back?"Not part of any rehearsal part. Click to put it back in "+back+".":"Not part of any rehearsal part. Click to pick one.",
   onclick:e=>{if(cur)set("");else if(back)set(back);else open(e)}},cur?"✓ "+cur:"—"),menu)}
let rh=null;      // the export window: {arr, mix, off, kinds, click, guide, down, format, busy, msg, notes, done, plan}
const rhArrs=()=>[{name:null,label:arrLabel({default:true})},...((S.settings.arrangements)||[]).filter(a=>a.sequence&&a.sequence.length).map(a=>({name:a.name,label:arrLabel(a),sequence:a.sequence,bpm:a.bpm}))];
const rhArr=()=>rhArrs().find(a=>a.name===rh.arr)||rhArrs()[0];
// spare tracks: untagged ones whose name says they're an instrument that has a tagged track (the guitar parts nobody plays)
const rhSpare=(part,auto,used)=>!part&&!!auto&&used.has(auto);
function rhUsed(){return new Set([...S.stems.filter(s=>!s.reference).map(stemPart),...((rh.plan&&rh.plan.tracks)||[]).map(t=>t.part)].filter(Boolean))}
function rhSpares(p){const used=rhUsed();return [...S.stems.filter(s=>!s.reference&&rhSpare(stemPart(s),s.part_auto,used)&&s.part_auto===p).map(s=>s.name),
 ...((rh.plan&&rh.plan.tracks)||[]).filter(t=>rhSpare(t.part,t.auto,used)&&t.auto===p).map(t=>t.name+" (custom)")]}
const RH_KEYS=["C","Db","D","Eb","E","F","F#","G","Ab","A","Bb","B"],RH_ROOT={C:0,"B#":0,"C#":1,Db:1,D:2,"D#":3,Eb:3,E:4,Fb:4,"E#":5,F:5,"F#":6,Gb:6,G:7,"G#":8,Ab:8,A:9,"A#":10,Bb:10,B:11,Cb:11};
const rhRoot=k=>{const m=/^[A-G][b#]?/.exec(k||"");return m?RH_ROOT[m[0]]:null};
const rhSteps=(from,to)=>{const d=((rhRoot(to)-rhRoot(from))%12+12)%12;return d>6?d-12:d};      // -5 .. +6, as services move keys
const rhSigned=n=>(n>0?"+":"")+n;
const rhKeeps=part=>(S.keep_parts||[]).includes(part);      // a part Settings says never changes key
// the key choices: the 12 keys by name, or semitones when the song's key isn't known
function rhKeyChoices(){if(rhRoot(S.key)==null)return [-5,-4,-3,-2,-1,0,1,2,3,4,5,6].map(n=>[n,n?rhSigned(n):"As is"]);
 const minor=/m$/.test(S.key)?"m":"",own=rhRoot(S.key);
 return RH_KEYS.map(k=>{const n=rhSteps(S.key,k);return [n,(RH_ROOT[k]===own?S.key:k+minor)+(n?"":" (song)")]})}
const rhKeyName=n=>{const c=rhKeyChoices().find(x=>x[0]===n);return c?c[1]:rhSigned(n)};
// 32-bit float WAV, so a loud sum isn't clipped on its way to the transposer
function rhFloatWav(l,r,n,sr,k){const buf=new ArrayBuffer(44+n*8),v=new DataView(buf),str=(o,t)=>{for(let i=0;i<t.length;i++)v.setUint8(o+i,t.charCodeAt(i))};
 str(0,"RIFF");v.setUint32(4,36+n*8,true);str(8,"WAVEfmt ");v.setUint32(16,16,true);v.setUint16(20,3,true);v.setUint16(22,2,true);
 v.setUint32(24,sr,true);v.setUint32(28,sr*8,true);v.setUint16(32,8,true);v.setUint16(34,32,true);str(36,"data");v.setUint32(40,n*8,true);
 const out=new Float32Array(buf,44);for(let i=0;i<n;i++){out[2*i]=l[i]*k;out[2*i+1]=r[i]*k}
 return new Blob([buf],{type:"audio/wav"})}
// move one group of tracks by its semitones, in place
async function rhPitch(g,n){let peak=0;for(let i=0;i<n;i++){const a=Math.abs(g.l[i]),b=Math.abs(g.r[i]);if(a>peak)peak=a;if(b>peak)peak=b}
 if(!peak)return;const k=0.5/peak;      // sent well under full level (rubberband turns a clipping result down), then put back
 const fast=!!(rh&&rh.fast),ac=new AbortController(),tm=fast?setTimeout(()=>ac.abort(),120000):0;let res;
 try{res=await fetch("api/rehearsal/pitch?"+new URLSearchParams({semitones:g.steps,vocal:g.vocal?1:0,fast:fast?1:0}),{method:"POST",body:rhFloatWav(g.l,g.r,n,AC.sampleRate,k),signal:ac.signal})}
 catch(e){throw e.name==="AbortError"?new Error("changing key took more than two minutes"):e}finally{clearTimeout(tm)}
 if(!res.ok){let m="";try{m=(await res.json()).error}catch(e){}throw new Error(m||"error "+res.status)}
 const b=await AC.decodeAudioData(await res.arrayBuffer()),x=b.getChannelData(0),y=b.getChannelData(Math.min(1,b.numberOfChannels-1)),m=Math.min(n,b.length);
 g.l.fill(0);g.r.fill(0);for(let i=0;i<m;i++){g.l[i]=x[i]/k;g.r[i]=y[i]/k}}
// every tagged part and the tracks in it
function rhParts(){const by={};for(const s of S.stems)if(!s.reference&&stemPart(s))(by[stemPart(s)]=by[stemPart(s)]||[]).push(s.name);
 for(const t of (rh.plan&&rh.plan.tracks)||[])if(t.part)(by[t.part]=by[t.part]||[]).push(t.name+" (custom)");
 return (S.parts||[]).filter(p=>by[p]).map(p=>[p,by[p]])}
async function rhPost(url,body){const r=await fetch(url,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)});const j=await r.json();if(!r.ok||j.error)throw new Error(j.error||"error "+r.status);return j}
async function rhLoadPlan(){const my=rh,a=rhArr();my.plan=null;my.msg="Reading the custom tracks…";rhDraw();
 try{const p=await rhPost("api/rehearsal/plan",{sequence:a.sequence||null});if(rh!==my||rhArr().name!==a.name)return;my.plan=p;my.msg="";
  if(!p.formats[my.format]&&p.formats.m4a&&!p.formats.mp3)my.format="m4a"}catch(e){if(rh===my)my.msg=e.message}
 rhDraw()}
const RH_TITLES={rehearsal:"Rehearsal tracks",full:"Reference: full band",recording:"Reference: your recording",stems:"Stems"};
const RH_REMEMBER=["kinds","click","guide","down","format"];      // kept for next time (the Service editor's export reads them too)
function rhState(mode){let spare=true,kept={};
 try{spare=!["play","keep"].includes(localStorage.getItem("bw.rhspare"));kept=JSON.parse(localStorage.getItem("bw.rhprefs"))||{}}catch(e){}
 const st={mode,spare,steps:0,arr:null,mix:S.settings.default_mix||"",off:{},kinds:{focus:true,practice:true},click:true,guide:true,down:12,format:"mp3",busy:false,msg:"",done:null,plan:null,bar:null};
 for(const k of RH_REMEMBER)if(kept[k]!=null)st[k]=k==="kinds"?{...kept[k]}:kept[k];
 if(![6,12,18].includes(st.down))st.down=12;
 if(mode==="full"){st.click=false;st.guide=true}      // something to listen to, not to play along to
 if(mode==="stems")Object.assign(st,{click:true,guide:true,ref:true,custom:true});
 return st}
function rhRemember(){if(!rh||rh.mode!=="rehearsal")return;try{localStorage.setItem("bw.rhprefs",JSON.stringify(Object.fromEntries(RH_REMEMBER.map(k=>[k,rh[k]]))))}catch(e){}}
async function rhOpen(mode){if(LINE_T){LINE_T=null;lineOpen=null;stopSolo();solo=null;draw()}       // exports use the Reference, never the open line-up
 stop();stopSolo();solo=null;ctStop(true);apStop();
 if(ctSaveT)await ctFlush();
 rh=rhState(mode||"rehearsal");rhDraw();rhLoadPlan()}
function rhClose(){if(rh&&rh.busy&&!confirm("Stop exporting?"))return;if(rh&&rh.bar)rh.bar.stop();rh=null;const o=document.getElementById("rhover");if(o)o.remove()}
// how far the recording's own key is from the song's (0 if either is unknown)
const rhRefSteps=()=>{const k=refChoice().key;return rhRoot(k)!=null&&rhRoot(S.key)!=null?rhSteps(k,S.key):0};
// lined up by playing some of it faster or slower, which moves its pitch too
function rhRefStretched(){const spb=60/S.bpm,pm=refMap(),m=refMarks(),off=x=>Math.abs(x-1)>0.005;
 if(pm.length)return pm.some(p=>p[2]!=null&&off((p[3]-p[2])/((p[1]-p[0])*spb)));
 return m.some((x,i)=>i&&off((x[1]-m[i-1][1])/((x[0]-m[i-1][0])*spb)))}
function rhDraw(){let o=document.getElementById("rhover");if(!rh||making){if(o)o.remove();return}
 if(!o){o=$("div",{id:"rhover",class:"rhover"});document.body.append(o)}
 const dis=rh.busy?{disabled:""}:{},mode=rh.mode,band=mode!=="recording",reh=mode==="rehearsal",stm=mode==="stems";
 const chip=(on,label,set,title)=>$("button",{class:"rhchip"+(on?" on":""),"aria-pressed":on?"true":"false",title:title||"",...dis,onclick:()=>{set();rhRemember();rhDraw()}},label);
 const row=(label,...kids)=>$("div",{class:"rhrow"},$("span",{class:"lbl",text:label}),$("div",{class:"rhchips"},...kids));
 const parts=band?rhParts():[],picked=parts.filter(([p])=>!rh.off[p]),kinds=["focus","practice"].filter(k=>rh.kinds[k]);
 const extra=stm?[]:parts.map(x=>x[0]).filter(p=>rhSpares(p).length);      // instruments with untagged tracks as well
 const n=reh?picked.length*kinds.length:stm?(rh.plan?rhStemJobs(rh).length:0):1,f=rh.plan&&rh.plan.formats,ready=rh.plan&&n&&(stm||f[rh.format]);
 const a=rhArr(),mixes_=(S.settings.mixes)||[];
 const notes=[...((band&&rh.plan&&rh.plan.notes)||[])];
 if(a.bpm&&a.bpm!==S.bpm)notes.push("This arrangement has its own tempo. The export plays at the song's "+S.bpm+" BPM.");
 if(!band&&rhRefStretched())notes.push("Your recording was lined up by changing its speed in places, so its pitch moves a little there.");
 if(!band&&rhRefSteps()&&rh.plan&&!rh.plan.pitch)notes.push("Your recording is in "+refChoice().key+" and the song is in "+S.key+". Without the transposer it stays in "+refChoice().key+".");
 if(f&&!f.mp3&&!stm)notes.push("This Mac can't make MP3s yet. Install the MP3 maker in Settings > Rehearsal"+(f.m4a?", or export M4A.":"."));
 let bar=null;if(rh.busy){if(!rh.bar)rh.bar=progBar();bar=rh.bar.el}
 o.replaceChildren($("div",{class:"rhbox",role:"dialog","aria-label":RH_TITLES[mode]},
  $("div",{class:"row"},$("h3",{text:RH_TITLES[mode]}),$("span",{style:"flex:1"}),$("button",{"aria-label":"Close",onclick:rhClose},"×")),
  mode==="full"?$("div",{class:"lbl",text:"Every part together in one file, for the team to learn from."}):null,
  mode==="recording"?$("div",{class:"lbl",text:"The recording on the Tracks tab, cut to the arrangement's section order."}):null,
  stm?$("div",{class:"lbl",text:"Every track as its own file, cut to the arrangement and all starting together, at its own level."}):null,
  row("Arrangement",...rhArrs().map(x=>chip(x.name===a.name,x.label,()=>{rh.arr=x.name;rh.done=null;setTimeout(rhLoadPlan,0)}))),
  row("Key",...rhKeyChoices().map(([v,l])=>$("button",{class:"rhchip"+(rh.steps===v?" on":""),"aria-pressed":rh.steps===v?"true":"false",
    ...(rh.busy||(v&&!(rh.plan&&rh.plan.pitch))?{disabled:""}:{}),title:v?rhSigned(v)+" semitones":"No change",onclick:()=>{rh.steps=v;rh.done=null;rhDraw()}},l))),
  rh.plan&&!rh.plan.pitch?$("div",{class:"lbl warn",text:"To change key, install the transposer in Settings > Rehearsal."}):null,
  rh.steps?$("div",{class:"lbl",text:(rhRoot(S.key)==null?rhSigned(rh.steps)+" semitones":rhSigned(rh.steps)+" semitones from "+S.key)+(band?". Click, Guide and the tracks Settings > Rehearsal keeps at pitch (drums, percussion) don't move.":". The whole recording moves, drums included.")+" Changing key takes longer."}):null,
  band&&!stm&&mixes_.length?row("Levels from",...mixes_.map(m=>chip(rh.mix===m.name,m.name,()=>{rh.mix=m.name})),chip(!rh.mix,"Original",()=>{rh.mix=""})):null,
  reh?$("div",{class:"rhrow top"},$("span",{class:"lbl",text:"Parts"}),
   $("div",{class:"rhparts"},...(parts.length?parts.map(([p,names])=>$("div",{class:"rhpart"},chip(!rh.off[p],p,()=>{rh.off[p]=!rh.off[p]}),$("span",{class:"lbl"},names.join(", "),rhSpares(p).length?$("span",{class:rh.spare?"warn":"",text:" · "+(rh.spare?"muted: ":"also playing: ")+rhSpares(p).join(", ")}):""))):
    [$("span",{class:"lbl",text:"No tracks are tagged yet. Tag them on the Stem Mix or Tracks tab."})]))):null,
  band&&!stm&&mixes_.length?$("div",{class:"lbl",text:"Tagged tracks always play, even ones this mix turns off for the live player."}):null,
  extra.length?row("Untagged "+(extra.length>1?extra.slice(0,-1).join(", ")+" and "+extra[extra.length-1]:extra[0]),
   ...[[true,"Mute"],[false,"Play"]].map(([v,l])=>chip(rh.spare===v,l,()=>{rh.spare=v;try{localStorage.setItem("bw.rhspare",v?"mute":"play")}catch(e){}},
    v?"Leave these tracks out of every file":"Let these tracks play with the band"))):null,
  reh?row("Files",chip(rh.kinds.focus,"Focus",()=>{rh.kinds.focus=!rh.kinds.focus},"The part at full level, everything else turned down"),
   chip(rh.kinds.practice,"Practice",()=>{rh.kinds.practice=!rh.kinds.practice},"Everything except the part, to play along")):null,
  reh?row("Everything else",...[6,12,18].map(d=>chip(rh.down===d,"−"+d+" dB",()=>{rh.down=d}))):null,
  reh?$("div",{class:"lbl",text:"Only the focus part plays at full level. Everything else sits this far down in both files, so the volume doesn't jump between them."}):null,
  band?row("Also in",chip(rh.click,"Click",()=>{rh.click=!rh.click}),chip(rh.guide,"Guide",()=>{rh.guide=!rh.guide}),
   stm&&refChoice().file?chip(rh.ref,"Reference",()=>{rh.ref=!rh.ref},"Your recording from the Tracks tab"):"",
   stm&&rh.plan&&rh.plan.tracks.length?chip(rh.custom,"Custom tracks",()=>{rh.custom=!rh.custom}):""):null,
  stm?$("div",{class:"lbl",text:"24-bit AIFF, "+(AC||(AC=new (window.AudioContext||window.webkitAudioContext)())).sampleRate/1000+" kHz. Saved in the song's Bridgework > Stems folder."}):
  row("Format",chip(rh.format==="mp3","MP3",()=>{rh.format="mp3"}),chip(rh.format==="m4a","M4A",()=>{rh.format="m4a"})),
  ...notes.map(t=>$("div",{class:"lbl warn",text:t})),
  rh.done?$("div",{class:"rhdone"},$("div",{text:rh.done.files.length+(rh.done.files.length===1?" file":" files")+" saved in"}),$("div",{class:"lbl rhpath",text:rh.done.folder}),showBtn(rh.done.rel)):null,
  bar,
  $("div",{class:"row"},$("span",{class:"status",id:"rhstatus",text:rh.busy?"":rh.msg}),$("span",{style:"flex:1"}),
   rh.busy?$("button",{onclick:()=>{rh.stop=true}},"Stop"):
   $("button",{class:"primary",...(ready?{}:{disabled:""}),onclick:rhExport},reh||stm?(n?"Export "+n+(n===1?" file":" files"):"Export"):"Export"))))}
// add a stretch of a track into a stereo mix: from `src` seconds in it, at `dst` seconds, with linear fades
function rhAdd(acc,buf,src,dst,dur,gain,fin,fout){const sr=buf.sampleRate;if(src<0){dst-=src;dur+=src;src=0}
 let s=Math.round(src*sr),d=Math.round(dst*sr);const len=Math.min(Math.round(dur*sr),buf.length-s,acc.l.length-d);if(!(len>0)||d<0)return;
 const full=Math.round(dur*sr),a=Math.round((fin||0)*sr),z=Math.round((fout||0)*sr);
 for(let c=0;c<2;c++){const x=buf.getChannelData(Math.min(c,buf.numberOfChannels-1)),y=c?acc.r:acc.l;
  for(let i=0;i<len;i++){let g=gain;if(a&&i<a)g*=i/a;if(z&&i>full-z)g*=Math.max(0,(full-i)/z);y[d+i]+=x[s+i]*g}}
 acc.end=Math.max(acc.end,d+len)}
// 16-bit stereo WAV at the export's level `k` (see rhHeadroom)
function rhWav(l,r,n,sr,k0){const k=(k0==null?1:k0)*32767,buf=new ArrayBuffer(44+n*4),v=new DataView(buf),str=(o,t)=>{for(let i=0;i<t.length;i++)v.setUint8(o+i,t.charCodeAt(i))};
 str(0,"RIFF");v.setUint32(4,36+n*4,true);str(8,"WAVEfmt ");v.setUint32(16,16,true);v.setUint16(20,1,true);v.setUint16(22,2,true);
 v.setUint32(24,sr,true);v.setUint32(28,sr*4,true);v.setUint16(32,4,true);v.setUint16(34,16,true);str(36,"data");v.setUint32(40,n*4,true);
 const out=new Int16Array(buf,44),c=x=>Math.max(-32767,Math.min(32767,Math.round(x*k)));for(let i=0;i<n;i++){out[2*i]=c(l[i]);out[2*i+1]=c(r[i])}
 return new Blob([buf],{type:"audio/wav"})}
async function rhExport(){const my=rh,a=rhArr();
 my.busy=true;my.stop=false;my.done=null;my.msg="";my.bar=progBar();my.bar.set(0,"Getting ready");rhDraw();
 try{const got=await (my.mode==="stems"?rhStems:rhRender)(my,a,(f,t)=>my.bar.set(f,t),()=>rh===my&&!my.stop);
  if(got)my.done=got;else my.msg="Stopped."}
 catch(e){my.msg="Couldn't export: "+e.message}
 my.bar.stop();my.bar=null;my.busy=false;if(rh===my)rhDraw()}
// one version of the song summed into groups (a part, apart by how far it moves in pitch), already in key.
// `my` is the choices (also in `rh`, which the part lists read), `report(fraction, text)` the progress.
// Returns {groups, n (samples), sr, moved (whether anything changed key)}, or null if stopped.
async function rhGroups(my,a,report,alive){
 const rec=my.mode==="recording";
 if(!AC)AC=new (window.AudioContext||window.webkitAudioContext)();
 report(0,"Getting ready");
 const L=a.sequence?await rhPost("api/arrangement/layout",{sequence:a.sequence}):null;
 if(L&&L.set&&!(L.plan&&L.plan.tracks.length))throw new Error("This arrangement's Live set has no audio Bridgework can read.");
 // a.window [from, to] (beats of the arrangement, count-in included): only that stretch, from 0 (the Service
 // editor's Listen). a.split: Click and Guide in groups of their own. my.comp: semitones the pitched groups
 // move on top (Listen plays the mix faster or slower to the service's tempo, which moves its pitch the other
 // way); Click, Guide and what keeps its pitch aren't moved for it, so a tempo change alone doesn't send them
 // all through the transposer
 const W=a.window,comp=my.comp||0,spb=60/((L&&L.set&&L.set.bpm)||S.bpm),sr=AC.sampleRate,size=Math.ceil(((W?W[1]-W[0]:(L?L.beats:S.length))*spb+15)*sr),groups={};
 const st=x=>Math.round(x*1000)/1000;
 const addW=(acc,buf,s0,d0,d1,gain,fin,fout)=>{if(!W)return rhAdd(acc,buf,s0*spb,d0*spb,(d1-d0)*spb,gain,fin*spb,fout*spb);
  const c0=Math.max(d0,W[0]),c1=Math.min(d1,W[1]);if(!(c1>c0))return;
  rhAdd(acc,buf,(s0+c0-d0)*spb,(c0-W[0])*spb,(c1-c0)*spb,gain,c0>d0?0:fin*spb,c1<d1?0:fout*spb)};
 // tracks are summed by part, and apart by how far they move in pitch (and whether they're voices)
 const group=(part,steps,vocal)=>{steps=st(steps);const k=part+"|"+steps+"|"+(steps&&vocal?1:0);return groups[k]||(groups[k]={part,steps,vocal:!!(steps&&vocal),l:new Float32Array(size),r:new Float32Array(size),end:0})};
 let k=0,total=1;
 const load=async(get,label)=>{report(0.5*k/total,"Loading "+label+" · "+(++k)+" of "+total);try{return await get()}catch(e){throw new Error(label+": "+e.message)}};
 if(rec){const f="ref:"+refChoice().file,buf=await load(()=>getBuf(f),"your recording"),off=refEff();if(!alive())return null;
  let steps=((my.steps+rhRefSteps())%12+12)%12;if(steps>6)steps-=12;if(!my.plan.pitch)steps=0;
  const acc=group("rest",steps,false);
  for(const r of L?apRegions(L,""):[{s0:0,d0:0,d1:S.length}])rhAdd(acc,buf,r.s0*spb+off,r.d0*spb,(r.d1-r.d0)*spb,1,(r.fin||0)*spb,(r.fout||0)*spb)}
 else if(L&&L.set){      // a Live set's own clips, cut together as the build plays them (at the set's tempo)
  const tr=L.plan.tracks.filter(t=>t.on!==false&&!(/guide/i.test(t.name)&&!my.guide)&&!(/click/i.test(t.name)&&!my.click));total=tr.length;
  for(const t of tr){const isG=/guide/i.test(t.name),isC=/click/i.test(t.name),cue=isG||isC,part=cue?(a.split?(isG?"guide":"click"):"cues"):stemPart({name:t.name})||"rest",
    acc=group(part,cue||rhKeeps(part)?0:my.steps+comp,/vocal|soprano|alto|tenor|bgv/i.test(t.name+" "+part)),gain=cue?1:Math.pow(10,(t.db||0)/20);
   for(const f of new Set(t.clips.map(c=>c.file))){const buf=await load(async()=>soloBuf[f]||decode(f),t.name);if(!alive())return null;
    for(const c of t.clips)if(c.file===f)addW(acc,buf,c.src,c.at,c.at+c.len,gain,c.fin||0,c.fout||0)}}}
 else{const guide=guideStem(),guideFile=guide&&((L&&L.guide_file)||guide.file);
  const levels=(((S.settings.mixes)||[]).find(m=>m.name===my.mix)||{}).tracks||{};
  const used=rhUsed(),drop=(part,auto)=>my.spare&&rhSpare(part,auto,used);
  const stems=S.stems.filter(s=>!s.reference).filter(s=>{const isG=guide&&s.file===guide.file;
   return isG?my.guide:isClick(s)?my.click:!!stemPart(s)||((levels[s.name]||{}).on!==false&&!drop(stemPart(s),s.part_auto))});   // a part plays even if the live mix turns it off
  const custom=my.plan.tracks.filter(t=>!drop(t.part,t.auto)),files=new Set(custom.flatMap(t=>t.clips.map(c=>c.file)));total=stems.length+files.size;
  for(const s of stems){const isG=guide&&s.file===guide.file,cue=isG||isClick(s),file=isG?guideFile:s.file;
   const buf=await load(async()=>soloBuf[file]||decode(file),s.name);if(!alive())return null;
   const part=cue?(a.split?(isG?"guide":"click"):"cues"):stemPart(s)||"rest",acc=group(part,cue||s.unpitched||rhKeeps(part)?0:my.steps+comp,s.vocal||/vocal|soprano|alto|tenor/i.test(part)),lv=levels[s.name]||{},gain=cue||lv.on===false?1:Math.pow(10,(lv.db||0)/20);
   if(!L)addW(acc,buf,0,0,buf.duration/spb,gain,0,0);
   else for(const r of apRegions(L,isG?"guide":isClick(s)?"click":s.vocal?"vocal":""))addW(acc,buf,r.s0,r.d0,r.d1,gain,r.fin||0,r.fout||0)}
  for(const f of files){const k=f.startsWith("ref:")?f:"custom:"+f,buf=await load(async()=>soloBuf[k]||decode(k),"a custom take");if(!alive())return null;
   for(const t of custom)for(const c of t.clips)if(c.file===f)addW(group(t.part||"rest",t.unpitched||rhKeeps(t.part)?t.steps:my.steps+t.steps+comp,t.vocal),buf,c.src,c.at,c.at+c.len,1,c.fin||0,c.fout||0)}}
 const n=Math.max(0,...Object.values(groups).map(g=>g.end));if(!n)throw new Error("There's no audio to mix.");
 const move=Object.values(groups).filter(g=>g.steps&&g.end);
 if(my.fast){let done=0;report(0.5,"Changing key · "+move.length+" part"+(move.length===1?"":"s"));      // Listen: a few at once
  const next=async()=>{while(move.length){const g=move.shift();await rhPitch(g,n);done++;report(0.5+0.45*done/(done+move.length),"Changing key · "+done+" done")}};
  await Promise.all([next(),next(),next()]);if(!alive())return null}
 else for(const [j,g] of move.entries()){report(0.5+0.25*j/move.length,"Changing key · "+(j+1)+" of "+move.length);await rhPitch(g,n);if(!alive())return null}
 return {groups:Object.values(groups),n,sr,moved:move.length>0}}
// A part's file: the part itself at full level (focus) or left out (practice), and everything else, Click and
// Guide included, `down` dB below in both. Full band and the recording (no part) play as they are.
function rhSum(got,l,r,part,kind,down){l.fill(0);r.fill(0);const rest=Math.pow(10,-down/20);
 for(const g of got.groups){const gain=!part?1:g.part===part?(kind==="focus"?1:0):rest;
  if(gain)for(let x=0;x<got.n;x++){l[x]+=g.l[x]*gain;r[x]+=g.r[x]*gain}}}
// one turn-down for every file of an export if any of them would clip, so they stay level with each other
async function rhHeadroom(got,l,r,mixes,down,alive){let peak=0;
 for(const [p,kind] of mixes){rhSum(got,l,r,p,kind,down);for(let i=0;i<got.n;i++){const a=Math.abs(l[i]),b=Math.abs(r[i]);if(a>peak)peak=a;if(b>peak)peak=b}
  await new Promise(done=>setTimeout(done,0));if(!alive())break}
 return peak>0.97?0.97/peak:1}
// mix and save one version of the song. Returns {files, folder, rel}, or null if stopped.
async function rhRender(my,a,report,alive){
 const reh=my.mode==="rehearsal";
 const parts=reh?rhParts().map(x=>x[0]).filter(p=>!my.off[p]):[""],kinds=reh?["focus","practice"].filter(k=>my.kinds[k]):[my.mode];
 const got=await rhGroups(my,a,report,alive);if(!got)return null;
 const n=got.n,from=got.moved?0.75:0.5,l=new Float32Array(n),r=new Float32Array(n),saved=[];let folder="",rel="",i=0;
 const mixes=[];for(const p of parts)for(const kind of kinds)mixes.push([p,kind]);
 report(from,"Setting the level");
 const k=await rhHeadroom(got,l,r,mixes,my.down,alive);if(!alive())return null;
 for(const [p,kind] of mixes){report(from+(1-from)*i/mixes.length,"Making "+(reh?p+" "+kind+" · "+(i+1)+" of "+mixes.length:"the file"));i++;
  await new Promise(done=>setTimeout(done,20));if(!alive())return null;
  rhSum(got,l,r,p,kind,my.down);
  const q=new URLSearchParams({arr:a.label+(my.steps?" in "+rhKeyName(my.steps):""),part:p,kind,format:my.format});
  const res=await fetch("api/rehearsal/save?"+q,{method:"POST",body:rhWav(l,r,n,got.sr,k)});const j=await res.json();
  if(!res.ok)throw new Error(j.error||"error "+res.status);saved.push(j.file);folder=j.folder;rel=j.rel;if(!alive())return null}
 report(1,"Done");
 return {files:saved,folder,rel}}
// Export > Stems: what goes in, one file each. Names are made unique (a second "Guide" is "Guide 2").
function rhStemJobs(my){const guide=guideStem(),jobs=[],seen={};
 const add=(name,j)=>{let x=name,i=1;while(seen[x.toLowerCase()])x=name+" "+(++i);seen[x.toLowerCase()]=1;jobs.push({...j,name:x})};
 for(const s of S.stems.filter(s=>!s.reference)){const isG=guide&&s.file===guide.file;if(isG?!my.guide:isClick(s)&&!my.click)continue;add(s.name,{s})}
 if(my.custom&&my.plan)for(const t of my.plan.tracks)if(t.clips.length)add(t.name,{t});
 if(my.ref&&refChoice().file)add("Reference",{ref:true});
 return jobs}
// 24-bit AIFF; `r` null for a mono file
function rhAiff(l,r,n,sr){const ch=r?2:1,bytes=n*ch*3,buf=new ArrayBuffer(54+bytes),v=new DataView(buf),u=new Uint8Array(buf),str=(o,t)=>{for(let i=0;i<t.length;i++)u[o+i]=t.charCodeAt(i)};
 str(0,"FORM");v.setUint32(4,46+bytes);str(8,"AIFF");str(12,"COMM");v.setUint32(16,18);v.setUint16(20,ch);v.setUint32(22,n);v.setUint16(26,24);
 const e=Math.floor(Math.log2(sr));v.setUint16(28,16383+e);v.setUint32(30,Math.round(sr*Math.pow(2,31-e))>>>0);v.setUint32(34,0);      // the rate as an 80-bit float
 str(38,"SSND");v.setUint32(42,8+bytes);v.setUint32(46,0);v.setUint32(50,0);
 let o=54;for(let i=0;i<n;i++)for(let c=0;c<ch;c++){let x=Math.round((c?r[i]:l[i])*8388607);if(x>8388607)x=8388607;else if(x<-8388608)x=-8388608;
  u[o++]=(x>>16)&255;u[o++]=(x>>8)&255;u[o++]=x&255}
 return new Blob([buf],{type:"audio/aiff"})}
// Export > Stems: every track on its own, cut to the arrangement (as the rehearsal mixes are) and in the key
// chosen, each saved as soon as it's made. Returns {files, folder, rel}, or null if stopped.
async function rhStems(my,a,report,alive){
 if(!AC)AC=new (window.AudioContext||window.webkitAudioContext)();
 report(0,"Getting ready");
 const L=a.sequence?await rhPost("api/arrangement/layout",{sequence:a.sequence}):null;
 if(L&&L.set)throw new Error("This arrangement plays a Live set's own clips, which can't be exported here yet.");
 const spb=60/S.bpm,sr=AC.sampleRate,size=Math.ceil(((L?L.beats:S.length)*spb+15)*sr),guide=guideStem();
 const jobs=rhStemJobs(my),arr=a.label+(my.steps?" in "+rhKeyName(my.steps):""),saved=[];let folder="",rel="";
 if(!jobs.length)throw new Error("There are no tracks to export.");
 for(const [i,j] of jobs.entries()){const step=(f,t)=>report((i+f)/jobs.length,t+" · "+(i+1)+" of "+jobs.length);
  step(0,"Loading "+j.name);
  const g={l:new Float32Array(size),r:new Float32Array(size),end:0,steps:0,vocal:false};let mono=true;
  const get=async f=>{let b;try{b=f.startsWith("ref:")?await getBuf(f):soloBuf[f]||await decode(f)}catch(e){throw new Error(j.name+": "+e.message)}if(b.numberOfChannels>1)mono=false;return b};
  if(j.ref){const buf=await get("ref:"+refChoice().file),off=refEff();
   let st=((my.steps+rhRefSteps())%12+12)%12;if(st>6)st-=12;g.steps=my.plan.pitch?st:0;
   for(const r of L?apRegions(L,""):[{s0:0,d0:0,d1:S.length}])rhAdd(g,buf,r.s0*spb+off,r.d0*spb,(r.d1-r.d0)*spb,1,(r.fin||0)*spb,(r.fout||0)*spb)}
  else if(j.t){const t=j.t;g.steps=t.unpitched||rhKeeps(t.part)?t.steps:my.steps+t.steps;g.vocal=!!(g.steps&&t.vocal);
   for(const c of t.clips){const buf=await get(c.file.startsWith("ref:")?c.file:"custom:"+c.file);if(!alive())return null;rhAdd(g,buf,c.src*spb,c.at*spb,c.len*spb,1,c.fin*spb,c.fout*spb)}}
  else{const s=j.s,isG=guide&&s.file===guide.file,cue=isG||isClick(s),file=isG?((L&&L.guide_file)||guide.file):s.file,part=stemPart(s);
   const buf=await get(file);
   g.steps=cue||s.unpitched||rhKeeps(part)?0:my.steps;g.vocal=!!(g.steps&&(s.vocal||/vocal|soprano|alto|tenor/i.test(part||"")));
   if(!L)rhAdd(g,buf,0,0,buf.duration,1);
   else for(const r of apRegions(L,isG?"guide":isClick(s)?"click":s.vocal?"vocal":""))rhAdd(g,buf,r.s0*spb,r.d0*spb,(r.d1-r.d0)*spb,1,(r.fin||0)*spb,(r.fout||0)*spb)}
  if(!alive())return null;
  if(!g.end)continue;      // nothing of it plays in this arrangement
  if(g.steps){step(0.4,"Changing key of "+j.name);await rhPitch(g,g.end);if(!alive())return null}
  step(0.8,"Saving "+j.name);
  const res=await fetch("api/stems/save?"+new URLSearchParams({arr,name:j.name}),{method:"POST",body:rhAiff(g.l,mono?null:g.r,g.end,sr)});
  const k=await res.json();if(!res.ok)throw new Error(k.error||"error "+res.status);
  saved.push(k.file);folder=k.folder;rel=k.rel;if(!alive())return null}
 report(1,"Done");
 return {files:saved,folder,rel}}
// The Service editor's whole-set export loads this page unseen (?render=1) and asks it for one song, mixed
// its way: the service's arrangement, key and mix. Nothing is drawn, saved or locked.
let rhReady=null;
window.bwRender=async(o,report,alive)=>{await rhReady;
 rh=rhState("rehearsal");Object.assign(rh,{click:o.click,guide:o.guide,spare:o.spare,steps:o.steps,comp:o.comp||0,fast:!!o.fast});
 if(o.mix!=null)rh.mix=o.mix;
 rh.plan=await rhPost("api/rehearsal/plan",{sequence:o.sequence});
 if((o.steps||o.comp)&&!rh.plan.pitch)throw new Error("it needs to change key. Install the transposer in Settings > Rehearsal.");
 const got=await rhGroups(rh,{sequence:o.sequence,window:o.window,split:o.split},report,alive);
 if(got&&o.cueEnd!=null)for(const g of got.groups)if(g.part==="cues"){const at=Math.max(0,Math.round(o.cueEnd*got.sr));if(at<g.l.length){g.l.fill(0,at);g.r.fill(0,at)}}
 return got&&Object.assign(got,{notes:rh.plan.notes,headroom:rhHeadroom,sum:rhSum,wav:rhWav})};
// ---- a song without tracks: its tempo, key and sections; Bridgework writes its click and guide ----
const KEYS_ALL=["C","Db","D","Eb","E","F","F#","G","Ab","A","Bb","B","Cm","C#m","Dm","Ebm","Em","Fm","F#m","Gm","G#m","Am","Bbm","Bm"];
let madeMsg="",madeBusy=false,madeAdd=null;
// A song without tracks: its sections are edited on the first arrangement. Each change is saved
// and its Click and Guide made again straight away.
let madeTimer=null,madeSeq=0;
// The song's sections and timings as the page shows them, worked out from S.made (no wait for the server)
// a song without tracks' meter as written (6/8) and its sections' lengths in quarter notes (6/8: 3 a bar)
const madeQ=E=>4/(E.denominator||4),madeBar=E=>(E.numerator||4)*madeQ(E);
const madeSecLen=(E,x)=>((x.bars-1)*(E.numerator||4)+(x.beats||E.numerator||4))*madeQ(E);
function madeDerive(){const E=S.made;if(!E)return;const n=madeBar(E);let at=(E.count_in||0)*n;
 S.sections=E.sections.map((x,i)=>{const b=madeSecLen(E,x),s={index:i,name:x.name,bar:at/n+1,bars:b/n,start:at,end:at+b};at+=b;return s});
 S.length=Math.max(at,S.ref_end||0);S.bpm=E.bpm*madeQ(E);S.numerator=n;S.key=E.key;S.meter=(E.numerator||4)+"/"+(E.denominator||4)}
// what the click can count in a meter (units that divide its bar), as Bridgework makes it
const CLICK_UNITS=[["eighth",0.5,"1/8"],["quarter",1,"1/4"],["dotted",1.5,"Dotted 1/4"],["half",2,"1/2"]];
function clickUnits(E){const bar=madeBar(E);return CLICK_UNITS.filter(([u,q])=>Math.abs(bar/q-Math.round(bar/q))<1e-9&&bar/q>=1&&!((E.denominator||4)===4&&u==="dotted"))}
function madeApply(fn,sel){const E=JSON.parse(JSON.stringify(S.made));fn(E);
 if(JSON.stringify(E)===JSON.stringify(S.made))return Promise.resolve();
 apStop(true);if(soloPlay||soloLoad)heardOld=true;   // the song's own playback carries on: only space (or Stop) stops it
 S.made=E;madeDerive();madeSeq++;madeMsg="Saving…";arrLayoutKey="";arrLayout=null;if(sel)setSel(sel);refPush();draw();
 madeSaving=true;clearTimeout(madeTimer);return new Promise(res=>{madeTimer=setTimeout(()=>madeSave().then(res),450)})}
async function madeSave(){const seq=madeSeq;
 try{const r=await fetch("api/made",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({song:S.made})});
  const j=await r.json();if(!r.ok)throw new Error(j.error||("HTTP "+r.status));
  for(const k in soloBuf)if(/Click|Guide/i.test(k))delete soloBuf[k];for(const k in bufP)if(/Click|Guide/i.test(k))delete bufP[k];peaksCache={};
  if(seq!==madeSeq)return;                         // more edits came in: their save brings the song back
  const keep=S.made,mine=settingsDirty?{settings:S.settings,file_tracks:S.file_tracks}:null;
  S=j.song;if(mine)Object.assign(S,mine);if(JSON.stringify(S.made)!==JSON.stringify(keep))madeDerive();
  if(!refBusy&&refHist.length&&refPos>=0)refHist[refPos]=refSnapStr();      // the latest step is the song as saved, so undo goes back one real step
  arrLayoutKey="";arrLayout=null;madeMsg=j.notes&&j.notes.length?j.notes.join(" "):"Saved. Click and Guide made.";tellApp()}
 catch(e){madeMsg="Couldn't save: "+e.message}
 if(seq===madeSeq){madeSaving=false;draw()}}
// Linked sections: those with the same name change together (length, last bar, click; never a rename, which is
// how one becomes its own section, nor fades,
// which are an arrangement's: they belong to the one part they're set on),
// unless one is set to go on its own ("linked": false).
const secKey=x=>String((x&&x.name)||"").trim().toLowerCase();
function peersOf(E,i){const x=E.sections[i];if(!x||x.linked===false)return [i];
 return E.sections.map((_,j)=>j).filter(j=>j===i||(E.sections[j].linked!==false&&secKey(E.sections[j])===secKey(x)))}
function madeEdit(i,fn,sel){return madeApply(E=>{for(const j of peersOf(E,i))fn(E.sections[j],j)},sel)}
function sameName(E,i){return E.sections.filter((y,j)=>j!==i&&secKey(y)===secKey(E.sections[i])).length}
function unlinkSec(i){madeApply(E=>{E.sections[i].linked=false})}
function linkSec(i){madeApply(E=>{const x=E.sections[i];delete x.linked;
 const g=E.sections.find((y,j)=>j!==i&&y.linked!==false&&secKey(y)===secKey(x));
 if(g){x.bars=g.bars;for(const k of ["beats","click"]){if(k in g)x[k]=g[k];else delete x[k]}}})}
const clickDefault=name=>!/^\s*(ending|end|outro)\b/i.test(name||"");
const clickOn=x=>("click" in x)?!!x.click:clickDefault(x.name);
// drag a song's sections to reorder them (the selected ones, or the one being dragged)
function madeMoveSel(at){const l=selList();if(!l.length)return;const to=at-l.filter(i=>i<at).length;
 madeApply(E=>{const items=l.map(i=>E.sections[i]);for(let k=l.length-1;k>=0;k--)E.sections.splice(l[k],1);E.sections.splice(to,0,...items)},l.map((_,k)=>to+k))}
const secCopy=x=>{const c={...x};delete c.id;return c};      // a copy gets its own id (made.clean)
function madeDel(i){if(S.made.sections.length<2)return;setSel([]);madeApply(E=>{E.sections.splice(i,1)},[])}
// per-section fades of a song without tracks (they act on the reference and custom tracks, never the Click or Guide)
function madeFades(x,idx,dis){return [["Fade in","fadein",[[1,"1 bar"],[2,"2 bars"],["all","Whole"],["pre","Pre-fade","Start a bar early with what was recorded before this section, fading in, so it's full on the downbeat"]],
      "Fade the reference and custom tracks in at the start of this section (Click and Guide never fade). Click a lit choice again to remove it."],
     ["Fade out","fade",[[1,"1 bar"],[2,"2 bars"],["all","Whole"]],
      "Fade the reference and custom tracks out at the end of this section (Click and Guide never fade). A faded last section ends silent. Click a lit choice again to remove it."]]
     .map(([label,key,opts,tip])=>$("span",{class:"lbl fadeset",title:tip},label+" ",...opts.map(([v,t,tt])=>{const f=x[key]||null;
       return $("button",{class:f===v?"on":"","aria-pressed":f===v?"true":"false",title:tt||"",...dis,onclick:()=>madeApply(F=>{if(f===v)delete F.sections[idx][key];else F.sections[idx][key]=v},[idx])},t)})))}
function madeTools(l){const E=S.made,one=l.length===1?l[0]:null,x=one!=null?E.sections[one]:null,dis=madeBusy?{disabled:""}:{};
 const num=(lbl,v,min,max,f,w)=>$("label",{class:"lbl",style:"white-space:nowrap"},lbl+" ",$("input",{class:"txt mbars",style:"width:64px",type:"number",min:String(min),max:String(max),step:lbl==="BPM"?"0.5":"1",value:String(v),...dis,
  onchange:e=>{const n=+e.target.value;if(!(n>=min&&n<=max)){e.target.value=String(v);return}f(n)}}),w||"");
 const song=$("div",{class:"arrtools"},$("b",{text:"Bridgework song"}),
  $("span",{class:"lbl",text:"Its key, tempo, meter and count-in are on the Song tab."}),$("button",{onclick:()=>goTab("song")},"Song tab →"),
  $("span",{style:"flex:1"}),madeMsg?$("span",{class:"lbl",text:madeMsg}):null);
 let tools;
 if(madeAdd){const nm=$("input",{class:"txt",style:"width:130px",value:madeAdd.name,placeholder:"e.g. Chorus","aria-label":"New section name",oninput:e=>{madeAdd.name=e.target.value}});
  const bars=$("input",{class:"txt mbars",style:"width:64px",type:"number",min:"1",max:"128",value:String(madeAdd.bars),"aria-label":"Bars in the new section",oninput:e=>{madeAdd.bars=+e.target.value}});
  const go=()=>{const n=(madeAdd.name||"").trim(),b=Math.round(madeAdd.bars);if(!n){nm.focus();return}if(!(b>=1&&b<=128)){bars.focus();return}
   const at=one!=null?one+1:E.sections.length;madeAdd=null;madeApply(F=>{F.sections.splice(at,0,{name:n,bars:b})},[at])};
  [nm,bars].forEach(i=>i.onkeydown=e=>{if(e.key==="Enter"){e.preventDefault();go()}else if(e.key==="Escape"){madeAdd=null;draw()}});
  tools=$("div",{class:"arrtools"},$("b",{text:"New section"+(one!=null?" after "+x.name:"")}),$("label",{class:"lbl"},"Name ",nm),$("label",{class:"lbl"},"Bars ",bars),
   $("button",{class:"primary",...dis,onclick:go},"Add"),$("button",{onclick:()=>{madeAdd=null;draw()}},"Cancel"));
  setTimeout(()=>nm.focus(),0)}
 else{const add=$("button",{...dis,title:"Add a section"+(one!=null?" after the selected one":" at the end"),onclick:()=>{madeAdd={name:"",bars:8};draw()}},"+ Add section");
  // the add bar stays put; a selected section gets its own bar under it
  tools=[$("div",{class:"arrtools"},add,$("span",{class:"lbl",text:one==null?"Click a section to change its name or bars, move it or copy it. Drag sections to reorder them.":"New sections go in after "+x.name+"."})),
   one==null?null:$("div",{class:"arrtools"},$("b",{text:x.name}),
    $("label",{class:"lbl"},"Name ",$("input",{class:"txt",style:"width:130px",value:x.name,...dis,"aria-label":"Section name",onchange:e=>{const v=e.target.value.trim();if(!v){e.target.value=x.name;return}madeEdit(one,s=>{s.name=v},[one])}})),
    num("Bars",x.bars,1,128,n=>madeEdit(one,s=>{s.bars=Math.round(n)},[one])),
    ...madeFades(x,one,dis),
    $("button",{title:"Move earlier",...dis,...(one?{}:{disabled:""}),onclick:()=>madeApply(F=>{F.sections.splice(one-1,0,F.sections.splice(one,1)[0])},[one-1])},"←"),
    $("button",{title:"Move later",...dis,...(one<E.sections.length-1?{}:{disabled:""}),onclick:()=>madeApply(F=>{F.sections.splice(one+1,0,F.sections.splice(one,1)[0])},[one+1])},"→"),
    $("button",{title:"Copy it in after itself",...dis,onclick:()=>madeApply(F=>{F.sections.splice(one+1,0,secCopy(F.sections[one]))},[one+1])},"Copy"),
    $("span",{class:"arrright"},$("button",{class:"del",...dis,...(E.sections.length>1?{}:{disabled:""}),onclick:()=>madeDel(one)},"Delete")))]}
 return $("div",{},song,...(Array.isArray(tools)?tools:[tools]))}
function updateSoloButtons(){document.querySelectorAll("button.solo").forEach(b=>{const me=b.dataset.f===solo,on=soloPlay&&me,ld=soloLoad&&me;b.classList.toggle("on",!!on);b.classList.toggle("loading",!!ld);b.textContent=ld?"…":on?"❚❚":"▶";b.title=ld?"Loading… click to cancel":on?"Stop":"Play"});
 document.querySelectorAll("button.solo-ref").forEach(b=>{const me=solo==="ref"&&soloSec==null,on=soloPlay&&me,ld=soloLoad&&me;b.classList.toggle("on",!!on);b.classList.toggle("loading",!!ld);b.textContent=ld?"… Loading":on?"❚❚ Stop":(b.dataset.idle||"▶ Play")});
 document.querySelectorAll("button.secplay").forEach(b=>{const me=solo==="ref"&&soloSec===+b.dataset.i,on=soloPlay&&me,ld=soloLoad&&me;b.classList.toggle("on",!!on);b.classList.toggle("loading",!!ld);b.textContent=ld?"…":on?"❚❚":"▶";b.title=ld?"Loading… click to cancel":on?"Stop":"Hear this section"});
 document.querySelectorAll(".rrow[data-f]").forEach(r=>r.classList.toggle("soloed",r.dataset.f===solo))}
function seek(beats){if(ctRec)return;const n=S.numerator||4;beats=Math.round(beats/n)*n;     // land on a downbeat
 if(ctPlay){ctStart(beats);scrubBeats=beats;return}
 if(soloPlay){const args=soloArgs();stopSolo();scrubBeats=beats;ctPos=beats;playStems(...args)}else{scrubBeats=beats;ctPos=beats;stemTick()}}
function soloArgs(){const rc=refChoice(),g=guideStem();if(solo==="ref"){const real=S.stems.filter(x=>!x.reference),
  base=refMix==="all"?real.map(x=>x.file):[...(g?[g.file]:[]),...(refMix==="click"?real.filter(x=>/click/i.test(x.name)).map(x=>x.file):[])];
  return rc.file?[["ref:"+rc.file,...base],[refEff(),...base.map(()=>0)]]:[base,base.map(()=>0)]}
 if(solo==="refonly")return [["ref:"+rc.file],[refEff()]];return [[solo],[0]]}
// ---- Arrangements: section orders kept with the song, built like Planning Center's ----
// A block is a section name, or {name, audio, lyrics}: audio = a song section chosen by hand, lyrics = a section index,
// -1 for none, missing = the lyrics that go with the audio.
let arrs=null, arrSel=0, arrDirty=false, arrLayout=null, arrLayoutKey="", pcSeqs=null, pcSeqMsg="", bsel=new Set(), banchor=null, arrBuild=null, dragData=null;
let ap=null, apP=0, apBusy=false, apSel=0;
const bn=x=>typeof x==="string"?x:x.name;
const asObj=x=>typeof x==="string"?{name:x}:{...x};
function tidyBlock(o){const r={name:o.name};if(o.audio!=null)r.audio=o.audio;if(o.lyrics!=null)r.lyrics=o.lyrics;if(o.audio!=null&&o.guide)r.guide=true;if(o.bars)r.bars=o.bars;if(o.fade)r.fade=o.fade;if(o.fadein)r.fadein=o.fadein;if(o.bleed)r.bleed=o.bleed;if(o.cue!=null)r.cue=o.cue;if(o.alt!=null)r.alt=o.alt;return Object.keys(r).length>1?r:r.name}
const selList=()=>[...bsel].sort((x,y)=>x-y);
function setSel(list){bsel=new Set(list);banchor=list.length?list[list.length-1]:null}
// the first arrangement is always the song as imported: named after its MultiTracks folder, in order, read only
function defaultArr(){// a song without tracks carries its sections' fades, so the ramps show on the strip
 const ms=S.made?S.made.sections:null;
 return {name:S.folder,sequence:S.sections.map((s,i)=>{const m=ms&&ms[i];return m&&(m.fade||m.fadein)?tidyBlock({name:s.name,fade:m.fade,fadein:m.fadein}):s.name}),locked:true,default:true}}
function arrInit(){if(!arrs){arrs=JSON.parse(JSON.stringify((S.settings&&S.settings.arrangements)||[]));arrHist=[arrSnap()];arrPos=0}if(arrSel>arrs.length)arrSel=arrs.length}
function allArrs(){return [defaultArr(),...(arrs||[])]}      // arrs is loaded when the Arrangements tab opens; a custom song's sections can be edited before that
function curArr(){return allArrs()[arrSel]||null}
function isRO(a){return !!(a&&(a.locked||a.default))}
// shown as "Song Name [Arrangement]"; the song as downloaded is [Complete Multitracks]
function arrLabel(a){return S.title+" ["+(a.default?(S.made?"Custom Song":S.set_names&&S.set_names.base?(S.set_names.base.name||"Live projects"):"Complete Multitracks"):a.name)+"]"}
let arrHist=[],arrPos=-1;
const arrSnap=()=>JSON.stringify({arrs,arrSel});
function arrPush(){if(arrHist[arrPos]===arrSnap())return;arrHist=arrHist.slice(0,arrPos+1);arrHist.push(arrSnap());if(arrHist.length>200)arrHist.shift();arrPos=arrHist.length-1}
function markArr(){arrDirty=true;arrPush();const st=document.getElementById("status");if(st)st.textContent="Unsaved changes";draw()}
function arrGo(d){if(arrPos+d<0||arrPos+d>=arrHist.length)return;arrPos+=d;const x=JSON.parse(arrHist[arrPos]);arrs=x.arrs;arrSel=Math.min(x.arrSel,arrs.length);setSel([]);arrBuild=null;arrDirty=true;draw()}
const arrUndo=()=>arrGo(-1),arrRedo=()=>arrGo(1);
function uniqueName(base){const have=new Set(allArrs().map(a=>a.name.toLowerCase()));base=base.slice(0,52);if(!have.has(base.toLowerCase()))return base;let n=2;while(have.has((base+" "+n).toLowerCase()))n++;return base+" "+n}
function addArr(a){arrs.push(a);arrSel=arrs.length;setSel([]);arrBuild=null;markArr()}
// the song's sections, each name once (an arrangement picks the copies with the fewest cuts)
function arrPalette(){const seen=new Set();return S.sections.filter(s=>s.name).map(s=>{const first=!seen.has(s.name);seen.add(s.name);return {name:s.name,bars:s.bars,index:s.index,bar:s.bar,first}})}
function arrBlocks(){const a=curArr();return a&&arrLayout&&arrLayout.blocks&&arrLayoutKey===JSON.stringify(a.sequence)?arrLayout:null}
function arrBody(){const L=arrBlocks();return L?L.blocks.filter(b=>!b.count_in):[]}
async function arrRelayout(){const a=curArr();const key=a?JSON.stringify(a.sequence):"";if(key===arrLayoutKey)return;arrLayoutKey=key;
 // playing: keep going through an edit (same arrangement), picking up again at the same time in the new layout
 const keep=ap&&apSel===arrSel&&a&&a.sequence.length?apTime():null;if(keep===null)apStop(true);
 if(!a||!a.sequence.length){arrLayout=null;return}
 const r=await fetch("api/arrangement/layout",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({sequence:a.sequence})});
 const j=await r.json();if(key!==arrLayoutKey)return;arrLayout=r.ok?j:{error:j.error,blocks:[]};
 const g=guideStem();if(g&&j.guide_file&&j.guide_file!==g.file){delete bufP[g.file];delete soloBuf[g.file];g.file=j.guide_file}   // cues added from the cue folder
 if(keep!==null){apStop();if(arrLayout.beats){apP=Math.min(keep,Math.max(0,arrLayout.beats-(S.numerator||4)));apPlay()}else apP=0}
 if(tab==="arrange")draw()}
// Arrangements › Add Ableton set: the Mac's file window picks a set; Bridgework says what it plays, then copies it
// (and the audio from its own project) into the song's Sets folder. It plays as cut, as a new arrangement, or as
// another key of the arrangement whose sections it shares. The picked set isn't moved or changed.
async function addAbleton(){
 if(arrDirty&&!(await saveArrs()))return;
 const post=async(u,b)=>{const r=await fetch(u,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(b||{})});const j=await r.json();if(!r.ok)throw new Error(j.error||("HTTP "+r.status));return j};
 let c;try{const p=await post("api/sets/pick");if(p.unsupported){alert("Picking a file needs the Mac app.");return}if(p.cancelled||!p.path)return;c=await post("api/sets/check",{path:p.path})}
 catch(e){alert(e.message);return}
 const mb=c.bytes/1048576,close=()=>sc.remove();
 const nm=$("input",{class:"txt",style:"width:100%",value:c.arrangement,"aria-label":"Arrangement name"}),msg=$("div",{class:"notice",style:"display:none"});
 const go=$("button",{class:"primary",...(c.problem?{disabled:""}:{}),onclick:async()=>{go.disabled=true;go.textContent="Copying…";msg.style.display="none";
   try{const j=await post("api/sets/add",{path:c.path,name:nm.value});close();S=j.song;arrs=null;arrInit();
    const k=arrs.findIndex(a=>a.name===j.arrangement);if(k>=0)arrSel=k+1;draw();
    alert(j.joined?(j.arrangement?"Added as another key of “"+j.arrangement+"”: its sections are the same.":"Added as another key of the song itself: its sections are the same."):"Added the arrangement “"+j.arrangement+"”. It plays the set as it was cut.")}
   catch(e){msg.textContent=e.message;msg.style.display="";go.disabled=false;go.textContent="Add to this song"}}},"Add to this song");
 const box=$("div",{class:"card",style:"width:500px;max-width:92vw;padding:18px;display:flex;flex-direction:column;gap:12px"},
  $("h3",{style:"margin:0",text:"Add Ableton set"}),
  $("div",{},$("div",{style:"font-family:monospace;word-break:break-all",text:c.name}),$("div",{class:"lbl",text:c.files+" audio file"+(c.files===1?"":"s")+" · "+(mb>=1024?(mb/1024).toFixed(1)+" GB":Math.max(1,Math.round(mb))+" MB")})),
  c.problem?$("div",{class:"notice",text:c.problem}):$("label",{class:"lbl"},"Arrangement name",nm),
  c.warning&&!c.problem?$("div",{class:"notice",text:c.warning}):"",
  $("div",{class:"lbl",text:"It's copied into this song's Sets folder and plays as it was cut. If its sections match an arrangement it already has, it becomes another key of that one. The set you picked isn't moved or changed."}),
  msg,$("div",{style:"display:flex;gap:8px;justify-content:flex-end"},$("button",{onclick:close},"Cancel"),go));
 const sc=$("div",{style:"position:fixed;inset:0;background:rgba(0,0,0,.55);display:flex;align-items:center;justify-content:center;z-index:50",onclick:e=>{if(e.target===sc)close()}},box);
 document.body.append(sc);if(!c.problem){nm.focus();nm.select()}}
async function saveArrs(){const r=await fetch("api/arrangements",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({arrangements:arrs})});
 const j=await r.json();const st=document.getElementById("status");
 if(!r.ok){if(st)st.textContent="Not saved: "+j.error;return false}
 S.settings.arrangements=j.arrangements;arrs=JSON.parse(JSON.stringify(j.arrangements));arrDirty=false;if(st)st.textContent="Saved";return true}
async function loadPcSeqs(){pcSeqs=[];pcSeqMsg="Looking in Planning Center…";draw();
 const r=await fetch("api/pc/sequences");const j=await r.json();if(!r.ok){pcSeqMsg=j.error;draw();return}
 pcSeqs=j;pcSeqMsg=j.length?"":"No arrangements with a sequence for this song in Planning Center.";draw()}
async function buildArr(){const a=curArr();if(!a||!a.sequence.length)return;if(arrDirty&&!(await saveArrs()))return;
 arrBuild={msg:"Building "+arrLabel(a)+"…"};draw();
 try{const r=await fetch("api/arrangement/build",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(a.default?{default:true}:a)});const j=await r.json();
  arrBuild=r.ok?{msg:j.message,log:j.log,ok:true}:{msg:j.error,ok:false}}catch(e){arrBuild={msg:"Build failed: "+e.message,ok:false}}
 S=await (await fetch("api/song")).json();draw();tellApp()}
// ---- editing the selected blocks ----
// a section picked from the palette: the first of its name is placed automatically (fewest cuts); a later copy of the same name is that very copy
function seqInsert(at,p){const a=curArr();if(isRO(a))return;a.sequence.splice(at,0,p.first?p.name:{name:p.name,audio:p.index});setSel([at]);markArr()}
function seqRemoveSel(){const a=curArr();if(isRO(a)||!bsel.size)return;const l=selList();a.sequence=a.sequence.filter((_,i)=>!bsel.has(i));
 setSel(a.sequence.length?[Math.min(l[0],a.sequence.length-1)]:[]);markArr()}
function seqMoveSel(at,copy,mod){const a=curArr();if(isRO(a)||!bsel.size)return;const l=selList();
 const items=l.map(i=>{const x=JSON.parse(JSON.stringify(a.sequence[i]));return mod?mod(x,i):x});let to=at;
 if(copy)a.sequence.splice(to,0,...items);
 else{to=at-l.filter(i=>i<at).length;for(let k=l.length-1;k>=0;k--)a.sequence.splice(l[k],1);a.sequence.splice(to,0,...items)}
 setSel(items.map((_,k)=>to+k));markArr()}
function seqNudge(dir){const l=selList();if(!l.length)return;const at=dir<0?l[0]-1:l[l.length-1]+2;if(at>=0&&at<=curArr().sequence.length)seqMoveSel(at,false)}
function srcOf(i){const b=arrBody()[i];return b?b.index:null}
function copyNoLyrics(){const l=selList();if(!l.length)return;seqMoveSel(l[l.length-1]+1,true,(x,i)=>{const o=asObj(x);if(o.audio==null&&srcOf(i)!=null)o.audio=srcOf(i);o.lyrics=-1;return tidyBlock(o)})}
// lyrics on or off for the selected blocks; turning them back on gives a block the lyrics of its own name
function lyricsOff(){const a=curArr();const l=selList();return l.length&&l.every(i=>asObj(a.sequence[i]).lyrics===-1)}
function toggleLyrics(){const a=curArr();const off=lyricsOff();selList().forEach(i=>{const o=asObj(a.sequence[i]);
 if(!off)o.lyrics=-1;else{delete o.lyrics;if(o.audio!=null){const s=S.sections.find(x=>x.name===o.name&&S.text&&S.text.mapping[String(x.index)]);if(s)o.lyrics=s.index}}
 a.sequence[i]=tidyBlock(o)});markArr()}
// drop a section onto another: the target plays that audio and keeps its own lyrics
function dropOnto(t,d){const a=curArr();if(isRO(a))return;let src=null;
 if(d.add)src=d.pal.index;else{const l=selList();src=l.length===1?srcOf(l[0]):null}
 if(src==null||(!d.add&&selList()[0]===t))return;
 const o=asObj(a.sequence[t]);if(o.lyrics==null){const bt=arrBody()[t];o.lyrics=bt?bt.lyrics:-1}o.audio=src;a.sequence[t]=tidyBlock(o);setSel([t]);markArr()}
// the Guide of a block whose audio was taken from elsewhere stays its own; this switches to the audio's Guide
function guideOwn(){const a=curArr();const l=selList().filter(i=>asObj(a.sequence[i]).audio!=null);return l.length?l.every(i=>asObj(a.sequence[i]).guide):null}
function toggleGuide(){const a=curArr();const on=!guideOwn();selList().forEach(i=>{const o=asObj(a.sequence[i]);if(o.audio==null)return;if(on)o.guide=true;else delete o.guide;a.sequence[i]=tidyBlock(o)});markArr()}
// fade a part's stems out at its end: 1 or 2 bars, or the whole part (Click and Guide never fade)
function setAlt(v){const a=curArr();const i=selList()[0];if(i==null)return;const o=asObj(a.sequence[i]);
 if(v==null)delete o.alt;else o.alt=v;a.sequence[i]=tidyBlock(o);markArr()}
function setCue(v){const a=curArr();const i=selList()[0];if(i==null)return;const o=asObj(a.sequence[i]);
 if(v==null)delete o.cue;else o.cue=v;a.sequence[i]=tidyBlock(o);markArr()}
function setFadeKey(k,v){const a=curArr();const i=selList()[0];if(i==null)return;const o=asObj(a.sequence[i]);
 if(v)o[k]=v;else delete o[k];a.sequence[i]=tidyBlock(o);markArr()}
// a fade chosen before the choices were trimmed stays shown (lit) until it's turned off
const keepOld=(opts,v)=>v==null||opts.some(o=>o[0]===v)?opts:[...opts,[v,fadeText(v)]];
// crossfade ("bleed"): quarter bars into the part before (−, the stems start early, fading in) or after (+, they ring on, fading out)
const qBars=v=>{const a=Math.abs(v)/4,w=Math.floor(a),f=["","¼","½","¾"][Math.round((a-w)*4)];return (w||"")+f+(a>1?" bars":" bar")};
function setBleed(i,v){const a=curArr();const o=asObj(a.sequence[i]);v=Math.max(-64,Math.min(64,v));if(v)o.bleed=v;else delete o.bleed;a.sequence[i]=tidyBlock(o);markArr()}
function bleedCtl(a,i){const v=asObj(a.sequence[i]).bleed||0;
 return $("span",{class:"lbl fadeset",title:"Run this part's stems into the part next to it, a quarter bar at a time, fading. ◀ starts it early over the end of the part before; ▶ lets it ring on over the start of the next. It replaces that stretch of the other part (one track can't play both). Click and Guide don't change."},
  $("span",{class:"seg bleed"},$("span",{class:"bleedv"+(v?" on":"")},$("b",{text:"Crossfade"}),v?$("small",{text:v<0?qBars(v)+" before":qBars(v)+" after"}):null),
   $("button",{title:"A quarter bar more to the left",onclick:()=>setBleed(i,v-1)},"◀"),
   $("button",{title:"A quarter bar more to the right",onclick:()=>setBleed(i,v+1)},"▶"),
   v?$("button",{title:"No crossfade",onclick:()=>setBleed(i,0)},"✕"):null))}
const fadeText=f=>f==="all"?"the whole part":f==="pre"?"a bar before it (pre-fade)":f+(f===1?" bar":" bars");
function setLabel(t){const a=curArr();const i=selList()[0];t=t.trim();if(i==null||!t)return;const o=asObj(a.sequence[i]);
 if(o.audio==null&&srcOf(i)!=null)o.audio=srcOf(i);o.name=t;a.sequence[i]=tidyBlock(o);markArr()}
// drag a part's right edge: left cuts it in half (again for a quarter), right repeats it (a trimmed part goes back to full length first)
function rzStart(e,i,el){e.preventDefault();e.stopPropagation();const a=curArr();if(isRO(a))return;const b=arrBody()[i];if(!b)return;
 const N=S.numerator||4,cur=Math.round((b.end-b.start)/N),sec=S.sections.find(s=>s.index===b.index),full=sec?sec.bars:cur;
 const x0=e.clientX,w=el.getBoundingClientRect().width;el.draggable=false;let act=null;
 const hint=$("div",{class:"rzhint"});document.body.append(hint);
 const calc=f=>{if(f<=-0.3){const n=Math.max(1,Math.floor(cur/(f<=-0.65?4:2)));return n<cur?{trim:n,text:"cut to "+n+(n===1?" bar":" bars")}:null}
  if(f>=0.3){if(cur<full)return {trim:null,text:"back to the full "+full+" bars"};const c=1+Math.floor((f-0.3)/0.8);return {copies:c,text:c===1?"repeat it once":"repeat it "+c+" times"}}return null};
 const mv=ev=>{act=calc((ev.clientX-x0)/w);hint.textContent=act?act.text:"";hint.style.display=act?"":"none";hint.style.left=ev.clientX+12+"px";hint.style.top=ev.clientY+12+"px"};
 const up=()=>{window.removeEventListener("mousemove",mv);window.removeEventListener("mouseup",up);hint.remove();el.draggable=true;if(!act)return;
  const o=asObj(a.sequence[i]);
  if(act.copies){const c=JSON.parse(JSON.stringify(a.sequence[i]));for(let k=0;k<act.copies;k++)a.sequence.splice(i+1,0,JSON.parse(JSON.stringify(c)));setSel([i])}
  else{if(act.trim==null||act.trim>=full)delete o.bars;else o.bars=act.trim;a.sequence[i]=tidyBlock(o);setSel([i])}
  markArr()};
 window.addEventListener("mousemove",mv);window.addEventListener("mouseup",up)}
// drag a crossfade arrow: a quarter bar at a time, measured on this part's own width
function bleedDrag(e,i,el,nbars){e.preventDefault();e.stopPropagation();const a=curArr();if(isRO(a))return;el.draggable=false;
 const x0=e.clientX,per=el.getBoundingClientRect().width/Math.max(0.25,nbars)/4,v0=asObj(a.sequence[i]).bleed||0;let v=v0;
 const hint=$("div",{class:"rzhint"});document.body.append(hint);
 const mv=ev=>{v=Math.max(-64,Math.min(64,v0+Math.round((ev.clientX-x0)/per)));hint.textContent=v?"crossfade "+qBars(v)+(v<0?" into the part before":" into the next part"):"no crossfade";
  hint.style.left=ev.clientX+12+"px";hint.style.top=ev.clientY+12+"px"};
 const up=()=>{window.removeEventListener("mousemove",mv);window.removeEventListener("mouseup",up);hint.remove();el.draggable=true;if(v!==v0)setBleed(i,v)};
 window.addEventListener("mousemove",mv);window.addEventListener("mouseup",up)}
function fmtTime(beats){const s=Math.round(beats*60/S.bpm);return Math.floor(s/60)+":"+String(s%60).padStart(2,"0")}
// ---- playing the arrangement ----
function apTime(){return ap?ap.p0+(AC.currentTime-ap.at)*(ap.bpm||S.bpm)/60:apP}
function apStop(reset){if(ap){const L=arrLayout;apP=Math.min(apTime(),L&&L.beats?L.beats:0);ap.srcs.forEach(x=>{try{x.stop()}catch(e){}});ap=null}if(reset)apP=0;apPaint()}
// runs of the song played straight on; the Guide switches a bar early at every cut
function apRegions(L,kind){const n=S.numerator||4,out=[];
 if((kind===""||kind==="vocal")&&L.regions)return L.regions[kind===""?"stems":"vocal"].map(r=>({s0:r.s0,s1:r.s1,d0:r.d0,d1:r.d1,fin:r.fin||0,fout:r.fout||0}));
 L.blocks.forEach(b=>{if(kind==="vocal"&&b.no_lyrics)return;if(kind==="guide"&&b.guide_off)return;let s0=b.src_start,s1=b.src_end;
  if(kind==="guide"&&b.guide){s0=b.guide[0];s1=s0+Math.min(b.src_end-b.src_start,b.guide[1]-b.guide[0])}
  const l=out[out.length-1];
  if(l&&Math.abs(l.s1-s0)<1e-6&&Math.abs(l.d1-b.start)<1e-6){l.s1=s1;l.d1=b.start+(s1-s0)}else out.push({s0,s1,d0:b.start,d1:b.start+(s1-s0)})});
 if(kind==="guide"){for(let k=1;k<out.length;k++){const p=out[k-1],c=out[k],lead=Math.min(n,c.s0,p.s1-p.s0);p.s1-=lead;p.d1-=lead;c.s0-=lead;c.d0-=lead}}
 return out}
// what the arrangement plays: the stems with or without Click and Guide, or the reference (with the Guide)
const AP_MIX=[["cgt","Click + Guide + Tracks"],["gt","Guide + Tracks"],["t","Tracks"],["ref","Reference"]];
let apMix=(()=>{try{const v=localStorage.getItem("bw.apmix");return AP_MIX.some(x=>x[0]===v)?v:"cgt"}catch(e){return "cgt"}})();
const isClick=st=>st&&/click/i.test(st.name);
function hasRefMix(){return S.stems.some(x=>x.reference)}
function apFiles(sep){const g=guideStem(),mix=apMix==="ref"&&!hasRefMix()?"cgt":apMix;let files;
 if(mix==="ref"){files=defaultStems();
  if(sep){const st=S.stems.filter(x=>!x.reference).map(x=>x.file);if(st.length)files=st}}  // vocals can only be left out of the separate stems
 else files=S.stems.filter(x=>!x.reference&&(mix==="cgt"||!isClick(x))&&(mix!=="t"||!(g&&x.file===g.file))).map(x=>x.file);
 if(mix==="ref"&&files.some(f=>f.startsWith("ref:"))&&g&&!files.includes(g.file))files=[...files,g.file];
 const offs=files.map(f=>f.startsWith("ref:")?refEff():0);
 return {files,offs,g}}
function setApMix(v){apMix=v;try{localStorage.setItem("bw.apmix",v)}catch(e){}if(ap){apStop();apPlay()}}
// load them, saying which one is loading ("Keys · 2 of 9")
async function loadBufs(files,show){if(!AC)AC=new (window.AudioContext||window.webkitAudioContext)();const bufs=[];
 for(const [k,f] of files.entries()){if(!soloBuf[f])show(stemName(f)+(files.length>1?" · "+(k+1)+" of "+files.length:""));bufs.push(await getBuf(f))}
 show("");return bufs}
let apLoad="";
// a Live set's arrangement: its own clips, cut together as the build plays them (each clip: file, beat in the song, beats into the file)
async function apPlaySet(L){const pl=L.plan,bpm=L.set.bpm||S.bpm;
 try{const tracks=(pl.tracks||[]).filter(t=>t.on!==false),files=[...new Set(tracks.flatMap(t=>t.clips.map(c=>c.file)))];
  const bufs=await loadBufs(files,t=>{apLoad=t;apPaint()});const buf=Object.fromEntries(files.map((f,k)=>[f,bufs[k]]));
  if(AC.state==="suspended")AC.resume();
  if(apP>=L.beats-0.01)apP=0;
  const spb=60/bpm,at=AC.currentTime+0.05,P=apP,srcs=[];
  for(const t of tracks){const lvl=Math.pow(10,(t.db||0)/20);
   for(const c of t.clips){const d0=c.at,d1=c.at+c.len,from=Math.max(d0,P);if(d1<=from)continue;
    let when=at+(from-P)*spb,off=(c.src+(from-d0))*spb,dur=(d1-from)*spb;if(off<0){when-=off;dur+=off;off=0}if(dur<=0)continue;
    const x=AC.createBufferSource();x.buffer=buf[c.file];const gn=AC.createGain(),t0=at+(d0-P)*spb,t1=at+(d1-P)*spb;
    const g=u=>{let v=lvl;if(c.fin)v=Math.min(v,lvl*Math.max(0,(u-t0)/(c.fin*spb)));if(c.fout)v=Math.min(v,lvl*Math.max(0,(t1-u)/(c.fout*spb)));return v};
    gn.gain.setValueAtTime(g(when),when);
    if(c.fin&&t0+c.fin*spb>when)gn.gain.linearRampToValueAtTime(lvl,t0+c.fin*spb);
    if(c.fout){const fs=Math.max(when,t1-c.fout*spb);gn.gain.setValueAtTime(g(fs),fs);gn.gain.linearRampToValueAtTime(0,t1)}
    x.connect(gn);gn.connect(AC.destination);x.start(when,off,dur);srcs.push(x)}}
  ap={srcs,at,p0:P,bpm};apSel=arrSel}catch(e){const st=document.getElementById("status");if(st)st.textContent="Can't play: "+e.message}
 apBusy=false;apPaint();apTick()}
async function apPlay(){const L=arrBlocks();if(!L||!L.beats)return;if(L.set&&!(L.plan&&L.plan.tracks&&L.plan.tracks.length))return;if(ap){apStop();return}if(apBusy)return;pvStop();apBusy=true;apPaint();
 if(L.set)return apPlaySet(L);
 try{const {files,offs,g}=apFiles(L.blocks.some(b=>b.no_lyrics));
  const bufs=await loadBufs(files,t=>{apLoad=t;apPaint()});
  if(AC.state==="suspended")AC.resume();
  if(apP>=L.beats-0.01)apP=0;
  const spb=60/S.bpm,at=AC.currentTime+0.05,P=apP,srcs=[];
  files.forEach((f,k)=>{const st=S.stems.find(x=>x.file===f);apRegions(L,g&&f===g.file?"guide":isClick(st)?"click":st&&st.vocal?"vocal":"").forEach(r=>{const from=Math.max(r.d0,P);if(r.d1<=from)return;
   let when=at+(from-P)*spb,off=(r.s0+(from-r.d0))*spb+offs[k],dur=(r.d1-from)*spb;if(off<0){when-=off;dur+=off;off=0}if(dur<=0)return;
   const x=AC.createBufferSource();x.buffer=bufs[k];
   if(r.fin||r.fout){const gn=AC.createGain(),t0=at+(r.d0-P)*spb,t1=at+(r.d1-P)*spb,lvl=t=>{let v=1;   // fades as they'll be built
     if(r.fin)v=Math.min(v,Math.max(0,(t-t0)/(r.fin*spb)));if(r.fout)v=Math.min(v,Math.max(0,(t1-t)/(r.fout*spb)));return v};
    gn.gain.setValueAtTime(lvl(when),when);
    if(r.fin&&t0+r.fin*spb>when)gn.gain.linearRampToValueAtTime(1,t0+r.fin*spb);
    if(r.fout){const fs=Math.max(when,t1-r.fout*spb);gn.gain.setValueAtTime(lvl(fs),fs);gn.gain.linearRampToValueAtTime(0,t1)}
    x.connect(gn);gn.connect(AC.destination)}else x.connect(AC.destination);
   x.start(when,off,dur);srcs.push(x)})});
  ap={srcs,at,p0:P};apSel=arrSel}catch(e){const st=document.getElementById("status");if(st)st.textContent="Can't play: "+e.message}
 apBusy=false;apLoad="";apPaint();apTick()}
// hear one song section from the palette before adding it (the song as downloaded, that section only)
let pv=null,pvBusy=null;
function pvStop(){if(pv){pv.srcs.forEach(x=>{try{x.stop()}catch(e){}});clearTimeout(pv.timer);pv=null}pvPaint()}
function pvPaint(t){document.querySelectorAll("[data-pv]").forEach(b=>{const i=+b.dataset.pv;const on=pv&&pv.i===i,busy=pvBusy===i;
 const x=busy?"…":on?"■":"▶";if(b.textContent!==x)b.textContent=x;b.classList.toggle("on",on);b.title=busy?"Loading"+(t?" "+t:"")+"…":on?"Stop":"Hear this section"})}
async function pvPlay(p,i){if(pv&&pv.i===i){pvStop();return}pvStop();if(ap)apStop();if(pvBusy!=null)return;pvBusy=i;pvPaint();
 try{const N=S.numerator||4,s0=(p.bar-1)*N,s1=s0+p.bars*N,spb=60/S.bpm;const {files,offs}=apFiles(false);
  const bufs=await loadBufs(files,t=>pvPaint(t));if(AC.state==="suspended")AC.resume();
  const at=AC.currentTime+0.05,srcs=files.map((f,k)=>{const x=AC.createBufferSource();x.buffer=bufs[k];x.connect(AC.destination);
   let off=s0*spb+offs[k],when=at;if(off<0){when-=off;off=0}x.start(when,off,(s1-s0)*spb);return x});
  pv={i,srcs,timer:setTimeout(pvStop,(s1-s0)*spb*1000+200)}}
 catch(e){const st=document.getElementById("status");if(st)st.textContent="Can't play: "+e.message}
 pvBusy=null;pvPaint()}
function apTick(){if(!ap)return;if(tab!=="arrange"){apStop();return}const L=arrLayout;if(L&&apTime()>=L.beats){apStop(true);return}apPaint();requestAnimationFrame(apTick)}
function apSeek(beats){const N=S.numerator||4;beats=Math.round(beats/N)*N;const was=!!ap;apStop();apP=beats;apPaint();if(was)apPlay()}
function apPaint(){const L=arrBlocks();const P=apTime();const pb=document.getElementById("applay");
 if(pb){const t=apBusy?"… Loading":ap?"⏸ Pause":"▶ Play";if(pb.textContent!==t)pb.textContent=t;pb.classList.toggle("on",!!ap)}
 const t=document.getElementById("aptime");if(t)t.textContent=apBusy?(apLoad?"Loading "+apLoad+"…":"Loading…"):L?fmtTime(Math.min(P,L.beats))+" / "+fmtTime(L.beats):"";
 const bar=document.getElementById("abar"),ph=bar&&bar.querySelector(".aph");if(ph&&L&&L.beats)ph.style.left=(100*Math.min(1,P/L.beats))+"%";
 const strip=document.querySelector(".astrip"),p2=strip&&strip.querySelector(".aph2");
 if(p2&&L&&L.blocks.length){p2.style.display=ap||P>0?"":"none";const els=[...strip.querySelectorAll(".ablock")];let k=L.blocks.findIndex(b=>P<b.end-1e-6);if(k<0)k=L.blocks.length-1;
  const b=L.blocks[k],el=els[k];if(el&&b){const f=Math.max(0,Math.min(1,(P-b.start)/Math.max(1e-6,b.end-b.start)));const sr=strip.getBoundingClientRect(),er=el.getBoundingClientRect();
   p2.style.left=(er.left-sr.left+strip.scrollLeft+f*er.width)+"px";p2.style.top=(er.top-sr.top+strip.scrollTop-3)+"px";p2.style.height=(er.height+6)+"px"}}}
function drawArrange(m){arrInit();arrRelayout();
 // the header, like the Stem mix and Layouts ones: + New arrangement, then a chip for each arrangement, and ⋯ for the rest
 const arrShort=x=>x.default?arrLabel(x).replace(/^.*\[(.*)\]$/,"$1"):x.name;
 const side=$("div",{class:"card arrside"});
 const amore=$("div",{class:"menu"}),ca=curArr();
 amore.append($("button",{class:"mixbtn more",title:"Rename or delete this arrangement, add an Ableton set, import from Planning Center",onclick:e=>{e.stopPropagation();amore.classList.toggle("open")}},"⋯"));
 const aitem=(label,tip,f)=>$("button",{title:tip,onclick:()=>{amore.classList.remove("open");f()}},label);
 amore.append($("div",{class:"items"},
  ...(S.made?[]:[aitem("Add Ableton set…","An Ableton set made by hand that plays this song its own way: it's copied into the song and plays as it was cut",addAbleton)]),
  ...(S.set_names?[aitem("Name the Ableton set arrangements…","The names of the arrangements that come from the Ableton sets",namesAsk)]:[]),
  aitem("Import from Planning Center…","Read this song's arrangements from Planning Center (read only)",()=>{if(pcSeqs===null)loadPcSeqs();else{pcSeqs=null;pcSeqMsg="";draw()}}),
  ...(ca&&!ca.default?[aitem("Rename “"+ca.name+"”…",ca.locked&&!ca.set?"Unlock it to rename":"Give this arrangement another name",()=>{
    if(ca.locked&&!ca.set){alert("“"+ca.name+"” is read only. Unlock it to rename it.");return}
    const n=(prompt("Rename the arrangement",ca.name)||"").trim();if(!n||n===ca.name)return;ca.name=n;markArr()}),
   Object.assign(aitem("Delete “"+ca.name+"”…",ca.locked&&!ca.set?"Unlock it to delete":"Delete this arrangement (sets already built from it stay)",()=>{
    if(ca.locked&&!ca.set){alert("“"+ca.name+"” is read only. Unlock it to delete it.");return}
    if(!confirm("Delete the “"+ca.name+"” arrangement? (Sets already built from it stay.)"))return;arrs.splice(arrSel-1,1);arrSel=Math.max(0,arrSel-1);setSel([]);arrBuild=null;markArr()}),{className:"danger"})]:[])));
 side.append($("div",{class:"cardhead mixhead"},$("h3",{text:"Arrangements"}),
  $("div",{class:"mixchips"},
   $("button",{class:"mixchip newmix",title:"Make a new arrangement: its own order of the song's sections",onclick:()=>addArr({name:uniqueName("New arrangement"),sequence:[],locked:false})},"+ New arrangement"),
   $("span",{class:"mixsep"}),
   ...allArrs().map((a,i)=>$("button",{class:"mixchip"+(i===arrSel?" cur":""),"aria-pressed":i===arrSel?"true":"false",
     title:arrLabel(a)+" · "+(a.default?(S.made?"the whole song: set its sections here":"the whole song, as downloaded"):a.set?"plays its Ableton set as cut":a.sequence.length+" sections"),
     onclick:()=>{if(i===arrSel)return;arrSel=i;setSel([]);arrBuild=null;draw()}},(isRO(a)&&!(a.default&&S.made)?"🔒 ":"")+arrShort(a)))),
  $("div",{class:"mixacts"},ca?$("button",{class:"mixbtn",title:"Make an editable copy of “"+(S.made&&ca.default?S.made.title:ca.name)+"”",onclick:()=>addArr({name:uniqueName((S.made&&ca.default?S.made.title:ca.name)+" copy"),sequence:JSON.parse(JSON.stringify(ca.sequence)),locked:false})},"Duplicate"):null,amore)));
 side.append($("p",{class:"lbl arrnote",text:S.made?"The ProPresenter file has exactly these arrangements. The first one is the whole song, made from the sections you set; duplicate it to start from it.":"The ProPresenter file has exactly these arrangements. The first one is the song as it came from MultiTracks and can't be changed; duplicate it to start from it."}));
 if(pcSeqs!==null){const pcl=$("div",{class:"arrlist pcbody"},$("span",{class:"lbl caps",text:"Planning Center"}));
  if(pcSeqMsg)pcl.append($("small",{class:"lbl",text:pcSeqMsg}));
  pcSeqs.forEach(p=>pcl.append($("div",{class:"arritem pc",title:p.sequence.join(" · ")},$("span",{text:S.title+" ["+p.name+"]"}),
   $("button",{class:"mini",title:"Add this arrangement here (Planning Center isn't changed)",onclick:()=>{
    const have=arrs.findIndex(a=>a.name.toLowerCase()===p.name.toLowerCase());
    if(have>=0){if(arrs[have].locked){alert("“"+arrs[have].name+"” is read only. Unlock it to replace it, or duplicate it first.");return}
     if(!confirm("Replace your “"+arrs[have].name+"” with Planning Center's sequence?"))return;
     arrs[have].sequence=[...p.sequence];arrSel=have+1;setSel([]);arrBuild=null;markArr()}
    else addArr({name:uniqueName(p.name),sequence:[...p.sequence],locked:false})}},"Import"))));
  pcl.append($("button",{class:"mini",style:"align-self:flex-start;margin-top:4px",onclick:()=>{pcSeqs=null;pcSeqMsg="";draw()}},"Close"));side.append(pcl)}
 const main=$("div",{class:"arrmain"});
 const a=curArr();
 if(!a){m.append(side,main);return}
 const ro=isRO(a);
 const L=arrBlocks();const N=S.numerator||4;
 const body=L?L.blocks.filter(b=>!b.count_in):[];const ci=L?L.blocks.find(b=>b.count_in):null;
 const stats=L&&L.beats?`${Math.round(L.beats/N)} bars · ${fmtTime(L.beats)} · ${L.cuts} cut${L.cuts===1?"":"s"}`:"";
 const made=!!(a.default&&S.made);      // a song without tracks: its first arrangement is the song, edited right here
 const name=made?$("input",{class:"txt arrname",value:S.made.title,"aria-label":"Song title",title:"The song's title",...(madeBusy?{disabled:""}:{}),onchange:e=>{const v=e.target.value.trim();if(!v||v===S.made.title){e.target.value=S.made.title;return}renameSong(v)}}):
  $("input",{class:"txt arrname",value:a.name,"aria-label":"Arrangement name",...(ro&&!a.set?{disabled:""}:{}),onchange:e=>{const v=e.target.value.trim();if(!v){e.target.value=a.name;return}a.name=v;markArr()}});
 const bpmBox=a.default?null:$("label",{class:"lbl",style:"display:flex;align-items:center;gap:6px;white-space:nowrap",title:"Play this arrangement at another tempo (Live stretches the stems). Blank: the song's own "+S.bpm+" BPM. A service can still set its own."},"BPM ",
  $("input",{class:"txt mbars",style:"width:72px",type:"number",step:"0.5",min:"30",max:"240",placeholder:String(S.bpm),value:a.bpm?String(a.bpm):"","aria-label":"Arrangement BPM",...(ro?{disabled:""}:{}),
   onchange:e=>{const v=Math.round(parseFloat(e.target.value)*2)/2;if(v>=30&&v<=240&&Math.abs(v-S.bpm)>0.01)a.bpm=v;else{delete a.bpm;e.target.value=""}markArr()}}));
 main.append($("div",{class:"arrhead"},name,$("span",{class:"lbl",text:stats}),bpmBox,$("span",{style:"flex:1"}),
  made?null:a.default?$("span",{class:"lbl",text:"🔒 Read only"}):a.set?$("span",{class:"lbl",title:a.set,text:"🎛 From a Live set"}):
   $("button",{title:a.locked?"Allow changes again":"Protect this arrangement from changes",onclick:()=>{a.locked=!a.locked;markArr()}},a.locked?"🔒 Unlock":"Lock"),
  null));
 if(made)main.append(madeTools(selList()));       // the song bar, then the section bar, then the arrangement under them
 if(arrBuild){const d=$("details",{class:"buildline",style:"margin-bottom:10px"},$("summary",{class:arrBuild.ok===false?"warn":"",text:arrBuild.msg}));if(arrBuild.log)d.append($("pre",{class:"buildlog",text:arrBuild.log}));main.append(d)}
 // progress bar for the whole arrangement: play it, click to jump to a bar
 if(L&&L.beats){const bar=$("div",{class:"abar",id:"abar",title:"Click to jump there",onclick:e=>{const r=bar.getBoundingClientRect();apSeek((e.clientX-r.left)/r.width*L.beats)}},
   ...L.blocks.map(b=>$("span",{style:`flex:${b.end-b.start} 1 0;background:${b.count_in?"var(--n25)":secColor(b.name)}`,title:b.name})),$("div",{class:"aph"}));
  if(L.set){main.append($("div",{class:"notice"},$("span",{text:"Plays “"+L.set.file.split("/").pop()+"” as it was cut in Live"+(L.set.key?", in "+L.set.key:"")+", at "+L.set.bpm+" BPM. Its parts are named from its Guide clips and can't be moved here: change them in the set, in Live. Lyrics follow the part names."+(L.set.notes.length?" "+L.set.notes.join(" "):"")+(L.plan&&L.plan.notes.length?" "+L.plan.notes.join(" "):"")})));
   if(L.plan&&L.plan.tracks.length)main.append($("div",{class:"atrans"},$("button",{id:"applay",class:"primary",onclick:apPlay,title:"Play the set's clips together, as the built set plays them (Space)"},"▶ Play"),$("span",{id:"aptime",class:"lbl"}),bar))}
  else main.append($("div",{class:"atrans"},$("button",{id:"applay",class:"primary",onclick:apPlay,title:"Play the arrangement, cut together as it will be built (Space)"},"▶ Play"),
   $("select",{class:"aux",style:"width:auto",title:"What you hear. Fades, pre-fades and bleeds play as they'll be built",onchange:e=>setApMix(e.target.value)},
    ...AP_MIX.map(([v,l])=>{const o=$("option",{value:v,text:l});if(v==="ref"&&!hasRefMix()){o.disabled=true;o.text=l+" (none yet)"}if(v===apMix)o.selected=true;return o})),
   $("span",{id:"aptime",class:"lbl"}),bar))}
 // what the selected blocks can do: right under the whole-song bar, above the arrangement (always there, so the
 // arrangement doesn't move when a part is selected)
 const l=selList(),one=l.length===1;
 if(made){}
 else if(ro)main.append($("p",{class:"lbl",text:a.default?"The song exactly as it came from MultiTracks. Duplicate it to make changes.":a.set?"":"Read only. Unlock it to make changes."}));
 else if(!l.length)main.append($("div",{class:"arrtools arrhint"},$("span",{class:"lbl",text:"Select a part below to set its lyrics, name, Guide cue and fades."})));
 else if(l.length){
  const fades=(label,key,opts,tip)=>{const f=asObj(a.sequence[l[0]])[key]||null;return $("span",{class:"lbl fadeset",title:tip},label,
    $("span",{class:"seg"},...opts.map(([v,t,tt])=>$("button",{class:f===v?"on":"","aria-pressed":f===v?"true":"false",title:tt||"",onclick:()=>setFadeKey(key,f===v?null:v)},t))))};
  main.append($("div",{class:"arrtools one"},
   one?$("label",{class:"lbl"},"Name ",$("input",{class:"txt",style:"width:120px",value:bn(a.sequence[l[0]]),title:"What this part is called in Live and AbleSet (e.g. Intro). Its Guide cue follows the name.",onchange:e=>setLabel(e.target.value)})):null,
   $("button",{class:lyricsOff()?"":"on",title:lyricsOff()?"Lyrics are off here. Click to turn them back on.":"Lyrics are on. Click to turn them off here (and silence the vocal tracks), e.g. to make a chorus an instrumental.",onclick:toggleLyrics},"Lyrics"),
   one?(()=>{const o=asObj(a.sequence[l[0]]),b=body[l[0]]||{},cur=o.cue!=null?String(o.cue):"";
    return $("label",{class:"lbl"+(b.guide_missing?" gwarn":""),title:"What the Guide calls out a bar before this part. Automatic uses the song's own cue for its name; if the song has none, the cue from Config/Guide; else the one its audio comes from."},"Guide cue ",
     $("select",{class:"occ",onchange:e=>setCue(e.target.value===""?null:+e.target.value)},
      $("option",{value:"",...(cur===""?{selected:""}:{}),text:"Auto ("+(b.guide_says||"?")+(b.guide_lib?" · cue folder":"")+(b.guide_missing?", no “"+bn(a.sequence[l[0]])+"” cue":"")+")"}),
      ...S.sections.filter(x=>x.name&&!/count/i.test(x.name)).map(x=>$("option",{value:String(x.index),...(cur===String(x.index)?{selected:""}:{}),text:x.name+" · bar "+x.bar})),
      $("option",{value:"-1",...(cur==="-1"?{selected:""}:{}),text:"None (no Guide here)"})))})():null,
   one?(()=>{const o=asObj(a.sequence[l[0]]),b=body[l[0]]||{},par=b.lyrics!=null&&b.lyrics>=0&&S.text?S.text.mapping[b.lyrics]:null,
     L=par&&S.text.alternates&&S.text.alternates[par]||[];if(!L.length)return null;
     const def=((S.text.timing||{}).alt_at||{})[b.lyrics]||"",cur=o.alt==null?"@":o.alt;
     return $("label",{class:"lbl",title:"Which version of "+par+"'s lyrics this part shows. Default follows the Lyrics tab's pick for this time through."},"Section lyrics ",
      $("select",{class:"occ",onchange:e=>setAlt(e.target.value==="@"?null:e.target.value)},
       $("option",{value:"@",...(cur==="@"?{selected:""}:{}),text:"Default · "+(def||"Original")}),
       $("option",{value:"",...(cur===""?{selected:""}:{}),text:"Original"}),
       ...L.map(z=>$("option",{value:z.name,...(cur===z.name?{selected:""}:{}),text:z.name}))))})():null,
   one?fades("Fade in","fadein",keepOld([[1,"1 bar"],["pre","Pre","Start a bar early with the song's audio before this section, fading in, so it's full on the downbeat (the part before loses its last bar)"]],asObj(a.sequence[l[0]]).fadein),
    "Fade the stems in at the start of this part (Click and Guide keep playing). Click a lit choice again to remove it."):null,
   one?fades("Fade out","fade",keepOld([[1,"1 bar"]],asObj(a.sequence[l[0]]).fade),
    "Fade the stems out at the end of this part (Click and Guide keep playing). A faded last part ends silent, without its ring-out. Click a lit choice again to remove it."):null,
   one?bleedCtl(a,l[0]):null,
   $("span",{class:"arrright"},
    $("button",{title:"Copy after the selection (⌥-drag copies anywhere)",onclick:()=>seqMoveSel(l[l.length-1]+1,true)},"Copy"),
    $("button",{class:"del",onclick:seqRemoveSel},"Delete"))));
 }
 const arrSlot=$("div",{class:"arrslot"});main.append(arrSlot);       // the arrangement, under Play and the part's settings
 // palette: click adds at the end (or after the selection), drag to drop anywhere
 if(!ro){main.append($("div",{class:"lbl",text:"Song sections · click to add"+(bsel.size?" after the selection":" at the end")+", drag between parts to insert, or onto a part to give it that audio (its lyrics stay)"}));
  main.append($("div",{class:"palette"},...arrPalette().map((p,pi)=>{const c=secColor(p.name);
   return $("span",{class:"pwrap"},$("button",{class:"pplay","data-pv":pi,title:"Hear this section",onclick:e=>{e.stopPropagation();pvPlay(p,pi)}},"▶"),$("button",{class:"pchip",draggable:"true",style:`border-left-color:${c}`,onclick:()=>seqInsert(bsel.size?selList().pop()+1:a.sequence.length,p),
    ondragstart:e=>{dragData={add:p.name,pal:p};e.dataTransfer.effectAllowed="copy";e.dataTransfer.setData("text/plain",p.name)},ondragend:()=>{dragData=null;clearDrop()}},
    p.name,$("small",{text:p.bars+" bars"+(p.first?"":" · bar "+p.bar)})))})));pvPaint()}
 // the arrangement strip, sized by bars (it always fits the window), with the Guide and the lyric section each part plays
 const bars=i=>body[i]?(body[i].end-body[i].start)/N:((arrPalette().find(p=>p.name===bn(a.sequence[i]))||{}).bars||4);
 const pairs=[];const ra=S.text&&S.text.timing&&S.text.timing.read_ahead||0;
 const nb=n=>n+" beat"+(n===1?"":"s");
 if(ci){const w=(ci.end-ci.start)/N;pairs.push({w,el:$("div",{class:"ablock lock",style:"background:var(--n25)",title:"The count-in always comes first"},$("span",{text:"Count In"}),$("small",{text:w+" bars"})),g:$("span",{})})}
 a.sequence.forEach((item,i)=>{const n=bn(item),o=asObj(item),b=body[i],prev=i?body[i-1]:ci;const cut=b&&prev&&Math.abs(prev.src_end-b.src_start)>1e-6;
  const srcSec=b&&b.index!=null?S.sections.find(s=>s.index===b.index):null;
  const from=b?"bar "+(b.src_start/N+1):"";
  const el=$("div",{class:"ablock"+(o.bleed?" hasbleed":"")+(bsel.has(i)?" sel":"")+(cut?" cut":"")+(ro&&!made?" ro":""),...(ro&&!made?{}:{draggable:"true"}),"data-i":i,style:`background:${secColor(n)}`,
   title:(b?`${n} · ${bars(i)} bars, from bar ${b.src_start/N+1} of the song`+(o.audio!=null&&srcSec?` (the audio of ${srcSec.name})`:""):n)+(o.lyrics===-1?" · no lyrics":"")+(o.fadein?" · the stems fade in over "+fadeText(o.fadein):"")+(o.fade?" · the stems fade out over "+fadeText(o.fade):"")+(cut?` · cut (jumps from bar ${prev.src_end/N+1} to bar ${b.src_start/N+1})`:"")+(ro?"":"\nClick to select · ⌘-click adds · ⇧-click a range\nDrag to move · ⌥-drag to copy · Delete to remove"),
   onclick:e=>{e.stopPropagation();if(b&&!ap&&!apBusy)apSeek(b.start);       // stopped: the playhead goes to the part clicked (playing: it plays on)
    if(made){if(madeBusy)return;setSel(bsel.size===1&&bsel.has(i)?[]:[i]);draw();return}if(ro)return;
    if(e.shiftKey&&banchor!=null){const x=Math.min(banchor,i),y=Math.max(banchor,i);bsel=new Set(Array.from({length:y-x+1},(_,k)=>x+k))}
    else if(e.metaKey||e.ctrlKey){if(bsel.has(i))bsel.delete(i);else bsel.add(i);banchor=i}
    else{if(bsel.size===1&&bsel.has(i))return;setSel([i])}
    draw()},
   ondragstart:e=>{if(!bsel.has(i)){setSel([i]);el.classList.add("sel")}dragData={copy:e.altKey};e.dataTransfer.effectAllowed="copyMove";e.dataTransfer.setData("text/plain",n)},ondragend:()=>{dragData=null;clearDrop()}},
   $("span",{text:n}),$("small",{text:bars(i)+" bars"+(from?" · "+from:"")+(o.lyrics===-1?" · no lyrics":"")}),
   o.audio!=null&&srcSec&&srcSec.name!==n?$("small",{class:"aplays",text:"♪ plays "+srcSec.name}):null,
   (()=>{if(!b||b.lyrics==null||b.lyrics<0||!S.text)return null;const par=S.text.mapping[b.lyrics];if(!par||!(S.text.alternates||{})[par]||!S.text.alternates[par].length)return null;
    const def=((S.text.timing||{}).alt_at||{})[b.lyrics]||"",v=o.alt==null?def:o.alt;
    return o.alt!=null&&o.alt!==def?$("small",{class:"gwarn",title:"Chosen here; the Lyrics tab's default for this time through is "+(def||"the original"),text:"✎ lyrics: "+(v||"Original")}):
     v?$("small",{class:"aplays",text:"lyrics: "+v}):null})(),
   b&&b.guide_missing?$("small",{class:"gwarn",title:"Neither the song's Guide nor the cue folder (Config/Guide) has a “"+n+"” cue, so it calls out “"+b.guide_says+"”. Pick a Guide cue for this part.",text:"⚠ Guide: "+b.guide_says}):
    b&&b.guide_lib&&o.cue==null?$("small",{class:"aplays",title:"The song's own Guide has no “"+n+"” cue, so it comes from the cue folder (Config/Guide)",text:"Guide: "+b.guide_says+" · cue folder"}):
    b&&o.cue!=null?$("small",{class:"aplays",text:b.guide_off?"Guide: none":"Guide: "+b.guide_says}):null,
   o.fadein?$("div",{class:"afadein"+(o.fadein==="pre"?" pre":""),style:"width:"+(o.fadein==="pre"?12:Math.min(100,o.fadein==="all"?100:o.fadein/Math.max(1,bars(i))*100))+"%"}):null,
   o.fade?$("div",{class:"afade",style:"width:"+Math.min(100,o.fade==="all"?100:o.fade/Math.max(1,bars(i))*100)+"%"}):null,
   o.bleed?$("div",{class:"ableed "+(o.bleed<0?"l":"r"),style:"width:"+(Math.abs(o.bleed)/4/Math.max(0.25,bars(i))*100)+"%;--c:"+secColor(n),title:"Crossfades "+qBars(o.bleed)+(o.bleed<0?" into the part before":" into the next part")+(ro?"":" · drag the arrow to change it")},
    $("span",{class:"bleedarrow",text:o.bleed<0?"◀":"▶",onmousedown:ro?null:e=>bleedDrag(e,i,el,bars(i))})):null,
   ...(!ro&&bsel.size===1&&bsel.has(i)&&!o.bleed?[$("span",{class:"bleedgrip l",title:"Drag left to crossfade into the part before",onmousedown:e=>bleedDrag(e,i,el,bars(i))},"◀"),
    $("span",{class:"bleedgrip r",title:"Drag right to crossfade into the next part",onmousedown:e=>bleedDrag(e,i,el,bars(i))},"▶")]:[]),
   ...(made&&S.made.sections.length>1?[$("button",{class:"x",title:"Remove",onclick:e=>{e.stopPropagation();madeDel(i)}},"×")]:[]),
   ...(ro?[]:[$("button",{class:"x",title:"Remove",onclick:e=>{e.stopPropagation();setSel([i]);seqRemoveSel()}},"×"),
    $("div",{class:"rz",title:"Drag left to cut it in half, right to repeat it",onmousedown:e=>rzStart(e,i,el)})]));
  const li=b?b.lyrics:-1,ln=li>=0&&S.text?S.text.mapping[String(li)]:null;
  const early=cut&&ln&&ra;
  pairs.push({w:bars(i),el,g:$("span",{class:cut?"early":"",title:cut?`The Guide switches 1 bar early here, so it calls out ${n} before you get there`+(early?`, and its first slide shows ${nb(ra)} early`:""):"",text:cut?"◂ 1 bar"+(early?" · "+ra:""):""})})});
 const rows=$("div",{class:"arows"});
 const strip=$("div",{class:"astrip",onclick:()=>{if(bsel.size){setSel([]);draw()}},ondragover:e=>{if(!dragData||(ro&&!made))return;e.preventDefault();const on=made?null:dropOn(strip,e);e.dataTransfer.dropEffect=on!=null||dragData.add||dragData.copy||e.altKey?"copy":"move";showDrop(strip,dropIndex(strip,e.clientX,e.clientY),on)},
  ondragleave:e=>{if(!strip.contains(e.relatedTarget))clearDrop()},
  ondrop:e=>{e.preventDefault();if(ro&&!made)return;const d=dragData;const on=made?null:dropOn(strip,e);dragData=null;clearDrop();if(!d)return;const at=dropIndex(strip,e.clientX,e.clientY);
   if(made){if(!d.add&&!madeBusy)madeMoveSel(at)}
   else if(on!=null)dropOnto(on,d);else if(d.add)seqInsert(at,d.pal);else seqMoveSel(at,d.copy||e.altKey)}},rows,$("div",{class:"alyrlbl lbl",text:"◂ marks where the Guide switches 1 bar early at a cut"+(ra?" · lyrics show "+nb(ra)+" early (set on the Lyrics tab)":"")}),$("div",{class:"aph2",style:"display:none"}));
 strip._pairs=pairs;if(!a.sequence.length)rows.append($("div",{class:"lbl",style:"padding:18px 6px",text:"Drag song sections here, or click them below."}));
 arrSlot.append($("div",{class:"lbl",style:"margin-top:4px",text:made?"Arrangement · click a section to edit it · drag to reorder":ro?"Arrangement":"Arrangement · click, ⌘-click or ⇧-click to select · drag to move · ⌥-drag to copy · drop a part onto another to give it that audio · drag a part's right edge left to cut it in half, right to repeat it · Delete removes the selection"}),strip);
 if(L&&L.error)arrSlot.append($("div",{class:"warnbox",text:L.error}));
 else if(arrLayout&&arrLayout.error&&!L)arrSlot.append($("div",{class:"warnbox",text:arrLayout.error}));
 else if(body.length&&!made&&!(L&&L.set))arrSlot.append($("p",{class:"lbl",text:"The song's audio is cut together in this order, picking the copy of each section that needs the fewest cuts (a dashed line marks each cut; ♪ marks audio taken from another section). Where it cuts, the Guide switches a bar early and lyric slides show a beat or two early, so everyone is ready."}));
 m.append(side,main);arrFit();apPaint()}
// the strip keeps one scale for every part; when they don't all fit across the window they carry on in another row
function arrFit(){const strip=document.querySelector(".astrip");if(!strip||!strip._pairs)return;const rows=strip.querySelector(".arows");rows.replaceChildren();
 const P=strip._pairs;if(!P.length)return;const W=rows.clientWidth||600,GAP=3,MIN=15,T=P.reduce((x,p)=>x+p.w,0);
 let ppb=(W-GAP*(P.length-1))/T;const fits=ppb>=MIN;let chunks=[P];
 if(!fits){ppb=MIN;chunks=[[]];let used=0;P.forEach(p=>{const w=p.w*ppb,cur=chunks[chunks.length-1];if(cur.length&&used+GAP+w>W){chunks.push([]);used=0}chunks[chunks.length-1].push(p);used+=(used?GAP:0)+w})}
 chunks.forEach(ch=>{const r=$("div",{class:"arow"}),g=$("div",{class:"alyr"});
  ch.forEach(p=>{const f=fits?p.w+" 1 0":"0 0 "+(p.w*ppb)+"px";p.el.style.flex=f;p.g.style.flex=f;r.append(p.el);g.append(p.g)});rows.append(r,g)});apPaint()}
window.addEventListener("resize",()=>{if(typeof tab!=="undefined"&&tab==="arrange"&&S)arrFit()});
// the drop position among all the rows: before the first part that is below the pointer, or to the right of it in its row
function dropIndex(strip,x,y){const els=[...strip.querySelectorAll(".ablock[data-i]")];for(const el of els){const r=el.getBoundingClientRect();if(y<r.top-2||(y<=r.bottom+2&&x<r.left+r.width/2))return +el.dataset.i}return els.length}
// over the middle of a block = drop onto it (its audio is replaced); over an edge or a gap = insert there
function dropOn(strip,e){if(!dragData||!(dragData.add||selList().length===1))return null;const el=e.target.closest&&e.target.closest(".ablock[data-i]");if(!el)return null;
 const r=el.getBoundingClientRect(),f=(e.clientX-r.left)/r.width,i=+el.dataset.i;if(f<0.2||f>0.8||(!dragData.add&&selList()[0]===i))return null;return i}
function clearDrop(){document.querySelectorAll(".dropon").forEach(e=>e.classList.remove("dropon"));document.querySelectorAll(".dropb").forEach(e=>e.classList.remove("dropb"));document.querySelectorAll(".dropend").forEach(e=>e.classList.remove("dropend"))}
function showDrop(row,at,on){clearDrop();if(on!=null){const t=row.querySelector(`.ablock[data-i="${on}"]`);if(t)t.classList.add("dropon");return}const el=row.querySelector(`.ablock[data-i="${at}"]`);if(el)el.classList.add("dropb");else{const r=row.querySelectorAll(".arow");if(r.length)r[r.length-1].classList.add("dropend")}}
document.addEventListener("keydown",e=>{if(tab!=="arrange"||!S||e.target.isContentEditable||/^(TEXTAREA|INPUT|SELECT)$/.test(e.target.tagName))return;const a=curArr();
 if((e.metaKey||e.ctrlKey)&&e.key.toLowerCase()==="z"){e.preventDefault();e.shiftKey?arrRedo():arrUndo();return}
 if(e.target.tagName==="BUTTON")return;
 if(e.key===" "&&!e.metaKey&&!e.ctrlKey){e.preventDefault();apPlay();return}
 if(a&&a.default&&S.made&&bsel.size===1&&(e.key==="Delete"||e.key==="Backspace")&&!madeBusy){e.preventDefault();madeDel(selList()[0]);return}
 if(a&&a.default&&S.made&&e.key==="Escape"){setSel([]);draw();return}
 if(!a||isRO(a))return;
 if((e.metaKey||e.ctrlKey)&&e.key.toLowerCase()==="a"){e.preventDefault();setSel(a.sequence.map((_,i)=>i));draw();return}
 if(e.metaKey||e.ctrlKey||!bsel.size)return;
 if(e.key==="Delete"||e.key==="Backspace"){e.preventDefault();seqRemoveSel()}
 else if(e.key==="Escape"){setSel([]);draw()}
 else if((e.key==="ArrowLeft"||e.key==="ArrowRight")&&e.altKey){e.preventDefault();seqNudge(e.key==="ArrowLeft"?-1:1)}});
// ---- Custom tracks: parts recorded once per core section, played at every repeat ----
let ctArm=null;   // the track the tap bar's Record records (click a track to pick it)
function ctLeft(t){return t.full?0:S.cores.filter(c=>!t.skip.includes(c.name)&&!t.takes[c.name]).length}
function ctArmed(){const T=S.custom.tracks;return T.find(t=>t.id===ctArm)||T.find(t=>ctLeft(t))||T[0]||null}
// what Record will do for the armed track, like the Lyrics tab's line
function ctPlanText(){const t=ctArmed();if(!t)return "Add a track, then Record.";
 if(ctMode==="complete")return "Complete: records "+t.name+" through the whole song in one pass.";
 const runs=ctRuns(t);if(!runs.length)return t.name+" has every section it needs. Use ● on a section to record it again.";
 return "Quick records "+t.name+": "+runs.map(r=>r.map(x=>ctTitle(ctCoreOf(x.index)||x.name)).join(" → ")).join(", then ")+"."}
let ctSaveT=null, ctRec=null, ctPlay=null, ctPos=0, ctMsg="", ctMute={}, ctBufs={}, ctDevices=null;
let ctMode="quick";try{ctMode=localStorage.getItem("tb.recmode")==="complete"?"complete":"quick"}catch(e){}
let ctIn={device:"",channel:0,latency:0};try{Object.assign(ctIn,JSON.parse(localStorage.getItem("tb.input")||"{}"))}catch(e){}
function ctSaveIn(){try{localStorage.setItem("tb.input",JSON.stringify(ctIn))}catch(e){}}
const CT_PICKUPS=[[0,"none"],[0.5,"½ beat"],[1,"1 beat"],[2,"2 beats"],[4,"1 bar"]];
function ctTitle(n){return /[a-z]/.test(n)?n:n.toLowerCase().replace(/\b\w/g,c=>c.toUpperCase())}
function ctSec(i){return S.sections.find(s=>s.index===i)}
function ctCoreOf(i){const c=S.cores.find(c=>c.sections.includes(i));return c?c.name:null}
function ctStatus(t){ctMsg=t;const e=document.getElementById("ctstatus");if(e)e.textContent=t}
// changes save straight away (takes are saved as they're recorded)
function ctChanged(redraw){clearTimeout(ctSaveT);ctSaveT=setTimeout(ctFlush,300);if(redraw!==false)draw()}
async function ctFlush(){clearTimeout(ctSaveT);ctSaveT=null;
 const r=await fetch("api/custom",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({custom:S.custom})});
 const j=await r.json();if(!r.ok){ctStatus("Not saved: "+j.error);return}if(!ctRec)S.custom=j.custom}
function ctNewTrack(){const ids=new Set(S.custom.tracks.map(t=>t.id));let n=1;while(ids.has("t"+n))n++;
 S.custom.tracks.push({id:"t"+n,name:"Custom track "+n,key:S.key||"",in_set:true,aux:null,pickup:1,skip:[],takes:{}});ctFlush().then(draw);draw()}
// where a track's takes play in the song (straight through), like custom_tracks.clip_regions
function ctRegions(t){const out=[];let last=-Infinity;
 S.sections.forEach(s=>{const core=ctCoreOf(s.index);if(!core||t.skip.includes(core))return;let tk=t.takes[core];
  if(!tk&&t.full&&t.full.start<=s.start&&s.end<=t.full.end+1e-6)tk={file:t.full.file,start:t.full.start,section:s.index};
  if(!tk)return;const o=ctSec(tk.section);if(!o)return;
  const len=Math.min(o.end-o.start,s.end-s.start);let head=Math.max(0,Math.min(t.pickup,o.start-tk.start,s.start-Math.max(last,0)));
  out.push({tk,src:o.start-head,dst:s.start-head,len:len+head,core,sec:s});last=s.start+len});return out}
// ---- audio: backing (as on the Lyrics tab) + the other custom tracks ----
async function ctBuf(file){if(!ctBufs[file])ctBufs[file]=getBuf("custom:"+file).catch(e=>{delete ctBufs[file];throw e});return ctBufs[file]}
function ctBeats(){if(!ctPlay)return ctPos;const t=ctPlay.offset+(AC.currentTime-ctPlay.at)-(AC.outputLatency||0);return Math.max(0,t*S.bpm/60)}
async function ctStart(from,opts={}){ctStop(true);if(al.src||soloPlay||soloLoad)stopLineUp();const my=++playGen;if(!chosen)chosen=defaultStems();ctStatus("Loading…");
 ctLoading=true;try{await loadAudio()}finally{ctLoading=false}ctLoading=true;const spb=60/S.bpm;const bufs={};
 for(const t of S.custom.tracks){if(ctMute[t.id]||(opts.except===t.id))continue;for(const r of ctRegions(t))try{bufs[r.tk.file]=await ctBuf(r.tk.file)}catch(e){}}
 ctLoading=false;if(my!==playGen)return false;ctStatus("");
 const at=AC.currentTime+0.12,off=from*spb,srcs=[];
 if(opts.countTo!=null)countIn(at,from,opts.countTo);
 if(mix){const s=AC.createBufferSource();s.buffer=mix;s.connect(out);s.start(at,Math.max(0,off));srcs.push(s)}
 chosen.filter(f=>f.startsWith("ref:")).forEach(f=>{const b=refBuf[f];if(!b)return;const o=off+refEff();const s=AC.createBufferSource();s.buffer=b;s.connect(out);if(o>=0)s.start(at,o);else s.start(at-o,0);srcs.push(s)});
 for(const t of S.custom.tracks){if(ctMute[t.id]||opts.except===t.id)continue;
  for(const r of ctRegions(t)){const b=bufs[r.tk.file];if(!b)continue;const end=r.dst+r.len;if(end<=from)continue;
   const skip=Math.max(0,from-r.dst),when=at+Math.max(0,r.dst-from)*spb,fileOff=(r.src+skip-r.tk.start)*spb,dur=(r.len-skip)*spb;
   if(fileOff<0||dur<=0)continue;const s=AC.createBufferSource();s.buffer=b;s.connect(out);s.start(when,fileOff,dur);srcs.push(s)}}
 ctPlay={srcs,at,offset:off};ctTick();return true}
function ctStop(quiet){playGen++;clicks.forEach(o=>{try{o.stop()}catch(e){}});clicks=[];
 if(ctPlay){ctPos=ctBeats();scrubBeats=ctPos;ctPlay.srcs.forEach(s=>{try{s.stop()}catch(e){}});ctPlay=null}if(!quiet)draw()}
function ctTick(){const b=ctBeats(),el=document.getElementById("ctpos");if(el)el.textContent=fmt(Math.floor(b*2)/2);
 const h=document.getElementById("cthead");if(h)h.style.left=(100*Math.min(1,b/(S.length||1)))+"%";
 if(ctRec&&ctPlay&&b>=ctRec.until){ctFinishRun(true);return}
 if(ctPlay&&b>=S.length){ctStop();ctPos=0;scrubBeats=0;stemTick();return}
 if(ctPlay){stemTick();requestAnimationFrame(ctTick)}}
// ---- recording: an AudioWorklet copies the chosen input channel ----
const CT_WORKLET=`class R extends AudioWorkletProcessor{constructor(){super();this.on=true;this.port.onmessage=e=>{if(e.data==="stop")this.on=false}}
process(i){const c=i[0]&&i[0][0];if(c&&this.on)this.port.postMessage({t:currentTime,d:c.slice(0)});return this.on}}registerProcessor("ct-rec",R)`;
let ctWorkletP=null;
async function ctOpenInput(){if(!AC)AC=new (window.AudioContext||window.webkitAudioContext)();if(AC.state==="suspended")await AC.resume();
 if(!ctWorkletP)ctWorkletP=AC.audioWorklet.addModule(URL.createObjectURL(new Blob([CT_WORKLET],{type:"application/javascript"})));await ctWorkletP;
 const stream=await navigator.mediaDevices.getUserMedia({audio:{deviceId:ctIn.device?{exact:ctIn.device}:undefined,echoCancellation:false,noiseSuppression:false,autoGainControl:false,channelCount:{ideal:Math.max(2,ctIn.channel+1)}}});
 const track=stream.getAudioTracks()[0],chs=(track.getSettings().channelCount)||1;
 if(ctDevices===null||ctDevices.some(d=>!d.label))ctDevices=(await navigator.mediaDevices.enumerateDevices()).filter(d=>d.kind==="audioinput");
 const src=AC.createMediaStreamSource(stream),split=AC.createChannelSplitter(Math.max(chs,1)),node=new AudioWorkletNode(AC,"ct-rec",{numberOfInputs:1,numberOfOutputs:1,channelCount:1,channelCountMode:"explicit"});
 const sink=AC.createGain();sink.gain.value=0;src.connect(split);split.connect(node,Math.min(ctIn.channel,Math.max(chs,1)-1),0);node.connect(sink);sink.connect(AC.destination);
 const cap={chunks:[],t0:null,node,stream,inLat:track.getSettings().latency||0};
 node.port.onmessage=e=>{if(cap.t0==null)cap.t0=e.data.t;cap.chunks.push(e.data.d)};return cap}
function ctCloseInput(cap){try{cap.node.port.postMessage("stop");cap.node.disconnect()}catch(e){}cap.stream.getTracks().forEach(t=>t.stop())}
function ctWav(chunks,rate){const n=chunks.reduce((a,c)=>a+c.length,0),buf=new ArrayBuffer(44+n*3),v=new DataView(buf);
 const w=(o,s)=>{for(let i=0;i<s.length;i++)v.setUint8(o+i,s.charCodeAt(i))};
 w(0,"RIFF");v.setUint32(4,36+n*3,true);w(8,"WAVE");w(12,"fmt ");v.setUint32(16,16,true);v.setUint16(20,1,true);v.setUint16(22,1,true);
 v.setUint32(24,rate,true);v.setUint32(28,rate*3,true);v.setUint16(32,3,true);v.setUint16(34,24,true);w(36,"data");v.setUint32(40,n*3,true);
 let o=44;for(const c of chunks)for(let i=0;i<c.length;i++){let x=Math.max(-1,Math.min(1,c[i]));x=Math.round(x<0?x*8388608:x*8388607);v.setUint8(o,x&255);v.setUint8(o+1,(x>>8)&255);v.setUint8(o+2,(x>>16)&255);o+=3}
 return new Blob([buf],{type:"audio/wav"})}
// the core sections a track still needs, as runs of back-to-back song sections (each core's first time through)
function ctRuns(t,only){const want=[];S.cores.forEach(c=>{if(only?c.name!==only:(t.full||t.skip.includes(c.name)||t.takes[c.name]))return;
  const s=ctSec(c.sections[0]);if(s)want.push(s)});
 want.sort((a,b)=>a.start-b.start);const runs=[];
 want.forEach(s=>{const r=runs[runs.length-1];if(r&&Math.abs(r[r.length-1].end-s.start)<1e-6)r.push(s);else runs.push([s])});return runs}
async function ctRecord(t,only){if(ctRec){ctFinishRun(false,true);return}if(t)ctArm=t.id;ctStop(true);await ctFlush();
 if(ctMode==="complete"&&!only){if((t.full||Object.keys(t.takes).length)&&!confirm(`Record ${t.name} again, the whole song? Its takes are replaced.`))return;
  ctRec={t,runs:[S.sections.slice()],i:0,full:true};draw();ctNextRun();return}
 const runs=ctRuns(t,only);if(!runs.length){ctStatus("Nothing left to record on "+t.name+". Use ● on a section to record it again.");return}
 ctRec={t,runs,i:0};draw();ctNextRun()}
async function ctNextRun(){const R=ctRec;if(!R)return;if(R.i>=R.runs.length){ctRec=null;ctStatus("Done: "+R.t.name+" is recorded.");draw();return}
 const run=R.runs[R.i],n=S.numerator||4,first=run[0],last=run[run.length-1];
 const from=Math.max(0,first.start-PRE*n);R.until=last.end+n;R.cur=run;
 let cap;try{cap=await ctOpenInput()}catch(e){ctRec=null;ctStatus("Can't open the input: "+e.message);draw();return}
 if(ctRec!==R){ctCloseInput(cap);return}R.cap=cap;R.from=from;
 const ok=await ctStart(from,{countTo:first.start,except:R.t.id});if(!ok||ctRec!==R){ctCloseInput(cap);return}R.at=ctPlay.at;
 ctStatus("Recording "+run.map(s=>s.name).join(" → ")+"…");draw()}
// finish the run in progress: complete = it reached its end; stopping keeps the sections already played through
async function ctFinishRun(complete,stopAll){const R=ctRec;if(!R||!R.cap||R.saving)return;R.saving=true;const b=ctBeats();ctStop(true);ctCloseInput(R.cap);
 const done=R.cur.filter(s=>complete||b>=s.end);const spb=60/S.bpm;
 if(done.length&&R.cap.t0!=null){const lat=(AC.outputLatency||0)+(AC.baseLatency||0)+R.cap.inLat+(ctIn.latency||0)/1000;
  const start=R.from+(R.cap.t0-R.at-lat)/spb;
  const spans=done.map(s=>[ctCoreOf(s.index),s.index]);ctStatus("Saving the take…");
  const q=new URLSearchParams({track:R.t.id,start:String(start),cores:JSON.stringify(spans)});
  if(R.full){q.set("full","1");q.set("end",String(done[done.length-1].end))}
  const r=await fetch("api/custom/take?"+q,{method:"POST",body:ctWav(R.cap.chunks,AC.sampleRate)});const j=await r.json();
  if(!r.ok){ctRec=null;ctStatus("Take not saved: "+j.error);draw();return}S.custom=j.custom;R.t=S.custom.tracks.find(x=>x.id===R.t.id)||R.t}
 R.saving=false;R.cap=null;
 if(stopAll||!complete){ctRec=null;ctStatus(done.length?"Stopped. Kept "+done.map(s=>s.name).join(", ")+".":"Stopped. Nothing kept.");draw();return}
 R.i++;draw();ctNextRun()}
async function ctDevicesLoad(){try{ctDevices=(await navigator.mediaDevices.enumerateDevices()).filter(d=>d.kind==="audioinput");draw()}catch(e){ctDevices=[]}}
function ctBar(){const n=S.numerator||4;
 const dev=$("select",{class:"occ",title:"Audio input (your interface)",onchange:e=>{ctIn.device=e.target.value;ctSaveIn()}},$("option",{value:"",text:"Default input"}),
  ...(ctDevices||[]).map(d=>{const o=$("option",{value:d.deviceId,text:d.label||"Input "+d.deviceId.slice(0,6)});if(d.deviceId===ctIn.device)o.selected=true;return o}));
 const ch=$("select",{class:"occ",title:"Which input on the interface",onchange:e=>{ctIn.channel=+e.target.value;ctSaveIn()}},
  ...Array.from({length:16},(_,i)=>{const o=$("option",{value:i,text:"in "+(i+1)});if(i===ctIn.channel)o.selected=true;return o}));
 const lat=$("input",{class:"num",type:"number",step:"1",value:String(ctIn.latency||0),title:"If takes land late, raise this; early, lower it (milliseconds)",onchange:e=>{ctIn.latency=+e.target.value||0;ctSaveIn()}});
 const pre=$("select",{class:"occ",title:"How long it plays before each section you record, with a count-in",onchange:e=>{PRE=+e.target.value;try{localStorage.setItem("tb.preroll",PRE)}catch(x){}}},
  ...[0.5,1,1.5,2,2.5,3].map(v=>{const o=$("option",{value:v,text:(v===0.5?"½":String(v).replace(".5","½"))+(v>1?" bars":" bar")});if(v===PRE)o.selected=true;return o}));
 const hasRef=S.stems.some(s=>s.reference);const back=$("select",{class:"occ",title:"What plays behind you (the other custom tracks play too)",onchange:e=>{chosen=e.target.value==="ref"?S.stems.filter(s=>s.reference).map(s=>s.file):S.stems.filter(s=>!s.reference).map(s=>s.file);chosenKey=S.stems.map(s=>s.file).join("|")}},
  ...(hasRef?[["ref","Reference"]]:[]).concat([["stems","All stems"]]).map(([v,l])=>{const o=$("option",{value:v,text:l});if((v==="ref")===((chosen||defaultStems()).some(f=>f.startsWith("ref:"))))o.selected=true;return o}));
 const mode=$("div",{class:"seg",title:"Complete: record the whole song in one pass, every repeat as played. Quick: record each section once; it plays at every repeat."},
  ...[["complete","Complete"],["quick","Quick"]].map(([v,l])=>$("button",{class:ctMode===v?"on":"",...(ctRec?{disabled:""}:{}),onclick:()=>{ctMode=v;try{localStorage.setItem("tb.recmode",v)}catch(e){}draw()}},l)));
 const arm=ctArmed();
 const recAll=$("button",{class:"recall"+(ctRec?" on":""),...(!arm?{disabled:"",title:"Add a track first"}:{title:ctMode==="complete"?"Record "+arm.name+" through the whole song in one pass":"Record the sections "+arm.name+" still needs, each run with the pre-roll and a count-in. Click a track to pick another."}),
  onclick:()=>{if(ctRec){ctFinishRun(false,true);return}if(arm)ctRecord(arm)}},ctRec?"■ Stop recording":"● Record"+(arm?" "+arm.name:""));
 return $("div",{class:"tapbar ctbar"},mode,recAll,
  $("button",{id:"ctplay",class:ctPlay&&!ctRec?"on":"",onclick:()=>{if(ctRec)return;ctPlay?ctStop():ctStart(ctPos).then(draw)}},ctPlay&&!ctRec?"❚❚ Pause":"▶ Play"),
  $("button",{title:"Back to the start",onclick:()=>{if(ctRec)return;ctStop(true);stopLineUp();ctPos=0;scrubBeats=0;draw()}},"⏮"),$("span",{class:"pos",id:"ctpos",text:fmt(Math.floor(ctBeats()*2)/2)}),
  $("span",{class:"lbl",text:"Backing"}),back,$("span",{class:"lbl",text:"Pre-roll"}),pre,
  $("span",{class:"lbl",text:"Input"}),dev,ch,$("span",{class:"lbl",text:"Latency ms"}),lat,
  $("span",{class:"status",id:"ctstatus",text:ctMsg}))}
function ctSongBar(){const L=S.length||1;const bar=$("div",{class:"timeline ctsong",title:"Click to move the playhead here",onclick:e=>{if(ctRec)return;const r=bar.getBoundingClientRect();
  seek(Math.max(0,Math.min(1,(e.clientX-r.left)/r.width))*L);if(!ctPlay&&!soloPlay)draw()}});
 S.sections.forEach(s=>bar.append($("div",{class:"tsecb",style:`left:${100*s.start/L}%;width:${100*(s.end-s.start)/L}%;background:${secColor(ctCoreOf(s.index)||s.name)}`,text:s.name})));
 bar.append($("div",{class:"playhead",id:"cthead",style:`left:${100*Math.min(1,ctBeats()/L)}%`}));return bar}
function ctKeySelect(t){const minor=/m$/.test(S.key||"");const sel=$("select",{class:"aux ctkey",title:"The key this track was recorded in. If it isn't the song's key, the set moves it to match.",onchange:e=>{t.key=e.target.value;ctChanged()}},
  ...KEYNAMES.map(k=>k+(minor?"m":"")).map(k=>{const o=$("option",{value:k,text:"in "+k});if(k===t.key)o.selected=true;return o}));return sel}
function ctDest(t){const cb=$("input",{type:"checkbox","aria-label":"Add "+t.name+" to the Live sets"});cb.checked=!!t.in_set;
 const sel=$("select",{class:"aux"+(t.in_set?"":" off"),title:"Which aux return it feeds in the Live set",onchange:e=>{t.aux=e.target.value||null;ctChanged()}},
  $("option",{value:"",text:"Not routed"}),...S.auxes.map(a=>$("option",{value:a,text:"→ "+a})));
 sel.value=t.aux||"";sel.disabled=!t.in_set;
 cb.onchange=()=>{t.in_set=cb.checked;sel.disabled=!cb.checked;sel.classList.toggle("off",!cb.checked);ctChanged()};
 return $("span",{class:"row nowrap",title:"Ticked: in the song's set and every service set. Unticked: rehearsal only."},
  $("label",{class:"row nowrap"},cb,$("span",{text:"Live set"})),sel)}
function ctTrack(t){const recOn=ctRec&&ctRec.t.id===t.id;const L=S.length||1;
 const name=$("input",{class:"txt ctname",value:t.name,"aria-label":"Track name",onchange:e=>{t.name=e.target.value.trim()||t.name;ctChanged()}});
 const pick=$("select",{class:"aux",title:"Keep this much before each section, for breaths and early entries",onchange:e=>{t.pickup=+e.target.value;ctChanged()}},
  ...CT_PICKUPS.map(([v,l])=>{const o=$("option",{value:v,text:"Pickup: "+l});if(v===t.pickup)o.selected=true;return o}));
 const left=t.full?0:S.cores.filter(c=>!t.skip.includes(c.name)&&!t.takes[c.name]).length;
 const role=$("select",{class:"aux",style:"width:auto","aria-label":"Role of "+t.name,onchange:e=>{t.role=e.target.value;ctChanged()}},
  ...ROLES.filter(x=>x[0]!=="reference").map(([v,l])=>$("option",{value:v,...(t.role===v?{selected:""}:{}),text:l})));
 const head=$("div",{class:"cthead"},name,role,ctKeySelect(t),ctDest(t),pick,
  $("span",{class:"row nowrap"},$("span",{class:"lbl",text:"Rehearsal"}),partCell(t.name,ctPart(t),t.part_auto||"",p=>setCtPart(t,p))),$("span",{style:"flex:1"}),
  $("button",{class:"recall"+(recOn?" on":""),...(ctRec&&!recOn?{disabled:""}:{}),title:ctMode==="complete"?"Record the whole song in one pass":"Record every section this track still needs, with pre-roll",onclick:()=>ctRecord(t)},recOn?"■ Stop":ctMode==="complete"?"● Record complete":"● Record"+(left?` (${left})`:"")),
  $("button",{class:"solo"+(ctMute[t.id]?" on":""),title:"Mute this track while playing",onclick:()=>{ctMute[t.id]=!ctMute[t.id];if(ctPlay)ctStart(ctBeats());else draw()}},"M"),
  $("button",{class:"del",title:"Delete this track and its takes",onclick:()=>{if(!confirm(`Delete ${t.name} and its takes?`))return;S.custom.tracks=S.custom.tracks.filter(x=>x!==t);ctChanged()}},"×"));
 const chips=$("div",{class:"ctchips"},...S.cores.map(c=>{const sk=t.skip.includes(c.name),tk=t.takes[c.name],cur=recOn&&ctRec.cur&&ctRec.cur.some(s=>ctCoreOf(s.index)===c.name);
  const reps=c.sections.length>1?` ×${c.sections.length}`:"";
  return $("div",{class:"cchip"+(sk?" skip":tk?" done":t.full?" full":" need")+(cur?" now":""),style:`border-left-color:${secColor(c.name)}`},
   $("div",{class:"cn",text:ctTitle(c.name)+reps}),
   $("div",{class:"cs",text:sk?"Nothing here":tk?"Recorded":t.full?"In the complete take":"To record"}),
   $("div",{class:"row"},
    sk?$("button",{class:"mini",title:"This track plays here after all",onclick:()=>{t.skip=t.skip.filter(x=>x!==c.name);ctChanged()}},"Needs a part"):
    $("button",{class:"mini recbtn",...(ctRec?{disabled:""}:{}),title:tk?"Record this section again":"Record just this section",onclick:()=>ctRecord(t,c.name)},"●"),
    sk?"":$("button",{class:"mini",title:"This track doesn't play in this section (e.g. no harmonies on Verse 1)",onclick:()=>{t.skip=[...t.skip,c.name];ctChanged()}},"Nothing here"),
    tk&&!sk?$("button",{class:"mini",title:"Delete this take",onclick:()=>{delete t.takes[c.name];ctChanged()}},"×"):""))}));
 const lane=$("div",{class:"ctlane"});ctRegions(t).forEach(r=>lane.append($("div",{class:"ctclip",style:`left:${100*r.dst/L}%;width:${100*r.len/L}%`,title:ctTitle(r.core)+" · from the take of bar "+r.sec.bar})));
 const armed=ctArmed()===t&&S.custom.tracks.length>1;
 return $("div",{class:"cttrack"+(recOn?" rec":"")+(armed?" armed":""),title:armed?"":"Click to record this track with the Record button above",
  onclick:e=>{if(ctRec||e.target.closest("button,input,select"))return;if(ctArm!==t.id){ctArm=t.id;draw()}}},head,lane,chips)}
function drawCustom(m){if(!chosen||chosenKey!==S.stems.map(s=>s.file).join("|")){chosen=defaultStems();chosenKey=S.stems.map(s=>s.file).join("|")}
 if(ctDevices===null&&navigator.mediaDevices){ctDevices=[];ctDevicesLoad()}
 m.append($("div",{class:"card lyrpanel"},$("div",{class:"cardhead mixhead"},$("h3",{text:"Recording"})),       // the same panel as the Lyrics tab: the recording bar, its tip, then the section bar
  $("div",{class:"lyrbody"},ctBar(),$("div",{class:"recplan",text:ctPlanText()}),$("div",{class:"tlwrap",style:"margin:8px 0 6px"},ctSongBar()))));
 LINE_T=lineOpen&&lineOpen!=="@ref"?(S.file_tracks||[]).find(x=>x.id===lineOpen)||null:null;     // (S may have been reloaded)
 if(lineOpen&&lineOpen!=="@ref"&&!LINE_T)lineOpen=null;
 m.append(tracksCard());
 if(!S.cores.length){m.append($("p",{class:"empty",text:"This song has no sections yet."}));refAfter();return}
 const card=$("div",{class:"card"},$("div",{class:"cardhead"},$("h3",{text:"Recorded tracks"}),
  $("span",{class:"lbl",text:(ctMode==="complete"?"Complete: record the whole song in one pass; every repeat plays as you played it. ● on a section patches just that section.":
   "Quick: record each section once; it plays at every repeat and in every arrangement.")+" Mark the sections a track sits out as “Nothing here”."}),
  $("span",{style:"flex:1"}),$("button",{class:"addref",onclick:ctNewTrack},"● Record a track")));
 if(!S.custom.tracks.length)card.append($("p",{class:"empty",style:"padding:24px 14px",text:"Nothing recorded yet. Record a harmony, a house bass part, anything the stems don't have."}));
 S.custom.tracks.forEach(t=>card.append(ctTrack(t)));m.append(card);refAfter()}
function refAfter(){drawRefCanvases();stemTick();if(refChoice().file)guessKey(false)}
// ---- the Tracks tab's list: the reference and added files (each lined up with the song), then recorded tracks ----
const ROLES=[["reference","Reference"],["harmony","Harmony"],["instrument","Instrument"]];
let addRole="harmony",trackBusy=false;
function lineStatus(r){const m=(r.map||[]).filter(x=>Array.isArray(x)),mk=(r.marks||[]).length;
 if(m.length){const all=S.sections.length,miss=m.filter(x=>x[2]==null).length;return "Lined up section by section"+(miss?" · "+miss+" part"+(miss>1?"s":"")+" not in the file":"")}
 if(mk>=2)return "Stretched to follow its own tempo ("+mk+" marks)";
 const o=+r.offset||0;return o?"One offset: the song starts "+Math.abs(o).toFixed(2)+" s "+(o>0?"into":"before")+" the file":"Lined up from the file's start"}
async function trackPost(path,body){if(trackBusy)return;trackBusy=true;draw();
 try{const r=await fetch(path,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)});const j=await r.json();
  if(!r.ok)alert(j.error);else{S=j.song;if(j.message)mapMsg=j.message;tellApp()}}catch(e){alert("Couldn't save: "+e.message)}
 trackBusy=false;draw()}
function setRole(id,role){if(settingsDirty)saveSettings().then(()=>trackPost("api/tracks/role",{id,role}));else trackPost("api/tracks/role",{id,role})}
function deleteTrack(t){if(!confirm("Take “"+(t.name||"this track")+"” out of the song?"))return;
 if(lineOpen===t.id){lineOpen=null;LINE_T=null}stopSolo();solo=null;trackPost("api/tracks/delete",{id:t.id})}
async function addTrackFile(f){if(!f)return;if(addRole==="reference"){lineOpen="@ref";LINE_T=null;return uploadRef(f)}
 if(trackBusy)return;trackBusy=true;mapMsg="Copying "+f.name+"…";draw();
 try{const r=await fetch("api/tracks/add?"+new URLSearchParams({name:f.name,role:addRole}),{method:"POST",body:f});const j=await r.json();
  if(!r.ok)alert(j.error);else{S=j;const n=(S.file_tracks||[])[S.file_tracks.length-1];if(n){lineOpen=n.id;LINE_T=n}mapMsg="";tellApp()}}
 catch(e){alert("Couldn't add it: "+e.message)}trackBusy=false;draw()}
function fileRow(r,id,isRef){const open=lineOpen===(isRef?"@ref":id),dis=trackBusy?{disabled:""}:{};
 const role=$("select",{class:"aux",style:"width:auto","aria-label":"Role of "+(r.name||"the track"),...dis,onchange:e=>setRole(id,e.target.value)},
  ...ROLES.map(([v,l])=>$("option",{value:v,...((isRef?"reference":r.role)===v?{selected:""}:{}),text:l})));
 const can=IN_SET.test(r.file||""),cb=$("input",{type:"checkbox","aria-label":"In the Live set",...(can&&r.in_set!==false?{checked:""}:{}),...(can?{}:{disabled:""}),
  onchange:e=>{if(isRef){S.settings.reference={...S.settings.reference,in_set:e.target.checked}}else r.in_set=e.target.checked;markSettings();draw()}});
 return $("div",{class:"trow"+(open?" open":"")},$("span",{class:"rolechip "+(isRef?"reference":r.role)},isRef?"★ Reference":(r.role==="harmony"?"Harmony":"Instrument")),
  $("div",{class:"tname"},$("b",{text:r.name||"Reference"}),$("span",{class:"lbl",text:(r.file||"").split("/").pop()+(r.key?" · "+r.key:"")})),
  $("span",{class:"lbl tstat",id:"tstat-"+(isRef?"@ref":id),text:lineStatus(r)}),role,
  $("label",{class:"lbl row nowrap",title:can?"In the song's Live set and every service set":"MP3 and M4A can't go in the set as they are: open Line up to convert it"},cb," Live set"),
  $("button",{class:open?"on":"","aria-expanded":open?"true":"false",onclick:()=>openLine(isRef?"@ref":id)},open?"Line up ▴":"Line up ▾"))}
function tracksCard(){const ref=S.settings.reference||{},files=S.file_tracks||[],dis=trackBusy?{disabled:""}:{};
 const fileIn=$("input",{type:"file",accept:".wav,.aif,.aiff,.mp3,.m4a",style:"display:none",onchange:e=>addTrackFile(e.target.files[0])});
 const as=$("select",{class:"aux",style:"width:auto","aria-label":"Add the file as",onchange:e=>{addRole=e.target.value}},
  ...ROLES.map(([v,l])=>$("option",{value:v,...(v===addRole?{selected:""}:{}),text:"as "+l})));
 const card=$("div",{class:"card"},$("div",{class:"cardhead"},$("h3",{text:"Tracks"}),
  $("span",{class:"lbl",text:"Recordings added from files and parts recorded here, each lined up with the song. One reference per song: it's what Lyrics plays and the service's Reference track."}),
  $("span",{style:"flex:1"}),fileIn,as,$("button",{class:"primary",style:"white-space:nowrap",...dis,onclick:()=>fileIn.click()},"+ Add audio file"),$("button",{class:"addref",style:"white-space:nowrap",...dis,onclick:ctNewTrack},"● Record a track")));
 card.ondragover=e=>{e.preventDefault();card.classList.add("drop")};card.ondragleave=()=>card.classList.remove("drop");
 card.ondrop=e=>{e.preventDefault();card.classList.remove("drop");addTrackFile(e.dataTransfer.files[0])};
 const body=$("div",{class:"tlist"});
 // the open track's line-up tools (the Reference card and Sections in your file) sit under its row, in one box with it
 const lineup=()=>{const box=$("div",{class:"lineup"},refCard());const mc=mapCard();if(mc)box.append(mc);return box};
 const item=(row,key)=>{if(lineOpen!==key)return row;row.classList.add("open");return $("div",{class:"titem"},row,lineup())};
 if(ref.file)body.append(item(fileRow(ref,S.ref_id,true),"@ref"));
 else body.append(item($("div",{class:"trow"},$("span",{class:"rolechip reference"},"★ Reference"),$("span",{class:"lbl",text:"No reference yet: add the album or live recording you're matching"}),$("span",{style:"flex:1"}),
  $("button",{class:lineOpen==="@ref"?"on":"",onclick:()=>openLine("@ref")},lineOpen==="@ref"?"Hide ▴":"Add one ▾")),"@ref"));
 files.forEach(t=>body.append(item(fileRow(t,t.id,false),t.id)));
 if(mapMsg&&trackBusy)body.append($("div",{class:"lbl",style:"padding:8px 0",text:mapMsg}));
 card.append(body);return card}

// (the space bar is handled once, by spaceToggle above)
document.addEventListener("keydown",e=>{if(tab!=="tracks"||/^(TEXTAREA|INPUT|SELECT)$/.test(e.target.tagName)||e.metaKey||e.ctrlKey||e.altKey)return;
 if(e.key==="Escape"&&ctRec){ctFinishRun(false,true)}});
// the app's banner (Song setup, tab marks) reads the library again after a save or a build
function tellApp(){try{if(window.parent!==window)parent.postMessage({tb:"songChanged"},"*")}catch(e){}}
async function saveSettings(){const r=await fetch("api/settings",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({...S.settings,file_tracks:S.file_tracks||[]})});
 if(r.ok){settingsDirty=false;const st=document.getElementById("status");if(st)st.textContent="Saved";tellApp()}}

async function save(){if(!S.text)return;esStrip();const r=await fetch("api/song",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(S.text)});
 const st=document.getElementById("status");if(r.ok){dirty=false;S.text.edited=true;tellApp();const j=await r.json().catch(()=>({}));st.textContent="Saved"+(j.note?" · "+j.note:"")}else st.textContent="Save failed: "+(await r.text())}
document.addEventListener("keydown",e=>{if((e.metaKey||e.ctrlKey)&&e.key==="s"){e.preventDefault();if(S)saveAll()}
 // ⌘Z / ⇧⌘Z on the lyrics page (inside a slide's text box, the browser's own text undo)
 if((e.metaKey||e.ctrlKey)&&e.key.toLowerCase()==="z"&&onRefTab()&&S&&(!/^(TEXTAREA|INPUT|SELECT)$/.test(e.target.tagName)||(e.target.dataset&&e.target.dataset.sheet&&e.target.value===e.target.defaultValue))){e.preventDefault();refGo(e.shiftKey?1:-1)}
 if((e.metaKey||e.ctrlKey)&&e.key.toLowerCase()==="z"&&tab==="lyrics"&&S&&S.text&&!/^(TEXTAREA|INPUT)$/.test(e.target.tagName)){e.preventDefault();e.shiftKey?redo():undo()}});
document.addEventListener("click",e=>{const b=e.target.closest&&e.target.closest("button");if(b&&tab==="lyrics")setTimeout(()=>b.blur(),0)});
window.onbeforeunload=()=>(dirty||settingsDirty||arrDirty)?true:undefined;
// the app asks before switching songs (and keeps the open tab)
window.bwDirty=()=>!!(dirty||settingsDirty||arrDirty);window.bwTab=()=>tab;
// opened from the app: ?embed=1 (inside its Song editor tab), ?tab=song|tracks|stems|lyrics|arrange (reference, custom: tracks), &arr=<arrangement>
const QS=new URLSearchParams(location.search);
if(QS.get("embed"))document.documentElement.classList.add("embed");
if(tabId(QS.get("tab")))tab=tabId(QS.get("tab"));
if(QS.get("es")){ver=DEF;esTrans=true}     // the Service editor's Lyrics panel: open on Español
// ---- several people: this window's editing lock, and saves that would replace someone else's ----
// Every request carries this window's session. The server says who holds the song (423 when it's
// someone else) and refuses a save when the file changed since this window loaded it (409).
const SID=(()=>{const mk=()=>(self.crypto&&crypto.randomUUID)?crypto.randomUUID():Math.random().toString(36).slice(2)+Date.now().toString(36);try{let v=sessionStorage.getItem("bw-editor-sid");if(!v){v=mk();sessionStorage.setItem("bw-editor-sid",v)}return v}catch(_){return mk()}})();
let REVS=null, LOCK={mine:false,holder:"",conflict:false}, lockT=null, lockC=null;
const _fetch=window.fetch.bind(window);
window.fetch=async(u,o={})=>{const url=String(u);if(!url.startsWith("api/"))return _fetch(u,o);
 const hd=new Headers(o.headers||{});hd.set("X-Editor-Session",SID);if(REVS)hd.set("X-Revs",JSON.stringify(REVS));
 const r=await _fetch(u,{...o,headers:hd});const v=r.headers.get("X-Revs");if(v){try{REVS=JSON.parse(v)}catch(e){}}
 if(r.status===423||r.status===409)r.clone().json().then(j=>{if(r.status===423){LOCK.mine=false;LOCK.holder=j.lock||LOCK.holder;lockBar()}else{LOCK.conflict=j.error;lockBar()}}).catch(()=>{});
 return r};
// Asking to edit: the Mac editing a song keeps it until it hands it over. Only that Mac writes
// the lock; a Mac that wants the song writes a request, and the editing Mac answers.
let PEND=null;        // handed to this window: the files' revisions to wait for (Google Drive is slow)
function lockBar(){const b=document.getElementById("lockbar");b.innerHTML="";b.className="";
 const btn=(t,f,cls)=>$("button",{class:cls||"",onclick:f},t);
 if(LOCK.conflict){b.className="conflict";b.append($("span",{text:LOCK.conflict}),btn("Reload",()=>{dirty=false;settingsDirty=false;arrDirty=false;location.reload()}));b.hidden=false;return}
 if(LOCK.newer){b.className="ask";b.append($("span",{text:LOCK.newer}));b.hidden=false;return}
 if(PEND){b.className="ask";b.append($("span",{text:(PEND.by||"They")+" handed you this song. Getting their latest changes from Google Drive…"}));b.hidden=false;return}
 if(LOCK.mine&&LOCK.request){b.className="ask";
  b.append($("span",{text:LOCK.request.who+" wants to edit this song."}),btn("Hand over",handOver,"primary"),btn("Keep editing",declineAsk));b.hidden=false;return}
 if(LOCK.mine||!LOCK.holder){b.hidden=true;return}
 let msg=LOCK.handed?"You handed this song to "+LOCK.holder+". ":LOCK.lost?LOCK.holder+" took over this song. Anything you hadn't saved wasn't saved. ":LOCK.holder+" is editing this song. ";
 msg+="You can look and listen here, but changes won't be saved.";
 if(LOCK.asked)msg+=" Asked them to hand it over…";
 if(LOCK.declined)msg+=" They're still editing.";
 if(LOCK.quiet)msg+=" Their Mac hasn't checked in for a few minutes (asleep or closed?).";
 b.append($("span",{text:msg}));
 if(LOCK.asked)b.append(btn("Cancel",cancelAsk));else b.append(btn(LOCK.declined?"Ask again":"Ask to edit",askToEdit,"primary"));
 if(LOCK.can_force)b.append(btn("Take over anyway",takeOver));
 b.hidden=false}
async function lockAsk(body){try{const r=await fetch("api/lock",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body||{})});
  return await r.json()}catch(e){return null}}
async function lockStart(){const j=await lockAsk({});if(!j)return;LOCK.mine=j.ok;LOCK.holder=j.ok?"":j.holder;lockBar();
 clearInterval(lockT);lockT=setInterval(lockBeat,(j.heartbeat||60)*1000);
 clearInterval(lockC);lockC=setInterval(lockCheck,(j.check||10)*1000);if(!j.ok)lockCheck()}
// every few seconds, look (without writing): requests, answers, a hand-over, someone else's save
async function lockCheck(){const j=await lockAsk({check:true});if(!j)return;     // also while hidden: a request must be seen
 if(j.changed&&j.changed.length&&LOCK.mine&&!LOCK.conflict){LOCK.conflict="Another Mac saved this song's "+j.changed.join(" and ")+" after this window loaded it. Reload to get their version; anything you haven't saved here would need doing again.";lockBar()}
 if(PEND){const ready=Object.keys(PEND.revs).every(k=>!PEND.revs[k]||(j.revs||{})[k]===PEND.revs[k]);
  if(ready||Date.now()-PEND.t>90000){PEND=null;LOCK.mine=true;LOCK.holder="";LOCK.lost=LOCK.handed=false;lockBar();await load();lockBeat()}
  return}
 if(LOCK.mine){
  if(!j.ok){LOCK.lost=!LOCK.handed;LOCK.mine=false;LOCK.holder=j.holder;LOCK.request=null;lockBar();return}
  const had=LOCK.request&&LOCK.request.session;LOCK.request=j.request||null;
  if((LOCK.request&&LOCK.request.session)!==had){lockBar();if(LOCK.request)try{window.focus()}catch(e){}}
  return}
 if(j.ok){                                  // free, or handed to this window
  if(j.handed_revs){PEND={revs:j.handed_revs,by:(j.handed_by||"").replace(/ \(since.*$/,""),t:Date.now()};lockBar();return}
  lockBeat();return}
 const was=JSON.stringify([LOCK.holder,LOCK.asked,LOCK.declined,LOCK.can_force,LOCK.quiet]);
 Object.assign(LOCK,{holder:j.holder,asked:!!j.asked,declined:!!j.declined,can_force:!!j.can_force,quiet:!!j.quiet});
 if(JSON.stringify([LOCK.holder,LOCK.asked,LOCK.declined,LOCK.can_force,LOCK.quiet])!==was)lockBar()}
async function lockBeat(){if(PEND||LOCK.handed&&!LOCK.mine)return;const was=LOCK.mine,j=await lockAsk({refresh:true});if(!j)return;
 if(j.ok&&!was){LOCK.mine=true;LOCK.holder="";LOCK.lost=false;lockBar();load();return}   // they're done: it's yours now, with their latest
 if(!j.ok){LOCK.lost=LOCK.lost||was&&!LOCK.handed;LOCK.mine=false;LOCK.holder=j.holder;lockBar()}}
async function askToEdit(){const j=await lockAsk({ask:true});if(j&&j.ok){LOCK.asked=true;LOCK.declined=false;lockBar()}}
async function cancelAsk(){await lockAsk({cancel:true});LOCK.asked=false;lockBar()}
async function declineAsk(){const r=LOCK.request;if(!r)return;LOCK.request=null;lockBar();await lockAsk({decline:r.session})}
async function handOver(){const r=LOCK.request;if(!r)return;
 const st=document.getElementById("status");if(st)st.textContent="Saving before handing over…";
 try{if(dirty)await save();if(settingsDirty)await saveSettings();if(arrDirty)await saveArrs()}catch(e){}
 if(dirty||settingsDirty||arrDirty){if(!confirm("Some changes didn't save. Hand over anyway? They'll be lost."))return}
 const j=await lockAsk({handover:r.session});
 if(!j||j.error){alert((j&&j.error)||"Couldn't hand over.");return}
 LOCK.mine=false;LOCK.handed=true;LOCK.request=null;LOCK.holder=r.who;if(st)st.textContent="";lockBar()}
async function takeOver(){if(!confirm(LOCK.holder+" has this song open"+(LOCK.quiet?" but their Mac hasn't checked in for a few minutes":" and hasn't answered")+". Take over anyway? Anything they haven't saved will be lost."))return;
 const j=await lockAsk({force:true});if(j&&j.ok){LOCK.mine=true;LOCK.holder="";LOCK.lost=false;LOCK.asked=false;lockBar();load()}else if(j&&j.error)alert(j.error)}
window.addEventListener("pagehide",()=>{if(LOCK.mine)_fetch("api/lock/release",{method:"POST",keepalive:true,headers:{"X-Editor-Session":SID},body:"{}"}).catch(()=>{})});
if(QS.get("render"))rhReady=fetch("api/song").then(r=>r.json()).then(j=>{if(j.error)throw new Error(j.error);S=j});
else{lockStart();
load().then(()=>{const n=QS.get("arr");if(n&&tab==="arrange"){arrInit();const i=allArrs().findIndex(a=>a.name===n);if(i>=0){arrSel=i;draw()}}})}
</script></body></html>
"""
