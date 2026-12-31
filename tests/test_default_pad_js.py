"""The pad the countdown gets by itself can be changed like one that was added (it isn't saved in the service yet)."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from bridgework import app


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node")
def test_the_first_change_to_the_default_pad_saves_it():
    page = (Path(app.__file__).parent / "app_page.html").read_text()
    lines = [next(x for x in page.split("\n") if x.startswith(s)) for s in ("function tEdit(", "const newPad=", "const padEdit=")]
    js = "\n".join(lines) + """
const S={transitions:{}},svEdit=fn=>fn(S),T={key:"cd|a",dpad:{in:0,out:2,fade:"slow",root:"next"}};
padEdit(T,t=>{t.pad.in-=1});padEdit(T,t=>{t.pad.out+=1});
console.log(JSON.stringify([S.transitions,T.dpad]))"""
    out = subprocess.run(["node", "-e", js], capture_output=True, text=True)
    assert not out.stderr
    saved, default = json.loads(out.stdout)
    assert saved == {"cd|a": {"pad": {"in": -1, "out": 3, "fade": "slow", "root": "next"}}}
    assert default["in"] == 0


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node")
def test_dragging_a_pad():
    """The whole bar keeps its length, an end moves alone, a key change moves the wait, and each keeps to its limits."""
    page = (Path(app.__file__).parent / "app_page.html").read_text()
    code = page[page.index("function padMoved("):page.index("// a key change with no time set by hand")]
    js = "const wdef=()=>3;" + code + """
const b={kind:"song"},s={bpm:60,b,pad:{in:0,out:2}},k={bpm:60,b,kc:true,pad:{in:0,out:2}},m=(...a)=>{const q=padMoved(...a);return [q.in,q.out,q.wait===undefined?null:q.wait]};
console.log(JSON.stringify([m(s,"move",-1.05,1),m(s,"start",-1.05,1),m(s,"end",1.05,1),m(s,"end",1,.5),m(s,"start",20,1),m(s,"end",-9,1),
 m(k,"start",.5,1),m(k,"move",.5,1),m(k,"start",-9,1),m({...s,b:{kind:"item"}},"move",1,1),s.pad]))"""
    out = subprocess.run(["node", "-e", js], capture_output=True, text=True)
    assert not out.stderr
    assert json.loads(out.stdout) == [[-1, 1, None], [-1, 2, None], [0, 3, None], [0, 4, None], [8, 2, None], [0, 0, None],
                                      [0, 2, 5], [0, 2.5, 5], [0, 2, 0], [1, 2, None], {"in": 0, "out": 2}]
