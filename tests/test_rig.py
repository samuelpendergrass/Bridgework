"""Where a set's sound and MIDI go (rig.py): Settings' choices written over the template's, blank meaning the template's."""
import re
from pathlib import Path

import pytest

from bridgework import als, app, build_notes, midi_ports, rig, service
from bridgework import production as prod
from bridgework import song_import as si

AUXES = ["Drums", "Bass", "Keys", "Pads"]
LAYOUT = service.Layout([], [], [(0.0, 120.0)], [])


@pytest.fixture(autouse=True)
def auxes():
    si.configure({"auxes": AUXES, "stem_rules": []})
    yield
    si.configure({})
    si.use_template("<MasterTrack></MasterTrack>")


def routing(tag, target="AudioOut/Main", upper="Main", lower=""):
    return f'<{tag}><Target Value="{target}" /><UpperDisplayString Value="{upper}" /><LowerDisplayString Value="{lower}" /></{tag}>'


def track(kind, tid, name, group=-1, out="", on=(), db=0.0, midi_out="", midi_in="", sends=4):
    """One of the template's tracks, with the parts of it that matter here."""
    holders = "".join(f'<TrackSendHolder Id="{i}"><Send><LomId Value="0" /><Manual Value="{0.5 if i in on else 0.0003162277571}" /></Send>'
                      f'</TrackSendHolder>' for i in range(sends))
    body = (f'<{kind} Id="{tid}"><Name><EffectiveName Value="{name}" /><UserName Value="{name}" /></Name><Color Value="1" />'
            f'<TrackGroupId Value="{group}" /><DeviceChain>')
    body += routing("MidiInputRouting", *([f"MidiIn/External.Dev:{midi_in}/9", midi_in, "Ch. 10"] if midi_in else ["MidiIn/None"]))
    body += prod.set_output(routing("AudioOutputRouting"), out) if out else routing("AudioOutputRouting")
    body += routing("MidiOutputRouting", *([f"MidiOut/External.Dev:{midi_out}/0", midi_out, "Ch. 1"] if midi_out else ["MidiOut/None"]))
    body += (f'<Mixer><Sends>{holders}</Sends><Speaker><LomId Value="0" /><Manual Value="true" /></Speaker>'
             f'<Volume><LomId Value="0" /><Manual Value="{10 ** (db / 20):.10g}" /></Volume></Mixer>')
    return body + f'<MainSequencer><ArrangerAutomation><Events /></ArrangerAutomation></MainSequencer></DeviceChain></{kind}>'


PLAIN = track("MidiTrack", 1, "Sections") + track("MidiTrack", 2, "Lyrics", midi_out="Old port")
GROUPS = (track("GroupTrack", 10, "PRODUCTIONS") + track("AudioTrack", 11, "LTC", 10, "25", db=-10)
          + track("AudioTrack", 12, "Video C", 10, "1/2", db=-15) + track("AudioTrack", 13, "Video D", 10, "3/4", db=-5)
          + track("GroupTrack", 14, "Trigger Gates") + track("AudioTrack", 15, "Kick Enable", 14, "26")
          + track("MidiTrack", 16, "Drum Pad", on=[1], midi_in="Old drum pad")
          + track("GroupTrack", 17, "Pad Group", on=[3]) + track("MidiTrack", 18, "Pad Warm", 17) + track("MidiTrack", 19, "Pad Clouds", 17))


def template(tmp_path, tracks=PLAIN + GROUPS) -> Path:
    returns = "".join(track("ReturnTrack", 30 + i, n, out=f"{5 + 2 * i}/{6 + 2 * i}", sends=0) for i, n in enumerate(AUXES))
    main = ('<MainTrack><AutomationEnvelopes><Envelopes><AutomationEnvelope Id="0"><EnvelopeTarget><PointeeId Value="8" /></EnvelopeTarget>'
            '<Automation><Events><FloatEvent Id="0" Time="-63072000" Value="120" /></Events></Automation></AutomationEnvelope></Envelopes>'
            '</AutomationEnvelopes><DeviceChain>' + prod.set_output(routing("AudioOutputRouting"), "1/2") +
            '<Mixer><Tempo><Manual Value="120" /><AutomationTarget Id="8" /></Tempo><TimeSignature><Manual Value="201" /></TimeSignature>'
            '</Mixer></DeviceChain></MainTrack><PreHearTrack><DeviceChain>' + prod.set_output(routing("AudioOutputRouting"), "1/2")
            + '</DeviceChain></PreHearTrack>')
    f = tmp_path / "Config" / "Template" / "Template.als"
    f.parent.mkdir(parents=True, exist_ok=True)
    als.write_als(f, f'<Ableton><LiveSet><NextPointeeId Value="1000" /><Tracks>{tracks}{returns}</Tracks>{main}'
                     f'<Locators><Locators /></Locators></LiveSet></Ableton>')
    return f


def built(tmp_path, settings=None, tracks=PLAIN + GROUPS):
    """(the service set's tracks by name, its XML, the notes)"""
    f, notes = template(tmp_path, tracks), []
    xml = service.build(LAYOUT, f, tmp_path / "out.als", production=prod.plan_for(tmp_path, {}, settings or {}, f), notes=notes)
    ids = re.findall(r'<(?:\w+Track|[\w.]*(?:Target|Pointee)[\w.]*) Id="(\d+)"', xml)
    tracks_ = re.findall(r'<\w+Track Id="(\d+)"', xml)
    assert len(tracks_) == len(set(tracks_)) and ids
    got = prod.template_tracks(xml) + [prod.TTrack(t.kind, t.name, t.start, t.end, 0, -1) for t in als.tracks(xml) if t.kind == "ReturnTrack"]
    return {t.name: t.body(xml) for t in got}, xml, notes


def sends(body):
    return rig._sends(body)


def test_blank_settings_change_nothing_the_template_says(tmp_path):
    t, xml, notes = built(tmp_path)
    got = rig.info(xml)
    assert [r["out"] for r in got["returns"]] == ["5/6", "7/8", "9/10", "11/12"] and (got["main"], got["cue"]) == ("1/2", "1/2")
    assert rig._midi(t["Lyrics Default +LYRICS"], "MidiOutputRouting") == {"port": "Old port", "channel": 1}
    assert rig._midi(t["Drum Pad"], "MidiInputRouting") == {"port": "Old drum pad", "channel": 10}
    assert sends(t["Pad Group"]) == {3: 0.5} and sends(t["Drum Pad"]) == {1: 0.5} and not notes
    assert [rig.level_of(t[n]) for n in ("LTC", "Video C", "Video D")] == [-10, -15, -5]      # each video track's own


def test_every_choice_is_written(tmp_path):
    t, xml, notes = built(tmp_path, {
        "rig": {"aux_outs": {"Bass": "40"}, "main": "31/32", "cue": "29/30", "lyrics": {"port": 'Net "A" & B', "channel": 3},
                "drum_in": {"port": "New pad", "channel": 0}, "pads_aux": "Keys", "drum_aux": "Drums"},
        "video_tracks": [{"name": "Video D", "out": "", "db": -3}, {"name": "Left", "out": "7/8"}],
        "trigger_tracks": [{"name": "Snare", "out": "27", "db": -6}], "ltc": {"out": "28", "name": "Timecode", "db": -20}})
    got = rig.info(xml)
    assert [r["out"] for r in got["returns"]] == ["5/6", "40", "9/10", "11/12"] and (got["main"], got["cue"]) == ("31/32", "29/30")
    for n in ("Lyrics Default +LYRICS", "ProPresenter Items", "Español +LYRICS"):
        assert rig._midi(t[n], "MidiOutputRouting") == {"port": 'Net "A" & B', "channel": 3}
    assert rig._midi(t["Drum Pad"], "MidiInputRouting") == {"port": "New pad", "channel": 0}
    assert sends(t["Pad Group"]) == {2: 0.5} and not sends(t["Pad Warm"]) and sends(t["Drum Pad"]) == {0: 0.5}
    out = {n: (prod.output_of(t[n]), rig.level_of(t[n])) for n in ("Video D", "Left", "Snare", "Timecode")}
    assert out == {"Video D": ("3/4", -3), "Left": ("7/8", -15), "Snare": ("27", -6), "Timecode": ("28", -20)}
    assert "Video C" not in t and not notes


def test_a_template_without_them_gets_its_tracks(tmp_path):
    settings = {"video_tracks": [{"name": "Left", "out": "1/2", "db": -4}, {"name": "Right", "out": ""}],
                "trigger_tracks": [{"name": "Kick", "out": "26"}], "ltc": {"out": "25"}, "rig": {"lyrics": {"port": "Net", "channel": 1}}}
    t, xml, notes = built(tmp_path, settings, tracks="")
    group = next(x for x in prod.template_tracks(xml) if x.name == "PRODUCTIONS")
    assert {x.name for x in prod.template_tracks(xml) if x.group == group.id} == {"Left", "Right", "Kick", "LTC"}
    assert [prod.output_of(t[n]) for n in ("Left", "Kick", "LTC")] == ["1/2", "26", "25"] and rig.level_of(t["Left"]) == -4
    assert 'Target Value="AudioOut/None"' in t["Right"] and not sends(t["Right"])           # never into the speakers
    assert [(n.kind, str(n).split(" has")[0]) for n in notes] == [("video-output", "Right")]
    assert "Sections" in t and rig._midi(t["Lyrics Default +LYRICS"], "MidiOutputRouting")["port"] == "Net"
    assert {len(re.findall("<TrackSendHolder ", b)) for n, b in t.items() if n[2:] not in AUXES} == {len(AUXES)}


def test_a_bare_template_gets_only_what_it_needs(tmp_path):
    t, xml, notes = built(tmp_path, {}, tracks="")
    assert "PRODUCTIONS" not in t and "LTC" not in t and [n.kind for n in notes] == ["lyrics-output"]


def test_production_tracks_outside_a_group_are_used(tmp_path):
    t, xml, _ = built(tmp_path, {"ltc": {"out": "30"}}, tracks=PLAIN + track("AudioTrack", 5, "LTC", db=-10) + track("AudioTrack", 6, "Video C", out="1/2", db=-7))
    assert (prod.output_of(t["LTC"]), rig.level_of(t["LTC"])) == ("30", -10) and rig.level_of(t["Video C"]) == -7
    assert sum(x.name == "LTC" for x in prod.template_tracks(xml)) == 1


def test_no_group_is_left_empty(tmp_path):
    t, _, _ = built(tmp_path, {"trigger_tracks": []})
    assert "Trigger Gates" not in t and "PRODUCTIONS" in t and "Pad Group" in t


def test_the_pads_send_from_where_the_template_sent(tmp_path):
    own = PLAIN + track("GroupTrack", 17, "Pad Group") + track("MidiTrack", 18, "Pad Warm", 17, on=[0, 3]) + track("MidiTrack", 19, "Pad Clouds", 17, on=[3])
    t, _, _ = built(tmp_path, {"rig": {"pads_aux": "Bass"}}, own)
    assert [sends(t[n]) for n in ("Pad Group", "Pad Warm", "Pad Clouds")] == [{}, {1: 0.5}, {1: 0.5}]
    none = PLAIN + track("GroupTrack", 17, "Pad Group") + track("MidiTrack", 18, "Pad Warm", 17)
    t, _, _ = built(tmp_path, {"rig": {"pads_aux": "Bass"}}, none)
    assert sends(t["Pad Group"]) == {1: 1.0} and not sends(t["Pad Warm"])


def test_outputs_and_pads_stay_with_their_aux_return_when_others_change(tmp_path):
    has = prod.template_info(template(tmp_path))["rig"]
    assert has["pads_aux"] == [3] and has["drum_aux"] == [1]
    row = lambda n, was=None, **k: {"name": n, "was": n if was is None else was, **k}
    got = rig.follow_auxes({}, AUXES, [row("Drums"), row("Keyboards", "Keys"), row("Pads", out="50"), row("New", "")], has)
    assert got["aux_outs"] == {"Keyboards": "9/10", "Pads": "50"}        # Keys moved up: the template's output for it, written down
    assert got["pads_aux"] == "Pads" and got["drum_aux"] == "Bass"       # Bass is gone: the build says so
    assert rig.follow_auxes({}, AUXES, [row(n) for n in AUXES], has) == rig.clean({})
    renamed = rig.follow_auxes({"aux_outs": {"Keys": "40"}, "pads_aux": "Keys"}, AUXES, [row("Drums"), row("Bass"), row("Organ", "Keys"), row("Pads")], has)
    assert renamed["aux_outs"] == {"Organ": "40"} and renamed["pads_aux"] == "Organ"
    t, _, notes = built(tmp_path, {"rig": {"drum_aux": "Gone"}})
    assert not sends(t["Drum Pad"]) and [n.kind for n in notes] == ["pads-aux"]


def test_outputs_are_checked():
    for bad in ({"main": "2/3"}, {"aux_outs": {"Keys": "x"}}, {"cue": "0"}):
        with pytest.raises(ValueError):
            rig.clean(bad)
    assert rig.load({"rig": {"main": "2/3"}}) == rig.clean(None) == rig.EMPTY
    assert app.clean_video_tracks([{"name": "A", "db": "-7.5"}])[0]["db"] == -7.5 and "db" not in app.clean_video_tracks([{"name": "A", "db": ""}])[0]


def test_the_default_pad_is_picked_in_settings(tmp_path):
    pads = ["Pad Warm", "Pad Clouds"]
    assert prod.default_pad(pads, "pad warm") == "Pad Warm" and prod.default_pad(pads, "Gone") == prod.default_pad(pads) == "Pad Clouds"


def test_a_port_this_mac_lacks_is_worth_a_look(tmp_path, monkeypatch):
    settings = {"rig": {"lyrics": {"port": "Net", "channel": 1}, "drum_in": {"port": "Kit", "channel": 10}}}
    assert not built(tmp_path, settings)[2]                               # the ports can't be listed here: nothing to say
    monkeypatch.setattr(midi_ports, "outputs", lambda: ["Net"])
    monkeypatch.setattr(midi_ports, "inputs", lambda: ["Other"])
    notes = built(tmp_path, settings)[2]
    assert [n.kind for n in notes] == ["midi-port"] and "“Kit”" in notes[0] and build_notes.KINDS["midi-port"][0] == build_notes.CHECK


def test_a_song_set_uses_them_too(tmp_path):
    song = si.Song(tmp_path / "A", "A", "G", 100.0, 4, [], [si.Section("Intro", 0), si.Section("End", 16)], length=20)
    xml = si.build(song, template(tmp_path), rig=rig.clean({"aux_outs": {"Keys": "44"}, "lyrics": {"port": "Net", "channel": 2}}))
    assert [r["out"] for r in rig.info(xml)["returns"]] == ["5/6", "7/8", "44", "11/12"]
    t = next(t for t in als.tracks(xml) if t.name == "Lyrics Default +LYRICS")
    assert rig._midi(t.body(xml), "MidiOutputRouting") == {"port": "Net", "channel": 2}
