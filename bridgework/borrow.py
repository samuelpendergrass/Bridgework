"""A few bars of one section played in another, asked for in the chat (chat.py): "use the first 4 bars of pre ch 2 for pre ch 1".

Only those bars change: the section keeps its length, its lyrics and the rest of its own audio. What wasn't said and can't be
taken for granted is asked: which section, how many bars, and where they go when they aren't the first ones.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import List, Optional, Tuple

from . import actions, arrange, chat, dynamics

NUMBER = {"a": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "twelve": 12, "sixteen": 16}
N = r"(?:\d{1,2}|" + "|".join(NUMBER) + ")"
RANGE = re.compile(rf"\b(?:bars?|measures?)\s+(\d{{1,2}})(?:\s*(?:-|–|to|through|thru|and)\s*(\d{{1,2}}))?(?!\w)", re.I)
COUNT = re.compile(rf"\b(?:(first|opening|last|final|next)\s+)?({N})[\s-]*(?:bars?|measures?)\b|\b(first|opening|last|final)\s+(?:bar|measure)\b|\b(first|second|last)\s+(half)\b", re.I)
BARE = re.compile(rf"\W*(?:just\s+)?(?:the\s+)?(?:(first|last)\s+)?({N})\W*", re.I)       # "4", "the first 4": an answer
SOME = re.compile(r"\b(?:(?:a few|a couple(?: of)?|some(?: of the)?|the)\s+)?(?:bars|measures)\b", re.I)
NOT = re.compile(r"\b(?:mix|lyrics? (?:timing|slides?)|pad|countdown|click|only|between)\b|^\W*(?:what|which|how|does|is|are|who|when|why|did)\b(?! about\b)", re.I)
FILL = re.compile(r"\b(?:repeat(?:ed|ing|s)?|loop(?:ed|ing|s)?|fill(?:ing|s)?|over and over)\b", re.I)
NO_FILL = re.compile(r"\b(?:no|not|don['’]?t|without)\b[^,.]{0,12}\b(?:repeat|loop|fill)", re.I)
VOCALS = re.compile(r"\b(?:with|keep|leave|include|including|and)\s+(?:\w+\s+){0,2}vocals?\b(?!\s+(?:off|out|muted))|\bvocals?\s+(?:on|too|as well)\b", re.I)
NO_VOCALS = re.compile(r"\b(?:no|without|mute|minus)\s+(?:\w+\s+){0,2}vocals?\b|\bvocals?\s+(?:off|out|muted)\b", re.I)
STOP = re.compile(r"\b(?:never ?mind|cancel|forget it|stop)\b", re.I)

# a message is read as §0§ for a section and ¤0¤ for bars, so what's left is how they're joined
S, B = r"§(\d+)§", r"¤(\d+)¤"
OF = rf"{B}\s+(?:\w+\s+)?(?:of|from|in|out of)\s+(?:(?:the|a|an)\s+)?{S}|{S}\s+(?:own\s+)?{B}|{S}\s+(?:from|starting (?:at|on|from)|at|,)\s*{B}"
SPAN = rf"(?:{OF}|{S})"                                 # seven groups: bars and section each way round, or the section alone
SMALL = r"(?:(?:the|a|an|in|just|me|my|over|out|up|audio|music|sound|band|tracks?|dynamics|feel|energy|from|of|same)\s+)*"
TAKES = r"(?:use|using|pull|pulling|take|taking|borrow|borrowing|grab|grabbing|copy|copying|steal|put|putting|bring|move|moving|apply|want|swap in|drop in|play|lay)"
GETS = r"(?:use|uses|play|plays|be|have|has|get|gets|borrow|borrows|take|takes|sound like|sounds like|match|matches|with)"
ONTO = r"(?:for|fro|on|onto|on to|in|into|over|under|to|as)"
FILLER = r"(?:(?!\b(?:then|before|after|followed|instead|stop|end)\b)[^§¤.]){0,60}?"
WAYS = [(re.compile(x, re.I), flip) for x, flip in (
    (rf"\b(?:replace|swap|change|switch)\s+(?:out\s+)?{SMALL}{SPAN}\s+(?:\w+\s+)?(?:with|for|to)\s+{SMALL}{SPAN}", True),
    (rf"\b{ONTO}\s+{SMALL}{SPAN}\s*,?\s*(?:can you\s+|could you\s+|please\s+|let['’]?s\s+|i want to\s+)?{TAKES}\s+{SMALL}{SPAN}", True),
    (rf"{SPAN}\s+(?:should|to|could|can|needs to|)\s*{GETS}\s+{SMALL}{SPAN}", True),
    (rf"\b{TAKES}\s+{SMALL}{SPAN}{FILLER}\b{ONTO}\s+{SMALL}{SPAN}", False))]
ALONE = re.compile(rf"\b(?:pull|borrow|grab|copy|steal)\s+{SMALL}{SPAN}", re.I)


def _bars(m: re.Match, span: bool) -> dict:
    """What bars some words mean: {"from": "first"/"last"/"" , "n"} or {"bar", "n"}; n is None when they didn't say how many."""
    if span:
        a, b = int(m.group(1)), int(m.group(2) or m.group(1))
        return {"bar": a, "n": max(1, b - a + 1)}
    edge = (m.group(1) or m.group(3) or m.group(4) or "").lower()
    n = "half" if m.group(5) else 1 if m.group(3) else NUMBER.get(m.group(2).lower()) or int(m.group(2))
    return {"from": "last" if edge in ("last", "final", "second") else "first" if edge in ("first", "opening") else "", "n": n}


def _read(text: str, title: str) -> Tuple[str, List[re.Match], List[dict]]:
    """(the message with its sections and bars marked, the sections, the bars)."""
    t = dynamics._plain(text, title)
    spans, secs = [], []
    found: List[Tuple[int, int, str]] = []
    for rx, kind in ((RANGE, "range"), (COUNT, "count"), (SOME, "some")):
        for m in rx.finditer(t):
            if all(m.end() <= a or m.start() >= b for a, b, _ in found):
                found.append((m.start(), m.end(), f"¤{len(spans)}¤"))
                spans.append({"from": "", "n": None} if kind == "some" else _bars(m, kind == "range"))
    for m in dynamics._said(t):
        if all(m.end() <= a or m.start() >= b for a, b, _ in found):
            found.append((m.start(), m.end(), f" §{len(secs)}§ "))
            secs.append(m)
    for a, b, mark in sorted(found, reverse=True):
        t = t[:a] + mark + t[b:]
    return re.sub(r"\s+", " ", t).strip(), secs, spans


def _end(g: Tuple) -> Tuple[int, Optional[int]]:
    """(section, bars) of a SPAN's seven groups."""
    if g[0]:
        return int(g[1]), int(g[0])
    if g[2]:
        return int(g[2]), int(g[3])
    if g[4]:
        return int(g[4]), int(g[5])
    return int(g[6]), None


def _parts(text: str, title: str = "") -> Optional[dict]:
    """{"src", "take", "to": [...], "place"}: the section the bars come from, which bars, the sections they're for and where there."""
    if NOT.search(text):
        return None
    t, secs, spans = _read(text, title)
    if not secs or not spans:
        return None
    for rx, flip in WAYS:
        m = rx.search(t)
        if not m:
            continue
        g = m.groups()
        src, to = (_end(g[7:]), _end(g[:7])) if flip else (_end(g[:7]), _end(g[7:]))
        if src[1] is None and to[1] is None:
            continue
        more = [int(x) for x in re.findall(S, (re.match(rf"(?:\s*(?:,\s*and|,|and|&|\+)\s*(?:the\s+)?{S})+", t[m.end():]) or [""])[0])] if not flip else []
        return {"src": secs[src[0]], "take": spans[src[1]] if src[1] is not None else None,
                "to": [secs[i] for i in [to[0], *more]], "place": spans[to[1]] if to[1] is not None else None}
    m = ALONE.search(t)
    if m and len(secs) == 1:
        i, b = _end(m.groups())
        if b is not None:
            return {"src": secs[i], "take": spans[b], "to": [], "place": None}
    return None


def wanted(text: str, title: str = "") -> bool:
    """Whether a message asks for some bars of a section in another."""
    return _parts(text, title) is not None


def _count(n, length: float) -> float:
    return max(1, length // 2) if n == "half" else n


def _start(b: dict, n: float, length: float) -> Optional[float]:
    """The bar `b` starts at, from 0. None: they didn't say."""
    return b["bar"] - 1 if "bar" in b else {"first": 0, "last": max(0, int(length - n))}.get(b["from"])


def _called(at: float, n: float, length: float) -> str:
    bars = "bar" if n == 1 else f"{n:g} bars"
    if at == 0:
        return f"the first {bars}"
    if at + n == length:
        return f"the last {bars}"
    return f"bar {at + 1:g}" if n == 1 else f"bars {at + 1:g} to {at + n:g}"


def _edge(which: str, n: float) -> str:
    return f"The {which} bar" if n == 1 else f"The {which} {n:g} bars"


def _button(label: str, why: str = "") -> dict:
    return {"label": label, "why": why, "send": [{"text": label}]}


def go(root: Path, flow: dict, text: str, answer: bool) -> Tuple[Optional[dict], Optional[dict]]:
    """(what to say, the question that's then open). (None, None): this message isn't about it."""
    use, asked = flow["use"], flow.get("asked") if answer else None
    if asked and STOP.search(text):
        return {"text": "All right. Nothing was changed."}, None
    if not use.get("song"):
        return {"text": "Which song? Open it, or a service it’s in, and ask again."}, None
    song = chat.song_sections(root, use["song"])
    have, title = song["sections"], song["title"]
    s = actions._read(actions._song_folder(root, song["song"]))
    base, called = chat._playing(root, use, song["song"])
    rows = chat._order(s, base, have)
    lengths = [x[1] for x in chat._bars(s, base, [x["name"] for x in have])[0]]
    if len(lengths) != len(rows):
        lengths = [have[r["at"]]["bars"] for r in rows]
    said = _parts(flow["text"], title)
    if said is None:
        return None, None
    _, secs, spans = _read(text, title) if asked else ("", [], [])
    if asked and _parts(text, title):                   # they said it all again, another way
        return go(root, {"about": "borrow", "use": dict(use, picked=use.get("now") or []), "text": text}, text, False)
    got = dict(flow.get("got") or {})
    if asked and "got" in flow:
        if asked in ("src", "to") and secs:
            got[asked] = text
            if asked == "to":
                got["chips"] = use.get("now") or []
        elif asked in ("take", "place") and spans and spans[0]["n"]:
            got[asked] = spans[0]
        elif asked in ("take", "place") and BARE.fullmatch(text):
            edge, n = BARE.fullmatch(text).groups()
            got[asked] = {"from": (edge or "first").lower(), "n": NUMBER.get(n.lower()) or int(n)}
        else:
            return None, None

    def wait(key: str, words: str, buttons: List[dict]) -> Tuple[dict, dict]:
        return {"text": words, "ask": buttons}, dict(flow, asked=key, got=got)

    # the section they come from
    m = next(iter(dynamics._said(got["src"])), said["src"]) if got.get("src") else said["src"]
    hits, sure = chat.meant_by(m, have)
    if m.group(3) and not sure:
        hits = [i for i in hits if re.search(rf"(?<!\d){m.group(3)}(?!\d)", have[i]["name"])]
    if not hits:
        return {"text": f"{title} has no {m.group(0).strip().lower()}. It has: {', '.join(x['name'] for x in have)}. Nothing was changed."}, None
    if not sure and len(hits) > 1 and not got.get("src"):
        return wait("src", f"Which {chat._kind(m.group(2)).lower()} should the bars come from?", [_button(chat.play(have[i]["name"], [x["name"] for x in have]), chat._why(have[i], "", False)) for i in hits[:10]])
    at = hits[0]
    like, long = have[at]["name"], have[at]["bars"]

    # the sections they're for: every time one plays, when it's named with its number
    places: List[int] = []
    for w in ([x for x in dynamics._said(dynamics._plain(got["to"], title))] if got.get("to") else said["to"]):
        hit = dynamics._rows_meant(w, rows, bool(got.get("to")), got.get("chips") or [] if got.get("to") else use.get("picked") or [])
        if not hit:
            return {"text": f"What {title} plays now has no {w.group(0).strip().lower()}. It plays: {', '.join(r['name'] for r in rows)}. Nothing was changed."}, None
        if len(hit) > 1 and not w.group(3) and not w.group(1) and not re.search(rf"\b(?:both|all|every|each)\b[\w\s]{{0,12}}\b{re.escape(w.group(2))}", flow["text"], re.I):
            return wait("to", f"Which {chat._kind(w.group(2)).lower()} should play them?", [_button(n) for n in dict.fromkeys(chat.play(rows[i]["name"], [r["name"] for r in rows]) for i in hit[:10])])
        places += hit
    if not places:
        kind = chat._kind(re.split(r"[\s\d]", like)[0])
        among = [i for i in dynamics._of(kind, rows) if rows[i]["at"] != at] or [i for i, r in enumerate(rows) if r["at"] != at]
        return wait("to", f"Which section should play bars from {like}?", [_button(n) for n in dict.fromkeys(chat.play(rows[i]["name"], [r["name"] for r in rows]) for i in among[:10])])
    places = sorted(set(places))
    room = min(lengths[i] for i in places)
    names = chat._and(list(dict.fromkeys(rows[i]["name"] for i in places)))

    # which bars, and where they go
    take, place = got.get("take") or said["take"], got.get("place") or said["place"]
    n = (take or {}).get("n") or (place or {}).get("n")
    if not n:
        return wait("take", f"How many bars of {like} should {names} play? It’s {long:g} bars.",
                    [_button(_edge("first", k)) for k in (1, 2, 4, 8) if k <= min(long, room)][-3:] + [_button(_edge("last", k)) for k in (2, 4) if k < min(long, room)])
    n = _count(n, long if (take or {}).get("n") else room)
    if n > long or take and "bar" in take and take["bar"] - 1 + n > long:
        return {"text": f"{like} is only {long:g} bar{'' if long == 1 else 's'}. Nothing was changed."}, None
    start = _start(take, n, long) if take and take.get("n") else _start(place, n, long) if place else None
    if start is None:
        return wait("take", f"Which {n:g} bar{'' if n == 1 else 's'} of {like}?", [_button(_edge("first", n)), _button(_edge("last", n))])
    fill = bool(FILL.search(flow["text"]) or asked and FILL.search(text)) and not NO_FILL.search(flow["text"])
    to = {i: _start(place, _count(place["n"], lengths[i]) if place.get("n") else n, lengths[i]) for i in places} if place else {}
    if not to or None in to.values():
        if start and not fill and n < room:             # not their first bars: nobody can know where they'd go
            same = [f"Bar{'s' if n > 1 else ''} {start + 1:g}" + (f" to {start + n:g}" if n > 1 else "")] if start + n < room else []
            return wait("place", f"Where in {names} should they go?", [_button(x) for x in [_edge("first", n), *same, _edge("last", n)]])
        to = {i: 0 for i in places}
    if any(to[i] >= lengths[i] for i in places):
        return {"text": f"{names} {'is' if len(places) == 1 else 'are'} only {room:g} bars. Nothing was changed."}, None
    vocals = bool(VOCALS.search(flow["text"])) and not NO_VOCALS.search(flow["text"])
    have_ = actions._sections(s)
    after = list(rows)
    cut = False
    for i in places:
        was = rows[i]["item"]
        block = dict(was) if isinstance(was, dict) else {"name": was or have_[rows[i]["at"]][1]}
        fits = min(n, lengths[i] - to[i])
        cut = cut or fits < n
        after[i] = dict(rows[i], item=arrange.swap_bars(block, int(to[i]), int(fits), have_[at][0], int(start), int(lengths[i]) if fill else 0, vocals))
    i, one = places[0], len(places) == 1
    fits = min(n, lengths[i] - to[i])
    whole = fits == lengths[i]
    words = [f"{names[0].upper() + names[1:]} {'plays' if one else 'play'} {_called(start, fits if cut else n, long)} of {like}"
             + (", repeated to the end." if fill and not whole else "." if whole or to[i] == 0 else f" in {_called(to[i], fits, lengths[i])}.")]
    words.append(f"{'It keeps its' if one else 'They keep their'} length and lyrics" + ("" if whole or fill and to[i] == 0 else f", and the other bars stay {'its' if one else 'their'} own") + ".")
    if cut:
        words.append(f"Only {fits:g} fit.")
    words.append("The borrowed vocals play too." if vocals else "Vocals are off in those bars.")
    if called and base:
        words.append(f"The rest is the arrangement “{called}”.")
    change = chat.propose(root, use, song["song"], f"Bars from {like}", part={
        "sections": [r["at"] + 1 for r in after], "sequence": chat._sequence_of(s, after), "what": " ".join(words),
        "short": f"{names} with {_called(start, n, long)} of {like}", "part": True, "start": called if base else ""})
    return {"text": change["what"] + (" " + change["note"] if change.get("note") else ""), "change": dict(change, status="new")}, None
