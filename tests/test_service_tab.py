"""The open service's tab in the top bar, and the sidebar that shrinks beside a song outside it (app_page.html)."""
import json
import re
import shutil
import subprocess

import pytest

from bridgework import app

PAGE = app.PAGE_FILE.read_text(encoding="utf-8")


def between(a: str, b: str) -> str:
    i = PAGE.index(a)
    return PAGE[i:PAGE.index(b, i)]


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node")
def test_the_sidebar_shrinks_beside_a_song_outside_the_service():
    js = """
const kept={};const recall=(k,d)=>k in kept?kept[k]:d,store=(k,v)=>{kept[k]=v},render=()=>{},SW={},window={innerWidth:1400};
let view="editor",ed={folder:"in"},SV={P:{items:[{song:true,folder:"in"},{kind:"header"}]}};
""" + between("let PEEK=null", "// the open service as the Services folder") + """
const out=[],see=()=>out.push(sideHidden());
see();                               // a song in the service: shown
ed.folder="out";see();               // one that isn't: a strip
SV.P=null;see();                     // another service is opening: as it was
SV.P={items:[{song:true,folder:"in"}]};
sideToggle();see();                  // opened by hand
ed.folder="in";see();ed.folder="out";see();   // only for that visit
view="services";see();               // the service itself: shown
out.push("tb.app.sidehide" in kept); // none of it changed the setting
view="editor";ed.folder="in";sideToggle();see();   // hidden by choice
console.log(JSON.stringify(out))"""
    r = subprocess.run(["node", "-e", js], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout) == [False, True, True, False, False, True, False, False, True]


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node")
def test_the_page_script_parses():
    for js in re.findall(r"<script>\n(.*?)</script>", PAGE, re.S):
        r = subprocess.run(["node", "--check", "-"], input=js, capture_output=True, text=True, timeout=60)
        assert r.returncode == 0, r.stderr


def test_the_page_never_says_service_editor():
    code = re.sub(r"/\*.*?\*/", "", PAGE, flags=re.S)
    said = [ln.strip()[:120] for ln in code.splitlines() if "Service editor" in re.sub(r"(^|\s)//.*", "", ln)]
    assert not said, "it's named by its service (svcTab), or called “the service”"
