"""Combined lyrics tracks: AbleSet +LYRICS clips that also drive ProPresenter.

A ProPresenter cue track is one long MIDI clip with a note per slide change
(note 19, velocity = slide position in the selected ProPresenter arrangement).
We split it into one clip per cue, name each clip with that slide's text, and
rename the track with the +LYRICS flag. AbleSet reads the clip names; Live
still plays the notes, so ProPresenter keeps following.
"""
from __future__ import annotations

import re
from typing import List, Sequence, Tuple
from xml.sax.saxutils import quoteattr

from .als import TrackSpan
from .propresenter import Slide


def clip_name(text: str, multiline: bool) -> str:
    """AbleSet shows several lines in one clip when they're joined with ' \\ '."""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return " \\ ".join(lines) if multiline else " ".join(lines)


def read_cues(track_xml: str) -> List[Tuple[float, str]]:
    """(time in beats, velocity as written) for every note on the track.

    Velocities are kept as the original strings: Live sometimes stores
    fractional values (e.g. 84.8) and we don't want to change what's sent.
    """
    notes = re.findall(r'<MidiNoteEvent Time="([\d.]+)"[^>]* Velocity="([\d.]+)"', track_xml)
    return sorted((float(t), v) for t, v in notes)


def _set(tag: str, value, clip: str) -> str:
    return re.sub(rf'<{tag} Value="[^"]*" />', f'<{tag} Value="{value:g}" />', clip, count=1)


def rebuild_track(track_xml: str, new_name: str, slides: Sequence[Slide],
                  multiline: bool, end_of_song: float, renumber: bool = False) -> Tuple[str, int]:
    """Split a single-clip cue track into one named clip per cue.

    With renumber=True, cue n gets velocity n and slide n (use this with an
    arrangement built by pro_write.rebuild_arrangement, which lists the slides
    in exactly the order the track plays them).
    """
    cues = read_cues(track_xml)
    cs = track_xml.find("<MidiClip ")
    ce = track_xml.find("</MidiClip>", cs) + len("</MidiClip>")
    if cs < 0 or track_xml.find("<MidiClip ", ce) != -1:
        raise ValueError("expected exactly one clip on the cue track")
    template = track_xml[cs:ce]

    clips = []
    for i, (t, vel) in enumerate(cues):
        end = cues[i + 1][0] if i + 1 < len(cues) else end_of_song
        if renumber:
            vel = str(i + 1)
        slot = int(float(vel)) - 1  # Live sends whole-number velocities
        if not 0 <= slot < len(slides):
            raise ValueError(f"cue at beat {t:g} has velocity {vel}, but the arrangement has {len(slides)} slides")
        c = re.sub(r'<MidiClip Id="\d+" Time="[\d.]+"', f'<MidiClip Id="{i}" Time="{t:g}"', template, count=1)
        for tag, val in [("CurrentStart", t), ("CurrentEnd", end), ("LoopStart", t), ("LoopEnd", end),
                         ("OutMarker", end), ("HiddenLoopStart", t), ("HiddenLoopEnd", end),
                         ("StartRelative", 0), ("LeftTime", t), ("RightTime", end)]:
            c = _set(tag, val, c)
        c = re.sub(r'<Name Value="[^"]*" />', f"<Name Value={quoteattr(clip_name(slides[slot].text, multiline))} />",
                   c, count=1)
        ns = c.find("<Notes>", c.find("<KeyTrack "))
        ne = c.find("</Notes>", ns) + len("</Notes>")
        c = (c[:ns] + f'<Notes><MidiNoteEvent Time="{t:g}" Duration="0.25" Velocity="{vel}" '
             'VelocityDeviation="0" OffVelocity="64" Probability="1" IsEnabled="true" NoteId="1" /></Notes>' + c[ne:])
        c = re.sub(r"(<NoteIdGenerator>\s*<NextId Value=\")\d+", r"\g<1>2", c, count=1)
        clips.append(c)

    out = track_xml[:cs] + "\n".join(clips) + track_xml[ce:]
    out = re.sub(r'<EffectiveName Value="[^"]*" />', f"<EffectiveName Value={quoteattr(new_name)} />", out, count=1)
    out = re.sub(r'<UserName Value="[^"]*" />', f"<UserName Value={quoteattr(new_name)} />", out, count=1)
    return out, len(clips)


def replace_track(xml: str, span: TrackSpan, new_body: str) -> str:
    return xml[:span.start] + new_body + xml[span.end:]
