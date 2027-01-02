"""What the chat and the Claude add-on can change in a service besides a song's sections (commands.py): a song's key, tempo,
mix and lyrics there, the time, stop and pad between two songs, loops, how the countdown leads in, and what's left out.
Also what a service still needs, how long it is, and its keys.

All of it is in the service's own service.json, as the Service editor saves it, so the songs and other services stay as they
are. A change is a list of `ops`, each {"path", "was", "now"} (None: nothing there), which actions.change_service saves and
undo takes back. Its `rows` say the same in words, what it was and what it would be. A second change to what's waiting adds to it.
"""
from __future__ import annotations

import copy
import difflib
import re
from pathlib import Path
from typing import List, Optional, Tuple

from . import actions, chat, fades, led, production, service, tempo
from . import planning_center as pc

KEYS = ["C", "Db", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"]
RESET = re.compile(r"\b(original|normal|usual|default|recorded|recording|regular|own|planning center|automatic(ally)?|as (it )?(was|recorded)|reset|back to)\b", re.I)
MODES = {"straight": "Straight in", "hold": "Call to worship", "none": "No pad"}


class Ask(Exception):
    """Something wasn't said. `slot`: the blank the answer fills in."""

    def __init__(self, question: str, slot: str, choices: List[Tuple[str, str]]):
        super().__init__(question)
        self.slot, self.choices = slot, choices


class Say(Exception):
    """There's nothing to change, and why, for the person."""


# ---- the service, with what's waiting put in ---------------------------------------------------------

def get(state: dict, path: List[str]):
    for k in path:
        if not isinstance(state, dict) or k not in state:
            return None
        state = state[k]
    return state


def put(state: dict, path: List[str], value) -> None:
    """Set one value. None takes it out, with whatever held only it."""
    inside = [state]
    for k in path[:-1]:
        nxt = inside[-1].get(k)
        if not isinstance(nxt, dict):
            if value is None:
                return
            nxt = inside[-1][k] = {}
        inside.append(nxt)
    if value is not None:
        inside[-1][path[-1]] = value
        return
    inside[-1].pop(path[-1], None)
    for holder, k in reversed(list(zip(inside, path[:-1]))):
        if not holder[k]:
            del holder[k]


class Service:
    """The service a change is for, and the change so far."""

    def __init__(self, root: Path, use: dict):
        from . import app
        self.root, self.use = Path(root), use
        self.svc = actions._service(root, use.get("service") or "", exact=bool(use.get("service")))
        self.P = app.plan_payload(root, self.svc["service_type_id"], self.svc["plan_id"])
        self.state = copy.deepcopy(self.P["state"])
        self.items = [r for r in self.P["items"] if r["kind"] != "header"]
        self.ops: List[dict] = []
        self.rows: List[dict] = []
        self.notes: List[str] = []
        self.at: Optional[dict] = None                  # the song, or the two songs, it's about: what "Show in service" opens
        w = use.get("in_service") or {}
        if w.get("service") == self.svc["folder"]:       # one more change to what's waiting
            for x in w["ops"]:
                put(self.state, x["path"], x["now"])
            self.ops, self.rows, self.at = [dict(x) for x in w["ops"]], [dict(x) for x in w["rows"]], dict(w["at"])

    def set(self, path: List[str], value) -> None:
        was = get(self.P["state"], path)
        self.ops = [x for x in self.ops if x["path"] != path]
        put(self.state, path, value)
        if was != value:
            self.ops.append({"path": path, "was": copy.deepcopy(was), "now": value})

    def row(self, of: str, label: str, was: str, now: str) -> None:
        old = next((x for x in self.rows if (x["of"], x["label"]) == (of, label)), None)
        if old:
            was = old["was"]
            self.rows.remove(old)
        if was != now:
            self.rows.append({"of": of, "label": label, "was": was, "now": now})

    def song(self, name: str = "") -> dict:
        """The song's place in the service: the one named, else the one they're on."""
        folder = self.use.get("song") or ""
        if name:
            try:
                folder = chat.song_sections(self.root, name)["song"]
            except ValueError:
                return self.item(name, songs=True)
        if not folder:
            raise Ask("Which song?", "song", [(r["title"], "") for r in self.items if r["song"]])
        r = chat._row(self.P, {"song": folder, "title": name or "That song"}, self.use)
        if r is None:
            raise Say(f"{chat.song_sections(self.root, folder)['title']} isn’t in {actions._say(self.svc)}.")
        return r

    def item(self, name: str, songs: bool = False) -> dict:
        among = [r for r in self.items if r["song"] or not songs]
        bare = lambda s: " ".join(re.findall(r"\w+", str(s).lower()))
        w = bare(re.sub(r"^\s*(the|song)\s+", "", str(name), flags=re.I))
        for fits in (lambda r: str(r.get("folder") or "").lower() == str(name).strip().lower() or str(r["id"]) == str(name), lambda r: bare(r["title"]) == w,
                     lambda r: w and re.search(rf"\b{re.escape(w)}\b", bare(r["title"])), lambda r: bare(r["title"]) and re.search(rf"\b{re.escape(bare(r['title']))}\b", w),
                     lambda r: difflib.SequenceMatcher(None, bare(r["title"]), w).ratio() > .8):
            hit = [r for r in among if fits(r)]
            if len(hit) == 1:
                return hit[0]
            if hit:
                mine = [r for r in hit if str(r["id"]) == self.use.get("item")]
                if len(mine) == 1:
                    return mine[0]
                raise Say(f"{len(hit)} items in {actions._say(self.svc)} fit “{name}”. Click the one you mean in the service order, then ask again.")
        raise ValueError(f"{actions._say(self.svc)} has no {'song' if songs else 'item'} {name!r}. It has: {', '.join(r['title'] for r in among)}.")

    def segment(self, r: dict) -> dict:
        """Where the item plays in the set, worked out when the service was read."""
        i = next(i for i, x in enumerate(self.P["items"]) if x is r)
        return next((x for x in (self.P.get("preview") or {}).get("segments") or [] if x["row"] == i), {})

    def change(self, what: str, name: str) -> Tuple[dict, None]:
        if not self.ops or not self.rows:
            raise Say("It’s already like that. Nothing to change." if not self.use.get("in_service") else "That puts it back to how it is now, so there’s nothing to apply.")
        of = list(dict.fromkeys(x["of"] for x in self.rows))
        title = of[0] if len(of) == 1 else self.svc["service_type"] or "Service"
        short = "; ".join((f"{x['of']}: " if len(of) > 1 else "") + f"{x['label'].lower()} {x['was']} → {x['now']}" for x in self.rows)
        at = self.at or {}
        c = {"kind": "service", "song": at.get("song") or "", "title": title, "existing": False, "sections": None, "sequence": None, "name": name if len(self.rows) < 2 else f"{len(self.rows)} changes",
             "ops": self.ops, "rows": self.rows, "at": at, "what": what, "note": " ".join(self.notes), "short": short, "used": True, "service": self.svc["folder"], "called": actions._say(self.svc),
             "day": chat._day(self.svc), "item": at.get("item") or "", "st": self.svc["service_type_id"], "plan": self.svc["plan_id"], "tempo": 0, "seconds": 0, "was_seconds": 0, "stop_before": None, "follows": "",
             "saving": "Only in this service. The song and other services stay as they are."}
        return {"text": what + (" " + c["note"] if c["note"] else ""), "change": dict(c, status="new")}, None


_plain = lambda name: re.split(r"[\s\d]", name)[0].lower()          # "Chorus 2": chorus
_num = lambda x: f"{round(x, 2):g}"
_bpm = lambda x: f"{_num(x)} BPM"
_NUMBER = r"\d+(?:\.\d+)?"
LESS = re.compile(r"\b(down|lower|drop|under|less|slower|flat|minus|off)\b|^\s*[-−]", re.I)
MORE = re.compile(r"\b(up|higher|raise|over|above|more|faster|plus)\b|^\s*\+", re.I)


def _count(words: str) -> Optional[float]:
    m = re.search(_NUMBER, words)
    if m:
        return float(m.group())
    w = next((w for w in re.findall(r"[a-z]+", words.lower()) if w in fades.WORDS and w not in ("half", "quarter")), None)
    return fades.WORDS[w] if w else None


# ---- what the model filled in that nobody said ---------------------------------------------------------

_LYRICS = re.compile(r"\b(lyrics?|words?|slides?|lines?|layout|verses on)\b", re.I)


def grounded(name: str, args: dict, said: str) -> dict:
    """The blanks without the ones nothing in the message is about, and the key or length nobody gave, so it's asked for."""
    out, keep = dict(args), {
        "change_song": {"mix": r"\bmix\b|" + re.escape(str(args.get("mix") or "mix")), "lyrics_timing": _LYRICS.pattern, "lyrics_layout": _LYRICS.pattern,
                        "tempo": r"\d|\b(bpm|tempo|faster|slower|slow\w*|speed\w*|fast|click|quick\w*|drag\w*|rush\w*|half|percent)\b"},
        "between_songs": {"pad": r"\b(pads?|drones?|ambien\w*|synth|hold|sustain\w*|swell)\b"},
        "service_start": {"length": r"\d|\b(half|one|two|three|four|five|six|eight|ten|a) (a )?(min|sec)"},
        "section_switch": {"lyrics": _LYRICS.pattern, "loop": r"\b(loops?|looping|vamp\w*|repeat\w*|cycle|round|until|till|open|once|on)\b"},
        "slow_down": {"over": r"\b(bars?|beats?|measures?|seconds?|sec|whole|entire)\b"}}.get(name, {})
    for k, about in keep.items():
        if out.get(k) and not re.search(about, said, re.I):
            del out[k]
    return out


# ---- one song in the service ------------------------------------------------------------------------

def key_meant(words: str, now: str, recorded: str, planned: str) -> str:
    """The key in someone's words: "Bb", "b flat", "up a step", "down 2", "the original key". A minor song stays minor."""
    w = str(words).replace("♭", "b").replace("♯", "#").strip()
    minor = bool(re.match(r"[A-G][b#]?m(?!aj)", now or ""))
    m = re.fullmatch(r"(?:(?:the )?key of |in )?([A-Ga-g])\s*(b|#|flat|sharp)?\s*(m|min|minor|maj|major)?\.?", w)
    if m:
        root = m.group(1).upper() + {"flat": "b", "sharp": "#"}.get(m.group(2) or "", m.group(2) or "")
        minor = minor if not m.group(3) else m.group(3).lower() in ("m", "min", "minor") or False
    elif re.search(r"planning center|the plan", w, re.I) and planned:
        return planned
    elif RESET.search(w) and recorded:
        return recorded
    else:
        way = -1 if LESS.search(w) else 1 if MORE.search(w) else 0
        if not way or service.key_root(now) is None:
            raise ValueError(f"{words!r} isn't a key. Give a letter such as D or Bb, or how far: up 2, down a half step.")
        half = re.search(r"half|semi", w, re.I)
        n = _count(re.sub(r"half[ -]?", "", w)) or 1
        root = KEYS[(service.key_root(now) + way * int(n * (1 if half or not re.search(r"\b(whole |full )?(steps?|tones?)\b", w, re.I) else 2))) % 12]
    at = service.key_root(root)
    if at is None:
        raise ValueError(f"{words!r} isn't a key.")
    for k in (planned, recorded):                       # spelled as the plan, or the download, spells it
        if k and service.key_root(k) == at and bool(re.match(r"[A-G][b#]?m(?!aj)", k)) == minor:
            return k
    return KEYS[at] + ("m" if minor else "")


def change_song(S: Service, text: str, song: str = "", key: str = "", tempo: str = "", mix: str = "", lyrics_timing: str = "", lyrics_layout: str = "") -> Tuple[dict, None]:
    if not any((key, tempo, mix, lyrics_timing, lyrics_layout)):
        raise ValueError("change_song needs at least one of key, tempo, mix, lyrics_timing or lyrics_layout.")
    r = S.song(song)
    if not r.get("folder"):
        raise Say(r.get("error") or f"{r['title']} isn’t linked to a song in the Library.")
    i, t, mine, said = str(r["id"]), r["title"], lambda: (S.state.get("songs") or {}).get(str(r["id"])) or {}, []
    S.at = {"song": r["folder"], "item": i}
    if key:
        letter = re.match(r"\s*(?:(?:the )?key of )?([A-Ga-g])(?![a-z]{2})", key)
        vague = not letter and not RESET.search(key) and not re.search(r"\d|\b(steps?|tones?|semitones?|half|whole|one|two|three|four|five)\b", text, re.I)
        if vague or letter and not re.search(rf"(?<![\w'’]){letter.group(1)}(?:b|#|♭|♯|m|-?flat|-?sharp)?(?![\w'’])", text, re.I) and not (LESS.search(text) or MORE.search(text) or RESET.search(text)):
            raise Ask(f"Which key should {t} be in?", "key", [(x, "") for x in ("Down a half step", "Down a whole step", "Up a half step", "Up a whole step")])
        planned, recorded = r["pc"]["key"] or "", r.get("library_key") or ""
        now = mine().get("key") or planned or recorded
        to = key_meant(key, now, recorded, planned)
        S.set(["songs", i, "key"], None if to == (planned or recorded) else to)
        S.row(t, "Key", now or "not set", to)
        off = service.transpose_steps(recorded, to) if recorded else 0
        said.append(f"{t} plays in {to}" + (f", {abs(off)} semitone{'' if abs(off) == 1 else 's'} {'up' if off > 0 else 'down'} from the recording’s {recorded}." if off else ", the key it was recorded in." if recorded else "."))
    if tempo:
        recorded, base = float(r.get("library_bpm") or 0), float(r.get("arrangement_bpm") or r.get("library_bpm") or 0)
        now = float(mine().get("bpm") or base)
        n, way = _count(tempo), -1 if LESS.search(tempo) else 1 if MORE.search(tempo) else 0
        if not re.search(_NUMBER, text) and not (_count(text) and way):         # no number was said, so the one given is made up
            n = None
            way = 1 if re.search(r"\btoo slow|drag", text, re.I) else -1 if re.search(r"\btoo fast|rush|\bslow", text, re.I) else way or (-1 if LESS.search(text) else 1)
        if n is None and RESET.search(tempo):
            to = float(r["pc"].get("bpm") or base) if re.search("planning", tempo, re.I) else base
        elif n is None:
            if not now:
                raise ValueError("Give the tempo as a number.")
            raise Ask(f"How much {'slower' if way < 0 else 'faster'}? It plays at {_bpm(now)} now.", "tempo", [(f"{_num(now + way * d)} BPM", "") for d in (2, 4, 6)])
        else:
            to = now * (1 + way * n / 100) if "%" in tempo or "percent" in tempo else now + way * n if way and n < 30 and not re.search(r"\b(to|at)\s*\d", tempo) else n
        to = round(to * 2) / 2
        if not 30 <= to <= 240:
            raise ValueError("A tempo is from 30 to 240 BPM.")
        S.set(["songs", i, "bpm"], None if abs(to - base) < .01 else int(to) if to == int(to) else to)
        S.row(t, "Tempo", _bpm(now), _bpm(to))
        said.append(f"{t} plays at {_bpm(to)}.")
        if recorded and abs(to - recorded) / recorded > .08:
            S.notes.append(f"That’s {abs(to - recorded) / recorded:.0%} from the recording’s {_bpm(recorded)}, so it may sound stretched.")
    if mix:
        have, default = r.get("mixes") or [], r.get("default_mix") or ""
        cur = mine().get("mix")
        called = lambda m: "no mix" if m == "" else m or default or "no mix"
        bare = re.sub(r"\b(the|mix)\b", " ", mix, flags=re.I).strip().lower()
        hit = next((m for m in have if m.lower() in (mix.strip().lower(), bare)), None)
        to = hit if hit else None if RESET.search(mix) else "" if re.fullmatch(r"(no|none|without|off)?", bare) else 0
        if to == 0:
            raise ValueError(f"{t} has no mix called {mix!r}. It has: {', '.join(have) or 'none yet'}. For tracks that should be off, quieter or louder, call propose_mix.")
        S.set(["songs", i, "mix"], None if to == default and default else to)
        S.row(t, "Mix", called(cur), called(to))
        said.append(f"{t} plays with the mix “{called(to)}”." if called(to) != "no mix" else f"{t} plays with no mix: every track on, as it was recorded.")
    if lyrics_timing:
        cur = float(get(S.state, ["production", "lyric_shift", i]) or 0)
        late, early = re.search(r"\b(late|later|after|behind|delay\w*)\b", lyrics_timing, re.I), re.search(r"\b(early|earlier|sooner|before|ahead)\b", lyrics_timing, re.I)
        seg = S.segment(r)
        n = fades.bars(lyrics_timing, float(seg.get("bpm") or r.get("library_bpm") or 120), 4)
        eighths = re.search(rf"({_NUMBER}|an?|one|two|three|four)\s*(?:eighths?|8ths?)", lyrics_timing, re.I)
        if RESET.search(lyrics_timing) and not (late or early):
            to = 0.0
        elif not (late or early):
            raise ValueError("lyrics_timing needs earlier or later, and how much.")
        elif n in (None, "all", 0) and not eighths:
            way = "later" if late else "earlier"
            raise Ask(f"How much {way}?", "lyrics_timing", [("An eighth note", f"1 eighth {way}"), ("1 beat", f"1 beat {way}"), ("2 beats", f"2 beats {way}")])
        else:
            beats = (_count(eighths.group(1)) or 1) / 2 if eighths else n * 4
            to = cur + (1 if late else -1) * max(.5, round(beats * 2) / 2)
        to = max(-8.0, min(8.0, to))
        say = lambda v: "as tapped" if not v else f"{_num(abs(v))} beat{'' if abs(v) == 1 else 's'} {'later' if v > 0 else 'earlier'}"
        S.set(["production", "lyric_shift", i], (int(to) if to == int(to) else to) or None)
        S.row(t, "Lyrics", say(cur), say(to))
        said.append(f"{t}’s lyrics show {say(to)}" + (" than they were tapped." if to else "."))
    if lyrics_layout:
        have = r.get("layouts") or []
        cur, bare = mine().get("layout"), re.sub(r"\b(the|layout|lyrics?)\b", " ", lyrics_layout, flags=re.I).strip().lower()
        num = lambda s: re.sub(r"\b(one|two|three)\b", lambda m: str(fades.WORDS[m.group()]), s.lower()).replace("lines", "line").replace("-", " ").strip()
        hit = next((x for x in have if num(x) == num(bare)), None)
        if hit is None and not RESET.search(lyrics_layout):
            raise Say(f"{t} has no lyrics layout called “{lyrics_layout}”. It has: {', '.join(have) or 'only its default'}. Layouts are made in the Song editor’s Lyrics tab.")
        S.set(["songs", i, "layout"], hit)
        S.row(t, "Lyrics layout", cur or "the service’s", hit or "the service’s")
        said.append(f"{t}’s lyrics use the layout “{hit}”." if hit else f"{t}’s lyrics use the service’s layout.")
    return S.change(" ".join(said), S.rows[-1]["now"] if S.rows else "")


# ---- sections that loop, or have no words up ------------------------------------------------------

def _meant(use: dict, word: str, text: str, title: str, rows: List[dict]) -> Tuple[List[int], bool]:
    """fades._rows, except that a section picked from a question's answers is that one."""
    hit = [i for i, r in enumerate(rows) if r["name"] == word] if use.get("exact") else []
    return (hit[:1], False) if hit else fades._rows(word, text, title, rows)


def section_switch(S: Service, text: str, sections=None, song: str = "", loop: str = "", lyrics: str = "") -> Tuple[dict, None]:
    if loop not in ("on", "off") and lyrics not in ("on", "off"):
        raise ValueError("section_switch needs loop or lyrics, on or off.")
    r = S.song(song)
    t, i, seg = r["title"], str(r["id"]), S.segment(r)
    have = [x for x in seg.get("sections") or [] if not re.match(r"count", x["name"], re.I)]
    if not have:
        raise Say(f"{t}’s sections can’t be read in this service yet. Every song has to be in the Library first.")
    S.at = {"song": r["folder"], "item": i}
    rows = [dict(x, name=y["name"]) for x, y in zip(have, chat.label([{"name": x["name"]} for x in have]))]
    picked: List[dict] = []
    for w in [sections] if isinstance(sections, str) else sections or []:
        if re.fullmatch(r"(all|every|everything|the whole song|whole song)( (of )?(it|them|sections?))?", str(w).strip(), re.I):
            picked = rows
            break
        hit, unsure = _meant(S.use, str(w), text, t, rows)
        if unsure:
            kind = _plain(rows[hit[0]]["name"])
            raise Ask(f"Which {kind}?", "sections", [(rows[k]["name"], "") for k in hit] + [(f"Every {kind}", "|".join(rows[k]["name"] for k in hit))])
        picked += [rows[k] for k in hit if rows[k] not in picked]
    if not picked:
        raise ValueError("section_switch needs sections, or all.")
    names, said = "every section" if len(picked) == len(rows) else chat._and([x["name"] for x in picked]), []
    for on, where, label, yes, no in ((loop, "loops", "Loops", "loop", "play once"), (lyrics, "lyrics_off", "Lyrics off in", "show their words", "have no words on the screen")):
        if on not in ("on", "off"):
            continue
        path, keys = ["production", where, i], [x["key"] for x in picked]
        cur = list(get(S.state, path) or [])
        add = (on == "on") == (where == "loops")
        new = [x["key"] for x in rows if x["key"] in (set(cur) | set(keys) if add else set(cur) - set(keys))]
        called = lambda ks: chat._and([x["name"] for x in rows if x["key"] in ks] or ["none"])
        S.set(path, new or None)
        S.row(t, label, called(cur), called(new))
        say = yes if on == "on" else no
        if len(picked) == 1 or names == "every section":
            say = {"loop": "loops", "play once": "plays once", "show their words": "shows its words", "have no words on the screen": "has no words on the screen"}[say]
        said.append(f"{names[0].upper() + names[1:]} {say} in {t}." + (" It repeats until you leave the loop in AbleSet." if say == "loops" else ""))
    return S.change(" ".join(said), names)


# ---- between two songs ------------------------------------------------------------------------------

def _gap(x: float, seg: dict) -> str:
    """Beats of the first song, as the page says them: "1 bar + 2 beats"."""
    bar, beat = seg["measure"], seg["pulse"]
    w = int(x / bar + 1e-6)
    k = round((x - w * bar) / beat * 10) / 10
    s = lambda n, u: f"{_num(n)} {u}{'' if n == 1 else 's'}"
    return " + ".join(p for p in (s(w, "bar") if w else "", s(k, "beat") if k else "") if p) or "right on the ending"


def between_songs(S: Service, text: str, after: str = "", before: str = "", time: str = "", play: str = "", pad: str = "") -> Tuple[dict, None]:
    time, play, pad = str(time), str(play).lower(), str(pad).lower()
    if not time and play not in ("stop", "straight") and pad not in ("on", "off"):
        raise ValueError("between_songs needs time, play or pad.")
    pairs = [(a, b) for a, b in zip(S.items, S.items[1:]) if a["song"] and b["song"]]
    if not pairs:
        raise Say("This service has no two songs in a row, so there’s nothing between them to set.")
    label = lambda p: f"{p[0]['title']} → {p[1]['title']}"
    songs = r"\b(all|every|each)( of)?( the| my| our)? (songs?|one|transitions?|of them|them)\b"       # never the "All" of All Hail
    every = re.compile(rf"^\s*(all|every|each|everything)\s*$|{songs}", re.I)
    if every.search(after) or every.search(before) or not after and not before and re.search(songs, text, re.I):
        want = pairs
    else:
        a, b = (S.item(x) if x else None for x in (after, before))
        if a is None and b is None:
            here = [p for p in pairs if str(S.use.get("song") or "-") in (p[0].get("folder"), p[1].get("folder"))]
            if len(pairs) > 1:
                raise Ask("Between which songs?", "after", [(label(p), p[0]["title"]) for p in here or pairs] + ([("Every song", "all")] if play or pad else []))
            want = pairs
        else:
            want = [p for p in pairs if (a is None or p[0] is a) and (b is None or p[1] is b)]
            if not want and a and b and any(p[0] is b and p[1] is a for p in pairs):        # the other way around
                want = [(b, a)]
            if not want:
                one = a or b
                if a and b:
                    raise Say(f"{b['title']} doesn’t come right after {a['title']} in {actions._say(S.svc)}.")
                if a and a["song"] and play == "stop":
                    raise Say(f"Playback already pauses after {a['title']}: no song comes straight after it.")
                raise Say(f"{one['title']} has no song right {'after' if a else 'before'} it in {actions._say(S.svc)}, so that’s set on the item itself in the service.")
    said, full = [], S.P["items"]
    for a, b in want:
        pair, of, t = f"{a['id']}|{b['id']}", label((a, b)), ["transitions", f"{a['id']}|{b['id']}"]
        S.at = {"song": a.get("folder") or "", "item": str(a["id"]), "between": pair}
        seg, now = S.segment(a), lambda: get(S.state, t) or {}
        header = any(x["kind"] == "header" for x in full[full.index(a) + 1:full.index(b)])
        if play in ("stop", "straight"):
            if header:
                raise Say(f"A header comes between {a['title']} and {b['title']} in the plan, so playback always pauses there.")
            S.row(of, "Playback", "pauses" if now().get("stop") else "plays through", "pauses" if play == "stop" else "plays through")
            S.set([*t, "stop"], True if play == "stop" else None)
            if len(want) == 1:
                said.append(f"Playback pauses after {a['title']} until you press play." if play == "stop" else f"{a['title']} plays straight into {b['title']}.")
        if time:
            J = ((S.P.get("preview") or {}).get("joins") or {}).get(pair)
            if not seg:
                raise Say("The time between songs can’t be worked out until every song is in the Library.")
            if header or now().get("stop"):
                raise Say(f"Playback pauses between {a['title']} and {b['title']}, so there’s no time to set. Ask for it to play straight through first.")
            bar, beat = seg["measure"], seg["pulse"]
            cur = now()["land"] if now().get("land") is not None else J["land"] if J else None
            n = fades.bars(time, float(seg["end_bpm"]), 1) if re.search(r"sec|\ds\b", time) else None
            size = fades.LENGTH.search(time)
            amount = None
            if size:
                u = size.group(3).lower()
                amount = n if n is not None and u[0] == "s" else fades.bars(time, 60, 1) * (bar if u[:2] in ("ba", "me") else beat)
            more = re.search(r"\b(more|longer|extra|another|add|later)\b", time, re.I)
            less = re.search(r"\b(less|shorter|closer|sooner|tighter|earlier|fewer|trim|cut)\b", time, re.I)
            on = None
            if amount is None and re.search(r"\b(next|nearest) bar\b", time, re.I):
                to, on = None, "bar"
            elif amount is None and (more or less):
                raise Ask(f"How much {'longer' if more else 'shorter'}?" + (f" It’s {_gap(cur, seg)} now." if cur is not None else ""), "time",
                          [(x, f"{x} {'longer' if more else 'shorter'}") for x in ("1 beat", "2 beats", "1 bar")])
            elif amount is None and (RESET.search(time) or re.search(r"\b(tight|close|short|quick|no|none|zero|nothing|straight|right|next beat|possible|immediately)\b|^\s*0", time, re.I)):
                to = None
            elif amount is None:
                raise ValueError("time should be a length such as 2 bars, 4 beats or 3 seconds, 1 bar longer, or as close as possible.")
            else:
                if (more or less) and cur is None:
                    raise Say(f"{a['title']} and {b['title']} pause between now, so there’s no time to add to. Say how long it should be.")
                to = amount if not (more or less) else cur + amount * (1 if more else -1)
                to = max(0.0, min(800.0, round(to / beat) * beat))
            for k, v in (("gap", None), ("land", to if to is None or to != int(to) else int(to)), ("on", on)):
                S.set([*t, k], v)
            auto = "as close as it lands by itself" if on is None else "on the next bar"
            S.row(of, "Time between", _gap(cur, seg) if cur is not None else "a pause", _gap(to, seg) if to is not None else auto)
            if len(want) == 1:
                said.append(f"{b['title']}’s first downbeat lands {_gap(to, seg)}{' after ' + a['title'] + '’s ending' if to else ''}." if to is not None else
                            f"{b['title']} comes in {'on the next bar' if on else 'as soon as its count-in fits'} after {a['title']}.")
            if to is not None and J and (to - J["count"] * J["bpm"] / J["next_bpm"]) < -0.1:
                S.notes.append("Its count-in starts before the song before it ends.")
        if pad in ("on", "off"):
            keys = [(get(S.state, ["songs", str(x["id"]), "key"]) or x["key"] or x.get("library_key") or "") for x in (a, b)]
            change = bool(keys[0] and keys[1] and keys[0] != keys[1])
            has = bool(now().get("pad"))
            if pad == "off" or not has:
                S.set([*t, "pad"], None if pad == "off" else {"in": 0 if change else -2, "out": 2, "fade": "short" if change else "slow", "root": "next"})
            S.row(of, "Pad", f"in {keys[1] or '?'}" if has else "none", f"in {keys[1] or '?'}" if pad == "on" else "none")
            if len(want) == 1:
                said.append(f"A pad in {keys[1] or 'the next song’s key'} carries {a['title']} into {b['title']}." if pad == "on" else f"No pad between {a['title']} and {b['title']}.")
    if len(want) > 1:
        said.append("Between every two songs in a row: " + chat._and([x for x in (
            {"stop": "playback pauses", "straight": "playback carries straight on"}.get(play), f"the time is {time}" if time else "", {"on": "a pad in the next song’s key", "off": "no pad"}.get(pad)) if x]) + ".")
    return S.change(" ".join(said), {"stop": "Pause", "straight": "Play through"}.get(play) or (S.rows[-1]["now"] if S.rows and time else "Pad" if pad == "on" else "No pad"))


# ---- the start of the service, and what's in it ------------------------------------------------------

_clock = lambda s: f"{round(s) // 60}:{round(s) % 60:02d}"


def _seconds(words: str) -> Optional[int]:
    m = re.search(r"(\d+):(\d\d)", words)
    if m:
        return int(m.group(1)) * 60 + int(m.group(2))
    m = re.search(rf"({_NUMBER}|half an?|an?|one|two|three|four|five|six|seven|eight|ten)[\s-]*(?:and a half )?(min|sec)", words, re.I)
    if not m:
        return None
    n = .5 if m.group(1).lower().startswith("half") else _count(m.group(1)) or 1
    return round((n + (.5 if "and a half" in words else 0)) * (60 if m.group(2).lower() == "min" else 1))


def service_start(S: Service, text: str, how: str = "", length: str = "") -> Tuple[dict, None]:
    from . import layout as paths
    how = how.lower()
    if how not in MODES and not length:
        raise ValueError("service_start needs how: hold, straight or none.")
    if not any(r.get("countdown") for r in S.items):
        raise Say("This service has no countdown, so nothing leads into the first song.")
    usual, prod = production.opening_for(paths.read_settings(S.root)), S.state.get("production") or {}
    now = production.opening_for(paths.read_settings(S.root), prod)
    how = how if how in MODES else "hold"
    hold = _seconds(length) if length else None
    if length and hold is None:
        raise ValueError("length should be a time, such as 3 minutes.")
    hold = max(10, min(1800, hold)) if hold else now["hold"]
    S.at = {"song": "", "item": str(next(r["id"] for r in S.items if r.get("countdown")))}
    say = lambda m, h: MODES[m] + (f", {_clock(h)}" if m == "hold" else "")
    S.set(["production", "opening", "mode"], None if how == usual["mode"] else how)
    if how == "hold":
        S.set(["production", "opening", "hold"], None if hold == usual["hold"] else hold)
    S.row("Start of the service", "Into the first song", say(now["mode"], now["hold"]), say(how, hold))
    return S.change({"hold": f"After the countdown, a pad holds for {_clock(hold)} before the first song.", "straight": "The countdown goes straight into the first song, with a pad under the end of it.",
                     "none": "The countdown goes into the first song with no pad."}[how], MODES[how])


def skip_item(S: Service, text: str, what: str = "", put_back: bool = False) -> Tuple[dict, None]:
    if not re.search(r"\b(skip\w*|leav\w+|left|out|drop\w*|cut\w*|remov\w*|without|not (doing|playing)|no|lose|back|scratch|pull\w*)\b", text, re.I) and not S.use.get("answering"):
        raise ValueError("They didn't ask to skip a whole song. Call the command for what they asked.")
    if S.P.get("local"):
        raise Say("This service was made in Bridgework, so an item is taken out of it with Delete item, in the service.")
    cur = [str(x) for x in S.state.get("left_out") or []]
    if put_back:
        out = [x for x in S.P.get("left_out") or [] if str(x["id"]) in cur]
        if not out:
            raise Say("Nothing is left out of this service.")
        hit = [x for x in out if difflib.SequenceMatcher(None, x["title"].lower(), what.lower()).ratio() > .6 or what.lower() in x["title"].lower()] if what else out
        if len(hit) != 1:
            raise Ask("Which one should go back in?", "what", [(x["title"], "") for x in out])
        r, new = hit[0], [x for x in cur if x != str(hit[0]["id"])]
    else:
        if not what and not S.use.get("song"):
            raise Ask("Which item?", "what", [(r["title"], "") for r in S.items])
        r = S.item(what) if what else S.song()
        new = list(dict.fromkeys([*cur, str(r["id"])]))
    S.at = {"song": r.get("folder") or "", "item": "" if put_back else str(r["id"])}
    S.set(["left_out"], new or None)
    S.row(r["title"], "In the Live set", "no" if put_back else "yes", "yes" if put_back else "no")
    return S.change(f"{r['title']} is back in the Live set." if put_back else f"{r['title']} is left out of the Live set. It stays in Planning Center, and under Left out in the service, to put back.",
                    "Put back" if put_back else "Left out")


def _leaders(S: Service) -> dict:
    """Who leads each song by its note in Planning Center, by item: {} when none says, or it can't be asked."""
    if str(S.svc["plan_id"]).startswith("local") or not S.svc["service_type_id"]:
        return {}
    try:
        client, at = pc.Client(), (S.svc["service_type_id"], S.svc["plan_id"])
        notes = {x["id"]: x["notes"] for x in pc.plan_songs(client, *at)}
        said = {i: led.read(n) for i, n in notes.items() if n}
        if not all(x["sure"] for x in said.values()):
            team = pc.plan_team(client, *at)
            said = {i: x if x["sure"] else led.read(notes[i], team) for i, x in said.items()}
    except (pc.NotSignedIn, OSError, ValueError, KeyError):
        return {}
    return {i: ("" if x["sure"] else "Probably ") + chat._and(x["who"]) for i, x in said.items() if x["who"]}


def lists(root: Path, use: dict, said: str) -> bool:
    """Whether a model's answer goes through every song in the service."""
    try:
        songs = {r["title"].lower() for r in Service(root, use).items if r["song"]}
    except ValueError:
        return False
    return len(songs) > 2 and all(t in said.lower() for t in songs)


def check_service(S: Service, text: str, about: str = "ready") -> Tuple[dict, None]:
    """An answer, with nothing to apply. Bridgework words it, so the model can't get it wrong."""
    called, songs = actions._say(S.svc), [r for r in S.items if r["song"]]
    count = f"{len(songs)} song{'' if len(songs) == 1 else 's'}"
    if about != "ready" and not songs:
        return {"text": f"{called} has no songs."}, None
    table = lambda head, rows, note="": {"head": head, "rows": rows, "on": None, "first": 6, "of": "songs", "note": note}
    key = lambda r: r["key"] or r.get("library_key") or "Not given"
    if about == "songs":
        who = _leaders(S)
        return {"text": f"{count} in {called}.", "table": table(["Song", "Key", *(["Led by"] if who else [])], [[r["title"], key(r), *([who.get(str(r["id"]), "Not noted")] if who else [])] for r in songs])}, None
    if about == "keys":
        tempo_ = lambda r: r.get("bpm_override") or r.get("library_bpm")
        return {"text": f"The keys and tempos in {called}.", "table": table(["Song", "Key", "Tempo"], [[r["title"], key(r), _bpm(tempo_(r)) if tempo_(r) else "Not given"] for r in songs])}, None
    if about == "length":
        known = [(r, r.get("seconds")) for r in songs]
        if not any(s for _, s in known):
            return {"text": "The songs’ lengths can’t be worked out until every song is in the Library."}, None
        b = (S.P.get("preview") or {}).get("bumper")
        return {"text": f"The songs in {called} come to {_clock(sum(s or 0 for _, s in known))}.",
                "table": table(["Song", "Length"], [[r["title"], _clock(s) if s else "Not known"] for r, s in known],
                               f"{b['title']} starts {_clock(b['at'])} after {'the countdown' if b['from'] == 'countdown' else 'the start'}." if b else "")}, None
    todo = [(r["title"], list(dict.fromkeys(x["note"].rstrip(".") for x in r["checks"]))) for r in S.items if r.get("checks")]
    if not todo:
        return {"text": f"Every item in {called} is ready to build."}, None
    return {"text": f"Not everything in {called} is ready:\n" + "\n".join(f"{t}: {'. '.join(n)}." for t, n in todo)}, None


# ---- a song that slows down partway (it's the arrangement's, so it's saved like any change to one) ------

def slow_down(root: Path, use: dict, text: str, song: str = "", section: str = "", by: str = "", over: str = "", faster: bool = False) -> Tuple[dict, None]:
    got, s, base, called, rows = fades._start(root, use, song or use.get("song") or "")
    hit, unsure = _meant(use, section, text, got["title"], rows)
    if unsure:
        raise Ask(f"Which {_plain(rows[hit[0]]['name'])} should it {'pick up' if faster else 'slow down'} into?", "section", [(rows[i]["name"], "") for i in hit])
    at = hit[0]
    try:
        bpm = float(Service(root, use).song(got["song"]).get("bpm_override") or s.bpm)
    except (ValueError, Ask, Say):
        bpm = s.bpm
    block = fades._block(s, rows[at])
    for r in rows[:at]:
        bpm -= float((tempo.clean(r["item"].get("slow") if isinstance(r["item"], dict) else None) or {}).get("by", 0))
    n = _count(by) if by and (re.search(_NUMBER, text) or _count(text)) else None
    if re.search(r"\b(none|off|no|steady|remove)\b", by, re.I):
        n = 0
    elif n is not None and (n > tempo.MOST or re.search(r"\b(to|at)\s*\d", by)):
        n, faster = abs(bpm - n), n > bpm
    if n is None:
        raise Ask(f"How much {'faster' if faster else 'slower'} should {rows[at]['name']} be? It’s at {_bpm(bpm)} there.", "by", [(f"{x} BPM {'faster' if faster else 'slower'}", f"{x}") for x in (3, 5, 8)])
    bars = fades.bars(over, s.bpm, s.numerator) if over else 2
    slow = tempo.clean({"by": -n if faster else n, "bars": bars if isinstance(bars, (int, float)) else 2})
    block.pop("slow", None)
    if slow:
        block["slow"] = slow
    if at == 0 and slow:
        raise Say(f"{rows[0]['name']} is the first section, so there’s nothing before it to change tempo from. Ask for the song’s own tempo instead.")
    after = [dict(r, item=block) if k == at else r for k, r in enumerate(rows)]
    name, word = rows[at]["name"], "picks up" if faster else "slows down"
    what = f"{got['title']} {word} to {_bpm(bpm + n if faster else bpm - n)} by {name}, over the {_num(slow['bars'])} bars before it, and stays there." if slow else f"{name} no longer changes the tempo."
    return fades._show(root, use, got, s, after, what, f"{'Faster' if faster else 'Slower'} from {name}" if slow else f"Steady into {name}", f"{'Faster' if faster else 'Slower'} {name}", base, called)


# ---- running one -----------------------------------------------------------------------------------

DOES = {"change_song": change_song, "section_switch": section_switch, "between_songs": between_songs, "service_start": service_start,
        "skip_item": skip_item, "check_service": check_service, "slow_down": None, "build_set": None, "rehearsal_tracks": None}      # None: run gives it other blanks


def run(root: Path, use: dict, name: str, args: dict, text: str) -> Tuple[dict, Optional[dict]]:
    """(what to say, the question that's then open), as commands.run."""
    from . import chat_files
    args = {k: v for k, v in args.items() if k != "song" or name in ("change_song", "section_switch", "slow_down", "rehearsal_tracks")}
    if not use.get("answering"):
        args = grounded(name, args, " ".join([*(use.get("before") or []), text]))
    try:
        if name in ("slow_down", "rehearsal_tracks"):
            return (slow_down if name == "slow_down" else chat_files.rehearsal_tracks)(root, use, text, **args)
        return (chat_files.build_set if name == "build_set" else DOES[name])(Service(root, use), text, **args)
    except Say as e:
        return {"text": str(e)}, None
    except Ask as e:
        return ({"text": str(e), "ask": [{"label": label, "why": "", "send": [{"text": label}]} for label, _ in e.choices]},
                {"about": "service", "use": use, "name": name, "args": args, "slot": e.slot, "said": text, "choices": [[a, b or a] for a, b in e.choices]})


def resume(root: Path, flow: dict, text: str) -> Tuple[Optional[dict], Optional[dict]]:
    """The answer to a question of run's. (None, None): this message isn't one."""
    if re.search(r"\b(never ?mind|cancel|forget it)\b", text, re.I):
        return {"text": "All right. Nothing was changed."}, None
    bare = lambda s: re.sub(r"[\s.!]+", " ", s).strip().lower()
    hit = next((v for label, v in flow["choices"] if bare(label) == bare(text)), None)
    if hit is None and (len(text.split()) > 5 or text.rstrip().endswith("?")):
        return None, None
    hit = hit if hit is not None else text
    if flow["slot"] == "tempo" and hit == text and not re.search(r"\d", text):
        return None, None
    value = hit.split("|") if flow["slot"] == "sections" else hit
    use = dict(flow["use"], answering=True, exact=flow["use"].get("exact") or flow["slot"] in ("sections", "section"))
    try:
        return run(root, use, flow["name"], dict(flow["args"], **{flow["slot"]: value}), f"{flow['said']}. {text}")
    except ValueError:
        return None, None
