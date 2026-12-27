"""A whole service's rehearsal tracks: one focus and one practice file per part, the songs one after another.

The mixing is the Song editor's (`rhGroups` in editor_page/rehearsal-tracks.js, loaded unseen once per song); it sends each song's
stretch of every file here, where they are joined by the Service editor's timing (a short silence where playback
would pause) and encoded at the end.
The files go in the service's own folder, under Rehearsal/. Planning Center is only read.
"""
from __future__ import annotations

import array
import io
import math
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import uuid
import wave
from pathlib import Path
from typing import List, Optional

from . import rehearsal

GAP_SECONDS = 2.0                     # silence where playback would pause
FOLDER = rehearsal.FOLDER
# songs that are not part of what the band rehearses, even if the plan lists them as songs
LEFT_OUT = re.compile(r"count\s*-?\s*down|call\s+to\s+worship", re.I)

_JOB: dict = {}
_LOCK = threading.Lock()


def scheduled_parts(positions: List[str], parts: List[str]) -> List[str]:
    """Which of `parts` Planning Center's scheduled team positions ("Drums", "Vocals" …) play."""
    voices = [p for p in parts if re.search(r"vocal|soprano|alto|tenor", p, re.I)]
    found = set()
    for position in positions:
        part = rehearsal.auto_part(position)
        if not part and re.search(r"\bkeys?\b|keyboard", position, re.I):
            part = "Piano"
        if not part and re.search(r"worship leader", position, re.I):
            part = "Lead vocal"
        if part:
            found.add(part)
        if re.search(r"vocal|singer|\bbgv|worship leader", position, re.I):
            found.update(voices)              # "Vocals" doesn't say which voice
    return [p for p in parts if p in found]


def _drop() -> None:
    if _JOB.get("tmp"):
        shutil.rmtree(_JOB["tmp"], ignore_errors=True)
    _JOB.clear()


def start(dest: Path, name: str, fmt: str) -> str:
    """Begin an export into `dest`/Rehearsal; an unfinished earlier one is dropped."""
    if fmt not in ("mp3", "m4a"):
        raise ValueError("not a format Bridgework makes")
    if rehearsal.encoder(fmt, Path("a.wav"), Path("a." + fmt)) is None:
        raise ValueError("This Mac can't make MP3s yet. Install the MP3 maker in Settings > Rehearsal.")
    with _LOCK:
        _drop()
        _JOB.update(id=uuid.uuid4().hex, dest=Path(dest), name=rehearsal._safe(name, "Service"), fmt=fmt,
                    tmp=tempfile.mkdtemp(prefix="bridgework-set-"), rate=None, files={}, starts={})
        return _JOB["id"]


def _job(job: str) -> dict:
    if not job or _JOB.get("id") != job:
        raise ValueError("That export was stopped or replaced by another. Start it again.")
    return _JOB


def _samples(data: bytes) -> array.array:
    a = array.array("h", data)
    if sys.byteorder == "big":
        a.byteswap()
    return a


def _place(raw: Path, frames: bytes, at: int) -> None:
    """Write `frames` into the file of samples `raw` from frame `at`, summed with whatever already plays there."""
    with open(raw, "r+b") as f:
        end = f.seek(0, 2)
        pos = at * 4
        if pos >= end:
            f.write(bytes(pos - end))
            f.write(frames)
            return
        f.seek(pos)
        under = f.read(min(end - pos, len(frames)))
        mixed = _samples(under)
        for i, v in enumerate(_samples(frames[:len(under)])):
            mixed[i] = max(-32768, min(32767, mixed[i] + v))
        if sys.byteorder == "big":
            mixed.byteswap()
        f.seek(pos)
        f.write(mixed.tobytes())
        f.write(frames[len(under):])


def add(job: str, part: str, kind: str, wav: bytes, follow: Optional[float] = None) -> None:
    """One song's stretch of one file, as a 16-bit stereo WAV. It starts `follow` seconds after the song
    before it started (overlapping it if that one is still playing), or with no `follow`, a short silence
    after everything already there."""
    if follow is not None and not (math.isfinite(follow) and -3600 <= follow <= 3600):
        raise ValueError("not a place in the set")
    if part not in rehearsal.PARTS or kind not in rehearsal.KINDS:
        raise ValueError("not a rehearsal mix")
    try:
        with wave.open(io.BytesIO(wav)) as w:
            if w.getnchannels() != 2 or w.getsampwidth() != 2 or w.getnframes() <= 0:
                raise ValueError("a mix must arrive as a 16-bit stereo WAV")
            rate, frames = w.getframerate(), w.readframes(w.getnframes())
    except (wave.Error, EOFError) as e:
        raise ValueError(f"couldn't read the mix: {e}")
    with _LOCK:
        j = _job(job)
        if j["rate"] not in (None, rate):
            raise ValueError("The songs were mixed at different sample rates. Export again.")
        j["rate"] = rate
        key = (part, kind)
        raw = j["files"].get(key) or Path(j["tmp"]) / f"{len(j['files'])}.pcm"
        at = 0
        if key in j["files"]:
            if follow is None:
                at = raw.stat().st_size // 4 + int(GAP_SECONDS * rate)
            else:
                at = max(0, j["starts"][key] + round(follow * rate))
        else:
            raw.write_bytes(b"")
        _place(raw, frames, at)
        j["files"][key], j["starts"][key] = raw, at


def finish(job: str) -> dict:
    """Encode every file into the service's Rehearsal folder. An earlier export is written over."""
    with _LOCK:
        j = _job(job)
        if not j["files"]:
            raise ValueError("There was nothing to export.")
        out_dir = j["dest"] / FOLDER
        made: List[str] = []
        try:
            for (part, kind), raw in j["files"].items():
                src, out = raw.with_suffix(".wav"), raw.with_suffix("." + j["fmt"])
                with wave.open(str(src), "wb") as w, open(raw, "rb") as pcm:
                    w.setnchannels(2)
                    w.setsampwidth(2)
                    w.setframerate(j["rate"])
                    for chunk in iter(lambda: pcm.read(1 << 20), b""):
                        w.writeframes(chunk)
                raw.unlink()
                cmd = rehearsal.encoder(j["fmt"], src, out)
                run = subprocess.run(cmd, capture_output=True, timeout=1800)
                src.unlink()
                if run.returncode or not out.is_file():
                    raise ValueError(f"Couldn't make the {j['fmt'].upper()}: "
                                     f"{run.stderr.decode(errors='replace').strip()[-300:]}")
                out_dir.mkdir(parents=True, exist_ok=True)
                name = f"{j['name']} - {rehearsal._safe(part, 'Part')} {kind}.{j['fmt']}"
                shutil.move(str(out), str(out_dir / name))
                made.append(name)
        finally:
            _drop()
    return {"files": made, "folder": str(out_dir)}


def cancel(job: Optional[str] = None) -> dict:
    with _LOCK:
        if job is None or _JOB.get("id") == job:
            _drop()
    return {"cancelled": True}
