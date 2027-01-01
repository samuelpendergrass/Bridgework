"""Which Library songs each past service played, latest service first, so the Library can sort by it. Reads Planning Center only.

A folder goes by the services that belong to it in Planning Center (as auto-add decides), and All songs by every service.
A past service doesn't change, so what it played is kept on this Mac (`path()`): only new ones are read the next time.
For "most played this year" it goes back to the start of that year; for "last played", through the last MOST services.
"""
from __future__ import annotations

import datetime
import json
import os
import threading
import time
import urllib.error
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from . import past, planning_center as pc

MOST = 200                  # how many past services to go back through, when it isn't to a date
SETTLED = 7                 # days after a service before what it played is kept for good
FOR = 3.0                   # seconds one request reads for; the page asks again for the rest
PICKS_FOR = 60.0            # seconds the saved services' own choices of song are reused

_lock = threading.Lock()
_kept: Optional[Dict[str, list]] = None
_match: dict = {}           # a title -> the Library songs it is, for one listing of the Library
_picks: dict = {}


def path() -> Path:
    return Path.home() / "Library" / "Application Support" / "Bridgework" / "past-services.json"


def _load() -> Dict[str, list]:
    global _kept
    if _kept is None:
        try:
            d = json.loads(path().read_text(encoding="utf-8"))
            _kept = d["plans"] if d.get("v") == 1 and isinstance(d.get("plans"), dict) else {}
        except (OSError, ValueError, KeyError, AttributeError):
            _kept = {}
    return _kept


def _save() -> None:
    try:
        path().parent.mkdir(parents=True, exist_ok=True)
        tmp = path().with_suffix(".part")
        tmp.write_text(json.dumps({"v": 1, "plans": _load()}), encoding="utf-8")
        os.replace(tmp, path())
    except OSError:
        pass


def kinds(library: Path, rel: str, client: pc.Client) -> Tuple[List[str], str]:
    """(the service types a Library folder goes by, that folder's name). A folder that isn't in Planning Center goes by the
    one it's in; with none, by every service type, and the name is ""."""
    from . import app, library as libids
    every = [t for t in pc.service_types(client)]
    at = {app.rel_id(library, d): libids.folder_pco(d) for d in app._walk(library)[1]}
    linked = {p: f for f, p in at.items() if p}
    if rel and linked:
        parent_of = {f.id: f.parent_id for f in pc.folders(client)}
        owner = {t.id: linked.get("st:" + t.id) or next((linked[i] for i in app.folder_chain(t.folder_id, parent_of) if i in linked), None) for t in every}
        while rel:
            mine = [i for i, f in owner.items() if f and (f == rel or f.startswith(rel + "/"))]
            if mine:
                return mine, rel.rpartition("/")[2]
            rel = rel.rpartition("/")[0]
    return [t.id for t in every], ""


def _read(client: pc.Client, p: pc.Plan) -> list:
    """What a past service played, as [title, the item's own name]."""
    if p.id not in past._READ:
        try:
            past.songs_in_plan(client, p.service_type_id, p.id, p.sort_date)
        except urllib.error.HTTPError as e:
            if e.code != 404:               # one deleted meanwhile played nothing
                raise
            return []
    return [[x["title"], x["item"]] for x in past._READ[p.id]]


def _chosen(root: Path) -> Tuple[Dict[tuple, str], Dict[str, set]]:
    """The Library song each saved service uses: by (plan, title), and by title alone over all of them."""
    from . import app
    from .cli import _loose_key
    if _picks.get("root") != str(root) or time.time() - _picks["at"] > PICKS_FOR:
        here, ever = {}, {}
        for s in app.saved_services(root):
            for x in s["song_list"]:
                if x["folder"]:
                    here[s["plan_id"], _loose_key(x["title"])] = x["folder"]
                    ever.setdefault(_loose_key(x["title"]), set()).add(x["folder"])
        _picks.update(root=str(root), at=time.time(), here=here, ever=ever)
    return _picks["here"], _picks["ever"]


def songs_of(root: Path, plan_id: str, played: list) -> List[str]:
    """The Library songs (their folders) a service played. The one the saved service uses; else by title, and every version
    with that title when there are several, as nothing says which; else what another service linked that title to by hand."""
    from . import app
    from .cli import _loose_key, find_song_folders
    lib = root / "Library"
    sig = (str(lib), tuple(str(d) for d, _ in app.song_titles(lib)))
    if _match.get("sig") != sig:
        _match.clear()
        _match.update(sig=sig, titles={})
    (here, ever), titles, out = _chosen(root), _match["titles"], []
    for title, item in played:
        names = [n for n in dict.fromkeys((item, title)) if n]
        got = [here[plan_id, _loose_key(n)] for n in names if (plan_id, _loose_key(n)) in here][:1]
        for n in [] if got else (title, item):
            if n and n not in titles:
                titles[n] = [app.rel_id(lib, d) for d in find_song_folders(lib, n)]
            got = got or titles.get(n) or []
        if not got:
            got = next((list(ever[_loose_key(n)]) for n in names if len(ever.get(_loose_key(n), ())) == 1), [])
        out += got
    return list(dict.fromkeys(out))


def _plans(client: pc.Client, kind: str, until: str, since: str) -> List[pc.Plan]:
    """A service type's past plans; with `since`, all of them back to then (Planning Center gives up to 100 at a time)."""
    out = {p.id: p for p in past._before(client, kind, until)}
    size = len(out)
    while since and size >= 90 and (first := min(p.sort_date for p in out.values())) > since:
        more = [p for p in past._patient(lambda: pc.plans_before(client, kind, first)) if p.id not in out]
        size = len(more)
        out.update((p.id, p) for p in more)
    return [p for p in out.values() if p.sort_date >= since]


def services(root: Path, rel: str, since: str = "", client: Optional[pc.Client] = None) -> dict:
    """{services: [{date, songs: [folder]}], latest first, more: there are more to read, of: the folder they belong to}. Reads for
    a few seconds and gives what it has. `since`: back to this time (UTC), else the last MOST. A service with no songs in it isn't counted."""
    client = client or pc.Client()
    past.remember()
    want = float("inf") if since else MOST
    types, of = kinds(root / "Library", rel, client)
    now = datetime.datetime.now(datetime.timezone.utc)
    until, settled = f"{now:%Y-%m-%dT%H:%M:%SZ}", f"{now - datetime.timedelta(days=SETTLED):%Y-%m-%dT%H:%M:%SZ}"
    with ThreadPoolExecutor(past.AT_ONCE) as pool:
        plans = sorted((p for some in pool.map(lambda t: _plans(client, t, until, since), types) for p in some),
                       key=lambda p: p.sort_date, reverse=True)
        with _lock:
            kept = dict(_load())
        out, i, start, new = [], 0, time.time(), {}
        try:
            while i < len(plans) and len(out) < want:
                some = plans[i:i + past.AT_ONCE]
                if time.time() - start > FOR and any(p.id not in kept and p.id not in past._READ for p in some):
                    break
                i += len(some)
                for p, played in zip(some, pool.map(lambda p: kept[p.id] if p.id in kept else _read(client, p), some)):
                    if p.id not in kept and p.sort_date < settled and p.id in past._READ:
                        new[p.id] = played
                    if played and len(out) < want:
                        out.append({"date": p.sort_date, "songs": songs_of(root, p.id, played)})
        finally:
            past.keep()                     # the same reading answers "who led it last" in the chat
            if new:
                with _lock:
                    _load().update(new)
                    _save()
    return {"services": out, "more": i < len(plans) and len(out) < want, "of": of}
