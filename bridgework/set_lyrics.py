"""Lyrics in Bridgework and a finished set that holds them too: fill in the blanks, and ask about the rest.

A song that already has lyrics is compared, part by part, with the lyrics its finished set plays
(`existing_lyrics.find_with_left`). Two rules:

- Fill in blanks, never overwrite. Where both have the same words and the ones here have no timing (or
  lines never tapped), the timing comes from the set. A part somebody finished is left alone, whatever
  the set says.
- Where Bridgework would have to guess, it asks. A part with other words in the set, or with none here;
  the same words cut into slides that the set's timing doesn't fit; taps that aren't where the set's are.

What the set plays, the open questions, the answers and what was filled in (and where it came from) are in
<song>/Bridgework/set-lyrics.json, so the questions can be shown and answered without reading the sets again.
"""
from __future__ import annotations

import copy
import hashlib
import io
import json
import re
import wave
from dataclasses import asdict
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from . import shared
from . import song_import as si
from .lyric_text import ALT_SEP, DEFAULT, ES, Block, LyricText, layout_aligned, load, save

FILE = "set-lyrics.json"
MINE, SET = "mine", "set"
NEAR = 0.5                 # beats: a tap this close to the set's cue is the same one

Offsets = List[Optional[float]]


def path(folder: Path) -> Path:
    return Path(folder) / si.OUTPUT_FOLDER / FILE


def read(folder: Path) -> dict:
    try:
        d = json.loads(path(folder).read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


# --- comparing -------------------------------------------------------------------------------

def _words(slide: str) -> List[str]:
    return re.findall(r"\w+", re.sub(r"['\u2018\u2019]", "", slide.lower()))


def _said(b: Optional[Block]) -> tuple:
    """A lyric section's words in order, however its slides are cut."""
    return tuple(w for t in b.slides.get(DEFAULT, []) for w in _words(t)) if b else ()


def _mark(words: tuple) -> str:
    return hashlib.sha1(" ".join(words).encode("utf-8")).hexdigest()[:12]


def _named(text: LyricText) -> Dict[str, Block]:
    return {b.name: b for b in text.blocks}


def _full(b: Block, offs: Offsets) -> bool:
    """Every slide with words has a time."""
    return all(x is not None for x, t in zip(offs, b.slides[DEFAULT]) if t.strip())


def _taps(text: LyricText, b: Block, i: Optional[str] = None) -> Offsets:
    """The times a lyric section has at song section `i` (its own there, else the ones it's reused with)."""
    n = len(b.slides.get(DEFAULT, []))
    for o in ((text.timing.get("slides") or {}).get(i) if i is not None else None,
              ((text.timing.get("blocks") or {}).get(b.name) or {}).get("offsets")):
        if isinstance(o, list) and len(o) == n:
            return list(o)
    return [None] * n


def _onto(mine: Block, theirs: Block, offs: Offsets) -> Offsets:
    """The set's times on the slides here: a slide that starts on the word one of the set's starts on."""
    at, k = {}, 0
    for t, x in zip(theirs.slides[DEFAULT], offs):
        if _words(t):
            at[k] = x
        k += len(_words(t))
    out, k = [], 0
    for t in mine.slides[DEFAULT]:
        out.append(at.get(k) if _words(t) else None)
        k += len(_words(t))
    return out


def _can_recut(text: LyricText, b: Block, slides: List[str]) -> bool:
    """Whether a section's slides can be cut as the set's without losing work that hangs on them: alternates,
    Spanish, or a made layout whose slides wouldn't start where the new ones do."""
    if text.alternates.get(b.name) or b.slides.get(ES):
        return False
    if any((x or {}).get("es") for x in ((text.spanish or {}).get("slides") or {}).get(b.name) or []):
        return False
    new = Block(b.name, [], {**b.slides, DEFAULT: list(slides)})
    return all(layout_aligned(new, v) for v in b.slides if v != DEFAULT)


# --- looking ---------------------------------------------------------------------------------

def _runs_on(theirs: LyricText, secs, i: int) -> bool:
    """Section `i` only carries on the words the set started in the section before it."""
    name = theirs.mapping.get(str(i))
    if not name or i < 1 or theirs.mapping.get(str(i - 1)) != name:
        return False
    tapped = [x for x in _taps(theirs, _named(theirs)[name], str(i - 1)) if x is not None]
    return bool(tapped) and max(tapped) >= secs[i - 1][2] - secs[i - 1][1] - 1e-6


def _fill(mine: LyricText, theirs: LyricText, was: LyricText, anywhere=(), recut=()) -> Tuple[List[dict], List[str], List[str]]:
    """Put the set's times where `mine` has none. Returns (what was filled, lyric sections whose slides the set's
    times don't fit, lyric sections with taps the set doesn't agree with). `anywhere`: lyric sections that may take
    times from the same words elsewhere in the set (their questions are answered); `recut`: ones that keep their own
    slides and take the times that do fit."""
    filled, uncut, off = [], [], []
    theirs_named = _named(theirs)
    timing = mine.timing
    for b in mine.blocks:
        said, taps = _said(b), _taps(was, b)
        if not said or _full(b, taps):
            continue
        same = [i for i, n in mine.mapping.items() if n == b.name and theirs.mapping.get(i)
                and _said(theirs_named[theirs.mapping[i]]) == said]
        name = theirs.mapping[same[0]] if same else next(
            (t.name for t in theirs.blocks if _said(t) == said), None) if b.name in anywhere else None
        if name is None:
            continue
        t = theirs_named[name]
        cues = _onto(b, t, _taps(theirs, t))
        if all(x is None for x in cues):
            continue
        if any(x is not None and y is not None and abs(x - y) > NEAR for x, y in zip(taps, cues)):
            off.append(b.name)
            continue
        if not _full(b, cues) and _full(t, _taps(theirs, t)) and all(x is None for x in taps) and b.name not in recut:
            if _can_recut(mine, b, t.slides[DEFAULT]):
                uncut.append(b.name)
                continue
        now = [y if x is None else x for x, y in zip(taps, cues)]
        order = [x for x in now if x is not None]
        if now == taps or order != sorted(order):
            continue
        timing.setdefault("blocks", {})[b.name] = {
            "offsets": now, "section": str(((theirs.timing.get("blocks") or {}).get(name) or {}).get("section", ""))}
        for i in same:                       # a time through the set plays differently
            o = (theirs.timing.get("slides") or {}).get(i)
            if o and i not in (timing.get("slides") or {}):
                o = _onto(b, t, o)
                if None not in o:
                    timing.setdefault("slides", {})[i] = o
        filled.append({"block": b.name, "slides": sum(x is None and y is not None for x, y in zip(taps, now))})
    for i, more in (theirs.timing.get("again") or {}).items():
        # sung again inside one section: added where the words and their timing here are the set's, unless there's
        # an answer here already (one of its own, or [] where someone took it off)
        b, t = _named(mine).get(mine.mapping.get(i) or ""), theirs_named.get(theirs.mapping.get(i) or "")
        if not b or not t or i in (timing.get("again") or {}) or not _said(b) or _said(b) != _said(t):
            continue
        taps, cues = _taps(mine, b, i), _onto(b, t, _taps(theirs, t, i))
        if not _full(b, taps) or any(x is not None and y is not None and abs(x - y) > NEAR for x, y in zip(taps, cues)):
            continue
        if any("slides" in x for x in more) and [_words(s) for s in b.slides[DEFAULT]] != [_words(s) for s in t.slides[DEFAULT]]:
            continue                                         # some of its slides, and they're cut another way here
        timing.setdefault("again", {})[i] = copy.deepcopy(more)
        filled.append({"block": b.name, "slides": len(more) * len(b.slides[DEFAULT]), "again": i})
    return filled, uncut, off


def look(song: si.Song, mine: LyricText, theirs: LyricText, pro: str) -> dict:
    """Compare a song's lyrics with its finished set's: fill in what's missing (saved to the song), and keep what
    has to be asked. Answers given before stay answered while the set still says the same."""
    folder = Path(song.folder)
    old, secs = read(folder), si.source_sections(song)
    answers = old.get("answers") if isinstance(old.get("answers"), dict) else {}
    was = copy.deepcopy(mine)
    here, there = _named(mine), _named(theirs)
    asks: Dict[str, str] = {}
    for i, name in theirs.mapping.items():
        if not name:
            continue
        said, b = _said(there[name]), here.get(mine.mapping.get(i) or "")
        if not said or _said(b) == said or f"{i}|{_mark(said)}" in answers:
            continue
        if b is None and _runs_on(theirs, secs, int(i)) and _said(here.get(mine.mapping.get(str(int(i) - 1)) or "")) == said:
            continue                                         # the words before it run on into this one
        open_before = (old.get("asks") or {}).get(i)
        if b is not None and _full(b, _taps(mine, b, i)) and open_before != b.name:
            continue                                         # finished here: left alone
        asks[i] = b.name if b else ""
    kept = [b.name for b in mine.blocks if answers.get("slides") == MINE]
    filled, uncut, off = _fill(mine, theirs, was, recut=kept)
    off = [n for n in off if f"times|{_mark(_said(here[n]))}" not in answers]
    if filled:
        save(song, mine)
    before = [f for f in old.get("filled") or [] if f.get("block") not in {x["block"] for x in filled}]
    state = {"source": theirs.source, "pro": pro, "sections": [list(s) for s in secs],
             "mapping": theirs.mapping, "blocks": [asdict(b) for b in theirs.blocks], "timing": theirs.timing,
             "seen": _section_names(folder), "asks": asks, "slides": uncut, "times": off, "answers": answers,
             "filled": before + [dict(f, source=theirs.source) for f in filled]}
    _write(folder, state)
    return state


def onto(src: si.Song, song: si.Song, text: LyricText) -> LyricText:
    """A copy's lyrics on another copy's sections: part by part in order, by name (its second Chorus is the song's
    second), with their timing, which is counted from each part's own downbeat. Parts the copy doesn't have stay empty."""
    from .setaudio import _match
    body = lambda s: [(i, n) for i, (n, _, _) in enumerate(si.source_sections(s)) if not si.is_count_in(n)]
    a, b = body(src), body(song)
    to: Dict[str, str] = {}
    for (i, _), k in zip(a, _match([n for _, n in a], [n for _, n in b])):
        if k is not None and str(b[k][0]) not in to.values():
            to[str(i)] = str(b[k][0])
    t = copy.deepcopy(text)
    t.mapping = {str(i): None for i, _ in b}
    t.mapping.update({to[i]: n for i, n in text.mapping.items() if i in to})
    for part in ("slides", "blank", "extend", "alt_at", "again"):
        if isinstance(t.timing.get(part), dict):
            t.timing[part] = {to[i]: v for i, v in t.timing[part].items() if i in to}
    for name, v in (t.timing.get("blocks") or {}).items():
        at = to.get(str(v.get("section"))) or next((i for i, n in t.mapping.items() if n == name), None)
        v.pop("section", None)
        if at is not None:
            v["section"] = at
    t.timing.pop("reference_offset", None)           # that's against the copy's own recording
    return t


def bring_over(keep: Path, src: Path) -> str:
    """The lyrics of a copy that is about to go, into the song that's kept, where their sections differ: all of them
    when it has none, else what its own are missing, with questions where the two disagree (`look`). Returns what came
    over, in a few words ("" = nothing)."""
    from .lyric_text import auto_map
    try:
        a, b = si.read_multitracks(src), si.read_multitracks(keep)
        theirs, mine = load(a), load(b)
    except (OSError, ValueError, KeyError, IndexError, TypeError, EOFError):
        return ""
    if not theirs or not theirs.blocks:
        return ""
    got = onto(a, b, theirs)
    if not any(got.mapping.values()):
        return ""
    if not mine or not mine.blocks:
        reached = max(int(i) for i, n in got.mapping.items() if n)
        for i, n in auto_map(b, got.blocks).items():      # the parts after where the copy ends, by their names
            if int(i) > reached and not got.mapping.get(i):
                got.mapping[i] = n
        save(b, got)
        return "lyrics"
    state = look(b, mine, got, "")
    asks = len(questions(state, load(b)))
    return " and ".join(x for x in ("missing lyric timing" if state["filled"] else "",
                                    f"{asks} lyric question{'s' if asks != 1 else ''}" if asks else "") if x)


def _write(folder: Path, state: dict) -> None:
    path(folder).parent.mkdir(parents=True, exist_ok=True)
    shared.write_json(path(folder), state, ensure_ascii=False)


# --- asking ----------------------------------------------------------------------------------

def _theirs(state: dict) -> LyricText:
    return LyricText(state.get("source", ""), [Block(**b) for b in state.get("blocks") or []],
                     state.get("mapping") or {}, True, state.get("timing") or {})


def _side(text: LyricText, name: str, i: Optional[str] = None) -> dict:
    b = _named(text).get(name)
    return {"name": name if b else "", "slides": list(b.slides[DEFAULT]) if b else [],
            "offsets": _taps(text, b, i) if b else []}


def questions(state: dict, mine: Optional[LyricText]) -> List[dict]:
    """The open questions, as the lyrics are now (a part changed in the editor since isn't asked about):
    {"id", "kind": "words" | "slides" | "times", "sections": [indexes], "mine", "set"}."""
    if not state or mine is None:
        return []
    theirs, here = _theirs(state), _named(mine)
    there = _named(theirs)
    out, groups = [], {}
    for i, name in sorted((state.get("asks") or {}).items(), key=lambda x: int(x[0])):
        t = theirs.mapping.get(i)
        if (mine.mapping.get(i) or "") != name or t not in there or _said(there[t]) == _said(here.get(name)):
            continue
        groups.setdefault((name, t), []).append(i)
    for (name, t), at in groups.items():
        out.append({"id": "words-" + at[0], "kind": "words", "sections": [int(i) for i in at],
                    "mine": _side(mine, name, at[0]), "set": _side(theirs, t, at[0])})
    for kind in ("slides", "times"):
        pairs = []
        for name in state.get(kind) or []:
            b = here.get(name)
            t = next((x for x in theirs.blocks if b and _said(x) == _said(b)), None)
            if t is None or _full(b, _taps(mine, b)) or (kind == "slides" and any(x is not None for x in _taps(mine, b))):
                continue
            pairs.append((b, t))
        if pairs:
            names = {b.name for b, _ in pairs}
            out.append({"id": kind, "kind": kind, "blocks": [b.name for b, _ in pairs],
                        "sections": sorted(int(i) for i, n in mine.mapping.items() if n in names),
                        "mine": _side(mine, pairs[0][0].name), "set": _side(theirs, pairs[0][1].name)})
    return out


def _new_name(text: LyricText, name: str) -> str:
    taken, out, n = {b.name for b in text.blocks}, name.replace(ALT_SEP.strip(), " "), 2
    base = out
    while out in taken:
        out, n = f"{base} ({n})", n + 1
    return out


def _cut(b: Block, theirs: LyricText, who: str) -> None:
    """A lyric section's slides cut as the set's, if that was picked."""
    t = next(x for x in theirs.blocks if _said(x) == _said(b))
    if who == SET:
        b.slides[DEFAULT], b.lines = list(t.slides[DEFAULT]), list(t.lines)


def answer(song: si.Song, picks: Dict[str, str]) -> dict:
    """Do what was picked ({question id: "mine" | "set"}); questions left out stay open. What the lyrics were is
    kept for `undo`."""
    folder = Path(song.folder)
    state, mine = _open(folder)
    open_now = {q["id"]: q for q in questions(state, mine)}
    if not picks or any(k not in open_now or v not in (MINE, SET) for k, v in picks.items()):
        raise ValueError("Those questions have changed. Open them again.")
    before, theirs, answers = _saved_text(folder), _theirs(state), dict(state.get("answers") or {})
    there, was = _named(theirs), copy.deepcopy(mine)
    if "slides" in picks:
        answers["slides"] = picks["slides"]
    recut = [b.name for b in mine.blocks if answers.get("slides") == MINE]
    touched: List[str] = []
    for qid, who in picks.items():
        q = open_now[qid]
        if q["kind"] == "words":
            t = there[q["set"]["name"]]
            for i in map(str, q["sections"]):
                answers[f"{i}|{_mark(_said(t))}"] = who
                state["asks"].pop(i, None)
            if who == MINE:
                touched.append(q["mine"]["name"])
                continue
            b = next((x for x in mine.blocks if _said(x) == _said(t)), None)
            if b is None:                                   # words that aren't here yet: a section of their own
                b = Block(_new_name(mine, t.name), list(t.lines), {DEFAULT: list(t.slides[DEFAULT])})
                mine.blocks.append(b)
            touched.append(b.name)
            for i in map(str, q["sections"]):
                mine.mapping[i] = b.name
                for part in ("slides", "alt_at", "again"):
                    (mine.timing.get(part) or {}).pop(i, None)
        else:
            for name in q["blocks"]:
                b = _named(mine)[name]
                if qid == "slides":
                    _cut(b, theirs, who)
                else:
                    answers[f"times|{_mark(_said(b))}"] = who
                if who == SET:                                   # the set's times in place of the few here
                    for text in (was, mine):
                        (text.timing.get("blocks") or {}).pop(name, None)
            state[qid] = []
    waiting = set((state.get("asks") or {}).values())
    done = [n for n in touched if n not in waiting]
    filled, uncut, off = _fill(mine, theirs, was, anywhere=done, recut=recut)
    if uncut and "slides" in answers:                        # words picked now: their slides go the way the others went
        for n in uncut:
            _cut(_named(mine)[n], theirs, answers["slides"])
        more, uncut, off = _fill(mine, theirs, was, anywhere=done, recut=recut)
        filled = [f for f in filled if f["block"] not in {x["block"] for x in more}] + more
    state["slides"] = list(dict.fromkeys(state.get("slides", []) + uncut)) if "slides" not in picks else uncut
    state["times"] = [n for n in off if f"times|{_mark(_said(_named(mine)[n]))}" not in answers]
    state["filled"] = [f for f in state.get("filled") or [] if f.get("block") not in {x["block"] for x in filled}] + [
        dict(f, source=theirs.source) for f in filled]
    save(song, mine)
    state["undo"] = {"text": before, "after": _hash(_saved_text(folder)), "state": {
        k: read(folder).get(k) for k in ("asks", "slides", "times", "answers", "filled")}}
    state["answers"] = answers
    _write(folder, state)
    return state


def _section_names(folder: Path) -> List[str]:
    """The sections the saved lyrics were last lined up with."""
    try:
        d = json.loads((Path(folder) / si.OUTPUT_FOLDER / "lyrics.json").read_text(encoding="utf-8"))
        return [str(s.get("name")) for s in d.get("sections") or []]
    except (OSError, ValueError, AttributeError):
        return []


def _open(folder: Path) -> Tuple[dict, Optional[LyricText]]:
    """What the last look found, with the lyrics as they are now: nothing if the song's sections were changed since
    (it's looked at again then)."""
    state = read(folder)
    if not state or _section_names(folder) not in (state.get("seen"), [s[0] for s in state.get("sections") or []]):
        return {}, None
    try:
        return state, load(si.Song(Path(folder), "", "", 0, 4, [], [], length=0))
    except (OSError, ValueError, KeyError, TypeError):
        return {}, None


def _saved_text(folder: Path) -> dict:
    return json.loads((Path(folder) / si.OUTPUT_FOLDER / "lyrics.json").read_text(encoding="utf-8")).get("text") or {}


def _hash(text: dict) -> str:
    return hashlib.sha1(json.dumps(text, sort_keys=True).encode("utf-8")).hexdigest()


def can_undo(folder: Path, state: dict) -> bool:
    try:
        return bool(state.get("undo")) and state["undo"].get("after") == _hash(_saved_text(folder))
    except (OSError, ValueError):
        return False


def undo(song: si.Song) -> dict:
    """The lyrics and questions as they were before the last answers, if nothing has changed the lyrics since."""
    folder = Path(song.folder)
    state = read(folder)
    if not can_undo(folder, state):
        raise ValueError("The lyrics have changed since, so those answers can't be undone.")
    was = state.pop("undo")
    p = folder / si.OUTPUT_FOLDER / "lyrics.json"
    data = json.loads(p.read_text(encoding="utf-8"))
    data["text"] = was["text"]
    shared.write_json(p, data, ensure_ascii=False)
    state.update(was["state"])
    _write(folder, state)
    return state


def _to_tap(text: LyricText) -> int:
    """How many slides the song uses have no time yet."""
    here = _named(text)
    return sum(1 for n in set(text.mapping.values()) if n in here
               for t, x in zip(here[n].slides[DEFAULT], _taps(text, here[n])) if t.strip() and x is None)


def untimed(folder: Path) -> bool:
    """Whether words the song uses have no timing at all."""
    try:
        text = load(si.Song(Path(folder), "", "", 0, 4, [], [], length=0))
    except (OSError, ValueError, KeyError, TypeError):
        return False
    here = _named(text) if text else {}
    return any(n in here and _said(here[n]) and all(x is None for x in _taps(text, here[n], i))
               for i, n in (text.mapping.items() if text else ()) if n)


def summary(folder: Path) -> dict:
    """For the song's Library panel: how many questions are open, and what was filled in from where."""
    state, mine = _open(folder)
    if mine is None:
        return {}
    return {"questions": len(questions(state, mine)), "filled": state.get("filled") or [], "pro": state.get("pro", "")}


def _times(text: LyricText, other: LyricText, b: Block, i: Optional[str], length: float) -> Tuple[List[float], List[bool]]:
    """When a lyric section's slides change, to show it playing, and which of those times are really here. One
    without any borrows the same words' times from the other side; what's still missing is spread between its
    neighbours."""
    own = _taps(text, b, i)
    offs = list(own)
    if all(x is None for x in offs):
        t = next((x for x in other.blocks if _said(x) == _said(b)), None)
        offs = _onto(b, t, _taps(other, t)) if t else offs
    known = [(k, x) for k, x in enumerate(offs) if x is not None] or [(0, 0.0)]
    (k0, x0), (k1, x1) = known[0], known[-1]
    each = (x1 - x0) / (k1 - k0) if k1 > k0 else length / len(offs) if offs else 1.0
    known.append((len(offs), max(length if k1 == 0 else 0.0, x1 + each * (len(offs) - k1))))
    out = []
    for k, x in enumerate(offs):
        if x is None:
            before = [p for p in known if p[0] < k]
            (k0, x0), (k1, x1) = before[-1] if before else (0, 0.0), next(p for p in known if p[0] > k)
            x = x0 + (x1 - x0) * (k - k0) / (k1 - k0) if k1 > k0 else x0
        out.append(round(x, 4))
    return out, [x is not None for x in own]


def _show(text: LyricText, other: LyricText, secs, first: int, last: int) -> List[dict]:
    """The slides one side shows from song section `first` to `last`: {"at": beat, "text", "timed"}. The first is
    the one already up when `first` starts, if the words before it run on."""
    here, out = _named(text), []
    a, z = secs[first][1], secs[last][2]
    spill = -1.0                                       # how far the last words reached
    prev = None
    for i in range(last + 1):
        _, start, end = secs[i]
        b = here.get(text.mapping.get(str(i)) or "")
        if b is None or (b is prev and spill >= start - 1e-6):
            prev = b
            continue
        offs, real = _times(text, other, b, str(i), end - start)
        if not offs:
            continue
        prev, spill = b, start + max(offs)
        out = [c for c in out if c["at"] < start + min(offs)]
        out += [{"at": start + x, "text": t, "timed": r, "of": i} for x, t, r in zip(offs, b.slides[DEFAULT], real) if t.strip()]
    pickup = 4.0                                       # beats: a slide up this soon before belongs to what follows
    before = [c for c in out if c["at"] < a - pickup - 1e-6]
    now = [c for c in out if a - pickup - 1e-6 <= c["at"] < z - 1e-6]
    if text.mapping.get(str(first)) and before and before[-1]["of"] < first and (not now or now[0]["at"] > a + 1e-6) and \
            text.mapping.get(str(before[-1]["of"])) == text.mapping.get(str(first)):
        now.insert(0, before[-1])
    sung = {i for i in range(first, last + 1) if text.mapping.get(str(i))}
    return [{k: c[k] for k in ("at", "text", "timed")} for c in now] if sung else []


REFERENCE = re.compile(r"^(reference|ref|song|mp3|full mix|original|master)\b", re.I)


def audio_files(song: si.Song) -> List[str]:
    """What to play to hear which words are sung: a full recording if the song has one, else the voices with the
    guide and something with the tune. (MultiTracks/ names.)"""
    stems = [s for s in song.stems if s.file and not s.clips and Path(s.file).suffix.lower() in si.IN_SET]
    ref = next((s for s in stems if REFERENCE.search(s.name.strip())), None)
    if ref:
        return [ref.file]
    picks = [s for s in stems if si.is_vocal(s.name)][:4]
    picks += [s for s in stems if re.search(r"guide|cues", s.name, re.I)][:1]
    picks += next(([s] for pat in (r"piano", r"keys", r"ag\b|acoustic", r"eg\b|gtr|guitar") for s in stems
                   if re.search(pat, s.name, re.I)), [])
    return list(dict.fromkeys(s.file for s in picks))


def clip(song: si.Song, file: str, start: float, end: float) -> bytes:
    """A stretch of one of `audio_files` (seconds) as a WAV of its own."""
    if file not in audio_files(song):
        raise ValueError("No such audio in this song.")
    p = Path(song.folder) / "MultiTracks" / file
    if p.suffix.lower() == ".wav":
        src = str(p)
    else:
        from .editor import aiff_as_wav
        src = io.BytesIO(aiff_as_wav(p))
    out = io.BytesIO()
    try:
        with wave.open(src) as r, wave.open(out, "wb") as w:
            rate, n = r.getframerate(), r.getnframes()
            a = min(n, max(0, round(start * rate)))
            z = min(n, max(a, round(min(end, start + 240) * rate)))
            w.setparams(r.getparams())
            r.setpos(a)
            w.writeframes(r.readframes(z - a))
    except (wave.Error, EOFError) as e:
        raise ValueError(f"{p.name}: {e}")
    return out.getvalue()


def payload(folder: Path, song: Optional[si.Song] = None) -> dict:
    """Everything the question screen draws: the song's sections, which words each has here and in the set, the open
    questions with the slides both sides show there, and whether the last answers can be undone."""
    state, mine = _open(folder)
    if mine is None:
        return {"sections": [], "questions": [], "undo": False}
    theirs, secs = _theirs(state), state.get("sections") or []
    qs = questions(state, mine)
    for q in qs:
        first = q["sections"][0]
        last = first
        while last + 1 < len(secs) and (last + 1 in q["sections"]) and (
                q["kind"] == "words" or mine.mapping.get(str(last + 1)) == mine.mapping.get(str(first))):
            last += 1
        q["from"], q["to"] = secs[first][1], secs[last][2]
        q["mine"]["show"] = _show(mine, theirs, secs, first, last)
        q["set"]["show"] = _show(theirs, mine, secs, first, last)
        q["set"]["continued"] = _runs_on(theirs, secs, first)
    return {"source": state.get("source", ""), "questions": qs, "filled": state.get("filled") or [],
            "sections": [{"name": n, "start": a, "end": b, "count_in": si.is_count_in(n),
                          "mine": mine.mapping.get(str(i)) or "", "set": theirs.mapping.get(str(i)) or ""}
                         for i, (n, a, b) in enumerate(secs)],
            "bpm": song.bpm if song else 0, "bar": song.numerator if song else 4, "audio": audio_files(song) if song else [],
            "to_tap": _to_tap(mine), "undo": can_undo(folder, state)}
