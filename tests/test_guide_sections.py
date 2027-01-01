"""guide_sections: a set's sections from its Guide track, by clip name or by listening (the "voice" is made up)."""
import array
import math
import random
import wave
from pathlib import Path

import pytest

from bridgework import als, guide_sections as gs, tools

RATE = 8000
CUES = ("Intro", "Verse", "Verse 1", "Chorus", "Pre Chorus", "Softly", "1", "2", "3", "4")


def word(name: str) -> array.array:
    """Half a second that sounds like nothing else: a few tones of its own, in three syllables."""
    r = random.Random(name)
    parts = [[(r.uniform(120, 900), r.uniform(0, 6)) for _ in range(4)] for _ in range(3)]
    n = int(RATE * 0.16)
    return array.array("h", [int(5000 * math.sin(math.pi * (i + 1) / (n + 1)) ** 0.3 * sum(math.sin(2 * math.pi * f * i / RATE + p) for f, p in s) / 2)
                             for s in parts for i in range(n)])


def wav(path: Path, samples) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(samples.tobytes())
    return path


def guide(path: Path, said, beats, bpm) -> Path:
    """A Guide recording: [(beat, word)], a little quieter than the cues and off their sample grid."""
    buf = array.array("h", bytes(2 * int(beats * 60 / bpm * RATE)))
    for beat, name in said:
        at = int(beat * 60 / bpm * RATE) + 3
        for i, v in enumerate(word(name)):
            buf[at + i] = int(v * 0.6)
    return wav(path, buf)


def counted(sections):
    """Each section called a bar early with the count after it, as MultiTracks does."""
    return [x for t, n in sections for x in [(t - 4, n), (t - 2, "3"), (t - 1, "4")]]


def clip(at, end, name="", file="", loop=0, bpm=None, off=False):
    marks = f'<WarpMarker SecTime="0" BeatTime="0" /><WarpMarker SecTime="{60 / bpm * 32}" BeatTime="32" />' if bpm else ""
    return (f'<AudioClip Id="0" Time="{at}"><CurrentEnd Value="{end}" /><Loop><LoopStart Value="{loop}" /></Loop><Name Value="{name}" />'
            f'<Disabled Value="{"true" if off else "false"}" /><SampleRef><FileRef><RelativePath Value="{file}" /></FileRef></SampleRef>'
            f'<IsWarped Value="{"true" if bpm else "false"}" /><WarpMarkers>{marks}</WarpMarkers></AudioClip>')


def audio(tid, name, clips, group=-1, on=True):
    return (f'<AudioTrack Id="{tid}"><Name><EffectiveName Value="{name}" /></Name><TrackGroupId Value="{group}" /><DeviceChain>'
            f'<Mixer><Speaker><Manual Value="{"true" if on else "false"}" /></Speaker></Mixer><MainSequencer><Sample><ArrangerAutomation>'
            f'<Events>{"".join(clips)}</Events></ArrangerAutomation></Sample></MainSequencer></DeviceChain></AudioTrack>')


def group(tid, name, on=True):
    return (f'<GroupTrack Id="{tid}"><Name><EffectiveName Value="{name}" /></Name><TrackGroupId Value="-1" /><DeviceChain><Mixer>'
            f'<Speaker><Manual Value="{"true" if on else "false"}" /></Speaker></Mixer></DeviceChain></GroupTrack>')


def midi(tid, name, clips=()):
    from bridgework import song_import as si
    events = "<Events>" + "".join(si._midi_clip(n, a, b, i) for i, (a, b, n) in enumerate(clips)) + "</Events>" if clips else "<Events />"
    return (f'<MidiTrack Id="{tid}"><Name><EffectiveName Value="{name}" /><UserName Value="{name}" /></Name><TrackGroupId Value="-1" />'
            f'<DeviceChain><Mixer><Volume><AutomationTarget Id="{tid * 10}" /></Volume></Mixer><MainSequencer><ClipTimeable><ArrangerAutomation>'
            f'{events}</ArrangerAutomation></ClipTimeable></MainSequencer><DeviceChain><Devices /></DeviceChain></DeviceChain></MidiTrack>')


def live_set(path: Path, tracks, tempo=((-63072000, 120),), meter=((-63072000, 201),)) -> Path:
    lane = lambda target, tag, ev: (f'<AutomationEnvelope Id="{target}"><EnvelopeTarget><PointeeId Value="{target}" /></EnvelopeTarget><Automation>'
                                    f'<Events>{"".join(f"<{tag} Time=\"{t}\" Value=\"{v}\" />" for t, v in ev)}</Events></Automation></AutomationEnvelope>')
    path.parent.mkdir(parents=True, exist_ok=True)
    als.write_als(path, f'<Ableton><LiveSet><NextPointeeId Value="5000" /><Tracks>{"".join(tracks)}</Tracks><MainTrack><AutomationEnvelopes><Envelopes>'
                        f'{lane(8, "FloatEvent", tempo)}{lane(9, "EnumEvent", meter)}</Envelopes></AutomationEnvelopes><DeviceChain><Mixer>'
                        f'<Tempo><Manual Value="{tempo[0][1]}" /><AutomationTarget Id="8" /></Tempo><TimeSignature><Manual Value="{meter[0][1]}" />'
                        f'<AutomationTarget Id="9" /></TimeSignature></Mixer></DeviceChain></MainTrack></LiveSet></Ableton>')
    return path


def cut(*labels):
    """Guide clips end to end: (start, name) ..., the last a bare end."""
    return [clip(a, b, n) for (a, n), (b, _) in zip(labels, labels[1:])]


@pytest.fixture
def root(tmp_path):
    for n in CUES:
        wav(tmp_path / "Config/Guide/English - Female" / f"English Female - {n}.wav", word(n))
    return tmp_path


def found(marks, on=True):
    return [(m.time, m.name) for m in marks if m.on or not on]


def written(path):
    xml = als.read_als(path)
    return gs._clips_there(gs.sections_track(xml).body(xml))


def test_a_guide_cut_into_named_clips_is_read_from_the_names(tmp_path):
    p = live_set(tmp_path / "s.als", [midi(1, "Lyrics +LYRICS"), audio(2, "Guide", cut((0, "Count In"), (4, "INTRO"), (20, "V1"), (36, "PreCH"),
                                      (44, "Big Drop"), (60, "OUTRO"), (72, "Guide"), (80, ""))), audio(3, "Bass", [clip(0, 78)])])
    s = gs.read(p)
    marks, problems = gs.find(s, gs.best(s.guides()))
    assert not problems
    # a section starts a bar after its clip; a name nobody knows is still his; the tail called Guide is nothing
    assert found(marks) == [(0, "Count In"), (8, "Intro"), (24, "Verse 1"), (40, "Pre-Chorus"), (48, "Big Drop"), (64, "Outro")]
    assert found(gs.find(s, ["2"], lead=0)[0])[1] == (4, "Intro")
    out, n = gs.write(p, [{"time": m.time, "name": m.name} for m in marks], ["2"])
    assert n == 6 and out.name == "s + sections.als" and als.read_als(p).count("Sections") == 0
    assert written(out)[0] == (0, 8, "Count In") and written(out)[-1] == (64, 80, "Outro")
    xml = als.read_als(out)
    ids = gs.re.findall(r'<AutomationTarget Id="(\d+)"', xml)
    assert len(ids) == len(set(ids)) and [t.name for t in als.tracks(xml)] == ["Lyrics +LYRICS", "Guide", "Sections", "Bass"]


def test_a_guide_that_isnt_cut_is_listened_to(root):
    said = [(0, "1"), (2, "2")] + counted([(8, "Intro"), (24, "Verse 1"), (40, "Pre Chorus"), (48, "Mystery"), (64, "Chorus"), (80, "Mystery")]) + [(70, "Softly")]
    guide(root / "Set/Guide.wav", sorted(said), 96, 90)
    # played at the set's tempo, which isn't the recording's, from beat 100 on; and cut in two with a bar left out
    p = live_set(root / "Set/s.als", [audio(2, "+GUIDE", [clip(100, 132, "Guide", "Guide.wav", 0, 90), clip(132, 192, "Guide", "Guide.wav", 36, 90)]),
                                      audio(3, "Keys", [clip(100, 192)])], tempo=((-63072000, 120),))
    d = tools.sections_read({"path": str(p)}, root)
    rows = [(r["time"], r["name"], r["how"]) for r in d["rows"]]
    assert rows == [(100, "Count In", "name"), (108, "Intro", "heard"), (124, "Verse 1", "heard"), (136, "Pre-Chorus", "heard"), (144, "", "ask"),
                    (160, "Chorus", "heard"), (168, "Softly", "hint"), (176, "", "ask")]
    asks = [r for r in d["rows"] if r["how"] == "ask"]
    assert asks[0]["like"] == asks[1]["like"] and not any(r["on"] for r in asks)          # the same word twice: named once
    assert tools.sections_sound(asks[0]["sound"])[:4] == b"RIFF"
    with pytest.raises(ValueError):
        tools.sections_sound("../../etc/passwd")
    assert not any(r["name"] for r in tools.sections_read({"path": str(p)}, root / "nowhere")["rows"] if r["how"] != "name")


def test_an_unwarped_guide_follows_the_sets_tempo_changes(root):
    guide(root / "Set/Guide.wav", counted([(8, "Intro"), (24, "Chorus")]), 40, 60)
    p = live_set(root / "Set/s.als", [audio(2, "Guide", [clip(16, 56, "Guide", "Guide.wav")])], tempo=((-63072000, 140), (16, 140), (16, 60)))
    s = gs.read(p)
    assert found(gs.find(s, ["2"], gs.cues(root / "Config"))[0]) == [(16, "Count In"), (24, "Intro"), (40, "Chorus")]


def test_the_right_guide_is_picked_when_there_are_several(tmp_path):
    a = [(0, "Intro"), (16, "V1"), (40, "")]
    later = [(t + 40, n) for t, n in a]
    p = live_set(tmp_path / "s.als", [
        group(10, "One"), audio(11, "Guide", cut(*a), 10), audio(12, "Guía", cut(*a), 10), audio(13, "Guide", cut(*a), 10, on=False),
        group(20, "Two"), audio(21, "Guide", cut(*later), 20), group(30, "Spare", on=False), audio(31, "Guide", cut(*later), 30),
        audio(41, "Vocal Cues", cut((0, "x"), (80, ""))), audio(42, "Keys", [clip(0, 80)])])
    s = gs.read(p)
    assert gs.best(s.guides()) == ["11", "21"]                       # one per song; not the Spanish one, nor what's off
    assert [(t.id, t.group, t.on) for t in s.guides() if t.id in ("13", "31")] == [("13", "One", False), ("31", "Spare", False)]
    d = tools.sections_read({"path": str(p), "tracks": ["21"]}, tmp_path)
    assert d["picked"] == ["21"] and [r["time"] for r in d["rows"] if r["name"] != "Count In"] == [44, 60]
    assert gs.best([t for t in s.guides() if t.id == "13"]) == ["13"]           # the only one there is, even if it's off


def test_bars_follow_time_signature_changes(tmp_path):
    three = 2 * 99 + 2                                                          # 3/4, as Live keeps it
    p = live_set(tmp_path / "s.als", [audio(2, "Guide", cut((0, "Intro"), (16, "V1"), (22, "CH"), (34, "")))], meter=((-63072000, 201), (16, three)))
    s = gs.read(p)
    assert s.bars.rows == [(0, 4, 1), (16, 3, 5)]
    assert [t for t, n in found(gs.find(s, ["2"])[0]) if n != "Count In"] == [4, 19, 25]


def test_a_sections_track_already_there_keeps_its_pauses_and_loops(tmp_path):
    p = live_set(tmp_path / "s.als", [audio(2, "Guide", [clip(0, 60)]), midi(1, "Sections", [(8, 24, "Old +LOOP"), (40, 44, "Pause +PAUSE")])])
    out, _ = gs.write(p, [{"time": 24, "name": "Chorus"}, {"time": 8, "name": " Verse  1 "}, {"time": 0, "name": ""}], ["2"])
    assert written(out) == [(8, 24, "Verse 1 +LOOP"), (24, 40, "Chorus"), (40, 44, "Pause +PAUSE")]
    with pytest.raises(ValueError):
        gs.write(p, [], ["2"])
    with pytest.raises(ValueError):
        gs.write(p, [{"time": 0, "name": "x"}], ["2"], out=p)


def test_the_sections_track_comes_from_the_template_when_the_set_has_no_midi_track(tmp_path):
    p = live_set(tmp_path / "s.als", [audio(2, "Guide", cut((0, "Intro"), (16, "V1"), (32, "")))])
    rows = [{"time": 4, "name": "Intro"}]
    with pytest.raises(ValueError, match="add an empty MIDI track called Sections"):
        gs.write(p, rows, ["2"])
    t = live_set(tmp_path / "Template.als", [midi(1, "Sections")])
    assert written(gs.write(p, rows, ["2"], t)[0]) == [(4, 32, "Intro")]


def test_sections_go_under_their_guide_not_on_another_sections_track(tmp_path):
    a = cut((0, "Intro"), (16, "V1"), (40, ""))
    b = cut((40, "Intro"), (56, "CH"), (80, ""))
    p = live_set(tmp_path / "s.als", [midi(1, "Sections", [(0, 8, "Mine")]), group(10, "One"), audio(11, "Guide", a, 10), audio(12, "Click", [clip(0, 40)], 10),
                                      audio(13, "Keys", [clip(0, 40)], 10), group(20, "Two"), audio(21, "Guide", b, 20), audio(22, "Keys", [clip(40, 80)], 20)])
    d = tools.sections_read({"path": str(p)}, tmp_path)
    assert (d["there"], d["elsewhere"]) == (0, 1)
    out = Path(tools.sections_write({"path": str(p), "tracks": d["picked"], "rows": d["rows"]}, tmp_path)["wrote"])

    def sections(path):
        xml = als.read_als(path)
        ts = list(als.tracks(xml))
        return [(ts[k - 1].name if k else "", gs._group(xml, t), [c[2] for c in gs._clips_there(t.body(xml))]) for k, t in enumerate(ts) if t.name == "Sections"]
    want = [("", "-1", ["Mine"]), ("Guide", "10", ["Count In", "Intro", "Verse 1"]), ("Guide", "20", ["Intro", "Chorus"])]
    got = sections(out)
    assert [(x, g, [n for n in c if n != "Count In" or g == "10"]) for x, g, c in got] == want
    # the copy has one under each Guide now: written on again, not added to
    d = tools.sections_read({"path": str(out)}, tmp_path)
    assert d["there"] == sum(len(c) for _, g, c in got if g != "-1")
    again = tools.sections_write({"path": str(out), "tracks": d["picked"], "rows": d["rows"]}, tmp_path)["wrote"]
    assert sections(Path(again)) == got
    for kind in (r"\w+Track", "AutomationTarget"):
        ids = gs.re.findall(rf'<{kind} Id="(\d+)"', als.read_als(out))
        assert len(ids) == len(set(ids))
