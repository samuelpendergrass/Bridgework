"""Songs made of Live projects: a folder of one leader's hand-made sets (Landen's way of working).

A folder like `Young Adults/Center/` holding `(C) Center 66bpm Project/(C) Center 66bpm.als`,
`(D) Center 66bpm Project/…` and so on, with no MultiTracks download of its own, is a song. Each project
is one arrangement of it in one key, its audio already cut (and usually frozen) in the set:

- projects with the same layout (the same Guide sections at the same places) are **one arrangement**
  in several keys; a service picks the key, and the project in that key plays as it is (others transpose
  from the nearest one);
- a project with another layout (Down Bridge, Short…) is another arrangement;
- the layout with the most keys is the song itself (its first arrangement).

Sets that later join a song from the Library ("Add as arrangements") sit in that song's `Sets/` folder and
are grouped the same way. Nothing in the projects is ever changed; Bridgework writes only `Bridgework/`.
"""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Dict, List, Optional, Tuple

SKIP = {"backup", "samples", "multitracks", "bridgework", "ableton project info", "mp3's", "mp3s", "_deleted songs"}
SETS = "Sets"                       # where sets that joined a song live inside it
KEY_RX = re.compile(r"(?:^|[\s(\[])([A-G](?:#|b)?m?)(?=[)\]\s]|$)")


def _skip(d: Path) -> bool:
    return d.name.lower() in SKIP or d.name.startswith(".")


def title_key(name: str) -> str:
    """A project's or folder's name as a song title to compare: "(C) Center 66bpm Project" -> "center"."""
    n = re.sub(r"\.als$", "", name, flags=re.I)
    n = re.sub(r"\([^)]*\)|\[[^\]]*\]", " ", n)
    n = re.sub(r"\b(project|original|key|ya|short(er)?|standard|copy|\d+(\.\d+)?\s*bpm|\d+(\.\d+)?)\b", " ", n, flags=re.I)
    n = re.sub(r"(?:^|\s)[A-G](?:#|b)?m?(?=\s|$)", " ", n)
    return re.sub(r"[^a-z0-9]+", " ", n.lower()).strip()


def key_of(path: str) -> str:
    """The key a project is in, from its file or folder name: "(C) Center 66bpm.als" -> "C"; a download's
    sets, from the download's name ("Son of Suffering-Homecoming-Db-67.50bpm" -> "Db")."""
    m = re.search(r"-([A-G](?:#|b)?m?)-[\d.]+bpm$", Path(path).parent.name)
    if m:
        return m.group(1)
    for part in (Path(path).name, Path(path).parent.name):
        m = re.search(r"\(([A-G](?:#|b)?m?)\)", part)
        if m:
            return m.group(1)
    m = KEY_RX.search(Path(path).stem)
    return m.group(1) if m else ""


NOT_VARIANT = {"project", "original", "key", "ya", "copy", "new", "final", "the", "a"}


def variant_of(rel: str, title: str) -> str:
    """What sets a project apart besides its key: "(C) Holy Forever (Down Bridge)" -> "Down Bridge",
    "Firm Foundation (He Won't) (Db) SHORT" -> "Short"; "" for a plain key copy. A project inside a
    subfolder of the song (his ORIGINAL) counts that subfolder too."""
    stem = Path(rel).stem
    dl = re.search(r"-[A-G](?:#|b)?m?-[\d.]+bpm$", Path(rel).parent.name)
    if dl:                                   # a set in a MultiTracks download: its recording, then the edit
        from .app import folder_parts
        fp = folder_parts(Path(rel).parent.name)
        rec = fp["artist"] or fp["version"] or fp["title"]
        edit = re.sub(r"multi ?tracks?|with|lyrics?|midi|\.als", " ", stem, flags=re.I)
        edit = " ".join(re.sub(r"[()\[\]]", " ", edit).split())
        if not edit and Path(rel).name.lower() != "multitrack.als":
            edit = "edit"                        # "Multitrack with Lyrics MIDI.als": someone's edit of it
        return f"{rec} · {edit}" if edit else rec
    own = set(re.findall(r"[a-z0-9']+", title.lower()))
    parens = [g.strip() for g in re.findall(r"\(([^)]*)\)", stem)
              if g.strip() and not re.fullmatch(r"[A-G](?:#|b)?m?", g.strip())
              and not own.issuperset(re.findall(r"[a-z0-9']+", g.lower()) or ["-"]) and not re.fullmatch(r"[\d.]+\s*bpm", g.strip(), re.I)]
    rest = re.sub(r"\([^)]*\)", " ", stem)
    words = [w for w in re.findall(r"[A-Za-z']+", rest) if w.lower() not in own and w.lower() not in NOT_VARIANT
             and not re.fullmatch(r"[A-G](?:#|b)?m?|\d+bpm|bpm", w, re.I)]
    parts = parens + words
    folders = [p for p in Path(rel).parts[:-2] if p.lower() not in ("ya",)]
    if not parts and folders:
        parts = [folders[-1]]
    return " ".join(w.capitalize() if w.isupper() and len(w) > 1 else w for w in " ".join(parts).split())


def _is_download(d: Path) -> bool:
    from . import song_import as si
    return (d / si.MAIN_SET).is_file()          # a project that collected its audio (MultiTracks/) is still a project


def projects(folder: Path, under: str = "") -> List[str]:
    """Every set in the folder's projects (paths from the folder), not in backups or a download of its own.
    `under`: only those inside that subfolder (a song's Sets/)."""
    folder = Path(folder)
    top = folder / under if under else folder
    out: List[str] = []

    def go(d: Path, depth: int):
        try:
            kids = sorted(d.iterdir(), key=lambda k: k.name.lower())
        except OSError:
            return
        for k in kids:
            if k.is_file() and k.suffix.lower() == ".als" and not k.name.startswith(("._", ".")):
                out.append(k.relative_to(folder).as_posix())
            elif k.is_dir() and not _skip(k) and depth < 4:
                if _is_download(k):          # a MultiTracks download inside: its own sets (MultiTrack.als and any
                    out.extend(x.relative_to(folder).as_posix() for x in sorted(k.glob("*.als"))   # edits beside it)
                               if not x.name.startswith(("._", ".")))
                else:
                    go(k, depth + 1)
    if top.is_dir():
        go(top, 0)
    return out


_SONGS: Dict[tuple, bool] = {}


def is_set_song(folder: Path) -> bool:
    """A folder of one song (no download of its own at the top): at least one Live project or MultiTracks download
    below it named for the folder ("Center" holding "(C) Center 66bpm Project"; "Son Of Suffering" holding
    "Son of Suffering-Homecoming-Db-67.50bpm")."""
    folder = Path(folder)
    try:
        st = folder.stat()
    except OSError:
        return False
    from . import song_import as si
    if (folder / si.MAIN_SET).is_file() or (folder / "MultiTracks").is_dir() or _skip(folder):
        return False
    k = (str(folder), st.st_mtime)
    if k not in _SONGS:
        want = title_key(folder.name)
        hit = False
        if want:
            for rel in projects(folder):
                p = Path(rel)
                names = [p.stem, p.parent.name, _title(folder / p.parent) if _is_download(folder / p.parent) else ""]
                if any(got and (got in want or want in got) for got in map(title_key, names)):
                    hit = True             # a project, or a download, named for the folder
                    break
        _SONGS[k] = hit
    return _SONGS[k]


_LAYOUTS: Dict[tuple, list] = {}


def layouts(folder: Path, bar: float = None) -> List[dict]:
    """The song's arrangements from its projects: [{"sets": [(path, key)], "sections": [...]}], the one with
    the most keys first. Projects whose Guide isn't cut into sections are left out."""
    from . import setaudio, song_import as si
    folder = Path(folder)
    under = "" if is_set_song(folder) else SETS
    rels = projects(folder, under)
    stamp = []
    for r in rels:
        try:
            p = folder / r
            stamp.append((r, p.stat().st_mtime))
        except OSError:
            pass
    k = (str(folder), tuple(stamp), bar)
    if k in _LAYOUTS:
        return _LAYOUTS[k]
    groups: Dict[tuple, dict] = {}
    for r, _ in stamp:
        try:
            sa = setaudio.load(folder, r, bar)
        except ValueError:
            continue
        sig = tuple((n.lower(), round(a * 4) / 4, round(b * 4) / 4) for n, a, b in sa.sections)
        var = variant_of(r, folder.name if under == "" else si.read_multitracks.__name__ and _title(folder))
        g = groups.setdefault((sig, var.lower()), {"sets": [], "variant": var, "bpm": sa.bpm,
                                                   "sections": [n for n, _, _ in sa.sections if not si.is_count_in(n)]})
        g["sets"].append((r, key_of(r)))
    # the song itself: the layout with the most keys; on a tie a download as it came (MultiTrack.als) first
    out = sorted(groups.values(), key=lambda g: (-len(g["sets"]), not any(Path(r).name == si.MAIN_SET for r, _ in g["sets"]),
                                                 g["sets"][0][0].lower()))
    for g in out:                      # the original key first, then by name
        g["sets"].sort(key=lambda x: ("original" not in x[0].lower(), x[0].lower()))
    _LAYOUTS[k] = out
    return out


def _title(folder: Path) -> str:
    """A song's title from its folder name ("Holy Forever (Live …)-Artist-C-72.00bpm" -> "Holy Forever")."""
    from . import song_import as si
    try:
        return si._folder_info(Path(folder))[0]
    except Exception:
        return Path(folder).name


def layout_of(folder: Path, rel: str, bar: float = None) -> Optional[dict]:
    return next((g for g in layouts(folder, bar) if any(r == rel for r, _ in g["sets"])), None)


def keys_of(folder: Path, rel: str, bar: float = None) -> List[str]:
    """The keys an arrangement has audio in (his key copies): quick picks in a service."""
    g = layout_of(folder, rel, bar)
    return list(dict.fromkeys(k for _, k in g["sets"] if k)) if g else []


def variant(folder: Path, rel: str, key: str, bar: float = None) -> str:
    """The project of the same arrangement closest to `key`: the one in that key, else the one that
    needs the least transposing."""
    from .service import key_root, transpose_steps
    g = layout_of(folder, rel, bar)
    if not g or not key or key_root(key) is None:
        return rel
    keyed = [(r, k) for r, k in g["sets"] if key_root(k) is not None]
    if not keyed:
        return rel
    return min(keyed, key=lambda x: (abs(transpose_steps(x[1], key)), x[0] != rel))[0]


def song(folder: Path, rel: str = None):
    """The song a folder of projects is: its first arrangement's main project (or `rel`), read as audio."""
    from . import setaudio, song_import as si
    folder = Path(folder)
    if rel is None:
        chosen = si.load_settings(folder).get("set_main")
        ls = layouts(folder)
        if not ls:
            raise ValueError(f"{folder.name}: none of its sets has a Guide cut into sections")
        rel = chosen if any(chosen == r for g in ls for r, _ in g["sets"]) else ls[0]["sets"][0][0]
    sa = setaudio.load(folder, rel)
    bar = sa.bar
    numerator = int(bar) if bar == int(bar) else bar
    sections = [si.Section(n, a) for n, a, _ in sa.sections]
    sections.append(si.Section("", sa.sections[-1][2] if sa.sections else sa.end - sa.start))
    key = key_of(rel)
    out = si.Song(folder, folder.name.strip(), key, sa.bpm, numerator, setaudio.stems_of(sa, folder, sa.bpm),
                  sections, length=sa.end - sa.start, meter="" if bar in (4, 3, 2) else f"{int(bar * 2)}/8")
    out.set_path = rel
    out.set_reference = setaudio.reference_of(sa, folder, sa.bpm)
    out.notes = [f"read from {rel}"] + list(sa.notes)
    return out


# --- naming: once per song, on first use -------------------------------------------------------------

def _unique(name: str, taken: set) -> str:
    base, k, n = name[:56] or "Arrangement", 2, name[:56] or "Arrangement"
    while n.lower() in taken:
        n, k = f"{base} {k}", k + 1
    return n


def sync(folder: Path, names: Dict[str, str] = None, named: bool = False) -> bool:
    """Give each of the song's other layouts (not the first, which is the song itself) an arrangement in
    song.json, named from what sets its projects apart ("Down Bridge"), until someone names them. Returns
    whether song.json changed. A layout already there (any of its projects) isn't added again."""
    from . import song_import as si
    folder = Path(folder)
    ls = layouts(folder)
    if not ls:
        return False
    cur = si.load_settings(folder)
    arrs = list(cur.get("arrangements") or [])
    have = {x.get("set") for a in arrs if isinstance(a, dict) for x in [a] + list(a.get("sequence") or [])
            if isinstance(x, dict) and x.get("set")}
    taken = {str(a.get("name", "")).lower() for a in arrs if isinstance(a, dict)}
    changed = False
    first = 1 if is_set_song(folder) else 0          # a song made of projects: its first layout is the song
    if first and "base_name" not in cur:
        cur["base_name"] = ls[0]["variant"] or (folder.parent.name if folder.parent.name.lower() != "library" else "Main")
        changed = True
    for k, g in enumerate(ls[first:], first + 1):
        if any(r in have for r, _ in g["sets"]):
            continue
        given = next((names[r] for r, _ in g["sets"] if names and names.get(r)), None)
        name = _unique(given or g["variant"] or f"Arrangement {k}", taken)
        taken.add(name.lower())
        main = g["sets"][0][0]
        arrs.append({"name": name, "set": main, "locked": True, "named": bool(given and named),
                     "sequence": [{"name": n, "set": main} for n in g["sections"]]})
        changed = True
    if changed:
        from .editor import clean_arrangements
        cur["arrangements"] = clean_arrangements(arrs, folder.name)
        si.save_settings(folder, cur)
    return changed


def naming(folder: Path) -> Optional[dict]:
    """What the first-use window asks: the song's own name (a song made of projects) and the names of the
    arrangements its projects made, each with its keys. None when there's nothing to name."""
    from . import song_import as si
    folder = Path(folder)
    try:
        ls = layouts(folder)
    except OSError:
        return None
    if not ls:
        return None
    cur = si.load_settings(folder)
    others = []
    for a in cur.get("arrangements") or []:
        if isinstance(a, dict) and a.get("set"):
            g = layout_of(folder, a["set"])
            others.append({"name": a.get("name", ""), "set": a["set"], "named": a.get("named", True) is not False,
                           "keys": [k for _, k in g["sets"] if k] if g else [key_of(a["set"])]})
    base = None
    if is_set_song(folder):
        base = {"name": cur.get("base_name") or "", "keys": [k for _, k in ls[0]["sets"] if k],
                "sets": len(ls[0]["sets"])}
    ask = (base is not None and not cur.get("names_ok")) or any(not o["named"] for o in others)
    if base is None and not others:
        return None
    return {"ask": ask, "base": base, "others": others}


def set_names(folder: Path, base: Optional[str], names: Dict[str, str]) -> None:
    """Save the names chosen in the first-use window: {project path: arrangement name}."""
    from . import song_import as si
    from .editor import clean_arrangements
    folder = Path(folder)
    cur = si.load_settings(folder)
    if base is not None and str(base).strip():
        cur["base_name"] = re.sub(r"\s+", " ", str(base)).strip()[:60]
    cur["names_ok"] = True
    arrs = []
    for a in cur.get("arrangements") or []:
        if isinstance(a, dict) and a.get("set") in names and str(names[a["set"]]).strip():
            a = dict(a, name=str(names[a["set"]]).strip()[:60])
        if isinstance(a, dict) and a.get("set"):
            a = dict(a, named=True)
        arrs.append(a)
    cur["arrangements"] = clean_arrangements(arrs, folder.name)
    si.save_settings(folder, cur)
