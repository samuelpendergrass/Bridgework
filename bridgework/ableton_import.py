"""Bringing a song into the Library from Ableton (Add song › From Ableton), or a set into a song as one of its
arrangements (Arrangements › Add Ableton set).

What's picked decides what happens, not where it came from:
- a MultiTracks download (its MultiTrack.als, or the .zip as downloaded): the whole download folder, under its own
  name (title, key and tempo are in it), artwork and all; a .zip is unzipped into the Library;
- any other set (made by hand): the set and the audio it plays, as below.

Only the set and the audio it plays are copied, keeping their places inside the set's project folder, so Live and
Bridgework find them as they did; nothing else around the .als comes along (a set saved on the Desktop doesn't bring
the Desktop). The picked set is never moved or changed. A set that plays audio from outside its project folder can't
be copied whole: Live's File › Collect All and Save gathers it in first.
"""
from __future__ import annotations

import os
import re
import shutil
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Dict, List, Optional

from . import als, scan, setaudio


def _als(path, zip_ok: bool = False) -> Path:
    p = Path(str(path or "").strip().strip("'\"")).expanduser()
    if p.suffix.lower() not in ((".als", ".zip") if zip_ok else (".als",)):
        raise ValueError(f"{p.name or 'That'} isn't an Ableton Live set (.als)" + (" or a MultiTracks .zip." if zip_ok else "."))
    if not p.is_file():
        raise ValueError(f"There's no file at {p}.")
    return p


# ---- a MultiTracks download: the whole folder ----------------------------------------------------------------

def _zip_download(z: zipfile.ZipFile, zname: str) -> tuple:
    """(the download's folder in the zip ("" when its files are at the top), the folder name it gets): the folder
    holding MultiTrack.als. None when the zip has no MultiTrack.als."""
    names = [n for n in z.namelist() if not n.startswith("__MACOSX/") and "/._" not in "/" + n]
    sets = sorted((n for n in names if n.rsplit("/", 1)[-1] == "MultiTrack.als"), key=lambda n: n.count("/"))
    if not sets:
        return None
    top = sets[0].rpartition("/")[0]
    return top, (top.rsplit("/", 1)[-1] if top else Path(zname).stem)


def _download_check(p: Path, lib: Path) -> Optional[dict]:
    """check() for a MultiTracks download (its MultiTrack.als or its .zip); None when it isn't one."""
    if p.suffix.lower() == ".zip":
        try:
            with zipfile.ZipFile(p) as z:
                got = _zip_download(z, p.name)
                if got is None:
                    return {"kind": "zip", "problem": "That .zip has no MultiTrack.als in it, so it isn't a MultiTracks download for Ableton Live."}
                top, folder = got
                pre = top + "/" if top else ""
                inner = [i for i in z.infolist() if i.filename.startswith(pre) and not i.is_dir()
                         and not i.filename.startswith("__MACOSX/")]
                return {"kind": "zip", "folder": folder, "files": len(inner), "bytes": sum(i.file_size for i in inner)}
        except zipfile.BadZipFile:
            return {"kind": "zip", "problem": "That .zip can't be opened."}
    if not scan.is_download(p.parent):
        return None
    files = [f for f in p.parent.rglob("*") if f.is_file() and not f.name.startswith(".")]
    return {"kind": "download", "folder": p.parent.name, "files": len(files), "bytes": sum(f.stat().st_size for f in files)}


def _safe_extract(z: zipfile.ZipFile, top: str, dest: Path) -> None:
    pre = top + "/" if top else ""
    for i in z.infolist():
        n = i.filename
        if not n.startswith(pre) or n.startswith("__MACOSX/") or "/._" in "/" + n:
            continue
        rel = n[len(pre):]
        if not rel or rel.startswith("/") or ".." in Path(rel).parts:
            continue
        out = dest / rel
        if i.is_dir():
            out.mkdir(parents=True, exist_ok=True)
            continue
        out.parent.mkdir(parents=True, exist_ok=True)
        with z.open(i) as src, open(out, "wb") as f:
            shutil.copyfileobj(src, f, 1 << 20)


def _add_download(p: Path, base: Path) -> Path:
    """The download folder (or the unzipped .zip) into `base`, under its own name. Returns the song's folder."""
    if p.suffix.lower() == ".zip":
        with zipfile.ZipFile(p) as z:
            top, name = _zip_download(z, p.name)
            dest = base / name
            if dest.exists():
                raise ValueError(f"There's already a folder called {name} here.")
            tmp = base / f".{name}.part"
            shutil.rmtree(tmp, ignore_errors=True)
            try:
                _safe_extract(z, top, tmp)
                tmp.rename(dest)
            except BaseException:
                shutil.rmtree(tmp, ignore_errors=True)
                raise
    else:
        src = p.parent
        dest = base / src.name
        if dest.exists():
            raise ValueError(f"There's already a folder called {src.name} here.")
        tmp = base / f".{src.name}.part"
        shutil.rmtree(tmp, ignore_errors=True)
        try:
            shutil.copytree(src, tmp, ignore=shutil.ignore_patterns(".*"))
            tmp.rename(dest)
        except BaseException:
            shutil.rmtree(tmp, ignore_errors=True)
            raise
    if not scan.is_download(dest):
        shutil.rmtree(dest, ignore_errors=True)
        raise ValueError("Bridgework couldn't find the download's MultiTrack.als after copying it.")
    return dest


def project_dir(p: Path) -> Path:
    """The folder the set's audio is kept under: its Live project (the folder it's saved in)."""
    return p.parent


def project_name(p: Path) -> str:
    """The folder it goes into: the Live project's own name, else "<set> Project" as Live names one."""
    d = project_dir(p)
    looks = (d / "Ableton Project Info").is_dir() or d.name.lower().endswith(" project")
    return d.name if looks else f"{p.stem} Project"


def song_title(p: Path) -> str:
    """A title to start from: "(C) Center 66bpm.als" -> "Center"."""
    n = re.sub(r"\([^)]*\)|\[[^\]]*\]", " ", p.stem)
    n = re.sub(r"\b\d+(\.\d+)?\s*bpm\b|\bproject\b", " ", n, flags=re.I)
    n = re.sub(r"\s+-\s+[A-G](?:#|b)?m?\s*$", " ", n)          # "Goodness Of God - E"
    return re.sub(r"\s+", " ", n).strip(" -_") or p.stem


def audio(p: Path) -> Dict[str, list]:
    """What the set plays: {"inside": [paths from its project folder], "outside": [full paths], "missing": [names]}."""
    base = project_dir(p).resolve()
    try:
        root = ET.fromstring(als.read_als(p))
    except (OSError, EOFError, ValueError, ET.ParseError) as e:
        raise ValueError(f"Couldn't read {p.name}: {e}")
    inside, outside, missing = {}, {}, {}
    for clip in root.iter("AudioClip"):
        rel, absolute = setaudio._file_ref(clip)
        if not rel and not absolute:
            continue
        hit = setaudio._locate(p.parent, p.parent, rel, absolute)
        if hit is None:
            missing[Path(rel or absolute).name] = 1
            continue
        f = Path(os.path.normpath(hit.resolve()))
        try:
            inside[f.relative_to(base).as_posix()] = f
        except ValueError:
            outside[f.as_posix()] = 1
    return {"inside": sorted(inside), "outside": sorted(outside), "missing": sorted(missing)}


def check(path, library: Path) -> dict:
    """What adding this set would bring: its title to start from, the audio it plays and how big that is, and
    anything that stops it (audio outside its project, audio missing, already in the Library). "kind": "download"
    (a MultiTracks download's set), "zip" (its .zip) or "ableton" (a set made by hand)."""
    p = _als(path, zip_ok=True)
    lib = Path(library).resolve()
    in_lib = lib in p.resolve().parents
    d = _download_check(p, lib)
    if d is not None:
        return dict({"path": str(p), "name": p.name, "title": d.get("folder", ""), "files": 0, "bytes": 0,
                     "in_library": in_lib, "problem": "", "warning": ""}, **d)
    a = audio(p)
    base = project_dir(p)
    size = p.stat().st_size + sum((base / r).stat().st_size for r in a["inside"] if (base / r).is_file())
    problem, warning = "", ""
    if a["outside"]:
        problem = (f"{len(a['outside'])} of the files it plays aren't in its project folder (like "
                   f"{Path(a['outside'][0]).name}). Open the set in Live and use File › Collect All and Save, then pick it again.")
    elif not a["inside"]:
        problem = "This set doesn't play any audio files."
    if a["missing"] and not problem:        # silent in Live too (often a track that's turned off): it still comes in
        warning = (f"{len(a['missing'])} of the files it names can't be found (like {a['missing'][0]}); "
                   "those clips stay silent, as they are in Live now.")
    return {"kind": "ableton", "path": str(p), "name": p.name, "title": song_title(p), "project": project_name(p),
            "files": len(a["inside"]), "bytes": size, "in_library": in_lib, "problem": problem, "warning": warning}


def _copy(p: Path, dest: Path) -> Path:
    """The set and the audio it plays, into `dest` (made here), at the same places. Returns the set's copy."""
    a = audio(p)
    if a["outside"] or not a["inside"]:
        raise ValueError(check(p, Path("/"))["problem"])
    base = project_dir(p)
    tmp = dest.with_name(f".{dest.name}.part")
    if tmp.exists():
        shutil.rmtree(tmp)
    try:
        for r in a["inside"]:
            (tmp / r).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(base / r, tmp / r)
        rel_set = p.resolve().relative_to(base.resolve())
        (tmp / rel_set).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(p, tmp / rel_set)
        tmp.rename(dest)
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    return dest / rel_set


def _name_ok(name: str) -> str:
    name = re.sub(r"\s+", " ", str(name or "")).strip()
    if not name:
        raise ValueError("Give the song a title.")
    if re.search(r'[/\\:*?"<>|]', name) or name.startswith("."):
        raise ValueError("A title can't contain / \\ : * ? \" < > | or start with a dot.")
    return name[:80]


def add_song(library: Path, path, title: str, parent: str = "") -> Path:
    """A new song in the Library from Ableton: a MultiTracks download (its set or its .zip) as its whole folder, under
    its own name; a set made by hand as Library/<parent>/<title>/<project>/<set>.als with its audio. Returns the
    song's folder."""
    p = _als(path, zip_ok=True)
    lib = Path(library)
    if lib.resolve() in p.resolve().parents:
        raise ValueError("That's already in the Library.")
    base = (lib / parent).resolve() if parent else lib.resolve()
    if lib.resolve() not in (base, *base.parents) or not base.is_dir():
        raise ValueError("Not a Library folder.")
    d = _download_check(p, lib.resolve())
    if d is not None:
        if d.get("problem"):
            raise ValueError(d["problem"])
        return _add_download(p, base)
    folder = base / _name_ok(title)
    if folder.exists():
        raise ValueError(f"There's already a folder called {folder.name} here.")
    folder.mkdir()
    try:
        _copy(p, folder / project_name(p))
    except BaseException:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    if scan.classify(folder).kind != "projects":
        shutil.rmtree(folder, ignore_errors=True)
        raise ValueError("Bridgework couldn't read that set as a song: its Guide needs to be cut into sections.")
    return folder


# ---- a set as one of a song's arrangements (Arrangements › Add Ableton set) ----------------------------------

def _song_audio(p: Path, song: Path) -> Dict[str, list]:
    """Like `audio`, but files the song's own folder already has (a set that plays the download's stems) are fine
    where they are: {"inside", "song", "outside", "missing"}."""
    a = audio(p)
    song = Path(song).resolve()
    keep, out = [], []
    for f in a["outside"]:
        (keep if song in Path(f).parents else out).append(f)
    return dict(a, song=keep, outside=out)


def check_set(song: Path, path) -> dict:
    """What adding this set to the song would bring, and anything that stops it."""
    p = _als(path)
    song = Path(song)
    a = _song_audio(p, song)
    base = project_dir(p)
    size = p.stat().st_size + sum((base / r).stat().st_size for r in a["inside"] if (base / r).is_file())
    problem, warning = "", ""
    if song.resolve() in p.resolve().parents:
        problem = "That set is already in this song's folder."
    elif a["outside"]:
        problem = (f"{len(a['outside'])} of the files it plays aren't in its project folder or this song's (like "
                   f"{Path(a['outside'][0]).name}). Open the set in Live and use File › Collect All and Save, then pick it again.")
    elif not a["inside"] and not a["song"]:
        problem = "This set doesn't play any audio files."
    if a["missing"] and not problem:
        warning = (f"{len(a['missing'])} of the files it names can't be found (like {a['missing'][0]}); "
                   "those clips stay silent, as they are in Live now.")
    return {"path": str(p), "name": p.name, "arrangement": song_title(p), "files": len(a["inside"]) + len(a["song"]),
            "bytes": size, "problem": problem, "warning": warning}


def add_set(song: Path, path, name: str = "") -> dict:
    """Copy the set (and the audio it plays from its own project) into the song's Sets/ folder, and make it an
    arrangement: a new one named `name`, or another key of the arrangement whose sections it shares.
    Returns {"set": its path in the song, "arrangement": the arrangement it plays as, "joined": bool}."""
    from . import setsong, song_import as si
    p = _als(path)
    song = Path(song)
    c = check_set(song, p)
    if c["problem"]:
        raise ValueError(c["problem"])
    sets = song / setsong.SETS
    sets.mkdir(exist_ok=True)
    dest, n = sets / project_name(p), 2
    while dest.exists():
        dest, n = sets / f"{project_name(p)} {n}", n + 1
    a = _song_audio(p, song)
    if a["inside"]:
        copied = _copy(p, dest)
    else:                                    # plays only the song's own files: the set alone
        dest.mkdir()
        copied = dest / p.name
        shutil.copy2(p, copied)
    rel = copied.relative_to(song).as_posix()
    title = re.sub(r"\s+", " ", str(name or "")).strip()[:60] or song_title(p)
    setsong.sync(song, {rel: title}, named=True)
    for arr in si.load_settings(song).get("arrangements") or []:
        group = setsong.layout_of(song, arr["set"]) if isinstance(arr, dict) and arr.get("set") else None
        members = [r for r, _ in group["sets"]] if group else [arr.get("set")] if isinstance(arr, dict) else []
        if rel in members:
            return {"set": rel, "arrangement": arr["name"], "joined": arr["set"] != rel}
    try:
        first = setsong.layouts(song)[0]["sets"]
    except (IndexError, OSError, ValueError):
        first = []
    if any(r == rel for r, _ in first):      # its sections are the song's own: another key of the song itself
        return {"set": rel, "arrangement": "", "joined": True}
    shutil.rmtree(dest, ignore_errors=True)         # our own copy of a moment ago; the picked set is untouched
    raise ValueError("Bridgework couldn't read sections from that set: its Guide needs to be cut into sections.")

