"""What the Claude add-on (connect/claude) can ask for: reading a service or a song, the chat's commands (commands.py), and saving.

A command saves nothing. It answers with a change to show the person, or with a question for them when something it needs
wasn't said; `answer` carries on from a question, and `save_change` saves what was shown, after a yes. What's asked and shown
is kept by number until Bridgework quits, so a change starts from an earlier one only when that one's number is given: two
conversations with Claude can't get into each other.
"""
from __future__ import annotations

import re
import threading
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from . import actions, chat, commands, in_service

INSTRUCTIONS = (
    "Bridgework builds Ableton Live sets for church services. Work from what read_service and read_song say, never from "
    "what you know of a song: recordings differ. People talk in shorthand (\"ch2\" is the second chorus, a \"down\" chorus "
    "is a quiet one, a \"tag\" is a short piece of a song played after another).\n"
    "To change a song, pick the one command that fits and fill in only what the person said. Leave out what they didn't say, "
    "however obvious it seems: Bridgework then answers with a question. Ask the person that question, with its choices, and "
    "send what they say with answer. Never choose for them.\n"
    "When a command answers with a change, nothing is saved yet. Say in a sentence what it does, where it's saved and which "
    "service it's used in, and wait for a yes before save_change. To change something more in it, give its number as "
    "on_top_of in the next command.\n"
    "If something could mean two different sections or two different commands, ask. Say song sections by name, not by number. "
    "Unless they name another service, they mean the next one coming up. Always say which service you're using, by its name "
    "and day, before anything is saved in it, and when they name a different one (\"next week\", \"youth\", a date), read that one.\n"
    "Building the Live set and exporting rehearsal tracks are done in Bridgework, not from here: the service's Build Live set and "
    "Export buttons, or its own chat.")

KEEP = 60                       # questions and changes kept, over every conversation
_LOCK = threading.RLock()
_KEPT: Dict[int, dict] = {}     # number -> {"root", "used", "flow"} for a question, {"root", "used", "change"} for a change
_next = [int(time.time()) % 900000 + 100000]        # not from 1: a number from before a restart mustn't be another one now


def _keep(root: Path, **what) -> int:
    _next[0] += 1
    _KEPT[_next[0]] = dict(what, root=str(Path(root).resolve()))
    for old in list(_KEPT)[:-KEEP]:
        del _KEPT[old]
    return _next[0]


def _kept(root: Path, n: int, kind: str) -> dict:
    x = _KEPT.get(n)
    if not x or kind not in x or x["root"] != str(Path(root).resolve()):
        raise ValueError(f"There's no {'question' if kind == 'flow' else 'change'} {n} any more. Ask for it again with a command.")
    return x


_clock = lambda seconds: f"{round(seconds) // 60}:{round(seconds) % 60:02d}"


def _told(root: Path, used: dict, said: dict, left: Optional[dict]) -> dict:
    """What a command or an answer came to, for Claude: a change, a question, or why neither."""
    c = said.get("change")
    if c and c.get("either"):
        said, left = chat.either(c, used)
        c = None
    if c and c.get("kind") == "service":
        return {"change": _keep(root, used=used, change=c), "what": said["text"], "service": c["called"], "changes": [{"of": x["of"], "what": x["label"], "was": x["was"], "would_be": x["now"]} for x in c["rows"]],
                "where_its_saved": c["saving"], "saved": False, "next": "Show this to the person. Call save_change only after they say yes."}
    if c:
        out = {"change": _keep(root, used=used, change=c), "what": said["text"], "song": c["title"], "arrangement": c["name"],
               "where_its_saved": c.get("saving") or "That arrangement is already saved with the song.",
               "service": c["called"] if c["used"] else "Not used in a service: only saved with the song.",
               "plays": [x[0] for x in c["then"]], "length": _clock(c["seconds"]), "played_before": {"arrangement": c["now_name"], "sections": [x[0] for x in c["now"]], "length": _clock(c["was_seconds"])}}
        if c.get("follows"):
            out["follows"] = c["follows"]
        return dict(out, saved=False, next="Show this to the person. Call save_change only after they say yes.")
    if left is None:
        return {"said": chat.spelled(said), "saved": False}
    out = {"question": _keep(root, used=used, flow=left), "ask": said["text"]}
    if said.get("ask"):
        out["choices"] = [x["label"] + (f" ({x['why']})" if x.get("why") else "") for x in said["ask"]]
        _KEPT[out["question"]]["choices"] = said["ask"]
    if said.get("cut"):
        out["sections"] = [f"#{r['n']} {r['name']} ({_clock(r['seconds'])})" for r in said["cut"]["rows"]]
    return dict(out, saved=False, next="Ask the person this, with the choices. Then call answer with what they say" + (
        ", giving the # of every section that goes." if said.get("cut") else "."))


def command(root: Path, name: str, said: str, song: str = "", service: str = "", item: str = "", on_top_of: Optional[int] = None, **blanks) -> dict:
    """One of the chat's commands, with the blanks Claude filled in. Saves nothing."""
    with _LOCK:
        folder = actions._song_folder(root, song).name if song else ""
        use = {"song": folder, "item": item, "text": said, "waiting": None, "talked": [], "before": [], "now": [], "picked": [],
               "service": service or chat._named_service(root, said, {})}
        if service:
            use["service"] = actions._service(root, service)["folder"]
        if on_top_of:
            c = _kept(root, on_top_of, "change")["change"]
            if c["song"] != folder and not (c.get("kind") == "service" and name in in_service.DOES):
                raise ValueError(f"Change {on_top_of} is for {c['title']}, not this song.")
            if c["status"] == "new":
                use["in_service" if c.get("kind") == "service" else "waiting"] = c
            elif c["status"] == "applied" and not c["existing"]:
                use["talked"] = [[c["song"], c["name"]]]
        got, left = commands.run(root, use, name, dict(blanks, song=folder) if folder else blanks, said, [])
        return _told(root, use, got, left)


def _choice(x: dict, words: str) -> Tuple[str, List[dict]]:
    """(what an answer says, the sections in it): the same as pressing the button, when it's one of the choices."""
    bare = lambda s: re.sub(r"[\s.!“”\"']+", " ", s).strip().lower()
    hit = next((b for b in x.get("choices", []) if bare(words) in (bare(b["label"]), bare(f"{b['label']} ({b.get('why')})"))), None)
    if not hit:
        return words, []
    return "".join(p.get("text") or p.get("name") or "" for p in hit["send"]).strip(), [p for p in hit["send"] if p.get("section")]


def answer(root: Path, question: int, answer: str) -> dict:
    with _LOCK:
        x = _kept(root, question, "flow")
        text, picked = _choice(x, answer)
        flow = dict(x["flow"], use=dict(x["flow"].get("use") or x["used"]))
        said, left = chat.follow(root, flow, text, picked, True)
        if said is None:
            raise ValueError("That doesn't answer it. Ask the person again, or call the command again with what they said filled in.")
        return _told(root, flow["use"], said, left)


def save_change(root: Path, change: int) -> dict:
    with _LOCK:
        c = _kept(root, change, "change")["change"]
        if c["status"] != "new":
            raise ValueError("That change was saved already." if c["status"] == "applied" else "That change was undone. Ask for it again with a command.")
        c["log"] = chat.save(root, c)
        c["status"] = "applied"
        if c.get("kind") == "service":
            return {"done": f"{c['title']} is changed in {c['called']}: {c['short']}.", "see_it": "The service, in Bridgework. The Live set isn't rebuilt until someone builds it there.", "undo": "undo takes it back."}
        return {"done": (f"{c['title']} plays {c['name']!r} in {c['called']}." if c["used"] else f"{c['name']!r} is saved with {c['title']}."),
                "plays": [x[0] for x in c["then"]], "see_it": "Song editor > Arrangements, where it can be played.", "undo": "undo takes it back."}


def undo(root: Path) -> dict:
    """The last change, all of it: one that saved an arrangement and used it is both."""
    with _LOCK:
        have = actions._log()
        mine = next((x["change"] for x in reversed(list(_KEPT.values())) if (x.get("change") or {}).get("status") == "applied" and x["change"].get("log")
                     and have[-len(x["change"]["log"]):] == x["change"]["log"] and x["root"] == str(Path(root).resolve())), None)
        if not mine:
            return actions.undo(root)
        for _ in range(len(mine["log"])):
            out = actions.undo(root)
            mine["log"] = mine["log"][:-1]
        mine["status"] = "undone"
        if mine.get("kind"):
            return out
        return dict(out, done=f"{mine['title']} is as it was before: {mine['name']!r} {'is back to what it was' if mine.get('update') else 'isn’t used or saved any more' if not mine['existing'] else 'isn’t used any more'}.")


def read_song(root: Path, song: str) -> dict:
    """With each section's name as the commands take it: "Chorus 2" where the song only has "Chorus" three times."""
    return chat.song_sections(root, song)


# ---- the list Claude sees

def _for_claude(c: dict) -> dict:
    """A command as one of the add-on's actions: the chat's own, with the song and the person's words always given."""
    p, whole = c["parameters"], c["name"] in commands.WHOLE
    return actions._tool(c["name"], c["title"], c["description"] + " Saves nothing: answers with the change to show, or a question to ask.", True, (*(() if whole else ("song",)), "said", *p["required"]),
                         **({} if whole else {"song": actions._SONG}), said={"type": "string", "description": "What the person asked for, in their own words"},
                         **{k: v for k, v in p["properties"].items() if k != "song"},
                         service={"type": "string", "description": "The service's folder, from read_service. Leave out for the next one coming up"},
                         item={"type": "string", "description": "The song's item in that service, only when the service has the song twice"},
                         on_top_of={"type": "integer", "description": "The number of a change from this conversation that this one adds to"})


_NUMBER = lambda about: {"type": "integer", "description": about}
ACTIONS: Dict[str, dict] = {x["tool"]["name"]: x for x in (
    actions.ACTIONS["read_service"], dict(actions.ACTIONS["read_song"], run=read_song),
    *(dict(_for_claude(c), command=True) for c in commands.COMMANDS if c["name"] not in ("not_sure", *commands.IN_PAGE)),           # Claude asks that itself; the page makes files
    actions._tool(answer, "Answer Bridgework's question", "Carries on from a command that answered with a question, with what the person said. Saves nothing.", True,
                  ("question", "answer"), question=_NUMBER("The question's number"), answer={"type": "string", "description": "The choice they picked, or what they said"}),
    actions._tool(save_change, "Save a change", "Saves a change that a command answered with, and uses it in the service it says. Only after the person said yes to it.", False,
                  ("change",), change=_NUMBER("The change's number")),
    actions._tool(undo, "Undo the last change", "Takes back the last change that was saved. Call it again for the one before.", False),
)}


def listing() -> dict:
    """What the add-on tells Claude: the instructions and the actions."""
    return {"instructions": INSTRUCTIONS, "tools": [x["tool"] for x in ACTIONS.values()]}


_TYPES = {"string": str, "boolean": bool, "array": list, "integer": int}


def run(root: Path, name: str, values: dict) -> dict:
    """Do one action. ValueError says in plain words why it can't be done."""
    if name not in ACTIONS:
        raise ValueError(f"This Bridgework has no action {name!r}. It may need an update.")
    schema = ACTIONS[name]["tool"]["inputSchema"]
    if not isinstance(values, dict):
        raise ValueError("Give the action's values by name.")
    for k in schema["required"]:
        if values.get(k) in (None, "", []):
            raise ValueError(f"{name} needs {k}.")
    for k, v in values.items():
        if k not in schema["properties"]:
            raise ValueError(f"{name} doesn't take {k!r}.")
        kind = schema["properties"][k]["type"]
        if v is not None and (not isinstance(v, _TYPES[kind]) or kind == "integer" and isinstance(v, bool) or kind == "array" and not all(isinstance(x, str) for x in v)):
            raise ValueError(f"{k} should be {'a list of names' if kind == 'array' else 'a whole number' if kind == 'integer' else 'a ' + kind}.")
        if v not in (None, "") and schema["properties"][k].get("enum") and v not in schema["properties"][k]["enum"]:
            raise ValueError(f"{k} should be one of: {', '.join(schema['properties'][k]['enum'])}.")
    given = {k: v for k, v in values.items() if v is not None}
    try:
        return command(Path(root), name, **given) if ACTIONS[name].get("command") else ACTIONS[name]["run"](Path(root), **given)
    except ValueError as e:
        raise ValueError(str(e).replace(" Tell them so.", "")) from e
