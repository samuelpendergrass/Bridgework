"""A song that slows down (or picks up) partway through. An arrangement's block says how the song comes into it:
`"slow": {"by": 2, "bars": 2}` is 2 BPM slower than just before, eased down over the 2 bars that lead to the block's
downbeat, and kept from there on. `"at": -4` with it lands it that many beats before the downbeat instead (or after, when
it's above 0), for one nudged off the section's start. It's a difference, not a tempo, so it works whatever the service plays the song at.

A tempo lane is `steps`, [(beat, bpm)] in order, each held until the next, and `ramps`, the beats of the steps
that ease into the next one in a straight line instead, as Live's automation does between two points."""
from __future__ import annotations

import math
from typing import Dict, List, Optional, Tuple

MOST = 60           # BPM a block can slow or pick up by
LONGEST = 32        # bars it can take
FARTHEST = 256      # beats it can land from its section's downbeat
LOWEST, HIGHEST = 20.0, 999.0       # what Live's tempo can be
HAIR = 0.01         # beats: a step is two points this far apart

Step = Tuple[float, float]


def clean(raw) -> Optional[dict]:
    """A block's slowdown as it's kept, or None when there isn't one."""
    if not isinstance(raw, dict):
        return None
    number = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
    by, bars, off = raw.get("by"), raw.get("bars", 2), raw.get("at", 0)
    if not number(by) or not number(bars) or not number(off):
        return None
    by, bars = round(max(-MOST, min(MOST, by)) * 100) / 100, round(max(0, min(LONGEST, bars)), 3)
    off = round(max(-FARTHEST, min(FARTHEST, off)), 3)
    whole = lambda v: int(v) if v == int(v) else v
    return {"by": whole(by), "bars": whole(bars), **({"at": whole(off)} if off else {})} if by else None


def of_song(placements, bpm: float, bar: float) -> Tuple[List[Step], List[float]]:
    """(steps, ramps) of one song after its starting tempo, in beats from its start. A ramp never reaches back past the
    first downbeat (the count-in is steady) or into the one before it."""
    from .song_import import is_count_in
    steps, ramps, now = [], [], bpm
    floor = placements[0].dst_end if placements and is_count_in(placements[0].name) else 0.0
    last = placements[-1].dst_end if placements else 0.0
    found = [(min(last, p.dst_start + slow.get("at", 0)), slow) for p in placements for slow in [clean(getattr(p, "slow", None))] if slow]
    for land, slow in sorted(found, key=lambda x: x[0]):
        to = max(LOWEST, min(HIGHEST, now - slow["by"]))
        if to == now or land <= floor + 1e-6:               # nothing plays before it to slow down from
            continue
        a = max(floor, land - slow["bars"] * bar)
        if land - a > 1e-6:
            if not steps or steps[-1][0] != a:             # (it can start right where the last one ended)
                steps.append((a, now))
            ramps.append(a)
        steps.append((land, to))
        now, floor = to, land
    return steps, ramps


def _pieces(steps: List[Step], ramps) -> List[Tuple[float, float, float, float]]:
    """(from, to, bpm there, bpm at its end) for each stretch; the first tempo holds before the first step too."""
    ramps, out = set(ramps), []
    for i, (t, v) in enumerate(steps):
        nxt = steps[i + 1] if i + 1 < len(steps) else (math.inf, v)
        out.append((t if i else -math.inf, nxt[0], v, nxt[1] if t in ramps else v))
    return out


def seconds(steps: List[Step], ramps, a: float, b: float) -> float:
    """Real time from beat a to beat b."""
    total = 0.0
    for lo, hi, v, w in _pieces(steps, ramps):
        x, y = max(a, lo), min(b, hi)
        if y <= x:
            continue
        if v == w:
            total += (y - x) * 60.0 / v
        else:                                   # the tempo is a straight line over the beats
            k = (w - v) / (hi - lo)
            total += 60.0 / k * math.log((v + k * (y - lo)) / (v + k * (x - lo)))
    return total


def at(steps: List[Step], ramps, beat: float) -> float:
    """The tempo at a beat."""
    for lo, hi, v, w in _pieces(steps, ramps):
        if beat < hi:
            return v if v == w else v + (w - v) * (beat - lo) / (hi - lo)
    return steps[-1][1]


def cut(steps: List[Step], ramps, beat: float) -> Tuple[List[Step], List[float]]:
    """The lane as far as `beat`: what was easing there stops easing, where it has got to."""
    kept = [s for s in steps if s[0] < beat - 1e-9]
    mid = [r for r in ramps if kept and r == kept[-1][0]]
    return kept + ([(beat, at(steps, ramps, beat))] if mid else []), [r for r in ramps if r < beat - 1e-9]


def points(steps: List[Step], ramps) -> List[Step]:
    """The lane as Live's points, after the starting value: a step is two of them a hair apart, an easing just its ends."""
    ramps, out, prev, last, easing = set(ramps), [], steps[0][1], -math.inf, steps[0][0] in ramps
    if easing:
        out.append(steps[0])
        last = steps[0][0]
    for t, bpm in steps[1:]:
        if easing:
            out.append((t, bpm))
        elif t in ramps or bpm != prev:
            if bpm != prev and t - HAIR > last:
                out.append((t - HAIR, prev))
            out.append((t, bpm))
        else:
            continue
        prev, last, easing = bpm, t, t in ramps
    return out


def write(xml: str, steps: List[Step], ramps=()) -> str:
    """The lane on a set's main track."""
    import re
    from .song_import import main_track_at
    m = main_track_at(xml)
    head, master = xml[:m], xml[m:]
    tempo = master[master.find("<Tempo>"):master.find("</Tempo>")]
    target = re.search(r'<AutomationTarget Id="(\d+)"', tempo).group(1)
    env = re.search(rf'<PointeeId Value="{target}" />.*?<Events>(.*?)</Events>', master, re.S)
    if not env:
        raise ValueError("template has no tempo automation lane")
    events = [(-63072000, steps[0][1])] + points(steps, ramps)
    rows = [f'<FloatEvent Id="{i}" Time="{t:.10g}" Value="{v:g}" />' for i, (t, v) in enumerate(events)]
    return head + master[:env.start(1)] + "\n" + "\n".join(rows) + "\n" + master[env.end(1):]


def summary(placements, bpm: float, bar: float) -> Dict[str, list]:
    """One song's tempo for the page: {"steps", "ramps"} in beats from its start, the starting tempo first."""
    steps, ramps = of_song(placements, bpm, bar)
    return {"steps": [[0.0, bpm]] + [list(s) for s in steps], "ramps": ramps}
