"""Slide layouts: 1 Line is the default (tapped), others group its chunks and follow its timing."""
from bridgework import lyric_text as lt

ONE = ["a one", "b two", "c three", "d four"]


def _block(**layouts):
    return lt.Block("VERSE 1", ONE, {"1 Line": ONE, "2 Line": [], **layouts})


def test_a_layout_slide_shows_with_the_chunk_its_first_line_comes_from():
    b = _block(Mine=["a one\nb two", "c three\nd four"])
    assert lt.layout_offsets(b, [0.0, 4.0, 8.0, 12.0], "Mine") == [0.0, 8.0]
    b = _block(Mine=["a one", "b two\nc three", "d four"])
    assert lt.layout_offsets(b, [0.0, 4.0, 8.0, 12.0], "Mine") == [0.0, 4.0, 12.0]


def test_a_slide_that_does_not_start_at_a_chunk_has_no_time():
    b = _block(Mine=["a one\nb two", "words nobody tapped", "d four"])
    assert lt.layout_offsets(b, [0.0, 4.0, 8.0, 12.0], "Mine") == [0.0, None, 12.0]


def test_layout_names_and_fallback():
    b = _block(Mine=["a one"])
    t = lt.LyricText("x", [b, lt.Block("CHORUS", ["z"], {"1 Line": ["z"], "2 Line": []})], {}, False)
    assert lt.layout_names(t) == ["1 Line", "2 Line", "Mine"]
    assert lt.layout_of(b, "Mine") == "Mine" and lt.layout_of(t.blocks[1], "Mine") == "1 Line"
    assert lt.layout_of(b, "2 Line") == "2 Line"


def test_default_layout_falls_back_to_the_default_chunks():
    t = lt.LyricText("x", [_block(Mine=["a one"])], {}, False, {"default_layout": "Mine"})
    assert lt.default_layout(t) == "Mine"
    t.timing["default_layout"] = "Gone"
    assert lt.default_layout(t) == "1 Line"
    t.timing = {}
    assert lt.default_layout(t) == "1 Line"
