"""Spanish lyrics that belong to the song: one Spanish slide for each English 1-line slide.

Kept in the song's lyrics.json beside the English (`LyricText.spanish`):

    {"source": "Published: <where it came from>",
     "slides": {"<lyric section>": [{"en": <the English 1-line slide>, "es": "...",
                                     "state": "published" | "translated" | "checked",
                                     "by": "<who checked it>", "at": "<date>"}, ...]}}

A section's list runs beside its 1-line slides (an alternate's beside its own slides). Each entry keeps the
English it was written for, so when slides are added, removed or moved on the English side the Spanish
is put back beside the same English (`realign`).

The Spanish uses the English timing, so nothing is tapped twice. A set with 2 Line lyrics gets 2-line
Spanish slides grouped the way the English 2-line slides group the 1-line ones (`lyric_text.layout_groups`).

Builds add a `Spanish +LYRICS` track (`NAME`): a clip wherever the English lyrics track has one, with the
Spanish as its name and no MIDI notes, so ProPresenter never sees it. SundayBridge shows it on phones.
A slide with no Spanish gets no clip (SundayBridge shows the English there).

Published translations come first: CCLI's licence covers translating a song only when there's no
published version. `match_published` lays a published Spanish song (pasted, a text file or a .pro) over the
English sections; `Translate` (the editor) fills only the empty slides with the local model, and a review
sheet (`review_rows` / `read_review`) lets a Spanish speaker check them.
"""
from __future__ import annotations

import copy
import csv
import io
import re
from datetime import date
from difflib import SequenceMatcher
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

from . import lyric_text as lt
from .arrange import normalize

NAME = "Español +LYRICS"
OLD_NAMES = ("Spanish +LYRICS",)           # what sets built before the rename call the track
STATES = ("published", "translated", "checked")

# Spanish section names -> the English ones the lyrics use
_ES_WORDS = [
    (r"pre[- ]?coro", "PRE-CHORUS"), (r"post[- ]?coro", "POST-CHORUS"), (r"coro|estribillo", "CHORUS"),
    (r"verso|estrofa", "VERSE"), (r"puente", "BRIDGE"), (r"refr[aá]n", "REFRAIN"), (r"intro(?:ducci[oó]n)?", "INTRO"),
    (r"interludio", "INTERLUDE"), (r"final|cierre|coda", "ENDING"), (r"outro", "OUTRO"), (r"tag|etiqueta", "TAG"),
    (r"vamp", "VAMP"), (r"instrumental", "INSTRUMENTAL"),
]
_CREDITS = re.compile(r"(CCLI\b|N[uú]mero de canci[oó]n|Licencia\b|For use solely|Para uso exclusivo|\u00a9|\(c\)\s*\d{4}|Copyright\b|Derechos)", re.I)
_ES_HEADING = re.compile(r"^\s*[\[(]?\s*(" + "|".join(w for w, _ in _ES_WORDS) + r")\s*(\d+[a-z]?)?\s*[\])]?\s*:?"
                         r"\s*(?:[\[(]?\s*x\s*\d+\s*[\])]?)?\s*$", re.I)


# ------------------------------------------------------------------------ storage
def clean(raw) -> dict:
    """What's kept, tidied: unknown states dropped, text on one line."""
    raw = raw if isinstance(raw, dict) else {}
    slides = {}
    for name, xs in (raw.get("slides") or {}).items():
        if not isinstance(xs, list):
            continue
        out = []
        for x in xs:
            x = x if isinstance(x, dict) else {}
            es = re.sub(r"\s+", " ", str(x.get("es") or "")).strip()
            e = {"en": str(x.get("en") or ""), "es": es}
            st = x.get("state")
            if es and st in STATES:
                e["state"] = st
            elif es:
                e["state"] = "translated"
            if es and e.get("state") == "checked":
                for k in ("by", "at"):
                    if x.get(k):
                        e[k] = str(x[k])
            if es and x.get("split"):                  # joined or split to fit the slides: worth a look
                e["split"] = True
            out.append(e)
        if any(e["es"] for e in out):
            slides[str(name)] = out
    res = {"slides": slides}
    if raw.get("source"):
        res["source"] = str(raw["source"])
    return res if slides or res.get("source") else {}


def english_slides(text) -> Dict[str, List[str]]:
    """Each lyric section's English 1-line slides (alternates' slides as written, blanks included)."""
    from . import lyric_text as lt
    out = {b.name: list(b.slides.get(lt.DEFAULT) or []) for b in text.blocks}
    for parent, alts in (text.alternates or {}).items():
        for a in alts:
            out[lt.alt_name(parent, a["name"])] = [s.get("text", "") for s in a.get("slides") or []]
    return out


def _align(en: List[str], old: List[dict]) -> List[dict]:
    """The saved entries put back beside the English slides they were written for."""
    if [normalize(e.get("en", "")) for e in old] == [normalize(t) for t in en]:
        return [dict(e) for e in old]
    out = [{"en": t, "es": ""} for t in en]
    a, b = [normalize(e.get("en", "")) for e in old], [normalize(t) for t in en]
    used = set()
    for blk in SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks():
        for k in range(blk.size):
            out[blk.b + k] = dict(old[blk.a + k], en=en[blk.b + k])
            used.add(blk.a + k)
    # an entry whose English was only reworded (same place, nothing else took it) stays where it was
    for i, e in enumerate(old):
        if i not in used and e.get("es") and i < len(out) and not out[i]["es"] and not any(
                normalize(x.get("en", "")) == b[i] for x in old):
            out[i] = dict(e, en=en[i])
    return out


def realign(text) -> dict:
    """`text.spanish` with every section's list the length of its English slides, in the same order."""
    sp = clean(getattr(text, "spanish", None))
    if not sp:
        return {}
    en = english_slides(text)
    slides = {}
    for name, xs in (sp.get("slides") or {}).items():
        if name in en:
            slides[name] = _align(en[name], xs)
        # a section that's gone keeps nothing (its words went with it)
    return dict(sp, slides={k: v for k, v in slides.items() if any(e["es"] for e in v)})


def status(text) -> dict:
    """How far the Spanish is: slides with English, how many have Spanish, and in which state."""
    sp = realign(text) if text is not None else {}
    out = {"slides": 0, "filled": 0, "published": 0, "translated": 0, "checked": 0, "source": sp.get("source", "")}
    if text is None:
        return out
    for name, en in english_slides(text).items():
        xs = (sp.get("slides") or {}).get(name) or []
        for i, t in enumerate(en):
            if not t.strip():
                continue
            out["slides"] += 1
            e = xs[i] if i < len(xs) else {}
            if e.get("es"):
                out["filled"] += 1
                out[e.get("state", "translated")] += 1
    return out


def needs_check(text) -> bool:
    """Some Spanish is a translation no one has checked yet."""
    return status(text)["translated"] > 0


# ------------------------------------------------------------------------ timing: Spanish beside the English steps
def _es_list(sp: dict, name: str) -> List[str]:
    return [e.get("es", "") for e in (sp.get("slides") or {}).get(name) or []]


def texts_for_steps(song, text, step_list, version: str) -> List[str]:
    """The Spanish for each step of `lyric_text.steps` ('' for a blank, or a slide with no Spanish)."""
    from . import lyric_text as lt
    sp = realign(text)
    if not sp:
        return ["" for _ in step_list]
    ruled = lt.with_rules(text, lt.rules_for(song))
    blocks = {b.name: b for b in lt.all_blocks(ruled)}
    plain = {b.name: b for b in lt.all_blocks(text)}
    alt_src = {}                       # an alternate's 1-line slides as alt_blocks numbers them -> its own slide index
    for parent, alts in (text.alternates or {}).items():
        for a in alts:
            alt_src[lt.alt_name(parent, a["name"])] = [i for i, s in enumerate(a.get("slides") or [])
                                                       if s.get("text", "").strip()]
    out = []
    for st in step_list:
        b = blocks.get(st.block) if st.block else None
        if b is None:
            out.append("")
            continue
        es = _es_list(sp, b.name)
        own = alt_src.get(b.name)

        def one(i):
            i = own[i] if own is not None and i < len(own) else i
            return es[i].strip() if i < len(es) else ""

        ver = lt.layout_of(b, lt.resolve_layout(text, version))
        shown = [i for i, t in enumerate(b.slides.get(ver) or []) if t.strip()]
        if st.slide >= len(shown):
            out.append("")
            continue
        i = shown[st.slide]
        if ver == lt.DEFAULT:
            out.append(one(i))
        else:
            groups = lt.layout_groups(plain.get(b.name, b), ver)
            parts = [one(j) for j in (groups[i] if i < len(groups) else [])]
            out.append("\n".join(p for p in parts if p) if parts and all(parts) else "")
    return out


# ------------------------------------------------------------------------ the Español layout
# The Spanish slides can be a layout of their own, like the English ones: `blocks[].slides["Español"]` holds
# a section's Spanish slides (made of whole chunks' Spanish, or typed by hand), and its own cues are
# `timing.own["Español"]`. A song that has it builds its Spanish track from those slides and cues instead of
# copying the English layout slide for slide.
def has_layout(text) -> bool:
    """The song's Spanish slides have been grouped or timed on their own (not for songs with alternates)."""
    from . import lyric_text as lt
    return text is not None and any(b.slides.get(lt.ES) for b in text.blocks) and not lt.has_alternates(text)


def es_lines(sp: dict, block) -> List[str]:
    """The Spanish for each of a section's Default slides ('' where it has none), in the slides' order."""
    from . import lyric_text as lt
    es = _es_list(sp, block.name)
    n = len(block.slides.get(lt.DEFAULT) or [])
    return [(es[i].strip() if i < len(es) else "") for i in range(n)]


def _join(lines: List[str], idx: Sequence[int]) -> str:
    parts = [lines[j] for j in idx]
    return "\n".join(parts) if parts and all(parts) else ""


def derived_slides(block, lines: List[str], layout: str) -> List[str]:
    """A section's Spanish slides when nobody has grouped them: one for each slide of `layout` (its chunks'
    Spanish together), or one for each Default slide."""
    from . import lyric_text as lt
    if layout == lt.DEFAULT or not block.slides.get(layout):
        return list(lines)
    return [_join(lines, g) for g in lt.layout_groups(block, layout)]


def layout_text(text):
    """A copy of the lyrics for building the Spanish track: every section has its Español slides (the ones
    made by hand, else the Spanish of the song's default layout's slides) and the Spanish for each chunk, so
    `lyric_text.steps(..., "Español")` times them. The original is untouched."""
    import copy
    from . import lyric_text as lt
    sp = realign(text)
    dl = lt.default_layout(text)
    out = copy.copy(text)
    out.blocks = []
    for b in text.blocks:
        nb = lt.Block(b.name, list(b.lines), {k: list(v) for k, v in b.slides.items()})
        lines = es_lines(sp, b)
        nb.slides[lt.ES_CHUNKS] = lines
        if not nb.slides.get(lt.ES):
            nb.slides[lt.ES] = derived_slides(b, lines, dl)
        out.blocks.append(nb)
    return out


def resync_layout(old_lines: Dict[str, List[str]], text) -> None:
    """The Spanish of some chunks was changed (a review sheet, a published version): the Español slides that
    were whole chunks' Spanish take the new words. A slide typed by hand keeps what was typed."""
    from . import lyric_text as lt
    sp = realign(text)
    for b in text.blocks:
        slides = b.slides.get(lt.ES)
        old = old_lines.get(b.name)
        if not slides or old is None:
            continue
        new = es_lines(sp, b)
        if len(old) != len(new) or old == new:
            continue
        groups = lt.layout_groups(b, lt.ES, old)
        if [normalize(_join(old, g)) for g in groups] != [normalize(t) for t in slides]:
            continue                                       # reworded or regrouped by hand: leave it
        b.slides[lt.ES] = [_join(new, g) for g in groups]


def clips(times: Sequence[float], texts: Sequence[str], end: float, offset: float = 0.0, first_id: int = 0,
          rules: Optional[dict] = None, multiline: bool = False) -> List[str]:
    """One clip per step that has Spanish, from its time to the next step's (the English clip's span), no notes."""
    from . import lyric_text as lt, lyrics, song_import as si
    out = []
    for i, (t, es) in enumerate(zip(times, texts)):
        if not es:
            continue
        e = times[i + 1] if i + 1 < len(times) else end
        if e <= t:
            continue
        name = lyrics.clip_name(lt.apply_rule(es, rules or {}), multiline)
        out.append(si._midi_clip(name, t + offset, e + offset, first_id + len(out)))
    return out


def song_clips(song, text, placements, version: str, end: float) -> List[str]:
    """The Spanish track's clips for a song set."""
    from . import lyric_text as lt
    if text is None or not realign(text):
        return []
    if has_layout(text):                                   # its own slides and cues
        st = lt.steps(song, layout_text(text), placements, lt.ES)
        return clips([s.time for s in st], [s.text for s in st], end, multiline=True) if st else []
    st = lt.steps(song, text, placements, version)
    if not st:
        return []
    return clips([s.time for s in st], texts_for_steps(song, text, st, version), end,
                 rules=lt.rules_for(song), multiline=lt.resolve_layout(text, version) != lt.DEFAULT)


# ------------------------------------------------------------------------ a published Spanish version
def _translate_heading(line: str) -> Optional[str]:
    m = _ES_HEADING.match(line)
    if not m:
        return None
    word = m.group(1).lower()
    en = next(e for w, e in _ES_WORDS if re.fullmatch(w, word, re.I))
    return f"{en} {m.group(2).upper()}" if m.group(2) else en


def blocks_from_text(raw: str):
    """A pasted or text-file Spanish song as lyric sections, its section names in English
    (Verso 1 -> VERSE 1, Coro -> CHORUS), each with the name it had."""
    from . import lyric_text as lt
    names: List[str] = []
    lines = []
    raw_lines = raw.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    for i, line in enumerate(raw_lines):        # SongSelect's credits, in English or Spanish
        if _CREDITS.match(line.strip()):
            raw_lines = raw_lines[:i]
            break
    for line in raw_lines:
        h = _translate_heading(line)
        if h:
            names.append(line.strip().strip("[]():").strip())
            lines.append(h)
        else:
            lines.append(line)
    blocks = lt.parse_lyrics("\n".join(lines))
    k = 0
    out = []
    for b in blocks:
        orig = b.name
        if k < len(names) and _base(b.name) != "LYRICS":
            orig = names[k]
            k += 1
        out.append((b, orig))
    return out


def pdf_text(data: bytes) -> str:
    """The words of a PDF (a SongSelect lyrics or chord sheet), read by the Mac's own PDFKit."""
    import subprocess
    import sys
    import tempfile
    if sys.platform != "darwin":
        raise ValueError("PDFs can only be read on a Mac. Copy the words out of it and paste them instead.")
    script = ("ObjC.import('PDFKit');function run(a){const d=$.PDFDocument.alloc.initWithURL($.NSURL.fileURLWithPath(a[0]));"
              "if(!d||d.isNil())return '';const s=d.string;return s.isNil()?'':ObjC.unwrap(s)}")
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "song.pdf"
        path.write_bytes(data)
        r = subprocess.run(["osascript", "-l", "JavaScript", "-e", script, str(path)], capture_output=True, text=True,
                           timeout=60)
    text = r.stdout.strip() if r.returncode == 0 else ""
    if not text:
        raise ValueError("No words could be read from that PDF (it may be a scanned picture). Paste the words instead.")
    return text


def blocks_from_pro(data: bytes):
    from . import lyric_text as lt
    from .propresenter import parse_presentation
    out = []
    for b in lt.from_presentation(parse_presentation(data)):
        orig = b.name
        h = _translate_heading(re.sub(r"\s*\(\d+\)$", "", b.name))
        if h:
            b.name = h
        out.append((b, orig))
    return out


def _base(name: str) -> str:
    return re.sub(r"[\s\d]+[a-z]?$", "", re.sub(r"\s*\(\d+\)$", "", name.upper())).strip()


def _num(name: str) -> Optional[int]:
    m = re.search(r"(\d+)[a-z]?$", re.sub(r"\s*\(\d+\)$", "", name))
    return int(m.group(1)) if m else None


def fit_lines(lines: List[str], n: int) -> Tuple[List[str], List[int]]:
    """`lines` spread over `n` slides: joined where there are more (the shortest neighbours first) or split
    where there are fewer (the longest at a comma, else near its middle). Returns (slides, slides changed)."""
    xs = [l.strip() for l in lines if l.strip()]
    if n <= 0:
        return [], []
    touched = [False] * len(xs)
    while len(xs) > n:
        # the shortest neighbours, a line that carries on into the next (it starts in lower case) first
        k = min(range(len(xs) - 1), key=lambda i: len(xs[i]) + len(xs[i + 1]) - (12 if xs[i + 1][:1].islower() else 0))
        xs[k:k + 2] = [xs[k] + " " + xs[k + 1]]
        touched[k:k + 2] = [True]
    while len(xs) < n and xs:
        k = max(range(len(xs)), key=lambda i: len(xs[i]))
        words = xs[k].split()
        if len(words) < 2:
            break
        comma = [i for i, w in enumerate(words[:-1]) if w.endswith((",", ";"))]
        mid = len(words) / 2
        cut = (min(comma, key=lambda i: abs(i + 1 - mid)) + 1) if comma else int(round(mid))
        cut = min(max(cut, 1), len(words) - 1)
        xs[k:k + 1] = [" ".join(words[:cut]), " ".join(words[cut:])]
        touched[k:k + 1] = [True, True]
    xs += [""] * (n - len(xs))
    touched += [False] * (n - len(touched))
    return xs, [i for i, t in enumerate(touched) if t]


_BREAK_COST = {"line": 0.0, "soft": 0.6, "stop": 0.4, "comma": 1.0, "mid": 6.0}
_SHARE_WEIGHT = 12.0        # a slide 10% off its share of the words costs about as much as a comma break


def fit_words(lines: List[str], english: List[str]) -> Tuple[List[str], List[int]]:
    """The Spanish lines laid over the English slides word by word, for when the two break their lines
    differently. Each slide gets about the same share of the Spanish as its English has of the English
    (by letters), and breaks fall at the end of a Spanish line where they can, else after punctuation, and
    only then inside a line. Returns (one Spanish text per English slide, the slides worth checking: those
    that start or end inside a Spanish line, or join several lines)."""
    words, kinds, line_of = [], [], []
    clean = [l.strip() for l in lines if l.strip()]
    for k, line in enumerate(clean):
        ws = line.split()
        # a line the next one carries on from (it starts in lower case, and this one has no punctuation) is a
        # weaker place to break
        soft = k + 1 < len(clean) and clean[k + 1][:1].islower() and not ws[-1].endswith((".", ",", ";", ":", "!", "?"))
        for j, w in enumerate(ws):
            words.append(w)
            line_of.append(k)
            last = j == len(ws) - 1
            kinds.append(("soft" if soft else "line") if last else "stop" if w.endswith((".", "!", "?", ";", ":")) else
                         "comma" if w.endswith((",", "—", "–")) else "mid")
    n, m = len(english), len(words)
    if n == 0:
        return [], []
    if m == 0:
        return [""] * n, []
    if m < n:                                   # fewer words than slides: one each, the rest empty
        out = words + [""] * (n - m)
        return out, list(range(m))
    en_len = [max(len(normalize(t)), 1) for t in english]
    total_en = float(sum(en_len))
    share = [x / total_en for x in en_len]
    cum = [0]
    for w in words:
        cum.append(cum[-1] + len(w) + 1)
    total_es = float(cum[-1])
    INF = float("inf")
    # best[i][j]: cost of putting the first j words on the first i slides
    best = [[INF] * (m + 1) for _ in range(n + 1)]
    back = [[0] * (m + 1) for _ in range(n + 1)]
    best[0][0] = 0.0
    for i in range(1, n + 1):
        lo, hi = i, m - (n - i)
        for j in range(lo, hi + 1):
            brk = 0.0 if j == m else _BREAK_COST[kinds[j - 1]]
            for k in range(i - 1, j):
                if best[i - 1][k] == INF:
                    continue
                part = (cum[j] - cum[k]) / total_es
                c = best[i - 1][k] + (_SHARE_WEIGHT * (part - share[i - 1])) ** 2 + brk
                if c < best[i][j]:
                    best[i][j], back[i][j] = c, k
    cuts, j = [], m
    for i in range(n, 0, -1):
        k = back[i][j]
        cuts.append((k, j))
        j = k
    cuts.reverse()
    out, check = [], []
    for i, (a, b) in enumerate(cuts):
        out.append(" ".join(words[a:b]))
        starts_mid = a > 0 and kinds[a - 1] not in ("line", "soft")
        ends_mid = kinds[b - 1] not in ("line", "soft")
        if starts_mid or ends_mid or line_of[b - 1] != line_of[a]:
            check.append(i)
    return out, check


# ------------------------------------------------------------------------ matching by meaning
# The Spanish lines are put back into English by the local model (lyric_translate.MlxTranslator.back), and that
# English is compared with ours. It never comes back word for word, so the comparison is on the words that carry
# meaning (stems, no little words), with character trigrams to help where a word is only close.
_STOP = set("""a an the and or but of to in on at for from with by as is are was were be been being am i you he she it we they
me my your his her its our their us them this that these those there here not no so if then than when while who whom what
which will would shall should can could may might do does did done have has had just all every each oh o up out over into
through about like more most very too also yeah""".split())


def _stem(w: str) -> str:
    for suf in ("ing", "ed", "es", "s", "ly"):
        if len(w) > len(suf) + 2 and w.endswith(suf):
            return w[:-len(suf)]
    return w


def _tokens(t: str, stop: bool = True) -> List[str]:
    ws = re.findall(r"[a-z\u00e0-\u00ff']+", t.lower().replace("\u2019", "'"))
    return [_stem(w) for w in ws if (not stop or w not in _STOP) and len(w) > 1]


def _cos(a: Dict[str, float], b: Dict[str, float]) -> float:
    dot = sum(v * b.get(k, 0.0) for k, v in a.items())
    na = sum(v * v for v in a.values()) ** 0.5
    nb = sum(v * v for v in b.values()) ** 0.5
    return dot / (na * nb) if na and nb else 0.0


def similarity(a: str, b: str) -> float:
    """How alike two English texts are in meaning (0 to 1): shared meaningful words, and shared letter runs."""
    ta, tb = _tokens(a), _tokens(b)
    if not ta or not tb:                       # all little words ("You are with me"): compare those instead
        ta, tb = _tokens(a, False), _tokens(b, False)
        if not ta or not tb:
            return 0.0
    wa, wb = {}, {}
    for w in ta:
        wa[w] = wa.get(w, 0.0) + 1
    for w in tb:
        wb[w] = wb.get(w, 0.0) + 1

    def grams(ts):
        g = {}
        for w in ts:
            w = f"^{w}$"
            for i in range(len(w) - 2):
                g[w[i:i + 3]] = g.get(w[i:i + 3], 0.0) + 1
        return g
    return 0.7 * _cos(wa, wb) + 0.3 * _cos(grams(ta), grams(tb))


SURE = 0.3          # a slide matched below this is marked Check split


def fit_by_meaning(lines: List[str], back: Dict[str, str], english: List[str]) -> Optional[Tuple[List[str], List[float]]]:
    """Each English slide gets a run of the Spanish lines (in order, at least one each) whose back-translation
    reads most like it. Returns (Spanish per slide, how alike each is), or None when there are fewer lines than slides."""
    xs = [l.strip() for l in lines if l.strip()]
    n, m = len(english), len(xs)
    if n == 0 or m < n:
        return None
    b = [back.get(l, "") for l in xs]
    INF = float("inf")
    best = [[INF] * (m + 1) for _ in range(n + 1)]
    cut = [[0] * (m + 1) for _ in range(n + 1)]
    best[0][0] = 0.0
    sims: Dict[Tuple[int, int, int], float] = {}
    for i in range(1, n + 1):
        for j in range(i, m - (n - i) + 1):
            for k in range(i - 1, j):
                if best[i - 1][k] == INF:
                    continue
                v = sims.get((i, k, j))
                if v is None:
                    v = sims[(i, k, j)] = similarity(english[i - 1], " ".join(b[k:j]))
                c = best[i - 1][k] + (1.0 - v) + 0.02 * (j - k - 1)
                if c < best[i][j]:
                    best[i][j], cut[i][j] = c, k
    out, scores, j = [], [], m
    for i in range(n, 0, -1):
        k = cut[i][j]
        out.append(" ".join(xs[k:j]))
        scores.append(sims[(i, k, j)])
        j = k
    return out[::-1], scores[::-1]


def _en_slides(b) -> List[str]:
    return [t for t in (b.slides.get(lt.DEFAULT) or []) if t.strip()]


def _meaning_pairs(english, found, back: Dict[str, str]) -> Dict[str, Tuple[object, str, float]]:
    """English section -> (the Spanish section, its name, how alike), by what they say. A same-named
    section is only a tie-break. One Spanish section per English one first, best first; a repeat of one
    (a chorus sung again) may take a section that's already used if they're alike enough."""
    scores = {}
    for e in english:
        et = " ".join(_en_slides(e))
        for k, (b, _o) in enumerate(found):
            bt = " ".join(back.get(l, "") for l in b.lines)
            bonus = (0.12 if _base(b.name) == _base(e.name) else 0.0) + (0.05 if _num(b.name) == _num(e.name) else 0.0)
            scores[(e.name, k)] = (similarity(et, bt), similarity(et, bt) + bonus)
    pairs, used_e, used_f = {}, set(), set()
    for (en, k), (raw, sc) in sorted(scores.items(), key=lambda x: -x[1][1]):
        if en in used_e or k in used_f or sc < 0.2:
            continue
        pairs[en] = (found[k][0], found[k][1], raw)
        used_e.add(en)
        used_f.add(k)
    for e in english:
        if e.name in pairs:
            continue
        k, (raw, sc) = max(((k, scores[(e.name, k)]) for k in range(len(found))), key=lambda x: x[1][1], default=(None, (0, 0)))
        if k is not None and raw >= 0.4:
            pairs[e.name] = (found[k][0], found[k][1], raw)
    return pairs


def _segment(english, lines: List[str], back: Dict[str, str]) -> Optional[Dict[str, Tuple[List[str], float]]]:
    """Spanish with no section names, as one run of lines: cut into the English sections in order (each a
    run of lines that reads most like it)."""
    n, m = len(english), len(lines)
    if n == 0 or m < n:
        return None
    b = [back.get(l, "") for l in lines]
    ens = [" ".join(_en_slides(e)) for e in english]
    INF = float("inf")
    best = [[INF] * (m + 1) for _ in range(n + 1)]
    cut = [[0] * (m + 1) for _ in range(n + 1)]
    best[0][0] = 0.0
    sims: Dict[Tuple[int, int, int], float] = {}
    for i in range(1, n + 1):
        for j in range(i, m - (n - i) + 1):
            for k in range(i - 1, j):
                if best[i - 1][k] == INF:
                    continue
                v = sims.get((i, k, j))
                if v is None:
                    v = sims[(i, k, j)] = similarity(ens[i - 1], " ".join(b[k:j]))
                c = best[i - 1][k] + (1.0 - v)
                if c < best[i][j]:
                    best[i][j], cut[i][j] = c, k
    out, j = {}, m
    for i in range(n, 0, -1):
        k = cut[i][j]
        out[english[i - 1].name] = (lines[k:j], sims[(i, k, j)])
        j = k
    return out


def match_published(text, found, back: Optional[Dict[str, str]] = None) -> dict:
    """Lay a published Spanish song over the song's English lyric sections.

    `found`: [(Block, the name it had)] from `blocks_from_text` / `blocks_from_pdf` / `blocks_from_pro`.
    Without `back`, sections pair by name (VERSE 2 with VERSO 2), then in order within each kind. With `back`
    (the Spanish lines put into English by the local model: {Spanish line: English}) they pair by what they say,
    names only break ties, a song with no section names is cut into the English sections in order, and the lines
    of a section go onto its slides by meaning.
    Lines go onto the 1-line slides in order, spread over them where the counts differ (those slides are listed
    in `check`). Alternates aren't matched: they're short and their own.
    Returns {"slides": {section: [Spanish per 1-line slide]}, "check": {section: [slide indexes]},
             "rows": [{"en", "es", "lines", "slides", "what"}], "unused": [Spanish names not used]}."""
    if back:
        got = _match_meaning(text, found, back)
        if got is not None:
            return got
    return _match_names(text, found)


def _match_meaning(text, found, back: Dict[str, str]) -> Optional[dict]:
    english = [b for b in text.blocks if _en_slides(b)]
    found = [(b, o) for b, o in found if b.lines]
    if not english or not found:
        return None
    headerless = len(found) == 1 and _base(found[0][0].name) == "LYRICS"
    if headerless:
        order = sorted(english, key=lambda e: min((int(k) for k, v in text.mapping.items() if v == e.name and k.isdigit()),
                                                  default=10 ** 6))
        seg = _segment(order, [l.strip() for l in found[0][0].lines if l.strip()], back)
        if seg is None:
            return None
        pairs = {e.name: (lt_block(found[0][0], seg[e.name][0]), "no section names", seg[e.name][1]) for e in english}
    else:
        pairs = _meaning_pairs(english, found, back)
    out, check, rows, used = {}, {}, [], set()
    for e in english:
        one = e.slides.get(lt.DEFAULT) or []
        shown = [i for i, t in enumerate(one) if t.strip()]
        got = pairs.get(e.name)
        if got is None:
            rows.append({"en": e.name, "es": "", "lines": 0, "slides": len(shown), "what": "Not in the Español song"})
            continue
        b, orig, like = got
        used.add(id(b))
        eng = [one[i] for i in shown]
        fit = fit_by_meaning(b.lines, back, eng)
        if fit is not None:
            fitted, sims = fit
            changed = [i for i, v in enumerate(sims) if v < SURE]
        else:
            fitted, changed = fit_words(b.lines, eng)
            sims = []
        es = [""] * len(one)
        for i, l in zip(shown, fitted):
            es[i] = l
        out[e.name] = es
        check[e.name] = [shown[i] for i in changed]
        m, n = len(b.lines), len(shown)
        pct = f"{round(100 * (sum(sims) / len(sims) if sims else like))}% alike"
        what = f"{m} line{'s' * (m != 1)} → {n} slide{'s' * (n != 1)}, {pct}"
        if changed:
            what += f": {len(changed)} to check"
        rows.append({"en": e.name, "es": (orig if headerless else orig).upper(), "lines": m, "slides": n, "what": what})
    unused = [o for b, o in found if id(b) not in used and not headerless]
    return {"slides": out, "check": check, "rows": rows, "unused": unused, "meaning": True}


def lt_block(b, lines: List[str]):
    """A copy of a Spanish section holding just these lines."""
    import copy
    c = copy.copy(b)
    c.lines = list(lines)
    return c


def _match_names(text, found) -> dict:
    """Lay a published Spanish song over the song's English lyric sections.

    `found`: [(Block, the name it had)] from `blocks_from_text` / `blocks_from_pro`. Sections pair by name
    (VERSE 2 with VERSO 2), then in order within each kind (the second CHORUS with the second CORO); an
    English section left over takes the closest one of its kind (a repeated chorus). Lines go onto the
    1-line slides in order, joined or split where the counts differ (those slides are listed in `check`).
    Alternates aren't matched: they're short and their own.
    Returns {"slides": {section: [Spanish per 1-line slide]}, "check": {section: [slide indexes]},
             "rows": [{"en", "es", "lines", "slides", "what"}], "unused": [Spanish names not used]}."""
    english = [b for b in text.blocks if any(t.strip() for t in b.slides.get(lt.DEFAULT) or [])]
    found = [(b, o) for b, o in found if b.lines]
    pairs: Dict[str, Tuple[object, str]] = {}
    used = set()
    for e in english:                                               # same name
        for k, (b, o) in enumerate(found):
            if k not in used and normalize(b.name) == normalize(e.name):
                pairs[e.name] = (b, o)
                used.add(k)
                break
    kinds: Dict[str, List[int]] = {}
    for k, (b, _) in enumerate(found):
        kinds.setdefault(_base(b.name), []).append(k)
    for e in english:                                               # in order within each kind
        if e.name in pairs:
            continue
        free = [k for k in kinds.get(_base(e.name), []) if k not in used]
        if free:
            pairs[e.name] = found[free[0]]
            used.add(free[0])
    for e in english:                                               # a repeat: the closest of its kind
        if e.name in pairs:
            continue
        same = kinds.get(_base(e.name), [])
        if same:
            n = len([t for t in e.slides.get(lt.DEFAULT) or [] if t.strip()])
            k = min(same, key=lambda k: (abs(len(found[k][0].lines) - n), abs((_num(found[k][0].name) or 0) - (_num(e.name) or 0))))
            pairs[e.name] = found[k]
    if not found or (not pairs and len(found) == 1 and _base(found[0][0].name) == "LYRICS"):
        # no section names: the lines in song order over the sections in song order, all to check
        lines = [l for b, _ in found for l in b.lines]
        out, check, rows, at = {}, {}, [], 0
        for e in english:
            one = e.slides.get(lt.DEFAULT) or []
            shown = [i for i, t in enumerate(one) if t.strip()]
            take = lines[at:at + len(shown)]
            at += len(shown)
            es = [""] * len(one)
            for i, l in zip(shown, take):
                es[i] = l
            out[e.name], check[e.name] = es, list(shown[:len(take)])
            rows.append({"en": e.name, "es": "", "lines": len(take), "slides": len(shown),
                         "what": "No section names: taken in order, check every slide"})
        return {"slides": out, "check": check, "rows": rows, "unused": []}
    out, check, rows = {}, {}, []
    for e in english:
        one = e.slides.get(lt.DEFAULT) or []
        shown = [i for i, t in enumerate(one) if t.strip()]
        got = pairs.get(e.name)
        if got is None:
            rows.append({"en": e.name, "es": "", "lines": 0, "slides": len(shown), "what": "Not in the Español song"})
            continue
        b, orig = got
        fitted, changed = fit_words(b.lines, [one[i] for i in shown])
        es = [""] * len(one)
        for i, l in zip(shown, fitted):
            es[i] = l
        out[e.name] = es
        check[e.name] = [shown[i] for i in changed]
        m, n = len(b.lines), len(shown)
        what = f"{m} line{'s' * (m != 1)} → {n} slide{'s' * (n != 1)}"
        if changed:
            what += f": {len(changed)} to check (lines break differently)"
        rows.append({"en": e.name, "es": orig.upper(), "lines": m, "slides": n, "what": what})
    unused = [o for k, (b, o) in enumerate(found) if k not in used and not any(v[0] is b for v in pairs.values())]
    return {"slides": out, "check": check, "rows": rows, "unused": unused}


# ------------------------------------------------------------------------ a review sheet for a Spanish speaker
COL = "Español"
REVIEW_COLUMNS = ["Section", "Slide", "English", COL, "OK", "Notes"]


def review_rows(text) -> List[dict]:
    """Every slide that has English, in the lyrics' order, with its Spanish and whether it's checked."""
    sp = realign(text)
    rows = []
    for name, en in english_slides(text).items():
        xs = (sp.get("slides") or {}).get(name) or []
        for i, t in enumerate(en):
            if not t.strip():
                continue
            e = xs[i] if i < len(xs) else {}
            rows.append({"Section": name, "Slide": str(i + 1), "English": t.replace("\n", " / "),
                         COL: e.get("es", ""), "OK": "x" if e.get("state") in ("checked", "published") else "",
                         "Notes": ""})
    return rows


def review_csv(text) -> str:
    buf = io.StringIO()
    w = csv.DictWriter(buf, REVIEW_COLUMNS)
    w.writeheader()
    w.writerows(review_rows(text))
    return "\ufeff" + buf.getvalue()             # the mark Excel needs to read the accents right


def _rows(csv_text: str) -> List[dict]:
    """A sheet's rows, its Español column found even if it's headed Spanish (sheets sent before the rename) or
    Espanol (typed without the ñ), and its other headings trimmed."""
    rows = list(csv.DictReader(io.StringIO(csv_text.lstrip("\ufeff"))))
    out = []
    for r in rows:
        d = {}
        for k, v in r.items():
            k = (k or "").strip()
            d[COL if k.lower() in ("español", "espanol", "spanish") else k] = v
        out.append(d)
    return out


def read_review(text, csv_text: str, by: str = "", song: str = "") -> Tuple[dict, int, int]:
    """A review sheet read back: its Spanish replaces ours, and rows marked OK become checked
    (by `by`, today). Returns (the new spanish, slides changed, slides marked checked)."""
    rows = _rows(csv_text)
    if not rows or not {"Section", "Slide", COL} <= set(rows[0]):
        raise ValueError("The sheet needs its Section, Slide and Español columns.")
    if "Song" in rows[0]:                       # a whole service's sheet: just this song's rows
        rows = [r for r in rows if (r.get("Song") or "").strip().lower() == song.strip().lower()]
        if not rows:
            raise ValueError(f"That sheet doesn't have {song or 'this song'} in it.")
    return apply_review_rows(text, rows, by)


def apply_review_rows(text, rows: List[dict], by: str = "") -> Tuple[dict, int, int]:
    """`read_review` for rows already read (a whole service's sheet, one song's rows at a time)."""
    sp = realign(text) or {"slides": {}}
    en = english_slides(text)
    slides = sp.setdefault("slides", {})
    changed = checked = 0
    today = date.today().isoformat()
    for r in rows:
        name, k = (r.get("Section") or "").strip(), (r.get("Slide") or "").strip()
        if name not in en or not k.isdigit() or not (0 < int(k) <= len(en[name])):
            continue
        i = int(k) - 1
        xs = slides.get(name) or [{"en": t, "es": ""} for t in en[name]]
        while len(xs) < len(en[name]):
            xs.append({"en": en[name][len(xs)], "es": ""})
        e = xs[i]
        es = re.sub(r"\s+", " ", r.get(COL) or "").strip()
        ok = (r.get("OK") or "").strip().lower() not in ("", "no", "n", "0", "false")
        if es != e.get("es", ""):
            e["es"], changed = es, changed + 1
            if es and e.get("state") not in ("checked",):
                e["state"] = "translated"
        if es and ok and e.get("state") != "published" and e.get("state") != "checked":
            e.update(state="checked", at=today, **({"by": by} if by else {}))
            checked += 1
        elif not es:
            for key in ("state", "by", "at"):
                e.pop(key, None)
        slides[name] = xs
    return clean(sp), changed, checked


def apply_match(text, matched: dict, source: str, keep_typed: bool = True) -> dict:
    """The Spanish with a published version laid in: its slides become `published` (or stay what they were,
    with `keep_typed`, where Spanish is already there)."""
    sp = realign(text) or {"slides": {}}
    en = english_slides(text)
    slides = copy.deepcopy(sp.get("slides") or {})
    for name, es in (matched.get("slides") or {}).items():
        if name not in en:
            continue
        xs = slides.get(name) or [{"en": t, "es": ""} for t in en[name]]
        split = set((matched.get("check") or {}).get(name) or [])
        for i, t in enumerate(es[:len(en[name])]):
            if not t or (keep_typed and xs[i].get("es")):
                continue
            xs[i] = dict({"en": en[name][i], "es": t, "state": "published"}, **({"split": True} if i in split else {}))
        slides[name] = xs
    return clean({"source": source, "slides": slides})


def folder_status(folder) -> Optional[dict]:
    """`status` for a song folder's saved lyrics (None when it has no lyrics yet)."""
    from types import SimpleNamespace
    from . import lyric_text as lt
    try:
        text = lt.load(SimpleNamespace(folder=folder))
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return status(text) if text is not None else None


# ------------------------------------------------------------------------ a whole service in one sheet
SERVICE_COLUMNS = ["Song"] + REVIEW_COLUMNS


def service_review_csv(songs: Sequence[Tuple[str, object]]) -> str:
    """One sheet for a week's songs: (title, lyrics) in service order, each song's rows under its title."""
    buf = io.StringIO()
    w = csv.DictWriter(buf, SERVICE_COLUMNS)
    w.writeheader()
    for title, text in songs:
        for r in review_rows(text):
            w.writerow(dict(r, Song=title))
    return "\ufeff" + buf.getvalue()


def read_service_review(csv_text: str) -> Dict[str, List[dict]]:
    """A service sheet read back: each song's rows, by its title."""
    rows = _rows(csv_text)
    if not rows or not {"Song", "Section", "Slide", COL} <= set(rows[0]):
        raise ValueError("The sheet needs its Song, Section, Slide and Español columns (a service sheet).")
    out: Dict[str, List[dict]] = {}
    for r in rows:
        if (r.get("Song") or "").strip():
            out.setdefault(r["Song"].strip(), []).append(r)
    return out
