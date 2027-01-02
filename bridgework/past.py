"""When a song was last played, in what key and who led it, looked up in Planning Center for the chat (chat.py). Reads only.

Planning Center has no field for who led a song. The note on the song in that service usually says; without one, all it has
is who was scheduled that day. The answer says which of the two it rests on. Bridgework words it, not the model.

Reading the past services is the slow part, one request each. They don't change, so once one is SETTLED what it had is kept on this
Mac (`path()`), and only new ones are asked for the next time.
"""
from __future__ import annotations

import datetime
import json
import re
import threading
import time
import urllib.error
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Dict, Iterator, List, Optional, Tuple

from . import planning_center as pc
from . import shared

PLANS = 30                         # how many services with the song to look through for a person
LOOK = 200                         # how many past services to read, to find the ones with the song
AT_ONCE = 4                        # read at the same time; Planning Center allows 100 requests in 20 seconds
ROWS = 8                           # the most times the table under an answer has
FIRST = 3                          # how many of them are worth reading more services for, and
WORTH = 40                         # how many more to read for them
FURTHER = 6                        # how many more, for a note that says so, once they were only scheduled
SETTLED = 7                        # days after a service before what it had is kept for good
KEEP = 600                         # seconds the list of songs is kept
SINGS = re.compile(r"voc|voice|sing|lead|worship|choir|bgv|soprano|alto|tenor|harmon", re.I)
TAG = re.compile(r"(?<!with )(?<!with a )(?<!w/ )(?<!w/)(?<!\+ )(?<!and )(?<!& )\btag\b", re.I)      # "Tag", not "Full with tag"
ONLY_TAG = re.compile(r"^\W*(just |only |as )?(a |the )?tag( only)?\W*$", re.I)       # a note such as "tag the chorus" is about a full one
ANYWHERE = re.compile(r"\b(any ?where|any (other )?services?|(all|every|other)( of)?( our| the)? services?)\b", re.I)
LEADS = re.compile(r"\blead|\bled\b", re.I)
_SONGS: dict = {}
_PLANS: dict = {}                  # the lists of past services, for KEEP seconds
_TEAM: Dict[str, List[dict]] = {}  # who was scheduled, by plan
_READ: Dict[str, List[dict]] = {}  # the songs of past services already read, by plan: they don't change, so the next question is quick
_OLD: Dict[str, set] = {"songs": set(), "team": set()}      # the plans in each that are settled, so they're kept
_new = False                       # whether there's any to save
_DISK = threading.Lock()
_from = None                       # the file _READ and _TEAM were filled from


def path() -> Path:
    return Path.home() / "Library" / "Application Support" / "Bridgework" / "past-songs.json"


def remember() -> None:
    """Take in what was read on other days, once."""
    global _from
    with _DISK:
        if _from == path():
            return
        _from = path()
        try:
            d = json.loads(path().read_text(encoding="utf-8"))
            for what, have in (("songs", _READ), ("team", _TEAM)):
                for id_, rows in d[what].items():
                    have.setdefault(id_, rows)
                    _OLD[what].add(id_)
        except (OSError, ValueError, KeyError, AttributeError, TypeError):
            pass


def keep() -> None:
    """Save the settled services read since the last time."""
    global _new
    with _DISK:
        if not _new:
            return
        _new = False
        try:
            path().parent.mkdir(parents=True, exist_ok=True)
            shared.write_json(path(), {what: {i: have[i] for i in list(have) if i in _OLD[what]} for what, have in (("songs", _READ), ("team", _TEAM))}, indent=None)
            path().chmod(0o600)             # names, and what's in the notes
        except (OSError, ValueError):
            pass


def songs_in_plan(client: pc.Client, type_id: str, plan_id: str, when: str) -> List[dict]:
    """What a past service had, asked for once. `when`: its time, as Planning Center gives it."""
    return _once("songs", _READ, plan_id, when, lambda: pc.plan_songs(client, type_id, plan_id))


def _once(what: str, have: Dict[str, List[dict]], plan_id: str, when: str, ask) -> List[dict]:
    global _new
    if plan_id not in have:
        have[plan_id] = _patient(ask)
        if when < f"{datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=SETTLED):%Y-%m-%dT%H:%M:%SZ}":
            _OLD[what].add(plan_id)
            _new = True
    return have[plan_id]


def _songs(client: pc.Client) -> List[dict]:
    if time.time() - _SONGS.get("at", 0) > KEEP:
        _SONGS.update(at=time.time(), songs=pc.songs(client))
    return _SONGS["songs"]


def find(songs: List[dict], asked: str, text: str, near: List[str]) -> Tuple[str, List[str]]:
    """(title, its ids in Planning Center) for the song asked about. `text`: the person's message, which outranks the model's
    pick. `near`: titles in the service they're in, which settle a name that fits several. ValueError says what to ask."""
    from .chat import songs_in
    from .cli import _loose_key
    by: Dict[str, List[dict]] = {}
    for s in songs:
        if _loose_key(s["title"]):
            by.setdefault(_loose_key(s["title"]), []).append(s)
    want = _loose_key(asked)
    fits = lambda k, w: k == w or k.startswith(w + " ")
    hits = [want] if want in by else [k for k in by if want and fits(k, want)]
    # what they wrote, when the model picked a song they didn't name: only titles of two words or more, as one may be any word
    named = [k for _, k in songs_in(_loose_key(text), list(by)) if " " in k]
    if named and not any(h in named for h in hits):
        hits = named
    elif len(hits) > 1:
        hits = [h for h in hits if h in named] or hits
    if not hits and want:
        hits = [k for k in by if f" {want} " in f" {k} " or want.startswith(k + " ") and " " in k]
    if len(hits) > 1:
        close = {_loose_key(n) for n in near}
        hits = [h for h in hits if any(fits(h, c) or fits(c, h) for c in close if c)] or hits
    if not hits:
        raise ValueError(f"I couldn’t find {asked or 'that song'} in Planning Center.")
    if len(hits) > 1:
        names = [by[h][0]["title"] for h in hits[:5]]
        raise ValueError("Planning Center has more than one song like that: " + ", ".join(names) + ". Which one?")
    return by[hits[0]][0]["title"], [s["id"] for s in by[hits[0]]]


def _in(name: str, text: str) -> bool:
    """Whether a text names someone: by their first name, as notes do."""
    first = name.split()[0] if name.split() else ""
    return len(first) > 1 and bool(re.search(r"(?<!\w)" + re.escape(first) + r"(?!\w)", text, re.I))


def _is(person: str, name: str) -> bool:
    have = name.lower().split()
    return bool(person) and all(any(w == h for h in have) for w in person.lower().split())


def _quote(notes: List[str]) -> str:
    text = " ".join("; ".join(notes).split())
    return "“" + (text if len(text) <= 90 else text[:90].rsplit(" ", 1)[0] + "…") + "”"


def _names(x: List[str]) -> str:
    return x[0] if len(x) == 1 else ", ".join(x[:-1]) + " and " + x[-1]


def _at(play: dict) -> str:
    return play["dates"] + (f" ({play['service']})" if play["service"] else "")


def _key(play: dict) -> str:
    return play["key"] or "no key given"


def _patient(ask):
    """Ask Planning Center, waiting when it says that was too much at once."""
    for tries in range(4):
        try:
            return ask()
        except urllib.error.HTTPError as e:
            if e.code != 429 or tries == 3:
                raise
            try:
                wait = float((e.headers or {}).get("Retry-After") or 5)
            except ValueError:
                wait = 5
            time.sleep(min(20, max(0, wait)))


def _before(client: pc.Client, kind: str, until: str) -> List[pc.Plan]:
    """A kind of service's plans up to a time, kept a while: a question after the first needn't ask again."""
    k = (kind, until[:10])
    if k not in _PLANS or time.time() - _PLANS[k][0] > KEEP:
        _PLANS[k] = (time.time(), _patient(lambda: pc.plans_before(client, kind, until)))
    return _PLANS[k][1]


def _team(client: pc.Client, play: dict) -> List[dict]:
    return _once("team", _TEAM, play["plan_id"], play["sort"], lambda: pc.plan_team(client, play["service_type_id"], play["plan_id"]))


def _tag(x: dict, title: str) -> Optional[bool]:
    """Whether an item is this song's tag, by its name, its arrangement's or a note: False for the song itself, None for another song.
    A tag can also be in another song's item, such as "Morning Road (Hail tag)"."""
    if x["mine"]:
        return any(TAG.search(t) for t in (x["item"], x["arrangement"])) or any(ONLY_TAG.match(t) for _, t in x["notes"])
    return True if any(re.search(rf"(?<!\w){re.escape(title)}\W+tag\b", t, re.I) for t in (x["item"], x["arrangement"])) else None


def _plays(client: pc.Client, title: str, ids: List[str], names: Dict[str, str], until: str, step, seen: dict) -> Iterator[dict]:
    """The services up to a time with this song, latest first. `names`: the kinds of service to read, by id. Planning Center only lists a song's services
    to come, so this reads the past ones themselves. `seen` is told how many were read and how far back."""
    from .cli import _loose_key
    step("Looking through past services", instead=True)

    def read(p: pc.Plan) -> List[dict]:
        return songs_in_plan(client, p.service_type_id, p.id, p.sort_date)
    with ThreadPoolExecutor(AT_ONCE) as pool:
        plans = sorted((p for some in pool.map(lambda t: _before(client, t, until), names) for p in some), key=lambda p: p.sort_date, reverse=True)[:LOOK]
        for i in range(0, len(plans), AT_ONCE):
            some = plans[i:i + AT_ONCE]
            if any(p.id not in _READ for p in some):
                if seen.get("n", 0) >= seen.get("until", LOOK):
                    return
                step(f"Looking through past services, back to {some[-1].dates}", instead=True)
            for p, found in zip(some, list(pool.map(read, some))):
                seen.update(n=seen.get("n", 0) + 1, back=p.dates)
                for x in found:
                    tag = _tag(dict(x, mine=x["song_id"] in ids or _loose_key(x["title"]) == _loose_key(title)), title)
                    if tag is not None:
                        yield {**x, "tag": tag, "service_type_id": p.service_type_id, "plan_id": p.id, "dates": p.dates, "sort": p.sort_date, "service": names.get(p.service_type_id, "")}


class _Kept:
    """A generator that can be gone through more than once, reading only what's new."""

    def __init__(self, source: Iterator[dict]):
        self.source, self.have = source, []
        self.seen: dict = {}            # what _plays was given: its "until" is how many services may be read

    def __iter__(self) -> Iterator[dict]:
        i = 0
        while True:
            if i == len(self.have):
                more = next(self.source, None)
                if more is None:
                    return
                self.have.append(more)
            yield self.have[i]
            i += 1


def last_played(asked: str, person: str = "", text: str = "", near: Optional[List[str]] = None, step=lambda *a, **k: None,
                client: Optional[pc.Client] = None, here: str = "", before: str = "", told: Optional[dict] = None) -> str:
    """The answer, in words. `here`: the kind of service they're in, by id or name. "Last time" means there, unless they name
    another; a person may have sung it at any. When the last time was only a tag, the last full one too.
    `before`: only services before this time. `told` is given what a question after this one goes on from."""
    remember()
    try:
        return _last_played(asked, person, text, near or [], step, client or pc.Client(), here, before, {} if told is None else told)
    finally:
        keep()


def _last_played(asked: str, person: str, text: str, near: List[str], step, client: pc.Client, here: str, before: str, told: dict) -> str:
    step("Looking in Planning Center")
    person = " ".join(str(person or "").split())[:60]
    title, ids = find(_songs(client), asked, text, near)
    now, seen, first = datetime.datetime.now(datetime.timezone.utc), {}, ""
    names = {t.id: t.name for t in pc.service_types(client)}
    some = {} if ANYWHERE.search(text) else {i: n for i, n in names.items() if n and re.search(rf"(?<!\w){re.escape(n)}(?!\w)", text, re.I)}
    if not some and not person and not ANYWHERE.search(text):
        some = {i: n for i, n in names.items() if here and here.lower() in (i, n.lower())}

    def look(kinds: Dict[str, str], until: str, seen: dict) -> _Kept:
        out = _Kept(p for p in _plays(client, title, ids, kinds, until, step, seen) if not before or p["sort"] < before)
        out.seen = seen
        return out
    told.update(title=title, person=person, here="*" if ANYWHERE.search(text) else next(iter(some)) if len(some) == 1 else here)
    until = f"{now:%Y-%m-%dT%H:%M:%SZ}"
    plays = look(some or names, until, seen)
    if some and next(iter(plays), None) is None:        # never there: say so, and look at the others
        first = (f"I didn’t find {title} in {_names(list(some.values()))}"
                 + (f", back to {seen['back']}" if seen.get("back") else "") + ". In your other services: ")
        plays = look(names, until, seen := {})
    if next(iter(plays), None) is None:                 # longer ago than that: from its last date, when Planning Center gives one
        last = max((x["last"][:10] for x in _songs(client) if x["id"] in ids), default="")
        if last and last < f"{now:%Y-%m-%d}":
            plays = look(names, last + "T23:59:59Z", {})
    if next(iter(plays), None) is None and before:
        return f"I didn’t find {title} before that in the services I looked through."
    if next(iter(plays), None) is None:
        return (f"I didn’t find {title} in " + (f"your last {seen['n']} services, back to {seen['back']}." if seen.get("n", 0) > 1 else "any past service I can see in Planning Center."))
    found: List[Tuple[dict, str]] = []
    said = _worded(client, title, person, plays, told, first, found)
    step("Putting the answer together")
    told["shown"] = _shown(client, title, person, plays, found, said, first, bool(some) and not first, bool(before), step)
    return said


def _worded(client: pc.Client, title: str, person: str, plays, told: dict, first: str, found: list) -> str:
    """All of the answer in words. `found` is given the plays it goes by, each with how: last, noted, scheduled or "" (not this person)."""
    said, tag = _answer(client, title, person, plays, told, found)
    said = first + (said[0].lower() + said[1:] if first and said.startswith("You ") else said)
    if tag:
        full = [p for p in plays if not p["tag"]] if person else next(([p] for p in plays if not p["tag"]), [])
        if not full:
            return said + " I didn’t find the full song in the services I looked through."
        if person:
            more = _answer(client, title, person, full, told, found)[0]
            return said + " For the full song: " + more
        p = full[0]
        told["at"] = p["sort"]
        found.append((p, "last"))
        said += f" The last full one was {_at(p)}, {_in_key(p)}." + _same_day(p, plays) + _led(client, p)
    return said


def _in_key(play: dict) -> str:
    return f"in {play['key']}" if play["key"] else "with no key given"


def _same_day(play: dict, plays) -> str:
    """The other services that had it that day, as their key can differ."""
    out = []
    for q in plays:
        if q["dates"] == play["dates"]:
            if q["plan_id"] != play["plan_id"] and q["tag"] == play["tag"]:
                out.append(f"{q['service'] or 'another service'} {_in_key(q)}")
        elif play in plays.have[:plays.have.index(q)]:
            break
    return f" The same day, {_names(list(dict.fromkeys(out)))}." if out else ""


def _leads(play: dict, team: List[dict]) -> List[str]:
    return [t for c, t in play["notes"] if LEADS.search(c) or LEADS.search(t) or any(_in(m["name"], t) for m in team if SINGS.search(m["position"]))]


def _led(client: pc.Client, play: dict) -> str:
    team = _team(client, play)
    leads, singing = _leads(play, team), list(dict.fromkeys(m["name"] for m in team if SINGS.search(m["position"])))
    return (f" The song’s note says {_quote(leads)}." if leads else
            f" No note says who led it. Scheduled to sing: {_names(singing)}." if singing else " Planning Center doesn’t say who led it.")


def _answer(client: pc.Client, title: str, person: str, plays, told: dict, found: list) -> Tuple[str, bool]:
    """(what the latest of these plays says, whether that one was only a tag). With a person, the latest they led."""
    maybe, tag, until, looked = "", False, PLANS, []
    for n, p in enumerate(plays):
        if n >= until:
            break
        looked.append(p)
        as_tag = ", as a tag" if p["tag"] else ""
        if not maybe:
            told["at"] = p["sort"]
        if not person:
            found.append((p, "last"))
            return f"You last played {title} on {_at(p)}{as_tag}, {_in_key(p)}." + _same_day(p, plays) + _led(client, p), p["tag"]
        mine = [t for _, t in p["notes"] if _in(person, t)]
        if mine:
            sure = f"{_key(p)}, on {_at(p)}{as_tag}. The song’s note says {_quote(mine)}."
            told["at"] = p["sort"]
            found.append((p, "noted"))
            return (maybe + f" The last time a note names {person}: {sure}", tag and p["tag"]) if maybe else (sure[0].upper() + sure[1:], p["tag"])
        if maybe:
            continue
        team = _team(client, p)
        if _leads(p, team):                             # someone else led it
            continue
        as_ = list(dict.fromkeys(m["position"] for m in team if _is(person, m["name"])))
        if as_:
            maybe = f"Probably {_key(p)}, on {_at(p)}{as_tag}. {person} was scheduled" \
                    + (f" for {_names([a for a in as_ if a])}" if any(as_) else "") + " that day, but no note says who led the song."
            found.append((p, "scheduled"))
            tag, until = p["tag"], n + 1 + FURTHER
    if maybe:
        return maybe, tag
    last = looked[0]
    told["at"] = last["sort"]
    found.append((last, ""))
    return (f"I didn’t find {person} with {title}, in its notes or on the schedule. I looked at the last "
            + ("time" if len(looked) == 1 else f"{len(looked)} times") + f" it was played, back to {looked[-1]['dates']}. "
            f"The latest was {_at(last)}{', as a tag' if last['tag'] else ''}, {_in_key(last)}."), False


# ---- the same answer to look at: one short line, and a table of the last few times ------------------

NAMES = re.compile(r"((?:[^\W\d_]+(?:\s*[,&/+]\s*|\s+and\s+))*[^\W\d_]+)\s+(?:leads?|leading|led)\b", re.I)
JOIN = re.compile(r"\band\b|[\s,&/+.;:]+", re.I)


def leader(notes: List[Tuple[str, str]], team: List[dict]) -> Tuple[str, bool]:
    """(who led a song by its notes, whether a note says so or only names them). ("", False) when none does."""
    firsts = list(dict.fromkeys(m["name"].split()[0] for m in team if m["name"].split() and SINGS.search(m["position"])))
    maybe = ""
    for about, text in notes:
        says = bool(LEADS.search(about) or LEADS.search(text))
        by = NAMES.search(text)
        named = [n for n in firsts if by and _in(n, by.group(1))] or [n for n in firsts if _in(n, text)]
        if named:
            if says or not JOIN.sub("", re.sub("|".join(rf"(?<!\w){re.escape(w)}(?!\w)" for m in team for w in m["name"].split()), " ", text, flags=re.I)):
                return _names(named), True
            maybe = maybe or _names(named)
        elif LEADS.search(about) and len(text.split()) <= 3:
            return text, True
        elif by and not team:
            return by.group(1)[0].upper() + by.group(1)[1:], True
    return maybe, False


def day(dates: str, sort: str, short: bool = False) -> str:
    """A service's dates as they're said, with the year only when it's a while ago: "October 3 & 4", or "Oct 3 & 4"."""
    if sort[:10] > f"{datetime.date.today() - datetime.timedelta(days=330):%Y-%m-%d}":
        dates = re.sub(r",?\s+\d{4}$", "", dates)
    return re.sub(r"\b(Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]+", r"\1", dates) if short else dates


def _times(client: pc.Client, person: str, plays, sure: dict) -> List[dict]:
    """The plays for the table, latest first: with a person, the ones a note gives them or that they were scheduled for with no note."""
    plays.seen["until"] = plays.seen.get("n", 0) + WORTH
    out: List[dict] = []
    try:
        for n, p in enumerate(plays):
            if n >= PLANS:
                break
            if person and p is not sure:
                notes = [t for _, t in p["notes"]]
                if not any(_in(person, t) for t in notes):
                    team = _team(client, p)
                    if _leads(p, team) or not any(_is(person, m["name"]) for m in team):
                        continue
            out.append(p)
            if len(out) == FIRST:
                plays.seen["until"] = 0                 # more only if they're here already
            if len(out) == ROWS:
                break
        with ThreadPoolExecutor(AT_ONCE) as pool:       # who's scheduled, for the ones with a note that may name someone
            list(pool.map(lambda p: _team(client, p), [p for p in out if p["notes"]]))
    except (OSError, urllib.error.HTTPError):           # the answer itself is known: fewer rows will do
        pass
    return out


def _shown(client: pc.Client, title: str, person: str, plays, found: list, said: str, first: str, there: bool, earlier: bool, step) -> dict:
    """{"line", "table"}. `there`: only the kind of service they mean was looked at, so its name needn't be said."""
    p, how = found[0]
    lead = lambda x: leader(x["notes"], _TEAM.get(x["plan_id"], []))
    on = lambda x: day(x["dates"], x["sort"]) + (f" ({x['service']})" if x["service"] and not there else "")
    who, sure = lead(p)
    key, tag = f" {_in_key(p)}" if p["key"] else "", ", as a tag" if p["tag"] else ""
    if how == "last":
        line = f"{who} led {title}{key} on {on(p)}{tag}." if sure else f"You {'' if earlier else 'last '}played {title}{key} on {on(p)}{tag}."
        line = f"Before that, {line[0].lower() + line[1:] if line.startswith('You ') else line}" if earlier else line
        full = next((x for x, _ in found[1:]), None)
        if full:
            line += f" The last full one was {on(full)}, {_in_key(full)}."
        elif p["tag"]:
            line += " I didn’t find the full song in the services I looked through."
    elif how == "noted":
        line = f"{person} led {title}{key} on {on(p)}{tag}." if sure and _in(person, who) else f"A note names {person} with {title} on {on(p)}{tag}, {_in_key(p)}."
    elif how == "scheduled":
        line = f"Probably {_key(p)}, on {on(p)}{tag}. {person} was scheduled, but no note says who led."
    else:
        line = said
    if person and how:
        again = next(((x, h) for x, h in found[1:] if h), None)
        if again:
            x = again[0]
            line += (f" For the full song: {'probably ' if again[1] == 'scheduled' else ''}{_key(x)}, on {on(x)}." if p["tag"] and not x["tag"] else f" A note names {person} on {on(x)}, {_in_key(x)}.")
    if first and line is not said:
        line = first + (line[0].lower() + line[1:] if line.startswith("You ") else line)
    rows = _times(client, person if how else "", plays, p)
    if p not in rows:
        rows = [p, *rows]
    kinds = len({x["service"] for x in rows}) > 1

    def row(x: dict) -> List[str]:
        names, yes = lead(x)
        return [day(x["dates"], x["sort"], True) + (f" · {x['service']}" if kinds and x["service"] else ""), names if yes else f"A note names {names}" if names else "Not noted",
                x["key"] or "Not given", "Tag" if x["tag"] else re.sub(r"\s+arrangement$", "", x["arrangement"], flags=re.I) or "Not given"]
    about = _leads(p, _TEAM.get(p["plan_id"], []))
    singing = list(dict.fromkeys(m["name"] for m in _TEAM.get(p["plan_id"], []) if SINGS.search(m["position"])))
    note = (f"The song’s note on {day(p['dates'], p['sort'])}: {_quote(about)}" if about else
            f"No note says who led it on {day(p['dates'], p['sort'])}. Scheduled to sing: {_names(singing)}." if singing else "")
    return {"line": line, "table": {"head": ["When", "Led by", "Key", "Arrangement"], "rows": [row(x) for x in rows], "on": next(i for i, x in enumerate(rows) if x is p),
                                    "first": FIRST, "of": "times", "note": note}}
