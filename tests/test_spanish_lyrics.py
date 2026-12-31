"""Spanish lyrics kept with the song: storage, timing beside the English, published versions, review sheets."""
import re
from pathlib import Path

from bridgework import lyric_text as lt, song_import as si, spanish_lyrics as sl


def _song():
    secs = [si.Section("Count Off", 0), si.Section("Intro", 8), si.Section("Verse 1", 24), si.Section("Chorus", 40),
            si.Section("", 56)]
    return si.Song(Path("x"), "S", "C", 70, 4, [], secs, length=56)


def _text(spanish=None):
    v = lt.Block("VERSE 1", ["a", "b", "c", "d"], {"Default": ["a", "b", "c", "d"], "2 Line": ["a\nb", "c\nd"]})
    c = lt.Block("CHORUS", ["e", "f"], {"Default": ["e", "f"], "2 Line": ["e\nf"]})
    return lt.LyricText("t", [v, c], {"1": None, "2": "VERSE 1", "3": "CHORUS"}, True,
                        {"slides": {"2": [-1, 4, 8, 12], "3": [0, 8]}, "blank": {"1": 0}}, spanish=spanish or {})


def _sp(**sections):
    return {"slides": {name: [{"en": en, "es": es, "state": "published"} for en, es in pairs]
                       for name, pairs in sections.items()}}


def test_spanish_follows_the_english_times_one_line():
    song, text = _song(), _text(_sp(**{"VERSE 1": [("a", "A"), ("b", "B"), ("c", ""), ("d", "D")],
                                       "CHORUS": [("e", "E"), ("f", "F")]}))
    st = lt.steps(song, text, si.straight_through(song), "Default")
    es = sl.texts_for_steps(song, text, st, "Default")
    assert es == ["", "A", "B", "", "D", "E", "F", ""]
    clips = sl.song_clips(song, text, si.straight_through(song), "Default", 56)
    got = [(float(re.search(r'<CurrentStart Value="([^"]*)"', c).group(1)),
            float(re.search(r'<CurrentEnd Value="([^"]*)"', c).group(1)),
            re.search(r'<Name Value="([^"]*)"', c).group(1)) for c in clips]
    # each clip spans its English slide; "c" has no Spanish, so nothing plays there (B stops at c's time)
    assert got == [(23, 28, "A"), (28, 32, "B"), (36, 40, "D"), (40, 48, "E"), (48, 56, "F")]
    assert all("MidiNoteEvent" not in c for c in clips)          # nothing goes to ProPresenter


def test_two_line_spanish_pairs_like_the_english():
    song, text = _song(), _text(_sp(**{"VERSE 1": [("a", "A"), ("b", "B"), ("c", "C"), ("d", "")],
                                       "CHORUS": [("e", "E"), ("f", "F")]}))
    st = lt.steps(song, text, si.straight_through(song), "2 Line")
    # a 2-line slide shows Spanish only when every line of it has some
    assert sl.texts_for_steps(song, text, st, "2 Line") == ["", "A\nB", "", "E\nF", ""]


def test_layout_groups_by_first_line_when_reworded():
    b = lt.Block("V", [], {"Default": ["one", "two", "three"], "2 Line": ["one\nTWO!", "three"]})
    assert lt.layout_groups(b, "2 Line") == [[0, 1], [2]]
    b = lt.Block("V", [], {"Default": ["a", "b", "c", "d"], "2 Line": ["a\nb", "c\nd"]})
    assert lt.layout_groups(b, "2 Line") == [[0, 1], [2, 3]]


def test_spanish_stays_with_its_english_when_slides_move():
    text = _text(_sp(**{"VERSE 1": [("a", "A"), ("b", "B"), ("c", "C"), ("d", "D")]}))
    text.blocks[0].slides["Default"] = ["new", "a", "c", "d"]        # one added at the top, "b" taken out
    got = sl.realign(text)["slides"]["VERSE 1"]
    assert [e["es"] for e in got] == ["", "A", "C", "D"]
    assert [e["en"] for e in got] == ["new", "a", "c", "d"]


def test_saved_and_loaded_with_the_lyrics(tmp_path):
    song = si.Song(tmp_path, "S", "C", 70, 4, [], [si.Section("Verse 1", 0), si.Section("", 16)], length=16)
    text = _text(_sp(**{"VERSE 1": [("a", "A"), ("b", "B"), ("c", ""), ("d", "")]}))
    text.spanish["source"] = "Published: test"
    lt.save(song, text)
    back = lt.load(song)
    assert back.spanish["source"] == "Published: test"
    assert [e["es"] for e in back.spanish["slides"]["VERSE 1"]] == ["A", "B", "", ""]
    assert sl.status(back)["filled"] == 2 and sl.status(back)["published"] == 2
    # new English from Planning Center keeps the Spanish beside the lines that stayed
    lt.save(song, lt.import_blocks(song, [lt.Block("VERSE 1", ["a", "b"], {"Default": ["a", "b"], "2 Line": ["a\nb"]})],
                                   "pc", force=True))
    assert [e["es"] for e in lt.load(song).spanish["slides"]["VERSE 1"]] == ["A", "B"]


def test_published_song_matched_by_section_name():
    text = _text()
    text.blocks[1].slides["Default"] = ["We lift our eyes", "Faithful and true, our God forever"]
    text.blocks[1].lines = list(text.blocks[1].slides["Default"])
    found = sl.blocks_from_text("Verso 1\nUno\nDos\nTres\nCuatro\n\nCoro\nAlzamos la mirada\nFiel y verdadero,\nnuestro Dios por siempre\n")
    assert [b.name for b, _ in found] == ["VERSE 1", "CHORUS"]
    m = sl.match_published(text, found)
    assert m["slides"]["VERSE 1"] == ["Uno", "Dos", "Tres", "Cuatro"]
    assert len(m["slides"]["CHORUS"]) == 2 and m["check"]["CHORUS"]        # 3 lines onto 2 slides: joined, to check
    assert m["slides"]["CHORUS"] == ["Alzamos la mirada", "Fiel y verdadero, nuestro Dios por siempre"]
    sp = sl.apply_match(text, m, "Published: pasted")
    assert sp["slides"]["CHORUS"][1] == {"en": "Faithful and true, our God forever",
                                         "es": "Fiel y verdadero, nuestro Dios por siempre", "state": "published", "split": True}


def test_fit_lines_splits_at_a_comma():
    xs, changed = sl.fit_lines(["Eres mi Dios, mi Rey", "Te alabaré"], 3)
    assert xs == ["Eres mi Dios,", "mi Rey", "Te alabaré"] and changed == [0, 1]


def test_review_sheet_round_trip():
    text = _text(_sp(**{"VERSE 1": [("a", "A"), ("b", "B"), ("c", ""), ("d", "")]}))
    text.spanish["slides"]["VERSE 1"][1]["state"] = "translated"
    sheet = sl.review_csv(text)
    rows = sl.review_rows(text)
    assert [r["Español"] for r in rows][:4] == ["A", "B", "", ""] and rows[1]["OK"] == ""
    edited = sheet.replace(",b,B,,", ",b,Be,x,").replace(",c,,,", ",c,Ce,x,")
    sp, changed, checked = sl.read_review(text, edited, by="Ana")
    got = sp["slides"]["VERSE 1"]
    assert got[1]["es"] == "Be" and got[1]["state"] == "checked" and got[1]["by"] == "Ana"
    assert got[2]["es"] == "Ce" and got[2]["state"] == "checked"
    assert got[0]["state"] == "published"
    assert changed == 2 and checked == 2


def test_service_spanish_clips_sit_on_the_english_cues(tmp_path):
    from types import SimpleNamespace
    from bridgework import service
    secs = [si.Section("Count Off", 0), si.Section("Intro", 8), si.Section("Verse 1", 24), si.Section("Chorus", 40),
            si.Section("", 56)]
    song = si.Song(tmp_path, "S", "C", 70, 4, [], secs, length=56)
    lt.save(song, _text(_sp(**{"VERSE 1": [("a", "A"), ("b", "B"), ("c", "C"), ("d", "D")],
                               "CHORUS": [("e", "E"), ("f", "")]})))
    ps = SimpleNamespace(song=song, placements=si.straight_through(song), start=100.0)
    lay = SimpleNamespace(songs=[ps])
    st = lt.steps(song, lt.load(song), ps.placements, "Default")
    per_song = [lt.as_cues(st, "Default")]
    clips = service.spanish_for(lay, "Default", per_song, {0: 156.0})
    starts = [float(re.search(r'<CurrentStart Value="([^"]*)"', c).group(1)) for c in clips]
    names = [re.search(r'<Name Value="([^"]*)"', c).group(1) for c in clips]
    assert names == ["A", "B", "C", "D", "E"] and starts == [123, 128, 132, 136, 140]


def test_song_set_spanish_track_updated_in_place(tmp_path, monkeypatch):
    from bridgework import als, cli, song_lyrics
    song = si.Song(tmp_path, "Song", "C", 70, 4, [], [si.Section("Verse 1", 0), si.Section("", 16)], length=16)
    monkeypatch.setattr(si, "read_multitracks", lambda folder, *a: song)
    monkeypatch.setattr(cli, "_lyric_clips", lambda s, p, arr, out, quiet=False: {
        "Default": [song_lyrics.note_clip(0, 16, "a", 19, 1, 0)], "Spanish": [si._midi_clip("uno", 0, 16, 0)]})

    def track(tid, name, clip):
        return (f'<MidiTrack Id="{tid}"><Name><EffectiveName Value="{name}" /></Name>'
                f'<ArrangerAutomation><Events>{clip}</Events></ArrangerAutomation></MidiTrack>')
    xml = ("<Ableton><Tracks>" + track(3, "Lyrics 1 Line +LYRICS", '<MidiClip Id="0" Time="0"><Name Value="old" /></MidiClip>')
           + track(4, sl.NAME, '<MidiClip Id="0" Time="0"><Name Value="viejo" /></MidiClip>') + "</Tracks></Ableton>")
    (tmp_path / si.OUTPUT_FOLDER).mkdir()
    als.write_als(tmp_path / si.OUTPUT_FOLDER / "Song.als", xml)
    target, note = cli.update_song_lyrics(tmp_path)
    got = als.read_als(target)
    assert "Spanish" in note and "uno" in got and "viejo" not in got
    assert sl.NAME in [t.name for t in als.tracks(got)] and "Spanish +LYRICS" not in got      # an old set's track takes the new name


def test_service_sheet_round_trip(tmp_path, monkeypatch):
    from bridgework import app, shared
    folders = []
    for name in ("One", "Two"):
        f = tmp_path / "Library" / name
        f.mkdir(parents=True)
        song = si.Song(f, name, "C", 70, 4, [], [si.Section("Verse 1", 0), si.Section("", 16)], length=16)
        lt.save(song, _text(_sp(**{"VERSE 1": [("a", name + " A"), ("b", ""), ("c", ""), ("d", "")]})))
        folders.append((name, f, song))
    songs = {str(f): s for _, f, s in folders}
    monkeypatch.setattr(si, "read_multitracks", lambda f, *a, **k: songs[str(f)])
    monkeypatch.setattr(app, "service_song_folders", lambda root, st, plan: ([(n, f) for n, f, _ in folders], [], tmp_path / "Svc"))
    got = app.spanish_service_sheet(tmp_path, "st", "p")
    sheet = Path(got["wrote"]).read_text(encoding="utf-8")
    assert got["songs"] == 2 and sheet.splitlines()[0].lstrip("\ufeff").startswith("Song,Section,Slide")
    edited = sheet.replace("Two,VERSE 1,2,b,,,", "Two,VERSE 1,2,b,Dos be,x,")
    # Two is open in the Song editor on this Mac: left alone
    shared.Locks(folders[1][1] / si.OUTPUT_FOLDER).acquire("someone")
    r = app.spanish_service_checked(tmp_path, "st", "p", edited, "Ana")
    assert r["songs"] == [] and "open in the Song editor" in r["notes"][0]
    (folders[1][1] / si.OUTPUT_FOLDER / "editing.json").unlink()
    r = app.spanish_service_checked(tmp_path, "st", "p", edited, "Ana")
    assert r["songs"] == ["Two"] and r["checked"] == 1
    e = lt.load(folders[1][2]).spanish["slides"]["VERSE 1"][1]
    assert e["es"] == "Dos be" and e["state"] == "checked" and e["by"] == "Ana"
    # the song's own Load checked sheet takes just its rows from a service sheet
    sp, changed, checked = sl.read_review(lt.load(folders[0][2]), edited, song="One")
    assert changed == 0 and sp["slides"]["VERSE 1"][0]["es"] == "One A"


def test_listen_gets_each_slide_on_its_beat(monkeypatch):
    from types import SimpleNamespace as NS
    from bridgework import service, song_lyrics
    song, text = _song(), _text()
    monkeypatch.setattr(lt, "load", lambda s: text)
    monkeypatch.setattr(song_lyrics, "load", lambda s: [])
    ps = service.PlacedSong(NS(title="S"), song, si.straight_through(song), 0.0, 0)
    v, placed = service.song_cues(ps, "Default")
    got = [(round(pc.time, 2), pc.cue.text) for pc in placed]
    assert [t for _, t in got if t] == ["a", "b", "c", "d", "e", "f"]
    assert got == sorted(got, key=lambda x: x[0])


def test_a_section_switched_off_shows_no_lyrics(monkeypatch):
    from types import SimpleNamespace as NS
    from bridgework import service, song_lyrics
    song, text = _song(), _text()
    monkeypatch.setattr(lt, "load", lambda s: text)
    monkeypatch.setattr(song_lyrics, "load", lambda s: [])
    ps = service.PlacedSong(NS(title="S", id="7"), song, si.straight_through(song), 0.0, 0)
    placed = service.song_cues(ps, "Default")[1]
    got = service.song_cues(ps, "Default", {"7": ["Chorus#1"]})[1]
    words = [pc.cue.text for pc in got]
    assert "e" not in words and "f" not in words and "a" in words
    # the chorus starts on a blank, so "d" doesn't stay up through it
    at40 = [pc for pc in got if pc.time >= 39]
    assert at40 and not at40[0].cue.text.strip()
    assert [pc.time for pc in service.song_cues(ps, "Default", {"8": ["Chorus#1"]})[1]] == [pc.time for pc in placed]


def test_fit_words_follows_the_english_when_lines_break_differently():
    english = ["Your love never fails", "it never gives up", "it never runs out on me"]
    spanish = ["Tu amor nunca falla, nunca se rinde,", "nunca se acaba en mí"]
    xs, check = sl.fit_words(spanish, english)
    assert xs == ["Tu amor nunca falla,", "nunca se rinde,", "nunca se acaba en mí"]
    assert check == [0, 1]                         # broken inside a Spanish line (at its commas)
    xs, check = sl.fit_words(["Uno dos", "tres cuatro"], ["one two", "three four"])
    assert xs == ["Uno dos", "tres cuatro"] and check == []


def test_songselect_credits_are_left_out():
    found = sl.blocks_from_text("Mi Canción\n\nVerso 1\nUno dos\nTres\n\nCCLI Song # 123\n© 2020 Alguien\nLicencia CCLI # 9\n")
    assert [(b.name, b.lines) for b, _ in found] == [("VERSE 1", ["Uno dos", "Tres"])]


def test_pdf_needs_a_mac(monkeypatch):
    import sys, pytest
    monkeypatch.setattr(sys, "platform", "linux")
    with pytest.raises(ValueError, match="Mac"):
        sl.pdf_text(b"%PDF-1.4")


def test_lyrics_nudged_by_eighths():
    from types import SimpleNamespace as NS
    from bridgework import production, service, song_lyrics
    cue = song_lyrics.Cue(-1, 0.0, "V", "", 0, "a")
    placed = [song_lyrics.PlacedCue(4.0, cue), song_lyrics.PlacedCue(0.5, cue)]
    assert [pc.time for pc in service.shift_cues(placed, 0.5)] == [4.5, 1.0]
    assert [pc.time for pc in service.shift_cues(placed, -1.0)] == [3.0, 0.25]     # never before the song starts
    assert service.shift_cues(placed, 0) is placed
    assert production.clean_shifts({"7": 0.74, "8": 0, "9": "x", "10": 40}) == {"7": 0.5, "10": 8.0}

# what the local model would give back for each Spanish line (close, never word for word)
BACK = {
    "Eres la luz de la mañana": "You are the light of the morning",
    "Eres el canto en la noche": "You are the song in the night",
    "Cada paso que doy, estás conmigo": "Every step I take, You are with me",
    "Me guardas cerca de Ti": "You hold me close to You",
    "Alzamos la mirada a Ti": "We lift our gaze to You",
    "Fiel y verdadero": "Faithful and true",
    "Tu amor nos guía a casa": "Your love guides us home",
    "Por siempre somos Tuyos": "Forever we are Yours",
    "Por siempre, por siempre": "Forever, forever",
    "Somos Tuyos": "We are Yours",
}


def _english_song():
    v = lt.Block("VERSE 1", [], {"Default": ["You are the light in the morning", "You are the song in the night",
                                            "Every step I take You are with me", "Holding me close in Your sight"], "2 Line": []})
    c = lt.Block("CHORUS 1", [], {"Default": ["We lift our eyes to You", "Faithful and true", "Your love will lead us home",
                                             "Forever we are Yours"], "2 Line": []})
    t = lt.Block("TAG", [], {"Default": ["Forever, forever", "We are Yours"], "2 Line": []})
    return lt.LyricText("t", [v, c, t], {"2": "VERSE 1", "3": "CHORUS 1", "4": "TAG"}, True, {})


def test_meaning_pairs_sections_whose_names_differ():
    text = _english_song()
    # the published song calls them something else, and puts the tag first
    found = sl.blocks_from_text("Final\nPor siempre, por siempre\nSomos Tuyos\n\nEstrofa\nEres la luz de la mañana\n"
                                "Eres el canto en la noche\nCada paso que doy, estás conmigo\nMe guardas cerca de Ti\n\n"
                                "Coro\nAlzamos la mirada a Ti\nFiel y verdadero\nTu amor nos guía a casa\nPor siempre somos Tuyos\n")
    names = sl.match_published(text, found)                 # by name alone it can't tell: it goes wrong
    assert "TAG" not in names["slides"] or names["slides"]["TAG"][0] != "Por siempre, por siempre"
    m = sl.match_published(text, found, BACK)
    assert m["meaning"] and m["slides"]["VERSE 1"][0] == "Eres la luz de la mañana"
    assert m["slides"]["CHORUS 1"] == ["Alzamos la mirada a Ti", "Fiel y verdadero", "Tu amor nos guía a casa", "Por siempre somos Tuyos"]
    assert m["slides"]["TAG"] == ["Por siempre, por siempre", "Somos Tuyos"]
    assert not m["check"]["VERSE 1"] and "alike" in m["rows"][0]["what"]


def test_meaning_cuts_a_song_with_no_section_names_into_sections():
    text = _english_song()
    lines = [k for k in BACK if k not in ("Por siempre, por siempre", "Somos Tuyos")][:8] + ["Por siempre, por siempre", "Somos Tuyos"]
    m = sl.match_published(text, sl.blocks_from_text("\n".join(lines)), BACK)
    assert m["slides"]["VERSE 1"][3] == "Me guardas cerca de Ti"
    assert m["slides"]["CHORUS 1"][0] == "Alzamos la mirada a Ti" and m["slides"]["TAG"][1] == "Somos Tuyos"


def test_meaning_places_lines_on_slides_the_english_breaks_differently():
    eng = ["You are the light in the morning, the song in the night", "Every step I take", "You are with me"]
    got = sl.fit_by_meaning(["Eres la luz de la mañana", "Eres el canto en la noche", "Cada paso que doy, estás conmigo"],
                            BACK, eng)
    got = sl.fit_by_meaning(["Eres la luz de la mañana", "Eres el canto en la noche", "Cada paso que doy,", "estás conmigo"],
                            dict(BACK, **{"Cada paso que doy,": "Every step I take,", "estás conmigo": "You are with me"}), eng)
    assert got[0] == ["Eres la luz de la mañana Eres el canto en la noche", "Cada paso que doy,", "estás conmigo"]
    assert min(got[1]) > sl.SURE


def test_meaning_marks_a_slide_it_cannot_match():
    text = _english_song()
    found = sl.blocks_from_text("Estrofa\nEres la luz de la mañana\nEres el canto en la noche\nCada paso que doy, estás conmigo\n"
                                "Algo que no tiene nada que ver\n")
    m = sl.match_published(text, found, dict(BACK, **{"Algo que no tiene nada que ver": "Something with nothing to do with it"}))
    assert m["check"]["VERSE 1"] == [3]


def test_sheets_sent_before_the_rename_and_typed_headings_still_load():
    text = _text(_sp(**{"VERSE 1": [("a", "A"), ("b", ""), ("c", ""), ("d", "")]}))
    sheet = sl.review_csv(text)
    assert sheet.splitlines()[0].lstrip("\ufeff") == "Section,Slide,English,Español,OK,Notes"
    for head in ("Spanish", "Espanol", " español "):
        old = sheet.replace(",Español,", f",{head},", 1).replace(",b,,,", ",b,Be,x,")
        sp, changed, checked = sl.read_review(text, old, by="Ana")
        assert sp["slides"]["VERSE 1"][1]["es"] == "Be" and changed == 1 and checked == 1
