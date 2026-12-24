"""The Reference tab's section matching (JavaScript in the editor page), run in Node on a made-up song:
sections of different chords, and a recording of it that leaves one section out, starts later and is in
another key. Skipped where Node isn't installed."""
import json
import re
import shutil
import subprocess

import pytest

from bridgework import app, editor

UI = (app.PAGE_FILE.parent / "ui.js").read_text(encoding="utf-8")


def _page_js(start: str, end: str) -> str:
    page = UI + editor.PAGE                                # what listens to a recording is in ui.js, for both pages
    a = page.index(start)
    return page[a:page.index(end, a)]


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node")
def test_find_sections_on_a_made_up_song(tmp_path):
    js = (_page_js("function fft(re,im)", "// how much of each pitch class")
          + re.search(r"^function corr\(a,b\).*$", UI, re.M).group(0) + "\n"
          + _page_js("// ---- section matching", "// ---- end of section matching"))
    script = js + r"""
const SR=4000,bpm=120,spb=0.5;
// four chords, a section (8 beats) each, in the order the song plays them
const CH={A:[220,277.18,329.63],B:[246.94,311.13,369.99],C:[261.63,329.63,392],D:[293.66,369.99,440]};
const song=["A","B","C","A","D","C"];
function render(order,lead,semis){const k=Math.pow(2,semis/12),n=Math.ceil((lead+order.length*8*spb+1)*SR),x=new Float32Array(n);
 order.forEach((c,i)=>{const t0=lead+i*8*spb;for(let j=0;j<8*spb*SR;j++){const t=j/SR,a=Math.min(1,t*20);let v=0;for(const f of CH[c])v+=Math.sin(2*Math.PI*f*k*(t0+t));x[Math.floor(t0*SR)+j]+=0.2*a*v}});return x}
const stems=render(song,0,0);
const rec=render(["A","B","C","D","C"],3.0,2);      // leaves out the second A, starts 3 s in, two semitones up
const secs=song.map((_,i)=>({start:i*8,end:i*8+8}));
smFind(stems,rec,SR,secs,bpm,null,null,null).then(r=>console.log(JSON.stringify(r)));
"""
    f = tmp_path / "t.js"
    f.write_text(script)
    out = json.loads(subprocess.run(["node", str(f)], capture_output=True, text=True, timeout=120, check=True).stdout)
    starts = [m[2] for m in out["map"]]
    assert starts[3] is None                                  # the second A isn't in the recording
    want = [3.0, 7.0, 11.0, None, 15.0, 19.0]                 # the rest, in order, 3 s in
    for got, w in zip(starts, want):
        assert (got is None) == (w is None) and (w is None or abs(got - w) < 0.15), (starts, want)
    assert out["steps"] == -2 and out["tempo"] == 120
