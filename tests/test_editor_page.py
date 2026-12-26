"""The Song editor's page, put together from editor_page/ (one file per part of the editor)."""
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
