"""The song editor's audio files: the recordings kept with a song (Bridgework/Reference and Bridgework/Audio),
copied in, converted, put in the Trash, and their waveforms."""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

from . import custom_tracks as ct
from . import shared
from . import song_import as si


AUDIO = (".wav", ".aif", ".aiff", ".mp3", ".m4a")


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
    finer = "" if buckets == 400 else f".{buckets}"
    path = Path(os.path.normpath(path))      # a stem may live outside MultiTracks ("MultiTracks/../Samples/...")
    if song_folder is not None and path.parent.parent != Path(song_folder):
        rel = os.path.relpath(path, song_folder).replace(os.sep, "/")
        cache = Path(song_folder) / si.OUTPUT_FOLDER / "peaks" / (re.sub(r"[/\\:]+", " · ", rel) + finer + ".json")
    else:
        cache = path.parent.parent / si.OUTPUT_FOLDER / "peaks" / (path.name + finer + ".json")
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
            skip = 1 if buckets == 400 else 7          # a fine outline of every track: a seventh of the samples is plenty
            for _ in range(buckets):
                raw = w.readframes(per)
                if not raw:
                    break
                if width == 2:
                    a = array.array("h", raw)[::skip]
                    top = max(max(a), -min(a)) / 32768 if a else 0
                elif width == 3:       # 24-bit: look at the high bytes only
                    hi = array.array("b", raw[2::3 * skip])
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


def audio_part(path: Path, start: float, seconds: float) -> bytes:
    """A stretch of a WAV or AIFF as a WAV of its own, reading only that stretch, so the mix window can play every
    track of a song at once without loading them whole. b"" past the file's end; ValueError for other kinds."""
    import struct
    with open(path, "rb") as f:
        head = f.read(12)
        wav, aiff = head[:4] == b"RIFF" and head[8:] == b"WAVE", head[:4] == b"FORM" and head[8:] in (b"AIFF", b"AIFC")
        if not wav and not aiff:
            raise ValueError("only a WAV or AIFF can be read in parts")
        order, fmt, at, size = "<" if wav else ">", b"", None, 0
        while True:                                  # the chunks: how the audio is kept, and where it is
            h = f.read(8)
            if len(h) < 8:
                break
            cid, n = h[:4], struct.unpack(order + "I", h[4:])[0]
            here = f.tell()
            if cid in (b"fmt ", b"COMM"):
                fmt = f.read(n)
            elif cid == b"data":
                at, size = here, n
            elif cid == b"SSND":
                off = struct.unpack(">I", f.read(4))[0]
                at, size = here + 8 + off, n - 8 - off
            if fmt and at is not None:
                break
            f.seek(here + n + (n & 1))
        if not fmt or at is None:
            raise ValueError("no audio in it")
        swap = False
        if wav:
            _kind, _ch, rate, _bps, frame, _bits = struct.unpack("<HHIIHH", fmt[:16])
            width = 1
        else:
            ch, _frames, bits = struct.unpack(">hIh", fmt[:8])
            exp, mant = struct.unpack(">HQ", fmt[8:18])
            rate, width = int(round(mant * 2.0 ** ((exp & 0x7FFF) - 16383 - 63))), (bits + 7) // 8
            kind = fmt[18:22] if head[8:] == b"AIFC" else b"NONE"
            if kind not in (b"NONE", b"sowt", b"twos") or width not in (2, 3, 4):
                raise ValueError("compressed AIFF isn't supported")
            frame, swap = ch * width, kind != b"sowt"
            fmt = struct.pack("<HHIIHH", 1, ch, rate, rate * frame, frame, width * 8)
        if not frame or not rate:
            raise ValueError("no audio in it")
        size = min(size, max(0, os.path.getsize(path) - at))         # (a recording that was cut off says more than it has)
        a = max(0, round(start * rate)) * frame
        n = min(round(seconds * rate) * frame, size - a)
        n -= n % frame
        if n <= 0:
            return b""
        f.seek(at + a)
        pcm = f.read(n)
    if swap:
        raw, pcm = pcm, bytearray(len(pcm))
        for k in range(width):
            pcm[k::width] = raw[width - 1 - k::width]
    fmt += b"\0" * (len(fmt) & 1)
    return (b"RIFF" + struct.pack("<I", 20 + len(fmt) + len(pcm)) + b"WAVEfmt " + struct.pack("<I", len(fmt)) + fmt
            + b"data" + struct.pack("<I", len(pcm)) + bytes(pcm))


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
