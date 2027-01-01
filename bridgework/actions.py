"""What an AI can ask Bridgework to do: a short list of actions that each do one thing, called by name with plain
values (POST /api/actions/<name>). The add-on for the Claude desktop app (connect/claude) passes Claude's calls on to
them; a prompt inside Bridgework would use the same ones.

Two only look (read_service, read_song), one works something out without saving it (try_arrangement), two change one
thing and leave everything beside it alone (add_arrangement, use_arrangement), and undo takes the last change back.
None of them deletes anything, sends out lyrics or writes to Planning Center.
"""
from __future__ import annotations

import datetime
import json
import os
import re
import threading
import time
import uuid
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from . import arrange, made, rehearsal, scan, shared, weekend
from . import layout as paths
from . import song_import as si

_MUTEX = threading.Lock()          # one change at a time
KEEP_UNDO = 20
LIGHT, OUT = 0.5, 0.15             # a part this far under its own loudest section is "light", or "out"

# what the AI is told about Bridgework before anything else (the add-on passes it on)
INSTRUCTIONS = (
    "Bridgework builds Ableton Live sets for church services. Work from what read_service and read_song say, never from "
    "what you know of a song: recordings differ. People talk in shorthand (\"ch2\" is the second chorus, a \"down\" chorus "
    "is a quiet one, a \"tag\" is a short piece of a song played after another). Before arranging, see how the song already "
    "goes: what they describe is often just the song from some point on, and then nothing needs to be moved or repeated. "
    "Use try_arrangement, then say in a sentence what you'd save and where it would be used, and wait for a yes before "
    "add_arrangement or use_arrangement. If something could mean two different sections, ask. "
    "Say song sections by name, not by number. "
    "Unless they name another service, they mean the next one coming up. Always say which service you're using, by its name "
    "and day, before anything is saved in it, and when they name a different one (\"next week\", \"youth\", a date), read that one.")


# ---- finding things ---------------------------------------------------------------------------

def _library(root: Path) -> Path:
    return Path(root) / "Library"


def _song_folder(root: Path, which: str) -> Path:
    """A song by its Library folder (as read_service gives it) or its title."""
    from . import app
    from .cli import find_song_folders
    lib, which = _library(root).resolve(), str(which or "").strip()
    if not which:
        raise ValueError("Say which song.")
    f = (lib / which).resolve()
    if lib in f.parents and f.is_dir() and si.is_song(f):
        return f
    hits = find_song_folders(lib, which)
    if not hits:
        raise ValueError(f"{which!r} isn't in the Library.")
    if len(hits) > 1:
        raise ValueError(f"There are {len(hits)} versions of {which!r}. Ask which one, then use its folder: "
                         + "; ".join(app.rel_id(lib, h.resolve()) for h in hits))
    return hits[0].resolve()


def _read(folder: Path) -> si.Song:
    if scan.classify(folder).kind == "projects":
        raise ValueError("This song is made of Live projects, which play as they were cut. It can't be arranged from here.")
    return si.read_multitracks(folder)


def _sections(song: si.Song) -> List[Tuple[int, str, float, float]]:
    """(its place in si.source_sections, name, start, end) of every section but the count-in. An action's section
    number is the place in this list, from 1."""
    return [(i, n, a, b) for i, (n, a, b) in enumerate(si.source_sections(song)) if not si.is_count_in(n)]


def _days(svc: dict) -> List[str]:
    return svc.get("days") or [svc["date"] or "0000-00-00"]


def _when(svc: dict) -> str:
    """The day or days in words: "Sunday, December 27", "Saturday, December 26 and Sunday, December 27"."""
    out = []
    for iso in _days(svc):
        try:
            d = datetime.date.fromisoformat(iso)
            out.append(f"{d:%A}, {d:%B} {d.day}" + (f", {d.year}" if d.year != datetime.date.today().year else ""))
        except ValueError:
            pass
    return " and ".join(out) or "no date"


def _say(svc: dict) -> str:
    """A service as a person would name it."""
    title = svc["title"] if svc["title"] and svc["title"] != svc["service_type"] else ""
    return " · ".join(x for x in (svc["service_type"], title) if x) + f" ({_when(svc)})"


def _soon(found: List[dict]) -> List[dict]:
    """The services still to come, the next one first. One that runs Saturday and Sunday is still to come on Sunday."""
    today = time.strftime("%Y-%m-%d")
    return sorted((s for s in found if max(_days(s)) >= today), key=lambda s: max(min(_days(s)), today))


def _service(root: Path, which: str = "", exact: bool = False) -> dict:
    """The next service coming up, or the one asked for: by its folder, a date, or words of its name ("youth"), which
    mean the next one of those, else the latest past one. `exact`: only by its folder."""
    from . import app
    found, which = app.saved_services(root), str(which or "").strip()
    hit = next((s for s in found if s["folder"] == which), None)
    if hit:
        return hit
    if exact:
        raise ValueError(f"No saved service {which!r}. Use the folder read_service gives.")
    if re.fullmatch(r"\d{4}-\d\d-\d\d", which):
        same = [s for s in found if which in _days(s)]
    else:
        if which:
            words = which.casefold().split()
            found = [s for s in found if all(w in f"{s['folder']} {s['service_type']} {s['title']} {_when(s)}".casefold() for w in words)]
        soon = _soon(found)
        past = sorted((s for s in found if s not in soon), key=lambda s: max(_days(s)), reverse=True) if which else []
        first = (soon or past)[:1]
        today = time.strftime("%Y-%m-%d")
        start = lambda s: max(min(_days(s)), today) if soon else max(_days(s))
        same = [s for s in soon or past if start(s) == start(first[0])] if first else []
    if len(same) > 1:
        raise ValueError(f"{len(same)} services fit. Ask which one, then use its folder: "
                         + "; ".join(f"{_say(s)} = {s['folder']}" for s in same))
    if same:
        return same[0]
    others = "; ".join(f"{_say(s)} = {s['folder']}" for s in _soon(app.saved_services(root))[:8])
    raise ValueError((f"Bridgework has no saved service for {which!r}." if which else "No service is coming up in Bridgework.")
                     + " A plan has to be in its service list first: Add from Planning Center, at the top of the sidebar."
                     + (f" Coming up: {others}." if others else ""))


# ---- how loud each section is -----------------------------------------------------------------

def _levels(song: si.Song) -> Tuple[Optional[List[dict]], str]:
    """For each section: how full it sounds (percent of the fullest one) and which of the band's parts are light or out
    in it, from the stems' waveforms. (None, why) when that can't be told."""
    from . import app, editor
    folder = Path(song.folder)
    if made.is_made(folder):
        return None, "This song has no tracks, so there's no telling which sections are quiet."
    if made.tempo_changes(folder):
        return None, "The song's tempo changes, so which sections are quiet wasn't worked out."
    tags, secs = si.load_settings(folder).get("rehearsal"), _sections(song)
    beat = 60 / song.bpm
    rows: List[Tuple[str, List[float]]] = []
    for st in song.stems:
        if re.search(r"click|guide", st.name, re.I):
            continue
        f = Path(os.path.normpath(folder / "MultiTracks" / st.file))
        try:
            if app.is_online_only(f.stat()):       # reading it would download it
                return None, "Some of the song's tracks are only in Google Drive, so which sections are quiet wasn't worked out."
        except OSError:
            continue
        p, length = editor.peaks(f, song_folder=folder), editor.peaks_seconds(f)
        if not p or not length:
            continue
        step, mean = length / len(p), []
        for _, _, a, b in secs:
            part = p[int(a * beat / step):max(int(a * beat / step) + 1, int(b * beat / step))]
            mean.append(sum(part) / len(part) if part else 0.0)
        rows.append((rehearsal.stem_part(st.name, tags), mean))
    total = [sum(m[i] for _, m in rows) for i in range(len(secs))]
    if not rows or max(total, default=0) <= 0:
        return None, "The song's tracks couldn't be read, so which sections are quiet wasn't worked out."
    parts: Dict[str, List[float]] = {}
    for name, m in rows:
        if name:
            have = parts.setdefault(name, [0.0] * len(secs))
            parts[name] = [x + y for x, y in zip(have, m)]
    out = []
    for i in range(len(secs)):
        rel = {n: m[i] / max(m) for n, m in parts.items() if max(m) > 0}
        out.append({"fullness": round(100 * total[i] / max(total)), "out": [n for n, x in rel.items() if x < OUT],
                    "light": [n for n, x in rel.items() if OUT <= x < LIGHT]})
    return out, ""


# ---- the actions ------------------------------------------------------------------------------

def read_service(root: Path, service: str = "") -> dict:
    from . import app
    svc = _service(root, service)
    P = app.plan_payload(root, svc["service_type_id"], svc["plan_id"])
    joins = (P.get("preview") or {}).get("joins") or {}
    trans = P["state"].get("transitions") or {}
    items, before, header = [], None, False
    for r in P["items"]:
        if r["kind"] == "header":
            header = True
            continue
        row = {"item": str(r["id"]), "title": r["title"], "type": r["type"]}
        if r["song"]:
            row.update(song=r.get("folder") or "", arrangement=r["arrangement"] or "(the whole song)", key=r["key"] or r.get("library_key") or "",
                       tempo=r.get("bpm_override") or r.get("library_bpm"))
            if r.get("error"):
                row["problem"] = r["error"]
            if before is not None:
                row["comes_after"] = before["title"]
                if before["song"]:
                    row["how"] = _join(joins.get(f"{before['id']}|{r['id']}"), header,
                                       bool((trans.get(f"{before['id']}|{r['id']}") or {}).get("stop")))
        items.append(row)
        before, header = r, False
    now = datetime.date.today()
    others = [{"service": s["folder"], "called": _say(s)} for s in _soon(app.saved_services(root)) if s["folder"] != svc["folder"]]
    return {"service": svc["folder"], "called": _say(svc), "today": f"{now:%A}, {now.isoformat()}",
            "picked": "the one asked for" if service else "the next one coming up, since none was named", "items": items,
            "also_coming_up": others[:8],
            "note": "To put a song in the plan or move it, it has to be done in Planning Center (or in Bridgework, for a "
                    "service made there). No action here does it."}


def _join(join: Optional[dict], header: bool, stop: bool) -> str:
    if header:
        return "playback pauses before it (a header comes between them in the plan)"
    if stop:
        return "playback pauses before it"
    if not join:
        return "straight after"
    gap = join["gap"]
    return (f"straight after, its count-in {abs(gap):.1f} seconds " + ("before the end of the song before" if gap < 0
            else "after the song before ends"))


def read_song(root: Path, song: str) -> dict:
    from . import app
    folder = _song_folder(root, song)
    s = _read(folder)
    levels, why = _levels(s)
    rows = []
    for n, (_, name, a, b) in enumerate(_sections(s), 1):
        row = {"section": n, "name": name, "bars": round((b - a) / s.numerator, 2)}
        if levels:
            x = levels[n - 1]
            row["fullness"] = x["fullness"]
            row.update({k: x[k] for k in ("out", "light") if x[k]})
        rows.append(row)
    return {"song": app.rel_id(_library(root).resolve(), folder), "title": s.title, "key": s.key, "tempo": s.bpm,
            "sections": rows,
            "about": "The sections in the order the recording plays them. " + (
                "fullness is how loud the band is there, 100 in the fullest section; out and light are parts that drop out or come down."
                if levels else why),
            "arrangements": [{"name": a["name"], "sections": [arrange.item_parts(x)[0] for x in a["sequence"]]}
                             for a in app.saved_arrangements(folder)]}


def _numbers(s: si.Song, sections) -> List[int]:
    have = _sections(s)
    if not isinstance(sections, list) or not sections or len(sections) > 200:
        raise ValueError("Give the section numbers to play, in order, as read_song has them.")
    for n in sections:
        if not isinstance(n, int) or isinstance(n, bool) or not 1 <= n <= len(have):
            raise ValueError(f"The song has no section {n!r}: they go from 1 to {len(have)}.")
    return sections


def _sequence(s: si.Song, sections: List[int]) -> list:
    """The arrangement as the Arrangements tab saves it: plain names where they mean these very sections, else each with
    its audio picked, so the second of two choruses with one name can't turn into the first."""
    have = _sections(s)
    names = [have[n - 1][1] for n in sections]
    want = [have[n - 1][2] for n in sections]
    try:
        got = [p.src_start for p in arrange.place(s, names)[0] if not si.is_count_in(p.name)]
    except ValueError:
        got = []
    if len(got) == len(want) and all(abs(a - b) < 1e-6 for a, b in zip(got, want)):
        return names
    return [{"name": n, "audio": have[k - 1][0]} for n, k in zip(names, sections)]


def _describe(s: si.Song, sections: List[int]) -> dict:
    have, seq = _sections(s), _sequence(s, sections)
    names = [have[n - 1][1] for n in sections]
    straight = all(b == a + 1 for a, b in zip(sections, sections[1:]))
    if straight and sections[-1] == len(have):
        what = "This is the whole song as recorded." if sections[0] == 1 else \
            f"This is the song as recorded, from {names[0]} to its own ending. Nothing is moved or repeated."
    elif straight:
        what = f"This is one unbroken stretch of the song, from {names[0]} through {names[-1]}. It stops before the song's own ending."
    else:
        jumps = [f"{names[i]} to {names[i + 1]}" for i in range(len(sections) - 1) if sections[i + 1] != sections[i] + 1]
        what = "The recording is cut where it jumps: " + "; ".join(jumps) + "." + (
            "" if sections[-1] == len(have) else " It doesn't end with the song's own ending.")
    beats = sum(have[n - 1][3] - have[n - 1][2] for n in sections)
    return {"what": what, "plays": names, "seconds": round(beats * 60 / s.bpm), "sequence": seq}


def try_arrangement(root: Path, song: str, sections: list) -> dict:
    from . import app
    folder = _song_folder(root, song)
    s = _read(folder)
    d = _describe(s, _numbers(s, sections))
    same = next((a["name"] for a in app.saved_arrangements(folder) if a["sequence"] == d["sequence"]), None)
    out = {k: d[k] for k in ("what", "plays", "seconds")}
    if same:
        out["already_saved_as"] = same
    out["saved"] = False
    return out


def add_arrangement(root: Path, song: str, name: str, sections: list, session: str = "", sequence: Optional[list] = None) -> dict:
    """`sequence`: exactly what to save, when it was made from an arrangement whose own fades and cues are kept (chat.py)."""
    from . import editor
    folder = _song_folder(root, song)
    s = _read(folder)
    d = _describe(s, _numbers(s, sections))
    with _MUTEX, _editing(folder, session):
        cur = si.load_settings(folder)
        have = [a for a in cur.get("arrangements") or [] if isinstance(a, dict)]
        new = editor.clean_arrangements([{"name": name, "sequence": sequence or d["sequence"]}], folder.name)[0]
        if new["name"].lower() in {str(a.get("name") or "").lower() for a in have}:
            raise ValueError(f"The song already has an arrangement called {new['name']!r}. Pick another name.")
        cur["arrangements"] = have + [new]
        si.save_settings(folder, cur)
        _remember(root, {"did": "add_arrangement", "song": str(folder), "title": s.title, "arrangement": new})
    try:                                    # a Guide cue the song's own Guide doesn't have, as the Arrangements tab adds it
        made.ensure_cue_guide(s, paths.config_dir(root), [a.get("sequence") for a in cur["arrangements"]])
    except (OSError, ValueError):
        pass
    return {"done": f"Saved {new['name']!r} with {s.title}. Its other arrangements are as they were.",
            "arrangement": new["name"], **{k: d[k] for k in ("what", "plays", "seconds")},
            "see_it": "Song editor > Arrangements, where it can be played."}


KEEP_VOCALS = re.compile(r"\b(keep|with|leave|include|play) (all )?(the |their |its )?(vocals?|vocal tracks?|singers|bgvs?)\b(?! (off|out|muted))|\bvocals? (stays?|kept|left)? ?on\b"
                         r"|\b(don['’]?t|do not|without) (mute|muting|drop|dropping|lose|losing|remove|removing) (the )?(vocals?|bgvs?)\b", re.I)


def other_words(s: si.Song, item: dict, like: str, text: str) -> str:
    """The vocal tracks of a block that plays another section's audio: they'd sing that section's words, so they're off there
    unless the message says to keep them. Changes `item` and gives what to say about it ("" when the song has none)."""
    item.pop("vocals", None)
    keep = bool(KEEP_VOCALS.search(text or ""))
    if not keep:
        item["vocals"] = False
    if not any(si.is_vocal(t) for t in mix_tracks(s)):
        return ""
    return f"The vocal tracks stay on there, and sing {like}’s words." if keep else f"The vocal tracks are off there, as they’d sing {like}’s words."


def update_arrangement(root: Path, song: str, name: str, was: list, sequence: list, session: str = "") -> None:
    """Change one of a song's arrangements where it is: for the chat (chat.py), not in the add-on's list. `was`: what it
    played when the change was worked out."""
    from . import editor
    folder = _song_folder(root, song)
    with _MUTEX, _editing(folder, session):
        cur = si.load_settings(folder)
        have = [a for a in cur.get("arrangements") or [] if isinstance(a, dict)]
        at = next((i for i, a in enumerate(have) if a.get("name") == name), None)
        if at is None or list(have[at].get("sequence") or []) != was or have[at].get("locked"):
            raise ValueError(f"{name!r} was changed in Bridgework since. Ask for it again.")
        old = have[at]
        new = dict(old, sequence=editor.clean_arrangements([{"name": name, "sequence": sequence}])[0]["sequence"])
        cur["arrangements"] = have[:at] + [new] + have[at + 1:]
        si.save_settings(folder, cur)
        s = _read(folder)
        _remember(root, {"did": "update_arrangement", "song": str(folder), "title": s.title, "was": old, "arrangement": new})
    try:
        made.ensure_cue_guide(s, paths.config_dir(root), [a.get("sequence") for a in cur["arrangements"]])
    except (OSError, ValueError):
        pass


def use_arrangement(root: Path, service: str, item: str, arrangement: str, stop_before: Optional[bool] = None) -> dict:
    from . import app
    svc = _service(root, service, exact=True)
    P = app.plan_payload(root, svc["service_type_id"], svc["plan_id"])
    rows = [r for r in P["items"] if r["kind"] != "header"]
    at = next((i for i, r in enumerate(rows) if str(r["id"]) == str(item)), None)
    if at is None or not rows[at]["song"]:
        raise ValueError(f"The service has no song item {item!r}. read_service lists them.")
    row = rows[at]
    if not row.get("folder"):
        raise ValueError(row.get("error") or f"{row['title']!r} isn't linked to a song in the Library.")
    saved = app.saved_arrangements(_library(root) / row["folder"])
    arr = next((a for a in saved if a["name"].lower() == str(arrangement).strip().lower()), None)
    if arr is None:
        raise ValueError(f"{row['title']} has no arrangement called {arrangement!r}. It has: "
                         + (", ".join(a["name"] for a in saved) or "none of its own") + ".")
    key = None
    if stop_before is not None:
        if at == 0 or not rows[at - 1]["song"]:
            raise ValueError("No song comes right before it, so there's no pause to set.")
        key = f"{rows[at - 1]['id']}|{row['id']}"
    with _MUTEX:
        state = P["state"]
        pick = {"name": arr["name"], "sequence": arr["sequence"], "library": True}
        undo = {"did": "use_arrangement", "service": P["folder"], "item": str(row["id"]), "title": row["title"],
                "was": ((state.get("songs") or {}).get(str(row["id"])) or {}).get("arrangement"), "now": pick}
        mine = state.setdefault("songs", {}).setdefault(str(row["id"]), {})
        if weekend.is_version(mine.get("arrangement")):          # changed for this service: set aside, as a click there does
            mine["kept"] = mine["arrangement"]
        mine["arrangement"] = pick
        if key:
            undo.update(join=key, stop_was=bool((state.setdefault("transitions", {}).get(key) or {}).get("stop")), stop_now=bool(stop_before))
            _set_stop(state, key, bool(stop_before))
        _save_service(root, P["folder"], state, P["state_rev"])
        _remember(root, undo)
    now = next(r for r in read_service(root, svc["folder"])["items"] if r["item"] == str(row["id"]))
    return {"done": f"{row['title']} plays {arr['name']!r} in {_say(svc)}. The song itself and other services are as they were.",
            "now": now, "next": "Refresh Bridgework's page to see it. The Live set isn't rebuilt until someone builds it there."}


# ---- a song changed for one service (weekend.py): for the chat (chat.py); not in the add-on's list

def _service_song(root: Path, service: str, item: str) -> Tuple[dict, dict]:
    from . import app
    svc = _service(root, service, exact=True)
    P = app.plan_payload(root, svc["service_type_id"], svc["plan_id"])
    row = next((r for r in P["items"] if str(r["id"]) == str(item) and r.get("song")), None)
    if row is None or not row.get("folder"):
        raise ValueError("That song isn't in the service any more, or isn't linked to one in the Library.")
    return P, row


def _here(root: Path, P: dict, row: dict) -> dict:
    """The service's own version of the song, or the one a first change would start (nothing is saved)."""
    from . import app
    if row.get("version"):
        return row["version"]
    folder, pick = _library(root) / row["folder"], ((P["state"].get("songs") or {}).get(str(row["id"])) or {}).get("arrangement")
    whole = lambda name: not name or name == app.WHOLE or name in app.OLD_WHOLE
    name, seq, kind, bpm = row["arrangement"] or app.WHOLE, row.get("sequence") or [], "plan", None
    if pick:
        name, kind = pick.get("name") or app.WHOLE, "library" if pick.get("library") else "whole" if whole(pick.get("name")) else "pc"
        bpm = next((a.get("bpm") for a in app.saved_arrangements(folder) if kind == "library" and a["name"] == name), None)
    return weekend.begin(_read(folder), app.WHOLE if whole(name) else name, seq, kind, bpm, row["folder"])


def service_arrangement(root: Path, service: str, item: str) -> dict:
    """What a song plays in one service, as the parts change_for_service takes. `changed`: it's the service's own version."""
    P, row = _service_song(root, service, item)
    v = _here(root, P, row)
    return {"service": P["folder"], "item": str(row["id"]), "song": row["folder"], "from": v["changed"]["from"]["name"], "changed": bool(row.get("version")),
            "sequence": v["sequence"], "drift": row.get("version_drift") or "", "lost": row.get("version_lost") or []}


def change_for_service(root: Path, service: str, item: str, was: list, sequence: list) -> dict:
    """Change a song's parts for one service, as its "Change for this service…" does. The song and other services stay as
    they are. `was`: the parts service_arrangement gave, when the change was worked out. undo takes it back."""
    from . import editor
    with _MUTEX:
        P, row = _service_song(root, service, item)
        v = _here(root, P, row)
        if v["sequence"] != was:
            raise ValueError(f"{row['title']} was changed in this service since. Ask for it again.")
        if not isinstance(sequence, list) or not sequence:
            raise ValueError("Keep at least one part.")
        new = dict(v, sequence=editor.clean_arrangements([{"name": v["name"], "sequence": sequence}])[0]["sequence"])
        song = _read(_library(root) / row["folder"])
        arrange.place(song, new["sequence"])                     # says so when it has a part the song doesn't
        mine = P["state"].setdefault("songs", {}).setdefault(str(row["id"]), {})
        did = {"did": "use_arrangement", "service": P["folder"], "item": str(row["id"]), "title": row["title"], "was": mine.get("arrangement"), "now": new}
        if "kept" in mine:                                       # an older one that was set aside: this one takes its place
            did["kept"] = mine.pop("kept")
        mine["arrangement"] = new
        _save_service(root, P["folder"], P["state"], P["state_rev"])
        _remember(root, did)
    return service_arrangement(root, P["folder"], item)


# ---- mixes: for the chat (chat.py); not in the add-on's list

def mix_tracks(song: si.Song) -> List[str]:
    """The tracks a mix can turn off or change: all but Click, Guide and the reference."""
    return [s.name for s in song.stems if si.in_mixes(s.name) and not getattr(s, "reference", False)]


def add_mix(root: Path, song: str, name: str, tracks: dict, session: str = "") -> None:
    """Save a new mix with the song. Its first one is its default, as in the Song editor."""
    folder = _song_folder(root, song)
    with _MUTEX, _editing(folder, session):
        cur = si.load_settings(folder)
        have, default = si.clean_mixes(cur.get("mixes"), cur.get("default_mix"))
        new = si.clean_mixes([{"name": name, "tracks": tracks}])[0][0]
        if new["name"].lower() in {m["name"].lower() for m in have}:
            raise ValueError(f"The song already has a mix called {new['name']!r}. Pick another name.")
        cur["mixes"], first = have + [new], not have
        cur["default_mix"] = new["name"] if first else default
        si.save_settings(folder, cur)
        _remember(root, {"did": "add_mix", "song": str(folder), "title": _read(folder).title, "mix": new, "first": first})


def use_mix(root: Path, service: str, item: str, mix: str) -> None:
    """Set which of its saved mixes a song plays with in one service."""
    from . import app
    svc = _service(root, service, exact=True)
    P = app.plan_payload(root, svc["service_type_id"], svc["plan_id"])
    row = next((r for r in P["items"] if str(r["id"]) == str(item) and r.get("song")), None)
    if row is None or not row.get("folder"):
        raise ValueError("That song isn't in the service any more.")
    have = si.clean_mixes(si.load_settings(_library(root) / row["folder"]).get("mixes"))[0]
    if mix not in [m["name"] for m in have]:
        raise ValueError(f"{row['title']} has no mix called {mix!r}.")
    with _MUTEX:
        song = P["state"].setdefault("songs", {}).setdefault(str(row["id"]), {})
        was = song.get("mix")
        song["mix"] = mix
        _save_service(root, P["folder"], P["state"], P["state_rev"])
        _remember(root, {"did": "use_mix", "service": P["folder"], "item": str(row["id"]), "title": row["title"], "was": was, "now": mix})


def _undo_mix(root: Path, x: dict, session: str) -> str:
    if x["did"] == "add_mix":
        folder = Path(x["song"])
        with _editing(folder, session):
            cur = si.load_settings(folder)
            have, default = si.clean_mixes(cur.get("mixes"), cur.get("default_mix"))
            if x["mix"] not in have:
                raise ValueError(f"{x['mix']['name']!r} was changed or removed in Bridgework since, so it's left as it is.")
            cur["mixes"] = [m for m in have if m != x["mix"]]
            cur["default_mix"] = None if default == x["mix"]["name"] else default
            si.save_settings(folder, cur)
        return f"Took {x['mix']['name']!r} off {x['title']}."
    from . import app
    path = paths.services_dir(root) / x["service"] / "service.json"
    rev = shared.revision(path)
    state = app.load_state(path.parent)
    song = (state.get("songs") or {}).get(x["item"]) or {}
    if song.get("mix") != x["now"]:
        raise ValueError(f"{x['title']}'s mix was changed in Bridgework since, so it's left as it is.")
    if x["was"] is None:
        del song["mix"]
        if not song:
            del state["songs"][x["item"]]
    else:
        song["mix"] = x["was"]
    _save_service(root, x["service"], state, rev)
    return f"{x['title']} plays with the mix it had before in that service."


def undo(root: Path, session: str = "") -> dict:
    with _MUTEX:
        log = _log()
        mine = [i for i, x in enumerate(log) if x.get("root") == str(Path(root).resolve())]
        if not mine:
            raise ValueError("There's nothing to undo: no change was made this way.")
        x = log[mine[-1]]
        if x["did"] in ("add_mix", "use_mix"):
            said = _undo_mix(root, x, session)
        elif x["did"] in ("add_arrangement", "update_arrangement"):
            folder = Path(x["song"])
            with _editing(folder, session):
                cur = si.load_settings(folder)
                have = cur.get("arrangements") or []
                if x["arrangement"] not in have:
                    raise ValueError(f"{x['arrangement']['name']!r} was changed or removed in Bridgework since, so it's left as it is.")
                cur["arrangements"] = [x.get("was") if a == x["arrangement"] else a for a in have if a != x["arrangement"] or x.get("was")]
                si.save_settings(folder, cur)
            said = f"{x['arrangement']['name']!r} is as it was before." if x.get("was") else f"Took {x['arrangement']['name']!r} off {x['title']}."
        else:
            path = paths.services_dir(root) / x["service"] / "service.json"
            rev = shared.revision(path)
            from . import app
            state = app.load_state(path.parent)
            song = (state.get("songs") or {}).get(x["item"]) or {}
            if song.get("arrangement") != x["now"]:
                raise ValueError(f"{x['title']}'s arrangement was changed in Bridgework since, so it's left as it is.")
            if x["was"] is None:
                del song["arrangement"]
                if not song:
                    del state["songs"][x["item"]]
            else:
                song["arrangement"] = x["was"]
                if song.get("kept") == x["was"]:
                    del song["kept"]
            if x.get("kept") and "kept" not in song:
                state.setdefault("songs", {}).setdefault(x["item"], song)["kept"] = x["kept"]
            if x.get("join") and bool((state.get("transitions") or {}).get(x["join"], {}).get("stop")) == x["stop_now"]:
                _set_stop(state, x["join"], x["stop_was"])
            _save_service(root, x["service"], state, rev)
            said = f"{x['title']} plays what it did before in that service."
        del log[mine[-1]]
        _write_log(log)
        return {"done": said, "can_undo_more": len(mine) > 1}


# ---- saving -----------------------------------------------------------------------------------

class _editing:
    """Holds the song while it's changed; refuses when someone has it open in the Song editor. `session`: the page's own
    Song editor window, when Apply was pressed beside it (chat.py). It saved first and reloads after, so its lock is kept."""

    def __init__(self, folder: Path, session: str = ""):
        self.locks, self.sid, self.session = shared.Locks(Path(folder) / si.OUTPUT_FOLDER), "action-" + uuid.uuid4().hex, session

    def __enter__(self):
        lock = self.locks.current()
        if lock and self.session and lock.get("session") == self.session and shared.same_mac(lock):
            self.sid = ""
            return
        if lock:
            raise ValueError("The song is open in the Song editor on this computer. Go to another tab in Bridgework, then ask again."
                             if shared.same_mac(lock) else f"{shared.holder(lock)} is editing this song. Try again when they're done.")
        self.locks.acquire(self.sid)

    def __exit__(self, *a):
        if self.sid:
            self.locks.release(self.sid)


def _set_stop(state: dict, key: str, stop: bool) -> None:
    trans = state.setdefault("transitions", {})
    t = trans.setdefault(key, {})
    t.pop("stop", None)
    if stop:
        t["stop"] = True
    if not t:
        del trans[key]


def _save_service(root: Path, rel: str, state: dict, rev: str) -> None:
    from . import app
    try:
        app.save_state(root, rel, state, rev)
    except shared.Conflict:
        raise ValueError("Someone saved this service just now, so nothing was changed. Read it again.") from None


def _log_path() -> Path:
    from . import app
    return app.config_path().with_name("actions.json")


def _log() -> List[dict]:
    try:
        return [x for x in json.loads(_log_path().read_text(encoding="utf-8"))["done"] if isinstance(x, dict)]
    except (OSError, ValueError, KeyError, TypeError):
        return []


def _write_log(done: List[dict]) -> None:
    _log_path().parent.mkdir(parents=True, exist_ok=True)
    shared.write_json(_log_path(), {"done": done[-KEEP_UNDO:]})


def _remember(root: Path, what: dict) -> None:
    _write_log(_log() + [dict(what, root=str(Path(root).resolve()), at=time.strftime("%Y-%m-%dT%H:%M:%S"))])


# ---- the list the AI sees ---------------------------------------------------------------------

def _tool(run: Callable, title: str, about: str, looks: bool, needed: Tuple[str, ...] = (), **props) -> dict:
    return {"run": run, "tool": {
        "name": run.__name__, "title": title, "description": about,
        "inputSchema": {"type": "object", "properties": props, "required": list(needed), "additionalProperties": False},
        "annotations": {"title": title, "readOnlyHint": looks, "destructiveHint": False, "openWorldHint": False}}}


_SONG = {"type": "string", "description": "The song's folder as read_service gives it (best), or its title"}
_NUMBERS = {"type": "array", "items": {"type": "integer"}, "minItems": 1,
            "description": "Section numbers from read_song, in the order to play them. A number can come more than once"}

ACTIONS: Dict[str, dict] = {x["tool"]["name"]: x for x in (
    _tool(read_service, "Read a service", "The order of a service: each item, and for songs the arrangement, key and how it follows the "
          "one before. Leave service out for the next one coming up, which is what people mean unless they say another.", True,
          service={"type": "string", "description": "Another service: its folder from an earlier answer (best), a date as "
                                                    "YYYY-MM-DD, or part of its name, such as youth"}),
    _tool(read_song, "Read a song", "A song's sections in the order they're recorded, how full the band is in each, and the arrangements "
          "it has. Always read it before arranging it.", True, ("song",), song=_SONG),
    _tool(try_arrangement, "Try an arrangement", "Works out what an arrangement would play, how long it is and where the recording is cut. "
          "Saves nothing.", True, ("song", "sections"), song=_SONG, sections=_NUMBERS),
    _tool(add_arrangement, "Save a new arrangement", "Saves a new arrangement with the song, beside the ones it has. Only after the person said "
          "yes to what try_arrangement found.", False, ("song", "name", "sections"), song=_SONG,
          name={"type": "string", "maxLength": 60, "description": "A short name, such as Tag"}, sections=_NUMBERS),
    _tool(use_arrangement, "Use an arrangement in a service", "Sets which of its saved arrangements a song plays in one service, and if asked, "
          "whether playback pauses before it. Only after the person said yes.", False, ("service", "item", "arrangement"),
          service={"type": "string", "description": "The service's folder, from read_service"},
          item={"type": "string", "description": "The song's item in the service, from read_service"},
          arrangement={"type": "string", "description": "The arrangement's name"},
          stop_before={"type": "boolean", "description": "true: playback pauses between the song before and this one. false: it runs on. "
                                                         "Leave out to keep it as it is"}),
    _tool(undo, "Undo the last change", "Takes back the last change made with these actions. Call it again for the one before.", False),
)}


def listing() -> dict:
    """What the add-on tells the AI: the instructions and the actions."""
    return {"instructions": INSTRUCTIONS, "tools": [x["tool"] for x in ACTIONS.values()]}


_TYPES = {"string": str, "boolean": bool, "array": list}


def run(root: Path, name: str, values: dict) -> dict:
    """Do one action. ValueError says in plain words why it can't be done."""
    if name not in ACTIONS:
        raise ValueError(f"This Bridgework has no action {name!r}. It may need an update.")
    schema = ACTIONS[name]["tool"]["inputSchema"]
    if not isinstance(values, dict):
        raise ValueError("Give the action's values by name.")
    for k in schema["required"]:
        if values.get(k) in (None, ""):
            raise ValueError(f"{name} needs {k}.")
    for k, v in values.items():
        if k not in schema["properties"]:
            raise ValueError(f"{name} doesn't take {k!r}.")
        if v is not None and not isinstance(v, _TYPES[schema["properties"][k]["type"]]):
            raise ValueError(f"{k} should be a {schema['properties'][k]['type']}.")
    return ACTIONS[name]["run"](Path(root), **{k: v for k, v in values.items() if v is not None})
