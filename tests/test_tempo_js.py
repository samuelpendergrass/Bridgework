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
    got = node(between("const isCountIn=", "// the arrangement as it plays now. The first") + between("function slowBlocks", "function slowSet") + between("function lsSec(", "// where a mix is slowed")
               + f"const T=slowLine({json.dumps(secs)},{json.dumps(seq)},72,4),S={{play_bpm:72,tempo:T}},B={json.dumps(beats)};"
               "console.log(JSON.stringify({steps:T.steps,ramps:T.ramps,secs:B.map(b=>lsSec(S,b)),back:B.map(b=>lsBeat(S,lsSec(S,b)))}))")
    want = tempo.summary(placed, 72, 4)
    assert got["steps"] == want["steps"] and got["ramps"] == want["ramps"]
    assert got["secs"] == pytest.approx([tempo.seconds(want["steps"], want["ramps"], 0, b) for b in beats])
    assert got["back"] == pytest.approx(beats)


def test_the_sound_slows_with_it():
    """A song at 60, played at 80 easing to 70. The click is heard once on every beat. A held chord stays at its pitch (the mix
    plays 80/60 fast, which the transposer makes up for), and a drum hit on every beat is heard once, close to its beat."""
    got = node(between("function lsSec(", "async function lsMix(") + """
const LS={},q=12000,S={bpm:60,play_bpm:80,tempo:{steps:[[0,80],[8,80],[16,70]],ramps:[8]}},win=[4,24],n=(win[1]-win[0])*q;
const buf=(c,n)=>{const d=[new Float32Array(n),new Float32Array(n)];return {sampleRate:q,length:n,numberOfChannels:2,getChannelData:i=>d[i]}},ac={createBuffer:buf};
const hits=X=>{for(let b=0;b<win[1]-win[0];b++)for(let i=0;i<300;i++)X[b*q+i]+=Math.exp(-i/60)*Math.cos(i*1.3)};
const run=async fill=>{const mix={song:buf(2,n),click:buf(2,n),guide:buf(2,n)};for(let c=0;c<2;c++){fill(mix.song.getChannelData(c));hits(mix.click.getChannelData(c))}return lsEased(S,win,mix,ac)};
const on=X=>{const o=[];let last=-1e9;for(let i=0;i<X.length;i++)if(Math.abs(X[i])>.5){if(i-last>100)o.push(i/q/(80/60));last=i}return o};
// the tone's pitch, in cents off, a quarter of a second at a time: how fast its phase turns
const F=440,cents=X=>{const w=3000,o=[];let was=null;for(let a=0;a+w<=X.length;a+=w/4){let x=0,y=0;for(let i=0;i<w;i++){const h=.5-.5*Math.cos(2*Math.PI*i/w),t=2*Math.PI*F*(a+i)/q;x+=h*X[a+i]*Math.cos(t);y-=h*X[a+i]*Math.sin(t)}
  const ph=Math.atan2(y,x);if(was!=null){let d=ph-was;d-=2*Math.PI*Math.round(d/2/Math.PI);o.push(1200*Math.log2(1+d/(2*Math.PI*F*w/4/q)))}was=ph}return o};
(async()=>{const tone=await run(X=>{for(let i=0;i<n;i++)X[i]=.3*Math.sin(2*Math.PI*F*i/q)+.1*Math.sin(2*Math.PI*F*1.5*i/q)}),drum=await run(hits),off=cents(tone.song.getChannelData(1));
 let gap=0;const Y=tone.song.getChannelData(0);for(let i=1;i<Y.length-1200;i++)gap=Math.max(gap,Math.abs(Y[i]-Y[i-1]));
 console.log(JSON.stringify({click:on(tone.click.getChannelData(1)),drum:on(drum.song.getChannelData(0)),off:Math.max(...off.slice(0,-4).map(Math.abs)),gap,
  want:[...Array(20)].map((_,i)=>lsSec(S,4+i)-lsSec(S,4)),silent:tone.guide.getChannelData(0).every(x=>!x)}))})()""")
    assert got["click"] == pytest.approx(got["want"], abs=0.001)
    assert got["drum"] == pytest.approx(got["want"], abs=0.016)
    assert got["off"] < 3 and got["gap"] < 0.12 and got["silent"]          # cents; easing 80 to 70 is 231 of them


def test_down_is_slower_on_the_page():
    """Saved as BPM slower, shown as the change: 2 slower is −2, and + on the box makes it faster."""
    got = node("const fmtBpm=String;" + between("const slowBy=", "const slowBeats=") + "console.log(JSON.stringify([2,-3,0].map(slowBy)))")
    assert got == ["−2", "+3", "0"]
    box = between('numBox({label:"Tempo change"', "changed:")
    got = node("const numBox=o=>o,m={o:{by:2}},slowBy=String,num=Number,out=[],set=(m,v)=>out.push(v.by);const b=" + box
               + "});b.inc();b.dec();b.set(-6);b.set(4);b.set(0);console.log(JSON.stringify(out))")
    assert got == [1, 3, 6, -4, 0]
