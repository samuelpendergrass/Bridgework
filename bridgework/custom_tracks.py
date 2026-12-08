"""Custom tracks: parts recorded in the song editor (harmonies, a house bass
part ...), one take per *core* section, reused at every repeat.

A core section is what the lyrics already group: song sections that share a
lyric section (every Chorus) are one core; sections without lyrics group by
name (every Intro). A track can leave a core out ("Nothing here": no harmonies
on Verse 1).

Stored in <song>/Bridgework/Custom/custom.json, takes beside it as WAVs:

    {"tracks": [{"id": "t1", "name": "Harmony high", "key": "Ab",
                 "in_set": true, "aux": null, "pickup": 1.0,
                 "skip": ["VERSE 1"],
                 "takes": {"CHORUS": {"file": "t1/CHORUS 1.wav", "start": -7.9, "section": 3}}}]}

A track recorded in Complete mode also has "full": {"file", "start", "end"}: one take
of the whole song, so every repeat keeps its own performance. A core take (Quick
mode) wins over the full take in that core's sections.

A take's `start` is the song beat (straight through) at the file's first
sample, latency already allowed for, and `section` the song section it was
recorded over. The MultiTracks download is never touched.
"""
from __future__ import annotations

import json
import re
import wave
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from . import shared
from . import song_import as si

FOLDER = "Custom"
PICKUPS = (0.0, 0.5, 1.0, 2.0, 4.0)        # beats kept before each section


def folder(song_folder: Path) -> Path:
    return Path(song_folder) / si.OUTPUT_FOLDER / FOLDER


def cores(song: si.Song, mapping: Optional[Dict[str, Optional[str]]] = None) -> List[Tuple[str, List[int]]]:
    """(core name, song section indexes) in song order. Indexes are into
    si.source_sections(song); the count-in is never a core."""
    if mapping is None:
        from . import lyric_text as lt
        text = lt.load(song)
        mapping = text.mapping if text else {}
    out: Dict[str, List[int]] = {}
    for i, (name, _, _) in enumerate(si.source_sections(song)):
        if si.is_count_in(name):
            continue
        key = mapping.get(str(i)) or name
        out.setdefault(key, []).append(i)
    return list(out.items())


def load(song_folder: Path) -> dict:
    p = folder(song_folder) / "custom.json"
    if not p.exists():
        return {"tracks": []}
    try:
        return clean(shared.upgrade(p, json.loads(p.read_text())), song_folder)
    except (ValueError, OSError):
        return {"tracks": []}


def save(song_folder: Path, data: dict) -> dict:
    data = clean(data, song_folder)
    f = folder(song_folder)
    f.mkdir(parents=True, exist_ok=True)
    shared.write_json(f / "custom.json", data)
    _tidy(song_folder, data)
    return data


def _safe_rel(song_folder: Path, rel: str) -> Optional[str]:
    """A take path inside the Custom folder, or None."""
    if not isinstance(rel, str) or not rel or rel.startswith(("/", "\\")) or ".." in Path(rel).parts:
        return None
    p = (folder(song_folder) / rel).resolve()
    try:
        p.relative_to(folder(song_folder).resolve())
    except ValueError:
        return None
    return Path(rel).as_posix()


def clean(data: dict, song_folder: Path) -> dict:
    tracks, ids = [], set()
    for t in (data or {}).get("tracks") or []:
        if not isinstance(t, dict):
            continue
        tid = re.sub(r"[^\w-]", "", str(t.get("id") or ""))[:20]
        if not tid or tid in ids:
            n = 1
            while f"t{n}" in ids:
                n += 1
            tid = f"t{n}"
        ids.add(tid)
        takes = {}
        for core, tk in (t.get("takes") or {}).items():
            rel = _safe_rel(song_folder, (tk or {}).get("file"))
            if rel and isinstance(tk.get("start"), (int, float)) and isinstance(tk.get("section"), int):
                takes[str(core)[:80]] = {"file": rel, "start": float(tk["start"]), "section": int(tk["section"])}
        full = t.get("full") or {}
        frel = _safe_rel(song_folder, full.get("file")) if isinstance(full, dict) else None
        full = ({"file": frel, "start": float(full["start"]), "end": float(full["end"])}
                if frel and all(isinstance(full.get(k), (int, float)) for k in ("start", "end")) else None)
        pickup = float(t.get("pickup") or 0)
        tracks.append({
            "id": tid,
            "name": (re.sub(r"\s+", " ", str(t.get("name") or "")).strip() or "Custom track")[:40],
            "key": str(t.get("key") or "") if re.fullmatch(r"[A-G][b#]?m?", str(t.get("key") or "")) else "",
            "in_set": bool(t.get("in_set", True)),
            "aux": si.canon_aux(t.get("aux")),
            "pickup": pickup if pickup in PICKUPS else 0.0,
            "skip": sorted({str(x)[:80] for x in (t.get("skip") or [])}),
            "takes": takes,
            **({"full": full} if full else {}),
            # the rehearsal part picked by hand ("" = none); without it the name decides
            **({"rehearsal": str(t["rehearsal"])[:20]} if isinstance(t.get("rehearsal"), str) else {}),
        })
    return {"tracks": tracks}


def _tidy(song_folder: Path, data: dict) -> None:
    """Delete take files no track uses any more (only inside Custom/)."""
    used = {tk["file"] for t in data["tracks"] for tk in t["takes"].values()} | \
        {t["full"]["file"] for t in data["tracks"] if t.get("full")}
    root = folder(song_folder)
    for f in root.rglob("*.wav"):
        if f.relative_to(root).as_posix() not in used:
            f.unlink()


def take_beats(song_folder: Path, rel: str, bpm: float) -> float:
    """How long a take is, in beats."""
    with wave.open(str(folder(song_folder) / rel)) as w:
        return w.getnframes() / w.getframerate() * bpm / 60


def save_take(song_folder: Path, track_id: str, label: str, wav: bytes) -> str:
    """Write an uploaded WAV take; returns its path relative to Custom/."""
    tid = re.sub(r"[^\w-]", "", track_id)[:20]
    if not tid:
        raise ValueError("bad track")
    if not wav.startswith(b"RIFF") or wav[8:12] != b"WAVE":
        raise ValueError("a take must be a WAV file")
    base = re.sub(r"[^\w .()&'+-]+", "_", label).strip(" .")[:60] or "take"
    d = folder(song_folder) / tid
    d.mkdir(parents=True, exist_ok=True)
    out, n = d / f"{base}.wav", 2
    while out.exists():
        out, n = d / f"{base} {n}.wav", n + 1
    shared.write_bytes(out, wav)
    try:
        with wave.open(str(out)) as w:
            if w.getnframes() <= 0:
                raise ValueError("the take is empty")
    except (wave.Error, EOFError, ValueError) as e:
        out.unlink()
        raise ValueError(f"couldn't read the take: {e}")
    return out.relative_to(folder(song_folder)).as_posix()


def clip_regions(song: si.Song, track: dict, placements: List[si.Placement],
                 mapping: Optional[Dict[str, Optional[str]]] = None) -> List[Tuple[dict, si.Placement]]:
    """For one track: (take, region) per arrangement part it plays in. The region
    is in the take's song time (src) and the set's time (dst), starting
    `pickup` beats early where the take and the part before allow it."""
    secs = si.source_sections(song)
    core_of = {i: name for name, idx in cores(song, mapping) for i in idx}
    index = {round(a, 6): i for i, (_, a, _) in enumerate(secs)}
    out: List[Tuple[dict, si.Placement]] = []
    last_end = float("-inf")
    for p in placements:
        i = index.get(round(p.src_start, 6))
        core = core_of.get(i) if i is not None else None
        if not core or core in track["skip"]:
            continue
        take = track["takes"].get(core)
        full = track.get("full")
        if take is None and full and full["start"] <= p.src_start and p.src_end <= full["end"] + 1e-6:
            take = {"file": full["file"], "start": full["start"], "section": i}     # this time through, as played
        if take is None or not 0 <= take["section"] < len(secs):
            continue
        a, b = secs[take["section"]][1], secs[take["section"]][2]
        length = min(b - a, p.src_end - p.src_start)
        pre = max(p.pre, p.xl)      # a crossfade into the part before plays here as a pre-fade
        # a pre-fade starts the take early (a bar, as far as it was recorded), fading in so it's full on the downbeat
        if pre and out:           # the part before gives up its last bar(s) to the pre-fade, as the stems do
            want = min(pre, a - take["start"])
            over = want - (p.dst_start - max(last_end, 0.0))
            prev = out[-1][1]
            if over > 0 and prev.src_end - prev.src_start > over:
                prev.src_end -= over
                prev.fade = min(prev.fade, prev.src_end - prev.src_start)
                last_end -= over
        head = min(max(track["pickup"], pre), a - take["start"], p.dst_start - max(last_end, 0.0))
        head = max(0.0, head) if not p.fade_in or pre else 0.0        # a plain fade-in starts on the downbeat
        if a + length <= take["start"]:
            continue
        r = si.Placement(track["name"], a - head, a + length, p.dst_start - head,
                         fade=p.fade, fade_in=max(p.fade_in, head if pre else 0.0))
        out.append((take, r))
        last_end = r.dst_end
    return out
