"""Changing the lyrics' layout while a song or a transition plays: the new slides show without stopping it."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from bridgework import app


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node")
def test_a_new_layout_shows_while_it_plays():
    page = (Path(app.__file__).parent / "app_page.html").read_text()
    code = page[page.index("const lsSlideKey="):page.index("// one output for each part. The pad's")]
    js = """
const state={songs:{},production:{}},SV={st:"1",plan:"2",saving:false,P:{items:[{id:7},{id:8}]}},LS={},svState=()=>state,asked=[];
let seq=["V1"];const api=async(_u,b)=>{asked.push(b.ids);return {songs:Object.fromEntries(b.ids.map(i=>[i,{id:"f"+i,sequence:seq,lyrics:state.songs[i]&&state.songs[i].layout||"Default"}]))}};
""" + code + """
(async()=>{const out=[],S=(await lsListen(["7"])).songs["7"],info=await lsListen(["7","8"]);asked.length=0;
LS.run={song:true,i:0,S};LS.next={prep:{info}};const say=()=>out.push([S.lyrics,info.songs["7"].lyrics,info.songs["8"].lyrics,asked.splice(0)]);
await lsReword();say();                                        // nothing changed: nothing read
state.songs[7]={layout:"Big"};SV.saving=true;await lsReword();say();      // not saved yet
SV.saving=false;await lsReword();say();                        // the song playing, and the one that's ready to follow it
state.songs[7]={layout:"Small",bpm:90};seq=["V1","C"];await lsReword();say();      // its arrangement isn't the one playing
LS.run={T:{},prep:{info}};LS.next=null;seq=["V1"];state.songs[8]={layout:"Big"};await lsReword();say();      // a transition
console.log(JSON.stringify(out))})()"""
    out = subprocess.run(["node", "-e", js], capture_output=True, text=True)
    assert not out.stderr
    assert json.loads(out.stdout) == [
        ["Default", "Default", "Default", []],
        ["Default", "Default", "Default", []],
        ["Big", "Big", "Default", [["7", "8"]]],
        ["Big", "Big", "Default", [["7", "8"]]],
        ["Big", "Small", "Big", [["7", "8"]]]]
