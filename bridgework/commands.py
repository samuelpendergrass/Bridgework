"""The commands the chat and the Claude add-on can turn a person's words into (docs/chat.md, addon.py), each with its blanks.

The model picks a command and fills in only what was said. Bridgework takes out a blank the message has nothing for, and asks for
what's still missing with the questions it already has (alt_intro, add_section, instrumental, borrow, versions). To have the chat
do something new, add a command here with what it does in a sentence or two; the wordings are the model's job.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import List, Optional

from . import actions, add_section, alt_intro, borrow, chat, dynamics, fades, in_service, instrumental, usual, versions

_s = lambda about: {"type": "string", "description": about}
_list = lambda about: {"type": "array", "items": {"type": "string"}, "description": about}
SONG = _s("Only when it isn't the song Bridgework looked up: its title")
NAME = _s("What to call the arrangement, only if they give a name")
SAVE = {"type": "boolean", "description": "true only when they say not to put it in a service"}
STOP = {"type": "boolean", "description": "true only if they ask for a stop or pause before the song"}


WHOLE = ("between_songs", "service_start", "skip_item", "check_service", "build_set")        # about the service, not one song
IN_PAGE = ("build_set", "rehearsal_tracks")        # the page makes these, when a button is pressed (chat_files.py)
ON = lambda about: {"type": "string", "enum": ["on", "off"], "description": about}


def _command(name: str, title: str, about: str, needed=(), /, **blanks) -> dict:
    """`title` is the button or heading a person would see; `about` is what the model is told."""
    return {"name": name, "title": title, "description": about, "parameters": {"type": "object", "required": list(needed), "properties": {**blanks, **({} if name in WHOLE else {"song": SONG})}}}


COMMANDS: List[dict] = [
    _command("new_intro", "Give a song another intro", "Change how a song opens, and keep the rest of it: a big, new, alternate or full band intro, or opening on some other section's music before the song goes on as usual.",
             made_from=_s("The section whose music it uses. Leave out if they didn't name one"),
             dynamics=_s("The section whose dynamics the first verse should have. Leave out unless they said")),
    _command("add_section", "Add a section", "Put in a new section the song doesn't play there: a turnaround, an instrumental, a breakdown, some bars of music between two sections. Not for playing a section twice.",
             kind={"type": "string", "enum": ["Turnaround", "Instrumental", "Interlude", "Breakdown", "Vamp", "Tag", "Section"], "description": "Instrumental when it's only described as music or band"},
             after=_s("The section it comes after"), before=_s("The section it comes before, if they say that instead"),
             made_from=_s("The section whose music it uses. Leave out if they didn't say. The section it goes after or before isn't it"),
             bars=_s("How much of that section: all, first 2, last 4, or 4 when they don't say which. Leave out if they didn't say")),
    _command("make_instrumental", "Make a section instrumental", "Take the singing out of a section the song already plays, so only the band is heard there.", ("sections",),
             sections=_list("The sections that become instrumental"),
             music=_s("own: they said to keep its own music or just take the vocals out. Or the section whose music should play there. Leave out if they didn't say"),
             lyrics={"type": "string", "enum": ["on", "off"], "description": "Only if they say whether the words stay on the screen"}),
    _command("use_dynamics", "Use another section's dynamics", "Play sections the way the band plays another section (its dynamics, energy, feel, size), with their own lyrics.", ("like", "sections"),
             like=_s("The section whose band is wanted"), sections=_list("The sections that should sound like it")),
    _command("borrow_bars", "Use some bars of another section", "Play a few bars of one section inside another. Only for some bars, never a whole section.", ("made_from",),
             made_from=_s("The section the bars come from"), bars=_s("Which bars of it: first 4, last 2, 3 to 4, first half. Leave out if they didn't say"),
             into=_s("The section they're played in"), place=_s("Where in that section: first 4, last 2. Leave out if they didn't say")),
    _command("fade", "Fade a section or a track", "Fade a section in at its start or out at its end, or only some of its tracks (drums, keys, BGVs).", ("section",),
             section=_s("The section it happens in"), way={"type": "string", "enum": ["in", "out", "both"], "description": "in at the section's start, out at its end"},
             length=_s("How long, in their words: 4 beats, 2 seconds, half a bar, the whole section. none to take a fade off. Leave out if they didn't say"),
             tracks=_list("The tracks or instruments that fade, when it isn't the whole section")),
    _command("crossfade", "Crossfade two sections", "Blend one section into the next one: the first fades out while the second fades in.",
             out_of=_s("The section that fades out"), into=_s("The section that fades in"),
             length=_s("How long, in their words: 4 beats, 2 seconds, 1 bar. none to take it off. Leave out if they didn't say")),
    _command("leave_out", "Leave sections out", "Take sections out of what the song plays now, or jump from one section to a later one. Everything else stays. Not for songs, and not for how a song opens.",
             sections=_list("Every section to take out, by its exact name"),
             jump_from=_s("Instead of sections, when they say to go straight from one section to another: the one before the jump"), jump_to=_s("The section it jumps to"), name=NAME),
    _command("repeat_section", "Repeat a section", "Play a section the song already plays one more time, right after itself.", ("section",), section=_s("The section to repeat, by its exact name"),
             times={"type": "integer", "description": "How many times it plays in all. 2 if they don't say"}),
    _command("play_from", "Play part of a song, or use it as a tag", "Play one stretch of the song and nothing else of it: pick it up at a section and play on, or finish after a section. Also for using a song as a tag. If they repeat or skip something on the way, it's set_order.",
             start=_s("The first section to play. Leave out when they only say where it finishes"), end=_s("The last section to play, when they say where to stop or finish. Leave out to play to the song's own ending"),
             tag={"type": "boolean", "description": "true when they call it a tag"}, name=NAME, only_save=SAVE, stop_before=STOP),
    _command("make_shorter", "Make a song shorter", "Only when the song is too long or has to take less time, and they don't say which sections go.",
             length=_s("How long it should be, or how much shorter, in their words. Leave out if they didn't say")),
    _command("set_order", "Set the whole order", "Play a list of sections they spell out one by one, in that order.", ("sections",), sections=_list("Every section to play, in order. One that plays twice is listed twice"),
             name=NAME, only_save=SAVE, stop_before=STOP),
    _command("use_arrangement", "Use a saved arrangement", "Play an arrangement the song already has, by its name.", ("arrangement",), arrangement=_s("The saved arrangement's name"), stop_before=STOP),
    _command("use_regular", "Go back to the regular arrangement", "Play the regular, normal, usual or original version of the song, or the one Planning Center has. Bridgework knows which those are."),
    _command("change_song", "Change a song's key, tempo or mix", "Change how a whole song plays in this service: its key, its tempo, a saved mix, or when its lyrics show.",
             key=_s("The key, such as Bb, or how far: up 2, down a half step, original. Too high or low to sing is this: lower or higher"), tempo=_s("The BPM, or the change: 72, 3 faster, slower, original"),
             mix=_s("A saved mix's name, or none. For tracks off, quieter or louder it's propose_mix"),
             lyrics_timing=_s("How much earlier or later the words show: 1 beat earlier"), lyrics_layout=_s("A lyrics layout's name, such as 2 Line")),
    _command("slow_down", "Slow down partway through", "Change tempo partway through a song, easing into a section and staying there.", section=_s("The section it slows down into"),
             by=_s("How many BPM, or to what: 5, to 64. none to take it off. Leave out if they didn't say"), over=_s("Over how long, such as 2 bars. Leave out if they didn't say"), faster={"type": "boolean", "description": "true when it speeds up"}),
    _command("section_switch", "Loop a section, or hide its lyrics", "Loop (vamp) sections until someone moves on, or turn the words on the screen off or on in them.", ("sections",),
             sections=_list("The sections, or all"), loop=ON("on to loop, off to stop looping"), lyrics=ON("off to hide the words, on to show them")),
    _command("between_songs", "Change what's between two songs", "Change what happens from one song to the next: the time or gap between, whether playback stops, or a pad.",
             after=_s("The song it comes after, or all"), before=_s("The song it comes before, if they say that one"),
             time=_s("2 bars, 4 beats, 3 seconds, 1 bar longer, shorter, or as close as possible"), play={"type": "string", "enum": ["stop", "straight"], "description": "stop: pause there. straight: go right on, no stop"}, pad=ON("A pad or drone under the change")),
    _command("service_start", "Change how the service starts", "How the countdown leads into the first song.",
             how={"type": "string", "enum": ["hold", "straight", "none"], "description": "hold: a call to worship, a pad held before the song. straight: right into the song. none: no pad"}, length=_s("How long the pad holds, such as 3 minutes")),
    _command("skip_item", "Leave a song or item out", "Skip a whole song or item in this service, so none of it plays, or put it back.", what=_s("The song or item"), put_back={"type": "boolean", "description": "true to put it back in"}),
    _command("check_service", "Check a service", "Answer which songs are in the service, with their keys and who leads them, what it still needs before it's ready, how long its songs are, or their tempos.",
             about={"type": "string", "enum": ["songs", "ready", "length", "keys"], "description": "songs: what's in it, the keys, who leads. ready: what's missing or left to do. keys: keys and tempos"}),
    _command("build_set", "Build the Live set", "Make the Ableton Live set file of the whole service. Not for building an arrangement or a part of a song."),
    _command("rehearsal_tracks", "Export rehearsal tracks", "Make practice audio files for the band and singers, of one song or the whole set. Not for stems or lyrics.",
             parts=_list("The instruments or voices they're for, only if they name some"), files={"type": "string", "enum": ["focus", "practice"], "description": "Only if they want just one: focus has their part loud, practice is without it"},
             format={"type": "string", "enum": ["mp3", "m4a"], "description": "Only if they say"}, leave_out=_list("click, guide or pads, if they don't want it in the files"), key=_s("The key, only if they name one")),
    _command("not_sure", "Ask which one", "When what they want could be two or more different commands, or nothing says what should change (bigger, different, better): ask them. Bridgework already asks for blanks, so never use this for a missing blank.",
             ("question", "choices"), question=_s("One short question"), choices=_list("Two to four things they could mean, each a full request in a few words, such as: Add a big intro")),
]
BY = {c["name"]: c for c in COMMANDS}

def tools() -> List[dict]:
    return [{k: c[k] for k in ("name", "description", "parameters")} for c in COMMANDS]


_kind = lambda name: chat._kind(re.split(r"[\s\d]", str(name).strip())[0]) if str(name).strip() else None
_COUNTS = re.compile(r"\d|\b(?:bars?|measures?|half|all|whole|entire|full|one|two|three|four|five|six|seven|eight)\b", re.I)


def grounded(args: dict, text: str, picked: List[str], title: str, command: str) -> dict:
    """The blanks without the ones nothing in the message is about: a small model fills them in to be helpful, and then
    Bridgework wouldn't ask. Only the blanks it can ask for."""
    plain = dynamics._plain(text, title)
    place = re.compile(r"\b(before|ahead of) (the )?$", re.I)      # "a huge intro before verse 1": verse 1 is where it goes
    said = [_kind(m.group(2)) for m in dynamics._said(plain) if command != "new_intro" or not place.search(plain[:m.start()])] + [_kind(p) for p in picked]
    out = dict(args)
    for k in ("made_from", "music", "start", "end", "dynamics"):
        v = out.get(k)
        if not v or k == "music" and str(v).lower() == "own" or command == "play_from" and k == "start" and not out.get("tag"):
            continue
        used = [_kind(out[x]) for x in ("after", "before") if out.get(x)] + ([_kind(out["kind"])] if out.get("kind") not in (None, "Section") and _kind(out["kind"]) in said else [])
        left = list(said)
        for u in used:                                  # named as the place, or as what's added: that's not where its music is from
            if u in left:
                left.remove(u)
        if _kind(v) not in left:
            del out[k]
    for m in reversed(dynamics._said(plain)):           # the 2 of "chorus 2" isn't a number of bars
        plain = plain[:m.start()] + " " + plain[m.end():]
    if out.get("bars") and not _COUNTS.search(plain):
        del out["bars"]
    return out


def joined(call: dict, calls: List[dict]) -> dict:
    """The blanks of a call. Small models leave out two sections with two calls: that's one change."""
    all_ = [x["args"] for x in calls if x["name"] == call["name"]]
    if call["name"] == "leave_out" and len(all_) > 1 and all(isinstance(a.get("sections"), list) for a in all_):
        return dict(call["args"], sections=list(dict.fromkeys(str(x) for a in all_ for x in a["sections"])))
    return call["args"]


_REST = re.compile(r"\b(everything else|(the )?rest (of it|of the song|as|like|is|stays)|then (as|like) (normal|usual|always)|(as|like) we (normally|usually|always))", re.I)
_FINISH = re.compile(r"\b(finish|end|ends|ending|done|stop|stops|wrap|over|out) ?(it |up |it up )?(on|with|after|once|at|when)\b", re.I)
_START = re.compile(r"\b(from|start|starts|starting|begin|begins|open|pick|picks|jump|come in|straight in|go(ing)? (right |straight )?(in)?to)\b", re.I)


def settled(root: Path, use: dict, name: str, args: dict, text: str, picked: List[dict]):
    """(the command, its blanks), with the mix-ups put right that small models make often and where what was said is plain."""
    song = {k: args[k] for k in ("song",) if args.get(k)}
    if name == "new_intro" and alt_intro.GONE.search(text) and not alt_intro.wanted(re.sub(alt_intro.GONE, " ", text)):
        return "leave_out", dict(song, sections=["Intro"])          # "lose the intro"
    if name not in ("use_regular", "use_mix", *IN_PAGE) and usual.wanted(text) and (song or use.get("song")):
        have = chat.song_sections(root, args.get("song") or use["song"])["arrangements"]
        if not any(re.search(rf"(?<!\w){re.escape(a['name'])}(?!\w)", text, re.I) for a in have):
            return "use_regular", song                  # "the regular version" isn't a new one
    called = str(args.get("name") or "").strip()
    if name == "set_order" and called and re.search(rf"\b(use|play|do|put|on) (the )?{re.escape(called)}(?!\w)", text, re.I) and any(
            a["name"].lower() == called.lower() for a in chat.song_sections(root, args.get("song") or use.get("song") or "")["arrangements"]):
        return "use_arrangement", dict(song, arrangement=called)    # one the song has, asked for by name
    if name == "set_order" and re.search(r"\bintro\b", text, re.I) and not alt_intro.NOT.search(text) and (song or use.get("song")) and \
            alt_intro.unsaid(text, chat.song_sections(root, args.get("song") or use["song"]), picked):
        return "new_intro", song                                    # a whole order of its own, and they never said which section
    stop = re.search(r"\b(?:stop|pause|break)\b (?:\w+ )?(after|before)\b", text, re.I)
    if name == "play_from" and stop and (song or use.get("song")) and not picked:
        title = chat.song_sections(root, args.get("song") or use["song"])["title"]
        if not dynamics._said(dynamics._plain(text, title)) and not re.search(r"\btag", text, re.I):
            name, args = "between_songs", {stop.group(1).lower(): title, "play": "stop"}      # "stop after Hail so we can pray": no section was said
    gap = re.search(r"\b(?:gap|time|space|silence|pause)s? (?:right )?(after|before|between)\b", text, re.I)
    if name == "make_shorter" and gap:                  # "too much time after Hail, tighten it up": the gap, not the song
        here = args.get("song") or use.get("song")
        return "between_songs", dict({gap.group(1).lower(): chat.song_sections(root, here)["title"]} if here and gap.group(1).lower() != "between" else {}, time=str(args.get("length") or "shorter"))
    if name == "between_songs" and args.get("before") and not args.get("after") and args.get("play") == "stop":
        try:
            it = chat.song_sections(root, str(args["before"]))
        except ValueError:
            return name, args
        called = next((a["name"] for a in it["arrangements"] if re.search(rf"\b(use|play|do|put|on) (the )?{re.escape(a['name'])}(?!\w)", text, re.I)), "")
        if called:                                      # "use Short for Hail and stop before it": both, as one change
            return "use_arrangement", {"song": it["song"], "arrangement": called, "stop_before": True}
    if name == "skip_item" and not args.get("put_back"):
        try:
            whole = chat.song_sections(root, str(args.get("what") or use.get("song") or ""))
        except ValueError:                              # an item that isn't a song
            return name, args
        parts = [m.group(0).strip() for m in dynamics._said(dynamics._plain(text, whole["title"]))] + [p["name"] for p in picked]
        if parts:                                       # "do Hail with no bridge": part of it, not the song
            return "leave_out", {"song": whole["song"], "sections": parts}
    if name == "slow_down" and (song or use.get("song")) and not picked and not dynamics._said(dynamics._plain(text, chat.song_sections(root, args.get("song") or use["song"])["title"])):
        by = str(args.get("by") or "")                  # "slow it down by 4": the whole song, and no section was said
        return "change_song", dict(song, tempo=by if re.search(r"\b(to|at)\b|slower|faster", by) else f"{by} {'faster' if args.get('faster') is True else 'slower'}".strip())
    if name == "play_from":
        args = {k: v for k, v in args.items() if k != "tag" or re.search(r"\btag", text, re.I)}
        start = str(args.get("start") or "")
        if start and not args.get("tag") and _REST.search(text) and _kind(start) != "Intro":
            return "new_intro", dict(song, made_from=start)         # "walk in on the vamp, then everything else like normal"
        if start and not args.get("tag") and _FINISH.search(text) and not _START.search(text) and (
                not args.get("end") or args["end"] == start or _kind(args["end"]) == "Ending"):
            args = dict({k: v for k, v in args.items() if k != "start"}, end=start)     # "finish on chorus 2"
    if name == "add_section" and args.get("after") and not args.get("before"):
        next_to = re.escape(re.split(r"\s", str(args["after"]).strip())[0])
        if re.search(rf"\b(in)?to (the )?{next_to}", text, re.I) and not re.search(rf"\b(after|following|out of|between) (the )?{next_to}", text, re.I):
            args = dict({k: v for k, v in args.items() if k != "after"}, before=args["after"])      # "leading into the bridge"
    return name, args


def doubt(root: Path, use: dict, name: str, args: dict, text: str) -> str:
    """What to tell the model, once, when what it left out doesn't fit what was said. "" when it does."""
    if name == "play_from" and re.search(r"\b(again|twice|two times|2 times|2x|x ?2|repeat|double)\b", text, re.I):
        return ("play_from plays each section once, and they want one more than once. Call set_order with every section to play, in order, and the one that repeats listed twice. "
                "Call play_from again only if nothing repeats.")
    if name not in ("leave_out", "set_order") or not args.get("sections") or args.get("jump_from"):
        return ""
    song = str(args.get("song") or use.get("song") or "")
    have = chat.song_sections(root, song)["sections"]
    names = [_listed(x, have) for x in (args["sections"] if isinstance(args["sections"], list) else [args["sections"]])]
    if name == "leave_out":
        return chat.missed(root, use, text, part=names, song=song)
    seq = chat._playing(root, use, chat.song_sections(root, song)["song"])[0]
    if any(isinstance(x, dict) and x.get("lyrics") is not None for x in seq) and not re.search(r"\b(whole|order|original|start over|new arrangement)\b", text, re.I):
        return ("What it plays now has sections on another one's tracks, and a list of sections would lose that. To change part of it, call leave_out, repeat_section, "
                "new_intro or add_section. Call set_order again only if they want a whole new order.")
    hits = [chat._find(x, have)[0] for x in names]
    return chat.over(root, use, text, song=song, sections=[h[0] + 1 for h in hits if h])


def _listed(v, have: List[dict]) -> str:
    """A section's name from how a model gives it: "3", or "1 Intro" as they're listed to it."""
    v = str(v).strip()
    if v.isdigit() and 0 < int(v) <= len(have):
        return have[int(v) - 1]["name"]
    m = re.fullmatch(r"(\d+) (.+)", v)
    return m.group(2) if m and 0 < int(m.group(1)) <= len(have) and have[int(m.group(1)) - 1]["name"] == m.group(2) else v


def _source_of(name: str, rows: List[dict], have: List[dict], now) -> str:
    """The number of the song's section that a block by this name plays."""
    hits = chat._find(now(name), rows)[0]
    return str(rows[hits[0]]["at"] + 1) if hits else name


def run(root: Path, use: dict, name: str, args: dict, text: str, picked: List[dict]):
    """(what to say, the question that's then open) for a command with its blanks. ValueError tells the model what's wrong."""
    args = {k: v for k, v in args.items() if k in BY[name]["parameters"]["properties"] and v not in (None, "", [], False)}
    if name == "not_sure":
        ask = [str(x) for x in args.get("choices") or []][:4]
        return {"text": str(args.get("question") or "What should change?"), "ask": [{"label": x, "why": "", "send": [{"text": x}]} for x in ask]}, None
    for k in BY[name]["parameters"]["required"]:
        if not args.get(k):
            raise ValueError(f"{name} needs {k}.")
    if name in in_service.DOES:
        for k in ("sections", "section"):               # "4 Chorus 2", as they're listed to it
            if args.get(k) and (args.get("song") or use.get("song")):
                have = chat.song_sections(root, args.get("song") or use["song"])["sections"]
                args[k] = [_listed(x, have) for x in args[k]] if isinstance(args[k], list) else _listed(args[k], have)
        return in_service.run(root, use, name, args, text)
    song = chat.song_sections(root, args.get("song") or use.get("song") or "")
    use = dict(use, song=song["song"])
    if name == "use_regular":
        return usual.go(root, {"use": use, "text": text}, text, False)
    have, title = song["sections"], song["title"]
    for k in ("made_from", "music", "dynamics", "after", "before", "like", "into", "jump_from", "jump_to", "section", "start", "end", "out_of"):
        if args.get(k):
            args[k] = _listed(args[k], have)
    if isinstance(args.get("sections"), str):
        args["sections"] = re.split(r"\s*,\s*", args["sections"])
    if args.get("sections"):
        args["sections"] = [_listed(x, have) for x in args["sections"]]
    args = grounded(args, text, [p["name"] for p in picked], title, name)
    if args.get("stop_before") and not re.search(r"\b(stop|pause|wait|break|hold|talk|pray|speak|read|announce)", text, re.I):
        del args["stop_before"]                         # small models add one nobody asked for
    extra = {k: args[k] for k in ("name", "only_save", "stop_before") if k in args}
    rows = lambda: chat._order(actions._read(actions._song_folder(root, song["song"])), chat._playing(root, use, song["song"])[0], have)

    def now(name_: str) -> str:
        """What the song plays now calls a section they picked from the list: it's that section, whatever its name there."""
        p = next((p for p in picked if p["name"].lower() == name_.lower()), None)
        hit = [r["name"] for r in rows() if p and (r["at"] if r.get("own") is None else r["own"]) == p["section"] - 1] if p else []
        at = p["nth"] if p and isinstance(p.get("nth"), int) and p["nth"] < len(hit) else 0
        return hit[at] if hit else name_

    def source(k: str) -> List[dict]:
        """The section in a blank, as if it was picked: the questions' code then takes it as it is and doesn't read its name."""
        i = next((i for i, x in enumerate(have) if x["name"].lower() == str(args.get(k) or "").lower()), None)
        return [] if i is None else [{"section": have[i]["section"], "name": have[i]["name"], "song": song["song"]}]

    def show(c: dict):
        return {"text": c["what"] + (" " + c["note"] if c.get("note") else ""), "change": dict(c, status="new")}, None

    def go(how, flow: dict, words: str, *more):
        """One of the chat's own questions-and-answers, from the command put into words it knows."""
        said, left = how(root, dict(flow, use=use, text=words), words, *more)
        if said is None:
            raise ValueError("Bridgework couldn't use those blanks. Check the section names.")
        return said, left

    def places(word: str, among: List[dict]) -> int:
        hits, sure = chat._find(word, among)
        if not hits:
            raise ValueError(f"There's no {word!r}. It has: {', '.join(x['name'] for x in among)}.")
        return hits[0]
    bars = lambda v: re.sub(r"^(?:the\s+)?", "", str(v)) + ("" if re.search(r"half|bar|all", str(v)) else " bars")
    if name == "new_intro":
        use["either"] = True
        return go(alt_intro.go, {}, "new intro" + (f" from {args['made_from']}" if args.get("made_from") else "") + (f", {args['dynamics']} dynamics" if args.get("dynamics") else ""), source("made_from"), False)
    if name == "add_section":
        where = f" after {args['after']}" if args.get("after") else f" before {args['before']}" if args.get("before") else ""
        much, of = args.get("bars"), args.get("made_from")
        words = f"add a {args.get('kind') or 'Section'}{where}" + (f" using {bars(much)} of {of}" if of and much else f" using {of}" if of else f" using {bars(much)}" if much else "")
        return go(add_section.go, {"about": "add"}, words, picked, False)
    if name == "make_instrumental":
        music, who = args.get("music"), " and ".join(args["sections"])
        keep = args.get("lyrics") == "on"
        if keep and (not music or str(music).lower() == "own"):
            said, left = go(instrumental.go, {"about": "instrumental"}, f"no vocals on {who}", [], False)
            return instrumental.go(root, left, "Keep the lyrics", [], True) if left and left.get("asked") == "lyrics" else (said, left)
        return go(instrumental.go, {"about": "instrumental"}, f"make {who} an instrumental" + (" with its own music" if str(music).lower() == "own" else f" using {music}" if music else ""), [], False)
    if name == "use_dynamics":
        return show(dynamics.asked_by_model(root, use, song["song"], args["like"], [now(x) for x in args["sections"]]))
    if name == "borrow_bars":
        what = f"the {bars(args['bars'])} of {args['made_from']}" if args.get("bars") else f"some bars of {args['made_from']}"
        to = args.get("into")
        edge = re.search(r"\b(end|last|start|beginning|top|first)\b", str(args.get("place") or ""), re.I)
        if edge and not re.search(r"\d|half", str(args["place"])):       # "the end": as many bars as are borrowed
            many = re.search(r"\d+|half", str(args.get("bars") or ""))
            args["place"] = ("last " if edge.group(1).lower() in ("end", "last") else "first ") + many.group() if many else ""
        return go(borrow.go, {"about": "borrow"}, f"borrow {what}" if not to else f"use {what} for " + (f"the {bars(args['place'])} of {to}" if args.get("place") else to), False)
    if name == "fade":
        return fades.fade(root, use, text, now(args["section"]), args.get("way", ""), args.get("length", ""), args.get("tracks"))
    if name == "crossfade":
        if not args.get("into") and not args.get("out_of"):
            raise ValueError("crossfade needs into or out_of.")
        return fades.crossfade(root, use, text, *(now(args[k]) if args.get(k) else "" for k in ("into", "out_of")), args.get("length", ""))
    if name == "leave_out":
        out = [now(x) for x in args.get("sections") or []]
        if args.get("jump_from") and args.get("jump_to"):
            plays, a = rows(), places(now(args["jump_from"]), rows())
            later = [i for i in chat._find(now(args["jump_to"]), plays)[0] if i > a]
            b = (later[0] if re.search(r"\d", args["jump_to"]) else min(later)) if later else None
            if b is None or b == a + 1:
                raise ValueError("Nothing plays between those two. Check the section names.")
            out = [r["name"] for r in plays[a + 1:b]]
        if not out:
            raise ValueError("leave_out needs sections, or jump_from and jump_to.")
        return show(chat.change_parts(root, use, text, part=out, song=song["song"], name=args.get("name", "")))
    if name == "repeat_section":
        alike = [r for r in rows() if _kind(r["name"]) == _kind(args["section"])]
        named = [m for m in dynamics._said(dynamics._plain(text, title)) if _kind(m.group(2)) == _kind(args["section"])]
        if len(alike) > 1 and named and not any(m.group(1) or m.group(3) for m in named) and not any(_kind(p["name"]) == _kind(args["section"]) for p in picked):
            what = named[0].group(2).lower()                # "the chorus one more time", and there are three
            return {"text": f"Which {what} should play again?", "ask": [
                {"label": r["name"], "why": "", "send": [{"text": "Play "}, {"section": r["at"] + 1, "name": r["name"], "song": song["song"]}, {"text": " one more time, right after itself"}]} for r in alike]}, None
        return show(chat.change_part(root, use, text, song=song["song"], part=now(args["section"]), play=[_source_of(args["section"], rows(), have, now)] * (max(2, min(8, int(args.get("times") or 2))) - 1), how="after"))
    if name == "play_from":
        if args.get("tag") and not args.get("end") or not args.get("start") and not args.get("end"):
            words = "use it as a tag" + (f" from {args['start']}" if args.get("start") else "") + (" and stop before it" if args.get("stop_before") else "")
            return go(versions.go, {"about": "tag"}, words + (f". call it {args['name']}" if args.get("name") else ""), source("start"), False)
        a = places(args["start"], have) if args.get("start") else 0
        b = places(args["end"], have) if args.get("end") else len(have) - 1
        if b < a:
            raise ValueError(f"{args['end']} comes before {args['start']}. Use set_order for that.")
        return show(chat.propose(root, dict(use, copy=True) if args.get("tag") else use, song["song"], sections=list(range(a + 1, b + 2)),
                                 **{"name": f"From {have[a]['name']}" if a else f"To {have[b]['name']}", **extra}))
    if name == "make_shorter":
        return go(versions.go, {"about": "shorter"}, "make it shorter" + (f": {args['length']}" if args.get("length") else ""), [], False)
    if name == "set_order":
        songs = {str(i[k]).lower() for i in (chat._items(root, use)[0] or {}).get("items", []) for k in ("title", "song") if i.get(k)}
        if songs and all(str(x).lower() in songs for x in args["sections"]):
            return {"text": chat.CANT["order"]}, None       # the service's songs, not a song's sections
        return show(chat.propose(root, use, song["song"], sections=[places(x, have) + 1 for x in args["sections"]], **{"name": "New order", **extra}))
    return show(chat.propose(root, use, song["song"], arrangement=args["arrangement"], **extra))
