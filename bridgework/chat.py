"""The chat inside Bridgework (docs/chat.md): the conversation, what the model is told
and may do, and the changes it puts forward.

The model (local_model.py) only ever looks things up and proposes: nothing it does is saved. A proposal is worked out by
Bridgework from the song and the service, shown with an Apply button, and saved with actions.py when the person presses it.

Before the model sees a message, Bridgework looks up what the message is about (look_up): the service, the song, and which
sections the person's shorthand means ("ch2"), so a small model doesn't have to. While someone types, the page asks the
same thing (sections_for) to offer the song's real sections.

One conversation for a library, in memory: it starts over when Bridgework does.
"""
from __future__ import annotations

import datetime
import difflib
import json
import logging
import re
import threading
import time
import urllib.error
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from . import actions, arrange, last_set, local_model, past, rehearsal, shared
from . import planning_center as pc
from . import song_import as si

log = logging.getLogger(__name__)
ROUNDS = 10                        # how many times the model may look something up for one message
HISTORY = 8                        # earlier messages it's told
LONGEST = 2000                     # letters in one message
DOWN = 50                          # a section under this fullness is a "down" one


# ---- sections by the names people use ------------------------------------------------------------

KINDS = {"v": "Verse", "vs": "Verse", "verse": "Verse", "c": "Chorus", "ch": "Chorus", "chorus": "Chorus", "b": "Bridge", "br": "Bridge",
         "bridge": "Bridge", "i": "Instrumental", "inst": "Instrumental", "instrumental": "Instrumental", "intro": "Intro", "int": "Interlude",
         "interlude": "Interlude", "ending": "Ending", "end": "Ending", "outro": "Outro", "tag": "Tag", "pc": "Pre-Chorus", "pre": "Pre-Chorus",
         "prechorus": "Pre-Chorus", "pre-chorus": "Pre-Chorus", "refrain": "Refrain", "vamp": "Vamp", "turnaround": "Turnaround",
         "ta": "Turnaround", "breakdown": "Breakdown"}
# short forms that are also plain words or letters: only with a number after them ("c2"), or a word like "down" before
LOOSE = {"v", "c", "b", "i", "int", "end", "tag", "pre", "ta"}
SAME = {"Ending": ("Ending", "End", "Outro"), "Outro": ("Outro", "Ending", "End"), "Instrumental": ("Instrumental", "Inst", "Interlude"),
        "Interlude": ("Interlude", "Instrumental"), "Turnaround": ("Turnaround", "Turn Around")}
NTH = {"first": 1, "1st": 1, "second": 2, "2nd": 2, "third": 3, "3rd": 3, "fourth": 4, "4th": 4}
QUIET, BIG = ("down", "quiet", "soft", "low"), ("big", "full", "loud", "up")
WHICH = "|".join([*QUIET, *BIG, "last", "final", *NTH])
SAID = re.compile(r"(?<![\w'’-])(?:(" + WHICH + r")\s+)?(pre-chorus|[a-z]+)\s?(\d{1,2})?(?![\w'’-])", re.I)


TAIL = re.compile(r"\s?\(\d+(?:st|nd|rd|th) time\)|\s?\d+[a-z](?!\w)", re.I)


def label(sections: List[dict]) -> List[dict]:
    """read_song's sections with names that tell them apart: three called Chorus are Chorus 1, 2 and 3, and a second Verse 1
    is "Verse 1 (2nd time)". A quiet one is marked down."""
    names = [x["name"] for x in sections]
    seen: Dict[str, int] = {}
    out = []
    for x in sections:
        n = x["name"]
        k = seen[n] = seen.get(n, 0) + 1
        if names.count(n) > 1:
            plain = not re.search(r"\d\)?$", n) and not any(f"{n} {i}" in names for i in range(1, names.count(n) + 1))
            n = f"{n} {k}" if plain else n if k == 1 else f"{n} ({k}{ {2: 'nd', 3: 'rd'}.get(k, 'th')} time)"
        out.append(dict(x, name=n, **({"down": True} if x.get("fullness", 100) < DOWN else {})))
    return out


def _kind(word: str) -> Optional[str]:
    w = word.lower()
    if w in KINDS:
        return KINDS[w]
    near = difflib.get_close_matches(w, [k for k in KINDS if len(k) > 4], 1, .8) if len(w) > 4 else []       # "chrous"
    return KINDS[near[0]] if near else None


def meant(which: str, word: str, number: str, sections: List[dict]) -> Tuple[List[int], bool]:
    """Which of the sections (places in the list) the words could mean, best guess first, and whether it's clear."""
    kind = _kind(word)
    if not kind or word.lower() in LOOSE and not number and not which:
        return [], False
    names = SAME.get(kind, (kind,))
    bare = lambda s: re.sub(r"\W+", "", s).lower()
    of: List[int] = []
    for name in names:                                  # its own name first; an Outro only when there's no Ending
        of = [i for i, s in enumerate(sections) if re.fullmatch(re.escape(bare(name)) + r"(\d+[a-z]?)?(\d(nd|rd|th)time)?", bare(s["name"]))]
        if of:
            break
    if not of:
        return [], False
    which = which.lower()
    if number or which in NTH:
        n = int(number) if number else NTH[which]
        called = [i for i in of if re.search(r"\d+", sections[i]["name"]) and int(re.search(r"\d+", sections[i]["name"]).group()) == n]
        place = of[n - 1:n]
        hits = list(dict.fromkeys(called + place if number else place + called))
        # "ch2" where Chorus 2 isn't the second chorus (Chorus 1 comes twice): only they know
        return hits + [i for i in of if i not in hits], len(hits) == 1 or bool(called) and called[0] in place
    if which in ("last", "final"):
        return of[::-1], True
    if which in QUIET or which in BIG:
        known = all("fullness" in sections[i] for i in of)
        if not known:
            return (of[::-1] if which in QUIET else of), len(of) == 1
        by = sorted(of, key=lambda i: sections[i]["fullness"] * (1 if which in QUIET else -1))
        return by, False if len(of) > 1 else True
    return of, len(of) == 1


def exactly(m: re.Match, rows: List[dict]) -> str:
    """The name one of the rows has, when that's what stands where the match is: "Chorus 2A" and "Chorus 2 (2nd time)" are read as
    "Chorus" and "Chorus 2" otherwise, and that's asked about again however often it's answered."""
    rest, best = m.string[m.start():].lstrip(), ""
    for r in rows:
        parts = re.findall(r"\w+", r["name"])
        if len(r["name"]) > len(best) and parts and re.match(r"\W*".join(map(re.escape, parts)) + r"(?!\w)", rest, re.I):
            best = r["name"]
    return best


def name_end(m: re.Match) -> int:
    """Where the name that starts at the match ends: SAID stops before the "(2nd time)", and before the "2A"."""
    more = TAIL.match(m.string, m.start() + len(m.group(0).rstrip()))
    return more.end() if more else m.end()


def chip(m: re.Match, rows: List[dict], picked: List[dict]) -> Optional[List[int]]:
    """The blocks that play the section picked from the list where the match is. None: it was typed. What was picked is that section,
    whatever the arrangement calls its blocks and whichever order it plays them in."""
    p = max((p for p in picked if exactly(m, [p])), key=lambda p: len(p["name"]), default=None)
    if p is None or len(exactly(m, rows)) > len(p["name"]):
        return None
    hits = [i for i, r in enumerate(rows) if r.get("own") == p["section"] - 1] or [i for i, r in enumerate(rows) if r["at"] == p["section"] - 1]
    if isinstance(p.get("nth"), int):                   # "this section": that time it plays, in the arrangement that's open
        plays = [i for i, r in enumerate(rows) if r["at"] == p["section"] - 1]
        hits = plays[p["nth"]:p["nth"] + 1] or hits
    return hits


THIS = re.compile(r"\b(?:this|the (?:current|selected|highlighted)) (section|part|pre-?\s?chorus|[a-z]+)\b(?!\s?\d)", re.I)
HERE = re.compile(r"\b(?:(right |just )?(after|before|from|until|up to|over|on|in) )?(right )?here\b", re.I)
PUT = re.compile(r"\b(?:add|put|insert|stick|throw|drop|need|want|have|get)\b", re.I)


def pointed(parts: List[dict], context: dict) -> List[dict]:
    """A message with "this section" and "here" put as the section the chat's label says is picked, or playing."""
    at = context.get("section")
    if not isinstance(at, dict) or not isinstance(at.get("section"), int) or not str(at.get("name") or "").strip():
        return parts
    chip_ = {"section": at["section"], "name": str(at["name"])[:80], "song": str(context.get("song") or "")} | ({"nth": at["nth"]} if isinstance(at.get("nth"), int) and at["nth"] >= 0 else {})
    kind, out = _kind(re.split(r"[\s\d]", chip_["name"])[0]), []
    for p in parts:
        text, past = p.get("text"), 0
        if not text:
            out.append(p)
            continue
        found = [(m, "") for m in THIS.finditer(text) if m.group(1).lower() in ("section", "part") or _kind(re.sub(r"[\s-]", "-", m.group(1))) == kind != ""]
        found += [(m, (m.group(2) or "after") + " ") for m in HERE.finditer(text) if m.group(2) or PUT.search(text[:m.start()])]
        for m, lead in sorted(found, key=lambda x: x[0].start()):
            out += [{"text": text[past:m.start()] + lead}, chip_]
            past = m.end()
        out.append({"text": text[past:]})
    return [p for p in out if p.get("text") != ""]


def lettered(m: re.Match, rows: List[dict]) -> Optional[List[int]]:
    """The rows "ch 2a" means. None when there's no letter: SAID reads only the "ch" of it, which would be another chorus."""
    n = None if m.group(3) else re.match(r"\s?(\d+[a-z])(?!\w)", m.string[m.start() + len(m.group(0).rstrip()):], re.I)
    return None if n is None else [i for i, r in enumerate(rows) if _kind(re.split(r"[\s\d]", r["name"])[0]) == _kind(m.group(2))
                                   and re.search(rf"\b{n.group(1)}(?!\w)", r["name"], re.I)]


def play(name: str, names: List[str]) -> str:
    """A name for a button: "Chorus 2 (1st time)" when there's a 2nd time too."""
    return f"{name} (1st time)" if any(n.startswith(f"{name} (2nd time") for n in names) else name


def meant_by(m: re.Match, sections: List[dict]) -> Tuple[List[int], bool]:
    """`meant` for a match of SAID, where a section's whole name is that section and nothing else."""
    name, by = exactly(m, sections), lettered(m, sections)
    if not name and by is not None:
        return by, len(by) == 1
    return ([i for i, x in enumerate(sections) if x["name"] == name][:1], True) if name else meant(m.group(1) or "", m.group(2), m.group(3) or "", sections)


def _why(s: dict, which: str, best: bool) -> str:
    """What tells one section from the others of its kind. `best`: the first guess of several, for "down" and "big"."""
    bars = f"{s['bars']:g} bar" + ("" if s["bars"] == 1 else "s")
    if "fullness" not in s:
        return bars
    gone = ""
    if s.get("out"):
        few = [p[0].lower() + p[1:] for p in s["out"][:2]]
        gone = _and(few) + (" drop out" if len(few) > 1 or few[0].endswith("s") else " drops out")
    said = ", ".join(x for x in ("quietest" if best and which in QUIET else "fullest" if best and which in BIG else "", gone) if x)
    return said[0].upper() + said[1:] if said else "Full band" if s["fullness"] >= 80 else bars


_SECTIONS: Dict[Tuple[str, str], Tuple[float, dict]] = {}


def song_sections(root: Path, song: str) -> dict:
    """read_song with its sections labelled. Kept while the song's settings don't change: it's asked for while typing."""
    folder = actions._song_folder(root, song)
    key = (str(folder), shared.revision(folder / si.OUTPUT_FOLDER / si.SETTINGS))
    at, got = _SECTIONS.get(key) or (0, None)
    if got is None or time.time() - at > 300:
        got = actions.read_song(root, song)
        got["sections"] = label(got["sections"])
        for k in [k for k in _SECTIONS if k[0] == key[0]] + list(_SECTIONS)[:-20]:
            _SECTIONS.pop(k, None)
        _SECTIONS[key] = (time.time(), got)
    return got


def sections_for(root: Path, text: str, context: dict) -> dict:
    """What was just typed, when it ends in a section's shorthand: {"typed", "start", "song", "title", "sections", "options":
    [{"section", "name", "why"}], "sure"}. {} when it doesn't, or there's no song it could be about."""
    at = None
    for at in SAID.finditer(text):
        pass
    if at is None or at.end() != len(text) or not _kind(at.group(2)):
        return {}
    if not at.group(1) and not at.group(3) and len(at.group(2)) < 5:       # "ch" may be the start of "change"
        return {}
    song = _song_meant(root, text, context)
    if not song:
        return {}
    got = song_sections(root, song)
    hits, sure = meant(at.group(1) or "", at.group(2), at.group(3) or "", got["sections"])
    if not hits:
        return {}
    if len(hits) == 1 and (at.group(1) or "").lower() in QUIET + BIG:
        return {}                                       # "a big intro", "a big ending": how they want it, not which of several
    from . import alt_intro, instrumental
    if not at.group(1) and not at.group(3) and _kind(at.group(2)) in ("Instrumental", "Turnaround", "Interlude", "Breakdown", "Vamp", "Tag") and (
            re.search(r"\b(a|an|another|new)\s+([\w-]+\s+){0,2}$", text[:at.start()], re.I) or instrumental.wanted("".join(x.get("text") or x["name"] for x in pointed([{"text": text}], context)))):
        return {}                                       # "add a turnaround", "make it an instrumental": a new one, not the song's
    if _kind(at.group(2)) == "Intro" and alt_intro.wanted(text):
        return {}                                       # "a new intro" isn't the one the song has
    many = [got["sections"][i] for i in hits]
    return {"typed": at.group(0), "start": at.start(), "song": got["song"], "title": got["title"], "sure": sure,
            "sections": [{"section": s["section"], "name": s["name"], "bars": s["bars"]} for s in got["sections"]],
            "options": [{"section": s["section"], "name": s["name"], "why": _why(s, (at.group(1) or "").lower(), i == 0 and len(many) > 1)}
                        for i, s in enumerate(many)]}


# ---- what a message is about ---------------------------------------------------------------------

# words that are said all the time: a title isn't named by these alone ("another turnaround" isn't "Another One Like You")
COMMON = set("""a about above add after again all almost alone already also always am an and another any anything are around as at away back bass be because
been before beginning behind below better between big bigger both bring build but by can change chords click come coming could cut day did different do does
done down drums during each else end ending enough entire even ever every everyone everything extra fade faster few finally first for forever from full get
getting give go going good great guitar guitars had half hard has have having he hear her here high him his hold how i i'd i'll i'm i've if in inside instead into
is it it's its just keep key keys last later lead leave less let let's like little long longer loud louder low lower make making many may maybe me middle
might mix more most much music must my near need never new next nice nobody no not nothing now of off ok okay on once one only open or original other our out
over pad part piano play playing please put quick quiet quieter raise ready really remove repeat right same see section service set she short shorter should simple
since single skip slow slower so soft softer some someone something song soon sound start starting still stop straight such sure take tempo than thank thanks that
that's the their them then there there's these they thing things think this those three through time to together tonight too track tracks try turn two under until
up use using very version vocals wait want was way we well were what what's when where which while who whole why will with without working would yes yet you you're your""".split())
SPEAKING = re.compile(r"\b(?:that['’]?s|that is|this is|it['’]?s|you['’]?re|sounds?|looks?|feels?|so|how|really|pretty|just|an?)\s+$")       # "that's amazing"


def songs_in(text: str, titles: List[str]) -> List[Tuple[int, str]]:
    """The songs named in it, by their title or its first words ("all hail"), and where. Everyday words name one only as the
    whole title, or with capitals or quotes that say it's a name."""
    words = [(m.start(), m.group()) for m in re.finditer(r"[\w'’]+", text.lower())]
    out = []

    def name(i: int, k: int, whole: bool) -> bool:
        at, end, said = words[i][0], words[i + k - 1][0] + len(words[i + k - 1][1]), [w.replace("’", "'") for _, w in words[i:i + k]]
        if re.search(r"[\"“‘']$", text[:at]):
            return True
        starts = not re.search(r"[\w,;:)\"”]\s*$", text[:at])       # a sentence's first capital says nothing
        if any(text[a].isupper() and w != "i" and not w.startswith(("i'", "i’")) for a, w in words[i + (1 if starts else 0):i + k]):
            return True
        if k == 1 and SPEAKING.search(text[:at].lower()):
            return False
        return whole and k > 1 or any(w not in COMMON and _kind(w) is None for w in said)
    for t in dict.fromkeys(titles):
        tw = re.findall(r"[\w'’]+", t.lower())
        if not tw:
            continue
        alone = len(tw) == 1 or len(tw[0]) > 5 and sum(x.lower().startswith(tw[0]) for x in set(titles)) == 1      # "goodness"
        for k in range(len(tw), 0 if alone else 1, -1):
            i = next((i for i in range(len(words) - k + 1) if [w for _, w in words[i:i + k]] == tw[:k] and name(i, k, k == len(tw))), None)
            if i is not None:
                out.append((words[i][0], k, t))
                break
    out = [x for x in out if not any(y[0] == x[0] and y[1] > x[1] for y in out)]      # two that start alike: the longer
    return [(at, t) for at, _, t in sorted(out)]


def strayed(text: str, title: str) -> bool:
    """Whether nothing they said points to this song, so the model only guessed it."""
    words = re.findall(r"[\w'’]+", text.lower())
    tw = re.findall(r"[\w'’]+", title.lower())
    if songs_in(text, [title]) or re.search(r"\b(songs?|opener|closer|other one|next one|last one|first one|one (before|after))\b", text, re.I):
        return False
    if "".join(w[0] for w in tw) in words and len(tw) > 2:       # "gog"
        return False
    return not any(w not in COMMON and len(w) > 3 and difflib.get_close_matches(w, words, 1, .8) for w in tw)


def _about(text: str, titles: List[str]) -> Optional[str]:
    """The song a change would be to: the first one named that isn't just where it goes ("after I Speak Jesus")."""
    return next((t for at, t in songs_in(text, titles) if not re.search(r"\b(after|before|following|into|out of|(?:go|going|come|comes|coming|straight|right) from)\s+$", text[:at].lower())), None)


def _items(root: Path, context: dict) -> Tuple[Optional[dict], str]:
    try:
        return actions.read_service(root, str(context.get("service") or "")), ""
    except ValueError as e:
        return None, str(e)


DAY = re.compile(r"\b(monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b(?! school)")


def _named_service(root: Path, text: str, context: dict) -> str:
    """The folder of another service the message names: one of another kind ("youth"), or the one a week on ("next week").
    "" when it names none."""
    from . import app
    low, soon = text.lower(), actions._soon(app.saved_services(root))
    if not soon:
        return ""
    here = next((s for s in soon if s["folder"] == context.get("service")), soon[0])
    kind = next((s for s in soon if s["service_type"] and s["service_type"] != here["service_type"]
                 and re.search(rf"\b{re.escape(s['service_type'].lower())}\b", low)), None)
    day = None if kind else DAY.search(low)              # "wednesday": the next service that day, when this one isn't
    on = lambda s: any(f"{datetime.date.fromisoformat(d):%A}".lower() == day.group(1) for d in actions._days(s) if d != "0000-00-00")
    if day and not on(here):
        kind = next((s for s in soon if on(s)), None)
    first = kind or next(s for s in soon if s["service_type"] == here["service_type"])
    if re.search(r"\bnext (week|weekend|sunday|saturday)\b", low):
        after = datetime.date.fromisoformat(min(actions._days(first))) + datetime.timedelta(days=6)
        later = next((s for s in soon if s["service_type"] == first["service_type"] and min(actions._days(s)) >= after.isoformat()), None)
        return (later or first)["folder"]
    return kind["folder"] if kind else ""


_SERVICE: dict = {}                # the service's songs, while someone types (a moment old is fine)


def _song_meant(root: Path, text: str, context: dict) -> str:
    key = (str(root), str(context.get("service") or ""))
    if _SERVICE.get("key") != key or time.time() - _SERVICE["at"] > 30:
        svc, _ = _items(root, context)
        _SERVICE.update(key=key, at=time.time(), songs={i["title"]: i["song"] for i in (svc or {}).get("items", []) if i.get("song")})
    named = _about(text, list(_SERVICE["songs"]))
    return _SERVICE["songs"][named] if named else str(context.get("song") or "")


def _now_line(root: Path, use: dict, got: dict) -> List[str]:
    """What the song plays in the service now, when that isn't simply the whole song."""
    try:
        base, called = _playing(root, use, got["song"])
        if not base:
            return []
        return ["What it plays now" + (f" ({called})" if called else "") + ": " + ", ".join(
            r["name"] for r in _order(actions._read(actions._song_folder(root, got["song"])), base, got["sections"])) + "."]
    except (ValueError, KeyError):
        return []


def _start(text: str, sections: List[dict], picked: List[dict]) -> int:
    """The section they say to start from ("from ch2", "start at the down chorus"), or 0."""
    go = re.search(r"\b(from|start|starting|begin|beginning)\b", text, re.I)
    for m in SAID.finditer(text, go.end()) if go else ():
        if m.start() - go.end() > 20:
            break
        p = next((p for p in picked if p["name"].lower() == m.group(0).strip().lower()), None)
        if p:
            return p["section"]
        hits, _ = meant(m.group(1) or "", m.group(2), m.group(3) or "", sections)
        if hits:
            return sections[hits[0]]["section"]
    return 0


def look_up(root: Path, text: str, context: dict, picked: List[dict], open_song: str, step, mixing: bool = False,
            waiting: Optional[dict] = None) -> Tuple[str, dict]:
    """What Bridgework adds under a message for the model, and {"service", "item", "song"} that a change would be for."""
    step("Reading the service")
    named_svc = _named_service(root, text, context)
    svc, why = _items(root, dict(context, service=named_svc) if named_svc else context)
    use = {"service": "", "item": str(context.get("item") or ""), "song": "", "waiting": waiting, "text": text}
    if isinstance(context.get("arrangement"), str):         # the one that's open in the Song editor. "": the label was taken off, so the whole song
        use["open"] = [str(context.get("song") or ""), context["arrangement"]]
    if svc is None:
        lines = [f"Service: none. {why}"]
    else:
        step(f"Found {svc['called']}", instead=True)
        use["service"] = svc["service"]
        lines = [f"Service: {svc['called']}, folder {svc['service']!r}. Its order: " + "; ".join(
            i["title"] + (f" (song {i['song']!r}, plays {i['arrangement']})" if i.get("song") else "") for i in svc["items"]) + "."]
    songs = {i["title"]: i["song"] for i in (svc or {}).get("items", []) if i.get("song")}
    named = _about(text, list(songs))
    use["named"] = bool(named or any(p.get("song") for p in picked))
    song = next((p["song"] for p in picked if p.get("song")), "") or (songs[named] if named else "") or open_song or str(context.get("song") or "")
    only = [] if song else songs_in(text, list(songs))
    if len(only) == 1:                                  # "go right into All Hail at chorus 2", with no song open
        song = songs[only[0][1]]
    if song:
        try:
            step("Reading the song's sections")
            got = song_sections(root, song)
            step(f"Read the sections of {got['title']}", instead=True)
            use["song"] = got["song"]
            lines.append(f"Song: {got['title']}, {got['song']!r}. Saved arrangements: " + (", ".join(a["name"] for a in got["arrangements"]) or "none") + ".")
            lines.append("All its sections in order: " + ", ".join(
                f"{s['section']} {s['name']}" + (" (down" + (", no " + " or ".join(s["out"]) if s.get("out") else "") + ")" if s.get("down") else "")
                for s in got["sections"]) + ".")
            if mixing:
                lines.append(_mix_lines(root, got["song"]))
            lines += _now_line(root, use, got)
            for p in picked:
                if p.get("song") in (got["song"], song):
                    lines.append(f"\"{p['name']}\" is section {p['section']}.")
            for m in SAID.finditer(text):
                hits, sure = meant(m.group(1) or "", m.group(2), m.group(3) or "", got["sections"])
                if hits and not any(p["name"].lower() == m.group(0).strip().lower() for p in picked):
                    rows = [got["sections"][i] for i in (hits[:1] if sure or (m.group(1) or "").lower() in QUIET and got["sections"][hits[0]].get("down") else hits)]
                    lines.append(f"\"{m.group(0).strip()}\" " + "is "
                                 + " and ".join(f"section {s['section']} ({s['name']})" for s in rows) + ".")
            for a in got["arrangements"]:                   # "the short one": said by its name, with no sections besides
                called = re.search(rf"(?<!\w){re.escape(a['name'])}(?!\w)", text, re.I)
                if called and not mixing and not re.search(r"\b(delete|remove|rename|get rid)\b", text, re.I) and not any(meant(m.group(1) or "", m.group(2), m.group(3) or "", got["sections"])[0]
                                                     for m in SAID.finditer(text[:called.start()] + "." * len(called.group()) + text[called.end():])):
                    lines.append(f"They name the saved arrangement {a['name']!r}: call use_arrangement with {a['name']!r}.")
            at = _start(text, got["sections"], picked)
            if at:
                lines.append(f"Playing straight on from section {at} to the end is sections " + ", ".join(
                    str(s["section"]) for s in got["sections"] if s["section"] >= at) + ".")
        except ValueError as e:
            lines.append(f"Song: {e}")
    return "\n\n[Looked up by Bridgework:\n" + "\n".join(dict.fromkeys(lines)) + "]", use


# ---- mixes: which of a song's tracks are off, quieter or louder ------------------------------------

MIXING = re.compile(r"\b(mix(es)?|mute[ds]?|unmute|turn(ed)? (it |them )?(off|down|up)|off|quieter|softer|louder|levels?|volume|tracks?|stems?|d\.?b)\b", re.I)
VOICES = re.compile(r"voc|vox|bgv|choir|soprano|alto|tenor|^lead$|^melody$|harmon", re.I)
_plain = lambda s: re.sub(r"[^a-z0-9]+", " ", str(s).lower()).strip()


def tracks_meant(word: str, tracks: List[str], tags: Optional[dict] = None) -> List[str]:
    """The tracks someone means by "electrics", "the drums", "BGVs" or a track's own name."""
    w = re.sub(r"^(the|all|all the|my) ", "", _plain(word))
    one = w[:-1] if w.endswith("s") and not w.endswith("ss") else w
    exact = [t for t in tracks if _plain(t) in (w, one)]
    if exact:
        return exact
    if one in ("vocal", "voice", "bgv", "vox", "background vocal", "backing vocal", "singer"):
        hits = [t for t in tracks if VOICES.search(_plain(t))]
        return [t for t in hits if not re.fullmatch(r"lead( voc.*| vox)?|melody", _plain(t))] if one in ("bgv", "background vocal", "backing vocal") else hits
    parts = {"Acoustic", "Electric"} if one == "guitar" else {rehearsal.auto_part(one)} - {""}
    hits = [t for t in tracks if rehearsal.stem_part(t, tags) in parts]
    return hits or [t for t in tracks if one and f" {one}" in f" {_plain(t)}"]


def _mix_lines(root: Path, song: str) -> str:
    folder = actions._song_folder(root, song)
    cur = si.load_settings(folder)
    have, default = si.clean_mixes(cur.get("mixes"), cur.get("default_mix"))
    return ("Its tracks: " + (", ".join(actions.mix_tracks(actions._read(folder))) or "none") + ". Its mixes: "
            + (", ".join(m["name"] + (" (the default)" if m["name"] == default else "") for m in have) or "none yet") + ".")


def _levels(tracks: dict) -> str:
    """A mix in words: "no Drums or Bass, Piano 6 dB quieter"."""
    tracks = {n: t for n, t in tracks.items() if not n.startswith(si.CUSTOM_MIX)}
    off = [n for n, t in tracks.items() if t.get("on") is False]
    out = ["no " + (off[0] if len(off) == 1 else ", ".join(off[:-1]) + " or " + off[-1])] if off else []
    for n, t in tracks.items():
        if t.get("on") is not False and t.get("db"):
            out.append(f"{n} {abs(t['db']):g} dB {'quieter' if t['db'] < 0 else 'louder'}")
    return ", ".join(out)


def propose_mix(root: Path, use: dict, song: str = "", name: str = "", off: Optional[list] = None, only: Optional[list] = None,
                levels: Optional[list] = None, based_on: str = "", service: str = "", only_save: bool = False) -> dict:
    """Work out a mix without saving it. Bridgework finds the tracks the words mean. ValueError tells the model what's wrong."""
    from . import app
    folder = actions._song_folder(root, song or use.get("song") or "")
    s = actions._read(folder)
    cur, have = si.load_settings(folder), actions.mix_tracks(s)
    mixes, default = si.clean_mixes(cur.get("mixes"), cur.get("default_mix"))
    if not have:
        raise ValueError(f"{s.title} has no tracks of its own, so there's nothing to mix. Tell them so.")

    def find(words) -> List[str]:
        out: List[str] = []
        for w in [words] if isinstance(words, str) else words or []:
            hits = tracks_meant(str(w), have, cur.get("rehearsal"))
            if not hits:
                raise ValueError(f"The song has no track for {str(w)!r}. Its tracks are: {', '.join(have)}.")
            out += [h for h in hits if h not in out]
        return out
    tracks: Dict[str, dict] = {}
    if based_on:
        base = next((m for m in mixes if m["name"].lower() == str(based_on).strip().lower()), None)
        if base is None:
            raise ValueError(f"The song has no mix called {based_on!r}. It has: {', '.join(m['name'] for m in mixes) or 'none yet'}.")
        tracks = {k: dict(v) for k, v in base["tracks"].items()}
    keep = find(only)
    for t in find(off) + ([t for t in have if t not in keep] if keep else []):
        tracks.setdefault(t, {})["on"] = False
    for x in levels or []:
        try:
            db = float(x["db"])
        except (TypeError, ValueError, KeyError):
            raise ValueError("Each of levels needs a track and db, a number such as -6.") from None
        for t in find([x.get("track") or ""]):
            tracks.setdefault(t, {}).update(db=db)
    tracks = si.clean_mixes([{"name": "x", "tracks": tracks}])[0][0]["tracks"]
    tracks = {t: tracks[t] for t in have + [k for k in tracks if k.startswith(si.CUSTOM_MIX)] if t in tracks}      # (custom tracks as the mix it's from has them)
    if all(tracks.get(t, {}).get("on") is False for t in have):
        raise ValueError("That would turn off every track. Ask which ones should play.")
    same = next((m["name"] for m in mixes if m["tracks"] == tracks and (tracks or m["name"].lower() == str(name).strip().lower())), None)
    name = " ".join(str(name or "").split())[:36] or app.my_folder_name(actions._library(root), folder, app.load_config().get("primary_folders"))[:36] or "New mix"
    said = _levels(tracks)
    c = {"kind": "mix", "song": app.rel_id(actions._library(root).resolve(), folder), "title": s.title, "existing": bool(same), "sections": None, "sequence": None,
         "name": same or _free(name, [m["name"] for m in mixes]), "tracks": tracks, "used": False, "tempo": s.bpm, "seconds": 0, "was_seconds": 0,
         "first": not mixes, "short": said or "every track on", "stop_before": None, "follows": "",
         "what": f"In this mix: {said}. Everything else plays as it was recorded." if said
                 else "This mix starts with every track on. Tell me what to turn off or change, or apply it and set the levels in the Song editor > Stem Mix."}
    was: dict = si.mix_for(cur)
    if not only_save:
        svc = actions._service(root, service or use.get("service") or "", exact=bool(use.get("service")) and not service)
        P = app.plan_payload(root, svc["service_type_id"], svc["plan_id"])
        r = _row(P, c, use)
        if r is None:
            c["note"] = f"{s.title} isn’t in {actions._say(svc)}, so this only saves it with the song."
        else:
            picked = ((P["state"].get("songs") or {}).get(str(r["id"])) or {}).get("mix")
            was = si.mix_for(cur, picked)
            if same and same == (default if picked is None else picked):
                raise ValueError(f"{s.title} already plays with {same!r} in that service, and it's exactly this. Tell them so.")
            c.update(used=True, service=svc["folder"], called=actions._say(svc), day=_day(svc), item=str(r["id"]), st=svc["service_type_id"], plan=svc["plan_id"])
    if not c["used"] and same:
        raise ValueError(f"The song already has exactly this, saved as the mix {same!r}. Tell them so.")
    c["rows"] = [{"name": t, "on": tracks.get(t, {}).get("on", True), "db": tracks.get(t, {}).get("db", 0),
                  "was_on": was.get(t, {}).get("on", True), "was_db": was.get(t, {}).get("db", 0)} for t in have]
    return c


def _row(P: dict, c: dict, use: dict) -> Optional[dict]:
    """The song's place in a service, or None when it isn't in it."""
    mine = [r for r in P["items"] if r["kind"] != "header" and r["song"] and r.get("folder") == c["song"]]
    if len(mine) > 1:
        mine = [r for r in mine if str(r["id"]) == use.get("item")]
        if not mine:
            raise ValueError(f"{c['title']} is in the service more than once. Ask them to click the one they mean in the service order, then ask again.")
    return mine[0] if mine else None


def spelled(said: dict) -> str:
    """An answer with its table in words, for a model. {"head", "rows", "on": the row it's about, "first": how many show at once, "of": what they are, "note"}"""
    t = said.get("table")
    return (said.get("text") or "") + ("" if not t else "\n" + "\n".join(", ".join(f"{h.lower()} {x}" if i else x for i, (h, x) in enumerate(zip(t["head"], r))) for r in t["rows"])
                                       + (f"\n{t['note']}" if t.get("note") else ""))


# ---- what the model is told and can do -----------------------------------------------------------

SYSTEM = """You are the chat inside Bridgework, which builds Ableton Live sets for church services. Today is {today}.
You turn what the person says into one command. Bridgework does the work, asks them for any blank you leave empty, and shows them the change before it's saved.
Under a message, Bridgework adds what it looked up: the service, the song, and the sections their words mean. Trust it. Never go by what you know of a song: recordings differ.
- Pick the command that fits what they want to hear, whatever words they use, and call it once. Don't ask first and don't describe it.
- Fill in only what they said. Leave a blank out when they didn't say it, and never guess it: Bridgework asks them.
- Give sections by the exact names Bridgework looked up, such as Chorus 2, never by number.
- A "down" section is a quiet one. A "tag" is part of a song played after another.
- After a change, what they ask next is about that same song, unless they name another.
- A key, tempo, gap, stop, pad, loop or lyrics timing is a change too: change_song, slow_down, section_switch, between_songs or service_start.
- To make the set file, call build_set. For practice files for the band, call rehearsal_tracks.
- If two commands fit equally well, or you can't tell what should change, call not_sure. "Make it bigger" or "do something with the bridge" could be several things.
For tracks that should be off, quieter or louder in the whole song, call propose_mix. For anything about when a song was played before, its key then, or who led it, call last_played.
For which songs are in the service, their keys, or who leads them, call check_service. If they ask another question about this service or song, answer it in a sentence, with no command. For anything else, such as exporting stems or lyrics, writing lyrics, settings, or moving, adding, swapping or deleting songs, call cant_do.
Never ask again what you asked before: act on what they answered. Taking a change back is the Undo button on it. Answer in plain words, without headings or lists."""

# what the chat can't do, and where it's done
CANT = {"order": "I can’t add, move or remove songs in a service. That’s done in Planning Center, or in the service order here for a service made in Bridgework.",
        "delete": "I can’t delete anything. Arrangements are removed in the Song editor, under Arrangements.",
        "other": "I can’t do that from the chat yet."}
CANT_SAID = re.compile(r"(sorry, |i'?m sorry,? (but )?)?i (can[’']?t|cannot|can not|am not able to|am unable to) (?!(tell|see|find|know|say|be sure)\b)", re.I)
CANT_DO = {
    "name": "cant_do",
    "description": "For anything no command does. Shows the person where it's done.",
    "parameters": {"type": "object", "required": ["about"], "properties": {"about": {
        "type": "string", "enum": list(CANT), "description": "order: adding, moving or removing songs. delete: deleting an arrangement or song. other: settings and the rest"},
        "place": {"type": "string", "description": "What they want to do, in two to four of their own words"}}}}


_WORDS = {"type": "array", "items": {"type": "string"}}
MIX = {
    "name": "propose_mix",
    "description": "Show the person a new mix of a song: which tracks are off, quieter or louder. Saves nothing. Not for sections.",
    "parameters": {"type": "object", "required": ["song"], "properties": {
        "song": actions._SONG,
        "name": {"type": "string", "description": "A short name for the mix, if they give one"},
        "off": dict(_WORDS, description="Tracks or instruments to turn off, such as Drums or electric guitars"),
        "only": dict(_WORDS, description="Use instead of off when only these should play"),
        "levels": {"type": "array", "description": "Tracks to make quieter or louder", "items": {"type": "object", "required": ["track", "db"], "properties": {
            "track": {"type": "string"}, "db": {"type": "number", "description": "-3 a little quieter, -6 quieter, -12 way down, 3 louder"}}}},
        "based_on": {"type": "string", "description": "A mix the song already has to start from, only if they say so"},
        "service": {"type": "string", "description": "Only when they mean another service than the one Bridgework looked up: its folder from read_service"},
        "only_save": {"type": "boolean", "description": "true only when they say not to use it in a service"}}}}
# a small model may say it's doing something without doing it, or make up what happened in a past service: it's told once
PROMISED = re.compile(r"\b(I['’]?ll|I will|I['’]?m going to|I can (look|do that|help with that)|(would you like|do you want) me to|I (have |['’]ve )?(now )?propos(e|ed|ing))\b", re.I)
PAST = re.compile(r"\b(last time|when did|who (led|sang|sung|did)|(last|usually|normally|ever) (led|lead|play(ed)?|sang|sung|sing|did|do|done|use[ds]?)|did \w+ (sing|lead|do)"
                  r"|key (did |has |have |had )?\w+ (sing|sang|sung|led|lead)|do we (usually|normally))\b", re.I)
# a question right after one about the past: about the same song, unless it names another
AFTER_PAST = re.compile(r"\b(key|who|when|sings?|sang|sung|leads?|led|before that|time before|what about|how about)\b|^\W*and [^\W\d_]+\W*$", re.I)
TO_COME = re.compile(r"\b(this (week|weekend|sunday|saturday|service)|next|today|tonight|tomorrow|now|change|make|use|start|intro|mix)\b", re.I)
ASKS_PAST = re.compile(r"\W*(?:(?:so|ok|okay|and|hey)\W+)?(?:who\b|(?:when|(?:what|which) key)\b.*\bwe\b)", re.I)       # no one is named, so there's only the song to know
THIS_SONG = re.compile(r"\b(it|this|that|this one|(this|that|the) song)\b", re.I)
EARLIER = re.compile(r"\b(before (that|then)|(the )?time before|previous(ly)?)\b", re.I)
SINGER = re.compile(r"\b([^\W\d_]+)(?:['’]s)?\s+(?:sing|sings|sang|sung|led|leads)\b", re.I)
NOT_SINGER = set("i we you they he she it who one someone anyone everyone people last ever usually normally often always never also just only really actually "
                 "not been be being is are was were has have had did do does to and or the a that this then song songs service team worship best time".split())
NOT_LOOKED_UP = "The model didn’t look that up, and I won’t show you a guess. Ask about one song by name, like “when did we last play Goodness, and in what key?”"
STUCK = ("I’m asking you the same thing over, so I’ll stop. I can change which sections a song plays, make a mix with tracks off, quieter or louder, "
         "and look up when a song was last played. Try saying it in one message, with the song’s name.")

AGAIN = "I couldn’t tell which one that was, so I’ve stopped asking and nothing was changed. Try it in one message, with each section’s name as the song has it."

LAST = {
    "name": "last_played",
    "description": "Look up in Planning Center when a song was last played, in what key and who led it, and tell the person. Use it for any question about past services, never for the key or order of this one.",
    "parameters": {"type": "object", "required": ["song"], "properties": {
        "song": {"type": "string", "description": "The song's title as the person said it"},
        "person": {"type": "string", "description": "Who sang or led it, only if they name someone"}}}}


YES = re.compile(r"\W*(yes|yep|yeah|yup|ok|okay|sure|go|go ahead|go for it|do it|start( it)?|please|build it|export (it|them)|perfect|sounds good|looks good)(,? please)?\W*", re.I)


def tools() -> List[dict]:
    out = []
    for name in ("read_service", "read_song"):
        t = actions.ACTIONS[name]["tool"]
        out.append({"name": name, "description": t["description"], "parameters": {k: v for k, v in t["inputSchema"].items() if k != "additionalProperties"}})
    from . import commands
    return out + commands.tools() + [MIX, LAST, CANT_DO]


def _bars(s: si.Song, sequence: list, labels: List[str]) -> Tuple[List[list], float]:
    """[[name, bars]] of what plays, and its seconds; a part with borrowed bars has them third: [[from its bar, how many, whose]]. `labels`: what the song's own sections are called, by place."""
    have = actions._sections(s)
    if sequence:
        rows = [(p.name, p.dst_end - p.dst_start, p.src_start, p.lyric_src, p.swap, p.no_vocals) for p in arrange.place(s, sequence)[0] if not si.is_count_in(p.name)]
    else:
        rows = [(n, b - a, a, None, [], False) for _, n, a, b in have]
    at = {round(a, 3): (labels[i], name) for i, (_, name, a, _) in enumerate(have)}

    own = {x[0]: labels[i] for i, x in enumerate(have)}

    def called(n: str, src: float, words: Optional[int], quiet: bool) -> str:
        label_, name = at.get(round(src, 3), (n, n))
        if words in own and own[words] != label_ and not _renamed(n, next(x[1] for x in have if x[0] == words)):
            return f"{own[words]} ({label_} music)"
        return f"{n} ({label_} music)" if _renamed(n, name) else f"{label_} (instrumental)" if words == -1 else f"{label_} (no vocals)" if quiet else label_

    def lent(swap: list) -> list:
        out = [[round(a / s.numerator, 2), round(n / s.numerator, 2), next((labels[i] for i, x in enumerate(have) if x[2] - 1e-6 <= src < x[3] - 1e-6), "")] for a, n, src, *_ in swap]
        return [out] if out else []
    return [[called(n, src, words, quiet), round(beats / s.numerator, 2), *lent(swap)] for n, beats, src, words, swap, quiet in rows], sum(r[1] for r in rows) * 60 / s.bpm


def _in_words(numbers: List[int], labels: List[str]) -> str:
    """What the change plays, said from the numbers themselves, so it's right whatever the model said."""
    last, names = len(labels), [labels[n - 1] for n in numbers]
    straight = all(b == a + 1 for a, b in zip(numbers, numbers[1:]))
    if straight and numbers[0] == 1 and numbers[-1] == last:
        return "That’s the whole song as recorded."
    if straight and numbers[-1] == last:
        return f"That’s the song from {names[0]} to its own ending, so nothing is moved or repeated."
    if straight:
        return (f"That’s {names[0]} by itself." if len(names) == 1 else f"That’s the song from {names[0]} through {names[-1]}.") + " It stops before the song’s own ending."
    rising = all(b > a for a, b in zip(numbers, numbers[1:]))
    if rising:
        out = [labels[n - 1] for n in range(numbers[0], numbers[-1]) if n not in numbers]
        said = (f"That’s the song without {_and(out)}." if numbers[0] == 1 and numbers[-1] == last
                else f"That’s the song from {names[0]} to {'its own ending' if numbers[-1] == last else names[-1]}, without {_and(out)}.")
    else:
        jumps = [f"from {names[i]} to {names[i + 1]}" for i in range(len(numbers) - 1) if numbers[i + 1] != numbers[i] + 1]
        said = f"The song jumps {_and(jumps)}."
    return said + ("" if numbers[-1] == last else " It doesn’t play the song’s own ending.")


def _short(numbers: List[int], labels: List[str]) -> str:
    """The same in a few words, for the strip."""
    last = len(labels)
    if any(b <= a for a, b in zip(numbers, numbers[1:])):
        return f"{len(numbers)} sections, in a new order"
    out = [labels[n - 1] for n in range(numbers[0], numbers[-1]) if n not in numbers]
    span = labels[numbers[0] - 1] + ("" if len(numbers) == 1 else " to " + ("the ending" if numbers[-1] == last else labels[numbers[-1] - 1]))
    if not out:
        return span
    said = f"without {_and(out)}" if len(out) < 4 else f"without {len(out)} sections"
    return said[0].upper() + said[1:] if numbers[0] == 1 and numbers[-1] == last else f"{span}, {said}"


def _and(x: List[str]) -> str:
    return x[0] if len(x) == 1 else ", ".join(x[:-1]) + " and " + x[-1]


def _free(name: str, taken: List[str]) -> str:
    low = {t.lower() for t in taken}
    n, out = 2, name
    while out.lower() in low:
        out, n = f"{name} {n}", n + 1
    return out


# ---- changing one part of what a song plays now ---------------------------------------------------

def _playing(root: Path, use: dict, song: str, service: str = "") -> Tuple[list, str]:
    """(what a change to a song starts from, what that's called): the change that's waiting, else the service's arrangement,
    else the whole song. [] is the whole song. "Build a version with..." starts over: from what the service played before the
    chat changed it, and not from one that's been deleted (a service that has it goes on playing it)."""
    waiting, afresh = use.get("waiting") or {}, _afresh(use)
    if waiting.get("song") == song and not waiting.get("kind") and not service and not afresh:
        return waiting["sequence"], waiting["name"]
    from . import app
    one = None if service else _opened(root, use, song)
    if one is not None and not (afresh and one[1] in {x["arrangement"].get("name") for x in actions._log() if x.get("did") == "add_arrangement" and x.get("song") == str(actions._song_folder(root, song))}):
        return one
    try:
        svc = actions._service(root, service or use.get("service") or "", exact=bool(use.get("service")) and not service)
    except ValueError:
        if service:
            raise
        return [], ""
    P = app.plan_payload(root, svc["service_type_id"], svc["plan_id"])
    r = _row(P, {"song": song, "title": song}, use)
    if not r:
        return [], ""
    folder = actions._song_folder(root, song)
    saved = {a["name"]: a["sequence"] for a in app.saved_arrangements(folder)}
    log_ = actions._log()
    made_ = {x["arrangement"].get("name") for x in log_ if x.get("did") == "add_arrangement" and x.get("song") == str(folder)}
    pick = ((P["state"].get("songs") or {}).get(str(r["id"])) or {}).get("arrangement") or {}
    if not afresh or not pick.get("library") or pick.get("name") in saved and pick["name"] not in made_:
        return list(r.get("sequence") or []), r["arrangement"] or ""
    for x in reversed(log_):                            # back to what it played before that
        if x.get("did") != "use_arrangement" or x.get("service") != P["folder"] or x.get("item") != str(r["id"]) or x["now"].get("name") != pick.get("name"):
            continue
        pick = x.get("was") or {}
        if not pick:
            pc = r.get("pc") or {}
            try:
                _order(actions._read(folder), pc.get("sequence") or [], song_sections(root, song)["sections"])
            except ValueError:
                break                                   # Planning Center's order is for another recording
            return list(pc.get("sequence") or []), pc.get("arrangement") or ""
        if not pick.get("library"):
            return list(pick.get("sequence") or []), pick.get("name") or ""
        if pick.get("name") in saved and pick["name"] not in made_:
            return list(saved[pick["name"]]), pick["name"]
    return [], ""


def _opened(root: Path, use: dict, song: str) -> Optional[Tuple[list, str]]:
    """The arrangement the chat's label names, when it isn't simply what the service plays. ([], "") is the whole song."""
    from . import app
    where, name = use.get("open") or ("", None)
    if name is None or where != song:
        return None
    return next(((list(a["sequence"]), a["name"]) for a in app.saved_arrangements(actions._song_folder(root, song)) if a["name"] == name), None) if name else ([], "")


def _afresh(use: dict) -> bool:
    """Whether they asked for a version of the song, not for a change to the one being talked about."""
    text = re.sub(r"\binstrumental version (of|for)\b", "instrumental", str(use.get("text") or ""), flags=re.I)        # of a section
    return bool(AFRESH.search(text) and not THAT_ONE.search(text))


AFRESH = re.compile(r"\b(build|make|create|do|want|need|give me|put together|try|like)\b(?!\s+(this|that|it)\b)[^,.]{0,20}?\b(a|an|another|new)\s+([\w'’-]+\s+){0,3}(version|arrangement)\b"
                    r"(?!\s+(of|from|out of|like)\s+(this|that|it|what)\b)", re.I)
NEW_ONE = re.compile(r"\b(new|another|separate|different|second) (arrangement|version|one|copy)\b|\b(make|as|save) (it )?(as )?(a )?(new |separate )?copy\b|\bsave (it |this |that )?as\b"
                     r"|\bkeep the (old|other|original|first) (one|arrangement|version)\b|\b(don['’]?t|without) (change|changing|touch|touching) the\b", re.I)
THAT_ONE = re.compile(r"\b(change|update|edit|fix|adjust|overwrite|replace) (the )?(same|existing|current|saved|actual|original) (one|arrangement|version)\b|\b(edit|update|overwrite|change) (this|that) (one|arrangement|version)\b"
                      r"|\bin place\b|\boverwrite\b|\b(don['’]?t|do not|without|instead of) (make|making|create|creating|add|adding|save|saving) (a |an )?(new|another|separate)\b|\bsame arrangement\b", re.I)


def _saving(root: Path, use: dict, song: str, service: str = "") -> dict:
    """Where a change to part of a song is kept: {"update": the arrangement changed where it is} or {"name": what the change
    that's waiting is called}, with {"why": in words}. A change to a section they named, and to what the chat made in this conversation,
    is made where it is. "Build a version" is a new one. Anything else could be either, and so is one another service to come plays too,
    as it changes there as well: then there's "ask", what to ask about it (`either`)."""
    from . import app, dynamics
    w, text, folder = use.get("waiting") or {}, str(use.get("text") or ""), actions._song_folder(root, song)
    named, afresh = "", _afresh(use)
    if w.get("song") == song and not w.get("kind") and not service and not afresh:
        if not w.get("update") and not w["existing"]:
            return {"name": w["name"], "why": w.get("saving", "")}
        called = w["name"]
    else:
        called = _playing(root, use, song, service)[1]
        named = next((a["name"] for a in app.saved_arrangements(folder) if re.search(rf"\b(edit|update|change|overwrite) (the )?[“\"']?{re.escape(a['name'])}(?!\w)", text, re.I)), "")
    have = next((a for a in si.load_settings(folder).get("arrangements") or [] if isinstance(a, dict) and called and a.get("name") == called), None)
    fresh = "Saved as a new arrangement."
    if have is None:
        return {"why": "Saved as a new arrangement, because that one isn’t saved with the song." if called and _playing(root, use, song, service)[0] else fresh}
    kept = f"Saved as a new arrangement. “{called}” stays as it is."
    told = bool(THAT_ONE.search(text)) or named == called or use.get("where") == "edit" or called == w.get("name") and bool(w.get("told") or w.get("update"))
    if afresh or use.get("copy") or use.get("where") == "new" or NEW_ONE.search(text) and not THAT_ONE.search(text):
        return {"why": kept}
    mine = [song, called] in (use.get("talked") or [])
    if have.get("locked"):
        return {"why": f"Saved as a new arrangement, because “{called}” is locked."}
    soon = actions._soon(app.saved_services(root))
    here = service or use.get("service") or (soon[0]["folder"] if soon else "")
    others = [_day(x) + (f" ({x['service_type']})" if x.get("service_type") else "") for x in soon
              if x["folder"] != here and any(r.get("folder") == song and r.get("arrangement") == called for r in x["song_list"])]
    clear = not use.get("either") and not ONCE.search(text) and bool(dynamics._said(dynamics._plain(" ".join([text, *(use.get("before") or [])]), "")))
    if not told and (others or not mine and not clear):
        return {"why": kept, "ask": called, "others": others}
    return {"update": called, "was": list(have.get("sequence") or []), "told": told,
            "why": f"Changes “{called}” itself, so there’s no new arrangement." + (f" {_and(others)} plays it too, and changes with it." if others else "")}


ONCE = re.compile(r"\b(just|only) (for )?(this|that|one)\b|\bthis (week|time)\b|\b(one|this) time\b|\bfor now\b|\bone[- ]off\b", re.I)
A_NEW = re.compile(r"\b(new|another|separate|copy|second|don['’]?t change|leave)\b", re.I)
THIS_ONE = re.compile(r"\b(change|edit|update|existing|current|same|overwrite|replace|this|that|it|yes|existing one)\b", re.I)


def either(c: dict, use: dict) -> Tuple[dict, dict]:
    """(the question, what's kept to answer it) for a change that could go in the arrangement they're on or a new one."""
    e, short = c["either"], c["short"].rstrip(".")
    more = f" {_and(e['others'])} {'plays' if len(e['others']) == 1 else 'play'} “{e['called']}” too, and would change with it." if e["others"] else ""
    return ({"text": f"{short}. Should that change “{e['called']}”, or be a new arrangement?{more}",
             "ask": [{"label": f"Change {e['called']}", "why": "", "send": [{"text": f"Change {e['called']}"}]}, {"label": "New arrangement", "why": "", "send": [{"text": "New arrangement"}]}]},
            {"about": "where", "use": use, "called": e["called"], "again": e["again"]})


def decided(root: Path, flow: dict, text: str) -> Tuple[Optional[dict], Optional[dict]]:
    """The answer to `either`'s question. (None, None): this message isn't one."""
    if re.search(r"\b(never ?mind|cancel|forget it|stop)\b", text, re.I):
        return {"text": "All right. Nothing was changed."}, None
    bare = text.strip(" .!").lower()
    edit = bare in (f"change {flow['called']}".lower(), flow["called"].lower())
    if not edit and (len(text.split()) > 9 or not A_NEW.search(text) and not THIS_ONE.search(text)):
        return None, None
    change = propose(root, dict(flow["use"], where="edit" if edit or THAT_ONE.search(text) or not A_NEW.search(text) else "new"), **flow["again"])
    return {"text": change["what"] + (" " + change["note"] if change.get("note") else ""), "change": dict(change, status="new")}, None


def _renamed(called: str, section: str) -> bool:
    """Whether a block goes by another section's name than the audio it plays: an Intro made of a chorus, Verse 1 on Verse 2's tracks."""
    split = lambda n: (re.sub(r"[\W\d]+", "", n).lower(), re.sub(r"\D+", "", n))
    (a, i), (b, j) = split(called), split(section)
    return a != b or bool(i and j and i != j)


def _sequence_of(s: si.Song, rows: List[dict]) -> list:
    """What to save for rows of {"item": as saved or None, "at": the section it plays}."""
    have = actions._sections(s)
    seq = [have[r["at"]][1] if r["item"] is None else r["item"] for r in rows]
    starts = [p.src_start for p in arrange.place(s, seq)[0] if not si.is_count_in(p.name)]
    if any(abs(a - have[r["at"]][2]) > 1e-6 for a, r in zip(starts, rows)):      # a name alone would now mean another copy: say which
        seq = [dict(x if isinstance(x, dict) else {"name": x}, audio=have[r["at"]][0]) for x, r in zip(seq, rows)]
    return seq


def _order(s: si.Song, sequence: list, sections: List[dict]) -> List[dict]:
    """What an arrangement plays, one row a block: {"item": as it's saved, "at": the section's place, "name", and its fullness}."""
    from . import setaudio
    if sequence and setaudio.set_of(sequence):
        raise ValueError("In this service the song plays a Live set's own arrangement, which the chat can't change. Tell them so.")
    have = actions._sections(s)
    if not sequence:
        out = [{"item": None, "at": i} for i in range(len(have))]
    else:
        items = [x for x in sequence if not si.is_count_in(arrange.item_parts(x)[0])]
        try:
            placed = [p for p in arrange.place(s, items)[0] if not si.is_count_in(p.name)]
        except arrange.SectionNotFound as e:
            raise ValueError(f"The order this service has doesn't fit the song: {e}. Tell them so.") from None
        starts = {round(a, 3): i for i, (_, _, a, _) in enumerate(have)}
        out = [{"item": x, "at": starts[round(p.src_start, 3)]} for x, p in zip(items, placed)]
    for row in out:
        row["own"] = row["at"]                          # the section it is to whoever reads the list. None: it's called something else
        mine, called = sections[row["at"]], arrange.item_parts(row["item"])[0] if row["item"] is not None else ""
        row["name"] = called if called and _renamed(called, have[row["at"]][1]) else mine["name"]       # a block they renamed
        words = row["item"].get("lyrics") if isinstance(row["item"], dict) else None
        own = next((i for i, x in enumerate(have) if x[0] == words), None)
        if called and _renamed(called, have[row["at"]][1]):
            row["own"] = None
        if own is not None and own != row["at"] and not _renamed(called, have[own][1]):
            row["name"], row["own"] = sections[own]["name"], own         # on another section's tracks
        if "fullness" in mine:
            row["fullness"] = mine["fullness"]
    return [dict(row, name=x["name"]) for row, x in zip(out, label([{"name": row["name"]} for row in out]))]


def _find(word, rows: List[dict]) -> Tuple[List[int], bool]:
    """The places in rows a section's name or shorthand means, best first, and whether it's clear."""
    w = re.sub(r"^(the|a|an|that|its?)\s+", "", " ".join(str(word).split()), flags=re.I)
    exact = [i for i, r in enumerate(rows) if r["name"].lower() == w.lower()]
    m = None if exact else SAID.fullmatch(w)
    return (exact, True) if exact else meant(m.group(1) or "", m.group(2), m.group(3) or "", rows) if m else ([], False)


def _out_already(word, sections: List[dict], rows: List[dict]) -> bool:
    """Whether a part is a section of the song that what it plays now leaves out: "Verse 2" mustn't become its only verse."""
    w = re.sub(r"^(the|its)\s+", "", str(word or "").strip().lower())
    at = next((i for i, x in enumerate(sections) if x["name"].lower() == w), None)
    return at is not None and not any(r["at"] == at or r["name"].lower() == w for r in rows)


def change_parts(root: Path, use: dict, text: str = "", part=None, play: Optional[list] = None, name: str = "", service: str = "", **more) -> dict:
    """change_part for each part given: several can be left out at once, and nothing else can be done to several."""
    parts = [str(p) for p in (part if isinstance(part, list) else [part]) if p not in (None, "")]
    if len(parts) < 2:
        return change_part(root, use, text, part=parts[0] if parts else "", play=play, name=name, service=service, **more)
    if play:
        raise ValueError("Give one part when something plays there instead. To change several, call set_order with every section to play.")
    c, out = {}, []
    for p in parts:                                     # by the names it has now, which change as parts go
        song = actions._song_folder(root, more.get("song") or use.get("song") or "")
        s, got = actions._read(song), song_sections(root, more.get("song") or use.get("song") or "")
        rows = _order(s, _playing(root, use, got["song"], service)[0], got["sections"])
        if _out_already(p, got["sections"], rows):
            continue
        hits, sure = _find(p, rows)
        if not hits:
            raise ValueError(f"What it plays now has no {p!r}. It plays: {', '.join(r['name'] for r in rows)}.")
        out += [i for i in (hits[:1] if sure else hits) if i not in out]
    keep = [r for i, r in enumerate(rows) if i not in out]
    if not out:
        raise ValueError(f"What it plays now has no {_and(parts)}. It plays: {', '.join(r['name'] for r in rows)}. Tell them so.")
    if not keep:
        raise ValueError("That would leave nothing to play.")
    have, was = actions._sections(s), _and([rows[i]["name"] for i in sorted(out)])
    return propose(root, use, got["song"], name or "Shorter", service=service, part={
        "sections": [r["at"] + 1 for r in keep], "part": True, "short": f"Without {was}", "what": f"That’s without {was}. The rest plays as it does now.",
        "sequence": [{"audio": have[r["at"]][0], **r["item"]} if isinstance(r["item"], dict) else {"name": r["item"] or have[r["at"]][1], "audio": have[r["at"]][0]}
                     for r in keep]})


def _named(text: str, rows: List[dict]) -> List[int]:
    """The places in rows that the message clearly names: "ch3", "the last chorus"."""
    out = []
    for m in SAID.finditer(text):
        hits, sure = meant(m.group(1) or "", m.group(2), m.group(3) or "", rows)
        out += [i for i in hits[:1] if sure and i not in out]
    return out


# "end on the bridge", "straight to the chorus": a place, not something to leave out
WHERE = re.compile(r"\b(on|to|into|at|after|before|from|through)\s+(the\s+)?((" + WHICH + r")\s+)?(pre-chorus|[a-z]+)\s?(\d{1,2})?(?![\w'’-])", re.I)


ONLY = re.compile(r"(?<!out )(?<!drop )(?<!cut )(?<!skip )(?<!lose )\b(?:only|just)\s+(?:do |play |have |use |keep )?(?:the )?"
                  r"((?:first|second|third|last|1st|2nd|3rd)\s+[a-z-]+|(?:verse|chorus|bridge|pre-?chorus|refrain|vamp|v|ch|br)\s?\d+)\b", re.I)


def missed(root: Path, use: dict, text: str, part=None, play: Optional[list] = None, song: str = "", service: str = "", **more) -> str:
    """What to tell the model when it leaves out something other than what was said, or only some of it. "" when it fits."""
    if play:
        return ""
    got = song_sections(root, song or use.get("song") or "")
    rows = _order(actions._read(actions._song_folder(root, got["song"])), _playing(root, use, got["song"], service)[0], got["sections"])
    mine: List[int] = []
    for p in part if isinstance(part, list) else [part]:
        hits, sure = ([], False) if _out_already(p, got["sections"], rows) else _find(p or "", rows)
        mine += hits[:1] if sure else hits
    one = re.search(r"\b(?:one|a single|1) (bridge|chorus|verse|pre-?chorus|refrain|vamp|tag)\b", text, re.I)
    same = [i for i in mine if one and _kind(re.split(r"[\s\d]", rows[i]["name"])[0]) == _kind(one.group(1))]
    if len(same) > 1 and not re.search(rf"\b{one.group(1)}s?\b[^,.]{{0,12}}\d", text, re.I) and len(same) == sum(
            _kind(re.split(r"[\s\d]", r["name"])[0]) == _kind(one.group(1)) for r in rows):
        return f"They want one {one.group(1)}, and that leaves out all of them. Call leave_out again and keep {rows[same[0]]['name']}."
    said = _named(WHERE.sub(" ", text), rows)
    only = ONLY.search(text)
    kept = _named(only.group(1), rows) if only else []
    if len(kept) == 1:                                      # "only the first bridge": that one stays and the other bridges go
        kind = lambda i: _kind(re.split(r"[\s\d]", rows[i]["name"])[0])
        want = {i for i in range(len(rows)) if (i in mine or i in said or kind(i) == kind(kept[0])) and i != kept[0]}
        return "" if set(mine) == want or not want else (
            f"They want to keep {rows[kept[0]]['name']} and none of the others like it. Call leave_out again, with sections: {json.dumps([rows[i]['name'] for i in sorted(want)])}.")
    left = [rows[i]["name"] for i in said if i not in mine]
    if not left:
        return ""
    if mine and not set(mine) & set(said):
        return (f"You left out {_and([rows[i]['name'] for i in mine])}, which they didn't say. They said {_and(left)}. Call leave_out again, with sections: "
                + json.dumps(left) + ".")
    return (f"You left out {_and([rows[i]['name'] for i in mine]) if mine else 'nothing'}, but they also named {_and(left)}. Read their message again. "
            f"If those should be left out, call leave_out again, with sections: {json.dumps([r['name'] for i, r in enumerate(rows) if i in mine or i in said])}, and nothing "
            "more. If you had it right, make the same call again.")


OFF = re.compile(r"\b(without|only|skip|leave out|drop|lose|cut|take out|no)\b", re.I)
RANGE = re.compile(r"\b(from|start\w*|through|end|stop\w*|just|tag|straight|to|into|then|out of)\b", re.I)


def over(root: Path, use: dict, text: str, song: str = "", sections: Optional[list] = None, service: str = "", **more) -> str:
    """What to tell the model when its list of sections leaves out a kind nobody mentioned: "without the inst" lost a chorus too."""
    if not sections or not OFF.search(text) or RANGE.search(text):
        return ""
    got = song_sections(root, song or use.get("song") or "")
    rows = _order(actions._read(actions._song_folder(root, got["song"])), _playing(root, use, got["song"], service)[0], got["sections"])
    try:
        mine = [int(n) - 1 for n in sections]
    except (TypeError, ValueError):
        return ""
    kind = lambda n: _kind(re.split(r"[\s\d]", n)[0])
    told = {_kind(m.group(2)) for m in SAID.finditer(text)}
    lost = [r for r in rows if r["at"] not in mine and kind(r["name"]) not in told]
    if not lost or len(lost) == sum(r["at"] not in mine for r in rows):
        return ""
    return (f"That also leaves out {_and([r['name'] for r in lost])}, which they didn't say. Call set_order again with those kept: sections "
            + json.dumps([r["at"] + 1 for r in rows if r["at"] in mine or r in lost]) + ".")


def change_part(root: Path, use: dict, text: str = "", song: str = "", part: str = "", play: Optional[list] = None, how: str = "",
                name: str = "", service: str = "") -> dict:
    """One part of what the song plays now, changed: everything else stays as it is, with its fades and cues."""
    if not how:                                         # "repeat the last chorus before the ending"
        beside = re.search(rf"\b(before|after)\s+(the\s+)?{re.escape(re.sub(r'^(the|its) +', '', str(part).strip().lower()))}(?!\w)", text.lower()) if part and play else None
        how = beside.group(1) if beside else "instead"
    folder = actions._song_folder(root, song or use.get("song") or "")
    s, got = actions._read(folder), song_sections(root, song or use.get("song") or "")
    sections = got["sections"]
    base, called = _playing(root, use, got["song"], service)
    rows = _order(s, base, sections)
    names, notes, new = ", ".join(r["name"] for r in rows), [], []
    for w in [play] if isinstance(play, (str, int)) else play or []:
        if isinstance(w, (int, float)) or str(w).strip().isdigit():
            n = int(w)
            if not 1 <= n <= len(sections):
                raise ValueError(f"The song has no section {n}: they go from 1 to {len(sections)}.")
            new.append(n - 1)
            continue
        hits, sure = _find(w, sections)
        if not hits:
            raise ValueError(f"The song has no section {str(w)!r}. It has: {', '.join(x['name'] for x in sections)}. Tell them so.")
        new.append(hits[0])
        quiet = re.match(WHICH, str(w), re.I) and str(w).split()[0].lower() in QUIET
        if not sure and len(hits) > 1 and not (quiet and sections[hits[0]].get("down")):
            notes.append(f"It could also be {_or([sections[i]['name'] for i in hits[1:]])}.")
    # which blocks it's about
    word = re.sub(r"^(the|its)\s+", "", str(part or "").strip().lower())
    # "add a down chorus intro" is another intro in place of the one it has, not one more ahead of it, unless they say so
    another = re.search(r"\bintro\b", text, re.I) and not re.search(r"\b(before|ahead of|keep|both)\b", text, re.I)
    edge = 0 if re.fullmatch(r"(very )?(beginning|start|top|front)", word) else len(rows) if word in ("end", "very end") and how != "instead" else None
    if edge is not None:
        lo = hi = edge
        if edge == 0 and another and rows[0]["name"].lower().startswith("intro"):
            word, edge, how = "intro", None, "instead"
    if edge is None:
        if word.isdigit():
            hits, sure = [i for i, r in enumerate(rows) if r["at"] == int(word) - 1], True
        else:
            if not play and _out_already(word, sections, rows):
                raise ValueError(f"What it plays now has no {part!r}. It plays: {names}. Tell them so.")
            hits, sure = _find(word, rows)
        if not hits and _kind(word) == "Intro" and play:
            lo = hi = 0                                 # it has none: this becomes it
        elif not hits:
            raise ValueError(f"What it plays now has no {part!r}. It plays: {names}." + (" Tell them so." if part else " Say which of those to change, as part."))
        else:
            run = sorted(hits)
            joined = all(b == a + 1 for a, b in zip(run, run[1:]))
            if not sure and not (joined and not re.search(r"\d", word)) and _kind(word) not in ("Intro", "Ending", "Outro"):
                raise ValueError(f"It plays more than one: {', '.join(rows[i]['name'] for i in run)}. Use one of those names as part, or ask which.")
            if sure:
                run = hits[:1]
            elif not joined:
                run = run[:1] if _kind(word) == "Intro" else run[-1:]
            lo, hi = run[0], run[-1] + 1
            if how == "before" and _kind(word) == "Intro" and another:
                how = "instead"
            if how == "before":
                hi = lo
            elif how == "after":
                lo = hi
    gone = rows[lo:hi]
    if not new and not gone:
        raise ValueError("Say what should play there: give play the section numbers.")
    after = rows[:lo] + [{"item": None, "at": i} for i in new] + rows[hi:]
    if not after:
        raise ValueError("That would leave nothing to play.")
    seq = _sequence_of(s, after)
    added = [sections[i]["name"] for i in new]
    was = _and([r["name"] for r in gone]) if gone else ""
    if added and gone:
        short = f"{_and(added)} instead of {was}"
    elif added:
        short = f"{_and(added)} added " + ("at the beginning" if not lo else "at the end" if lo == len(rows) else f"before {rows[lo]['name']}")
    else:
        short = f"without {was}"
    what = (f"That’s {short}. The rest plays as it does now" + (f", from the arrangement “{called}”" if called and base else "") + ". " + " ".join(notes)).strip()
    name = name or (f"{added[0]} intro" if added and not lo else f"No {gone[0]['name']}" if not added else f"With {added[0]}")
    return propose(root, use, got["song"], name, service=service, part={
        "sections": [r["at"] + 1 for r in after], "sequence": seq, "what": what, "short": short[0].upper() + short[1:], "part": True, "start": called if base else ""})


def _or(x: List[str]) -> str:
    return x[0] if len(x) == 1 else ", ".join(x[:-1]) + " or " + x[-1]


def propose(root: Path, use: dict, song: str = "", name: str = "", sections: Optional[list] = None, arrangement: str = "", service: str = "",
            only_save: bool = False, stop_before: Optional[bool] = None, part: Optional[dict] = None) -> dict:
    """Work out a change without saving it. Bridgework, not the model, finds the song's place in the service and a name
    that's free. ValueError tells the model what's wrong."""
    from . import app, editor
    folder = actions._song_folder(root, song or use.get("song") or "")
    s = actions._read(folder)
    got = song_sections(root, str(song or use.get("song")))
    labels = [x["name"] for x in got["sections"]]
    saved = app.saved_arrangements(folder)
    if arrangement and (not sections or any(a["name"].lower() == str(arrangement).strip().lower() for a in saved)):
        name, sections = arrangement, None          # one that's saved and named wins over sections
    name = " ".join(str(name or "").split())[:60] or "New arrangement"
    c = {"song": got["song"], "title": got["title"], "existing": False, "sections": None}
    again = {"song": song, "name": name, "sections": sections, "service": service, "only_save": only_save, "stop_before": stop_before, "part": part}
    if part:                                                # change_part worked it out
        c.update(part)
    elif sections:
        if all(isinstance(n, float) and n == int(n) or isinstance(n, str) and n.isdigit() for n in sections):
            sections = [int(n) for n in sections]
        numbers = actions._numbers(s, sections)
        c.update(sections=numbers, sequence=actions._sequence(s, numbers), what=_in_words(numbers, labels), short=_short(numbers, labels))
    keep = _saving(root, use, got["song"], service) if part or sections else {}
    if sections and not part and not keep.get("told"):      # a whole order: only put in the one they're on when they say so
        keep = {"why": keep["why"], "ask": keep.get("ask") or keep.get("update"), "others": keep.get("others") or []}
    if keep.get("update"):
        if c["sequence"] == keep["was"]:
            raise ValueError(f"“{keep['update']}” plays exactly this already. Tell them so.")
        c.update(name=keep["update"], update=True, was_sequence=keep["was"], told=keep["told"], saving=keep["why"])
    elif part or sections:
        if keep.get("name") and not (part or {}).get("named"):      # one more change to what's waiting: still the same arrangement
            name = keep["name"]
        c["saving"] = keep.get("why") or "Saved as a new arrangement."
        if part and "start" in part:
            c["start"] = part["start"] or "the whole song"
            if not keep.get("name"):
                c["saving"] = c["saving"].replace("Saved as a new arrangement", f"Saved as a new arrangement, starting from {'“' + part['start'] + '”' if part['start'] else 'the whole song'}", 1)
                c["saving"] = c["saving"].replace(f"“{part['start']}”. “{part['start']}” stays", f"“{part['start']}”, which stays", 1)
        same = next((a["name"] for a in saved if a["sequence"] == c["sequence"]), None)
        if keep.get("ask") and not same:
            c["either"] = {"called": keep["ask"], "others": keep["others"], "again": again}
        c.update({"name": same, "existing": True, "saving": ""} if same else
                 {"name": _free(editor.clean_arrangements([{"name": name, "sequence": c["sequence"]}], folder.name)[0]["name"], [a["name"] for a in saved])})
    else:
        a = next((a for a in saved if a["name"].lower() == name.lower()), None)
        if a is None:
            raise ValueError(f"The song has no arrangement called {name!r}. It has: {', '.join(a['name'] for a in saved) or 'none of its own'}. "
                             "To make a new one, call again with sections: every section number to play, in order.")
        c.update(name=a["name"], existing=True, saving="", sequence=a["sequence"], what=f"That’s the arrangement {got['title']} already has.", short="Already saved with the song")
    c["then"], seconds = _bars(s, c["sequence"], labels)
    c["now"], was = _bars(s, [], labels)
    c.update(tempo=s.bpm, seconds=round(seconds), was_seconds=round(was), now_name="Whole song", used=False)
    if not only_save:
        svc = actions._service(root, service or use.get("service") or "", exact=bool(use.get("service")) and not service)
        P = app.plan_payload(root, svc["service_type_id"], svc["plan_id"])
        rows = [r for r in P["items"] if r["kind"] != "header"]
        r = _row(P, c, use)
        if r is None:
            c["note"] = f"{got['title']} isn’t in {actions._say(svc)}, so this only saves it with the song."
        elif (_opened(root, use, got["song"]) or ("", ""))[1] not in ("", r["arrangement"]) and not c["existing"]:
            base = _opened(root, use, got["song"])          # they're working on one this service doesn't play: it goes on playing its own
            c["now"], was = _bars(s, base[0], labels)
            c.update(was_seconds=round(was), now_name=base[1], note=f"{_day(svc)} keeps playing {'“' + r['arrangement'] + '”' if r['arrangement'] else 'the whole song'}, so this only saves it with the song.")
        else:
            at = rows.index(r)
            before = rows[at - 1] if at else None
            if stop_before is not None and not (before and before["song"]):
                stop_before = None
            tempo = r.get("bpm_override") or s.bpm
            try:
                c["now"], was = _bars(s, r.get("sequence") or [], labels)
            except ValueError:
                pass                                # Planning Center's names a section this recording doesn't have
            row = next(i for i in actions.read_service(root, svc["folder"])["items"] if i["item"] == str(r["id"]))
            how = "straight after" if stop_before is False else "pauses" if stop_before else "pauses" if "pauses" in row.get("how", "") else "straight after"
            c.update(used=True, service=svc["folder"], called=actions._say(svc), day=_day(svc), item=str(r["id"]), st=svc["service_type_id"], plan=svc["plan_id"],
                     now_name=r["arrangement"] or "Whole song", stop_before=stop_before, was_seconds=round(was * s.bpm / tempo), seconds=round(seconds * s.bpm / tempo),
                     follows=(f"Straight after {before['title']}, no stop" if how == "straight after" else f"After {before['title']}, with a stop") if before and before["song"] else "")
            if c["existing"] and str(r["arrangement"]).lower() == c["name"].lower() and stop_before is None:
                raise ValueError(f"{got['title']} already plays {c['name']!r} in that service, and it plays exactly this. Tell them so.")
    if not c["used"] and c["existing"]:
        raise ValueError(f"The song already has exactly this, saved as {c['name']!r}. Tell them so." + (" " + c["note"] if c.get("note") else ""))
    return c


def _day(svc: dict) -> str:
    try:
        d = datetime.date.fromisoformat(actions._days(svc)[0])
        return f"{d:%b} {d.day}"
    except ValueError:
        return svc["service_type"]


def follow(root: Path, flow: dict, text: str, picked: List[dict], answer: bool, step=lambda what: None) -> Tuple[Optional[dict], Optional[dict]]:
    """(what to say, the question that's then open) for a request Bridgework works out itself, or the answer to its question."""
    from . import add_section, alt_intro, borrow, dynamics, instrumental, versions
    about = flow.get("about")
    if about == "service":
        from . import in_service
        step("Putting the change together")
        return in_service.resume(root, flow, text)
    if about == "regular":
        from . import usual
        return usual.go(root, flow, text, answer, step)
    if about == "where":
        step("Putting the change together")
        return decided(root, flow, text)
    if about == "dynamics":
        step("Working out the dynamics")
        return dynamics.go(root, flow, text, answer)
    if about == "borrow":
        step("Working out the bars")
        return borrow.go(root, flow, text, answer)
    how, what = {"add": (add_section, "new section"), "instrumental": (instrumental, "instrumental"), "tag": (versions, "tag")}.get(
        about, (versions, "shorter version") if about else (alt_intro, "intro"))
    step("Working out the " + what)
    return how.go(root, flow, text, picked, answer)


def save(root: Path, c: dict, session: str = "") -> List[dict]:
    """Save a change that was shown: the arrangement or mix with the song, then its use in the service, or neither. What undo's list has for it."""
    if c["sections"]:
        s = actions._read(actions._song_folder(root, c["song"]))
        ok = _bars(s, c["sequence"], [x["name"] for x in song_sections(root, c["song"])["sections"]])[0] == c["then"] if c.get("part") \
            else actions._sequence(s, actions._numbers(s, c["sections"])) == c["sequence"]
        if not ok:
            raise ValueError("The song's sections changed since. Ask for it again.")
    if c.get("kind") == "service":
        actions.change_service(root, c["service"], c["title"], c["ops"])
        return actions._log()[-1:]
    if "pick" in c:                                         # the regular one (usual.py)
        actions.pick_arrangement(root, c["service"], c["item"], c["pick"])
        return actions._log()[-1:]
    n, mix = 0, c.get("kind") == "mix"
    if not c["existing"]:
        if c.get("update"):
            actions.update_arrangement(root, c["song"], c["name"], c["was_sequence"], c["sequence"], session)
        elif mix:
            actions.add_mix(root, c["song"], c["name"], c["tracks"], session)
        else:
            actions.add_arrangement(root, c["song"], c["name"], c["sections"], session, c["sequence"] if c.get("part") else None)
        n = 1
    if c["used"]:
        try:
            if mix:
                actions.use_mix(root, c["service"], c["item"], c["name"])
            else:
                actions.use_arrangement(root, c["service"], c["item"], c["name"], c.get("stop_before"))
        except Exception:
            if n:
                actions.undo(root, session)        # all of it or none of it
            raise
        n += 1
    return actions._log()[-n:]


# ---- the conversation ----------------------------------------------------------------------------

class Chat:
    def __init__(self, root: Path):
        self.root, self.lock = Path(root), threading.RLock()
        self.turns: List[dict] = []
        self.about: dict = {}                               # {"song", "title", "screen": the song that was open}: what the conversation is about once a song is named
        self.steps: List[dict] = []
        self.rev, self.ids = 0, 0
        self.used: dict = {}                        # what the message being answered was about
        self.flow: Optional[dict] = None            # an alternate intro being asked about (alt_intro.py)
        self.looked: dict = {}                      # the last question about the past: the song, who, where and when (past.py)
        self.told = ""                              # what Bridgework added under the last message, for Settings > Local model
        self.job: Optional[dict] = None             # {"since", "stop", "call"}

    def state(self) -> dict:
        with self.lock:
            return {"rev": self.rev, "busy": self.job is not None, "seconds": round(time.time() - self.job["since"], 1) if self.job else 0,
                    "steps": [dict(s) for s in self.steps], "turns": json.loads(json.dumps(self.turns)), "about": dict(self.about), "model": local_model.config()["model"]}

    def _turn(self, **t) -> dict:
        self.ids += 1
        self.rev += 1
        t.update(id=self.ids, at=time.time())
        self.turns.append(t)
        return t

    def _step(self, job: dict, text: str, instead: bool = False) -> None:
        """Say what it's doing now; with `instead`, what came of it. Ends the work when it was stopped."""
        with self.lock:
            if self.job is not job or job["stop"]:
                raise local_model.Stopped
            if instead and self.steps:
                self.steps.pop()
            for s in self.steps:
                s["done"] = True
            self.steps.append({"text": text, "done": instead})
            self.rev += 1

    # ---- asking
    def send(self, parts: list, context: dict) -> None:
        clean, picked = [], []
        parts = [p for p in parts if isinstance(p, dict)] if isinstance(parts, list) else []
        for p in pointed(parts, context) if isinstance(context, dict) else parts:
            if isinstance(p, dict) and p.get("section") and isinstance(p["section"], int):
                x = {"section": p["section"], "name": str(p.get("name") or "")[:80], "song": str(p.get("song") or "")} | ({"nth": p["nth"]} if isinstance(p.get("nth"), int) else {})
                picked.append(x)
                clean.append(x)
            elif isinstance(p, dict) and isinstance(p.get("text"), str) and p["text"]:
                clean.append({"text": p["text"]})
        text, was = "", False
        for p in clean:                                 # a picked section is a word of its own, however close it's typed to the next
            x = p.get("text") or p["name"]
            text += (" " if text and ("name" in p or was) and re.match(r"\w", x) and re.search(r"[\w)]$", text) else "") + x
            was = "name" in p
        text = text.strip()
        if not text:
            raise ValueError("Type what you'd like to change.")
        if len(text) > LONGEST:
            raise ValueError("That message is too long.")
        if not local_model.config()["model"]:
            raise local_model.NotReady("There's no model picked on this Mac yet. Settings > Local model sets one up.")
        context = context if isinstance(context, dict) else {}
        with self.lock:
            if self.job:
                raise ValueError("It's still working on the last message. Stop it first, or wait.")
            self.steps, self.job = [], {"since": time.time(), "stop": False, "call": None}
            job = self.job
            past = self._past()
            self._turn(who="you", parts=clean, text=text)
        threading.Thread(target=self._work, args=(job, past, text, context, picked), daemon=True).start()

    def _past(self) -> List[dict]:
        """The conversation so far as the model is told it: what was said, and what came of each change."""
        out = []
        for t in self.turns[-HISTORY:]:
            if t["who"] == "you":
                out.append({"role": "user", "content": t["text"]})
            elif not t.get("error"):
                c = t.get("change")
                what = "" if not c else f", a mix with {c['short']}" if c.get("kind") == "mix" else f", {c['short']}" if c.get("kind") else f", sections {c['sections']}" if c["sections"] else ""
                shown = "" if not c else f"{c['title']} in {c['called']}" if c.get("kind") == "service" else f"{c['title']} plays {c['name']!r}"
                more = "" if not c else (f" [Shown: {shown}" + what
                                         + {"new": ". Not applied yet.", "applied": ". They applied it.", "cancelled": ". They cancelled it.",
                                            "undone": ". Applied, then undone.", "replaced": ". Replaced by a later one."}[c["status"]] + "]")
                if t.get("run"):
                    more = " [Shown with a button that starts it.]"
                out.append({"role": "assistant", "content": spelled(t) + more})
        return out

    def _waiting(self, service: bool = False) -> dict:
        """The change that's still waiting for an answer: "skip the instrumental" means that one. One to the service itself
        (in_service.py) waits beside one to a song: another of the same sort adds to it."""
        c = next((t["change"] for t in reversed(self.turns) if t.get("change") and (t["change"].get("kind") == "service") == service), None)
        return c if c and c["status"] == "new" else {}

    def _talked(self) -> List[list]:
        """[song, arrangement] for each the chat made or changed in this conversation: the ones a follow-up is about."""
        return [[t["change"]["song"], t["change"]["name"]] for t in self.turns
                if t.get("change") and t["change"]["status"] == "applied" and not t["change"]["existing"] and not t["change"].get("kind")]

    def _last_changed(self) -> str:
        """The song of the last change, for a message that names none with none selected."""
        return next((t["change"]["song"] for t in reversed(self.turns) if (t.get("change") or {}).get("song")), "")

    def _work(self, job: dict, past: List[dict], text: str, context: dict, picked: List[dict]) -> None:
        said: dict
        try:
            said = self._answer(job, past, text, context, picked)
            if (said.get("change") or {}).get("either"):
                said, left = either(said["change"], self.used)
                with self.lock:
                    if self.job is job:
                        self.flow = left
        except local_model.Stopped:
            said = {"text": "Stopped. Nothing was changed.", "error": "stopped"}
        except local_model.NotReady as e:
            said = {"text": str(e), "error": "model"}
        except ValueError as e:
            said = {"text": str(e), "error": "failed"}
        except Exception:
            log.exception("The chat couldn't answer")
            said = {"text": "Something went wrong in Bridgework, and nothing was changed. Try saying it another way.", "error": "failed"}
        if job.get("model") or "looking" in job:                                # where the time went, and nothing of what was said
            log.info("The chat answered in %.0f s: %.0f s in the model%s", time.time() - job["since"], job.get("model", 0),
                     f", {job['looking']:.0f} s looking through Planning Center" if "looking" in job else "")
        with self.lock:
            if self.job is job:
                self.job, self.steps = None, []
                self.looked = {} if said.get("change") or said.get("ask") else said.pop("looked", None) or self.looked
                if said.get("change"):                     # only the newest one waits for an answer
                    for t in self.turns:
                        if (t.get("change") or {}).get("status") == "new" and (t["change"].get("kind") == "service") == (said["change"].get("kind") == "service"):
                            t["change"]["status"] = "replaced"
                self._stay(context, said)
                self._turn(who="bridgework", **said)

    def _stay(self, context: dict, said: dict) -> None:
        """Keep to the song a message named, whatever is open beside the chat. The page (chContext) goes by it until another song is named or opened."""
        song = (said.get("change") or {}).get("song") or ((self.flow or {}).get("use") or {}).get("song") or (self.used.get("song") if self.used.get("named") else "")
        on = str(context.get("song") or "")
        if song:
            try:
                self.about = {"song": song, "title": song_sections(self.root, song)["title"], "screen": str(context.get("screen", on) or ""), "id": self.ids}
            except ValueError:
                pass
        elif on and on != self.about.get("song"):           # they've gone on to the one that's open
            self.about = {}

    def _answer(self, job: dict, past: List[dict], text: str, context: dict, picked: List[dict]) -> dict:
        def step(what: str, instead: bool = False) -> None:
            self._step(job, what, instead)
        from . import add_section, alt_intro, borrow, commands, dynamics, in_service, instrumental, versions

        def intro(flow: dict, answer: bool = False) -> Optional[dict]:
            here = [p for p in picked if p["song"] in ("", flow["use"].get("song"))]
            flow = dict(flow, use=dict(flow["use"], text=flow["use"].get("text") or text, talked=self._talked(), now=here, picked=flow["use"].get("picked", []) if answer else here))
            if not flow.get("about"):
                flow["use"]["either"] = True
            self.used = flow["use"]
            try:
                said, left = follow(self.root, flow, text, picked, answer, step)
            except ValueError as e:                     # worded for the model: what's meant for it alone is left out
                said, left = {"text": str(e).replace(" Tell them so.", "")}, None
            with self.lock:
                last = next((t for t in reversed(self.turns) if t["who"] == "bridgework"), {})
                if answer and left and left.get("text") != text and said and said.get("text") == last.get("text"):      # the answer didn't settle it: never the same question again
                    said, left = {"text": AGAIN}, None
                if self.job is job:
                    self.flow = left
            return said
        with self.lock:
            flow, self.flow = self.flow, None
        said = intro(flow, True) if flow else None
        if said:
            return said
        with self.lock:
            ready = next((t for t in reversed(self.turns) if t["who"] == "bridgework"), {}).get("run")
        if ready and YES.fullmatch(text):                   # it's started by its button alone
            return {"text": f"Press {ready['button']} to start it.", "run": ready}
        mine = [m["content"] for m in past if m["role"] == "user"][-2:]
        more, use = look_up(self.root, text, context, picked, self._waiting().get("song", "") or ("" if context.get("song") else self._last_changed()), step, bool(MIXING.search(" ".join([*mine, text]))), self._waiting())
        use["talked"], use["in_service"] = self._talked(), self._waiting(True)
        use["before"] = mine[-1:] if len(text.split()) < 5 else []          # "the first one": an answer about what was said before
        self.used = use
        with self.lock:
            if self.job is job:
                self.told = more.strip()
        said = self._last_set(text, use, step, job)
        if said:
            return said
        if alt_intro.wanted(text):                          # not left to the model: small ones start the song there
            return intro({"use": use, "text": text}) or {"text": STUCK}
        title = song_sections(self.root, use["song"])["title"] if use.get("song") else ""
        for about, kind in (("add", add_section), ("instrumental", instrumental), ("borrow", borrow)):
            said = intro({"about": about, "use": use, "text": text}) if kind.wanted(text, title) else None
            if said:
                return said
        if dynamics.wanted(text, title):
            said = intro({"about": "dynamics", "use": use, "text": text})
            if said:
                return said
        about = versions.wanted(text, title)
        if about:
            said = intro({"about": about, "use": use, "text": text})
            if said:
                return said
        looked = self.looked
        on = bool(looked and AFTER_PAST.search(text) and not TO_COME.search(text))
        if on:                                              # the song that's open would mislead it
            more += (f"\n\n[They just asked about {looked['title']} in past services. Unless they name another song, this is about {looked['title']} too: "
                     "call last_played with that song, and the person if they name one.]")
        back = on or bool(PAST.search(text))
        if ASKS_PAST.match(text) and PAST.search(text) and not TO_COME.search(text) and (use["song"] and use["named"] or (use["song"] or on) and THIS_SONG.search(text) and len(text.split()) < 10):
            return self._looked_up({}, text, use, step, looked if on else {}, job)      # nothing for the model to work out, and it's the slow part
        before = next((m["content"] for m in reversed(past) if m["role"] == "assistant"), "")
        again = told = checked = False
        messages = [{"role": "system", "content": instructions()}, *past,
                    {"role": "user", "content": text + more}]
        list_, wrong = tools(), {}

        def hold(call):
            job["call"] = call
            if job["stop"]:
                call.stop()
        for _ in range(ROUNDS):
            step("Working it out")
            began = time.time()
            try:
                m = local_model.answer(messages, list_, hold)
            finally:
                job["model"] = job.get("model", 0) + time.time() - began
            if not m["calls"] and "?" in m["content"] and difflib.SequenceMatcher(None, before.lower(), m["content"].lower()).ratio() > .7:
                if again:
                    return {"text": STUCK}
                again = True                                # small models can go round in circles: one nudge, then it's said
                messages += [{"role": "assistant", "content": m["content"]},
                             {"role": "user", "content": "[From Bridgework: you asked that already, and they answered. Use their answers and call an action now, or say in one sentence that the chat can't do it. Ask nothing.]"}]
                continue
            if not m["calls"] and not told and (back or PROMISED.search(m["content"]) or "[Shown" in m["content"]):
                told = True
                messages += [{"role": "assistant", "content": m["content"]}, {"role": "user", "content": "[From Bridgework: " + (
                    "you can't know that without looking. Call last_played now.]" if back else "that was only said, not done. Call the action now.]")}]
                continue
            if not m["calls"] and back:        # told to look, and still answering from nowhere: better none than a made-up key
                return {"text": NOT_LOOKED_UP}
            if not m["calls"] and CANT_SAID.match(m["content"]):        # said instead of called: where it's done is then a guess of the model's
                return {"text": CANT["other"], "place": text[:80]}
            if not m["calls"] and use["service"] and in_service.lists(self.root, use, m["content"]):       # every song, written out: the same as a table
                return in_service.run(self.root, use, "check_service", {"about": "songs"}, text)[0]
            if not m["calls"]:
                return {"text": m["content"] or "I don’t have an answer to that. Try saying it another way."}
            messages.append({"role": "assistant", "content": m["content"], "calls": m["calls"]})
            for c in m["calls"]:
                try:
                    if (c["name"] in commands.BY or c["name"] == "propose_mix") and c["args"].get("song") and use["song"]:
                        try:
                            other = song_sections(self.root, str(c["args"]["song"]))
                        except ValueError:                  # said further on, in its own words
                            other = None
                        if other and other["song"] != use["song"] and strayed(" ".join([*mine, text]), other["title"]):
                            c["args"] = dict(c["args"], song=use["song"])       # they're on this one, and named no other
                    if c["name"] == "cant_do":
                        place = " ".join(str(c["args"].get("place") or "").split())[:80]
                        return {"text": CANT.get(c["args"].get("about"), CANT["other"]), **({"place": place} if place else {})}
                    if c["name"] in commands.BY:
                        step("Getting it ready" if c["name"] in commands.IN_PAGE else "Putting the change together")
                        here = [p for p in picked if p["song"] in ("", use["song"])]
                        name, args = commands.settled(self.root, use, c["name"], commands.joined(c, m["calls"]), text, here)
                        off = "" if checked else commands.doubt(self.root, use, name, args, text)
                        if off:
                            checked = True                  # said once: it may have had it right
                            raise ValueError(off)
                        self.used = dict(use, now=here, picked=here, **({"either": True} if name == "new_intro" else {}))
                        said, left = commands.run(self.root, self.used, name, args, text, here)
                        with self.lock:
                            if self.job is job:
                                self.flow = left
                        return said
                    if c["name"] == "propose_mix":
                        step("Putting the mix together")
                        args = {k: v for k, v in c["args"].items() if k in MIX["parameters"]["properties"] and v not in (None, "", [])}
                        change = propose_mix(self.root, use, **args)
                        return {"text": change["what"] + (" " + change["note"] if change.get("note") else ""), "change": dict(change, status="new")}
                    if c["name"] == "last_played":
                        return self._looked_up(c["args"], text, use, step, looked if on else {}, job)
                    out = self._look(c["name"], c["args"], step)
                except (ValueError, TypeError) as e:
                    out = {"error": str(e)}
                    k = json.dumps([c["name"], c["args"], str(e)], sort_keys=True, default=str)
                    wrong[k] = wrong.get(k, 0) + 1
                    if wrong[k] > 2:
                        return {"text": "I couldn’t work that out. Try saying which song and which sections."}
                messages.append({"role": "tool", "id": c["id"], "name": c["name"], "content": json.dumps(out, ensure_ascii=False)})
        return {"text": "I couldn’t work that out. Try saying which song and which sections."}

    def _last_set(self, text: str, use: dict, step, job: dict) -> Optional[dict]:
        """What a past service's set had, or who was on a part. None: that isn't what they ask. Nothing in it is for the model to work out."""
        looked = self.looked
        part, about = last_set.part_wanted(text, looked), last_set.wanted(text, looked)
        if not part and not about:
            return None
        song, title = "", ""
        if use["song"] and (use["named"] or not looked or THIS_SONG.search(text)):
            got = song_sections(self.root, use["song"])
            song, title = got["song"], got["title"]
        elif looked:
            title = looked["title"]
        if about == ["controller"] and not (use["song"] and use["named"]) and not THIS_SONG.search(text) and not last_set.follows(text, looked):
            song = title = ""                               # the one for the service, whatever song is open
        elif not title:
            return {"text": "Which song? Say its name, like “what mix did we use last time we did Goodness?”"}
        here, back = use["service"].split("/")[0] if use["service"] and not past.ANYWHERE.search(text) else "", bool(looked and EARLIER.search(text))
        if part is None:
            step("Looking in the sets you built")
            out = last_set.answer(self.root, about, song, title, here, looked.get("at", "")[:10] if back else "")
            return out if out.get("table") or about != ["arrangement"] else None        # Planning Center may know the arrangement
        began, told = time.time(), {"person": ""}
        try:
            out = past.who_played(title, *part, text, [title], step, here=here, before=looked.get("at", "") if back else "", told=told)
            return {**out, "looked": told}
        except ValueError as e:
            return {"text": str(e)}
        except (pc.NotSignedIn, OSError, urllib.error.HTTPError) as e:
            log.info("Planning Center didn't say who was on a part: %s", e)
            return last_set.team(self.root, *part, song, title, here, looked.get("at", "")[:10] if back else "") or {
                "text": str(e) if isinstance(e, pc.NotSignedIn) else "Planning Center didn’t answer. Try again in a minute."}
        finally:
            job["looking"] = time.time() - began

    def _looked_up(self, args: dict, text: str, use: dict, step, looked: dict, job: dict) -> dict:
        began = time.time()
        try:
            return self._last(args, text, use, step, looked)
        finally:
            job["looking"] = time.time() - began

    def _last(self, args: dict, text: str, use: dict, step, looked: dict) -> dict:
        """What Planning Center has on a song's past, worded by Bridgework. `looked`: the question this one follows."""
        song, person = str(args.get("song") or "") or use["song"], str(args.get("person") or "")
        try:                                                # the model may give its folder
            song = song_sections(self.root, song)["title"]
        except ValueError:
            pass
        if looked and not songs_in(text, [song]):           # "what key did Robin sing it in": not the song that's open
            song = looked["title"]
        if not person:                                      # small models leave the name out, and the same answer comes again
            person = next((m.group(1) for m in SINGER.finditer(text) if m.group(1).lower() not in NOT_SINGER and m.group(1).lower() not in song.lower()), "").capitalize()
        if not person and looked and not re.search(r"\b(we|who|anyone)\b", text, re.I):
            person = looked["person"]
        svc, _ = _items(self.root, {"service": use["service"]})
        near = [i["title"] for i in (svc or {}).get("items", []) if i.get("song")]
        from . import app
        at = (svc or {}).get("service") or use["service"]
        here = next((s for s in app.saved_services(self.root) if s["folder"] == at), {})
        told: dict = {}
        try:
            out = {"text": past.last_played(song, person, text, near, step, told=told, before=looked.get("at", "") if EARLIER.search(text) else "",
                                            here=looked.get("here") or next((str(here[k]) for k in ("service_type_id", "service_type") if here.get(k)), ""))}
            shown = told.pop("shown", None)
            if shown:                                       # the short of it, and the rest as a table
                out = {"text": shown["line"], "table": shown["table"]}
            return {**out, "looked": {**looked, **told, "about": None, "part": None}}
        except (ValueError, pc.NotSignedIn) as e:
            return {"text": str(e)}
        except (OSError, urllib.error.HTTPError):
            log.exception("Planning Center didn't answer the chat")
            return {"text": "Planning Center didn’t answer. Try again in a minute."}

    def _look(self, name: str, args: dict, step) -> dict:
        if name == "read_service":
            step("Reading the service")
            got = actions.read_service(self.root, str(args.get("service") or ""))
            step(f"Found {got['called']}", instead=True)
            return got
        if name == "read_song":
            step("Reading the song's sections")
            got = song_sections(self.root, str(args.get("song") or ""))
            step(f"Read the sections of {got['title']}", instead=True)
            return got
        raise ValueError(f"There's no action {name!r}.")

    def stop(self) -> None:
        with self.lock:
            job = self.job
            if job:
                job["stop"] = True
        if job and job["call"]:
            job["call"].stop()

    def clear(self) -> None:
        self.stop()
        with self.lock:
            self.about = {}
            self.job, self.turns, self.steps, self.told, self.flow, self.looked = None, [], [], "", None, {}
            self.rev += 1

    # ---- a change: nothing is saved until Apply
    def _change(self, id_: int, *status: str) -> dict:
        c = next((t["change"] for t in self.turns if t["id"] == id_ and t.get("change")), None)
        if c is None or c["status"] not in status:
            raise ValueError("That change isn't waiting any more.")
        return c

    def apply(self, id_: int, session: str = "") -> None:
        """Save it: the arrangement with the song, then its use in the service. `session`: the page's Song editor window, if
        it has the song open."""
        with self.lock:
            c = self._change(id_, "new")
            c.update(log=save(self.root, c, session), status="applied")
            self.rev += 1

    def cancel(self, id_: int) -> None:
        with self.lock:
            self._change(id_, "new")["status"] = "cancelled"
            self.rev += 1

    def undo(self, id_: int, session: str = "") -> None:
        with self.lock:
            c = self._change(id_, "applied")
            mine, have = c["log"], actions._log()
            if have[-len(mine):] != mine:
                raise ValueError("Something else was changed after this. Undo that first, or change it back in Bridgework.")
            for i in range(len(mine)):
                actions.undo(self.root, session)
                c["log"] = mine[:len(mine) - 1 - i]
            c["status"] = "undone"
            self.rev += 1


def instructions() -> str:
    """What's sent with every message: Bridgework's own, then the person's notes from Settings > Local model."""
    today, notes = datetime.date.today(), local_model.config()["notes"]
    return SYSTEM.replace("{today}", f"{today:%A}, {today.isoformat()}") + (
        "\nThe person's own notes, about what their words mean and how they like things done. Go by them, but they don't change what you can do:\n" + notes if notes else "")


def knows(root: Path) -> dict:
    """What the model is given, for Settings > Local model > What it knows: the very text it's sent."""
    return {"instructions": instructions(), "notes": local_model.config()["notes"],
            "actions": [{"name": t["name"].replace("_", " ").capitalize(), "about": t["description"]} for t in tools()], "told": chat(root).told}


_CHATS: Dict[str, Chat] = {}
_LOCK = threading.Lock()


def chat(root: Path) -> Chat:
    with _LOCK:
        return _CHATS.setdefault(str(Path(root).resolve()), Chat(Path(root)))


def get(root: Path, path: str, q: dict) -> dict:
    """GET /api/chat…"""
    if path == "/api/chat":
        return chat(root).state()
    if path == "/api/chat/knows":
        return knows(root)
    if path == "/api/chat/model":
        return local_model.status(start=q.get("start") == "1")
    raise KeyError(path)


def post(root: Path, path: str, body: dict) -> dict:
    """POST /api/chat/…: the conversation afterwards, or for the model, what Settings shows."""
    c = chat(root)
    what = path[len("/api/chat/"):]
    if what == "sections":
        return sections_for(root, str(body.get("text") or "")[-LONGEST:], body.get("context") if isinstance(body.get("context"), dict) else {})
    if what.startswith("model"):
        do = what[len("model/"):]
        model = str(body.get("model") or "")
        if what == "model":
            local_model.configure({k: body[k] for k in ("model", "address", "think", "keep", "notes") if k in body})
        elif do == "try":
            return local_model.try_it()
        elif do in ("install", "stop", "unload"):
            {"install": local_model.install, "stop": local_model.stop_download, "unload": local_model.unload}[do]()
        elif do in ("download", "remove"):
            {"download": local_model.download, "remove": local_model.remove}[do](model)
        else:
            raise KeyError(path)
        return local_model.status()
    session = str(body.get("session") or "")
    if what == "send":
        c.send(body.get("parts"), body.get("context"))
    elif what == "stop":
        c.stop()
    elif what == "clear":
        c.clear()
    elif what in ("apply", "undo"):
        {"apply": c.apply, "undo": c.undo}[what](int(body["id"]), session)
    elif what == "cancel":
        c.cancel(int(body["id"]))
    else:
        raise KeyError(path)
    return c.state()
