"""A reference's section map: each stretch of the song plays from its own place in the recording, or
nothing where the recording doesn't have that part (a live version against a studio cut, a radio edit)."""
import re
import wave
from pathlib import Path

from bridgework import song_import as si


def test_clean_ref_map_keeps_good_pieces_and_drops_bad_ones():
    raw = [[16, 32, 30.0, 45.0], [0, 16, 15.0, 30.0], [32, 48, None, None],
           [40, 44, 1.0, 2.0],              # overlaps the piece before: dropped
           [48, 48, 1.0, 2.0],              # no length
           [48, 64, 50.0, 40.0],            # runs backwards in the file
           [48, 64, 1.0, None],             # half missing
           ["x"], 5]
    assert si.clean_ref_map(raw) == [(0.0, 16.0, 15.0, 30.0), (16.0, 32.0, 30.0, 45.0), (32.0, 48.0, None, None)]
    assert si.clean_ref_map(None) == [] and si.clean_ref_map("nope") == [] and si.clean_ref_map(7) == []


def test_pieces_merge_where_the_recording_runs_straight_on():
    spb = 0.5   # 120 bpm
    ref = {"map": [[0, 16, 2.0, 2.0 + 16 * spb], [16, 32, 2.0 + 16 * spb, 2.0 + 32 * spb],   # straight on
                   [32, 48, None, None],                                                  # not in the recording
                   [48, 64, 2.0 + 32 * spb, 2.0 + 48 * spb]]}                           # carries on where it left off
    assert si.reference_pieces(ref, 120, 64) == [(0.0, 32.0, 2.0, 18.0), (48.0, 64.0, 18.0, 26.0)]
    assert si.map_has_gaps(ref, 64)
    assert not si.map_has_gaps({"map": [[0, 64, 0.0, 32.0]]}, 64)
    assert si.map_has_gaps({"map": [[0, 32, 0.0, 16.0]]}, 64)            # the end isn't covered
    assert not si.map_has_gaps({"offset": 3}, 64)                          # no map: one line, no gaps
    # without a map: one piece from the offset, or the marks' pieces
    assert si.reference_pieces({"offset": 3.0}, 120, 64) == [(0.0, 64.0, 3.0, 35.0)]
    assert si.reference_pieces({"marks": [[0, 10.0], [16, 20.0], [32, 40.0]]}, 120, 64) == \
        [(0.0, 16.0, 10.0, 20.0), (16.0, 64.0, 20.0, 80.0)]      # the last two run at one pace


def test_a_region_is_cut_by_the_pieces():
    pieces = [(0.0, 32.0, 2.0, 18.0), (48.0, 64.0, 18.0, 26.0)]
    r = si.Placement("Reference", 8.0, 64.0, 100.0, fade=4.0, fade_in=2.0)
    got = si.split_reference(r, pieces)
    assert [(p.src_start, p.src_end, p.dst_start, p.fade_in, p.fade) for p, _ in got] == \
        [(8.0, 32.0, 100.0, 2.0, 0.0), (48.0, 64.0, 140.0, 0.0, 4.0)]      # nothing plays from beat 32 to 48
    assert got[1][1] == [(48.0, 18.0), (64.0, 26.0)]
    # audio before the file's start is left out
    got = si.split_reference(si.Placement("Reference", 0.0, 16.0, 0.0), [(0.0, 16.0, -2.0, 6.0)])
    assert [(p.src_start, p.dst_start) for p, _ in got] == [(4.0, 4.0)]


def _song_with_reference(tmp_path, ref):
    from bridgework import made
    lib = tmp_path / "Library"
    lib.mkdir()
    f, _ = made.create(lib, tmp_path / "cfg", {"title": "Mapped", "key": "G", "bpm": 120, "count_in": 1,
                                                "sections": [{"name": "Verse", "bars": 4}, {"name": "Instrumental", "bars": 4},
                                                             {"name": "Chorus", "bars": 4}]})
    with wave.open(str(f / "ref.wav"), "wb") as w:              # 30 s = 60 beats
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(8000), w.writeframes(b"\0\0" * 8000 * 30)
    st = si.load_settings(f)
    st["reference"] = {"file": "ref.wav", "offset": 0, "in_set": True, "name": "Reference", **ref}
    si.save_settings(f, st)
    return f


def test_the_live_set_plays_the_map(tmp_path):
    from bridgework import made
    # count-in 0-4, Verse 4-20, Instrumental 20-36 (not in the recording), Chorus 36-52
    f = _song_with_reference(tmp_path, {"map": [[0, 20, 0.0, 10.0], [20, 36, None, None], [36, 52, 10.0, 18.0]]})
    song = made.song(f)
    ref = si.reference_stem(song)
    assert ref is not None
    clips = si.reference_clips(song, ref, si.stem_regions("Reference", si.straight_through(song), song.numerator))
    spans = [(r.src_start, r.src_end, r.dst_start) for r, _, _ in clips]
    assert all(not (a < 36 and b > 20) for a, b, _ in spans)            # nothing under the Instrumental
    assert any(a <= 36 < b for a, b, _ in spans)                         # the Chorus plays
    chorus = next(w for r, _, w in clips if r.src_start >= 36)
    assert chorus == [(36.0, 10.0), (52.0, 18.0)]                        # from where the recording has it
    # and the end of the recording, lined up by the map: 30 s is 12 s past the Chorus's 18 s, 24 beats on
    assert abs(si.reference_end_beats(f, 120.0) - 76.0) < 1e-6


def test_a_built_set_cuts_the_reference_track_by_the_map(tmp_path):
    import gzip
    from bridgework import made
    f = _song_with_reference(tmp_path, {"map": [[0, 20, 0.0, 10.0], [20, 36, None, None], [36, 52, 10.0, 18.0]]})
    song = made.song(f)
    ref = si.reference_stem(song)
    clips = si.reference_clips(song, ref, si.stem_regions("Reference", si.straight_through(song), song.numerator))
    xml = "".join(si._audio_clip(ref[0], song, i, r, location=si.FileLocation(ref[1]), audio_offset=o, warp_points=w)
                  for i, (r, o, w) in enumerate(clips))
    starts = [float(x) for x in re.findall(r'<AudioClip Id="\d+" Time="([^"]+)"', xml)]
    assert 20.0 not in starts and 36.0 in starts
    assert ('10', '0') in re.findall(r'SecTime="([\d.]+)" BeatTime="([\d.]+)"', xml)   # the Chorus clip starts at 10 s


def test_without_a_map_the_reference_plays_as_before(tmp_path):
    from bridgework import made
    f = _song_with_reference(tmp_path, {"offset": 1.5})
    song = made.song(f)
    ref = si.reference_stem(song)
    regions = si.stem_regions("Reference", si.straight_through(song), song.numerator)
    assert si.reference_clips(song, ref, regions) == [(r, ref[2], ref[5]) for r in regions]


def test_the_editor_saves_the_map(tmp_path):
    from bridgework import editor
    assert editor.clean_map_auto({"scores": [0.9, None, 2, "x"], "tempo": 64.0, "steps": -2}) == \
        {"scores": [0.9, None, None, None], "tempo": 64.0, "steps": -2.0}
    assert editor.clean_map_auto({"scores": [0.9], "ok": [3, 1, 1, -2, "x", True]})["ok"] == [1, 3]
    assert editor.clean_map_auto([]) == {} and editor.clean_map_auto({"scores": "x"}) == {}


def test_a_reference_said_to_be_the_right_length_stays_so_until_the_file_changes(tmp_path):
    from bridgework import custom_tracks as ct
    f = _song_with_reference(tmp_path, {})
    ct.set_reference(f, {**ct.reference(f), "length_ok": True})
    assert ct.reference(f)["length_ok"] is True
    ct.set_reference(f, {"file": "other.wav", "offset": 0, "name": "Reference"})
    assert "length_ok" not in ct.reference(f)
