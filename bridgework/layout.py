"""Where things live in the Tracks folder.

    Tracks/
      Library/                      songs (each with its MultiTracks download and a Bridgework/ folder)
      Services/
        <service type>/
          <date> <service type> - <title>/
            service.json            our state; holds the Planning Center plan id
            <service type> <date>.als / .proplaylist     always the current set
            ProPresenter/           the playlist's presentations, loose
            history.jsonl           one line per event
            History/<stamp>/        what was there before each build
            Records/<stamp>.json    what each built set was made of, and the plan then (records.py)
        Old/                        services built before this layout
      Config/
        settings.json               defaults shared by every Mac
        Template/ Samples/ Videos/

Older folders keep the Template and Samples folders next to Library. Every lookup
here prefers the new place and falls back to the old one, so nothing breaks before
`migrate` runs; `migrate` moves things and never overwrites or deletes.
"""
from __future__ import annotations

import json
import re
import shutil
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from . import shared

CONFIG, SERVICES, OLD, DELETED = "Config", "Services", "Old", "_Deleted"
MOVED = ("Template", "Samples")          # folders that move into Config


def _safe(text: str) -> str:
    return re.sub(r'[\\/:*?"<>|]+', "-", text or "").strip()


# ---- Config ------------------------------------------------------------------------

def config_dir(root: Path) -> Path:
    return Path(root) / CONFIG


def config_for_song(song_folder: Path) -> Path:
    """The Tracks folder's Config, however deep in organizing folders the song is."""
    d = Path(song_folder).resolve().parent
    for _ in range(8):
        if d.name == "Library":
            return config_dir(d.parent)
        d = d.parent
    return config_dir(Path(song_folder).parent.parent)


def _moved_dir(root: Path, name: str) -> Path:
    new, old = config_dir(root) / name, Path(root) / name
    return old if old.is_dir() and not new.is_dir() else new


def template_dir(root: Path) -> Path:
    return _moved_dir(root, "Template")


def template_als(root: Path) -> Path:
    return template_dir(root) / "Template.als"


def samples_dir(root: Path) -> Path:
    return _moved_dir(root, "Samples")


def settings_path(root: Path) -> Path:
    return config_dir(root) / "settings.json"


def read_settings(root: Path) -> dict:
    try:
        data = shared.upgrade(settings_path(root), json.loads(settings_path(root).read_text(encoding="utf-8")))
        return {k: v for k, v in data.items() if k != "format"} if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def write_settings(root: Path, data: dict) -> dict:
    config_dir(root).mkdir(parents=True, exist_ok=True)
    shared.write_json(settings_path(root), data)
    return data


# ---- services ----------------------------------------------------------------------

def services_dir(root: Path) -> Path:
    return Path(root) / SERVICES


def service_folder_name(date: str, service_type: str, title: str) -> str:
    name = " ".join(x for x in (date, service_type) if x)
    return _safe(name + (f" - {title}" if title else ""))


def service_folder(root: Path, service_type: str, plan_id: str, date: str, title: str) -> Path:
    """The folder for a plan. A folder that already holds this plan's id is used whatever it's
    called now (the plan may have been renamed in Planning Center); otherwise the dated name."""
    type_dir = services_dir(root) / (_safe(service_type) or "Services")
    if plan_id and type_dir.is_dir():
        for d in sorted(type_dir.iterdir()):
            try:
                saved = json.loads((d / "service.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if isinstance(saved, dict) and str((saved.get("plan") or {}).get("id") or "") == str(plan_id):
                return d
    return type_dir / service_folder_name(date, service_type, title)


def find_by_plan(root: Path, plan_id: str) -> Optional[Path]:
    """The saved service folder that holds this Planning Center plan, if there is one."""
    base = services_dir(root)
    if not plan_id or not base.is_dir():
        return None
    for type_dir in sorted(base.iterdir()):
        if not type_dir.is_dir() or type_dir.name in (OLD, DELETED) or type_dir.name.startswith("."):
            continue
        for d in sorted(type_dir.iterdir()):
            try:
                saved = json.loads((d / "service.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if isinstance(saved, dict) and str((saved.get("plan") or {}).get("id") or "") == str(plan_id):
                return d
    return None


def set_file(folder: Path, service_type: str, date: str, ext: str) -> Path:
    """The service's current .als / .proplaylist, always under the same name."""
    return Path(folder) / f"{_safe(' '.join(x for x in (service_type, date) if x)) or 'Service'}{ext}"


PROJECT_INFO = "Ableton Project Info"
ABLESET = "AbleSet"
# AbleSet's own per-project folders worth starting from the template's; its Project File
# Cache and Setlists are made fresh for each project.
ABLESET_SEED = ("Settings", "Custom Styles", "Scripting", "Canvases")


def make_live_project(folder: Path, root: Path) -> List[str]:
    """Make `folder` a Live project, with the set at its top: an "Ableton Project Info"
    folder (Live finds a set's project by it, and AbleSet keeps its data next to it) and
    AbleSet's settings, MIDI mappings, styles and scripts from Config/Template/AbleSet.
    Only what's missing is added, so changes made in this project stay. Returns what was
    added (relative paths)."""
    folder, tdir, added = Path(folder), template_dir(root), []
    info = folder / PROJECT_INFO
    if not info.is_dir():
        info.mkdir(parents=True, exist_ok=True)
        added.append(PROJECT_INFO + "/")
    src = tdir / PROJECT_INFO
    for f in sorted(src.iterdir()) if src.is_dir() else []:
        if f.is_file() and not f.name.startswith(".") and f.suffix.lower() in (".cfg",) and not (info / f.name).exists():
            shutil.copy2(f, info / f.name)
            added.append(f"{PROJECT_INFO}/{f.name}")
    for sub in ABLESET_SEED:
        src = tdir / ABLESET / sub
        for f in sorted(src.rglob("*")) if src.is_dir() else []:
            if not f.is_file() or f.name.startswith("."):
                continue
            dest = folder / ABLESET / sub / f.relative_to(src)
            if not dest.exists():
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(f, dest)
                added.append(dest.relative_to(folder).as_posix())
    return added


def log(folder: Path, what: str, who: Optional[str] = None) -> None:
    """Append a line to the service's history.jsonl."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    line = {"at": time.strftime("%Y-%m-%dT%H:%M:%S"), "who": who or shared.whoami()["person"], "what": what}
    with open(folder / "history.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(line, ensure_ascii=False) + "\n")


def snapshot(folder: Path, files: List[Path]) -> Optional[Path]:
    """Copy the files that exist into History/<stamp>/ before they're overwritten."""
    have = [Path(f) for f in files if Path(f).is_file()]
    if not have:
        return None
    base = Path(folder) / "History" / time.strftime("%Y-%m-%d %H-%M-%S")
    dest, n = base, 2
    while dest.exists():
        dest, n = base.with_name(f"{base.name} ({n})"), n + 1
    dest.mkdir(parents=True)
    for f in have:
        shutil.copy2(f, dest / f.name)
    return dest


# ---- moving an older Tracks folder -----------------------------------------------------

def migration_plan(root: Path) -> List[Tuple[Path, Path]]:
    """What `migrate` would move: Template and Samples into Config, and the services that sit
    loose in Services (a .als, a .proplaylist, or an "<x> ProPresenter" folder) into Services/Old."""
    root = Path(root)
    moves: List[Tuple[Path, Path]] = []
    for name in MOVED:
        src, dst = root / name, config_dir(root) / name
        if src.is_dir() and not dst.exists():
            moves.append((src, dst))
    services = services_dir(root)
    if services.is_dir():
        for p in sorted(services.iterdir()):
            old_set = p.is_file() and p.suffix.lower() in (".als", ".proplaylist") and not p.name.startswith(".")
            old_pro = p.is_dir() and p.name.endswith(" ProPresenter")
            if (old_set or old_pro) and not (services / OLD / p.name).exists():
                moves.append((p, services / OLD / p.name))
    return moves


def migrate(root: Path, dry_run: bool = False, defaults: Optional[Dict] = None) -> List[Tuple[Path, Path]]:
    """Move an older Tracks folder to this layout. Nothing is overwritten or deleted, and a
    second run finds nothing left to move. `defaults` seeds Config/settings.json when it's missing."""
    moves = migration_plan(root)
    if dry_run:
        return moves
    for src, dst in moves:
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), str(dst))
    if defaults and not settings_path(root).exists():
        write_settings(Path(root), dict(defaults))
    elif not config_dir(root).exists():
        config_dir(root).mkdir(parents=True, exist_ok=True)
    return moves
