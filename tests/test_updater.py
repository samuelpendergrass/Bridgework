import subprocess
import io
import json
import urllib.error
from pathlib import Path

import pytest

from bridgeworks import updater


def test_versions_compare_numerically():
    assert updater.is_newer("v0.10.0", "0.9.9")
    assert updater.is_newer("0.2", "0.1.0")
    assert not updater.is_newer("v0.1.0", "0.1.0")
    with pytest.raises(updater.UpdateError):
        updater.parse_version("latest")


def test_asset_name_per_mac_type():
    assert updater.asset_name("v0.2.0", "arm64") == "Bridgeworks-0.2.0-arm64.zip"
    assert updater.asset_name("0.2", "x86_64") == "Bridgeworks-0.2.0-x86_64.zip"


class _Resp(io.BytesIO):
    def __enter__(self): return self
    def __exit__(self, *a): self.close()


def _opener(payload=None, code=None):
    def opener(req):
        assert req.get_header("Authorization") == "Bearer tok"
        if code:
            raise urllib.error.HTTPError(req.full_url, code, "x", {}, None)
        return _Resp(json.dumps(payload).encode())
    return opener


def _release(version="0.2.0"):
    name = updater.asset_name(version)
    return {"tag_name": "v" + version, "body": "Fixes",
            "assets": [{"name": name, "url": "https://api.github.com/assets/1", "size": 10}]}


def test_status_finds_a_newer_release():
    st = updater.status("tok", _opener(_release("99.0.0")))
    assert st["update"] and st["latest"] == "99.0.0" and st["error"] is None


def test_status_up_to_date():
    st = updater.status("tok", _opener(_release(updater.__version__)))
    assert not st["update"]


def test_status_release_without_a_zip_for_this_mac():
    rel = _release("99.0.0")
    rel["assets"] = []
    st = updater.status("tok", _opener(rel))
    assert not st["update"] and "no download" in st["error"]


def test_status_reports_bad_token_and_missing_release_without_raising():
    assert "token" in updater.status("tok", _opener(code=401))["error"]
    assert "releases" in updater.status("tok", _opener(code=404))["error"]


def test_no_token_asks_for_one(monkeypatch):
    monkeypatch.setattr(updater, "load_token", lambda: None)
    assert "token" in updater.status()["error"]


def test_install_refuses_when_run_from_source():
    quit_called = []
    updater.install({"asset_url": "x", "version": "9.9.9"}, quit_after=lambda: quit_called.append(1))
    assert "from source" in updater.PROGRESS["error"] and updater.PROGRESS["stage"] == ""
    assert not quit_called


def test_download_reports_progress(tmp_path: Path, monkeypatch):
    class R(io.BytesIO):
        def __enter__(self): return self
        def __exit__(self, *a): self.close()
    data = b"x" * 600_000
    class Opener:
        def open(self, req, timeout=None): return R(data)
    monkeypatch.setattr(updater.urllib.request, "build_opener", lambda *a: Opener())
    updater._progress(done=0, total=len(data))
    updater.download({"asset_url": "https://example.test/a", "size": len(data)}, tmp_path / "z", "tok")
    assert updater.PROGRESS["done"] == len(data)


def test_swap_script_is_valid_bash(tmp_path: Path):
    import subprocess
    f = tmp_path / "swap.sh"
    f.write_text(updater.SWAP_SCRIPT)
    assert subprocess.run(["bash", "-n", str(f)]).returncode == 0


def test_swap_script_replaces_the_app_and_restores_on_failure(tmp_path: Path):
    """Runs the real script with `ditto` and `open` stubbed (they are Mac-only)."""
    import os, subprocess
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    (bin_ / "ditto").write_text('#!/bin/bash\n[ -n "$FAIL" ] && exit 1\ncp -R "$1" "$2"\n')
    (bin_ / "open").write_text('#!/bin/bash\necho "$1" >> "$OPENED"\n')
    (bin_ / "xattr").write_text("#!/bin/bash\nexit 0\n")
    for x in bin_.iterdir():
        x.chmod(0o755)
    script = tmp_path / "swap.sh"
    script.write_text(updater.SWAP_SCRIPT)

    def run(fail):
        work = tmp_path / ("w" + str(bool(fail)))
        old, new = work / "Apps" / "T.app", work / "tmp" / "new" / "T.app"
        old.mkdir(parents=True); new.mkdir(parents=True)
        (old / "v").write_text("old"); (new / "v").write_text("new")
        env = dict(os.environ, PATH=f"{bin_}:{os.environ['PATH']}", OPENED=str(work / "opened"))
        if fail:
            env["FAIL"] = "1"
        subprocess.run(["bash", str(script), str(old), str(new), "999999"], env=env, check=True, timeout=30)
        return old, work

    old, work = run(False)
    assert (old / "v").read_text() == "new" and not Path(str(old) + ".previous").exists()
    assert (work / "opened").read_text().strip() == str(old)
    old, work = run(True)
    assert (old / "v").read_text() == "old"          # the old app is put back


NOTES = """## What's Changed
* Updates: visible progress and a working Check button by @samuelpendergrass in https://github.com/x/y/pull/47
* Fix the thing by @someone in https://github.com/x/y/pull/48

## New Contributors
* @someone made their first contribution in https://github.com/x/y/pull/48

**Full Changelog**: https://github.com/x/y/compare/v0.1.2...v0.1.3"""


def test_parse_notes_keeps_titles_only():
    assert updater.parse_notes(NOTES) == ["Updates: visible progress and a working Check button", "Fix the thing"]
    assert updater.parse_notes("") == []


def test_changes_since_lists_every_newer_release_newest_first():
    rels = [{"tag_name": "v0.1.3", "body": NOTES}, {"tag_name": "v0.1.2", "body": "## What's Changed\n* Older by @a in https://x/1"},
            {"tag_name": "v0.1.1", "body": ""}, {"tag_name": "v0.2.0", "body": "", "draft": True}]
    out = updater.changes_since("0.1.1", "tok", _opener(rels))
    assert [c["version"] for c in out] == ["0.1.3", "0.1.2"]
    assert out[1]["items"] == ["Older"]


def test_no_releases_but_visible_repo_is_good_news_not_an_error():
    calls = []
    def opener(req):
        calls.append(req.full_url)
        if req.full_url.endswith("/releases/latest"):
            raise urllib.error.HTTPError(req.full_url, 404, "x", {}, None)
        return _Resp(json.dumps({"full_name": "x/y"}).encode())
    st = updater.status("tok", opener)
    assert st["error"] is None and "newest version" in st["note"] and not st["update"]


def test_hidden_repo_still_reports_the_token_problem():
    def opener(req):
        raise urllib.error.HTTPError(req.full_url, 404, "x", {}, None)
    st = updater.status("tok", opener)
    assert st["error"] and "token" in st["error"] and not st.get("note")


def test_unpack_finds_the_app_under_an_earlier_name(tmp_path: Path, monkeypatch):
    from bridgeworks import updater
    for old in ("StemBridge.app", "Tracks Builder.app"):
        into = tmp_path / old.split(".")[0].replace(" ", "")
        (into / old / "Contents" / "MacOS").mkdir(parents=True)
        monkeypatch.setattr(updater.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0, "", ""))
        assert updater.unpack(tmp_path / "x.zip", into) == into / old
