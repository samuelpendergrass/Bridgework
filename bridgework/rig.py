"""Where a set's sound and MIDI go, from Settings (Config/settings.json `rig`), written over what the template has.

The template (Config/Template/Template.als) keeps what makes sound: the pads, the drum kit, effects. Everything that is a
choice is here, and blank always means "as the template has it":

  aux_outs   {Aux Return: output}      Settings > Stems
  main, cue  outputs                   Settings > Stems (the Main, and Live's Cue: what headphones hear)
  lyrics     {port, channel}           Settings > Lyrics: the MIDI that drives ProPresenter
  drum_in    {port, channel}           Settings > Production tracks: what plays the Drum Pad (channel 0: all of them)
  pads_aux, drum_aux  an Aux Return    Settings > Production tracks
  pad_default  a pad track's name      Settings > Production tracks

It's shared by every Mac. A set is often built on one and played on another, so a MIDI port is the one on the Mac that
plays services, and not having it here is only worth a look (`missing_ports`).

Tracks the builds need and the template doesn't have (Sections, the lyrics, and the LTC, video and trigger tracks Settings
asks for) are made here too, so the builds find them as if the template had them.
"""
from __future__ import annotations

import math
import re
from typing import Dict, List, Optional, Tuple
from xml.sax.saxutils import unescape

from . import als
from . import song_import as si

OFF = 0.001                         # a send below this (-60 dB) is off; Live's lowest is 0.000316
EMPTY = {"aux_outs": {}, "main": "", "cue": "", "lyrics": {"port": "", "channel": 1}, "drum_in": {"port": "", "channel": 0},
         "pads_aux": "", "drum_aux": "", "pad_default": ""}


# ---- the setting ---------------------------------------------------------------------------

def _text(v, most: int = 100) -> str:
    return re.sub(r"\s+", " ", str(v or "")).strip()[:most]


def clean_out(raw, what: str) -> str:
    out = _text(raw, 10)
    if out:
        try:
            _target(out)
        except ValueError as e:
            raise ValueError(f"{what}: {e}")
    return out


def _port(raw, lowest: int) -> dict:
    raw = raw if isinstance(raw, dict) else {}
    try:
        ch = int(raw.get("channel"))
    except (TypeError, ValueError):
        ch = lowest
    return {"port": _text(raw.get("port")), "channel": ch if lowest <= ch <= 16 else lowest}


def clean(raw) -> dict:
    """The whole setting, checked; what's missing is blank. Raises ValueError for an output that isn't one."""
    raw = raw if isinstance(raw, dict) else {}
    outs = raw.get("aux_outs") if isinstance(raw.get("aux_outs"), dict) else {}
    got = {_text(k, 40): clean_out(v, str(k)) for k, v in outs.items()}
    return {"aux_outs": {k: v for k, v in got.items() if k and v}, "main": clean_out(raw.get("main"), "Main"),
            "cue": clean_out(raw.get("cue"), "Headphones"), "lyrics": _port(raw.get("lyrics"), 1), "drum_in": _port(raw.get("drum_in"), 0),
            "pads_aux": _text(raw.get("pads_aux"), 40), "drum_aux": _text(raw.get("drum_aux"), 40),
            "pad_default": _text(raw.get("pad_default"))}


def load(settings: dict) -> dict:
    """From the shared settings; a hand-edited one that can't be read counts as blank."""
    try:
        return clean(settings.get("rig"))
    except ValueError:
        return clean(None)


def follow_auxes(rig: dict, old: List[str], rows: List[dict], template: dict) -> dict:
    """The setting after the Aux Returns changed to `rows` ([{name, was, out?}]; `old`: the names before). The template's
    returns are matched by position, so one that moved up because another was removed has the output it had written down,
    and the pads and the Drum Pad stay with the Aux Return they were going to."""
    rig = clean(rig)
    have = [r["out"] for r in template.get("returns") or []]
    now, outs = {}, {}
    for i, r in enumerate(rows):
        name, was = _text(r.get("name"), 40), _text(r.get("was"), 40)
        if was in old:
            now[was] = (i, name)
        out = clean_out(r["out"], name) if "out" in r else rig["aux_outs"].get(was, "")
        if not out and was in old and old.index(was) != i and old.index(was) < len(have):
            out = have[old.index(was)]
        if out:
            outs[name] = out
    rig["aux_outs"] = outs
    for key in ("pads_aux", "drum_aux"):
        if rig[key]:
            rig[key] = now.get(rig[key], (0, rig[key]))[1]
        elif len(template.get(key) or []) == 1 and template[key][0] < len(old):
            n = template[key][0]
            i, name = now.get(old[n], (None, old[n]))      # removed: its old name, so the build says it's gone
            if i != n:
                rig[key] = name
    return rig


# ---- a track's routing -----------------------------------------------------------------------

def _target(out: str) -> Tuple[str, str]:
    from . import production
    body = production.set_output('<AudioOutputRouting><Target Value="" /><UpperDisplayString Value="" />'
                                 '<LowerDisplayString Value="" /></AudioOutputRouting>', out)
    return re.search(r'Target Value="([^"]*)"', body).group(1), out


def _route(body: str, tag: str, target: str, upper: str, lower: str) -> str:
    from .cues import _attr
    return re.sub(rf'(<{tag}>\s*<Target Value=)"[^"]*"(\s*/>\s*<UpperDisplayString Value=)"[^"]*"(\s*/>\s*<LowerDisplayString Value=)"[^"]*"',
                  lambda m: m.group(1) + _attr(target) + m.group(2) + _attr(upper) + m.group(3) + _attr(lower), body, count=1)


def _midi(body: str, tag: str) -> Optional[dict]:
    """{port, channel} of a track's MIDI From or MIDI To, when it's a port. Channel 0: all."""
    m = re.search(rf'<{tag}>\s*<Target Value="Midi(?:In|Out)/External\.Dev:([^"]*)/(-?\d+)"', body)
    return {"port": unescape(m.group(1), {"&quot;": '"', "&apos;": "'"}), "channel": int(m.group(2)) + 1} if m else None


def _sends(body: str) -> Dict[int, float]:
    """{return's place: level} of the sends that are on."""
    got = re.findall(r'<TrackSendHolder Id="(\d+)">\s*<Send>\s*<LomId Value="0" />\s*<Manual Value="([^"]*)"', body)
    return {int(k): float(v) for k, v in got if float(v) > OFF}


def _send_to(body: str, place: int, level: float) -> str:
    return re.sub(r'(<TrackSendHolder Id="(\d+)">\s*<Send>\s*<LomId Value="0" />\s*<Manual Value=")[^"]*(")',
                  lambda m: m.group(1) + (f"{level:.10g}" if int(m.group(2)) == place else si.SEND_OFF) + m.group(3), body)


def level_of(body: str) -> Optional[float]:
    """A track's fader in dB."""
    m = re.search(r'<Volume>\s*<LomId Value="0" />\s*<Manual Value="([^"]*)"', body)
    return round(20 * math.log10(float(m.group(1))), 1) if m and float(m.group(1)) > 0 else None


def _span(xml: str, *tags: str) -> Optional[Tuple[int, int]]:
    for tag in tags:
        m = re.search(rf"<{tag}\b", xml)
        end = xml.find(f"</{tag}>", m.start()) if m else -1
        if end > 0:
            return m.start(), end
    return None


MAIN, CUE = ("MainTrack", "MasterTrack"), ("PreHearTrack",)


def _is_drum_pad(t) -> bool:
    return t.kind != "GroupTrack" and re.search(r"drum\s*pad", t.name, re.I) is not None


def _pad_family(ts) -> list:
    """The pads and the groups they're in."""
    from . import production as prod
    by_id = {t.id: t for t in ts}
    pads = [t for t in ts if prod.is_pad(t, by_id)]
    groups = {g.id for p in pads for g in prod.ancestors(p, by_id)}
    return [t for t in ts if t in pads or t.id in groups]


def info(xml: str) -> dict:
    """What the template has for each of these, for Settings to show beside a blank choice."""
    from . import production as prod
    ts = prod.template_tracks(xml)
    part = lambda *tags: prod.output_of(xml[slice(*_span(xml, *tags))]) if _span(xml, *tags) else ""
    on = lambda tracks: sorted({k for t in tracks for k in _sends(t.body(xml))})
    drum = [t for t in ts if _is_drum_pad(t)]
    lyrics = next((t for t in ts if t.kind == "MidiTrack" and t.group == -1 and "lyric" in t.name.lower()), None)
    levels = [(t.name, level_of(t.body(xml))) for t in ts if t.kind == "AudioTrack"]
    return {"returns": [{"name": t.name, "out": prod.output_of(t.body(xml))} for t in als.tracks(xml) if t.kind == "ReturnTrack"],
            "main": part(*MAIN), "cue": part(*CUE), "lyrics": _midi(lyrics.body(xml), "MidiOutputRouting") if lyrics else None,
            "drum_in": _midi(drum[0].body(xml), "MidiInputRouting") if drum else None,
            "pads_aux": on(_pad_family(ts)), "drum_aux": on(drum), "levels": {n: db for n, db in levels if db is not None}}


# ---- written into a set ----------------------------------------------------------------------

def _edit(xml: str, tracks, change) -> str:
    for t in sorted(tracks, key=lambda t: t.start, reverse=True):
        xml = xml[:t.start] + change(t, xml[t.start:t.end]) + xml[t.end:]
    return xml


def _first_track(xml: str) -> int:
    t = next(als.tracks(xml), None)
    return t.start if t else xml.index("<Tracks>") + len("<Tracks>")


def _add_midi(xml: str, ids, name: str) -> Optional[str]:
    """`xml` with an empty MIDI track called `name` above its others. None when there's nothing to make one from: before
    Live 12 that's a plain MIDI track of the template's own."""
    if si.LIVE12:
        body = si._skeleton("midi_track.xml").strip()
    else:
        body = next((t.body(xml) for t in als.tracks(xml) if t.kind == "MidiTrack" and
                     re.search(r"<Devices />|<Devices>\s*</Devices>", t.body(xml)) and "<AutomationEnvelope " not in t.body(xml)), None)
        if body is None:
            return None
        body = re.sub(r"(<ClipSlot>\s*)<Value>.*?</Value>(\s*</ClipSlot>)", r"\1<Value />\2", body, flags=re.S)
        body = si._clear_arranger_clips(_route(body, "MidiOutputRouting", "MidiOut/None", "None", ""))
        body = re.sub(r'<TrackGroupId Value="-?\d+" />', '<TrackGroupId Value="-1" />', body, count=1)
    body = si._set_name(si._set_track_id(ids.renumber(body), ids.track()), name)
    at = _first_track(xml)
    return xml[:at] + body + "\n\t\t\t" + xml[at:]


def prepare(xml: str, ids, rig: Optional[dict], notes: Optional[list] = None) -> str:
    """The template with these choices in it, and the Sections and lyrics tracks it lacks. Called once its return tracks
    are the Aux Returns (si._rename_returns). `notes` collects (text, build_notes kind)."""
    from . import cues, production as prod
    rig, notes = rig or clean(None), notes if notes is not None else []
    plain = [t for t in prod.template_tracks(xml) if t.group == -1 and t.kind in ("MidiTrack", "AudioTrack")]
    if not any(t.name == "Sections" for t in plain):
        made = _add_midi(xml, ids, "Sections")
        if made is None:
            raise ValueError("Template.als has no Sections track. In Live, add an empty MIDI track called Sections to it and save.")
        xml = made
    if not any("lyric" in t.name.lower() for t in plain):
        made = _add_midi(xml, ids, "Lyrics")
        if made is not None and not rig["lyrics"]["port"]:
            notes.append(("The lyrics have no MIDI output, so ProPresenter won't follow: pick one in Settings > Lyrics", "lyrics-output"))
        xml = made or xml

    outs = {si.canon_aux(k): v for k, v in rig["aux_outs"].items()}
    returns = [t for t in als.tracks(xml) if t.kind == "ReturnTrack"]
    place = {t.start: outs.get(name) for t, name in zip(returns, si.AUXES)}
    xml = _edit(xml, [t for t in returns if place.get(t.start)], lambda t, b: prod.set_output(b, place[t.start]))
    for out, tags in ((rig["main"], MAIN), (rig["cue"], CUE)):
        span = _span(xml, *tags) if out else None
        if span:
            xml = xml[:span[0]] + prod.set_output(xml[slice(*span)], out) + xml[span[1]:]

    ts = prod.template_tracks(xml)
    if rig["lyrics"]["port"]:
        xml = _edit(xml, [t for t in ts if t.kind == "MidiTrack" and t.group == -1 and "lyric" in t.name.lower()],
                    lambda t, b: cues.set_output(b, rig["lyrics"]["port"], rig["lyrics"]["channel"]))
    if rig["drum_in"]["port"]:
        port, ch = rig["drum_in"]["port"], rig["drum_in"]["channel"]
        xml = _edit(xml, [t for t in prod.template_tracks(xml) if _is_drum_pad(t)],
                    lambda t, b: _route(b, "MidiInputRouting", f"MidiIn/External.Dev:{port}/{ch - 1}", port, f"Ch. {ch}" if ch else "All Channels"))
    for key, pick, what in (("pads_aux", _pad_family, "pads"), ("drum_aux", lambda ts: [t for t in ts if _is_drum_pad(t)], "Drum Pad")):
        family = pick(prod.template_tracks(xml)) if rig[key] else []
        if family:
            aux = si.canon_aux(rig[key])
            if aux is None:
                notes.append((f"The {what} {'go' if key == 'pads_aux' else 'goes'} to {rig[key]}, which isn't an Aux Return any more: "
                              "pick another in Settings > Production tracks", "pads-aux"))
            xml = _send_family(xml, family, si.AUXES.index(aux) if aux else -1)
    return xml


def _send_family(xml: str, family: list, place: int) -> str:
    """Point tracks at one return, as loud as they fed theirs: whichever of them did the sending keeps doing it. None did:
    the outermost ones start to."""
    ids = {t.id for t in family}
    level = {t.id: max(_sends(t.body(xml)).values(), default=0) for t in family}
    if not any(level.values()):
        level = {t.id: 0 if t.group in ids else float(si.SEND_ON) for t in family}
    return _edit(xml, family, lambda t, b: _send_to(b, place if level[t.id] else -1, level[t.id]))


def add_production(xml: str, ids, plan) -> Tuple[str, set]:
    """The template with a track to copy for each kind Settings asks for and its groups don't hold: its own one from outside
    a group, or a new one. In PRODUCTIONS, which is made if need be. Also the ids of the tracks made from nothing."""
    from . import production as prod
    made = set()
    if plan is None:
        return xml, made
    ts = prod.template_tracks(xml)
    by_id = {t.id: t for t in ts}
    new = []
    for want, is_one, name in ((plan.triggers, lambda t: prod.is_trigger(t, by_id), "Trigger"), (plan.videos, prod.is_video, "Video"),
                               ((plan.ltc or {}).get("out"), prod.is_ltc, "LTC")):
        have = [t for t in ts if is_one(t)]
        if not want or any(prod.is_kept(t, by_id) for t in have):
            continue
        for t in have:
            new.append((t.body(xml), t.name, False))
        if not have:
            body = re.sub(r'(<AudioOutputRouting>\s*<Target Value=")[^"]*("\s*/>\s*<UpperDisplayString Value=")[^"]*(")',
                          r"\1AudioOut/None\2Sends Only\3", si._set_sends(si._skeleton("audio_track.xml").strip(), None), count=1)
            new.append((body, name, True))
    if not new:
        return xml, made
    group = next((t for t in ts if t.kind == "GroupTrack" and re.fullmatch(r"productions( group)?", t.name.strip(), re.I)), None)
    parts = []
    if group is None:
        gid, at = ids.track(), _first_track(xml)
        body = si._set_name(si._set_track_id(ids.renumber(si._skeleton("group_track.xml").strip()), gid), "PRODUCTIONS")
        parts.append(si._set_sends(body, None))
    else:
        gid, at = group.id, group.end
    for body, name, fresh in new:
        tid = ids.track()
        body = si._set_name(si._set_track_id(ids.renumber(body), tid), name)
        parts.append(re.sub(r'<TrackGroupId Value="-?\d+" />', f'<TrackGroupId Value="{gid}" />', body, count=1))
        if fresh:
            made.add(tid)
    block = "\n\t\t\t".join(parts)
    return (xml[:at] + block + "\n\t\t\t" + xml[at:] if group is None else xml[:at] + "\n\t\t\t" + block + xml[at:]), made


def missing_ports(rig: dict, devices: List[dict] = ()) -> List[str]:
    """What to say about the MIDI ports a set uses that this Mac doesn't have. Nothing when they can't be listed."""
    from . import midi_ports
    outs, ins = midi_ports.outputs(), midi_ports.inputs()
    uses = [("lyrics go to", rig["lyrics"]["port"], outs), ("Drum Pad is played from", rig["drum_in"]["port"], ins)]
    uses += [(f"cues for {d['name']} go to", d.get("midi_out"), outs) for d in devices]
    return [f"The {what} the MIDI port “{port}”, which isn't on this Mac. That's fine if it's on the one that plays the set"
            for what, port, have in uses if port and have and port not in have]
