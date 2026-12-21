"""Song lyrics as text: imported from Planning Center, mapped to sections, edited.

Planning Center's arrangement `lyrics` field is plain text with section
headings in capitals (VERSE 1, PRE-CHORUS 2 ...). We split it into blocks, make
slides for each version (1 Line: one line per slide; 2 Line: pairs of lines),
and map every section of the song to a block by name. The editor can then
split, merge and edit slides, add text, and change the mapping.

Stored under "text" in <song>/Bridgework/lyrics.json, next to any timing.
"""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

from . import shared
from . import song_import as si
from .arrange import normalize

VERSIONS = ("1 Line", "2 Line")
HEADING = re.compile(r"[A-Z][A-Z0-9 \-/()']{1,30}")
SECTION_WORD = re.compile(r"(verse|chorus|pre[- ]?chorus|bridge|tag|refrain|intro|outro|ending|interlude|"
                          r"instrumental|vamp|turnaround|hook|breakdown|post[- ]?chorus|channel|coda)"
                          r"( ?\d+[a-z]?)?$", re.I)


CHORD = re.compile(r"\(?[A-G][#b]?(m|maj|min|dim|aug|sus|add|M)?\d*(sus\d*|add\d+|maj\d*|[#b]\d+)*(/[A-G][#b]?)?\)?$")


# where SongSelect's text download turns from lyrics into credits
FOOTER = re.compile(r"(CCLI Song\s*#|CCLI License|For use solely with|\u00a9|\(c\)\s*\d{4}|Copyright\b)", re.I)


def clean_line(raw: str) -> str:
    """A lyric line as it should read: chords, ChordPro codes and the breaks a
    chord leaves inside a word ("Ama - zing", "Ama-  zing") removed."""
    line = re.sub(r"\{[^}]*\}", "", raw)                  # {comment: ...} directives
    line = re.sub(r"\[[^\]]*\]", "", line)                # [G] inline chords
    tokens = line.split()
    if tokens and all(CHORD.fullmatch(t) or t in ("|", "/", "-", "x2", "x3", "x4", "%") for t in tokens):
        return ""                                          # a chord-only line
    # syllables spread out under chords: "A - ma - zing", "glo-  ry"
    line = re.sub(r"[\u2010-\u2015\u2212]", "-", line)        # en/em dashes, non-breaking hyphens -> "-"
    split = r"([A-Za-z'\u2019]+)(?:\s*-+\s+|\s+-+\s*|-{2,})([a-z][A-Za-z'\u2019]*)"
    line = re.sub(split, _join, line)
    line = re.sub(split, _join, line)
    return re.sub(r"\s{2,}", " ", line).strip()


_WORDS = None


def _words():
    """The Mac's word list (used to tell "glo - ry" from a real dash), if there is one."""
    global _WORDS
    if _WORDS is None:
        try:
            _WORDS = {w.strip().lower() for w in open("/usr/share/dict/words", encoding="utf-8", errors="ignore")}
        except OSError:
            _WORDS = set()
    return _WORDS


def _join(m) -> str:
    a, b = m.group(1), m.group(2)
    words = _words()
    if words and a.lower() in words and b.lower() in words and (a + b).lower() not in words:
        return f"{a} - {b}"            # two real words with a dash between them
    return a + b


def heading(line: str):
    """The section name if this line is a heading: VERSE 1, [Chorus], Bridge:, (Tag)."""
    t = re.sub(r"\s*[\[(]?\s*x\s*\d+\s*[\])]?$", "", line.strip(), flags=re.I) or line.strip()   # "Chorus x2"
    m = re.fullmatch(r"[\[(](.+)[\])]:?", t)
    if m and SECTION_WORD.fullmatch(m.group(1).strip()):
        return m.group(1).strip()
    bare = t.rstrip(":").strip()
    if bare.upper() == bare and HEADING.fullmatch(bare):
        return bare
    if t.endswith(":") and SECTION_WORD.fullmatch(bare):
        return bare
    if SECTION_WORD.fullmatch(bare) and len(bare.split()) <= 3:
        return bare
    return None


@dataclass
class Block:
    name: str                                     # heading as written, e.g. "PRE-CHORUS 1"
    lines: List[str] = field(default_factory=list)
    slides: Dict[str, List[str]] = field(default_factory=dict)   # version -> slide texts ("\n" between lines)


@dataclass
class LyricText:
    source: str
    blocks: List[Block]
    mapping: Dict[str, Optional[str]]             # song section index (as text) -> block name, None = blank
    edited: bool = False
    # Tapped timing, in beats from a section's downbeat. Each lyric section is
    # tapped once and reused wherever the song uses it:
    #   {"blocks": {"<lyric section>": {"offsets": [one per 1-line slide], "section": "<tapped at>",
    #                                   "two": {"<2-line slide>": offset}  (optional: moved by hand)}},
    #    "slides": {"<song section index>": [...]}   (optional per-section override)
    #    "blank":  {"<song section index>": offset}   (optional; blanks default to the downbeat)}
    timing: Dict[str, Dict[str, object]] = field(default_factory=dict)
    # Alternate slides for a lyric section, for a time through that sings it differently:
    #   {"<lyric section>": [{"name": "Last time", "slides": [{"src": <1-line slide it comes from>, "text": "..."}]}]}
    # A slide keeps the timing of the original slide it came from. Which time through plays which
    # version: timing["alt_at"] = {"<song section index>": "<alternate name>"} (default: the original);
    # an arrangement's part can choose too ({"alt": name, or "" for the original}).
    alternates: Dict[str, List[dict]] = field(default_factory=dict)
    # Spanish, one slide for each 1-line slide, with the English it was written for (spanish_lyrics):
    #   {"source": "...", "slides": {"<lyric section>": [{"en", "es", "state", ...}]}}
    spanish: Dict[str, object] = field(default_factory=dict)


ALT_SEP = " · "


def alt_name(parent: str, alt: str) -> str:
    """The alternate's own lyric section name (its ProPresenter group): "BRIDGE B · Last time"."""
    return f"{parent}{ALT_SEP}{alt}"


def clean_alternates(raw, parents) -> Dict[str, List[dict]]:
    """Alternates kept for lyric sections that exist, with names unique per section and slides
    that point at a real slide of the original."""
    out: Dict[str, List[dict]] = {}
    for parent, alts in (raw or {}).items() if isinstance(raw, dict) else []:
        n1 = parents.get(parent)
        if n1 is None or not isinstance(alts, list):
            continue
        seen, keep = set(), []
        for a in alts:
            name = re.sub(r"\s+", " ", str((a or {}).get("name") or "")).strip()[:40]
            if not name or name.lower() in seen or ALT_SEP.strip() in name:
                continue
            seen.add(name.lower())
            slides = []
            for sl in a.get("slides") or []:
                src = sl.get("src") if isinstance(sl, dict) else None
                if isinstance(src, int) and not isinstance(src, bool) and 0 <= src < n1:
                    slides.append({"src": src, "text": str(sl.get("text") or "")[:400]})
            keep.append({"name": name, "slides": slides})
        if keep:
            out[parent] = keep
    return out


def alt_blocks(text: "LyricText") -> List[Block]:
    """Each alternate as a lyric section of its own (1 Line as written; 2 Line its lines in pairs)."""
    out = []
    for parent, alts in (text.alternates or {}).items():
        for a in alts:
            one = [s["text"] for s in a.get("slides") or [] if s.get("text", "").strip()]
            two = ["\n".join(one[i:i + 2]) for i in range(0, len(one), 2)]
            out.append(Block(alt_name(parent, a["name"]), list(one), {"1 Line": one, "2 Line": two}))
    return out


def all_blocks(text: "LyricText") -> List[Block]:
    return list(text.blocks) + alt_blocks(text)


def has_alternates(text: Optional["LyricText"]) -> bool:
    return bool(text is not None and any(text.alternates.values()))


def alt_offsets(text: "LyricText", parent: str, alt: str, one: List[Optional[float]]) -> List[Optional[float]]:
    """An alternate's 1-line offsets, from its original's (`one`), slide by slide."""
    a = next((x for x in text.alternates.get(parent) or [] if x["name"] == alt), None)
    if a is None:
        return []
    return [one[s["src"]] if s["src"] < len(one) else None for s in a["slides"] if s.get("text", "").strip()]


def parse_lyrics(text: str) -> List[Block]:
    """Blocks by heading (VERSE 1, [Chorus], Bridge:); lines before any heading
    go in an untitled block. In a text file, blank lines inside a section mark
    the 2-line slides when every paragraph is one or two lines."""
    blocks: List[Block] = []
    paragraphs: List[List[List[str]]] = []
    raw_lines = text.splitlines()
    for i, raw in enumerate(raw_lines):                  # SongSelect's footer: CCLI number, authors, (c), licence
        if FOOTER.match(raw.strip()):
            raw_lines = raw_lines[:i]
            break
    for raw in raw_lines:
        h = heading(raw)
        if h:
            blocks.append(Block(h.upper()))
            paragraphs.append([[]])
            continue
        line = clean_line(raw)
        if not blocks:
            blocks.append(Block("LYRICS"))
            paragraphs.append([[]])
        if not line:
            if paragraphs[-1][-1]:
                paragraphs[-1].append([])
            continue
        blocks[-1].lines.append(line)
        paragraphs[-1][-1].append(line)
    out = []
    titled = any(b.name != "LYRICS" for b in blocks)
    for b, paras in zip(blocks, paragraphs):
        if not b.lines:                       # INTRO / INSTRUMENTAL headings have no words
            continue
        if titled and b.name == "LYRICS" and len(b.lines) <= 3:
            continue                          # a title / author line above the first heading
        b.slides = default_slides(b.lines)
        paras = [p for p in paras if p]
        if len(paras) > 1 and all(len(p) <= 2 for p in paras):
            b.slides["2 Line"] = ["\n".join(p) for p in paras]
        out.append(b)
    return out


def from_presentation(pres) -> List[Block]:
    """Blocks from a ProPresenter presentation: one per group (blanks skipped).
    Slides with two lines become the 2 Line version (1 Line splits them);
    one-line slides become the 1 Line version (2 Line pairs them)."""
    blocks: List[Block] = []
    for g in pres.groups:
        texts = [pres.cue_text.get(c, "").strip() for c in g.cue_uuids]
        texts = [t for t in texts if t]
        if not texts or normalize(g.name) == "blank":
            continue
        lines = [l.strip() for t in texts for l in t.splitlines() if l.strip()]
        b = Block(g.name.upper(), lines, default_slides(lines))
        if any(len(t.splitlines()) > 1 for t in texts):
            b.slides["2 Line"] = ["\n".join(l.strip() for l in t.splitlines() if l.strip()) for t in texts]
        name, n = b.name, 2
        while any(x.name == b.name for x in blocks):      # repeated group names
            b.name = f"{name} ({n})"
            n += 1
        blocks.append(b)
    return blocks


def default_slides(lines: List[str]) -> Dict[str, List[str]]:
    two = ["\n".join(lines[i:i + 2]) for i in range(0, len(lines), 2)]
    return {"1 Line": list(lines), "2 Line": two}


def _split_name(n: str):
    m = re.match(r"(.*?) ?(\d*)$", normalize(n))
    return m.group(1), int(m.group(2)) if m.group(2) else None


def auto_map(song: si.Song, blocks: List[Block]) -> Dict[str, Optional[str]]:
    """Each song section -> the block with the same name. A numbered section
    ("Chorus 2") takes that number; an unnumbered one takes, for its n-th run
    in the song, block n of that name (the last one if there are fewer)."""
    with_lines = [b for b in blocks if b.lines]
    exact = {normalize(b.name): b.name for b in with_lines}
    by_base: Dict[str, Dict[int, str]] = {}
    for b in with_lines:
        base, num = _split_name(b.name)
        by_base.setdefault(base, {})[num or 1] = b.name

    secs = si.source_sections(song)
    mapping: Dict[str, Optional[str]] = {}
    runs: Dict[str, int] = {}
    prev_base = None
    for i, (name, _, _) in enumerate(secs):
        if si.is_count_in(name):
            continue
        base, num = _split_name(name)
        if base != prev_base:
            runs[base] = runs.get(base, 0) + 1
        prev_base = base
        if normalize(name) in exact:
            mapping[str(i)] = exact[normalize(name)]
        elif base in by_base:
            options = by_base[base]
            want = num or runs[base]
            lower = [k for k in options if k <= want]
            mapping[str(i)] = options[max(lower)] if lower else options[min(options)]
        else:
            mapping[str(i)] = None
    # a lyric section that matched no part by name (the song says "Refrain", the words say
    # "Chorus 2") goes to the unlinked parts of the same kind
    used = {v for v in mapping.values() if v}
    for b in with_lines:
        if b.name in used:
            continue
        kin = _family(_split_name(b.name)[0])
        if not kin:
            continue
        for i, (name, _, _) in enumerate(secs):
            if mapping.get(str(i), 0) is None and _family(_split_name(name)[0]) == kin:
                mapping[str(i)] = b.name
    return mapping


FAMILIES = [{"chorus", "refrain", "hook"}, {"tag", "ending", "outro", "coda"}, {"bridge"}, {"verse"},
            {"pre chorus"}]
# parts that are normally played, not sung
INSTRUMENTAL = re.compile(r"(intro|interlude|instrumental|turnaround|vamp|solo|ending|outro|count|break|band)", re.I)


def _family(base: str):
    return next((i for i, f in enumerate(FAMILIES) if base in f), None)


def link_report(song: si.Song, text: "LyricText") -> str:
    """One line on how well pasted lyrics lined up with the song's parts: what was linked,
    lyric sections that went nowhere, and parts that sing but got no words."""
    secs = [(i, n) for i, (n, _, _) in enumerate(si.source_sections(song)) if not si.is_count_in(n)]
    linked = [n for i, n in secs if text.mapping.get(str(i))]
    used = {v for v in text.mapping.values() if v}
    lost = [b.name for b in text.blocks if b.lines and b.name not in used]
    bare: List[str] = []
    for i, n in secs:
        if not text.mapping.get(str(i)) and not INSTRUMENTAL.search(n) and n not in bare:
            bare.append(n)
    out = [f"Linked {len(linked)} of {len(secs)} parts."]
    if lost:
        out.append("Not placed: " + ", ".join(lost) + ".")
    if bare:
        out.append("No lyrics yet: " + ", ".join(bare) + ".")
    if lost or bare:
        out.append("Click a part in a lyric section's song map to link it.")
    return " ".join(out)


def merge_identical(text: LyricText) -> bool:
    """Lyric sections with the same words (Planning Center's CHORUS 1 and CHORUS 2 when
    they're identical) become one, played everywhere either was and tapped once. The one
    already tapped is kept; same-named ones take their shared name (CHORUS)."""
    def words(b):
        return tuple(re.sub(r"[^a-z0-9]+", " ", t.lower()).strip() for t in b.slides.get("1 Line", []) if t.strip())
    groups: Dict[tuple, List[Block]] = {}
    for b in text.blocks:
        if words(b):
            groups.setdefault(words(b), []).append(b)
    tapped = (text.timing or {}).get("blocks") or {}
    changed = False
    for same in groups.values():
        if len(same) < 2:
            continue
        keep = next((b for b in same if b.name in tapped), same[0])
        for b in same:
            if b is keep:
                continue
            text.blocks.remove(b)
            for k, v in text.mapping.items():
                if v == b.name:
                    text.mapping[k] = keep.name
            for part in ("blocks", "extend"):
                (text.timing.get(part) or {}).pop(b.name, None)
        bases = {re.sub(r"\s*\d+$", "", b.name) for b in same}
        new = bases.pop() if len(bases) == 1 else keep.name
        if new != keep.name and not any(x.name == new for x in text.blocks):
            old, keep.name = keep.name, new
            for k, v in text.mapping.items():
                if v == old:
                    text.mapping[k] = new
            for part in ("blocks", "extend"):
                d = text.timing.get(part) or {}
                if old in d:
                    d[new] = d.pop(old)
        changed = True
    return changed


# --- storage (shared lyrics.json) ----------------------------------------------------

def _path(song: si.Song) -> Path:
    return Path(song.folder) / si.OUTPUT_FOLDER / "lyrics.json"


def load(song: si.Song) -> Optional[LyricText]:
    p = _path(song)
    if not p.exists():
        return None
    t = shared.upgrade(p, json.loads(p.read_text(encoding="utf-8"))).get("text")
    if not t:
        return None
    blocks = [Block(**b) for b in t["blocks"]]
    from . import spanish_lyrics
    return LyricText(t["source"], blocks, t["mapping"], t.get("edited", False), t.get("timing") or {},
                     clean_alternates(t.get("alternates"), {b.name: len(b.slides.get("1 Line") or []) for b in blocks}),
                     spanish_lyrics.clean(t.get("spanish")))


def save(song: si.Song, text: LyricText) -> Path:
    p = _path(song)
    p.parent.mkdir(parents=True, exist_ok=True)
    data = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {"song": song.title, "versions": []}
    data["sections"] = [{"name": n, "start": a, "end": b} for n, a, b in si.source_sections(song)]
    data["text"] = {"source": text.source, "edited": text.edited, "mapping": text.mapping,
                    "blocks": [asdict(b) for b in text.blocks], "timing": text.timing}
    if text.alternates:              # beside the blocks, so an older copy of the app still reads the file
        data["text"]["alternates"] = text.alternates
    from . import spanish_lyrics
    sp = spanish_lyrics.realign(text)
    if sp:
        data["text"]["spanish"] = sp
    shared.write_json(p, data, ensure_ascii=False)
    return p


def import_text(song: si.Song, lyrics: str, source: str, force: bool = False) -> LyricText:
    """New text (Planning Center or a text file). Keeps an edited version unless forced."""
    return import_blocks(song, parse_lyrics(lyrics), source, force)


def import_blocks(song: si.Song, blocks: List[Block], source: str, force: bool = False) -> LyricText:
    old = load(song)
    if old and old.edited and not force:
        return old
    # Spanish stays with the English slides it was written for (spanish_lyrics.realign on save)
    return LyricText(source, blocks, auto_map(song, blocks), spanish=old.spanish if old else {})



# --- timing: from taps to cues ------------------------------------------------------------

def two_line_offsets(block: Block, one: List[float]) -> List[float]:
    """When each 2-line slide changes: at the 1-line slide that starts it, so 2-line
    cues are a subset of 1-line cues. When the 2-line slides are the 1-line lines in
    order, they're matched by position (a repeated line can't be mistaken for an
    earlier one); otherwise by each one's first line."""
    ones = [normalize(t) for t in block.slides.get("1 Line", [])]
    filled = [i for i, t in enumerate(ones) if t]
    twos = [[normalize(l) for l in t.splitlines() if l.strip()] for t in block.slides.get("2 Line", [])]
    if [l for ls in twos for l in ls] == [ones[i] for i in filled]:
        out, at = [], 0
        for ls in twos:
            j = filled[at] if ls and at < len(filled) else None
            out.append(one[j] if j is not None and j < len(one) else (out[-1] if out else None))
            at += len(ls)
        return out
    out, k = [], 0
    for t in block.slides.get("2 Line", []):
        first_line = normalize((t.splitlines() or [""])[0])
        j = next((i for i in range(k, len(ones)) if ones[i] == first_line or
                  (first_line and ones[i].startswith(first_line[:12]))), None)
        if j is None:
            j = min(k, len(one) - 1)
        out.append(one[j] if 0 <= j < len(one) else (out[-1] if out else None))
        k = j + 1
    return out


def default_layout(text: "LyricText") -> str:
    """The layout a song uses unless a service picks another (set in the editor, kept in timing.default_layout):
    Default (1 Line) when none is set or the one set is gone."""
    d = (text.timing or {}).get("default_layout")
    return d if d and d in layout_names(text) else "1 Line"


LAYOUT_CHOICES_DEFAULT = "default"          # a service's pick: each song's own default layout


def valid_layout_choice(v) -> bool:
    """A layout a service (or Settings) may ask for: any name; it's matched per song when it builds."""
    return isinstance(v, str) and 0 < len(v.strip()) <= 40 and v == v.strip() and v.isprintable()


def resolve_layout(text: Optional["LyricText"], version: str) -> str:
    """The layout a song really uses for what a service picked: that layout if the song has it, else the
    song's own default layout ("default" asks for it outright), else Default (1 Line)."""
    if text is None:
        return version if version in VERSIONS else "1 Line"
    if version != LAYOUT_CHOICES_DEFAULT and version in layout_names(text):
        return version
    return default_layout(text)


def layout_groups(block: Block, version: str) -> List[List[int]]:
    """For each slide of a made layout, the chunks (1 Line slides, by index) it is made of: from the chunk
    its first line starts at to the one before the next slide's."""
    ones = [normalize(next((l for l in t.splitlines() if l.strip()), "")) for t in block.slides.get("1 Line", [])]
    texts = block.slides.get(version, [])
    starts, k = [], 0
    for t in texts:
        f = normalize(next((l for l in t.splitlines() if l.strip()), ""))
        j = next((i for i in range(k, len(ones)) if ones[i] and ones[i] == f), None) if f else None
        starts.append(j)
        if j is not None:
            k = j + 1
    out = []
    for n, j in enumerate(starts):
        if j is None:
            out.append([])
            continue
        nxt = next((x for x in starts[n + 1:] if x is not None), len(ones))
        out.append([i for i in range(j, nxt) if ones[i]])
    return out


def own_offsets(text: "LyricText", version: str, block: str, slides: int) -> Optional[List[Optional[float]]]:
    """Cues a made layout keeps for one section of its own (timing["own"][layout][section]["offsets"], beats
    from the section's downbeat, one per slide): None when the section just follows the chunks' timing."""
    o = (((text.timing or {}).get("own") or {}).get(version) or {}).get(block)
    offs = o.get("offsets") if isinstance(o, dict) else None
    return list(offs) if isinstance(offs, list) and len(offs) == slides and any(x is not None for x in offs) else None


def layout_aligned(block: Block, version: str) -> bool:
    """Every slide of the layout starts where a chunk starts, so it can follow the chunks' timing."""
    if version in VERSIONS or not block.slides.get(version):
        return True
    offs = layout_offsets(block, [0.0] * len(block.slides.get("1 Line", [])), version)
    return all(x is not None for t, x in zip(block.slides[version], offs) if t.strip())


def layout_of(block: Block, version: str) -> str:
    """The layout a section shows in `version`: its own, or its 1 Line chunks where it has none (an alternate, or a
    section added after the layout was made)."""
    return version if version in VERSIONS or block.slides.get(version) else "1 Line"


def layout_names(text: "LyricText") -> List[str]:
    """Every slide layout the lyrics have: the built-in 1 Line (the default: the smallest chunks, the ones
    that are tapped) and 2 Line, then the ones made in the editor, in the order they were made."""
    names = list(VERSIONS)
    for b in text.blocks:
        for k in b.slides:
            if k not in names:
                names.append(k)
    return names


def layout_offsets(block: Block, one: List[float], version: str) -> List[Optional[float]]:
    """When each slide of a layout changes. 2 Line keeps its own rules (above). Any other layout puts
    its lines together however it likes, and a slide shows when the chunk its first line comes from was
    tapped, so a layout is never tapped again. A slide that doesn't start at a chunk (its words were
    changed, or it begins mid-chunk) has no time: None, so it isn't exported until it is timed."""
    if version == "2 Line":
        return two_line_offsets(block, one)

    def first(t: str) -> str:
        return normalize(next((l for l in t.splitlines() if l.strip()), ""))
    chunks = [first(t) for t in block.slides.get("1 Line", [])]
    out: List[Optional[float]] = []
    k = 0
    for t in block.slides.get(version, []):
        f = first(t)
        j = next((i for i in range(k, len(chunks)) if chunks[i] and chunks[i] == f), None) if f else None
        if j is None or j >= len(one):
            out.append(None)
            continue
        out.append(one[j])
        k = j + 1
    return out


@dataclass
class Step:
    """One slide change in an arrangement: a lyric slide or a blank."""
    time: float                    # beats from the arrangement's start
    block: Optional[str]           # lyric section (block) name; None = blank
    slide: int                     # slide number within the block
    text: str


# a slide in a section that's cut short must be on screen at least this long. In seconds, so
# slow songs need fewer beats than fast ones: 66 bpm ≈ 1.3 beats, 100 bpm = 2 beats (half a bar).
MIN_SHOW_SECONDS = 1.2


def needs_blank(song: si.Song, p) -> bool:
    return (p.src_end - p.src_start) > song.numerator


def steps(song: si.Song, text: LyricText, placements, version: str) -> Optional[List[Step]]:
    """Every slide change of an arrangement, in order, from the tapped timing.
    None if a section with lyrics hasn't been tapped (or its slides changed)."""
    version = resolve_layout(text, version)
    text = with_rules(text, rules_for(song))
    secs = si.source_sections(song)
    starts = {round(a, 6): i for i, (_, a, _) in enumerate(secs)}
    blocks = {b.name: b for b in all_blocks(text)}
    taps = text.timing.get("slides", {})
    by_block = text.timing.get("blocks", {})
    blanks = text.timing.get("blank", {})
    extend = text.timing.get("extend", {}) or {}          # bars a lyric section runs on (or stops short), in beats
    alt_at = text.timing.get("alt_at") or {}
    parent_of = {alt_name(p, a["name"]): (p, a["name"]) for p, alts in text.alternates.items() for a in alts}
    out: List[Step] = [Step(0.0, None, 0, "")]

    def block_at(p):
        idx = si.lyric_section(p, starts)
        if idx is None:
            return idx, None
        name = text.mapping.get(str(idx))
        # an alternate: the part's own choice ("" = the original), else the default for this time through
        alt = getattr(p, "lyric_alt", None)
        alt = alt_at.get(str(idx)) if alt is None else alt
        if name and alt and alt_name(name, alt) in blocks:
            return idx, blocks[alt_name(name, alt)]
        return idx, blocks.get(name)

    carried = None      # a lyric section whose taps already ran on into this placement
    short = set()       # slides of sections that were cut short
    for n, p in enumerate(placements):
        idx, b = block_at(p)
        if b and b.slides.get("1 Line"):
            if carried == b.name:              # the second of a back-to-back pair: done above
                carried = None
                continue
            if b.name in parent_of:              # an alternate: its original's timing, slide by slide
                par, an = parent_of[b.name]
                pone = taps.get(str(idx)) or (by_block.get(par) or {}).get("offsets") or []
                one = alt_offsets(text, par, an, pone) if pone else None
            else:
                one = taps.get(str(idx)) or (by_block.get(b.name) or {}).get("offsets")
            if not one or len(one) != len(b.slides["1 Line"]):
                return None
            ver = layout_of(b, version)
            own = own_offsets(text, ver, b.name, len(b.slides.get(ver) or [])) if b.name not in parent_of else None
            offs = one if ver == "1 Line" else own if own is not None else layout_offsets(b, one, ver)
            if ver == "2 Line":            # 2-line slides moved by hand in the editor
                for i, x in ((by_block.get(b.name) or {}).get("two") or {}).items():
                    if 0 <= int(i) < len(offs):
                        offs[int(i)] = float(x)
            # taps past the end of the section carry on into the next placement; when that is the
            # same lyrics straight on in the song (two Choruses called separately), it doesn't
            # repeat them
            length = p.src_end - p.src_start
            nxt = placements[n + 1] if n + 1 < len(placements) else None
            runs_on = nxt is not None and abs(nxt.src_start - p.src_end) < 1e-6 and \
                abs(nxt.dst_start - p.dst_end) < 1e-6 and block_at(nxt)[1] is b
            tapped = [x for x in one if x is not None]
            spill = runs_on and bool(tapped) and max(tapped) >= length - 1e-6
            # slides past the section's end (its length as set in the editor) or never tapped are left out
            # a stretch (set in the editor) only runs on over the parts straight after it that have
            # no lyrics of their own, so where this section goes straight into other lyrics it stops
            more, room, last = float(extend.get(b.name, 0.0)), 0.0, (nxt if spill else p)
            for q in placements[n + (2 if spill else 1):]:
                if more <= 0 or abs(q.src_start - last.src_end) > 1e-6 or abs(q.dst_start - last.dst_end) > 1e-6:
                    break
                qb = block_at(q)[1]
                if qb is not None and qb.slides.get("1 Line"):
                    break
                room, last = room + (q.src_end - q.src_start), q
            limit = length + ((nxt.src_end - nxt.src_start) if spill else 0.0) + (min(more, room) if more > 0 else more)
            # a section played shorter than it was tapped (a half-length refrain) cuts its slides off
            # at the end; its last slide may then only flash up before the next section (checked below)
            slides = [(off, t) for off, t in zip(offs, b.slides.get(ver) or []) if t.strip()]
            cut = any(off is not None and off >= limit - 1e-6 for off, _ in slides)
            for k, (off, t) in enumerate(slides):   # empty slides aren't exported (k counts the rest)
                if off is not None and off < limit - 1e-6:
                    out.append(Step(p.dst_start + off, b.name, k, t))
                    if cut:
                        short.add(id(out[-1]))
            carried = b.name if spill else None
        else:
            carried = None
            if needs_blank(song, p) and out[-1].block is not None:
                out.append(Step(p.dst_start + float(blanks.get(str(idx), 0.0) if idx is not None else 0.0),
                                None, 0, ""))
    if out[-1].block is not None and placements:
        out.append(Step(placements[-1].dst_end, None, 0, ""))
    # in a section cut short, a slide the next section's first slide (often a pickup) would follow
    # within MIN_SHOW_SECONDS is left out: the next section's lyrics bring us in, nothing flashes
    min_beats = MIN_SHOW_SECONDS * (song.bpm or 120) / 60
    out = [st for i, st in enumerate(out)
           if id(st) not in short or i + 1 >= len(out) or out[i + 1].time - st.time >= min_beats - 1e-6]
    # read-ahead: show slides a little before the beat they were tapped on
    ahead = float(text.timing.get("read_ahead") or 0.0)
    if ahead:
        for st in out[1:]:
            st.time = max(0.25, st.time - ahead)
    # keep them in order (a pickup can't come before the slide it follows)
    for a, b in zip(out, out[1:]):
        if b.time <= a.time:
            b.time = a.time + 0.25
    return out


def arrangement_sections(step_list: List[Step], text: Optional["LyricText"] = None,
                         version: str = "1 Line") -> list:
    """The ProPresenter arrangement for these steps: one group per run of slides. With the
    lyrics given, a run that isn't the whole section (a half-length refrain, slides past a
    section's end left out) becomes (block, (slide numbers)): a group with just those slides,
    because ProPresenter numbers the cues across every slide of every group in the arrangement."""
    version = resolve_layout(text, version)
    seq: list = []
    runs: List[List[Step]] = []
    for s in step_list:
        if s.block is None:
            seq.append(None)
            runs.append([])
        elif not runs or not runs[-1] or runs[-1][-1].block != s.block or s.slide <= runs[-1][-1].slide:
            seq.append(s.block)
            runs.append([s])
        else:
            runs[-1].append(s)
    if text is None:
        return seq
    count = {b.name: len([t for t in (b.slides.get(layout_of(b, version)) or []) if t.strip()]) for b in all_blocks(text)}
    out = []
    for item, run in zip(seq, runs):
        ks = [st.slide for st in run]
        if item is not None and ks != list(range(count.get(item, len(ks)))):
            item = (item, tuple(ks))
        out.append(item)
    return out


def as_cues(step_list: List[Step], version: str):
    """The steps as song_lyrics cues (for the +LYRICS clips)."""
    from .song_lyrics import Cue, PlacedCue, Version
    v = Version(version, "", version != "1 Line", "tapped")
    return v, [PlacedCue(s.time, Cue(-1, 0.0, s.block or "Blank", "", s.slide, s.text)) for s in step_list]


# ---- text rules: how slide text is tidied on its way into ProPresenter and the Live set -------------------
# Kept in the shared settings (Config/settings.json "lyric_rules", Settings > ProPresenter), for every song:
# {"comma_break": bool, "strip": "?!"}.
def clean_rules(raw) -> dict:
    raw = raw if isinstance(raw, dict) else {}
    chars = "".join(dict.fromkeys(c for c in str(raw.get("strip") or "") if not c.isspace()))[:20]
    return {"comma_break": bool(raw.get("comma_break")), "strip": chars}


def load_rules(config: Path) -> dict:
    from . import layout
    return clean_rules(layout.read_settings(Path(config).parent).get("lyric_rules"))


SNAPS = (1.0, 0.5, 0.25, 0.125)           # the lyric editor's snap, as a fraction of a bar


def clean_snap(v) -> float:
    try:
        v = float(v)
    except (TypeError, ValueError):
        return 0.5
    return v if v in SNAPS else 0.5


def load_snap(config: Path) -> float:
    from . import layout
    return clean_snap(layout.read_settings(Path(config).parent).get("lyric_snap"))


def apply_rule(t: str, rules: dict) -> str:
    """One slide's text with the rules applied: the characters to drop are removed, then a one-line slide with
    exactly one comma breaks there (the comma goes)."""
    chars = rules.get("strip") or ""
    if chars:
        t = "\n".join(re.sub(r"[ \t]{2,}", " ", l.translate({ord(c): None for c in chars})).strip() for l in t.split("\n"))
    if rules.get("comma_break") and "\n" not in t and t.count(",") == 1:
        a, b = t.split(",")
        if a.strip() and b.strip():
            t = a.rstrip() + "\n" + b.lstrip()
    return t


def with_rules(text: "LyricText", rules: dict) -> "LyricText":
    """A copy of the lyrics with the rules applied to every slide (what gets exported); the original is untouched."""
    if not rules or not (rules.get("comma_break") or rules.get("strip")):
        return text
    import copy
    out = copy.deepcopy(text)
    for b in out.blocks:
        for v, sl in list(b.slides.items()):
            b.slides[v] = [apply_rule(t, rules) for t in sl]
        b.lines = [apply_rule(t, rules) for t in b.lines]
    for alts in (out.alternates or {}).values():
        for a in alts:
            for s in a.get("slides") or []:
                if isinstance(s.get("text"), str):
                    s["text"] = apply_rule(s["text"], rules)
    return out


def rules_for(song) -> dict:
    from . import layout
    try:
        return load_rules(layout.config_for_song(Path(song.folder)))
    except OSError:
        return clean_rules({})
