"""Two common versions of a song, asked for in the chat (chat.py): a tag, and a shorter one.

A tag starts at a section and plays through to the song's own ending. A shorter one leaves sections out. What to start from
and what to leave out depend on the song, so Bridgework asks unless it was said, and never picks for them. Both are new
arrangements: the one in use stays as it is.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import List, Optional, Tuple

from . import actions, chat, dynamics

NOT = re.compile(r"\b(mix|lyrics?|slides?|intro|pad|countdown|click|gap|(time|space|silence|pause) (between|after|before))\b|^\W*(what|which|how|does|is|are|who|when|why|did)\b(?! about\b)", re.I)
TAG = [re.compile(x, re.I) for x in (
    r"\b(as|for|into|like)\s+(a|an|the|our|my)\s+([\w-]+\s+){0,2}tag\b",
    r"\btag\s+(it|this|that|this song|the song)\b(?!\s+section)",
    r"\btag\s+(from|starting|version|arrangement)\b",
    r"\b(do|make|build|create|want|need|give|play|put together)\b[^,.]{0,15}\b(a|another|the)\s+([\w-]+\s+)?tag\s+(of|from|out of|version|for)\b")]
NO_TAG = re.compile(r"\b(no|without|skip|remove|cut|lose|drop|repeat|add)\b[^,.]{0,12}\btag\b|\btag\b[^,.]{0,20}\b(at|on|to|after)\s+the\s+end\b|\btwice\b|\b(two|three|2|3) times\b", re.I)
SHORT = re.compile(r"\b(shorter|shorten|trim|condense|tighten)\b|\btoo long\b|\bcut\s+(it|this|that|the song|[\w' ]{2,30}?)\s+(down|short|to\s+(about|around|under|like|roughly)?\s*(\d|a|one|two|three|four|five|six|seven|eight)\b)"
                   r"|\b(get|keep|bring|make|needs?|has|should|want)\b[^,.]{0,30}\b(under|below|down to|less than|to|about|around|be)\s+(about\s+|around\s+)?(\d+(:\d\d|\.\d+)?|one|two|three|four|five|six|seven|eight)( and a half)?[\s-]*(min(ute)?s?)\b"
                   r"|\b(take|cut|knock|shave)\b[^,.]{0,12}\b(a|\d+|one|two|half a|thirty)\s*(min(ute)?s?|sec(ond)?s?)\s+(off|out)\b", re.I)
ONLY = re.compile(r"\b((just|only)\s+(the|do|play|use)|nothing but|start(ing)?\s+(from|at|on|with)|from\s+the)\b", re.I)
# "from the first chorus straight to the bridge": both play, and what's between them doesn't
JUMP = re.compile(r"\b(?:straight|right|directly|skip\w*|jump\w*)\s+from\b([^,.]{3,40}?)\b(?:in)?to\b([^,.]*)|\bfrom\b([^,.]{3,40}?)\b(?:straight|right|directly)\s+(?:in)?to\b([^,.]*)", re.I)
STOP = re.compile(r"\b(stop|pause)\s+(before|ahead of)\b", re.I)
CALLED = re.compile(r"\b(?:call|name) it\s+[\"“']?([\w'’ -]{2,40})", re.I)
DROP = re.compile(r"\b(never ?mind|cancel|forget it|stop)\b", re.I)
WORDS = {"a": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8}


def _sections(text: str, title: str) -> List[re.Match]:
    t = dynamics._plain(CALLED.sub(" ", text), title)
    return [m for m in dynamics._said(t) if chat._kind(m.group(2)) != "Tag" or m.group(3)]


def wanted(text: str, title: str) -> str:
    """"tag", "shorter", or "" when a message asks for neither. `title`: the song it's about."""
    if NOT.search(text):
        return ""
    words = re.findall(r"[\w'’]+", title)               # "tag all hail": its first two words, or the one it has
    first = r"\W+".join(map(re.escape, words[:2]))
    if (any(x.search(text) for x in TAG) or first and re.search(rf"\btag\s+{first}(?!\w)", text, re.I)) and not NO_TAG.search(text):
        on = re.search(r"\b(?:use|with)\b(.*?)\bas\s+(?:a|the|our)\b", text, re.I)
        if len(_sections(text, title)) > 1 or on and _sections(on.group(1), title):
            return ""                                   # a tag put together from several sections, or a section used as one
        return "tag"
    return "shorter" if SHORT.search(text) and (JUMP.search(text) or not ONLY.search(text)) else ""


def _length(text: str, now: float) -> Optional[float]:
    """The length they asked for, in seconds: "about 4 minutes", "under 4:30", "a minute shorter"."""
    m = re.search(r"\b(\d{1,2}):(\d\d)\b", text)
    if m:
        return int(m.group(1)) * 60 + int(m.group(2))
    m = re.search(r"\b(half a|thirty|\d+(?:\.\d+)?|" + "|".join(WORDS) + r")( and a half)?[\s-]*(min|sec)", text, re.I)
    if not m:
        return None
    n = m.group(1).lower()
    n = .5 if n == "half a" else 30 if n == "thirty" else WORDS.get(n) or float(n)
    seconds = (n + (.5 if m.group(2) else 0)) * (60 if m.group(3).lower() == "min" else 1)
    return now - seconds if re.search(r"\b(off|by|shorter)\b", text[m.end():] + " " + text[:m.start()][-6:], re.I) else seconds


def _clock(seconds: float) -> str:
    n = max(0, round(seconds))
    return f"{n // 60}:{n % 60:02d}"


def _tempo(root: Path, use: dict, song: str, s) -> float:
    """What the song plays at in the service, else its own."""
    from . import app
    try:
        svc = actions._service(root, use.get("service") or "", exact=bool(use.get("service")))
        r = chat._row(app.plan_payload(root, svc["service_type_id"], svc["plan_id"]), {"song": song, "title": song}, use)
    except ValueError:
        r = None
    return (r or {}).get("bpm_override") or s.bpm


def go(root: Path, flow: dict, text: str, picked: List[dict], answer: bool) -> Tuple[Optional[dict], Optional[dict]]:
    """(what to say, the question that's then open). (None, None): this message isn't about it."""
    use, asked = flow["use"], flow.get("asked") if answer else None
    if asked and DROP.search(text):
        return {"text": "All right. Nothing was changed."}, None
    if not use.get("song"):
        return {"text": "Which song? Open it, or a service it’s in, and ask again."}, None
    song = chat.song_sections(root, use["song"])
    s = actions._read(actions._song_folder(root, song["song"]))
    each = s.numerator * 60 / _tempo(root, use, song["song"], s)         # seconds in a bar
    return (_tag if flow["about"] == "tag" else _shorter)(root, flow, use, text, picked, asked, song, s, each)


def _shown(change: dict) -> dict:
    return {"text": change["what"] + (" " + change["note"] if change.get("note") else ""), "change": dict(change, status="new")}


def _tag(root, flow, use, text, picked, asked, song, s, each) -> Tuple[Optional[dict], Optional[dict]]:
    have, title = song["sections"], song["title"]
    named = _sections(text, title)
    mine = [p["section"] - 1 for p in picked if p.get("song") in ("", None, song["song"]) and 0 < p["section"] <= len(have)]
    hits, sure = (mine[:1], True) if len(mine) == 1 else chat.meant_by(named[0], have) if named else ([], False)
    if asked and not named and not mine:
        return None, None
    ask = f"Where should the {title} tag start? It plays from there to the song’s own ending."
    if named and not hits:
        ask = f"{title} has no {named[0].group(0).strip().lower()}. " + ask
    if not (hits and (sure or len(hits) == 1)):
        among = hits or [i for i, x in enumerate(have) if i and chat._kind(re.split(r"[\s\d]", x["name"])[0]) not in ("Intro", "Ending", "Outro") or not i and not x["name"].lower().startswith("intro")]
        return ({"text": ask, "ask": [{"label": chat.play(have[i]["name"], [x["name"] for x in have]), "why": _clock(sum(x["bars"] for x in have[i:]) * each) + " to the end",
                 "send": [{"section": have[i]["section"], "name": have[i]["name"], "song": song["song"]}]} for i in among[:16]]}, dict(flow, asked="start"))
    at = hits[0]
    called = CALLED.search(flow["text"])
    return _shown(chat.propose(root, dict(use, copy=True), song["song"], called.group(1).strip() if called else f"Tag from {have[at]['name']}", sections=list(range(at + 1, len(have) + 1)),
                               stop_before=True if STOP.search(flow["text"]) else None)), None


def _shorter(root, flow, use, text, picked, asked, song, s, each) -> Tuple[Optional[dict], Optional[dict]]:
    title, have = song["title"], song["sections"]
    base, called = chat._playing(root, use, song["song"])
    rows = chat._order(s, base, have)
    bars = [x[1] for x in chat._bars(s, base, [x["name"] for x in have])[0]]
    if len(bars) != len(rows):
        bars = [have[r["at"]]["bars"] for r in rows]
    now = sum(bars) * each
    out, which = [], ""
    keep = re.search(r"\b(keep|not|don['’]?t|leave in|but)\b.*", text, re.I) if not asked else None        # "but keep the bridge"
    plain = dynamics._plain(CALLED.sub(" ", text[:keep.start()] if keep else text), title)
    jump = JUMP.search(plain)
    ends = [next(iter(dynamics._said(x)), None) for x in (jump.group(1) or jump.group(3), jump.group(2) or jump.group(4))] if jump else []
    if jump and all(ends):
        a, b = (dynamics._rows_meant(m, rows, True, picked) for m in ends)
        b = [i for i in b if not a or i > a[0]]
        for m, hit in zip(ends, (a, b)):
            if not hit:
                return {"text": f"What {title} plays now has no {m.group(0).strip().lower()}{'' if m is ends[0] else ' after ' + rows[a[0]]['name']}. It plays: {', '.join(r['name'] for r in rows)}. Nothing was changed."}, None
            which = which or (m.group(0).strip() if len(hit) > 1 else "")
        if not which:
            out = list(range(a[0] + 1, b[0]))
            if not out:
                return {"text": f"{title} already goes from {rows[a[0]]['name']} straight to {rows[b[0]]['name']}. Nothing was changed."}, None
        plain = plain[:jump.start()] + " " + plain[jump.start(2 if jump.group(2) else 4) + ends[1].end():]
    for m in dynamics._said(plain):
        exact = [i for i, r in enumerate(rows) if r["name"].lower() == m.group(0).strip().lower()]
        hit = dynamics._rows_meant(m, rows, picked=picked) if chat.chip(m, rows, picked) is not None else exact or dynamics._rows_meant(m, rows)
        if not hit:
            return {"text": f"What {title} plays now has no {m.group(0).strip().lower()}. It plays: {', '.join(r['name'] for r in rows)}. Nothing was changed."}, None
        every = re.search(r"\b(both|all|every|each)\b[\w\s]{0,12}$", plain[:m.start()], re.I)
        if len(hit) > 1 and not m.group(3) and not every:
            which = m.group(0).strip()                  # "a chorus", and it plays three
        else:
            out += hit
    nth = re.findall(r"#(\d+)\b", text) if asked else []        # from the buttons: the blocks themselves, as two can have one name
    out = [int(n) - 1 for n in nth if 0 < int(n) <= len(rows)] or sorted(set(out))
    if asked and not out and not which:
        return None, None
    if which or not out:
        target = flow.get("to") or _length(flow["text"], now)
        said = f"{title} is {_clock(now)} now. " + (f"It plays more than one {which.lower()}. " if which else "") + "Which sections should it leave out?"
        return ({"text": said, "cut": {"now": round(now), "to": round(target) if target and 0 < target < now else None,
                 "rows": [{"n": i + 1, "name": r["name"], "seconds": round(b * each, 2)} for i, (r, b) in enumerate(zip(rows, bars))]}}, dict(flow, asked="out", to=target))
    after = [r for i, r in enumerate(rows) if i not in out]
    if not after:
        return {"text": "That would leave nothing to play. Nothing was changed."}, None
    names, less = chat._and([rows[i]["name"] for i in out]), sum(bars[i] for i in out) * each
    wants = CALLED.search(flow["text"])
    return _shown(chat.propose(root, dict(use, copy=True), song["song"], wants.group(1).strip() if wants else "Shorter", part={
        "sections": [r["at"] + 1 for r in after], "sequence": chat._sequence_of(s, after), "short": f"Without {names}", "part": True, "start": called if base else "",
        "what": f"That’s without {names}, which makes it {_clock(now - less)} instead of {_clock(now)}. The rest plays as it does now"
                + (f", from the arrangement “{called}”." if called and base else ".")})), None
