"""The Service editor's side of a slowdown: the Tempo line works out the same tempo the build does, and a song played in
the page slows down where the Live set will."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from bridgework import app, tempo
from bridgework import song_import as si

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="needs Node")
PAGE = (Path(app.__file__).parent / "app_page.html").read_text()


def between(a, b):
    return PAGE[PAGE.index(a):PAGE.index(b, PAGE.index(a))]


def node(js):
    out = subprocess.run(["node", "-e", js], capture_output=True, text=True)
    assert not out.stderr, out.stderr
    return json.loads(out.stdout)


SONGS = [[("Count In", 8, None), ("Verse", 32, None), ("Down Chorus", 32, {"by": 2, "bars": 2}), ("Ending", 4, None)],
         [("Verse", 32, None), ("Chorus", 16, {"by": 2, "bars": 1, "at": -3}), ("Tag", 16, {"by": 1, "bars": 1.25, "at": 4})],
         [("Count In", 8, None), ("Verse", 4, {"by": 9, "bars": 1}), ("Chorus", 4, {"by": 2, "bars": 8}), ("Chorus", 4, {"by": -5, "bars": 8})],
         [("Verse", 16, None), ("Bridge", 16, {"by": 4, "bars": 0}), ("Chorus", 16, None)]]


@pytest.mark.parametrize("song", SONGS)
def test_the_line_is_what_the_build_plays(song):
    placed, secs, t = [], [], 0.0
    for n, beats, slow in song:
        placed.append(si.Placement(n, t, t + beats, t, slow=slow))
        secs.append({"name": n, "start": 11 + t / 4, "end": 11 + (t + beats) / 4})
        t += beats
    seq = [{"name": n, "slow": s} if s else n for n, _, s in song if not n.startswith("Count")]
    beats = [b / 4 for b in range(0, int(t * 4) + 9)]
    got = node(between("const isCountIn=", "// the arrangement as it plays now. The first") + between("function slowBlocks", "function slowSet") + between("function lsSec(", "// the stretches of it")
               + f"const T=slowLine({json.dumps(secs)},{json.dumps(seq)},72,4),S={{play_bpm:72,tempo:T}},B={json.dumps(beats)};"
               "console.log(JSON.stringify({steps:T.steps,ramps:T.ramps,secs:B.map(b=>lsSec(S,b)),back:B.map(b=>lsBeat(S,lsSec(S,b)))}))")
    want = tempo.summary(placed, 72, 4)
    assert got["steps"] == want["steps"] and got["ramps"] == want["ramps"]
    assert got["secs"] == pytest.approx([tempo.seconds(want["steps"], want["ramps"], 0, b) for b in beats])
    assert got["back"] == pytest.approx(beats)


def test_the_sound_slows_with_it():
    """A click on every beat of a song at 60, played at 80 easing to 70: each is heard when its beat comes, once."""
    got = node(between("function lsSec(", "async function lsMix(") + """
const LS={},q=2000,S={bpm:60,play_bpm:80,tempo:{steps:[[0,80],[8,80],[16,70]],ramps:[8]}},win=[4,24];
const buf=(c,n)=>{const d=[new Float32Array(n),new Float32Array(n)];return {sampleRate:q,length:n,numberOfChannels:2,getChannelData:i=>d[i]}},ac={createBuffer:buf};
const parts=lsStretches(S,win);for(const p of parts){p.win=[Math.max(win[0],p.from-LS_MEET),Math.min(win[1],p.to+LS_MEET)];const n=Math.round((p.win[1]-p.win[0])*q),mk=()=>buf(2,n);p.mix={song:mk(),click:mk(),guide:mk()};
 for(let b=Math.ceil(p.win[0]);b<p.win[1];b++)for(let c=0;c<2;c++){const X=p.mix.click.getChannelData(c),at=Math.round((b-p.win[0])*q);for(let i=0;i<40&&at+i<n;i++)X[at+i]=1}}
lsEased(S,win,parts,ac).then(o=>{const X=o.click.getChannelData(1),on=[];let top=0;for(let i=0;i<X.length;i++){top=Math.max(top,X[i]);if(X[i]>.5&&!(i&&X[i-1]>.5))on.push(i/q/(80/60))}
 console.log(JSON.stringify({on,top,parts:parts.map(p=>[p.from,p.to,p.bpm]),want:[...Array(20)].map((_,i)=>lsSec(S,4+i)-lsSec(S,4)),silent:o.song.getChannelData(0).every(x=>!x)}))})""")
    assert got["parts"] == [[4, 12, 80], [12, 24, 70]]
    assert got["on"] == pytest.approx(got["want"], abs=0.002) and got["top"] == pytest.approx(1, abs=1e-3) and got["silent"]
