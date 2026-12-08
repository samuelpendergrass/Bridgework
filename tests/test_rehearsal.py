"""Rehearsal tracks: parts from names, tags by hand, custom takes and the exported files."""
import io
import wave

import pytest

from bridgework import custom_tracks as ct
from bridgework import rehearsal as rh
from bridgework import song_import as si

from test_engine import _detected_song


def test_parts_come_from_track_names():
    want = {"Drums": ["Drums", "Kick In", "Snare", "Toms", "Bass Drum"], "Bass": ["Bass", "Bass DI", "Electric Bass"],
            "Piano": ["Piano", "Electric Piano", "Rhodes"], "Acoustic": ["AG", "AG 2", "Acoustic GTR", "Acoustic"],
            "Electric": ["EG 1", "EG2", "Electric", "Lead Guitar", "EG_Lead"], "Soprano": ["Soprano"],
            "Alto": ["Alto", "BGV Alto"], "Tenor": ["Tenor Vox"], "Bass vocal": ["Bass Vocal", "BGV Bass"],
            "Lead vocal": ["Lead", "Lead Vox", "Melody"]}
    for part, names in want.items():
        for n in names:
            assert rh.auto_part(n) == part, n
    for n in ["Click Track", "Guide", "BGVs", "Choir", "Harmony high", "Synth Bass", "Sub Bass", "Drum Pad",
              "Drum Loop", "Perc", "Pad", "Piano Pad", "Alto Sax", "Strings", "Keys"]:
        assert rh.auto_part(n) == "", n


def test_a_hand_picked_part_wins_and_is_kept(tmp_path):
    assert rh.clean_tags({"EG 2": "", "Keys": "Piano", "Pad": 3}) == {"EG 2": "", "Keys": "Piano"}
    folder = _detected_song(tmp_path)
    ct.save(folder, {"tracks": [{"id": "t1", "name": "Alto"}, {"id": "t2", "name": "Alto 2", "rehearsal": ""},
                                {"id": "t3", "name": "Harmony", "rehearsal": "Tenor"}]})
    assert [rh.custom_part(t) for t in ct.load(folder)["tracks"]] == ["Alto", "", "Tenor"]


def _wav(seconds=1.0, rate=8000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(2), w.setsampwidth(2), w.setframerate(rate), w.writeframes(b"\0" * int(rate * seconds) * 4)
    return buf.getvalue()


def test_custom_takes_follow_the_arrangement(tmp_path):
    folder = _detected_song(tmp_path)
    song = si.read_multitracks(folder)
    secs = si.source_sections(song)
    i = [n for n, _, _ in secs].index("Chorus")
    start = secs[i][1]
    (ct.folder(folder) / "t1").mkdir(parents=True)
    (ct.folder(folder) / "t1" / "c.wav").write_bytes(_wav(10))
    take = {"CHORUS": {"file": "t1/c.wav", "start": start, "section": i}}
    core = [name for name, idx in ct.cores(song) if i in idx][0]
    take = {core: take["CHORUS"]}
    ct.save(folder, {"tracks": [
        {"id": "t1", "name": "Alto", "in_set": False, "takes": take},
        {"id": "t2", "name": "Scratch", "in_set": False, "takes": take},         # no part, not in the set
        {"id": "t3", "name": "Tenor", "key": "D", "takes": take}]})              # recorded in another key
    song.key = "C"
    whole = rh.custom_clips(song, None)
    assert [t["name"] for t in whole["tracks"]] == ["Alto"]
    assert whole["tracks"][0]["clips"][0]["at"] == start
    assert any("Tenor" in n and "left out" in n for n in whole["notes"])
    short = rh.custom_clips(song, ["Chorus", "Ending"])
    assert short["tracks"][0]["clips"][0]["at"] < start


@pytest.mark.skipif(not rh.formats()["mp3"], reason="no MP3 encoder here")
def test_a_mix_is_saved_as_an_mp3_in_the_songs_bridgework_folder(tmp_path):
    song = tmp_path / "Center"
    song.mkdir()
    out = rh.save_mix(song, "Center [Short]", "Electric", "practice", "mp3", _wav())
    assert out == song / "Bridgework" / "Rehearsal" / "Center [Short]" / "Center [Short] - Electric practice.mp3"
    assert out.stat().st_size > 500
    again = rh.save_mix(song, "../../x/y", "Alto", "focus", "mp3", _wav())
    assert song in again.parents and ".." not in again.parts
    with pytest.raises(ValueError):
        rh.save_mix(song, "a", "Kazoo", "focus", "mp3", _wav())


def test_without_an_encoder_it_says_what_to_do(tmp_path, monkeypatch):
    monkeypatch.setattr(rh, "_tool", lambda name: None)
    assert rh.formats() == {"mp3": False, "m4a": False}
    with pytest.raises(ValueError, match="brew install lame"):
        rh.save_mix(tmp_path, "a", "Alto", "focus", "mp3", _wav())


def test_parts_can_be_changed_in_settings():
    try:
        rh.configure({"rehearsal_parts": [{"name": "Keys", "words": "Keys, synth pad, =melody", "skip": ""},
                                          {"name": "Electric", "words": ["eg", "lead gtr"], "skip": "swell"}]})
        assert rh.PARTS == ["Keys", "Electric"]
        got = [rh.auto_part(n) for n in ["Keys 2", "Synth Pad", "Melody 1", "Melody Synth", "EG3", "EG Swell", "Drums"]]
        assert got == ["Keys", "Keys", "Keys", "", "Electric", "", ""]
        assert rh.custom_part({"name": "EG", "rehearsal": "Drums"}) == "Electric"      # that part is gone for now
        with pytest.raises(ValueError, match="two parts"):
            rh.clean_parts([{"name": "A"}, {"name": "a"}])
        assert rh.clean_parts([{"name": "Gtr / 2:"}])[0]["name"] == "Gtr 2"
    finally:
        rh.configure({})
    assert "Drums" in rh.PARTS
