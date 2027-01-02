"""The song's tracks (the Tracks tab): audio laid over the song, each with a role.

ROLES: "reference" (the recording the song is matched to: one per song, always a file), "harmony" and
"instrument". A track is either RECORDED here (takes, below) or a FILE added from disk (an MP3, WAV or
AIFF in the song's folder), lined up with the song like the reference always was: one `offset`, `marks`
(its own tempo) or a section `map` ([song beat from, to, file seconds at from, at to], null where the file
doesn't have that part). A file track:

    {"id": "ref", "name": "Reference", "role": "reference", "file": "Bridgework/Reference/Album.wav",
     "offset": 1.2, "marks": [...], "map": [...], "map_auto": {...}, "key": "A", "in_set": true, "aux": null}

The Reference used to live in Bridgework/song.json as "reference"; `load` moves it here once.

Recorded tracks: parts recorded in the song editor (harmonies, a house bass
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
ROLES = ("reference", "harmony", "instrument")
REF_ID = "ref"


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
    data = {"tracks": []}
    if p.exists():
        try:
            data = clean(shared.upgrade(p, json.loads(p.read_text())), song_folder)
        except (ValueError, OSError):
            data = {"tracks": []}
    return _take_old_reference(song_folder, data)


def _take_old_reference(song_folder: Path, data: dict) -> dict:
    """Once per song: the Reference kept in song.json ("reference") becomes the track with the Reference role."""
    cur = si.load_settings(song_folder)
    if "reference" not in cur:
        return data
    old = cur.pop("reference")
    si.save_settings(song_folder, cur)
    # Bridgework no longer writes it there, so what's there is newer than the tracks (an older copy of the app):
    # it replaces the Reference track; an empty one ({}) means the reference was removed.
    was = next((t for t in data["tracks"] if t["role"] == "reference"), None)
    rest = [t for t in data["tracks"] if t is not was]
    if isinstance(old, dict) and old.get("file"):
        rest = [t for t in rest if t.get("file") != Path(str(old["file"])).as_posix()]
        new = dict(old, id=(was or {}).get("id") or REF_ID, role="reference",
                   name=str(old.get("name") or "Reference"))
        return save(song_folder, {"tracks": [new] + rest})
    if was is not None and isinstance(old, dict):
        return save(song_folder, {"tracks": rest})
    return data


def _file_track(t: dict) -> dict:
    """The fields a file track keeps, checked (the old reference's shape)."""
    out = {"file": Path(str(t["file"])).as_posix(), "offset": round(float(t.get("offset") or 0.0), 4)}
    marks = si.clean_marks(t.get("marks"))
    if marks:
        out["marks"] = [list(m) for m in marks]
    m = si.clean_ref_map(t.get("map"))
    if m:
        out["map"] = [list(x) for x in m]
        if isinstance(t.get("map_auto"), dict) and t["map_auto"]:
            out["map_auto"] = t["map_auto"]
    return dict(t, **out)


def reference(song_folder: Path) -> dict:
    """The song's reference recording in the shape the builds use: {file, offset, marks?, map?, map_auto?,
    length_ok?, in_set, name, aux, key}, or {} when no track has the Reference role."""
    for t in load(song_folder)["tracks"]:
        if t["role"] == "reference" and t.get("file"):
            return as_reference(t)
    return {}


def as_reference(t: dict) -> dict:
    """A file track as the reference shape (its name is the Live track's name)."""
    keep = ("file", "offset", "marks", "map", "map_auto", "length_ok", "in_set", "aux")
    return {**{k: t[k] for k in keep if k in t}, "name": t["name"], "key": t.get("key") or None}


def set_reference(song_folder: Path, ref: Optional[dict]) -> dict:
    """Make `ref` (the reference shape, or {} / None for none) the song's Reference track. The track keeps
    its id; a file track added for another role that now becomes the reference takes the role."""
    data = load(song_folder)
    tracks = data["tracks"]
    at = next((i for i, t in enumerate(tracks) if t["role"] == "reference"), None)
    if not ref or not ref.get("file"):
        if at is not None:
            tracks.pop(at)
        return save(song_folder, {"tracks": tracks})
    same = next((i for i, t in enumerate(tracks) if t.get("file") == ref["file"] and i != at), None)
    if same is not None and at is not None:
        tracks.pop(at)                     # the file was already a track: it takes over as the reference
        at = same if same < at else same - 1
    elif same is not None:
        at = same
    base = tracks[at] if at is not None else {"id": REF_ID}
    new = dict(base, **{k: v for k, v in ref.items() if k != "name"}, role="reference",
               name=(str(ref.get("name") or base.get("name") or "Reference").strip() or "Reference")[:60])
    for k in ("marks", "map", "map_auto", "length_ok"):
        if k not in ref:
            new.pop(k, None)
    if at is None:
        tracks.insert(0, new)
    else:
        tracks[at] = new
    return save(song_folder, {"tracks": tracks})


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
        name = (re.sub(r"\s+", " ", str(t.get("name") or "")).strip() or "Custom track")[:60]
        file = _song_file(song_folder, t.get("file"))
        role = t.get("role") if t.get("role") in ROLES else ("harmony" if si.is_vocal(name) else "instrument")
        if role == "reference" and (not file or any(x["role"] == "reference" for x in tracks)):
            role = "harmony" if si.is_vocal(name) else "instrument"      # one reference, and only a file can be it
        common = {
            "id": tid, "name": name, "role": role,
            "key": str(t.get("key") or "") if re.fullmatch(r"[A-G][b#]?m?", str(t.get("key") or "")) else "",
            "in_set": bool(t.get("in_set", True)),
            "aux": si.canon_aux(si.AUX_ALIASES.get(t.get("aux"), t.get("aux"))),
            # the rehearsal part picked by hand ("" = none); without it the name decides
            **({"rehearsal": str(t["rehearsal"])[:30]} if isinstance(t.get("rehearsal"), str) else {}),
        }
        if file:
            tracks.append(_file_track(dict(common, file=file,
                                           # someone said the reference's length is right as it is: don't ask again
                                           **({"length_ok": True} if role == "reference" and t.get("length_ok") else {}),
                                           **{k: t[k] for k in ("offset", "marks", "map", "map_auto") if k in t})))
            continue
        tracks.append(dict(common, **{
            "pickup": pickup if pickup in PICKUPS else 0.0,
            "skip": sorted({str(x)[:80] for x in (t.get("skip") or [])}),
            "takes": takes,
            **({"full": full} if full else {}),
        }))
    tracks.sort(key=lambda x: x["role"] != "reference")          # the reference first
    return {"tracks": tracks}


def _song_file(song_folder: Path, rel) -> Optional[str]:
    """An added file's path inside the song's folder (not its MultiTracks stems), or None."""
    if not isinstance(rel, str) or not rel or rel.startswith(("/", "\\")) or ".." in Path(rel).parts:
        return None
    for old in si.OLDER_OUTPUT_FOLDERS:              # a path saved under an earlier folder name
        if rel.startswith(old + "/"):
            rel = si.OUTPUT_FOLDER + rel[len(old):]
    if Path(rel).parts[:1] == ("MultiTracks",):
        return None
    return Path(rel).as_posix()


def files(data: dict) -> list:
    """The added files that aren't the Reference."""
    return [t for t in data["tracks"] if t.get("file") and t["role"] != "reference"]


def _new_id(tracks: list, song_folder: Path) -> str:
    """An id no track has, nor a mix: a mix keeps a custom track's level by its id, also after the track is gone."""
    taken = {t["id"] for t in tracks} | {k[len(si.CUSTOM_MIX):] for m in si.load_settings(song_folder).get("mixes") or []
                                         if isinstance(m, dict) for k in m.get("tracks") or {} if k.startswith(si.CUSTOM_MIX)}
    n = 1
    while f"t{n}" in taken:
        n += 1
    return f"t{n}"


def add_file(song_folder: Path, rel: str, name: str, role: str) -> str:
    """An added file as a new track (not the Reference: that's set with `set_reference`). Returns its id."""
    data = load(song_folder)
    tid = _new_id(data["tracks"], song_folder)
    role = role if role in ("harmony", "instrument") else ("harmony" if si.is_vocal(name) else "instrument")
    data["tracks"].append({"id": tid, "name": name, "role": role, "file": rel, "offset": 0.0,
                           "in_set": Path(rel).suffix.lower() in si.IN_SET})
    save(song_folder, data)
    return tid


EDITABLE = ("name", "key", "in_set", "aux", "rehearsal", "offset", "marks", "map", "map_auto")


def update(song_folder: Path, tid: str, fields: dict) -> dict:
    """Change a track's settings (EDITABLE; the lining up only for a file). Role: `set_role`."""
    data = load(song_folder)
    t = next((x for x in data["tracks"] if x["id"] == tid), None)
    if t is None:
        raise ValueError("That track isn't in the song any more.")
    for k in EDITABLE:
        if k in fields:
            if k in ("offset", "marks", "map", "map_auto") and not t.get("file"):
                continue
            if fields[k] is None and k in ("marks", "map", "map_auto"):
                t.pop(k, None)
            else:
                t[k] = fields[k]
    if "marks" in fields and not fields.get("marks"):
        t.pop("marks", None)
    if "map" in fields and not fields.get("map"):
        t.pop("map", None)
        t.pop("map_auto", None)
    return save(song_folder, data)


def set_role(song_folder: Path, tid: str, role: str) -> dict:
    """A track's role. Only a file can be the Reference; the one that was steps down to harmony or
    instrument (by its name) and stays a track."""
    if role not in ROLES:
        raise ValueError("Pick Reference, Harmony or Instrument.")
    data = load(song_folder)
    t = next((x for x in data["tracks"] if x["id"] == tid), None)
    if t is None:
        raise ValueError("That track isn't in the song any more.")
    if role == "reference":
        if not t.get("file"):
            raise ValueError("Only an added file can be the reference: a recorded track is in pieces, one per section.")
        for x in data["tracks"]:
            if x["role"] == "reference" and x is not t:
                x["role"] = "harmony" if si.is_vocal(x["name"]) else "instrument"
    t["role"] = role
    return save(song_folder, data)


def remove(song_folder: Path, tid: str) -> Optional[dict]:
    """Take a track out of the song; returns it (None if it wasn't there). Its takes go with it."""
    data = load(song_folder)
    t = next((x for x in data["tracks"] if x["id"] == tid), None)
    if t is not None:
        save(song_folder, {"tracks": [x for x in data["tracks"] if x is not t]})
    return t


def recorded(data: dict) -> list:
    """The tracks recorded here (not files)."""
    return [t for t in data["tracks"] if not t.get("file")]


def _tidy(song_folder: Path, data: dict) -> None:
    """Delete take files no track uses any more (only inside Custom/)."""
    rec = recorded(data)
    used = {tk["file"] for t in rec for tk in t["takes"].values()} | {t["full"]["file"] for t in rec if t.get("full")}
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
    for p in si.swapped(placements):
        # where in its section this starts: 0, but for a part with bars borrowed from elsewhere (its pieces)
        i = index.get(round(p.src_start, 6))
        if i is None:
            i = next((k for k, (_, x, y) in enumerate(secs) if x - 1e-6 <= p.src_start < y - 1e-6), None)
        into = p.src_start - secs[i][1] if i is not None else 0.0
        core = core_of.get(i) if i is not None else None
        if not core or core in track["skip"] or p.no_vocals and track.get("role") == "harmony":
            continue
        take = track["takes"].get(core)
        full = track.get("full")
        if take is None and full and full["start"] <= p.src_start and p.src_end <= full["end"] + 1e-6:
            take = {"file": full["file"], "start": full["start"], "section": i}     # this time through, as played
        if take is None or not 0 <= take["section"] < len(secs):
            continue
        a, b = secs[take["section"]][1] + into, secs[take["section"]][2]
        if a >= b - 1e-6:
            continue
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
        head = min(max(track["pickup"] if into < 1e-6 else 0.0, pre), a - take["start"], p.dst_start - max(last_end, 0.0))
        head = max(0.0, head) if not p.fade_in or pre else 0.0        # a plain fade-in starts on the downbeat
        if a + length <= take["start"]:
            continue
        r = si.Placement(track["name"], a - head, a + length, p.dst_start - head,
                         fade=p.fade, fade_in=max(p.fade_in, head if pre else 0.0))
        out.append((take, r))
        last_end = r.dst_end
    return out
