"""Settings > Colors: the pages' themes (themes.py) and the church's section colors (pro_build.py)."""
import json
import re
import threading
import urllib.request

import pytest

from bridgework import app, editor, pro_build, themes
from bridgework import layout as paths
from bridgework import song_import as si

SHARED = "".join((app.PAGE_FILE.parent / n).read_text(encoding="utf-8") for n in ("ui.css", "ui.js"))
PAGES = {"app": app.PAGE_FILE.read_text(encoding="utf-8"), "editor": editor.PAGE}
SET_INLINE = {"c", "cf", "hl", "name", "sidew", "ctw", "ctk", "ctr", "ctf"}  # given on the element itself (sidew is a width, ct… a drawn controller's size and knobs), or an example in a comment


@pytest.mark.parametrize("page", PAGES)
@pytest.mark.parametrize("theme", themes.THEMES)
def test_every_color_a_page_names_is_in_every_theme(page, theme):
    named = set(re.findall(r"var\(--([\w-]+)", SHARED + PAGES[page] + themes.THEMES[theme].get(page, "")))
    named = {n for n in named if n != "tint"}                                 # var(--tint${i})
    given = set(re.findall(r"--([\w-]+):", themes.css(theme, page)))
    assert named - given - SET_INLINE == set()
    for n in re.findall(r'tok\("([\w-]+)"\)', PAGES[page]):
        assert n in given


def test_a_theme_only_uses_known_names():
    for t in themes.THEMES.values():
        assert set(t["tokens"]) | set(t.get("editor_tokens", {})) <= set(themes.CLASSIC)


@pytest.mark.parametrize("page", PAGES)
def test_the_pages_styles_name_colors_instead_of_spelling_them(page):
    """A color written out in a page's CSS wouldn't change with the theme: only black, white and shadows may be."""
    css = re.sub(r"url\([^)]*\)", "", PAGES[page].split("<style>", 1)[1].split("</style>", 1)[0])
    css += (app.PAGE_FILE.parent / "ui.css").read_text(encoding="utf-8")
    assert set(x.lower() for x in re.findall(r"#[0-9a-fA-F]{6}\b|#[0-9a-fA-F]{3}\b", css)) <= {"#fff", "#000", "#111", "#1a1a1a", "#333"}


def test_an_unknown_theme_is_the_default():
    assert themes.clean("classic") == "classic"
    assert themes.clean("from-a-newer-version") == themes.clean(None) == themes.clean(["x"]) == themes.DEFAULT


def test_church_section_colors_keep_only_changes():
    assert pro_build.clean_section_colors({"chorus": "#112233", "verse": "#3375c6", "tag": "red", "nope": "#112233"}) == {"chorus": "#112233"}
    assert pro_build.clean_section_colors(None) == {}
    got = pro_build.section_colors({"section_colors": {"chorus": "#112233"}})
    assert got["chorus"] == got["chorus 1"] == "#112233" and got["chorus 2"] == "#8C1A3C"


def _song(tmp_path, colors=None):
    d = tmp_path / "Library" / "Folder" / "A Song"
    d.mkdir(parents=True)
    if colors:
        si.save_settings(d, {"colors": colors})
    return d


def test_a_song_beats_the_church_which_beats_the_built_in(tmp_path):
    paths.write_settings(tmp_path, {"section_colors": {"chorus": "#112233", "chorus 2": "#445566", "tag": "#778899"}})
    d = _song(tmp_path)
    color = lambda n: pro_build.group_color(n, pro_build.colors_for(d))
    assert [color(n) for n in ("Chorus 1", "Chorus 2", "Chorus 9", "Tag", "Verse 2")] == ["#112233", "#445566", "#112233", "#778899", "#245894"]
    si.save_settings(d, {"colors": {"chorus": "#ABCDEF", "rap": "#010203"}})
    assert [color(n) for n in ("Chorus", "Chorus 2", "Tag", "Rap")] == ["#ABCDEF", "#ABCDEF", "#778899", "#010203"]


def test_settings_save_the_theme_here_and_section_colors_for_everyone(tmp_path, monkeypatch):
    monkeypatch.setattr(app, "config_path", lambda: tmp_path / "mac" / "app.json")
    d = _song(tmp_path)
    srv = app.ThreadingHTTPServer(("127.0.0.1", 0), app.make_handler({"root": tmp_path}))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_address[1]}"

    def ask(path, body=None):
        req = urllib.request.Request(url + path, data=json.dumps(body).encode() if body is not None else None,
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req) as r:
            return r.read().decode()
    try:
        assert json.loads(ask("/api/app/settings"))["theme"] == themes.DEFAULT
        got = json.loads(ask("/api/app/settings", {"theme": "classic", "section_colors": {"bridge": "#0a0b0c"}}))
        assert got["theme"] == "classic" and got["section_colors"] == {"bridge": "#0A0B0C"}
        assert json.loads((tmp_path / "mac" / "app.json").read_text())["theme"] == "classic"
        assert paths.read_settings(tmp_path)["section_colors"] == {"bridge": "#0A0B0C"}
        page = ask("/")
        assert "--accent:#F2A541" in page and '"bridge": "#0A0B0C"' in page and "__THEME__" not in page
        assert '"bridge": "#0A0B0C"' in editor.page(d) and "--accent:#E0A84F" in editor.page(d)
        assert "section_colors" not in paths.read_settings(tmp_path) or ask("/api/app/settings", {"section_colors": {}})
        assert "section_colors" not in paths.read_settings(tmp_path)
    finally:
        srv.shutdown()
        srv.server_close()


def test_both_pages_get_the_shared_look_once(tmp_path):
    for html in (app.app_page(tmp_path).decode(), editor.page(_song(tmp_path))):
        assert not re.findall(r"__(?:UI_CSS|UI_JS|GC|THEME)__", html)
        assert html.count("const GROUP_COLORS=") == 1
        for name in ("sectionColor", "foldable", "foldCard", "recall", "store"):
            assert html.count(f"function {name}(") == 1


def test_the_mac_app_and_the_package_carry_the_shared_files():
    top = app.PAGE_FILE.parent.parent
    for name in ("app_page.html", "chat_page.js", "controllers.js", "find.js", "ui.css", "ui.js", "editor_page"):
        assert name in (top / "packaging" / "build_mac.sh").read_text() and name in (top / "pyproject.toml").read_text()
