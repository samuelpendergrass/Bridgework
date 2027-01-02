"""A board or cue list built for one service: the numbers its cues count through (cue_numbers.py)."""
from bridgework import app, boards, build_notes, cue_numbers as cn, cues
from tests.test_cues import KEMPER, MA3, PEDALS, cue, hls, road, root, routed, snap, tracks   # noqa: F401 (root is a fixture)
from tests.test_full_service import _build


def test_places_for_both_ways_of_laying_out_a_board():
    sounds = ["A|clean", "A|lead", "B|clean", "B|lead", "B|big", "A|solo"]
    assert list(cn.places(sounds, 8, "song", None).values()) == [0, 1, 8, 9, 10, 2]          # the song comes back: its own preset
    assert list(cn.places(sounds, 8, "run", None).values()) == [0, 1, 2, 3, 4, 5]
    assert list(cn.places(sounds, 2, "song", None).values()) == [0, 1, 2, 3, 4, 6]           # a full preset goes on into the next
    lock = cn.places(sounds, 8, "song", None)
    moved = cn.places(["C|x", "B|lead", "B|new", "A|clean"], 8, "song", lock)
    assert {k: moved[k] for k in lock} == lock and (moved["C|x"], moved["B|new"]) == (16, 11)
    assert cn.places(["C|x", "B|new"], 8, "run", lock)["C|x"] == 11


def test_what_is_saved_about_counting():
    d = cues.clean_devices([dict(PEDALS, mode="set", set={"per": 4, "first": 999, "how": "x", "junk": 1}), dict(MA3, mode="x")])
    assert d[0]["mode"] == "set" and d[0]["set"] == dict(cn.MIDI, per=4, first=127) and not {"mode", "set"} & set(d[1])
    assert cn.clean_sets({"d1": {"mode": "set", "group": "up", "lock": {"at": {"a|b": 3, "c": "x"}}}, "d2": {"mode": "?"}, "d3": 4}) == \
        {"d1": {"mode": "set", "lock": {"set": {}, "at": {"a|b": 3}}}}
    assert [("count" in x) for x in cn.for_service(d, {"d1": {"mode": "song"}, "d3": {"mode": "set"}})] == [False, True]


def service(root, **sets):
    p = app.plan_payload(root, "1", "made-up")
    app.save_state(root, p["folder"], dict(p["state"], production={"cue_sets": sets}), p["state_rev"])
    return app.plan_payload(root, "1", "made-up")


def shown(p, did):
    return [[(c["label"], c["what"], c["why"]) for c in s["cues"] if c["id"] == did] for s in p["preview"]["segments"] if s.get("cues")]


def test_a_service_counts_through_the_set(root):
    f = road(root)
    routed(root, "Helix")
    ma = dict(MA3, set={"text": '/cmd "Goto Sequence 1 Cue {n}"'})
    cues.save_devices(f, [dict(PEDALS, mode="set"), ma])
    cues.save(f, [cue(1, 0, "d1", "program", "Clean", n=40), cue(1, 0, "d1", "cc", n=69, value=5), cue(1, 4, "d1", "cc", n=11, value=90),
                  cue(2, 0, "d1", "program", "Lead", n=41), cue(1, 0, "d3", "message", "Blue"), cue(2, 0, "d3", "message", text="/go 7")])
    _build(root)
    saved = cues.load(f)
    p = service(root, d3={"mode": "set"})
    first, again = shown(p, "d1")
    assert first == [("Clean", "Program 0, CC 69 = 0", ""), ("", "CC 11 = 90", ""), ("Lead", "Program 0, CC 69 = 1", "")]
    assert again[0] == ("Lead", "Program 0, CC 69 = 1", "")                                # the song comes back turned around
    assert shown(p, "d3") == [[("Blue", "Cue 1", ""), ("", "Cue 2", "")], [("", "Cue 2", ""), ("Blue", "Cue 1", "")]]
    out = app.build_service(root, "1", "made-up", 1.0, "Default")
    got = tracks(root / "Services" / out["folder"] / out["file"])
    assert [(x[2].split(" · ")[0], x[3]) for x in got["Helix"][1]] == [("Clean", 0), ("CC 11 = 90", -1), ("Lead", 0), ("Lead", 0), ("Clean", 0), ("CC 11 = 90", -1)]
    assert [x[2] for x in got["Lights +OSC [10.0.0.5:8000]"][1]] == [f'/cmd "Goto Sequence 1 Cue {n}"' for n in (1, 2, 2, 1)]
    assert cues.load(f) == saved
    assert shown(service(root, d1={"mode": "song"}), "d1")[0][0] == ("Clean", "Program 40", "")
    cues.save_devices(f, [dict(PEDALS, set={"how": "program", "first": 127, "reuse": False}), MA3])
    p = service(root, d1={"mode": "set"}, d3={"mode": "set"})
    assert [x[1:] for s in shown(p, "d1") for x in s if "CC" not in x[1]] == [("Program 127", "")] + [(f"Program {n}", "there are only programs up to 127") for n in (128, 129, 130)]
    assert shown(p, "d3")[0][0] == ("Blue", "Cue 1", "its service cue command isn't typed in Settings")


def test_numbers_stay_once_the_board_is_built(root):
    f = road(root)
    routed(root, "Helix")
    cues.save_devices(f, [dict(PEDALS, mode="set"), KEMPER])
    cues.save(f, [cue(1, 0, "d1", "program", "Clean"), cue(2, 0, "d1", "program", "Lead")])
    _build(root)
    cs = [c for s in app.plan_payload(root, "1", "made-up")["preview"]["segments"] for c in s.get("cues") or []]
    lock = {"set": {"group": "run"}, "at": {c["sound"]: c["n"] for c in cs}}
    cues.save(f, [cue(1, 0, "d1", "program", "Intro"), cue(1, 4, "d1", "program", "Clean"), cue(2, 0, "d1", "program", "Lead")])
    p = service(root, d1={"lock": lock})
    assert [x[:2] for x in shown(p, "d1")[0]] == [("Intro", "Program 0, CC 69 = 2"), ("Clean", "Program 0, CC 69 = 0"), ("Lead", "Program 0, CC 69 = 1")]
    assert [c["label"] for s in p["preview"]["segments"] for c in s.get("cues") or [] if c["new"]] == ["Intro", "Intro"]
    out = app.build_service(root, "1", "made-up", 1.0, "Default")
    said = out["log"]
    assert said.count("Intro (Program 0, CC 69 = 2) was added after Helix's numbers were kept") == 1 and build_notes.KINDS["cue-new"][0] == "check"


def test_a_board_imported_for_the_service_gives_the_numbers(root):
    f = road(root)
    routed(root, "Helix")
    cues.save_devices(f, [PEDALS])
    cues.save(f, [cue(1, 0, "d1", "program", "lead", n=40), cue(1, 0, "d1", "cc", n=69, value=5), cue(1, 4, "d1", "cc", n=11, value=90),
                  cue(1, 8, "d1", "program", "Solo", n=41), cue(1, 12, "d1", "program", n=42), snap(2, 0, "Elsewhere", "Big")])
    _build(root)
    p = app.plan_payload(root, "1", "made-up")
    own = boards.read(hls(None, ("Morning Road", ["Clean", "Lead", "Big"])), "sunday.hls")

    def with_(**prod):
        now = app.plan_payload(root, "1", "made-up")
        app.save_state(root, p["folder"], dict(now["state"], production=prod), now["state_rev"])
        return app.plan_payload(root, "1", "made-up")
    got = with_(boards={"d1": own})
    assert shown(got, "d1")[0] == [("", "Lead · 01B Morning Road", ""), ("", "CC 11 = 90", ""), ("Solo", "Program 41", "01B Morning Road has no snapshot called Solo"),
                                   ("", "Program 42", "it has no label to find on the board"), ("", "Big · 01B Morning Road", "")]
    assert [(d["built"], d["count"]) for d in got["preview"]["cue_devices"]] == [("sunday.hls", None)]
    out = app.build_service(root, "1", "made-up", 1.0, "Default")
    clips = tracks(root / "Services" / out["folder"] / out["file"])["Helix"][1]
    assert [x[3] for x in clips[:3]] == [1, -1, 1] and "has no snapshot called Solo" in out["log"]
    # the same service back on song cues, with the setlist kept for later
    got = with_(boards={"d1": own}, cue_sets={"d1": {"mode": "song"}})
    assert shown(got, "d1")[0][0] == ("lead", "Program 40", "") and got["preview"]["boards"][0]["own"] is False


def test_sounds_picked_by_name_are_counted_too(root):
    f = road(root)
    routed(root, "Helix")
    cues.save_devices(f, [PEDALS])
    cues.save(f, [snap(1, 0, "Road", "Lead", s=4), snap(2, 0, "Road", "Clean")])
    boards.save(root / "Config", "d1", boards.read(hls(("Road", ["Clean", "", "", "", "Lead"]))))
    _build(root)
    assert shown(service(root), "d1")[0] == [("", "Lead · 01A Road", ""), ("", "Clean · 01A Road", "")]
    p = service(root, d1={"mode": "set"})
    assert shown(p, "d1")[0] == [("Lead", "Program 0, CC 69 = 0", ""), ("Clean", "Program 0, CC 69 = 1", "")]
    assert p["preview"]["boards"][0]["board"] is None
