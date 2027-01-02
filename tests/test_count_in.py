"""A count into one part of an arrangement ("Chorus, 2, 3, 4"), or into later bars of it: laid over the Guide, in the bar before."""
import array
import wave

from bridgework import arrange, editor, made, song_import as si

CUES = {"Intro": 1000, "Verse": 2000, "Chorus": 3000, "Tag": 4000, **{str(k): 10000 + 1000 * k for k in range(1, 10)}}


def _wav(f, level, seconds=0.1):
    f.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(f), "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(made.RATE)
        w.writeframes(array.array("h", [level] * int(made.RATE * seconds)).tobytes())


def _song(tmp, cues=CUES, **more):
    cfg, lib = tmp / "Config", tmp / "Library"
    lib.mkdir(exist_ok=True)
    for name, level in cues.items():
        _wav(cfg / "Guide" / made.DEFAULT_VOICE / f"English Female - {name}.wav", level)
    spec = {"title": "T", "bpm": 120, "meter": "4/4", "count_in": 1,
            "sections": [{"name": "Intro", "bars": 2}, {"name": "Verse", "bars": 4}, {"name": "Chorus", "bars": 4}], **more}
    return made.create(lib, cfg, spec)[0], cfg


def _count(name, *bars, by="full", **more):
    """`bars`: 3 is the start of bar 3, (3, 4) its beat 4."""
    return {"name": name, "count": {"at": [list(b) if isinstance(b, tuple) else [b, 1] for b in bars or (1,)], "by": by}, **more}


def _heard(f, cfg, seq):
    """What the Guide says through the arrangement: [(beat, level)], and its clips."""
    made.ensure_cue_guide(si.read_multitracks(f), cfg, [seq])
    song = si.read_multitracks(f)
    regions = si.stem_regions("Guide", arrange.place(song, seq)[0], song.numerator)
    assert all(a.dst_end <= b.dst_start + 1e-6 for a, b in zip(regions, regions[1:]))
    with wave.open(str(f / "MultiTracks" / made.guide_stem(song).file)) as w:
        sound, rate = array.array("h", w.readframes(w.getnframes())), w.getframerate()
    out, k = [], 0
    while k * 0.5 < regions[-1].dst_end:
        t = k * 0.5
        r = next((r for r in regions if r.dst_start - 1e-6 <= t < r.dst_end - 1e-6), None)
        i = int((r.src_start + t - r.dst_start) * 60 / song.bpm * rate) + 200 if r else len(sound)
        if i < len(sound) and sound[i]:
            out.append((t, round(sound[i] / 1000) * 1000))
        k += 1
    return out


def _between(heard, a, b):
    return [(t - a, v) for t, v in heard if a <= t < b]


def test_one_section_is_counted_in_and_the_rest_of_the_guide_stays(tmp_path):
    f, cfg = _song(tmp_path)
    plain = _heard(f, cfg, ["Intro", "Verse", "Chorus"])
    got = _heard(f, cfg, ["Intro", "Verse", _count("Chorus")])
    at = 4 + 8 + 16
    assert _between(got, at - 4, at) == [(0, 3000), (1, 12000), (2, 13000), (3, 14000)]           # Chorus, 2, 3, 4
    assert [x for x in got if not at - 4 <= x[0] < at] == [x for x in plain if not at - 4 <= x[0] < at]


def test_it_counts_as_the_meter_does(tmp_path):
    f, cfg = _song(tmp_path, meter="6/8", bpm=180)
    at = 3 + 6 + 12
    seq = lambda by: ["Intro", "Verse", _count("Chorus", by=by)]
    assert _between(_heard(f, cfg, seq("3+3")), at - 3, at) == [(0, 3000), (1.5, 12000)]
    assert [v for _, v in _between(_heard(f, cfg, seq("full")), at - 3, at)] == [3000, 12000, 13000, 14000, 15000, 16000]
    assert arrange.place(si.read_multitracks(f), seq("2+2"))[0][-1].counts[0]["by"] == "3+3"      # not a way to split 6/8: its usual one


def test_it_moves_and_copies_with_its_section_and_shares_one_recording(tmp_path):
    f, cfg = _song(tmp_path)
    got = _heard(f, cfg, ["Intro", _count("Chorus"), "Verse", _count("Chorus")])
    for at in (12, 44):
        assert _between(got, at - 4, at) == [(0, 3000), (1, 12000), (2, 13000), (3, 14000)]
    slots = dict(si.read_multitracks(f).cue_slots)
    assert list(slots) == ["count|full|4|chorus"]
    _heard(f, cfg, ["Intro", _count("Verse"), {"name": "Tag", "audio": 3}])                       # more are added after it: it stays put
    after = si.read_multitracks(f).cue_slots
    assert {k: after[k] for k in slots} == slots and set(after) == {*slots, "tag", "count|full|4|verse"}


def test_first_short_and_odd_bars_before_it(tmp_path):
    f, cfg = _song(tmp_path, sections=[{"name": "Intro", "bars": 2}, {"name": "Verse", "bars": 2, "beats": 2}, {"name": "Chorus", "bars": 4}])
    assert _between(_heard(f, cfg, [_count("Chorus"), "Verse"]), 0, 4) == [(0, 3000), (1, 12000), (2, 13000), (3, 14000)]      # over the song's count-in
    got = _heard(f, cfg, ["Intro", "Verse", _count("Chorus")])                                    # a 2/4 bar leads into it
    assert _between(got, 16, 18) == [(0, 3000), (1, 12000)]
    f2, cfg = _song(tmp_path, title="No count", count_in=0)
    assert arrange.place(si.read_multitracks(f2), [_count("Verse"), "Chorus"])[0][0].counts == []  # nothing before it
    assert arrange.place(si.read_multitracks(f2), ["Chorus", _count("Verse")])[0][1].counts


def test_later_bars_count_from_one_and_ones_it_doesnt_have_are_left_out(tmp_path):
    f, cfg = _song(tmp_path)
    got = _heard(f, cfg, ["Intro", _count("Verse", 1, 3, 9), "Chorus"])
    assert _between(got, 8, 12) == [(0, 2000), (1, 12000), (2, 13000), (3, 14000)]
    assert _between(got, 16, 20) == [(0, 11000), (1, 12000), (2, 13000), (3, 14000)]
    assert _between(got, 24, 28) == [(0, 3000)] and len(got) == len(_between(got, 0, 8)) + 9      # the next part is called as before


def test_a_count_to_a_beat_inside_a_bar_says_the_beats_they_are(tmp_path):
    f, cfg = _song(tmp_path)
    got = _heard(f, cfg, ["Intro", _count("Verse", (1, 3), (3, 4)), "Chorus"])
    assert _between(got, 8, 15) == [(0, 2000), (1, 12000), (2, 13000), (3, 14000), (4, 11000), (5, 12000)]                 # Verse 2 3 4, 1 2, in on 3
    assert [v for _, v in _between(got, 16, 24)] == [11000, 12000, 13000, 14000, 11000, 12000, 13000]                      # 1 2 3 4, 1 2 3, in on 4
    got = _heard(f, cfg, ["Intro", _count("Verse", (4, 4)), _count("Chorus", cue=-1)])
    assert [v for _, v in _between(got, 20, 28)] == [11000, 12000, 13000, 14000] * 2                                       # the next part counts too
    got = _heard(f, cfg, ["Intro", _count("Verse", (4, 4)), "Chorus"])
    assert [v for _, v in _between(got, 20, 28)] == [11000, 12000, 13000, 14000, 3000, 12000, 13000]                       # the last bar still calls the chorus
    L = editor.arrangement_layout(si.read_multitracks(f), ["Intro", _count("Verse", (4, 4)), "Chorus"])
    assert L["blocks"][2]["counts"][0]["says"] == "1, 2, 3, 4, Chorus, 2, 3"
    f, cfg = _song(tmp_path, title="Six", meter="6/8", bpm=180)
    got = _heard(f, cfg, ["Intro", _count("Verse", (2, 4), by="3+3"), "Chorus"])
    assert _between(got, 9, 15) == [(0, 11000), (1.5, 12000), (3, 11000)]                                                   # 1, 2, 1, in on the second pulse


def test_no_name_to_call_or_no_numbers(tmp_path):
    f, cfg = _song(tmp_path)
    got = _heard(f, cfg, ["Intro", "Verse", _count("Chorus", cue=-1)])
    assert [v for _, v in _between(got, 24, 28)] == [11000, 12000, 13000, 14000]                  # Guide cue: None
    assert [v for _, v in _between(_heard(f, cfg, ["Intro", "Verse", _count("Vamp", audio=3)]), 24, 28)][0] == 11000
    other = tmp_path / "b"
    other.mkdir()
    f, cfg = _song(other, cues={"Chorus": 3000, "1": 11000, "2": 12000})
    seq = ["Intro", "Verse", _count("Chorus")]
    assert _heard(f, cfg, seq) == _heard(f, cfg, ["Intro", "Verse", "Chorus"])                    # the Guide stays as it was
    assert any("numbers" in n for n in made.ensure_cue_guide(si.read_multitracks(f), cfg, [seq]))
    assert editor.arrangement_layout(si.read_multitracks(f), seq)["blocks"][-1]["counts"][0]["ok"] is False


def test_it_is_saved_with_the_arrangement_and_the_page_plays_what_the_build_does(tmp_path):
    seq = [_count("Chorus", 3, 1), {"name": "Verse", "count": {"at": [[0, 1], [1, 0], [2], "x"], "by": "full"}}, {"name": "Verse", "count": {"at": [[1, 1]], "by": "x"}}]
    assert editor.clean_arrangements([{"name": "A", "sequence": seq}])[0]["sequence"] == [_count("Chorus", 1, 3), "Verse", "Verse"]
    f, cfg = _song(tmp_path)
    seq = ["Intro", "Verse", _count("Chorus")]
    made.ensure_cue_guide(si.read_multitracks(f), cfg, [seq])
    song = si.read_multitracks(f)
    L = editor.arrangement_layout(song, seq)
    assert L["blocks"][-1]["counts"][0]["says"] == "Chorus, 2, 3, 4"
    assert [(r["d0"], r["d1"], r["s0"]) for r in L["regions"]["guide"]] == \
        [(r.dst_start, r.dst_end, r.src_start) for r in si.stem_regions("Guide", arrange.place(song, seq)[0], 4)]


def test_a_count_an_older_bridgework_wrote_silent_is_made_again(tmp_path):
    from bridgework import shared
    f, cfg = _song(tmp_path)
    seq = ["Intro", "Verse", _count("Chorus")]
    want = _heard(f, cfg, seq)
    spec = made._cue_spec(f)
    spec.pop("counts")
    shared.write_json(f / si.OUTPUT_FOLDER / made.CUE_SPEC, {k: v for k, v in spec.items() if k != "format"})
    assert not si.read_multitracks(f).cue_slots
    assert _heard(f, cfg, seq) == want and made._cue_spec(f)["counts"]


def test_an_imported_song_keeps_its_own_guide_apart_from_the_count(tmp_path):
    """The download's Guide talking all the way through (level 500) is silent only while it counts."""
    from test_engine import _detected_song
    f = _detected_song(tmp_path)
    _wav(f / "MultiTracks" / "Guide.wav", 500, 60)
    _, cfg = _song(tmp_path)
    made.ensure_cue_guide(si.read_multitracks(f), cfg, [["Intro", _count("Chorus")]])
    song = si.read_multitracks(f)
    ps = arrange.place(song, ["Intro", _count("Chorus")])[0]
    at = ps[-1].dst_start
    r = si.stem_regions("Guide", ps, song.numerator)
    mine = [x for x in r if x.src_start >= song.length]
    assert [(x.dst_start, x.dst_end) for x in mine] == [(at - 4, at + si.COUNT_RING)]
    nxt = next(x for x in r if x.dst_start == at + si.COUNT_RING)
    assert nxt.src_start == ps[-1].src_start + si.COUNT_RING                                       # its own Guide goes on from there


def test_a_count_waits_while_another_mac_edits_the_song_and_goes_in_after(tmp_path):
    import json
    import threading
    import time
    import urllib.request
    from http.server import ThreadingHTTPServer
    from bridgework import shared
    f, _ = _song(tmp_path)
    lock = f / si.OUTPUT_FOLDER / shared.LOCK_FILE
    server = ThreadingHTTPServer(("127.0.0.1", 0), editor.make_handler(f))
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def layout(*bars):
        req = urllib.request.Request(f"http://127.0.0.1:{server.server_port}/api/arrangement/layout", method="POST",
                                     data=json.dumps({"sequence": ["Intro", "Verse", _count("Chorus", *bars)]}).encode(),
                                     headers={"Content-Type": "application/json", "X-Editor-Session": "me"})
        return json.loads(urllib.request.urlopen(req).read())

    def held_by(**who):
        shared.write_json(lock, {"session": "them", "beat": time.time(), "since": time.time(), "person": "Jess", "mac": "Booth Mac", **who})
    try:
        held_by(app="another", mac_id="another")
        got = layout(1)
        assert got["held"].startswith("Jess on Booth Mac") and not got["blocks"][-1]["counts"][0]["ok"]
        lock.unlink()
        got = layout(1)
        assert "held" not in got and got["blocks"][-1]["counts"][0]["ok"]
        rev = got["guide_rev"]
        held_by(app=shared.APP_ID)                                  # another window of this Mac's: nothing to wait for
        got = layout(1, 3)
        assert "held" not in got and all(c["ok"] for c in got["blocks"][-1]["counts"]) and got["guide_rev"] > rev
    finally:
        server.shutdown()


def test_full_is_counted_in_groups_when_the_cue_folder_has_no_recording_of_a_number(tmp_path):
    f, cfg = _song(tmp_path, {k: v for k, v in CUES.items() if k != "9"}, meter="9/8", full_count=True)
    seq = ["Intro", "Verse", _count("Chorus", 1, (2, 4))]
    got = _heard(f, cfg, seq)
    at = 2 * 4.5 + 4 * 4.5 + 4.5
    one, two, three = 11000, 12000, 13000
    bar = [(k * 0.5, v) for k, v in enumerate([3000, two, three, two, two, three, three, two, three])]      # Chorus 2 3, 2 2 3, 3 2 3
    assert _between(got, at - 4.5, at) == bar
    assert _between(got, at, at + 6) == [(0, one)] + bar[1:] + [(4.5, one), (5.0, two), (5.5, three)]       # on to beat 4 of bar 2
    song = si.read_multitracks(f)
    c = arrange.place(song, seq)[0][-1].counts[0]
    assert c["ok"] and c["grouped"] and c["says"] == "Chorus, 2, 3, 2, 2, 3, 3, 2, 3"
    # with a 9 added, it counts straight through
    _wav(cfg / "Guide" / made.DEFAULT_VOICE / "English Female - 9.wav", 19000)
    assert [v for _, v in _between(_heard(f, cfg, seq), at - 4.5, at)] == [3000] + [10000 + 1000 * k for k in range(2, 10)]


def test_a_count_with_no_recordings_to_say_it_is_never_called_ok(tmp_path):
    f, cfg = _song(tmp_path, {k: v for k, v in CUES.items() if k != "3"}, meter="9/8")
    seq = ["Intro", "Verse", _count("Chorus")]
    assert any("doesn't have the numbers" in n for n in made.ensure_cue_guide(si.read_multitracks(f), cfg, [seq]))
    assert not arrange.place(si.read_multitracks(f), seq)[0][-1].counts[0]["ok"]
