"""What each built set was made of, kept with the service so it can be looked up later ("what mix did we use last time?").

Every build adds one file, Services/<type>/<service>/Records/<time>.json, and nothing edits it afterwards: a mix, an arrangement
or a controller changed later doesn't change what an older record says. It holds people's names (who was scheduled), so it stays in
the service's folder. In a record:

    record           this layout's number (VERSION); the file also has the app's own "format"
    built_at, built_by, app
    service          the Planning Center plan (its ids and link), its name and the days it runs
    set              the Live set's file name
    lyrics           the lyrics layout the service was built with; a song's own is in its `lyrics`
    controller       the MIDI controller the set answers to, whole ("picked": chosen for this service, not the default); null: keyboard only
    songs            in order, as they play: see `song_row`. Beats in a song count from its start, all others from the set's
    spanish          the Spanish words as they were shown: [[beat, words]]
    flow             every item in order, the pauses, pads (with their level), how songs follow each other, tempo and locators
    cues             every MIDI and OSC cue, where it plays and what it sends ("sent": false for one that can't be, and why)
    production       the production tracks as they were set: videos, timecode, triggers, loops, outputs, devices, colors
    loudness         how much Match song loudness turned each song (empty: it was off)
    settings         Config/settings.json, and which Live template it was
    notes            what the build had to say
    people           the whole team when it was built: see `people`
    choices          the service's service.json as it was built: transitions, pads, one-weekend changes, the plan it goes by
    planning_center  the plan as Planning Center had it then, in its own words (`read_plan`); null when it couldn't be read

The set that was used is the last one built on or before the service's last day (`used`): a rebuild the week after isn't it.
"""
from __future__ import annotations

import dataclasses
import datetime
import hashlib
import html
import json
import logging
import re
import threading
import time
from collections import Counter
from pathlib import Path
from typing import Dict, List, Optional

from . import __version__, layout as paths, shared
from . import planning_center as pc
from . import song_import as si

log = logging.getLogger("bridgework")

VERSION = 1
FOLDER = "Records"
WAIT = 12.0                       # seconds a build waits for Planning Center, at most: the set is already made by then
# about people, and no use for a set: not kept
PRIVATE = {"decline_reason", "photo_thumbnail", "photo_thumbnail_url", "notification_changed_at", "notification_changed_by_name",
           "notification_prepared_at", "notification_read_at", "notification_sender_name", "notification_sent_at"}


SECRET = re.compile(r"token|secret|password|authorization|api_?key", re.I)


def _safe(x):
    """Without anything that signs someone in, should a setting or Planning Center's answer ever hold it."""
    if isinstance(x, dict):
        return {k: _safe(v) for k, v in x.items() if not SECRET.search(str(k))}
    return [_safe(v) for v in x] if isinstance(x, (list, tuple)) else x


# ---- what was built --------------------------------------------------------------------------------

def mix_used(settings: dict, pick) -> dict:
    """The mix a song plays, by si.mix_for's rules: {"name", "from": "service" (made for this one), "picked", "default" or "none", "tracks"}."""
    tracks = si.mix_for(settings, pick)
    if isinstance(pick, dict):
        return {"name": "", "from": "service", "tracks": tracks}
    names = [m["name"] for m in si.clean_mixes(settings.get("mixes"))[0]]
    if pick and pick in names:
        return {"name": pick, "from": "picked", "tracks": tracks}
    default = settings.get("default_mix")
    if pick != "" and default in names:
        return {"name": default, "from": "default", "tracks": tracks}
    return {"name": "", "from": "none", "tracks": tracks}


def _levels(ps, mix: dict) -> List[dict]:
    """Each of the song's tracks as the set has it: on or off, and its level in dB."""
    from . import service
    out = []
    for s in service.group_stems(ps):
        on, db = si.stem_level(s, mix)
        out.append({"track": s.name, "on": on, "db": db, "aux": s.aux})
    for t in service.group_custom(ps):
        m = mix.get(si.CUSTOM_MIX + t["id"]) or {}
        out.append({"track": t["name"], "custom": t["id"], "aux": t.get("aux"), "on": m.get("on", True) is not False, "db": float(m.get("db") or 0)})
    return out


def _lyrics(asked: str, got, shift: float) -> Optional[dict]:
    """{"asked": the layout picked, "layout": the one it has, "lines": how many lines most of its slides have, "slides": [[beat, words]]
    as they were shown}; None: no words in the set."""
    from . import service
    if not got:
        return None
    version, cues = got
    lines = Counter(n for n in (sum(1 for x in c.cue.text.splitlines() if x.strip()) for c in cues) if n)
    return {"asked": asked, "layout": version.name, "lines": lines.most_common(1)[0][0] if lines else 0,
            "slides": [[round(c.time, 4), c.cue.text] for c in service.shift_cues(cues, shift)]}


def _section(p) -> dict:
    """A part of an arrangement as it was laid out (si.Placement): trims, fades, borrowed bars, muted vocals. Only what isn't left alone."""
    plain = si.Placement("", 0, 0, 0)
    return {f.name: v for f in dataclasses.fields(p) if (v := getattr(p, f.name)) != getattr(plain, f.name) or f.name in ("name", "src_start", "src_end", "dst_start")}


def song_row(library: Path, ps, item, got, lyrics: str, shift: float = 0) -> dict:
    """One song as it plays in the set. `item`: its item in the plan. `got`: its words in the set (service.lyrics_for)."""
    from . import custom_tracks, service
    it, song, folder = ps.item, ps.song, Path(ps.song.folder)
    mix = mix_used(si.load_settings(folder), it.mix)
    try:
        rel = folder.resolve().relative_to(Path(library).resolve()).as_posix()
    except ValueError:
        rel = folder.name
    return {"item": str(it.id), "song_id": getattr(item, "song_id", ""), "arrangement_id": getattr(item, "arrangement_id", ""),
            "title": it.title, "folder": rel, "key": it.key or song.key, "song_key": song.key, "semitones": ps.transpose,
            "bpm": ps.bpm, "song_bpm": song.bpm, "meter": si.meter_label(song),
            "arrangement": it.arrangement, "sections": [_section(p) for p in ps.placements], "sequence": it.sequence or None,
            "changed_here": bool(getattr(it, "version", None)),
            "mix": mix, "levels": _levels(ps, mix["tracks"]), "lyrics": _lyrics(service.pick_for(it, lyrics), got, shift),
            "start": ps.start, "end": ps.end, "seconds": ps.seconds(0, ps.end - ps.start), "custom_tracks": custom_tracks.load(folder)["tracks"],
            "settings": si.load_settings(folder)}


def _flow(layout, plan, gap: float) -> dict:
    segs = layout.segments
    return {"items": [{"item": str(g.item.id), "title": g.item.title, "song": g.song is not None, "start": g.start, "end": g.end, "pause": g.stop,
                       "planned_seconds": g.item.seconds} for g in segs],
            "pads": [{"start": p.start, "end": p.end, "key": p.key, "track": p.track, "on" if not p.between else "after": str(segs[p.segment].item.id),
                      "db": plan.pads_db if p.between and plan else 0.0} for p in layout.pads],
            "joins": {k: dataclasses.asdict(j) for k, j in layout.joins.items()}, "gap": gap, "pauses": layout.pauses,
            "locators": layout.locators, "tempo": layout.tempo, "ramps": layout.ramps, "meters": layout.meters}


def _cues(layout, plan) -> List[dict]:
    from . import cues, service
    return [{"item": str(f["part"]["ps"].item.id), "at": f["t"], "device": f["device"]["name"] if f["device"] else "", "label": f["cue"]["label"],
             "what": f["what"], "sends": f["msg"], "sent": not f["why"] and not f.get("off"), **({"why": f["why"]} if f["why"] else {})}
            for f in cues.fires(service.cue_parts(layout, plan), service.cue_devices(layout, plan))]


def _template(f: Path) -> dict:
    return {"name": f.name, "modified": datetime.datetime.fromtimestamp(f.stat().st_mtime).astimezone().isoformat(timespec="seconds"),
            "sha256": hashlib.sha256(f.read_bytes()).hexdigest()}


def what(root: Path, built: dict, raw: dict, lyrics: str, turned: list, gap: float, template: Path) -> dict:
    """All a set was made of, as values. `built`: what cli.build_service made it from. `raw`: the plan's items by id."""
    layout, plan = built["layout"], built["production"]
    shifts = getattr(plan, "lyric_shift", None) or {}
    return {"lyrics": lyrics, "controller": plan.controller if plan else None,
            "songs": [song_row(Path(root) / "Library", ps, raw.get(str(ps.item.id)), got, lyrics, shifts.get(str(ps.item.id)) or 0)
                      for ps, got in zip(layout.songs, built["words"])],
            "spanish": [[float(a), html.unescape(n)] for c in layout.spanish
                        for a, n in re.findall(r'<MidiClip [^>]*Time="([^"]*)".*?<Name Value="([^"]*)"', c, re.S)[:1]],
            "flow": _flow(layout, plan, gap), "cues": _cues(layout, plan),
            "production": {f.name: getattr(plan, f.name) for f in dataclasses.fields(plan) if f.name not in ("config", "template_dir", "controller")} if plan else None,
            "loudness": turned, "settings": {**paths.read_settings(root), "template": _template(Path(template))},
            "notes": [{"text": str(n), "kind": getattr(n, "kind", "")} for n in built["notes"]]}


# ---- the plan, as Planning Center has it -----------------------------------------------------------

def _plain(r: dict) -> dict:
    return {"type": r.get("type"), "id": r.get("id"), "attributes": {k: v for k, v in (r.get("attributes") or {}).items() if k not in PRIVATE},
            "relationships": {k: v["data"] for k, v in (r.get("relationships") or {}).items() if isinstance(v, dict) and v.get("data")}}


def read_plan(client, type_id: str, plan_id: str, wait: float = WAIT) -> dict:
    """Everything about a plan worth having later, as Planning Center gives it: {"read_at", "plan", "items", "included" (their songs,
    arrangements, keys and notes), "notes", "times", "team" (without anyone who declined), "needed" (positions not filled), "missing": what couldn't be read}."""
    at = f"/service_types/{type_id}/plans/{plan_id}"
    got: Dict[str, list] = {}
    included: Dict[tuple, dict] = {}
    with_team: Dict[tuple, dict] = {}

    def read(name: str, path: str, **params) -> None:
        try:
            rows = []
            for r, inc in client.all(path, **params):
                rows.append(_plain(r))
                if name == "items":
                    included.update(inc)
            got[name] = rows
        except Exception as e:                      # one part less, and the record says so
            log.info("No %s from Planning Center for the record: %s", name, e)

    def team() -> None:
        for more in ({"include": "team"}, {}):      # the teams' names are extra: who is on them matters more
            try:
                rows = []
                for r, inc in client.all(at + "/team_members", **more):
                    with_team.update(inc)
                    if pc.team_status(r.get("attributes") or {}) != "declined":
                        rows.append(_plain(r))
                got["team"] = rows
                return
            except Exception as e:
                log.info("No team from Planning Center for the record: %s", e)

    def plan() -> None:
        try:
            got["plan"] = _plain(client.get(at)["data"])
        except Exception as e:
            log.info("No plan from Planning Center for the record: %s", e)

    jobs = [threading.Thread(target=f, daemon=True) for f in (plan, team)] + [threading.Thread(target=read, args=a, kwargs=k, daemon=True) for a, k in (
        (("items", at + "/items"), {"include": "song,arrangement,key,item_notes"}), (("notes", at + "/notes"), {}),
        (("times", at + "/plan_times"), {}), (("needed", at + "/needed_positions"), {}))]
    end = time.monotonic() + wait
    for j in jobs:
        j.start()
    for j in jobs:
        j.join(max(0.0, end - time.monotonic()))
    have = dict(got)                                # what comes in after this is too late
    parts = ("plan", "items", "notes", "times", "team", "needed")
    out = {"read_at": now(), **{k: have.get(k) for k in parts}, "missing": [k for k in parts if k not in have]}
    out["teams"] = sorted(({"id": r["id"], "name": (r.get("attributes") or {}).get("name") or ""} for (kind, _), r in with_team.items() if kind == "Team"), key=lambda t: t["name"])
    out["included"] = [_plain(r) for r in list(included.values())] if "items" in have else []
    return out


def people(theirs: Optional[dict]) -> List[dict]:
    """Everyone scheduled, once per position, without those who declined: {"person" (their id in Planning Center, which stays when a name changes), "name", "team",
    "position", "status": "confirmed" or "unconfirmed"}."""
    teams = {t["id"]: t["name"] for t in (theirs or {}).get("teams") or []}
    out = []
    for r in (theirs or {}).get("team") or []:
        a, of = r["attributes"], lambda k: str((r["relationships"].get(k) or {}).get("id") or "")
        out.append({"person": of("person"), "name": a.get("name") or "", "team": teams.get(of("team"), ""), "position": a.get("team_position_name") or "",
                    "status": pc.team_status(a)})
    return out


# ---- keeping it ------------------------------------------------------------------------------------

def now() -> str:
    return datetime.datetime.now().astimezone().isoformat(timespec="milliseconds")


def save(folder: Path, *, type_id: str, type_name: str, plan, state: dict, set_name: str, made: dict, client=None) -> Path:
    """Write the record of a set that was just built. `made`: from `what`. `client`: gives a Planning Center client; not asked for a service made here."""
    theirs, local, controller = None, bool((state.get("plan") or {}).get("local")), made["controller"]
    if client and not local:
        try:
            theirs = read_plan(client(), type_id, plan.id)
            if not any(theirs[k] is not None for k in ("plan", "items", "team")):
                theirs = None
        except Exception as e:                      # not signed in, or offline: the plan's id is kept, so it can be looked up
            log.info("Nothing from Planning Center for the record: %s", e)
    who = shared.whoami()
    rec = {"record": VERSION, "built_at": now(), "built_by": {"person": who["person"], "mac": who["mac"]}, "app": __version__,
           "service": {"plan_id": str(plan.id), "service_type_id": str(type_id or ""), "service_type": type_name, "title": plan.title,
                       "series": getattr(plan, "series", ""), "dates": plan.dates, "date": plan.sort_date[:10],
                       "days": pc.plan_days(plan.dates, plan.sort_date), "local": local,
                       "link": "" if local else f"https://services.planningcenteronline.com/plans/{plan.id}"},
           "set": set_name, **made,
           "controller": controller and {**controller, "picked": bool((state.get("production") or {}).get("controller"))},
           "choices": state, "people": people(theirs), "planning_center": theirs}
    d = Path(folder) / FOLDER
    d.mkdir(parents=True, exist_ok=True)
    base = time.strftime("%Y-%m-%d %H-%M-%S")
    f, n = d / f"{base}.json", 2
    while f.exists():
        f, n = d / f"{base} ({n}).json", n + 1
    shared.write_json(f, _safe(rec), indent=None, ensure_ascii=False)
    return f


# ---- looking it up ---------------------------------------------------------------------------------

def _when(rec: dict) -> datetime.datetime:
    return datetime.datetime.fromisoformat(rec["built_at"])


def read(f: Path) -> Optional[dict]:
    """A record, with its file's name as "id"; None when it can't be read."""
    try:
        rec = json.loads(f.read_text(encoding="utf-8"))
        _when(rec), rec["service"]["days"], rec["songs"]
        return {**rec, "id": f.name}
    except (OSError, ValueError, KeyError, TypeError):
        log.info("Couldn't read the record %s", f.name)
        return None


def load(folder: Path) -> List[dict]:
    """A service's records, latest first. One that can't be read is left out."""
    return sorted(filter(None, map(read, (Path(folder) / FOLDER).glob("*.json"))), key=_when, reverse=True)


def used(recs: List[dict]) -> Optional[dict]:
    """The record of the set a service was played from: the last one built on or before its last day. `recs`: latest first."""
    for r in recs:
        days = r["service"].get("days") or [r["service"].get("date") or ""]
        if _when(r).date().isoformat() <= max(days):
            return r
    return None


def rows(folder: Path) -> List[dict]:
    """The records for the page: when, by whom, what each song played, and which one counts."""
    recs = load(folder)
    it = used(recs)
    return [{"id": r["id"], "at": r["built_at"], "by": (r.get("built_by") or {}).get("person") or "", "used": r is it,
             "controller": (r.get("controller") or {}).get("name") or "", "plan": bool(r.get("planning_center")), "local": bool(r["service"].get("local")),
             "songs": [{"title": s["title"], "key": s["key"], "arrangement": s["arrangement"], "mix": s["mix"]["name"], "mix_from": s["mix"]["from"],
                        "lyrics": (s.get("lyrics") or {}).get("layout") or ""} for s in r["songs"]]} for r in recs]


def remove(folder: Path, id_: str) -> None:
    """Take a record out (a test, say): it moves to Records/_Deleted, where nothing looks."""
    d = Path(folder) / FOLDER
    f = d / str(id_)
    if not re.fullmatch(r"[\d ()-]+\.json", str(id_)) or not f.is_file():
        raise ValueError("That record isn't there any more.")
    (d / paths.DELETED).mkdir(exist_ok=True)
    f.replace(d / paths.DELETED / f.name)
