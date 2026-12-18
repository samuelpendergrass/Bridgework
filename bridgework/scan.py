"""What a folder in the Library is, decided in one place.

Every Library folder is one of:

- **download**: a MultiTracks download (`MultiTrack.als` at the top), edited or not;
- **own set**: a download whose `MultiTrack.als` is gone, read from one of our sets beside its
  `MultiTracks/` folder (a Live project folder, named "… Project" by Live, is a project instead);
- **projects**: a song made of Live projects (one leader's hand-made sets, e.g. key copies):
  either a project folder itself ("So Will I (C) 64bpm Project") or a folder named for a song that holds
  project folders, directly or one folder down ("Center/(C) Center 66bpm Project", "Lead Me To The
  Cross/YA/(A) Lead Me To The Cross Project");
- **made**: a song without tracks (`Bridgework/made.json`);
- not a song (an organizing folder), with the reason.

**One song per recording.** A download nested inside a song made of projects is the recording the
projects were cut from when its tempo matches theirs; one at another tempo is another recording and its
own song (it shows in the Library as a song of its own). A folder holding only downloads isn't a song:
each download is (Son Of Suffering holding its Passion and Homecoming downloads is two versions).

Everything else (is_song, main_set, setsong, the Library walk, the lyrics and arrangement imports) asks
`classify()` instead of working it out again.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

MAIN_SET = "MultiTrack.als"
DOWNLOAD_NAME = re.compile(r"-[A-G][b#]?m?-[\d.]+bpm$", re.I)       # "Center (Live)-Church Moments-Ab-66.00bpm"
SKIP_DIRS = {"backup", "samples", "multitracks", "bridgework", "stembridge", "tracks builder",
             "ableton project info", "mp3's", "mp3s", "mp3", "_deleted songs", "abletonset", "ableset"}
# a set that is someone's test or copy: the word on its own, outside the song's own title
SKIP_WORDS = re.compile(r"\b(test|backup|copy|old)\b", re.I)
TEMPO_MATCH = 1.0            # BPM: a nested download within this of the projects is their recording


@dataclass
class Kind:
    kind: Optional[str]                  # "download", "own set", "projects", "made" or None (not a song)
    reason: str = ""
    main: Optional[str] = None           # the set a download / own-set song is read from
    separate: List[Path] = field(default_factory=list)   # nested downloads that are other recordings
    belongs: List[str] = field(default_factory=list)     # nested downloads that are this song's recording

    @property
    def song(self) -> bool:
        return self.kind is not None


def _hidden(p: Path) -> bool:
    return p.name.startswith(".")


def sets_here(d: Path) -> List[Path]:
    """The .als files directly in a folder (not hidden, not Live's "._" files)."""
    try:
        return sorted(p for p in d.iterdir() if p.suffix.lower() == ".als" and not _hidden(p) and p.is_file())
    except OSError:
        return []


def subdirs(d: Path) -> List[Path]:
    try:
        return sorted((k for k in d.iterdir() if k.is_dir() and not _hidden(k) and k.name.lower() not in SKIP_DIRS),
                      key=lambda k: k.name.lower())
    except OSError:
        return []


def is_download(d: Path) -> bool:
    return (Path(d) / MAIN_SET).is_file()


def looks_like_download(d: Path) -> bool:
    """Named like a MultiTracks download (it may still be copying in)."""
    return bool(DOWNLOAD_NAME.search(Path(d).name))


def title_words(name: str) -> set:
    from .setsong import title_key
    return set(title_key(name).split())


def same_title(a: str, b: str) -> bool:
    """Two names for the same song: all of one's title words are in the other ("Center" and
    "(C) Center 66bpm Project"; "Firm Foundation (He Won't)" and "Firm Foundation (He Won't) (Db) Project")."""
    wa, wb = title_words(a), title_words(b)
    return bool(wa and wb) and (wa <= wb or wb <= wa)


def is_skip_set(name: str, title: str = "") -> bool:
    """A test, backup or copy, by the word on its own and not as part of the song's title ("Old Church
    Choir", "Behold" and "Greatest" aren't)."""
    stem = re.sub(r"\.als$", "", name, flags=re.I)
    if title:
        stem = re.sub(re.escape(title), " ", stem, flags=re.I)
    return bool(SKIP_WORDS.search(stem))


def _rank_own_set(folder: Path, sets: List[str]) -> str:
    from . import song_import as si
    chosen = si.load_settings(folder).get("main_set")
    if chosen in sets:
        return chosen
    title = si._folder_info(folder)[0]

    def rank(n):
        return (is_skip_set(n, title), "(" in n, not re.match(r"multi ?track", n, re.I), len(n), n)
    return min(sets, key=rank)


def _leaf_project(d: Path) -> bool:
    """A Live project folder: sets directly in it, and no sets further down (outside its own Backup/Samples)."""
    if not sets_here(d) or is_download(d):
        return False
    return not any(_has_sets(k, 3) for k in subdirs(d))


def _has_sets(d: Path, depth: int) -> bool:
    if sets_here(d):
        return True
    return depth > 0 and any(_has_sets(k, depth - 1) for k in subdirs(d))


def _project_children(d: Path) -> List[Path]:
    return [k for k in subdirs(d) if sets_here(k) and not is_download(k)]


def _downloads_below(d: Path, depth: int = 3) -> List[Path]:
    out = []
    for k in subdirs(d):
        if is_download(k):
            out.append(k)
        elif depth > 0:
            out.extend(_downloads_below(k, depth - 1))
    return out


_CACHE: Dict[tuple, Kind] = {}


def _stamp(folder: Path) -> tuple:
    """Changes when anything in the folder's top two levels is added, removed or renamed."""
    out = []
    try:
        out.append(folder.stat().st_mtime)
        with os.scandir(folder) as it:        # the listing says which are folders: one look at each, not two
            for k in it:
                if k.is_dir():
                    out.append((k.name, k.stat().st_mtime))
    except OSError:
        pass
    return tuple(out)


def classify(folder: Path) -> Kind:
    folder = Path(folder)
    key = (str(folder), _stamp(folder))
    if key not in _CACHE:
        _CACHE[key] = _classify(folder)
    return _CACHE[key]


def _classify(folder: Path) -> Kind:
    from . import made
    if not folder.is_dir() or folder.name.lower() in SKIP_DIRS or _hidden(folder):
        return Kind(None, "not a folder of songs")
    if is_download(folder):
        # MultiTrack.als edited in Live and saved over (markers gone, cut and consolidated): the download as
        # it came is still in Live's Backup/ folder, so the song is read from that; the edit is an arrangement
        return Kind("download", main=original_backup(folder) or MAIN_SET)
    if made.is_made(folder):
        return Kind("made")
    here = sets_here(folder)
    if here:
        # a download read from our own set; a Live project ("So Will I (C) 64bpm Project") keeps Live's name
        if (folder / "MultiTracks").is_dir() and not re.search(r"\bproject\s*$", folder.name, re.I):
            return Kind("own set", main=_rank_own_set(folder, [p.name for p in here]))
        if _leaf_project(folder):
            return Kind("projects", "a Live project")
        return Kind(None, "holds a set, but also folders of other sets")
    # a folder named for a song, holding that song's projects (directly or one folder down)
    proj = [k for k in _project_children(folder) if same_title(folder.name, k.name)]
    for g in subdirs(folder):
        if g in proj or is_download(g) or sets_here(g):
            continue
        proj += [k for k in _project_children(g) if same_title(folder.name, k.name)]
    if not proj:
        if _downloads_below(folder, 1):
            return Kind(None, "holds downloads, each its own song")
        return Kind(None, "")
    k = Kind("projects", f"{len(proj)} Live project(s) named for it")
    tempo = _projects_tempo(proj)
    for d in _downloads_below(folder):
        bpm = _download_bpm(d)
        if tempo and bpm and abs(bpm - tempo) > TEMPO_MATCH:
            k.separate.append(d)                    # another recording: its own song
        else:
            k.belongs.append(d.relative_to(folder).as_posix())
    return k


def _download_bpm(d: Path) -> Optional[float]:
    m = re.search(r"-([\d.]+)bpm$", d.name)
    return float(m.group(1)) if m else None


def _set_tempo(s: Path, p: Path) -> float:
    """A set's audio tempo, remembered on this Mac by the set's size and modified time (reading it again after
    the app restarts would download it from Drive)."""
    from . import libcache, setaudio
    st = s.stat()
    key = f"{s}|{st.st_size}|{st.st_mtime_ns}"
    got = libcache.memo("tempo", key)
    if got is None:
        got = round(setaudio.read(s, p).bpm, 1)
        libcache.memo("tempo", key, got)
    return got


def _projects_tempo(projects: List[Path]) -> Optional[float]:
    """The tempo the projects' audio plays at (the most common one)."""
    from . import setaudio
    seen: Dict[float, int] = {}
    for p in projects:
        for s in sets_here(p):
            try:
                bpm = _set_tempo(s, p)
            except (ValueError, OSError):
                continue
            seen[bpm] = seen.get(bpm, 0) + 1
            break
    return max(seen, key=lambda b: (seen[b], -b)) if seen else None


# --- the sets of a song ------------------------------------------------------------------------------

def ignored(folder: Path) -> List[str]:
    """Sets someone marked Ignore in the Library (song.json "ignore_sets"): not read for lyrics, sections
    or arrangements."""
    from . import song_import as si
    v = si.load_settings(Path(folder)).get("ignore_sets")
    return [str(x) for x in v] if isinstance(v, list) else []


def set_ignored(folder: Path, rel: str, on: bool) -> None:
    from . import song_import as si
    cur = si.load_settings(Path(folder))
    have = [x for x in ignored(folder) if x != rel]
    cur["ignore_sets"] = have + ([rel] if on else [])
    if not cur["ignore_sets"]:
        cur.pop("ignore_sets")
    si.save_settings(Path(folder), cur)


def song_sets(folder: Path, with_ignored: bool = False) -> List[str]:
    """Every set that belongs to a song (paths from the song folder): a download's own sets beside it; a
    song made of projects, its projects and the downloads that are its recording (not other recordings,
    backups or Bridgework's own builds)."""
    folder = Path(folder)
    k = classify(folder)
    skip_sets = set() if with_ignored else set(ignored(folder))
    if k.kind in ("download", "own set"):
        return [p.name for p in sets_here(folder) if p.name not in skip_sets]
    if k.kind != "projects":
        return []
    skip = {d.resolve() for d in k.separate}
    out: List[str] = []

    def go(d: Path, depth: int):
        if d.resolve() in skip:
            return
        out.extend(r for r in (p.relative_to(folder).as_posix() for p in sets_here(d)) if r not in skip_sets)
        if depth < 4:
            for c in subdirs(d):
                go(c, depth + 1)
    go(folder, 0)
    return out


def songs_in(folder: Path) -> List[Path]:
    """The songs a Library folder is or holds at its own level: itself, plus the other recordings nested
    in a song made of projects."""
    k = classify(folder)
    return ([Path(folder)] + list(k.separate)) if k.song else []


def origin(folder: Path, song=None) -> Tuple[str, str]:
    """Where a song's audio and sections come from, in plain words, for the Origin chip: (label, detail).
    Only a download whose MultiTrack.als still has MultiTracks' own section markers is called "MultiTracks";
    one edited in Live, or read from someone's set or Live projects, is a custom edit."""
    folder = Path(folder)
    k = classify(folder)
    notes = " ".join(getattr(song, "notes", []) or [])
    if k.kind == "made":
        return "Bridgework song", "Made in Bridgework: a click and guide from the sections you set"
    if k.kind == "download":
        if k.main and k.main != MAIN_SET:
            return "MultiTracks download", (f"The download as it came, from Live's backup ({k.main}). Its MultiTrack.als "
                                   "was edited in Live and plays as the arrangement Custom edit")
        if "has no section markers" in notes or (song is None and download_edited(folder)):
            return "MultiTracks, edited in Live", "A MultiTracks download whose set was changed and saved in Live: its sections come from the Guide clips"
        return "MultiTracks download", "The MultiTracks download as it came"
    if k.kind == "own set":
        return "MultiTracks, edited in Live", f"Read from {k.main}: the download's own set isn't in the folder"
    if k.kind == "projects":
        return "Ableton song", "Ableton sets made by hand. Each plays its own audio, as it was cut"
    return "", ""


_PLAYED: Dict[tuple, dict] = {}


def played_files(folder: Path, set_rel: str) -> Optional[dict]:
    """The audio files a set's audio tracks play, for the Files chip: {"set", "folder" (the folder they share,
    from the song folder, else the Library, else the full path), "folders": [[folder, files]], "files",
    "missing"}. Each clip's file is found as the importer finds it (setaudio): its path from the set, else its
    full path, else a file of that name in the song folder. None: no such set."""
    folder = Path(folder)
    p = folder / set_rel
    try:
        st = p.stat()
    except OSError:
        return None
    key = (str(p), st.st_mtime, st.st_size)
    if key in _PLAYED:
        return _PLAYED[key]
    from . import als, setaudio
    import xml.etree.ElementTree as ET
    try:
        root = ET.fromstring(als.read_als(p))
    except (OSError, EOFError, ValueError, ET.ParseError):
        return None
    lib = next((d for d in [folder, *folder.parents] if d.name == "Library"), None)

    def shown(f: Path) -> str:
        for base, pre in ((folder, ""), (lib, "Library/")):
            if base is not None:
                try:
                    return pre + f.relative_to(base).as_posix()
                except ValueError:
                    pass
        return f.as_posix()
    seen, missing = {}, 0
    for track in root.iter("AudioTrack"):
        for clip in track.iter("AudioClip"):
            rel, absolute = setaudio._file_ref(clip)          # Live 9+ and Live 8/10 sets
            if not rel and not absolute:
                continue
            hit = setaudio._locate(p.parent, folder, rel, absolute)    # as Live finds it, else by name in the song
            f = hit or ((p.parent / rel) if rel else Path(absolute))
            key_f = os.path.normpath(f.as_posix())
            if key_f in seen:
                continue
            seen[key_f] = hit is not None
            missing += hit is None
    if not seen:
        out = {"set": set_rel, "folder": "", "folders": [], "files": 0, "missing": 0}
    else:
        dirs: Dict[str, int] = {}
        for f in seen:
            d = shown(Path(f).parent)
            dirs[d] = dirs.get(d, 0) + 1
        parts = [d.split("/") for d in dirs]
        common = []
        for bits in zip(*parts):
            if len(set(bits)) != 1:
                break
            common.append(bits[0])
        out = {"set": set_rel, "folder": "/".join(common) or (next(iter(dirs)) if len(dirs) == 1 else ""),
               "folders": sorted([d, n] for d, n in dirs.items()), "files": len(seen), "missing": missing}
    _PLAYED[key] = out
    return out


_EDITED: Dict[tuple, bool] = {}
_BACKUP: Dict[tuple, Optional[str]] = {}


def _named_markers(xml: str) -> int:
    loc = xml[xml.find("<Locators>"):xml.find("</Locators>")]
    return len(re.findall(r'<Name Value="[^"]*[^"\s][^"]*"', loc))


def _plays_download(xml: str) -> bool:
    """Every audio clip in the set plays one of the download's own files in MultiTracks/ (nothing
    consolidated, frozen or recorded): the set as MultiTracks made it."""
    from . import als
    files = 0
    for t in als.tracks(xml):
        if t.kind != "AudioTrack":
            continue
        body = t.body(xml)
        rel = re.findall(r'<RelativePath Value="([^"]+)"', body)
        if any(not r.replace("\\", "/").startswith("MultiTracks/") for r in rel):
            return False
        files += len(rel) or len(re.findall(r"<FileRef>", body))
    return files > 0


def original_backup(folder: Path) -> Optional[str]:
    """A download whose MultiTrack.als was edited in Live and saved over, so MultiTracks' section markers
    are gone (The Joy: cut from 982 to 624 beats, stems consolidated, Guide relabelled): Live kept the set as
    it was downloaded in Backup/. That backup ("Backup/MultiTrack [date].als", the oldest one that still
    has the markers and plays only the download's own files), or None."""
    folder = Path(folder)
    if not download_edited(folder):
        return None
    bdir = folder / "Backup"
    try:
        cands = sorted((p for p in bdir.iterdir() if p.suffix.lower() == ".als" and not _hidden(p)
                        and re.match(r"multi ?track\b", p.name, re.I)), key=lambda p: (p.stat().st_mtime, p.name))
    except OSError:
        return None
    key = (str(folder), tuple((p.name, p.stat().st_mtime, p.stat().st_size) for p in cands))
    if key not in _BACKUP:
        from . import als
        _BACKUP[key] = None
        for p in cands:
            try:
                xml = als.read_als(p)
            except (OSError, EOFError, ValueError):
                continue
            if _named_markers(xml) >= 2 and _plays_download(xml):
                _BACKUP[key] = p.relative_to(folder).as_posix()
                break
    return _BACKUP[key]


def download_edited(folder: Path) -> bool:
    """Whether a download's MultiTrack.als was edited in Live so far that MultiTracks' own section markers
    are gone (its sections come from the Guide clips). False when it can't be told without downloading the
    file from Google Drive."""
    p = Path(folder) / MAIN_SET
    try:
        st = p.stat()
    except OSError:
        return False
    if st.st_size > 0 and getattr(st, "st_blocks", 1) == 0 or getattr(st, "st_flags", 0) & 0x40000000:
        return False                         # online only: not worth a download to label it
    key = (str(p), st.st_mtime, st.st_size)
    if key not in _EDITED:
        from . import als
        try:
            xml = als.read_als(p)
            _EDITED[key] = _named_markers(xml) == 0        # a marker named " " is no section
        except (OSError, EOFError, ValueError):
            _EDITED[key] = False
    return _EDITED[key]


def found(folder: Path) -> dict:
    """What the song's folder holds and what Bridgework made of it, for the song's Library panel: every
    set with what it became (from the last look: existing-set.json) and whether it's ignored, the lyrics,
    and the other recordings that are songs of their own."""
    import json
    from . import song_import as si, existing_lyrics
    folder = Path(folder)
    k = classify(folder)
    try:
        m = json.loads((folder / si.OUTPUT_FOLDER / existing_lyrics.MARKER).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        m = {}
    arrs = m.get("arrangements") or {}
    skipped = {x.get("file"): x.get("reason", "") for x in arrs.get("skipped") or [] if isinstance(x, dict)}
    made_of = {x.get("file"): x.get("name") for x in arrs.get("from") or [] if isinstance(x, dict)}
    cut = {x.get("file"): x.get("cut") for x in arrs.get("from") or [] if isinstance(x, dict) and x.get("cut")}
    ign = set(ignored(folder))
    sets = []
    if k.kind == "download" and k.main and k.main != MAIN_SET:
        sets.append({"file": k.main, "what": "the download as it came (MultiTrack.als was edited): the song is read from this set",
                     "ignored": False, "main": True})
    for rel in song_sets(folder, with_ignored=True):
        name = Path(rel).name
        if rel == k.main:
            what = "the song is read from this set"
        elif rel in ign:
            what = "ignored"
        elif name in made_of:
            what = f"arrangement {made_of[name]}" + (f", plays as cut: {cut[name]}" if name in cut else "")
        elif name in skipped:
            what = "not used: " + skipped[name]
        elif k.kind == "projects":
            what = "a Live project of the song"
        elif name == MAIN_SET and k.main != MAIN_SET:
            what = "edited in Live: an arrangement once it's read"
        elif name == MAIN_SET:
            what = "the MultiTracks set"
        else:
            what = ""
        sets.append({"file": rel, "what": what, "ignored": rel in ign, "main": rel == k.main})
    return {"kind": k.kind, "origin": list(origin(folder)), "sets": sets, "lyrics": {"result": m.get("result", ""), "why": m.get("why", "")},
            "separate": [d.relative_to(folder).as_posix() for d in k.separate]}
