"""An alternate intro, asked for in the chat (chat.py): another section's music at the top of a song, without its lyrics.

Small models get this wrong (they start the song at that section, or stop after it), so Bridgework hears it itself, asks
what it needs to know one question at a time, and works it out. The song keeps what it plays in the service after its intro.

Two things an arrangement can do make it work: a block with its lyrics off also leaves the vocal tracks out, and a block
can play one section's tracks with another's lyrics (Verse 2's band under Verse 1's words).
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from . import actions, chat
from . import song_import as si

GONE = re.compile(r"\b(no|without|skip|remove|cut|delete|leave out|take out|lose|drop)\b[^,.]{0,15}\bintro\b|\bintro\b[^,.]{0,8}\b(off|out)\b", re.I)
NOT = re.compile(GONE.pattern + r"|\bmix\b|\bcom(e|ing) back\b|\bafter the (message|sermon|talk)\b"
                 r"|\b(before|ahead of|keep|after)\b[^,.]{0,12}\bintro\b|^\W*(what|which|how|does|is|are|who|when|why|did)\b", re.I)
YES = [re.compile(x, re.I) for x in (
    r"\b(alt(ernate|ernative|\.)?|new|different|another|custom|special|other)\s+([\w'’-]+\s+){0,3}intro\b",
    r"\bintro\s+(with|from|using|out of|off)\b",
    r"\b(as|for|be|into)\s+((the|an|a|our|its|my|this)\s+)?([\w'’-]+\s+)?intro\b",
    r"\b(change|swap|replace|switch|redo|rework)\b[^,.]*\bintro\b",
    r"\b(make|create|build|add|do|give|want|need|try)\b(?!\s+(the|its)\s+intro)[^,.]*\bintro\b",
    r"\b(start|open|begin|come in|kick off)\b[^,.]*\b(chords|turnaround|turn around)\b",
    r"\b(instead|in place) of\s+((the|an|a|our|its|my|this)\s+)?([\w'’-]+\s+)?intro\b",
    r"\bintro\b[^,.]{0,20}(=|\bbe\b|\bis\b)",
    r"\b(starts?|opens?|begins?|comes? in|kicks? off)\b[^.]*\b(then|into|to)\b[^,.]{0,15}\b(verse|v)\s?(1|one)\b",
    r"\b(chords|music)\s+(first|up front|at the (top|start|beginning))\b")]
MORE = re.compile(r"\b(and|then|also)\b[^.]*\b(skip|without|leave out|end (with|on)|repeat|tag|double)\b", re.I)
DROP = re.compile(r"\b(never ?mind|cancel|forget it|stop)\b", re.I)
FEEL = r"(?:\s*(?:['’]s)?\s*(?:dynamics?|feel|energy|levels?|tracks|music|band))"


def wanted(text: str) -> bool:
    """Whether a message asks for another intro."""
    if NOT.search(text):
        return False
    if any(y.search(text) for y in YES):
        return True
    at = re.search(r"([\w-]+(?:\s?\d+)?)\s+(?:chords\s+|music\s+)?intro\b", text, re.I)          # "a down chorus intro"
    m = at and chat.SAID.fullmatch(at.group(1))
    return bool(m and chat._kind(m.group(2)) not in (None, "Intro"))


def _source(text: str, song: dict, picked: List[dict]) -> Tuple[List[int], bool, str]:
    """(the sections the intro could be made of, best first, whether it's clear, the word they used)."""
    have = song["sections"]
    for p in picked:
        if p["section"] <= len(have) and not re.match(r"intro", p["name"], re.I):
            return [p["section"] - 1], True, p["name"]
    t = re.sub(re.escape(song["title"]), " ", text, flags=re.I)
    t = re.sub(r"\b(?:verse|v)\s?\d" + FEEL, " ", t, flags=re.I)
    t = re.sub(r"\b(into|then|before|down to|back to)\s+(the\s+)?(verse|v)\s?\d?\b", " ", t, flags=re.I)
    for m in chat.SAID.finditer(t):
        kind = chat._kind(m.group(2))
        if not kind or kind == "Intro" or m.group(2).lower() in chat.LOOSE and not m.group(1) and not m.group(3):
            continue
        hits, sure = chat.meant(m.group(1) or "", m.group(2), m.group(3) or "", have)
        quiet = (m.group(1) or "").lower() in chat.QUIET
        return hits, sure or bool(hits) and quiet and bool(have[hits[0]].get("down")), m.group(0).strip()
    return [], False, ""


def _feel(text: str, own: str, others: List[str], asked: bool) -> Optional[int]:
    """Which of the other verses' tracks it plays on, -1 to leave it down. None: they didn't say."""
    num = lambda n: (re.search(r"\d+", n) or [""])[0]
    m = re.search(r"\b(?:verse|v)\s?(\d+)" + FEEL, text, re.I)
    if not m and asked:
        m = re.search(r"\b(?:verse|v)\s?(\d+)", re.sub(r"\b(?:verse|v)\s?\d+\s*(?:['’]s)?\s*(?:lyrics|words)", " ", text, flags=re.I), re.I) or re.search(r"\b(\d)\b", text)
    if m and m.group(1) in [num(own), *map(num, others)]:
        return [num(own), *map(num, others)].index(m.group(1)) - 1
    if re.search(r"\b(all the way down|drop(ping)? (it |back )?(all the way )?down)\b", text, re.I) or asked and re.search(r"\b(down|drop|quiet|soft|low|first|original|same)\b", text, re.I):
        return -1
    return 0 if asked and re.search(r"\b(full|fuller|big|bigger|up|second|other|latter|build)\b", text, re.I) else None


def _choices(song: dict, places: List[int], which: str = "") -> List[dict]:
    have = song["sections"]
    return [{"label": have[i]["name"], "why": chat._why(have[i], which, n == 0 and bool(which)),
             "send": [{"section": have[i]["section"], "name": have[i]["name"], "song": song["song"]}]} for n, i in enumerate(places)]


def go(root: Path, flow: dict, text: str, picked: List[dict], answer: bool) -> Tuple[Optional[dict], Optional[dict]]:
    """(what to say, the question that's then open). `flow`: what's known so far. (None, None): this message isn't about it."""
    use, asked = flow["use"], flow.get("asked") if answer else None
    if asked and DROP.search(text):
        return {"text": "All right. Nothing was changed."}, None
    if asked == "song":
        hit = chat.songs_in(text, list(flow["songs"]))
        if not hit:
            return None, None
        use["song"] = flow["songs"][hit[0][1]]
    if not use.get("song"):
        svc, _ = chat._items(root, {"service": use["service"]})
        songs = {i["title"]: i["song"] for i in (svc or {}).get("items", []) if i.get("song")}
        if not songs:
            return {"text": "Which song? Open it, or a service it’s in, and ask again."}, None
        return ({"text": "Which song is the new intro for?", "ask": [{"label": t, "why": "", "send": [{"text": t}]} for t in songs]},
                dict(flow, asked="song", songs=songs))
    song = chat.song_sections(root, use["song"])
    have = song["sections"]
    if asked != "verse" and "source" not in flow:
        hits, sure, word = _source(text if asked != "song" else flow["text"], song, picked)
        if asked == "section" and not hits and not word:
            return None, None                           # they've moved on to something else
        if not (hits and sure):
            which = word.split()[0].lower() if word else ""
            if hits:
                said, among = f"Which one should {song['title']}’s intro use?", hits
            else:
                among = [i for i, s in enumerate(have) if chat._kind(re.split(r"[\s\d]", s["name"])[0]) not in ("Intro", "Ending", "Outro")]
                said = ((f"{song['title']} has no {word.lower()}. " if word else "")
                        + f"Which part of {song['title']} should the intro use? It plays the music only, without the lyrics.")
            return ({"text": said, "ask": _choices(song, among[:10], which if which in chat.QUIET + chat.BIG else "")}, dict(flow, asked="section"))
        flow = dict(flow, source=hits[0])
    s = actions._read(actions._song_folder(root, use["song"]))
    base, called = chat._playing(root, use, song["song"])
    rows = chat._order(s, base, have)
    n = 0
    while n < len(rows) and re.match(r"intro\b", rows[n]["name"], re.I):
        n += 1
    gone, rest = rows[:n], rows[n:]
    secs = actions._sections(s)
    own, others = None, []
    if rest and re.match(r"verse\b", rest[0]["name"], re.I):
        item = rest[0]["item"] if isinstance(rest[0]["item"], dict) else {}
        own = next((i for i, x in enumerate(secs) if x[0] == item.get("lyrics")), rest[0]["at"])
        bare = lambda i: re.sub(r" \(.*", "", have[i]["name"])
        for i in range(own + 1, len(have)):
            if re.match(r"verse\b", have[i]["name"], re.I) and bare(i) not in [bare(own), *map(bare, others)]:
                others.append(i)
    fuller = other = None
    if others:
        a, b = have[own]["name"], [have[i]["name"] for i in others]
        fuller = _feel(text, a, b, asked == "verse")
        if fuller is None and flow.get("text") and asked != "verse":
            fuller = _feel(flow["text"], a, b, False)
        if fuller is None and asked == "verse":
            return None, None
        if fuller is None:
            return ({"text": f"After the intro, should {a} drop all the way down, or play with {chat._or([n + '’s' for n in b])} dynamics and {a}’s lyrics?",
                     "ask": [{"label": f"Drop to {a} dynamics", "why": "", "send": [{"text": f"Drop to {a} dynamics"}]},
                             *({"label": f"{n} dynamics, {a} lyrics", "why": "", "send": [{"text": f"{n} dynamics, {a} lyrics"}]} for n in b)]}, dict(flow, asked="verse"))
        other, fuller = (others[fuller], True) if fuller >= 0 else (None, False)
    return _change(root, use, s, song, flow["source"], gone, rest, own, other, fuller, called if base else "", bool(MORE.search(flow["text"]))), None


def _change(root: Path, use: dict, s: si.Song, song: dict, source: int, gone: List[dict], rest: List[dict], own, other, fuller, called: str, more: bool) -> dict:
    have, secs = song["sections"], actions._sections(s)
    after: List[Dict] = [{"item": {"name": "Intro", "audio": secs[source][0], "lyrics": -1}, "at": source}, *rest]
    name = have[source]["name"]
    said = [f"That’s the music of {name} as the intro, without lyrics or vocals" + (f", instead of {chat._and([g['name'] for g in gone])}." if gone else ".")]
    if fuller is not None:
        was = rest[0]["item"]
        item = {k: v for k, v in (was if isinstance(was, dict) else {"name": secs[own][1]}).items() if k not in ("audio", "lyrics", "bars", "vocals")}
        if fuller:
            item.update(audio=secs[other][0], lyrics=secs[own][0])
            after[1] = {"item": item, "at": other}
            a, b = have[own]["name"], have[other]["name"]
            said.append(f"{a} plays with {b}’s dynamics and {a}’s lyrics.")
            sung = actions.other_words(s, item, b, use.get("text", ""))
            if sung:
                said.append(sung)
            if have[own]["bars"] != have[other]["bars"]:
                said.append(f"{b} is {have[other]['bars']:g} bars and {a} is {have[own]['bars']:g}, so check the lyrics’ timing.")
        elif isinstance(was, dict) and was.get("lyrics") == secs[own][0]:       # it had another verse's tracks: back to its own
            after[1] = {"item": dict(item, audio=secs[own][0]), "at": own}
    said.append("The rest plays as it does now" + (f", from the arrangement “{called}”." if called else "."))
    if more:
        said.append("That’s only the intro. Ask for the rest next, and it’s added to this.")
    change = chat.propose(root, use, song["song"], f"{name} intro", part={
        "sections": [r["at"] + 1 for r in after], "sequence": chat._sequence_of(s, after), "what": " ".join(said),
        "short": f"{name} as the intro" + (f", {have[own]['name']} fuller" if fuller else ""), "part": True})
    return {"text": change["what"] + (" " + change["note"] if change.get("note") else ""), "change": dict(change, status="new")}
