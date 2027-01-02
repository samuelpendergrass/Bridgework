"""Bridgework, the app: Library, Song editor and Services in one page, plus Settings.

    python3 -m bridgework app "<Tracks folder>"

The Tracks folder is the one that holds Library/ (one folder per MultiTracks
download), Services/ and Config/Template/Template.als. It's remembered, so next time
`python3 -m bridgework app` is enough.

Opens http://127.0.0.1:<port>/ (only this Mac can reach it). The song editor is
the same page `song-editor` serves, shown inside the Song editor tab for the
chosen song (at /song/<song folder>/). Nothing here writes to Planning Center
or changes a MultiTracks download.
"""
from __future__ import annotations

import contextlib
import dataclasses
import getpass
import io
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.parse
import uuid
import webbrowser
from types import SimpleNamespace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import shared
from . import timing
from . import applog
from .applog import log
from . import addon, chat, existing_lyrics, editor, match_loudness, scan, set_lyrics, tools
from . import lyric_text
from . import layout as paths
from . import refresh
from . import planning_center as pc
from . import service
from . import production
from . import updater
from . import song_import as si
from . import song_lyrics
from . import rebuild
from . import rehearsal
from . import spanish_engine
from . import tempo
from . import themes
from . import set_rehearsal
from . import custom_tracks
from . import drive_pins
from . import weekend
from . import library as libids
from . import boards, controllers, cue_numbers, cues as cues_mod, midi_listen, midi_ports, rig, taps

AUDIO = (".wav", ".aif", ".aiff", ".mp3", ".m4a")


# ---- settings for this Mac -------------------------------------------------------

def config_path() -> Path:
    return Path.home() / "Library" / "Application Support" / "Bridgework" / "app.json"


def load_config() -> dict:
    p = config_path()
    if not p.exists():                           # from before the app was renamed (newest name first)
        for name in ("StemBridge", "Tracks Builder"):
            old = Path.home() / "Library" / "Application Support" / name / "app.json"
            if not old.exists():
                continue
            try:
                p.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(old, p)
            except OSError:
                p = old
            break
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_config(data: dict) -> dict:
    p = config_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    shared.write_json(p, data)
    return data


def tracks_root(folder) -> Path:
    """The Tracks folder for a path that is either it or its Library folder."""
    folder = Path(folder).expanduser()
    if folder.name == "Library" and not (folder / "Library").is_dir():
        folder = folder.parent
    if not (folder / "Library").is_dir():
        raise ValueError(f"{folder} has no Library folder in it")
    return folder.resolve()


def default_propresenter() -> str:
    return (Path.home() / "Documents" / "ProPresenter" / "Libraries" / "Default").as_uri()


# ---- the library -----------------------------------------------------------------

def folder_parts(name: str) -> dict:
    """'Center (Live)-Church Moments-Ab-66.00bpm' ->
    title Center, artist Church Moments, version Live, key Ab, bpm 66."""
    title, key, bpm = si._folder_info(Path(name))
    m = re.match(r"(.+)-([A-G][b#]?m?)-([\d.]+)bpm$", name)
    artist = version = ""
    if m:
        head = re.split(r"(?<=\S)-(?=\S|$)", m.group(1), maxsplit=1)      # a spaced " - " is part of the title
        artist = head[1].strip(" -") if len(head) > 1 else ""
        v = re.search(r"\(([^)]*)\)\s*$", head[0])
        version = v.group(1) if v else ""
    return {"title": title, "artist": artist, "version": version, "key": key, "bpm": bpm}


_DOWNLOAD_NAME = re.compile(r"-[A-G][b#]?m?-[\d.]+bpm$", re.I)       # "Center (Live)-Church Moments-Ab-66.00bpm"
_SONG_FILES = (".als", ".wav", ".aif", ".aiff", ".mp3", ".m4a")


def looks_like_song(folder: Path) -> bool:
    """A song folder that isn't readable yet, most often a download still being copied into the Library
    (Finder makes the folder first and MultiTrack.als may arrive last): named like a download, or holding a
    MultiTracks folder, or only loose audio or sets so far. It's left out until it's a song, rather than
    showing up as an organizing folder. A loose file in a folder that holds other folders doesn't hide it
    (or the songs in it)."""
    if _DOWNLOAD_NAME.search(folder.name) or (folder / "MultiTracks").is_dir():
        return True
    if scan.subdirs(folder):
        return False
    try:
        return any(k.suffix.lower() in _SONG_FILES and not k.name.startswith(".") for k in folder.iterdir())
    except OSError:
        return False


# What the Library read is doing right now, for the loading screen: {"step", "item", "n", "total", "at"}.
# One dict replaced whole, so a reader on another thread never sees half of it.
PROGRESS: dict = {}


def _progress(step: str, item: str = "", n: int = 0, total: int = 0) -> None:
    global PROGRESS
    PROGRESS = {"step": step, "item": item, "n": n, "total": total, "at": time.time()}


_WALKS = threading.local()
WALK_REUSE = 60.0          # seconds a Library walk is reused by the Service editor's reads (see one_walk)
_SHARED_WALKS: dict = {}   # library path -> (when the walk started, (songs, folders))
_SHARED_LOCK = threading.Lock()
_WALK_LOCKS: dict = {}
_WALK_GEN = [0]            # goes up each time the walks are forgotten


@contextlib.contextmanager
def one_walk(reuse: float = 0.0):
    """Within this block (one GET request), the Library is walked once and the result reused. Finding each
    plan item's song walks the whole Library, and on the Drive every walk lists every folder again, so a
    service with five songs (and the Library's list of services) paid for a walk per song.

    `reuse`: seconds an earlier request's walk may be reused for. Opening a service reads the plan and the
    saved services at once, and every edit that moves the layout reads the plan again; each of those walked
    the whole Library on the Drive. With `reuse`, they share one walk (a request that comes in while another
    is walking waits for it). Library changes made in the app forget it (forget_walks); songs added in Finder
    show within `reuse` seconds, or at once in the Library, which always looks again."""
    from . import songcache
    outer = getattr(_WALKS, "cache", None)
    if outer is None:
        _WALKS.cache = {}
        _WALKS.reuse = reuse
        _WALKS.started = time.time()
    try:
        with songcache.one_look():     # and each song's folder is listed once
            yield
    finally:
        if outer is None:
            _WALKS.cache = None


REUSE_WALK = ("/api/pc/plan", "/api/services")      # GETs that may use a recent walk
KEEP_WALK = ("/api/service/state", "/api/service/version", "/api/service/listen", "/api/service/board", "/api/chat/sections", "/api/chat/send", "/api/chat/stop")                  # POSTs that can't change which songs the Library holds


def forget_walks() -> None:
    """Something in the Library changed through the app: the next read walks it again."""
    with _SHARED_LOCK:
        _SHARED_WALKS.clear()
        _WALK_GEN[0] += 1


def _shared_walk(library: Path):
    key = str(library)
    with _SHARED_LOCK:
        lock = _WALK_LOCKS.setdefault(key, threading.Lock())
    reuse, started = getattr(_WALKS, "reuse", 0.0), getattr(_WALKS, "started", time.time())
    with lock:                           # one walk at a time; a request arriving meanwhile waits and uses it
        with _SHARED_LOCK:
            got = _SHARED_WALKS.get(key)
        # a walk that began after this request did is as fresh as one of its own
        if got and (got[0] >= started or (reuse and time.time() - got[0] <= reuse)):
            timing.note("library walk reused")
            return got[1]
        t0 = time.time()
        with _SHARED_LOCK:
            gen = _WALK_GEN[0]
        res = _walk_now(library)
        res = (tuple(res[0]), tuple(res[1]))
        timing.add("library walk", time.time() - t0)
        with _SHARED_LOCK:
            if gen == _WALK_GEN[0]:      # nothing changed the Library while it was walked
                _SHARED_WALKS[key] = (t0, res)
        return res


def _walk(library: Path):
    """(songs, folders) under the Library. A song is a folder holding MultiTrack.als; any other
    folder is an organizing folder (its songs may sit in folders inside it too). These are real
    folders, so Finder and Google Drive show the same organization the app does."""
    cache = getattr(_WALKS, "cache", None)
    if cache is not None:
        key = str(library)
        if key not in cache:
            cache[key] = _shared_walk(library)
        songs, folders = cache[key]
        return list(songs), list(folders)
    return _walk_now(library)


def song_titles(library: Path) -> list:
    """[(song folder, its title)] for every song in the Library, once per one_walk() block."""
    from . import song_import
    cache = getattr(_WALKS, "cache", None)
    key = ("titles", str(library))
    if cache is not None and key in cache:
        return cache[key]
    out = [(d, song_import._folder_info(d)[0]) for d in _walk(library)[0]]
    if cache is not None:
        cache[key] = out
    return out


def _walk_now(library: Path):
    songs, folders = [], []

    def go(d: Path, depth: int):
        try:
            with os.scandir(d) as it:          # the listing says which are folders, without a look at each
                kids = sorted((Path(e.path) for e in it if e.is_dir() and not e.name.startswith(".")),
                              key=lambda k: k.name.lower())
        except OSError:
            return
        for k in kids:
            _progress("Finding songs", k.relative_to(library).as_posix(), len(songs))
            kind = scan.classify(k)            # what the folder is (si.is_song), asked once
            if kind.song:
                for f in [k] + list(kind.separate):     # the song, and any other recording nested in it
                    si.move_old_output(f)      # "StemBridge" / "Tracks Builder" -> "Bridgework", once
                    songs.append(f)
            elif looks_like_song(k):
                continue                       # still copying in: it shows once MultiTrack.als is there
            elif depth < 4:
                folders.append(k)
                go(k, depth + 1)

    if library.is_dir():
        go(library, 0)
    return songs, folders


def song_folders(library: Path) -> list:
    return sorted(_walk(library)[0], key=lambda d: d.name.lower())


def rel_id(library: Path, folder: Path) -> str:
    """A song's (or folder's) path inside the Library, with / between the parts."""
    return folder.relative_to(library).as_posix()


SF_DATALESS = 0x40000000     # macOS: the file's contents are in the cloud, not on this Mac


def is_online_only(st) -> bool:
    """Google Drive (like iCloud) keeps 'online only' files as placeholders: macOS
    flags them dataless, and they take no disk space. Either sign counts."""
    if getattr(st, "st_flags", 0) & SF_DATALESS:
        return True
    return st.st_size > 0 and getattr(st, "st_blocks", 1) == 0


def song_files(folder: Path) -> list:
    from . import made, setsong
    main = si.main_set(folder)
    if setsong.is_set_song(folder):
        # a song made of Live projects: its sets, then every audio file in its projects (not backups)
        sets = [folder / r for r in setsong.projects(folder)]
        other = [d.resolve() for d in scan.classify(folder).separate]     # other recordings are songs of their own
        audio = sorted(f for f in folder.rglob("*") if f.suffix.lower() in AUDIO and f.is_file()
                       and not any(p.lower() in ("backup", "bridgework") for p in f.relative_to(folder).parts[:-1])
                       and not any(d in f.resolve().parents for d in other))
        return sets + audio
    files = [folder / made.path(folder).relative_to(folder)] if main is None and made.is_made(folder) else \
        [folder / (main or si.MAIN_SET)]
    mt = folder / "MultiTracks"
    if mt.is_dir():
        files += sorted(f for f in mt.rglob("*") if f.is_file() and f.suffix.lower() in AUDIO)
    if main and main != si.MAIN_SET and (folder / si.MAIN_SET).is_file():
        # read from the download's backup: the edited MultiTrack.als is an arrangement with Live's own audio
        files.append(folder / si.MAIN_SET)
        proc = folder / "Samples" / "Processed"
        if proc.is_dir():
            files += sorted(f for f in proc.rglob("*") if f.is_file() and f.suffix.lower() in AUDIO)
    return files


def local_files(folder: Path, files: list = None) -> dict:
    """How much of a song is on this Mac, in files and bytes. `files`: its file list when already known
    (from the Library's cache), so working it out doesn't read the song's sets again."""
    files = song_files(folder) if files is None else files
    mt = folder / "MultiTracks"
    total = online = size = online_bytes = 0
    for f in files:
        try:
            st = f.stat()
        except OSError:
            continue
        total += 1
        size += st.st_size
        if is_online_only(st):
            online += 1
            online_bytes += st.st_size
    # stems: the audio in its MultiTracks folder, at any depth (a download may keep them in a folder inside it);
    # a song with no MultiTracks folder (made of Live projects) has the audio its projects play
    audio = [f for f in files[1:] if f.suffix.lower() in AUDIO]
    stems = [f for f in audio if mt in f.parents] if mt.is_dir() else audio
    return {"files": total, "online": online, "bytes": size, "online_bytes": online_bytes, "stems": len(stems)}


def _lyrics_state(folder: Path) -> tuple:
    """(has lyrics, has tapped timing, the layouts made in the editor, the song's default layout, where they show)."""
    try:
        t = json.loads((folder / si.OUTPUT_FOLDER / "lyrics.json").read_text(encoding="utf-8")).get("text")
    except (OSError, ValueError):
        return False, False, [], lyric_text.DEFAULT, {}
    if not t or not t.get("blocks"):
        return False, False, [], lyric_text.DEFAULT, {}
    blocks = ((t.get("timing") or {}).get("blocks") or {})
    timed = any(x is not None for b in blocks.values() if isinstance(b, dict) for x in (b.get("offsets") or []))
    made = []
    for b in t["blocks"]:
        for k in ((b or {}).get("slides") or {}):
            if k != lyric_text.DEFAULT and k not in made:
                made.append(k)
    d = (t.get("timing") or {}).get("default_layout")
    return True, timed, made, (d if d == lyric_text.DEFAULT or d in made else lyric_text.DEFAULT), lyric_text.screen_map(t)


def song_facts(folder: Path) -> dict:
    """What a service shows about a song that comes from its files: lyrics, arrangements, mixes, and its
    file list. Kept with the song's folder fingerprint (songcache), so a song that is only online in
    Google Drive isn't fetched each time a service opens. How much is on this Mac is worked out from the
    file list every time (local_files), never kept."""
    from . import made as _made, songcache

    def compute() -> dict:
        lyrics, timed, layouts, default_layout, screen = _lyrics_state(folder)
        sset = si.load_settings(folder)
        try:
            files = [f.relative_to(folder).as_posix() for f in song_files(folder)]
        except (OSError, ValueError):
            files = []
        return {"lyrics": lyrics, "timed": timed, "layouts": layouts, "default_layout": default_layout, "screen": screen,
                "arrangements": saved_arrangements(folder),
                "mixes": [m["name"] for m in si.clean_mixes(sset.get("mixes"))[0]],
                "default_mix": si.clean_mixes(sset.get("mixes"), sset.get("default_mix"))[1],
                "made": _made.is_made(folder), "files": files,
                "reference_file": bool(si.song_reference(folder).get("file"))}
    return songcache.facts(folder, compute)


def _custom_count(folder: Path) -> int:
    try:
        data = json.loads((folder / si.OUTPUT_FOLDER / "Custom" / "custom.json").read_text(encoding="utf-8"))
        return sum(1 for x in data.get("tracks") or [] if isinstance(x, dict) and x.get("role") != "reference")
    except (OSError, ValueError, AttributeError):
        return 0


def newest_build(folder: Path, title: str, arrangement: str = None):
    """The song's set for an arrangement ("<title> [<arrangement>].als", or an older vN build)."""
    from .cli import find_song_build
    return find_song_build(folder, title, arrangement)


WHOLE = "Complete Multitracks"      # the song as imported: the MultiTracks download in its own order
OLD_WHOLE = ("Straight through",)


def arrangement_label(title: str, name: str) -> str:
    """How an arrangement is shown everywhere: 'Center [Short]', 'Center [Complete Multitracks]'."""
    whole = not name or name in OLD_WHOLE or name == WHOLE or name.endswith(" " + WHOLE)
    return f"{title} [{WHOLE if whole else name}]"


def complete_name(title: str) -> str:
    return arrangement_label(title, WHOLE)


def saved_arrangements(folder: Path) -> list:
    """The arrangements saved with a song: [{name, sequence}]."""
    return [{"name": a.get("name", ""), "sequence": list(a.get("sequence") or []),
             **({"bpm": a["bpm"]} if a.get("bpm") else {})}
            for a in (si.load_settings(folder).get("arrangements") or []) if isinstance(a, dict) and a.get("name")]


PICK_VERSION = "Pick a version"


def resolve_song(lib: Path, it, state: dict):
    """(folder or None, every matching folder) for a plan item. One match is used as it is;
    with several, the service uses the one picked for it (service.json songs[id].folder) and
    otherwise waits for a pick. A pick is kept per service only: another week may want
    another version."""
    from .cli import find_song_folders
    att = (state.get("attached") or {}).get(str(it.id))
    if att:                              # a library song the service attached to this plan item by hand
        f = lib / att
        if not f.is_dir():               # saved before the song moved into a Library folder: find it by name
            f = next((d for d in song_folders(lib) if d.name == Path(att).name), f)
        if not f.is_dir():               # that copy went when one was kept (resolve_copies): the one that stayed
            left = linked_copies(lib, f)[1:]
            f = left[0] if len(left) == 1 else f
        return (f, [f]) if f.is_dir() and si.is_song(f) else (None, [])
    hits = find_song_folders(lib, it.title)
    picked = ((state.get("songs") or {}).get(it.id) or {}).get("folder")
    if picked:
        f = lib / picked
        same = [h for h in hits if h.resolve() == f.resolve()] or \
            [h for h in hits if h.name == Path(picked).name]      # a pick saved before the song moved folders
        if len(same) == 1:
            return same[0], hits
    return (hits[0] if len(hits) == 1 else None), hits


ITEM_TYPES = ("song", "countdown", "video", "header", "other")


def item_type(it, state: dict, countdown: bool = False) -> tuple:
    """(type, guessed): what an item is, one of ITEM_TYPES. The service's own choice (service.json
    item_types[item id]) wins; else it's worked out from what Planning Center says and the title."""
    mine = (state.get("item_types") or {}).get(str(it.id))
    if mine in ITEM_TYPES:
        return mine, False
    if it.kind == "song":
        return "song", True
    if it.kind == "header":
        return "header", True
    if countdown:
        return "countdown", True
    if it.kind == "media" or production.VIDEO_ITEM.match(it.title or ""):
        return "video", True
    return "other", True


def apply_types(raw: list, state: dict) -> list:
    """Items the service typed as a header are headers to the Live set (no locator, no pause)."""
    mine = state.get("item_types") or {}
    if not any(v == "header" for v in mine.values()):
        return raw
    return [dataclasses.replace(i, kind="header") if mine.get(str(i.id)) == "header" and i.kind != "header" else i
            for i in raw]


def drop_left_out(raw: list, state: dict) -> list:
    """The plan without the items this service leaves out of its Live set (service.json left_out = item ids).
    They stay in the saved plan, so a Planning Center refresh doesn't bring them back."""
    out = {str(x) for x in (state.get("left_out") or [])}
    return [i for i in raw if str(i.id) not in out] if out else raw


def attach_items(raw: list, state: dict) -> list:
    """Plan items that Planning Center doesn't tag as songs but the service attached a library song to
    (service.json attached[item id] = song folder) count as songs from here on."""
    att = state.get("attached") or {}
    if not att:
        return raw
    return [dataclasses.replace(it, kind="song") if it.kind not in ("song", "header") and str(it.id) in att else it
            for it in raw]


def resolve_items(lib: Path, raw: list, items: list, state: dict) -> None:
    """Point each song at its folder (the picked version, or the only one). A song without tracks gets
    a pad under the whole song unless this service has said otherwise (an entry, or false for none)."""
    from . import made
    for it, eff in zip(raw, items):
        if it.is_song:
            eff.folder = resolve_song(lib, it, state)[0]
            if eff.folder is not None and made.is_made(eff.folder):
                pads = state.setdefault("item_pads", {})
                if str(it.id) not in pads:
                    spec = made.load(eff.folder) or {}
                    bars = spec.get("count_in", 0) + sum(s["bars"] for s in spec.get("sections") or [])
                    pads[str(it.id)] = {"in": 0, "len": max(1, bars), "root": "self"}


def song_map(folder: Path) -> dict:
    """A song's sections and length from its set's locators, in seconds, without opening its audio (a copy
    may be online only): {"bpm", "length", "sections": [[name, start, end]]}, or {} if it can't be read."""
    from . import made as _made, als
    main = si.main_set(folder)
    try:
        if main is None:
            if not _made.is_made(folder):
                from . import setsong
                if not setsong.is_set_song(folder):
                    return {}
                song = setsong.song(folder)         # a folder of Live projects: its first project's sections
                spb = 60 / song.bpm
                return {"bpm": song.bpm, "length": song.length * spb,
                        "sections": [[n, a * spb, b * spb] for n, a, b in si.source_sections(song)]}
            song = si.read_multitracks(folder)          # a song without tracks: its own small spec
            spb = 60 / song.bpm
            return {"bpm": song.bpm, "length": song.length * spb,
                    "sections": [[n, a * spb, b * spb] for n, a, b in si.source_sections(song)]}
        xml = als.read_als(folder / main)
    except (OSError, EOFError, ValueError):
        return {}
    _, _, bpm = si._folder_info(folder)
    t = re.search(r"<Tempo>.*?<(?:Manual|FloatEvent)[^>]*Value=\"([\d.]+)\"", xml, re.S)
    bpm = bpm or (float(t.group(1)) if t else 120.0)
    loc = xml[xml.find("<Locators>"):xml.find("</Locators>\n", xml.find("<Locators>") + 12)]
    marks = sorted((float(a), n.strip()) for a, n in re.findall(r"<Time Value=\"([\d.]+)\" />\s*<Name Value=\"([^\"]*)\"", loc))
    end = als.song_end(xml)
    named = [(a, n) for a, n in marks if n]
    if not named:                    # a download that lost its markers: the sections a hand-built set has
        from .arrange import sections_from_sets
        try:
            found, _ = sections_from_sets(folder)
        except (OSError, EOFError, ValueError):
            found = []
        named = [(x.time, x.name) for x in found if x.name]
        marks = marks + [(x.time, "") for x in found if not x.name]
    stops = [a for a, n in marks if not n and (not named or a > named[-1][0])]
    last = min(stops) if stops else end
    secs = [[n, a, named[k + 1][0] if k + 1 < len(named) else last] for k, (a, n) in enumerate(named)]
    if secs and secs[0][1] > 0 and not si.is_count_in(secs[0][0]):
        secs.insert(0, ["Count In", 0.0, secs[0][1]])
    spb = 60 / bpm
    return {"bpm": bpm, "length": max(end, last) * spb, "sections": [[n, a * spb, b * spb] for n, a, b in secs]}


def arrangement_sections(folder: Path) -> dict:
    """What plays in each of a song's arrangements, for the Library's Arrangements panel: {"colors": the song's own
    section colors, "arrangements": [{"name", "default", "sections": [[name, bars]]}]}, the whole song first, count-ins left out. One that
    can't be laid out says why in "error" instead. Laid out as it builds (arrange.place), so a shortened part is its
    own length, and an arrangement that plays an Ableton set has the set's own parts."""
    from . import arrange
    settings = si.load_settings(folder)
    out = {"colors": settings.get("colors") or {}, "arrangements": []}
    try:
        song = si.read_multitracks(folder)
    except (OSError, EOFError, ValueError) as e:
        return dict(out, error=str(e))

    def bars(rows) -> list:
        return [[n, round((b - a) / song.numerator, 2)] for n, a, b in rows if b > a and not si.is_count_in(n)]
    whole = si.source_sections(song) if any(x.name for x in song.sections) else []      # else it's one nameless stretch
    out["arrangements"].append({"name": folder.name, "default": True, "sections": bars(whole)})
    for a in settings.get("arrangements") or []:
        if not isinstance(a, dict):
            continue
        row = {"name": a.get("name", ""), "default": False, "sections": []}
        try:
            row["sections"] = bars((p.name, p.dst_start, p.dst_end) for p in arrange.place(song, a.get("sequence") or [])[0])
        except (OSError, EOFError, ValueError) as e:
            row["error"] = str(e)
        out["arrangements"].append(row)
    return out


def compare_about(root: Path, lib: Path, folder: Path, used: dict) -> dict:
    """What a copy is, for the Compare window: its download (artist, version, key, tempo, stems and their
    sizes, when it was added), whether it's on this Mac, where it was last used, and its song map."""
    fid = rel_id(lib.resolve(), folder.resolve())
    mt = folder / "MultiTracks"
    stems = []
    if mt.is_dir():
        for f in sorted(mt.iterdir(), key=lambda p: p.name.lower()):
            if f.is_file() and f.suffix.lower() in AUDIO:
                try:
                    stems.append([f.name, f.stat().st_size])
                except OSError:
                    pass
    try:
        added = libids._born(folder)
    except OSError:
        added = 0
    projects = None
    from . import setsong
    if setsong.is_set_song(folder):
        try:                              # a folder of Live projects: its arrangements and keys
            projects = [{"name": g["variant"] or "", "keys": [k for _, k in g["sets"] if k], "sets": len(g["sets"]),
                         "bpm": g["bpm"]} for g in setsong.layouts(folder)]
        except (OSError, ValueError):
            projects = []
    return dict(folder_parts(folder.name), main=si.main_set(folder) or "", files=local_files(folder), stems=stems,
                added=added, used=used.get(fid, ""), map=song_map(folder), projects=projects,
                colors=si.load_settings(folder).get("colors") or {})


def compare_wave(folder: Path) -> dict:
    """The Guide's waveform (else the Click's) for the Compare window: {"p": peaks, "s": seconds, "stem"},
    or {"online": true} when it's only in Google Drive (reading it would download it)."""
    from .editor import peaks, peaks_seconds
    mt = folder / "MultiTracks"
    files = [f for f in (sorted(mt.iterdir()) if mt.is_dir() else []) if f.suffix.lower() in (".wav", ".aif", ".aiff")]
    pick = next((f for w in ("guide", "click") for f in files if w in f.name.lower() and "-1." not in f.name), None)
    if pick is None:
        return {}
    try:
        if is_online_only(pick.stat()):
            return {"online": True, "stem": pick.stem}
    except OSError:
        return {}
    return {"p": peaks(pick), "s": peaks_seconds(pick), "stem": pick.stem}


def _set_keys(folder: Path, sequence) -> list:
    """[(key, project)] an arrangement has audio in, when it plays Live projects (his key copies)."""
    from . import setaudio, setsong
    rel = setaudio.set_of(sequence)
    try:
        if not rel and not sequence and setsong.is_set_song(folder):
            ls = setsong.layouts(folder)
            rel = ls[0]["sets"][0][0] if ls else ""
        g = setsong.layout_of(folder, rel) if rel else None
    except (OSError, ValueError):
        return []
    return [(k, r) for r, k in g["sets"] if k] if g else []


def version_hints(root: Path) -> dict:
    """{song folder id: "Victorville · Nov 21"}: where each picked or linked version was last used."""
    out, base = {}, paths.services_dir(root)
    for type_dir in sorted(base.iterdir()) if base.is_dir() else []:
        if not type_dir.is_dir() or type_dir.name in (paths.OLD, paths.DELETED) or type_dir.name.startswith("."):
            continue
        for d in type_dir.iterdir():
            st = load_state(d) if d.is_dir() else {}
            m = st.get("plan") or {}
            when = m.get("date") or ""
            for fid in [(o or {}).get("folder") for o in (st.get("songs") or {}).values()] + list((st.get("attached") or {}).values()):
                if fid and when >= (out.get(fid) or ("", ""))[0]:
                    out[fid] = (when, f"{m.get('service_type') or type_dir.name} · "
                                      f"{pc.short_dates('', when) if when else ''}".strip(" ·"))
    return {k: v[1] for k, v in out.items()}


def version_choice(lib: Path, f: Path, used: dict) -> dict:
    fid = rel_id(lib.resolve(), f.resolve())
    info = folder_parts(f.name)
    main = f / (si.main_set(f) or si.MAIN_SET)
    try:
        got = time.strftime("%b %Y", time.localtime((main if main.exists() else f).stat().st_mtime))
    except OSError:
        got = ""
    name = info["title"] + (f" ({info['version']})" if info["version"] else "")
    return {"folder": fid, "label": " · ".join(x for x in (name, info["artist"], info["key"],
                                                             f"{info['bpm']:g} bpm" if info["bpm"] else "") if x),
            "downloaded": got, "used": used.get(fid, ""), "in": Path(fid).parent.as_posix() if Path(fid).parent.name else "",
            "arrangements": len(song_facts(f)["arrangements"])}


def linked_copies(lib: Path, f: Path) -> list:
    """The Library's songs with the title of the one a service linked to an item, that one among them. A link names one
    copy, so without these a service on one copy looked like it was missing the arrangements saved with another."""
    from .cli import _title_key
    want = _title_key(folder_parts(f.name)["title"])
    same = [d for d, t in song_titles(lib) if _title_key(t) == want]
    return same if any(d.resolve() == f.resolve() for d in same) else [f] + same


def song_copies(lib: Path, folders: list) -> list:
    """Several Library songs one title fits, to pick from: [{"folder", "label"}], named by what tells them apart
    (the folder they're in, when they are otherwise the same)."""
    rows = [version_choice(lib, f, {}) for f in folders]
    where = [str(Path(r["folder"]).parent) for r in rows]
    alike = len({r["label"] for r in rows}) < len(rows)
    return [{"folder": r["folder"], "label": ((("Library" if w == "." else w) if len(set(where)) == len(rows)
                                                else Path(r["folder"]).name) if alike else r["label"])}
            for r, w in zip(rows, where)]


def played_set(folder: Path, sequence, key: str = None) -> str:
    """The custom .als a song plays as this arrangement (from the song folder), or "" when it plays the
    MultiTracks download: a set arrangement's set, or a song made of Live projects; with several key copies,
    the one a service in `key` plays (setaudio.song_for picks the same)."""
    from . import setaudio, setsong
    rel = setaudio.set_of(sequence)
    if not rel:
        if sequence or not setsong.is_set_song(folder):
            return ""
        ls = setsong.layouts(folder)
        chosen = si.load_settings(folder).get("set_main")
        rel = chosen if any(chosen == r for g in ls for r, _ in g["sets"]) else (ls[0]["sets"][0][0] if ls else "")
    return setsong.variant(folder, rel, key) if rel and key else rel


def item_checks(root: Path, it, eff, row: dict, state: dict, pplan, folder: Optional[Path]) -> list:
    """What a plan item still needs before a good build, as [{"what", "note"}] (the Library's service
    timeline shows a green check when the list is empty). Songs: in the library, stems on this Mac,
    lyrics and their timing, a reference, a mix, and an arrangement that matches Planning Center.
    The countdown: a file for each video track and where its clock reads zero."""
    out = []
    # fix: where it's fixed, for the Library's shortcut: "service" (this item in the Service editor),
    # "song:<tab>" (the Song editor on that tab) or "settings:<section>"
    add = lambda what, note, fix="service": out.append({"what": what, "note": note, "fix": fix})
    if it.is_song:
        if folder is None:
            # the same words the Service editor uses for the song
            if row.get("versions"):
                add("pick a version", f"{len(row['versions'])} versions of this song are in the Library. "
                                      "Pick the one this service plays")
            else:
                add("not in the library", row.get("error") or "Not in the library")
            return out
        files = row.get("files") or {}
        if row.get("made"):
            pass                                   # no MultiTracks: Bridgework makes the click and guide
        elif not files.get("stems"):
            add("stems", "No stems in its MultiTracks folder", "song:stems")
        elif files.get("online"):
            add("stems", f"{files['online']} files are online only; keep the song on this Mac (pin it in Finder)", "song:stems")
        if not row.get("lyrics"):
            add("lyrics", "No lyrics yet", "song:lyrics")
        elif not row.get("timed"):
            add("lyric timing", "Lyrics aren't tapped, so no lyric cues", "song:lyrics")
        else:
            from . import spanish_lyrics
            sp = spanish_lyrics.folder_status(folder)
            if sp and sp["slides"] and not sp["filled"]:
                add("spanish", "No Español lyrics yet", "song:lyrics")
            elif sp and sp["translated"]:
                # there is Spanish, but some of it no one has marked checked (typed or translated): not "missing"
                add("spanish check", f"{sp['translated']} Español slides not marked checked yet "
                                     "(Song editor > Lyrics > Español: click a slide's Translated tag once it's right)", "song:lyrics")
        try:
            rel = played_set(folder, eff.sequence, getattr(eff, "key", None))
        except (OSError, ValueError):
            rel = ""
        if rel:
            # a custom .als plays its own reference track (a muted Song / MP3 / Reference track), never the main one
            from . import setaudio
            if not setaudio.reference_name(folder, rel):
                add("reference", f"{Path(rel).stem} has no reference track (a muted track named Song, MP3 or Reference), "
                                 "so none plays with this arrangement. Add one to the set in Live", "song:song")
        elif not (row["reference_file"] if "reference_file" in row else si.song_reference(folder).get("file")):
            add("reference", "No reference recording chosen", "song:tracks")
        mix = ((state.get("songs") or {}).get(str(it.id)) or {}).get("mix")
        # every song should play with a mix: this service's pick, else the song's default
        mixes, default = row.get("mixes") or [], row.get("default_mix")
        if isinstance(mix, dict) or mix and mix in mixes:          # (a dict: a mix made for this service)
            pass
        elif mix == "" and mixes:
            add("mix", "This service plays it with no mix")
        elif not mixes:
            add("mix", "The song has no mixes yet. Make one in the Song editor > Stems & routing", "song:stems")
        elif mix and not default:
            add("mix", f"The mix {mix!r} this service picked is gone and the song has no default mix")
        elif not mix and not default:
            add("mix", "The song has mixes but no default, and this service doesn't pick one")
        pc_arr = (it.arrangement or "").strip()
        chosen = ((state.get("songs") or {}).get(str(it.id)) or {}).get("arrangement")
        if eff.sequence:
            try:
                from . import arrange
                arrange.place(si.read_multitracks(folder), eff.sequence)
            except arrange.SectionNotFound as e:
                add("arrangement", f"Planning Center's order doesn't fit the song: {e}", "song:arrange")
            except Exception:
                pass
        elif pc_arr and not chosen and not row.get("saved_arrangement") and it.sequence == []:
            add("pick an arrangement", f"Planning Center's arrangement {pc_arr!r} doesn't match an arrangement in the Library. "
                                       "Pick one for this service; until then the song plays as downloaded")
        return out
    if row.get("countdown"):
        vids = getattr(pplan, "videos", None) or []
        if not vids:
            add("video", "No video tracks in Settings > Production tracks", "settings:production")
        for v in vids:
            if not v.get("file") and v.get("part") == 2:
                continue                # the countdown has no second file: nothing to play on this track
            if not v.get("file"):
                add("video", f"{v['name']}: no file chosen", "settings:production")
            elif not (Path(pplan.config) / production.VIDEOS / v["file"]).is_file():
                add("video", f"{v['name']}: {v['file']} isn't in Config/{production.VIDEOS}", "settings:production")
        if vids and not any(v.get("length") for v in vids) and not (it.length or 0):
            add("zero point", "No \"Ends at\" on the video and no length in Planning Center; it ends with its file",
                "settings:production")
    return out


def use_library_arrangements(lib: Path, raw: list, items: list, state: dict) -> None:
    """Songs set to one of their own saved arrangements in the service editor play its
    current section order (it may have been edited since it was picked). One changed for this service
    (weekend.py) plays as it is here, fitted to the song's sections as they are now."""
    songs = state.get("songs") or {}
    for it, eff in zip(raw, items):
        arr = (songs.get(it.id) or {}).get("arrangement") or {}
        if weekend.is_version(arr):
            f = eff.folder or resolve_song(lib, it, state)[0]
            if f is None:
                continue
            if arr.get("bpm"):
                eff.arr_bpm = arr["bpm"]
                if eff.bpm is None:
                    eff.bpm = float(arr["bpm"])
            try:
                song = si.read_multitracks(f)
                version, eff.version_lost = weekend.fit(arr, song)
                eff.sequence, eff.version = version["sequence"], version
                eff.version_drift = weekend.drift(arr, song, saved_arrangements(f), it)
            except (LookupError, OSError, EOFError, ValueError) as e:
                log.info("Couldn't read %s for its version here: %s", f.name, e)
            continue
        if not arr.get("library"):
            continue
        f = eff.folder or resolve_song(lib, it, state)[0]
        if f is None:
            continue
        a = next((a for a in saved_arrangements(f) if a["name"] == arr.get("name")), None)
        if a:
            eff.sequence = a["sequence"]
            if a.get("bpm"):
                eff.arr_bpm = a["bpm"]
                if eff.bpm is None:          # the service's own tempo, if it set one, comes first
                    eff.bpm = float(a["bpm"])


def arrangements(folder: Path, title: str) -> list:
    """The song as imported (always read only), then the arrangements saved with it. A song
    made without tracks has "Custom Song" first instead, which can be edited."""
    from . import made as _made
    cur = si.load_settings(folder)
    saved = cur.get("arrangements") or []
    custom = _made.is_made(folder)
    from . import setsong
    projects = not custom and setsong.is_set_song(folder)
    base = si.load_settings(folder).get("base_name") or "Live projects"
    out = [{"name": folder.name, "label": f"{title} [Custom Song]" if custom else
            arrangement_label(title, base) if projects else complete_name(title),
            "default": True, "locked": not custom, "sections": None}]
    out += [{"name": a.get("name", ""), "label": arrangement_label(title, a.get("name", "")), "default": False,
             "locked": bool(a.get("locked")), "sections": len(a.get("sequence") or []), "set": a.get("set") or "",
             **({"same": True} if rebuild.is_same(folder, a.get("set") or "", cur) else {})}
            for a in saved if isinstance(a, dict)]
    for a in out:
        b = newest_build(folder, title, None if a["default"] else a["name"])
        a["build"] = b.name if b else None
    return out


def setup_state(folder: Path, has_build: bool) -> dict:
    """The next thing a song needs, for the Song setup column."""
    lyrics, timed = _lyrics_state(folder)[:2]
    if not lyrics:
        return {"state": "todo", "text": "Lyrics not started", "tab": "lyrics"}
    if not timed:
        return {"state": "part", "text": "Lyric timing not tapped", "tab": "lyrics"}
    if set_lyrics.untimed(folder):               # some of its words have no timing, so it can't build with lyrics
        return {"state": "part", "text": "Some lyric timing not tapped", "tab": "lyrics"}
    if not has_build:
        return {"state": "part", "text": "Not built yet", "tab": "stems"}
    return {"state": "done", "text": "Ready", "tab": "stems"}


SEEN: dict = {}               # song folder name -> (bytes on this Mac, when that last went up)
ACTIVE_FOR = 30               # seconds: a song whose local bytes went up this recently is downloading


def download_state(name: str, files: dict):
    """Progress for a song that is coming down from Google Drive, whoever started it:
    Drive itself (a song just pinned in Finder), or the song editor reading the stems.
    Drive fills each file in one go, so progress moves a file at a time."""
    now = time.time()
    local = files["bytes"] - files["online_bytes"]
    prev = SEEN.get(name)
    if prev is None or local < prev[0]:
        SEEN[name] = (local, 0.0)
    elif local > prev[0]:
        SEEN[name] = (local, now)
    if not files["online"] or now - SEEN[name][1] >= ACTIVE_FOR:
        return None
    return {"done_files": files["files"] - files["online"], "total_files": files["files"],
            "done_bytes": local, "total_bytes": files["bytes"]}


IMPORTS: dict = {}            # song id -> ("running" | "done", the folder's .als/.pro signature)
_imp_lock = threading.Lock()


def maybe_import_existing(fid: str, folder: Path, files: dict) -> bool:
    """A song that has no lyrics yet, whose folder holds a .pro and a hand-made set with a
    matching lyrics MIDI track, gets them imported (once, in the background; again if those
    files change). Anything that doesn't line up is left for the usual setup."""
    if files["online"] or editing(folder):     # not while someone has it open in the Song editor
        return False
    sig = existing_lyrics._signature(folder)
    if not any(n.lower().endswith(".pro") for n, _, _ in sig) and not any(
            n.lower().endswith(".als") and n != (si.main_set(folder) or si.MAIN_SET) for n, _, _ in sig):
        from . import libcache
        libcache.mark_checked(fid)
        return False                      # nothing but the download: no finished set or lyrics to read
    with _imp_lock:
        cur = IMPORTS.get(fid)
        if cur and (cur[0] == "running" or cur[1] == sig):
            return cur[0] == "running"
        IMPORTS[fid] = ("running", sig)

    def run():
        try:
            existing_lyrics.try_import(folder)
        finally:
            with _imp_lock:
                IMPORTS[fid] = ("done", sig)
            from . import libcache
            libcache.mark_checked(fid)
    threading.Thread(target=run, daemon=True).start()
    return True


def editing(folder: Path):
    """Who has this song open in the Song editor right now (on any Mac), or None."""
    return shared.Locks(Path(folder) / si.OUTPUT_FOLDER).current()


def check_not_editing(folders, doing: str = "editing {name}") -> None:
    """Refuse to change songs someone has open in the Song editor on another Mac."""
    for f in folders:
        other = shared.Locks(Path(f) / si.OUTPUT_FOLDER).other_app()
        if other:
            raise shared.Busy(other, doing.format(name=folder_parts(Path(f).name)["title"]))


def _import_marker(folder: Path) -> dict:
    try:
        return json.loads((folder / si.OUTPUT_FOLDER / existing_lyrics.MARKER).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _imported_note(folder: Path) -> str:
    m = _import_marker(folder)
    return m.get("why", "") if m.get("result") == "imported" else ""


def song_entry(folder: Path, library: Path = None, fmap: dict = None, pins: Optional[set] = None) -> dict:
    """A song for the Library list. `pins`: what drive_pins.pinned_ids() gave, when it's already been read."""
    info = folder_parts(folder.name)
    from . import setsong
    projects = setsong.is_set_song(folder)
    if projects:                         # a folder of Live projects: its first project's key and tempo
        try:
            g = setsong.layouts(folder)[0]
            info.update(key=g["sets"][0][1] or info["key"], bpm=g["bpm"])
        except (IndexError, OSError, ValueError):
            pass
    arrs = arrangements(folder, info["title"])
    files = local_files(folder)
    fid = rel_id(library, folder) if library else folder.name
    importing = maybe_import_existing(fid, folder, files) if library else False
    lock = editing(folder)
    from . import made as _made, art as _art
    group = fid.rpartition("/")[0]
    if library and fmap is None:
        fmap = libids.folder_map(library, _walk(library)[1])
    ids = libids.song_info(folder)
    sid = libids.song_id(folder) if library else ids["id"]
    return dict(info, folder=fid, group=group, id=sid, borrowed=libids.borrowed_paths(ids, fmap or {}, group),
                arrangements=arrs, files=files, made=_made.is_made(folder), projects=projects,
                editing=shared.holder(lock) if lock and lock.get("app") != shared.APP_ID else None,
                setup=setup_state(folder, any(a["build"] for a in arrs)), importing=importing,
                imported=_imported_note(folder), set_lyrics=set_lyrics.summary(folder),
                sets=(_import_marker(folder).get("arrangements") or {}), found=scan.found(folder),
                custom=_custom_count(folder), downloading=download_state(fid, files), art=_art.find(folder),
                pinned=drive_pins.is_pinned(folder, drive_pins.pinned_ids() if pins is None else pins), added=libids.added(folder))


LOCK_FRESH = shared.STALE    # the editing Mac rewrites its lock every minute; one untouched this long is stale


def _lock_is_fresh(folder: Path) -> bool:
    """Whether the song's editing lock is recent enough to be read (its modified time, read without a download)."""
    try:
        return time.time() - (Path(folder) / si.OUTPUT_FOLDER / "editing.json").stat().st_mtime < LOCK_FRESH
    except OSError:
        return False


def cached_entry(d: Path, lib: Path, fmap: dict, ids_out: dict = None, pins: Optional[set] = None) -> dict:
    """A song's Library entry: from this Mac's cache while its folder hasn't changed (nothing in it read
    again, so nothing downloaded from Drive), else read in full and kept. What changes from moment to
    moment (files on this Mac, its pin, who has it open, a download or an import) is worked out every time."""
    from . import libcache
    fid = rel_id(lib, d)
    got = libcache.get(fid, libcache.fingerprint(d))
    if got is None:
        entry = song_entry(d, lib, fmap, pins)
        fp = libcache.fingerprint(d)          # after: a first look gives the song its id (a file in its folder)
        info = libids.song_info(d)
        libcache.put(fid, fp, entry, {"files": [f.relative_to(d).as_posix() for f in song_files(d)], "info": info,
                                      "checked": not (entry.get("importing") or entry["files"]["online"] or editing(d))})
        if ids_out is not None:
            ids_out[d] = info
        return entry
    if ids_out is not None:
        ids_out[d] = got.get("info")
    paths = [d / f for f in got.get("files") or []]
    files = local_files(d, paths)
    lock = editing(d) if _lock_is_fresh(d) else None
    group = fid.rpartition("/")[0]
    # what the folder's own sets add to its lyrics: once per version of its folder, when its files are on this Mac
    look = not got.get("checked")
    return dict(got["entry"], folder=fid, group=group, files=files,
                borrowed=libids.borrowed_paths(got.get("info") or {}, fmap or {}, group),
                importing=maybe_import_existing(fid, d, files) if look else False,
                editing=shared.holder(lock) if lock and lock.get("app") != shared.APP_ID else None,
                downloading=download_state(fid, files), pinned=drive_pins.is_pinned(d, pins), added=libids.added(d))


def library_payload(root: Path) -> dict:
    from . import libcache
    lib = root / "Library"
    _progress("Finding songs")
    songs, folders = _walk(lib)
    songs.sort(key=lambda d: d.name.lower())
    _progress("Reading folders", "", 0, len(folders))
    fmap = libids.folder_map(lib, folders)
    entries, infos, pins = [], {}, drive_pins.pinned_ids()
    for i, d in enumerate(songs):
        # what each song is on this Mac (online or here), its sets, arrangements and lyrics
        _progress("Reading songs", folder_parts(d.name)["title"] or d.name, i + 1, len(songs))
        entries.append(cached_entry(d, lib, fmap, infos, pins))
    libcache.save([e["folder"] for e in entries])
    ids = {v: k for k, v in fmap.items()}
    _progress("Checking for copies", "", len(songs), len(songs))
    dups = libids.duplicates(lib, songs, lambda f: folder_parts(f.name), infos)
    _progress("Done", f"{len(songs)} songs in {len(folders)} folders", len(songs), len(songs))
    return {"root": str(root), "library": str(lib), "songs": entries,
            "folders": [{"path": rel_id(lib, d), "name": d.name, "id": ids.get(rel_id(lib, d), ""),
                         "pco": libids.folder_pco(d), **libids.folder_settings(d)} for d in folders],
            "duplicates": dups}


def my_folder_name(lib: Path, song: Path, primary) -> str:
    """The name a new mix gets: this person's folder (Settings > Profile > My folders). The one
    the song sits in, else the first by name; "" when they have none."""
    want = {str(x) for x in primary or [] if x}
    if not want:
        return ""
    _songs, folders = _walk(lib)
    mine = [d for d in folders if libids.folder_pco(d) in want]
    song = Path(song).resolve()
    inside = [d for d in mine if d.resolve() in song.parents]
    pick = sorted(inside, key=lambda d: -len(d.parts)) or sorted(mine, key=lambda d: d.name.lower())
    return pick[0].name if pick else ""


_BAD_NAME = re.compile(r'[/\\:\x00-\x1f]')


def clean_folder_name(name: str) -> str:
    name = str(name or "").strip().strip(".")
    if not name or _BAD_NAME.search(name):
        raise ValueError("A folder name can't be empty or contain / or :")
    return name


def make_folder(library: Path, parent: str, name: str) -> str:
    base = (library / parent).resolve() if parent else library.resolve()
    if library.resolve() not in (base, *base.parents) or si.is_song(base):
        raise ValueError("That isn't a folder in the Library.")
    new = base / clean_folder_name(name)
    if new.exists():
        raise ValueError(f"There's already a folder called {new.name} there.")
    new.mkdir()
    libids.folder_id(new)                   # its id goes with it through renames and moves in Finder
    return rel_id(library.resolve(), new)


def _under(library: Path, rel: str) -> Path:
    lib = library.resolve()
    f = (lib / rel).resolve() if rel else lib
    if lib != f and lib not in f.parents:
        raise ValueError(f"{rel!r} isn't in the Library.")
    return f


def move_songs(library: Path, ids: list, to: str) -> dict:
    """Move song folders (or organizing folders) into another folder of the Library ('' = the top).
    It is a plain rename inside the shared drive, so Google Drive moves it for everyone."""
    lib = library.resolve()
    dest = _under(lib, to)
    if not dest.is_dir() or si.is_song(dest):
        raise ValueError("Pick a folder to move them into.")
    moved = {}
    for i in ids:
        src = _under(lib, i)
        if src == lib or not src.is_dir():
            raise ValueError(f"{i!r} isn't in the Library.")
        if src == dest or src in dest.parents:
            raise ValueError("A folder can't go inside itself.")
        if src.parent == dest:
            continue
        check_not_editing([src] if si.is_song(src) else _walk(src)[0])
        target = dest / src.name
        if target.exists():
            raise ValueError(f"There's already a {src.name} in {dest.name if dest != lib else 'the Library'}.")
        src.rename(target)
        if si.is_song(target):
            libids.after_move(target)          # moved into a folder it was borrowed into: it lives there now
        moved[i] = rel_id(lib, target)
    return moved


def borrow_songs(library: Path, ids: list, to: str) -> list:
    """Show songs in another folder too, without moving or copying them. Returns the ones added."""
    lib = library.resolve()
    if not to:
        raise ValueError("Songs can only be borrowed into a folder.")
    dest = _under(lib, to)
    if not dest.is_dir() or si.is_song(dest):
        raise ValueError("Pick a folder to borrow them into.")
    added = []
    for i in ids:
        src = _under(lib, i)
        if not si.is_song(src):
            raise ValueError(f"{src.name} isn't a song. Folders can only be moved.")
        if libids.borrow(lib, src, dest):
            added.append(i)
    return added


def return_song(library: Path, folder: str, frm: str) -> bool:
    lib = library.resolve()
    src, f = _under(lib, folder), _under(lib, frm)
    if not si.is_song(src) or not f.is_dir() or f == lib:
        raise ValueError("That song isn't borrowed into that folder.")
    if not libids.give_back(src, f):
        raise ValueError(f"{folder_parts(src.name)['title']} isn't borrowed into {f.name}.")
    return True


def resolve_copies(root: Path, keep: str, others: list, bring: dict = None, loan_to: list = None,
                   add_sets: list = None, rebuilt: list = None) -> dict:
    """Keep one copy of a song: the others go to _Deleted Songs and the kept one is loaned to
    the folders they were in, after bringing the chosen items over from them. `add_sets`: other copies
    that are folders of Live projects; they move into the kept song (Sets/) as its arrangements. `rebuilt`: their
    versions rebuilt from the kept song's multitracks instead (rebuild.py)."""
    lib = (root / "Library").resolve()
    k = _under(lib, keep)
    os_ = [_under(lib, o) for o in others]
    if not si.is_song(k) or not all(si.is_song(o) for o in os_) or k in os_:
        raise ValueError("Pick the copies of the song.")
    check_not_editing([k, *os_], "changing {name}")
    out = libids.remove_copies(root, lib, k, os_, {str(a): [str(x) for x in b or []] for a, b in (bring or {}).items()},
                               None if loan_to is None else [str(x) for x in loan_to],
                               [_under(lib, a) for a in add_sets or []], list(rebuilt or []))
    return dict(out, folder=rel_id(lib, k))


def resolve_copy(root: Path, keep: str, copy: str, bring: list = None) -> dict:
    r = resolve_copies(root, keep, [copy], {copy: bring or []})
    return dict(r, moved_to=r["moved_to"][0])


def rename_folder(library: Path, rel: str, name: str) -> dict:
    lib = library.resolve()
    src = _under(lib, rel)
    if src == lib or not src.is_dir() or si.is_song(src):
        raise ValueError("That isn't an organizing folder.")
    check_not_editing(_walk(src)[0])
    target = src.with_name(clean_folder_name(name))
    if target != src:
        if target.exists():
            raise ValueError(f"There's already a folder called {target.name} there.")
        src.rename(target)
    return {rel: rel_id(lib, target)}


def rename_song(library: Path, rel: str, name: str) -> dict:
    """Rename a song made without tracks: its title, its folder and the sets and ProPresenter file
    built from it. Service sets built earlier hold the old paths and need a rebuild."""
    from . import made
    lib = library.resolve()
    src = _under(lib, rel)
    if src == lib or not src.is_dir() or not made.is_made(src):
        raise ValueError("Only a song made without tracks can be renamed here.")
    check_not_editing([src])
    target = made.rename(src, name)
    return {rel: rel_id(lib, target)}


def _song_offline(lib: Path, fid: str, pins: Optional[set], detail: bool = False) -> Optional[dict]:
    """How much of one Library song is still only in Google Drive, or None when it isn't here.
    With `detail`, also the first few files counted as online (for finding out why a song never turns green)."""
    f = lib / fid
    if not fid or not f.is_dir():
        return None
    try:
        files = [f / r for r in song_facts(f)["files"]]
        got = local_files(f, files)
    except OSError:
        return None
    out = {"online": got["online"], "online_bytes": got["online_bytes"], "pinned": drive_pins.is_pinned(f, pins)}
    if detail:
        out["path"] = str(f)
        out["counted"] = len(files)
        out["examples"] = []
        for p in files:
            try:
                st = p.stat()
            except OSError as e:
                out["examples"].append({"file": p.name, "stat_error": str(e)})
                continue
            if is_online_only(st) and len(out["examples"]) < 5:
                out["examples"].append({"file": str(p.relative_to(f)), "flags": hex(getattr(st, "st_flags", 0)),
                                        "size": st.st_size, "blocks": getattr(st, "st_blocks", None)})
    return out


def offline_state(root: Path, today: str = None, detail: bool = False) -> dict:
    """For each saved service dated today or later: how many of its songs are still only in Google Drive
    (`need`), and how many aren't pinned for offline use in Finder (`unpinned`). Drive drops files it hasn't
    been asked to keep, so only a pinned song stays on this Mac. `unknown`: songs whose pin can't be read.
    {"services": {service folder: {songs, need, online_bytes, unknown, unpinned, unpinned_folders}}, "songs": [...]}."""
    today = today or time.strftime("%Y-%m-%d")
    lib = root / "Library"
    pins = drive_pins.pinned_ids()
    seen: dict = {}
    services = {}
    for svc in saved_services(root):
        if (svc.get("date") or "") < today:
            continue
        mine, ids = [], set()
        for sg in svc.get("song_list") or []:
            fid = sg.get("folder")
            if not fid or fid in ids:
                continue
            ids.add(fid)
            if fid not in seen:
                st = _song_offline(lib, fid, pins, detail)
                seen[fid] = dict(st, folder=fid, title=sg.get("song_name") or sg.get("title") or fid) if st else None
            if seen[fid]:
                mine.append(seen[fid])
        need = [x for x in mine if x["online"]]
        loose = [x for x in mine if x["pinned"] is False]
        services[svc["folder"]] = {"songs": len(mine), "need": len(need),
                                   "online_bytes": sum(x["online_bytes"] for x in need),
                                   "unknown": sum(x["pinned"] is None for x in mine),
                                   "unpinned": len(loose), "unpinned_folders": [x["folder"] for x in loose]}
    songs = sorted((x for x in seen.values() if x), key=lambda x: -x["online_bytes"])
    return {"services": services, "songs": songs}


def pin_paths(root: Path, service: str) -> list:
    """The Library song folders of one saved service that aren't pinned for offline use yet."""
    st = offline_state(root)["services"].get(service)
    if st is None:
        raise ValueError("That service isn't coming up, or isn't saved")
    if st["unknown"] and not st["unpinned"]:
        raise ValueError("Bridgework can't tell whether these songs are kept offline. Check them in Finder.")
    return [root / "Library" / f for f in st["unpinned_folders"]]


PIN_SHOW = 30                 # the most song folders shown in Finder at once


def show_to_pin(folders: list) -> dict:
    """Show song folders in Finder, selected, so they can be pinned with one right-click (Offline access >
    Available offline). Only Finder can pin: reading a file makes Google Drive fetch it, but not keep it."""
    if not folders:
        return {"shown": 0}
    some = [str(x) for x in folders[:PIN_SHOW]]
    ok = open_on_mac("-R", *some)
    return {"shown": len(some), "total": len(folders), "mac": ok, "paths": [] if ok else some}


def open_on_mac(*args: str) -> bool:
    if sys.platform != "darwin":
        return False
    subprocess.run(["open", *args], check=False)
    return True


# ---- services ----------------------------------------------------------------------

def service_folder(root: Path, st_name: str, p) -> Path:
    """Where a service's own files live: Services/<service type>/<date> <type> - <title>/
    (or the folder already holding this plan's id, if the plan was renamed)."""
    return paths.service_folder(root, st_name, p.id, p.sort_date[:10], p.title or p.dates)


def create_local_service(root: Path, name: str, date: str = "", service_type: str = "") -> dict:
    """A service made here, with no Planning Center plan: it has its own plan id and an item list the
    service edits itself (service.json plan_items), and it never asks Planning Center for anything."""
    date = date if re.fullmatch(r"\d{4}-\d{2}-\d{2}", date or "") else time.strftime("%Y-%m-%d")
    name, service_type = (name or "").strip(), (service_type or "").strip() or "Custom"
    pid = "local-" + uuid.uuid4().hex[:12]
    p = SimpleNamespace(id=pid, title=name, dates=date, sort_date=date)
    folder = service_folder(root, service_type, p)
    base, n = folder, 2
    while folder.exists():
        folder, n = base.with_name(f"{base.name} {n}"), n + 1
    folder.mkdir(parents=True, exist_ok=True)
    meta = dict(plan_meta("", service_type, p), local=True)
    who = shared.whoami()
    shared.write_json(folder / "service.json", {"plan": meta, "plan_items": [], **with_countdown(root, {}, ""),
                                                "saved_at": time.strftime("%Y-%m-%dT%H:%M:%S"), "saved_by": who["person"]})
    paths.log(folder, "created here")
    return {"folder": folder.relative_to(root / "Services").as_posix(), "plan_id": pid, "service_type_id": "",
            "name": name or meta["dates"]}


def plan_meta(st: str, st_name: str, p) -> dict:
    return {"id": p.id, "service_type_id": st, "service_type": st_name, "title": p.title or "",
            "dates": pc.short_dates(p.dates, p.sort_date), "date": p.sort_date[:10]}


def load_state(folder: Path) -> dict:
    """The edits saved for a service (service.json): per-song overrides and transitions."""
    try:
        data = shared.upgrade(folder / "service.json", json.loads((folder / "service.json").read_text(encoding="utf-8")))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def apply_state(raw: list, state: dict) -> list:
    """Planning Center items with the service's edits, as PlanItems.
    Song overrides change the arrangement, key and tempo; a transition between two songs
    sets the gap before the second and whether a STOP comes first."""
    songs, trans = state.get("songs") or {}, state.get("transitions") or {}
    items = []
    for it in raw:
        o = songs.get(it.id) or {}
        arr = o.get("arrangement") or {}
        bpm = o.get("bpm")
        items.append(service.PlanItem(it.kind, it.title, arr.get("name", it.arrangement), o.get("key") or it.key,
                                      list(arr["sequence"]) if "sequence" in arr else it.sequence,
                                      float(bpm) if bpm else None, id=str(it.id), seconds=float(getattr(it, "length", 0) or 0),
                                      mix=si.service_mix(o.get("mix")),
                                      layout=o.get("layout") if isinstance(o.get("layout"), str) and o.get("layout") else None))
    playable = [(r, i) for r, i in zip(raw, items) if r.kind != "header"]
    for (ra, a), (rb, b) in zip(playable, playable[1:]):
        if ra.kind != "song" and rb.kind == "song":
            g = (trans.get(f"{ra.id}|{rb.id}") or {}).get("gap")
            if g is not None:
                a.gap_after = max(0.0, float(g))
        if ra.kind == "song" and rb.kind == "song":
            t = trans.get(f"{ra.id}|{rb.id}") or {}
            if t.get("gap") is not None:
                b.gap_before = float(t["gap"])
            if t.get("land") is not None:                  # beats to its first downbeat (`gap`: bars to its count-in, set before)
                b.land_before = float(t["land"])
            b.land_on = "bar" if t.get("on") == "bar" else "beat"
            b.stop_before = bool(t.get("stop"))
    return items


def working_plan(client, st: str, plan: str, state: dict) -> tuple:
    """(the plan the service works from, Planning Center's plan now). A service that has saved
    its plan keeps working from that copy until changes are accepted; a new one uses what's there."""
    live = pc.plan_items(client, st, plan)
    return (refresh.from_snapshot(state.get("plan_items")) or live), live


def plan_context(root: Path, st: str, plan: str, live: bool = False) -> tuple:
    """(service type name, plan, the plan the service works from, Planning Center's plan or None,
    saved state, folder, whether the plan was saved). A service that has saved its plan opens from
    the Drive without asking Planning Center; `live` (or a service not saved yet) reads it."""
    folder = paths.find_by_plan(root, plan)
    state = load_state(folder) if folder else {}
    snap = refresh.from_snapshot(state.get("plan_items"))
    local = bool((state.get("plan") or {}).get("local"))      # a service made here, not read from Planning Center
    if (snap and not live) or local:
        snap = snap or []
        m = state.get("plan") or {}
        p = SimpleNamespace(id=plan, title=m.get("title", ""), dates=m.get("dates") or m.get("date", ""),
                            sort_date=m.get("date", ""))
        return m.get("service_type", ""), p, snap, None, state, folder, True
    client = pc.Client()
    st_name, p = pc.plan_info(client, st, plan)
    folder = service_folder(root, st_name, p)
    state = load_state(folder)
    raw, now = working_plan(client, st, plan, state)
    return st_name, p, raw, now, state, folder, refresh.from_snapshot(state.get("plan_items")) is not None


def saved_services(root: Path) -> list:
    """The services saved on the Drive (Services/<type>/<service>/service.json), newest first."""
    with timing.timed("Listed the saved services"):
        return _saved_services(root)


def _saved_services(root: Path) -> list:
    from .cli import find_song_folder
    out, base = [], paths.services_dir(root)
    for type_dir in sorted(base.iterdir()) if base.is_dir() else []:
        if not type_dir.is_dir() or type_dir.name in (paths.OLD, paths.DELETED) or type_dir.name.startswith("."):
            continue
        for d in sorted(type_dir.iterdir(), reverse=True):
            state = load_state(d)
            m = state.get("plan") or {}
            if not m.get("id"):
                continue
            sets = sorted(d.glob("*.als"), key=lambda f: f.stat().st_mtime)
            items = apply_types(drop_left_out(attach_items(refresh.from_snapshot(state.get("plan_items")) or [], state), state), state)
            songs = []
            typed = state.get("item_types") or {}
            for i in items:
                if not i.is_song:
                    # an item the service calls a song (Item type > Song) but hasn't linked to a Library song yet:
                    # it counts as a song, not ready until it's linked
                    if typed.get(str(i.id)) == "song":
                        songs.append({"title": i.title, "song_name": i.title, "pick": False, "folder": "",
                                      "arrangement": "", "key": "", "in_library": False, "unlinked": True})
                    continue
                ov = (state.get("songs") or {}).get(i.id) or {}
                f, hits = resolve_song(root / "Library", i, state)
                name, have = (folder_parts(f.name)["title"] or i.title) if f else i.title, f is not None
                songs.append({"title": i.title, "song_name": name, "pick": f is None and len(hits) > 1,
                              "folder": rel_id(root / "Library", f) if f else "", "arrangement": (ov.get("arrangement") or {}).get("name", i.arrangement),
                              "key": ov.get("key") or i.key, "in_library": have})
            try:
                history = [json.loads(x) for x in (d / "history.jsonl").read_text(encoding="utf-8").splitlines()[-15:]]
            except (OSError, ValueError):
                history = []
            out.append({"folder": d.relative_to(base).as_posix(), "plan_id": str(m["id"]),
                        "service_type_id": str(m.get("service_type_id") or ""), "service_type": m.get("service_type", ""),
                        "title": m.get("title", ""), "dates": pc.short_dates(m.get("dates", ""), m.get("date", "")), "date": m.get("date", ""),
                        "days": pc.plan_days(m.get("dates", ""), m.get("date", "")),
                        "saved_at": state.get("saved_at"), "saved_by": state.get("saved_by"),
                        "built": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(sets[-1].stat().st_mtime)) if sets else None,
                        "songs": len(songs), "song_list": songs, "items": len(items), "history": history[::-1]})
    today = time.strftime("%Y-%m-%d")      # coming up soonest first, then the past, most recent first

    def when(x):
        d = x["date"] or "0000-00-00"
        n = int(d[:4] or 0) * 372 + int(d[5:7] or 0) * 31 + int(d[8:10] or 0)
        return (d < today, -n if d < today else n)
    out.sort(key=when)
    return out


def review_effects(root: Path, changes: list, work: list, state: dict) -> list:
    """Add to each change what it does to the set: the transpose from the library key, whether
    the pad into a song changes kind, whether a song is missing from the library."""
    from .cli import find_song_folder
    songs = state.get("songs") or {}
    by_id = {i.id: i for i in work}
    keys = {i.id: (songs.get(i.id) or {}).get("key") or i.key for i in work}
    prev_song = {}
    last = None
    for i in work:
        if i.kind == "header":
            continue
        prev_song[i.id] = last if last and last.is_song and i.is_song else None
        last = i
    def lib_key(title):
        try:
            return folder_parts(find_song_folder(root / "Library", title).name)["key"]
        except LookupError:
            return None
    for c in changes:
        eff = []
        it = by_id.get(c["item"])
        if c["kind"] == "key" and it:
            if (songs.get(it.id) or {}).get("key"):
                eff.append(f"You set this song to {songs[it.id]['key']} here, so that stays.")
            else:
                lk = lib_key(it.title)
                if lk and c["to"] and service.key_root(c["to"]) is not None and service.key_root(lk) is not None:
                    n = service.transpose_steps(lk, c["to"])
                    eff.append(f"Transposes {n:+d} from the library's {lk}." + (" That is over ±4." if abs(n) > 4 else ""))
                prev = prev_song.get(it.id)
                if prev:
                    pk = keys.get(prev.id)
                    if pk == c["from"] and pk != c["to"]:
                        eff.append("The pad into it becomes a key-change pad, so it no longer overlaps the song before.")
                    elif pk == c["to"] and pk != c["from"]:
                        eff.append("The pad into it is now same-key and may overlap the song before.")
        elif c["kind"] == "added" and c["song"]:
            eff.append("Not in the library yet." if lib_key(c["title"]) is None else "Gets the default gap and no pad.")
        elif c["kind"] == "removed":
            eff.append("Its gap, pad and overrides stop applying.")
        elif c["kind"] == "arrangement" and it and (songs.get(it.id) or {}).get("arrangement"):
            eff.append("You chose an arrangement here, so that stays.")
        elif c["kind"] == "length":
            eff.append("Shown in the service order. Song lengths come from the arrangement." if c["song"] else "Shown in the service order only.")
        c["effect"] = " ".join(eff)
    return changes


def with_countdown(root: Path, state: dict, st: str) -> dict:
    """A new service gets its service type's default countdown (Settings › Countdowns), written into
    it so changing the default later doesn't change services already made."""
    prod = dict((state or {}).get("production") or {})
    if "countdown_video" in prod or (isinstance(prod.get("videos"), dict) and prod["videos"]):
        return state
    prod["countdown_video"] = production.type_countdowns(paths.read_settings(root), st)["default"]
    return dict(state or {}, production=prod)


def create_service(root: Path, st: str, plan: str) -> dict:
    """Save a Planning Center plan as a service in the Services folder (its plan, nothing edited),
    so it shows in the Library and opens later without asking Planning Center."""
    st_name, p, raw, _now, state, folder, had = plan_context(root, st, plan)
    name = pc.short_dates(p.dates, p.sort_date)
    if had:
        return {"created": False, "folder": folder.relative_to(root / "Services").as_posix(), "name": name}
    folder.mkdir(parents=True, exist_ok=True)
    who = shared.whoami()
    state = with_countdown(root, state, st)
    shared.write_json(folder / "service.json", dict(state, plan=plan_meta(st, st_name, p), plan_items=refresh.to_snapshot(raw),
                                                    saved_at=time.strftime("%Y-%m-%dT%H:%M:%S"), saved_by=who["person"]))
    paths.log(folder, "added from Planning Center")
    return {"created": True, "folder": folder.relative_to(root / "Services").as_posix(), "name": name}


def folder_chain(fid: str, parent_of: dict) -> list:
    """A Planning Center folder and its parents, nearest first."""
    out = []
    while fid and fid not in out:
        out.append(fid)
        fid = parent_of.get(fid, "")
    return out


def known_plan_ids(root: Path) -> set:
    """Every plan that was ever added as a service, deleted ones included (Services/_Deleted)."""
    base, out = paths.services_dir(root), set()
    dirs = [base, base / paths.DELETED]
    for top in dirs:
        for type_dir in (sorted(top.iterdir()) if top.is_dir() else []):
            if not type_dir.is_dir() or type_dir.name in (paths.OLD, paths.DELETED) or type_dir.name.startswith("."):
                continue
            for d in type_dir.iterdir():
                try:
                    pid = (json.loads((d / "service.json").read_text(encoding="utf-8")).get("plan") or {}).get("id")
                except (OSError, ValueError, AttributeError):
                    continue
                if pid:
                    out.add(str(pid))
    return out


def auto_add_services(root: Path) -> dict:
    """Plans coming up in Library folders set to "Add new plans automatically" become services
    (as many weeks ahead as the folder says, 4 to start with). A service type belongs to the Library
    folder made from it, else to the nearest Library folder above it in Planning Center. A plan added before (and deleted since) isn't added again."""
    lib = root / "Library"
    linked = {}
    for d in _walk(lib)[1]:
        pid = libids.folder_pco(d)
        if pid:
            fs = libids.folder_settings(d)
            linked[pid] = (d, fs["auto"], fs["weeks"])
    if not any(v[1] for v in linked.values()):
        return {"added": []}
    client = pc.Client()
    parent_of = {f.id: f.parent_id for f in pc.folders(client)}
    known, added = known_plan_ids(root), []
    for st in pc.service_types(client):
        owner = linked.get("st:" + st.id) or next((linked[i] for i in folder_chain(st.folder_id, parent_of) if i in linked), None)
        if not owner or not owner[1]:
            continue
        soon = time.strftime("%Y-%m-%d", time.localtime(time.time() + owner[2] * 7 * 86400))
        for p in pc.plans(client, st.id, "future"):
            if str(p.id) in known or (p.sort_date or "")[:10] > soon:
                continue
            r = create_service(root, st.id, p.id)
            known.add(str(p.id))
            if r.get("created"):
                added.append(r["name"] + " " + st.name)
                applog.log.info("Added %s %s by itself (%s is set to add new plans)", st.name, r["name"], owner[0].name)
    return {"added": added}


def apply_refresh(root: Path, st: str, plan: str, rel: str, rev: str, accept: list) -> dict:
    """Take the ticked changes from Planning Center into the saved service."""
    client = pc.Client()
    st_name, p = pc.plan_info(client, st, plan)
    base_dir = (root / "Services").resolve()
    folder = (base_dir / rel).resolve()
    if base_dir not in folder.parents:
        raise ValueError("Not a service folder")
    path = folder / "service.json"
    if shared.revision(path) != (rev or ""):
        raise shared.Conflict("service", "service")
    state = load_state(folder)
    work, live = working_plan(client, st, plan, state)
    changes = refresh.diff(work, live)
    ids = {c["id"] for c in changes}
    take = [a for a in accept if a in ids]
    if not take:
        return {"applied": 0}
    paths.snapshot(folder, [path, paths.set_file(folder, st_name, p.sort_date[:10], ".als")])
    new = refresh.apply(work, live, take)
    who = shared.whoami()
    state = dict(state, plan=plan_meta(st, st_name, p), plan_items=refresh.to_snapshot(new),
                 saved_at=time.strftime("%Y-%m-%dT%H:%M:%S"), saved_by=who["person"])
    shared.write_json(path, state)
    kinds = {}
    for c in changes:
        if c["id"] in take:
            kinds[c["kind"]] = kinds.get(c["kind"], 0) + 1
    paths.log(folder, f"applied {len(take)} Planning Center change{'s' if len(take) != 1 else ''} ("
              + ", ".join(f"{n} {k}" for k, n in kinds.items()) + ")")
    return {"applied": len(take)}


def cue_row(f: dict, keys: list) -> dict:
    """A cue for the Service editor: where it plays (bars from 1, and as `at` beats into the section `key`), and what this
    service sends. `keys`: [(section key, its start in the set)], in order."""
    key, a = next((x for x in reversed(keys) if x[1] <= f["t"] + 1e-6), keys[0] if keys else ("", f["t"]))
    return {"bar": f["t"] / service.BAR + 1, "device": f["device"]["name"] if f["device"] else "No device", "label": f["cue"]["label"],
            "what": f["what"], "why": f["why"], "id": f["cue"]["device"], "do": f["cue"]["do"], "v": f["cue"]["v"],
            "key": key, "at": round(f["t"] - a, 4),
            **({"taps": f["taps"], "off": f["off"]} if "taps" in f else {}),
            **({k: f[k] for k in ("sound", "n", "new")} if "sound" in f else {}),
            **({"sends": f["msg"][1]} if "sound" in f and f["msg"] and f["msg"][0] == "osc" else {})}


def cue_boards(layout, pplan) -> list:
    """The MIDI devices, each with its pedalboard and whether that's this service's own: what the Service editor assigns from.
    One that's counted through the set has none: the shared setlist isn't what's on it."""
    return [{"id": d["id"], "name": d["name"], "board": None if d.get("count") else d["board"], "own": bool(d.get("built"))}
            for d in service.cue_devices(layout, pplan) if d["type"] == "midi"]


def preview_segments(rows: list, layout, pplan=None) -> list:
    """The preview in plan order: one segment per non-header item (bars from 1), each with
    the plan row it belongs to and whether a pause follows it before the next one starts."""
    playable = [i for i, r in enumerate(rows) if r["kind"] != "header"]
    stops = list(layout.pauses)
    parts = service.cue_parts(layout, pplan)
    devs = service.cue_devices(layout, pplan)
    fired = cues_mod.fires(parts, devs) if parts else []
    segs = []
    for sg, i in zip(layout.segments, playable):
        r = rows[i]
        if sg.song:
            ps = sg.song
            seg = {"row": i, "kind": "song", "start": ps.start, "end": ps.end, "audio_end": ps.audio_end,
                   "bpm": ps.bpm, "end_bpm": ps.end_bpm, "transpose": ps.transpose,
                   "measure": float(ps.song.numerator or service.BAR), "pulse": ps.pulse, "own_set": bool(ps.song.set_path),
                   "sections": [{"key": k, "name": p.name, "start": (ps.start + p.dst_start) / service.BAR + 1,
                                 "end": (ps.start + p.dst_end) / service.BAR + 1}
                                for k, p in zip(production.section_keys([p.name for p in ps.placements]), ps.placements)]}
            if r.get("screen"):                 # where its lyrics show, and how long the last words stay up after them
                seg["bar"] = ps.song.numerator / service.BAR
                for s, x in zip(seg["sections"], lyric_text.service_parts(ps.song, r["screen"], ps.placements)):
                    s.update(words=x["words"], hold=x["hold"] / service.BAR)
            if getattr(ps.song, "set_path", None):      # a custom .als: only its own reference track plays
                seg["reference"] = getattr(ps.song, "set_reference", None) is not None
            else:
                ref = (si.song_reference(ps.song.folder) if getattr(ps.song, "folder", None) else None) or {}
                seg["reference"] = bool(ref.get("file") and ref.get("in_set", True)
                                        and Path(ref["file"]).suffix.lower() in si.IN_SET)
            keys = [(s["key"], ps.start + p.dst_start) for s, p in zip(seg["sections"], ps.placements)]
            seg["cues"] = [cue_row(f, keys) for f in fired if f["part"]["ps"] is ps]
            seg["beats"] = getattr(ps.song, "numerator", 4)
            # the board's preset named for the song, by device
            seg["cue_presets"] = {d["id"]: p["n"] for d in devs if d.get("board") and (p := boards.for_song(d["board"], ps.title))}
            r["seconds"] = round(ps.seconds(0, ps.end - ps.start)) if ps.bpm else None
        else:
            seg = {"row": i, "kind": "item", "start": sg.start, "end": sg.end, "audio_end": getattr(sg, "tail_end", None) or sg.end}
            if sg.end - sg.start > service.NONSONG_BARS * service.BAR:
                r["seconds"] = round(layout.seconds(sg.start, sg.end))
        segs.append(seg)
    for a, b in zip(segs, segs[1:] + [None]):
        nxt = b["start"] if b else float("inf")
        stop = next((x for x in stops if a["end"] <= x < nxt), None)
        a["stop"] = stop
    for sg in segs:
        for k in ("start", "end", "audio_end", "stop"):
            if sg.get(k) is not None:
                sg[k] = sg[k] / service.BAR + 1
    return segs


BUMPER_DEFAULT = {"limit": 23 * 60, "margin": 30, "buffer": 2 * 60}


def clean_bumper(raw) -> dict:
    """Settings > Service defaults: the latest the bumper should play (seconds after the countdown's zero) and how
    far from Planning Center's own timing it may be."""
    out = dict(BUMPER_DEFAULT)
    for k, lo, hi in (("limit", 60, 3 * 3600), ("margin", 0, 600), ("buffer", 0, 3600)):
        try:
            out[k] = int(max(lo, min(hi, round(float((raw or {}).get(k))))))
        except (TypeError, ValueError, AttributeError):
            pass
    return out


SERMON = re.compile(r"\b(sermon|message|teaching)\b", re.I)
BUMPER = re.compile(r"\bbumper\b", re.I)


def ableton_times(rows: list, layout) -> None:
    """Each playable row's share of real service time, as the bumper counts it (row["ableton"]): a song
    from its start to where the next item starts (its Ending, the gap and any pad included); another item
    at its Planning Center length, or its time in the set if that's longer (row["ableton_set"] holds the
    set's own time for those). The countdown isn't counted, so it gets none."""
    playable = [i for i, r in enumerate(rows) if r["kind"] != "header"]
    segs = list(zip(playable, layout.segments))
    for n, (j, s) in enumerate(segs):
        r = rows[j]
        if r.get("countdown"):
            continue
        span = layout.seconds(s.start, segs[n + 1][1].start if n + 1 < len(segs) else s.end)
        if s.song:
            r["ableton"] = round(span)
        else:
            r["ableton"] = round(max(span, r.get("length") or 0))
            r["ableton_set"] = round(span)


def bumper_info(rows: list, layout, plan) -> Optional[dict]:
    """When the sermon bumper plays: the item titled "bumper", else the item just before the sermon
    (message), timed from where the countdown reads zero (the service's start), or from the set's start
    when there's no countdown. The items in between count as ableton_times() has them, so the Library's
    Ableton column adds up to this. Planning Center's time (pc_at) uses its current lengths when the
    plan was read live (row["pc_now"]), else the saved plan's."""
    playable = [i for i, r in enumerate(rows) if r["kind"] != "header"]
    segs = list(zip(playable, layout.segments))
    hit = next(((i, sg) for i, sg in segs if not sg.song and BUMPER.search(rows[i]["title"] or "")), None)
    kind = "bumper"
    if hit is None:
        # no bumper in the plan: the time is when the message starts
        hit = next(((i, sg) for i, sg in segs if not sg.song and SERMON.search(rows[i]["title"] or "")), None)
        kind = "message"
        if hit is None:
            return None
    i, sg = hit
    k = segs.index(hit)
    c = next((n for n, (j, s) in enumerate(segs) if rows[j].get("countdown") and n < k), None)
    if c is None and getattr(plan, "no_countdown", False):
        # no countdown plays, but Planning Center's countdown item is still before the service starts: time from its end
        cid = production.countdown_id("", [(rows[j]["id"], rows[j]["title"]) for j, s in segs[:k] if not s.song])
        c = next((n for n, (j, s) in enumerate(segs) if str(rows[j]["id"]) == str(cid) and n < k), None)
    # Planning Center's own timing: the lengths of the items between the countdown and the bumper
    # items Planning Center marks as pre-service (walk-in music, "Intro Music") play before the service starts,
    # so they never count toward the bumper's time
    window = [rows[j] for j, _ in segs[(c + 1 if c is not None else 0):k]]
    between = [r for r in window if r.get("service_position") != "pre"]
    pre_skipped = [r["title"] for r in window if r.get("service_position") == "pre"]
    pc_len = lambda r: r["pc_now"] if "pc_now" in r else (r.get("length") or 0)
    pc_at = sum(pc_len(r) for r in between)
    no_len = [r["title"] for r in between if not pc_len(r)]
    # real time, not the set's: an item between songs is a short pause in the set but runs its Planning Center length
    at = layout.seconds(segs[c][1].end, segs[c + 1][1].start) if c is not None else 0.0
    if c is not None and segs[c + 1][1].song:
        # no call to worship in Planning Center: the pad Bridgework holds before the first song isn't planned
        # time, so it doesn't count (a planned Call to Worship item is its own segment and counts at its length)
        op = getattr(plan, "opening", None) or {}
        if op.get("mode") == "hold":
            nxt = segs[c + 1][1]
            bpm = getattr(nxt.song, "bpm", None) or 120.0
            extra = int(-(-op.get("hold", 180) * bpm / 60 // service.BAR)) * service.BAR
            at = max(0.0, at - layout.seconds(nxt.start - extra, nxt.start))
    lead = round(at)            # count-in after the countdown's zero, before the first item
    ableton_times(rows, layout)
    at = lead + sum(r.get("ableton") or 0 for r in between)
    saved_pc = sum(r.get("length") or 0 for r in between)
    return {"row": i, "title": rows[i]["title"], "kind": kind, "at": round(at), "from": "countdown" if c is not None else "start",
            "pc_at": round(pc_at), "pc_missing": no_len, "lead": lead, **({"pre_skipped": pre_skipped} if pre_skipped else {}),
            **({"pc_saved_at": round(saved_pc)} if round(saved_pc) != round(pc_at) else {})}


def pc_bumper(rows: list) -> Optional[dict]:
    """The bumper's time from Planning Center alone, for a service with no Ableton time yet (a song not in the
    Library, so there's no layout): the lengths of the items between the countdown and the bumper (else the
    message). Shaped like bumper_info(), with at = pc_at and pc_only set."""
    playable = [r for r in rows if r["kind"] != "header"]
    hit = next((r for r in playable if not r["song"] and BUMPER.search(r["title"] or "")), None)
    kind = "bumper"
    if hit is None:
        hit, kind = next((r for r in playable if not r["song"] and SERMON.search(r["title"] or "")), None), "message"
        if hit is None:
            return None
    k = playable.index(hit)
    c = next((n for n, r in enumerate(playable[:k]) if r.get("countdown")), None)
    if c is None:
        # no countdown item: the service starts after the items Planning Center marks as pre-service
        # (walk-in music, a delay), whatever they're called
        pre = [n for n, r in enumerate(playable[:k]) if r.get("service_position") == "pre"]
        c = max(pre) if pre else None
        start = "pre" if pre else "start"
    else:
        start = "countdown"
    window = playable[(c + 1 if c is not None else 0):k]
    between = [r for r in window if r.get("service_position") != "pre"]       # pre-service items never count
    pre_skipped = [r["title"] for r in window if r.get("service_position") == "pre"]
    pc_len = lambda r: r["pc_now"] if "pc_now" in r else (r.get("length") or 0)
    at = round(sum(pc_len(r) for r in between))
    return {"row": rows.index(hit), "title": hit["title"], "kind": kind, "at": at, "pc_at": at, "lead": 0,
            "from": start, "pc_missing": [r["title"] for r in between if not pc_len(r)], "pc_only": True,
            **({"pre_skipped": pre_skipped} if pre_skipped else {})}


def plan_payload(root: Path, st: str, plan: str, gap: float = None, live: bool = False) -> dict:
    with timing.timed(f"Opened service {plan}" + (" (asked Planning Center)" if live else "")) as tm:
        out = _plan_payload(root, st, plan, gap, live)
        tm.label = f"Opened {out['service_type']} · {out['plan']['dates']}" + (" (asked Planning Center)" if live else "")
        return out


def _plan_payload(root: Path, st: str, plan: str, gap: float = None, live: bool = False) -> dict:
    from .cli import find_song_folder
    with timing.phase("plan"):
        st_name, p, raw, now, state, folder, had_plan = plan_context(root, st, plan, live)
    local = bool((state.get("plan") or {}).get("local"))
    state = dict(state, plan=dict(plan_meta(st, st_name, p), **({"local": True} if local else {})))
    state.setdefault("plan_items", refresh.to_snapshot(raw))      # carried along; saved with the first edit
    with timing.phase("review"):
        changes = review_effects(root, refresh.diff(raw, now), raw, state) if had_plan and now is not None else []
    raw = attach_items(raw, state)
    every = raw
    raw = apply_types(drop_left_out(raw, state), state)
    items = apply_state(raw, state)
    lib = root / "Library"
    with timing.phase("find songs"):         # the Library walk is timed on its own too
        resolve_items(lib, raw, items, state)
        use_library_arrangements(lib, raw, items, state)
    used = None
    rows, missing = [], 0
    cd_plan = production_plan(root, state)
    cd_id = cd_plan.countdown_id([(it.id, it.title) for it in raw if it.kind not in ("song", "header")])
    live_len = {str(x.id): (x.length or 0) for x in now} if now is not None else None
    live_pos = {str(x.id): x.service_position for x in now} if now is not None else {}
    for it, eff in zip(raw, items):
        row = {"id": it.id, "position": it.position, "kind": it.kind, "title": it.title, "song": it.is_song,
               "attached": str(it.id) in (state.get("attached") or {}),
               "length": it.length or 0, "song_id": it.song_id,
               "arrangement": eff.arrangement, "key": eff.key, "bpm": it.bpm, "sequence": eff.sequence,
               "bpm_override": eff.bpm, "pc": {"arrangement": it.arrangement, "key": it.key, "bpm": it.bpm, "sequence": list(it.sequence or [])}}
        if live_len is not None and str(it.id) in live_len:
            row["pc_now"] = live_len[str(it.id)]      # Planning Center's length right now (may differ from the saved plan)
        pos = live_pos.get(str(it.id)) or getattr(it, "service_position", "")
        if pos:
            row["service_position"] = pos             # pre / during / post, as Planning Center has it
        if it.kind not in ("song", "header") and str(it.id) == cd_id:
            row["countdown"] = True
        row["type"], row["type_guessed"] = item_type(it, state, bool(row.get("countdown")))
        if it.is_song:
            with timing.phase("find songs"):
                f, hits = resolve_song(lib, it, state)
            if row["attached"] and f is not None:
                hits = linked_copies(lib, f)
            if len(hits) > 1:               # several versions: the service picks one each time
                if used is None:
                    with timing.phase("versions"):
                        used = version_hints(root)
                row["versions"] = [version_choice(lib, h, used) for h in hits]
            if f is None:
                row["error"] = (PICK_VERSION if hits else "The song attached to this item isn't in the library any more"
                                if row["attached"] else f"{it.title!r} isn't in the library")
                missing += 1
            else:
                t_facts = time.time()
                info = folder_parts(f.name)
                fid = rel_id(lib.resolve(), f.resolve())
                fx = song_facts(f)                  # kept on this Mac while the song's folder is unchanged
                mine = fx["arrangements"]
                saved = [a["name"] for a in mine]
                row.update(made=fx["made"], reference_file=fx["reference_file"])
                row.update(folder=fid, library_key=info["key"], library_bpm=info["bpm"],
                           mixes=fx["mixes"], default_mix=fx["default_mix"],
                           library_arrangements=mine, arrangement_bpm=getattr(eff, "arr_bpm", None), song_name=info.get("title") or it.title,
                           files=local_files(f, [f / r for r in fx["files"]]), lyrics=fx["lyrics"], timed=fx["timed"], layouts=fx.get("layouts") or [],
                           screen=fx.get("screen") if fx["timed"] else None, default_layout=fx.get("default_layout") or lyric_text.DEFAULT,
                           saved_arrangement=it.arrangement in saved,
                           transpose=service.transpose_steps(info["key"], eff.key)
                           if info["key"] and eff.key and service.key_root(eff.key) is not None else 0)
                if getattr(eff, "version", None):       # changed for this service: as it plays now, and what to look at
                    row.update(version=eff.version, version_drift=eff.version_drift, version_lost=eff.version_lost)
                set_keys = _set_keys(f, eff.sequence)
                if set_keys:                     # his projects in several keys: the one nearest plays as it is
                    row.update(set_keys=[k for k, _ in set_keys])
                    near = min(set_keys, key=lambda x: abs(service.transpose_steps(x[0], eff.key))) if eff.key else set_keys[0]
                    row.update(library_key=near[0], transpose=service.transpose_steps(near[0], eff.key) if eff.key else 0)
                timing.add("song files", time.time() - t_facts)
        with timing.phase("checks"):
            row["checks"] = item_checks(root, it, eff, row, state, cd_plan, f if it.is_song else None)
        rows.append(row)
    name = service.file_name(p.sort_date[:10], st_name, p.title or p.dates)
    preview = None
    if not missing and any(r["song"] for r in rows):
        t_prev = time.time()
        try:
            cfg = load_config()
            from .cli import item_seconds, item_extra, item_tail
            pplan = production_plan(root, state)
            layout = service.lay_out(items, lambda title: find_song_folder(lib, title), None,
                                     float(gap if gap is not None else shared_setting(root, "gap", service.GAP_BARS)), None,
                                     item_seconds(items, pplan), item_extra(items, pplan),
                                     service.key_change_rule(pplan, items), item_tail(items, pplan),
                                     same_key_gap=same_key_gap(root))
            preview = {"locators": [{"bar": t / service.BAR + 1, "name": n} for t, n in layout.locators],
                       "songs": [{"label": ps.label, "start": ps.start / service.BAR + 1,
                                  "end": ps.end / service.BAR + 1, "transpose": ps.transpose,
                                  "bpm": ps.song.bpm} for ps in layout.songs],
                       "length": max([ps.audio_end for ps in layout.songs] + [t for t, _ in layout.locators] + list(layout.pauses)
                                     + [sg.tail_end for sg in layout.segments if getattr(sg, "tail_end", None)])
                       / service.BAR + 1,
                       "notes": layout.notes, "segments": preview_segments(rows, layout, pplan), "boards": cue_boards(layout, pplan),
                       # each cue device: whether it's built for this set, and how it counts (or whose setlist it has) if it is
                       "cue_devices": [{"id": d["id"], "name": d["name"], "type": d["type"], "count": d.get("count"), "usual": d.get("mode", "song"),
                                        "built": d["board"]["file"] or "its setlist" if d.get("built") else ""}
                                       for d in service.cue_devices(layout, pplan)],
                       "stretched": {k: list(v) for k, v in layout.stretched.items()},
                       "cramped": {k: list(v) for k, v in layout.cramped.items()},
                       "joins": {k: dataclasses.asdict(j) for k, j in layout.joins.items()},
                       "opening": production.opening_info(pplan, layout.segments),
                       "groups": service.group_order(layout),
                       "bumper": bumper_info(rows, layout, pplan)}
        except Exception as e:  # the preview is a convenience; the build reports properly
            log.exception("Preview of %s failed", name)
            preview = {"error": str(e)}
        timing.add("preview", time.time() - t_prev)
    sound = None                # what the countdown plays, so it can be heard even before the songs are in the Library
    if cd_id is not None:
        sound = production.countdown_sound(cd_plan, next((it.length or 0 for it in raw if str(it.id) == cd_id), 0),
                                           (preview or {}).get("opening"))
        if sound:
            sound["pitch"] = rehearsal.tool_status()["tools"]["rubberband"]
    return {"service_type": st_name, "plan": {"id": p.id, "title": p.title, "dates": pc.short_dates(p.dates, p.sort_date)},
            "items": rows, "left_out": [{"id": it.id, "title": it.title, "kind": it.kind, "length": it.length or 0}
                                        for it in every if str(it.id) not in {str(x.id) for x in raw}],
            "missing": missing, "file": paths.set_file(folder, st_name, p.sort_date[:10], ".als").name,
            "service_type_id": st, "local": local,
            "review": {"changes": changes, "saved_plan": had_plan, "live": now is not None,
                       "checked": time.strftime("%Y-%m-%dT%H:%M:%S") if now is not None else None},
            "preview": preview, "state": state, "countdown_audio": sound,
            **({"pc_bumper": pc_bumper(rows)} if not (preview or {}).get("bumper") else {}), "state_rev": shared.revision(folder / "service.json"),
            "newer": shared.newer(folder / "service.json"),
            "folder": folder.relative_to(root / "Services").as_posix()}


def save_state(root: Path, rel: str, state: dict, rev: str) -> dict:
    """Write a service's edits; refused (Conflict) if someone saved since `rev` was read."""
    base = (root / "Services").resolve()
    folder = (base / rel).resolve()
    if base not in folder.parents:
        raise ValueError("Not a service folder")
    path = folder / "service.json"
    if shared.revision(path) != (rev or ""):
        raise shared.Conflict("service", "service")
    who = shared.whoami()
    state = dict(state, saved_at=time.strftime("%Y-%m-%dT%H:%M:%S"), saved_by=who["person"])
    shared.write_json(path, state)
    return {"state": state, "state_rev": shared.revision(path)}


def _service_dir(root: Path, rel: str) -> Path:
    base = (Path(root) / "Services").resolve()
    folder = (base / rel).resolve()
    if base not in folder.parents or not (folder / "service.json").is_file() or folder.parent.name in (paths.OLD, paths.DELETED):
        raise ValueError("Not a saved service")
    return folder


def reset_service(root: Path, rel: str) -> dict:
    """Put a service back to its defaults: every edit (songs, transitions, pads, production choices) is
    dropped; the plan stays. The saved edits are copied to History first."""
    folder = _service_dir(root, rel)
    path = folder / "service.json"
    if shared.newer(path):
        raise shared.NewerFormat(path, shared.file_format(path))
    state = load_state(folder)
    paths.snapshot(folder, [path])
    who = shared.whoami()
    fresh = {k: state[k] for k in ("format", "plan", "plan_items") if k in state}
    fresh = with_countdown(root, fresh, (state.get("plan") or {}).get("service_type_id") or "")
    fresh.update(saved_at=time.strftime("%Y-%m-%dT%H:%M:%S"), saved_by=who["person"])
    shared.write_json(path, fresh)
    paths.log(folder, "Reset to defaults (the earlier edits are in History)", who["person"])
    return {"state": fresh, "state_rev": shared.revision(path)}


def delete_service(root: Path, rel: str) -> dict:
    """Move a service folder to Services/_Deleted/<type>/ (nothing is erased; take it out of there to bring it back)."""
    folder = _service_dir(root, rel)
    dest_dir = paths.services_dir(root) / paths.DELETED / folder.parent.name
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest, n = dest_dir / folder.name, 2
    while dest.exists():
        dest, n = dest_dir / f"{folder.name} ({n})", n + 1
    shutil.move(str(folder), str(dest))
    return {"moved": dest.relative_to(paths.services_dir(root)).as_posix()}


def build_service(root: Path, st: str, plan: str, gap: float, lyrics: str) -> dict:
    from .cli import build_service as build
    from . import arrange
    st_name, p, raw, _now, state, folder, saved = plan_context(root, st, plan)
    if shared.newer(folder / "service.json"):
        raise shared.NewerFormat(folder / "service.json", shared.file_format(folder / "service.json"))
    if lyric_text.valid_layout_choice((state or {}).get("lyrics")):
        lyrics = state["lyrics"]                       # this service's own pick (its Lyrics panel) over Settings
    name = service.file_name(p.sort_date[:10], st_name, p.title or p.dates)
    date = p.sort_date[:10]
    raw = apply_types(drop_left_out(attach_items(raw, state), state), state)
    items = apply_state(raw, state)
    resolve_items(root / "Library", raw, items, state)
    use_library_arrangements(root / "Library", raw, items, state)
    template = paths.template_als(root)
    if not template.exists():
        raise ValueError(f"No template at {template}")
    cfg = load_config()
    plan_prod = production_plan(root, state)
    log, report = io.StringIO(), {}
    out_als, out_pl = paths.set_file(folder, st_name, date, ".als"), paths.set_file(folder, st_name, date, ".proplaylist")
    # one build of a service at a time, across every Mac
    lock, sid = shared.Locks(root / "Services", f".building {name}.json"), uuid.uuid4().hex
    got = lock.acquire(sid, what=name)
    if not got["ok"]:
        raise shared.Busy(got["lock"], f"building {name} right now")
    production.progress("Getting ready")
    for it in items:                        # a part this service renamed gets its Guide cue, as the Arrangements tab does it
        if getattr(it, "version", None):
            weekend.ensure_cues(root, si.read_multitracks(it.folder), [it.sequence])
    try:
        folder.mkdir(parents=True, exist_ok=True)
        paths.make_live_project(folder, root)          # the set sits at the top of its own Live project
        kept = None

        def finish(xml, out, notes):
            nonlocal kept
            if ((state or {}).get("production") or {}).get("match_loudness"):
                production.progress("Matching song loudness")
                xml = match_loudness.match_build(xml, out, notes)          # NeedsMeasuring: nothing is written yet
            kept = paths.snapshot(folder, [out_als, out_pl, folder / "service.json"])   # what was there before
            return xml

        with contextlib.redirect_stdout(log):
            out = build(items, root / "Library", template, root / "Services", name,
                        gap=gap, same_key_gap=same_key_gap(root), lyrics_version=lyrics,
                        propresenter_library=cfg.get("propresenter_library") or None,
                        out=out_als, pro_dir=folder / "ProPresenter", production=plan_prod, report=report, finish=finish)
        paths.log(folder, f"built {out.name}" + (f" (the previous one is in History/{kept.name})" if kept else ""))
        st_now = load_state(folder)
        if refresh.from_snapshot(st_now.get("plan_items")) is None:       # the plan this set was built from
            st_now.update(plan=plan_meta(st, st_name, p), plan_items=refresh.to_snapshot(raw),
                          saved_at=time.strftime("%Y-%m-%dT%H:%M:%S"), saved_by=shared.whoami()["person"])
            shared.write_json(folder / "service.json", st_now)
    except match_loudness.NeedsMeasuring as e:         # the page listens to these, then asks again
        return {"measure": {"build": e.build, "files": e.files, "todo": e.todo}}
    except (LookupError, arrange.SectionNotFound) as e:
        raise ValueError(str(e))
    finally:
        lock.release(sid)
        production.progress("")
    applog.log.info("Built %s in %s:\n%s", out.name, folder.relative_to(root / "Services").as_posix(), log.getvalue().rstrip())
    return {"message": f"Built {out.name} and its ProPresenter playlist in {folder.relative_to(root / 'Services').as_posix()}.",
            **report,                                  # the sorted notes and the picture (build_notes)
            "file": out.name, "folder": folder.relative_to(root / "Services").as_posix(), "log": log.getvalue()}


def rehearsal_timing(root: Path, items: list, state: dict, gap: float, mixed: set) -> dict:
    """Where a whole-set rehearsal export puts its songs and pads, by the Live set's own layout of the whole
    service: {place in the plan: {"follow", "pads"}} for the songs in `mixed` (their places). `follow` is the
    seconds from the start of the song before to this one's (overlaps and room for a key-change pad included),
    None when playback pauses between them or something that isn't mixed is there. `pads` are the ones on the song
    or after it, in seconds from its start; one that needs the next song to make sense says "into"."""
    from .cli import find_song_folder, item_extra, item_seconds, item_tail
    lib = root / "Library"
    # the mixes play at each song's own tempo; a song that can't be mixed keeps its place as an item
    rows = [dataclasses.replace(it, bpm=None, steady=True) if i in mixed or it.kind != "song" else
            dataclasses.replace(it, kind="item", bpm=None) for i, it in enumerate(items)]
    plan = pads = None
    try:
        plan = production_plan(root, state)
        pads = production.template_info(paths.template_als(root))["pads"]
    except Exception as e:                                  # no template yet: no pads, and no room made for them
        log.info("No pads for the rehearsal timing: %s", e)
    layout = service.lay_out(rows, lambda title: find_song_folder(lib, title), None, gap, None,
                             item_seconds(rows, plan), item_extra(rows, plan), service.key_change_rule(plan, rows),
                             item_tail(rows, plan), same_key_gap=same_key_gap(root))
    segs = layout.segments
    place = dict(enumerate(i for i, it in enumerate(rows) if it.kind != "header"))      # segment -> place in the plan
    secs = lambda a, b: layout.seconds(a, b) if b >= a else -layout.seconds(b, a)
    out = {}
    for n, sg in enumerate(segs):
        if sg.song:
            runs_on = n and segs[n - 1].song and segs[n - 1].stop is None
            out[place[n]] = {"follow": secs(segs[n - 1].start, sg.start) if runs_on else None, "pads": []}
    for p in service.pad_spans(layout, plan, pads, None, []) if plan and pads else []:
        n, nxt = p.segment, segs[p.segment + 1] if p.segment + 1 < len(segs) else None
        if not segs[n].song:
            continue                                        # on the countdown, a sermon …: those aren't in the files
        into = bool(p.between and nxt and nxt.song)
        if p.between and nxt and not nxt.song and items[place[n + 1]].kind == "song":
            continue                                        # it leads into a song that isn't mixed
        # a pause stops the pad, and one that would only come in after the pause belongs to the song it leads into
        if segs[n].stop is not None and p.start >= segs[n].stop:
            if not into:
                continue
            n, into = n + 1, False
        at = segs[n].start
        start = max([p.start] + [x for x in layout.pauses if x <= at])      # reaching back only as far as the last pause
        end = min([p.end] + [x for x in layout.pauses if x > start])
        if end <= start:
            continue
        out[place[n]]["pads"].append({"at": round(secs(at, start), 4), "to": round(secs(at, end), 4),
                                      "key": p.key, "track": p.track, "into": into,
                                      **({"db": plan.pads_db} if p.between and plan.pads_db else {})})
    return out


def rehearsal_set(root: Path, st: str, plan: str, gap: Optional[float] = None) -> dict:
    """What a whole-set rehearsal export mixes: the service's songs in order (the countdown, the call to
    worship and every other item aside), each with its arrangement, key and mix for this service, and the
    parts Planning Center has people scheduled for. `strip` is the service in order, for the picture in the
    window: {"item", "title"} each, with "n" for a song that's mixed (its place in `songs`) or "out" for one
    that can't be: {"why": "copies" / "missing" / "own_set" / "error", "text", "copies": [{"folder", "label"}]}."""
    from .cli import find_song_folder, find_song_folders
    st_name, p, raw, _now, state, folder, _saved = plan_context(root, st, plan)
    raw = apply_types(drop_left_out(attach_items(raw, state), state), state)
    items = apply_state(raw, state)
    lib = root / "Library"
    resolve_items(lib, raw, items, state)
    use_library_arrangements(lib, raw, items, state)
    songs, notes, found, places, strip = [], [], set(), [], []
    gap = float(gap if gap is not None else shared_setting(root, "gap", service.GAP_BARS))
    for i, it in enumerate(items):
        if it.kind == "header":
            continue
        spot = {"item": str(it.id), "title": it.title or ""}
        strip.append(spot)
        if it.kind != "song" or set_rehearsal.LEFT_OUT.search(it.title or ""):
            continue
        try:
            f = it.folder or find_song_folder(lib, it.title)
        except LookupError:
            hits = find_song_folders(lib, it.title)
            spot["out"] = {"why": "copies" if hits else "missing", "copies": song_copies(lib, hits)}
            continue
        try:
            song = si.read_multitracks(f)
        except (LookupError, OSError, ValueError) as e:
            spot["out"] = {"why": "error", "text": str(e)}
            continue
        if song.set_path:
            spot["out"] = {"why": "own_set"}
            continue
        cur = si.load_settings(f)
        parts = {rehearsal.stem_part(s.name, cur.get("rehearsal")) for s in song.stems
                 if not re.search(r"click|guide", s.name, re.I)}
        parts |= {rehearsal.custom_part(t) for t in custom_tracks.load(f)["tracks"] if t["role"] != "reference"}
        found |= parts - {""}
        try:
            spare = rehearsal.spare_tracks(song, cur, it.sequence, it.mix)
        except Exception as e:                              # the export itself says what's wrong with the song
            log.info("Couldn't list %s's untagged tracks: %s", it.title, e)
            spare = []
        steps = service.transpose_steps(song.key, it.key) if song.key and it.key else 0
        spot["n"] = len(songs)
        places.append(i)
        songs.append({"item": spot["item"], "from": song.key, "bpm": song.bpm,
                      "plays_at": it.bpm if it.bpm and abs(it.bpm - song.bpm) > 0.05 else None, "follow": None, "pads": [], "id": rel_id(lib.resolve(), f.resolve()), "title": it.title, "sequence": it.sequence or None,
                      "arrangement": it.arrangement if it.sequence else "", "key": it.key or song.key,
                      "steps": steps, "mix": it.mix, "spare": spare})
    try:
        timing_of = rehearsal_timing(root, items, state, gap, set(places))
        for i, row in zip(places, songs):
            row.update(timing_of[i])
    except Exception as e:                                  # every song still mixes, a short silence before each
        log.exception("No timing for the rehearsal tracks")
        notes.append(f"Couldn't work out the service's timing, so there's a short silence before each song and no pads: {e}")
    ordered = [x for x in rehearsal.PARTS if x in found]
    positions: list = []
    if not (state.get("plan") or {}).get("local"):
        try:                                               # read only
            for rec, _inc in pc.Client().all(f"/service_types/{int(st)}/plans/{int(plan)}/team_members"):
                a = rec.get("attributes") or {}
                if a.get("status") != "D" and a.get("team_position_name"):       # not the ones who declined
                    positions.append(str(a["team_position_name"]))
        except Exception as e:                             # not signed in, offline: every part stays on
            log.info("No team positions from Planning Center: %s", e)
    can, tools = rehearsal.formats(), rehearsal.tool_status()
    return {"songs": songs, "strip": strip, "parts": ordered, "scheduled": set_rehearsal.scheduled_parts(positions, ordered),
            "notes": notes, "formats": can, "pitch": tools["tools"]["rubberband"], "brew": tools["brew"],
            "name": folder.name, "folder": folder.relative_to(root / "Services").as_posix()}


def service_song_folders(root: Path, st: str, plan: str) -> tuple:
    """The service's songs in order, as [(title, folder)], plus notes on any not in the Library; and the
    service's folder (None when it isn't saved yet)."""
    from .cli import find_song_folder
    _st_name, _p, raw, _now, state, folder, _saved = plan_context(root, st, plan)
    raw = apply_types(drop_left_out(attach_items(raw, state), state), state)
    items = apply_state(raw, state)
    lib = root / "Library"
    resolve_items(lib, raw, items, state)
    out, notes, seen = [], [], set()
    for it in items:
        if it.kind != "song":
            continue
        try:
            f = Path(it.folder or find_song_folder(lib, it.title))
        except (LookupError, OSError, ValueError) as e:
            notes.append(f"{it.title}: {e}")
            continue
        if f.resolve() not in seen:                    # a song played twice is checked once
            seen.add(f.resolve())
            out.append((it.title, f))
    return out, notes, folder


def spanish_service_sheet(root: Path, st: str, plan: str) -> dict:
    """One Spanish review sheet for every song in a service, in the service's folder."""
    from . import lyric_text, spanish_lyrics
    songs, notes, folder = service_song_folders(root, st, plan)
    got = []
    for title, f in songs:
        try:
            text = lyric_text.load(si.read_multitracks(f))
        except (OSError, ValueError) as e:
            notes.append(f"{title}: {e}")
            continue
        if text is None:
            notes.append(f"{title} has no lyrics yet.")
            continue
        got.append((title, text))
    if not got:
        raise ValueError("None of this service's songs have lyrics yet.")
    where = Path(folder) if folder else root / "Services"
    where.mkdir(parents=True, exist_ok=True)
    out = where / f"{Path(folder).name + ' ' if folder else ''}Español review.csv"
    out.write_text(spanish_lyrics.service_review_csv(got), encoding="utf-8")
    if sys.platform == "darwin":
        subprocess.run(["open", "-R", str(out)], check=False)
    return {"wrote": str(out), "name": out.name, "songs": len(got), "notes": notes}


def spanish_service_checked(root: Path, st: str, plan: str, csv_text: str, by: str) -> dict:
    """A checked service sheet read back into each song's lyrics. A song open in the Song editor (here or on
    another Mac) is skipped, so nothing anyone is editing gets written over."""
    from . import lyric_text, spanish_lyrics
    rows = spanish_lyrics.read_service_review(csv_text)
    songs, _notes, _folder = service_song_folders(root, st, plan)
    by_title = {t.strip().lower(): f for t, f in songs}
    done, notes, changed, checked = [], [], 0, 0
    for title, rs in rows.items():
        f = by_title.get(title.lower())
        if f is None:
            notes.append(f"{title} isn't in this service, so it was skipped.")
            continue
        lock = shared.Locks(f / si.OUTPUT_FOLDER).current()
        if lock:
            notes.append(f"{title} is open in the Song editor ({shared.holder(lock)}), so it was skipped. "
                         "Close it and load the sheet again.")
            continue
        song = si.read_multitracks(f)
        text = lyric_text.load(song)
        if text is None:
            notes.append(f"{title} has no lyrics yet, so it was skipped.")
            continue
        sp, c, k = spanish_lyrics.apply_review_rows(text, rs, by)
        if c or k:
            text.spanish = sp
            lyric_text.save(song, text)
            try:                                       # the song set's Spanish track too, like a save in the editor
                from .cli import update_song_lyrics
                update_song_lyrics(f)
            except Exception as e:
                log.info("Couldn't update %s's song set: %s", title, e)
            done.append(title)
        changed, checked = changed + c, checked + k
    return {"songs": done, "changed": changed, "checked": checked, "notes": notes}


def listen_songs(root: Path, st: str, plan: str, ids: list) -> dict:
    """What the Service editor's Listen mixes for a transition: each named song item's Library song, with its
    arrangement, key (steps), mix and tempo for this service, and where in its arrangement (beats from its
    start, count-in included) the count-in ends and the Ending's downbeat falls. The page mixes them in the
    song's own editor, unseen, and lays them out by the service's timing."""
    from .cli import find_song_folder
    from . import arrange
    _st_name, _p, raw, _now, state, _folder, _saved = plan_context(root, st, plan)
    raw = apply_types(drop_left_out(attach_items(raw, state), state), state)
    items = apply_state(raw, state)
    lib = root / "Library"
    resolve_items(lib, raw, items, state)
    use_library_arrangements(lib, raw, items, state)
    want = {str(i) for i in ids}
    want_lyrics = state.get("lyrics") if lyric_text.valid_layout_choice(state.get("lyrics")) else shared_setting(root, "lyrics", lyric_text.DEFAULT)
    if not lyric_text.valid_layout_choice(want_lyrics):
        want_lyrics = lyric_text.DEFAULT
    lyr_off = production.clean_loops(((state or {}).get("production") or {}).get("lyrics_off"))
    lyr_hold = production.clean_holds(((state or {}).get("production") or {}).get("lyrics_hold"))
    lyr_shift = production.clean_shifts(((state or {}).get("production") or {}).get("lyric_shift"))
    out, notes = {}, []
    for it in items:
        if str(it.id) not in want or it.kind != "song":
            continue
        try:
            f = it.folder or find_song_folder(lib, it.title)
            song = si.read_multitracks(f)
        except (LookupError, OSError, ValueError) as e:
            notes.append(f"{it.title}: {e}")
            continue
        if song.set_path:
            notes.append(f"{it.title} plays a Live set's own clips, which can't be mixed here yet.")
            continue
        from . import setaudio
        if it.sequence and setaudio.set_of(it.sequence):
            song = setaudio.song_for(song, it.sequence)     # a set arrangement: the set's own tempo and key (as the song editor lays it out)
        placements = arrange.place(song, it.sequence)[0] if it.sequence else si.straight_through(song)
        placed = service.PlacedSong(it, song, placements, 0.0, 0)
        first = placements[0] if placements else None
        try:                                    # the slides on screen as it plays: [beat, text], "" for a blank
            cues = [[round(pc.time, 3), pc.cue.text or ""]
                    for pc in service.shift_cues(service.song_cues(placed, service.pick_for(it, want_lyrics), lyr_off, lyr_hold)[1],
                                                 lyr_shift.get(str(it.id)))]
        except (OSError, ValueError, KeyError, TypeError):
            cues = []
        out[str(it.id)] = {"id": rel_id(lib.resolve(), f.resolve()), "title": it.title, "sequence": it.sequence or None,
                           "steps": service.transpose_steps(song.key, it.key) if song.key and it.key else 0,
                           "mix": it.mix, "bpm": song.bpm, "play_bpm": placed.bpm, "end_bpm": placed.end_bpm,
                           "tempo": tempo.summary(placements, placed.bpm, song.numerator) if placed.slows[0] else None,
                           "count_in": first.dst_end if first is not None and si.is_count_in(first.name) else 0.0,
                           "end": placed.end, "length": placed.audio_end, "lyrics": cues}
    return {"songs": out, "notes": notes, "pitch": rehearsal.tool_status()["tools"]["rubberband"]}


def rehearsal_set_start(root: Path, st: str, plan: str, fmt: str) -> dict:
    folder = plan_context(root, st, plan)[5]
    return {"job": set_rehearsal.start(folder, folder.name, fmt),
            "folder": folder.relative_to(root / "Services").as_posix()}


def clean_video_tracks(raw, what: str = "video tracks") -> list:
    """Settings' list of video tracks (or trigger enables): names (unique), outputs and default files, checked."""
    if not isinstance(raw, list):
        raise ValueError(f"The {what} should be a list.")
    out, seen = [], set()
    for v in raw:
        name = re.sub(r"\s+", " ", str((v or {}).get("name") or "")).strip()[:40]
        if not name:
            continue
        if name.lower() in seen:
            raise ValueError(f"Two {what} are called {name}. Give each its own name.")
        seen.add(name.lower())
        o = str((v or {}).get("out") or "").strip()
        if o:
            production.set_output("<AudioOutputRouting><Target Value=\"\" /><UpperDisplayString Value=\"\" />"
                                  "<LowerDisplayString Value=\"\" /></AudioOutputRouting>", o)
        f = str((v or {}).get("file") or "").strip().replace("\\", "/")
        if f.startswith("/") or ".." in f.split("/"):
            raise ValueError(f"{name}: pick a file inside the Config folder.")
        item = {"name": name, "out": o, "file": f}
        db = production.clean_db((v or {}).get("db"))
        if db is not None:
            item["db"] = db
        if what == "video tracks":
            item["part"] = 2 if (v or {}).get("part") == 2 else 1
            item["pitch"] = bool((v or {}).get("pitch"))
            item["length"] = production.clean_clock((v or {}).get("length"))
        out.append(item)
    return out


def production_plan(root: Path, state: dict):
    """The service's production choices (pads, LTC, videos) with the shared video track list."""
    return production.plan_for(root, state, paths.read_settings(root), paths.template_als(root))


def production_payload(root: Path) -> dict:
    tinfo = production.template_info(paths.template_als(root))
    cfg = paths.config_dir(root)
    st = paths.read_settings(root)
    return {"template": tinfo, "video_tracks": production.video_tracks(st, tinfo),
            "trigger_tracks": production.trigger_tracks(st, tinfo), "ltc": production.ltc_track(st, tinfo),
            "cue_devices": cues_mod.clean_devices(st.get("cue_devices")),
            "cue_counting": {"midi": cue_numbers.MIDI, "osc": cue_numbers.OSC}, "cue_tap": {"cc": taps.CC, "value": taps.VALUE},
            "midi_outputs": sorted(set(midi_ports.outputs()) | set(tinfo["midi"].values()) | {d["port"] for d in [(tinfo.get("rig") or {}).get("lyrics")] if d}),
            "videos_dir": str(cfg / production.VIDEOS), "video_files": production.video_files(cfg),
            "production_dir": str(cfg / production.FOLDER), "production_files": production.production_files(cfg),
            "rig": rig.load(st), "midi_inputs": sorted(set(midi_ports.inputs()) | {d["port"] for d in [(tinfo.get("rig") or {}).get("drum_in")] if d}),
            "pad_default": production.default_pad(tinfo["pads"], rig.load(st)["pad_default"]), "fps_default": production.DEFAULT_FPS,
            # countdowns: what's known about each file, and each service type's default and alternates
            "countdowns": {f: production.countdown_facts(st, f) for f in production.video_files(cfg)},
            "companions": sorted(production.companions(st, production.video_files(cfg))),
            "countdown_types": countdown_types_payload(st)}


def countdown_types_payload(st: dict) -> dict:
    """Every service type set up in Settings › Countdowns (by id), plus Other: what a service type that
    isn't set up, or a service made here, plays."""
    by = st.get("countdown_types") if isinstance(st.get("countdown_types"), dict) else {}
    out = {k: production.type_countdowns(st, k) for k in by}
    out[production.OTHER_TYPE] = production.type_countdowns(st, production.OTHER_TYPE)
    for k, v in by.items():
        if isinstance(v, dict) and v.get("name"):
            out[k]["name"] = str(v["name"])[:80]
    return out


def clean_countdowns(raw) -> dict:
    """Settings › Countdowns: facts about each file ({file: {length, pitch, key}})."""
    if not isinstance(raw, dict):
        raise ValueError("The countdowns should be a list of files.")
    out = {}
    for f, v in raw.items():
        f = str(f).replace("\\", "/").strip()
        if not f or f.startswith("/") or ".." in f.split("/") or not isinstance(v, dict):
            continue
        w = str(v.get("with") or "").replace("\\", "/").strip()
        if w.startswith("/") or ".." in w.split("/") or w == f:
            w = ""
        out[f] = {"length": production.clean_clock(v.get("length")), "pitch": bool(v.get("pitch")),
                  "key": production.clean_key(v.get("key")), "with": w}
    return out


def clean_countdown_types(raw) -> dict:
    """Settings › Countdowns: each service type's default ("" = no countdown) and alternates."""
    if not isinstance(raw, dict):
        raise ValueError("The service types' countdowns should be a list.")
    out = {}
    for k, v in raw.items():
        k = str(k).strip()[:40]
        if not k or not isinstance(v, dict):
            continue
        d = str(v.get("default") or "").strip()
        alts = [str(f).strip() for f in (v.get("alternates") or []) if isinstance(f, str) and str(f).strip()]
        item = {"default": d, "alternates": [f for f in dict.fromkeys(alts) if f != d]}
        if v.get("name"):
            item["name"] = re.sub(r"\s+", " ", str(v["name"])).strip()[:80]
        out[k] = item
    out.setdefault(production.OTHER_TYPE, {"default": "", "alternates": []})
    return out


_APPLIED: dict = {}


def apply_shared(root: Path, force: bool = False) -> None:
    """Put the shared settings that shape builds (Aux Returns, stem rules, MIDI notes) in place."""
    try:
        stamp = (str(root), paths.settings_path(root).stat().st_mtime_ns)
    except OSError:
        stamp = (str(root), 0)
    if not force and _APPLIED.get("stamp") == stamp:
        return
    _APPLIED["stamp"] = stamp
    cfg = paths.read_settings(root)
    si.configure(cfg)
    rehearsal.configure(cfg)
    notes = cfg.get("midi") if isinstance(cfg.get("midi"), dict) else {}
    for k, d in (("slide", 19), ("item", 18)):
        v = notes.get(k)
        song_lyrics.NOTES[k] = v if isinstance(v, int) and 0 <= v <= 127 else d


def clean_midi(raw) -> dict:
    out = {}
    for k, label in (("slide", "slide cue"), ("item", "playlist item")):
        try:
            v = int(str(raw.get(k)).strip())
        except (TypeError, ValueError):
            raise ValueError(f"The {label} note must be a number from 0 to 127.")
        if not 0 <= v <= 127:
            raise ValueError(f"The {label} note must be a number from 0 to 127.")
        out[k] = v
    if out["slide"] == out["item"]:
        raise ValueError("The slide cue and playlist item notes must be different.")
    return out


def clean_auxes_setting(raw, rules, old: list, aliases: dict):
    """Aux Returns from Settings: [{name, was}]. Renamed ones keep working in saved songs
    through aliases from the old name."""
    names = si.clean_auxes([a.get("name") for a in raw])
    new_aliases = {k: v for k, v in aliases.items()}
    for a, n in zip(raw, names):
        was = str(a.get("was") or "")
        if was and was != n:
            new_aliases[was] = n
            for k, v in list(new_aliases.items()):
                if v == was:
                    new_aliases[k] = n
    new_aliases = {k: v for k, v in new_aliases.items() if k not in names and v in names and k != v}
    return names, new_aliases, si.clean_rules(rules, names)


def shared_setting(root: Path, key: str, default):
    """A setting every Mac shares (Config/settings.json), else this Mac's old copy, else the default."""
    cfg = paths.read_settings(root)
    return cfg[key] if key in cfg else load_config().get(key, default)


def same_key_gap(root: Path) -> float:
    """The default time between two songs in the same key. Until it's set, no wait: the count-in starts on the
    Ending downbeat (or overlaps it, if that's what the default time between songs already does)."""
    return float(shared_setting(root, "same_key_gap", min(service.SAME_KEY_GAP_BARS, float(shared_setting(root, "gap", service.GAP_BARS)))))


def forget_old_github_token(root: Path) -> None:
    """The repo is public now: take the old read-only GitHub token out of the shared
    Config/settings.json and out of this Mac's Keychain."""
    try:
        cfg = paths.read_settings(root)
        if "github_token" in cfg:
            paths.write_settings(root, {k: v for k, v in cfg.items() if k != "github_token"})
    except OSError:
        pass
    updater.forget_old_token()


def pc_signed_in() -> bool:
    return bool(pc.load_oauth())


OLD_PCO_KEYS = ("pco_client_id", "pco_client_secret")     # the church's app from before PKCE, in Config


def forget_old_pco_app(root: Path) -> None:
    """Take the old Planning Center Client ID and Secret out of the shared Config/settings.json:
    Bridgework's own public app (no secret) is built in now."""
    cfg = paths.read_settings(root)
    if any(k in cfg for k in OLD_PCO_KEYS):
        paths.write_settings(root, {k: v for k, v in cfg.items() if k not in OLD_PCO_KEYS})


def pc_status(root: Path, port: int) -> dict:
    """Who's signed in to Planning Center on this Mac."""
    tok = pc.load_oauth()
    if tok:
        return {"signed_in": True, "name": tok.get("name") or "", "org": tok.get("org") or ""}
    return {"signed_in": False}


def redirect_uri(port: int) -> str:
    return f"http://localhost:{port}/pco/callback"


OAUTH_STATES: dict = {}     # sign-in in progress: state -> (when, where to send the browser back, PKCE verifier)


def settings_payload(root: Path, port: int = 8760) -> dict:
    from . import pro_build
    apply_shared(root)
    cfg = load_config()
    template = paths.template_als(root)
    todo = paths.migration_plan(root)
    return {"root": str(root), "library": str(root / "Library"), "services": str(root / "Services"),
            "config": str(paths.config_dir(root)), "newer": shared.newer(paths.settings_path(root)),
            "template": {"path": str(template), "exists": template.exists()},
            "migrate": [{"from": str(a.relative_to(root)), "to": str(b.relative_to(root))} for a, b in todo],
            "propresenter_library": cfg.get("propresenter_library") or "",
            "propresenter_default": default_propresenter(),
            "gap": float(shared_setting(root, "gap", service.GAP_BARS)), "same_key_gap": same_key_gap(root), "lyrics": shared_setting(root, "lyrics", lyric_text.DEFAULT),
            "output": production.clean_output(paths.read_settings(root).get("output")),
            "bumper": clean_bumper(paths.read_settings(root).get("bumper")), "bumper_default": BUMPER_DEFAULT,
            "opening": production.opening_for(paths.read_settings(root)), "opening_default": production.OPENING_DEFAULT,
            "colors": si.clean_colors(paths.read_settings(root).get("colors")), "colors_default": si.COLORS_DEFAULT,
            "section_colors": pro_build.clean_section_colors(paths.read_settings(root).get("section_colors")),
            "section_colors_default": pro_build.pickable_colors(),
            "section_colors_all": pro_build.section_colors(paths.read_settings(root)),
            "theme": themes.clean(cfg.get("theme")), "themes": themes.listing(),
            "auxes": si.AUXES, "max_auxes": si.MAX_AUXES, "auxes_default": si.DEFAULT_AUXES,
            "rules_default": [{"pattern": p, "aux": a, "check": c} for p, a, c in si.DEFAULT_RULES],
            "rules": [{"pattern": p, "aux": a, "check": c} for p, a, c in si.RULES],
            "rehearsal_parts": [dict(p) for p in rehearsal.RULES],
            "rehearsal_keep_pitch": list(rehearsal.KEEP_PITCH),
            "midi": dict(song_lyrics.NOTES),
            "controllers": controllers.load(paths.read_settings(root)), "controller_models": controllers.MODELS,
            "lyric_rules": __import__("bridgework.lyric_text", fromlist=["x"]).clean_rules(paths.read_settings(root).get("lyric_rules")),
            "lyric_snap": __import__("bridgework.lyric_text", fromlist=["x"]).clean_snap(paths.read_settings(root).get("lyric_snap")),
            "pc": pc_status(root, port), "mac": sys.platform == "darwin",
            "person": cfg.get("person") or "", "primary_folders": [str(x) for x in cfg.get("primary_folders") or []],
            "user": getpass.getuser(), "mac_name": shared.whoami("-")["mac"],
            "app_config": str(config_path()), "packaged": updater.frozen(),
            "production": production_payload(root)}


# ---- the server ----------------------------------------------------------------------

def make_handler(state: dict):
    editors: dict = {}

    def root() -> Path:
        apply_shared(state["root"])
        start_log(state["root"])
        return state["root"]

    forget_old_github_token(state["root"])     # the repo is public: no update token any more

    def lib() -> Path:
        return (root() / "Library").resolve()

    def song_folder(name: str) -> Path:
        lib = (root() / "Library").resolve()
        f = (lib / name).resolve()
        if lib not in f.parents or not si.is_song(f):
            raise LookupError(f"{name!r} isn't a song in the library")
        return f

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):  # quiet
            pass

        def _send(self, code: int, body, kind="application/json"):
            if code >= 400 or self.command == "POST":
                where = urllib.parse.urlsplit(self.path).path
                if code >= 400:
                    err = body.get("error") if isinstance(body, dict) else ""
                    log.warning("%s %s -> %s %s", self.command, where, code, err or "")
                elif where not in QUIET_POSTS:
                    log.info("%s %s -> %s", self.command, where, code)
            data = body if isinstance(body, bytes) else json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def _editor(self, method: str) -> bool:
            """/song/<folder>/... goes to that song's editor (the song-editor page and its API)."""
            parts = urllib.parse.urlsplit(self.path)
            m = re.match(r"/song/([^/]+)(/.*)?$", parts.path)
            if not m:
                return False
            try:
                folder = song_folder(urllib.parse.unquote(m.group(1)))
            except LookupError as e:
                self._send(404, {"error": str(e)})
                return True
            if m.group(2) is None:                  # relative URLs need the trailing slash
                self.send_response(301)
                self.send_header("Location", parts.path + "/" + ("?" + parts.query if parts.query else ""))
                self.send_header("Content-Length", "0")
                self.end_headers()
                return True
            if m.group(2) == "/api/my-folder" and method == "do_GET":     # names a new mix (the editor asks the app)
                self._send(200, {"name": my_folder_name(root() / "Library", folder, load_config().get("primary_folders"))})
                return True
            cls = editors.get(folder)
            if cls is None:
                cls = editors[folder] = editor.make_handler(folder)
            self.path = m.group(2) + ("?" + parts.query if parts.query else "")
            own = self.__class__
            self.__class__ = cls                    # the editor's own helpers (lock, revisions) for this request
            try:
                getattr(cls, method)(self)
            finally:
                self.__class__ = own
            return True

        def _query(self) -> dict:
            return dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(self.path).query))

        def _redirect(self, url: str):
            self.send_response(302)
            self.send_header("Location", url)
            self.send_header("Cache-Control", "no-store")
            self.end_headers()

        def _page(self, title: str, text: str):
            html = (f"<!DOCTYPE html><meta charset=utf-8><title>{title}</title><body style='font:15px -apple-system,"
                    f"sans-serif;max-width:560px;margin:60px auto;line-height:1.5'><h2>{title}</h2><p>{text}</p>"
                    "<p><a href='/#settings/profile'>Back to Bridgework</a></p>")
            return self._send(200, html.encode(), "text/html; charset=utf-8")

        def _pco(self, path: str):
            """Signing in with a Planning Center account: off to Planning Center, and back."""
            import html as _html
            import secrets
            port = self.server.server_address[1]
            if path == "/pco/login":
                st = secrets.token_urlsafe(24)
                verifier, challenge = pc.pkce_pair()       # a new one for every sign-in
                now = time.time()
                for k in [k for k, v in OAUTH_STATES.items() if now - v[0] > 900]:
                    OAUTH_STATES.pop(k, None)
                OAUTH_STATES[st] = (now, self.headers.get("Host") or f"127.0.0.1:{port}", verifier)
                return self._redirect(pc.authorize_url(redirect_uri(port), st, challenge))
            q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(self.path).query))
            got = OAUTH_STATES.pop(q.get("state", ""), None)
            if not got or time.time() - got[0] > 900:
                return self._page("Sign-in didn't finish", "This sign-in link is old or wasn't started here. "
                                  "Try Sign in again from Settings > Profile.")
            if q.get("error") or not q.get("code"):
                return self._page("Sign-in didn't finish", _html.escape(q.get("error_description") or q.get("error")
                                                                        or "Planning Center didn't send a code."))
            try:
                tok = pc.exchange_code(q["code"], redirect_uri(port), got[2])
                tok.update(pc.Client(oauth=tok).me())
                pc.save_oauth({k: tok[k] for k in ("access_token", "refresh_token", "expires_at", "name",
                                                    "person_id", "org") if k in tok})
                pc.forget_old_token()                     # an old Personal Access Token isn't used any more
                forget_old_pco_app(root())                # nor the old app's Secret in Config
                cfg = load_config()
                if not cfg.get("person") and tok.get("name") and tok["name"] != "Someone":
                    cfg["person"] = tok["name"][:40]          # the name shown to others, if none was typed
                    save_config(cfg)
            except (pc.NotSignedIn, ConnectionError, RuntimeError) as e:
                return self._page("Sign-in didn't finish", _html.escape(str(e)))
            back = got[1] if re.fullmatch(r"(127\.0\.0\.1|localhost):\d+", got[1]) else f"127.0.0.1:{port}"
            return self._redirect(f"http://{back}/#settings/profile")

        def do_GET(self):
            # one walk of the Library per request, however many songs it looks up; the Service editor's reads
            # (the plan, the saved services) share a recent walk, while the Library always looks again
            path = urllib.parse.urlsplit(self.path).path
            with one_walk(WALK_REUSE if path in REUSE_WALK else 0.0):
                return self._do_GET()

        def _do_GET(self):
            if self._editor("do_GET"):
                return
            path = urllib.parse.urlsplit(self.path).path
            try:
                if path in ("/pco/login", "/pco/callback"):
                    return self._pco(path)
                if path == "/":
                    return self._send(200, app_page(root()), "text/html; charset=utf-8")
                if path == "/favicon.ico":
                    return self._send(204, b"", "image/x-icon")
                if path == "/api/library":
                    return self._send(200, library_payload(root()))
                if path == "/api/service/countdown-audio":       # a countdown file's sound, for Listen
                    q = self._query()
                    f = production.listen_audio(paths.config_dir(root()), q.get("file", ""), int(q.get("steps") or 0))
                    if f is None:
                        return self._send(404, {"error": "That countdown's sound can't be read here (no afconvert or ffmpeg?)."})
                    return self._send(200, f.read_bytes(), "audio/wav")
                if path == "/api/service/pad-audio":             # the recording a template pad plays, for Listen
                    got = production.pad_audio(paths.template_als(root()), self._query().get("pad", ""),
                                               rig.load(paths.read_settings(root()))["pad_default"])
                    if got is None:
                        return self._send(200, {"synth": True})         # the page plays its own pad
                    data = got[0].read_bytes()
                    self.send_response(200)
                    self.send_header("Content-Type", "audio/wav")
                    self.send_header("Content-Length", str(len(data)))
                    self.send_header("X-Pad-Root", str(got[1]))
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    return self.wfile.write(data)
                if path == "/api/tools/loudness/audio":     # samples of a file a picked set plays, to measure
                    return self._send(200, tools.loud_audio(self._query()), "application/octet-stream")
                if path == "/api/library/progress":         # what the Library read is doing (the loading screen)
                    return self._send(200, PROGRESS)
                if path == "/api/library/plays":            # what each past service played, to sort by (plays.py)
                    from . import plays
                    q = self._query()
                    return self._send(200, plays.services(root(), q.get("folder", ""), q.get("since", "")))
                if path == "/api/midi/heard":               # what a connected controller just sent (Settings > Controllers)
                    n = self._query().get("since", "")
                    return self._send(200, midi_listen.heard(int(n) if n.isdigit() else None))
                if path == "/api/app/controller-picture":
                    f = controllers.picture(paths.config_dir(root()), self._query().get("f", ""))
                    if not f:
                        return self._send(404, {"error": "No such picture"})
                    data = f.read_bytes()
                    self.send_response(200)
                    self.send_header("Content-Type", "image/png" if f.suffix == ".png" else "image/jpeg")
                    self.send_header("Content-Length", str(len(data)))
                    self.send_header("Cache-Control", "private, max-age=31536000")    # named by what's in it
                    self.end_headers()
                    self.wfile.write(data)
                    return
                if path == "/api/library/art":          # a song's artwork, small, for the Library list
                    from . import art
                    q = self._query()
                    f = (song_folder(q["folder"]) / q.get("f", "")).resolve()
                    if lib() not in f.parents or f.suffix.lower() not in art.IMAGES or not f.is_file():
                        return self._send(404, {"error": "No such picture"})
                    data, kind = art.thumbnail(f)
                    self.send_response(200)
                    self.send_header("Content-Type", kind)
                    self.send_header("Content-Length", str(len(data)))
                    self.send_header("Cache-Control", "private, max-age=31536000")    # the address carries its version
                    self.end_headers()
                    self.wfile.write(data)
                    return
                if path == "/api/library/song":
                    return self._send(200, song_entry(song_folder(self._query()["folder"]), lib()))
                if path == "/api/library/sections":         # what plays in each of a song's arrangements
                    return self._send(200, arrangement_sections(song_folder(self._query()["folder"])))
                if path == "/api/library/questions":        # where a song's lyrics and its finished set disagree
                    f = song_folder(self._query()["folder"])
                    return self._send(200, set_lyrics.payload(f, si.read_multitracks(f)))
                if path == "/api/library/clip":             # a stretch of one stem, to hear which words are sung
                    q = self._query()
                    data = set_lyrics.clip(si.read_multitracks(song_folder(q["folder"])), q.get("file", ""),
                                           float(q.get("from", 0)), float(q.get("to", 0)))
                    return self._send(200, data, "audio/wav")
                if path == "/api/app/settings":
                    return self._send(200, settings_payload(root(), self.server.server_address[1]))
                if path == "/api/app/update":
                    return self._send(200, updater.status())
                if path == "/api/service/build/progress":
                    return self._send(200, dict(production.PROGRESS))
                if path == "/api/app/tools":
                    return self._send(200, rehearsal.tool_status())
                if path == "/api/app/spanish":
                    return self._send(200, spanish_engine.status())
                if path == "/api/app/update/progress":
                    return self._send(200, dict(updater.PROGRESS))
                if path == "/api/pc/plans":
                    client = pc.Client()
                    try:
                        found = pc.folders(client)
                        fpaths = pc.folder_paths(found)
                    except (OSError, KeyError, ValueError):   # includes HTTP errors and no connection
                        found, fpaths = [], {}   # folders are only for grouping; plans still work without them
                    parent_of = {f.id: f.parent_id for f in found}
                    out = []
                    for st in pc.service_types(client):
                        plans = sorted(pc.plans(client, st.id, "future"), key=lambda p: p.sort_date)[:8]   # soonest first
                        out.append({"id": st.id, "name": st.name, "folder": fpaths.get(st.folder_id, ""), "folder_id": st.folder_id,
                                    "folder_ids": folder_chain(st.folder_id, parent_of),
                                    "plans": [{"id": p.id, "title": p.title, "dates": pc.short_dates(p.dates, p.sort_date),
                                               "sort_date": p.sort_date, "days": pc.plan_days(p.dates, p.sort_date)} for p in plans]})
                    return self._send(200, {"types": out})
                if path == "/api/pc/past-plans":           # Load Previous Service: one service type's past plans
                    plans = pc.past_plans(pc.Client(), self._query()["st"])
                    return self._send(200, {"plans": [{"id": p.id, "title": p.title, "dates": pc.short_dates(p.dates, p.sort_date),
                                                       "sort_date": p.sort_date, "days": pc.plan_days(p.dates, p.sort_date)} for p in plans]})
                if path == "/api/pc/folders":
                    found = pc.folders(pc.Client(), fresh=self._query().get("fresh") == "1")
                    fpaths = pc.folder_paths(found)
                    linked = {libids.folder_pco(d): rel_id(lib().resolve(), d.resolve()) for d in _walk(lib())[1]}
                    try:                         # what's in each folder, to see it (only folders can be added)
                        parent_of = {f.id: f.parent_id for f in found}
                        # in_library: the Library folder a service type belongs to (made from it, else the
                        # nearest one above it in Planning Center), as auto-add decides
                        types = [{"id": t.id, "name": t.name, "folder_id": t.folder_id, "library": linked.get("st:" + t.id),
                                  "in_library": linked.get("st:" + t.id) or next((linked[i] for i in folder_chain(t.folder_id, parent_of)
                                                                                 if i in linked), None)}
                                 for t in pc.service_types(pc.Client())]
                    except (OSError, KeyError, ValueError):
                        types = []
                    return self._send(200, {"folders": sorted(
                        ({"id": f.id, "name": f.name, "path": fpaths[f.id], "parent_id": f.parent_id,
                          "library": linked.get(f.id)} for f in found), key=lambda x: x["path"].lower()),
                        "types": sorted(types, key=lambda t: t["name"].lower()), "errors": list(pc.FOLDER_ERRORS),
                        "primary": [str(x) for x in load_config().get("primary_folders") or []]})
                if path == "/api/pc/arrangements":
                    return self._send(200, {"arrangements": pc.song_arrangements(pc.Client(), self._query()["song"])})
                if path == "/api/pc/plan":
                    q = self._query()
                    return self._send(200, plan_payload(root(), q.get("st", ""), q["plan"],
                                                       float(q["gap"]) if q.get("gap") else None, q.get("live") == "1"))
                if path == "/api/library/compare":
                    q = self._query()
                    folders = [song_folder(x) for x in q["songs"].split("\n") if x]
                    out = libids.compare_many(lib(), folders)
                    used = version_hints(root())
                    for row, f in zip(out["songs"], folders):
                        row["about"] = compare_about(root(), lib(), f, used)
                    return self._send(200, out)
                if path == "/api/library/rebuild":          # existing versions, rebuilt from the raw multitracks (rebuild.py)
                    q = self._query()
                    if q.get("id"):
                        return self._send(200, rebuild.state(q["id"]))
                    return self._send(200, rebuild.before(song_folder(q["keep"]), song_folder(q["from"]), q.get("name", "")))
                if path == "/api/library/rebuild/clip":
                    q = self._query()
                    return self._send(200, rebuild.clip(song_folder(q["folder"]), q["file"], float(q["from"]), float(q["to"])), "audio/wav")
                if path == "/api/tools/sections/sound":     # Tools > Write sections: what the Guide says there
                    return self._send(200, tools.sections_sound(self._query().get("id", "")), "audio/wav")
                if path == "/api/library/compare-wave":
                    return self._send(200, compare_wave(song_folder(self._query()["song"])))
                if path == "/api/services":
                    return self._send(200, {"services": saved_services(root())})
                if path == "/api/service/versions":         # how other services changed this song
                    q = self._query()
                    return self._send(200, {"versions": weekend.elsewhere(root(), q["song"], q.get("not", ""))})
                if path == "/api/actions":                  # what an AI can ask for (the add-on in connect/claude)
                    return self._send(200, addon.listing())
                if path == "/api/chat" or path.startswith("/api/chat/"):
                    return self._send(200, chat.get(root(), path, self._query()))
                if path == "/api/services/offline":
                    return self._send(200, offline_state(root(), detail=self._query().get("debug") == "1"))
            except (pc.NotSignedIn, ConnectionError) as e:
                return self._send(400, {"error": str(e), "signed_out": isinstance(e, pc.NotSignedIn)})
            except (KeyError, LookupError, ValueError) as e:
                return self._send(400, {"error": str(e)})
            self._send(404, {"error": "not found"})

        def do_POST(self):
            if self.headers.get("Origin", "").split("//")[-1] not in ("", self.headers.get("Host")):
                return self._send(403, {"error": "refused"})
            if self._editor("do_POST"):
                forget_walks()
                return
            path = urllib.parse.urlsplit(self.path).path
            keep = path in KEEP_WALK
            if not keep:
                forget_walks()          # it may add, move or rename songs: the next read walks the Library again
            try:
                return self._post(path)
            except shared.Busy as e:
                return self._send(423, {"error": str(e)})
            finally:
                if not keep:
                    forget_walks()      # and not a walk some other request made while this one was changing things

        def _post(self, path: str):
            try:
                if path == "/api/service/rehearsal/add":    # one song's stretch of one file, as a WAV
                    size = int(self.headers.get("Content-Length", 0))
                    if not 0 < size <= 1 << 29:
                        raise ValueError("That mix is empty or too big.")
                    q = self._query()
                    set_rehearsal.add(q.get("job", ""), q.get("part", ""), q.get("kind", ""), self.rfile.read(size),
                                      float(q["follow"]) if q.get("follow") else None)
                    return self._send(200, {"added": True})
                if path == "/api/app/controller-picture":   # a photo of a controller
                    size = int(self.headers.get("Content-Length", 0))
                    if not 0 < size <= controllers.PICTURE_SIZE:
                        raise ValueError("That picture is empty or too big.")
                    return self._send(200, {"picture": controllers.save_picture(paths.config_dir(root()), self.rfile.read(size))})
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
                if path.startswith("/api/actions/"):
                    return self._send(200, addon.run(root(), path[len("/api/actions/"):], body))
                if path.startswith("/api/chat/"):
                    return self._send(200, chat.post(root(), path, body))
                if path == "/api/tools/pro/write":          # needs the ProPresenter styles in Config/Template
                    return self._send(200, tools.remember(tools.pro_write(body, root(),
                                                                          load_config().get("propresenter_library") or "")))
                if path == "/api/tools/sections/read":      # needs the cues in Config/Guide
                    return self._send(200, tools.sections_read(body, root()))
                if path == "/api/tools/sections/write":     # and the template, for a set without a Sections track
                    return self._send(200, tools.remember(tools.sections_write(body, root())))
                if path == "/api/tools/reveal":             # Show in Finder, for a file a tool wrote
                    target = tools.written(str(body.get("path") or ""))
                    return self._send(200, {"message": "" if open_on_mac("-R", str(target)) else str(target)})
                if path in tools.POSTS:                     # Tools: files picked by hand
                    return self._send(200, tools.remember(tools.POSTS[path](body)))
                if path == "/api/library/lock":
                    f = song_folder(body["folder"])
                    check_not_editing([f])
                    cur = si.load_settings(f)
                    arrs = cur.get("arrangements") or []
                    a = next((a for a in arrs if a.get("name") == body["name"]), None)
                    if a is None:
                        raise ValueError("The song as imported is always read only.")
                    a["locked"] = bool(body.get("locked"))
                    si.save_settings(f, cur)
                    return self._send(200, song_entry(f, lib()))
                if path == "/api/library/ignore-set":       # a set Bridgework shouldn't read (a test, an old copy)
                    f = song_folder(body["folder"])
                    check_not_editing([f])
                    rel = str(body["file"])
                    if rel not in scan.song_sets(f, with_ignored=True):
                        raise ValueError(f"No set called {rel} in this song.")
                    scan.set_ignored(f, rel, bool(body.get("ignore")))
                    return self._send(200, song_entry(f, lib()))
                if path in ("/api/library/answer", "/api/library/answer-undo"):    # where a song's lyrics and its finished set disagree
                    f = song_folder(body["folder"])
                    check_not_editing([f])
                    s = si.read_multitracks(f)
                    if path.endswith("undo"):
                        set_lyrics.undo(s)
                    else:
                        set_lyrics.answer(s, {str(k): str(v) for k, v in (body.get("answers") or {}).items()})
                    try:                              # into the song's own set, as when the Song editor saves lyrics
                        from .cli import update_song_lyrics
                        update_song_lyrics(f)
                    except Exception as e:            # the answers still count
                        log.info("Couldn't update the song set of %s: %s", f.name, e)
                    return self._send(200, dict(set_lyrics.payload(f, s), song=song_entry(f, lib())))
                if path == "/api/library/rebuild/start":
                    return self._send(200, rebuild.start(song_folder(body["keep"]), song_folder(body["from"]), str(body.get("name") or "")))
                if path == "/api/library/rebuild/stop":
                    rebuild.stop(str(body.get("id") or ""))
                    return self._send(200, {"stopped": True})
                if path == "/api/library/rebuild/same":     # one song: the look found these to be the song as downloaded
                    f = song_folder(body["folder"])
                    check_not_editing([f])
                    job = rebuild.state(str(body.get("id") or ""))
                    mine = {a.get("name"): a.get("set") for a in si.load_settings(f).get("arrangements") or [] if isinstance(a, dict)}
                    for v in job["versions"] or []:
                        if job["from"] == str(f) and v["state"] == "same" and mine.get(v["name"]):
                            rebuild.settle(f, mine[v["name"]])
                    editors.clear()
                    return self._send(200, song_entry(f, lib()))
                if path == "/api/library/rebuild/save":     # one song: an arrangement that played its Ableton set, rebuilt
                    f = song_folder(body["folder"])
                    check_not_editing([f])
                    libids._snapshot(root(), f)
                    rebuild.save(f, [dict(body["version"])], replace=True)
                    editors.clear()
                    return self._send(200, song_entry(f, lib()))
                if path == "/api/library/duplicate":
                    f = song_folder(body["folder"])
                    check_not_editing([f])
                    cur = si.load_settings(f)
                    arrs = list(cur.get("arrangements") or [])
                    if body.get("default"):
                        song = si.read_multitracks(f)
                        seq = [n for n, _, _ in si.source_sections(song) if not si.is_count_in(n)]
                        base = "Original"
                    else:
                        src = next((a for a in arrs if a.get("name") == body["name"]), None)
                        if src is None:
                            raise ValueError(f"No arrangement called {body['name']!r}")
                        seq, base = json.loads(json.dumps(src.get("sequence") or [])), src["name"]
                    names = {str(a.get("name", "")).lower() for a in arrs}
                    name, n = (base if base.lower() not in names else f"{base} copy"), 2
                    while name.lower() in names:
                        name, n = f"{base} copy {n}", n + 1
                    arrs.append({"name": name, "sequence": seq, "locked": False})
                    cur["arrangements"] = editor.clean_arrangements(arrs, f.name)
                    si.save_settings(f, cur)
                    return self._send(200, dict(song_entry(f, lib()), created=name))
                if path == "/api/library/made":
                    from . import made
                    f, notes = made.create(lib(), paths.config_dir(root()), body.get("song") or {}, str(body.get("parent") or ""))
                    log.info("Made %s (no tracks): %s", f.name, "; ".join(notes) or "ok")
                    return self._send(200, {"folder": rel_id(lib().resolve(), f.resolve()), "name": f.name, "notes": notes})
                if path == "/api/library/ableton/check":     # Add song › Ableton song: what the picked set brings
                    from . import ableton_import
                    return self._send(200, ableton_import.check(body.get("path"), lib()))
                if path == "/api/library/ableton/add":
                    from . import ableton_import
                    f = ableton_import.add_song(lib(), body.get("path"), body.get("title"), str(body.get("parent") or ""))
                    log.info("Added Ableton song %s from %s", f.name, body.get("path"))
                    return self._send(200, {"folder": rel_id(lib().resolve(), f.resolve()), "name": f.name})
                if path == "/api/library/folder":
                    made = make_folder(lib(), str(body.get("parent") or ""), body.get("name"))
                    return self._send(200, {"path": made})
                if path == "/api/library/rename-folder":
                    moved = rename_folder(lib(), str(body["path"]), body.get("name"))
                    editors.clear()
                    return self._send(200, {"moved": moved})
                if path == "/api/library/rename-song":
                    moved = rename_song(lib(), str(body["folder"]), body.get("name"))
                    editors.clear()
                    return self._send(200, {"moved": moved})
                if path == "/api/library/move":
                    moved = move_songs(lib(), [str(x) for x in body.get("ids") or []], str(body.get("to") or ""))
                    editors.clear()
                    return self._send(200, {"moved": moved})
                if path == "/api/library/pco-folder":           # a Planning Center folder, or a service type
                    client = pc.Client()
                    found = {f.id: f for f in pc.folders(client)}
                    parent_names = lambda fid: [found[i].name for i in folder_chain(fid, {k: v.parent_id for k, v in found.items()}) if i in found]
                    if body.get("type"):
                        t = next((t for t in pc.service_types(client) if t.id == str(body["type"])), None)
                        if t is None:
                            raise ValueError("That service type isn't in Planning Center any more.")
                        key, name, parents = "st:" + t.id, t.name, parent_names(t.folder_id)
                    else:
                        f = found.get(str(body.get("id") or ""))
                        if f is None:
                            raise ValueError("That folder isn't in Planning Center any more.")
                        key, name, parents = f.id, f.name, parent_names(f.parent_id)
                    made_dir = libids.pco_folder(lib(), _walk(lib())[1], key, name, parents)
                    return self._send(200, {"path": rel_id(lib().resolve(), made_dir.resolve())})
                if path == "/api/library/folder-auto":
                    f = _under(lib(), str(body["path"]))
                    if f == lib().resolve() or not f.is_dir() or si.is_song(f):
                        raise ValueError("That isn't a Library folder.")
                    libids.set_folder_auto(f, bool(body["auto"]) if "auto" in body else None,
                                           int(body["weeks"]) if body.get("weeks") else None,
                                           str(body["mode"]) if body.get("mode") else None,
                                           str(body["short"] or "") if "short" in body else None)
                    return self._send(200, {"ok": True})
                if path == "/api/library/relink":          # change what a Library folder is linked to in Planning Center
                    f = _under(lib(), str(body["path"]))
                    if f == lib().resolve() or not f.is_dir() or si.is_song(f) or not libids.folder_pco(f):
                        raise ValueError("That isn't a Library folder linked to Planning Center.")
                    new = str(body.get("pco") or "").strip()
                    if not re.fullmatch(r"(st:)?\d+", new):
                        raise ValueError("Pick a Planning Center folder or service type.")
                    taken = next((d for d in _walk(lib())[1] if libids.folder_pco(d) == new and d.resolve() != f), None)
                    if taken:
                        raise ValueError(f"{taken.name} in the Library is already linked to that.")
                    libids.link_pco(f, new)
                    return self._send(200, {"ok": True})
                if path == "/api/services/auto-add":
                    return self._send(200, auto_add_services(root()))
                if path == "/api/library/borrow":
                    added = borrow_songs(lib(), [str(x) for x in body.get("ids") or []], str(body.get("to") or ""))
                    return self._send(200, {"added": added})
                if path == "/api/library/return":
                    return_song(lib(), str(body["folder"]), str(body["from"]))
                    return self._send(200, {"ok": True})
                if path == "/api/library/resolve-copies":
                    r = resolve_copies(root(), str(body["keep"]), [str(x) for x in body.get("others") or []], body.get("bring") or {},
                                       body.get("loan_to"), [str(x) for x in body.get("add_sets") or []],
                                       [dict(v) for v in body.get("rebuilt") or []])
                    editors.clear()
                    log.info("Kept %s; copies moved to %s; brought: %s", r["folder"], ", ".join(r["moved_to"]), ", ".join(r["brought"]) or "nothing")
                    return self._send(200, r)
                if path == "/api/library/distinct":
                    libids.mark_distinct(song_folder(str(body["a"])), song_folder(str(body["b"])))
                    return self._send(200, {"ok": True})
                if path == "/api/library/open":
                    f = song_folder(body["folder"])
                    title = folder_parts(f.name)["title"]
                    b = newest_build(f, title, None if body.get("default") else body["name"])
                    if b is None:
                        raise ValueError("Not built yet. Build it in the Song editor first.")
                    if not open_on_mac(str(b)):
                        return self._send(200, {"message": f"Open {b} in Live (opening apps only works on a Mac)."})
                    return self._send(200, {"message": f"Opening {b.name} in Live…"})
                if path == "/api/service/open":            # the service's newest built Live set
                    d = _service_dir(root(), str(body.get("service") or ""))
                    sets = sorted(d.glob("*.als"), key=lambda f: f.stat().st_mtime)
                    if not sets:
                        raise ValueError("Not built yet. Build it first.")
                    if not open_on_mac(str(sets[-1])):
                        return self._send(200, {"message": f"Open {sets[-1]} in Live (opening apps only works on a Mac)."})
                    return self._send(200, {"message": f"Opening {sets[-1].name} in Live…"})
                if path == "/api/service/spanish/sheet":
                    return self._send(200, spanish_service_sheet(root(), str(body["st"]), str(body["plan"])))
                if path == "/api/service/spanish/checked":
                    return self._send(200, spanish_service_checked(root(), str(body["st"]), str(body["plan"]),
                                                                   str(body.get("csv") or ""), str(body.get("by") or "").strip()))
                if path == "/api/service/board":           # a guitarist's setlist file, read for the page to keep with the service
                    return self._send(200, {"board": boards.read(str(body.get("text") or ""), str(body.get("file") or ""))})
                if path == "/api/service/mix/save":        # a mix made in a service, kept with the song
                    from . import actions
                    return self._send(200, actions.save_mix(root(), str(body["song"]), str(body.get("name") or ""),
                                                            body.get("tracks") or {}, str(body.get("session") or "")))
                if path == "/api/service/listen":
                    return self._send(200, listen_songs(root(), str(body["st"]), str(body["plan"]), list(body.get("ids") or [])))
                if path == "/api/service/rehearsal/plan":
                    return self._send(200, rehearsal_set(root(), str(body["st"]), str(body["plan"]),
                                                          body.get("gap")))
                if path == "/api/service/rehearsal/start":
                    return self._send(200, rehearsal_set_start(root(), str(body["st"]), str(body["plan"]),
                                                               str(body.get("format") or "mp3")))
                if path == "/api/service/rehearsal/finish":
                    got = set_rehearsal.finish(str(body.get("job") or ""))
                    log.info("Rehearsal tracks for the set: %d files in %s", len(got["files"]), got["folder"])
                    return self._send(200, got)
                if path == "/api/service/rehearsal/cancel":
                    return self._send(200, set_rehearsal.cancel(str(body.get("job") or "")))
                if path == "/api/library/reveal":
                    if body.get("rehearsal"):               # a service's rehearsal tracks (it needn't be saved yet)
                        base = (root() / "Services").resolve()
                        target = (base / str(body["rehearsal"]) / set_rehearsal.FOLDER).resolve()
                        if base not in target.parents or not target.is_dir():
                            raise ValueError("No rehearsal tracks there")
                        args = [str(target)]
                    elif body.get("service"):
                        target = _service_dir(root(), str(body["service"]))
                        args = [str(target)]
                    elif body.get("folder"):
                        target = song_folder(body["folder"])
                        args = ["-R", str(target)]
                    else:
                        sub = body.get("sub") if body.get("sub") in ("Library", "Services", "Template", "Config", "Videos", "Production", "Logs") else "Library"
                        target = paths.template_dir(root()) if sub == "Template" else root() / sub
                        if sub == "Logs":
                            target = applog.folder() or paths.config_dir(root()) / "Logs"
                            target.mkdir(parents=True, exist_ok=True)
                        if sub in ("Videos", "Production"):
                            target = paths.config_dir(root()) / (production.VIDEOS if sub == "Videos" else production.FOLDER)
                            target.mkdir(parents=True, exist_ok=True)
                        args = [str(target)]
                    return self._send(200, {"message": "" if open_on_mac(*args) else str(target)})
                if path == "/api/services/pin":
                    return self._send(200, show_to_pin(pin_paths(root(), str(body.get("service") or ""))))
                if path == "/api/library/pin":
                    pins = drive_pins.pinned_ids()
                    return self._send(200, show_to_pin([f for f in map(song_folder, body.get("folders") or [])
                                                        if not drive_pins.is_pinned(f, pins)]))
                if path == "/api/service/state":
                    try:
                        return self._send(200, save_state(root(), str(body["folder"]), dict(body["state"]),
                                                          str(body.get("rev") or "")))
                    except shared.Conflict:
                        return self._send(409, {"error": "Someone else saved this service since you opened it, so "
                                                         "your change wasn't saved. Reload to see their version."})
                if path == "/api/service/version":         # a song changed for this service: what to start from, or as kept
                    f = song_folder(body["song"])
                    s, v = si.read_multitracks(f), body.get("version")
                    if weekend.is_version(v):
                        return self._send(200, {"version": weekend.fit(v, s)[0]})
                    return self._send(200, {"version": weekend.begin(s, str(body.get("name") or ""), list(body.get("sequence") or []),
                                                                     str(body.get("kind") or ""), body.get("bpm"), str(body["song"]))})
                if path == "/api/service/version/save":    # ... kept with the song, as one of its arrangements
                    f = song_folder(body["song"])
                    kept = weekend.save_to_song(root(), f, str(body.get("name") or ""), list(body.get("sequence") or []),
                                                body.get("bpm"), str(body.get("session") or ""))
                    return self._send(200, {"arrangement": kept, "song": song_entry(f, lib())})
                if path == "/api/service/reset":
                    return self._send(200, reset_service(root(), str(body["folder"])))
                if path == "/api/service/delete":
                    return self._send(200, delete_service(root(), str(body["folder"])))
                if path == "/api/service/new":
                    return self._send(200, create_local_service(root(), str(body.get("name") or ""), str(body.get("date") or ""),
                                                                str(body.get("type") or "")))
                if path == "/api/service/create":
                    return self._send(200, create_service(root(), str(body["st"]), str(body["plan"])))
                if path == "/api/service/refresh":
                    try:
                        return self._send(200, apply_refresh(root(), str(body["st"]), str(body["plan"]), str(body["folder"]),
                                                             str(body.get("rev") or ""), list(body.get("accept") or [])))
                    except shared.Conflict:
                        return self._send(409, {"error": "Someone else saved this service since you opened it. "
                                                         "Read the plan again to see their version."})
                if path == "/api/service/build":
                    lyrics = body.get("lyrics") if lyric_text.valid_layout_choice(body.get("lyrics")) else lyric_text.DEFAULT
                    return self._send(200, build_service(root(), str(body["st"]), str(body["plan"]),
                                                         float(body.get("gap", service.GAP_BARS)), lyrics))
                if path == "/api/app/tools/install":
                    return self._send(200, rehearsal.install(str(body.get("tool"))))
                if path == "/api/app/spanish/install":
                    return self._send(200, spanish_engine.install())
                if path == "/api/app/migrate":
                    moved = paths.migrate(root(), defaults={k: v for k, v in load_config().items() if k in ("gap", "lyrics")})
                    return self._send(200, {"moved": len(moved), "settings": settings_payload(root(), self.server.server_address[1])})
                if path == "/api/app/settings":
                    cfg = load_config()
                    if "root" in body and body["root"]:
                        new = tracks_root(body["root"])
                        cfg["root"] = str(new)
                        state["root"] = new
                        editors.clear()
                    if isinstance(body.get("primary_folders"), list):        # this Mac's person: their Planning Center folders
                        cfg["primary_folders"] = [str(x) for x in body["primary_folders"] if x][:20]
                    if "propresenter_library" in body:
                        v = str(body["propresenter_library"] or "").strip()
                        if v and not v.startswith("file://"):
                            v = Path(v).expanduser().as_uri() if v.startswith(("/", "~")) else v
                        cfg["propresenter_library"] = v
                    shared_cfg = paths.read_settings(root())     # these two are shared by every Mac
                    if isinstance(body.get("opening"), dict):
                        shared_cfg["opening"] = production.clean_opening(body["opening"])
                    if "gap" in body:
                        shared_cfg["gap"] = max(-8.0, min(16.0, float(body["gap"])))
                    if "same_key_gap" in body:
                        shared_cfg["same_key_gap"] = max(-8.0, min(16.0, float(body["same_key_gap"])))
                    if isinstance(body.get("colors"), dict):
                        shared_cfg["colors"] = si.clean_colors(body["colors"])
                    if isinstance(body.get("section_colors"), dict):         # ProPresenter's group colors, church-wide
                        from . import pro_build
                        shared_cfg["section_colors"] = pro_build.clean_section_colors(body["section_colors"])
                        if not shared_cfg["section_colors"]:
                            del shared_cfg["section_colors"]
                    if isinstance(body.get("bumper"), dict):
                        shared_cfg["bumper"] = clean_bumper(body["bumper"])

                    if body.get("output") in service.OUTPUTS:
                        shared_cfg["output"] = body["output"]
                    if lyric_text.valid_layout_choice(body.get("lyrics")):
                        shared_cfg["lyrics"] = body["lyrics"]
                    if "lyric_snap" in body:
                        shared_cfg["lyric_snap"] = lyric_text.clean_snap(body["lyric_snap"])
                    if isinstance(body.get("lyric_rules"), dict):
                        shared_cfg["lyric_rules"] = lyric_text.clean_rules(body["lyric_rules"])
                    if isinstance(body.get("rig"), dict):          # each tab sends its own part
                        shared_cfg["rig"] = rig.clean({**rig.load(shared_cfg), **body["rig"]})
                    if "auxes" in body:
                        shared_cfg["rig"] = rig.follow_auxes(
                            rig.load(shared_cfg), list(si.AUXES), [a for a in body["auxes"] if isinstance(a, dict)],
                            production.template_info(paths.template_als(root())).get("rig") or {})
                    if body.get("reset"):
                        for k in ("auxes", "aux_aliases", "stem_rules"):
                            shared_cfg.pop(k, None)
                    elif "auxes" in body:
                        old_aliases = dict(shared_cfg.get("aux_aliases") or {})
                        names, aliases, rules = clean_auxes_setting(
                            list(body["auxes"]), body.get("rules", [{"pattern": p, "aux": a, "check": c} for p, a, c in si.RULES]),
                            list(si.AUXES), old_aliases)
                        shared_cfg["auxes"] = names
                        shared_cfg["aux_aliases"] = aliases
                        shared_cfg["stem_rules"] = [{"pattern": p, "aux": a, "check": c} for p, a, c in rules]
                    elif "rules" in body:
                        shared_cfg["stem_rules"] = [{"pattern": p, "aux": a, "check": c}
                                                    for p, a, c in si.clean_rules(body["rules"], list(si.AUXES))]
                    if body.get("rehearsal_reset"):
                        shared_cfg.pop("rehearsal_parts", None)
                        shared_cfg.pop("rehearsal_keep_pitch", None)
                    else:
                        if "rehearsal_parts" in body:
                            shared_cfg["rehearsal_parts"] = rehearsal.clean_parts(body["rehearsal_parts"])
                        if "rehearsal_keep_pitch" in body:
                            shared_cfg["rehearsal_keep_pitch"] = rehearsal.clean_words(body["rehearsal_keep_pitch"])
                    if isinstance(body.get("midi"), dict):
                        shared_cfg["midi"] = clean_midi(body["midi"])
                    if "controllers" in body:
                        shared_cfg["controllers"] = controllers.clean(body["controllers"])
                    if "video_tracks" in body:
                        shared_cfg["video_tracks"] = clean_video_tracks(body["video_tracks"])
                    if "countdowns" in body:
                        shared_cfg["countdowns"] = clean_countdowns(body["countdowns"])
                    if "countdown_types" in body:
                        shared_cfg["countdown_types"] = clean_countdown_types(body["countdown_types"])
                    if "trigger_tracks" in body:
                        shared_cfg["trigger_tracks"] = clean_video_tracks(body["trigger_tracks"], "trigger enables")
                    if isinstance(body.get("cue_devices"), list):
                        shared_cfg["cue_devices"] = cues_mod.clean_devices(body["cue_devices"])
                    if isinstance(body.get("ltc"), dict):
                        lt = clean_video_tracks([dict(body["ltc"], name=body["ltc"].get("name") or "LTC")], "LTC")[0]
                        shared_cfg["ltc"] = {k: v for k, v in lt.items() if k in ("out", "file", "db") or
                                             k == "name" and str(body["ltc"].get("name") or "").strip()}
                    if shared_cfg != paths.read_settings(root()):
                        paths.write_settings(root(), shared_cfg)
                    if "theme" in body:                                      # this Mac's look
                        cfg["theme"] = themes.clean(body["theme"])
                    if "person" in body:
                        cfg["person"] = re.sub(r"\s+", " ", str(body["person"] or "")).strip()[:40]
                    save_config(cfg)
                    apply_shared(root(), force=True)
                    return self._send(200, settings_payload(root(), self.server.server_address[1]))
                if path == "/api/pc/logout":
                    pc.clear_oauth()
                    pc.forget_folders()
                    return self._send(200, settings_payload(root(), self.server.server_address[1]))
                if path == "/api/app/update/install":
                    rel = updater.latest_release()
                    if not updater.is_newer(rel["version"]):
                        raise ValueError("Already on the newest version.")
                    if not rel["asset_url"]:
                        raise ValueError(f"Version {rel['version']} has no download for this Mac yet.")
                    if updater.PROGRESS["stage"]:
                        raise ValueError("An update is already running.")
                    updater._progress(stage="Starting", done=0, total=rel.get("size") or 0, error=None, version=rel["version"])
                    threading.Thread(target=updater.install, args=(rel, lambda: stop_server(state)), daemon=True).start()
                    return self._send(200, {"installing": rel["version"]})
                if path == "/api/app/quit":
                    if not updater.frozen():
                        raise ValueError("Only the packaged app can be quit from here.")
                    self._send(200, {"quit": True})
                    return stop_server(state)
            except (pc.NotSignedIn, ConnectionError) as e:
                return self._send(400, {"error": str(e), "signed_out": isinstance(e, pc.NotSignedIn)})
            except (KeyError, LookupError, ValueError, TypeError, RuntimeError, OSError, updater.UpdateError) as e:
                return self._send(400, {"error": str(e)})
            self._send(404, {"error": "not found"})

    return Handler


def stop_server(state: dict) -> None:
    """Stop serving shortly (so the reply that asked for it still goes out)."""
    server = state.get("server")
    if server:
        threading.Timer(0.4, server.shutdown).start()


QUIET_POSTS = ("/api/service/state", "/api/tools/spanish/save", "/api/tools/spanish/progress",
               "/api/tools/loudness/heard", "/api/chat/sections")     # saved as you go, or asked while typing: too many to log one by one


def start_log(root: Path) -> None:
    from . import __version__
    try:
        applog.setup(paths.config_dir(root), shared.whoami()["mac"], __version__)
    except Exception:
        pass


def serve(folder=None, port: int = 8760, open_browser: bool = True) -> None:
    cfg = load_config()
    try:
        root = tracks_root(folder or cfg.get("root") or ".")
    except ValueError as e:
        raise SystemExit(f"{e}. Give the Tracks folder (the one with Library and Services in it):\n"
                         "  python3 -m bridgework app \"<Tracks folder>\"")
    if cfg.get("root") != str(root):
        cfg["root"] = str(root)
        save_config(cfg)
    state = {"root": root}
    start_log(root)
    server = ThreadingHTTPServer(("127.0.0.1", port), make_handler(state))
    state["server"] = server
    url = f"http://127.0.0.1:{server.server_address[1]}/"
    print(f"Bridgework: {url}  ({root})  Ctrl-C to stop")
    if open_browser:
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    try:                                      # a plain kill (SIGTERM) stops it the same way as Ctrl-C
        import signal
        signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(KeyboardInterrupt()))
    except (ValueError, OSError):            # not the main thread
        pass
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:                                  # Quit, Ctrl-C: let go of songs still open here
        n = shared.release_all()
        if n:
            log.info("Let go of %d song%s still open in the Song editor", n, "" if n == 1 else "s")


PAGE_FILE = Path(__file__).parent / "app_page.html"


def app_page(root: Path) -> bytes:
    """The app's page, with this Mac's theme and the church's section colours (the Song editor's) for song maps."""
    from .pro_build import section_colors
    html = PAGE_FILE.read_text(encoding="utf-8")
    for mark, name in (("__FIND_JS__", "find.js"), ("__CONTROLLERS_JS__", "controllers.js"), ("__CHAT_JS__", "chat_page.js")):
        html = html.replace(mark, PAGE_FILE.with_name(name).read_text(encoding="utf-8"), 1)
    return themes.dress(html, "app", load_config().get("theme"),
                        section_colors(paths.read_settings(root))).encode("utf-8")
