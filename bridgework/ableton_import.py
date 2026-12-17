"""Bringing an Ableton set made by hand into the Library (Add song › Ableton song), or into a song as one of its
arrangements (Arrangements › Add Ableton set).

Only the set and the audio it plays are copied, keeping their places inside the set's project folder, so Live and
Bridgework find them as they did; nothing else around the .als comes along (a set saved on the Desktop doesn't bring
the Desktop). The picked set is never moved or changed. A set that plays audio from outside its project folder can't
be copied whole: Live's File › Collect All and Save gathers it in first.
"""
from __future__ import annotations

import os
import re
import shutil
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Dict, List, Optional

from . import als, scan, setaudio


def _als(path) -> Path:
    p = Path(str(path or "").strip().strip("'\"")).expanduser()
    if p.suffix.lower() != ".als":
        raise ValueError(f"{p.name or 'That'} isn't an Ableton Live set (.als).")
    if not p.is_file():
        raise ValueError(f"There's no set at {p}.")
    return p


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
    anything that stops it (audio outside its project, audio missing, already in the Library)."""
    p = _als(path)
    a = audio(p)
    base = project_dir(p)
    size = p.stat().st_size + sum((base / r).stat().st_size for r in a["inside"] if (base / r).is_file())
    lib = Path(library).resolve()
    in_lib = lib in p.resolve().parents
    problem, warning = "", ""
    if a["outside"]:
        problem = (f"{len(a['outside'])} of the files it plays aren't in its project folder (like "
                   f"{Path(a['outside'][0]).name}). Open the set in Live and use File › Collect All and Save, then pick it again.")
    elif not a["inside"]:
        problem = "This set doesn't play any audio files."
    if a["missing"] and not problem:        # silent in Live too (often a track that's turned off): it still comes in
        warning = (f"{len(a['missing'])} of the files it names can't be found (like {a['missing'][0]}); "
                   "those clips stay silent, as they are in Live now.")
    return {"path": str(p), "name": p.name, "title": song_title(p), "project": project_name(p),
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
    """A new song in the Library from an Ableton set: Library/<parent>/<title>/<project>/<set>.als and its audio.
    Returns the song's folder."""
    p = _als(path)
    lib = Path(library)
    if lib.resolve() in p.resolve().parents:
        raise ValueError("That set is already in the Library.")
    base = (lib / parent).resolve() if parent else lib.resolve()
    if lib.resolve() not in (base, *base.parents) or not base.is_dir():
        raise ValueError("Not a Library folder.")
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
