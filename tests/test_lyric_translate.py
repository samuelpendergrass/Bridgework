"""lyric_translate: a Spanish +LYRICS track lined up with the English one (words here are made up)."""
import json
import re
from pathlib import Path

import pytest

from bridgework import als, lyric_translate as lt
from bridgework import song_import as si


def track(tid, name, clips, group=-1):
    """A lyrics MIDI track: pointees to renumber, named clips (start, end, name) in its arrangement."""
    body = "\n".join(si._midi_clip(n, a, b, i) for i, (a, b, n) in enumerate(clips))
    return (f'<MidiTrack Id="{tid}"><Name><EffectiveName Value="{name}" /><UserName Value="{name}" />'
            f'<MemorizedFirstClipName Value="x" /></Name><TrackGroupId Value="{group}" />'
            f'<DeviceChain><Mixer><Volume><AutomationTarget Id="{tid * 10}" /></Volume></Mixer>'
            f'<MainSequencer><ClipTimeable><ArrangerAutomation><Events>{body}</Events></ArrangerAutomation>'
            f'</ClipTimeable></MainSequencer></DeviceChain></MidiTrack>')


def make_set(path: Path, tracks):
    als.write_als(path, '<Ableton><LiveSet><NextPointeeId Value="500" /><Tracks>' + "".join(tracks)
                  + '</Tracks></LiveSet></Ableton>')


ONE = [(8, 12, "alpha bravo"), (12, 16, ""), (16, 24, "charlie delta"), (40, 44, "alpha bravo"),
       (44, 52, "echo \\ foxtrot")]


@pytest.fixture
def song(tmp_path):
    make_set(tmp_path / "s.als", [
        track(1, "Sections", [(0, 8, "Verse")]),
        track(2, "Lyrics 2 Line +LYRICS", [(8, 16, "one two \\ three four")]),
        track(3, "Lyrics 1 Line +LYRICS", ONE),
    ])
    return tmp_path


def _has_mlx():
    try:
        import mlx_lm  # noqa: F401
        return True
    except ImportError:
        return False


class Fake:
    """Stands in for the model: upper-cases, and remembers what it was asked and what it was shown."""
    def __init__(self):
        self.asked, self.context = [], []

    def __call__(self, text, context=()):
        self.asked.append(text)
        self.context.append(list(context))
        return "ES " + text


def test_picks_the_one_line_track_and_reads_its_named_clips(song):
    xml = als.read_als(song / "s.als")
    t = lt.find_english_track(xml)
    assert t.name == "Lyrics 1 Line +LYRICS"
    rs = lt.regions(t.body(xml))
    assert [(r.start, r.end, r.text) for r in rs] == [(8, 12, "alpha bravo"), (16, 24, "charlie delta"),
                                                      (40, 44, "alpha bravo"), (44, 52, "echo \\ foxtrot")]   # the blank one is silence
    assert lt.unique_lines(rs) == ["alpha bravo", "charlie delta", "echo", "foxtrot"]
    assert lt.find_english_track(xml, "Lyrics 2 Line +LYRICS").name == "Lyrics 2 Line +LYRICS"
    with pytest.raises(KeyError, match="no MIDI track called 'nope'"):
        lt.find_english_track(xml, "nope")


def test_no_lyrics_track_says_so(tmp_path):
    make_set(tmp_path / "s.als", [track(1, "Sections", [(0, 8, "Verse")]),
                                  track(2, "Spanish +LYRICS", [(0, 8, "hola")])])
    with pytest.raises(KeyError, match="no \\+LYRICS track found"):
        lt.find_english_track(als.read_als(tmp_path / "s.als"))


def test_spanish_track_lines_up_with_the_english_one(song):
    fake = Fake()
    r = lt.convert(song / "s.als", song / "out.als", translate=fake)
    assert fake.asked == ["alpha bravo", "charlie delta", "echo", "foxtrot"]        # each line once, the repeat reused
    assert fake.context[0] == [] and fake.context[2] == [("alpha bravo", "ES alpha bravo"), ("charlie delta", "ES charlie delta")]
    assert (r.clips, r.missing) == (5, [])                                         # four with words and the blank one
    xml = als.read_als(r.out)
    spanish = als.find_track(xml, "Español +LYRICS", "MidiTrack")
    english = als.find_track(xml, "Lyrics 1 Line +LYRICS", "MidiTrack")
    assert spanish.start == english.end + len("\n\t\t\t")                          # right after the English track
    got = [(x.start, x.end, x.text) for x in lt.regions(spanish.body(xml), keep_blank=True)]
    assert got == [(8, 12, "ES alpha bravo"), (12, 16, ""), (16, 24, "ES charlie delta"), (40, 44, "ES alpha bravo"),
                   (44, 52, "ES echo \\ ES foxtrot")]                                # a two-line slide keeps its break
    assert "<MidiNoteEvent" not in spanish.body(xml)                                # no MIDI for ProPresenter to hear
    # the English track is byte for byte what it was
    assert english.body(xml) == als.find_track(als.read_als(song / "s.als"), "Lyrics 1 Line +LYRICS").body(
        als.read_als(song / "s.als"))
    # a new track: fresh track id and pointee ids, NextPointeeId moved on, memorized first clip name cleared
    ids = re.findall(r'<MidiTrack Id="(\d+)"', xml)
    assert len(ids) == len(set(ids)) == 4
    targets = re.findall(r'<AutomationTarget Id="(\d+)"', xml)
    assert len(targets) == len(set(targets)) == 4
    assert int(re.search(r'<NextPointeeId Value="(\d+)"', xml).group(1)) > max(int(t) for t in targets)
    assert '<MemorizedFirstClipName Value="" />' in spanish.body(xml)


def test_a_second_run_replaces_the_spanish_track(song):
    first = lt.convert(song / "s.als", song / "one.als", translate=Fake())
    second = lt.convert(first.out, song / "two.als", translate=lambda t, c=(): "NUEVO " + t)
    xml = als.read_als(second.out)
    assert [t.name for t in als.tracks(xml)].count("Español +LYRICS") == 1 and "Spanish +LYRICS" not in [t.name for t in als.tracks(xml)]
    assert lt.regions(als.find_track(xml, "Español +LYRICS").body(xml))[0].text == "NUEVO alpha bravo"


def test_worksheet_to_fill_in_and_build_from(song):
    ws = song / "ws.json"
    r = lt.convert(song / "s.als", export=ws, write=False)                           # nothing to translate with: only the sheet
    assert r.xml == "" and r.out is None
    data = json.loads(ws.read_text(encoding="utf-8"))
    assert data["format"] == 1 and data["track"] == "Lyrics 1 Line +LYRICS"
    assert data["lines"] == [{"en": "alpha bravo", "es": "", "times": 2}, {"en": "charlie delta", "es": "", "times": 1},
                             {"en": "echo", "es": "", "times": 1}, {"en": "foxtrot", "es": "", "times": 1}]
    for line, es in zip(data["lines"], ["uno dos", "tres", "", "cuatro"]):
        line["es"] = es
    ws.write_text(json.dumps(data), encoding="utf-8")
    r = lt.convert(song / "s.als", song / "out.als", worksheet_in=ws)
    assert r.clips == 4 and [m.text for m in r.missing] == ["echo \\ foxtrot"]     # a line with no Spanish: no clip, English shows
    xml = als.read_als(r.out)
    assert [x.text for x in lt.regions(als.find_track(xml, "Español +LYRICS").body(xml))] == ["uno dos", "tres", "uno dos"]


def test_a_worksheet_is_kept_and_the_model_fills_the_rest(song):
    ws = song / "ws.json"
    ws.write_text(json.dumps({"lines": [{"en": "alpha bravo", "es": "mío"}, {"en": "charlie delta", "es": ""}]}), encoding="utf-8")
    fake = Fake()
    r = lt.convert(song / "s.als", song / "out.als", worksheet_in=ws, translate=fake, export=song / "after.json")
    assert fake.asked == ["charlie delta", "echo", "foxtrot"]                       # the worksheet's own line is kept
    assert fake.context[0] == [("alpha bravo", "mío")]                              # ...and shown as context
    after = {x["en"]: x["es"] for x in json.loads((song / "after.json").read_text(encoding="utf-8"))["lines"]}
    assert after["alpha bravo"] == "mío" and after["charlie delta"] == "ES charlie delta"
    assert r.missing == []


def test_the_model_is_told_what_sundaybridge_tells_it():
    m = lt.MlxTranslator(glossary="Romans => Romanos\nnot a rule\nHigh Desert => High Desert")
    assert m.model == lt.DEFAULT_MODEL == "mlx-community/Qwen2.5-7B-Instruct-4bit"
    msgs = m.messages("now", [("a", "A"), ("b", "B"), ("c", "C"), ("d", "D")])
    assert msgs[0]["role"] == "system" and "Latin American Spanish" in msgs[0]["content"]
    assert "- Romans = Romanos" in msgs[0]["content"] and "- High Desert = High Desert" in msgs[0]["content"]
    assert [x["content"] for x in msgs[1:]] == ["b", "B", "c", "C", "d", "D", "now"]     # the last three pairs, then the line
    assert lt.clean_output('Spanish: «hola»\nnota') == "hola" and lt.clean_output("  adiós  ") == "adiós"


@pytest.mark.skipif(_has_mlx(), reason="mlx-lm is installed here")
def test_without_mlx_the_error_says_what_to_do():
    with pytest.raises(RuntimeError, match="pip install mlx-lm"):
        lt.MlxTranslator().load()


def test_capitals_come_back():
    assert lt.restore_case("Rejoice rejoice", "alégrense alégrense") == "Alégrense alégrense"
    assert lt.restore_case("that mourns in exile", "que lamenta") == "que lamenta"             # English starts lower: so does Spanish
    assert lt.restore_case("Praise the Lord \\ He is King", "alabado el señor \\ él es rey") == "Alabado el Señor \\ Él es Rey"
    assert lt.restore_case("Sing to Israel", "canta a israel") == "Canta a Israel"                # a name the English capitalizes
    assert "capital" in lt.SYSTEM_PROMPT


def test_table_to_have_checked(song):
    import csv as _csv
    tb = song / "check.csv"
    lt.convert(song / "s.als", song / "out.als", translate=Fake(), table=tb)
    rows = list(_csv.reader(open(tb, encoding="utf-8-sig", newline="")))
    assert rows[0] == ["English", "Español", "Times used", "First at beat"]
    assert rows[1] == ["alpha bravo", "ES alpha bravo", "2", "8"] and rows[3][:2] == ["echo", "ES echo"]
    assert len(rows) == 5


def test_chinese_in_the_output_is_caught(monkeypatch):
    assert lt.has_foreign_script("Pasaron los años y los季节变化") and not lt.has_foreign_script("¿Qué años, señor? Ñandú")
    assert "Never use Chinese" in lt.MlxTranslator().messages("x", [], strict=True)[0]["content"]
    assert "Never use Chinese" not in lt.MlxTranslator().messages("x", [])[0]["content"]
    replies = iter(["Pasaron los años y los季节变化", "Pasaron los años y las estaciones cambiaron"])

    class Tok:
        def apply_chat_template(self, msgs, **kw):
            return msgs[-1]["content"]

    import sys, types
    mod = types.ModuleType("mlx_lm")
    mod.generate = lambda *a, **k: next(replies)
    monkeypatch.setitem(sys.modules, "mlx_lm", mod)
    m = lt.MlxTranslator()
    m.mdl, m.tok = object(), Tok()
    assert m("Years went by and seasons changed") == "Pasaron los años y las estaciones cambiaron"
    replies = iter(["季节", "季节", "季节"])
    mod.generate = lambda *a, **k: next(replies)
    assert m("Years went by") == ""                                                   # never Spanish: left out, not mixed in


def test_the_model_installed_by_homebrew_runs_as_its_own_process(tmp_path, monkeypatch):
    import stat, sys
    from bridgework import spanish_engine as se
    # a stand-in for the Python inside Homebrew's mlx-lm: it runs the real worker against a fake mlx_lm
    (tmp_path / "mlx_lm.py").write_text(
        "def load(m):\n    class T:\n        def apply_chat_template(self, msgs, **kw):\n            return msgs[-1]['content']\n"
        "    return 'model', T()\n"
        "def generate(m, t, prompt, **kw):\n    print('noise on stdout')\n    return 'ES ' + prompt\n")
    python = tmp_path / "python"
    python.write_text(f"#!/bin/sh\nPYTHONPATH='{tmp_path}' exec '{sys.executable}' \"$@\"\n")
    python.chmod(python.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setattr(se, "homebrew_python", lambda: str(python))
    monkeypatch.setitem(sys.modules, "mlx_lm", None)                  # not importable in this process
    m = lt.MlxTranslator()
    assert m("grace") == "ES grace" and m.worker is not None
    assert m("mercy") == "ES mercy"
    m.close()
    assert m.worker is None


def test_the_model_counts_as_downloaded_only_when_complete(tmp_path, monkeypatch):
    from bridgework import spanish_engine as se
    monkeypatch.setenv("HF_HUB_CACHE", str(tmp_path))
    repo = tmp_path / ("models--" + se.MODEL.replace("/", "--"))
    snap = repo / "snapshots" / "abc"
    snap.mkdir(parents=True)
    (snap / "config.json").write_text("{}")
    assert not se.model_ready()
    (snap / "model.safetensors").write_bytes(b"x")
    assert se.model_ready()
    (repo / "blobs").mkdir()
    (repo / "blobs" / "y.incomplete").write_bytes(b"")
    assert not se.model_ready()
    monkeypatch.setattr(se, "apple_silicon", lambda: False)
    with pytest.raises(ValueError):
        se.install()
