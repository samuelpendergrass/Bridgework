"""Some bars of an arrangement's part played from elsewhere in the song: "the first 4 bars of Pre-Chorus 2 for Pre-Chorus 1"."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from bridgework import arrange, custom_tracks, editor
from bridgework import song_import as si
from test_engine import _detected_song

NAMES = ["Intro", "Pre-Chorus 1", "Chorus", "Pre-Chorus 2", "Ending"]       # 8 bars each from beat 8, in 4/4
PRE1, PRE2 = 40, 104
SWAP = {"at": 0, "bars": 4, "audio": 4, "from": 0}


def _song():
    secs = [si.Section("Count In", 0)] + [si.Section(n, 8 + 32 * i) for i, n in enumerate(NAMES)] + [si.Section("", 168)]
    return si.Song(Path("x"), "S", "C", 120, 4, [], secs, length=176)


def _seq(**block):
    return ["Intro", {"name": "Pre-Chorus 1", **block}, "Chorus", "Ending"]


def _plays(stem, seq):
    return [(r.dst_start, r.dst_end, r.src_start) for r in si.stem_regions(stem, arrange.place(_song(), seq)[0], 4)]


def test_only_those_bars_change():
    got = _plays("Bass", _seq(swap=[SWAP]))
    assert got == [(0, PRE1, 0), (PRE1, 56, PRE2), (56, PRE1 + 64, 56), (104, 144, 136)]      # its own again from bar 5, and on into the Chorus
    assert arrange.place(_song(), _seq(swap=[SWAP]))[1] == arrange.place(_song(), _seq())[1] + 2
    for stem in ("Click", "Guide"):
        assert _plays(stem, _seq(swap=[SWAP])) == _plays(stem, _seq())
    places = lambda seq: [(p.name, p.src_start, p.dst_start, p.dst_end, p.lyric_src) for p in arrange.place(_song(), seq)[0]]
    assert places(_seq(swap=[SWAP])) == places(_seq())                         # so lyrics and cues are where they were


def test_the_vocal_tracks_are_off_on_borrowed_bars_unless_turned_on():
    assert _plays("BGVs", _seq(swap=[SWAP])) == [(0, PRE1, 0), (56, 104, 56), (104, 144, 136)]
    assert _plays("BGVs", _seq(swap=[dict(SWAP, vocals=True)])) == _plays("Bass", _seq(swap=[SWAP]))
    L = editor.arrangement_layout(_song(), _seq(swap=[SWAP]))
    assert [b["swap_quiet"] for b in L["blocks"]] == [False, False, True, False, False]
    assert [(r["d0"], r["s0"]) for r in L["regions"]["stems"]] == [(a, s) for a, _, s in _plays("Bass", _seq(swap=[SWAP]))]
    assert not any(r["d0"] < 56 and r["d1"] > PRE1 for r in L["regions"]["vocal"])


def test_recorded_takes_follow_the_borrowed_bars():
    full = {"name": "Keys", "role": "instrument", "skip": [], "takes": {}, "pickup": 1, "full": {"file": "a.wav", "start": 0, "end": 168}}
    at = lambda t, seq: [(r.dst_start, r.dst_end, r.src_start) for _, r in custom_tracks.clip_regions(
        _song(), t, arrange.place(_song(), seq)[0], {n: n for n in NAMES})]
    got = at(full, _seq(swap=[SWAP]))
    assert (PRE1, 56, PRE2) in got and (56, 72, 56) in got
    assert not any(a < 56 and b > PRE1 for a, b, _ in at(dict(full, role="harmony"), _seq(swap=[SWAP])))


def test_fades_stay_at_the_parts_own_edges_and_it_stays_inside_the_part():
    r = si.stem_regions("Bass", arrange.place(_song(), _seq(swap=[dict(SWAP, at=2)], fade=1, fadein=1))[0], 4)
    mine = [(x.dst_start, x.src_start, x.fade_in, x.fade) for x in r if PRE1 <= x.dst_start < 72]
    assert mine == [(40, 40, 4, 0), (48, PRE2, 0, 0), (64, 64, 0, 4)]
    got = _plays("Bass", _seq(bars=4, swap=[dict(SWAP, at=2, bars=8)]))           # cut to 4 bars: two of its own, two borrowed
    assert got[:3] == [(0, 48, 0), (48, 56, PRE2), (56, 88, 72)]


def test_borrowing_again_and_repeating():
    b = arrange.swap_bars("Pre-Chorus 1", 0, 4, 4, fill=8)
    assert b == {"name": "Pre-Chorus 1", "swap": [SWAP, dict(SWAP, at=4)]}
    assert arrange.swap_bars("P", 5, 2, 4, fill=8)["swap"] == [{"at": 5, "bars": 2, "audio": 4, "from": 0}, {"at": 7, "bars": 1, "audio": 4, "from": 0}]
    b = arrange.swap_bars({"name": "P", "swap": [SWAP]}, 1, 2, 3)                 # over the middle of what it borrowed
    assert b["swap"] == [dict(SWAP, bars=1), {"at": 1, "bars": 2, "audio": 3, "from": 0}, {"at": 3, "bars": 1, "audio": 4, "from": 3}]
    clean = lambda s: editor.clean_arrangements([{"name": "A", "sequence": [s]}])[0]["sequence"][0]
    assert clean(b) == b and clean({"name": "P", "swap": [dict(SWAP, bars=0), {"at": 1}, "x"]}) == "P"
    assert clean({"name": "P", "swap": [SWAP, dict(SWAP, at=2)]})["swap"] == [SWAP]


def test_they_stay_on_the_same_audio_when_sections_change(tmp_path):
    def after(sub, edit, swap, block="Verse 1"):
        (tmp_path / sub).mkdir()
        f = _detected_song(tmp_path / sub)                     # Intro 4, Verse 1 24, Chorus 56, Ending 76
        st = si.load_settings(f)
        st["arrangements"] = [{"name": "A", "sequence": [{"name": block, "swap": [swap]} if n == block else n for n in ("Intro", "Verse 1", "Chorus", "Ending")]}]
        si.save_settings(f, st)
        before = si.read_multitracks(f)
        was = [(r.dst_start, r.src_start, r.src_end) for r in si.stem_regions("Bass", arrange.place(before, st["arrangements"][0]["sequence"])[0], 4)]
        assert editor.fix_section_references(f, si.edit_sections(f, edit), before) == []
        seq = si.load_settings(f)["arrangements"][0]["sequence"]
        assert was == [(r.dst_start, r.src_start, r.src_end) for r in si.stem_regions("Bass", arrange.place(si.read_multitracks(f), seq)[0], 4)]
        return seq
    s = {"at": 5, "bars": 2, "audio": 3, "from": 1}
    seq = after("add", {"op": "add", "i": 1, "name": "Tag", "bars": 2}, s)        # the swap runs over the new split
    assert seq[1:3] == [{"name": "Verse 1", "swap": [{"at": 5, "bars": 1, "audio": 4, "from": 1}]},
                        {"name": "Tag", "swap": [{"at": 0, "bars": 1, "audio": 4, "from": 2}]}]
    seq = after("resize", {"op": "resize", "i": 1, "bars": 7}, s)                 # the Chorus starts a bar sooner: bar 2 of it is bar 3
    assert seq[1]["swap"] == [dict(s, **{"from": 2})]


def test_one_track_with_bars_of_its_own():
    play = lambda stem, *w, **b: [(r.dst_start, r.dst_end, r.src_start) for r in si.stem_regions(stem, arrange.place(_song(), _seq(swap=list(w), **b))[0], 4)]
    drums = {"at": 2, "bars": 2, "audio": 3, "from": 0, "track": "Drums"}
    assert play("Bass", drums) == _plays("Bass", _seq()) and play("Drums", drums)[:3] == [(0, 48, 0), (48, 56, 72), (56, 104, 56)]
    # over what the whole section borrows: the rest of that stays
    assert play("Bass", SWAP, drums) == _plays("Bass", _seq(swap=[SWAP]))
    assert play("Drums", SWAP, drums)[:4] == [(0, 40, 0), (40, 48, PRE2), (48, 56, 72), (56, 104, 56)]
    own = dict(drums, audio=2, **{"from": 2})                                   # its own audio, where the section borrows
    assert play("Drums", SWAP, own)[:3] == [(0, 40, 0), (40, 48, PRE2), (48, 104, 48)]
    off = dict(own, off=True)
    assert play("Drums", off)[:2] == [(0, 48, 0), (56, 104, 56)] and play("Bass", off) == _plays("Bass", _seq())
    # a vocal track sings what it was given, unless the section has its vocals off
    bgv = dict(drums, track="BGVs")
    assert play("BGVs", SWAP, bgv)[:3] == [(0, 40, 0), (48, 56, 72), (56, 104, 56)]
    assert play("BGVs", dict(own, track="BGVs"), lyrics=-1) == [(0, 40, 0), (72, 104, 72), (104, 144, 136)]
    for s in ("Click", "Guide"):
        assert play(s, dict(off, track=s)) == _plays(s, _seq())
    L = editor.arrangement_layout(_song(), _seq(swap=[SWAP, off]))["regions"]
    assert list(L["tracks"]) == ["Drums"] and [(r["d0"], r["d1"]) for r in L["tracks"]["Drums"]][:2] == [(0, 40), (40, 48)]


def test_one_tracks_silence_fades():
    off = {"at": 2, "bars": 2, "audio": 2, "from": 2, "track": "Drums", "off": True}
    play = lambda **w: [(r.dst_start, r.dst_end, r.fade_in, r.fade, r.post) for r in si.stem_regions("Drums", arrange.place(_song(), _seq(swap=[dict(off, **w)]))[0], 4)][:2]
    assert play(**{"in": -2, "out": -4}) == [(0, 48, 0, 2, 0), (52, 104, 4, 0, 0)]
    assert play(**{"in": 2, "out": 4}) == [(0, 50, 0, 2, 0), (56, 104, 4, 0, 0)]


def test_one_tracks_bars_are_kept():
    clean = lambda *s: editor.clean_arrangements([{"name": "A", "sequence": [{"name": "P", "swap": list(s)}]}])[0]["sequence"][0]["swap"]
    d = dict(SWAP, track="Drums", off=True)
    assert clean(SWAP, d, dict(SWAP, track="Keys"), dict(SWAP, track="Keys", at=2)) == [SWAP, d, dict(SWAP, track="Keys")]
    assert clean(dict(SWAP, off=True, track=3)) == [SWAP]
    assert arrange.swap_bars({"name": "P", "swap": [SWAP, d]}, 0, 4, 3)["swap"] == [d, dict(SWAP, audio=3)] or \
        sorted(arrange.swap_bars({"name": "P", "swap": [SWAP, d]}, 0, 4, 3)["swap"], key=str) == sorted([d, dict(SWAP, audio=3)], key=str)


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node")
def test_picking_and_dropping_bars_on_the_page():
    js = (editor.PAGE_FOLDER / "borrow-bars.js").read_text(encoding="utf-8")
    out = subprocess.run(["node", "-e", """
const S={numerator:4,sections:[{index:1,name:"Pre 1",bars:8},{index:2,name:"Pre 2",bars:8}]};
let A={sequence:["Pre 1","Pre 2"]};const curArr=()=>A,isRO=()=>false,setSel=()=>{},markArr=()=>{},asObj=x=>typeof x==="string"?{name:x}:{...x},bn=x=>x.name||x,arrSel=1;
S.stems=[{name:"Drums"},{name:"BGVs",vocal:true}];S.bpm=120;const localStorage={getItem:()=>null},toast=()=>{},draw=()=>{};
const tidyBlock=o=>{const r={...o};if(!(r.swap||[]).length)delete r.swap;if(!Object.keys(r.fades||{}).length)delete r.fades;return Object.keys(r).length>1?r:r.name},arrBody=()=>[{index:1,start:0,end:32},{index:2,start:32,end:64}];
""" + js + """
const out=[],see=()=>out.push(JSON.parse(JSON.stringify(A.sequence[0]))),run=(t,k=0)=>piecesOf(listOf(0,t),8)[k];
const put=(t,q)=>barsSave(0,t,withRun(listOf(0,t),null,q),q.at),change=(t,r,q)=>barsSave(0,t,withRun(listOf(0,t),r,q),q?q.at:null);
put(null,barsPiece(2,0,3,8,1));see();                                      // the first 4 bars of Pre 2, at the same spot
change(null,run(),{...run(),bars:8});see();out.push(piecesOf(listOf(0,null),8).map(r=>[r.at,r.bars,r.one]));     // repeated
change(null,run(),{...run(),bars:4});change(null,run(),runMoved(run(),"move",9,8,8));see();                    // dragged as far as it goes
change(null,run(),runMoved(run(),"start",2,8,8));change(null,run(),runMoved(run(),"from",1,8,8));see();        // its start, then other bars
barsSave(0,null,withFade(listOf(0,null),6,-2),6);see();
const before=JSON.stringify(A.sequence[0]);out.push([listOf(0,"Drums"),listOf(0,"BGVs")]);
change("Drums",run("Drums"),null);see();                                   // one track back to its own audio, where the section borrows
put("Drums",{at:6,bars:2,one:2,audio:2,from:3,in:-2});out.push(JSON.stringify(A.sequence[0])===before);      // the same as the section again: nothing kept for it
put("Drums",{at:0,bars:8,one:8,audio:1,from:0,off:true});change("Drums",run("Drums"),runMoved(run("Drums"),"start",5,8,8));out.push(A.sequence[0].swap.filter(w=>w.track));
trackReset(0,"Drums");fadeSet(0,null,"in",1);fadeSet(0,"Drums","in",0);fadeSet(0,"Drums","out",.75);out.push([A.sequence[0].fadein,A.sequence[0].fades]);fadeSet(0,"Drums","in",1);out.push(A.sequence[0].fades);
joinSet(1,.5);out.push([A.sequence[1],joinAt(1)]);out.push([barsPiece(1,0,3,8,1),barsPiece(1,0,7,8,1)]);
barUnit="sec";out.push([lenText(1),round3(1.5*unitBars())]);barUnit="beats";out.push([lenText(.25),lenText(1)]);
console.log(JSON.stringify(out))"""], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    a = {"at": 0, "bars": 4, "audio": 2, "from": 0}
    block = lambda *w: {"name": "Pre 1", "swap": list(w)}
    last = {"at": 6, "bars": 2, "audio": 2, "from": 3}
    faded = dict(last, **{"in": -2})
    got = json.loads(out.stdout)
    assert got[:6] == [block(a), block(a, dict(a, at=4)), [[0, 8, 4]], block(dict(a, at=4)), block(last), block(faded)]
    assert got[6] == [[faded], [{"at": 6, "bars": 2, "audio": 1, "from": 6, "off": True, "in": -2}]]
    assert got[7] == block(faded, {"at": 6, "bars": 2, "audio": 1, "from": 6, "track": "Drums"}) and got[8] is True
    assert got[9] == [{"at": 5, "bars": 3, "audio": 1, "from": 5, "off": True, "track": "Drums"}]
    assert got[10:12] == [[1, {"Drums": {"in": 0, "out": .75}}], {"Drums": {"out": .75}}]
    assert got[12] == [{"name": "Pre 2", "bleed": -2}, .5]
    assert got[13] == [{"at": 4, "bars": 4, "one": 4, "audio": 1, "from": 0}, None]
    assert got[14:] == [["2 s", .75], ["1 beat", "4 beats"]]


def test_fades_of_any_length_for_a_part_or_one_track():
    play = lambda stem, **b: [(r.dst_start, r.fade_in, r.fade) for r in si.stem_regions(stem, arrange.place(_song(), _seq(**b))[0], 4) if PRE1 <= r.dst_start < 72]
    b = {"fadein": .75, "fade": 1.5, "fades": {"Drums": {"in": 0, "out": 3}}}
    assert play("Bass", **b) == [(40, 3, 6)] and play("Drums", **b) == []           # no cut there: one clip from the Intro on
    assert [(r.dst_end, r.fade) for r in si.stem_regions("Drums", arrange.place(_song(), _seq(**b))[0], 4)][0] == (72, 12)
    assert play("Drums", fades={"Drums": {"in": 1}}) == [(40, 4, 0)] and play("Click", fades={"Click": {"in": 1}}) == []
    clean = lambda **x: editor.clean_arrangements([{"name": "A", "sequence": [{"name": "P", **x}]}])[0]["sequence"][0]
    assert clean(**b, bleed=-1.5) == {"name": "P", **b, "bleed": -1.5}
    assert clean(fade=-1, fadein=True, bleed="2", fades={"Drums": {"in": -1, "x": 2}, "": {"in": 1}, "Bass": 3}) == "P"
    L = editor.arrangement_layout(_song(), _seq(**b))["regions"]
    assert [(r["fin"], r["fout"]) for r in L["tracks"]["Drums"] if r["d1"] == 72] == [(0, 12)]
    x = [(r.dst_start, r.xin, r.xout) for r in si.stem_regions("Bass", arrange.place(_song(), ["Intro", {"name": "Chorus", "bleed": -1.5}])[0], 4)]
    assert x == [(0, 0, 1.5), (40, 1.5, 0)]


def test_crossfades_where_borrowed_bars_start_and_end():
    play = lambda stem, **w: [(r.dst_start, r.dst_end, r.src_start, r.xin, r.xout) for r in si.stem_regions(
        stem, arrange.place(_song(), _seq(swap=[dict(SWAP, at=2, **w)]))[0], 4)][:3]
    # before the downbeat: the next clip comes in under the end of the one before, and is full on it
    assert play("Bass", **{"in": -2, "out": -4}) == [(0, 48, 0, 0, 2), (48, 64, PRE2, 2, 4), (64, 104, 64, 4, 0)]
    # after it: the one before rings on over the start of the next
    assert play("Bass", **{"in": 2, "out": 4}) == [(0, 50, 0, 0, 2), (50, 68, PRE2 + 2, 2, 4), (68, 104, 68, 4, 0)]
    L = editor.arrangement_layout(_song(), _seq(swap=[dict(SWAP, at=2, **{"in": -2})]))["regions"]
    assert {"s0": PRE2 - 2, "s1": PRE2 + 16, "d0": 46, "d1": 64, "fin": 2, "fout": 0} in L["stems"]
    for stem in ("Click", "Guide"):
        assert _plays(stem, _seq(swap=[dict(SWAP, **{"in": -2, "out": 4})])) == _plays(stem, _seq())
    # the vocal tracks are off on the borrowed bars: they fade out into them, and back in after
    v = si.stem_regions("BGVs", arrange.place(_song(), _seq(swap=[dict(SWAP, at=2, **{"in": -2, "out": -4})]))[0], 4)
    assert [(r.dst_start, r.dst_end, r.src_start, r.fade_in, r.fade) for r in v][:2] == [(0, 48, 0, 0, 2), (60, 104, 60, 4, 0)]


def test_crossfades_at_the_parts_own_edges():
    at = lambda **b: [(r.dst_start, r.src_start, r.xin, r.xout) for r in si.stem_regions("Bass", arrange.place(_song(), _seq(**b))[0], 4)]
    assert at(swap=[dict(SWAP, **{"in": -4})])[:2] == [(0, 0, 0, 4), (PRE1, PRE2, 4, 0)]          # from the Intro into the borrowed bars
    assert at(swap=[dict(SWAP, **{"in": 4})])[:2] == [(0, 0, 0, 4), (PRE1 + 4, PRE2 + 4, 4, 0)]
    assert at(bleed=-2, swap=[dict(SWAP, **{"in": -4})])[:2] == [(0, 0, 0, 2), (PRE1, PRE2, 2, 0)]   # the part's own crossfade is the one
    got = at(bleed=-2, hard=True, swap=[dict(SWAP, **{"out": -4})])                            # a plain cut a half bar early, then a crossfade
    assert got[:3] == [(0, 0, 0, 0), (PRE1 - 2, PRE2 - 2, 0, 4), (56, 56, 4, 0)]


def test_crossfades_are_kept_with_their_end():
    w = dict(SWAP, **{"in": -2, "out": 4})
    clean = lambda s: editor.clean_arrangements([{"name": "A", "sequence": [{"name": "P", "swap": [s]}]}])[0]["sequence"][0]["swap"][0]
    assert clean(w) == w and clean(dict(SWAP, **{"in": 0, "out": "x"})) == SWAP and clean(dict(SWAP, **{"in": 99, "out": True})) == SWAP
    got = arrange.swap_bars({"name": "P", "swap": [w]}, 1, 2, 3)["swap"]
    assert got[0] == dict(SWAP, bars=1, **{"in": -2}) and got[2] == {"at": 3, "bars": 1, "audio": 4, "from": 3, "out": 4}
