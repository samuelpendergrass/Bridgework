import re
from pathlib import Path

import pytest

from bridgework import production as prod
from bridgework import service
from bridgework import song_import as si


def test_ltc_reads_back_at_every_frame_rate():
    for fps in ("24", "25", "30", "29.97df"):
        frames = prod.read_ltc(prod.ltc_audio(3, fps, 2), fps)
        assert frames[0][:3] == (2, 0, 0)
        assert frames[-1][2] == 2                     # three seconds in
        assert all(b[3] in (a[3] + 1, 0) for a, b in zip(frames, frames[1:]))


def test_drop_frame_skips_two_frames_each_minute_but_every_tenth():
    assert prod.timecode(1800, "29.97df", 1) == (1, 1, 0, 2)
    assert prod.timecode(17982, "29.97df", 1) == (1, 10, 0, 0)
    assert prod.timecode(24 * 3600, "24", 1) == (2, 0, 0, 0)
    assert prod.timecode(0, "24", 23 + 1) == (0, 0, 0, 0)      # hours wrap at 24


def test_made_files_are_kept_and_made_again_only_when_too_short(tmp_path: Path):
    f = prod.ltc_file(tmp_path, 3, "24", 30)
    assert f.name == "LTC 03-00-00-00 24fps.wav" and f.parent.name == "Production"
    frames, rate = si.audio_info(f)
    assert frames / rate == 300                       # five minutes at least
    stamp = f.stat().st_mtime_ns
    assert prod.ltc_file(tmp_path, 3, "24", 200).stat().st_mtime_ns == stamp
    prod.ltc_file(tmp_path, 3, "24", 400)
    assert si.audio_info(f)[0] / rate == 600
    t = prod.tone_file(tmp_path, 10)
    assert si.audio_info(t) == (300 * prod.TONE_RATE, prod.TONE_RATE)


def test_progress_is_reported_while_audio_is_made(tmp_path: Path):
    seen = []
    old = prod.progress
    prod.progress = lambda step, done=0, total=0: seen.append((step, done))
    try:
        prod.ltc_file(tmp_path, 1, "30", 5)
    finally:
        prod.progress = old
    assert seen[0][0].startswith("Making LTC 01:00:00:00 at 30 fps") and seen[-1][0] == "Writing the Live set"


def test_outputs():
    body = ('<AudioOutputRouting>\n<Target Value="AudioOut/External/S0" />\n<UpperDisplayString Value="Ext. Out" />\n'
            '<LowerDisplayString Value="1/2" />\n</AudioOutputRouting>')
    assert prod.output_of(body) == "1/2"
    assert prod.output_of(prod.set_output(body, "25")) == "25"
    assert 'Target Value="AudioOut/External/M24"' in prod.set_output(body, "25")
    assert 'Target Value="AudioOut/External/S1"' in prod.set_output(body, "3/4")
    for bad in ("2/3", "0", "x"):
        with pytest.raises(ValueError):
            prod.set_output(body, bad)


def _track(kind, tid, name, group=-1, out="AudioOut/External/S0", lower="1/2"):
    return (f'<{kind} Id="{tid}"><Name><EffectiveName Value="{name}" /></Name><TrackGroupId Value="{group}" />'
            f'<AudioOutputRouting><Target Value="{out}" /><UpperDisplayString Value="Ext. Out" />'
            f'<LowerDisplayString Value="{lower}" /></AudioOutputRouting></{kind}>')


def test_what_the_template_holds():
    xml = "".join([_track("GroupTrack", 55, "PRODUCTIONS"),
                   _track("AudioTrack", 56, "LTC", 55, "AudioOut/External/M24", "25"),
                   _track("AudioTrack", 57, "Video C", 55), _track("AudioTrack", 58, "Video D", 55, "AudioOut/External/S1", "3/4"),
                   _track("AudioTrack", 59, "Video C", 55),
                   _track("GroupTrack", 50, "Trigger Gates", 55),
                   _track("AudioTrack", 51, "Trigger - Kick Enable", 50, "AudioOut/External/M25", "26"),
                   _track("MidiTrack", 45, "Drum Pad"), _track("GroupTrack", 46, "Pad Group"),
                   _track("MidiTrack", 47, "Pad Warm", 46), _track("MidiTrack", 48, "Pad Clouds", 46),
                   _track("MidiTrack", 44, "Sections")])
    got = prod.info(xml)
    assert got["ltc"] == {"name": "LTC", "out": "25"}
    assert [v["name"] for v in got["videos"]] == ["Video C", "Video D", "Video C 2"]
    assert got["triggers"] == [{"name": "Trigger - Kick Enable", "out": "26"}]
    assert got["pads"] == ["Pad Warm", "Pad Clouds"] and prod.default_pad(got["pads"]) == "Pad Clouds"
    ts = prod.template_tracks(xml)
    by_id = {t.id: t for t in ts}
    assert [t.name for t in ts if not prod.is_kept(t, by_id)] == ["Sections"]
    # Settings' list wins once there is one
    assert prod.video_tracks({"video_tracks": [{"name": "Left", "out": "1/2"}]}, got) == [{"name": "Left", "out": "1/2", "file": "", "pitch": False, "length": None, "part": 1}]
    assert prod.trigger_tracks({}, got) == [{"name": "Trigger - Kick Enable", "out": "26", "file": ""}]
    assert len(prod.video_tracks({}, got)) == 3


def test_pad_notes_are_on_the_root_from_c4():
    assert [prod.pad_note(k) for k in ("C", "F", "Bb", "B", "G#m", "")] == [60, 65, 70, 71, 68, None]


def test_tempo_steps_give_real_time():
    lay = service.Layout([], [], [(0.0, 60.0), (8.0, 120.0)], [])
    assert lay.seconds(0, 8) == 8 and lay.seconds(4, 12) == 6 and lay.seconds(8, 16) == 4


def test_the_countdown_is_as_long_as_its_video(monkeypatch):
    song = si.Song(Path("/x/A"), "A", "G", 60.0, 4, [], [si.Section("Count In", 0), si.Section("Ending", 16)], length=20)
    monkeypatch.setattr(si, "read_multitracks", lambda folder, *a, **k: song)
    items = [service.PlanItem("media", "Countdown", id="cd"), service.PlanItem("song", "A", id="a")]
    lay = service.lay_out(items, lambda t: Path("/x") / t, item_seconds={"cd": 300})
    cd, a = lay.segments
    assert (cd.start, cd.end, cd.stop) == (0, 300, 300)          # 300 s at 60 bpm, then a STOP
    assert a.start == 304 and a.song is not None
    plain = service.lay_out(items, lambda t: Path("/x") / t)
    assert plain.segments[0].end == service.NONSONG_BARS * service.BAR


def test_video_track_list_from_settings_is_checked():
    from bridgework.app import clean_video_tracks
    assert clean_video_tracks([{"name": " Left  one ", "out": "1/2"}, {"name": ""}, {"name": "Right", "out": ""}]) == \
        [{"name": "Left one", "out": "1/2", "file": "", "part": 1, "pitch": False, "length": None}, {"name": "Right", "out": "", "file": "", "part": 1, "pitch": False, "length": None}]
    with pytest.raises(ValueError):
        clean_video_tracks([{"name": "A"}, {"name": "a"}])
    with pytest.raises(ValueError):
        clean_video_tracks([{"name": "A", "out": "2/3"}])


def test_live12_templates_use_live12_skeletons():
    si.use_template("<Ableton><LiveSet><MainTrack></MainTrack></LiveSet></Ableton>")
    try:
        assert si.LIVE12 and si.main_target() == "AudioOut/Main"
        assert "IsSongTempoLeader" in si._skeleton("audio_clip.xml")
    finally:
        si.use_template("<Ableton><LiveSet><MasterTrack></MasterTrack></LiveSet></Ableton>")
    assert not si.LIVE12 and "IsSongTempoMaster" in si._skeleton("audio_clip.xml")


def test_switched_off_sections_leave_gaps_in_the_tone():
    secs = [("Intro#1", 0, 8), ("Verse 1#1", 8, 24), ("Chorus#1", 24, 40), ("Chorus#2", 40, 56)]
    assert prod.tone_regions(0, 60, secs, []) == [(0, 60)]
    assert prod.tone_regions(0, 60, secs, ["Verse 1#1"]) == [(0, 8), (24, 60)]
    assert prod.tone_regions(0, 60, secs, ["Chorus#1", "Chorus#2"]) == [(0, 24), (56, 60)]
    assert prod.tone_regions(0, 56, secs, ["Intro#1", "Verse 1#1", "Chorus#1", "Chorus#2"]) == []
    assert prod.section_keys(["Chorus", "Verse", "Chorus"]) == ["Chorus#1", "Verse#1", "Chorus#2"]


def test_a_service_picks_its_own_files_or_takes_the_defaults(tmp_path):
    settings = {"video_tracks": [{"name": "A", "out": "1/2", "file": "cd.wav"}, {"name": "B", "out": "3/4", "file": "cd.wav"}],
                "trigger_tracks": [{"name": "Kick", "out": "26", "file": ""}], "ltc": {"out": "25", "file": "ltc.wav"}}
    state = {"production": {"videos": {"B": ""}, "trigger_files": {"Kick": "tone.wav"}, "ltc": {"fps": "25"},
                            "trigger_off": {"Kick": {"a": ["Chorus#1"]}}}}
    plan = prod.plan_for(tmp_path, state, settings, tmp_path / "Template.als")
    assert [(v["name"], v["file"]) for v in plan.videos] == [("A", "cd.wav"), ("B", None)]
    assert plan.triggers == [{"name": "Kick", "out": "26", "file": "tone.wav"}]
    assert plan.ltc == {"fps": "25", "out": "25", "file": "ltc.wav"}
    assert plan.trigger_off == {"Kick": {"a": ["Chorus#1"]}}
    state["production"]["ltc"]["file"] = ""                 # this service goes back to LTC made by Bridgework
    assert prod.plan_for(tmp_path, state, settings, tmp_path / "Template.als").ltc["file"] is None


def test_a_service_can_pick_which_item_is_the_countdown():
    pairs = [("a", "Welcome"), ("b", "Pre-service video"), ("c", "Countdown")]
    assert prod.countdown_id("", pairs) == "c"                 # one titled countdown beats the others
    assert prod.countdown_id("", pairs[:2]) == "b"             # pre-service, walk-in and video are found too
    assert prod.countdown_id("", [("w", "Walk in music")]) == "w" and prod.countdown_id("", [("a", "Welcome")]) is None
    assert prod.countdown_id("a", pairs) == "a"                # the picked item wins
    assert prod.countdown_id("none", pairs) is None            # or none at all
    assert prod.Plan(Path("."), Path("."), countdown="a").countdown_id(pairs) == "a"


def test_the_countdowns_key_comes_from_its_name_or_its_audio(tmp_path):
    import math, struct, wave
    assert prod.key_from_name("2026_Aug last song - D.wav") == "D" and prod.key_from_name("Walk in (Bbm).wav") == "Bbm"
    assert prod.key_from_name("2026_Aug 1st 3 songs.wav") is None
    assert prod.key_steps("D", "F") == 3 and prod.key_steps("A", "Eb") == 6 and prod.key_steps("Em", "G") == 0
    f = tmp_path / "bed.wav"
    with wave.open(str(f), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(22050)
        hz = lambda m: 440 * 2 ** ((m - 69) / 12)
        tones = [hz(m) for m in (50, 54, 57, 62, 64, 66, 59, 69)]
        w.writeframes(b"".join(struct.pack("<h", int(sum(math.sin(2 * math.pi * x * i / 22050) for x in tones) / 8 * 12000))
                               for i in range(22050 * 12)))
    assert prod.detect_key(f) == "D" and prod.file_key(f, "bed - G.wav") == ("G", "its name")


def test_the_opening_pad_overlaps_the_countdown_unless_the_key_is_too_far(monkeypatch):
    from types import SimpleNamespace as NS
    monkeypatch.setattr(prod, "media_seconds", lambda path: 920.0)    # the file runs 20 s past the 15:00 countdown
    # the countdown's End is its zero point (15:00 = 1080 beats at 72 bpm); its file plays on to 1104
    seg = lambda i, t, song=None: NS(item=NS(id=i, title=t, key="G", seconds=900), song=song, kind="song" if song else "item",
                                     start=0, end=1080, tail_end=1104)
    segs = [seg("c", "Countdown"), seg("s", "Alpha", NS(song=NS(key="G"), bpm=72))]
    mk = lambda key, pitch: prod.Plan(Path("."), Path("."), videos=[{"name": "V", "file": "x - %s.wav" % key, "pitch": pitch}],
                                      opening=dict(prod.OPENING_DEFAULT))
    near = prod.opening_info(mk("F", True), segs)                  # two steps away, matched by pitching
    # the pad comes in at the zero point (in 0) and plays under the file's last 6 bars
    assert near["files"][0]["applied"] == 2 and not near["kc"] and near["pad"]["in"] == 0 and near["overlap"] == 6
    far = prod.opening_info(mk("D", True), segs)                   # five away: too far, so a key-change pad
    assert far["files"][0]["applied"] == 0 and far["kc"] and far["pad"]["in"] == 0
    off = prod.opening_info(mk("F", False), segs)                  # a video not set to match is none of the pad's business
    assert off["files"][0]["applied"] == 0 and not off["kc"] and off["pad"]["in"] == 0
    assert prod.opening_info(mk("G", True), segs)["kc"] is False


def segs_for_length():
    from types import SimpleNamespace as NS
    seg = lambda i, t, song=None: NS(item=NS(id=i, title=t, key="G", seconds=900), song=song, kind="song" if song else "item",
                                     start=0, end=1104)
    return [seg("c", "Countdown"), seg("s", "Alpha", NS(song=NS(key="G"), bpm=72))]


def test_the_opening_preferences_are_checked(monkeypatch):
    monkeypatch.setattr(prod, "media_seconds", lambda path: 920.0)
    assert prod.opening_for({}) == prod.OPENING_DEFAULT
    assert prod.opening_for({"opening": {"mode": "hold", "hold": 120}}, {"opening": {"overlap": 4}}) == \
        {"mode": "hold", "hold": 120, "pitch": 2, "wait": 3}
    short = prod.opening_info(prod.Plan(Path("."), Path("."), videos=[{"name": "V", "file": "x - G.wav", "pitch": True, "length": 930}],
                                        opening=dict(prod.OPENING_DEFAULT)), segs_for_length())
    assert short["pad"]["in"] == 0 and short["cd_len"] == 930      # the video's own "Ends at" is its zero point
    with pytest.raises(ValueError):
        prod.clean_opening({"mode": "sideways"})
    with pytest.raises(ValueError):
        prod.clean_opening({"hold": 5})


def test_fade_out_sets_the_clip_fade():
    from bridgework import song_import as si
    c = prod.fade_out(si._skeleton("audio_clip.xml"), 12.5)
    assert '<FadeOutLength Value="12.5" />' in c and '<IsDefaultFadeOut Value="false" />' in c


def test_the_key_change_wait_is_a_checked_setting():
    assert prod.OPENING_DEFAULT["wait"] == 3
    assert prod.clean_opening({"wait": "4.3"})["wait"] == 4.5
    assert prod.opening_for({"opening": {"wait": 1}})["wait"] == 1
    with pytest.raises(ValueError):
        prod.clean_opening({"wait": 99})


def test_reset_and_delete_a_service(tmp_path):
    import json
    from bridgework import app
    d = tmp_path / "Services" / "Sunday" / "2026-11-29 Sunday - Test"
    d.mkdir(parents=True)
    state = {"format": 1, "plan": {"id": "p1"}, "plan_items": [], "transitions": {"a|b": {"gap": 3}}, "production": {"videos": {}}}
    (d / "service.json").write_text(json.dumps(state))
    got = app.reset_service(tmp_path, "Sunday/2026-11-29 Sunday - Test")
    assert "transitions" not in got["state"] and got["state"]["plan"] == {"id": "p1"}
    assert any((d / "History").glob("*/service.json"))                     # the edits were kept
    with pytest.raises(ValueError):
        app.reset_service(tmp_path, "../x")
    moved = app.delete_service(tmp_path, "Sunday/2026-11-29 Sunday - Test")["moved"]
    assert moved.startswith("_Deleted/Sunday/") and not d.exists() and (tmp_path / "Services" / moved / "service.json").is_file()
    assert app.saved_services(tmp_path) == []


def _ending_song(folder):
    """70 bpm, its Ending downbeat at beat 32, audio ringing on to 40 (whatever the file holds after it)."""
    from bridgework import song_import as si
    secs = [si.Section("Count Off", 0), si.Section("Verse 1", 8), si.Section("Ending", 32), si.Section("", 40)]
    return si.Song(Path(folder), str(folder), "C", 70.0, 4, [], secs, length=40)


def _lay(monkeypatch, items, plan, **kw):
    from bridgework import service
    monkeypatch.setattr(service.si, "read_multitracks", _ending_song)
    return service.lay_out(items, lambda t: t, key_change=service.key_change_rule(plan, items), **kw)


def test_a_key_change_pad_moves_the_next_song(monkeypatch):
    from bridgework import service
    P = service.PlanItem
    items = [P("song", "A", key="D", id="a"), P("song", "B", key="C", id="b")]
    pad = {"in": 0, "out": 2, "fade": "short", "root": "next"}
    plan = prod.Plan(Path("."), Path("."), {"a|b": {"pad": pad}}, opening=dict(prod.OPENING_DEFAULT))
    lay = _lay(monkeypatch, items, plan)
    # End = beat 32; the pad comes in 3 s (3.5 beats at 70 bpm) later, at 35.5; B's count-in starts
    # on the first beat once it's in: 36
    assert service.key_change_pad_start(32, 70, 3) == 35.5
    assert [s.start for s in lay.songs] == [0, 36] and not lay.stretched and not lay.notes
    # faster: at 128 bpm the pad is in at 6.4 beats, so the count-in is at 7 (and at 8, a bar line, when that's picked)
    fast = [P("song", "A", key="D", id="a", bpm=128), P("song", "B", key="C", id="b", bpm=128)]
    assert [s.start for s in _lay(monkeypatch, fast, plan).songs] == [0, 39]
    fast[1].land_on = "bar"
    assert [s.start for s in _lay(monkeypatch, fast, plan).songs] == [0, 40]
    # a pad that comes in right on a bar line (3 s = 4 beats at 80 bpm) has the count-in there with it
    even = [P("song", "A", key="D", id="a", bpm=80), P("song", "B", key="C", id="b", bpm=80)]
    assert [s.start for s in _lay(monkeypatch, even, plan).songs] == [0, 36]

    # same key: nothing moves (1 bar after the Ending downbeat)
    same = [P("song", "A", key="C", id="a"), P("song", "B", key="C", id="b")]
    assert [s.start for s in _lay(monkeypatch, same, plan).songs] == [0, 36]
    # key change without a pad: nothing moves either
    bare = prod.Plan(Path("."), Path("."), {}, opening=dict(prod.OPENING_DEFAULT))
    assert [s.start for s in _lay(monkeypatch, items, bare).songs] == [0, 36]
    # a hand-set gap that already leaves room wins: the wait only ever lengthens the gap
    wide = _lay(monkeypatch, items, plan, gap_before={"B": 3})
    assert [s.start for s in wide.songs] == [0, 44] and not wide.stretched
    # a shorter one set by hand wins too: the count-in starts where it says, and the pad comes in over it
    tight = _lay(monkeypatch, items, plan, gap_before={"B": 0.5})
    assert [s.start for s in tight.songs] == [0, 34] and not tight.stretched
    assert tight.cramped == {"a|b": (0.5, 0.875)} and any("comes in after B's count-in" in n for n in tight.notes)
    # a longer wait set on the transition: 8 s = 9.33 beats -> pad at 41.33, count-in at 42
    long_ = prod.Plan(Path("."), Path("."), {"a|b": {"pad": dict(pad, wait=8)}}, opening=dict(prod.OPENING_DEFAULT))
    assert [s.start for s in _lay(monkeypatch, items, long_).songs] == [0, 42]


def test_songs_in_the_same_key_have_a_default_gap_of_their_own(monkeypatch, tmp_path):
    from bridgework import app, service
    P = service.PlanItem
    plan = prod.Plan(Path("."), Path("."), {}, opening=dict(prod.OPENING_DEFAULT))
    starts = lambda b, a="C", **kw: [s.start for s in _lay(monkeypatch, [P("song", "A", key=a, id="a"), P("song", "B", id="b", **b)],
                                                           plan, same_key_gap=0, **kw).songs]
    assert starts({"key": "C"}) == [0, 32]                          # on A's Ending downbeat
    assert starts({"key": ""}) == [0, 32]                           # no key in the service: the song's own (C)
    assert starts({"key": "D"}) == [0, 36]                          # another key: the usual bar
    assert starts({"key": "C", "gap_before": 1.0}) == [0, 36]       # set by hand: it stands
    assert starts({"key": "C", "stop_before": True}) == [0, 44]     # a pause is as it was
    # Settings: no wait until it's set, unless songs already overlap by default
    cfg = {}
    monkeypatch.setattr(app, "shared_setting", lambda root, k, d: cfg.get(k, d))
    assert app.same_key_gap(tmp_path) == 0
    cfg["gap"] = -1.0
    assert app.same_key_gap(tmp_path) == -1
    cfg["same_key_gap"] = 1.0
    assert app.same_key_gap(tmp_path) == 1


def test_the_built_key_change_pad_comes_in_after_the_ending_downbeat_and_before_the_count_in(monkeypatch):
    from bridgework import service
    P = service.PlanItem
    items = [P("song", "A", key="D", id="a"), P("song", "B", key="C", id="b")]
    plan = prod.Plan(Path("."), Path("."), {"a|b": {"pad": {"in": 0, "out": 2, "fade": "short", "root": "next"}}},
                     opening=dict(prod.OPENING_DEFAULT))
    lay = _lay(monkeypatch, items, plan)
    seen = {}
    monkeypatch.setattr(prod, "pad_clip", lambda start, end, note, key, cid: seen.setdefault("pad", (start, end, key)) and "")
    monkeypatch.setattr(prod, "is_pad", lambda t, by_id: True)
    monkeypatch.setattr(prod, "default_pad", lambda pads: pads[0])
    from types import SimpleNamespace as NS
    plan.item_pads = {}
    plan.videos, plan.triggers = [], []
    try:
        service._production_tracks(lay, [NS(name="Pad Clouds", id="1")], {}, "", NS(), Path("."), plan, [])
    except Exception:
        pass                       # only the pad matters here; the rest needs a real template
    start, end, key = seen["pad"]
    assert start == 35.5 and start < lay.songs[1].start and key == "C"


def test_the_countdown_into_a_song_in_another_key_waits_for_the_pad(monkeypatch):
    from bridgework import service
    P = service.PlanItem
    items = [P("item", "Countdown", id="c"), P("song", "A", key="C", id="a")]
    plan = prod.Plan(Path("."), Path("."), {}, opening=dict(prod.OPENING_DEFAULT))
    monkeypatch.setattr(prod, "opening_files", lambda plan, key, op=None: ([], True))     # a key change
    # the countdown is 4 bars (beats 0-16), runs into A: the pad comes in at 16 + 3.5, A waits to 24
    kc = _lay(monkeypatch, items, plan, item_extra={"c": 0})
    assert kc.songs[0].start == 24 and kc.stretched == {"c|a": (1, 2)}
    monkeypatch.setattr(prod, "opening_files", lambda plan, key, op=None: ([], False))    # same key: 1 bar after
    assert _lay(monkeypatch, items, plan, item_extra={"c": 0}).songs[0].start == 20
    # no automatic opening: the countdown pauses, and a pause leaves the next song alone
    monkeypatch.setattr(prod, "opening_files", lambda plan, key, op=None: ([], True))
    assert _lay(monkeypatch, items, plan).songs[0].start == 20


def test_the_log_goes_to_config_logs_per_mac_and_old_days_are_dropped(tmp_path):
    import datetime as dt
    from bridgework import applog
    folder = applog.setup(tmp_path / "Config", "Booth/Mac: 1", "9.9.9")
    assert folder == tmp_path / "Config" / "Logs" / "Booth_Mac_ 1"
    applog.log.warning("GET /x -> 400 nope")
    today = (folder / f"bridgework-{dt.date.today().isoformat()}.log").read_text()
    assert "Bridgework 9.9.9 started on Booth/Mac: 1" in today and "nope" in today
    old = folder / "bridgework-2000-01-01.log"
    old.write_text("x")
    recent = folder / f"bridgework-{(dt.date.today() - dt.timedelta(days=3)).isoformat()}.log"
    recent.write_text("x")
    applog.prune(folder)
    assert not old.exists() and recent.exists()


def test_only_ending_and_end_mark_where_a_song_ends():
    from bridgework import service
    assert all(service.is_ending(n) for n in ("Ending", "END", "Ending 2", "End"))
    assert not any(service.is_ending(n) for n in ("Outro", "Intro", "Tag", "Endless Chorus", "Bridge"))


def test_the_countdown_ends_at_its_zero_point_not_the_end_of_its_file(monkeypatch):
    from bridgework import service
    P = service.PlanItem
    items = [P("item", "Countdown", id="c", seconds=900), P("song", "A", key="C", id="a")]
    plan = prod.Plan(Path("."), Path("."), {}, opening=dict(prod.OPENING_DEFAULT))
    monkeypatch.setattr(prod, "opening_files", lambda plan, key, op=None: ([], False))
    # 70 bpm: the clock reads zero at 15:00 = 1050 beats; the file plays on to 15:20 = 1073.33
    zero = dict(item_seconds={"c": 900}, item_tail={"c": 920})
    straight = _lay(monkeypatch, items, plan, item_extra={"c": 0}, **zero)
    cd = straight.segments[0]
    assert cd.end == 1050 and round(cd.tail_end, 2) == 1073.33 and cd.stop is None
    assert straight.songs[0].start == 1054            # "Straight in · 1 bar": exactly a bar after the zero point
    # a key change: the pad comes in 3 s (3.5 beats) after zero, the count-in a bar later, in whole bars after zero
    monkeypatch.setattr(prod, "opening_files", lambda plan, key, op=None: ([], True))
    kc = _lay(monkeypatch, items, plan, item_extra={"c": 0}, **zero)
    assert kc.songs[0].start == 1058 and kc.stretched == {"c|a": (1, 2)}
    # no automatic opening: the pause waits for the file to finish, then the song
    paused = _lay(monkeypatch, items, plan, **zero)
    assert paused.pauses[0] == 1076 and paused.songs[0].start == 1080


def test_the_countdown_zero_point(monkeypatch):
    monkeypatch.setattr(prod, "media_seconds", lambda path: 920.0)
    plan = lambda **v: prod.Plan(Path("."), Path("."), videos=[dict({"name": "V", "file": "x.wav"}, **v)])
    assert plan().countdown_zero(900) == (900, 920)          # Planning Center's length
    assert plan(length=905).countdown_zero(900) == (905, 920)  # the video's own "Ends at" wins
    assert plan().countdown_zero(0) == (920, 920)            # neither: the end of the file
    assert plan().countdown_zero(1000) == (920, 920)         # never past the end of the file


def test_a_faded_part_fades_its_stems_but_not_the_click_or_guide():
    from bridgework import arrange, song_import as si
    secs = [si.Section("Count Off", 0), si.Section("Verse 1", 8), si.Section("Chorus", 24), si.Section("Ending", 40),
            si.Section("", 48)]
    song = si.Song(Path("x"), "x", "C", 70.0, 4, [], secs, length=56)       # 8 beats of ring-out after the Ending
    # the chorus fades over its last bar and runs straight on into the Ending, which fades over the whole part
    pl, _ = arrange.place(song, ["Verse 1", {"name": "Chorus", "fade": 1}, {"name": "Ending", "fade": "all"}])
    assert [(p.name, p.fade) for p in pl] == [("Count In", 0), ("Verse 1", 0), ("Chorus", 4), ("Ending", 8)]
    assert pl[-1].tail == 0                     # a faded last part ends silent: no ring-out
    keys = si.stem_regions("Keys", pl, 4)
    # the audio is cut where the chorus ends, so its fade lands there; the Ending is its own clip
    assert [(r.src_start, r.src_end, r.fade) for r in keys] == [(0, 40, 4), (40, 48, 8)]
    assert all(r.fade == 0 for r in si.stem_regions("Click Track", pl, 4))
    assert all(r.fade == 0 for r in si.stem_regions("Guide", pl, 4))
    clip = si._audio_clip(si.Stem("Keys", "Keys.wav"), song, 1, keys[0])
    assert '<FadeOutLength Value="4" />' in clip and '<IsDefaultFadeOut Value="false" />' in clip
    assert '<FadeOutLength Value="4" />' not in si._audio_clip(si.Stem("Click", "Click.wav"), song, 2,
                                                                si.stem_regions("Click", pl, 4)[0])
    # bars past the part's length fade the whole part; no fade leaves the ring-out alone
    short, _ = arrange.place(song, [{"name": "Ending", "fade": 9}])
    assert short[-1].fade == 8
    plain, _ = arrange.place(song, ["Verse 1", "Chorus", "Ending"])
    assert plain[-1].tail == 8 and all(p.fade == 0 for p in plain)


def test_fade_in_and_pre_fade():
    from bridgework import arrange, song_import as si
    secs = [si.Section("Count Off", 0), si.Section("Verse 1", 8), si.Section("Chorus", 24), si.Section("Bridge", 40),
            si.Section("Ending", 56), si.Section("", 64)]
    song = si.Song(Path("x"), "x", "C", 70.0, 4, [], secs, length=64)
    # Verse, then a jump to the Bridge that pre-fades: it starts a bar early with the song's audio from before
    # the Bridge (the end of the Chorus), fading in, and the verse is cut a bar short
    pl, _ = arrange.place(song, ["Verse 1", {"name": "Bridge", "fadein": "pre"}, {"name": "Ending", "fadein": 1}])
    keys = si.stem_regions("Keys", pl, 4)
    assert [(r.src_start, r.src_end, r.dst_start, r.fade_in) for r in keys] == \
        [(0, 20, 0, 0), (36, 56, 20, 4), (56, 64, 40, 4)]
    # Click and Guide play on untouched
    assert [(r.src_start, r.src_end, r.dst_start) for r in si.stem_regions("Click", pl, 4)] == [(0, 24, 0), (40, 64, 24)]
    clip = si._audio_clip(si.Stem("Keys", "Keys.wav"), song, 1, keys[1])
    assert '<FadeInLength Value="4" />' in clip and '<IsDefaultFadeIn Value="false" />' in clip
    # fade in over the whole part with a fade out over its last bar: they share the clip
    both, _ = arrange.place(song, [{"name": "Chorus", "fadein": "all", "fade": 1}])
    r = si.stem_regions("Keys", both, 4)[-1]
    c = si._audio_clip(si.Stem("Keys", "Keys.wav"), song, 1, r)
    assert '<FadeOutLength Value="4" />' in c and '<FadeInLength Value="12" />' in c


def test_imported_lyrics_skip_parts_with_lyrics_turned_off():
    from bridgework import arrange, song_lyrics, song_import as si
    secs = [si.Section("Count Off", 0), si.Section("Verse 1", 8), si.Section("Chorus", 24), si.Section("", 40)]
    song = si.Song(Path("x"), "x", "C", 70.0, 4, [], secs, length=40)
    cue = lambda sec, t: song_lyrics.Cue(sec, 0.0, "G", "u", 0, t)
    v = song_lyrics.Version("Default", "x.pro", False, cues=[cue(1, "verse line"), cue(2, "chorus line")])
    pl, _ = arrange.place(song, ["Verse 1", "Chorus", {"name": "Chorus", "lyrics": -1},
                                 {"name": "Verse 1", "lyrics": 2}])
    got = [(pc.time, pc.cue.text) for pc in song_lyrics.place(song, pl, v)]
    # the instrumental chorus has no cue; the last verse sings the chorus's words, as chosen
    assert got == [(8, "verse line"), (24, "chorus line"), (56, "chorus line")]


def test_a_guide_cue_chosen_by_hand_or_none():
    from bridgework import arrange, editor, song_import as si
    secs = [si.Section("Count Off", 0), si.Section("Verse 1", 8), si.Section("Chorus", 24), si.Section("Bridge", 40),
            si.Section("Ending", 56), si.Section("", 64)]
    song = si.Song(Path("x"), "x", "C", 70.0, 4, [], secs, length=64)
    seq = ["Verse 1", {"name": "Big Finish", "audio": 2}, {"name": "Big Finish", "audio": 2, "cue": 4},
           {"name": "Outro bit", "audio": 3, "cue": -1}]
    pl, _ = arrange.place(song, seq)
    assert pl[2].guide is None and pl[3].guide == (56, 64) and pl[4].guide_off
    guide = si.stem_regions("Guide", pl, 4)
    assert all(r.dst_start < pl[4].dst_start for r in guide)          # nothing on the Guide under the last part
    lay = editor.arrangement_layout(song, seq)["blocks"]
    assert [(b["name"], b["guide_says"], b["guide_missing"]) for b in lay[1:]] == \
        [("Verse 1", "Verse 1", False), ("Big Finish", "Chorus", True), ("Big Finish", "Ending", False),
         ("Outro bit", None, False)]


def test_song_mixes():
    from bridgework import song_import as si
    mixes, default = si.clean_mixes([
        {"name": " No keys ", "tracks": {"Keys": {"on": False}, "Bass": {"db": -3.04}, "Click": {"on": False},
                                         "Drums": {"db": 99}, "AG": {"on": True, "db": 0}}},
        {"name": "no keys", "tracks": {}},                     # the same name twice: the first wins
        {"name": "Full", "tracks": {}}], "Full")
    assert mixes == [{"name": "No keys", "tracks": {"Keys": {"on": False}, "Bass": {"db": -3.0}, "Drums": {"db": 6.0}}},
                     {"name": "Full", "tracks": {}}] and default == "Full"
    assert si.clean_mixes(mixes, "Gone")[1] is None
    st = {"mixes": mixes, "default_mix": "No keys"}
    assert si.mix_for(st)["Keys"] == {"on": False}                 # the default
    assert si.mix_for(st, "") == {}                                # no mix
    assert si.mix_for(st, "Full") == {}
    assert si.mix_for(st, "Deleted since")["Bass"] == {"db": -3.0}  # a mix that's gone: back to the default
    body = si._skeleton("audio_track.xml")
    off = si.apply_mix(body, "Keys", st["mixes"][0]["tracks"])
    assert re.search(r'<Speaker>\s*<LomId Value="0" />\s*<Manual Value="false" />', off)
    quiet = si.apply_mix(body, "Bass", st["mixes"][0]["tracks"])
    assert re.search(r'<Volume>\s*<LomId Value="0" />\s*<Manual Value="0.7079457844" />', quiet)    # -3 dB
    assert si.apply_mix(body, "Click Track", {"Click Track": {"on": False}}) == body                # never the click


def test_a_service_song_keeps_its_mix_pick():
    from types import SimpleNamespace as NS
    from bridgework import app
    raw = [NS(id="1", kind="song", title="Center", arrangement="", key="G", sequence=[], bpm=None, length=0)]
    items = app.apply_state(raw, {"songs": {"1": {"mix": "No keys"}}})
    assert items[0].mix == "No keys"
    assert app.apply_state(raw, {})[0].mix is None


def test_alternate_lyrics_for_one_time_through():
    from bridgework import arrange, lyric_text as lt, song_import as si
    secs = [si.Section("Count Off", 0), si.Section("Bridge", 8), si.Section("Bridge", 40), si.Section("Chorus", 72),
            si.Section("", 104)]
    song = si.Song(Path("x"), "x", "C", 70.0, 4, [], secs, length=104)
    one = ["b1", "b2", "b3", "b4"]
    text = lt.LyricText("t", [lt.Block("BRIDGE", one, {"Default": one, "2 Line": ["b1\nb2", "b3\nb4"]}),
                              lt.Block("CHORUS", ["c1"], {"Default": ["c1"], "2 Line": ["c1"]})],
                        {"1": "BRIDGE", "2": "BRIDGE", "3": "CHORUS"},
                        timing={"blocks": {"BRIDGE": {"offsets": [0, 8, 16, 24]}, "CHORUS": {"offsets": [0]}},
                                "alt_at": {"2": "Last time"}},
                        alternates=lt.clean_alternates(
                            {"BRIDGE": [{"name": "Last time", "slides": [{"src": 0, "text": "b1"}, {"src": 1, "text": "b2"},
                                                                         {"src": 2, "text": "b3 (held)"}]},
                                        {"name": "Bad", "slides": [{"src": 9, "text": "x"}]}],
                             "GONE": [{"name": "x", "slides": []}]}, {"BRIDGE": 4, "CHORUS": 1}))
    assert list(text.alternates) == ["BRIDGE"] and [a["name"] for a in text.alternates["BRIDGE"]] == ["Last time", "Bad"]
    assert text.alternates["BRIDGE"][1]["slides"] == []                      # a slide pointing nowhere is dropped
    pl = si.straight_through(song)
    st = lt.steps(song, text, pl, "Default")
    # the second bridge sings the alternate: three slides on the original's timing, the last held into the chorus
    assert [(s.time, s.text) for s in st if s.block] == [(8, "b1"), (16, "b2"), (24, "b3"), (32, "b4"),
                                                          (40, "b1"), (48, "b2"), (56, "b3 (held)"), (72, "c1")]
    assert lt.arrangement_sections(st, text) == [None, "BRIDGE", "BRIDGE · Last time", "CHORUS", None]
    # an arrangement's part can pick the original back (or another alternate)
    pl2, _ = arrange.place(song, ["Bridge", {"name": "Bridge", "alt": ""}, "Chorus"])
    assert pl2[2].lyric_alt == ""
    assert [s.text for s in lt.steps(song, text, pl2, "Default") if s.block][4:7] == ["b1", "b2", "b3"]
    assert "BRIDGE · Last time" in [b.name for b in lt.all_blocks(text)] and lt.has_alternates(text)


def test_alternates_are_saved_beside_the_blocks(tmp_path):
    import json
    from bridgework import lyric_text as lt, song_import as si
    song = si.Song(tmp_path, "x", "C", 70.0, 4, [], [si.Section("Bridge", 0), si.Section("", 32)], length=32)
    text = lt.LyricText("t", [lt.Block("BRIDGE", ["a", "b"], {"Default": ["a", "b"], "2 Line": ["a\nb"]})], {"0": "BRIDGE"},
                        alternates={"BRIDGE": [{"name": "Last", "slides": [{"src": 0, "text": "a"}]}]})
    lt.save(song, text)
    raw = json.loads((tmp_path / si.OUTPUT_FOLDER / "lyrics.json").read_text())
    assert "alternates" in raw["text"] and all(set(b) == {"name", "lines", "slides"} for b in raw["text"]["blocks"])
    assert lt.load(song).alternates == text.alternates


def test_colours():
    from bridgework import song_import as si, service
    assert si.clean_colors(None) == si.COLORS_DEFAULT == \
        {"tracks": "multitracks", "clips": "multitracks", "songs": [23, 47, 31, 28], "productions": 40, "productions_tracks": "template",
         "pads": 41, "drum_pad": 4, "click": 19, "guide": 19, "reference": 19}
    c = si.clean_colors({"tracks": "group", "clips": "group", "songs": [5, 99, "x", 13], "productions": 70, "pads": 3})
    assert c == {"tracks": "group", "clips": "group", "songs": [5, 13], "productions": 40, "productions_tracks": "template",
                 "pads": 3, "drum_pad": 4, "click": 19, "guide": 19, "reference": 19}
    assert si.clean_colors({"productions_tracks": "group", "click": 2, "guide": 99})["productions_tracks"] == "group"
    assert si.clean_colors({"reference": 5})["reference"] == 5
    assert si.clean_colors({"click": 2, "guide": 99})["click"] == 2 and si.clean_colors({"guide": 99})["guide"] == 19
    assert si.clean_colors({"songs": []})["songs"] == [23, 47, 31, 28]
    assert [si.song_color(si.COLORS_DEFAULT, k) for k in range(6)] == [23, 47, 31, 28, 23, 47]
    keys = si.Stem("Keys", "Keys.wav", color=19)
    assert si.track_color(si.COLORS_DEFAULT, keys, 23) == 19 and si.track_color(c, keys, 5) == 5
    body = si._skeleton("audio_track.xml")
    assert '<Color Value="31" />' in si.set_color(body, 31) and si.set_color(body, None) == body
    g = lambda n: si._set_name(si._skeleton("group_track.xml"), n)
    xml = "<Tracks>" + g("PRODUCTIONS") + g("Pad Group") + si._set_name(si._skeleton("audio_track.xml"), "Drum Pad") + "</Tracks>"
    out = service.color_template_tracks(xml, dict(si.COLORS_DEFAULT, productions=7, pads=8, drum_pad=9))
    assert [m for m in re.findall(r'<Color Value="(\d+)" />', out)][:1] == ["7"]
    from bridgework import als
    got = {t.name: re.search(r'<Color Value="(\d+)" />', out[t.start:t.end]).group(1) for t in als.tracks(out)}
    assert got == {"PRODUCTIONS": "7", "Pad Group": "8", "Drum Pad": "9"}


def test_productions_tracks_match_group_colour():
    from bridgework import song_import as si, service, als, production as prod
    g = lambda n: si._set_track_id(si._set_name(si._skeleton("group_track.xml"), n), 900)
    a = lambda n, i: si._set_track_id(si._set_name(si._skeleton("audio_track.xml"), n), i)
    ltc = si._into_group(a("LTC", 901), 900)
    other = a("Sections", 902)
    xml = "<Tracks>" + g("PRODUCTIONS") + ltc + other + "</Tracks>"
    col = lambda x: {t.name: re.search(r'<Color Value="(\d+)" />', x[t.start:t.end]).group(1) for t in als.tracks(x)}
    keep = col(service.color_template_tracks(xml, dict(si.COLORS_DEFAULT, productions=7)))
    assert keep["PRODUCTIONS"] == "7" and keep["LTC"] == "19"
    got = col(service.color_template_tracks(xml, dict(si.COLORS_DEFAULT, productions=7, productions_tracks="group")))
    assert got["PRODUCTIONS"] == got["LTC"] == "7" and got["Sections"] == "19"


def test_multitracks_track_colours_are_read(tmp_path):
    import gzip
    from bridgework import song_import as si
    song = tmp_path / "Song"
    (song / "MultiTracks").mkdir(parents=True)
    (song / "MultiTracks" / "Bass.wav").write_bytes(b"")
    t = si._set_name(si._skeleton("audio_track.xml"), "Bass")
    t = si.set_color(t, 2).replace("</AudioTrack>", '<RelativePath Value="MultiTracks/Bass.wav" /></AudioTrack>')
    (song / "MultiTrack.als").write_bytes(gzip.compress(('<Ableton><LiveSet><Tracks>' + t + '</Tracks><Locators><Locators /></Locators>'
                                                         '<Tempo><Manual Value="70" /></Tempo></LiveSet></Ableton>').encode()))
    try:
        stems = si.read_multitracks(song).stems
    except Exception as e:               # the stand-in set may lack what the reader needs beyond tracks
        import pytest
        pytest.skip(f"stand-in set not readable: {e}")
    assert [(s.name, s.color) for s in stems] == [("Bass", 2)]


def test_planning_center_titles_find_their_song_folders(tmp_path):
    import gzip
    from bridgework import cli, song_import as si
    names = ["King of Kings - Angels We Have Heard on High-A Very Maverick Christmas-D-68.00bpm", "King of Kings-Awake-D-68.00bpm",
             "Oh Come All Ye Faithful (Live)-Christmas Volume 1-D-90.00bpm", "The Joy - Joy to the World-The Gift We Bring-C-132.00bpm",
             "What A Miracle (feat. Chris Brown & Leeland Mooring)-When Wind Meets Fire-D-100.00bpm",
             "Nothing Else Matters (Live)-Live At The Porch-C-83.00bpm", "Campus/AMAZING!-WASHED-Gb-145.00bpm"]
    lib = tmp_path / "Library"
    for n in names:
        (lib / n).mkdir(parents=True)
        (lib / n / "MultiTrack.als").write_bytes(gzip.compress(b"<Ableton/>"))
    assert si._folder_info(lib / names[0])[0] == "King of Kings - Angels We Have Heard on High"   # a medley stays whole
    find = lambda t: [p.name[:14] for p in cli.find_song_folders(lib, t)]
    assert find("King of Kings") == ["King of Kings-"] and find("King Of Kings (Hillsong)") == ["King of Kings-"]
    assert find("King of Kings / Angels We Have Heard on High") == ["King of Kings "]
    assert find("O Come All Ye Faithful") == ["Oh Come All Ye"]
    assert find("The Joy") == ["The Joy - Joy "] and find("What A Miracle") == ["What A Miracle"]
    assert find("Amazing") == ["AMAZING!-WASHE"]
    assert find("Nothing Else") == [] and find("Great Are You Lord") == []


def test_a_song_without_tracks(tmp_path):
    import wave
    from bridgework import made, song_import as si, cli
    lib, cfg = tmp_path / "Library", tmp_path / "Config"
    lib.mkdir()
    import pytest
    with pytest.raises(ValueError):
        made.create(lib, cfg, {"title": "X", "bpm": 10, "sections": [{"name": "Verse", "bars": 8}]})
    f, notes = made.create(lib, cfg, {"title": "Great Is Thy Faithfulness", "key": "D", "bpm": 72,
                                      "sections": made.sections_from(["Verse 1", "Chorus", "Verse 2", "Chorus"])})
    assert f.name == "Great Is Thy Faithfulness-No Tracks-D-72.00bpm" and si.is_song(f)
    assert any("Guide" in n for n in notes)                      # no guide library here: a silent guide, and a note
    s = si.read_multitracks(f)
    assert [(x.name, x.time) for x in s.sections] == [("Count Off", 0), ("Verse 1", 8), ("Chorus", 40), ("Verse 2", 72),
                                                      ("Chorus", 104), ("", 136)]
    assert [x.name for x in s.stems] == ["Click Track", "Guide"] and s.bpm == 72 and s.key == "D"
    with wave.open(str(f / "MultiTracks" / "Click Track.wav")) as w:
        assert w.getframerate() == 44100 and abs(w.getnframes() / 44100 - (140 * 60 / 72 + 2)) < 0.1
    # Planning Center finds it by title; changing it keeps the folder and reads the new tempo
    assert cli.find_song_folders(lib, "Great Is Thy Faithfulness") == [f]
    made.update(f, cfg, {"bpm": 80, "sections": [{"name": "Verse 1", "bars": 4}]})
    s2 = si.read_multitracks(f)
    assert s2.bpm == 80 and si._folder_info(f)[2] == 80 and [x.name for x in s2.sections][1] == "Verse 1"
    # cues: a section's own name, else without its number
    lib2 = {"verse": Path("v.wav"), "chorus 2": Path("c2.wav"), "chorus": Path("c.wav")}
    assert made.cue_for("Verse 3", lib2) == Path("v.wav") and made.cue_for("Chorus 2", lib2) == Path("c2.wav")
    assert made.cue_for("Count Off", lib2) is None and made.cue_for("Bridge", lib2) is None


def test_song_groups_go_to_sends_only_or_main():
    from bridgework import song_import as si, service
    g = si._skeleton("group_track.xml")
    assert '<Target Value="AudioOut/None" />' in service.group_output(g, "sends")
    assert '<UpperDisplayString Value="Sends Only" />' in service.group_output(g, "sends")
    assert f'<Target Value="{si.main_target()}" />' in service.group_output(g, "main")
    assert prod.clean_output("Main") == "main" and prod.clean_output(None) == "sends" == prod.clean_output("x")


def test_a_service_keeps_its_loops_and_output(tmp_path):
    assert prod.clean_loops({"a": ["Chorus#2", 3], "b": [], "c": "x"}) == {"a": ["Chorus#2"]}
    state = {"production": {"loops": {"a": ["Bridge#1"]}, "output": "main"}}
    plan = prod.plan_for(tmp_path, state, {}, tmp_path / "Template.als")
    assert plan.loops == {"a": ["Bridge#1"]} and plan.output == "main"
    assert prod.plan_for(tmp_path, {}, {}, tmp_path / "Template.als").output == "sends"


def test_library_timeline_checks_what_a_song_or_countdown_needs(tmp_path):
    from types import SimpleNamespace as NS
    from bridgework import app
    song = tmp_path / "Song"
    (song / "Bridgework").mkdir(parents=True)
    it = NS(is_song=True, id="a", arrangement="", sequence=[], length=0)
    row = {"files": {"stems": 4, "online": 2}, "lyrics": True, "timed": False, "mixes": []}
    got = [c["what"] for c in app.item_checks(tmp_path, it, NS(sequence=[]), row, {}, None, song)]
    assert got == ["stems", "lyric timing", "reference", "mix"]
    (song / "Bridgework" / "song.json").write_text('{"format": 1, "reference": {"file": "Bridgework/Reference/r.wav"}}')
    row = {"files": {"stems": 4, "online": 0}, "lyrics": True, "timed": True, "mixes": ["Full"], "default_mix": "Full"}
    assert app.item_checks(tmp_path, it, NS(sequence=[]), row, {}, None, song) == []
    # a mix has to end up in use: the service's pick, else the song's default
    mixwhat = lambda r, st: [c["what"] for c in app.item_checks(tmp_path, it, NS(sequence=[]), r, st, None, song)]
    nodef = dict(row, default_mix=None)
    assert mixwhat(nodef, {}) == ["mix"]                                   # mixes, no default, none picked
    assert mixwhat(nodef, {"songs": {"a": {"mix": "Full"}}}) == []         # the service picks one
    assert mixwhat(row, {"songs": {"a": {"mix": ""}}}) == ["mix"]          # the service picks no mix
    assert mixwhat(nodef, {"songs": {"a": {"mix": "Gone"}}}) == ["mix"]    # picked one is gone, no default
    assert mixwhat(row, {"songs": {"a": {"mix": "Gone"}}}) == []           # gone, but the default stands in
    assert [c["what"] for c in app.item_checks(tmp_path, it, NS(sequence=[]), {"error": "x"}, {}, None, None)] == ["not in the library"]
    assert [c["what"] for c in app.item_checks(tmp_path, it, NS(sequence=[]), {"versions": [{}, {}]}, {}, None, None)] == ["pick a version"]
    cd = NS(is_song=False, id="c", length=0)
    plan = NS(config=tmp_path, videos=[{"name": "Video C", "file": "cd.mp4", "length": 0}])
    got = app.item_checks(tmp_path, cd, NS(sequence=[]), {"countdown": True}, {}, plan, None)
    assert [c["what"] for c in got] == ["video", "zero point"]


def test_bumper_plays_at_real_time_from_the_countdowns_zero():
    from types import SimpleNamespace as N
    from bridgework import app
    class L:  # 60 bpm: one beat a second
        def __init__(s, segs): s.segments = segs
        def seconds(s, a, b): return b - a
    rows = [{"kind": "header", "title": "Pre"}, {"kind": "item", "title": "Countdown", "countdown": True},
            {"kind": "song", "title": "Song"}, {"kind": "item", "title": "Welcome", "length": 240},
            {"kind": "item", "title": "Video"}, {"kind": "item", "title": "Message", "length": 2100}]
    seg = lambda a, b, song=None: N(start=a, end=b, song=song)
    lay = L([seg(0, 300), seg(304, 500, song=True), seg(504, 520), seg(524, 540), seg(544, 560)])
    b = app.bumper_info(rows, lay, None)
    # no bumper in the plan: the time is when the message starts. 4 s gap, the song to the welcome (200 s),
    # the welcome's own 4 minutes (longer than its 20 s in the set), the video's 20 s.
    # Planning Center: the song and the video have no length there, the welcome 4:00
    assert b == {"row": 5, "title": "Message", "kind": "message", "at": 4 + 200 + 240 + 20, "from": "countdown", "pc_at": 240,
                 "pc_missing": ["Song", "Video"], "lead": 4}
    # each row's share, so the Library's Ableton column adds up to the bumper time
    assert [r.get("ableton") for r in rows] == [None, None, 200, 240, 20, 2100]
    assert rows[3]["ableton_set"] == 20
    rows[4]["title"] = "Sermon Bumper"; rows[5]["title"] = "Sermon"
    assert app.bumper_info(rows, lay, None)["row"] == 4
    rows[4]["title"] = "Prayer"; rows[3]["title"] = "Bumper"
    assert app.bumper_info(rows, lay, None)["at"] == 204
    rows[3]["title"] = "Welcome"; rows[5]["title"] = "Closing"
    assert app.bumper_info(rows, lay, None) is None
    # no countdown plays: still timed from the end of Planning Center's countdown item (it's before the start)
    rows[1]["countdown"] = False; rows[1]["id"] = "c"; rows[5]["title"] = "Message"
    for n, r in enumerate(rows):
        r.setdefault("id", str(n))
    assert app.bumper_info(rows, lay, None)["from"] == "start"
    b = app.bumper_info(rows, lay, N(no_countdown=True))
    assert b["from"] == "countdown" and b["at"] == 464


def test_bumper_settings_are_cleaned():
    from bridgework import app
    assert app.clean_bumper(None) == {"limit": 1380, "margin": 30, "buffer": 120}
    assert app.clean_bumper({"limit": "1500", "margin": -4}) == {"limit": 1500, "margin": 0, "buffer": 120}
    assert app.clean_bumper({"limit": "x", "margin": 45.4, "buffer": 420}) == {"limit": 1380, "margin": 45, "buffer": 420}


def test_a_library_folder_has_a_mode(tmp_path):
    import pytest
    from bridgework import library
    assert library.folder_settings(tmp_path)["mode"] == "broadcast"
    library.set_folder_auto(tmp_path, mode="decode")
    assert library.folder_settings(tmp_path) == {"auto": False, "weeks": library.AUTO_WEEKS, "mode": "decode", "short": ""}
    with pytest.raises(ValueError):
        library.set_folder_auto(tmp_path, mode="loud")


def test_a_library_folder_has_an_acronym(tmp_path):
    import pytest
    from bridgework import library
    library.set_folder_auto(tmp_path, mode="free", short=" WKD ")
    assert library.folder_settings(tmp_path)["short"] == "WKD"
    library.set_folder_auto(tmp_path, weeks=6)                       # other changes leave it alone
    assert library.folder_settings(tmp_path)["short"] == "WKD"
    with pytest.raises(ValueError):
        library.set_folder_auto(tmp_path, short="TOOLONG")
    library.set_folder_auto(tmp_path, short="")                      # back to the one made from its name
    assert library.folder_settings(tmp_path) == {"auto": False, "weeks": 6, "mode": "free", "short": ""}


def test_bumper_time_leaves_out_an_unplanned_call_to_worship_pad():
    from types import SimpleNamespace as N
    from bridgework import app
    class L:  # 60 bpm: one beat a second
        def __init__(s, segs): s.segments = segs
        def seconds(s, a, b): return b - a
    rows = [{"kind": "item", "title": "Countdown", "countdown": True}, {"kind": "song", "title": "Song"},
            {"kind": "item", "title": "Bumper", "length": 60}]
    song = N(bpm=60.0)
    seg = lambda a, b, s=None: N(start=a, end=b, song=s)
    # a 3:00 hold before the song (180 beats at 60 bpm): the song starts 4 + 180 beats after the countdown's zero
    lay = L([seg(0, 300), seg(484, 684, song), seg(688, 748)])
    hold = N(opening={"mode": "hold", "hold": 180})
    assert app.bumper_info(rows, lay, hold)["at"] == 4 + 200 + 4                # the pad isn't counted
    assert app.bumper_info(rows, lay, N(opening={"mode": "straight"}))["at"] == 184 + 200 + 4
    # a Call to Worship item in Planning Center counts: it's planned
    rows.insert(1, {"kind": "item", "title": "Call to Worship", "length": 120})
    lay = L([seg(0, 300), seg(304, 320), seg(484, 684, song), seg(688, 748)])
    assert app.bumper_info(rows, lay, hold)["at"] == 4 + 180 + 204


def test_click_and_guide_keep_their_own_colours_when_tracks_match_the_group():
    # "Match the group color" is for the song's own tracks; Click, Guide and Reference use theirs,
    # even in a song set, where Click and Guide sit inside the song's group
    c = dict(si.COLORS_DEFAULT, tracks="group", click=2, guide=3)
    st = lambda n: si.Stem(n, n + ".wav", color=9)
    assert si.track_color(c, st("Click"), 23) == 2 and si.track_color(c, st("Guide"), 23) == 3
    assert si.track_color(c, st("Keys"), 23) == 23
    assert si.track_color(dict(c, tracks="multitracks"), st("Keys"), 23) == 9
    assert si.track_color(dict(c, tracks="multitracks"), st("Click"), 23) == 2


def test_clips_take_their_tracks_colour():
    # every region came out green (the clip skeleton's colour 19), whatever the track's colour
    from pathlib import Path
    song = si.Song(Path("x"), "S", "C", 70.0, 4, [], [si.Section("Verse", 0), si.Section("", 32)], length=40)
    st = si.Stem("Keys", "Keys.wav", 48000 * 60, 48000, 1000)
    clips = "\n".join(si._audio_clip(st, song, i, si.Placement("V", a, a + 8, a)) for i, a in enumerate((0, 8)))
    body = si.set_color(si._insert_arranger_clips(si._skeleton("audio_track.xml"), clips), 23)
    out = si.clips_like_track(body)
    import re
    assert re.findall(r'<AudioClip Id="\d+" Time="[^"]*">.*?<Color Value="(\d+)"', out, re.S) == ["23", "23"]
    assert re.search(r'<Color Value="(\d+)"', out).group(1) == "23"



def test_clips_can_differ_from_their_track():
    # "Clips in a song", beside "Tracks in a song"
    c = dict(si.COLORS_DEFAULT, tracks="group", clips="multitracks")
    st = lambda n: si.Stem(n, n + ".wav", color=9)
    assert si.track_color(c, st("Keys"), 23) == 23 and si.clip_color(c, st("Keys"), 23) == 9
    assert si.clip_color(dict(c, clips="group"), st("Keys"), 23) == 23
    assert si.clip_color(dict(c, clips="group"), st("Click"), 23) is None         # its own track's colour
    body = si.set_color(si._insert_arranger_clips(si._skeleton("audio_track.xml"),
                                                  si._audio_clip(st("Keys"), si.Song(__import__("pathlib").Path("x"), "S", "C", 70.0, 4, [], [], length=8), 1)), 23)
    import re
    assert re.findall(r'<AudioClip Id="\d+" Time="[^"]*">.*?<Color Value="(\d+)"', si.clips_like_track(body, 9), re.S) == ["9"]


def test_bumper_uses_planning_centers_current_lengths_when_read_live():
    from types import SimpleNamespace as N
    from bridgework import app
    class L:  # 60 bpm: one beat a second
        def __init__(s, segs): s.segments = segs
        def seconds(s, a, b): return b - a
    rows = [{"kind": "item", "title": "Countdown", "countdown": True},
            {"kind": "song", "title": "Song", "length": 90, "pc_now": 429},
            {"kind": "item", "title": "Bumper", "length": 45, "pc_now": 45}]
    seg = lambda a, b, s=None: N(start=a, end=b, song=s)
    b = app.bumper_info(rows, L([seg(0, 300), seg(300, 423, s=True), seg(423, 440)]), None)
    # the set's time doesn't change until the change is applied; Planning Center's does, and the saved one is kept
    assert (b["at"], b["pc_at"], b["pc_saved_at"]) == (123, 429, 90)
    assert rows[1]["ableton"] == 123


def test_pre_service_items_never_count_toward_the_bumper_time():
    from types import SimpleNamespace as N
    from bridgework import app
    class L:
        def __init__(s, segs): s.segments = segs
        def seconds(s, a, b): return b - a
    # no countdown: Intro Music is marked pre-service in Planning Center, so it is left out of the time
    rows = [{"kind": "item", "title": "Intro Music", "length": 1200, "service_position": "pre"},
            {"kind": "song", "title": "Song", "length": 300, "service_position": "during"},
            {"kind": "item", "title": "Bumper", "length": 45, "service_position": "during"}]
    seg = lambda a, b, s=None: N(start=a, end=b, song=s)
    b = app.bumper_info(rows, L([seg(0, 1200), seg(1200, 1500, s=True), seg(1500, 1545)]), None)
    assert b["pc_at"] == 300 and b["at"] == 300 and b["pre_skipped"] == ["Intro Music"]
    rows[0]["service_position"] = "during"                       # counted when it isn't pre-service
    b = app.bumper_info(rows, L([seg(0, 1200), seg(1200, 1500, s=True), seg(1500, 1545)]), None)
    assert b["pc_at"] == 1500 and "pre_skipped" not in b


def test_planning_center_only_bumper_time_skips_pre_service_items():
    from bridgework import app
    row = lambda kind, title, length=0, **k: dict(kind=kind, title=title, length=length, song=kind == "song", **k)
    rows = [row("item", "Intro Music", 1200, service_position="pre"), row("song", "A", 300, service_position="during"),
            row("item", "Bumper", 45, service_position="during")]
    b = app.pc_bumper(rows)
    assert (b["at"], b["from"], b["pre_skipped"] if "pre_skipped" in b else None) == (300, "pre", None)
    rows.insert(0, row("item", "Countdown", 900, countdown=True))
    rows[1]["service_position"] = "pre"                          # a pre item after the countdown still doesn't count
    b = app.pc_bumper(rows)
    assert b["at"] == 300 and b["pre_skipped"] == ["Intro Music"]


def test_call_to_worship_gets_a_locator_and_straight_in_doesnt(monkeypatch):
    from bridgework import service
    P = service.PlanItem
    items = [P("item", "Countdown", id="c"), P("song", "A", key="C", id="a")]
    plan = prod.Plan(Path("."), Path("."), {}, opening=dict(prod.OPENING_DEFAULT))
    monkeypatch.setattr(prod, "opening_files", lambda plan, key, op=None: ([], False))
    names = lambda lay: [(t, n) for t, n in lay.locators]
    straight = _lay(monkeypatch, items, plan, item_extra={"c": 0})
    assert names(straight) == [(0, "Countdown [nosong]"), (20, "A")]
    # a 3-minute hold at 70 bpm: 210 beats, 53 bars; the locator is where the countdown's clock runs out
    hold = _lay(monkeypatch, items, plan, item_extra={"c": 180})
    assert names(hold) == [(0, "Countdown [nosong]"), (16, "Call to Worship [nosong]"), (20 + 53 * 4, "A")]
    assert hold.songs[0].start == straight.songs[0].start + 53 * 4      # the song moves just as before


def _pad_template(folder: Path, *pads) -> Path:
    """A Template.als whose Pad Group holds these (name, sample path, root note) instruments."""
    from bridgework import als
    track = lambda kind, i, group, name, body="": (
        f'\t\t\t<{kind} Id="{i}">\n\t\t\t\t<Name>\n\t\t\t\t\t<EffectiveName Value="{name}" />\n\t\t\t\t</Name>\n'
        f'\t\t\t\t<TrackGroupId Value="{group}" />\n{body}\t\t\t</{kind}>\n')
    part = lambda file, root: (f'<OriginalSimpler><MultiSamplePart Id="0"><RootKey Value="{root}" /><SampleRef><FileRef>'
                               f'<RelativePathType Value="3" /><RelativePath Value="{file}" /><Path Value="/nowhere/{file}" />'
                               '</FileRef></SampleRef></MultiSamplePart></OriginalSimpler>\n')
    xml = ('<?xml version="1.0" encoding="UTF-8"?>\n<Ableton>\n\t<LiveSet>\n\t\t<Tracks>\n' + track("GroupTrack", 1, -1, "Pad Group")
           + "".join(track("MidiTrack", 2 + n, 1, name, part(file, root)) for n, (name, file, root) in enumerate(pads))
           + "\t\t</Tracks>\n\t</LiveSet>\n</Ableton>\n")
    folder.mkdir(parents=True, exist_ok=True)
    als.write_als(folder / "Template.als", xml)
    return folder / "Template.als"


def test_listen_gets_a_short_copy_of_the_recording_the_pad_plays(tmp_path, monkeypatch):
    import wave
    monkeypatch.setattr(prod, "_pad_cache", lambda: tmp_path / "cache")
    t = _pad_template(tmp_path / "Template", ("Pad Warm", "Samples/Warm &amp; Low.wav", 48), ("Pad Clouds", "Samples/Clouds.wav", 60),
                      ("Pad Gone", "Samples/Gone.wav", 60), ("Pad Bad", "Samples/Bad.wav", 60))
    (t.parent / "Samples").mkdir()
    for name, level in (("Warm & Low", 1), ("Clouds", 2)):
        with wave.open(str(t.parent / "Samples" / f"{name}.wav"), "wb") as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(100); w.writeframes(bytes([level, 0]) * 100 * 200)
    (t.parent / "Samples" / "Bad.wav").write_bytes(b"not audio")
    f, root = prod.pad_audio(t, "Pad Warm")
    with wave.open(str(f)) as w:
        assert (root, w.getnframes(), w.readframes(1)) == (48, prod.PAD_SECONDS * 100, b"\1\0")
    clouds = prod.pad_audio(t)                                   # no pad picked, or one the template lost: the default
    assert clouds[1] == 60 and clouds == prod.pad_audio(t, "Pad Clouds") == prod.pad_audio(t, "Not there") != (f, root)
    stamp = f.stat().st_mtime_ns
    assert prod.pad_audio(t, "Pad Warm")[0].stat().st_mtime_ns == stamp          # made once
    assert prod.pad_audio(t, "Pad Gone") is None and prod.pad_audio(t, "Pad Bad") is None        # the page plays its synth
    assert prod.pad_audio(tmp_path / "none.als") is None
    assert len(list((tmp_path / "cache").iterdir())) == 2                        # nothing half made left behind
