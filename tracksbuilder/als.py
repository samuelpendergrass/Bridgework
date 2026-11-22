"""Read and write Ableton Live sets (.als = gzipped XML).

We edit the XML as text rather than through an XML library so that everything
we don't touch is written back byte-for-byte. Live is picky about its files and
this keeps the risk of breaking a set low.
"""
from __future__ import annotations

import gzip
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator


def read_als(path: Path) -> str:
    with gzip.open(path, "rb") as f:
        return f.read().decode("utf-8")


def write_als(path: Path, xml: str) -> None:
    """Written in one step (temporary file, then swapped in), so a set is never half-written."""
    from .shared import write_bytes
    write_bytes(path, gzip.compress(xml.encode("utf-8"), compresslevel=6))


@dataclass
class TrackSpan:
    kind: str      # "MidiTrack", "AudioTrack", "GroupTrack", "ReturnTrack"
    name: str
    start: int     # index of the opening tag in the XML
    end: int       # index just past the closing tag

    def body(self, xml: str) -> str:
        return xml[self.start:self.end]


_TRACK_OPEN = re.compile(r'<(MidiTrack|AudioTrack|GroupTrack|ReturnTrack) Id="\d+"')
_EFFECTIVE_NAME = re.compile(r'<EffectiveName Value="([^"]*)" />')


def tracks(xml: str) -> Iterator[TrackSpan]:
    for m in _TRACK_OPEN.finditer(xml):
        kind = m.group(1)
        end = xml.find(f"</{kind}>", m.start()) + len(f"</{kind}>")
        name_m = _EFFECTIVE_NAME.search(xml, m.start(), end)
        yield TrackSpan(kind, name_m.group(1) if name_m else "", m.start(), end)


def find_track(xml: str, name: str, kind: str = None) -> TrackSpan:
    for t in tracks(xml):
        if t.name == name and (kind is None or t.kind == kind):
            return t
    raise KeyError(f"track {name!r} not found")


def song_end(xml: str) -> float:
    """Latest clip end in beats."""
    ends = [float(x) for x in re.findall(r'<CurrentEnd Value="([\d.]+)"', xml)]
    return max(ends) if ends else 0.0


def add_locator(xml: str, time: float, name: str) -> str:
    """Add a locator to a set that has none. (Sets with locators: not yet supported.)"""
    from xml.sax.saxutils import quoteattr

    loc = ('<Locators>\n\t\t\t<Locators>\n\t\t\t\t<Locator Id="0">\n\t\t\t\t\t<LomId Value="0" />\n'
           f'\t\t\t\t\t<Time Value="{time:g}" />\n\t\t\t\t\t<Name Value={quoteattr(name)} />\n'
           '\t\t\t\t\t<Annotation Value="" />\n\t\t\t\t\t<IsSongStart Value="false" />\n'
           '\t\t\t\t</Locator>\n\t\t\t</Locators>\n\t\t</Locators>')
    new, n = re.subn(r"<Locators>\s*<Locators />\s*</Locators>", loc, xml, count=1)
    if n == 0:
        raise ValueError("set already has locators; adding to them isn't supported yet")
    return new
