import json
from pathlib import Path

from bridgework import app, service
from bridgework import song_import as si


def _song(lib: Path, folder: str, arrangements: list) -> Path:
    f = lib / folder
    (f / si.OUTPUT_FOLDER).mkdir(parents=True)
    (f / "MultiTrack.als").write_bytes(b"")
    (f / si.OUTPUT_FOLDER / si.SETTINGS).write_text(json.dumps({"arrangements": arrangements}), encoding="utf-8")
    return f


class _Raw:
    def __init__(self, id, title, arrangement="Default", sequence=("Verse 1", "Chorus")):
        self.id, self.title, self.arrangement, self.sequence = id, title, arrangement, list(sequence)
        self.kind, self.key = "song", "G"
        self.is_song = True


def test_a_saved_arrangement_picked_in_the_service_plays_its_current_order(tmp_path: Path):
    lib = tmp_path / "Library"
    _song(lib, "Center (Live)-Church Moments-G-66.00bpm",
          [{"name": "Short", "sequence": ["Intro", "Chorus", "Tag"]}])
    raw = [_Raw("1", "Center")]
    # picked when Short was still Intro, Chorus; the song's own copy wins
    state = {"songs": {"1": {"arrangement": {"name": "Short", "sequence": ["Intro", "Chorus"], "library": True}}}}
    items = app.apply_state(raw, state)
    app.use_library_arrangements(lib, raw, items, state)
    assert items[0].arrangement == "Short"
    assert items[0].sequence == ["Intro", "Chorus", "Tag"]


def test_planning_center_arrangements_are_left_alone(tmp_path: Path):
    lib = tmp_path / "Library"
    _song(lib, "Center (Live)-Church Moments-G-66.00bpm", [{"name": "Default", "sequence": ["Tag"]}])
    raw = [_Raw("1", "Center")]
    items = app.apply_state(raw, {})
    app.use_library_arrangements(lib, raw, items, {})
    assert items[0].sequence == ["Verse 1", "Chorus"]


def test_the_whole_song_is_called_complete_multitracks(tmp_path: Path):
    f = _song(tmp_path / "Library", "Center (Live)-Church Moments-G-66.00bpm", [])
    arrs = app.arrangements(f, "Center")
    assert arrs[0]["default"] and arrs[0]["label"] == "Center [Complete Multitracks]"
    assert arrs[0]["name"] == f.name          # the .pro and builds still use the folder name


def test_organ_goes_to_strings_and_organ_and_old_saved_routes_still_work(tmp_path: Path):
    f = _song(tmp_path / "Library", "Center (Live)-Church Moments-G-66.00bpm", [])
    s = json.loads((f / si.OUTPUT_FOLDER / si.SETTINGS).read_text())
    s["routes"] = {"Violins": "Strings"}                 # saved before the aux was renamed
    (f / si.OUTPUT_FOLDER / si.SETTINGS).write_text(json.dumps(s))
    song = si.Song(f, "Center", "G", 66.0, 4, [si.Stem("Organ", "Organ.wav"), si.Stem("Violins", "Violins.wav"),
                                                si.Stem("Keys", "Keys.wav")], [])
    si.route(song)
    assert [x.aux for x in song.stems] == ["Strings / Organ", "Strings / Organ", "Pad Keys"]
    assert si.canon_aux("Strings") == "Strings / Organ" and si.canon_aux("Nope") is None


def test_arrangement_labels():
    assert app.arrangement_label("Center", "Short") == "Center [Short]"
    for old in ("", "Straight through", "Complete Multitracks", "Center Complete Multitracks"):
        assert app.arrangement_label("Center", old) == "Center [Complete Multitracks]"


def test_song_sets_are_named_song_and_arrangement_and_older_vn_builds_still_count(tmp_path: Path):
    from bridgework import cli
    f = _song(tmp_path / "Library", "Center (Live)-Church Moments-G-66.00bpm", [])
    tb = f / si.OUTPUT_FOLDER
    for n in ("Center v2.als", "Center v3.als", "Center - Short v1.als"):
        (tb / n).write_bytes(b"x")
    assert cli.song_set_name("Center") == "Center [Complete Multitracks]"
    assert cli.song_set_name("Center", "Short") == "Center [Short]"
    assert cli.find_song_build(f, "Center").name == "Center v3.als"              # before the change
    assert cli.find_song_build(f, "Center", "Short").name == "Center - Short v1.als"
    (tb / "Center [Complete Multitracks].als").write_bytes(b"x")
    (tb / "Center [Short].als").write_bytes(b"x")
    assert cli.find_song_build(f, "Center").name == "Center [Complete Multitracks].als"
    assert cli.find_song_build(f, "Center", "Short").name == "Center [Short].als"
    assert cli.find_song_build(f, "Center", "Long") is None


def test_a_service_folder_becomes_a_live_project_with_ablesets_settings(tmp_path: Path):
    from bridgework import layout
    t = tmp_path / "Config" / "Template"
    (t / "Ableton Project Info").mkdir(parents=True)
    (t / "Ableton Project Info" / "Project8_1.cfg").write_bytes(b"cfg")
    for rel, text in [("Settings/settings.json", '{"countIn": true}'), ("Settings/midi-mappings.json", "[1]"),
                      ("Custom Styles/styles.css", "a{}"), ("Project File Cache/x.json", "{}"), ("Setlists/s.json", "{}")]:
        (t / "AbleSet" / rel).parent.mkdir(parents=True, exist_ok=True)
        (t / "AbleSet" / rel).write_text(text)
    svc = tmp_path / "Services" / "Sunday" / "2026-11-29 Sunday - Hope"
    svc.mkdir(parents=True)
    added = layout.make_live_project(svc, tmp_path)
    assert (svc / "Ableton Project Info" / "Project8_1.cfg").read_bytes() == b"cfg"
    assert (svc / "AbleSet" / "Settings" / "midi-mappings.json").read_text() == "[1]"
    assert (svc / "AbleSet" / "Custom Styles" / "styles.css").exists()
    assert not (svc / "AbleSet" / "Project File Cache").exists() and not (svc / "AbleSet" / "Setlists").exists()
    # settings changed in this project are kept on the next build
    (svc / "AbleSet" / "Settings" / "settings.json").write_text('{"countIn": false}')
    assert layout.make_live_project(svc, tmp_path) == []
    assert (svc / "AbleSet" / "Settings" / "settings.json").read_text() == '{"countIn": false}'
    assert "AbleSet/Settings/settings.json" in added


def test_asking_to_edit_hand_over_and_decline(tmp_path: Path, monkeypatch):
    from bridgework import shared as _sh
    monkeypatch.setattr(_sh, "same_mac", lambda lock: False)   # as if on two Macs
    from bridgework import shared
    a, b = shared.Locks(tmp_path), shared.Locks(tmp_path)          # two Macs, one folder
    assert a.acquire("A")["ok"] and not b.acquire("B")["ok"]
    assert a.pending_request("A") is None and b.asker_state("B") == {"asked": False, "declined": False,
                                                                     "can_force": False, "quiet": False}
    b.request("B")
    assert a.pending_request("A")["session"] == "B" and b.asker_state("B")["asked"]
    # "Keep editing": the request stays answered, even after A's next heartbeat
    assert a.decline("A", "B")["ok"]
    a.refresh("A")
    assert a.pending_request("A") is None and b.asker_state("B")["declined"]
    # asking again, then "Hand over": only A writes the lock, and B gets the files' revisions to wait for
    b.request("B")
    assert a.pending_request("A")["session"] == "B"
    got = a.hand_over("A", "B", {"lyrics": "abc"})
    assert got["ok"] and got["lock"]["session"] == "B" and got["lock"]["revs"] == {"lyrics": "abc"}
    assert a.other("A")["session"] == "B" and b.other("B") is None
    assert b.acquire("B")["ok"] and not (tmp_path / shared.REQUEST_FILE).exists()   # request cleared once B has it


def test_take_over_anyway_only_when_nobody_answers_or_the_mac_went_quiet(tmp_path: Path, monkeypatch):
    from bridgework import shared
    a, b = shared.Locks(tmp_path), shared.Locks(tmp_path)
    a.acquire("A")
    b.request("B")
    assert not b.asker_state("B")["can_force"]
    req = json.loads((tmp_path / shared.REQUEST_FILE).read_text())
    req["at"] -= shared.ANSWER_WAIT + 1                                 # asked over two minutes ago
    (tmp_path / shared.REQUEST_FILE).write_text(json.dumps(req))
    assert b.asker_state("B")["can_force"]
    b.cancel_request("B")
    lock = json.loads((tmp_path / shared.LOCK_FILE).read_text())
    lock["beat"] -= shared.QUIET + 1                                    # A's Mac went to sleep
    (tmp_path / shared.LOCK_FILE).write_text(json.dumps(lock))
    assert b.asker_state("B") == {"asked": False, "declined": False, "can_force": True, "quiet": True}


def test_files_carry_a_format_and_newer_ones_are_never_written_over(tmp_path: Path):
    import pytest
    from bridgework import shared
    f = tmp_path / "service.json"
    shared.write_json(f, {"songs": {}})
    assert f.read_text().lstrip("{ \n").startswith('"format"') and shared.file_format(f) == shared.FORMAT
    assert not shared.newer(f)
    f.write_text(json.dumps({"format": shared.FORMAT + 1, "songs": {}, "something_new": 1}))
    assert shared.newer(f)
    with pytest.raises(shared.NewerFormat) as e:
        shared.write_json(f, {"songs": {}})
    assert "newer version of Bridgework" in str(e.value)
    assert json.loads(f.read_text())["something_new"] == 1                  # untouched
    # files from before formats existed count as 0 and are upgraded on read
    old = tmp_path / "old.json"
    old.write_text('{"x": 1}')
    assert shared.file_format(old) == 0
    shared.UPGRADES[0] = lambda path, d: dict(d, upgraded=True)
    try:
        assert shared.upgrade(old, {"x": 1}) == {"x": 1, "upgraded": True}
    finally:
        del shared.UPGRADES[0]


def test_song_settings_saved_by_a_newer_app_are_read_but_not_written(tmp_path: Path):
    import pytest
    from bridgework import shared
    f = _song(tmp_path / "Library", "Center (Live)-Church Moments-G-66.00bpm", [{"name": "Short", "sequence": ["Intro"]}])
    s = f / si.OUTPUT_FOLDER / si.SETTINGS
    s.write_text(json.dumps({"format": shared.FORMAT + 1, "arrangements": [{"name": "Short", "sequence": ["Intro"]}]}))
    assert si.load_settings(f)["arrangements"][0]["name"] == "Short"
    with pytest.raises(shared.NewerFormat):
        si.save_settings(f, {"arrangements": []})


def _set(path: Path, stems, locators=(("Intro", 0), ("Verse 1", 16), ("Chorus", 48), ("", 80))):
    import gzip
    tracks = "".join(f'<AudioTrack Id="{i}"><Name><EffectiveName Value="{n}" /></Name>'
                     f'<FileRef><RelativePath Value="{rel}" /></FileRef></AudioTrack>'
                     for i, (n, rel) in enumerate(stems))
    locs = "".join(f'<Locator><Time Value="{t}" />\n<Name Value="{n}" /></Locator>' for n, t in locators)
    xml = (f'<Ableton><LiveSet><Tracks>{tracks}</Tracks><MasterTrack><Tempo><Manual Value="72" /></Tempo>'
           f'</MasterTrack><Locators><Locators>{locs}</Locators>\n</Locators></LiveSet></Ableton>')
    path.write_bytes(gzip.compress(xml.encode()))


def test_a_song_whose_download_set_is_gone_is_read_from_our_own_set(tmp_path: Path):
    f = tmp_path / "Holy Forever (Live)-Holy Forever-C-72.00bpm"
    (f / "MultiTracks").mkdir(parents=True)
    for n in ("Click Track.wav", "Bass.wav"):
        (f / "MultiTracks" / n).write_bytes(b"")
    assert not si.is_song(f)                                   # stems but no set
    _set(f / "Multitrack with Lyrics MIDI (Students).als", [("Bass", "MultiTracks/Bass.wav")])
    _set(f / "Multitrack with Lyrics MIDI.als", [("Click", "MultiTracks/Click Track.wav"), ("Bass", "MultiTracks/Bass.wav"),
                                                 ("Bass copy", "MultiTracks/Bass.wav"),
                                                 ("Consolidated", "Samples/Processed/Consolidate/x.aif")])
    assert si.main_set(f) == "Multitrack with Lyrics MIDI.als"   # the plain one, not the Students edit
    song = si.read_multitracks(f)
    assert [s.file for s in song.stems] == ["Click Track.wav", "Bass.wav"]   # downloaded stems, each once
    assert [s.name for s in song.sections] == ["Intro", "Verse 1", "Chorus", ""]
    assert any("read from 'Multitrack with Lyrics MIDI.als'" in n for n in song.notes)
    # the Students edit is just another arrangement candidate
    (f / "MultiTrack.als").write_bytes(b"")
    assert si.main_set(f) == "MultiTrack.als"


def test_a_song_with_several_versions_is_picked_per_service(tmp_path: Path):
    lib = tmp_path / "Library"
    old = _song(lib, "Center (Live)-Church Moments-Ab-66.00bpm", [])
    new = _song(lib / "Victorville Campus", "Center-Gateway Worship-G-70.00bpm", [])
    it = _Raw("7", "Center")
    f, hits = app.resolve_song(lib, it, {})
    assert f is None and len(hits) == 2                          # nothing picked: the service waits
    fid = "Victorville Campus/Center-Gateway Worship-G-70.00bpm"
    f, _ = app.resolve_song(lib, it, {"songs": {"7": {"folder": fid}}})
    assert f.resolve() == new.resolve()
    items = app.apply_state([it], {"songs": {"7": {"folder": fid}}})
    app.resolve_items(lib, [it], items, {"songs": {"7": {"folder": fid}}})
    assert items[0].folder.resolve() == new.resolve()
    # where each picked version was last used, from the saved services
    svc = tmp_path / "Services" / "Victorville" / "2026-11-21 Victorville - Hope"
    svc.mkdir(parents=True)
    (svc / "service.json").write_text(json.dumps({"plan": {"id": "1", "date": "2026-11-21", "service_type": "Victorville"},
                                                  "songs": {"7": {"folder": fid}}}))
    used = app.version_hints(tmp_path)
    assert used == {fid: "Victorville · Nov 21"}
    c = app.version_choice(lib, new, used)
    assert c["folder"] == fid and c["used"] == "Victorville · Nov 21" and "Gateway Worship" in c["label"]
    assert app.resolve_song(lib, it, {"songs": {"7": {"folder": "gone/elsewhere"}}})[0] is None
    # a pick saved before the song moved into a Library folder still finds it, by its folder name
    f, _ = app.resolve_song(lib, it, {"songs": {"7": {"folder": "Center-Gateway Worship-G-70.00bpm"}}})
    assert f.resolve() == new.resolve()
    f, _ = app.resolve_song(lib, it, {"attached": {"7": "Center-Gateway Worship-G-70.00bpm"}})
    assert f.resolve() == new.resolve()


def test_a_song_folder_from_before_the_rename_moves_once(tmp_path: Path):
    from bridgework import shared
    f = tmp_path / "Center (Live)-Church Moments-Ab-66.00bpm"
    (f / si.OLD_OUTPUT_FOLDER).mkdir(parents=True)
    (f / si.OLD_OUTPUT_FOLDER / "lyrics.json").write_text("{}")
    # not while someone has it open on a Mac still running the old version
    shared.Locks(f / si.OLD_OUTPUT_FOLDER).acquire("someone")
    assert not si.move_old_output(f)
    (f / si.OLD_OUTPUT_FOLDER / shared.LOCK_FILE).unlink()
    assert si.move_old_output(f)
    assert (f / si.OUTPUT_FOLDER / "lyrics.json").exists() and not (f / si.OLD_OUTPUT_FOLDER).exists()
    (f / si.OLD_OUTPUT_FOLDER).mkdir()            # an older copy of the app made a new one: left alone
    assert not si.move_old_output(f) and (f / si.OUTPUT_FOLDER / "lyrics.json").exists()


def test_a_song_without_tracks_in_an_old_folder_is_still_a_song(tmp_path: Path):
    from bridgework import made
    f = tmp_path / "Nothing but the Blood-No Tracks-F-68.00bpm"
    (f / "MultiTracks").mkdir(parents=True)
    (f / si.OLD_OUTPUT_FOLDER).mkdir()
    (f / si.OLD_OUTPUT_FOLDER / made.FILE).write_text("{}")
    assert si.is_song(f)                                     # found, and its folder moved
    assert (f / si.OUTPUT_FOLDER / made.FILE).exists() and not (f / si.OLD_OUTPUT_FOLDER).exists()


def test_a_tracks_builder_folder_also_moves_straight_to_bridgework(tmp_path: Path):
    f = tmp_path / "Song-Ab-66.00bpm"
    (f / "Tracks Builder").mkdir(parents=True)
    (f / "Tracks Builder" / "lyrics.json").write_text("{}")
    assert si.move_old_output(f)
    assert (f / si.OUTPUT_FOLDER / "lyrics.json").exists() and not (f / "Tracks Builder").exists()


def test_a_reference_saved_under_an_earlier_folder_name_still_resolves(tmp_path: Path):
    f = tmp_path / "Song-Ab-66.00bpm"
    for old in ("StemBridge", "Tracks Builder"):
        si.save_settings(f, {"reference": {"file": old + "/Reference/live.wav", "offset": 0.0}})
        assert si.load_settings(f)["reference"]["file"] == si.OUTPUT_FOLDER + "/Reference/live.wav"


def test_the_app_settings_of_an_earlier_name_are_copied(tmp_path: Path, monkeypatch):
    from bridgework import app
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    old = tmp_path / "Library" / "Application Support" / "StemBridge"
    old.mkdir(parents=True)
    (old / "app.json").write_text('{"root": "/x"}')
    assert app.load_config() == {"root": "/x"}
    assert (tmp_path / "Library" / "Application Support" / "Bridgework" / "app.json").exists()


def test_keychain_items_saved_under_the_old_name_are_found(monkeypatch):
    from bridgework import planning_center as pc
    import subprocess
    calls = []

    def run(cmd, **kw):
        calls.append(cmd)
        ok = "Tracks Builder Planning Center sign-in" in cmd
        return subprocess.CompletedProcess(cmd, 0 if ok else 44, '{"access_token": "A"}' if ok else "", "")
    monkeypatch.setattr(pc.subprocess, "run", run)
    assert pc.load_oauth() == {"access_token": "A"}
    assert calls[0][calls[0].index("-s") + 1] == "Bridgework Planning Center sign-in"


def test_keychain_items_saved_as_stembridge_are_found(monkeypatch):
    from bridgework import planning_center as pc
    import subprocess
    calls = []

    def run(cmd, **kw):
        calls.append(cmd)
        ok = "StemBridge Planning Center sign-in" in cmd
        return subprocess.CompletedProcess(cmd, 0 if ok else 44, '{"access_token": "B"}' if ok else "", "")
    monkeypatch.setattr(pc.subprocess, "run", run)
    assert pc.load_oauth() == {"access_token": "B"}


def test_an_arrangement_can_carry_its_own_tempo(tmp_path: Path):
    from bridgework import editor
    got = editor.clean_arrangements([{"name": "Fast", "sequence": ["Chorus"], "bpm": "70.3"},
                                     {"name": "Odd", "sequence": ["Chorus"], "bpm": 900},
                                     {"name": "Plain", "sequence": ["Chorus"]}])
    assert got[0]["bpm"] == 70.5 and "bpm" not in got[1] and "bpm" not in got[2]
    lib = tmp_path / "Library"
    _song(lib, "Center (Live)-Church Moments-G-66.00bpm", [{"name": "Fast", "sequence": ["Chorus"], "bpm": 70}])
    raw = [_Raw("1", "Center"), _Raw("2", "Center")]
    pick = {"arrangement": {"name": "Fast", "sequence": ["Chorus"], "library": True}}
    state = {"songs": {"1": dict(pick), "2": dict(pick, bpm=68)}}
    items = app.apply_state(raw, state)
    app.use_library_arrangements(lib, raw, items, state)
    assert items[0].bpm == 70.0           # the arrangement's tempo
    assert items[1].bpm == 68.0           # the service's own tempo comes first


def test_a_section_the_song_lacks_is_left_out_not_fatal(tmp_path: Path):
    secs = [si.Section("Intro", 0), si.Section("Verse 1", 16), si.Section("Chorus", 48), si.Section("", 80)]
    song = si.Song(tmp_path / "A", "A", "G", 70.0, 4, [si.Stem("Click", "Click.wav")], secs, length=84)
    from unittest import mock
    with mock.patch.object(si, "read_multitracks", lambda f: song):
        items = [service.PlanItem("song", "A", key="G", id="1", sequence=["Intro", "Verse 1", "Chorus", "Ending"])]
        lay = service.lay_out(items, lambda t: tmp_path / "A")
    assert [p.name for p in lay.songs[0].placements] == ["Intro", "Verse 1", "Chorus"]
    assert any("'Ending'" in n for n in lay.notes)


def test_a_linked_song_still_offers_the_librarys_other_copies(tmp_path: Path, monkeypatch):
    """A plan item linked by hand to one copy of a song: the other copy, with the arrangements, can be seen and picked."""
    from bridgework import libcache, songcache
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setattr(libcache, "_mem", None)
    monkeypatch.setattr(songcache, "_facts", None)
    lib = tmp_path / "Library"
    _song(lib / "Main", "Center (Live)-Church Moments-Ab-66.00bpm", [])
    _song(lib / "Students", "Center", [{"name": "Short", "sequence": ["Intro", "Chorus"]}])
    _song(lib / "Main", "Center of It All-Someone-C-70.00bpm", [])
    ids = ["Main/Center (Live)-Church Moments-Ab-66.00bpm", "Students/Center"]
    svc = tmp_path / "Services" / "Sunday" / "2026-11-22 Sunday - Example"
    svc.mkdir(parents=True)

    def row(linked):
        (svc / "service.json").write_text(json.dumps({
            "plan": {"id": "made-up", "local": True, "service_type": "Sunday", "title": "Example", "date": "2026-11-22"},
            "plan_items": [{"id": "7", "position": 1, "kind": "item", "title": "Song: Center", "key": ""}],
            "attached": {"7": linked}}))
        return app._plan_payload(tmp_path, "1", "made-up")["items"][0]

    r = row(ids[0])
    assert r["folder"] == ids[0] and r["library_arrangements"] == []
    assert sorted(v["folder"] for v in r["versions"]) == ids
    got = {v["folder"]: (v["in"], v["arrangements"]) for v in r["versions"]}
    assert got == {ids[0]: ("Main", 0), ids[1]: ("Students", 1)}
    assert {v["folder"]: v["used"] for v in r["versions"]} == {ids[0]: "Sunday · Nov 22", ids[1]: ""}
    r = row(ids[1])                                  # the link moved to the other copy
    assert r["folder"] == ids[1] and [a["name"] for a in r["library_arrangements"]] == ["Short"]
    assert "versions" not in row("Main/Center of It All-Someone-C-70.00bpm")      # the only copy: nothing to pick
    # one copy was kept and the linked one went: the service follows the song to the copy that stayed
    (lib / ids[1]).rename(tmp_path / "gone")
    r = row(ids[1])
    assert r["folder"] == ids[0] and "error" not in r and "versions" not in r
