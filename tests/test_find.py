"""Finding a place from the chat's box (find.js): the words someone new would type find the right place, and every place it lists is there."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from bridgework import app, chat, editor

HERE = app.PAGE_FILE.parent
FIND = (HERE / "find.js").read_text(encoding="utf-8")
PAGE = app.PAGE_FILE.read_text(encoding="utf-8")
SONGS = [{"title": t, "artist": a, "folder": t} for t, a in (
    ("All Hail", "The Band"), ("Harbor Light", "No Tracks"), ("In Time Alone", ""), ("Key Of Morning", ""), ("Do It Again", "Someone"))]

needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="needs Node")


def run(js: str):
    out = subprocess.run(["node", "-e", "var window={addEventListener(){}},document={addEventListener(){}};" + FIND + js],
                         capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def ask(*asked, here="", service=()):
    """For each thing typed: what it finds, as "Song: Place" (or either alone), best first."""
    return run(f"const o={{songs:{json.dumps(SONGS)},here:{json.dumps(here)},inService:f=>{json.dumps(list(service))}.includes(f)}};"
               f"console.log(JSON.stringify({json.dumps(asked)}.map(q=>findMatch(q,o).map(r=>[r.s&&r.s.title,r.p&&r.p.in+'/'+r.p.t].filter(Boolean).join(': ')))))")


@needs_node
def test_a_newcomers_words_find_the_place():
    want = {
        "pad": "Service/Pad between two songs",
        "where do I change the pad?": "Service/Pad between two songs",
        "drone": "Service/Pad between two songs",
        "gap": "Service/Time between songs",
        "metronome": "Song/Click, Guide and count-in",
        "stem mix": "Song/Mixes: volume and mute",
        "volume": "Song/Mixes: volume and mute",
        "transpose": "Service/Key for this service",
        "bpm": "Service/Tempo for this service",
        "dark mode": "Settings/Theme",
        "sign in": "Settings/Your name and Planning Center sign-in",
        "log in to planning center": "Settings/Your name and Planning Center sign-in",
        "spanish": "Song/Español lyrics",
        "typo": "Song/Lyrics and slides",
        "practice tracks": "Service/Rehearsal tracks for the whole set",
        "countdown": "Service/Countdown",
        "call to worship": "Service/Call to worship",
        "timecode": "Service/LTC timecode",
        "add a song": "Library/Add a song",
        "how do i import a multitracks download": "Library/Add a song",
        "offline": "Library/Keep a song on this Mac",
        "make the live set": "Service/Build the Live set",
        "looping": "Service/Loop a section, or hide its lyrics",
        "metronone": "Song/Click, Guide and count-in",
        "arangements": "Song/Arrangements",
        "new version": "Settings/Updates",
        "helix": "Song/MIDI and OSC cues",
        "midi output": "Settings/MIDI and OSC devices",
    }
    got = dict(zip(want, ask(*want)))
    assert {q: (r or [""])[0] for q, r in got.items()} == want


@needs_node
def test_songs_and_places_in_a_song():
    light, lyrics, key, kept, alone, again = ask("harbor", "take me to All Hail's lyrics", "key of all hail", "key of mor", "in time al", "do it again",
                                                 service=["All Hail"])
    assert light[0] == "Harbor Light"
    assert lyrics[0] == "All Hail: Song/Lyrics and slides"
    assert key[0] == "All Hail: Service/Key for this service" and "All Hail: Song/Key, tempo and meter" in key
    assert kept[0] == "Key Of Morning" and alone[0] == "In Time Alone" and again[0] == "Do It Again"
    for page in ("Service", "Song", "Library"):           # the page that's open only settles a tie
        assert ask("all hail lyrics", here=page, service=["All Hail"])[0][0] == "All Hail: Song/Lyrics and slides"
    # not in the open service: only what the song itself has
    assert not [r for r in ask("all hail key")[0] if "Service/" in r]


@needs_node
def test_nothing_sensible_finds_nothing_and_half_right_finds_the_nearest():
    none, near, empty = ask("zzqx", "purple pad", "  ")
    assert none == empty == []
    assert near and all("ad" in r for r in near[:1])


def test_every_place_is_in_the_app():
    """A panel, tab or menu that's renamed or taken out has to change here too."""
    sections = re.search(r"const SECTIONS=(\[.*?\]\]);", PAGE).group(1)
    tos = re.findall(r'at:"([^"]+)",to:"([\w-]+)/([\w-]+)"', FIND)
    assert len(tos) > 20
    for at, page, panel in tos:
        assert f'["{page}","{at.split(" › ")[0]}"]' in sections, (page, at)
        assert f'sec("{panel}"' in PAGE or f'"{panel}"' in PAGE, panel
    tools = re.findall(r'\{in:"Tools",t:"([^"]+)",to:"(\w+)"', FIND)
    assert tools == [(n, i) for i, n in re.findall(r'\{id:"(\w+)",(?:scope:"\w+",)?name:"([^"]+)"', PAGE)]
    tabs = dict(re.findall(r'\["(\w+)","([\w ]+)"\]', re.search(r"const TABS=(\[.*?\]\]);", editor.PAGE).group(1)))
    for at, tab in re.findall(r'\{in:"Song",t:"[^"]+",at:"([^"]+)",tab:"(\w+)"', FIND):
        assert tabs[tab] == at or at == "Import"
    for pane in re.findall(r'tab:"\w+",pane:"(\w+)"', FIND):
        assert re.search(rf'"{pane}"(?:,\{{[^\n]*)?\)', editor.PAGE), pane
    parts = re.findall(r'data-part="(\w+)"', FIND)
    assert len(parts) == 3
    for part in parts:
        assert f'"data-part":"{part}"' in PAGE, part
    for bar, text in re.findall(r'press:\["(\.\w+)","(\w+)"\]', FIND):
        assert f'{text} ▾' in PAGE and f'class:"{bar[1:]}' in PAGE or f'id="{bar[1:]}"' in PAGE
    for name in re.findall(r'"([^"]+)"', " ".join(re.findall(r"fdPart\(([^)]*)\)", FIND.split("const FIND=", 1)[1]))):
        assert re.search(rf'(?:field|fld|row|stepper)\("{name}"', PAGE), name


@needs_node
def test_return_goes_to_a_place_and_still_asks_a_question():
    """The first place is picked ahead of Return only when what's typed is looking for one."""
    places = ["pad", "stem mix", "where do I change the pad?", "how do I tag a song", "mute", "harbor light lyrics", "dark mode", "add a song", "open harbor light"]
    asks = ["when was harbor light last played", "mute the electric guitar", "play harbor light", "skip the bridge in all hail",
            "what key did they sing all hail in", "make a mix of all hail", "use the turnaround as the intro", "build the live set", "export rehearsal tracks for all hail"]
    got = run(f"console.log(JSON.stringify({json.dumps(places + asks)}.map(fdLooking)))")
    assert got == [True] * len(places) + [False] * len(asks)
    assert run('console.log(JSON.stringify(["Where do I ","where","how do we…","where is the pad"].map(fdAll)))') == [True, True, True, False]


def test_the_words_for_places_arent_taken_for_sections():
    """"countdown" or "click" mustn't open the song's sections over the place."""
    words = set(" ".join(re.findall(r'\{in:"[^}]*?w:"([^"]+)"', FIND)).split())
    taken = {w for w in words if chat._kind(w) and w not in chat.LOOSE}
    assert taken <= {"verse", "chorus", "bridge", "intro", "outro", "vamp", "instrument", "instruments"}


def test_the_chat_is_along_the_bottom_of_the_library_too():
    """Beside the folders, as it's beside the service order, and about the song that's open in the list."""
    page, chat = ((Path(app.__file__).parent / f).read_text(encoding="utf-8") for f in ("app_page.html", "chat_page.js"))
    assert 'chStripped=()=>view==="library"||' in chat and "openSong()" in chat.split("function chContext()")[1].split("\n\n")[0]
    assert page.index('<div id="foldside">') < page.index('<div id="work">') < page.index('<section id="chstrip"')
