"""Countdowns per service type: facts on the file, a default and alternates per type, chosen when a
service is made; Video D plays a copy unless a service picks another file."""
import json

from bridgework import app, production as prod

OLD = {"video_tracks": [{"name": "Video C", "out": "1/2", "file": "Weekend - D.wav", "pitch": True, "length": 900},
                        {"name": "Video D", "out": "3/4", "file": "Weekend - D.wav"}]}


def plan(tmp_path, state, settings):
    return prod.plan_for(tmp_path, state, settings, tmp_path / "Template.als")


def test_before_countdowns_are_set_up_every_type_plays_the_first_tracks_file():
    assert prod.type_countdowns(OLD, "123") == {"default": "Weekend - D.wav", "alternates": []}
    assert prod.countdown_facts(OLD, "Weekend - D.wav") == {"length": 900, "pitch": True, "key": "", "with": ""}
    assert prod.countdown_facts(OLD, "Other.wav") == {"length": None, "pitch": False, "key": "", "with": ""}


def test_each_type_has_a_default_and_alternates_and_unlisted_types_play_other():
    st = dict(OLD, countdown_types={"1": {"default": "Neon.wav", "alternates": ["Lights.wav", "Neon.wav"]},
                                    "2": {"default": "", "alternates": ["Neon.wav"]},
                                    "other": {"default": "Weekend - D.wav", "alternates": []}})
    assert prod.type_countdowns(st, "1") == {"default": "Neon.wav", "alternates": ["Lights.wav"]}
    assert prod.type_countdowns(st, "2")["default"] == ""
    assert prod.type_countdowns(st, "9")["default"] == "Weekend - D.wav"
    assert prod.type_countdowns(st, "")["default"] == "Weekend - D.wav"


def test_the_countdown_plays_on_c_and_a_copy_on_d_with_the_files_own_facts(tmp_path):
    st = dict(OLD, countdowns={"Neon.wav": {"length": 600, "pitch": False, "key": "A"}})
    p = plan(tmp_path, {"production": {"countdown_video": "Neon.wav"}}, st)
    assert [(v["name"], v["file"], v["length"], v["pitch"], v["key"]) for v in p.videos] == [
        ("Video C", "Neon.wav", 600, False, "A"), ("Video D", "Neon.wav", 600, False, "A")]
    assert not p.no_countdown
    p = plan(tmp_path, {"production": {"countdown_video": "Neon.wav", "video_d": "Lobby.wav"}}, st)
    assert [v["file"] for v in p.videos] == ["Neon.wav", "Lobby.wav"]
    p = plan(tmp_path, {"production": {"countdown_video": "Neon.wav", "video_d": ""}}, st)
    assert [v["file"] for v in p.videos] == ["Neon.wav", None]


def test_no_countdown_plays_nothing_and_finds_no_countdown_item(tmp_path):
    p = plan(tmp_path, {"production": {"countdown_video": ""}}, OLD)
    assert [v["file"] for v in p.videos] == [None, None]
    assert p.no_countdown and p.countdown == "none"
    assert p.countdown_id([("a", "Countdown"), ("b", "Welcome")]) is None


def test_a_service_from_before_keeps_its_own_files_per_track(tmp_path):
    p = plan(tmp_path, {"production": {"videos": {"Video D": ""}}}, OLD)
    assert [v["file"] for v in p.videos] == ["Weekend - D.wav", None]
    assert not p.no_countdown


def test_a_service_with_no_choice_plays_its_types_default(tmp_path):
    st = dict(OLD, countdown_types={"7": {"default": "Neon.wav", "alternates": []}})
    p = plan(tmp_path, {"plan": {"service_type_id": "7"}}, st)
    assert [v["file"] for v in p.videos] == ["Neon.wav", "Neon.wav"]


def test_a_new_service_records_its_types_default(tmp_path):
    (tmp_path / "Config").mkdir()
    (tmp_path / "Config" / "settings.json").write_text(json.dumps(
        {"format": 1, "countdown_types": {"7": {"default": "Neon.wav", "alternates": ["Lights.wav"]}, "other": {"default": ""}}}))
    assert app.with_countdown(tmp_path, {}, "7")["production"]["countdown_video"] == "Neon.wav"
    assert app.with_countdown(tmp_path, {}, "8")["production"]["countdown_video"] == ""
    kept = {"production": {"countdown_video": "Lights.wav"}}
    assert app.with_countdown(tmp_path, kept, "7") is kept


def test_settings_are_checked():
    assert app.clean_countdowns({"a.wav": {"length": "15:00", "pitch": 1, "key": "bb"}, "../x.wav": {}}) == {
        "a.wav": {"length": 900, "pitch": True, "key": "Bb", "with": ""}}
    got = app.clean_countdown_types({"7": {"default": "a.wav", "alternates": ["a.wav", "b.wav", "b.wav"], "name": "Weekend"}})
    assert got == {"7": {"default": "a.wav", "alternates": ["b.wav"], "name": "Weekend"}, "other": {"default": "", "alternates": []}}
    assert prod.clean_key("F#m") == "F#m" and prod.clean_key("H") == ""


# A typical setup: two files in sync, the first few songs (not pitched) and the last song (pitched), each on
# its own track pair; Video D and Video D 2 are copies of Video C and Video C 2 for the other output
SAM = {"video_tracks": [{"name": "Video C", "out": "1/2", "file": "first.wav", "pitch": False, "length": 900},
                        {"name": "Video D", "out": "3/4", "file": "first.wav", "pitch": False, "length": 900},
                        {"name": "Video C 2", "out": "1/2", "file": "last - D.wav", "pitch": True, "length": 900},
                        {"name": "Video D 2", "out": "3/4", "file": "last - D.wav", "pitch": True, "length": 900}]}


def test_a_setup_from_before_keeps_its_two_files_in_sync(tmp_path):
    assert prod.countdown_facts(SAM, "first.wav")["with"] == "last - D.wav"
    assert prod.companions(SAM, ["first.wav", "last - D.wav"]) == {"last - D.wav"}
    p = plan(tmp_path, {"production": {"countdown_video": "first.wav"}}, SAM)
    assert [(v["file"], v["pitch"]) for v in p.videos] == [("first.wav", False), ("first.wav", False),
                                                          ("last - D.wav", True), ("last - D.wav", True)]


def test_each_track_plays_the_countdown_or_its_second_file(tmp_path):
    st = {"video_tracks": [{"name": "C", "part": 1}, {"name": "D", "part": 1}, {"name": "C2", "part": 2}],
          "countdowns": {"a.wav": {"with": "b.wav", "pitch": False}, "b.wav": {"pitch": True}, "solo.wav": {}}}
    assert [v["file"] for v in plan(tmp_path, {"production": {"countdown_video": "a.wav"}}, st).videos] == ["a.wav", "a.wav", "b.wav"]
    assert [v["file"] for v in plan(tmp_path, {"production": {"countdown_video": "solo.wav"}}, st).videos] == ["solo.wav", "solo.wav", None]
    own = {"countdown_video": "a.wav", "video_files": {"D": "lobby.wav", "C2": ""}}
    assert [v["file"] for v in plan(tmp_path, {"production": own}, st).videos] == ["a.wav", "lobby.wav", None]


def test_plan_days_lets_a_weekend_plan_match_a_sunday_only_one():
    from bridgework import planning_center as pc
    assert pc.plan_days("November 21 & 22, 2026", "2026-11-21") == ["2026-11-21", "2026-11-22"]
    assert pc.plan_days("Nov 21–22", "2026-11-21") == ["2026-11-21", "2026-11-22"]
    assert pc.plan_days("Nov 21, 28", "2026-11-21") == ["2026-11-21", "2026-11-28"]
    assert pc.plan_days("Dec 31–Jan 1", "2026-12-31") == ["2026-12-31", "2027-01-01"]
    assert pc.plan_days("", "2026-11-22") == ["2026-11-22"]
    assert pc.plan_days("Sun Nov 22", "") == []


def test_a_service_with_no_ableton_time_uses_planning_centers_bumper_time():
    from bridgework import app
    row = lambda kind, title, length=0, **k: dict(kind=kind, title=title, length=length, song=kind == "song", **k)
    rows = [row("header", "Before"), row("item", "Intro Music", 1200, service_position="pre"),
            row("item", "Delay start", 180, service_position="pre"),
            row("header", "WORSHIP"), row("song", "A", 300), row("item", "Welcome", 120),
            row("header", "MESSAGE"), row("item", "Message", 2100)]
    b = app.pc_bumper(rows)                     # no countdown item: timed from after the pre-service items
    assert (b["title"], b["kind"], b["at"], b["from"], b["pc_only"]) == ("Message", "message", 420, "pre", True)
    rows[1]["countdown"] = True
    rows.insert(6, row("item", "Sermon Bumper", 45))
    b = app.pc_bumper(rows)                     # timed from the countdown, to the bumper
    # timed from the countdown, to the bumper; "Delay start" is marked pre-service, so it isn't counted
    assert (b["title"], b["at"], b["from"], b["pre_skipped"]) == ("Sermon Bumper", 420, "countdown", ["Delay start"])


def test_listen_gets_a_countdown_files_sound_as_a_wav(tmp_path):
    import wave
    cfg = tmp_path / "Config"
    (cfg / prod.VIDEOS).mkdir(parents=True)
    with wave.open(str(cfg / prod.VIDEOS / "Countdown - C.wav"), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(8000); w.writeframes(b"\0\0" * 80)
    (cfg / prod.VIDEOS / "Clip.mov").write_bytes(b"not a movie")
    assert prod.listen_audio(cfg, "Countdown - C.wav") == cfg / prod.VIDEOS / "Countdown - C.wav"
    assert prod.listen_audio(cfg, "../secret.wav") is None and prod.listen_audio(cfg, "Nope.wav") is None   # only Config/Videos' own files
    assert prod.listen_audio(cfg, "Clip.mov") is None       # this tool can't read it: said, not a crash
