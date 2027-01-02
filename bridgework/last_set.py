"""What a past service's set had, asked for in the chat (chat.py): "what mix did we use last time we did All Hail?", "one or two line
lyrics?", "which controller?". It's in the records kept with every build (records.py), so nothing asks Planning Center and no model is needed.

"Last time" is the last service that's over whose set had the song, at the kind of service they're in when it has one. Sets built before
there were records aren't known, and that's said.
"""
from __future__ import annotations

import datetime
import re
from pathlib import Path
from typing import Dict, Iterator, List, Optional, Tuple

from . import layout as paths, past, records
from . import song_import as si

TIMES, FIRST = 6, 3             # how many times the table under an answer has, and how many show at once
TOPICS = {"mix": r"\bmix(?:es)?\b", "lyrics": r"\blyrics?\b|\b(?:one|two|three|1|2|3)[- ]lines?\b|\blayout\b|\bslides\b", "controller": r"\bcontrollers?\b",
          "tempo": r"\btempo\b|\bbpm\b", "arrangement": r"\barrangement\b|\bversion\b"}
_ASKS = re.compile(r"\W*(?:(?:so|ok|okay|and|hey|also|or)\W+)*(?:(?:do|can) you (?:know|remember|tell me)\W+)?(?:what|which|was|were|did|how)\b", re.I)
_BACK = re.compile(r"\blast (?:time|week|weekend|sunday|saturday|month|used|played|did)\b|\b(?:did|have) we (?:last |ever )?(?:used?|do|done|played?|have|had|run)\b|\bwe (?:last )?(?:used|did|played|had)\b", re.I)
_AHEAD = re.compile(r"\b(?:this (?:week|weekend|sunday|saturday)|next|tonight|tomorrow|now|make|change)\b", re.I)
_MORE = re.compile(r"\W*(?:and|what about|how about|before (?:that|then)|the time before)\b", re.I)
# who played what: the word said, what it's called in an answer, and how positions in Planning Center put it
PARTS = [(r"drum(?:s|mer)?|percussion(?:ist)?", "drums", r"drum|percussion|cajon"), (r"bass(?:ist| guitar)?", "bass", r"\bbass\b(?! vocal)"),
         (r"electric(?: guitars?)?|lead guitar", "electric guitar", r"elec|\be\.?g\b|lead g"), (r"acoustic(?: guitars?)?", "acoustic guitar", r"acou|\ba\.?g\b"),
         (r"guitars?|guitarist", "guitar", r"(?<!bass )guitar|gtr|elec|acou|\b[ea]\.?g\b"), (r"keys|keyboards?|piano|pianist|synth|organ", "keys", r"key|piano|synth|organ"),
         (r"strings|violin|viola|cello", "strings", r"string|violin|viola|cello"), (r"(?:sax(?:ophone)?|trumpet|trombone|horns?|brass)", "horns", r"sax|trumpet|trombone|horn|brass"),
         (r"monitors?", "monitors", r"monitor"), (r"sound|foh|front of house|audio|mixing", "sound", r"sound|foh|front of house|audio"),
         (r"lights|lighting", "lights", r"light"), (r"slides|propresenter|lyrics|graphics", "slides", r"pro ?p|slide|lyric|graphic|\bpro ?7|media"),
         (r"video|cameras?", "video", r"video|camera"), (r"tracks|playback|ableton", "tracks", r"track|playback|ableton"), (r"md|music director", "music director", r"\bmd\b|music director"),
         (r"band|team", "the team", "")]
_WHO = re.compile(r"\W*(?:(?:so|ok|okay|and|hey)\W+)*who(?:['’]s| all)?\b[^.?!]{0,25}?\b(?:play(?:ed|ing|s)?|was|were|ran|run|running|did|on|mixed|drummed)\b", re.I)
_seen: Dict[tuple, dict] = {}


def topics(text: str) -> List[str]:
    return [k for k, v in TOPICS.items() if re.search(v, text, re.I)]


def follows(text: str, looked: dict) -> bool:
    """Whether it goes on from the last question about the past: "and who played bass?", "what about the lyrics?"."""
    return bool(looked) and len(text.split()) < 9 and bool(_MORE.match(text))


def wanted(text: str, looked: dict) -> List[str]:
    """What of a past set is asked about ([]: nothing is). `looked`: the question about the past this one comes right after, if any."""
    from .chat import EARLIER
    about = topics(text)
    if _AHEAD.search(text):
        return []
    if about and _ASKS.match(text) and _BACK.search(text):
        return about
    if follows(text, looked):
        return about or (looked.get("about") or [] if EARLIER.search(text) else [])
    return []


def part_wanted(text: str, looked: dict) -> Optional[Tuple[str, Optional[re.Pattern]]]:
    """(what it's called, its positions) when they ask who was on a part in a past service: "who played drums last time we did this?"."""
    after = follows(text, looked)
    if _AHEAD.search(text) or not (_WHO.match(text) and (_BACK.search(text) or after) or after and looked.get("part") and not topics(text)):
        return None
    for said, label, are in PARTS:
        if re.search(rf"\b(?:{said})\b", text, re.I):
            return label, re.compile(are, re.I) if are else None
    from .chat import EARLIER
    if looked.get("part") and EARLIER.search(text):
        return next((label, re.compile(are, re.I) if are else None) for _, label, are in PARTS if label == looked["part"])
    return None


def team(root: Path, label: str, part: Optional[re.Pattern], song: str, title: str, here: str, before: str = "") -> Optional[dict]:
    """The same from the records, for when Planning Center can't be asked. None: no record has it."""
    from .cli import _loose_key
    got = []
    for kind, rec in _past(root, before or f"{datetime.date.today():%Y-%m-%d}"):
        if rec["people"] and (not here or kind == here) and any(s["folder"] == song or _loose_key(s["title"]) == _loose_key(title) for s in rec["songs"]):
            d = rec["service"]
            got.append({"at": past.day(d["dates"], d["date"]), "short": past.day(d["dates"], d["date"], True), "sort": d["date"] + "T00:00:00Z",
                        "team": [p for p in rec["people"] if p["status"] != "declined"]})
            if len(got) == FIRST:
                break
    if not got:
        return None
    told: dict = {"person": ""}
    out = past.on_part(title, label, part, got, "", bool(before), told, got[0]["sort"])
    return {**out, "text": out["text"] + " That’s from when the set was built, as Planning Center didn’t answer.", "looked": told}


def _used(folder: Path) -> Optional[dict]:
    """The record of the set a service was played from, reading no more of them than that takes."""
    for f in sorted((folder / records.FOLDER).glob("*.json"), key=lambda f: f.stem, reverse=True):
        try:
            k = (str(f), f.stat().st_mtime_ns)
        except OSError:
            continue
        if k not in _seen:
            got = records.read(f)
            _seen[k] = got and {"built_at": got["built_at"], "service": got["service"], "people": got.get("people") or [], "controller": (got.get("controller") or {}).get("name") or "",
                                "songs": [{x: s.get(x) for x in ("title", "folder", "arrangement", "bpm", "mix")} |
                                          {"lyrics": {x: s["lyrics"][x] for x in ("layout", "lines")} if s.get("lyrics") else None} for s in got["songs"]]}
        rec = _seen[k]
        if rec and records.used([rec]):
            return rec
    return None


def _past(root: Path, today: str) -> Iterator[Tuple[str, dict]]:
    """(the kind of service, its record) for every service that's over, latest first."""
    base = paths.services_dir(root)
    dirs = [d for t in (base.iterdir() if base.is_dir() else []) if t.is_dir() and t.name not in (paths.OLD, paths.DELETED) and not t.name.startswith(".")
            for d in t.iterdir() if (d / records.FOLDER).is_dir()]
    for d in sorted(dirs, key=lambda d: d.name, reverse=True):       # a service's folder starts with its date
        if re.match(r"\d{4}-\d\d-\d\d", d.name) and d.name[:10] >= today:
            continue
        rec = _used(d)
        if rec and max(rec["service"].get("days") or [rec["service"].get("date") or ""]) < today:
            yield d.parent.name, rec


def _db(v: float) -> str:
    return f"{v:+g} dB".replace("-", "−")


def _turned(mix: dict) -> str:
    """What a mix does, in words: "Drums off, Bass −3 dB"."""
    rows = [f"{k} off" if v.get("on") is False else f"{k} {_db(v['db'])}" for k, v in (mix.get("tracks") or {}).items()
            if (v.get("on") is False or v.get("db")) and not k.startswith(si.CUSTOM_MIX)]
    return ", ".join(rows[:6]) + (f" and {len(rows) - 6} more" if len(rows) > 6 else "")


def _mix(s: dict) -> str:
    m = s["mix"]
    return m["name"] or ("Made for that service" if m["from"] == "service" else "No mix")


def _lyrics(s: dict) -> str:
    got = s["lyrics"]
    if not got:
        return "None"
    n = got["lines"]
    return got["layout"] + (f" ({n} line{'' if n == 1 else 's'})" if n and not re.search(r"\blines?\b", got["layout"], re.I) else "")


def _say(s: dict, rec: dict, about: List[str]) -> str:
    """What was asked, for one song, as the rest of "All Hail had"."""
    m, got, out = s["mix"], s["lyrics"], []
    if "mix" in about:
        out.append({"service": "a mix made just for that service", "none": "no mix"}.get(m["from"]) or f"the “{m['name']}” mix" + (" (its default then)" if m["from"] == "default" else ""))
    if "lyrics" in about:
        out.append(f"{_lyrics(s)} lyrics" if got else "no lyrics")
    if "arrangement" in about:
        out.append(f"the “{s['arrangement']}” arrangement" if s["arrangement"] else "the whole song as its arrangement")
    if "tempo" in about:
        out.append(f"a tempo of {s['bpm']:g} BPM")
    if "controller" in about:
        out.append(rec["controller"] + " as the controller" if rec["controller"] else "no controller, only the keyboard")
    return past._names(out)


def answer(root: Path, about: List[str], song: str, title: str, here: str = "", before: str = "", today: str = "") -> dict:
    """{"text", "table", "looked"}. `song`: its folder in the Library ("": the service itself, for the controller). `here`: the kind of service
    they're in. `before`: only services before this day."""
    from .cli import _loose_key
    today = before or today or f"{datetime.date.today():%Y-%m-%d}"
    got: List[tuple] = []
    for kind, rec in _past(root, today):
        mine = [s for s in rec["songs"] if s["folder"] == song or _loose_key(s["title"]) == _loose_key(title)] if song or title else rec["songs"][:1]
        got += [(kind, rec, s) for s in mine]
        if len({id(r) for k, r, _ in got if not here or k == here}) >= TIMES:
            break
    there = [x for x in got if x[0] == here]
    first = f"I don’t have a set with {title} in {here}. In your other services: " if here and got and not there and title else ""
    got = there or got
    if not got:
        return {"text": f"I don’t have a record of {'a set with ' + title if title else 'a set'} from a service that’s over" + (" before that" if before else "") +
                        ". Bridgework keeps one each time it builds a Live set, so I only know about services built since it started doing that."}
    kind, rec, s = got[0]
    svc = rec["service"]
    day = lambda r, short=False: past.day(r["service"]["dates"], r["service"]["date"], short)
    on = day(rec) + (f" ({kind})" if not there else "")
    if title:
        text = f"{first}{'The time before that' if before else 'Last time'}, on {on}, {title} had {_say(s, rec, about)}."
    else:
        text = f"You used {rec['controller'] or 'no controller, only the keyboard,'} {'the time before that' if before else 'last time'}, on {on}."
    if title and "mix" in about and s["mix"]["name"]:
        folder = Path(root) / "Library" / s["folder"]
        mixes = {m["name"]: m["tracks"] for m in si.clean_mixes(si.load_settings(folder).get("mixes"))[0]}
        if s["mix"]["name"] not in mixes:
            text += " The song doesn’t have that mix any more."
        elif mixes[s["mix"]["name"]] != s["mix"]["tracks"]:
            text += " That mix has been changed since."
    kinds = len({k for k, _, _ in got}) > 1
    cols = ([("Mix", lambda r, x: _mix(x)), ("Lyrics", lambda r, x: _lyrics(x))] if title else []) + [("Controller", lambda r, x: r["controller"] or "Keyboard only")]
    cols += [("Arrangement", lambda r, x: x["arrangement"] or "Whole song")] * ("arrangement" in about and bool(title)) + [("BPM", lambda r, x: f"{x['bpm']:g}")] * ("tempo" in about and bool(title))
    did = _turned(s["mix"]) if title and "mix" in about else ""
    return {"text": text, "table": {"head": ["When", *(h for h, _ in cols)], "on": 0, "first": FIRST, "of": "times", "note": f"That mix: {did}." if did else "",
                                    "rows": [[day(r, True) + (f" · {k}" if kinds else ""), *(f(r, x) for _, f in cols)] for k, r, x in got]},
            "looked": {"title": title, "person": "", "about": about, "at": svc["date"] + "T00:00:00Z", "day": svc["date"]}}
