"""The commands a person can give in words, each with its blanks. One list for the chat's model and, later, the add-on.

A trial, not switched on: tests/local_model/run.py compares it with the phrase matching in chat.py (add `commands`). The
model picks a command and fills in only what was said. Bridgework takes out a blank the message has nothing for, and asks for
what's still missing with the questions it already has (alt_intro, add_section, instrumental, borrow, versions).
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import List, Optional

from . import actions, add_section, alt_intro, borrow, chat, dynamics, instrumental, versions

_s = lambda about: {"type": "string", "description": about}
_list = lambda about: {"type": "array", "items": {"type": "string"}, "description": about}
SONG = _s("Only when it isn't the song Bridgework looked up: its title")
NAME = _s("What to call the arrangement, only if they give a name")
SAVE = {"type": "boolean", "description": "true only when they say not to put it in a service"}
STOP = {"type": "boolean", "description": "true only if they ask for a stop or pause before the song"}


def _command(name: str, title: str, about: str, needed=(), /, **blanks) -> dict:
    """`title` is the button or heading a person would see; `about` is what the model is told."""
    return {"name": name, "title": title, "description": about, "parameters": {"type": "object", "required": list(needed), "properties": {**blanks, "song": SONG}}}


COMMANDS: List[dict] = [
    _command("new_intro", "Give a song another intro", "Another way to start a song before its first verse: a big, new, alternate or full band intro, or opening on some other section. The rest of the song stays.",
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
    _command("leave_out", "Leave sections out", "Take sections out of what the song plays now, or jump from one section to a later one. Everything else stays.",
             sections=_list("Every section to take out, by its exact name"),
             jump_from=_s("Instead of sections, when they say to go straight from one section to another: the one before the jump"), jump_to=_s("The section it jumps to"), name=NAME),
    _command("repeat_section", "Repeat a section", "Play a section the song already plays one more time, right after itself.", ("section",), section=_s("The section to repeat, by its exact name"),
             times={"type": "integer", "description": "How many times it plays in all. 2 if they don't say"}),
    _command("play_from", "Play part of a song, or use it as a tag", "Play one stretch of the song: from a section on, or up to a section, with everything in between once. Also for using a song as a tag. If they repeat or skip something on the way, it's set_order.",
             start=_s("The section it starts at. Leave out if they didn't say"), end=_s("The last section to play. Leave out to play to the song's own ending"),
             tag={"type": "boolean", "description": "true when they call it a tag"}, name=NAME, only_save=SAVE, stop_before=STOP),
    _command("make_shorter", "Make a song shorter", "The song is too long or has to take less time, and they don't say which sections go.",
             length=_s("How long it should be, or how much shorter, in their words. Leave out if they didn't say")),
    _command("set_order", "Set the whole order", "Play a list of sections they spell out one by one, in that order.", ("sections",), sections=_list("Every section to play, in order. One that plays twice is listed twice"),
             name=NAME, only_save=SAVE, stop_before=STOP),
    _command("use_arrangement", "Use a saved arrangement", "Play an arrangement the song already has, by its name.", ("arrangement",), arrangement=_s("The saved arrangement's name"), stop_before=STOP),
    _command("not_sure", "Ask which one", "When what they want could be two or more different commands, or nothing says what should change: ask them. Bridgework already asks for blanks, so never use this for a missing blank.",
             ("question", "choices"), question=_s("One short question"), choices=_list("Two to four things they could mean, each a full request in a few words, such as: Add a big intro")),
]
BY = {c["name"]: c for c in COMMANDS}

SYSTEM = """You are the chat inside Bridgework, which builds Ableton Live sets for church services. Today is {today}.
You turn what the person says into one command. Bridgework does the work, asks them for any blank you leave empty, and shows them the change before it's saved.
Under a message, Bridgework adds what it looked up: the service, the song, and the sections their words mean. Trust it. Never go by what you know of a song: recordings differ.
- Pick the command that fits what they want to hear, whatever words they use, and call it once. Don't ask first and don't describe it.
- Fill in only what they said. Leave a blank out when they didn't say it, and never guess it: Bridgework asks them.
- Give sections by the exact names Bridgework looked up, such as Chorus 2, never by number.
- A "down" section is a quiet one. A "tag" is part of a song played after another.
- After a change, what they ask next is about that same song, unless they name another.
- If two commands fit equally well, or you can't tell what should change, call not_sure.
For tracks that should be off, quieter or louder in the whole song, call propose_mix. For anything about when a song was played before, its key then, or who led it, call last_played.
If they ask a question about the service or the song, answer it in a sentence, with no command. For anything else, such as keys, tempo, exports, lyrics, or moving, adding or deleting songs, call cant_do."""


class Done(Exception):
    """A command was worked out: what to say."""
    def __init__(self, said: dict):
        self.said = said


def tools() -> List[dict]:
    return [{k: c[k] for k in ("name", "description", "parameters")} for c in COMMANDS] + [chat.MIX, chat.LAST, chat.CANT_DO]


_kind = lambda name: chat._kind(re.split(r"[\s\d]", str(name).strip())[0]) if str(name).strip() else None
_COUNTS = re.compile(r"\d|\b(?:bars?|measures?|half|all|whole|entire|full|one|two|three|four|five|six|seven|eight)\b", re.I)


def grounded(args: dict, text: str, picked: List[str], title: str, command: str) -> dict:
    """The blanks without the ones nothing in the message is about: a small model fills them in to be helpful, and then
    Bridgework wouldn't ask. Only the blanks it can ask for."""
    plain = dynamics._plain(text, title)
    said = [_kind(m.group(2)) for m in dynamics._said(plain)] + [_kind(p) for p in picked]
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
    if out.get("bars") and not _COUNTS.search(plain):
        del out["bars"]
    return out


class Trial(chat.Chat):
    """The chat with the commands in place of the phrase matching. The questions, cards and saving are chat.py's own."""

    def _answer(self, job, past, text, context, picked):
        self.asking = {"text": text, "picked": picked, "job": job}
        try:
            return super()._answer(job, past, text, context, picked)
        except Done as d:
            return d.said

    def _look(self, name, args, step):
        if name not in BY:
            return super()._look(name, args, step)
        step("Putting the change together")
        said, left = fill(self.root, dict(self.used), name, args, self.asking["text"], self.asking["picked"])
        with self.lock:
            self.flow = left
        if left or (said.get("change") or {}).get("either"):
            self.used = (left or {}).get("use") or dict(self.used, either=name == "new_intro")
        raise Done(said)


def fill(root: Path, use: dict, name: str, args: dict, text: str, picked: List[dict]):
    """(what to say, the question that's then open) for a command with its blanks. ValueError tells the model what's wrong."""
    args = {k: v for k, v in args.items() if k in BY[name]["parameters"]["properties"] and v not in (None, "", [], False)}
    if name == "not_sure":
        ask = [str(x) for x in args.get("choices") or []][:4]
        return {"text": str(args.get("question") or "What should change?"), "ask": [{"label": x, "why": "", "send": [{"text": x}]} for x in ask]}, None
    for k in BY[name]["parameters"]["required"]:
        if not args.get(k):
            raise ValueError(f"{name} needs {k}.")
    song = chat.song_sections(root, args.get("song") or use.get("song") or "")
    use = dict(use, song=song["song"])
    have, title = song["sections"], song["title"]
    def by_number(v) -> str:                            # "3", or "1 Intro" as the sections are listed to it
        v = str(v).strip()
        if v.isdigit() and 0 < int(v) <= len(have):
            return have[int(v) - 1]["name"]
        m = re.fullmatch(r"(\d+) (.+)", v)
        return m.group(2) if m and 0 < int(m.group(1)) <= len(have) and have[int(m.group(1)) - 1]["name"] == m.group(2) else v
    for k in ("made_from", "music", "dynamics", "after", "before", "like", "into", "jump_from", "jump_to", "section", "start", "end"):
        if args.get(k):
            args[k] = by_number(args[k])
    if isinstance(args.get("sections"), str):
        args["sections"] = re.split(r"\s*,\s*", args["sections"])
    if args.get("sections"):
        args["sections"] = [by_number(x) for x in args["sections"]]
    args = grounded(args, text, [p["name"] for p in picked], title, name)
    extra = {k: args[k] for k in ("name", "only_save", "stop_before") if k in args}
    rows = lambda: chat._order(actions._read(actions._song_folder(root, song["song"])), chat._playing(root, use, song["song"])[0], have)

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
        return go(alt_intro.go, {}, "new intro" + (f" from {args['made_from']}" if args.get("made_from") else "") + (f", {args['dynamics']} dynamics" if args.get("dynamics") else ""), [], False)
    if name == "add_section":
        where = f" after {args['after']}" if args.get("after") else f" before {args['before']}" if args.get("before") else ""
        much, of = args.get("bars"), args.get("made_from")
        words = f"add a {args.get('kind') or 'Section'}{where}" + (f" using {bars(much)} of {of}" if of and much else f" using {of}" if of else f" using {bars(much)}" if much else "")
        return go(add_section.go, {"about": "add"}, words, [], False)
    if name == "make_instrumental":
        music, who = args.get("music"), " and ".join(args["sections"])
        keep = args.get("lyrics") == "on"
        if keep and (not music or str(music).lower() == "own"):
            said, left = go(instrumental.go, {"about": "instrumental"}, f"no vocals on {who}", [], False)
            return instrumental.go(root, left, "Keep the lyrics", [], True) if left and left.get("asked") == "lyrics" else (said, left)
        return go(instrumental.go, {"about": "instrumental"}, f"make {who} an instrumental" + (" with its own music" if str(music).lower() == "own" else f" using {music}" if music else ""), [], False)
    if name == "use_dynamics":
        return show(dynamics.asked_by_model(root, use, song["song"], args["like"], args["sections"]))
    if name == "borrow_bars":
        what = f"the {bars(args['bars'])} of {args['made_from']}" if args.get("bars") else f"some bars of {args['made_from']}"
        to = args.get("into")
        return go(borrow.go, {"about": "borrow"}, f"borrow {what}" if not to else f"use {what} for " + (f"the {bars(args['place'])} of {to}" if args.get("place") else to), False)
    if name == "leave_out":
        out = args.get("sections") or []
        if args.get("jump_from") and args.get("jump_to"):
            now = rows()
            a = places(args["jump_from"], now)
            b = next((i for i in chat._find(args["jump_to"], now)[0] if i > a), None) if chat._find(args["jump_to"], now)[0] else None
            b = min([i for i in chat._find(args["jump_to"], now)[0] if i > a], default=None) if b is not None and not re.search(r"\d", args["jump_to"]) else b
            if b is None or b == a + 1:
                raise ValueError("Nothing plays between those two. Check the section names.")
            out = [r["name"] for r in now[a + 1:b]]
        if not out:
            raise ValueError("leave_out needs sections, or jump_from and jump_to.")
        return show(chat.change_parts(root, use, text, part=out, song=song["song"], name=args.get("name", "")))
    if name == "repeat_section":
        return show(chat.change_part(root, use, text, song=song["song"], part=args["section"], play=[args["section"]] * (max(2, min(8, int(args.get("times") or 2))) - 1), how="after"))
    if name == "play_from":
        if args.get("tag") and not args.get("end") or not args.get("start") and not args.get("end"):
            words = "use it as a tag" + (f" from {args['start']}" if args.get("start") else "") + (" and stop before it" if args.get("stop_before") else "")
            return go(versions.go, {"about": "tag"}, words + (f". call it {args['name']}" if args.get("name") else ""), [], False)
        a = places(args["start"], have) if args.get("start") else 0
        b = places(args["end"], have) if args.get("end") else len(have) - 1
        if b < a:
            raise ValueError(f"{args['end']} comes before {args['start']}. Use set_order for that.")
        return show(chat.propose(root, dict(use, copy=True) if args.get("tag") else use, song["song"], sections=list(range(a + 1, b + 2)),
                                 **{"name": f"From {have[a]['name']}" if a else f"To {have[b]['name']}", **extra}))
    if name == "make_shorter":
        return go(versions.go, {"about": "shorter"}, "make it shorter" + (f": {args['length']}" if args.get("length") else ""), [], False)
    if name == "set_order":
        return show(chat.propose(root, use, song["song"], sections=[places(x, have) + 1 for x in args["sections"]], **{"name": "New order", **extra}))
    return show(chat.propose(root, use, song["song"], arrangement=args["arrangement"], **extra))
