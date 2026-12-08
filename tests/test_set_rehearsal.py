import io
import shutil
import wave

import pytest

from bridgework import rehearsal as rh, set_rehearsal as sr


def _wav(frames, value, rate=8000, channels=2):
    b = io.BytesIO()
    with wave.open(b, "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(int(value).to_bytes(2, "little", signed=True) * channels * frames)
    return b.getvalue()


def test_songs_are_joined_with_a_short_silence_into_one_file_per_part(tmp_path, monkeypatch):
    monkeypatch.setattr(rh, "encoder", lambda fmt, src, out: ["cp", str(src), str(out)])
    job = sr.start(tmp_path, "2026-12-13 Sunday", "mp3")
    for value in (100, 200):                                   # two songs
        sr.add(job, "Drums", "focus", _wav(800, value))
        sr.add(job, "Drums", "practice", _wav(800, value + 1))
    got = sr.finish(job)
    assert sorted(got["files"]) == ["2026-12-13 Sunday - Drums focus.mp3", "2026-12-13 Sunday - Drums practice.mp3"]
    assert got["folder"] == str(tmp_path / "Rehearsal")
    with wave.open(str(tmp_path / "Rehearsal" / "2026-12-13 Sunday - Drums focus.mp3")) as w:
        assert w.getnframes() == 800 + 16000 + 800             # 2 seconds between songs
        data = w.readframes(w.getnframes())
    assert data[:2] == (100).to_bytes(2, "little") and data[800 * 4:800 * 4 + 4] == bytes(4)
    assert data[-2:] == (200).to_bytes(2, "little")
    with pytest.raises(ValueError):                            # the job is over
        sr.add(job, "Drums", "focus", _wav(1, 1))


def test_a_song_starts_where_the_service_timing_puts_it(tmp_path, monkeypatch):
    monkeypatch.setattr(rh, "encoder", lambda fmt, src, out: ["cp", str(src), str(out)])
    job = sr.start(tmp_path, "x", "mp3")
    sr.add(job, "Drums", "focus", _wav(8000, 100))               # a second long
    sr.add(job, "Drums", "focus", _wav(8000, 30), follow=0.5)    # overlaps its last half
    sr.add(job, "Drums", "focus", _wav(80, 7), follow=2.0)       # 2 s after the second one started
    sr.add(job, "Drums", "focus", _wav(80, 32767), follow=0.0)   # on top of it: no wrapping round
    sr.finish(job)
    with wave.open(str(tmp_path / "Rehearsal" / "x - Drums focus.mp3")) as w:
        data, total = w.readframes(w.getnframes()), w.getnframes()
    at = lambda s: int.from_bytes(data[int(s * 8000) * 4:int(s * 8000) * 4 + 2], "little", signed=True)
    assert total == 4000 + 16000 + 80
    assert [at(0.25), at(0.75), at(1.25), at(1.75), at(2.5)] == [100, 130, 30, 0, 32767]


def test_a_set_export_refuses_bad_pieces_and_can_be_stopped(tmp_path, monkeypatch):
    monkeypatch.setattr(rh, "encoder", lambda fmt, src, out: ["cp", str(src), str(out)])
    old = sr.start(tmp_path, "x", "mp3")
    job = sr.start(tmp_path, "x", "mp3")
    for bad in [(old, "Drums", "focus", _wav(8, 1)), (job, "Nobody", "focus", _wav(8, 1)),
                (job, "Drums", "full", _wav(8, 1)), (job, "Drums", "focus", _wav(8, 1, channels=1)),
                (job, "Drums", "focus", b"not a wav")]:
        with pytest.raises(ValueError):
            sr.add(*bad)
    sr.add(job, "Drums", "focus", _wav(8, 1))
    with pytest.raises(ValueError):
        sr.add(job, "Drums", "practice", _wav(8, 1, rate=44100))
    sr.cancel(job)
    with pytest.raises(ValueError):
        sr.finish(job)
    assert not (tmp_path / "Rehearsal").exists()
    monkeypatch.setattr(rh, "encoder", lambda *a: None)
    with pytest.raises(ValueError):
        sr.start(tmp_path, "x", "mp3")


def test_parts_from_planning_center_positions_and_what_is_left_out():
    parts = ["Drums", "Bass", "Piano", "Acoustic", "Electric", "Lead vocal", "Alto", "Tenor"]
    assert sr.scheduled_parts(["Drums", "Bass Guitar", "Keys", "Electric Guitar"], parts) == ["Drums", "Bass", "Piano", "Electric"]
    assert sr.scheduled_parts(["Vocals"], parts) == ["Lead vocal", "Alto", "Tenor"]
    assert sr.scheduled_parts(["Front of House", "Lighting"], parts) == []
    assert sr.LEFT_OUT.search("Call to Worship") and sr.LEFT_OUT.search("5 Minute Count-down")
    assert not sr.LEFT_OUT.search("Worthy of It All")


def test_show_in_finder_only_opens_what_the_tools_wrote(tmp_path):
    from bridgework import tools
    f = tmp_path / "new.als"
    f.write_bytes(b"x")
    with pytest.raises(ValueError):
        tools.written(str(f))
    tools.remember({"wrote": [str(f)]})
    assert tools.written(str(f)) == f
