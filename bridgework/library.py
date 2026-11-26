"""Song and folder IDs, borrowing, and catching copies of songs.

A song lives in exactly one real folder of the Library (Finder and Google Drive show the same).
It can also be *borrowed* into other folders: those folders show it, but nothing is copied.

    <song>/Bridgework/library.json     {"id": ..., "at": <where it was last seen>, "borrowed": [<folder id>, ...], "distinct": [<song id>, ...]}
    <organizing folder>/.bridgework-folder.json     {"id": ...}

IDs are made the first time the Library is read. Because they live inside the folders, they
move and rename with them in Finder, so a borrow survives the folder being renamed or moved,
and a Finder copy of a song carries the original's id: that's how copies are caught. "at" is
where the song was last seen; a copy still says where the original is, which tells the two apart
(Finder keeps the creation date when it copies, so dates can't).

A song in the Library twice (the same id, or the same title, artist and version) is a copy.
Bridgework doesn't keep copies: the copy goes to <Tracks>/_Deleted Songs/ and the song is
borrowed into the folder the copy was in instead. Two songs with the same name that really are
different can be marked so ("distinct").
"""
from __future__ import annotations

import json
import os
import uuid
from pathlib import Path
from typing import Dict, List, Optional

from . import shared
from . import song_import as si

SONG_FILE = "library.json"
FOLDER_FILE = ".bridgework-folder.json"
DELETED_SONGS = "_Deleted Songs"


def _read(p: Path) -> dict:
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _new_id() -> str:
    return uuid.uuid4().hex[:12]


# ---- songs ---------------------------------------------------------------------------

def song_file(folder: Path) -> Path:
    return Path(folder) / si.OUTPUT_FOLDER / SONG_FILE


def song_info(folder: Path) -> dict:
    d = _read(song_file(folder))
    return {"id": str(d.get("id") or ""), "at": str(d.get("at") or ""),
            "borrowed": [str(x) for x in d.get("borrowed") or [] if x],
            "distinct": [str(x) for x in d.get("distinct") or [] if x]}


def save_song_info(folder: Path, info: dict) -> None:
    p = song_file(folder)
    p.parent.mkdir(parents=True, exist_ok=True)
    keep = {k: v for k, v in _read(p).items() if k not in ("id", "at", "borrowed", "distinct")}
    shared.write_json(p, dict(keep, id=info["id"], at=info.get("at") or "", borrowed=list(dict.fromkeys(info.get("borrowed") or [])),
                              distinct=list(dict.fromkeys(info.get("distinct") or []))))


def song_id(folder: Path) -> str:
    """The song's id, made (and saved in the song's folder) the first time it's asked for."""
    info = song_info(folder)
    if not info["id"]:
        if not (Path(folder) / si.OUTPUT_FOLDER).exists() and \
                any((Path(folder) / n).is_dir() for n in si.OLDER_OUTPUT_FOLDERS):
            return ""          # its folder from an older name of the app hasn't moved yet: don't start a new one beside it
        info["id"] = _new_id()
        try:
            save_song_info(folder, info)
        except (OSError, shared.NewerFormat):
            return ""
    return info["id"]


# ---- folders -------------------------------------------------------------------------

def folder_id(folder: Path) -> str:
    p = Path(folder) / FOLDER_FILE
    fid = str(_read(p).get("id") or "")
    if not fid:
        fid = _new_id()
        try:
            shared.write_json(p, {"id": fid})
        except (OSError, shared.NewerFormat):
            return ""
    return fid


def folder_map(library: Path, folders: List[Path]) -> Dict[str, str]:
    """folder id -> the folder's path inside the Library."""
    lib = Path(library).resolve()
    out = {}
    for f in folders:
        fid = folder_id(f)
        if fid and fid not in out:            # a Finder copy of a folder carries the same id: the first one wins
            out[fid] = Path(f).resolve().relative_to(lib).as_posix()
    return out


def _within(path: str, folder: str) -> bool:
    """Is `path` (a song's group) `folder` or inside it?"""
    return path == folder or path.startswith(folder + "/")


def borrowed_paths(info: dict, fmap: Dict[str, str], group: str) -> List[str]:
    """The folders a song is borrowed into (paths), leaving out ones that are gone and
    ones it already shows in because it lives there."""
    out = []
    for fid in info["borrowed"]:
        p = fmap.get(fid)
        if p is not None and not _within(group, p) and p not in out:
            out.append(p)
    return sorted(out, key=str.lower)


def borrow(library: Path, song: Path, to: Path) -> bool:
    """Show `song` in folder `to` too. False if it's already there."""
    lib = Path(library).resolve()
    group = Path(song).resolve().parent.relative_to(lib).as_posix()
    group = "" if group == "." else group
    target = Path(to).resolve().relative_to(lib).as_posix()
    if _within(group, target):
        return False
    info = song_info(song)
    info["id"] = info["id"] or _new_id()
    fid = folder_id(to)
    if not fid:
        raise ValueError(f"Couldn't mark the folder {Path(to).name}.")
    if fid in info["borrowed"]:
        return False
    info["borrowed"].append(fid)
    save_song_info(song, info)
    return True


def give_back(song: Path, folder: Path) -> bool:
    """Stop showing a borrowed song in `folder` (Return). The song itself isn't touched."""
    fid = _read(Path(folder) / FOLDER_FILE).get("id")
    info = song_info(song)
    if not fid or fid not in info["borrowed"]:
        return False
    info["borrowed"] = [x for x in info["borrowed"] if x != fid]
    save_song_info(song, info)
    return True


def after_move(song: Path) -> None:
    """A song moved into a folder it was borrowed into lives there now: drop that borrow."""
    fid = _read(Path(song).parent / FOLDER_FILE).get("id")
    info = song_info(song)
    if fid and fid in info["borrowed"]:
        info["borrowed"] = [x for x in info["borrowed"] if x != fid]
        save_song_info(song, info)


# ---- copies --------------------------------------------------------------------------

def _born(folder: Path) -> float:
    st = Path(folder).stat()
    return getattr(st, "st_birthtime", None) or st.st_ctime


def _name_key(parts: dict) -> tuple:
    return (parts["title"].strip().lower(), parts["artist"].strip().lower(), parts["version"].strip().lower())


def _our_files(folder: Path) -> Dict[str, int]:
    """What Bridgework made in a song (names and sizes), to tell whether a copy has edits of its own."""
    base = Path(folder) / si.OUTPUT_FOLDER
    out = {}
    for dirpath, _dirs, files in os.walk(base):
        for n in files:
            if n in (SONG_FILE, shared.LOCK_FILE, shared.REQUEST_FILE) or n.startswith("."):
                continue
            p = Path(dirpath) / n
            try:
                out[p.relative_to(base).as_posix()] = p.stat().st_size
            except OSError:
                pass
    return out


def duplicates(library: Path, songs: List[Path], parts) -> List[dict]:
    """Songs that are in the Library twice. Each entry: the copy, the song it's a copy of
    (the older one), why ("copy": the same id, i.e. copied in Finder or Drive; "same": the same
    title, artist and version), and whether the copy has its own edits."""
    lib = Path(library).resolve()
    rel = lambda f: Path(f).resolve().relative_to(lib).as_posix()
    infos = {f: song_info(f) for f in songs}
    seen, out = set(), []

    def add(group: List[Path], why: str):
        group = sorted(group, key=lambda f: (infos[f]["at"] != rel(f), _born(f), rel(f).lower()))
        keep = group[0]
        mine = _our_files(keep)
        for c in group[1:]:
            if c in seen:
                continue
            seen.add(c)
            out.append({"copy": rel(c), "of": rel(keep), "why": why, "differs": _our_files(c) != mine})

    by_id: Dict[str, List[Path]] = {}
    for f, i in infos.items():
        if i["id"]:
            by_id.setdefault(i["id"], []).append(f)
    for g in by_id.values():
        if len(g) > 1:
            add(g, "copy")
        elif infos[g[0]]["at"] != rel(g[0]):           # moved (or new): remember where it is now
            infos[g[0]]["at"] = rel(g[0])
            try:
                save_song_info(g[0], infos[g[0]])
            except (OSError, shared.NewerFormat):
                pass

    by_name: Dict[tuple, List[Path]] = {}
    for f in songs:
        if f not in seen:
            by_name.setdefault(_name_key(parts(f)), []).append(f)

    def apart(a: Path, b: Path) -> bool:            # marked as really different songs
        ia, ib = infos[a], infos[b]
        return bool(ia["id"] and ib["id"]) and (ib["id"] in ia["distinct"] or ia["id"] in ib["distinct"])

    for g in by_name.values():
        if len(g) < 2:
            continue
        g = sorted(g, key=lambda f: (_born(f), rel(f).lower()))
        for i, c in enumerate(g[1:], 1):
            keep = next((k for k in g[:i] if k not in seen and not apart(k, c)), None)
            if keep is not None and c not in seen:
                seen.add(c)
                out.append({"copy": rel(c), "of": rel(keep), "why": "same", "differs": _our_files(c) != _our_files(keep)})
    return out


def mark_distinct(a: Path, b: Path) -> None:
    """Two songs with the same name that really are different songs (different versions)."""
    ia, ib = song_info(a), song_info(b)
    ia["id"] = ia["id"] or _new_id()
    ib["id"] = ib["id"] or _new_id()
    if ia["id"] == ib["id"]:
        raise ValueError("These are the same song copied: one has to go.")
    ia["distinct"].append(ib["id"])
    ib["distinct"].append(ia["id"])
    save_song_info(a, ia)
    save_song_info(b, ib)


def deleted_dir(root: Path) -> Path:
    return Path(root) / DELETED_SONGS


def remove_copy(root: Path, library: Path, keep: Path, copy: Path) -> dict:
    """Keep `keep`; borrow it into the folder `copy` was in (and wherever `copy` was borrowed),
    then move `copy` to <Tracks>/_Deleted Songs/. Returns where the copy went."""
    lib = Path(library).resolve()
    keep, copy = Path(keep).resolve(), Path(copy).resolve()
    if keep == copy:
        raise ValueError("Pick two different songs.")
    ci, ki = song_info(copy), song_info(keep)
    ki["id"] = ki["id"] or ci["id"] or _new_id()
    ki["borrowed"] += [x for x in ci["borrowed"] if x not in ki["borrowed"]]
    ki["distinct"] += [x for x in ci["distinct"] if x not in ki["distinct"]]
    save_song_info(keep, ki)
    if copy.parent != lib:
        borrow(lib, keep, copy.parent)
    after_move(keep)
    dest_dir = deleted_dir(root)
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest, n = dest_dir / copy.name, 2
    while dest.exists():
        dest, n = dest_dir / f"{copy.name} {n}", n + 1
    copy.rename(dest)
    return {"moved_to": str(dest)}
