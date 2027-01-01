"""A song changed for one service: the service's own version of an arrangement, started from one the song (or Planning
Center) has, and edited in the Service editor with the Song editor's Arrangements tools.

It's kept in service.json, songs[item id].arrangement, like any pick, so everything that plays or builds a service uses
it: {"name": "Full (changed)", "sequence": [blocks, as an arrangement has them], "bpm"?, "changed": {...}}. A pick without
"library" plays its own sequence, so an older Bridgework plays it too. "changed" says where it came from:

    "from": {"kind": "plan" | "pc" | "library" | "whole", "name", "sequence", "bpm"?}     what it was started from, as it was
    "song": the song's folder
    "sections": [[name, start in beats, id]]      the song's sections then (id: a Bridgework song's own, else "")

A version that's set aside (another arrangement was picked) is the same thing under songs[item id].kept.
Blocks point at the song's sections by number, and the song can change afterwards, so a version is fitted to the sections
the song has now each time it's used (`fit`). When the arrangement it came from changes, it's only said (`drift`)."""
from __future__ import annotations

import copy
import re
from pathlib import Path
from typing import List, Optional, Tuple

from . import arrange, layout as paths, made, shared
from . import song_import as si

KINDS = ("plan", "pc", "library", "whole")
TAG = " (changed)"


def is_version(pick) -> bool:
    return isinstance(pick, dict) and isinstance(pick.get("changed"), dict) and isinstance(pick.get("sequence"), list)


def sections_of(song: si.Song) -> List[list]:
    spec = made.load(song.folder) if made.is_made(song.folder) else None
    secs = si.source_sections(song)
    off = len(secs) - len(spec["sections"]) if spec else 0             # the count-in comes first
    return [[n, round(a, 6), spec["sections"][i - off]["id"] if spec and i >= off else ""] for i, (n, a, _) in enumerate(secs)]


def _whole(song: si.Song) -> list:
    """The song straight through, written out as blocks (a Bridgework song's sections keep their fades)."""
    spec = made.load(song.folder) if made.is_made(song.folder) else None
    secs = [(i, n) for i, (n, _, _) in enumerate(si.source_sections(song)) if not si.is_count_in(n)]
    out = []
    for k, (_, n) in enumerate(secs):
        sec = spec["sections"][k] if spec and k < len(spec["sections"]) else {}
        fades = {f: sec[f] for f in ("fade", "fadein") if sec.get(f)}
        out.append({"name": n, **fades} if fades else n)
    return out


def begin(song: si.Song, name: str, sequence: Optional[list], kind: str, bpm=None, folder: str = "") -> dict:
    """What a service keeps for a song changed here, started from what it plays now. `sequence` empty: the whole song."""
    from . import setaudio
    if kind not in KINDS:
        raise ValueError("Start from one of the song's arrangements.")
    if song.set_path or setaudio.set_of(sequence or []):
        raise ValueError("This plays an Ableton set as it was cut, so its parts can't be changed here. Change them in the set, in Live.")
    names = [n for n, _, _ in si.source_sections(song)]
    seq = []
    for x in copy.deepcopy(list(sequence or [])) or _whole(song):
        try:                                 # as the build does: a part Planning Center has and the song doesn't is left out
            if not (isinstance(x, dict) and isinstance(x.get("audio"), int)):
                arrange.candidates(arrange.item_parts(x)[0], names)
            seq.append(x)
        except arrange.SectionNotFound:
            pass
    start = {"kind": kind, "name": str(name or ""), "sequence": copy.deepcopy(list(sequence or [])), **({"bpm": bpm} if bpm else {})}
    return {"name": re.sub(r'[/\\:*?"<>|]', "-", str(name or song.title))[:50] + TAG, "sequence": seq, **({"bpm": bpm} if bpm else {}),
            "changed": {"from": start, "song": folder or Path(song.folder).name, "sections": sections_of(song)}}


def _moves(was: list, now: list, same_audio: bool) -> dict:
    """{section number then: number now}. A Bridgework song's sections by their ids; a download's audio stays where it is,
    so by where they start; else by name, counting from the start."""
    def nth(rows):
        seen, out = {}, []
        for n, *_ in rows:
            k = n.strip().lower()
            seen[k] = seen.get(k, 0) + 1
            out.append((k, seen[k]))
        return out
    ids = {r[2]: j for j, r in enumerate(now) if r[2]}
    starts = {} if ids or not same_audio else {r[1]: j for j, r in enumerate(now)}
    names = {k: j for j, k in enumerate(nth(now))}
    out = {}
    for i, (r, k) in enumerate(zip(was, nth(was))):
        if r[2] and ids:
            if r[2] in ids:
                out[i] = ids[r[2]]
        elif r[1] in starts:
            out[i] = starts[r[1]]
        elif k in names:
            out[i] = names[k]
    return out


def refit(sequence: list, was: list, now: list, bar: float, same_audio: bool = True) -> Tuple[list, List[str]]:
    """The same parts when the song's sections have moved or been renamed since, and the parts that couldn't be kept."""
    sequence = copy.deepcopy(sequence)
    if not was or was == now:
        return sequence, []
    move, lost, out = _moves(was, now, same_audio), [], []
    have = {r[0].strip().lower() for r in now}
    first = {}
    for i, r in enumerate(was):
        first.setdefault(r[0].strip().lower(), i)
    ids = any(r[2] for r in now)

    def spot(w):                                       # borrowed bars: the same audio, wherever its section is now
        if w["audio"] >= len(was):
            return None
        if ids or not same_audio:
            return (move[w["audio"]], w["from"]) if w["audio"] in move else None
        at = was[w["audio"]][1] + w["from"] * bar
        j = max((j for j, r in enumerate(now) if r[1] <= at + 1e-6), default=None)
        n = (at - now[j][1]) / bar if j is not None else 0.5
        return (j, round(n)) if abs(n - round(n)) < 1e-6 else None
    for x in sequence:
        name = arrange.item_parts(x)[0]
        k = name.strip().lower()
        if k not in have and first.get(k) in move:
            name = now[move[first[k]]][0]
        if not isinstance(x, dict):
            out.append(name)
            continue
        x["name"] = name
        for f in ("audio", "lyrics", "cue"):
            if isinstance(x.get(f), int) and x[f] >= 0:
                if x[f] in move:
                    x[f] = move[x[f]]
                else:
                    del x[f]
                    lost.append(name)
        if x.get("swap"):
            keep = [(w, spot(w)) for w in arrange.item_swaps(x)]
            x["swap"] = [dict(w, audio=s[0], **{"from": s[1]}) for w, s in keep if s]
            if len(x["swap"]) < len(keep):
                lost.append(name)
            if not x["swap"]:
                del x["swap"]
        out.append(x)
    return out, list(dict.fromkeys(lost))


def fit(version: dict, song: si.Song) -> Tuple[dict, List[str]]:
    """A version for the song as it is now, and the names of parts that need a look."""
    ch = version["changed"]
    now, was = sections_of(song), ch.get("sections") or []
    same = Path(str(ch.get("song") or "")).name in ("", Path(song.folder).name)
    seq, lost = refit(version["sequence"], was, now, song.numerator, same)
    start = ch.get("from") or {}
    return dict(version, sequence=seq, changed=dict(ch, sections=now, song=ch.get("song") if same else Path(song.folder).name,
                                                    **{"from": dict(start, sequence=refit(start.get("sequence") or [], was, now, song.numerator, same)[0])})), lost


def drift(version: dict, song: si.Song, saved: list, plan_item) -> str:
    """What's different now about the arrangement a version was started from: "" when nothing is. `version` as it's kept."""
    ch = version["changed"]
    start, name = ch.get("from") or {}, (ch.get("from") or {}).get("name") or ""
    fitted = fit(version, song)[0]["changed"]["from"]["sequence"]
    if start.get("kind") == "library":
        a = next((a for a in saved if a["name"] == name), None)
        if a is None:
            return f"The song doesn’t have an arrangement called {name} any more."
        if a["sequence"] != fitted or (a.get("bpm") or None) != (start.get("bpm") or None):
            return f"{name} was changed in the song since."
    elif start.get("kind") == "plan" and (plan_item.arrangement or "") != name:
        return f"Planning Center has {plan_item.arrangement or 'no arrangement'} now."
    elif start.get("kind") in ("plan", "pc") and (plan_item.arrangement or "") == name and plan_item.sequence and \
            list(plan_item.sequence) != list(start.get("sequence") or []):
        return f"{name} was changed in Planning Center since."
    if not start.get("sequence") and [r[0] for r in sections_of(song)] != [r[0] for r in ch.get("sections") or []]:
        return "The song’s sections were changed since."
    return ""


def save_to_song(root: Path, folder: Path, name: str, sequence: list, bpm=None, session: str = "") -> dict:
    """Keep a version: a new arrangement of the song. Refused when the name is taken or someone else has the song open."""
    from . import actions, editor
    song = si.read_multitracks(folder)
    with actions._editing(folder, session):
        cur = si.load_settings(folder)
        have = [a for a in cur.get("arrangements") or [] if isinstance(a, dict)]
        new = editor.clean_arrangements([{"name": name, "sequence": sequence, "bpm": bpm}], Path(folder).name)[0]
        if new["name"].lower() in {str(a.get("name") or "").lower() for a in have}:
            raise ValueError(f"The song already has an arrangement called {new['name']}. Pick another name.")
        arrange.place(song, new["sequence"])            # what can't be laid out isn't saved
        cur["arrangements"] = have + [new]
        si.save_settings(folder, cur)
    ensure_cues(root, song, [a.get("sequence") for a in cur["arrangements"]])
    return {"name": new["name"], "sequence": new["sequence"], **({"bpm": new["bpm"]} if new.get("bpm") else {})}


def ensure_cues(root: Path, song: si.Song, sequences) -> None:
    """Guide cues from Config/Guide for parts the song's own Guide can't call out, as the Arrangements tab adds them."""
    try:
        made.ensure_cue_guide(song, paths.config_dir(root), sequences)
    except (OSError, ValueError, shared.NewerFormat):
        pass


def elsewhere(root: Path, folder: str, but: str = "") -> List[dict]:
    """The versions of this song other services have, newest first: [{"service", "date", "dates", "version"}]."""
    from . import app, planning_center as pc
    out, base, want = [], paths.services_dir(root), Path(folder).name
    for type_dir in sorted(base.iterdir()) if base.is_dir() else []:
        if not type_dir.is_dir() or type_dir.name in (paths.OLD, paths.DELETED) or type_dir.name.startswith("."):
            continue
        for d in type_dir.iterdir():
            rel = d.relative_to(base).as_posix()
            st = app.load_state(d) if d.is_dir() and rel != but else {}
            m = st.get("plan") or {}
            for o in (st.get("songs") or {}).values():
                for v in ((o or {}).get("arrangement"), (o or {}).get("kept")):
                    if is_version(v) and Path(str(v["changed"].get("song") or "")).name == want:
                        out.append({"service": m.get("service_type") or type_dir.name, "date": m.get("date") or "",
                                    "dates": pc.short_dates(m.get("dates", ""), m.get("date", "")), "version": v})
    return sorted(out, key=lambda x: x["date"], reverse=True)
