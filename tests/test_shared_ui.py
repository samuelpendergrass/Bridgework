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
    out = subprocess.run(["node", "-e", UI + js], capture_output=True, text=True, timeout=60)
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
