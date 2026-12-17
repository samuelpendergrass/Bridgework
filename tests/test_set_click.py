"""A click Bridgework makes for a download (Song tab › Click counts): counting what the band wants, in place of the
download's own Click stem, which is never changed."""
import gzip
import json
import wave

from bridgework import made
from bridgework import song_import as si
from test_setaudio import _clip, _track, _wav


def _download(d, bpm=120.0, meter=None, tempo_events=None, locs=((8, "Intro"), (40, "Verse 1"), (72, "Ending"))):
    for f in ("Click Track.wav", "Guide.wav", "Bass.wav"):
        _wav(d / "MultiTracks" / f)
    loc = "".join(f'<Locator><Time Value="{t}" /><Name Value="{n}" /></Locator>' for t, n in locs)
    sig = f'<TimeSignature><Manual Value="{si.signature_value(meter)}" /></TimeSignature>' if meter else ""
    env = ""
    if tempo_events:
        events = "".join(f'<FloatEvent Id="{i}" Time="{t}" Value="{v}" />' for i, (t, v) in enumerate(tempo_events))
        env = (f'<AutomationEnvelopes><Envelopes><AutomationEnvelope><EnvelopeTarget><PointeeId Value="77" />'
               f'</EnvelopeTarget><Automation><Events>{events}</Events></Automation></AutomationEnvelope>'
               f'</Envelopes></AutomationEnvelopes>')
    xml = ('<Ableton><LiveSet><Tracks>'
           + _track("Click Track", [_clip(0, 104, 0, file="MultiTracks/Click Track.wav")])
           + _track("Guide", [_clip(0, 104, 0, "Guide", "MultiTracks/Guide.wav")])
           + _track("Bass", [_clip(0, 104, 0, file="MultiTracks/Bass.wav")])
           + f'</Tracks><MasterTrack>{env}<DeviceChain><Mixer><Tempo><Manual Value="{bpm}" />'
           f'<AutomationTarget Id="77" /></Tempo>{sig}</Mixer></DeviceChain></MasterTrack>'
           f'<Locators><Locators>{loc}</Locators></Locators></LiveSet></Ableton>')
    (d / "MultiTrack.als").write_bytes(gzip.compress(xml.encode()))
    return d


def _choose(d, unit):
    cur = si.load_settings(d)
    cur["click_unit"] = unit
    si.save_settings(d, cur)


def test_no_unit_chosen_keeps_the_downloads_click(tmp_path):
    d = _download(tmp_path / "Song-Album-C-120.00bpm")
    assert made.render_set_click(d, tmp_path / "Config") == []
    assert made.click_stem(si.read_multitracks(d)).file == "Click Track.wav"
    assert not (d / "Bridgework" / "Click.wav").exists()


def test_a_chosen_unit_makes_bridgeworks_click_and_the_song_uses_it(tmp_path):
    d = _download(tmp_path / "Song-Album-C-120.00bpm")
    _choose(d, "half")
    made.render_set_click(d, tmp_path / "Config")
    s = si.read_multitracks(d)
    c = made.click_stem(s)
    assert c.file == "../Bridgework/Click.wav" and c.frames > 0
    with wave.open(str(d / "Bridgework" / "Click.wav")) as w:
        assert w.getnframes() >= int(s.length * 0.5 * made.RATE)      # the whole song at 120 bpm
    assert (d / "MultiTracks" / "Click Track.wav").exists()           # the download isn't touched
    assert any("counting halves" in n for n in s.notes)


def test_the_click_follows_sections_and_is_silent_in_the_ending(tmp_path):
    d = _download(tmp_path / "Song-Album-C-120.00bpm", locs=((8, "Intro"), (40, "Verse 1"), (72, "Ending")))
    s = si._read_multitracks(d)
    ticks = made.set_click_ticks(s, "half")
    assert ticks[0] == (0.0, True) and ticks[1] == (2.0, False)       # the count-in, two to a 4/4 bar
    assert max(t for t, _ in ticks) < 72                              # nothing from the Ending on
    assert all((t % 4 == 0) == first for t, first in ticks)           # downbeats accented


def test_bars_restart_on_a_section_that_isnt_on_the_bar_line(tmp_path):
    d = _download(tmp_path / "Song-Album-C-120.00bpm", locs=((8, "Intro"), (38, "Verse 1"), (70, "Ending")))
    ticks = dict(made.set_click_ticks(si._read_multitracks(d), "quarter"))
    assert ticks[36.0] is True and 37.0 in ticks and 38.0 in ticks and ticks[38.0] is True   # a 2/4 bar, then the Verse's downbeat


def test_six_eight_counts_dotted_quarters(tmp_path):
    d = _download(tmp_path / "Song-Album-C-80.00bpm", bpm=80.0, meter="6/8",
                  locs=((6, "Verse 1"), (30, "Chorus"), (54, "End")))
    s = si._read_multitracks(d)
    assert made.song_meter(s) == (6, 8)
    assert made.click_units(6, 8) == ["eighth", "quarter", "dotted"]
    ticks = made.set_click_ticks(s, "dotted")
    assert ticks[:4] == [(0.0, True), (1.5, False), (3.0, True), (4.5, False)]
    _choose(d, "half")                                               # doesn't divide a 6/8 bar: not used
    assert made.set_click_unit(d, s) == "" and made.render_set_click(d, tmp_path / "Config") == []


def test_a_song_that_changes_tempo_keeps_its_own_click(tmp_path):
    d = _download(tmp_path / "Song-Album-C-120.00bpm", tempo_events=[(-63072000, 120), (64, 140)])
    assert made.tempo_changes(d)
    _choose(d, "half")
    assert "changes tempo" in made.render_set_click(d, tmp_path / "Config")[0]
    assert made.click_stem(si.read_multitracks(d)).file == "Click Track.wav"


def test_a_steady_tempo_lane_isnt_a_tempo_change(tmp_path):
    assert not made.tempo_changes(_download(tmp_path / "Song-Album-C-120.00bpm", tempo_events=[(-63072000, 120)]))


def test_corrected_sections_make_the_old_click_out_of_date(tmp_path):
    d = _download(tmp_path / "Song-Album-C-120.00bpm")
    _choose(d, "half")
    made.render_set_click(d, tmp_path / "Config")
    spec = json.loads((d / "Bridgework" / "click.json").read_text())
    spec["sections"][1][1] = 12.0                                    # made for other sections
    (d / "Bridgework" / "click.json").write_text(json.dumps(spec))
    s = si.read_multitracks(d)
    assert made.click_stem(s).file == "Click Track.wav" and any("out of date" in n for n in s.notes)
    assert made.set_click_stale(d)
    made.render_set_click(d, tmp_path / "Config")
    assert not made.set_click_stale(d) and made.click_stem(si.read_multitracks(d)).file.endswith("Click.wav")
