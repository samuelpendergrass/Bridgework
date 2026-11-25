"""The app's log: one file a day per Mac in the shared Config folder, so a problem on any Mac can be
read from any other.

    Config/Logs/<Mac name>/bridgeworks-<YYYY-MM-DD>.log

Kept for KEEP_DAYS days. Logged: startup, every change the page asks for (POSTs), errors and
their tracebacks, and each service build with the numbers behind it. Nothing secret is written:
request bodies are never logged.
"""
from __future__ import annotations

import datetime as _dt
import logging
import re
import sys
import threading
from pathlib import Path
from typing import Optional

KEEP_DAYS = 14
log = logging.getLogger("bridgeworks")
_STATE: dict = {"dir": None}


def _safe(name: str) -> str:
    return re.sub(r"[^\w .-]+", "_", name).strip() or "Mac"


class _DailyFile(logging.Handler):
    """Writes to bridgeworks-<today>.log, switching files at midnight."""

    def __init__(self, folder: Path):
        super().__init__()
        self.folder = folder
        self._day, self._fh = None, None

    def _file(self):
        day = _dt.date.today().isoformat()
        if day != self._day:
            if self._fh:
                self._fh.close()
            self.folder.mkdir(parents=True, exist_ok=True)
            self._fh = open(self.folder / f"bridgeworks-{day}.log", "a", encoding="utf-8")
            self._day = day
        return self._fh

    def emit(self, record):
        try:
            fh = self._file()
            fh.write(self.format(record) + "\n")
            fh.flush()
        except Exception:        # a log that can't be written (the Drive is away) never stops the app
            pass


class _Tee:
    """Copies what's written to stderr (tracebacks from request threads) into the log."""

    def __init__(self, stream):
        self.stream = stream
        self._buf = threading.local()

    def write(self, s):
        try:
            self.stream.write(s)
        except Exception:
            pass
        buf = getattr(self._buf, "text", "") + s
        *lines, rest = buf.split("\n")
        self._buf.text = rest
        for ln in lines:
            if ln.strip():
                log.error(ln)
        return len(s)

    def flush(self):
        try:
            self.stream.flush()
        except Exception:
            pass

    def __getattr__(self, name):
        return getattr(self.stream, name)


def prune(folder: Path, keep: int = KEEP_DAYS, today: Optional[_dt.date] = None) -> None:
    today = today or _dt.date.today()
    for f in folder.glob("bridgeworks-*.log"):
        m = re.match(r"bridgeworks-(\d{4}-\d{2}-\d{2})\.log$", f.name)
        try:
            if m and (today - _dt.date.fromisoformat(m.group(1))).days >= keep:
                f.unlink()
        except (OSError, ValueError):
            pass


def setup(config_dir: Path, mac: str, version: str = "") -> Path:
    """Start logging to Config/Logs/<mac>/. Safe to call again (e.g. after the Tracks folder changes)."""
    folder = Path(config_dir) / "Logs" / _safe(mac)
    if _STATE["dir"] == folder:
        return folder
    for h in list(log.handlers):
        if isinstance(h, _DailyFile):
            log.removeHandler(h)
    h = _DailyFile(folder)
    h.setFormatter(logging.Formatter("%(asctime)s %(levelname)-5s %(message)s", "%H:%M:%S"))
    log.addHandler(h)
    log.setLevel(logging.INFO)
    log.propagate = False
    if not isinstance(sys.stderr, _Tee):
        sys.stderr = _Tee(sys.stderr)
    _STATE["dir"] = folder
    try:
        prune(folder)
    except OSError:
        pass
    log.info("Bridgeworks %s started on %s", version or "?", mac)
    return folder


def folder() -> Optional[Path]:
    return _STATE["dir"]
