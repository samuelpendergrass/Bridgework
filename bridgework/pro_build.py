"""Write a ProPresenter presentation from a song's lyrics text.

One .pro holds every layout: each lyric section appears once per layout as a group named for it
("Default Verse 1", "Two Verse 1" ...): Blank first, then all the Default groups, then each layout's.
Arrangements pick the groups in order: "<name> Default" uses the Default groups, "<name> Two" the
groups of the layout called Two.

Slides are copies of a style slide from an existing presentation (font, size,
position, colour), with the words replaced. The style comes from a one-line (Default's) and a
multi-line (every other layout's) .pro: `Tracks/Config/Template/ProPresenter Style (1 Line).pro` and
`(2 Line).pro` (the style files keep those names).
"""
from __future__ import annotations

import re
import uuid as uuidlib
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

from . import shared
from . import lyric_text as lt
from . import song_import as si
from .arrange import normalize
from .pro_write import _UUID, _uuid_msg, _uuid_of, encode
from .propresenter import parse_presentation
from .protobuf import first, parse, try_parse

BLANK = "Blank"


# ProPresenter group colours, until the church picks its own in Settings > Colors. Numbered sections not
# listed use their base colour ("Verse 7" -> Verse).
GROUP_COLORS = {
    "verse": "#3375C6", "verse 1": "#3375C6", "verse 2": "#245894", "verse 3": "#163B62",
    "verse 4": "#2B67AD", "verse 5": "#1D497B", "verse 6": "#0F2C4B",
    "chorus": "#BB274F", "chorus 1": "#BB274F", "chorus 2": "#8C1A3C", "chorus 3": "#5D0E27",
    "chorus 4": "#A42045",
    "bridge": "#6C12C4", "bridge 1": "#6C12C4", "bridge 2": "#510B93", "bridge 3": "#350561",
    "prechorus": "#BC3988", "tag": "#BB3A33",
    "intro": "#B1A840", "ending": "#978F37", "outro": "#7D762C",
    "interlude": "#56B158", "vamp": "#56B158", "turnaround": "#56B158", "instrumental": "#56B158",
    "refrain": "#CC298B",          # not in the defaults; from the Center presentation
    "blank": "#000000",
}


def color_key(name: str) -> str:
    """A section or group name as colours are looked up: "Pre-Chorus (slides 1-2)" -> "prechorus"."""
    n = re.sub(r"\s*\([^)]*\)\s*$", "", name.strip().lower())          # "(slides 1-2)" too
    n = re.sub(r"\bpre[\s-]*chorus", "prechorus", n)
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]", " ", n)).strip()


def pickable_colors() -> Dict[str, str]:
    """The section names Settings > Colors offers, with their built-in colours ("verse" stands for Verse and Verse 1)."""
    return {k: v for k, v in GROUP_COLORS.items() if not k.endswith(" 1")}


def clean_section_colors(raw) -> Dict[str, str]:
    """The church's own section colours (Config/settings.json "section_colors"): only the ones that differ from the
    built-in ones, so a name nobody changed keeps following Bridgework's."""
    raw = raw if isinstance(raw, dict) else {}
    return {k: raw[k].upper() for k, d in pickable_colors().items()
            if isinstance(raw.get(k), str) and re.fullmatch(r"#[0-9A-Fa-f]{6}", raw[k]) and raw[k].upper() != d}


def section_colors(cfg: Optional[dict] = None) -> Dict[str, str]:
    """Every section name's colour, with the church's own (from the shared settings) in place."""
    out = dict(GROUP_COLORS)
    for k, c in clean_section_colors((cfg or {}).get("section_colors")).items():
        out[k] = c
        if f"{k} 1" in out:
            out[f"{k} 1"] = c
    return out


def colors_for(song_folder: Path) -> Dict[str, str]:
    """The colours a song's ProPresenter groups get: its own (song.json "colors"), else the church's, else built in."""
    from . import layout
    own = si.load_settings(song_folder).get("colors") or {}
    out = section_colors(layout.read_settings(layout.config_for_song(song_folder).parent))
    for k in out:                                  # a song's own Chorus is its Chorus 2 as well
        c = own.get(re.sub(r" \d+$", "", k))
        if c:
            out[k] = c
    return {**out, **own}


def group_color(name: str, colors: Optional[dict] = None) -> Optional[str]:
    """The group's colour in `colors` (see colors_for), else the built-in one, by its name or else its base name
    ("Verse 7" -> Verse)."""
    n = color_key(name)
    base = re.sub(r" \d+$", "", n)
    for table in (colors or {}, GROUP_COLORS):
        c = table.get(n) or table.get(base)
        if isinstance(c, str) and re.fullmatch(r"#[0-9A-Fa-f]{6}", c):
            return c.upper()
    return None


def _color_msg(hex_color: str) -> bytes:
    import struct
    r, g, b = (int(hex_color[i:i + 2], 16) / 255 for i in (1, 3, 5))
    return encode([(1, 5, struct.pack("<f", r)), (2, 5, struct.pack("<f", g)),
                   (3, 5, struct.pack("<f", b)), (4, 5, struct.pack("<f", 1.0))])


def _new_uuid() -> str:
    return str(uuidlib.uuid4()).upper()


# --- RTF -------------------------------------------------------------------------------

def _rtf_escape(text: str) -> str:
    out = []
    for ch in text:
        if ch == "\n":
            out.append("\\\n")                     # line break inside the paragraph
        elif ch in "\\{}":
            out.append("\\" + ch)
        elif ord(ch) < 128:
            out.append(ch)
        else:
            try:
                out.append("\\'%02x" % ch.encode("cp1252")[0])
            except UnicodeEncodeError:
                out.append("\\uc0\\u%d " % (ord(ch) if ord(ch) < 32768 else ord(ch) - 65536))
    return "".join(out)


CONTROL_LINE = re.compile(r"(?:\\[a-z]+-?\d* ?)+")
LEADING_CONTROLS = re.compile(r"^(?:\\[a-z]+-?\d* ?)+")


def _replace_rtf_text(rtf: bytes, text: str) -> bytes:
    """Keep the RTF header and formatting, swap the words: everything after the
    \\pard paragraph setup and the formatting line, up to the closing brace."""
    s = rtf.decode("latin-1")
    end = s.rstrip().rfind("}")
    lines = s[:end].split("\n")
    k = next((i for i, l in enumerate(lines) if l.startswith("\\pard")), 0) + 1
    while k < len(lines) and (not lines[k].strip() or CONTROL_LINE.fullmatch(lines[k].strip())):
        k += 1
    lead = LEADING_CONTROLS.match(lines[k]).group(0) if k < len(lines) and LEADING_CONTROLS.match(lines[k]) else ""
    head = "\n".join(lines[:k]) + "\n" + lead
    return (head + _rtf_escape(text) + s[end:]).encode("latin-1")


def _has_words(rtf: bytes) -> bool:
    from .rtf import rtf_to_text
    return bool(rtf_to_text(rtf.decode("latin-1")).strip())


def _utf16_len(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


def _fix_ranges(attrs: bytes, old_len: int, new_len: int) -> bytes:
    """Text attributes in ProPresenter (like ALL CAPS, or the font) apply to a
    character range; a range that covered the whole old text must cover the
    whole new text, or longer slides lose the formatting part-way."""
    out = []
    for f, w, v in parse(attrs):
        if f == 13 and w == 2:
            sub = parse(v)
            rng = first(sub, 1)
            if rng is not None:
                r = parse(rng)
                start = first(r, 1) or 0
                end = first(r, 2)
                if start == 0 and end is not None and end >= old_len:
                    r = [(a, b, new_len) if a == 2 else (a, b, c) for a, b, c in r]
                    sub = [(a, b, encode(r)) if a == 1 else (a, b, c) for a, b, c in sub]
                    v = encode(sub)
        out.append((f, w, v))
    return encode(out)


def _rewrite(buf: bytes, text: str) -> Tuple[bytes, bool]:
    """Replace the words in every text element of a slide (protobuf, recursively),
    keeping its formatting (font, colour, capitalization) over the new text."""
    from .rtf import rtf_to_text
    fields = try_parse(buf)
    if fields is None:
        return buf, False
    changed = False
    lengths = None
    out = []
    for f, w, v in fields:
        if w == 2 and v.startswith(b"{\\rtf1") and _has_words(v):
            lengths = (_utf16_len(rtf_to_text(v.decode("latin-1"))), _utf16_len(text))
            v, changed = _replace_rtf_text(v, text), True
        elif w == 2 and len(v) > 2:
            nv, ch = _rewrite(v, text)
            if ch:
                v, changed = nv, True
        out.append((f, w, v))
    if lengths:
        out = [(f, w, _fix_ranges(v, *lengths)) if f == 3 and w == 2 and try_parse(v) else (f, w, v)
               for f, w, v in out]
    return (encode(out) if changed else buf), changed


# --- style -----------------------------------------------------------------------------

@dataclass
class Style:
    top: list                 # the template presentation's top-level fields
    slide: bytes              # a cue with words
    group: bytes              # a group message (colour etc.)
    blank_group: Optional[bytes]
    blank_slide: Optional[bytes]


def load_style(pro: bytes, want_lines: int) -> Style:
    top = parse(pro)
    pres = parse_presentation(pro)
    cues = {_uuid_of(first(parse(v), 1)): v for f, _, v in top if f == 13}
    groups = {}
    for f, _, v in top:
        if f == 12:
            entry = parse(v)
            groups[_uuid_of(first(parse(first(entry, 1)), 1))] = entry
    slide = group = blank_g = blank_s = None
    for g in pres.groups:
        if normalize(g.name) == "blank" and g.cue_uuids:
            blank_g, blank_s = first(groups[g.uuid], 1), cues[g.cue_uuids[0]]
            continue
        for c in g.cue_uuids:
            lines = [l for l in pres.cue_text.get(c, "").splitlines() if l.strip()]
            if slide is None and lines and (len(lines) >= want_lines or want_lines == 1):
                slide, group = cues[c], first(groups[g.uuid], 1)
            if slide is not None and len(lines) == want_lines and want_lines == 2:
                slide, group = cues[c], first(groups[g.uuid], 1)
                break
    if slide is None:
        raise ValueError("no slide with words to copy the style from")
    return Style(top, slide, group, blank_g, blank_s)


def find_style(library: Path) -> Tuple[Path, Path]:
    """The ProPresenter styles in Tracks/Config/Template. Only there: presentations that happen
    to sit in a song folder are never borrowed as the style."""
    # Song builds pass the song's parent folder, which is an organizing folder inside the
    # Library when the song is filed in one; climb to the Library itself.
    library = next((d for d in [Path(library), *Path(library).parents] if d.name == "Library"), Path(library))
    from . import layout
    folder = layout.template_dir(library.parent)
    t1 = folder / "ProPresenter Style (1 Line).pro"
    t2 = folder / "ProPresenter Style (2 Line).pro"
    missing = [t.name for t in (t1, t2) if not t.exists()]
    if missing:
        raise FileNotFoundError(f"no ProPresenter style: add {' and '.join(repr(m) for m in missing)} to {folder}")
    return t1, t2


# --- building ----------------------------------------------------------------------------

def _copy_slide(template: bytes, text: str) -> Tuple[str, bytes]:
    mapping: Dict[bytes, bytes] = {}

    def swap(m):
        mapping.setdefault(m.group(0), _new_uuid().encode())
        return mapping[m.group(0)]

    cue = _UUID.sub(swap, template)
    cue, _ = _rewrite(cue, text)
    return _uuid_of(first(parse(cue), 1)), cue


def _group(template: bytes, name: str, cue_ids: List[str], colors: Optional[dict] = None, colour_of: str = "") -> Tuple[str, bytes]:
    gid = _new_uuid()
    color = group_color(colour_of or name, colors)
    g = [(f, w, _uuid_msg(gid)) if f == 1 else (f, w, name.encode()) if f == 2 else (f, w, v)
         for f, w, v in parse(template) if not (f == 3 and color)]
    if not any(f == 2 for f, _, _ in g):           # a style group with no name: ProPresenter leaves the field out
        g.insert(next((i + 1 for i, (f, _, _) in enumerate(g) if f == 1), 0), (2, 2, name.encode()))
    if color:
        at = next((i for i, (f, _, _) in enumerate(g) if f > 3), len(g))
        g.insert(at, (3, 2, _color_msg(color)))
    return gid, encode([(1, 2, encode(g))] + [(2, 2, _uuid_msg(c)) for c in cue_ids])


@dataclass
class Arrangement:
    name: str
    sections: List[Optional[str]]      # lyric section names in order; None = blank


def arrangement_for(song: si.Song, text: lt.LyricText, placements: Sequence[si.Placement],
                    name: str) -> Arrangement:
    """The lyric sections in the order an arrangement plays them; a section with
    no lyrics that's too long to keep the last words up gets a blank (lyric_text.needs_blank)."""
    secs = si.source_sections(song)
    starts = {round(a, 6): i for i, (_, a, _) in enumerate(secs)}
    names = {b.name for b in text.blocks}
    order: List[Optional[str]] = []
    for p in placements:
        idx = si.lyric_section(p, starts)
        block = text.mapping.get(str(idx)) if idx is not None else None
        if block in names:
            order.append(block)
        elif lt.needs_blank(song, p) and (not order or order[-1] is not None):
            order.append(None)
    if not order or order[0] is not None:
        order.insert(0, None)               # start on a blank
    if order[-1] is not None:
        order.append(None)                  # and end on one
    return Arrangement(name, order)


def arrangement_label(name: str, version: str = "") -> str:
    """ProPresenter arrangement name: "<arrangement> <layout>" (a name already ending in the layout is kept)."""
    if not version or name.endswith(" " + version):
        return name
    return f"{name} {version}"


def build(title: str, text: lt.LyricText, arrangements: Sequence[Arrangement],
          style1: bytes, style2: bytes, select: str = "", exact: bool = False, colors: Optional[dict] = None) -> bytes:
    """exact: the arrangements' section lists are used as given (from tapped steps).
    Arrangements are named "<name> <layout>"."""
    s1, s2 = load_style(style1, 1), load_style(style2, 2)
    groups: List[bytes] = []
    cues: List[bytes] = []
    gid: Dict[Tuple[str, str], str] = {}

    # every layout's sections in turn ("Default Verse 1" ... "Two Verse 1" ...): its own name is the prefix;
    # Default has the one-line style, the layouts made in the editor the multi-line one
    kinds = {v: ((s1 if v == lt.DEFAULT else s2), v) for v in lt.layout_names(text)}
    for version, (style, prefix) in kinds.items():
        for b in lt.all_blocks(text):          # alternates are groups of their own
            ids = []
            for t in b.slides.get(version) or []:
                if not t.strip():
                    continue
                cid, cue = _copy_slide(style.slide, t)
                ids.append(cid)
                cues.append(cue)
            if ids:
                g, entry = _group(style.group, f"{prefix} {b.name.title()}", ids, colors, b.name)
                gid[(b.name, version)] = g
                groups.append(entry)

    blank_g = blank_s = None
    for style in (s1, s2):
        if style.blank_group:
            blank_g, blank_s = style.blank_group, style.blank_slide
            break
    if blank_g is None:
        blank_g, blank_s = s1.group, s1.slide
    cid, cue = _copy_slide(blank_s, "") if blank_s is not s1.slide else _copy_slide(s1.slide, " ")
    cues.append(cue)
    bg, entry = _group(blank_g, BLANK, [cid])
    groups.insert(0, entry)                 # Blank first

    # part of a section (a half-length refrain): its own group with just those slides, made once
    blocks_by_name = {b.name: b for b in lt.all_blocks(text)}

    def part_group(item, version):
        name, ks = item[0], tuple(item[1])
        if (item, version) in gid:
            return gid[(item, version)]
        b = blocks_by_name.get(name)
        if b is None:
            return None
        style, prefix = kinds[version]
        texts = [t for t in (b.slides.get(version) or []) if t.strip()]
        ids = []
        for k in ks:
            if 0 <= k < len(texts):
                cid, cue = _copy_slide(style.slide, texts[k])
                ids.append(cid)
                cues.append(cue)
        if not ids:
            return None
        runs = f"{ks[0] + 1}–{ks[-1] + 1}" if list(ks) == list(range(ks[0], ks[-1] + 1)) else ", ".join(str(k + 1) for k in ks)
        g, entry = _group(style.group, f"{prefix} {name.title()} (slides {runs})", ids, colors, name)
        gid[(item, version)] = g
        groups.append(entry)
        return g

    arr_msgs, selected = [], None
    for a in arrangements:
        fixed = next((v for v in kinds if a.name.endswith(" " + v)), None)
        for version in ([fixed] if fixed else list(kinds)):
            aid = _new_uuid()
            order = [bg if n is None else part_group(n, version) if isinstance(n, tuple) else gid.get((n, version))
                     for n in a.sections]
            order = [g for g in order if g]
            if version != lt.DEFAULT and not any(g != bg for g in order):
                continue                                   # a made layout with nothing in it
            label = arrangement_label(a.name, version)
            arr_msgs.append(encode([(1, 2, _uuid_msg(aid)), (2, 2, label.encode())]
                                   + [(3, 2, _uuid_msg(g)) for g in order]))
            if selected is None or label == arrangement_label(select):
                selected = aid

    out = []
    for f, w, v in s1.top:
        if f in (10, 11, 12, 13, 14):
            continue
        if f == 2:
            v = _uuid_msg(_new_uuid())
        elif f == 3:
            v = title.encode()
        out.append((f, w, v))
        if f == 9:
            if selected:
                out.append((10, 2, _uuid_msg(selected)))
            out += [(11, 2, a) for a in arr_msgs] + [(12, 2, g) for g in groups] + [(13, 2, c) for c in cues]
    return encode(out)


def arrangements_for_song(song: si.Song, text: lt.LyricText, named_placements, notes) -> List[Arrangement]:
    """ProPresenter arrangements for (name, placements): from the tapped steps when the timing
    is there (the same slides the Live set's cues count), else from the sections."""
    out = []
    for name, placements in named_placements:
        st = {v: lt.steps(song, text, placements, v) for v in lt.layout_names(text)}
        if all(st.get(v) for v in lt.layout_names(text)):
            out += [Arrangement(f"{name} {v}", lt.arrangement_sections(st[v], text, v)) for v in st]
        else:
            out.append(arrangement_for(song, text, placements, name))
    return out


def imported_name(song: si.Song) -> str:
    """The arrangement name for the song as imported (straight through): the
    MultiTracks folder's name, e.g. "Center (Live)-Church Moments-Ab-66.00bpm"."""
    return Path(song.folder).name


def export_song(song: si.Song, library: Path, sequences: Sequence[Tuple[str, Sequence[str]]] = (),
                select: str = "", extra=()) -> Tuple[Path, List[str]]:
    """Write <song>/Bridgework/<title>.pro: both versions, an arrangement named after
    the MultiTracks folder
    (the song in its own order) and one per (name, section order) given."""
    from . import arrange
    text = lt.load(song)
    if not text:
        raise ValueError("this song has no lyrics yet")
    arrs, notes = arrangements_for_song(song, text, [(imported_name(song), si.straight_through(song))], []), []
    for name, seq in sequences:
        try:
            arrs += arrangements_for_song(song, text, [(name, arrange.place(song, list(seq))[0])], notes)
        except arrange.SectionNotFound as e:
            notes.append(f"{name}: {e}")
    arrs += arrangements_for_song(song, text, list(extra), notes)    # (name, placements) not saved with the song
    s1, s2 = find_style(library)
    data = build(song.title, lt.with_rules(text, lt.rules_for(song)), arrs, s1.read_bytes(), s2.read_bytes(), select,
                 colors=colors_for(song.folder))
    out = Path(song.folder) / si.OUTPUT_FOLDER / f"{song.title}.pro"
    out.parent.mkdir(parents=True, exist_ok=True)
    shared.write_bytes(out, data)
    return out, notes
