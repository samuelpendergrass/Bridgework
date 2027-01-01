"""A section the song doesn't have there, asked for in the chat (chat.py): "add a turnaround after chorus 2".

It's made of one of the song's own sections, all of it or some of its bars. The section named after "after" is only the place, so
which one to use is asked unless it was said, and then how much of it. One that's instrumental has no vocals or lyrics.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import List, Optional, Tuple

from . import actions, arrange, borrow, chat, dynamics
from . import song_import as si

NEW = r"(turn\s?-?arounds?|ta|instrumentals?|inst|interlude|break\s?downs?|break|vamp|tag|section|part)"
QUIET = {"turnaround": "Turnaround", "ta": "Turnaround", "instrumental": "Instrumental", "inst": "Instrumental", "interlude": "Interlude", "breakdown": "Breakdown", "break": "Break"}
VERB = r"(?:add(?:ing)?|insert(?:ing)?|put(?:ting)?|throw(?:ing)?|stick(?:ing)?|drop(?:ping)?|need|want|do|have|play|go (?:in)?to|create|make|get|like|love|should be|there['’]?s|there is)"
ADD = re.compile(rf"\b({VERB})\b(?:\s+(?:in|me|us|to|have))*\s+(?:a|an|another|some|one more)\s+((?:[\w-]+\s+){{0,4}}?){NEW}\b(?!\s+(?:version|arrangement|mix|intro|of)\b)", re.I)
PLAIN = r"(?:(?:short|quick|little|long|new|\d+|bars?|of|" + "|".join(borrow.NUMBER) + r")[\s-]+)"
BARE = [re.compile(x, re.I) for x in (                   # "turnaround after chorus 2", "let's have 4 bars of instrumental after chorus 2"
    rf"^\W*(?:(?:and|then|ok(?:ay)?|maybe|how about|what about|also)\W+)*()(?:(?:a|an|another)\s+)?({PLAIN}{{0,4}}?){NEW}\s+(?=(?:right |straight )?(?:after|before|between|at the end)\b)",
    rf"\b({VERB})\s+({PLAIN}{{2,4}}){NEW}\s+(?=(?:right |straight )?(?:after|before|between|at the end)\b)")]
NOT = re.compile(r"\b(?:mix|pad|countdown|lyrics? (?:timing|slides?))\b|^\W*(?:what|which|how|does|is|are|who|when|why|did)\b(?! about\b)", re.I)
S = r"§(\d+)§"
AT = re.compile(rf"\b(right after|straight after|after|following|before|ahead of)\s+(?:the\s+)?{S}|\bbetween\s+(?:the\s+)?{S}\s+and\s+(?:the\s+)?{S}", re.I)
EDGE = re.compile(r"\b(?:at|to|on|for)\s+the\s+(?:very\s+)?(end|beginning|start|top)\b", re.I)
FROM = re.compile(rf"\b(?:using|use|with|from|of|made (?:of|from|out of)|based on|like|play(?:ing)?)\s+(?:[^§.,]{{0,40}}?\b(?:of|from|in)\s+)?(?:the\s+)?(?:(?:music|audio|chords|tracks?|band)\s+(?:of|from|in)\s+)?(?:the\s+)?{S}", re.I)
ALL = re.compile(r"\b(?:all|whole|entire|full|everything)\b", re.I)
STOP = re.compile(r"\b(?:never ?mind|cancel|forget it|stop)\b", re.I)


def _read(text: str, title: str) -> Tuple[str, List[re.Match]]:
    t = dynamics._plain(text, title)
    secs = [m for m in dynamics._said(t)]
    for i, m in reversed(list(enumerate(secs))):
        t = t[:m.start()] + f"§{i}§" + t[m.end():]
    return t, secs


def _span(text: str) -> Optional[dict]:
    """The bars some words mean (borrow.py's), or {"all"}."""
    m, k = borrow.RANGE.search(text), borrow.COUNT.search(text)
    return borrow._bars(m, True) if m else borrow._bars(k, False) if k else {"all": True} if ALL.search(text) else None


def _parts(text: str, title: str = "") -> Optional[dict]:
    """{"kind": what's added, "how"/"at": where, "src": the section it's made of, "take": how much of it}."""
    if NOT.search(text):
        return None
    plain = dynamics._plain(text, title)
    m = ADD.search(plain) or BARE[0].search(plain) or BARE[1].search(plain)
    if not m:
        return None
    t, secs = _read(plain[:m.start()] + " ¶ " + plain[m.end():], "")
    at, edge = AT.search(t), EDGE.search(t)
    if not (at or edge or re.match(r"add|insert", m.group(1), re.I)):
        return None
    word = re.sub(r"[\s-]", "", m.group(3).lower())
    word = word[:-1] if word.endswith("s") and word[:-1] in QUIET else word
    rest = t[:at.start()] + " " + t[at.end():] if at else t
    src = FROM.search(rest)
    where = (("before" if re.match("before|ahead", at.group(1), re.I) else "after", secs[int(at.group(2))]) if at.group(1) else ("after", secs[int(at.group(3))])) if at else \
        (("end" if edge.group(1).lower() == "end" else "start"), None) if edge else ("", None)
    return {"kind": QUIET.get(word) or ("" if word in ("section", "part") else word.capitalize()), "quiet": word in QUIET, "how": where[0], "at": where[1],
            "next": secs[int(at.group(4))] if at and at.group(4) else None,
            "src": secs[int(src.group(1))] if src else None, "take": _span(m.group(2) + " " + rest)}


def wanted(text: str, title: str = "") -> bool:
    return _parts(text, title) is not None


def _times(rows: List[dict]) -> List[dict]:
    """The blocks, told apart when one section plays more than once: "Chorus 2", then "Chorus 2 (2nd time)"."""
    if len({r["name"] for r in rows}) == len(rows):
        return rows
    seen: dict = {}
    out = []
    for r in rows:
        name = re.sub(r" \(\d+(?:nd|rd|th) time\)$", "", r["name"])
        k = seen[name] = seen.get(name, 0) + 1
        out.append(dict(r, name=name if k == 1 else f"{name} ({k}{ {2: 'nd', 3: 'rd'}.get(k, 'th')} time)"))
    return out


def go(root: Path, flow: dict, text: str, picked: List[dict], answer: bool) -> Tuple[Optional[dict], Optional[dict]]:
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
    rows = _times(chat._order(s, base, have))
    said = _parts(flow["text"], title)
    if said is None:
        return None, None
    if asked and _parts(text, title):
        return go(root, {"about": "add", "use": dict(use, text=text), "text": text}, text, picked, False)
    kind = said["kind"].lower() or "new section"
    a_kind = ("an " if kind[0] == "i" else "a ") + kind
    now = _read(text, title)[1] if asked else []
    button = lambda label, why="": {"label": label, "why": why, "send": [{"text": label}]}

    # where
    spot = flow.get("spot")
    if asked == "spot":
        edge = re.search(r"\b(end|beginning|start|top)\b", text, re.I)
        if not now and not edge:
            return None, None
        m, how = (now[0], "before" if re.search(r"\bbefore\b", text, re.I) else "after") if now else (None, "end" if edge.group(1).lower() == "end" else "start")
    else:
        m, how = said["at"], said["how"]
        here = [p for p in picked if p.get("song") in ("", None, song["song"])]
        if m is None and not how and not said["src"] and len(here) == 1:       # picked, without "after" just ahead of it
            m = next(iter(dynamics._said(here[0]["name"])), None)
            how = "before" if re.search(r"\bbefore\b", text, re.I) else "after"
    if spot is None:
        if how in ("end", "start"):
            spot = len(rows) if how == "end" else 0
        elif m is not None:
            hit = dynamics._rows_meant(m, rows, asked == "spot" or any(p["name"].lower().startswith(m.group(0).strip().lower()) for p in picked))
            if not hit:
                return {"text": f"What {title} plays now has no {m.group(0).strip().lower()}. It plays: {', '.join(r['name'] for r in rows)}. Nothing was changed."}, None
            if said["next"] is not None and asked != "spot":        # "between chorus and bridge": the one that has the other next to it
                then = dynamics._rows_meant(said["next"], rows, True)
                hit = [i for i in hit if i + 1 in then] or hit
            names = list(dict.fromkeys(rows[i]["name"] for i in hit))
            if len(names) > 1:
                return ({"text": f"{how.capitalize()} which {chat._kind(m.group(2)).lower()}?", "ask": [button(f"{how.capitalize()} {chat.play(n, names)}") for n in names[:10]]}, dict(flow, asked="spot"))
            spot = hit[0] + (how == "after")
        else:
            return ({"text": f"Where should the {kind} go?", "ask": [button(f"After {chat.play(n, [r['name'] for r in rows])}") for n in dict.fromkeys(r["name"] for r in rows[:-1])][:16]}, dict(flow, asked="spot"))
    flow = dict(flow, spot=spot)
    place = "at the beginning" if not spot else "at the end" if spot == len(rows) else f"after {chat.play(rows[spot - 1]['name'], [r['name'] for r in rows])}"

    # made of what
    at = flow.get("src")
    if at is None:
        src = now[0] if asked == "src" and now else None if asked == "src" else said["src"]
        mine = [p["section"] - 1 for p in picked if p.get("song") in ("", None, song["song"]) and 0 < p["section"] <= len(have)] if asked == "src" else []
        hits, sure = (mine, True) if len(mine) == 1 else chat.meant_by(src, have) if src else ([], True)
        if asked == "src" and not src and not mine:
            return None, None
        if src and not mine and src.group(3) and not sure:
            hits = [i for i in hits if re.search(rf"(?<!\d){src.group(3)}(?!\d)", have[i]["name"])]
        if src and not hits:
            return {"text": f"{title} has no {src.group(0).strip().lower()}. It has: {', '.join(x['name'] for x in have)}. Nothing was changed."}, None
        if not hits or not sure and len(hits) > 1:
            first = lambda i: chat._kind(re.split(r"[\s\d]", have[i]["name"])[0]) != said["kind"]           # its own turnaround leads
            among = hits or sorted(range(len(have)), key=first)
            return ({"text": f"Which section should the {kind} {place} use?",
                     "ask": [button(chat.play(have[i]["name"], [x["name"] for x in have]), chat._why(have[i], "", False)) for i in among[:16]]}, dict(flow, asked="src"))
        at = hits[0]
    flow = dict(flow, src=at)
    like, long = have[at]["name"], have[at]["bars"]

    # all of it, or some bars
    take = _span(text) if asked == "take" else said["take"]
    bare = borrow.BARE.fullmatch(text) if asked == "take" and not take else None
    if bare:
        take = {"from": (bare.group(1) or "first").lower(), "n": borrow.NUMBER.get(bare.group(2).lower()) or int(bare.group(2))}
    if asked == "take" and not take:
        return None, None
    if take and take.get("n") and not take.get("from") and "bar" not in take:          # "a 4 bar turnaround": which 4?
        if take["n"] == long:
            take = {"all": True}
        elif take["n"] < long:
            n = take["n"]
            return {"text": f"Which {n:g} bar{'' if n == 1 else 's'} of {like}?", "ask": [button(borrow._edge("first", n)), button(borrow._edge("last", n))]}, dict(flow, asked="take")
    if not take:
        some = [k for k in (2, 4, 8) if k < long][-2:]
        return ({"text": f"All of {like}, or only some of its bars?", "ask": [button(f"All {long:g} bars" if long != 1 else "All of it")]
                 + [button(borrow._edge("first", k)) for k in some] + [button(borrow._edge("last", k)) for k in some]}, dict(flow, asked="take"))
    n = long if take.get("all") else borrow._count(take["n"], long)
    start = 0 if take.get("all") else borrow._start(take, n, long)
    if start + n > long:
        return {"text": f"{like} is only {long:g} bar{'' if long == 1 else 's'}. Nothing was changed."}, None

    index, name = actions._sections(s)[at][0], said["kind"] or actions._sections(s)[at][1]
    item = {"name": name, "audio": index}
    if n != long:
        item["bars"] = int(n)
    if start:
        item = arrange.swap_bars(item, 0, int(n), index, int(start), vocals=not said["quiet"])
    if said["quiet"]:
        item.update(lyrics=-1, vocals=False)
    elif start:
        item["lyrics"] = -1                             # its slides would start from the section's first bar
    after = rows[:spot] + [{"item": item, "at": at}] + rows[spot:]
    part = like if n == long else f"{borrow._called(start, n, long)} of {like}"
    words = [f"That’s {a_kind} {place}, made of {'all ' + format(long, 'g') + ' bars of ' + like if n == long and long != 1 else part}."]
    if said["quiet"]:
        words.append("The vocals and lyrics are off in it." if any(si.is_vocal(x) for x in actions.mix_tracks(s)) else
                     "It has no lyrics. The song has no vocal track of its own, so any singing that’s in its audio still plays.")
    elif start:
        words.append("It has no lyric slides, as it doesn’t start at the section’s beginning.")
    words.append("The rest plays as it does now" + (f", from the arrangement “{called}”." if called and base else "."))
    change = chat.propose(root, use, song["song"], f"With {a_kind}" if said["kind"] else f"With more {like}", part={
        "sections": [r["at"] + 1 for r in after], "sequence": chat._sequence_of(s, after), "what": " ".join(words),
        "short": f"{said['kind'] or 'New section'} {place}, from {part}", "part": True, "start": called if base else ""})
    return {"text": change["what"] + (" " + change["note"] if change.get("note") else ""), "change": dict(change, status="new")}, None
