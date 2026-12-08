"""The app's Tools tab: small jobs on files you pick, outside the Library. Each reads the originals and writes
a new copy beside them.

AbleSet lyrics (`lyric_regions`): name a set's ProPresenter cue track(s) with the slides' words.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import List

from . import lyric_regions as lr
from . import pro_playlist
from .propresenter import read_presentation

KINDS = {"set": ((".als",), "Choose the Live set"),
         "source": ((".pro", ".proplaylist"), "Choose a .pro (one song) or a .proplaylist")}


def pick_file(kind: str) -> dict:
    """The Mac's own file window (the browser can't give a file's path). Elsewhere the path is typed."""
    _, prompt = KINDS[kind]
    if sys.platform != "darwin":
        return {"unsupported": True}
    script = f'activate\nPOSIX path of (choose file with prompt "{prompt}")'
    r = subprocess.run(["osascript", "-e", script], capture_output=True, text=True)
    return {"path": r.stdout.rstrip("\n")} if r.returncode == 0 else {"cancelled": True}


def _file(path, kind: str) -> Path:
    suffixes, _ = KINDS[kind]
    text = str(path or "").strip().strip("'\"")          # a path dragged into Terminal comes quoted
    if not text:
        raise ValueError("Choose a file first.")
    p = Path(text).expanduser()
    if p.suffix.lower() not in suffixes:
        raise ValueError(f"{p.name} isn't a {' or '.join(suffixes)} file.")
    if not p.is_file():
        raise ValueError(f"There's no file at {p}.")
    return p


def _reading(path: Path, fn):
    """A file that isn't what its name says fails in many ways; say which file."""
    try:
        return fn()
    except (KeyError, ValueError) as e:
        raise ValueError(str(e.args[0] if e.args else e))
    except Exception as e:
        raise ValueError(f"Couldn't read {path.name}: {e}")


def read_set(body: dict) -> dict:
    p = _file(body.get("path"), "set")
    return dict(_reading(p, lambda: lr.scan(p)), path=str(p))


def read_source(body: dict) -> dict:
    p = _file(body.get("path"), "source")

    def read():
        if p.suffix.lower() == ".pro":
            pres = read_presentation(p)
            return {"kind": "pro", "arrangements": [
                {"name": a.name, "slides": len(pres.slides_by_uuid(a.uuid)),
                 "selected": a.uuid == pres.selected_arrangement, "two_line": lr.is_two_line(a.name)}
                for a in pres.arrangements]}
        entries, problems = lr.entries(p)
        names = [i.name for i in pro_playlist.items(p)]
        return {"kind": "playlist", "problems": problems, "items": [
            {"number": n, "name": name, "arrangement": e.arrangement, "slides": len(e.slides),
             "usable": e.presentation is not None}
            for n, (name, e) in enumerate(zip(names, entries), 1)]}

    return dict(_reading(p, read), path=str(p), name=p.name)


def _results(body: dict, write: bool) -> List[lr.Result]:
    als_path = _file(body.get("set"), "set")
    source = _file(body.get("source"), "source")
    lines = body.get("lines") if body.get("lines") in ("auto", "1", "2") else "auto"

    def number(key, kind=float):
        v = body.get(key)
        return None if v in (None, "") else kind(v)

    def run():
        if body.get("scope") == "set":
            if source.suffix.lower() != ".proplaylist":
                raise ValueError("A whole set needs its .proplaylist. For one .pro, pick One song.")
            track = (body.get("tracks") or [{}])[0].get("track")
            return [lr.convert(als_path, source, track=track, lines=lines, write=write)]
        jobs = []
        for t in body.get("tracks") or []:
            if source.suffix.lower() == ".pro":
                entry = lr.pro_entry(source, t.get("arrangement") or None, lines)
            else:
                if number("item", int) is None:
                    raise ValueError("Pick which playlist item is the song.")
                entry = lr.item_entry(source, number("item", int), lines)
            jobs.append(lr.Job(entry, t.get("track")))
        return lr.convert_song(als_path, jobs, song=number("song", int), start=number("start"),
                               end=number("end"), write=write)

    return _reading(als_path, run)


def _reply(body: dict, results: List[lr.Result]) -> dict:
    out = lr.default_out(_file(body.get("set"), "set"))
    return {"out": str(out), "exists": out.exists(), "tracks": [
        {"track": r.track, "new_name": r.new_name, "cues": r.cues, "slides": r.slides, "named": r.named,
         "problems": r.problems,
         "rows": [{"beat": x.start, "slide": int(float(x.velocity)), "text": x.name, "mine": bool(x.label)}
                  for x in r.regions if x.note == lr.SLIDE]}
        for r in results]}


def preview(body: dict) -> dict:
    return _reply(body, _results(body, write=False))


def write(body: dict) -> dict:
    results = _results(body, write=True)
    return dict(_reply(body, results), wrote=str(results[0].out))


POSTS = {"/api/tools/pick": lambda b: pick_file(b.get("kind")),
         "/api/tools/lyrics/set": read_set, "/api/tools/lyrics/source": read_source,
         "/api/tools/lyrics/preview": preview, "/api/tools/lyrics/write": write}
