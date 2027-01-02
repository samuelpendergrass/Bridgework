"""What building a service has to say, sorted: what will go wrong when the set plays, what's worth a look, and plain
information; and where in the service each one is, so the app can mark it on a picture of the set.

A Note is its text (the log and the command line print it as it is) that also knows its kind. KINDS says what a kind
means. A song's own notes (song_import, setaudio, made) are plain text, told apart by SONG_NOTES. A note nobody has
sorted is worth a look, so a new one is never hidden (a test checks that every song note is sorted).
"""
from __future__ import annotations

import re
from typing import List

FIX, CHECK, INFO = "fix", "check", "info"

# kind: (level, the picture's lane, what's wrong in a few words, the button's words, where it goes)
# where: "song:<Song editor tab>", "settings:<section>", "item" (it in the Service editor), "join" (the transition)
KINDS = {
    "untimed": (FIX, "lyrics", "Slides won't change by themselves", "Time the lyrics", "song:lyrics"),
    "too-many-slides": (FIX, "lyrics", "Too many slides to cue", "Open the lyrics", "song:lyrics"),
    "not-in-playlist": (FIX, "lyrics", "Missing from the ProPresenter playlist", "", ""),
    "cue-unsent": (FIX, "cues", "Some cues won't be sent", "Open the cues", "song:cues"),
    "cue-new": (CHECK, "cues", "Cues added after the numbers were kept", "Open the song", "item"),
    "cue-output": (FIX, "cues", "Some cues have nowhere to go", "Open Settings", "settings:production"),
    "lyrics-output": (FIX, "lyrics", "ProPresenter won't follow the lyrics", "Open Settings", "settings:propresenter"),
    "pads-aux": (FIX, "pads", "Pads or the Drum Pad go nowhere", "Open Settings", "settings:production"),
    "midi-port": (CHECK, "other", "A MIDI port isn't on this Mac", "", ""),
    "ltc-file": (FIX, "ltc", "No timecode", "Open Settings", "settings:production"),
    "ltc-short": (FIX, "ltc", "Timecode runs out here", "Open Settings", "settings:production"),
    "ltc-output": (FIX, "ltc", "Timecode has no valid output", "Open Settings", "settings:production"),
    "gate-file": (FIX, "gates", "A drum trigger has no tone", "Open Settings", "settings:production"),
    "gate-short": (FIX, "gates", "A drum trigger stops early", "Open Settings", "settings:production"),
    "gate-output": (FIX, "gates", "A drum trigger has no valid output", "Open Settings", "settings:production"),
    "video-no-countdown": (FIX, "video", "The countdown video isn't in the set", "Open the item", "item"),
    "video-file": (FIX, "video", "The countdown video isn't in the set", "Open Settings", "settings:production"),
    "video-output": (FIX, "video", "A video has no valid output", "Open Settings", "settings:production"),
    "pad-no-key": (FIX, "pads", "No pad here", "", ""),                      # its button depends on where the pad is
    "samples": (FIX, "pads", "Some sounds won't load", "", ""),
    "audio": (FIX, "songs", "Some audio is missing", "Open its tracks", "song:tracks"),
    "section-missing": (CHECK, "songs", "A section was left out", "Open the arrangement", "song:arrange"),
    "pad-late": (CHECK, "pads", "The pad comes in late", "Open the transition", "join"),
    "pad-sound": (CHECK, "pads", "The pad uses another sound", "", ""),
    "video-key": (CHECK, "video", "The countdown's key isn't known", "Open the countdown", "item"),
    "click-old": (CHECK, "songs", "The click is out of date", "Open the song", "song:song"),
    "guide-old": (CHECK, "songs", "The Guide may not match", "Open the song", "song:song"),
    "edits-lost": (CHECK, "songs", "Your section changes don't fit", "Open the song", "song:song"),
    "file-left-out": (CHECK, "songs", "A recording was left out", "Open its tracks", "song:tracks"),
    "no-shortcut": (CHECK, "songs", "More than 9 songs", "", ""),
    "no-pad": (CHECK, "songs", "No controller button for a song", "Open Settings", "settings:controllers"),
    "loudness": (CHECK, "songs", "A song's loudness couldn't be matched", "", ""),
    "no-lyrics": (CHECK, "lyrics", "No lyrics for this song", "Add lyrics", "song:lyrics"),
    "other": (CHECK, "other", "Worth a look", "", ""),
    "info": (INFO, "", "", "", ""),
}

# a song's own notes, by how their text reads
SONG_NOTES = [
    (r"^couldn't read the take ", "audio"),
    (r"^couldn't read the ", "file-left-out"),
    (r"^couldn't read ", "audio"),
    (r"audio file\(s\) the set uses weren't found", "audio"),
    (r"isn't WAV or AIFF; not added to the set$", "file-left-out"),
    (r"^this song's section edits don't fit ", "edits-lost"),
    (r"^the Guide is the set's own; ", "guide-old"),
    (r"^Bridgework's click is out of date ", "click-old"),
    (r"^the Guide is made from the guide cues ", "info"),
    (r"^the Click is made by Bridgework", "info"),
    (r"^MultiTrack\.als was edited in Live; ", "info"),
    (r"^no MultiTrack\.als; read from ", "info"),
    (r"has no section markers; using the sections in ", "info"),
    (r"^song length .* beats: where the clips in ", "info"),
    (r"^read from ", "info"),
    (r"^This set is saved at .* BPM, but its audio is ", "info"),
]


class Note(str):
    """A line for the person who built the set. `item`: the plan item it's about; `between`: a transition ("<id>|<id>");
    `span`: beats of the set, when it's less than the whole item; `line`: the text shown under the kind's few words
    (without it, the note itself)."""

    def __new__(cls, text: str, kind: str = "other", item="", between: str = "", span=None, line: str = "", fix=None):
        n = super().__new__(cls, text)
        n.kind, n.item, n.between, n.span, n.line, n.fix = kind, str(item or ""), between, span, line, fix
        return n


def song_kind(text: str) -> str:
    text = re.sub(r"^\[[^\]]*\] ", "", text)                    # "[the set's name] …", from a set arrangement
    return next((k for pat, k in SONG_NOTES if re.search(pat, text)), "other")


def song_note(title: str, text: str, item="") -> Note:
    kind = song_kind(text)
    return Note(f"{title}: {text}", kind, item)


def _place(note, segments, whole):
    """(from, to) in beats: where the note belongs in the set."""
    span = getattr(note, "span", None)
    if span:
        return span
    ids = {str(sg.item.id): sg for sg in segments}
    a, _, b = getattr(note, "between", "").partition("|")
    if a in ids:
        end = ids[a].end
        return (end, ids[b].start) if b in ids and ids[b].start > end else (end, end)
    sg = ids.get(getattr(note, "item", ""))
    return (sg.start, sg.end) if sg else whole


def describe(notes: List[str], layout) -> List[dict]:
    """The notes as the app shows them, once each, what will go wrong first."""
    segs = layout.segments
    whole = (segs[0].start, max(sg.end for sg in segs)) if segs else (0.0, 0.0)
    out, seen = [], set()
    for n in notes:
        if (str(n), getattr(n, "item", ""), getattr(n, "between", "")) in seen:
            continue
        seen.add((str(n), getattr(n, "item", ""), getattr(n, "between", "")))
        level, lane, title, button, fix = KINDS[getattr(n, "kind", "other")]
        button, fix = getattr(n, "fix", None) or (button, fix)
        a, b = _place(n, segs, whole)
        out.append({"level": level, "lane": lane, "title": title, "line": getattr(n, "line", "") or str(n), "text": str(n),
                    "button": button, "fix": fix, "item": getattr(n, "item", ""), "join": getattr(n, "between", ""),
                    "from": a, "to": b,
                    # "It's fine" is remembered by this: the same thing said again stays settled, a new number doesn't
                    "key": "|".join((getattr(n, "kind", "other"), getattr(n, "item", "") or getattr(n, "between", ""), str(n)))})
    order = {FIX: 0, CHECK: 1, INFO: 2}
    return sorted(out, key=lambda d: (order[d["level"]], d["from"]))


def picture(layout, spans: dict) -> dict:
    """The built set, drawn small: its items in order, and where each lane has something playing (beats)."""
    return {"items": [{"id": str(sg.item.id), "title": sg.song.title if sg.song else sg.item.title, "song": bool(sg.song),
                       "start": sg.start, "end": sg.end} for sg in layout.segments],
            "lanes": {k: [[a, b] for a, b in sorted(set(v))] for k, v in spans.items() if v}}
