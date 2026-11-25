"""Write a new ProPresenter arrangement that matches a Live cue track exactly.

Given the cues in a Live set (each cue = a slide in the selected ProPresenter
arrangement), we build an arrangement that lists every section in play order,
so the cues can be renumbered 1, 2, 3 ... and ProPresenter's Next slide always
matches the track.

Where the track uses only part of a group (say the first line of a Tag followed
by the last line of a Chorus), we add a new group made of copies of those
slides, so the arrangement still matches line for line.

The original arrangements, groups and slides are left untouched; the new
arrangement is added and selected.
"""
from __future__ import annotations

import re
import uuid as uuidlib
from dataclasses import dataclass
from typing import Dict, List, Sequence, Tuple

from .protobuf import Field, first, parse

_UUID = re.compile(rb"[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}")


def _varint(n: int) -> bytes:
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        if n:
            out.append(b | 0x80)
        else:
            out.append(b)
            return bytes(out)


def encode(fields: Sequence[Field]) -> bytes:
    out = bytearray()
    for f, w, v in fields:
        out += _varint((f << 3) | w)
        if w == 0:
            out += _varint(v)
        elif w == 2:
            out += _varint(len(v)) + v
        else:
            out += v
    return bytes(out)


def _new_uuid() -> str:
    return str(uuidlib.uuid4()).upper()


def _uuid_msg(u: str) -> bytes:
    return encode([(1, 2, u.encode())])


def _uuid_of(msg: bytes) -> str:
    return first(parse(msg), 1).decode()


@dataclass
class Run:
    group_uuid: str
    group_name: str
    cue_uuids: List[str]
    full: bool


@dataclass
class Result:
    pro: bytes
    arrangement_name: str
    arrangement_uuid: str
    sections: List[Tuple[str, int, bool]]  # (group name, slide count, is a new partial group)
    slide_count: int


def rebuild_arrangement(pro: bytes, cue_velocities: Sequence[str], new_name: str) -> Result:
    top = parse(pro)
    selected = _uuid_of(first(top, 10))

    arrangements = [parse(v) for f, _, v in top if f == 11]
    base_arr = next(a for a in arrangements if _uuid_of(first(a, 1)) == selected)
    group_entries: Dict[str, List[Field]] = {}
    for f, _, v in top:
        if f == 12:
            entry = parse(v)
            group_entries[_uuid_of(first(parse(first(entry, 1)), 1))] = entry
    cues_raw: Dict[str, bytes] = {_uuid_of(first(parse(v), 1)): v for f, _, v in top if f == 13}

    def group_name(entry):
        return first(parse(first(entry, 1)), 2).decode()

    def cue_ids(entry):
        return [_uuid_of(v) for f, _, v in entry if f == 2]

    # Every slide position in the selected arrangement: velocity n -> slots[n-1]
    slots = []  # (instance index, group uuid, index in group, group size)
    for gi, (f, _, v) in enumerate((x for x in base_arr if x[0] == 3)):
        gu = _uuid_of(v)
        ids = cue_ids(group_entries[gu])
        for k in range(len(ids)):
            slots.append((gi, gu, k, len(ids)))

    pairs = []
    for vel in cue_velocities:
        n = int(float(vel))
        if not 1 <= n <= len(slots):
            raise ValueError(f"cue velocity {vel} is outside the arrangement ({len(slots)} slides)")
        _, gu, k, _ = slots[n - 1]
        pairs.append((gu, k))
    return rebuild_from_slides(pro, pairs, new_name)


def rebuild_from_slides(pro: bytes, slides: Sequence[Tuple[str, int]], new_name: str) -> Result:
    """Add (and select) an arrangement that lists exactly these slides in this
    order: (group uuid, slide index in group). Whole groups are reused; partial
    runs become new "(part)" groups with copies of those slides."""
    top = parse(pro)
    group_entries: Dict[str, List[Field]] = {}
    for f, _, v in top:
        if f == 12:
            entry = parse(v)
            group_entries[_uuid_of(first(parse(first(entry, 1)), 1))] = entry
    cues_raw: Dict[str, bytes] = {_uuid_of(first(parse(v), 1)): v for f, _, v in top if f == 13}
    arrangements = [parse(v) for f, _, v in top if f == 11]
    selected = _uuid_of(first(top, 10)) if first(top, 10) else None
    base_arr = next((a for a in arrangements if _uuid_of(first(a, 1)) == selected), arrangements[0] if arrangements else None)

    def group_name(entry):
        return first(parse(first(entry, 1)), 2).decode()

    def cue_ids(entry):
        return [_uuid_of(v) for f, _, v in entry if f == 2]

    runs: List[dict] = []
    for gu, k in slides:
        if gu not in group_entries:
            raise ValueError(f"slide group {gu} isn't in this ProPresenter file")
        size = len(cue_ids(group_entries[gu]))
        last = runs[-1] if runs else None
        if last and last["gu"] == gu and k == last["last"] + 1:
            last["last"] = k
        else:
            runs.append({"gu": gu, "first": k, "last": k, "size": size})

    # Turn runs into arrangement groups; consecutive partial runs become one new group
    new_groups: List[bytes] = []
    new_cues: List[bytes] = []
    arrangement_groups: List[str] = []
    sections: List[Tuple[str, int, bool]] = []
    pending: List[dict] = []

    def flush_partial():
        if not pending:
            return
        src = group_entries[pending[0]["gu"]]
        names = []
        for r in pending:
            n = group_name(group_entries[r["gu"]])
            if n not in names:
                names.append(n)
        name = " + ".join(names) + " (part)"
        copied_ids = []
        for r in pending:
            ids = cue_ids(group_entries[r["gu"]])[r["first"]:r["last"] + 1]
            for cid in ids:
                raw = cues_raw[cid]
                mapping: Dict[bytes, bytes] = {}

                def swap(m):
                    old = m.group(0)
                    if old not in mapping:
                        new = _new_uuid().encode()
                        mapping[old] = new if old.isupper() or not old.islower() else new.lower()
                    return mapping[old]

                copy = _UUID.sub(swap, raw)
                copied_ids.append(_uuid_of(first(parse(copy), 1)))
                new_cues.append(copy)
        gid = _new_uuid()
        g = parse(first(src, 1))
        g_fields = [(f, w, _uuid_msg(gid)) if f == 1 else (f, w, name.encode()) if f == 2 else (f, w, v)
                    for f, w, v in g]
        entry = [(1, 2, encode(g_fields))] + [(2, 2, _uuid_msg(c)) for c in copied_ids]
        new_groups.append(encode(entry))
        arrangement_groups.append(gid)
        sections.append((name, len(copied_ids), True))
        pending.clear()

    for r in runs:
        full = r["first"] == 0 and r["last"] == r["size"] - 1
        if full:
            flush_partial()
            arrangement_groups.append(r["gu"])
            sections.append((group_name(group_entries[r["gu"]]), r["size"], False))
        else:
            pending.append(r)
    flush_partial()

    slide_count = sum(s[1] for s in sections)
    if slide_count != len(slides):
        raise AssertionError("internal error: slide count doesn't match cue count")

    arr_id = _new_uuid()
    arr_fields = []
    wrote_groups = False
    if base_arr is None:   # a file with no arrangements yet (straight from CCLI)
        base_arr = [(1, 2, b""), (2, 2, b""), (3, 2, b"")]
    for f, w, v in base_arr:
        if f == 1:
            arr_fields.append((1, 2, _uuid_msg(arr_id)))
        elif f == 2:
            arr_fields.append((2, 2, new_name.encode()))
        elif f == 3:
            if not wrote_groups:
                arr_fields.extend((3, 2, _uuid_msg(g)) for g in arrangement_groups)
                wrote_groups = True
        else:
            arr_fields.append((f, w, v))
    new_arr = encode(arr_fields)

    # Insert the new pieces after the last existing field of each kind; select the new arrangement
    last_index = {f: i for i, (f, _, _) in enumerate(top)}
    if 10 not in last_index or 11 not in last_index:
        raise ValueError("ProPresenter files without an arrangement aren't supported yet")
    out: List[Field] = []
    for i, (f, w, v) in enumerate(top):
        out.append((f, w, _uuid_msg(arr_id)) if f == 10 else (f, w, v))
        if i == last_index.get(11):
            out.append((11, 2, new_arr))
        if i == last_index.get(12):
            out.extend((12, 2, g) for g in new_groups)
        if i == last_index.get(13):
            out.extend((13, 2, c) for c in new_cues)
    return Result(encode(out), new_name, arr_id, sections, slide_count)


def retitle(pro: bytes, name: str) -> bytes:
    """Give a presentation a new name and its own id, so it can sit in the
    ProPresenter library next to the file it was copied from."""
    out = []
    for f, w, v in parse(pro):
        if f == 2:
            v = _uuid_msg(_new_uuid())
        elif f == 3:
            v = name.encode()
        out.append((f, w, v))
    return encode(out)


def blank_presentation(source: bytes, name: str) -> bytes:
    """A one-slide blank presentation (a playlist placeholder), made from the
    blank slide of an existing presentation."""
    top = parse(source)
    groups = {}
    for f, _, v in top:
        if f == 12:
            entry = parse(v)
            groups[first(parse(first(entry, 1)), 2).decode()] = entry
    cues = {_uuid_of(first(parse(v), 1)): v for f, _, v in top if f == 13}
    blank = groups.get("Blank")
    if blank is None:
        raise ValueError("no Blank group to copy")
    cue_id = next(_uuid_of(v) for f, _, v in blank if f == 2)
    raw = cues[cue_id]
    new_cue = _UUID.sub(lambda m: _new_uuid().encode(), raw)
    new_cue_id = _uuid_of(first(parse(new_cue), 1))
    gid, aid = _new_uuid(), _new_uuid()
    g = parse(first(blank, 1))
    g = [(f, w, _uuid_msg(gid)) if f == 1 else (f, w, v) for f, w, v in g]
    group = encode([(1, 2, encode(g)), (2, 2, _uuid_msg(new_cue_id))])
    arr = encode([(1, 2, _uuid_msg(aid)), (2, 2, b"Placeholder"), (3, 2, _uuid_msg(gid))])
    out = []
    for f, w, v in top:
        if f == 2:
            out.append((f, w, _uuid_msg(_new_uuid())))
        elif f == 3:
            out.append((f, w, name.encode()))
        elif f == 10:
            continue
        elif f in (11, 12, 13, 14):
            continue
        else:
            out.append((f, w, v))
        if f == 9:
            out += [(10, 2, _uuid_msg(aid)), (11, 2, arr), (12, 2, group), (13, 2, new_cue)]
    return encode(out)
