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
