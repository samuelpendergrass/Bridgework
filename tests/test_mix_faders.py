"""The mix window (mix-faders.js): what it shows and plays, and where a mix made in it goes."""
import json
import re
import shutil
import struct
import subprocess
import wave
from types import SimpleNamespace as NS

import pytest

from bridgework import actions, app, custom_tracks as ct, rehearsal, song_import as si
from bridgework.editor_files import aiff_as_wav, audio_part
from bridgework.editor_song import mix_view
from test_rehearsal import _detected_song

JS = (app.PAGE_FILE.parent / "mix-faders.js").read_text(encoding="utf-8")


def _wav(path, width=2, ch=2, frames=5000, rate=1000):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(ch), w.setsampwidth(width), w.setframerate(rate)
        w.writeframes(bytes(i * 7 % 251 for i in range(frames * ch * width)))
    return path


def _frames(data):
    import io
    with wave.open(io.BytesIO(data)) as w:
        return w.getnframes(), w.readframes(w.getnframes())


@pytest.mark.parametrize("width,ch", [(2, 1), (2, 2), (3, 2)])
def test_a_stretch_of_a_wav_is_that_stretch(tmp_path, width, ch):
    f = _wav(tmp_path / "a.wav", width, ch)
    whole = _frames(f.read_bytes())[1]
    step = width * ch
    assert _frames(audio_part(f, 1.5, 2)) == (2000, whole[1500 * step:3500 * step])
    assert _frames(audio_part(f, 4.5, 2)) == (500, whole[4500 * step:])          # what's left at the end
    assert audio_part(f, 5, 2) == b"" and audio_part(f, 99, 2) == b""


def test_a_stretch_of_an_aiff_and_what_cant_be_read_in_parts(tmp_path):
    pcm = b"".join(struct.pack(">h", i) for i in range(3000))
    comm = struct.pack(">hIh", 1, 3000, 16) + struct.pack(">HQ", 16383 + 9, 1000 << 54)      # 1000 Hz
    body = b"AIFFCOMM" + struct.pack(">I", 18) + comm + b"SSND" + struct.pack(">III", 8 + len(pcm), 0, 0) + pcm
    f = tmp_path / "a.aif"
    f.write_bytes(b"FORM" + struct.pack(">I", len(body)) + body)
    assert _frames(audio_part(f, 1, 1))[1] == _frames(aiff_as_wav(f))[1][2000:4000]
    (tmp_path / "a.mp3").write_bytes(b"ID3" + b"\0" * 50)
    with pytest.raises(ValueError):
        audio_part(tmp_path / "a.mp3", 0, 1)


def _song(tmp_path):
    folder = _detected_song(tmp_path)
    (folder / "Bridgework" / "Audio").mkdir(parents=True, exist_ok=True)
    _wav(folder / "Bridgework" / "Audio" / "Shaker.wav", frames=20000)
    tid = ct.add_file(folder, "Bridgework/Audio/Shaker.wav", "Shaker", "instrument")
    return folder, tid


def test_the_window_has_a_fader_for_each_stem_and_custom_track(tmp_path):
    folder, tid = _song(tmp_path)
    song = si.read_multitracks(folder)
    V = mix_view(song)
    assert [t["key"] for t in V["tracks"]] == actions.mix_tracks(song) + ["custom:" + tid]
    last = V["tracks"][-1]
    assert last["custom"] and last["name"] == "Shaker" and last["clips"][0]["file"] == "ref:Bridgework/Audio/Shaker.wav"
    assert all(c["len"] > 0 and c["at"] >= 0 for c in last["clips"])
    ct.update(folder, tid, {"in_set": False})                      # not in the Live set: nothing for a mix to change
    assert not [t for t in mix_view(song)["tracks"] if t.get("custom")]


def test_a_mix_sets_a_custom_track_in_the_live_set(tmp_path):
    body = si._skeleton("audio_track.xml")
    t = {"id": "t1", "name": "Guide vocal"}                         # its name says guide, but it's a track like any other
    mixes, _ = si.clean_mixes([{"name": "M", "tracks": {"custom:t1": {"on": False, "db": -3}}}])
    assert mixes[0]["tracks"] == {"custom:t1": {"on": False, "db": -3.0}}
    out = si.custom_mixer(body, t, mixes[0]["tracks"])
    assert re.search(r'<Speaker>\s*<LomId Value="0" />\s*<Manual Value="false" />', out) and "0.7079457844" in out
    assert si.custom_mixer(body, t, {"Guide vocal": {"on": False}}) == body       # a stem's name isn't a custom track's


def test_a_removed_custom_tracks_level_isnt_the_next_ones(tmp_path):
    folder, tid = _song(tmp_path)
    si.save_settings(folder, {**si.load_settings(folder), "mixes": [{"name": "M", "tracks": {"custom:" + tid: {"db": -9}}}]})
    ct.remove(folder, tid)
    assert ct.add_file(folder, "Bridgework/Audio/Shaker.wav", "Shaker", "instrument") != tid


def test_a_mix_made_in_a_service_is_that_services_own():
    raw = [NS(id="1", kind="song", title="Center", arrangement="", key="G", sequence=[], bpm=None, length=0)]
    pick = lambda mix: app.apply_state(raw, {"songs": {"1": {"mix": mix}}})[0].mix
    own = {"tracks": {"Keys": {"on": False}, "Bass": {"db": 99}, "Click": {"on": False}}}
    assert pick(own) == {"tracks": {"Keys": {"on": False}, "Bass": {"db": 6.0}}}
    assert pick("Full") == "Full" and pick("") == "" and pick({"x": 1}) is None and pick(3) is None
    saved = {"mixes": [{"name": "Full", "tracks": {"Drums": {"on": False}}}], "default_mix": "Full"}
    assert si.mix_for(saved, pick(own)) == pick(own)["tracks"]      # not on top of the song's default
    assert si.mix_for(saved, {"tracks": {}}) == {}                  # every track on, chosen on purpose


def test_a_custom_track_a_mix_turns_off_isnt_asked_about(tmp_path):
    folder, tid = _song(tmp_path)
    ct.update(folder, tid, {"name": "EG extra", "rehearsal": ""})
    song = si.read_multitracks(folder)
    names = lambda mix: [t["name"] for t in rehearsal.spare_tracks(song, {"rehearsal": {song.stems[-1].name: "Electric"}}, mix=mix)]
    assert "EG extra (custom)" in names("")
    assert "EG extra (custom)" not in names({"tracks": {"custom:" + tid: {"on": False}}})


def test_saving_a_services_mix_with_the_song(tmp_path):
    (tmp_path / "Library").mkdir()
    folder = _detected_song(tmp_path / "Library")
    key, tracks = folder.relative_to(tmp_path / "Library").as_posix(), {"Bass": {"db": -3}}
    got = actions.save_mix(tmp_path, key, " Youth ", tracks)
    assert got == {"name": "Youth", "mixes": ["Youth"], "default_mix": "Youth"}       # the first is the default
    assert si.mix_for(si.load_settings(folder), "Youth") == {"Bass": {"db": -3.0}}
    for name in ("youth", "  "):                                                      # taken, or none
        with pytest.raises(ValueError):
            actions.save_mix(tmp_path, key, name, tracks)
    assert actions.save_mix(tmp_path, key, "Full", {})["default_mix"] == "Youth"


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node")
def test_the_fader_goes_from_minus_60_to_plus_6_and_back():
    out = subprocess.run(["node", "-e", JS + "const r=[];for(let d=-60;d<=6;d+=.5)r.push(mxDb(mxPos(d))===d);"
                          "console.log(JSON.stringify([r.every(Boolean),mxDb(1),mxDb(0),mxDb(-3),mxDb(9),mxPos(0),mxSay(-3),mxSay(2.5)]))"],
                         capture_output=True, text=True, timeout=60)
    assert json.loads(out.stdout) == [True, 6, -60, -60, 6, 0.85, "−3", "+2.5"], out.stderr


def test_the_song_editor_changes_the_open_mix_and_a_service_says_what_it_keeps():
    page = app.PAGE_FILE.read_text(encoding="utf-8")
    faders = (app.PAGE_FILE.parent / "editor_page" / "stem-mix.js").read_text(encoding="utf-8")
    assert "Use for this service only" in page and '"Save as a song "+o.what+"…"' in page and 'hereBtns(w,{what:"mix"' in page
    assert "live:t=>" in faders and "Use these levels" not in faders and '"Recall"' in JS
