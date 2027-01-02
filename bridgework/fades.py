"""Fades and crossfades asked for in the chat and the Claude add-on (commands.py): "fade the drums in over 4 beats at the start of
the bridge", "crossfade chorus 2 into the bridge, 2 seconds".

A fade is saved on the block (`fade`, `fadein`, or `fades` for one track), a crossfade as `cross`, as the Arrangements tab does
(arrange.py). Lengths are in bars there, so they're worked out from the song's tempo. Click and Guide never fade.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import List, Optional, Tuple

from . import actions, arrange, chat, dynamics
from . import song_import as si

WORDS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "ten": 10, "twelve": 12, "sixteen": 16,
         "half": .5, "quarter": .25, "couple": 2, "½": .5, "¼": .25, "¾": .75}
_N = r"\d+(?:\.\d+)?|\.\d+|[½¼¾]|" + "|".join(sorted((w for w in WORDS if w.isalpha()), key=len, reverse=True))
_UNIT = r"(beats?|bars?|measures?|seconds?|secs?|s)\b"
LENGTH = re.compile(rf"(?<![\w.])(?!as\b)({_N})\s*(?:(half|quarter|couple|½|¼|¾)\s*)?(?:(?:of\s+)?(?:an?\s+)?[\s-]*{_UNIT})(\s+and\s+a\s+half\b)?", re.I)
WHOLE = re.compile(r"\b(whole|entire|all|full)\b", re.I)
NONE = re.compile(r"\b(none|no|off|remove|without|zero)\b|^0$", re.I)


def bars(words, bpm: float, numerator: int):
    """A length in words as bars, "all" (the whole section), 0 (none), or None when it doesn't say: "4 beats", "half a bar", "1.5 seconds"."""
    m = LENGTH.search(str(words or ""))
    if not m:
        return "all" if WHOLE.search(str(words or "")) else 0 if NONE.search(str(words or "").strip()) else None
    value = lambda w: WORDS.get(w.lower()) or float(w if w not in WORDS else WORDS[w])
    n = value(m.group(1))
    if m.group(2):                                      # "a half bar", "1½ bars", "a couple beats"
        n = value(m.group(2)) if m.group(1).lower() in ("a", "an") or m.group(2).lower() == "couple" else n + value(m.group(2)) if m.group(2) in "½¼¾" else n * value(m.group(2))
    if m.group(4):
        n += .5
    unit = m.group(3).lower()
    return round(n if unit[:2] in ("ba", "me") else n / numerator if unit[:2] == "be" else n * bpm / 60 / numerator, 3)


def said(text: str, title: str = "") -> bool:
    """Whether a message says how long, or that there shouldn't be any: a small model makes one up."""
    plain = dynamics._plain(text, title)
    return bool(LENGTH.search(plain) or re.search(r"\b(whole|entire|all the way)\b", plain, re.I) or NONE.search(plain))


def _long(b, numerator: int, words="") -> str:
    if b == "all":
        return "the whole section"
    m = LENGTH.search(str(words or ""))
    if m and m.group(3)[:1].lower() == "s":              # as they said it: beats and bars wouldn't sound like their seconds
        return re.sub(r"\s*(seconds?|secs?|s)\b", lambda u: " second" if m.group(1) in ("1", "a", "one") else " seconds", m.group(0).strip())
    beats = b * numerator
    if b >= 1 and b == int(b) or abs(beats - round(beats)) > .01:
        return f"{round(b, 2):g} bar{'' if b == 1 else 's'}"
    return f"{round(beats):g} beat{'' if round(beats) == 1 else 's'}"


def _start(root: Path, use: dict, song: str):
    got = chat.song_sections(root, song or use.get("song") or "")
    s = actions._read(actions._song_folder(root, got["song"]))
    base, called = chat._playing(root, use, got["song"])
    return got, s, base, called, chat._order(s, base, got["sections"])


def _rows(word: str, text: str, title: str, rows: List[dict]) -> Tuple[List[int], bool]:
    """The blocks a section's name means, and whether they only said its kind when there are several ("the chorus")."""
    m = next(iter(dynamics._said(dynamics._plain(str(word), ""))), None)
    hit = dynamics._rows_meant(m, rows) if m else [i for i, r in enumerate(rows) if r["name"].lower() == str(word).strip().lower()]
    if not hit:
        raise ValueError(f"What it plays now has no {word!r}. It plays: {', '.join(r['name'] for r in rows)}.")
    if not m:
        return hit, False
    kind = lambda x: chat._kind(x.group(2))
    named = [x for x in dynamics._said(dynamics._plain(text, title)) if kind(x) == kind(m)]
    alike = [i for i, r in enumerate(rows) if chat._kind(re.split(r"[\s\d]", r["name"])[0]) == kind(m)]
    if any(x.group(1) or x.group(3) for x in named) or not named or len(alike) < 2:
        return hit, False
    if re.search(rf"\b(all|every|each|both)\b[\w\s]{{0,12}}\b{re.escape(named[0].group(2))}", text, re.I):
        return alike, False
    return alike, True


def _block(s: si.Song, row: dict) -> dict:
    was = row["item"]
    return dict(was) if isinstance(was, dict) else {"name": was or actions._sections(s)[row["at"]][1]}


def _show(root: Path, use: dict, song: dict, s: si.Song, rows: List[dict], what: str, short: str, name: str, base, called: str) -> Tuple[dict, None]:
    if base and called:
        what += f" The rest is the arrangement “{called}”."
    c = chat.propose(root, use, song["song"], name, part={"sections": [r["at"] + 1 for r in rows], "sequence": chat._sequence_of(s, rows), "what": what,
                                                          "short": short, "part": True, "start": called if base else ""})
    return {"text": c["what"] + (" " + c["note"] if c.get("note") else ""), "change": dict(c, status="new")}, None


def _ask(question: str, song: str, choices: List[Tuple[str, str]]) -> Tuple[dict, None]:
    return {"text": question, "ask": [{"label": label, "why": "", "send": [{"text": send}]} for label, send in choices]}, None


def fade(root: Path, use: dict, text: str, section: str, way: str = "", length: str = "", tracks: Optional[list] = None) -> Tuple[dict, None]:
    """One section, or some of its tracks, fading in at its start, out at its end, or both."""
    got, s, base, called, rows = _start(root, use, use.get("song") or "")
    way = str(way).lower()
    way = way if way in ("in", "out", "both") else "in" if re.search(r"\bfad(?:e|es|ing)\b[\w\s]{0,30}\bin\b", text, re.I) else "out"
    who: List[str] = []
    for w in [tracks] if isinstance(tracks, str) else tracks or []:
        hits = chat.tracks_meant(str(w), actions.mix_tracks(s), si.load_settings(actions._song_folder(root, got["song"])).get("rehearsal"))
        if not hits:
            raise ValueError(f"{got['title']} has no track {w!r}. Its tracks: {', '.join(actions.mix_tracks(s)) or 'none'}. Click and Guide never fade.")
        who += [h for h in hits if h not in who]
    hit, unsure = _rows(section, text, got["title"], rows)
    whom = chat._and(who) if who else ""
    ways = {"in": "in", "out": "out", "both": "in and out"}[way]
    long = f" over {length}" if length and said(text, got["title"]) else ""
    if unsure:
        return _ask(f"Which {chat._kind(re.split(r'[\s\d]', rows[hit[0]]['name'])[0]).lower()} should fade {ways}?", got["song"],
                    [(rows[i]["name"], f"Fade {whom + ' ' if whom else ''}{ways} on {chat.play(rows[i]['name'], [r['name'] for r in rows])}{long}") for i in hit])
    n = bars(length, s.bpm, s.numerator) if said(text, got["title"]) else None
    names = chat._and(list(dict.fromkeys(rows[i]["name"] for i in hit)))
    if n is None:
        return _ask(f"How long should {(whom + ' in ') if whom else ''}{names} take to fade {ways}?", got["song"],
                    [(x, f"Fade {whom + ' ' if whom else ''}{ways} on {names} over {x}") for x in ("2 beats", "1 bar", "2 bars")])
    keys = ("in", "out") if way == "both" else (way,)
    after = list(rows)
    size = [x[1] for x in chat._bars(s, base, [x["name"] for x in got["sections"]])[0]]
    for i in hit:
        block = _block(s, rows[i])
        most = size[i] if i < len(size) else got["sections"][rows[i]["at"]]["bars"]
        for k in keys:
            if not who:
                key = "fadein" if k == "in" else "fade"
                block.pop(key, None)
                if n:
                    block[key] = "all" if n == "all" or n >= most else n
            else:
                own = {t: dict(f) for t, f in arrange.track_fades(block).items()}
                for t in who:
                    own.setdefault(t, {})[k] = most if n == "all" else min(n, most)
                block["fades"] = own
        after[i] = dict(rows[i], item=block)
    whom = whom or "all the tracks"
    where = " and ".join({"in": "in at the start", "out": "out at the end"}[k] for k in keys)
    one = len(who) == 1 and not who[0].lower().endswith("s")
    what = (f"{names}: {whom} {'fades' if one else 'fade'} {where} over {_long(n, s.numerator, length)}." if n else f"{names}: {whom} no longer {'fades' if one else 'fade'} {ways}.") \
        + ("" if who else " Click and Guide keep playing.")
    return _show(root, use, got, s, after, what, f"{names} fading {ways}", f"{names} fading {ways}", base, called)


def crossfade(root: Path, use: dict, text: str, into: str = "", out_of: str = "", length: str = "") -> Tuple[dict, None]:
    """Two sections that follow each other, with one fading out while the next fades in. It's over by the next one's first beat."""
    got, s, base, called, rows = _start(root, use, use.get("song") or "")
    first = _rows(out_of, text, got["title"], rows)[0] if out_of else list(range(len(rows)))
    second = _rows(into, text, got["title"], rows)[0] if into else list(range(len(rows)))
    spots = [i for i in second if i - 1 in first and i]
    if not spots:
        raise ValueError((f"{out_of} doesn't go straight into {into}" if out_of and into else "There's no section next to that one") + f" in what it plays now: {', '.join(r['name'] for r in rows)}. Tell them so.")
    long = f", {length}" if length and said(text, got["title"]) else ""
    every = [r["name"] for r in rows]
    if len(spots) > 1:
        return _ask("Which one should crossfade?", got["song"], [(f"{rows[i - 1]['name']} into {rows[i]['name']}", f"Crossfade {chat.play(rows[i - 1]['name'], every)} into {chat.play(rows[i]['name'], every)}{long}") for i in spots])
    i = spots[0]
    a, b = rows[i - 1]["name"], rows[i]["name"]
    n = bars(length, s.bpm, s.numerator) if said(text, got["title"]) else None
    if n is None or n == "all":
        return _ask(f"How long should {a} and {b} crossfade?", got["song"], [(x, f"Crossfade {a} into {b}, {x}") for x in ("2 beats", "1 bar", "2 bars")])
    one, two, v = _block(s, rows[i - 1]), _block(s, rows[i]), min(64, round(n * 4, 3))
    late = not arrange.item_cross(two) and arrange.item_bleed(one, 4) > 0 and not arrange.item_bleed(two, 4) < 0      # it starts on the beat already: it still does
    for block, end in ((one, 1), (two, -1)):            # what they had where they meet
        if arrange.item_bleed(block, 4) * end > 0:
            block.pop("bleed"), block.pop("hard", None)
    two.pop("cut", None)
    two["cross"] = [0, v] if late else [v, 0]
    if not v:
        del two["cross"]
    if v:                                               # a fade there would be on top of it
        two.pop("fadein", None), one.pop("fade", None)
    after = [dict(r, item=one if j == i - 1 else two) if j in (i - 1, i) else r for j, r in enumerate(rows)]
    what = f"{a} and {b} crossfade over {_long(n, s.numerator, length)}{', from the first beat of ' + b if late else ', over by the first beat of ' + b}. Click and Guide don’t change." if n \
        else f"{a} goes into {b} with no crossfade."
    return _show(root, use, got, s, after, what, f"{a} crossfading into {b}", f"Crossfade into {b}", base, called)
