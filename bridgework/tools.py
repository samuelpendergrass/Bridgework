"""The app's Tools tab: small jobs on files you pick, outside the Library. Each reads the originals and writes
a new copy beside them.

AbleSet lyrics (`lyric_regions`): name a set's ProPresenter cue track(s) with the slides' words.
ProPresenter file (`pro_from_set`): a .pro or playlist from a set's lyric regions, cues numbered again.
Spanish lyrics (`lyric_translate`): translate a set's lyric regions, proof them, write a Spanish track. The work
is kept beside the set in "<set> Spanish lines.json".
Song loudness (`match_loudness`): each song's group in a set turned so the songs are equally loud.
Sections (`guide_sections`): find a set's sections on its Guide track, check them, write its Sections track.
"""
from __future__ import annotations

import csv
import json
import subprocess
import sys
import threading
from pathlib import Path
from typing import Dict, List

from . import (als, guide_sections, layout, match_loudness, pro_build, pro_from_set, pro_playlist, rebuild, shared,
               spanish_engine)
from . import lyric_regions as lr
from . import lyric_translate as tr
from .propresenter import read_presentation

KINDS = {"set": ((".als",), "Choose the Live set"),
         "song": ((".als", ".zip"), "Choose the song: its Live set (.als), or the MultiTracks download (.zip)"),
         "source": ((".pro", ".proplaylist"), "Choose a .pro (one song) or a .proplaylist"),
         "table": ((".csv",), "Choose the checked table (.csv)")}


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


# ------------------------------------------------------------------ ProPresenter file
def _styles(root: Path):
    try:
        s1, s2 = pro_build.find_style(Path(root) / "Library")
    except FileNotFoundError as e:
        raise ValueError(str(e))
    return s1.read_bytes(), s2.read_bytes()


def _pro_reply(path: Path, plan: pro_from_set.Plan, tracks) -> dict:
    outs = pro_from_set.outputs(path, plan)
    return {"path": str(path), "track": plan.track, "tracks": [{"name": n, "regions": c} for n, c in tracks],
            "playlist": plan.playlist, "problems": plan.problems, "blocked": plan.blocked,
            "outs": [str(o) for o in outs], "exists": [o.name for o in outs if o.exists()],
            "songs": [{"name": s.name, "two_line": s.two_line, "slides": [r.text for r in s.regions]} for s in plan.songs]}


def _pro_args(body: dict):
    return {"track": body.get("track") or None, "one_song": bool(body.get("one_song")),
            "names": body.get("names") or []}


def pro_preview(body: dict) -> dict:
    p = _file(body.get("path"), "set")

    def run():
        plan = pro_from_set.plan(p, **_pro_args(body))[0]
        return _pro_reply(p, plan, pro_from_set.lyric_tracks(als.read_als(p)))

    return _reading(p, run)


def pro_write(body: dict, root: Path, library_url: str = "") -> dict:
    p = _file(body.get("path"), "set")
    s1, s2 = _styles(root)

    def run():
        plan, outs = pro_from_set.build(p, s1, s2, library_url=library_url, **_pro_args(body))
        return dict(_pro_reply(p, plan, pro_from_set.lyric_tracks(als.read_als(p))), wrote=[str(o) for o in outs])

    return _reading(p, run)


# ------------------------------------------------------------------------ Spanish
def lines_file(set_path: Path) -> Path:
    return set_path.with_name(set_path.stem + " Spanish lines.json")


def _saved(set_path: Path) -> Dict[str, dict]:
    f = lines_file(set_path)
    if not f.is_file():
        return {}
    data = shared.upgrade(f, json.loads(f.read_text(encoding="utf-8")))
    return {x["en"]: x for x in data.get("lines", []) if x.get("en")}


def _english(set_path: Path, track=None):
    xml = als.read_als(set_path)
    span = tr.find_english_track(xml, track or None)
    return xml, span, tr.regions(span.body(xml), keep_blank=True)


def _from_track(xml: str, english) -> Dict[str, str]:
    """Spanish already on a Spanish track in the set, matched to the English clips by where they start."""
    out: Dict[str, str] = {}
    for t in als.tracks(xml):
        if t.kind == "MidiTrack" and tr.is_spanish(t.name):
            at = {round(r.start, 4): r.text for r in tr.regions(t.body(xml))}
            for r in english:
                es = at.get(round(r.start, 4))
                if r.text and es and len(tr.parts(es)) == len(tr.parts(r.text)):
                    for a, b in zip(tr.parts(r.text), tr.parts(es)):
                        out.setdefault(a, b)
    return out


def spanish_read(body: dict) -> dict:
    p = _file(body.get("path"), "set")

    def run():
        xml, span, every = _english(p, body.get("track"))
        rs = [r for r in every if r.text.strip()]
        saved, there = _saved(p), _from_track(xml, rs)
        lines = []
        for x in tr.worksheet(span.name, rs, {})["lines"]:
            old = saved.get(x["en"], {})
            es = old.get("es") or there.get(x["en"], "")
            lines.append({"en": x["en"], "es": es, "times": x["times"],
                          "state": (old.get("state") or "checked") if es else ""})
        out = p.with_name(p.stem + " + Español lyrics.als")
        return {"path": str(p), "track": span.name, "lines": lines, "out": str(out), "exists": out.exists(),
                "saved": str(lines_file(p)), "model": spanish_engine.engine_ready(), "downloaded": spanish_engine.model_ready()}

    return _reading(p, run)


def spanish_save(body: dict) -> dict:
    """Keep the lines as they are on screen. Lines saved before that this set no longer has are kept too."""
    p = _file(body.get("path"), "set")
    kept = _saved(p)
    for x in body.get("lines") or []:
        en, es = str(x.get("en") or ""), str(x.get("es") or "").replace("\n", " ").strip()
        if en:
            kept[en] = {"en": en, "es": es, "times": x.get("times", 1),
                        "state": x.get("state") if es and x.get("state") in ("machine", "checked") else ""}
    shared.write_json(lines_file(p), {"lines": list(kept.values())}, ensure_ascii=False)
    return {"saved": str(lines_file(p))}


def spanish_write(body: dict) -> dict:
    p = _file(body.get("path"), "set")
    spanish_save(body)

    def run():
        xml, span, every = _english(p, body.get("track"))
        spanish = {k: v["es"] for k, v in _saved(p).items() if v.get("es")}
        new, missing, clips = tr.build_track(xml, span, every, spanish)
        out = p.with_name(p.stem + " + Español lyrics.als")
        als.write_als(out, new)
        return {"wrote": str(out), "clips": clips, "missing": len(missing)}

    return _reading(p, run)


def spanish_table(body: dict) -> dict:
    """A table beside the set for someone to check in Numbers, Excel or Sheets."""
    p = _file(body.get("path"), "set")
    spanish_save(body)

    def run():
        _, _, every = _english(p, body.get("track"))
        out = p.with_name(p.stem + " Español check.csv")
        tr.write_table(out, [r for r in every if r.text.strip()],
                       {k: v["es"] for k, v in _saved(p).items() if v.get("es")})
        return {"wrote": str(out)}

    return _reading(p, run)


def spanish_import(body: dict) -> dict:
    """The checked table read back: its English and Spanish columns."""
    table = _file(body.get("table"), "table")

    def run():
        with open(table, encoding="utf-8-sig", newline="") as f:
            rows = list(csv.DictReader(f))
        col = next((k for k in (rows[0] if rows else {}) if (k or "").strip().lower() in ("español", "espanol", "spanish")), None)
        if not rows or "English" not in rows[0] or col is None:
            raise ValueError(f"{table.name} needs columns headed English and Español.")
        return {"spanish": {r["English"]: (r[col] or "").strip() for r in rows if r["English"]}}

    return _reading(table, run)


# ------------------------------------------------------------------ sections from the Guide
_SAID: Dict[str, tuple] = {}          # what the sections on screen can play: id -> (recording, seconds in)


def sections_read(body: dict, root: Path) -> dict:
    """The set's Guide tracks, and the sections found on the ones picked (`tracks`: ids; none: the best ones)."""
    p = _file(body.get("path"), "set")
    lead = body.get("lead") if body.get("lead") in (0, 1, 2) else 1
    how = body.get("how") if body.get("how") in ("names", "listen") else "auto"

    def run():
        s = guide_sections.read(p)
        if not s.tracks:
            raise ValueError(f"{p.name} has no audio tracks with clips.")
        named = s.guides()
        best = guide_sections.best(named)
        ids = {t.id for t in s.tracks}
        picked = [str(x) for x in body["tracks"] if str(x) in ids] if isinstance(body.get("tracks"), list) else best
        using = [t for t in s.tracks if t.id in picked]
        listens = bool(using) and how != "names" and (how == "listen" or any(t.named < 2 for t in using))
        lib = guide_sections.cues(layout.config_dir(root)) if using and how != "names" else []
        marks, problems = guide_sections.find(s, picked, lib, lead, how)
        if listens and not lib:
            problems.append("There are no Guide cues in Config/Guide to recognize the names with, so name what was heard yourself.")
        _SAID.clear()
        rows = []
        for k, m in enumerate(marks):
            key = f"{p.stat().st_mtime_ns}-{k}"
            if m.path and m.path.suffix.lower() in (".wav", ".aif", ".aiff"):
                _SAID[key] = (m.path, m.second)
            rows.append({"time": m.time, "name": m.name, "on": m.on, "how": m.how, "like": m.like, "track": m.track,
                         "sound": key if key in _SAID else ""})
        out = guide_sections.default_out(p)
        xml = als.read_als(p)
        under = [t for _, _, t in guide_sections.homes(xml, picked) if t]
        starts = {t.start for t in under}
        other = [t for t in als.tracks(xml) if guide_sections._is_sections(t) and t.start not in starts
                 and guide_sections._clips_there(t.body(xml))]
        return {"path": str(p), "picked": picked, "rows": rows, "problems": problems, "bars": s.bars.rows, "lead": lead, "how": how,
                "can": {"names": any(t.named for t in using)},
                "tracks": [{"id": t.id, "name": t.name, "group": t.group, "on": t.on, "clips": len(t.clips), "named": t.named,
                            "guide": t in named, "from": t.clips[0].time, "to": t.clips[-1].end} for t in s.tracks],
                "there": sum(len(guide_sections._clips_there(t.body(xml))) for t in under), "elsewhere": len(other),
                "out": str(out), "exists": out.exists()}

    return _reading(p, run)


def sections_sound(key: str) -> bytes:
    """What the Guide says for one of the sections on screen, as a WAV."""
    if key not in _SAID:
        raise ValueError("Choose the set again to hear that.")
    path, second = _SAID[key]
    return rebuild.Recording(path).stretch(max(0.0, second - 0.05), second + 2.5)


def sections_write(body: dict, root: Path) -> dict:
    p = _file(body.get("path"), "set")

    def run():
        out, n = guide_sections.write(p, body.get("rows") or [], [str(x) for x in body.get("tracks") or []], layout.template_als(root))
        return {"wrote": str(out), "sections": n}

    return _reading(p, run)


JOB: dict = {"running": False}
_JOB_LOCK = threading.Lock()


def translate_start(body: dict, make=tr.MlxTranslator) -> dict:
    """Translate the lines that have no Spanish, in the background; `translate_progress` says how far."""
    lines = [str(x) for x in body.get("lines") or [] if str(x).strip()]
    known = {str(k): str(v) for k, v in (body.get("known") or {}).items() if str(v).strip()}
    with _JOB_LOCK:
        if JOB.get("running"):
            raise ValueError("A translation is already running.")
        JOB.clear()
        JOB.update(running=True, done=0, total=len(lines), spanish={}, error="", id=str(body.get("path") or ""))

    def run():
        model = None
        try:
            model = make(glossary=str(body.get("glossary") or ""))

            if body.get("direction") == "en":         # Spanish lines into English, to check a published version matches
                for i, text in enumerate(lines):
                    JOB["done"] = i
                    JOB["spanish"][text] = model.back(text)
            else:
                def one(text, context=()):
                    es = model(text, context)
                    JOB["spanish"][text] = tr.restore_case(text, es.strip()) if es.strip() else ""
                    return es

                tr.translate_lines(lines, one, known, lambda i, n: JOB.update(done=i))
            JOB["done"] = len(lines)
        except Exception as e:                      # no model, no memory, no network for the download
            JOB["error"] = str(e)
        finally:
            if hasattr(model, "close"):
                model.close()                       # frees the model's memory
            JOB["running"] = False

    threading.Thread(target=run, daemon=True).start()
    return {"started": True}


def translate_progress(body: dict) -> dict:
    return dict(JOB, spanish=dict(JOB.get("spanish") or {}))


# ------------------------------------------------------------------- song loudness
def _loud(body: dict, fn):
    if body.get("build"):               # a service being built: its set isn't written yet
        live = match_loudness.WAITING.get(str(body["build"]))
        if live is None:
            raise ValueError("That build is no longer waiting. Build the Live set again.")
        return fn(live.path, live)
    p = _file(body.get("path"), "set")
    return _reading(p, lambda: fn(p, match_loudness.load(p)))


def loud_read(body: dict) -> dict:
    def run(p, live):
        out = match_loudness.default_out(p)
        return {"path": str(p), "out": str(out), "exists": out.exists(), "missing": live.missing,
                "files": [match_loudness.about(f) for f in live.files],
                "songs": [{"id": s.id, "name": s.name, "notes": s.notes, "files": match_loudness.files(live, s),
                           "tracks": [t.name for t, _, _ in s.counted], "by_group": s.by_group,
                           "on": bool(match_loudness.files(live, s)) and not match_loudness.NOT_A_SONG.search(s.name)}
                          for s in live.songs]}
    return _loud(body, run)


def loud_audio(q: dict) -> bytes:
    """Some of the samples of a file the set plays, for the page to measure."""
    return _loud(q, lambda p, live: match_loudness.audio(live, int(q.get("file", -1)), int(q.get("from") or 0), int(q.get("to") or 0)))


def loud_heard(body: dict) -> dict:
    _loud(body, lambda p, live: match_loudness.heard(live, int(body.get("file", -1)), body.get("power") or [], body.get("peak") or []))
    return {"kept": True}


def _loud_plan(live, body: dict) -> dict:
    return match_loudness.plan(live, [str(x) for x in body.get("songs") or []], body.get("to") or None)


def loud_plan(body: dict) -> dict:
    return _loud(body, lambda p, live: _loud_plan(live, body))


def loud_write(body: dict) -> dict:
    def run(p, live):
        moves = {s["id"]: s["db"] for s in _loud_plan(live, body)["songs"]}
        if not any(moves.values()):
            raise ValueError("These songs already match, so there's nothing to write.")
        out = match_loudness.default_out(p)
        als.write_als(out, match_loudness.change(live, als.read_als(p), moves))
        return {"wrote": str(out)}
    return _loud(body, run)


_WRITTEN: set = set()          # files the tools wrote since the app started: the only ones Show in Finder opens


def remember(result: dict) -> dict:
    wrote = result.get("wrote") if isinstance(result, dict) else None
    for w in [wrote] if isinstance(wrote, str) else wrote or []:
        _WRITTEN.add(str(w))
    return result


def written(path: str) -> Path:
    if path not in _WRITTEN or not Path(path).exists():
        raise ValueError("Bridgework didn't write that file, or it has moved.")
    return Path(path)


POSTS = {"/api/tools/pro/preview": pro_preview,
         "/api/tools/spanish/read": spanish_read, "/api/tools/spanish/save": spanish_save,
         "/api/tools/spanish/write": spanish_write, "/api/tools/spanish/table": spanish_table,
         "/api/tools/spanish/import": spanish_import, "/api/tools/spanish/translate": translate_start,
         "/api/tools/spanish/progress": translate_progress,
         "/api/tools/loudness/read": loud_read, "/api/tools/loudness/heard": loud_heard,
         "/api/tools/loudness/plan": loud_plan, "/api/tools/loudness/write": loud_write,
         "/api/tools/pick": lambda b: pick_file(b.get("kind")),
         "/api/tools/lyrics/set": read_set, "/api/tools/lyrics/source": read_source,
         "/api/tools/lyrics/preview": preview, "/api/tools/lyrics/write": write}
