"""The Tools screens' server side: Spanish lines kept beside the set, and the ProPresenter writer (words made up)."""
import time

import pytest

from bridgework import als, lyric_translate as tr, tools
from test_lyric_translate import song  # noqa: F401  (the fixture: a set with an English +LYRICS track, s.als)
from test_pro_from_set import S1, S2, region
from test_lyric_regions import make_set


def test_spanish_lines_are_kept_beside_the_set_and_written_to_a_track(song):
    path = str(song / "s.als")
    d = tools.spanish_read({"path": path})
    assert d["lines"] and all(not l["es"] and l["state"] == "" for l in d["lines"]) and not d["exists"]
    first = dict(d["lines"][0], es="uno", state="checked")
    tools.spanish_save({"path": path, "lines": [first]})
    again = tools.spanish_read({"path": path})
    assert (again["lines"][0]["es"], again["lines"][0]["state"]) == ("uno", "checked")
    tools.spanish_save({"path": path, "lines": []})                        # nothing on screen erases nothing
    assert tools.spanish_read({"path": path})["lines"][0]["es"] == "uno"
    r = tools.spanish_write({"path": path, "lines": again["lines"]})
    assert r["clips"] >= 1 and r["missing"] >= 1
    # Spanish on a track already in the set is picked up when there's nothing saved
    assert tools.spanish_read({"path": r["wrote"]})["lines"][0]["es"].lower() == "uno"
    table = tools.spanish_table({"path": path, "lines": again["lines"]})["wrote"]
    assert tools.spanish_import({"table": table})["spanish"][first["en"]] == "uno"


def test_translating_fills_only_the_missing_lines(song):
    class Fake:
        def __init__(self, glossary=""):
            pass

        def __call__(self, text, context=()):
            return "es " + text

    d = tools.spanish_read({"path": str(song / "s.als")})
    lines = [l["en"] for l in d["lines"]]
    tools.translate_start({"lines": lines, "known": {lines[0]: "ya"}}, make=Fake)
    for _ in range(200):
        p = tools.translate_progress({})
        if not p["running"]:
            break
        time.sleep(0.01)
    assert not p["error"] and p["done"] == len(lines)
    assert lines[0] not in p["spanish"] and len(p["spanish"]) == len(lines) - 1


def test_the_propresenter_writer_needs_the_styles_and_reports_what_it_will_write(tmp_path):
    make_set(tmp_path / "Mine.als", [region(0, 4, "alpha"), region(4, 8, "bravo")], name="lyrics +LYRICS")
    seen = tools.pro_preview({"path": str(tmp_path / "Mine.als")})
    assert not seen["playlist"] and seen["songs"][0]["slides"] == ["alpha", "bravo"] and not seen["exists"]
    with pytest.raises(ValueError, match="no ProPresenter style"):
        tools.pro_write({"path": seen["path"]}, tmp_path)
    folder = tmp_path / "Config" / "Template"
    folder.mkdir(parents=True)
    (folder / "ProPresenter Style (1 Line).pro").write_bytes(S1)
    (folder / "ProPresenter Style (2 Line).pro").write_bytes(S2)
    r = tools.pro_write({"path": seen["path"], "names": ["Named"]}, tmp_path)
    assert r["wrote"][0].endswith("Named (from set).pro") and len(r["exists"]) == 2
