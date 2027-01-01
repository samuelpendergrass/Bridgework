"""A song with lyrics and a finished set: blanks are filled in, finished work is never touched, and where the two
disagree there's a question."""
import json

import pytest

from bridgework import existing_lyrics as ex, set_lyrics as sl, shared, song_import as si
from bridgework.lyric_text import Block, LyricText, load, save

NAMES = ["Count Off", "Verse 1", "Verse 2", "Chorus", "Tag"]
ONE = ["red boats go", "over the hill", "blue kites come", "back to me"]
TWO = ["green cars wait", "by the door", "gold leaves fall", "one by one"]
CHO = ["sing a song", "sing it twice"]
TAG = ["the end", "at last"]


def _song(tmp_path):
    (tmp_path / "Bridgework").mkdir(exist_ok=True)
    secs = [si.Section(n, 32.0 * i) for i, n in enumerate(NAMES)]
    return si.Song(tmp_path, "Song", "C", 70, 4, [], secs, length=160)


def _text(blocks, mapping, timing=None):
    return LyricText("test", [Block(n, [x for s in t for x in s.splitlines()], {"Default": list(t)}) for n, t in blocks],
                     {"1": None, "2": None, "3": None, "4": None, **mapping}, True, timing or {})


def _pairs(lines):
    return ["\n".join(lines[i:i + 2]) for i in range(0, len(lines), 2)]


def _mine(timing=None, two="VERSE 2"):
    return _text([("VERSE 1", ONE), ("VERSE 2", TWO), ("CHORUS", CHO), ("TAG", TAG)],
                 {"1": "VERSE 1", "2": two, "3": "CHORUS", "4": "TAG"}, timing)


def _set(two="VERSE 2", pairs=False):
    cut = _pairs if pairs else list
    offs = lambda t: {"offsets": [float(8 * k) for k in range(len(t))]}
    blocks = [("VERSE 1", cut(ONE)), ("VERSE 2", cut(TWO)), ("CHORUS", CHO), ("TAG", TAG)]
    return _text(blocks, {"1": "VERSE 1", "2": two, "3": "CHORUS", "4": "TAG"},
                 {"blocks": {n: dict(offs(t), section="1") for n, t in blocks}})


def _look(song, mine, theirs):
    save(song, mine)
    sl.look(song, load(song), theirs, "x.pro")
    return load(song), sl.payload(song.folder)["questions"]


def _offsets(text, name):
    return ((text.timing.get("blocks") or {}).get(name) or {}).get("offsets")


def test_missing_timing_comes_from_the_set_and_says_so(tmp_path):
    song = _song(tmp_path)
    text, qs = _look(song, _mine(), _set())
    assert _offsets(text, "VERSE 1") == [0.0, 8.0, 16.0, 24.0] and _offsets(text, "TAG") == [0.0, 8.0]
    assert qs == []
    s = sl.summary(tmp_path)
    assert s["questions"] == 0 and {f["block"] for f in s["filled"]} == {"VERSE 1", "VERSE 2", "CHORUS", "TAG"}
    assert all(f["source"] == "test" for f in s["filled"])


def test_finished_work_is_left_alone(tmp_path):
    song = _song(tmp_path)
    taps = {"blocks": {n: {"offsets": [1.0 + k for k in range(4 if "V" in n else 2)], "section": "1"}
                       for n in ("VERSE 1", "VERSE 2", "CHORUS", "TAG")}}
    save(song, _mine(taps))
    before = (tmp_path / "Bridgework/lyrics.json").read_bytes()
    sl.look(song, load(song), _set(two="VERSE 1"), "x.pro")
    assert (tmp_path / "Bridgework/lyrics.json").read_bytes() == before
    assert sl.payload(tmp_path)["questions"] == []


def test_lines_never_tapped_are_filled_around_the_taps(tmp_path):
    song = _song(tmp_path)
    text, qs = _look(song, _mine({"blocks": {"VERSE 1": {"offsets": [0.2, None, 16.1, None], "section": "1"}}}), _set())
    assert _offsets(text, "VERSE 1") == [0.2, 8.0, 16.1, 24.0] and qs == []


def test_taps_the_set_disagrees_with_are_asked_about(tmp_path):
    song = _song(tmp_path)
    mine = _mine({"blocks": {"VERSE 1": {"offsets": [3.0, None, 19.0, None], "section": "1"}}})
    text, qs = _look(song, mine, _set())
    assert _offsets(text, "VERSE 1") == [3.0, None, 19.0, None]
    assert [(q["id"], q["blocks"]) for q in qs] == [("times", ["VERSE 1"])]
    sl.answer(song, {"times": "mine"})
    assert _offsets(load(song), "VERSE 1") == [3.0, None, 19.0, None] and sl.summary(tmp_path)["questions"] == 0
    sl.look(song, load(song), _set(), "x.pro")                 # looked at again: not asked again
    assert sl.summary(tmp_path)["questions"] == 0
    sl._write(tmp_path, {**sl.read(tmp_path), "answers": {}})
    sl.look(song, load(song), _set(), "x.pro")
    sl.answer(song, {"times": "set"})
    assert _offsets(load(song), "VERSE 1") == [0.0, 8.0, 16.0, 24.0]


def test_other_words_in_the_set_are_a_question(tmp_path):
    song = _song(tmp_path)
    text, qs = _look(song, _mine(), _set(two="VERSE 1"))
    assert text.mapping["2"] == "VERSE 2" and _offsets(text, "VERSE 2") is None        # nothing guessed
    assert _offsets(text, "VERSE 1") and _offsets(text, "CHORUS")                      # the rest isn't held up
    (q,) = qs
    assert (q["kind"], q["sections"], q["mine"]["name"], q["set"]["name"]) == ("words", [2], "VERSE 2", "VERSE 1")
    assert q["mine"]["slides"] == TWO and q["set"]["slides"] == ONE


@pytest.mark.parametrize("who, words", [("mine", "VERSE 2"), ("set", "VERSE 1")])
def test_an_answer_settles_the_words_and_their_timing(tmp_path, who, words):
    song = _song(tmp_path)
    _look(song, _mine(), _set(two="VERSE 1"))
    sl.answer(song, {"words-2": who})
    text = load(song)
    assert text.mapping["2"] == words and _offsets(text, words) == [0.0, 8.0, 16.0, 24.0]
    assert sl.summary(tmp_path)["questions"] == 0
    sl.look(song, text, _set(two="VERSE 1"), "x.pro")
    assert sl.summary(tmp_path)["questions"] == 0 and load(song).mapping["2"] == words


def test_words_only_the_set_has_are_added_under_a_name_of_their_own(tmp_path):
    song = _song(tmp_path)
    mine = _text([("VERSE 1", ONE), ("VERSE 2", CHO)], {"1": "VERSE 1"})
    _, qs = _look(song, mine, _set())
    assert [(q["sections"], q["mine"]["name"]) for q in qs] == [([2], ""), ([3], ""), ([4], "")]
    sl.answer(song, {"words-2": "set", "words-4": "mine"})                             # the Chorus left for later
    text = load(song)
    assert text.mapping["2"] == "VERSE 2 (2)" and text.mapping["4"] is None
    assert next(b for b in text.blocks if b.name == "VERSE 2").slides["Default"] == CHO
    assert [q["sections"] for q in sl.payload(tmp_path)["questions"]] == [[3]]


def test_slides_cut_differently_are_one_question_for_the_song(tmp_path):
    song = _song(tmp_path)
    text, qs = _look(song, _mine(), _set(two="VERSE 1", pairs=True))
    assert _offsets(text, "VERSE 1") is None and _offsets(text, "CHORUS") == [0.0, 8.0]
    assert [q["id"] for q in qs] == ["words-2", "slides"]
    # kept, with both answered in one go: the lines that do start with one of the set's slides get its time
    sl.answer(song, {"words-2": "mine", "slides": "mine"})
    text = load(song)
    assert _offsets(text, "VERSE 1") == _offsets(text, "VERSE 2") == [0.0, None, 8.0, None]
    assert sl.summary(tmp_path)["questions"] == 0
    sl.undo(song)
    assert _offsets(load(song), "VERSE 1") is None and sl.summary(tmp_path)["questions"] == 2
    # one at a time, the slides first: the words picked later go the same way
    sl.answer(song, {"slides": "set"})
    sl.answer(song, {"words-2": "mine"})
    text = load(song)
    assert [b.slides["Default"] for b in text.blocks[:2]] == [_pairs(ONE), _pairs(TWO)]
    assert _offsets(text, "VERSE 2") == [0.0, 8.0] and sl.summary(tmp_path)["questions"] == 0


def test_slides_with_work_on_them_are_never_cut_again(tmp_path):
    song = _song(tmp_path)
    mine = _mine()
    mine.alternates = {"VERSE 1": [{"name": "Last time", "slides": [{"src": 3, "text": "home to me"}]}]}
    mine.spanish = {"slides": {"VERSE 2": [{"en": t, "es": "x"} for t in TWO]}}
    text, qs = _look(song, mine, _set(pairs=True))
    assert text.blocks[0].slides["Default"] == ONE and qs == []


def test_undo_is_refused_once_the_lyrics_have_changed(tmp_path):
    song = _song(tmp_path)
    _look(song, _mine(), _set(two="VERSE 1"))
    sl.answer(song, {"words-2": "set"})
    assert sl.payload(tmp_path)["undo"]
    text = load(song)
    text.blocks[0].slides["Default"][0] = "red ships go"
    save(song, text)
    assert not sl.payload(tmp_path)["undo"]
    with pytest.raises(ValueError):
        sl.undo(song)


def test_questions_go_when_their_part_or_the_sections_change(tmp_path):
    song = _song(tmp_path)
    _look(song, _mine(), _set(two="VERSE 1"))
    with pytest.raises(ValueError):
        sl.answer(song, {"words-9": "set"})
    text = load(song)
    text.mapping["2"] = "CHORUS"                           # linked by hand in the editor since
    save(song, text)
    assert sl.payload(tmp_path)["questions"] == []
    text.mapping["2"] = "VERSE 2"
    save(song, text)
    assert len(sl.payload(tmp_path)["questions"]) == 1
    song.sections.insert(1, si.Section("Intro", 16.0))     # places in the song mean something else now
    save(song, text)
    assert sl.payload(tmp_path)["questions"] == []


def test_words_that_run_on_into_the_next_section_arent_asked_about(tmp_path):
    song = _song(tmp_path)
    theirs = _set(two="VERSE 1")
    theirs.timing["blocks"]["VERSE 1"]["offsets"] = [0.0, 16.0, 32.0, 48.0]          # one verse over both sections
    _, qs = _look(song, _mine(two=None), theirs)
    assert qs == []


def test_the_import_compares_a_song_that_has_lyrics(tmp_path, monkeypatch):
    song = _song(tmp_path)
    save(song, _mine())
    monkeypatch.setattr(ex.si, "read_multitracks", lambda f, **k: song)
    monkeypatch.setattr(ex, "find_with_left", lambda s: (_set(two="VERSE 1"), "x.pro", []))
    marker = tmp_path / "Bridgework" / ex.MARKER
    marker.write_text(json.dumps({"version": 1, "result": "imported", "why": "x.pro"}))
    monkeypatch.setattr(shared.Locks, "current", lambda self: {"app": "me"})          # open in the Song editor
    assert ex.try_import(tmp_path) == "skipped" and not sl.path(tmp_path).exists()
    monkeypatch.setattr(shared.Locks, "current", lambda self: None)
    assert ex.try_import(tmp_path) == "skipped"
    assert sl.summary(tmp_path)["questions"] == 1
    assert json.loads(marker.read_text())["why"] == "x.pro"                           # still says where they came from


def test_the_library_shows_answers_and_plays_a_songs_questions(tmp_path, monkeypatch):
    import io
    import threading
    import urllib.error
    import urllib.parse
    import urllib.request
    import wave
    from http.server import ThreadingHTTPServer
    from bridgework import app
    from tests.test_edited_download import BPM, SECS, _clip, _set as als, _track, _wav
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    f = tmp_path / "Library" / "Song-Artist-C-132.00bpm"
    stems = ["Click Track", "Guide", "Piano", "BGVS"]
    for n in stems:
        _wav(f / "MultiTracks" / f"{n}.wav")
    als(f / "MultiTrack.als", [_track(n, [_clip(0, SECS, n, f"MultiTracks/{n}.wav", warped=False, loop=(0, SECS))])
                               for n in stems],
        [(0, "Count Off"), (4, "Verse 1"), (36, "Verse 2"), (68, "Chorus"), (100, "Tag"), (116, " ")])
    song = si.read_multitracks(f)
    save(song, _mine())
    sl.look(song, load(song), _set(two="VERSE 1", pairs=True), "x.pro")
    server = ThreadingHTTPServer(("127.0.0.1", 0), app.make_handler({"root": tmp_path}))
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def call(path, body=None):
        req = urllib.request.Request(f"http://127.0.0.1:{server.server_address[1]}{path}",
                                     data=None if body is None else json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req) as r:
            return r.read()
    q = "?folder=" + urllib.parse.quote(f.name)
    try:
        got = json.loads(call("/api/library/questions" + q))
        words, slides = got["questions"]
        assert (words["from"], words["to"]) == (36, 68) and got["bpm"] == BPM
        assert [c["text"] for c in words["mine"]["show"]] == TWO and [c["timed"] for c in slides["mine"]["show"]] == [False] * 4
        assert [c["at"] for c in slides["set"]["show"]] == [4.0, 12.0]
        assert got["audio"] == ["BGVS.wav", "Guide.wav", "Piano.wav"]               # voices, the guide, a tune; no click
        with wave.open(io.BytesIO(call("/api/library/clip" + q + "&file=Piano.wav&from=2&to=5"))) as w:
            assert w.getnframes() == 3 * w.getframerate()
        with pytest.raises(urllib.error.HTTPError):
            call("/api/library/clip" + q + "&file=../MultiTrack.als&from=0&to=1")
        assert json.loads(call("/api/library/song" + q))["set_lyrics"]["questions"] == 2
        done = json.loads(call("/api/library/answer", {"folder": f.name, "answers": {"words-2": "set", "slides": "mine"}}))
        assert done["questions"] == [] and done["to_tap"] and done["undo"] and done["song"]["set_lyrics"]["questions"] == 0
        back = json.loads(call("/api/library/answer-undo", {"folder": f.name}))
        assert len(back["questions"]) == 2
    finally:
        server.shutdown()


def test_a_song_with_some_words_untimed_isnt_ready(tmp_path):
    from bridgework import app
    song = _song(tmp_path)
    save(song, _mine({"blocks": {"TAG": {"offsets": [0.0, 8.0], "section": "4"}}}))
    assert app.setup_state(tmp_path, True)["text"] == "Some lyric timing not tapped"


# --- words sung again inside one section

def _steps(song, text, i=3, version="Default"):
    from bridgework import lyric_text as lt
    n, a, b = si.source_sections(song)[i]
    st = lt.steps(song, text, [si.Placement(n, a, b, 0.0)], version)
    return [(s.time, s.slide) for s in st if s.block], lt.arrangement_sections(st, text, version)


def test_a_repeat_shows_its_slides_again_with_cues_of_its_own(tmp_path):
    song, text = _song(tmp_path), _set()
    text.timing["again"] = {"3": [{"beats": 16.0}]}
    assert _steps(song, text) == ([(0.25, 0), (8.0, 1), (16.0, 0), (24.0, 1)], [None, "CHORUS", "CHORUS", None])
    text.timing["again"] = {"3": [{"beats": 16.0, "slides": [1]}]}                # only its last line comes again
    assert _steps(song, text) == ([(0.25, 0), (8.0, 1), (24.0, 1)], [None, "CHORUS", ("CHORUS", (1,)), None])
    text.timing["again"] = {"3": [{"beats": 28.0}]}                              # past the section's end: left out
    assert _steps(song, text) == ([(0.25, 0), (8.0, 1), (28.0, 0)], [None, "CHORUS", ("CHORUS", (0,)), None])
    text.timing["again"] = {"3": [{"beats": 16.0}]}
    chorus = next(b for b in text.blocks if b.name == "CHORUS")
    chorus.slides["Wide"] = ["\n".join(CHO)]
    assert _steps(song, text, version="Wide") == ([(0.25, 0), (16.0, 0)], [None, "CHORUS", "CHORUS", None])
    chorus.slides["Wide"] = ["sing a", "song sing", "it twice"]                  # cues of its own
    text.timing["own"] = {"Wide": {"CHORUS": {"offsets": [0.0, 4.0, 12.0], "section": "3"}}}
    assert [t for t, _ in _steps(song, text, version="Wide")[0]] == [0.25, 4.0, 12.0, 16.0, 20.0, 28.0]


@pytest.mark.parametrize("first, offs, out", [
    ([4.5], [12.5], {"beats": 8.0}), ([0, 8, 12], [16, 24.5, 28], {"beats": 16}), ([0, 8, 12], [None, 24, 28], {"beats": 16, "slides": [1, 2]}),
    ([0, 8, 12], [16, 20, 22], None), ([0, None], [None, 9], None)])
def test_a_second_time_through_is_the_first_one_later(first, offs, out):
    assert ex._again(first, offs) == out


def test_a_repeat_comes_into_lyrics_that_are_already_timed(tmp_path):
    song, theirs = _song(tmp_path), _set()
    theirs.timing["again"] = {"3": [{"beats": 16.0}]}
    timed = lambda: _mine({"blocks": json.loads(json.dumps(_set().timing["blocks"]))})
    text, qs = _look(song, timed(), theirs)
    assert text.timing["again"] == {"3": [{"beats": 16.0}]} and qs == []
    assert text.timing["blocks"] == timed().timing["blocks"]                      # nothing else changed
    text.timing["again"]["3"] = []                                               # taken off: not brought back
    assert _look(song, text, theirs)[0].timing["again"] == {"3": []}
    mine = timed()
    mine.timing["blocks"]["CHORUS"]["offsets"] = [0.0, 12.0]                       # timed another way here: left alone
    assert "again" not in _look(song, mine, theirs)[0].timing
    mine = timed()
    mine.blocks[2].slides["Default"] = ["other words", "altogether"]
    assert "again" not in _look(song, mine, theirs)[0].timing
