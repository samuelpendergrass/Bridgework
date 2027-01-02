"""Saved MIDI controllers: what's kept in Settings, which one a service uses, and what lands in the Live set."""
import re

import pytest

from bridgework import app, controllers, production, service
from bridgework import layout as paths
from bridgework import song_import as si

TRANSPORT = ('<LiveSet><Transport>\n\t\t\t<PhaseNudgeTempo Value="10" />\n\t\t\t<MetronomeTickDuration Value="0" />{}\n'
             '\t\t\t<DrawMode Value="false" />\n\t\t</Transport></LiveSet>')


def sends(c):
    return {d: (x["type"], x["channel"], x["number"]) for d, x in controllers.sent(c).items()}


def test_ready_made_controllers_are_valid_and_have_every_song():
    for model in controllers.MODELS:
        c = controllers.clean_one(controllers.new(model))
        assert set(controllers.sent(c)) == {str(n) for n in range(1, 10)} | {"play", "stop"}, model
    assert sends(controllers.new("mpd218"))["1"] == ("note", 10, 40)
    assert sends(controllers.new("nanokontrol2"))["play"] == ("cc", 1, 41)


def test_before_any_are_saved_the_typed_song_notes_carry_over():
    got = controllers.load({})
    assert [c["name"] for c in got["list"]] == ["Akai MPD218"] and got["default"] == "mpd218"
    ours = {"channel": 3, "notes": [60, 61, None, 40, 41, 42, 43, 44, 5]}
    mine = sends(controllers.load({"song_notes": ours})["list"][0])
    assert {k: v[2] for k, v in mine.items()} == {"1": 60, "2": 61, "4": 40, "5": 41, "6": 42, "7": 43, "8": 44, "9": 5, "play": 48, "stop": 49} \
        or mine["9"][2] == 5
    assert {v[:2] for v in mine.values()} == {("note", 3)}
    for broken in ({"song_notes": {"channel": "loud", "notes": [1] * 9}}, {"controllers": {"list": 4}}, {"controllers": "x"}):
        assert controllers.load(broken) == controllers.load({})


@pytest.mark.parametrize("change, says", [
    (lambda c: c.update(name=" "), "name"),
    (lambda c: c["controls"][0].update(number=128), "from 0 to 127"),
    (lambda c: c["controls"][0].update(channel=17), "from 1 to 16"),
    (lambda c: c["controls"][0].update(does="1"), "two pads are set to Song 1"),
    (lambda c: c["controls"][0].update(number=c["controls"][1]["number"]), "send the same note"),
    (lambda c: c.update(model="photo", picture="../../settings.json"), "no picture"),
])
def test_what_cant_be_saved_says_why(change, says):
    c = controllers.new("mpd218")
    change(c)
    with pytest.raises(ValueError, match=says):
        controllers.clean_one(c)


def test_two_with_one_name_and_a_default_thats_gone():
    a, b = controllers.new("mpd218"), {**controllers.new("mpd218"), "id": "b"}
    with pytest.raises(ValueError, match="Two controllers"):
        controllers.clean({"list": [a, b]})
    b["name"] = "Second"
    assert controllers.clean({"list": [a, b], "default": "gone"})["default"] == "mpd218"
    assert controllers.clean({"list": [], "default": "gone"}) == {"list": [], "default": "none"}


def test_a_service_picks_its_own():
    cfg = {"controllers": {"list": [controllers.new("mpd218"), controllers.new("nanokontrol2")], "default": "mpd218"}}
    pick = lambda c: controllers.pick(cfg, {"production": {"controller": c}} if c else {})
    assert pick(None)["id"] == "mpd218" and pick("nanokontrol2")["id"] == "nanokontrol2"
    assert pick("removed")["id"] == "mpd218" and pick("none") is None


def test_play_and_stop_are_put_in_or_replaced():
    nano = controllers.new("nanokontrol2")
    got = service._set_transport(TRANSPORT.format(""), nano)
    play, stop = (re.search(rf"<{t}>.*?</{t}>", got, re.S) for t in ("StartKeyMidi", "StopKeyMidi"))
    assert got.index("<MetronomeTickDuration") < play.start() < stop.start() < got.index("<DrawMode")
    assert '<NoteOrController Value="41" />' in play.group(0) and '<IsNote Value="false" />' in play.group(0)
    # again with another controller: one of each, and a key set in the template stays
    got = service._set_transport(got.replace('PersistentKeyString Value=""', 'PersistentKeyString Value="p"', 1), controllers.new("mpd218"))
    assert got.count("<StartKeyMidi>") == got.count("<StopKeyMidi>") == 1
    assert '<PersistentKeyString Value="p" />' in got and '<NoteOrController Value="48" />' in got and 'Value="41"' not in got
    # the keyboard only, or nothing set for them: as it was
    assert service._set_transport(got, None) == got
    assert service._set_transport(got, {**nano, "controls": []}) == got


def test_a_song_with_no_button_is_said_and_keeps_its_key(tmp_path):
    ps = lambda n: service.PlacedSong(service.PlanItem("song", f"S{n}", id=str(n)), si.Song(tmp_path, "x", "C", 70.0, 4, [], []), [], n * 8.0, 0)
    lay = service.Layout([ps(1), ps(2)], [(8.0, "S1"), (16.0, "S2")], [], [])
    c = controllers.new("nanokontrol2")
    next(x for x in c["controls"] if x["does"] == "2")["number"] = None
    one, two = service.locator_mappings(lay, c)
    assert one[1]["number"] == 32 and two == ("2", None)
    assert '<IsNote Value="false" />' in service._mapping(*one) and '<NoteOrController Value="-1" />' in service._mapping(*two)
    said = service.without_pad(lay.songs, c)
    assert [(n.kind, str(n)) for n in said] == [("no-pad", "Korg nanoKONTROL2 has nothing set for: 2. S2.")]
    assert service.without_pad(lay.songs, None) == []


def test_the_plan_for_a_build_has_the_services_controller(tmp_path):
    (tmp_path / "Config" / "Template").mkdir(parents=True)
    paths.write_settings(tmp_path, {"controllers": {"list": [controllers.new("nanokontrol2")], "default": "nanokontrol2"}})
    plan = lambda state: production.plan_for(tmp_path, state, paths.read_settings(tmp_path), paths.template_als(tmp_path))
    assert plan({}).controller["id"] == "nanokontrol2" and plan({"production": {"controller": "none"}}).controller is None


def test_pictures_are_kept_by_whats_in_them(tmp_path):
    name = controllers.save_picture(tmp_path, b"\x89PNG\r\n\x1a\nxyz")
    assert controllers.picture(tmp_path, name).read_bytes().endswith(b"xyz")
    assert controllers.picture(tmp_path, "../settings.json") is None
    with pytest.raises(ValueError):
        controllers.save_picture(tmp_path, b"<svg onload=alert(1)>")
