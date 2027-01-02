"""Who led a song, read from what was written on it in Planning Center: its description, details and notes. There's no field for it.

Most are a list of parts, one to a line: "Lead: Robin", "Alto: Ann (Below Robin)". Others say it in words: "Robin leads, Ann harmony".
What's in brackets says where a part sits, so it's never another singer. Text that names a few people and nobody as the leader
gives nobody: everyone on the team isn't an answer.
"""
from __future__ import annotations

import re
from typing import Dict, List, Optional, Tuple

SINGS = re.compile(r"voc|voice|sing|lead|worship|choir|bgv|soprano|alto|tenor|harmon", re.I)
NOT_VOICE = r"(?:guitars?|gtr|lines?|synth|keys|piano|pads?|sheets?|in|into|up|out|off|to|time)\b"
_LEAD = re.compile(rf"\b(?:leads?|leading|leader|led)\b(?!\W{{1,2}}{NOT_VOICE})", re.I)
_LEADS = re.compile(r"(?:(?:song|worship|vocals?|vox|main|female|male|co|and|lead|leads|leader|leaders|leading|led|by|singer|sung|sings|is|melody|part|\W)+)", re.I)
_PART = re.compile(r"(?:(?:high|low|upper|lower|top|bottom|1st|2nd|3rd|first|second|third|\d)\s*)?(soprano|alto|tenor|baritone|bass vocals?|melody|unison|octave|harmon(?:y|ies)|bgvs?|bvs?|backing(?: vocals?)?|backgrounds?(?: vocals?)?|choir|descant|sop|ten|bari)(?:\s*\d)?", re.I)
_BACK = re.compile(r"\b(?:soprano|alto|tenor|baritone|harmon\w*|bgvs?|bvs?|backing|backgrounds?|choir|support\w*|descant|octave)\b", re.I)
_LINE = re.compile(r"\s*([^\W\d_][\w /&.+]{0,28}?|\d\w{2} [\w ]{2,20}?)\s*(?:[:=]|\s[-–—]\s|\s?[–—]\s?)\s*(.+)")
_ASIDE = re.compile(r"\((?!\s*(?:lead|leads|leading|leader)\s*\))[^)]*\)?|\[[^\]]*\]?", re.I)
_SPLIT = re.compile(r"\s*(?:[,&/+;]|\band\b|\bwith\b|\bw/)\s*", re.I)
_NOBODY = re.compile(r"(tbd|tba|n/?a|none|nobody|no one|open|all|everyone|everybody|team|band|\?+|-+|x+)", re.I)
# words that start a sentence or name an instrument, never a person who isn't on the team
_WORDS = set("""i we you he she it they the a an this that these those and or but so then there here who whoever let lets please listen will start starts intro verse chorus
bridge tag ending outro turnaround instrumental interlude refrain vamp pre double down big song worship vocal vocals vox lead leads leading leader led guitar guitars electric
acoustic piano keys drums bass pad pads synth strings click track tracks band team everyone everybody all both girls guys men women choir key same new full first second last no not
by is on in to from with of for at as if when after before into up out tbd scripture prayer pastor message""".split())
# a first name that's also a word: only with its capital
_ALSO_WORDS = set("will mark grace faith hope joy may art bill drew chase rich dawn summer autumn april june rose guy jack rob pat sunny skip miles reed page christian trinity melody harmony".split())
_SHORT = [set(x.split()) for x in ("michael mike mikey", "elizabeth liz lizzy beth eliza betsy ellie", "william will bill billy liam", "robert rob bob bobby", "richard rich rick dick", "james jim jimmy jamie",
                                   "john johnny jack jon", "margaret maggie meg peggy", "katherine catherine kathryn kate katie kathy cathy kat", "edward ed eddie ted", "anthony tony", "charles charlie chuck",
                                   "nicole nikki nicky nic", "rebecca becca becky", "jacqueline jackie jacqui", "alexander alexandra alex lexi sandra", "joseph joe joey", "theodore ted theo", "isabella isabel izzy bella",
                                   "abigail abby gail", "victoria tori vicky", "patricia pat patty tricia", "andrew drew andy", "deborah debra deb debbie", "susan sue susie", "henry hank harry", "david dave", "daniel dan danny", "steven stephen steve", "gregory greg")]


def same(a: str, b: str) -> bool:
    """Whether two names can be one person: the same first name, one short for the other, or "Robin R." for "Robin Reed"."""
    x, y = (re.findall(r"[^\W\d_]+", n.lower()) for n in (a, b))
    if not x or not y:
        return False
    p, q = x[0], y[0]
    if len(x) > 1 and len(y) > 1 and not (x[-1].startswith(y[-1]) or y[-1].startswith(x[-1])):
        return False
    return p == q or len(p) > 2 and len(q) > 2 and (p.startswith(q) or q.startswith(p)) or any({p, q} <= s for s in _SHORT)


def _who(words: str, team: List[str]) -> str:
    """The person a few words give, as written: "" when it's not a name."""
    words = re.sub(r"^\W+|[^\w.)]+$", "", words)
    if not words or _NOBODY.fullmatch(words):
        return ""
    out: List[str] = []
    for w in words.split():
        bare = re.sub(r"\W+$|^\W+", "", w)
        if not bare or bare.lower() in _WORDS or re.search(r"\d", bare) or len(out) == 3 or not (bare[0].isupper() or not out):
            break
        out.append(bare)
    if not out or not out[0][0].isupper() and not any(same(out[0], t) for t in team) and len(words.split()) > 1:
        return ""
    return " ".join(w.capitalize() if w.islower() or w.isupper() and len(w) > 2 else w for w in out)


def _people(text: str, team: List[str]) -> List[str]:
    return list(dict.fromkeys(n for n in (_who(x, team) for x in _SPLIT.split(_ASIDE.sub(" ", text))) if n))


def _named(text: str, team: List[str]) -> List[Tuple[int, int, str]]:
    """Where a text names people on the team: [(start, end, their first name)]."""
    out = []
    for m in re.finditer(r"[^\W\d_]+", text):
        w = m.group()
        exact = [t for t in team if t.split()[0].lower() == w.lower()]
        if w.lower() in _ALSO_WORDS and not w[0].isupper():
            continue
        if not exact and (w.lower() in _WORDS or not w[0].isupper() or len(w) < 3):
            continue
        if exact or any(same(w, t) for t in team):
            out.append((m.start(), m.end(), exact[0].split()[0] if exact else w))
    return out


def _in_words(line: str, team: List[str]) -> List[str]:
    """Who a line in plain words says leads: "Robin and Ann lead", "led by Robin with Ann", "Ann, Robin (lead)"."""
    for m in _LEAD.finditer(line):
        before, after = line[:m.start()], line[m.end():]
        # the names right before it, joined by "and": with only commas, the last one
        b = re.search(r"((?:[^\W\d_]+(?: [A-Z][\w.]*)?\s*(?:,|&|/|\+|\band\b)\s*)*)([^\W\d_]+(?: [A-Z][\w.]*)?)\s*(?:\(|[-–—:]|\bto|\bis|\bwill|\bsings?|\bon)?\s*(?:the\s*)?$", before)
        if b and not re.match(r"\s*by\b", after):
            last = [n for _, _, n in _named(b.group(2), team)] or [n for n in [_who(b.group(2), team)] if n and (b.group(2)[0].isupper() or not team)]
            rest = [n for _, _, n in _named(b.group(1), team)] or _people(b.group(1), team)
            if last:
                return list(dict.fromkeys((rest if re.search(r"(&|/|\+|\band\b)\s*$", b.group(1), re.I) else []) + last))
        a = re.match(r"\s*(?:vocals?|vox|singer)?\s*(?:by|[-–—:=]|is)?\s*(.*)", after, re.I)
        first = re.split(r"[.;|]|\b(?:with|w/|on|in|for|then)\b", a.group(1) if a else "", flags=re.I)[0]
        who = []
        for x in re.split(r"(\s*(?:,|&|/|\+|\band\b)\s*)", first, flags=re.I)[::2]:
            if who and _BACK.search(x):
                break
            n = [n for _, _, n in _named(x, team)][:1] or [n for n in [_who(x, team)] if n and x.strip()[:1].isupper()]
            if not n:
                break
            who += n
        if who:
            return list(dict.fromkeys(who))
    return []


def read(notes: List[Tuple[str, str]], team: Optional[List[dict]] = None) -> Dict:
    """{"who": [names], "sure": it's said that they lead, "parts": [[part, [names]]], "line": what it goes by}. `team`: who was scheduled."""
    singers = [m["name"] for m in team or [] if m["name"].split() and SINGS.search(m["position"])]
    people = singers + [m["name"] for m in team or [] if m["name"].split() and m["name"] not in singers]
    lead: List[str] = []
    parts: List[list] = []
    by, listed = "", set()                             # the lines that are a part
    for about, text in notes:                           # a part to a line
        for line in text.splitlines():
            m = _LINE.fullmatch(line)
            if not m:
                continue
            label = m.group(1).strip()
            part = _PART.fullmatch(label)
            leads = not part and _LEADS.fullmatch(label) and _LEAD.search(label)
            value = m.group(2)
            if leads and re.search(r"[,;]\s*(?:" + _BACK.pattern + r")\s*[:=]", value, re.I):       # "Lead: Robin, BGV: Ann" on one line
                value = re.split(r"[,;]\s*(?=(?:" + _BACK.pattern + r")\s*[:=])", value, maxsplit=1, flags=re.I)[0]
            if leads or part:
                listed.add(line)
                names = [n for n in (_who(x, people) for x in re.split(_SPLIT, re.split(r"[;.|](?:\s|$)", _ASIDE.sub(" ", value))[0]) if not _BACK.search(x)) if n]
                if names and leads:
                    lead, by = list(dict.fromkeys(lead + names)), by or line.strip()
                elif names:
                    parts.append([{"sop": "soprano", "ten": "tenor", "bari": "baritone"}.get(part.group(1).lower(), part.group(1).lower()), names])
    if lead:
        return {"who": lead, "sure": True, "parts": [[p, [n for n in names if n not in lead]] for p, names in parts if any(n not in lead for n in names)], "line": by}
    for about, text in notes:                           # said in words
        for line in re.split(r"\n|(?<=[a-z)])[.;]\s+|\s\|\s", _ASIDE.sub(" ", text)):
            who = _in_words(line, people)
            if who:
                return {"who": who, "sure": True, "parts": parts, "line": line.strip()}
    maybe: Dict = {}
    for about, text in notes:                           # a category such as "Leader", or a short note that's only a name or two
        for line in (_ASIDE.sub(" ", x) for x in text.splitlines() if x not in listed):
            said = [x for x in re.split(r"[,;]", line) if not _BACK.search(x)]
            names = list(dict.fromkeys(n for x in said for _, _, n in _named(x, singers)))
            if _LEAD.search(about) and len(line.split()) <= 4 and (names or _people(line, people)):
                return {"who": names or _people(line, people), "sure": True, "parts": parts, "line": line.strip()}
            left = len(re.findall(r"[^\W_]+", re.sub(r"\band\b", " ", ",".join(said), flags=re.I))) - len(names)
            if 0 < len(names) <= 2 and left <= 4 and not maybe:
                maybe = {"who": names, "sure": left <= 0, "parts": parts, "line": line.strip()}
    if maybe:
        return maybe
    melody = next((n for p, n in parts if p == "melody"), [])
    return {"who": melody, "sure": False, "parts": [x for x in parts if x[1] is not melody], "line": ""}
