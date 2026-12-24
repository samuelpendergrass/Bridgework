"""The open service's tab in the top bar, and the sidebar that shrinks beside a song outside it (app_page.html)."""
import json
import re
import shutil
import subprocess

import pytest

from bridgework import als, app, libcache, made, songcache
from bridgework import song_import as si
from test_full_service import _tracks_folder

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


def test_a_songs_circle_has_its_groups_color_in_the_live_set(tmp_path, monkeypatch):
    """The page's order for the colors is the build's: a song with no tracks has no group and uses up no color."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setattr(libcache, "_mem", None)
    monkeypatch.setattr(songcache, "_facts", None)
    root = _tracks_folder(tmp_path / "Tracks")
    raw = {"title": "Bare Song", "key": "G", "bpm": 90, "sections": [{"name": "Verse 1", "bars": 4}, {"name": "Ending", "bars": 1}]}
    made.create(root / "Library", root / "Config", raw, "")
    (root / "Config").mkdir(exist_ok=True)
    titles = {"a": "Quiet Harbor", "b": "Bare Song", "c": "Morning Road", "d": "Quiet Harbor"}
    state = {"plan": {"id": "made-up", "local": True, "service_type": "Sunday", "title": "Example", "date": "2026-11-22"},
             "plan_items": [{"id": i, "position": n, "kind": "song", "title": t, "key": ""} for n, (i, t) in enumerate(titles.items(), 1)]}
    folder = root / "Services" / "Sunday" / "2026-11-22 Sunday - Example"
    folder.mkdir(parents=True)
    (folder / "service.json").write_text(json.dumps(state))

    groups = app._plan_payload(root, "1", "made-up")["preview"]["groups"]
    assert groups == {"a": 0, "c": 1, "d": 2}
    xml = als.read_als(folder / app.build_service(root, "1", "made-up", 1.0, "Default")["file"])
    built = [(t.name.split(" ")[0], int(re.search(r'<Color Value="(\d+)"', t.body(xml)).group(1)))
             for t in als.tracks(xml) if t.body(xml).startswith("<GroupTrack") and t.name.split(" ")[0] in ("Quiet", "Bare", "Morning")]
    assert built == [(titles[i].split(" ")[0], si.song_color(si.COLORS_DEFAULT, k)) for i, k in groups.items()]


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node")
def test_the_circles_follow_settings_colors():
    js = between("const LIVE_COLORS=", "let colorsState") + between("function songLive(", "const STRIP_ICON") + """
const SET={colors:{songs:[23,47,3]}},at=k=>LIVE_COLORS.indexOf(k);
const laid={preview:{groups:{a:0,c:1,d:3}}},not={preview:null};
console.log(JSON.stringify([at(songLive(laid,{id:"a",folder:"f"},0)),songLive(laid,{id:"b",folder:"f"},1),at(songLive(laid,{id:"c",folder:"f"},2)),at(songLive(laid,{id:"d",folder:"f"},3)),
 at(songLive(not,{id:"c",folder:"f"},2)),inkOn("#F7F47C"),inkOn("#1A2F96"),inkOn("#3C3C3C")]))"""
    r = subprocess.run(["node", "-e", js], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout) == [23, None, 47, 23, 3, "dark", "light", "light"]


def test_the_closed_service_panel_keeps_its_timeline():
    """Closed, its title bar holds the service's own timeline, length and buffer, and using them doesn't open it."""
    ui = (app.PAGE_FILE.parent / "ui.js").read_text(encoding="utf-8")
    assert '!c.closest(".foldkeep")' in ui and "if(o.drawn)o.drawn(open)" in ui
    assert 'class:"ovmini foldkeep"' in PAGE and "card.mine=[track,len,num]" in PAGE


def test_a_songs_click_stops_at_its_end(tmp_path, monkeypatch):
    """What Listen and Play song get: a download's own Click counts on through its ring-out, so they stop it at the End."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setattr(libcache, "_mem", None)
    monkeypatch.setattr(songcache, "_facts", None)
    root = _tracks_folder(tmp_path / "Tracks")
    ending = {"name": "Ending", "bars": 2}
    for title, end in (("Plain", ending), ("Kept", {**ending, "click": True})):
        made.create(root / "Library", root / "Config", {"title": title, "key": "C", "bpm": 120, "numerator": 4,
                                                        "count_in": 1, "sections": [{"name": "Verse", "bars": 2}, end]})
    # the song in full; arrangements made in Bridgework: ending on the End, on two of them, on none, and with one
    # in the middle; then songs without tracks: the click off in the Ending (the default), and switched on there
    plays = [("Morning Road", None, 40), ("Morning Road", ["Chorus", "Verse 1", "Ending"], 40),
             ("Morning Road", ["Verse 1", "Ending", "Ending"], 24), ("Morning Road", ["Verse 1", "Chorus"], 40),
             ("Morning Road", ["Ending", "Chorus"], 28), ("Plain", None, 12), ("Kept", None, 20)]
    ids = [str(i) for i in range(len(plays))]
    state = {"plan": {"id": "made-up", "local": True, "service_type": "Sunday", "title": "Example", "date": "2026-11-22"},
             "plan_items": [{"id": i, "position": int(i) + 1, "kind": "song", "title": t, "key": "C"}
                            for i, (t, _s, _e) in zip(ids, plays)],
             "songs": {i: {"key": "C", "arrangement": {"name": "Turned", "sequence": s}}
                       for i, (_t, s, _e) in zip(ids, plays) if s}}
    folder = root / "Services" / "Sunday" / "2026-11-22 Sunday - Example"
    folder.mkdir(parents=True)
    (folder / "service.json").write_text(json.dumps(state))
    got = app.listen_songs(root, "1", "made-up", ids)
    assert not got["notes"]
    assert [got["songs"][i]["click_end"] for i in ids] == [e for *_, e in plays]


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node")
def test_the_click_is_silent_from_there_and_nothing_else_is():
    js = """
const buf=()=>{const d=[new Float32Array(100).fill(1),new Float32Array(100).fill(1)];return {sampleRate:10,length:100,getChannelData:c=>d[c]}};
""" + between("function lsClickOff", "async function lsMix") + """
const at=s=>{const b=buf();lsClickOff(b,s);return [0,1].map(c=>b.getChannelData(c).reduce((a,x)=>a+x,0))};
console.log(JSON.stringify([at(4),at(-1),at(60)]))"""
    r = subprocess.run(["node", "-e", js], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout) == [[40, 40], [0, 0], [100, 100]]
