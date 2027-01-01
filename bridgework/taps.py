"""A song's tempo tapped into gear that has tap tempo (a guitar pedalboard), over MIDI: there's no message for "72 BPM"
that they all know, but most have a controller that counts as a tap.

A MIDI cue device with `tap` (Config/settings.json cue_devices: {"cc", "value"}) gets a tap on every beat of each song's
count-in, at the tempo the song plays there. A song with no count-in is tapped on its first bar's beats instead: there's
nothing of it to tap on before that, and AbleSet starts a song where it starts. Where the tempo changes inside a song
(tempo.py) the new one is tapped once it has landed, never while it's easing. Beats are quarter notes, as the app's BPM is.

What's known of the gear (not tried here): a Helix takes CC 64 with 64 to 127 as a tap and averages up to ten, starting
over after about two seconds. A Kemper takes CC 30, 1 then 0. So a tap is the value, and 0 half a beat later. A Helix
keeps a tapped tempo through a preset change only when its own Tempo Select is Global.
"""
from __future__ import annotations

import math
from typing import List, Optional, Tuple

CC, VALUE = 64, 127
TAPS = 4            # when there's no count-in to fill
FEWEST = 2          # one interval: fewer say nothing


def clean(raw) -> Optional[dict]:
    """A device's tap tempo as saved, or None when it's off."""
    if not isinstance(raw, dict):
        return None
    out = {"cc": CC, "value": VALUE}
    for k, lo in (("cc", 0), ("value", 1)):
        try:
            out[k] = max(lo, min(127, int(float(raw.get(k)))))
        except (TypeError, ValueError, OverflowError):
            pass
    return out


def runs(placements, bpm: float, steps, ramps, end: float) -> List[Tuple[float, float, int]]:
    """[(beat from the song's start, BPM, how many taps, a beat apart)]. `steps`, `ramps`: tempo.of_song; nothing is
    tapped at or past `end`."""
    from .song_import import is_count_in
    if not placements:
        return []
    beats = lambda a, b: max(0, math.ceil(b - a - 1e-6))        # the beats from a that come before b
    first, out, now = placements[0], [], None
    at, upto = first.dst_start, first.dst_end
    if not is_count_in(first.name) or beats(at, upto) < FEWEST:
        upto = min([at + TAPS] + [t for t, _ in steps])
    n = beats(at, min(upto, end))
    if n >= FEWEST:
        out.append((at, bpm, n))
        now = bpm
    for i, (t, v) in enumerate(steps):
        if t in ramps or v == now:
            continue
        n = beats(t, min([t + TAPS, end] + [x for x, _ in steps[i + 1:i + 2]]))
        if n >= FEWEST:
            out.append((t, v, n))
            now = v
    return out


def clip(name: str, start: float, n: int, clip_id: int, cc: int, value: int) -> str:
    """One clip that taps n times. A step is two points at one time, as Live writes it: an easing would send values on
    the way, and each could count as a tap."""
    from . import cues
    points = [(-63072000, value)]
    for k in range(n):
        points += [(k, 0), (k, value)] if k else []
        points += [(k + 0.5, value), (k + 0.5, 0)]
    return cues.midi_clip(name, start, start + n, clip_id, None, {}, {cc: points})
