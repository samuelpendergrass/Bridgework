"""A section made instrumental, asked for in the chat (chat.py): "make the first bridge an instrumental".

It can play another section's audio, or keep its own music with the vocals and lyrics off. Both are common, so Bridgework asks
unless it was said. "The instrumental" is the song's own Instrumental, which is a different request.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import List, Optional, Tuple

from . import actions, chat, dynamics
from . import song_import as si

S = r"§(\d+)§"
SOME = rf"{S}(?:\s*(?:,\s*and|,|and|&|\+)\s*(?:the\s+)?{S})*"
WORD = r"(?:(?:a|an|just|fully|purely|all|completely)\s+)*(?:\w+\s+)?instrumentals?\b"
WAYS = [re.compile(x, re.I) for x in (
    rf"\b(?:make|turn|change|do|have|want|need|keep|play|let|convert|switch|replace|run)\b[^§.]{{0,25}}?{SOME}\s*(?:(?:to|be|being|into|in|as|with|should|go)\s+)*(?!the\b|\w+\s+the\b){WORD}",
    rf"{SOME}\s+(?:(?:should|could|can|needs? to|has to|to|will)\s+)?(?:be|is|as|go|goes)\s+{WORD}",
    rf"(?<!the )\binstrumental\s+(?:version\s+(?:of|for)\s+)?(?:the\s+)?{SOME}")]
# "no vocals on the first bridge": its own music, but the lyrics may be wanted for people to sing from
VOICES = r"(?:the\s+)?(?:vocals?|singing|singers?)(?:\s*(?:,|and|&|or)\s*(?:the\s+)?lyrics)?"
SILENT = [re.compile(x, re.I) for x in (
    rf"\b(?:no|without|mute|drop|cut|kill|lose|remove|turn off|take out)\s+{VOICES}\s+(?:off\s+|out\s+)?(?:on|in|for|from|during|under|of)\s+(?:the\s+)?{SOME}",
    rf"\b(?:turn|take|pull|drop|leave|cut)\s+{VOICES}\s+(?:off|out)\s+(?:on|in|for|from|during|of)\s+(?:the\s+)?{SOME}",
    rf"{SOME}\s+(?:with no|without(?:\s+the)?|(?:should have|has|have) no)\s+{VOICES}", rf"{SOME}\s+with\s+{VOICES}\s+(?:off|out|muted)\b")]
NOT = re.compile(r"^\W*(?:what|which|how|does|is|are|who|when|why|did)\b(?! about\b)|\b(?:mix|intro|pad|countdown)\b|\b(?:add|skip|cut|remove|drop|leave out|after|before)\b[^,.]{0,12}\binstrumental", re.I)
OWN = re.compile(r"\b(?:own|itself|same (?:music|audio|tracks?|band)|keep (?:the|its) (?:music|audio|tracks?|band)|(?:turn|switch|take|mute|drop|cut|lose|no|without|kill)\b[^,.§]{0,20}\b(?:lyrics?|vocals?|words|singing)|(?:lyrics?|vocals?|words) (?:off|out))\b", re.I)
OTHER = re.compile(r"\b(?:another|different|other|else)\b", re.I)
FROM = re.compile(rf"\b(?:using|use|with|from|over|on|by playing|play|like|of)\s+(?:the\s+)?(?:(?:audio|music|tracks?|band)\s+(?:from|of|in)\s+)?(?:the\s+)?{S}", re.I)
STOP = re.compile(r"\b(?:never ?mind|cancel|forget it)\b", re.I)


def _parts(text: str, title: str = "") -> Optional[dict]:
    """{"to": the sections it's for, "all": whether that's every one of a kind, "src": whose audio, "own": its own music}."""
    if NOT.search(text):
        return None
    t, secs = _read(text, title)
    for rx in SILENT if not re.search(r"\binstrumentals?\b|\b(?:borrow|dynamics|bars?|from\s+§)", t, re.I) else ():
        m = rx.search(t)
        if m and not FROM.search(t[m.end():]):
            return {"to": [secs[int(x)] for x in re.findall(S, m.group(0))], "src": None, "own": True, "voices": not re.search(r"\blyrics?\b", t, re.I),
                    "all": bool(re.search(r"\b(?:both|all|every|each)\b[\w\s]{0,12}§", m.group(0), re.I))}
    for rx in WAYS:
        m = rx.search(t)
        if m:
            to = [int(x) for x in re.findall(S, m.group(0))]
            rest = t[:m.start()] + " | " + t[m.end():]
            src = FROM.search(rest)
            return {"to": [secs[i] for i in to], "src": secs[int(src.group(1))] if src else None, "own": bool(OWN.search(rest)),
                    "all": bool(re.search(r"\b(?:both|all|every|each)\b[\w\s]{0,12}§", m.group(0), re.I))}
    return None


def _read(text: str, title: str) -> Tuple[str, List[re.Match]]:
    t = re.sub(r"\b(verse|chorus|bridge|pre-chorus)e?s\b(?!\s?\d)", r"\1", dynamics._plain(text, title), flags=re.I)
    secs = [m for m in dynamics._said(t) if chat._kind(m.group(2)) != "Instrumental" or m.group(3)]
    for i, m in reversed(list(enumerate(secs))):
        t = t[:m.start()] + f"§{i}§" + t[chat.name_end(m):]
    return t, secs


def wanted(text: str, title: str = "") -> bool:
    return _parts(text, title) is not None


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
    rows = chat._order(s, base, have)
    said = _parts(flow["text"], title)
    if said is None or asked and _parts(text, title):
        return (None, None) if said is None else go(root, {"about": "instrumental", "use": dict(use, text=text, picked=use.get("now") or []), "text": text}, text, picked, False)
    got = {k: flow[k] for k in ("places", "own", "other") if k in flow}
    now = _read(text, title)[1] if asked else []
    if asked and not now:                               # "the instrumental" is a fine answer for whose audio
        now = [m for m in dynamics._said(dynamics._plain(text, title))]

    def button(label: str, why: str = "") -> dict:
        return {"label": label, "why": why, "send": [{"text": label}]}

    # which of what it plays now
    places: List[int] = list(got.get("places") or [])
    if not places:
        every = said["all"] or asked == "to" and bool(re.search(r"\b(?:both|all|every|each)\b", text, re.I))
        for m in (now if asked == "to" and now else said["to"]):
            hit = dynamics._rows_meant(m, rows, asked == "to", use.get("now" if asked == "to" and now else "picked") or [])
            if not hit:
                return {"text": f"What {title} plays now has no {m.group(0).strip().lower()}. It plays: {', '.join(r['name'] for r in rows)}. Nothing was changed."}, None
            if len(hit) > 1 and not m.group(1) and not m.group(3) and not every:
                if asked == "to":
                    return None, None
                names = list(dict.fromkeys(rows[i]["name"] for i in hit))
                if len(names) > 1:
                    return ({"text": f"Which {chat._kind(m.group(2)).lower()} should be instrumental?",
                             "ask": [button(chat.play(n, names)) for n in names[:10]] + [button("Both" if len(names) == 2 else "All of them")]}, dict(flow, asked="to"))
            places += hit
        places = sorted(set(places))
    names = list(dict.fromkeys(rows[i]["name"] for i in places))
    one = len(names) == 1
    flow = dict(flow, places=places)

    # its own music, or another section's
    src, own = said["src"], said["own"]
    at = None
    if asked in ("how", "src"):
        own = bool(OWN.search(text)) and not now
        src = now[0] if now else None
        if not own and not src and not (asked == "how" and OTHER.search(text)):
            return None, None
        if not own and not src:
            among = [i for i in range(len(have)) if not any(rows[p]["at"] == i for p in places)]
            return ({"text": f"Whose audio should {chat._and(names)} play?",
                     "ask": [button(chat.play(have[i]["name"], [x["name"] for x in have]), chat._why(have[i], "", False)) for i in among[:16]]}, dict(flow, asked="src"))
        mine = [p["section"] - 1 for p in picked if p.get("song") in ("", None, song["song"]) and 0 < p["section"] <= len(have)]
        at = mine[0] if len(mine) == 1 else None
    if not own and not src:
        return ({"text": f"Should {chat._and(names)} use another section’s audio, or keep {'its' if one else 'their'} own music with the vocals and lyrics off?",
                 "ask": [button("Another section’s audio"), button("Its own music" if one else "Their own music")]}, dict(flow, asked="how"))
    if src and at is None:
        hits, sure = chat.meant_by(src, have)
        if src.group(3) and not sure:
            hits = [i for i in hits if re.search(rf"(?<!\d){src.group(3)}(?!\d)", have[i]["name"])]
        if not hits:
            return {"text": f"{title} has no {src.group(0).strip().lower()}. It has: {', '.join(x['name'] for x in have)}. Nothing was changed."}, None
        if not sure and len(hits) > 1:
            return ({"text": f"Which {chat._kind(src.group(2)).lower()}’s audio?", "ask": [button(chat.play(have[i]["name"], [x["name"] for x in have]), chat._why(have[i], "", False)) for i in hits[:10]]}, dict(flow, asked="src"))
        at = hits[0]

    words_on = False
    if said.get("voices") and at is None:               # singers out, but people may still be singing
        keep = re.search(r"\b(?:keep|stay|leave|on|yes)\b", text, re.I) if asked == "lyrics" else None
        if asked == "lyrics" and not keep and not re.search(r"\b(?:off|no|too|both|out)\b", text, re.I):
            return None, None
        if asked != "lyrics":
            return ({"text": f"With the vocals off in {chat._and(names)}, should the lyrics stay up so people can sing, or go off too?",
                     "ask": [button("Keep the lyrics"), button("Lyrics off too")]}, dict(flow, asked="lyrics"))
        words_on = bool(keep)
    secs, after = actions._sections(s), list(rows)
    for i in places:
        was = rows[i]["item"]
        item = dict(was) if isinstance(was, dict) else {"name": was or secs[rows[i]["at"]][1]}
        if at is not None and at != rows[i]["at"]:
            item = {k: v for k, v in item.items() if k not in ("bars", "swap")} | {"audio": secs[at][0]}
        if item.get("swap"):                            # bars borrowed with their vocals
            item["swap"] = [{k: v for k, v in w.items() if k != "vocals"} for w in item["swap"] if not si.is_vocal(w.get("track") or "")]
        after[i] = dict(rows[i], item=dict(item, vocals=False, **({} if words_on else {"lyrics": -1})), at=rows[i]["at"] if at is None else at)
    who = chat._and(names)
    if at is None:
        words = [f"{who} {'keeps its' if one else 'keep their'} own music, with the vocals {'off and the lyrics on' if words_on else 'and lyrics off'}."]
    else:
        words = [f"{who} {'plays' if one else 'play'} {have[at]['name']}’s music, with the vocals and lyrics off."]
        off = [f"{rows[i]['name']} was {have[rows[i]['at']]['bars']:g}" for i in places if have[rows[i]["at"]]["bars"] != have[at]["bars"]]
        if off:
            words.append(f"That’s {have[at]['bars']:g} bars, and {chat._and(off)}.")
    if not any(si.is_vocal(t) for t in actions.mix_tracks(s)):
        words.append("The song has no vocal track of its own, so any singing that’s in its audio still plays.")
    words.append("The rest plays as it does now" + (f", from the arrangement “{called}”." if called and base else "."))
    change = chat.propose(root, use, song["song"], (f"{names[0]} no vocals" if words_on else f"{names[0]} instrumental") if one else "Instrumental sections", part={
        "sections": [r["at"] + 1 for r in after], "sequence": chat._sequence_of(s, after), "what": " ".join(words),
        "short": (f"{who} without vocals" if words_on else f"{who} instrumental") + (f", on {have[at]['name']}’s music" if at is not None else ""), "part": True, "start": called if base else ""})
    return {"text": change["what"] + (" " + change["note"] if change.get("note") else ""), "change": dict(change, status="new")}, None
