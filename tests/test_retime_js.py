"""Moving a pad or the next song while the transition plays: it plays on from the same place, the new way."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from bridgework import app


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node")
def test_a_change_while_it_plays_is_heard():
    page = (Path(app.__file__).parent / "app_page.html").read_text()
    code = page[page.index("const lsSig="):page.index("// one output for each part. The pad's")]
    js = """
let now=0,T,log=[];const SV={P:{}},LS={},keyOf=r=>r.key,svTransitions=()=>[T],lsNow=()=>now,lsPadRec=async()=>"rec",lsTick=()=>{};
const lsStop=()=>{LS.run=null},lsStartT=(p,from,chain)=>{log.push([+from.toFixed(2),p.L.bAt,p.L.pad.at,chain]);LS.run={T:p.T,L:p.L,prep:p,chain}};
const lsTimeline=t=>({B:true,aEnd:10,bAt:t.bAt,end:40,pad:{at:t.pad,to:20},pads:[]});
const t=(bAt,pad,key)=>({key:"a|b",b:{},bpm:60,ra:{key:"A"},rb:{key:key||"A"},bAt,pad});
""" + code + """
(async()=>{T=t(12,8);LS.run={T,L:lsTimeline(T),prep:{T,L:lsTimeline(T)},chain:true};
await lsRetime();                          // nothing moved
now=5;T=t(12,6);await lsRetime();          // the pad
now=7;T=t(16,6);await lsRetime();          // the next song
now=18;T=t(14,6);await lsRetime();         // the same, once it plays
T=t(20,6,"B");await lsRetime();            // another key needs a new mix
console.log(JSON.stringify(log))})()"""
    out = subprocess.run(["node", "-e", js], capture_output=True, text=True)
    assert not out.stderr
    assert json.loads(out.stdout) == [[5.05, 12, 6, True], [7.05, 16, 6, True], [16.05, 14, 6, True]]
