"""What both pages share (ui.js), run in Node. Skipped where Node isn't installed."""
import json
import re
import shutil
import subprocess

import pytest

from bridgework import app, editor

UI = (app.PAGE_FILE.parent / "ui.js").read_text(encoding="utf-8").replace("__GC__", "{}")
PAGES = {"app": app.PAGE_FILE.read_text(encoding="utf-8"), "editor": editor.PAGE}


def run(js: str):
    out = subprocess.run(["node", "-e", "var window={addEventListener(){}};" + UI + js], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node")
def test_times_round_before_they_are_split():
    got = run("console.log(JSON.stringify([239.7,59.6,0,65,3599.6,3845,-30,-0.2,null,undefined].map(clock)))")
    assert got == ["4:00", "1:00", "0:00", "1:05", "1:00:00", "1:04:05", "−0:30", "0:00", "", ""]
    fine = run("console.log(JSON.stringify([59.996,62.35,-3.5,0].map(fineClock)))")
    assert fine == ["1:00.00", "1:02.35", "−0:03.50", "0:00.00"]


def test_the_pages_have_no_time_or_progress_bar_of_their_own():
    for name, page in PAGES.items():
        assert not re.search(r"Math\.floor\(\w+/60\)\s*\+\s*\":\"", page), f"{name}: use clock() from ui.js"
        assert "progfill" not in page and "<progress" not in page and 'h("progress"' not in page, f"{name}: use progBar()"


def test_the_pages_ask_and_tell_with_the_shared_windows():
    for name, page in PAGES.items():
        assert not re.search(r"(?<![\w.])(alert|confirm|prompt)\(", page), f"{name}: use toast, tell, ask or askText from ui.js"
        assert 'class:"scrim' not in page and 'class:"dialog"' not in page, f"{name}: open windows with popup() from ui.js"


def test_the_marks_are_shared_and_only_shared():
    css = (app.PAGE_FILE.parent / "ui.css").read_text(encoding="utf-8")
    for rule in (".bsdot{", ".bsm{", ".bscard{"):
        assert rule in css
        for name, page in PAGES.items():
            assert "\n" + rule not in page, f"{name}: the marks' looks are in ui.css"
    for name, page in PAGES.items():
        assert "bsMark(" in page and "const bsMark" not in page and "function bsMark" not in page, f"{name}: use bsMark from ui.js"


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node")
def test_leaving_with_unsaved_changes_offers_save_and_stays_if_it_fails():
    # a stand-in page: each element is what was set on it, and the window is what popup() was given
    got = run("""
const el=()=>({setAttribute(){},append(...k){this.kids=k},focus(){},classList:{toggle(){}}});
var document={createElement:el};let W=null;
popup=(title,kids,o)=>W={title,kids,o,close(){o.closed()}};
const parts=()=>{const [leave,stay,save]=W.kids[2].kids;return {leave,stay,save,err:W.kids[1]}},out=[];
(async()=>{
 let p=askLeave("x",async()=>out.push("saved"));await parts().save.onclick();out.push(await p);
 p=askLeave("x",async()=>out.push("never"));out.push(await askLeave("again",()=>{}));parts().stay.onclick();out.push(await p);
 p=askLeave("x",async()=>out.push("never"));parts().leave.onclick();out.push(await p);
 let left=false;p=askLeave("x",async()=>{out.push(W.o.locked());throw new Error("Drive is full")});p.then(()=>{left=true});
 await parts().save.onclick();out.push(left,parts().err.hidden,parts().err.textContent,W.o.locked());
 parts().stay.onclick();out.push(await p);
 console.log(JSON.stringify(out))})()""")
    assert got == ["saved", True, False, False, True, True, False, False, "Not saved: Drive is full", False, False]


def test_every_leave_question_offers_save():
    for name, page in PAGES.items():
        assert "Leave without saving?" not in page, f"{name}: use askLeave() from ui.js"


def test_save_is_filled_with_the_accent_while_something_isnt_saved():
    assert '"btn"+(ED.dirty?" primary":"")' in PAGES["app"]  # the Song editor's, in the app's title bar
    assert 'id:"savebtn",class:bwDirty()?"primary":""' in PAGES["editor"]  # and on its own
    assert "dirty:bwDirty()" in PAGES["editor"]  # changes on any tab count, not only the open one
