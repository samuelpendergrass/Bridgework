"""What a connected MIDI controller sends, so pressing a pad in Settings > Controllers fills in its message (CoreMIDI, through ctypes).

The app's page opens in whatever browser the Mac uses, and Safari can't read MIDI, so the app itself listens. One thread
keeps CoreMIDI's client for as long as the app runs (Mac only), and is joined to the controllers only while the page is asking:
heard() keeps it going, and it lets go LINGER seconds after the last ask.
"""
from __future__ import annotations

import ctypes
import sys
import threading
import time
from typing import List, Optional, Tuple

from . import midi_ports

LINGER = 6.0        # seconds of listening after the page last asked
SAME = 0.4          # a fader or a bouncing pad: the same control again within this long is one press
KEEP = 50


def messages(data: bytes) -> List[Tuple[str, int, int, int]]:
    """The presses in one packet: (note or cc, channel 1 to 16, number, value). A note's release, a button's release
    (a control change under 64) and everything else a controller sends are left out."""
    out, i, n = [], 0, len(data)
    while i < n:
        status = data[i]
        if status < 0x80 or status >= 0xF0:         # system exclusive, clock, and the data bytes of what was skipped
            i += 1
            continue
        size = 1 if 0xC0 <= status < 0xE0 else 2
        rest = data[i + 1:i + 1 + size]
        i += 1 + size
        if len(rest) < size or max(rest) > 127:
            continue
        kind = {0x90: "note", 0xB0: "cc"}.get(status & 0xF0)
        if (kind == "note" and rest[1] > 0) or (kind == "cc" and rest[1] >= 64):
            out.append((kind, (status & 0x0F) + 1, rest[0], rest[1]))
    return out


def packets(at: int, arm: bool) -> List[bytes]:
    """The data of each packet in the MIDIPacketList at an address: a 4-byte count, then for each packet an 8-byte time,
    a 2-byte length and the data. On Apple silicon the next packet begins on a multiple of 4."""
    out, count = [], int.from_bytes(ctypes.string_at(at, 4), "little")
    at += 4
    for _ in range(count):
        size = int.from_bytes(ctypes.string_at(at + 8, 2), "little")
        out.append(ctypes.string_at(at + 10, size))
        at += 10 + size
        if arm:
            at = (at + 3) & ~3
    return out


class Heard:
    """The latest presses, each with a number that counts up, so the page asks for what came after the last it saw."""

    def __init__(self):
        self.lock, self.n, self.items, self.last = threading.Lock(), 0, [], None

    def add(self, device: str, got: List[Tuple[str, int, int, int]], now: Optional[float] = None) -> None:
        now = time.monotonic() if now is None else now
        with self.lock:
            for kind, channel, number, value in got:
                this = (device, kind, channel, number)
                again = self.last and self.last[0] == this and now - self.last[1] < SAME
                self.last = (this, now)
                if again:
                    continue
                self.n += 1
                self.items = self.items[-KEEP + 1:] + [{"n": self.n, "device": device, "type": kind, "channel": channel,
                                                        "number": number, "value": value}]

    def since(self, n: Optional[int]) -> dict:
        with self.lock:
            return {"n": self.n, "heard": [] if n is None else [x for x in self.items if x["n"] > n]}


HEARD = Heard()
_lock = threading.Lock()
_wanted = 0.0
_thread: Optional[threading.Thread] = None
_state = {"ok": sys.platform == "darwin", "devices": [], "ready": False}


def heard(since: Optional[int] = None) -> dict:
    """{"ok": whether this computer can listen, "ready": listening now, "devices": the inputs joined, "n", "heard": the presses
    after number `since`}. Starts listening when it isn't; without `since` it only says where the count is."""
    global _wanted, _thread
    if sys.platform == "darwin":
        with _lock:
            _wanted = time.monotonic() + LINGER
            if _thread is None or not _thread.is_alive():
                _thread = threading.Thread(target=_run, name="midi-listen", daemon=True)
                _thread.start()
    return {**_state, **HEARD.since(since)}


def _run() -> None:
    try:
        _listen()
    except (OSError, AttributeError, ValueError, RuntimeError) as e:
        print(f"MIDI: can't listen ({e})", file=sys.stderr)
        _state.update(ok=False, ready=False, devices=[])


def _listen() -> None:
    """Join every input while the page is asking, and look for newly plugged in ones twice a second. CoreMIDI tells a
    process about new devices through the run loop of the thread that made its client, so that loop runs here."""
    import platform
    midi, cf = ctypes.CDLL(midi_ports.CORE_MIDI), ctypes.CDLL(midi_ports.CORE_FOUNDATION)
    u32, ref, arm = ctypes.c_uint32, ctypes.c_void_p, platform.machine() == "arm64"
    read_proc = ctypes.CFUNCTYPE(None, ref, ref, ref)
    cf.CFStringCreateWithCString.argtypes, cf.CFStringCreateWithCString.restype = [ref, ctypes.c_char_p, u32], ref
    cf.CFRunLoopRunInMode.argtypes, cf.CFRunLoopRunInMode.restype = [ref, ctypes.c_double, ctypes.c_ubyte], ctypes.c_int32
    for name, args in (("MIDIClientCreate", [ref, ref, ref, ctypes.POINTER(u32)]),
                       ("MIDIInputPortCreate", [u32, ref, read_proc, ref, ctypes.POINTER(u32)]),
                       ("MIDIPortConnectSource", [u32, u32, ref]), ("MIDIPortDisconnectSource", [u32, u32])):
        f = getattr(midi, name)
        f.argtypes, f.restype = args, ctypes.c_int32
    names = {}                      # an input's number -> its name

    @read_proc
    def came(packet_list, _port, source):
        try:
            got = [m for data in packets(packet_list, arm) for m in messages(data)]
            if got:
                HEARD.add(names.get(source or 0, ""), got)
        except Exception as e:      # nothing may be raised into CoreMIDI
            print(f"MIDI: {e}", file=sys.stderr)

    client, port, label = u32(), u32(), cf.CFStringCreateWithCString(None, b"Bridgework", midi_ports.UTF8)
    for err in (midi.MIDIClientCreate(label, None, None, ctypes.byref(client)),
                midi.MIDIInputPortCreate(client, label, came, None, ctypes.byref(port))):
        if err:
            raise RuntimeError(f"CoreMIDI error {err}")
    mode = ref.in_dll(cf, "kCFRunLoopDefaultMode")
    joined, looked = {}, 0.0
    while True:
        now = time.monotonic()
        if now > _wanted:
            for end in joined:
                midi.MIDIPortDisconnectSource(port, end)
            if joined or _state["ready"]:
                joined = {}
                _state.update(ready=False, devices=[])
        elif now - looked > 0.5 or not _state["ready"]:
            looked, here = now, dict(midi_ports.endpoints(midi, cf, "Source"))
            for end in [e for e in joined if e not in here]:
                midi.MIDIPortDisconnectSource(port, end)
                joined.pop(end)
            for end, name in here.items():
                names[end] = name
                if end not in joined and not midi.MIDIPortConnectSource(port, end, end):
                    joined[end] = name
            _state.update(ready=True, devices=sorted(set(joined.values())))
        began = time.monotonic()
        cf.CFRunLoopRunInMode(mode, 0.1, 0)
        if time.monotonic() - began < 0.05:         # a run loop with nothing in it returns at once
            time.sleep(0.1)
