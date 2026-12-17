"""Songs without tracks: odd bars (a 5/4 bar in a 4/4 song), the click off in a section, linked sections."""
import array
import wave
from pathlib import Path

from bridgework import made, song_import as si


def _cues(cfg: Path):
    voice = cfg / made.GUIDE / made.DEFAULT_VOICE
    voice.mkdir(parents=True)
    for name, amp in {"Chorus": 1000, "Verse": 1500, "Ending": 1800, "1": 2000, "2": 3000, "3": 4000, "4": 5000, "5": 6000}.items():
        with wave.open(str(voice / f"V - {name}.wav"), "wb") as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(made.RATE)
            w.writeframes(array.array("h", [amp] * 400).tobytes())


def _song(tmp_path, sections, count_in=1, **kw):
    cfg = tmp_path / "cfg"
    _cues(cfg)
    lib = tmp_path / "Library"
    lib.mkdir()
    f, _ = made.create(lib, cfg, {"title": "Odd", "key": "G", "bpm": 120, "numerator": 4, "count_in": count_in,
                                  "sections": sections, **kw})
    return f, cfg


def test_an_odd_last_bar_moves_everything_after_it(tmp_path):
    f, _ = _song(tmp_path, [{"name": "Verse", "bars": 2, "beats": 5}, {"name": "Chorus", "bars": 2},
                            {"name": "Ending", "bars": 1}])
    spec = made.load(f)
    assert spec["sections"][0]["beats"] == 5 and "beats" not in spec["sections"][1]
    assert [s.time for s in made.song(f).sections] == [0.0, 4.0, 13.0, 21.0, 25.0]     # Count Off, Verse 4+5, Chorus...
    assert made.bars_of(spec) == [(0.0, 4, True, 4), (4.0, 4, True, 4), (8.0, 5, True, 5), (13.0, 4, True, 4),
                                  (17.0, 4, True, 4), (21.0, 4, False, 4)]            # the click is off in the Ending
    assert made.odd_bars(f) == [(8.0, 5, "5/4", "4/4")]
    made.update(f, f.parent.parent / "cfg", {**spec, "sections": [dict(spec["sections"][0], beats=4)] + spec["sections"][1:]})
    assert "beats" not in made.load(f)["sections"][0]                                 # a 4/4 last bar is no odd bar


def test_the_click_accents_each_bar_and_is_silent_in_the_ending(tmp_path):
    f, cfg = _song(tmp_path, [{"name": "Verse", "bars": 1, "beats": 5}, {"name": "Ending", "bars": 1}])
    made.render(f, cfg)
    c = made.read_mono(f / "MultiTracks" / "Click Track.wav")
    peak = lambda beat: max(abs(x) for x in c[int(beat * 0.5 * made.RATE):int(beat * 0.5 * made.RATE) + 500])
    on = [peak(b) > 0.01 for b in range(13)]
    assert on[:9] == [True] * 9 and not any(on[9:])        # count-in 4 + a 5-beat bar, then the Ending: silence
    down, beat = peak(4), peak(5)                           # the 5/4 bar's downbeat sounds the accent
    assert peak(0) == down and down != beat and peak(8) == beat
    made.update(f, cfg, {**made.load(f), "sections": [made.load(f)["sections"][0], {"name": "Ending", "bars": 1, "click": True}]})
    assert made.load(f)["sections"][1].get("click", True) is True


def test_the_guide_calls_a_section_at_the_start_of_an_odd_bar_before_it(tmp_path):
    f, cfg = _song(tmp_path, [{"name": "Verse", "bars": 1, "beats": 5}, {"name": "Chorus", "bars": 1}], full_count=True)
    made.render(f, cfg)
    g = made.read_mono(f / "MultiTracks" / "Guide.wav")
    at = lambda beat: round(g[int(beat * 0.5 * made.RATE) + 100] * 32768 / 1000)
    # Verse is called in the count-in bar (beats 0-3); the Chorus a bar early: the 5/4 bar's downbeat (beat 4), then 2 3 4 5
    assert [at(b) for b in range(4, 9)] == [1, 3, 4, 5, 6]


def test_the_live_set_changes_time_signature_for_the_odd_bar(tmp_path):
    f, _ = _song(tmp_path, [{"name": "Verse", "bars": 2, "beats": 5}, {"name": "Chorus", "bars": 2},
                            {"name": "Verse", "bars": 2, "beats": 5}])
    song = made.song(f)
    steps = si.signature_steps(song, si.straight_through(song))
    assert steps == [(8.0, "5/4"), (13.0, "4/4"), (25.0, "5/4"), (30.0, "4/4")]
    master = ('<MasterTrack><TimeSignature><Manual Value="201" /></TimeSignature><Events>'
              '<EnumEvent Id="0" Time="-63072000" Value="201" /></Events></MasterTrack>')
    xml = si._set_signature_steps("<Ableton><LiveSet>" + master + "</LiveSet></Ableton>", steps)
    assert '<EnumEvent Id="900000" Time="8" Value="202" />' in xml and '<EnumEvent Id="900001" Time="13" Value="201" />' in xml
    assert si.signature_steps(si.Song(tmp_path, "X", "C", 120.0, 4, [], []), []) == []     # songs with tracks: none



def test_meters_are_typed_and_x8_tempos_are_eighths(tmp_path):
    assert made.parse_meter("6/8") == (6, 8) and made.parse_meter(" 12 / 8 ") == (12, 8) and made.parse_meter("9/4") == (9, 4)
    for bad in ("7/16", "1/4", "16/8", "six", ""):
        try:
            made.parse_meter(bad)
            assert False, bad
        except ValueError:
            pass
    f, cfg = _song(tmp_path, [{"name": "Verse", "bars": 2}], count_in=1, meter="6/8")
    spec = made.load(f)
    assert (spec["numerator"], spec["denominator"], spec["click_unit"]) == (6, 8, "dotted")   # 6/8: the big pulse
    s = made.song(f)
    assert s.bpm == 60 and s.numerator == 3 and s.meter == "6/8"     # 120 eighths = 60 quarters; a bar is 3 quarters
    assert [x.time for x in s.sections] == [0.0, 3.0, 9.0]
    assert made.click_units(6, 8) == ["eighth", "quarter", "dotted"] and made.click_units(12, 8)[-1] == "half"
    assert made.click_units(7, 8) == ["eighth"] and made.default_click_unit(7, 8) == "eighth"
    assert made.click_units(5, 4) == ["quarter", "eighth"][::-1] and made.default_click_unit(9, 4) == "quarter"


def test_the_click_counts_the_chosen_unit(tmp_path):
    f, cfg = _song(tmp_path, [{"name": "Verse", "bars": 1}], count_in=0, meter="6/8")
    def ticks():
        made.render(f, cfg)
        c = made.read_mono(f / "MultiTracks" / "Click Track.wav")
        spq = 60 / made.song(f).bpm                       # seconds per quarter note
        return [round(q * 2) / 2 for q in [x / 2 for x in range(0, 6)] if max(abs(v) for v in c[int(q * spq * made.RATE):int(q * spq * made.RATE) + 400]) > 0.01]
    assert ticks() == [0.0, 1.5]                          # dotted quarters: 2 a bar
    made.update(f, cfg, {**made.load(f), "click_unit": "eighth"})
    assert ticks() == [0.0, 0.5, 1.0, 1.5, 2.0, 2.5]      # eighths: all 6
    made.update(f, cfg, {**made.load(f), "click_unit": "half"})        # halves don't divide 6/8: back to the default
    assert made.load(f)["click_unit"] == "dotted"


def test_an_odd_x8_bar_sets_lives_signature_in_eighths(tmp_path):
    f, _ = _song(tmp_path, [{"name": "Verse", "bars": 2, "beats": 9}, {"name": "Chorus", "bars": 1}], count_in=0, meter="6/8")
    song = made.song(f)
    assert si.signature_steps(song, si.straight_through(song)) == [(3.0, "9/8"), (7.5, "6/8")]
