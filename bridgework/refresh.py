"""Refreshing a saved service from Planning Center, with a review.

A service keeps the plan as it was last accepted (service.json "plan_items"). The
preview and the build use that copy, not whatever Planning Center says today, so a
change made there after you started work never slips into the set unseen. Reading the
plan again compares the two and lists what's different; you tick the changes to take
and `apply` brings only those into the saved copy. Your own edits (gaps, pads, stops,
key / tempo / arrangement overrides) are kept either way.
"""
from __future__ import annotations

import dataclasses
from typing import Dict, List, Optional

from . import planning_center as pc

# the order they're shown in: key changes first, since they're the common ones
ORDER = ("key", "added", "removed", "arrangement", "title", "bpm", "length", "order")
FIELDS = {"key": ("key",), "arrangement": ("arrangement", "arrangement_id", "sequence"),
          "title": ("title", "song_id"), "bpm": ("bpm", "meter"), "length": ("length",)}


def to_snapshot(items: List[pc.Item]) -> List[dict]:
    return [dataclasses.asdict(i) for i in items]


def from_snapshot(rows) -> Optional[List[pc.Item]]:
    """The saved plan, or None if the service has none (or it can't be read)."""
    if not isinstance(rows, list) or not rows:
        return None
    try:
        return [pc.Item(**{k: v for k, v in r.items() if k in pc.Item.__dataclass_fields__}) for r in rows]
    except (TypeError, AttributeError):
        return None


def _change(kind: str, item: pc.Item, **extra) -> dict:
    return dict({"id": f"{kind}:{item.id}", "kind": kind, "item": item.id, "title": item.title,
                 "song": item.is_song}, **extra)


def diff(base: List[pc.Item], live: List[pc.Item]) -> List[dict]:
    """What Planning Center has now that the saved plan doesn't, as a list of changes."""
    b, l = {i.id: i for i in base}, {i.id: i for i in live}
    out: List[dict] = []
    for it in live:
        if it.id not in b:
            prev = next((x for x in reversed(live[:live.index(it)])), None)
            out.append(_change("added", it, after=prev.title if prev else "", to=it.key, arrangement=it.arrangement))
            continue
        old = b[it.id]
        if old.key != it.key:
            out.append(_change("key", it, **{"from": old.key, "to": it.key}))
        if (old.arrangement, old.sequence) != (it.arrangement, it.sequence):
            out.append(_change("arrangement", it, **{"from": old.arrangement, "to": it.arrangement,
                                                     "from_sequence": old.sequence, "to_sequence": it.sequence}))
        if old.title != it.title:
            out.append(_change("title", it, **{"from": old.title, "to": it.title}))
        if old.bpm != it.bpm:
            out.append(_change("bpm", it, **{"from": old.bpm, "to": it.bpm}))
        if old.length != it.length:
            out.append(_change("length", it, **{"from": old.length, "to": it.length}))
    for it in base:
        if it.id not in l:
            out.append(_change("removed", it))
    common_live = [i.id for i in live if i.id in b]
    common_base = [i.id for i in base if i.id in l]
    if common_live != common_base:
        out.append({"id": "order", "kind": "order", "item": "", "title": "Service order", "song": False})
    out.sort(key=lambda c: ORDER.index(c["kind"]))
    return out


def apply(base: List[pc.Item], live: List[pc.Item], accept) -> List[pc.Item]:
    """The saved plan with only the accepted changes (their ids) taken from `live`."""
    accept = set(accept)
    l = {i.id: i for i in live}
    work = [dataclasses.replace(i, sequence=list(i.sequence)) for i in base
            if f"removed:{i.id}" not in accept or i.id in l]
    for it in work:
        new = l.get(it.id)
        if new is None:
            continue
        for kind, names in FIELDS.items():
            if f"{kind}:{it.id}" in accept:
                for n in names:
                    v = getattr(new, n)
                    setattr(it, n, list(v) if isinstance(v, list) else v)
    if "order" in accept:
        rank = {i.id: n for n, i in enumerate(live)}
        slots = [n for n, i in enumerate(work) if i.id in rank]
        for n, i in zip(slots, sorted((work[n] for n in slots), key=lambda i: rank[i.id])):
            work[n] = i
    have = {i.id for i in work}
    for n, it in enumerate(live):
        if f"added:{it.id}" in accept and it.id not in have:
            prev = next((live[k].id for k in range(n - 1, -1, -1) if live[k].id in have), None)
            at = 0 if prev is None else next(k for k, w in enumerate(work) if w.id == prev) + 1
            work.insert(at, dataclasses.replace(it, sequence=list(it.sequence)))
            have.add(it.id)
    for n, it in enumerate(work, 1):
        it.position = n
    return work
