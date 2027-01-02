"""The + between two sections of an arrangement: what it puts in, and what it takes from the ones beside it."""
import json
import shutil
import subprocess

import pytest

from bridgework import editor


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node")
def test_adding_a_section_between_two():
    read = lambda n: (editor.PAGE_FOLDER / f"{n}.js").read_text(encoding="utf-8")
    tidy = next(x for x in read("arrangements").split("\n") if x.startswith("function tidyBlock"))
    out = subprocess.run(["node", "-e", """
const S={numerator:4,bpm:120,sections:[{index:1,name:"Pre 1",bars:8},{index:2,name:"Pre 2",bars:8}],stems:[{name:"Drums"},{name:"Bass"}]},document={addEventListener(){}};
let A={};const curArr=()=>A,asObj=x=>typeof x==="string"?{name:x}:{...x},bn=x=>x.name||x,localStorage={getItem:()=>null},isClick=()=>false,guideStem=()=>null,arrPalette=()=>[],arrSel=1,arrBody=()=>[{index:1,start:0,end:32},{index:2,start:32,end:64}];
""" + tidy + read("borrow-bars") + read("add-section") + """
const put=(seq,at,x)=>{A={sequence:seq};const q=JSON.parse(JSON.stringify(seq));addPut(q,at,x);return q},near=(seq,at)=>{A={sequence:seq};return addNear(seq,at).map(y=>[y.x,y.tag])};
const swap=[{at:0,bars:4,audio:2,from:0,in:[2,2],out:1}],P2={name:"Pre 2",cross:[4,2],cut:true,fade:2,swap,fades:{Drums:{cross:[1,1]},Bass:{cross:[1,1],out:3}}};
console.log(JSON.stringify({cross:put(["Pre 1",P2],1,"Outro"),old:put([{name:"Pre 1",bleed:2,hard:true},{name:"Pre 2",fadein:"pre"}],1,"Outro"),first:put(["Pre 1",P2],0,"Outro")[2],end:put(["Pre 1",P2],2,"Outro")[1],P2,
 near:near(["Pre 1",P2],1),same:near(["Pre 1","Pre 1"],1),last:near(["Pre 1",{name:"Pre 2",bleed:-2}],2)}))"""], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    got = json.loads(out.stdout)
    left = {"name": "Pre 2", "fade": 2, "swap": [{"at": 0, "bars": 4, "audio": 2, "from": 0, "out": 1}], "fades": {"Bass": {"out": 3}}}
    assert got["cross"] == ["Pre 1", "Outro", left]                       # the two don't touch now: no crossfade, and nothing else lost
    assert got["old"] == ["Pre 1", "Outro", "Pre 2"]
    assert got["first"] == got["end"] == got["P2"]                        # somewhere else: untouched
    assert got["near"] == [["Pre 1", "before"], [left, "after"]]          # the copies have their own changes only
    assert got["same"] == [["Pre 1", "before"]] and got["last"] == [["Pre 2", "before"]]
