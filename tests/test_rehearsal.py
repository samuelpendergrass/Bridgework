"""Rehearsal tracks: parts from names, tags by hand, custom takes and the exported files."""
import io
import time
import wave
import subprocess
from pathlib import Path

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


def test_custom_takes_follow_the_arrangement(tmp_path, monkeypatch):
    monkeypatch.setattr(rh, "_tool", lambda name: None)        # no transposer: a take in another key is left out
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
    with pytest.raises(ValueError, match="Settings > Rehearsal"):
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


def _script(path, body):
    path.write_text("#!/bin/sh\n" + body)
    path.chmod(0o755)
    return str(path)


def test_drums_click_and_guide_keep_their_pitch():
    for n in ["Drums", "Kick In", "Perc", "Click Track", "Guide", "Toms", "Shaker", "Drum Loop"]:
        assert rh.unpitched(n), n
    for n in ["Bass", "EG 1", "Piano", "Drum Pad", "Loop", "Alto", "Synth"]:
        assert not rh.unpitched(n), n


def test_changing_key_runs_rubberband(tmp_path, monkeypatch):
    # a stand-in that records what it was asked for and copies the audio; it has no -3, like an older one
    tool = _script(tmp_path / "rubberband", 'echo "$@" >> "%s/args"\n[ "$1" = "-3" ] && exit 2\n'
                   'while [ $# -gt 2 ]; do shift; done\ncp "$1" "$2"\n' % tmp_path)
    monkeypatch.setattr(rh, "_tool", lambda name: tool if name == "rubberband" else None)
    wav = _wav()
    assert rh.pitch(wav, -2, vocal=True) == wav
    first, second = (tmp_path / "args").read_text().splitlines()
    assert first.startswith("-3 -q -p -2 -F ") and second.startswith("-q -p -2 -F ")
    with pytest.raises(ValueError, match="octave"):
        rh.pitch(wav, 13)
    monkeypatch.setattr(rh, "_tool", lambda name: None)
    with pytest.raises(ValueError, match="Settings > Rehearsal"):
        rh.pitch(wav, 2)


def test_a_take_in_another_key_is_moved_when_this_mac_can(tmp_path, monkeypatch):
    folder = _detected_song(tmp_path)
    song = si.read_multitracks(folder)
    i = [n for n, _, _ in si.source_sections(song)].index("Chorus")
    core = [name for name, idx in ct.cores(song) if i in idx][0]
    (ct.folder(folder) / "t1").mkdir(parents=True)
    (ct.folder(folder) / "t1" / "c.wav").write_bytes(_wav(10))
    ct.save(folder, {"tracks": [{"id": "t1", "name": "Tenor", "key": "D",
                                 "takes": {core: {"file": "t1/c.wav", "start": si.source_sections(song)[i][1], "section": i}}}]})
    song.key = "C"
    monkeypatch.setattr(rh, "_tool", lambda name: "/x/" + name)
    track, = rh.custom_clips(song, None)["tracks"]
    assert track["steps"] == -2 and track["vocal"] and not track["unpitched"]


def test_tools_are_installed_with_homebrew(tmp_path, monkeypatch):
    brew = _script(tmp_path / "brew", 'echo "Pouring $2"\ntouch "%s/$2"\n' % tmp_path)
    monkeypatch.setattr(rh, "_tool", lambda name: brew if name == "brew" else
                        str(tmp_path / name) if (tmp_path / name).is_file() else None)
    with pytest.raises(ValueError, match="not a tool"):
        rh.install("rm")
    rh.install("rubberband")
    for _ in range(200):
        if not rh.tool_status()["job"]["running"]:
            break
        time.sleep(0.02)
    status = rh.tool_status()
    assert status["tools"]["rubberband"] and not status["job"]["error"] and status["job"]["line"] == "Pouring rubberband"
    monkeypatch.setattr(rh, "_tool", lambda name: None)
    with pytest.raises(ValueError, match="brew.sh"):
        rh.install("lame")


def test_settings_say_what_keeps_its_pitch():
    assert rh.keep_pitch_parts() == ["Drums"]
    try:
        rh.configure({"rehearsal_keep_pitch": "loop, shaker"})
        assert rh.unpitched("Loop 2") and rh.unpitched("Click Track") and not rh.unpitched("Perc")
        rh.configure({"rehearsal_parts": [{"name": "Drums", "words": "drum", "transpose": True},
                                          {"name": "Bass", "words": "bass", "transpose": False}]})
        assert rh.keep_pitch_parts() == ["Bass"] and rh.unpitched("Perc")
    finally:
        rh.configure({})


def test_drums_and_percussion_are_never_transposed(tmp_path):
    for name, tags in [("Drums", {}), ("Perc 2", {}), ("Congas", {}), ("Cymbals", {}), ("Kit", {"Kit": "Drums"})]:
        assert rh.keeps_pitch(name, rh.stem_part(name, tags)), name
    for name in ["Bass", "EG 1", "Drum Pad", "Alto"]:
        assert not rh.keeps_pitch(name, rh.stem_part(name, {})), name
    # a take in another key is moved to the song's, unless it's percussion
    (ct.folder(tmp_path) / "t1").mkdir(parents=True)
    (ct.folder(tmp_path) / "t1" / "c.wav").write_bytes(_wav(4))
    take = {"Chorus": {"file": "t1/c.wav", "start": 15.0, "section": 1}}
    song = si.Song(tmp_path, "S", "Ab", 60, 4, [], [si.Section("Intro", 0), si.Section("Chorus", 16), si.Section("", 32)], length=32)
    ct.save(tmp_path, {"tracks": [{"id": "t1", "name": "Shaker", "key": "G", "takes": take},
                                  {"id": "t2", "name": "Harmony", "key": "G", "takes": take}]})
    got = {t["name"]: clips[0][3] for t, clips in si.custom_tracks_for_set(song, si.straight_through(song))}
    assert got == {"Shaker": 0, "Harmony": 1}
    mixed = {t["name"]: (t["steps"], t["unpitched"]) for t in rh.custom_clips(song, None)["tracks"]}
    assert mixed.get("Shaker") == (0, True)


def test_the_two_reference_exports_are_named_without_a_part(tmp_path, monkeypatch):
    monkeypatch.setattr(rh, "encoder", lambda fmt, src, out: ["cp", str(src), str(out)])
    got = [rh.save_mix(tmp_path, "Song [Short]", "", kind, "mp3", _wav(1)).name for kind in ("full", "recording")]
    assert got == ["Song [Short] - Full band.mp3", "Song [Short] - Recording.mp3"]
    with pytest.raises(ValueError):
        rh.save_mix(tmp_path, "Song", "Drums", "full", "mp3", _wav(1))


def test_a_stem_is_saved_as_an_aiff_in_the_songs_stems_folder(tmp_path):
    aiff = b"FORM" + (100).to_bytes(4, "big") + b"AIFF" + b"\0" * 100
    out = rh.save_stem(tmp_path, "Center [Short] in D", "Click Track", aiff)
    assert out == tmp_path / "Bridgework" / "Stems" / "Center [Short] in D" / "Click Track.aif"
    assert out.read_bytes() == aiff
    assert rh.save_stem(tmp_path, "../../x", "a/b", aiff).parent.parent == tmp_path / "Bridgework" / "Stems"
    with pytest.raises(ValueError):
        rh.save_stem(tmp_path, "a", "b", _wav())


def test_listen_uses_the_quicker_transposer(monkeypatch, tmp_path):
    # the Service editor's Listen is a preview: rubberband's quicker engine, fractional semitones (the tempo's pitch put back)
    calls = []

    def run(args, **kw):
        calls.append(args)
        Path(args[-1]).write_bytes(_wav(0.1))
        return subprocess.CompletedProcess(args, 0, b"", b"")
    monkeypatch.setattr(rh, "_tool", lambda name: "rubberband")
    monkeypatch.setattr(rh.subprocess, "run", run)
    rh.pitch(_wav(0.1), 1.37, fast=True)
    assert "-3" not in calls[-1] and "1.37" in calls[-1]
    rh.pitch(_wav(0.1), 2)
    assert calls[-1][1] == "-3"


def test_a_failed_export_says_why(tmp_path, monkeypatch):
    import json
    import threading
    import urllib.error
    import urllib.request
    from http.server import ThreadingHTTPServer
    from bridgework import editor
    monkeypatch.setattr(rh, "encoder", lambda *a: None)              # a Mac without the MP3 maker
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        w.writeframes(b"\0\0" * 80)
    server = ThreadingHTTPServer(("127.0.0.1", 0), editor.make_handler(tmp_path))
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def error(path, body):
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{server.server_address[1]}{path}", data=body), timeout=10)
        return e.value.code, json.loads(e.value.read())["error"]
    try:
        code, why = error(f"/api/rehearsal/save?arr=Song&part=Bass&kind={rh.KINDS[0]}&format=mp3", buf.getvalue())
        assert code == 400 and "Install the MP3 maker" in why
        code, why = error("/api/rehearsal/pitch?semitones=x", buf.getvalue())
        assert code == 400 and why
    finally:
        server.shutdown()


def test_the_untagged_tracks_a_set_export_asks_about(tmp_path):
    song = si.Song(tmp_path, "Center", "C", 120.0, 4,
                   [si.Stem(n, n + ".wav") for n in ("Click", "Guide", "EG 1", "EG 2", "EG 3", "Bass", "Synth Pad", "Acoustic")],
                   [si.Section("Intro", 0), si.Section("", 16)], length=16)
    names = lambda settings, **kw: [(t["part"], t["name"]) for t in rh.spare_tracks(song, settings, **kw)]
    assert names({}) == []                                          # every guitar is tagged by its name
    off = {"rehearsal": {"EG 2": "", "EG 3": "", "Acoustic": ""}}   # no other Acoustic is tagged, so it isn't one
    assert names(off) == [("Electric", "EG 2"), ("Electric", "EG 3")]
    assert names({"rehearsal": {"EG 1": "", "EG 2": "", "EG 3": ""}}) == []
    mixed = {**off, "mixes": [{"name": "Live", "tracks": {"EG 3": {"on": False}}}], "default_mix": "Live"}
    assert names(mixed) == [("Electric", "EG 2")]                   # the mix turns EG 3 off: it doesn't play either way
    assert names(mixed, mix="") == names(off)                       # the service plays the song without a mix
    assert names(off, sequence=[{"set": "Sets/Center.als"}]) == []  # a Live set's own clips play as they are


def test_an_untagged_custom_track_is_named_too(tmp_path):
    folder = _detected_song(tmp_path)
    song = si.read_multitracks(folder)
    core, idx = next((n, i) for n, i in ct.cores(song))
    (ct.folder(folder) / "t1").mkdir(parents=True)
    (ct.folder(folder) / "t1" / "c.wav").write_bytes(_wav(10))
    take = {core: {"file": "t1/c.wav", "start": si.source_sections(song)[idx[0]][1], "section": idx[0]}}
    track = {"id": "t1", "name": "Bass 2", "rehearsal": "", "takes": take}
    ct.save(folder, {"tracks": [{**track, "in_set": True}]})
    assert rh.spare_tracks(song, {}) == [{"part": "Bass", "name": "Bass 2 (custom)"}]
    ct.save(folder, {"tracks": [{**track, "in_set": False}]})       # in no part and not in the set: never heard
    assert rh.spare_tracks(song, {}) == []
