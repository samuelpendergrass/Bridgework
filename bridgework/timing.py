"""Where a slow request spends its time, written to the app's log.

Opening a service reads a lot from the Drive (the Library's folders, each song's files and sets), and on
Google Drive any of it can be slow. A request wrapped in `timed()` adds up its phases; when it takes longer
than `slow` seconds, one line goes to the log, such as

    Opened Sunday · Dec 20 in 6.4 s: plan 0.1 s · find songs 5.9 s (of which library walk 5.2 s) · preview 0.3 s · checks 0.1 s

so the log says which part to make faster. Quick requests log nothing.
"""
from __future__ import annotations

import contextlib
import threading
import time
from typing import Optional

from .applog import log

_local = threading.local()
INSIDE = {"library walk": "find songs"}       # a part timed inside another phase: shown within it


class Phases:
    def __init__(self, label: str):
        self.label = label
        self.started = time.time()
        self.order: list = []           # phase names, in the order first seen
        self.secs: dict = {}
        self.notes: list = []

    def add(self, name: str, secs: float) -> None:
        if name not in self.secs:
            self.order.append(name)
            self.secs[name] = 0.0
        self.secs[name] += secs

    def note(self, text: str) -> None:
        if text not in self.notes:
            self.notes.append(text)

    def line(self) -> str:
        total = time.time() - self.started
        parts = []
        for n in self.order:
            if INSIDE.get(n) in self.secs:
                continue                # shown with the phase it happens in
            inner = [f"{k} {self.secs[k]:.1f} s" for k in self.order if INSIDE.get(k) == n]
            parts.append(f"{n} {self.secs[n]:.1f} s" + (f" (of which {', '.join(inner)})" if inner else ""))
        return f"{self.label} in {total:.1f} s: " + (" · ".join(parts) or "no phases") + \
            (f" ({'; '.join(self.notes)})" if self.notes else "")


def current() -> Optional[Phases]:
    return getattr(_local, "t", None)


@contextlib.contextmanager
def timed(label: str, slow: float = 1.0):
    """Time a request's phases; log them when the whole took longer than `slow` seconds."""
    outer = current()
    if outer is not None:               # already timed further out: phases add to that one
        yield outer
        return
    t = _local.t = Phases(label)
    try:
        yield t
    finally:
        _local.t = None
        if time.time() - t.started >= slow:
            log.info(t.line())


@contextlib.contextmanager
def phase(name: str):
    """Add the time spent inside this block to the current request's `name`."""
    t0 = time.time()
    try:
        yield
    finally:
        t = current()
        if t is not None:
            t.add(name, time.time() - t0)


def add(name: str, secs: float) -> None:
    t = current()
    if t is not None:
        t.add(name, secs)


def note(text: str) -> None:
    t = current()
    if t is not None:
        t.note(text)
