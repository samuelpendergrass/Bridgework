"""The Song tab's From a recording: the first downbeat of a steady recording (JavaScript in the editor page), run in
Node on made-up recordings with a kick on beat one, a snare and hats. Skipped where Node isn't installed."""
import json
import shutil
import subprocess

import pytest

from bridgework import editor


def _page_js(start: str, end: str) -> str:
    page = editor.PAGE
    a = page.index(start)
    return page[a:page.index(end, a)]


SYNTH = r"""
function make(sr,bpm,barQ,first,secs,pickup){const x=new Float32Array(Math.ceil(secs*sr)),spq=60/bpm;let seed=1;
 const rnd=()=>{seed=(seed*16807)%2147483647;return seed/2147483647*2-1};
 const hit=(t,kind)=>{const i0=Math.round(t*sr);for(let k=0;k<0.18*sr&&i0+k<x.length;k++){const u=k/sr;
  if(kind==="kick")x[i0+k]+=0.9*Math.sin(2*Math.PI*55*u)*Math.exp(-u*18);
  else if(kind==="snare")x[i0+k]+=0.35*rnd()*Math.exp(-u*30);
  else x[i0+k]+=0.12*rnd()*Math.exp(-u*90)}};
 if(pickup)hit(first-spq,"snare");
 const eighth=spq/2,per=Math.round(barQ*2);
 for(let n=0,t=first;t<secs-0.3;n++,t=first+n*eighth){const pos=n%per;
  if(pos===0)hit(t,"kick");else if(pos%2===0)hit(t,"snare");hit(t,"hat")}
 return x}
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node")
def test_the_first_downbeat_of_made_up_recordings(tmp_path):
    js = (_page_js("function detectTempo(buf)", "// ---- section matching")
          + SYNTH + r"""
const out={};let sr=8000;
let x=make(sr,120,4,2.0,40,true);out.four={...findDownbeat(x,sr,120,4),tempo:detectTempo({sampleRate:sr,getChannelData:()=>x})};
out.rates=[22050,44100,48000].map(r=>{const y=make(r,96,4,2.5,30,true);return findDownbeat(y,r,96,4)});
x=make(sr,90,3,3.1,40,false);out.three=findDownbeat(x,sr,90,3);
x=make(sr,100,3.5,1.25,40,false);out.seven=findDownbeat(x,sr,100,3.5);
console.log(JSON.stringify(out));
""")
    f = tmp_path / "t.js"
    f.write_text(js)
    out = json.loads(subprocess.run(["node", str(f)], capture_output=True, text=True, timeout=120, check=True).stdout)
    assert abs(out["four"]["t"] - 2.0) < 0.03 and out["four"]["sure"], out   # the pickup a beat before isn't the downbeat
    assert abs(out["four"]["tempo"] - 120) < 0.2, out
    assert abs(out["three"]["t"] - 3.1) < 0.03, out
    for r in out["rates"]:                                  # the rates a browser decodes at, with a pickup a beat before
        assert abs(r["t"] - 2.5) < 0.03 and r["sure"], out
    assert abs(out["seven"]["t"] - 1.25) < 0.03, out
