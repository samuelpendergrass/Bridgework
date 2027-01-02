"""The regular arrangement of a song, asked for in the chat (chat.py): "use the regular version of All Hail".

That can be the one the church usually plays or the one Planning Center has for this service, so which is asked, with what's known:
the past services saved in Bridgework say what each played, and for the others Planning Center names the arrangement. The ones
read before are on this Mac (past.py). Reading the rest is slow, so that's only done when the person picks it.
"""
from __future__ import annotations

import datetime
import re
import urllib.error
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from . import actions, past, weekend
from . import planning_center as pc

LAST = 10                          # how many times it was played are counted, the latest ones
BACK = 60                          # how many past services of this kind to go through for them
ENOUGH = 3                         # times that say what's usual, when not every service was read
PLAIN = r"(?:regular|normal|usual|original|standard|default|typical)"
WANTED = re.compile(rf"\b(?:use|play|do|put|want|need|switch|change|go|back|try|load|give me)\b[^.?!]{{0,40}}?\b(?:the|our|its|to|a)\s+(?:{PLAIN}|planning center(?:['’]s)?|pco(?:['’]s)?)\s+(?:version|arrangement|one|order)\b"
                    rf"|^\W*(?:the\s+|our\s+)?(?:{PLAIN}|planning center(?:['’]s)?|pco(?:['’]s)?)\s+(?:version|arrangement|one)\b"
                    r"|\b(?:version|arrangement|one)\s+(?:that\s+|which\s+)?(?:we\s+(?:usually|normally|always)|(?:is\s+)?(?:from|in)\s+(?:planning center|pco)\b)", re.I)
NOT = re.compile(r"\b(?:but|except|with(?!\s+the\s+(?:regular|normal|usual))|without|add|new|another|instead of|based on|start(?:ing)? from|when|why|what|which)\b", re.I)      # more than that is asked
THEIRS = re.compile(r"\b(?:planning center|pco)\b", re.I)
LOOK = "Look through past services"
STOP = re.compile(r"\b(?:never ?mind|cancel|forget it|stop|neither)\b", re.I)


def wanted(text: str) -> bool:
    return bool(WANTED.search(text) and not NOT.search(text))


def _plain(name: str) -> str:
    """An arrangement's name without what says it was changed for one service."""
    name = " ".join(str(name or "").split())
    return name[:-len(weekend.TAG)] if name.endswith(weekend.TAG) else name


def _place(root: Path, use: dict) -> Tuple[dict, dict, dict]:
    """(the service, what it holds, the song's row in it)."""
    from . import app, chat
    got = chat.song_sections(root, use["song"])
    svc = actions._service(root, use.get("service") or "", exact=bool(use.get("service")))
    P = app.plan_payload(root, svc["service_type_id"], svc["plan_id"])
    row = chat._row(P, got, use)
    if row is None:
        raise ValueError(f"{got['title']} isn’t in {actions._say(svc)}, so there’s no arrangement to go back to there.")
    return svc, P, row


def played(root: Path, svc: dict, row: dict, look: bool, step=lambda *a, **k: None) -> Tuple[List[str], bool]:
    """(the arrangements it played in past services of this kind, latest first; whether there are more that weren't read)."""
    from . import app
    from .cli import _loose_key
    today, out = f"{datetime.date.today():%Y-%m-%d}", {}
    for s in app.saved_services(root):                      # what Bridgework played, which Planning Center may not know
        if s["service_type_id"] == svc["service_type_id"] and s["plan_id"] != svc["plan_id"] and max([*s["days"], s["date"]]) < today:
            for x in s["song_list"]:
                if x["folder"] == row["folder"]:
                    out[s["plan_id"]] = (s["date"], _plain(x["arrangement"]) or app.WHOLE)
    names = lambda: [n for _, n in sorted(out.values(), reverse=True)[:LAST]]
    if str(svc["plan_id"]).startswith("local") or not svc["service_type_id"]:
        return names(), False
    past.remember()
    try:
        client = pc.Client()
        step("Looking at your past services")
        plans = sorted(past._before(client, svc["service_type_id"], f"{datetime.datetime.now(datetime.timezone.utc):%Y-%m-%dT%H:%M:%SZ}"),
                       key=lambda p: p.sort_date, reverse=True)[:BACK]
        title, more, seen = row.get("song_name") or row["title"], False, 0
        with ThreadPoolExecutor(past.AT_ONCE) as pool:
            for i in range(0, len(plans), past.AT_ONCE):
                some = [p for p in plans[i:i + past.AT_ONCE] if p.id != svc["plan_id"]]
                if look:
                    step(f"Looking through past services, back to {some[-1].dates}" if some else "Looking at your past services", instead=True)
                    list(pool.map(lambda p: past.songs_in_plan(client, p.service_type_id, p.id, p.sort_date), some))
                for p in some:
                    if p.id in out:
                        seen += 1
                        continue
                    if p.id not in past._READ:
                        more = True
                        continue
                    for x in past._READ[p.id]:
                        x = dict(x, mine=bool(row.get("song_id")) and x["song_id"] == str(row["song_id"]) or _loose_key(x["title"]) in (_loose_key(title), _loose_key(row["title"])))
                        if x["mine"] and not past._tag(x, title):
                            out[p.id] = (p.sort_date, _plain(x["arrangement"]))
                            seen += 1
                            break
                if seen >= LAST:
                    break
        return names(), more
    except (pc.NotSignedIn, OSError, urllib.error.HTTPError):        # what's known here is still worth saying
        return names(), False
    finally:
        past.keep()


def _usual(names: List[str]) -> Tuple[str, int]:
    """(the one played most, how often). The latest one, when it's a tie."""
    names, n = [x for x in names if x], {}
    for x in names:
        n[x.lower()] = n.get(x.lower(), 0) + 1
    best = max(n.values(), default=0)
    return next(((x, best) for x in names if n[x.lower()] == best), ("", 0))


def _pick(root: Path, row: dict, name: str) -> Optional[dict]:
    """How to play an arrangement by this name: {"pick": what the service keeps for it, None for Planning Center's own, "sequence"}. None: it's gone."""
    from . import app
    saved = {a["name"].lower(): a for a in app.saved_arrangements(actions._library(root) / row["folder"])}
    theirs = row.get("pc") or {}
    if name.lower() == str(theirs.get("arrangement") or "").lower():
        return {"pick": None, "sequence": list(theirs.get("sequence") or [])}
    if name.lower() in saved:
        a = saved[name.lower()]
        return {"pick": {"name": a["name"], "sequence": a["sequence"], "library": True}, "sequence": a["sequence"]}
    if name == app.WHOLE or name in app.OLD_WHOLE:
        return {"pick": {"name": app.WHOLE, "sequence": []}, "sequence": []}
    try:
        a = next((a for a in pc.song_arrangements(pc.Client(), row["song_id"]) if a["name"].lower() == name.lower()), None) if row.get("song_id") else None
    except (pc.NotSignedIn, OSError, urllib.error.HTTPError):
        a = None
    return a and {"pick": {"name": a["name"], "sequence": a["sequence"]}, "sequence": a["sequence"]}


def _show(root: Path, use: dict, name: str, why: str) -> Tuple[dict, None]:
    """The change, for the person to apply."""
    from . import chat
    svc, P, row = _place(root, use)
    got, to = chat.song_sections(root, use["song"]), _pick(root, row, name)
    title, day = got["title"], chat._day(svc)
    if to is None:
        return {"text": f"I couldn’t find the arrangement “{name}” for {title} any more, so nothing was changed."}, None
    now = ((P["state"].get("songs") or {}).get(str(row["id"])) or {}).get("arrangement")
    if (now or None) == to["pick"]:
        return {"text": f"{title} already plays “{name}” on {day}. Nothing was changed."}, None
    s, labels = actions._read(actions._song_folder(root, got["song"])), [x["name"] for x in got["sections"]]
    try:
        then, seconds = chat._bars(s, to["sequence"], labels)
    except ValueError as e:
        return {"text": f"“{name}” doesn’t fit this recording of {title}: {e} Nothing was changed."}, None
    try:
        was, before = chat._bars(s, row.get("sequence") or [], labels)
    except ValueError:
        was, before = chat._bars(s, [], labels)
    at = s.bpm / (row.get("bpm_override") or s.bpm)
    return {"text": f"That’s “{name}”, {why}.", "change": {
        "song": got["song"], "title": title, "name": name, "existing": True, "sections": None, "sequence": to["sequence"], "pick": to["pick"], "saving": "", "short": why[0].upper() + why[1:],
        "what": f"That’s “{name}”, {why}.", "then": then, "now": was, "tempo": s.bpm, "seconds": round(seconds * at), "was_seconds": round(before * at), "now_name": row["arrangement"] or "Whole song",
        "used": True, "service": svc["folder"], "called": actions._say(svc), "day": day, "item": str(row["id"]), "st": svc["service_type_id"], "plan": svc["plan_id"],
        "stop_before": None, "follows": "", "status": "new"}}, None


def go(root: Path, flow: dict, text: str, answer: bool, step=lambda *a, **k: None) -> Tuple[Optional[dict], Optional[dict]]:
    """(what to say, the question that's then open). (None, None): this message isn't about it."""
    use, look = flow["use"], False
    if answer:
        if STOP.search(text):
            return {"text": "All right. Nothing was changed."}, None
        said, options = text.strip(" .!").lower(), flow["options"]
        hit = next((o for o in options if said in (o["label"].lower(), o["name"].lower())), None) or next(
            (o for o in options if o["name"] and re.search(rf"(?<!\w){re.escape(o['name'])}(?!\w)", text, re.I)), None)
        if not hit and len(text.split()) < 12:
            by = "theirs" if THEIRS.search(text) else "look" if re.search(r"\b(?:look|past|history|check|search)\b", text, re.I) else \
                "usual" if re.search(r"\b(?:usual|usually|normally|always|most)\b", text, re.I) else ""
            hit = next((o for o in options if by and by in o["is"]), None)
            if not hit and re.match(r"\W*(?:yes|yeah|yep|yup|sure|right|correct|ok(?:ay)?|that one|that['’]s (?:it|the one))\b", text, re.I):
                hit = options[0]
        if not hit:
            return None, None
        if "look" not in hit["is"]:
            return _show(root, use, hit["name"], hit["why"])
        look = True
    try:
        svc, _, row = _place(root, use)
    except ValueError as e:
        return {"text": str(e)}, None
    from . import chat
    title, day = chat.song_sections(root, use["song"])["title"], chat._day(svc)
    theirs = str((row.get("pc") or {}).get("arrangement") or "")
    has = f"the arrangement Planning Center has for {day}"
    if theirs and THEIRS.search(flow["text"]) and not answer:
        return _show(root, use, theirs, has)
    names, more = played(root, svc, row, look, step)
    usual, n = _usual(names)
    sure = usual and (not more or len(names) >= ENOUGH)
    of = f"{n} of the last {len(names)} times" if len(names) > 1 else "the last time"
    kind = svc["service_type"]
    options = []
    gone = sure and _pick(root, row, usual) is None
    if sure and not gone:
        both = usual.lower() == theirs.lower()
        options.append({"name": usual, "label": f"Use {usual}", "is": ["usual", "theirs"] if both else ["usual"], "why": f"played {of} in {kind}" + (f", and {has}" if both else "")})
    if theirs and not any("theirs" in o["is"] for o in options):
        options.append({"name": theirs, "label": f"Use {theirs}", "is": ["theirs"], "why": has})
    if more and not look and not sure:
        options.append({"name": "", "label": LOOK, "is": ["look"], "why": ""})
    one = options[0] if options else None
    if not one:
        return {"text": f"I don’t know which arrangement of {title} is the regular one: it has none in Planning Center, and I didn’t find it in past services."}, None
    if "usual" in one["is"]:
        say = f"For {title}, do you mean “{one['name']}”? You played it {of} in {kind}" + (f", and Planning Center has it for {day}." if "theirs" in one["is"] else f". Planning Center has “{theirs}” for {day}." if theirs else ".")
    elif one["is"] == ["look"]:
        say = f"I don’t know yet which arrangement of {title} you usually play. Should I look through past services?"
    else:
        say = ("" if not look else f"I didn’t find {title} in the {kind} services I looked through. " if not names else "") + f"For {title}, do you mean “{theirs}”, {has}?" + (
            " Or I can look through past services for the one you usually play." if len(options) > 1 else "")
    if gone:
        say = f"You usually play “{usual}” ({of} in {kind}), but I couldn’t find it with the song or in Planning Center. " + say
    return ({"text": say, "ask": [{"label": o["label"], "why": {"usual": "the one you usually play", "look": "slow the first time", "theirs": "from Planning Center"}[o["is"][0]], "send": [{"text": o["label"]}]} for o in options]},
            {"about": "regular", "use": use, "text": flow["text"], "options": options})
