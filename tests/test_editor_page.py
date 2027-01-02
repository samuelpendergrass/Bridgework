"""The Song editor's page, put together from editor_page/ (one file per part of the editor)."""
import json
import re
import shutil
import subprocess

import pytest

from bridgework import editor


def test_every_file_is_in_the_page_once():
    assert {f"{n}.js" for n in editor.PAGE_JS} | {"page.html", "editor.css"} == \
        {p.name for p in editor.PAGE_FOLDER.iterdir() if not p.name.startswith(".")}
    assert len(set(editor.PAGE_JS)) == len(editor.PAGE_JS)
    assert "__EDITOR_" not in editor.PAGE
    for n in editor.PAGE_JS:
        text = (editor.PAGE_FOLDER / f"{n}.js").read_text(encoding="utf-8")
        assert text.endswith("\n") and editor.PAGE.count(text) == 1, n


def test_a_function_is_declared_once_across_the_files():
    names = [m for n in editor.PAGE_JS for m in re.findall(
        r"^(?:async )?function (\w+)\(", (editor.PAGE_FOLDER / f"{n}.js").read_text(encoding="utf-8"), re.M)]
    assert sorted(names) == sorted(set(names))


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node")
def test_the_whole_script_parses(tmp_path):
    f = tmp_path / "editor.js"
    f.write_text("".join((editor.PAGE_FOLDER / f"{n}.js").read_text(encoding="utf-8") for n in editor.PAGE_JS), encoding="utf-8")
    got = subprocess.run(["node", "--check", str(f)], capture_output=True, text=True, timeout=60)
    assert got.returncode == 0, got.stderr


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node")
def test_a_copy_gets_a_name_that_can_be_saved():
    """Whatever the folder's length: cut to 52 letters, a 51-letter folder's copy lost its " copy" and had the folder's own name."""
    page = editor.PAGE
    js = page[page.index("const arrTidy="):page.index("function addArr(a)")]
    js = "let folder,arrs=[];const defaultArr=()=>({name:folder}),allArrs=()=>[defaultArr(),...arrs];" + js + """
const out=[],long="Somewhere Song (Live)-The Example Band With A Long Name-Ab-69.50bpm";
for(let n=20;n<=long.length;n++){folder=long.slice(0,n);arrs=[];for(let k=0;k<3;k++)arrs.push({name:uniqueName(k===2?arrs[0].name:folder," copy")});
 out.push([folder,arrs.map(a=>a.name),arrs.map(a=>nameWhy(a.name,a))])}
folder="Song";arrs=[{name:"One"},{name:"Two"}];
console.log(JSON.stringify({out,slash:uniqueName("Key / Live"),why:["one","Two","song","a/b"," ","Three"].map(n=>!!nameWhy(n,arrs[1]))}))"""
    r = subprocess.run(["node", "-e", js], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    got = json.loads(r.stdout)
    for folder, names, why in got["out"]:
        saved = editor.clean_arrangements([{"name": n, "sequence": []} for n in names], folder)      # (raises if it can't be)
        assert [a["name"] for a in saved] == names and why == ["", "", ""] and " copy" in names[0]
    assert got["slash"] == "Key - Live"
    assert got["why"] == [True, False, True, True, True, False]


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node")
def test_a_click_puts_the_playhead_exactly_there():
    """Not on the nearest bar. Lyrics recorded from a click still start on a bar, so a near miss doesn't skip a section's first slide."""
    page = editor.PAGE
    take = lambda a, b: page[page.index(a):page.index(b, page.index(a))]
    js = ("let S={numerator:4,bpm:120},ap=null,apP=0,apUntil=null,arrLayout=null,ctRec=null,ctPlay=null,soloPlay=null,scrubBeats=0,ctPos=0,"
          "posBeats=0,playing=null,rec=null;const apStop=()=>{},apPaint=apStop,apPlay=apStop,stemTick=apStop,tick=apStop,beatsNow=()=>7.3;"
          + take("function apSeek(", "function apPaint(") + take("function seek(", "function soloArgs(")
          + take("let clickedAt=", "// the whole song: every section") + """
apSeek(9.3);seek(21.7);seekTap(24.4);const out=[apP,scrubBeats,ctPos,posBeats,recordBeat()];
posBeats=30.5;out.push(recordBeat());playing={};rec={};out.push(recordBeat());console.log(JSON.stringify(out))""")
    r = subprocess.run(["node", "-e", js], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout) == [9.3, 21.7, 21.7, 24.4, 24, 30.5, 7.3]


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node")
def test_arrangements_are_read_again_when_the_sections_change():
    """They name sections by number: saved as they were before a merge, they'd play the wrong ones."""
    page = editor.PAGE
    js = """
let arrs=null,arrSel=0,arrDirty=false,arrLayoutKey="x",arrHist=[],arrPos=-1;const VER=false,arrSnap=()=>JSON.stringify(arrs);
const arr=(name,audio)=>({name,sequence:[{name:"V",audio}]}),song=(n,...a)=>({sections:Array.from({length:n},(_,i)=>({name:"s"+i,start:i*8})),settings:{arrangements:a}});
let S=song(5,arr("A",4),arr("B",4));
""" + page[page.index("let arrFrom=null;"):page.index("function allArrs()")] + """
const out={},now=()=>[arrs.map(a=>a.sequence[0].audio).join(),arrSel,arrHist.length,arrPos];
arrInit();arrSel=2;arrHist.push("step");arrPos=1;arrInit();out.same=now();
S=song(4,arr("A",3),arr("B",3));arrInit();out.merged=now();
arrHist.push("step");arrPos=1;S=song(3,arr("A",3),arr("B",3));arrInit();out.sections=now();
arrDirty=true;arrs[1].sequence[0].audio=1;S=song(4,arr("A",3),arr("B",3));arrInit();out.unsaved=now();
console.log(JSON.stringify(out))"""
    r = subprocess.run(["node", "-e", js], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout) == {"same": ["4,4", 2, 2, 1], "merged": ["3,3", 2, 1, 0], "sections": ["3,3", 2, 1, 0], "unsaved": ["3,1", 2, 1, 0]}


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node")
def test_undo_stays_on_the_arrangement_being_edited():
    """Not on the one that was open when the change before was made: at first that's the song as downloaded."""
    page = editor.PAGE
    between = lambda a, b: page[page.index(a):page.index(b)]
    js = """
let arrs=null,arrSel=0,arrDirty=false,arrLayoutKey="",arrBuild=null,bsel=[],barRange=null,barRows=[],barDot=null,said=[];const VER=false,document={getElementById:()=>null};
const S={sections:[],settings:{arrangements:["A","B","C"].map(name=>({name,sequence:["V","C"]}))}},setSel=l=>{bsel=l},selList=()=>bsel,toast=t=>said.push(t),draw=()=>{arrOpen=arrSel};
const allArrs=()=>[{name:"Song",sequence:["V","C"]},...arrs],curArr=()=>allArrs()[arrSel];
""" + between("let arrFrom=null;", "function allArrs()") + between("// undo: after each change", "// a song changed for one service (?version=1)") + between("function addArr(a)", "// the song's sections, each name once") + """
const open=i=>{arrSel=i;setSel([]);draw()},add=x=>{curArr().sequence.push(x);markArr()},del=()=>{arrs.splice(arrSel-1,1);arrSel=Math.max(0,arrSel-1);setSel([]);markArr()};
const at=()=>curArr().name+":"+curArr().sequence.join(""),go=d=>{arrGo(d);return at()},out={};
arrInit();draw();
open(2);add("x");setSel([1]);curArr().sequence[1]="D";markArr();
out.stays=[go(-1),bsel.length,go(-1),go(1),go(1),said.length];
open(1);add("y");open(3);out.other=[go(-1),said.length,go(-1),said.length];          // made on A, then on B, while C was open
open(3);add("z");open(0);addArr({name:"Copy",sequence:["V"]});out.added=[go(-1),go(1)];open(1);out.elsewhere=[go(-1),arrs.length];
go(1);open(2);del();out.deleted=[at(),go(-1),go(1)];open(3);out.back=[at(),go(-1)];
open(4);out.moved=[at(),go(1),arrs.length];
const n=arrHist.length;open(1);markArr();out.nothing=arrHist.length-n;
console.log(JSON.stringify(out))"""
    r = subprocess.run(["node", "-e", js], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    got = json.loads(r.stdout)
    assert got["stays"] == ["B:VCx", 1, "B:VC", "B:VCx", "B:VDx", 0]
    assert got["other"] == ["A:VC", 1, "B:VCx", 2]                 # goes to the change, and says so, rather than change what isn't on the page
    assert got["added"] == ["Song:VC", "Copy:V"] and got["elsewhere"] == ["A:VC", 3]
    assert got["deleted"] == ["A:VC", "B:VCx", "A:VC"] and got["back"] == ["Copy:V", "B:VCx"]
    assert got["moved"] == ["Copy:V", "Copy:V", 3]                 # the one that goes is before it: still on the same one
    assert got["nothing"] == 0
