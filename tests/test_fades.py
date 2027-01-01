"""Fades and crossfades asked for in the chat (fades.py), with a stand-in for the model."""
import pytest

from bridgework import chat, fades
from test_actions import root  # noqa: F401
from test_chat import HAIL, _say, _weekend, model  # noqa: F401

SONG = {"song": HAIL}


def _blocks(t):
    return {(x if isinstance(x, str) else x["name"]): (x if isinstance(x, dict) else {}) for x in t["change"]["sequence"]}


@pytest.mark.parametrize("words,bars", [("4 beats", 1), ("half a bar", .5), ("a half bar", .5), ("a bar and a half", 1.5), ("1.5 seconds", .75), ("2s", 1),
                                        ("1½ bars", 1.5), ("a couple of beats", .5), ("the whole section", "all"), ("none", 0), ("quickly", None), ("", None)])
def test_lengths_in_words(words, bars):
    assert fades.bars(words, 120, 4) == bars


def test_fading_a_section(root, model):  # noqa: F811
    _weekend(root, ["Verse 1", "Chorus 1", "Bridge", "Ending"])
    c = chat.Chat(root)
    model.says = [("fade", {**SONG, "section": "Bridge", "way": "out", "length": "2 beats"})]
    t = _say(c, "hail fade out the bridge over 2 beats")
    assert _blocks(t)["Bridge"]["fade"] == .5 and "fade" not in _blocks(t)["Verse 1"]
    assert "Bridge: all the tracks fade out at the end over 2 beats." in t["text"] and t["change"]["part"]
    c.clear()
    model.says = [("fade", {**SONG, "section": "Bridge", "way": "both", "length": "1 second"})]
    t = _say(c, "hail fade the bridge in and out, 1 second")
    assert (_blocks(t)["Bridge"]["fade"], _blocks(t)["Bridge"]["fadein"]) == (.5, .5) and "over 1 second." in t["text"]


def test_fading_one_track(root, model):  # noqa: F811
    _weekend(root, ["Verse 1", "Chorus 1", "Bridge", "Ending"])
    c = chat.Chat(root)
    model.says = [("fade", {**SONG, "section": "Chorus 1", "way": "in", "length": "2 bars", "tracks": ["the drums"]})]
    t = _say(c, "hail bring the drums in slowly on chorus 1, fade over 2 bars")
    assert _blocks(t)["Chorus 1"]["fades"] == {"Drums": {"in": 2}} and "Chorus 1: Drums fade in at the start over 2 bars."  in t["text"]


def test_a_length_nobody_said_is_asked_for(root, model):  # noqa: F811
    _weekend(root, ["Verse 1", "Chorus 1", "Bridge", "Ending"])
    c = chat.Chat(root)
    model.says = [("fade", {**SONG, "section": "Bridge", "way": "out", "length": "4 bars"})]
    t = _say(c, "hail fade out the bridge")
    assert not t.get("change") and t["text"] == "How long should Bridge take to fade out?"
    model.says = [("fade", {**SONG, "section": "Bridge", "way": "out", "length": "1 bar"})]
    assert _blocks(_say(c, t["ask"][1]["send"]))["Bridge"]["fade"] == 1


def test_crossfading_two_sections(root, model):  # noqa: F811
    _weekend(root, ["Verse 1", "Chorus 1", "Bridge", "Ending"])
    c = chat.Chat(root)
    model.says = [("crossfade", {**SONG, "out_of": "Chorus 1", "into": "Bridge", "length": "2 seconds"})]
    t = _say(c, "hail crossfade chorus 1 into the bridge, 2 seconds")
    assert _blocks(t)["Bridge"]["cross"] == [4, 0] and "Chorus 1 and Bridge crossfade over 2 seconds" in t["text"]
    c.clear()
    model.says = [("crossfade", {**SONG, "into": "Bridge"})]
    assert _say(c, "hail crossfade into the bridge")["text"] == "How long should Chorus 1 and Bridge crossfade?"


def test_a_crossfade_takes_the_place_of_what_was_there(root, model):  # noqa: F811
    c = chat.Chat(root)
    for seq, first, second in (([{"name": "Verse 1", "bleed": 2}, "Chorus 1", "Ending"], {}, {"cross": [0, 4]}),      # it started on the beat: it still does
                               (["Verse 1", {"name": "Chorus 1", "bleed": 2}, "Ending"], {}, {"bleed": 2, "cross": [4, 0]}),       # that one is at its other end
                               ([{"name": "Verse 1", "fade": 1}, {"name": "Chorus 1", "bleed": -1, "hard": True}, "Ending"], {}, {"cross": [4, 0]})):
        _weekend(root, seq)
        model.says = [("crossfade", {**SONG, "out_of": "Verse 1", "into": "Chorus 1", "length": "1 bar"})]
        b = _blocks(_say(c, "hail crossfade verse 1 into chorus 1 for 1 bar"))
        drop = lambda x: {k: v for k, v in x.items() if k not in ("name", "audio")}
        assert (drop(b["Verse 1"]), drop(b["Chorus 1"])) == (first, second)
        c.clear()


def test_which_chorus_is_asked(root, model):  # noqa: F811
    _weekend(root, ["Verse 1", "Chorus 1", "Bridge", "Chorus 2", "Ending"])
    c = chat.Chat(root)
    model.says = [("fade", {**SONG, "section": "Chorus 1", "way": "out", "length": "1 bar"})]
    t = _say(c, "hail fade out the chorus over 1 bar")
    assert [a["label"] for a in t["ask"]] == ["Chorus 1", "Chorus 3"]      # as the song numbers them
    assert t["ask"][1]["send"][0]["text"] == "Fade out on Chorus 3 over 1 bar"
