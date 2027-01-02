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
