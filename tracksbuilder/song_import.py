"""Import a MultiTracks download into the template: step 1 of the roadmap.

The MultiTracks folder stays exactly as downloaded. We read its MultiTrack.als
(stem list and section markers) and the stem .wav headers, and write a new set
built from the template into a "Tracks Builder" folder inside the song folder:

    <song folder>/
        MultiTrack.als, MultiTracks/...      untouched
        Tracks Builder/<Song>.als            new

Audio paths are relative to the song folder (the Live project), so the new set
finds the stems the same way the sets in Backup/ do.

The new set has one group for the song with, in order:
    Click, Guide, Sections, every other stem, then the template's own MIDI
    tracks (bass synth), and two empty lyrics tracks (1 Line and 2 Line).
Each stem gets a send to its aux return by name rules; anything without a rule
(live instruments: drums, bass, acoustic) keeps its track but isn't routed.
"""
from __future__ import annotations

import re
import wave
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from xml.sax.saxutils import escape, quoteattr

from . import als

SKELETONS = Path(__file__).parent / "skeletons"
OUTPUT_FOLDER = "Tracks Builder"

# Return tracks in the template, in order (Live adds the A-, B- ... prefix itself)
AUXES = [
    "Percussion", "Drum Pad", "Bass Synth", "Lead Electric", "Rhythm Electric", "Piano",
    "Lead Keys", "Pad Keys", "Strings", "Background Vocals", "Click", "Guide",
]

# Stem name rules, first match wins. None = keep the track, don't route it.
# "check" marks parts that are often arranged differently song to song.
RULES: List[Tuple[str, Optional[str], bool]] = [
    (r"click", "Click", False),
    (r"guide|cues?$", "Guide", False),
    (r"reference", None, False),
    (r"synth ?bass|sub ?bass|bass ?synth", "Bass Synth", False),
    (r"drum|kick|snare|tom|cymbal|overhead", None, False),
    (r"bass", None, False),
    (r"\bag\b|acoustic", None, False),
    (r"perc|shaker|tamb|loop|clap", "Percussion", False),
    (r"\beg\b|electric|guitar|gtr", "Lead Electric", True),
    (r"piano|rhodes|wurli", "Piano", False),
    (r"arp", "Lead Keys", True),
    (r"string|violin|viola|cello|orch", "Strings", False),
    (r"bgv|vocal|vox|choir|harm|alto|tenor|soprano", "Background Vocals", False),
    (r"key|synth|pad|organ", "Pad Keys", True),
]

SEND_ON = "1"
SEND_OFF = "0.0003162277571"


@dataclass
class Stem:
    name: str
    file: str            # file name inside MultiTracks/
    frames: int = 0
    rate: int = 44100
    size: int = 0
    aux: Optional[str] = None
    check: bool = False


@dataclass
class Section:
    name: str
    time: float          # beats, as in the MultiTracks file


@dataclass
class Song:
    folder: Path
    title: str
    key: str
    bpm: float
    numerator: int
    stems: List[Stem]
    sections: List[Section]
    length: float = 0.0  # beats
    notes: List[str] = field(default_factory=list)


# --- reading the MultiTracks download ----------------------------------------

def _folder_info(folder: Path) -> Tuple[str, str, Optional[float]]:
    """'Center (Live)-Church Moments-Ab-66.00bpm' -> ('Center', 'Ab', 66.0)"""
    name = folder.name
    m = re.match(r"(.+)-([A-G][b#]?m?)-([\d.]+)bpm$", name)
    if not m:
        return name, "", None
    title = m.group(1).split("-")[0]
    title = re.sub(r"\s*\(Live[^)]*\)\s*$", "", title).strip()
    return title, m.group(2), float(m.group(3))


def read_multitracks(folder: Path, als_name: str = "MultiTrack.als") -> Song:
    folder = Path(folder)
    xml = als.read_als(folder / als_name)
    title, key, bpm = _folder_info(folder)

    tempo = re.search(r"<Tempo>.*?<(?:Manual|FloatEvent)[^>]*Value=\"([\d.]+)\"", xml, re.S)
    if bpm is None and tempo:
        bpm = float(tempo.group(1))
    sig = re.search(r"<TimeSignature>.*?<(?:Manual|EnumEvent)[^>]*Value=\"(\d+)\"", xml[xml.find("<MasterTrack"):], re.S)
    numerator = int(sig.group(1)) % 99 + 1 if sig else 4  # Live stores n/4 as 198 + n - 1 (4/4 = 201)

    stems = []
    for t in als.tracks(xml):
        if t.kind != "AudioTrack":
            continue
        body = t.body(xml)
        f = re.search(r"<FileRef>.*?<Name Value=\"([^\"]+)\"", body, re.S) or \
            re.search(r"<RelativePath Value=\"(?:[^\"]*/)?([^\"/]+)\"", body)
        if f:
            stems.append(Stem(t.name, f.group(1)))

    sections = []
    loc = xml[xml.find("<Locators>"):xml.find("</Locators>\n", xml.find("<Locators>") + 12)]
    for time, name in re.findall(r"<Time Value=\"([\d.]+)\" />\s*<Name Value=\"([^\"]*)\"", loc):
        sections.append(Section(name.strip(), float(time)))
    sections.sort(key=lambda s: s.time)

    song = Song(folder, title, key, bpm or 120.0, numerator, stems, sections)
    for s in stems:
        path = folder / "MultiTracks" / s.file
        try:
            with wave.open(str(path)) as w:
                s.frames, s.rate = w.getnframes(), w.getframerate()
            s.size = path.stat().st_size
        except (FileNotFoundError, wave.Error, EOFError) as e:
            song.notes.append(f"couldn't read {s.file}: {e}")
    lengths = [s.frames / s.rate * song.bpm / 60 for s in stems if s.frames]
    song.length = round(max(lengths), 6) if lengths else (sections[-1].time if sections else 0.0)
    return song


def route(song: Song, overrides: Dict[str, Optional[str]] = None) -> None:
    overrides = overrides or {}
    for s in song.stems:
        if s.name in overrides:
            s.aux, s.check = overrides[s.name], False
            continue
        for pattern, aux, check in RULES:
            if re.search(pattern, s.name, re.I):
                s.aux, s.check = aux, check
                break


def sections_for_ableset(song: Song) -> List[Tuple[str, float, float]]:
    """(name, start, end) in beats. Count In runs from bar 1 to the Intro;
    every other section moves one bar later (AbleSet reads the bar before)."""
    bar = song.numerator
    named = [s for s in song.sections if s.name]
    end_marker = max([s.time for s in song.sections if not s.name] + [song.length])
    out = []
    for i, s in enumerate(named):
        nxt = named[i + 1].time + bar if i + 1 < len(named) else end_marker + bar
        if i == 0 and re.match(r"count", s.name, re.I):
            out.append(("Count In", 0.0, nxt))
        else:
            out.append((s.name, s.time + bar, nxt))
    return out


# --- writing the set ----------------------------------------------------------

class _Ids:
    """Hands out fresh ids so copied tracks never clash with what's in the set."""

    # AutomationTarget, ModulationTarget, Pointee, ControllerTargets.N, ...
    _POINTEE = re.compile(r'(<[\w.]*(?:Target|Pointee)[\w.]* Id=")(\d+)(")')

    def __init__(self, xml: str):
        self.next_pointee = int(re.search(r'<NextPointeeId Value="(\d+)"', xml).group(1))
        self.next_track = max(int(i) for i in re.findall(
            r'<(?:MidiTrack|AudioTrack|GroupTrack|ReturnTrack) Id="(\d+)"', xml)) + 1

    def track(self) -> int:
        self.next_track += 1
        return self.next_track - 1

    def renumber(self, body: str) -> str:
        mapping: Dict[str, str] = {}

        def sub(m):
            mapping[m.group(2)] = str(self.next_pointee)
            self.next_pointee += 1
            return m.group(1) + mapping[m.group(2)] + m.group(3)

        body = self._POINTEE.sub(sub, body)
        return re.sub(r'(<PointeeId Value=")(\d+)(")',
                      lambda m: m.group(1) + mapping.get(m.group(2), m.group(2)) + m.group(3), body)

    def finish(self, xml: str) -> str:
        return re.sub(r'<NextPointeeId Value="\d+"', f'<NextPointeeId Value="{self.next_pointee}"', xml, count=1)


def _skeleton(name: str) -> str:
    return (SKELETONS / name).read_text(encoding="utf-8")


def _set_track_id(body: str, track_id: int) -> str:
    return re.sub(r'^(<\w+Track) Id="\d+"', rf'\1 Id="{track_id}"', body, count=1)


def _set_name(body: str, name: str) -> str:
    body = re.sub(r'<EffectiveName Value="[^"]*" />', f"<EffectiveName Value={quoteattr(name)} />", body, count=1)
    body = re.sub(r'<UserName Value="[^"]*" />', f"<UserName Value={quoteattr(name)} />", body, count=1)
    return re.sub(r'<MemorizedFirstClipName Value="[^"]*" />', '<MemorizedFirstClipName Value="" />', body, count=1)


def _into_group(body: str, group_id: int) -> str:
    body = re.sub(r'<TrackGroupId Value="-?\d+" />', f'<TrackGroupId Value="{group_id}" />', body, count=1)
    return re.sub(r'(<AudioOutputRouting>\s*<Target Value=")AudioOut/Master("\s*/>\s*<UpperDisplayString Value=")Master(")',
                  r"\1AudioOut/GroupTrack\2Group\3", body, count=1)


def _set_sends(body: str, aux: Optional[str]) -> str:
    on = AUXES.index(aux) if aux else -1

    def sub(m):
        value = SEND_ON if int(m.group(2)) == on else SEND_OFF
        return m.group(1) + value + m.group(3)

    return re.sub(r'(<TrackSendHolder Id="(\d+)">\s*<Send>\s*<LomId Value="0" />\s*<Manual Value=")[^"]*(")',
                  sub, body)


_ARRANGER_EVENTS = re.compile(r"(<ArrangerAutomation>\s*)(<Events />|<Events>.*?</Events>)", re.S)


def _clear_arranger_clips(body: str) -> str:
    """Empty the track's arrangement (the first ArrangerAutomation is the main sequencer)."""
    return _ARRANGER_EVENTS.sub(r"\1<Events />", body, count=1)


def _insert_arranger_clips(body: str, clips: str) -> str:
    m = _ARRANGER_EVENTS.search(body)
    if m.group(2) != "<Events />" and "Clip " in m.group(2):
        raise ValueError("track already has arrangement clips")
    return body[:m.start(2)] + "<Events>\n" + clips + "\n</Events>" + body[m.end(2):]


def _audio_clip(stem: Stem, song: Song, clip_id: int) -> str:
    c = _skeleton("audio_clip.xml")
    end = f"{song.length:.10g}"
    seconds = stem.frames / stem.rate if stem.frames else song.length * 60 / song.bpm
    # warp straight at the song tempo
    c = re.sub(r'<AudioClip Id="\d+" Time="[^"]*"', f'<AudioClip Id="{clip_id}" Time="0"', c, count=1)
    for tag in ("CurrentEnd", "LoopEnd", "OutMarker", "HiddenLoopEnd"):
        c = re.sub(rf'<{tag} Value="[^"]*" />', f'<{tag} Value="{end}" />', c, count=1)
    c = re.sub(r'<Name Value="[^"]*" />', f"<Name Value={quoteattr(stem.name)} />", c, count=1)
    c = re.sub(r'<RelativePath Value="[^"]*" />', f"<RelativePath Value={quoteattr('MultiTracks/' + stem.file)} />", c)
    c = re.sub(r'<OriginalFileSize Value="\d+" />', f'<OriginalFileSize Value="{stem.size}" />', c)
    c = re.sub(r'<OriginalCrc Value="\d+" />', '<OriginalCrc Value="0" />', c)
    c = re.sub(r'<DefaultDuration Value="\d+" />', f'<DefaultDuration Value="{stem.frames}" />', c)
    c = re.sub(r'<DefaultSampleRate Value="\d+" />', f'<DefaultSampleRate Value="{stem.rate}" />', c)
    beat = 0.03125
    markers = (f'<WarpMarker Id="0" SecTime="0" BeatTime="0" />'
               f'<WarpMarker Id="1" SecTime="{beat * 60 / song.bpm:.17g}" BeatTime="{beat}" />')
    c = re.sub(r"<WarpMarkers>.*?</WarpMarkers>", f"<WarpMarkers>{markers}</WarpMarkers>", c, flags=re.S)
    return c


def _midi_clip(name: str, start: float, end: float, clip_id: int, color: Optional[int] = None) -> str:
    c = _skeleton("midi_clip.xml")
    length = end - start
    c = re.sub(r'<MidiClip Id="\d+" Time="[^"]*"', f'<MidiClip Id="{clip_id}" Time="{start:g}"', c, count=1)
    c = re.sub(r'<CurrentStart Value="[^"]*" />', f'<CurrentStart Value="{start:g}" />', c, count=1)
    c = re.sub(r'<CurrentEnd Value="[^"]*" />', f'<CurrentEnd Value="{end:g}" />', c, count=1)
    for tag in ("LoopEnd", "OutMarker"):
        c = re.sub(rf'<{tag} Value="[^"]*" />', f'<{tag} Value="{length:g}" />', c, count=1)
    c = re.sub(r'<Name Value="[^"]*" />', f"<Name Value={quoteattr(name)} />", c, count=1)
    if color is not None:
        c = re.sub(r'<Color Value="\d+" />', f'<Color Value="{color}" />', c, count=1)
    return c


def _rename_returns(xml: str) -> str:
    returns = [t for t in als.tracks(xml) if t.kind == "ReturnTrack"]
    if len(returns) != len(AUXES):
        raise ValueError(f"template has {len(returns)} return tracks; expected {len(AUXES)}")
    for t, name in reversed(list(zip(returns, AUXES))):
        letter = chr(ord("A") + returns.index(t))
        body = t.body(xml)
        body = re.sub(r'<EffectiveName Value="[^"]*" />', f"<EffectiveName Value={quoteattr(letter + '-' + name)} />", body, count=1)
        body = re.sub(r'<UserName Value="[^"]*" />', f"<UserName Value={quoteattr(name)} />", body, count=1)
        xml = xml[:t.start] + body + xml[t.end:]
    return xml


def _set_tempo(xml: str, bpm: float, numerator: int) -> str:
    m = xml.find("<MasterTrack")
    head, master = xml[:m], xml[m:]
    tempo = master.find("<Tempo>")
    end = master.find("</Tempo>", tempo)
    block = master[tempo:end]
    block = re.sub(r'<Manual Value="[^"]*" />', f'<Manual Value="{bpm:g}" />', block, count=1)
    target = re.search(r'<AutomationTarget Id="(\d+)"', block).group(1)
    master = master[:tempo] + block + master[end:]
    # the tempo automation lane holds the starting value too
    master = re.sub(rf'(<PointeeId Value="{target}" />.*?<FloatEvent Id="\d+" Time="-63072000" Value=")[^"]*(")',
                    rf"\g<1>{bpm:g}\2", master, count=1, flags=re.S)
    if numerator != 4:
        raise ValueError("only 4/4 songs are supported so far")
    return head + master


def build(song: Song, template: Path) -> str:
    xml = als.read_als(template)
    ids = _Ids(xml)
    xml = _rename_returns(xml)
    xml = _set_tempo(xml, song.bpm, song.numerator)
    xml = re.sub(r"<Locators>\s*<Locators>.*?</Locators>\s*</Locators>",
                 "<Locators>\n\t\t\t<Locators />\n\t\t</Locators>", xml, count=1, flags=re.S)

    # Pull the template's own tracks out; they go into the song group
    own = [t for t in als.tracks(xml) if t.kind in ("MidiTrack", "AudioTrack")]
    bodies = {t.name: t.body(xml) for t in own}
    insert_at = own[0].start
    for t in reversed(own):
        rest = xml[t.end:]
        xml = xml[:t.start] + rest[len(rest) - len(rest.lstrip()):]

    group_id = ids.track()
    group = _skeleton("group_track.xml")
    group = _set_track_id(ids.renumber(group), group_id)
    group = _set_name(group, f"{song.title} {song.numerator}/4 {song.bpm:g}bpm")
    group = _set_sends(group, None)
    parts = [group]

    clip_id = 0
    by_name = {s.name.lower(): s for s in song.stems}

    def audio_track(stem: Stem) -> str:
        nonlocal clip_id
        body = ids.renumber(_skeleton("audio_track.xml"))
        body = _set_track_id(body, ids.track())
        body = _set_name(body, stem.name)
        body = _into_group(body, group_id)
        body = _set_sends(body, stem.aux)
        body = _insert_arranger_clips(body, _audio_clip(stem, song, clip_id))
        clip_id += 1
        return body

    def template_track(name: str, new_name: Optional[str] = None, clear: bool = False) -> str:
        body = ids.renumber(bodies[name])
        body = _set_track_id(body, ids.track())
        if new_name:
            body = _set_name(body, new_name)
        if clear:
            body = _clear_arranger_clips(body)
        return _into_group(body, group_id)

    ordered = [s for s in song.stems if re.search(r"click", s.name, re.I)] + \
              [s for s in song.stems if re.search(r"guide", s.name, re.I)]
    rest = [s for s in song.stems if s not in ordered]
    for s in ordered:
        parts.append(audio_track(s))

    sections = template_track("Sections", clear=True)
    clips = "\n".join(_midi_clip(n, a, b, i) for i, (n, a, b) in enumerate(sections_for_ableset(song)))
    parts.append(_insert_arranger_clips(sections, clips))

    for s in rest:
        parts.append(audio_track(s))

    lyrics_template = next((n for n in bodies if "lyric" in n.lower()), None)
    for n in bodies:
        if n != "Sections" and n != lyrics_template:
            parts.append(template_track(n))
    if lyrics_template:
        parts.append(template_track(lyrics_template, "Lyrics 1 Line +LYRICS", clear=True))
        parts.append(template_track(lyrics_template, "Lyrics 2 Line +LYRICS", clear=True))

    xml = xml[:insert_at] + "\n\t\t\t".join(parts) + "\n\t\t\t" + xml[insert_at:]
    return ids.finish(xml)


def output_path(song: Song) -> Path:
    return song.folder / OUTPUT_FOLDER / f"{song.title}.als"
