"""Song and folder ids, borrowing songs into other folders, and catching copies."""
import gzip
import shutil
import time

import pytest

from bridgework import app
from bridgework import library as libids


def _song(lib, name):
    s = lib / name
    (s / "MultiTracks").mkdir(parents=True)
    (s / "MultiTrack.als").write_bytes(gzip.compress(b"<Ableton/>"))
    (s / "MultiTracks" / "Click.wav").write_bytes(b"RIFF" + b"\0" * 100)
    return s


@pytest.fixture
def lib3(tmp_path):
    root = tmp_path / "Tracks"
    lib = root / "Library"
    for f in ("Weekends", "Students", "Young Adults"):
        (lib / f).mkdir(parents=True)
    a = _song(lib / "Weekends", "Center (Live)-Church Moments-Ab-66.00bpm")
    b = _song(lib / "Students", "Gratitude-Brandon Lake-B-72.00bpm")
    return root, lib, a, b


def _by_title(payload):
    return {s["title"]: s for s in payload["songs"]}


def test_ids_are_made_once_and_follow_moves(lib3):
    root, lib, a, b = lib3
    p = app.library_payload(root)
    ids = {s["title"]: s["id"] for s in p["songs"]}
    assert all(ids.values()) and len(set(ids.values())) == 2
    assert (a / "Bridgework" / "library.json").is_file()
    assert all(f["id"] for f in p["folders"])
    assert (lib / "Students" / ".bridgework-folder.json").is_file()
    app.move_songs(lib, ["Weekends/" + a.name], "Young Adults")
    again = _by_title(app.library_payload(root))
    assert again["Center"]["id"] == ids["Center"] and again["Center"]["group"] == "Young Adults"


def test_new_folders_get_an_id(lib3):
    root, lib, a, b = lib3
    app.make_folder(lib, "", "North Campus")
    assert (lib / "North Campus" / ".bridgework-folder.json").is_file()


def test_borrow_shows_in_both_and_survives_a_rename(lib3):
    root, lib, a, b = lib3
    app.library_payload(root)
    assert app.borrow_songs(lib, ["Weekends/" + a.name], "Students") == ["Weekends/" + a.name]
    assert app.borrow_songs(lib, ["Weekends/" + a.name], "Students") == []         # already there
    assert app.borrow_songs(lib, ["Weekends/" + a.name], "Weekends") == []         # it lives there
    with pytest.raises(ValueError):
        app.borrow_songs(lib, ["Weekends/" + a.name], "")                           # not into Unsorted
    s = _by_title(app.library_payload(root))["Center"]
    assert s["group"] == "Weekends" and s["borrowed"] == ["Students"]
    assert a.is_dir() and not (lib / "Students" / a.name).exists()                  # nothing copied

    app.rename_folder(lib, "Students", "Student Ministry")
    s = _by_title(app.library_payload(root))["Center"]
    assert s["borrowed"] == ["Student Ministry"]

    app.return_song(lib, "Weekends/" + a.name, "Student Ministry")
    assert _by_title(app.library_payload(root))["Center"]["borrowed"] == []
    with pytest.raises(ValueError):
        app.return_song(lib, "Weekends/" + a.name, "Student Ministry")


def test_moving_into_a_borrowed_folder_drops_the_borrow(lib3):
    root, lib, a, b = lib3
    app.library_payload(root)
    app.borrow_songs(lib, ["Weekends/" + a.name], "Students")
    app.borrow_songs(lib, ["Weekends/" + a.name], "Young Adults")
    app.move_songs(lib, ["Weekends/" + a.name], "Students")
    s = _by_title(app.library_payload(root))["Center"]
    assert s["group"] == "Students" and s["borrowed"] == ["Young Adults"]


def test_borrowed_folder_that_is_gone_is_left_out(lib3):
    root, lib, a, b = lib3
    app.library_payload(root)
    app.borrow_songs(lib, ["Weekends/" + a.name], "Young Adults")
    shutil.rmtree(lib / "Young Adults")
    assert _by_title(app.library_payload(root))["Center"]["borrowed"] == []


def test_a_finder_copy_is_caught_and_resolved(lib3):
    root, lib, a, b = lib3
    app.library_payload(root)                               # gives Center its id
    time.sleep(0.01)
    shutil.copytree(a, lib / "Students" / a.name)           # someone copies it in Finder: same id
    p = app.library_payload(root)
    assert p["duplicates"] == [{"copy": "Students/" + a.name, "of": "Weekends/" + a.name, "why": "copy", "differs": False}]

    (lib / "Students" / a.name / "Bridgework" / "lyrics.json").write_text("{}")   # the copy got edits of its own
    assert app.library_payload(root)["duplicates"][0]["differs"] is True

    r = app.resolve_copy(root, "Weekends/" + a.name, "Students/" + a.name)
    assert r["folder"] == "Weekends/" + a.name
    assert not (lib / "Students" / a.name).exists()
    assert (root / "_Deleted Songs" / a.name / "Bridgework" / "lyrics.json").is_file()   # nothing lost
    p = app.library_payload(root)
    assert p["duplicates"] == []
    assert _by_title(p)["Center"]["borrowed"] == ["Students"]


def test_the_same_song_downloaded_twice(lib3):
    root, lib, a, b = lib3
    app.library_payload(root)
    time.sleep(0.01)
    _song(lib / "Young Adults", "Center (Live)-Church Moments-A-66.00bpm")         # a new download, another key
    d = app.library_payload(root)["duplicates"]
    assert [(x["copy"], x["of"], x["why"]) for x in d] == \
        [("Young Adults/Center (Live)-Church Moments-A-66.00bpm", "Weekends/" + a.name, "same")]


def test_songs_marked_different_are_left_alone(lib3):
    root, lib, a, b = lib3
    other = _song(lib / "Young Adults", "Center (Live)-Church Moments-A-66.00bpm")
    app.library_payload(root)
    libids.mark_distinct(a, other)
    assert app.library_payload(root)["duplicates"] == []
    third = _song(lib, "Center (Live)-Church Moments-G-66.00bpm")             # a third one is still caught
    d = app.library_payload(root)["duplicates"]
    assert [x["copy"] for x in d] == [third.name]


def test_a_real_copy_cant_be_marked_different(lib3):
    root, lib, a, b = lib3
    app.library_payload(root)
    c = lib / "Students" / a.name
    shutil.copytree(a, c)
    with pytest.raises(ValueError):
        libids.mark_distinct(a, c)


def test_no_id_beside_an_older_apps_folder(tmp_path):
    s = _song(tmp_path, "Center (Live)-Church Moments-Ab-66.00bpm")
    (s / "StemBridge").mkdir()
    assert libids.song_id(s) == ""
    assert not (s / "Bridgework").exists()


def test_the_copy_is_told_apart_by_where_the_song_was_seen(lib3, monkeypatch):
    root, lib, a, b = lib3
    app.library_payload(root)
    c = lib / "Students" / a.name
    shutil.copytree(a, c)
    monkeypatch.setattr(libids, "_born", lambda f: 0 if f == c else 1)      # Finder kept (or faked) an older date on the copy
    d = app.library_payload(root)["duplicates"]
    assert (d[0]["copy"], d[0]["of"]) == ("Students/" + a.name, "Weekends/" + a.name)


def test_same_title_other_artist_or_version_is_not_a_copy(lib3):
    root, lib, a, b = lib3
    _song(lib / "Students", "Center-Other Band-Ab-66.00bpm")
    _song(lib / "Students", "Center-Church Moments-Ab-66.00bpm")          # studio, not (Live)
    assert app.library_payload(root)["duplicates"] == []


def _settings(song, **kw):
    from bridgework import song_import as si
    cur = si.load_settings(song)
    cur.update(kw)
    si.save_settings(song, cur)


def test_compare_and_bring_items_from_the_copy(lib3):
    root, lib, a, b = lib3
    app.library_payload(root)
    _settings(a, arrangements=[{"name": "Short", "sequence": ["Intro"], "locked": False}],
              mixes=[{"name": "Full", "tracks": {}}], default_mix="Full")
    c = lib / "Students" / a.name
    shutil.copytree(a, c)
    time.sleep(0.02)
    # someone updates the copy: a new arrangement, a changed one, lyrics, a reference and a mix
    (c / "Bridgework" / "Reference").mkdir()
    (c / "Bridgework" / "Reference" / "ref.mp3").write_bytes(b"ID3")
    _settings(c, arrangements=[{"name": "Short", "sequence": ["Intro", "Intro"], "locked": False},
                               {"name": "Students", "sequence": ["Intro"], "locked": False}],
              mixes=[{"name": "Full", "tracks": {}}, {"name": "No keys", "tracks": {"Keys": {"on": False}}}],
              default_mix="Full", reference={"file": "Bridgework/Reference/ref.mp3", "offset": 0})
    (c / "Bridgework" / "lyrics.json").write_text('{"text": {"blocks": [{"name": "V"}], "timing": {"blocks": {"V": {"offsets": [0]}}}}}')

    cmp = libids.compare_many(lib, [a, c])
    ka, kc = ({r["key"]: r for r in x["items"]} for x in cmp["songs"])
    assert set(kc) - set(ka) == {"arr:Students", "lyrics", "reference", "mix:No keys"}
    assert kc["arr:Short"]["sig"] != ka["arr:Short"]["sig"] and kc["arr:Short"]["at"] > ka["arr:Short"]["at"]
    assert kc["mix:Full"]["sig"] == ka["mix:Full"]["sig"] and kc["lyrics"]["timed"] == 1
    assert kc["arr:Students"]["uses"] == ["Intro"]
    assert all(x["sections"] is None for x in cmp["songs"])          # the same download: no need to read them

    r = app.resolve_copies(root, "Weekends/" + a.name, ["Students/" + a.name],
                           {"Students/" + a.name: ["arr:Students", "lyrics", "reference", "mix:No keys"]})
    from bridgework import song_import as si
    s = si.load_settings(a)
    assert [x["name"] for x in s["arrangements"]] == ["Short", "Students"]
    assert s["arrangements"][0]["sequence"] == ["Intro"]                 # not picked: kept as it was
    assert [m["name"] for m in s["mixes"]] == ["Full", "No keys"] and s["default_mix"] == "Full"
    assert (a / "Bridgework" / "Reference" / "ref.mp3").is_file() and (a / "Bridgework" / "lyrics.json").is_file()
    assert set(r["brought"]) == {"Students arrangement", "lyrics", "reference", "No keys mix"}
    before = [p for p in (root / "_Deleted Songs").iterdir() if "before update" in p.name]
    assert len(before) == 1 and (before[0] / "Bridgework" / "song.json").is_file()


def test_one_song_copied_into_several_folders(lib3):
    root, lib, a, b = lib3
    app.library_payload(root)
    copies = []
    for f in ("Students", "Young Adults"):
        copies.append(lib / f / a.name)
        shutil.copytree(a, copies[-1])
    _settings(copies[0], arrangements=[{"name": "Students", "sequence": ["Intro"], "locked": False}])
    _settings(copies[1], arrangements=[{"name": "YA", "sequence": ["Intro"], "locked": False}])
    d = app.library_payload(root)["duplicates"]
    assert sorted(x["copy"] for x in d) == ["Students/" + a.name, "Young Adults/" + a.name]
    assert {x["of"] for x in d} == {"Weekends/" + a.name}
    with pytest.raises(ValueError):                 # the same item can't come from two copies
        app.resolve_copies(root, "Weekends/" + a.name, ["Students/" + a.name, "Young Adults/" + a.name],
                           {"Students/" + a.name: ["arr:Students"], "Young Adults/" + a.name: ["arr:Students"]})
    r = app.resolve_copies(root, "Students/" + a.name, ["Weekends/" + a.name, "Young Adults/" + a.name],
                           {"Young Adults/" + a.name: ["arr:YA"]})
    p = app.library_payload(root)
    s = _by_title(p)["Center"]
    assert p["duplicates"] == [] and s["group"] == "Students" and s["borrowed"] == ["Weekends", "Young Adults"]
    from bridgework import song_import as si
    assert [x["name"] for x in si.load_settings(lib / "Students" / a.name)["arrangements"]] == ["Students", "YA"]
    assert len(r["moved_to"]) == 2


def test_lyrics_and_arrangements_from_another_download(lib3, monkeypatch):
    root, lib, a, b = lib3
    other = _song(lib / "Young Adults", "Center (Live)-Church Moments-A-66.00bpm")
    app.library_payload(root)
    names = {a.resolve(): ["Intro", "Verse"], other.resolve(): ["Intro", "Verse", "Tag"]}
    monkeypatch.setattr(libids, "_section_names", lambda f: names[f.resolve()])
    cmp = libids.compare_many(lib, [a, other])
    assert [x["sections"] for x in cmp["songs"]] == [["Intro", "Verse"], ["Intro", "Verse", "Tag"]]


def test_planning_center_folders_become_library_folders(tmp_path):
    lib = tmp_path / "Tracks" / "Library"
    lib.mkdir(parents=True)
    f = libids.pco_folder(lib, [], "c1", "Students", ["North Campus"])
    assert f == (lib / "Students").resolve() and libids.folder_pco(f) == "c1"
    assert not (lib / "North Campus").exists()                                 # no parent folders
    n = libids.pco_folder(lib, app._walk(lib)[1], "n1", "North Campus", [])     # added on its own: separate
    assert n == (lib / "North Campus").resolve()
    s2 = libids.pco_folder(lib, app._walk(lib)[1], "c2", "Students", ["South Campus", "Campuses"])
    assert s2 == (lib / "Students (South Campus)").resolve()                    # name taken: parent in brackets
    # renamed in Finder: still found by its Planning Center id, not made again
    (lib / "Students").rename(lib / "North Students")
    again = libids.pco_folder(lib, app._walk(lib)[1], "c1", "Students", ["North Campus"])
    assert again == (lib / "North Students").resolve() and not (lib / "Students").exists()
    # an existing unlinked folder with the same name is linked, not duplicated
    (lib / "Weekends").mkdir()
    w = libids.pco_folder(lib, app._walk(lib)[1], "w1", "Weekends", [])
    assert w == (lib / "Weekends").resolve() and libids.folder_pco(w) == "w1"
    payload = app.library_payload(tmp_path / "Tracks")
    assert {x["path"]: x["pco"] for x in payload["folders"]} == \
        {"North Campus": "n1", "North Students": "c1", "Students (South Campus)": "c2", "Weekends": "w1"}
    assert all(x["auto"] is False and x["weeks"] == 4 for x in payload["folders"])


def test_auto_add_plans_in_folders_set_to_add_them(tmp_path, monkeypatch):
    from bridgework import planning_center as pc
    root = tmp_path / "Tracks"
    lib = root / "Library"
    lib.mkdir(parents=True)
    wk = libids.pco_folder(lib, [], "w", "Weekends", [])
    libids.pco_folder(lib, app._walk(lib)[1], "e", "Events", [])
    libids.set_folder_auto(wk, True)
    monkeypatch.setattr(pc, "Client", lambda *a, **k: None)
    monkeypatch.setattr(pc, "folders", lambda c: [pc.Folder("w", "Weekends"), pc.Folder("wn", "North", "w"), pc.Folder("e", "Events")])
    monkeypatch.setattr(pc, "service_types", lambda c: [pc.ServiceType("1", "Weekend", "wn"), pc.ServiceType("2", "Night of Worship", "e")])
    today = time.strftime("%Y-%m-%d")
    far = time.strftime("%Y-%m-%d", time.localtime(time.time() + 60 * 86400))
    monkeypatch.setattr(pc, "plans", lambda c, st, when="future": [pc.Plan(st + "a", st, "", "", today + "T09:00:00Z"),
                                                                 pc.Plan(st + "b", st, "", "", far + "T09:00:00Z")])
    made = []
    monkeypatch.setattr(app, "create_service", lambda r, st, plan: made.append((st, plan)) or {"created": True, "name": plan})
    monkeypatch.setattr(app, "known_plan_ids", lambda r: {"1x"})
    assert app.auto_add_services(root)["added"] == ["1a Weekend"]               # in a subfolder of Weekends; not the far one
    assert made == [("1", "1a")]                                                 # Events isn't set to add plans
    libids.set_folder_auto(wk, weeks=10)                                         # this folder looks 10 weeks ahead
    made.clear()
    assert app.auto_add_services(root)["added"] == ["1a Weekend", "1b Weekend"]


def test_plans_added_before_are_known_even_when_deleted(tmp_path):
    import json
    root = tmp_path / "Tracks"
    for d, pid in (("Services/Weekend/2026-12-06 Weekend", "p1"), ("Services/_Deleted/Weekend/2026-12-13 Weekend", "p2")):
        (root / d).mkdir(parents=True)
        (root / d / "service.json").write_text(json.dumps({"plan": {"id": pid}}))
    assert app.known_plan_ids(root) == {"p1", "p2"}


def test_planning_center_subfolders_are_asked_for(monkeypatch):
    from bridgework import planning_center as pc
    tree = {"/folders": [("c", "Campuses", "")], "/folders/c/folders": [("n", "North", "")],
            "/folders/n/folders": [("ns", "Students", "n")], "/folders/ns/folders": []}

    class C:
        def all(self, path, **kw):
            for i, name, parent in tree[path]:
                rel = {"parent": {"data": {"type": "Folder", "id": parent}}} if parent else {}
                yield {"id": i, "attributes": {"name": name}, "relationships": rel}, {}
    pc.forget_folders()
    got = {f.id: f.parent_id for f in pc.folders(C())}
    assert got == {"c": "", "n": "c", "ns": "n"}
    assert pc.folder_paths(pc.folders(C())) == {"c": "Campuses", "n": "Campuses / North", "ns": "Campuses / North / Students"}
    pc.forget_folders()


def test_subfolders_that_cant_be_read_are_reported(monkeypatch):
    import urllib.error
    from bridgework import planning_center as pc

    class C:
        def all(self, path, **kw):
            if path == "/folders":
                yield {"id": "w", "attributes": {"name": "Weekend Services"}, "relationships": {}}, {}
                return
            raise urllib.error.HTTPError(path, 404, "Not Found", {}, None)
    pc.forget_folders()
    assert [f.id for f in pc.folders(C())] == ["w"]
    assert pc.FOLDER_ERRORS == ["Weekend Services (HTTP 404)"]
    pc.forget_folders()


def test_a_service_type_can_be_its_own_library_folder(tmp_path, monkeypatch):
    from bridgework import planning_center as pc
    root = tmp_path / "Tracks"
    lib = root / "Library"
    lib.mkdir(parents=True)
    ws = libids.pco_folder(lib, [], "w", "Weekend Services", [])
    vv = libids.pco_folder(lib, app._walk(lib)[1], "st:1", "Victorville", ["Weekend Services"])
    assert vv == (lib / "Victorville").resolve() and libids.folder_pco(vv) == "st:1"
    assert libids.pco_folder(lib, app._walk(lib)[1], "st:1", "Victorville", ["Weekend Services"]) == vv   # not made twice
    libids.set_folder_auto(vv, True)                    # Victorville adds its plans; the rest of Weekend Services doesn't
    monkeypatch.setattr(pc, "Client", lambda *a, **k: None)
    monkeypatch.setattr(pc, "folders", lambda c, fresh=False: [pc.Folder("w", "Weekend Services")])
    monkeypatch.setattr(pc, "service_types", lambda c: [pc.ServiceType("1", "Victorville", "w"), pc.ServiceType("2", "Hesperia", "w")])
    today = time.strftime("%Y-%m-%d")
    monkeypatch.setattr(pc, "plans", lambda c, st, when="future": [pc.Plan(st + "a", st, "", "", today + "T09:00:00Z")])
    made = []
    monkeypatch.setattr(app, "create_service", lambda r, st, plan: made.append(plan) or {"created": True, "name": plan})
    monkeypatch.setattr(app, "known_plan_ids", lambda r: set())
    app.auto_add_services(root)
    assert made == ["1a"]
    libids.set_folder_auto(ws, True)                    # now the folder too: Hesperia comes from it, Victorville still from its own
    made.clear()
    app.auto_add_services(root)
    assert sorted(made) == ["1a", "2a"]


def test_keep_one_without_loaning_it_everywhere(lib3):
    root, lib, a, b = lib3
    app.library_payload(root)
    for f in ("Students", "Young Adults"):
        shutil.copytree(a, lib / f / a.name)
    (lib / "Kids").mkdir()
    app.resolve_copies(root, "Weekends/" + a.name, ["Students/" + a.name, "Young Adults/" + a.name], {},
                       ["Students", "Kids", "Weekends"])            # Young Adults left out, Kids added; its own folder ignored
    s = _by_title(app.library_payload(root))["Center"]
    assert s["group"] == "Weekends" and s["borrowed"] == ["Kids", "Students"]


def test_compare_arrangements_with_shortened_sections(lib3):
    root, lib, a, b = lib3
    app.library_payload(root)
    _settings(a, arrangements=[{"name": "Short", "sequence": ["Intro", {"name": "Verse 1", "bars": 8}, {"name": "Chorus", "audio": 3}],
                                "locked": False}])
    c = lib / "Students" / a.name
    shutil.copytree(a, c)
    cmp = libids.compare_many(lib, [a, c])
    assert [r["uses"] for r in cmp["songs"][0]["items"] if r["kind"] == "arrangement"] == [["Intro", "Verse 1", "Chorus"]]


def test_a_lock_this_mac_left_before_a_restart_is_free(tmp_path, monkeypatch):
    from bridgework import shared
    monkeypatch.setattr(shared, "_MAC_ID", "mymac")
    monkeypatch.setattr(shared, "_MAC", "Booth Mac")
    monkeypatch.setattr(shared, "whoami", lambda person="": {"person": "Alex", "mac": "Booth Mac", "mac_id": "mymac"})
    locks = shared.Locks(tmp_path)
    now = time.time()
    def put(**kw):
        shared.write_json(tmp_path / shared.LOCK_FILE, dict({"session": "old", "app": "earlierrun", "beat": now, "since": now}, **kw))
    put(mac_id="mymac")                                        # this Mac, before Bridgework restarted
    assert locks.current() is None and locks.other_app() is None
    assert locks.acquire("new")["ok"]
    put(mac_id="othermac", person="Alex", mac="Booth Mac")      # Alex on another Mac (same name): still busy
    assert locks.other_app() is not None and not locks.acquire("new")["ok"]
    put(person="Alex", mac="Booth Mac")                         # written before Macs had an id: name and person
    assert locks.current() is None
    put(person="Jess", mac="Booth Mac")
    assert locks.current() is not None
    put(mac_id="mymac", app=shared.APP_ID)                     # this run's own other window: still a lock
    assert locks.current() is not None


def test_locks_are_let_go_when_bridgework_stops(tmp_path):
    from bridgework import shared
    shared._HELD.clear()                                 # locks left by earlier tests
    a, b = shared.Locks(tmp_path / "a"), shared.Locks(tmp_path / "b")
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    assert a.acquire("s1")["ok"] and b.acquire("s2")["ok"]
    shared.write_json(tmp_path / "b" / shared.LOCK_FILE, dict(shared._read(tmp_path / "b" / shared.LOCK_FILE), app="other"))  # handed to another Mac since
    assert shared.release_all() == 1
    assert not (tmp_path / "a" / shared.LOCK_FILE).exists() and (tmp_path / "b" / shared.LOCK_FILE).exists()


def test_a_new_mix_is_named_after_my_folder(tmp_path):
    lib = tmp_path / "Library"
    for f in ("Weekend", "Students"):
        (lib / f).mkdir(parents=True)
    (lib / "Weekend" / "Center").mkdir()
    (lib / "Weekend" / "Center" / "MultiTrack.als").write_bytes(b"")
    (lib / "Loose").mkdir()
    (lib / "Loose" / "MultiTrack.als").write_bytes(b"")
    libids.link_pco(lib / "Weekend", "11")
    libids.link_pco(lib / "Students", "22")
    song = lib / "Weekend" / "Center"
    assert app.my_folder_name(lib, song, []) == ""
    assert app.my_folder_name(lib, song, ["22"]) == "Students"
    assert app.my_folder_name(lib, song, ["22", "11"]) == "Weekend"          # the one the song is in
    assert app.my_folder_name(lib, lib / "Loose", ["22", "11"]) == "Students"  # else the first by name


def test_compare_shows_what_each_copy_is(tmp_path):
    import gzip
    from bridgework import app
    lib = tmp_path / "Tracks" / "Library"
    f = lib / "Victorville" / "Center (Live)-Church Moments-Ab-60.00bpm"
    (f / "MultiTracks").mkdir(parents=True)
    loc = "".join(f'<Locator Id="{i}"><Time Value="{t}" /><Name Value="{n}" /></Locator>'
                  for i, (t, n) in enumerate([(8, "Intro"), (40, "Verse 1"), (72, "Chorus"), (104, " ")]))
    (f / "MultiTrack.als").write_bytes(gzip.compress(
        f'<Ableton><LiveSet><Locators><Locators>{loc}</Locators>\n</Locators><CurrentEnd Value="120" /></LiveSet></Ableton>'.encode()))
    (f / "MultiTracks" / "Guide.wav").write_bytes(b"x" * 10)
    (f / "MultiTracks" / "Bass.wav").write_bytes(b"x" * 20)
    m = app.song_map(f)
    assert m["bpm"] == 60 and m["length"] == 120
    assert m["sections"] == [["Count In", 0.0, 8.0], ["Intro", 8.0, 40.0], ["Verse 1", 40.0, 72.0], ["Chorus", 72.0, 104.0]]
    a = app.compare_about(tmp_path / "Tracks", lib, f, {"Victorville/Center (Live)-Church Moments-Ab-60.00bpm": "Victorville · Nov 21"})
    assert (a["artist"], a["version"], a["key"]) == ("Church Moments", "Live", "Ab")
    assert a["stems"] == [["Bass.wav", 20], ["Guide.wav", 10]] and a["used"] == "Victorville · Nov 21"
    assert app.compare_wave(f)["p"] == []      # not a WAV it can read: no waveform, no error
