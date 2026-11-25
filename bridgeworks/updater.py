"""Updates for the packaged Mac app.

Releases are made by GitHub Actions when a version tag (v0.2.0) is pushed: one zip per
Mac type, `Bridgeworks-<version>-<arm64|x86_64>.zip`, holding `Bridgeworks.app`.
This module finds the newest release, downloads the zip for this Mac, swaps the app in
place and reopens it. Nothing happens by itself: checking is read only, and installing
only happens when someone presses Update (so nothing changes under a Sunday service).

The repo is private, so reading releases needs a read-only GitHub token (a fine-grained
token with "Contents: read" on this one repo). It's kept in the Keychain, like the
Planning Center one. Songs, settings and the Tracks folder are never touched: they live
outside the app.
"""
from __future__ import annotations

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

REPO = "samuelpendergrass/StemBridge"     # change to the new name once the repo is renamed (GitHub forwards the old one)
API = "https://api.github.com"
KEYCHAIN_SERVICE = "Bridgeworks GitHub"
pc.OLD_KEYCHAIN[KEYCHAIN_SERVICE] = ("StemBridge GitHub", "Tracks Builder GitHub")     # its names before the renames
APP_NAME = "Bridgeworks.app"
OLD_APP_NAMES = ("StemBridge.app", "Tracks Builder.app")     # names before the renames, newest first
USER_AGENT = f"Bridgeworks/{__version__}"


# What the page shows while an update runs: {"stage", "done", "total", "error"} (stage is "" when idle).
PROGRESS = {"stage": "", "done": 0, "total": 0, "error": None, "version": None}


def _progress(**kw) -> None:
    PROGRESS.update(kw)


class UpdateError(Exception):
    """Anything the person can read and act on."""
    code = None   # the HTTP status, when GitHub gave one


class NoReleases(UpdateError):
    """The token works, but nothing has been published (so there is nothing newer)."""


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
    return f"Bridgeworks-{'.'.join(map(str, parse_version(version)))}-{machine or arch()}.zip"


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


# --- the GitHub token ---------------------------------------------------------------

SHARED_TOKEN = None     # () -> the read-only token saved for every Mac in Config, set by the app


def load_token() -> Optional[str]:
    """This Mac's token (environment, then Keychain), else the one shared by every Mac."""
    if os.environ.get("TRACKS_BUILDER_GITHUB_TOKEN"):
        return os.environ["TRACKS_BUILDER_GITHUB_TOKEN"]
    try:
        r = pc._keychain("find-generic-password", "-s", KEYCHAIN_SERVICE, "-w")
        if r.returncode == 0 and r.stdout.strip():
            return r.stdout.strip()
    except FileNotFoundError:   # not a Mac
        pass
    try:
        return (SHARED_TOKEN() if SHARED_TOKEN else "") or None
    except Exception:
        return None


def save_token(token: str) -> None:
    token = token.strip()
    if not token:
        raise ValueError("Paste the GitHub token first.")
    pc._keychain("delete-generic-password", "-s", KEYCHAIN_SERVICE)
    r = pc._keychain("add-generic-password", "-s", KEYCHAIN_SERVICE, "-a", "github", "-w", token, "-U")
    if r.returncode != 0:
        raise RuntimeError(f"couldn't save to the Keychain: {r.stderr.strip()}")


# --- talking to GitHub --------------------------------------------------------------

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def _request(url: str, token: Optional[str], accept: str = "application/vnd.github+json"):
    headers = {"Accept": accept, "User-Agent": USER_AGENT, "X-GitHub-Api-Version": "2022-11-28"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return urllib.request.Request(url, headers=headers, method="GET")


def _get_json(url: str, token: Optional[str], opener: Callable = None) -> dict:
    opener = opener or (lambda req: urllib.request.urlopen(req, context=pc._ssl_context(), timeout=30))
    try:
        with opener(_request(url, token)) as resp:
            return json.loads(resp.read().decode())
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            raise UpdateError("Can't check for updates: GitHub didn't accept this Mac's token. Create a new "
                              "read-only token and save it below.") from e
        if e.code == 404:   # private repos answer 404 to a missing or wrong token
            err = UpdateError("Can't check for releases yet: this Mac's GitHub token may not have access "
                              "to the repo (see GitHub token below).")
            err.code = 404
            raise err from e
        raise UpdateError(f"GitHub answered {e.code}.") from e
    except urllib.error.URLError as e:
        raise UpdateError(f"Couldn't reach GitHub: {e.reason}") from e


def latest_release(token: Optional[str] = None, opener: Callable = None) -> dict:
    """The newest release for this Mac: {version, tag, notes, asset_url, size} (asset_url None if
    that release has no zip for this Mac type)."""
    token = token or load_token()
    if not token:
        raise UpdateError("Add a read-only GitHub token in Settings → About & updates to check for updates.")
    try:
        rel = _get_json(f"{API}/repos/{REPO}/releases/latest", token, opener)
    except UpdateError as e:
        if e.code != 404:
            raise
        _get_json(f"{API}/repos/{REPO}", token, opener)   # raises the token message if the repo is hidden
        raise NoReleases("No releases have been published yet, so you're on the newest version.") from e
    version = ".".join(map(str, parse_version(rel["tag_name"])))
    want = asset_name(version)
    asset = next((a for a in rel.get("assets", []) if a.get("name") == want), None)
    return {"version": version, "tag": rel["tag_name"], "notes": (rel.get("body") or "").strip(),
            "asset_url": asset["url"] if asset else None, "size": asset["size"] if asset else 0}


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


def changes_since(current: str = __version__, token: Optional[str] = None, opener: Callable = None) -> list:
    """What's new in every release newer than `current`, newest first: [{version, items}]. Best effort."""
    token = token or load_token()
    try:
        rels = _get_json(f"{API}/repos/{REPO}/releases?per_page=20", token, opener)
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


def status(token: Optional[str] = None, opener: Callable = None) -> dict:
    """What Settings shows. Never raises: problems come back as `error`."""
    out = {"version": __version__, "packaged": frozen(), "has_token": bool(token or load_token()),
           "arch": arch(), "latest": None, "update": False, "error": None}
    try:
        rel = latest_release(token, opener)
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
        out["changes"] = changes_since(__version__, token, opener)
    if out["update"] and not rel["asset_url"]:
        out["update"] = False
        out["error"] = f"Version {rel['version']} has no download for this Mac ({arch()}) yet."
    return out


def download(rel: dict, dest: Path, token: Optional[str] = None) -> Path:
    """Fetch the release zip into dest. GitHub answers with a redirect to signed storage, and
    that second request must NOT carry the token, so the redirect is followed by hand."""
    token = token or load_token()
    ctx = pc._ssl_context()
    opener = urllib.request.build_opener(_NoRedirect, urllib.request.HTTPSHandler(context=ctx))
    req = _request(rel["asset_url"], token, "application/octet-stream")
    try:
        try:
            resp = opener.open(req, timeout=60)
        except urllib.error.HTTPError as e:
            if e.code not in (301, 302, 303, 307, 308) or not e.headers.get("Location"):
                raise
            resp = urllib.request.urlopen(
                urllib.request.Request(e.headers["Location"], headers={"User-Agent": USER_AGENT}),
                context=ctx, timeout=60)
        with resp, open(dest, "wb") as f:
            while True:
                chunk = resp.read(1 << 18)
                if not chunk:
                    break
                f.write(chunk)
                _progress(done=PROGRESS["done"] + len(chunk))
    except urllib.error.URLError as e:
        raise UpdateError(f"Download failed: {getattr(e, 'reason', e)}") from e
    if rel.get("size") and dest.stat().st_size != rel["size"]:
        raise UpdateError("The download was cut short. Try again.")
    return dest


# --- swapping the app ---------------------------------------------------------------

SWAP_SCRIPT = """#!/bin/bash
# Wait for the old app to quit, swap in the new one, reopen it. Keeps the old copy until the
# new one is in place, and puts it back if anything fails.
# DEST is where the new app goes: the same place, under the app's current name (an app still
# called "StemBridge.app" or "Tracks Builder.app" becomes "Bridgeworks.app" beside it).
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
        raise UpdateError("The download isn't a Bridgeworks app.")
    return app


def install(rel: dict, quit_after: Callable[[], None], token: Optional[str] = None) -> None:
    """Download, unpack and hand over to the swap script, then quit so it can run.
    Meant to run in a background thread: the page polls PROGRESS."""
    _progress(stage="Starting", done=0, total=rel.get("size") or 0, error=None, version=rel.get("version"))
    work = None
    try:
        bundle = app_bundle()
        if bundle is None:
            raise UpdateError("This copy runs from source, so update it with git pull instead.")
        if not os.access(bundle.parent, os.W_OK):
            raise UpdateError(f"Can't write to {bundle.parent}. Move Bridgeworks to Applications "
                              "(or another folder you own) and try again.")
        work = Path(tempfile.mkdtemp(prefix="bridgeworks-update-"))
        _progress(stage="Downloading")
        zip_path = download(rel, work / "update.zip", token)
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
