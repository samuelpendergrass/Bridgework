"""The MIDI ports on this Mac, named as Live names them in a track's "MIDI To" and "MIDI From" (CoreMIDI, through ctypes).

Live writes a port as "Device (Port)", like "Network (Session 1)" or "IAC Driver (Bus 1)", and that name is how a set finds
it. A port called the same as its device is taken to be the device's name alone, and another app's virtual port to be its own.
"""
from __future__ import annotations

import ctypes
import sys
from typing import List, Tuple

CORE_MIDI = "/System/Library/Frameworks/CoreMIDI.framework/CoreMIDI"
CORE_FOUNDATION = "/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation"
UTF8 = 0x08000100


def live_name(device: str, port: str) -> str:
    device, port = device.strip(), port.strip()
    return f"{device} ({port})" if device and port and device != port else device or port


def outputs() -> List[str]:
    """Every output that's there now. [] when it can't be known (not a Mac)."""
    return _ports("Destination")


def inputs() -> List[str]:
    """Every input that's there now, the same way."""
    return _ports("Source")


def _ports(kind: str) -> List[str]:
    if sys.platform != "darwin":
        return []
    try:
        return _read(ctypes.CDLL(CORE_MIDI), ctypes.CDLL(CORE_FOUNDATION), kind)
    except (OSError, AttributeError, ValueError):
        return []


def _read(midi, cf, kind: str = "Destination") -> List[str]:
    return list(dict.fromkeys(name for _, name in endpoints(midi, cf, kind)))


def endpoints(midi, cf, kind: str) -> List[Tuple[int, str]]:
    """(CoreMIDI's number for it, its name) for every named input ("Source") or output ("Destination")."""
    u32, ref = ctypes.c_uint32, ctypes.c_void_p
    for name, args, res in ((f"MIDIGetNumberOf{kind}s", [], ctypes.c_ulong), (f"MIDIGet{kind}", [ctypes.c_ulong], u32),
                            ("MIDIEndpointGetEntity", [u32, ctypes.POINTER(u32)], ctypes.c_int32),
                            ("MIDIEntityGetDevice", [u32, ctypes.POINTER(u32)], ctypes.c_int32),
                            ("MIDIObjectGetStringProperty", [u32, ref, ctypes.POINTER(ref)], ctypes.c_int32)):
        f = getattr(midi, name)
        f.argtypes, f.restype = args, res
    cf.CFStringGetCString.argtypes, cf.CFStringGetCString.restype = [ref, ctypes.c_char_p, ctypes.c_long, u32], ctypes.c_ubyte
    cf.CFRelease.argtypes, cf.CFRelease.restype = [ref], None
    key = ref.in_dll(midi, "kMIDIPropertyName")

    def name_of(thing: int) -> str:
        got = ref()
        if not thing or midi.MIDIObjectGetStringProperty(thing, key, ctypes.byref(got)) or not got.value:
            return ""
        buf = ctypes.create_string_buffer(1024)
        ok = cf.CFStringGetCString(got, buf, len(buf), UTF8)
        cf.CFRelease(got)
        return buf.value.decode("utf-8", "replace") if ok else ""

    out = []
    for i in range(getattr(midi, f"MIDIGetNumberOf{kind}s")()):
        end, entity, device = getattr(midi, f"MIDIGet{kind}")(i), u32(), u32()
        if not midi.MIDIEndpointGetEntity(end, ctypes.byref(entity)):
            midi.MIDIEntityGetDevice(entity, ctypes.byref(device))
        n = live_name(name_of(device.value), name_of(end))
        if n:
            out.append((end, n))
    return out
