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

from . import arrange, shared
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


def folder_pco(folder: Path) -> str:
    """What a Library folder stands for in Planning Center ("" = nothing): a folder's id, or
    "st:<id>" for a service type."""
    return str(_read(Path(folder) / FOLDER_FILE).get("pco") or "")


def link_pco(folder: Path, pco_id: str) -> None:
    p = Path(folder) / FOLDER_FILE
    d = {k: v for k, v in _read(p).items() if k != "format"}
    d.setdefault("id", _new_id())
    d["pco"] = str(pco_id)
    shared.write_json(p, d)


def pco_folder(library: Path, folders: List[Path], pco_id: str, name: str, parents: List[str]) -> Path:
    """The Library folder for a Planning Center folder, made if needed. Only folders that were
    added exist: no parent folders are made, and each one sits at the top of the Library. A
    folder already linked to it is used wherever it is; an unlinked folder with its name is linked.
    When the name is taken, the parents' names go in brackets: "Students (North Campus)".
    `parents`: the Planning Center parents' names, nearest first."""
    lib = Path(library).resolve()
    for f in folders:
        if folder_pco(f) == str(pco_id):
            return Path(f).resolve()
    clean = lambda n: n.replace("/", "-").replace(":", "-").strip().strip(".") or "Folder"
    tries = [clean(name)] + [f"{clean(name)} ({' - '.join(clean(p) for p in reversed(parents[:i]))})"
                             for i in range(1, len(parents) + 1)]
    for n in tries:
        d = lib / n
        if not d.exists():
            d.mkdir()
        elif not d.is_dir() or si.is_song(d) or folder_pco(d) not in ("", str(pco_id)):
            continue
        link_pco(d, pco_id)
        return d
    raise ValueError(f"There's already a folder called {tries[-1]} in the Library.")


AUTO_WEEKS = 4


def folder_settings(folder: Path) -> dict:
    d = _read(Path(folder) / FOLDER_FILE)
    try:
        weeks = max(1, min(26, int(d.get("weeks") or AUTO_WEEKS)))
    except (TypeError, ValueError):
        weeks = AUTO_WEEKS
    mode = d.get("mode") if d.get("mode") in MODES else "broadcast"
    return {"auto": bool(d.get("auto")), "weeks": weeks, "mode": mode, "short": str(d.get("short") or "")[:SHORT_MAX]}


SHORT_MAX = 4                               # letters in a folder's acronym, for the collapsed sidebar
MODES = ("broadcast", "decode", "free")     # how the folder's services' bumper time is judged


def set_folder_auto(folder: Path, on: bool = None, weeks: int = None, mode: str = None,
                    short: str = None) -> None:
    """Whether new Planning Center plans in this folder become services by themselves, and how
    many weeks ahead; its mode: Broadcast, Decode or Free; and its acronym for the collapsed
    sidebar ("" = made from its name). Shared by every Mac."""
    p = Path(folder) / FOLDER_FILE
    d = {k: v for k, v in _read(p).items() if k != "format"}
    d.setdefault("id", _new_id())
    if on is not None:
        d["auto"] = bool(on)
    if weeks is not None:
        d["weeks"] = max(1, min(26, int(weeks)))
    if mode is not None:
        if mode not in MODES:
            raise ValueError("Pick Broadcast, Decode or Free.")
        d["mode"] = mode
    if short is not None:
        short = " ".join(short.split())
        if len(short) > SHORT_MAX:
            raise ValueError(f"An acronym can be up to {SHORT_MAX} characters.")
        d["short"] = short
    shared.write_json(p, d)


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


def added(folder: Path) -> int:
    """When a song came into the Library (seconds): when its folder was made, which moving or renaming it keeps. 0 when the drive doesn't say."""
    try:
        return max(0, int(_born(folder)))
    except OSError:
        return 0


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


def duplicates(library: Path, songs: List[Path], parts, known: dict = None) -> List[dict]:
    """Songs that are in the Library twice. Each entry: the copy, the song it's a copy of
    (the older one), why ("copy": the same id, i.e. copied in Finder or Drive; "same": the same
    title, artist and version), and whether the copy has its own edits."""
    lib = Path(library).resolve()
    rel = lambda f: Path(f).resolve().relative_to(lib).as_posix()
    infos = {f: (known or {}).get(f) or song_info(f) for f in songs}      # `known`: ids the Library cache has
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

    # a folder of Live projects (setsong) and another song of the same title: the projects may be arrangements
    # of it ("Add as arrangements" in the Compare window)
    from . import setsong
    titles: Dict[str, List[Path]] = {}
    for f in songs:
        titles.setdefault(setsong.title_key(parts(f)["title"]), []).append(f)
    for f in songs:
        if f in seen or not setsong.is_set_song(f):
            continue
        # (not another recording nested in its own folder: that's a separate version by design)
        keep = next((k for k in sorted(titles.get(setsong.title_key(parts(f)["title"]), []), key=lambda x: (_born(x), rel(x).lower()))
                     if k != f and not apart(k, f) and not setsong.is_set_song(k) and Path(f) not in Path(k).parents), None)
        if keep is not None:
            seen.add(f)
            out.append({"copy": rel(f), "of": rel(keep), "why": "sets", "differs": True})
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


def remove_copies(root: Path, library: Path, keep: Path, others: List[Path], bring_keys: Dict[str, List[str]] = None,
                  loan_to: List[str] = None, add_sets: List[Path] = None, rebuilt: List[dict] = None) -> dict:
    """Keep `keep`, after bringing the chosen items over from the others ({other's Library path:
    [item keys]}), then move the others to <Tracks>/_Deleted Songs/. `loan_to`: the Library folders
    (paths) the kept song is loaned to afterwards, exactly; without it, the folders the others were
    in and wherever any of them was loaned. `rebuilt`: the others' Ableton versions as arrangements of the kept
    song's own multitracks (rebuild.look), added to it. What `keep` had before is saved once."""
    lib = Path(library).resolve()
    keep = Path(keep).resolve()
    others = [Path(o).resolve() for o in others]
    if not others or keep in others or len(set(others)) != len(others):
        raise ValueError("Pick one copy to keep and the others to remove.")
    picks = {o: list((bring_keys or {}).get(o.relative_to(lib).as_posix()) or []) for o in others}
    taken = [k for ks in picks.values() for k in ks]
    if len(taken) != len(set(taken)):
        raise ValueError("Each item can only come from one copy.")
    add_sets = [Path(a).resolve() for a in (add_sets or [])]
    if any(a not in others for a in add_sets):
        raise ValueError("Only another copy can be added as arrangements.")
    brought = []
    from . import set_lyrics, setsong
    projects = [o for o in others if setsong.is_set_song(o) and not setsong.is_set_song(keep)]
    if taken or rebuilt or projects:
        _snapshot(root, keep)
    for o in others:
        brought += bring(root, keep, o, picks[o], snapshot=False)
        if o in projects and "lyrics" not in taken:       # a version's lyrics go with the song, whatever becomes of its sets
            brought += [x for x in [set_lyrics.bring_over(keep, o)] if x]
    if rebuilt:
        from . import rebuild
        brought += [n + " arrangement" for n in rebuild.save(keep, rebuilt)]
    moved = []
    for o in others:
        ci, ki = song_info(o), song_info(keep)
        ki["id"] = ki["id"] or ci["id"] or _new_id()
        ki["borrowed"] += [x for x in ci["borrowed"] if x not in ki["borrowed"]]
        ki["distinct"] += [x for x in ci["distinct"] if x not in ki["distinct"]]
        save_song_info(keep, ki)
        if o.parent != lib and loan_to is None:
            borrow(lib, keep, o.parent)
        if o in add_sets:                    # a folder of Live projects: its sets become the kept song's arrangements
            moved.append(str(add_as_arrangements(keep, o)))
            continue
        dest_dir = deleted_dir(root)
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest, n = dest_dir / o.name, 2
        while dest.exists():
            dest, n = dest_dir / f"{o.name} {n}", n + 1
        o.rename(dest)
        moved.append(str(dest))
    if loan_to is not None:
        ki = song_info(keep)
        ki["borrowed"] = []
        save_song_info(keep, ki)
        for rel in dict.fromkeys(loan_to):
            f = (lib / rel).resolve()
            if rel and f.is_dir() and lib in f.parents and not si.is_song(f):
                borrow(lib, keep, f)
    after_move(keep)
    return {"moved_to": moved, "brought": brought}


def add_as_arrangements(keep: Path, src: Path) -> Path:
    """Move a folder of Live projects (a song made of them, e.g. one leader's key copies) into the kept song's
    Sets/ folder, unchanged, and make its layouts arrangements of the kept song, with the names they had."""
    from . import setsong
    keep, src = Path(keep), Path(src)
    s_old = si.load_settings(src)
    names = {a["set"]: a.get("name") for a in s_old.get("arrangements") or [] if isinstance(a, dict) and a.get("set")}
    base = s_old.get("base_name") or (src.parent.name if src.parent.name.lower() != "library" else "")
    try:
        first = setsong.layouts(src)[0]["sets"][0][0]
    except (IndexError, OSError, ValueError):
        first = ""
    named = bool(s_old.get("names_ok"))
    sets_dir = keep / setsong.SETS
    sets_dir.mkdir(exist_ok=True)
    dest, n = sets_dir / src.name.strip(), 2
    while dest.exists():
        dest, n = sets_dir / f"{src.name.strip()} {n}", n + 1
    src.rename(dest)
    prefix = dest.relative_to(keep).as_posix() + "/"
    if first and base:
        names.setdefault(first, base)
    setsong.sync(keep, {prefix + k: v for k, v in names.items() if v}, named)
    return dest


def remove_copy(root: Path, library: Path, keep: Path, copy: Path, bring_keys: List[str] = None) -> dict:
    """One copy: see remove_copies."""
    lib = Path(library).resolve()
    r = remove_copies(root, lib, keep, [copy], {Path(copy).resolve().relative_to(lib).as_posix(): bring_keys or []})
    return {"moved_to": r["moved_to"][0], "brought": r["brought"]}


# ---- comparing two copies, and bringing items from one into the other ------------------
#
# Item keys: "arr:<name>", "mix:<name>", "lyrics", "reference", "custom:<id>".

def _json(p: Path) -> dict:
    return _read(p)


def _mtime(p: Path) -> float:
    try:
        return p.stat().st_mtime
    except OSError:
        return 0.0


def _contents(folder: Path) -> dict:
    """What one copy holds, item by item: {key: {kind, name, value, at}} (value is compared;
    at = when the file holding it last changed)."""
    out = Path(folder) / si.OUTPUT_FOLDER
    sj, lj, cj = out / si.SETTINGS, out / "lyrics.json", out / "Custom" / "custom.json"
    s = si.load_settings(folder)
    items = {}
    for a in s.get("arrangements") or []:
        if isinstance(a, dict) and a.get("name"):
            items["arr:" + a["name"]] = {"kind": "arrangement", "name": a["name"], "value": list(a.get("sequence") or []),
                                         "sections": len(a.get("sequence") or []), "locked": bool(a.get("locked")),
                                         "at": _mtime(sj)}
    mixes, default = si.clean_mixes(s.get("mixes"), s.get("default_mix"))
    for m in mixes:
        items["mix:" + m["name"]] = {"kind": "mix", "name": m["name"], "value": m.get("tracks") or {},
                                     "default": m["name"] == default, "at": _mtime(sj)}
    lyr = _json(lj)
    text = lyr.get("text") if isinstance(lyr.get("text"), dict) else {}
    if text.get("blocks"):
        blocks = (text.get("timing") or {}).get("blocks") or {}
        timed = sum(1 for b in blocks.values() if isinstance(b, dict) and any(x is not None for x in b.get("offsets") or []))
        items["lyrics"] = {"kind": "lyrics", "name": "Lyrics",
                           "value": {k: v for k, v in lyr.items() if k != "format"},
                           "blocks": len(text["blocks"]), "timed": timed, "at": _mtime(lj)}
    from . import cues
    got = cues.load(folder)
    if got:
        items["cues"] = {"kind": "cues", "name": f"{len(got)} cue" + ("s" if len(got) > 1 else ""), "value": got,
                         "at": _mtime(out / cues.FILE)}
    tracks = [t for t in (_json(cj).get("tracks") or []) if isinstance(t, dict) and t.get("id")]
    rt = next((t for t in tracks if t.get("role") == "reference" and t.get("file")), None)
    ref = rt or (s.get("reference") if isinstance(s.get("reference"), dict) else {})     # (not moved to the tracks yet)
    if ref.get("file"):
        rp = Path(folder) / ref["file"]
        items["reference"] = {"kind": "reference", "name": Path(ref["file"]).name,
                              "value": [ref["file"], _size(rp)], "at": max(_mtime(cj if rt else sj), _mtime(rp))}
    for t in tracks:
        if t is not rt:
            items["custom:" + t["id"]] = {"kind": "custom", "name": t.get("name") or t["id"], "value": t,
                                          "at": _mtime(cj)}
    return items


def _size(p: Path) -> int:
    try:
        return p.stat().st_size
    except OSError:
        return -1


def _section_names(folder: Path) -> Optional[List[str]]:
    try:
        return [n for n, _, _ in si.source_sections(si.read_multitracks(folder))]
    except Exception:                       # online only, or not readable: unknown
        return None


def _sig(value) -> str:
    import hashlib
    return hashlib.sha1(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()[:12]


def _section_name(entry) -> str:
    """An arrangement's entry is a section name, or a block chosen by hand ({"name", "bars", "audio", ...})."""
    return str(entry.get("name") or "") if isinstance(entry, dict) else str(entry or "")


def compare_many(library: Path, folders: List[Path]) -> dict:
    """Every copy of a song, item by item, so the person can pick one to keep and bring items
    over from the others. Each item has a signature (same signature = the same content) and
    when its file last changed; the app works out "only here / different / newer / same"
    against whichever copy is kept. Section names are read only when the copies aren't all
    the same download (different ids), to tell whether lyrics and arrangements line up."""
    lib = Path(library).resolve()
    folders = [Path(f).resolve() for f in folders]
    ids = {f: song_info(f)["id"] for f in folders}
    mixed = len(set(ids.values())) > 1 or not all(ids.values())
    out = []
    for f in folders:
        items = []
        for k, it in _contents(f).items():
            row = {k2: v for k2, v in it.items() if k2 != "value"}
            row.update(key=k, sig=_sig(it["value"]))
            if it["kind"] == "arrangement":
                row["pinned"] = any(isinstance(x, dict) and any(isinstance(x.get(f), int) and x[f] >= 0 for f in ("audio", "lyrics", "cue")) or arrange.item_swaps(x)
                                    for x in it["value"])          # points at its own copy's sections by number
                row["uses"] = list(dict.fromkeys(_section_name(x) for x in it["value"] if _section_name(x)))
                row["seq"] = [_section_name(x) for x in it["value"] if _section_name(x)][:200]
                row["needs"] = [arrange._base(arrange.normalize(n)) for n in row["uses"]]
                row["set"] = next((x["set"] for x in it["value"] if isinstance(x, dict) and x.get("set")), "")
            items.append(row)
        secs = _section_names(f) if mixed else None
        for row in items:                 # an arrangement that's the whole of its own song brings nothing new
            row["whole"] = bool(secs and row["kind"] == "arrangement" and not row["set"] and not row["pinned"]
                                and row["seq"] == [n for n in secs if not si.is_count_in(n)][:200])
        order = {"arrangement": 0, "lyrics": 1, "cues": 1, "reference": 2, "mix": 3, "custom": 4}
        items.sort(key=lambda r: (order[r["kind"]], r["name"].lower()))
        out.append({"folder": f.relative_to(lib).as_posix(), "id": ids[f], "items": items,
                    "changed": max([r["at"] for r in items] + [0.0]),
                    "sections": secs, "has": None if secs is None else
                    sorted({arrange._base(arrange.normalize(n)) for n in secs})})
    return {"songs": out}


def _snapshot(root: Path, keep: Path) -> Path:
    """The kept song's own files as they were, before items are brought in."""
    import shutil
    import time
    out = Path(keep) / si.OUTPUT_FOLDER
    dest = deleted_dir(root) / f"{Path(keep).name} (before update {time.strftime('%Y-%m-%d %H%M')})" / si.OUTPUT_FOLDER
    n = 2
    while dest.parent.exists():
        dest = dest.parent.with_name(f"{dest.parent.name} {n}") / si.OUTPUT_FOLDER
        n += 1
    dest.mkdir(parents=True)
    for name in (si.SETTINGS, "lyrics.json", "cues.json"):
        if (out / name).is_file():
            shutil.copy2(out / name, dest / name)
    for p in out.glob("*.pro"):
        shutil.copy2(p, dest / p.name)
    if (out / "Custom" / "custom.json").is_file():
        (dest / "Custom").mkdir()
        shutil.copy2(out / "Custom" / "custom.json", dest / "Custom" / "custom.json")
    return dest.parent


def _spelled(sequence: list, keep: Path) -> list:
    """An arrangement's plain section names as the kept song writes them ("TURN AROUND" -> "Turnaround")."""
    secs = _section_names(keep) if any(isinstance(x, str) for x in sequence) else None
    by = {arrange.normalize(n): n for n in reversed(secs or [])}
    return [x if not isinstance(x, str) or x in (secs or []) else by.get(arrange.normalize(x), x) for x in sequence]


def bring(root: Path, keep: Path, src: Path, keys: List[str], snapshot: bool = True) -> List[str]:
    """Copy items from `src` into `keep` (same name = replaced). Saves what `keep` had first.
    Returns the names brought."""
    import shutil
    keys = [k for k in dict.fromkeys(keys or [])]
    if not keys:
        return []
    keep, src = Path(keep), Path(src)
    have = _contents(src)
    keys = [k for k in keys if k in have]
    if not keys:
        return []
    if snapshot:
        _snapshot(root, keep)
    kout, sout = keep / si.OUTPUT_FOLDER, src / si.OUTPUT_FOLDER
    ks, ss = si.load_settings(keep), si.load_settings(src)
    done = []

    arrs = [a for a in ks.get("arrangements") or [] if isinstance(a, dict)]
    for a in ss.get("arrangements") or []:
        if isinstance(a, dict) and "arr:" + str(a.get("name")) in keys:
            a = json.loads(json.dumps(a))
            a["sequence"] = _spelled(a.get("sequence") or [], keep)
            arrs = [x for x in arrs if x.get("name") != a["name"]] + [a]
            done.append(a["name"] + " arrangement")
    ks["arrangements"] = arrs

    smix, sdef = si.clean_mixes(ss.get("mixes"), ss.get("default_mix"))
    kmix, kdef = si.clean_mixes(ks.get("mixes"), ks.get("default_mix"))
    for m in smix:
        if "mix:" + m["name"] in keys:
            kmix = [x for x in kmix if x["name"].lower() != m["name"].lower()] + [m]
            done.append(m["name"] + " mix")
            if m["name"] == sdef and not kdef:
                kdef = m["name"]
    ks["mixes"], ks["default_mix"] = kmix, kdef

    si.save_settings(keep, ks)
    from . import custom_tracks as ct

    def copy_file(f: str) -> None:              # an added file Bridgework keeps (Bridgework/...) comes along
        if f.startswith(si.OUTPUT_FOLDER + "/") and (src / f).is_file():
            (keep / f).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src / f, keep / f)

    if "reference" in keys:
        ref = ct.reference(src)
        if ref.get("file"):
            copy_file(ref["file"])
            ct.set_reference(keep, ref)
            done.append("reference")

    if "lyrics" in keys and (sout / "lyrics.json").is_file():
        kout.mkdir(parents=True, exist_ok=True)
        shutil.copy2(sout / "lyrics.json", kout / "lyrics.json")
        for p in sout.glob("*.pro"):
            shutil.copy2(p, kout / p.name)
        done.append("lyrics")

    if "cues" in keys:
        from . import cues
        cues.save(keep, cues.load(src))
        done.append("cues")

    picked = [k[len("custom:"):] for k in keys if k.startswith("custom:")]
    if picked:
        ct.load(src), ct.load(keep)               # each song's old reference moved into its tracks first
        sc, kc = _json(ct.folder(src) / "custom.json"), _json(ct.folder(keep) / "custom.json")
        tracks = [t for t in kc.get("tracks") or [] if isinstance(t, dict)]
        for t in sc.get("tracks") or []:
            if isinstance(t, dict) and t.get("id") in picked:
                tracks = [x for x in tracks if x.get("id") != t["id"]] + [t]
                if (ct.folder(src) / t["id"]).is_dir():
                    shutil.copytree(ct.folder(src) / t["id"], ct.folder(keep) / t["id"], dirs_exist_ok=True)
                if isinstance(t.get("file"), str):
                    copy_file(t["file"])
                done.append((t.get("name") or t["id"]) + " track")
        kc = {k: v for k, v in kc.items() if k != "format"}
        kc["tracks"] = tracks
        ct.folder(keep).mkdir(parents=True, exist_ok=True)
        shared.write_json(ct.folder(keep) / "custom.json", kc)
    return done
