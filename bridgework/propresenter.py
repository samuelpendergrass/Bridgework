"""Read ProPresenter 7 presentations (.pro): groups, slides, arrangements.

Field numbers below were worked out from real .pro files (and match the
community-maintained ProPresenter7-Proto definitions):

  Presentation
    3  name
    10 selected arrangement uuid
    11 arrangements      -> 1 uuid, 2 name, 3 group uuids (repeated)
    12 cue groups        -> 1 group (1 uuid, 2 name), 2 cue uuids (repeated)
    13 cues              -> 1 uuid, ... slide elements containing RTF text
  UUID messages hold the string in field 1.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from .protobuf import all_of, first, parse, try_parse
from .rtf import rtf_to_text


@dataclass
class Group:
    uuid: str
    name: str
    cue_uuids: List[str]


@dataclass
class Arrangement:
    uuid: str
    name: str
    group_uuids: List[str]


@dataclass
class Slide:
    group: str
    text: str


@dataclass
class Presentation:
    name: str
    selected_arrangement: Optional[str]
    arrangements: List[Arrangement]
    groups: List[Group]
    cue_text: Dict[str, str] = field(default_factory=dict)

    def arrangement(self, name: Optional[str] = None) -> Arrangement:
        """Arrangement by name, or the one selected in ProPresenter."""
        for a in self.arrangements:
            if (name is not None and a.name == name) or (name is None and a.uuid == self.selected_arrangement):
                return a
        wanted = name if name is not None else "the selected arrangement"
        raise KeyError(f"{wanted} not found in {self.name!r}")

    def slides(self, arrangement: Optional[str] = None) -> List[Slide]:
        """Slides in play order for an arrangement.

        Index 0 is the slide that MIDI velocity 1 triggers, index 1 velocity 2, and so on.
        """
        return self._slides_of(self.arrangement(arrangement))

    def slides_by_uuid(self, uuid: Optional[str] = None) -> List[Slide]:
        """Like `slides`, for the arrangement with this id (a playlist item names its arrangement by id).
        An id this presentation doesn't have gives the selected arrangement, as ProPresenter does."""
        for a in self.arrangements:
            if uuid and a.uuid == uuid:
                return self._slides_of(a)
        return self.slides()

    def _slides_of(self, arrangement: Arrangement) -> List[Slide]:
        groups = {g.uuid: g for g in self.groups}
        out: List[Slide] = []
        for gu in arrangement.group_uuids:
            g = groups[gu]
            for cu in g.cue_uuids:
                out.append(Slide(group=g.name, text=self.cue_text.get(cu, "")))
        return out


def _uuid(msg: bytes) -> str:
    return first(parse(msg), 1).decode()


def _collect_rtf(msg: bytes, found: List[str]) -> None:
    for _, wire, value in parse(msg):
        if wire != 2:
            continue
        if value.startswith(b"{\\rtf"):
            found.append(rtf_to_text(value.decode("utf-8", "replace")))
        elif try_parse(value):
            try:
                _collect_rtf(value, found)
            except (ValueError, IndexError):
                pass


def read_presentation(path: Path) -> Presentation:
    return parse_presentation(Path(path).read_bytes())


def parse_presentation(data: bytes) -> Presentation:
    top = parse(data)
    name = (first(top, 3) or b"").decode()
    selected = first(top, 10)
    selected_uuid = _uuid(selected) if selected else None

    arrangements = []
    for raw in all_of(top, 11):
        a = parse(raw)
        arrangements.append(Arrangement(
            uuid=_uuid(first(a, 1)),
            name=(first(a, 2) or b"").decode(),
            group_uuids=[_uuid(x) for x in all_of(a, 3)],
        ))

    groups = []
    for raw in all_of(top, 12):
        cg = parse(raw)
        g = parse(first(cg, 1))
        groups.append(Group(
            uuid=_uuid(first(g, 1)),
            name=(first(g, 2) or b"").decode(),
            cue_uuids=[_uuid(x) for x in all_of(cg, 2)],
        ))

    cue_text = {}
    for raw in all_of(top, 13):
        texts: List[str] = []
        _collect_rtf(raw, texts)
        texts = [t for t in texts if t.strip()]
        cue_text[_uuid(first(parse(raw), 1))] = texts[0] if texts else ""

    return Presentation(name, selected_uuid, arrangements, groups, cue_text)
