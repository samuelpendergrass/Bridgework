"""A Spanish +LYRICS track for a set, lined up with its English one.

SundayBridge shows Spanish lyrics on phones from an AbleSet lyrics track named Spanish, Español or ES
whose clips line up with the English 1-line clips (SundayBridge README, "Song lyrics from AbleSet").
This writes that track: a copy of the English +LYRICS track beside it, each clip with the same start
and end and the clip's name translated. The Spanish clips hold no notes, so nothing extra is sent to
ProPresenter, and the English track is left exactly as it was.

The translating is SundayBridge's: the local MLX model it uses for captions (Qwen2.5-7B-Instruct 4-bit
by default), the same kind of church system prompt, `English => Spanish` glossary lines, and the
last three translated lines given back as context. It runs on the Mac (`pip install mlx-lm`, Apple
silicon); Bridgework itself adds no dependency. Without it, `--export` writes a worksheet (each
different English line once, with a blank Spanish line to fill in) and `--worksheet` builds the track
from it. A line with no Spanish gets no clip, and SundayBridge shows the English there.
"""
from __future__ import annotations

import csv
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Tuple
from xml.sax.saxutils import unescape

from . import als, shared, spanish_engine
from . import song_import as si

NAME = "Español +LYRICS"
DEFAULT_MODEL = spanish_engine.MODEL       # SundayBridge's default (4.5 GB; a 3B one for 8 GB Macs)
BREAK = " \\ "                                                  # how a two-line slide's lines are joined in a clip name

SYSTEM_PROMPT = (
    "You are translating the words of a worship song, one line at a time, from English into natural, "
    "clear Latin American Spanish for a church congregation. Use the vocabulary people actually hear "
    "in Spanish-language churches (Dios, Señor, Espíritu Santo, gracia). Keep the line's meaning and "
    "its length close to the English so it can be read at a glance. The line may be a fragment of "
    "a sentence; translate it as it is without completing it. Reply with ONLY the Spanish line: no "
    "notes, no quotation marks, no English. Keep the capital letters the English has: start the line "
    "with a capital if the English does, and capitalize names such as Dios, Señor and Jesús."
)

BACK_PROMPT = (
    "You are translating one line of a Spanish worship song into plain English, as literally as it reads naturally. "
    "The line may be a fragment of a sentence; translate it as it is without completing it. Reply with ONLY the "
    "English line: no notes, no quotation marks, no Spanish."
)

_CLIP = re.compile(r'<MidiClip Id="\d+" Time="[^"]*">')
_SPANISH = re.compile(r"spanish|espa[nñ]ol|(^|[\s\-+])es($|[\s\-+])", re.I)


@dataclass
class Region:
    start: float
    end: float
    text: str


Translator = Callable[[str, Sequence[Tuple[str, str]]], str]    # (English line, recent (English, Spanish) pairs) -> Spanish


# ----------------------------------------------------------------------- reading
def regions(track_xml: str, keep_blank: bool = False) -> List[Region]:
    """The named clips of a lyrics track, in time order. Clips with no name (a song's start, a blank slide) are
    silence in AbleSet; `keep_blank` returns them too, with empty text, so the Spanish track can keep them."""
    out: List[Region] = []
    for m in _CLIP.finditer(track_xml):
        clip = track_xml[m.start():track_xml.index("</MidiClip>", m.start())]
        name = unescape(re.search(r'<Name Value="([^"]*)"', clip).group(1), {"&quot;": '"', "&apos;": "'", "&#x0A;": "\n"})
        if not name.strip() and not keep_blank:
            continue
        start = float(re.search(r'<CurrentStart Value="([^"]*)"', clip).group(1))
        end = float(re.search(r'<CurrentEnd Value="([^"]*)"', clip).group(1))
        out.append(Region(start, end, name.strip()))
    out.sort(key=lambda r: r.start)
    return out


def is_spanish(name: str) -> bool:
    return bool(_SPANISH.search(name))


def find_english_track(xml: str, name: Optional[str] = None) -> als.TrackSpan:
    """The lyrics track to translate: the one called `name`, else the +LYRICS track (not a Spanish one) with the most
    named clips, a Default (or 1 Line) one first."""
    midi = [t for t in als.tracks(xml) if t.kind == "MidiTrack"]
    if name:
        for t in midi:
            if t.name == name:
                return t
        raise KeyError(f"no MIDI track called {name!r}. MIDI tracks: " + ", ".join(repr(t.name) for t in midi))
    cands = [t for t in midi if "+LYRICS" in t.name and not is_spanish(t.name)]
    if not cands:
        raise KeyError("no +LYRICS track found; name the track to translate with --track "
                       "(`lyrics-regions` makes one from a cue track)")
    scored = [(len(regions(t.body(xml))), ("1 line" in t.name.lower() or "default" in t.name.lower()), t) for t in cands]
    scored = [s for s in scored if s[0]]
    if not scored:
        raise KeyError("the +LYRICS tracks have no named clips to translate")
    return max(scored, key=lambda s: (s[1], s[0]))[2]


def parts(text: str) -> List[str]:
    """A two-line slide's lines (a clip name joined with ' \\ ') are translated separately and put back together."""
    return [p.strip() for p in text.split(BREAK.strip()) if p.strip()] or [text]


def unique_lines(rs: Sequence[Region]) -> List[str]:
    """Every different English line once, in the order they first come, so a repeated chorus is translated once
    and reads the same every time."""
    seen: Dict[str, None] = {}
    for r in rs:
        for p in parts(r.text):
            seen.setdefault(p, None)
    return list(seen)


# ------------------------------------------------------------------ the translating
def parse_glossary(text: str) -> List[Tuple[str, str]]:
    rules = []
    for line in (text or "").splitlines():
        if "=>" in line:
            a, b = (x.strip() for x in line.split("=>", 1))
            if a and b:
                rules.append((a, b))
    return rules


def has_foreign_script(text: str) -> bool:
    """True when the text has letters beyond Latin ones (Chinese, Cyrillic, Arabic ...). The small Qwen model now
    and then slips into Chinese in the middle of a Spanish line."""
    return any(ch.isalpha() and ord(ch) > 0x24F for ch in text)


def clean_output(text: str) -> str:
    """What a chatty model adds around its translation: a label, quotation marks, a note on a second line."""
    t = text.strip().splitlines()[0].strip() if text.strip() else ""
    t = re.sub(r"^(spanish|español|traducci[oó]n)\s*:\s*", "", t, flags=re.I)
    if len(t) > 1 and t[0] in "\"“«" and t[-1] in "\"”»":
        t = t[1:-1].strip()
    return t


class MlxTranslator:
    """SundayBridge's `llm` backend: an instruction-tuned model run with Apple's MLX."""

    def __init__(self, model: str = DEFAULT_MODEL, glossary: str = ""):
        self.model, self.rules = model or DEFAULT_MODEL, parse_glossary(glossary)
        self.mdl = self.tok = self.worker = None

    def load(self) -> None:
        if self.mdl is not None or self.worker is not None:
            return
        try:
            from mlx_lm import load
        except ImportError as e:
            python = spanish_engine.homebrew_python()           # installed from Settings > Lyrics
            if not python:
                raise RuntimeError("translating needs mlx-lm on an Apple silicon Mac: install it in Bridgework's "
                                   "Settings > Lyrics, or pip install mlx-lm (or use --export and --worksheet)") from e
            self.worker = spanish_engine.Worker(python, self.model)
            return
        self.mdl, self.tok = load(self.model)

    def messages(self, text: str, context: Sequence[Tuple[str, str]], strict: bool = False) -> List[dict]:
        system = SYSTEM_PROMPT
        if strict:
            system += ("\nWrite ONLY in Spanish, using only the Latin alphabet. Never use Chinese characters or "
                       "any other language or script, not even one word.")
        if self.rules:
            system += "\nAlways use these translations:\n" + "\n".join(f"- {a} = {b}" for a, b in self.rules)
        msgs = [{"role": "system", "content": system}]
        for en, es in list(context)[-3:]:                       # recent lines, as examples
            msgs += [{"role": "user", "content": en}, {"role": "assistant", "content": es}]
        msgs.append({"role": "user", "content": text})
        return msgs

    def __call__(self, text: str, context: Sequence[Tuple[str, str]] = ()) -> str:
        self.load()
        for attempt in range(3):                          # a line with Chinese in it is asked for again, firmly
            msgs = self.messages(text, context, strict=attempt > 0)
            if attempt == 2:
                msgs[-1] = {"role": "user", "content": f"{text}\n(Spanish only, Latin letters only.)"}
            out = clean_output(self._generate(msgs, max(48, int(len(text.split()) * 4))))
            if not has_foreign_script(out):
                return out
        return ""                                         # still not Spanish: no clip, and it is reported

    def back(self, text: str) -> str:
        """One Spanish line in plain English, as literal as reads naturally. Only for checking that Spanish matches
        our English slides (spanish_lyrics.match_published): never shown or built."""
        self.load()
        for attempt in range(2):
            msgs = [{"role": "system", "content": BACK_PROMPT}, {"role": "user", "content": text}]
            out = clean_output(self._generate(msgs, max(48, int(len(text.split()) * 4))))
            if out and not has_foreign_script(out):
                return out
        return ""

    def _generate(self, msgs: List[dict], max_tokens: int) -> str:
        if self.worker is not None:
            return self.worker.generate(msgs, max_tokens)
        from mlx_lm import generate
        prompt = self.tok.apply_chat_template(msgs, add_generation_prompt=True, tokenize=False)
        return generate(self.mdl, self.tok, prompt=prompt, max_tokens=max_tokens, verbose=False)

    def close(self) -> None:
        if self.worker is not None:
            self.worker.close()
            self.worker = None


def translate_lines(lines: Sequence[str], translate: Translator, known: Optional[Dict[str, str]] = None,
                    progress: Callable[[int, int], None] = lambda i, n: None) -> Dict[str, str]:
    """Spanish for each line, in order. Lines already in `known` (a worksheet's) are kept; the last three
    translated pairs go along as context, as SundayBridge does."""
    out = {k: v for k, v in (known or {}).items() if v and v.strip()}
    context: List[Tuple[str, str]] = []
    for i, line in enumerate(lines):
        progress(i, len(lines))
        if line in out:
            context.append((line, out[line]))
        else:
            es = restore_case(line, translate(line, context[-3:]).strip())
            if es:
                out[line] = es
                context.append((line, es))
    return out


_SACRED = ("Dios", "Señor", "Jesús", "Jesucristo", "Cristo", "Espíritu", "Padre", "Rey", "Salvador", "Mesías",
           "Emanuel", "Redentor", "Creador", "Cordero", "Todopoderoso")


def restore_case(en: str, es: str) -> str:
    """The model tends to hand back lower case. Start the Spanish with a capital when the English starts with one
    (also after a ` \\ ` break), keep capitals the English gives a name, and capitalize God's names."""
    def first(t: str, like: str) -> str:
        for i, ch in enumerate(t):
            if ch.isalpha():
                return t[:i] + (ch.upper() if like[:1].isupper() else ch) + t[i + 1:]
        return t
    pairs = zip(parts(en), parts(es)) if len(parts(en)) == len(parts(es)) else [(en, es)]
    es = BREAK.join(first(b, a) for a, b in pairs)
    caps = {w.lower() for w in re.findall(r"(?<=\s)[A-Z][\w']+", en)} - {"i"}
    def fix(m):
        w = m.group(0)
        return w[0].upper() + w[1:] if w.lower() in caps or w.lower() in {x.lower() for x in _SACRED} else w
    return re.sub(r"[^\W\d_][\w']*", fix, es)


# ---------------------------------------------------------------------- worksheet
def worksheet(track: str, rs: Sequence[Region], spanish: Dict[str, str]) -> dict:
    count: Dict[str, int] = {}
    for r in rs:
        for p in parts(r.text):
            count[p] = count.get(p, 0) + 1
    return {"track": track,
            "lines": [{"en": en, "es": spanish.get(en, ""), "times": count[en]} for en in unique_lines(rs)]}


def write_table(path: Path, rs: Sequence[Region], spanish: Dict[str, str]) -> None:
    """A table for someone to check: each English line with its Spanish, in service order, as a CSV that opens
    in Numbers, Excel and Google Sheets (a line with no Spanish has an empty cell)."""
    first: Dict[str, float] = {}
    count: Dict[str, int] = {}
    for r in rs:
        for p in parts(r.text):
            first.setdefault(p, r.start)
            count[p] = count.get(p, 0) + 1
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["English", "Español", "Times used", "First at beat"])
        for en in unique_lines(rs):
            w.writerow([en, spanish.get(en, ""), count[en], f"{first[en]:g}"])


def read_worksheet(path: Path) -> Dict[str, str]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return {x["en"]: x.get("es", "") for x in data.get("lines", []) if x.get("en")}


# ----------------------------------------------------------------------- the track
def spanish_text(r: Region, spanish: Dict[str, str]) -> Optional[str]:
    """The clip's Spanish, or None when any of its lines has none (that region then shows English)."""
    if not r.text.strip():
        return ""                                                # a blank region stays blank
    es = [spanish.get(p, "").strip() for p in parts(r.text)]
    return BREAK.join(es) if all(es) else None


def build_track(xml: str, english: als.TrackSpan, rs: Sequence[Region], spanish: Dict[str, str],
                name: str = NAME) -> Tuple[str, List[Region], int]:
    """The set with a Spanish track after the English one (replacing an earlier one of the same name).
    Returns (xml, regions left without Spanish, clips written)."""
    same = {name} | ({"Spanish +LYRICS"} if name == NAME else set())      # a set made before the rename has the old name
    old = next((t for t in als.tracks(xml) if t.kind == "MidiTrack" and t.name in same), None)
    if old is not None:                                          # a run before: swap its track for the new one
        xml = xml[:old.start] + xml[old.end:]
        english = als.find_track(xml, english.name, "MidiTrack")
    ids = si._Ids(xml)
    body = ids.renumber(english.body(xml))
    body = si._set_name(si._set_track_id(body, ids.track()), name)
    body = si._clear_arranger_clips(body)
    clips, missing = [], []
    for r in rs:
        es = spanish_text(r, spanish)
        if es is None:
            missing.append(r)
            continue
        clips.append(si._midi_clip(es, r.start, r.end, len(clips)))
    if clips:
        body = si._insert_arranger_clips(body, "\n".join(clips))
    xml = xml[:english.end] + "\n\t\t\t" + body + xml[english.end:]
    return ids.finish(xml), missing, len(clips)


@dataclass
class Result:
    track: str
    regions: List[Region]
    spanish: Dict[str, str]
    missing: List[Region]
    clips: int
    xml: str = ""
    out: Optional[Path] = None
    worksheet: Optional[Path] = None


def convert(set_path: Path, out: Optional[Path] = None, track: Optional[str] = None, name: str = NAME,
            worksheet_in: Optional[Path] = None, translate: Optional[Translator] = None,
            export: Optional[Path] = None, progress: Callable[[int, int], None] = lambda i, n: None,
            write: bool = True, table: Optional[Path] = None) -> Result:
    """Build the Spanish track from a worksheet and/or a translator; or, with `export` and nothing to translate
    with, only write the worksheet to fill in."""
    xml = als.read_als(set_path)
    english = find_english_track(xml, track)
    every = regions(english.body(xml), keep_blank=True)
    rs = [r for r in every if r.text.strip()]
    known = read_worksheet(worksheet_in) if worksheet_in else {}
    spanish = translate_lines(unique_lines(rs), translate, known, progress) if translate else \
        {k: v for k, v in known.items() if v and v.strip()}
    res = Result(english.name, rs, spanish, [], 0)
    if table:
        write_table(Path(table), rs, spanish)
    if export:
        res.worksheet = Path(export)
        shared.write_json(res.worksheet, worksheet(english.name, rs, spanish), ensure_ascii=False)
        if not (translate or worksheet_in):
            return res                                           # only the worksheet to fill in was asked for
    res.xml, res.missing, res.clips = build_track(xml, english, every, spanish, name)
    if write:
        res.out = Path(out) if out else Path(set_path).with_name(Path(set_path).stem + " + Spanish lyrics.als")
        als.write_als(res.out, res.xml)
    return res
