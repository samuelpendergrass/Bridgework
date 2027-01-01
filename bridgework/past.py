"""When a song was last played, in what key and who led it, looked up in Planning Center for the chat (chat.py). Reads only.

Planning Center has no field for who led a song. The note on the song in that service usually says; without one, all it has
is who was scheduled that day. The answer says which of the two it rests on. Bridgework words it, not the model.
"""
from __future__ import annotations

import datetime
import re
import time
from typing import Dict, List, Optional, Tuple

from . import planning_center as pc

PLANS = 30                         # how many past services to look through for a person
FURTHER = 6                        # how many more, for a note that says so, once they were only scheduled
KEEP = 600                         # seconds the list of songs is kept
SINGS = re.compile(r"voc|voice|sing|lead|worship|choir|bgv|soprano|alto|tenor|harmon", re.I)
LEADS = re.compile(r"\blead|\bled\b", re.I)
_SONGS: dict = {}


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


def last_played(asked: str, person: str = "", text: str = "", near: Optional[List[str]] = None, step=lambda *a, **k: None,
                client: Optional[pc.Client] = None) -> str:
    """The answer, in words."""
    step("Looking in Planning Center")
    client = client or pc.Client()
    person = " ".join(str(person or "").split())[:60]
    title, ids = find(_songs(client), asked, text, near or [])
    now = f"{datetime.datetime.now(datetime.timezone.utc):%Y-%m-%dT%H:%M:%SZ}"
    plays = sorted((p for i in ids for p in pc.song_schedules(client, i) if p["sort_date"] and p["sort_date"] <= now),
                   key=lambda p: p["sort_date"], reverse=True)
    if not plays:
        return f"Planning Center has no past service with {title}."
    maybe, until = None, PLANS
    for n, p in enumerate(plays[:PLANS]):
        if n >= until:
            break
        step(f"Checking {p['dates']}", instead=n > 0)
        key, notes = pc.song_notes(client, p["service_type_id"], p["plan_id"], p["song_id"], p["item_id"])
        p["key"] = key or p["key"]
        said = [t for _, t in notes]
        if person:
            mine = [t for t in said if _in(person, t)]
            if mine:
                sure = f"{_key(p)}, on {_at(p)}. The song’s note says {_quote(mine)}."
                if not maybe:
                    return sure[0].upper() + sure[1:]
                return maybe + f" The last time a note names {person}: {sure}"
            if maybe:
                continue
        team = pc.plan_team(client, p["service_type_id"], p["plan_id"])
        leads = [t for c, t in notes if LEADS.search(c) or LEADS.search(t) or any(_in(m["name"], t) for m in team if SINGS.search(m["position"]))]
        if not person:
            singing = list(dict.fromkeys(m["name"] for m in team if SINGS.search(m["position"])))
            return (f"You last played {title} on {_at(p)}, " + (f"in {p['key']}." if p["key"] else "with no key given.")
                    + (f" The song’s note says {_quote(leads)}." if leads
                       else f" No note says who led it. Scheduled to sing: {_names(singing)}." if singing else " Planning Center doesn’t say who led it."))
        if leads:                                       # someone else led it
            continue
        as_ = list(dict.fromkeys(m["position"] for m in team if _is(person, m["name"])))
        if as_:
            maybe = (f"Probably {p['key']}" if p["key"] else "Probably " + _key(p)) + f", on {_at(p)}. {person} was scheduled" \
                    + (f" for {_names([a for a in as_ if a])}" if any(as_) else "") + " that day, but no note says who led the song."
            until = n + 1 + FURTHER
    if maybe:
        return maybe
    looked = plays[:PLANS]
    last = looked[0]
    return (f"I didn’t find {person} with {title}, in its notes or on the schedule. I looked at the last "
            + ("time" if len(looked) == 1 else f"{len(looked)} times") + f" it was played, back to {looked[-1]['dates']}. "
            f"The latest was {_at(last)}, {'in ' + last['key'] if last['key'] else 'with no key given'}.")
