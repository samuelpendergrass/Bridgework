"""Song lyrics as text: imported from Planning Center, mapped to sections, edited.

Planning Center's arrangement `lyrics` field is plain text with section
headings in capitals (VERSE 1, PRE-CHORUS 2 ...). We split it into blocks, make
slides for each version (1 Line: one line per slide; 2 Line: pairs of lines),
and map every section of the song to a block by name. The editor can then
split, merge and edit slides, add text, and change the mapping.

Stored under "text" in <song>/Tracks Builder/lyrics.json, next to any timing.
"""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

from . import song_import as si
from .arrange import normalize

VERSIONS = ("1 Line", "2 Line")
HEADING = re.compile(r"[A-Z][A-Z0-9 \-/()']{1,30}")
SECTION_WORD = re.compile(r"(verse|chorus|pre[- ]?chorus|bridge|tag|refrain|intro|outro|ending|interlude|"
                          r"instrumental|vamp|turnaround|hook|breakdown|post[- ]?chorus|channel|coda)"
                          r"( ?\d+[a-z]?)?$", re.I)


CHORD = re.compile(r"\(?[A-G][#b]?(m|maj|min|dim|aug|sus|add|M)?\d*(sus\d*|add\d+|maj\d*|[#b]\d+)*(/[A-G][#b]?)?\)?$")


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
    t = line.strip()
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


def parse_lyrics(text: str) -> List[Block]:
    """Blocks by heading (VERSE 1, [Chorus], Bridge:); lines before any heading
    go in an untitled block. In a text file, blank lines inside a section mark
    the 2-line slides when every paragraph is one or two lines."""
    blocks: List[Block] = []
    paragraphs: List[List[List[str]]] = []
    for raw in text.splitlines():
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
    for b, paras in zip(blocks, paragraphs):
        if not b.lines:                       # INTRO / INSTRUMENTAL headings have no words
            continue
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
    return mapping


# --- storage (shared lyrics.json) ----------------------------------------------------

def _path(song: si.Song) -> Path:
    return Path(song.folder) / si.OUTPUT_FOLDER / "lyrics.json"


def load(song: si.Song) -> Optional[LyricText]:
    p = _path(song)
    if not p.exists():
        return None
    t = json.loads(p.read_text(encoding="utf-8")).get("text")
    if not t:
        return None
    return LyricText(t["source"], [Block(**b) for b in t["blocks"]], t["mapping"], t.get("edited", False))


def save(song: si.Song, text: LyricText) -> Path:
    p = _path(song)
    p.parent.mkdir(parents=True, exist_ok=True)
    data = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {"song": song.title, "versions": []}
    data["sections"] = [{"name": n, "start": a, "end": b} for n, a, b in si.source_sections(song)]
    data["text"] = {"source": text.source, "edited": text.edited, "mapping": text.mapping,
                    "blocks": [asdict(b) for b in text.blocks]}
    p.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    return p


def import_text(song: si.Song, lyrics: str, source: str, force: bool = False) -> LyricText:
    """New text (Planning Center or a text file). Keeps an edited version unless forced."""
    return import_blocks(song, parse_lyrics(lyrics), source, force)


def import_blocks(song: si.Song, blocks: List[Block], source: str, force: bool = False) -> LyricText:
    old = load(song)
    if old and old.edited and not force:
        return old
    return LyricText(source, blocks, auto_map(song, blocks))
