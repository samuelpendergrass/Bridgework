"""Album artwork in the Library list: found by file name and size only, shown as a small copy kept on this Mac."""
import os

from bridgework import art


def _img(p, n=10):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"\xff\xd8" + b"x" * n)
    return p


def test_the_downloads_image_is_its_artwork(tmp_path):
    d = tmp_path / "Holy-Album-C-72.00bpm"
    _img(d / "Holy.jpg")
    a = art.find(d)
    assert a["file"] == "Holy.jpg" and "-" in a["v"]


def test_one_called_artwork_wins_then_the_biggest_and_bridgeworks_own_images_dont_count(tmp_path):
    d = tmp_path / "Song"
    _img(d / "small.png", 5)
    _img(d / "big.jpg", 500)
    _img(d / "Bridgework" / "cover.jpg", 900)                       # Bridgework's own folder: not the artwork
    assert art.find(d)["file"] == "big.jpg"
    _img(d / "Artwork" / "front.jpg", 50)
    assert art.find(d)["file"] == "big.jpg"                          # in the folder itself beats a folder beside it
    _img(d / "Album Art.png", 20)
    assert art.find(d)["file"] == "Album Art.png"


def test_no_image_no_artwork(tmp_path):
    (tmp_path / "Song" / "MultiTracks").mkdir(parents=True)
    assert art.find(tmp_path / "Song") is None


def test_the_thumbnail_is_kept_on_this_mac(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    src = _img(tmp_path / "Song" / "a.jpg")
    data, kind = art.thumbnail(src)                                  # no sips here: the image itself
    assert data == src.read_bytes() and kind == "image/jpeg"
    calls = []

    def fake_run(cmd, **k):
        calls.append(cmd)
        out = cmd[cmd.index("--out") + 1]
        open(out, "wb").write(b"thumb")
        return type("R", (), {"returncode": 0})()
    monkeypatch.setattr(art.shutil, "which", lambda n: "/usr/bin/sips")
    monkeypatch.setattr(art.subprocess, "run", fake_run)
    assert art.thumbnail(src) == (b"thumb", "image/jpeg")
    assert art.thumbnail(src) == (b"thumb", "image/jpeg") and len(calls) == 1      # made once
    os.utime(src, ns=(0, src.stat().st_mtime_ns + 10**9))                          # a new picture: made again
    art.thumbnail(src)
    assert len(calls) == 2
