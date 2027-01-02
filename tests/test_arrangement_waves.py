"""The waveform along the bottom of each part of an arrangement: what it draws, and where its audio comes from."""
import json
import shutil
import subprocess
import wave

import pytest

from bridgework import editor


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node")
def test_it_draws_what_plays():
    read = lambda n: (editor.PAGE_FOLDER / f"{n}.js").read_text(encoding="utf-8")
    out = subprocess.run(["node", "-e", """
const S={numerator:4,bpm:60,sections:[{index:1,name:"Verse 1",start:0,bars:8},{index:2,name:"Verse 3",start:32,bars:8},{index:3,name:"Chorus",start:64,bars:8}],stems:[]},document={};
let A={};const curArr=()=>A,asObj=x=>typeof x==="string"?{name:x}:{...x},bn=x=>x.name||x,localStorage={getItem:()=>null},isClick=()=>false,guideStem=()=>null,arrPalette=()=>[],arrSel=1,tok=()=>"gray",
 secColor=n=>({"Verse 1":"#3375C6","Verse 3":"#163B62",Blank:"#000000"})[n]||"var(--n32)",arrBody=()=>[{index:2,start:0,end:32,src_start:32,src_end:64},{index:3,start:32,end:64,src_start:64,src_end:96}];
""" + read("borrow-bars") + read("arrangement-waves") + """
A={sequence:[{name:"Verse 1",audio:2},{name:"Chorus",swap:[{at:2,bars:3,audio:1,from:0}]}]};
const got=[{file:"a",s:8,p:[1,1,1,1,.5,.5,.5,.5]}];          // a second each: loud for 4 beats, then half as loud
const w=waveOf([{file:"a",regs:[{s0:4,s1:8,d0:0,d1:4,fin:0,fout:0},{s0:0,s1:4,d0:4,d1:8,fin:0,fout:4}]},{file:"gone",regs:[{s0:0,s1:8,d0:0,d1:8}]}],got,12,1);
const at=b=>Math.round(w.v[b*WAVE_Q]*100)/100,L={set:{bpm:60},plan:{tracks:[{name:"Guide",clips:[{file:"g",at:0,src:0,len:4}]},{name:"Off",on:false,clips:[{file:"o",at:0,src:0,len:4}]},{name:"Keys",on:true,clips:[{file:"k",at:8,src:2,len:4,fin:1}]}]}};
console.log(JSON.stringify({at:[1,3,4,6,8,11].map(at),max:w.max,from:[waveFrom(0),waveFrom(1)],set:waveTracks(L),ink:["Verse 1","Verse 3","Blank","Other"].map(waveInk),
 piece:[[0,"Bass",{}],[1,"Bass",{}],[1,"Bass",{run:{audio:1}}],[1,"Bass",{run:{audio:3}}],[1,null,{}]].map(x=>pieceInk(...x)),as:["Verse 3","Verse 1","Chorus"].map(waveInk)}))"""], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    got = json.loads(out.stdout)
    assert got["at"] == [0.5, 0.5, 1, 0.5, 0, 0] and got["max"] == 1      # the bars it plays, in the order it plays them, with the fade
    assert got["from"][0] == [{"a": 0, "b": 8, "name": "Verse 3"}]        # Verse 1 with Verse 3's audio
    assert got["from"][1] == [{"a": 0, "b": 2, "name": "Chorus"}, {"a": 2, "b": 5, "name": "Verse 1"}, {"a": 5, "b": 8, "name": "Chorus"}]
    assert got["set"] == [{"file": "k", "regs": [{"s0": 2, "s1": 6, "d0": 8, "d1": 12, "fin": 1, "fout": 0}]}]
    light = lambda c: sum(w * int(x) for w, x in zip((.3, .59, .11), c[4:-1].split(","))) / 255
    assert all(light(c) > .49 for c in got["ink"][:3]) and got["ink"][3] == "gray"      # none too dark to see
    v3, v1, chorus = got["as"]                                            # in the section panel, one track is white but for another section's audio
    white = got["piece"][1]
    assert got["piece"] == [v3, white, v1, white, chorus] and white.startswith("rgba(255,255,255")


def test_a_live_sets_audio_stays_inside_the_song(tmp_path):
    song = tmp_path / "Song"
    (song / "Sets").mkdir(parents=True)
    (song / "MultiTracks").mkdir()
    for f in (song / "Sets" / "Keys.wav", tmp_path / "Other.wav"):
        with wave.open(str(f), "wb") as w:
            w.setnchannels(1), w.setsampwidth(2), w.setframerate(8000), w.writeframes(b"\0\x40" * 8000)
    f = editor.set_audio(song, "set:../Sets/Keys.wav")
    assert f == song / "Sets" / "Keys.wav" and max(editor.peaks(f, 400, song)) > 0
    assert editor.set_audio(song, "set:../../Other.wav") is None and editor.set_audio(song, "set:../song.json") is None
