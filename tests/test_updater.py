import hashlib
import subprocess
import io
import json
import urllib.error
from pathlib import Path

import pytest

from bridgework import updater


def test_versions_compare_numerically():
    assert updater.is_newer("v0.10.0", "0.9.9")
    assert updater.is_newer("0.2", "0.1.0")
    assert not updater.is_newer("v0.1.0", "0.1.0")
    with pytest.raises(updater.UpdateError):
        updater.parse_version("latest")


def test_asset_name_per_mac_type():
    assert updater.asset_name("v0.2.0", "arm64") == "Bridgework-0.2.0-arm64.zip"
    assert updater.asset_name("0.2", "x86_64") == "Bridgework-0.2.0-x86_64.zip"


class _Resp(io.BytesIO):
    def __enter__(self): return self
    def __exit__(self, *a): self.close()


def _opener(payload=None, code=None):
    def opener(req):
        assert req.get_header("Authorization") is None          # public repo: no token is ever sent
        if code:
            raise urllib.error.HTTPError(req.full_url, code, "x", {}, None)
        return _Resp(json.dumps(payload).encode())
    return opener


def _release(version="0.2.0"):
    name = updater.asset_name(version)
    return {"tag_name": "v" + version, "body": "Fixes",
            "assets": [{"name": name, "url": "https://api.github.com/assets/1", "size": 10, "digest": "sha256:" + "ab" * 32,
                        "browser_download_url": f"https://github.com/samuelpendergrass/bridgework/releases/download/v{version}/{name}"}]}


def test_status_finds_a_newer_release():
    st = updater.status(_opener(_release("99.0.0")))
    assert st["update"] and st["latest"] == "99.0.0" and st["error"] is None


def test_status_up_to_date():
    st = updater.status(_opener(_release(updater.__version__)))
    assert not st["update"]


def test_status_release_without_a_zip_for_this_mac():
    rel = _release("99.0.0")
    rel["assets"] = []
    st = updater.status(_opener(rel))
    assert not st["update"] and "no download" in st["error"]


def test_status_reports_rate_limits_and_errors_without_raising():
    assert "an hour" in updater.status(_opener(code=403))["error"]
    assert "500" in updater.status(_opener(code=500))["error"]


def test_latest_release_reads_the_digest_and_the_checksum_file():
    rel = _release("99.0.0")
    name = rel["assets"][0]["name"]
    rel["assets"].append({"name": name + ".sha256", "size": 90,
                          "browser_download_url": "https://github.com/x/y/releases/download/v99.0.0/" + name + ".sha256"})
    got = updater.latest_release(_opener(rel))
    assert got["sha256"] == "ab" * 32 and got["sha256_url"].endswith(".sha256")
    assert got["asset_url"].startswith("https://github.com/")


def test_install_refuses_when_run_from_source():
    quit_called = []
    updater.install({"asset_url": "x", "version": "9.9.9"}, quit_after=lambda: quit_called.append(1))
    assert "from source" in updater.PROGRESS["error"] and updater.PROGRESS["stage"] == ""
    assert not quit_called


def _dl_opener(files):
    def opener(req):
        assert req.get_header("Authorization") is None
        return _Resp(files[req.full_url])
    return opener


def test_download_checks_the_sha256_and_reports_progress(tmp_path: Path):
    data = b"x" * 600_000
    good = hashlib.sha256(data).hexdigest()
    zurl, surl = "https://github.com/x/y/releases/download/v9/a.zip", "https://github.com/x/y/releases/download/v9/a.zip.sha256"
    files = {zurl: data, surl: f"{good}  a.zip\n".encode()}
    updater._progress(done=0, total=len(data))
    rel = {"asset_url": zurl, "size": len(data), "sha256": good, "sha256_url": surl}
    updater.download(rel, tmp_path / "z", _dl_opener(files))
    assert updater.PROGRESS["done"] == len(data) and (tmp_path / "z").read_bytes() == data


def test_a_download_that_doesnt_match_is_never_kept(tmp_path: Path):
    zurl = "https://github.com/x/y/releases/download/v9/a.zip"
    rel = {"asset_url": zurl, "size": 3, "sha256": "0" * 64}
    with pytest.raises(updater.UpdateError, match="checksum"):
        updater.download(rel, tmp_path / "z", _dl_opener({zurl: b"abc"}))
    assert not (tmp_path / "z").exists()


def test_no_checksum_or_disagreeing_checksums_install_nothing(tmp_path: Path):
    zurl, surl = "https://github.com/x/y/releases/download/v9/a.zip", "https://github.com/x/y/releases/download/v9/a.zip.sha256"
    with pytest.raises(updater.UpdateError, match="no checksum"):
        updater.download({"asset_url": zurl, "size": 3}, tmp_path / "z", _dl_opener({zurl: b"abc"}))
    files = {zurl: b"abc", surl: ("1" * 64 + "  a.zip").encode()}
    with pytest.raises(updater.UpdateError, match="disagree"):
        updater.download({"asset_url": zurl, "size": 3, "sha256": "2" * 64, "sha256_url": surl}, tmp_path / "z",
                         _dl_opener(files))


def test_downloads_only_come_from_github(tmp_path: Path):
    good = hashlib.sha256(b"abc").hexdigest()
    with pytest.raises(updater.UpdateError, match="isn't on GitHub"):
        updater.download({"asset_url": "https://example.test/a.zip", "size": 3, "sha256": good}, tmp_path / "z",
                         _dl_opener({}))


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
    out = updater.changes_since("0.1.1", _opener(rels))
    assert [c["version"] for c in out] == ["0.1.3", "0.1.2"]
    assert out[1]["items"] == ["Older"]


def test_no_releases_yet_is_good_news_not_an_error():
    def opener(req):
        raise urllib.error.HTTPError(req.full_url, 404, "x", {}, None)
    st = updater.status(opener)
    assert st["error"] is None and "newest version" in st["note"] and not st["update"]


def test_unpack_finds_the_app_under_an_earlier_name(tmp_path: Path, monkeypatch):
    from bridgework import updater
    for old in ("StemBridge.app", "Tracks Builder.app"):
        into = tmp_path / old.split(".")[0].replace(" ", "")
        (into / old / "Contents" / "MacOS").mkdir(parents=True)
        monkeypatch.setattr(updater.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0, "", ""))
        assert updater.unpack(tmp_path / "x.zip", into) == into / old


def test_the_old_github_token_leaves_the_shared_config(tmp_path: Path, monkeypatch):
    from bridgework import app, layout
    root = tmp_path / "Tracks"
    (root / "Library").mkdir(parents=True)
    layout.write_settings(root, {"github_token": "old", "gap": 2})
    forgot = []
    monkeypatch.setattr(updater, "forget_old_token", lambda: forgot.append(1))
    app.forget_old_github_token(root)
    assert layout.read_settings(root) == {"gap": 2} and forgot == [1]
