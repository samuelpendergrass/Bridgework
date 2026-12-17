"""Updates for the packaged Mac app.

Releases are made by GitHub Actions when a version tag (v0.2.0) is pushed: one zip per
Mac type, `Bridgework-<version>-<arm64|x86_64>.zip`, holding `Bridgework.app`.
This module finds the newest release, downloads the zip for this Mac, swaps the app in
place and reopens it. Nothing happens by itself: checking is read only, and installing
only happens when someone presses Update (so nothing changes under a Sunday service).

The repo is public, so reading releases needs no token. Before installing, the download is
checked against its SHA-256: GitHub's own digest for the file, and the `.sha256` file the
Release workflow attaches beside it. A download that doesn't match is never installed.
Songs, settings and the Tracks folder are never touched: they live outside the app.
"""
from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import shutil
import ssl
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Callable, Optional, Tuple

from . import __version__
from . import planning_center as pc

REPO = "samuelpendergrass/bridgework"     # public
API = "https://api.github.com"
DOWNLOAD_HOST = "https://github.com/"
OLD_TOKEN_KEYCHAIN = ("Bridgework GitHub", "StemBridge GitHub", "Tracks Builder GitHub")   # from when the repo was private
APP_NAME = "Bridgework.app"
OLD_APP_NAMES = ("StemBridge.app", "Tracks Builder.app")     # names before the renames, newest first
USER_AGENT = f"Bridgework/{__version__}"


# What the page shows while an update runs: {"stage", "done", "total", "error"} (stage is "" when idle).
PROGRESS = {"stage": "", "done": 0, "total": 0, "error": None, "version": None}


def _progress(**kw) -> None:
    PROGRESS.update(kw)


class UpdateError(Exception):
    """Anything the person can read and act on."""
    code = None   # the HTTP status, when GitHub gave one


class NoReleases(UpdateError):
    """Nothing has been published (so there is nothing newer)."""


# --- versions -------------------------------------------------------------------

def parse_version(text: str) -> Tuple[int, ...]:
    """'v0.2.10' -> (0, 2, 10). Anything else is an error rather than a guess."""
    m = re.fullmatch(r"v?(\d+(?:\.\d+){0,2})", (text or "").strip())
    if not m:
        raise UpdateError(f"Unrecognised version “{text}”.")
    nums = [int(x) for x in m.group(1).split(".")]
    return tuple(nums + [0] * (3 - len(nums)))


def is_newer(candidate: str, current: str = __version__) -> bool:
    return parse_version(candidate) > parse_version(current)


def arch() -> str:
    return "arm64" if platform.machine().lower() in ("arm64", "aarch64") else "x86_64"


def asset_name(version: str, machine: str = None) -> str:
    return f"Bridgework-{'.'.join(map(str, parse_version(version)))}-{machine or arch()}.zip"


# --- where the running app is -------------------------------------------------------

def frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def app_bundle() -> Optional[Path]:
    """The .app this process runs from (None when run from source)."""
    if not frozen():
        return None
    for p in Path(sys.executable).resolve().parents:
        if p.suffix == ".app":
            return p
    return None


# --- the old GitHub token -------------------------------------------------------------

def forget_old_token() -> None:
    """Remove the read-only GitHub token an older Bridgework kept in this Mac's Keychain."""
    for name in OLD_TOKEN_KEYCHAIN:
        try:
            subprocess.run(["security", "delete-generic-password", "-s", name], capture_output=True)
        except FileNotFoundError:   # not a Mac
            return


# --- talking to GitHub --------------------------------------------------------------

def _request(url: str, accept: str = "application/vnd.github+json"):
    headers = {"Accept": accept, "User-Agent": USER_AGENT, "X-GitHub-Api-Version": "2022-11-28"}
    return urllib.request.Request(url, headers=headers, method="GET")


def _open(req, timeout: int = 30):
    return urllib.request.urlopen(req, context=pc._ssl_context(), timeout=timeout)


def _get_json(url: str, opener: Callable = None) -> dict:
    opener = opener or _open
    try:
        with opener(_request(url)) as resp:
            return json.loads(resp.read().decode())
    except urllib.error.HTTPError as e:
        if e.code in (403, 429):    # without a token GitHub allows 60 checks an hour from one address
            raise UpdateError("GitHub is limiting update checks from this network for now. "
                              "Try again in an hour.") from e
        if e.code == 404:
            err = UpdateError("No releases found.")
            err.code = 404
            raise err from e
        raise UpdateError(f"GitHub answered {e.code}.") from e
    except urllib.error.URLError as e:
        raise UpdateError(f"Couldn't reach GitHub: {e.reason}") from e


def _sha256_of(digest: str) -> Optional[str]:
    """GitHub's asset digest ("sha256:<hex>") -> the hex, or None."""
    m = re.fullmatch(r"sha256:([0-9a-f]{64})", (digest or "").strip().lower())
    return m.group(1) if m else None


def latest_release(opener: Callable = None) -> dict:
    """The newest release for this Mac: {version, tag, notes, asset_url, size, sha256, sha256_url}
    (asset_url None if that release has no zip for this Mac type)."""
    try:
        rel = _get_json(f"{API}/repos/{REPO}/releases/latest", opener)
    except UpdateError as e:
        if e.code != 404:
            raise
        raise NoReleases("No releases have been published yet, so you're on the newest version.") from e
    version = ".".join(map(str, parse_version(rel["tag_name"])))
    want = asset_name(version)
    assets = rel.get("assets", [])
    asset = next((a for a in assets if a.get("name") == want), None)
    side = next((a for a in assets if a.get("name") == want + ".sha256"), None)
    return {"version": version, "tag": rel["tag_name"], "notes": (rel.get("body") or "").strip(),
            "asset_url": asset.get("browser_download_url") if asset else None,
            "size": asset["size"] if asset else 0,
            "sha256": _sha256_of(asset.get("digest")) if asset else None,
            "sha256_url": side.get("browser_download_url") if side else None}


def parse_notes(body: str) -> list:
    """GitHub's generated notes -> short lines: "* Title by @who in https://…/pull/9" becomes "Title"."""
    items, keep = [], True
    for line in (body or "").splitlines():
        line = line.strip()
        if line.startswith("#"):
            keep = "what's changed" in line.lower()
            continue
        if keep and line.startswith(("* ", "- ")):
            text = re.sub(r"\s+by @\S+\s+in\s+\S+$", "", line[2:]).strip()
            if text:
                items.append(text)
    return items


def changes_since(current: str = __version__, opener: Callable = None) -> list:
    """What's new in every release newer than `current`, newest first: [{version, items}]. Best effort."""
    try:
        rels = _get_json(f"{API}/repos/{REPO}/releases?per_page=20", opener)
        out = []
        for r in rels:
            if r.get("draft") or r.get("prerelease"):
                continue
            v = ".".join(map(str, parse_version(r["tag_name"])))
            if is_newer(v, current):
                out.append({"version": v, "items": parse_notes(r.get("body"))})
        return sorted(out, key=lambda c: parse_version(c["version"]), reverse=True)
    except (UpdateError, ValueError, TypeError, KeyError, AttributeError):
        return []


def status(opener: Callable = None) -> dict:
    """What Settings shows. Never raises: problems come back as `error`."""
    out = {"version": __version__, "packaged": frozen(), "arch": arch(), "latest": None, "update": False,
           "error": None}
    try:
        rel = latest_release(opener)
    except NoReleases as e:
        out["note"] = str(e)
        return out
    except UpdateError as e:
        out["error"] = str(e)
        return out
    out["latest"] = rel["version"]
    out["update"] = is_newer(rel["version"])
    if out["update"]:
        out["size"] = rel["size"]
        out["changes"] = changes_since(__version__, opener)
    if out["update"] and not rel["asset_url"]:
        out["update"] = False
        out["error"] = f"Version {rel['version']} has no download for this Mac ({arch()}) yet."
    return out


def _github_url(url: str) -> str:
    if not (url or "").startswith(DOWNLOAD_HOST):
        raise UpdateError("The update's download address isn't on GitHub.")
    return url


def expected_sha256(rel: dict, opener: Callable = None) -> str:
    """The zip's SHA-256 from GitHub's digest and the release's .sha256 file. Both must agree when
    both are there; with neither, there's nothing to check against, so nothing is installed."""
    opener = opener or _open
    found = [rel["sha256"]] if rel.get("sha256") else []
    if rel.get("sha256_url"):
        try:
            with opener(_request(_github_url(rel["sha256_url"]), "application/octet-stream")) as resp:
                m = re.match(r"\s*([0-9a-fA-F]{64})\b", resp.read(4096).decode("utf-8", "replace"))
        except urllib.error.URLError as e:
            raise UpdateError(f"Couldn't fetch the update's checksum: {getattr(e, 'reason', e)}") from e
        if not m:
            raise UpdateError("The update's checksum file isn't readable.")
        found.append(m.group(1).lower())
    if not found:
        raise UpdateError("This release has no checksum to check the download against, so it won't be "
                          "installed. Download it from GitHub by hand.")
    if len(set(found)) > 1:
        raise UpdateError("The update's checksums disagree, so it won't be installed.")
    return found[0]


def download(rel: dict, dest: Path, opener: Callable = None) -> Path:
    """Fetch the release zip into dest and check its SHA-256 before anything uses it."""
    opener = opener or (lambda req: _open(req, timeout=60))
    want = expected_sha256(rel, opener)
    h = hashlib.sha256()
    try:
        with opener(_request(_github_url(rel["asset_url"]), "application/octet-stream")) as resp, \
                open(dest, "wb") as f:
            while True:
                chunk = resp.read(1 << 18)
                if not chunk:
                    break
                f.write(chunk)
                h.update(chunk)
                _progress(done=PROGRESS["done"] + len(chunk))
    except urllib.error.URLError as e:
        raise UpdateError(f"Download failed: {getattr(e, 'reason', e)}") from e
    if rel.get("size") and dest.stat().st_size != rel["size"]:
        dest.unlink(missing_ok=True)
        raise UpdateError("The download was cut short. Try again.")
    if h.hexdigest() != want:
        dest.unlink(missing_ok=True)
        raise UpdateError("The download doesn't match its checksum, so it wasn't installed. Try again.")
    return dest


# --- swapping the app ---------------------------------------------------------------

SWAP_SCRIPT = """#!/bin/bash
# Wait for the old app to quit, swap in the new one, reopen it. Keeps the old copy until the
# new one is in place, and puts it back if anything fails.
# DEST is where the new app goes: the same place, under the app's current name (an app still
# called "StemBridge.app" or "Tracks Builder.app" becomes "Bridgework.app" beside it).
OLD="$1"; NEW="$2"; PID="$3"; DEST="${4:-$1}"; BAK="$OLD.previous"
for _ in $(seq 1 100); do kill -0 "$PID" 2>/dev/null || break; sleep 0.2; done
rm -rf "$BAK"
mv "$OLD" "$BAK" || exit 1
if [ "$DEST" != "$OLD" ] && [ -e "$DEST" ]; then rm -rf "$DEST"; fi
if ditto "$NEW" "$DEST"; then
  xattr -dr com.apple.quarantine "$DEST" 2>/dev/null
  rm -rf "$BAK" "$(dirname "$(dirname "$NEW")")"
else
  rm -rf "$DEST"; mv "$BAK" "$OLD"; DEST="$OLD"
fi
open "$DEST"
"""


def unpack(zip_path: Path, into: Path) -> Path:
    """Unzip with ditto (keeps the code signature and permissions) and return the .app inside."""
    r = subprocess.run(["ditto", "-x", "-k", str(zip_path), str(into)], capture_output=True, text=True)
    if r.returncode != 0:
        raise UpdateError(f"Couldn't unpack the update: {r.stderr.strip()}")
    app = into / APP_NAME
    if not app.is_dir():
        for old in OLD_APP_NAMES:
            if (into / old).is_dir():
                app = into / old
                break
    if not (app / "Contents" / "MacOS").is_dir():
        raise UpdateError("The download isn't a Bridgework app.")
    return app


def install(rel: dict, quit_after: Callable[[], None]) -> None:
    """Download, unpack and hand over to the swap script, then quit so it can run.
    Meant to run in a background thread: the page polls PROGRESS."""
    _progress(stage="Starting", done=0, total=rel.get("size") or 0, error=None, version=rel.get("version"))
    work = None
    try:
        bundle = app_bundle()
        if bundle is None:
            raise UpdateError("This copy runs from source, so update it with git pull instead.")
        if not os.access(bundle.parent, os.W_OK):
            raise UpdateError(f"Can't write to {bundle.parent}. Move Bridgework to Applications "
                              "(or another folder you own) and try again.")
        work = Path(tempfile.mkdtemp(prefix="bridgework-update-"))
        _progress(stage="Downloading")
        zip_path = download(rel, work / "update.zip")
        _progress(stage="Unpacking")
        new_app = unpack(zip_path, work / "new")
        zip_path.unlink()
        script = work / "swap.sh"
        script.write_text(SWAP_SCRIPT, encoding="utf-8")
        script.chmod(0o755)
    except Exception as e:
        if work:
            shutil.rmtree(work, ignore_errors=True)
        _progress(stage="", error=str(e))
        return
    _progress(stage="Restarting")
    subprocess.Popen(["/bin/bash", str(script), str(bundle), str(new_app), str(os.getpid()),
                      str(bundle.parent / APP_NAME)],
                     start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    quit_after()
