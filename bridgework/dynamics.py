"""One section's dynamics for others, asked for in the chat (chat.py): "use verse 3 dynamics for verse 1 and verse 2".

Each of them then plays the other section's tracks with its own lyrics, and the rest of the arrangement stays. Small models
take this for a new order of sections and lose the rest of the song, so Bridgework hears it itself. What it can't hear the
model passes on (`use_dynamics`), and that's worked out here too.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import List, Optional, Tuple

from . import actions, chat
from . import song_import as si

SEC = r"(?:(?:" + chat.WHICH + r")\s+)?(?:pre-chorus|[a-z]+)\s?(?:\d{1,2})?"
# what someone might call it. The LOUD ones are also how a mix is asked for, so those only count between two sections
LOUD = r"(?:volumes?|levels?|loudness|sound)"
FEEL = r"(?:dynamics?|feel(?:ing)?|energy|intensity|vibes?|moods?|grooves?|power|drive|punch|weight|size|momentum|fullness|tone|style|" + LOUD[3:]
BAND = r"(?:tracks|band|music|instruments)"
ABOUT = re.compile(rf"\b{FEEL}\b|\b{BAND}\s+(?:for|under|on|in)\b|\b(?:sounds?|plays?|feels?|as \w+) (?:just )?(?:like|as)\b|\bmatch(?:es|ing)?\b(?!.*\blyrics?\b)", re.I)
NOT = re.compile(r"\bmix\b|\b(?:click|guide|lyrics? (?:timing|slides?))\b|^\W*(?:what|which|how|does|is|are|who|when|why|did)\b(?! about\b)|\b(?:i|we) (?:feel|think|sense)\b", re.I)
TURN = re.compile(r"\b(?:turn|bring|pull|drop|push|crank|lower|raise|mute|boost|cut|reduce|increase)\b|\b(?:up|down|off|louder|quieter|softer)\b|\bd\.?b\b", re.I)
OF_A_TRACK = re.compile(rf"\b(?!(?:the|a|an|same|its?|their|own|that|this|overall|match|and|for|use|of|in|on|at|to|with|s)\b)([a-z]+)\s+{LOUD}\b", re.I)
LIST = re.compile(r"\b(verse|chorus|bridge|pre-chorus|v|ch|br)(?:s|es)?\s?(\d+)((?:\s*(?:,\s*and|,|and|&|\+)\s*\d+(?!\w))+)", re.I)
GROUP = re.compile(r"\b(?:both|all|every|each|other|rest of|the)\b(?:\s+(?:of|the|other|two|three|four))*\s+(verse|chorus|bridge|pre-chorus)(?:s|es)?\b(?!\s?\d)", re.I)
PUTS = re.compile(r"\b(?:apply|copy|use|put|take|bring|move|give|add|want)\b", re.I)


def _plain(text: str, title: str) -> str:
    words, t = title.split(), text
    for name in [title, *([" ".join(words[:2])] if len(words) > 2 and len(words[0] + words[1]) > 5 else [])] if title else []:      # "the first bridge of all hail"
        t = re.sub(rf"(?:\b(?:of|in|on|for)\s+)?(?<![\w'’]){re.escape(name)}(?![\w'’])", " ", t, flags=re.I)
    t = re.sub(r"['’]s?\b", "", t)
    t = re.sub(r"\bpre[\s-]*(?:ch(?:orus)?|c)(?:es)?(?=\s?\d|\b)", "pre-chorus", t, flags=re.I)        # "pre ch 2"
    return LIST.sub(lambda m: " and ".join(f"{m.group(1)} {n}" for n in [m.group(2), *re.findall(r"\d+", m.group(3))]), t)


def _said(text: str) -> List[re.Match]:
    """The sections named in it."""
    return [m for m in chat.SAID.finditer(text) if chat._kind(m.group(2)) and (m.group(1) or m.group(3) or m.group(2).lower() not in chat.LOOSE)]


def _parts(text: str, title: str = "") -> Tuple[Optional[re.Match], List[re.Match], List[str], str]:
    """(the section whose dynamics are wanted, the sections they're for, the kinds of section it's for all of, the text as read)."""
    t = _plain(text, title)
    said = _said(t)
    out = {m.start() for m in said if re.search(r"\b(?:not|instead of|rather than|than|from)\s+(?:the\s+)?$", t[:m.start()], re.I)
           and not re.search(rf"\b{FEEL}\s+from\s+(?:the\s+)?$", t[:m.start()], re.I)}
    source = None
    for m in said:                                      # "the dynamics of verse 3", "sound like verse 3", "match verse 3"
        if re.search(rf"\b(?:{FEEL}\s+(?:of|from|in|as|like)|(?:sounds?|plays?|feels?)\s+(?:just\s+)?(?:like|as)|as\s+\w+\s+as|same as|match(?:es|ing)?)\s+(?:the\s+)?$", t[:m.start()], re.I):
            source = m
    if source is None:
        for m in said:                                  # "change verse 1 dynamics to verse 3"; not "apply verse 3 dynamics to verse 1"
            lead = re.search(rf"({SEC})\s+{FEEL}\s+(?:should be|to be|to|be|like)\s+(?:the\s+)?$", t[:m.start()], re.I)
            if lead and not PUTS.search(t[:lead.start(1)]):
                source = m
    if source is None:
        source = next((m for m in said if m.start() not in out and re.match(rf"\s*(?:own\s+)?(?:{FEEL}\b|{BAND}\s+(?:for|under|on|in)\b)", t[chat.name_end(m):], re.I)), None)
    mine = [m for m in said if m is not source and m.start() not in out]
    if source:                                          # named again as it is: "verse 1 dynamics to verse 3 dynamics"
        whole = lambda m: t[m.start():chat.name_end(m)].strip().lower()
        mine = [m for m in mine if whole(m) != whole(source)]
    groups = [chat._kind(m.group(1)) for m in GROUP.finditer(t) if not source or not source.start() <= m.start(1) < source.end()]
    mine = [m for m in mine if not (chat._kind(m.group(2)) in groups and not m.group(1) and not m.group(3))]
    return source, mine, groups, t


THEM = re.compile(r"\b(them|those|these|both|it) (how|the way)\b", re.I)    # "play them how they play verse 3": which ones was said before, so the model reads it


def wanted(text: str, title: str = "") -> bool:
    """Whether a message asks for one section's dynamics in others."""
    if not ABOUT.search(text) or NOT.search(text) or THEM.search(text):
        return False
    source, mine, groups, read = _parts(text, title)
    if not source:
        return False
    rest = re.sub(rf"\b{LOUD}\b", " ", read, flags=re.I)
    if not (mine or groups) and TURN.search(read):       # "turn verse 1 down"
        return False
    if re.search(rf"\b{LOUD}\b", read, re.I) and not ABOUT.search(rest):
        track = any(not chat._kind(m.group(1)) for m in OF_A_TRACK.finditer(read))         # "the keys volume in verse 1"
        return bool(mine or groups) and not track and not TURN.search(read)
    return True


def _of(kind: str, rows: List[dict]) -> List[int]:
    return [i for i, r in enumerate(rows) if chat._kind(re.split(r"[\s\d]", r["name"])[0]) == kind]


def _rows_meant(m: re.Match, rows: List[dict], one: bool = False, picked: List[dict] = ()) -> List[int]:
    """The blocks a name means in what the song plays: every one by that number, or all of a kind when no number was said.
    `one`: it's the answer to which of them, or can only be one, so a name that fits exactly is that. `picked`: the sections picked from the list in that message."""
    name, these = chat.exactly(m, rows), chat.chip(m, rows, picked)
    if these is not None:
        return ([i for i in these if rows[i]["name"] == name] or these)[:1] if one else these
    if name and (one or len(re.findall(r"\w", name)) > len(re.findall(r"\w", m.group(0)))):
        return [i for i, r in enumerate(rows) if r["name"] == name or not one and re.fullmatch(re.escape(name) + r" \(\d+(nd|rd|th) time\)", r["name"])]
    by = chat.lettered(m, rows)
    if by is not None:
        return by
    hits, _ = chat.meant(m.group(1) or "", m.group(2), m.group(3) or "", rows)
    if m.group(3):
        return [i for i in hits if re.search(rf"(?<!\d){m.group(3)}(?!\d)", re.sub(r"\(.*", "", rows[i]["name"]))] or hits[:1]
    return hits[:1] if m.group(1) else hits


def go(root: Path, flow: dict, text: str, answer: bool) -> Tuple[Optional[dict], Optional[dict]]:
    """(what to say, the question that's then open). (None, None): this message isn't about it."""
    use, asked = flow["use"], flow.get("asked") if answer else None
    if asked and re.search(r"\b(never ?mind|cancel|forget it|stop)\b", text, re.I):
        return {"text": "All right. Nothing was changed."}, None
    if not use.get("song"):
        return {"text": "Which song? Open it, or a service it’s in, and ask again."}, None
    song = chat.song_sections(root, use["song"])
    have, title = song["sections"], song["title"]
    s = actions._read(actions._song_folder(root, use["song"]))
    rows = chat._order(s, chat._playing(root, use, song["song"])[0], have)
    source, mine, groups, read = _parts(flow["text"], title)
    at = flow.get("at")
    if asked == "from":
        again = _said(_plain(text, title))
        hits = chat.meant_by(again[0], have)[0] if again else []
        if not hits:
            return None, None
        at = hits[0]
    elif at is None:
        if source is None:
            return None, None
        word = source.group(0).strip()
        hits, sure = chat.meant_by(source, have)
        if source.group(3) and hits and not re.search(rf"(?<!\d){source.group(3)}(?!\d)", have[hits[0]]["name"]) and not sure:
            hits = []
        if not hits:
            return {"text": f"{title} has no {word.lower()}. It has: {', '.join(x['name'] for x in have)}. Nothing was changed."}, None
        if not sure and len(hits) > 1:
            return ({"text": f"Which one’s dynamics should it use?", "ask": [{"label": chat.play(have[i]["name"], [x["name"] for x in have]), "why": chat._why(have[i], "", False),
                     "send": [{"text": have[i]["name"]}]} for i in hits[:10]]}, dict(flow, asked="from"))
        at = hits[0]
    if asked == "for":
        _, mine, groups, _ = _parts(text, title)
        if not mine and not groups:
            return None, None
    places: List[int] = []
    for m in mine:
        hit = _rows_meant(m, rows, picked=use.get("now" if asked == "for" else "picked") or [])
        if not hit:
            return {"text": f"What {title} plays now has no {m.group(0).strip().lower()}. It plays: {', '.join(r['name'] for r in rows)}. Nothing was changed."}, None
        places += hit
    for kind in groups:
        places += [i for i in _of(kind, rows) if _own(s, rows[i]) != at]
    if not places:                                      # "actually, use verse 3 dynamics": for what plays on borrowed tracks now
        places = [i for i, r in enumerate(rows) if _own(s, r) not in (None, r["at"])]
    if not places:
        kind = chat._kind(re.split(r"[\s\d]", have[at]["name"])[0])
        among = [i for i in _of(kind, rows) if _own(s, rows[i]) != at] or [i for i, r in enumerate(rows) if _own(s, r) not in (None, at)]
        ask = [{"label": rows[i]["name"], "why": "", "send": [{"text": rows[i]["name"]}]} for i in among[:10]]
        if len(ask) > 1 and kind in ("Verse", "Chorus", "Bridge"):
            many = "choruses" if kind == "Chorus" else kind.lower() + "s"
            ask.append({"label": f"All the {many}", "why": "", "send": [{"text": f"All the {many}"}]})
        return {"text": f"Which section should play with {have[at]['name']}’s dynamics?", "ask": ask}, dict(flow, asked="for", at=at)
    change = swap(root, use, song["song"], at, places)
    return {"text": change["what"] + (" " + change["note"] if change.get("note") else ""), "change": dict(change, status="new")}, None


def asked_by_model(root: Path, use: dict, song: str = "", like: str = "", sections: Optional[list] = None) -> dict:
    """The same, with the sections as the model gives them: names or numbers of the song's sections."""
    got = chat.song_sections(root, song or use.get("song") or "")
    have = got["sections"]
    s = actions._read(actions._song_folder(root, got["song"]))
    rows = chat._order(s, chat._playing(root, use, got["song"])[0], have)
    hit = [int(like) - 1] if str(like).strip().isdigit() else chat._find(like, have)[0]
    if not hit or not 0 <= hit[0] < len(have):
        raise ValueError(f"The song has no section {like!r}. It has: {', '.join(x['name'] for x in have)}.")
    places: List[int] = []
    for w in sections or []:
        if str(w).strip().isdigit():
            found = [i for i, r in enumerate(rows) if _own(s, r) == int(w) - 1]
        else:
            m = next(iter(_said(_plain(str(w), ""))), None)
            found = _rows_meant(m, rows) if m else []
        if not found:
            raise ValueError(f"What it plays now has no {w!r}. It plays: {', '.join(r['name'] for r in rows)}.")
        places += found
    if not places:
        raise ValueError("Say which sections should play with those dynamics.")
    return swap(root, use, got["song"], hit[0], places)


def _own(s: si.Song, row: dict) -> Optional[int]:
    """The section whose lyrics a block has, as its place in the song. None: it has none (an intro made of another section)."""
    ly = row["item"].get("lyrics") if isinstance(row["item"], dict) else None
    if ly is None:
        return row["at"]
    return next((i for i, x in enumerate(actions._sections(s)) if x[0] == ly), None)


def swap(root: Path, use: dict, song: str, at: int, places: List[int]) -> dict:
    """The change: the blocks at `places` of what the song plays now, on section `at`'s tracks with their own lyrics."""
    got = chat.song_sections(root, song)
    have, s = got["sections"], actions._read(actions._song_folder(root, song))
    secs = actions._sections(s)
    base, called = chat._playing(root, use, song)
    after, names, off = chat._order(s, base, have), [], []
    sung = ""
    for i in sorted(set(places)):
        r = after[i]
        if r["at"] == at:
            continue
        own, was = _own(s, r), r["item"]
        item = {k: v for k, v in was.items() if k not in ("audio", "lyrics", "bars", "vocals", "swap")} if isinstance(was, dict) else {"name": was or secs[r["at"]][1]}
        item["audio"] = secs[at][0]
        if own != at:
            item["lyrics"] = -1 if own is None else secs[own][0]
            if own is not None:
                sung = actions.other_words(s, item, have[at]["name"], use.get("text", ""))
        names.append(r["name"])
        if own is not None and have[own]["bars"] != have[at]["bars"]:
            off.append(f"{r['name']} is {have[own]['bars']:g}")
        after[i] = dict(r, item=item, at=at)
    like = have[at]["name"]
    if not names:
        raise ValueError(f"It already plays with {like}’s dynamics there.")
    one = len(names) == 1
    said = [f"{chat._and(names)} " + (f"plays with {like}’s dynamics and its own lyrics." if one else f"play with {like}’s dynamics and their own lyrics.")]
    if sung:
        said.append(sung)
    if off:
        said.append(f"{like} is {have[at]['bars']:g} bars and {chat._and(off)}, so check the lyrics’ timing.")
    said.append("The rest plays as it does now" + (f", from the arrangement “{called}”." if called and base else "."))
    return chat.propose(root, use, song, f"{like} dynamics", part={
        "sections": [r["at"] + 1 for r in after], "sequence": chat._sequence_of(s, after), "what": " ".join(said),
        "short": f"{chat._and(names)} with {like}’s dynamics", "part": True, "start": called if base else ""})
