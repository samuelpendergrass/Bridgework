import ctypes
import subprocess
import sys
import time

import pytest

from bridgework import midi_listen


def test_presses_are_kept_and_releases_are_not():
    assert midi_listen.messages(bytes([0x99, 36, 100])) == [("note", 10, 36, 100)]
    assert midi_listen.messages(bytes([0x89, 36, 64, 0x99, 36, 0])) == []
    assert midi_listen.messages(bytes([0xB0, 41, 127, 0xB0, 41, 0])) == [("cc", 1, 41, 127)]
    # program change, pressure, the clock and system exclusive around a note
    assert midi_listen.messages(bytes([0xF8, 0xC9, 5, 0xD9, 90, 0xF0, 1, 2, 0xF7, 0x91, 60, 1])) == [("note", 2, 60, 1)]
    assert midi_listen.messages(bytes([0x99, 36])) == []


@pytest.mark.parametrize("arm", [True, False])
def test_packet_lists_are_walked(arm):
    raw = (2).to_bytes(4, "little")
    for data in (b"\x99\x24\x40", b"\xb0\x29\x7f"):
        raw += bytes(8) + len(data).to_bytes(2, "little") + data
        raw += bytes(-len(raw) % 4 if arm else 0)
    buf = ctypes.create_string_buffer(raw, len(raw) + 8)
    base = ctypes.addressof(buf)
    assert midi_listen.packets(base, arm) == [b"\x99\x24\x40", b"\xb0\x29\x7f"]


def test_heard_counts_up_and_a_moving_fader_is_one():
    h = midi_listen.Heard()
    h.add("nano", [("cc", 1, 0, 70), ("cc", 1, 0, 80)], now=1.0)
    h.add("nano", [("cc", 1, 0, 90)], now=1.3)
    h.add("nano", [("cc", 1, 41, 127)], now=1.4)
    h.add("nano", [("cc", 1, 41, 127)], now=2.5)
    assert h.since(None) == {"n": 3, "heard": []}
    assert [(x["n"], x["number"]) for x in h.since(1)["heard"]] == [(2, 41), (3, 41)]


@pytest.mark.skipif(sys.platform == "darwin", reason="a Mac can listen")
def test_off_a_mac_it_says_it_cant_listen():
    assert midi_listen.heard(0) == {"ok": False, "ready": False, "devices": [], "n": 0, "heard": []}


PAD = '''
import ctypes, sys, time
m = ctypes.CDLL("/System/Library/Frameworks/CoreMIDI.framework/CoreMIDI")
cf = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
ref, u32 = ctypes.c_void_p, ctypes.c_uint32
cf.CFStringCreateWithCString.argtypes, cf.CFStringCreateWithCString.restype = [ref, ctypes.c_char_p, u32], ref
m.MIDIClientCreate.argtypes = [ref, ref, ref, ref]
m.MIDISourceCreate.argtypes = [u32, ref, ref]
m.MIDIReceived.argtypes = [u32, ref]
name = cf.CFStringCreateWithCString(None, b"Bridgework test pad", 0x08000100)
client, source = u32(), u32()
assert not m.MIDIClientCreate(name, None, None, ctypes.byref(client))
assert not m.MIDISourceCreate(client, name, ctypes.byref(source))
print("here", flush=True)
for line in sys.stdin:
    data = bytes.fromhex(line)
    raw = (1).to_bytes(4, "little") + bytes(8) + len(data).to_bytes(2, "little") + data
    buf = ctypes.create_string_buffer(raw, 300)
    assert not m.MIDIReceived(source, buf)
'''


@pytest.mark.skipif(sys.platform != "darwin", reason="needs a Mac's CoreMIDI")
def test_a_controller_plugged_in_while_listening_is_heard():
    """A virtual controller in another process, made after listening began, as when one is plugged in with the page open."""
    def wait(until):
        end = time.time() + 20
        while time.time() < end:
            got = midi_listen.heard(0)
            if until(got):
                return got
            time.sleep(0.1)
        raise AssertionError(f"never came: {midi_listen.heard(0)}")
    wait(lambda g: g["ready"])
    pad = subprocess.Popen([sys.executable, "-c", PAD], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    try:
        assert pad.stdout.readline().strip() == "here"
        wait(lambda g: "Bridgework test pad" in g["devices"])
        for line in ("99 24 64", "99 24 00", "b0 29 7f", "b0 29 00"):
            pad.stdin.write(line + "\n")
            pad.stdin.flush()
        got = wait(lambda g: len(g["heard"]) == 2)
        assert [(x["device"], x["type"], x["channel"], x["number"]) for x in got["heard"]] == [
            ("Bridgework test pad", "note", 10, 36), ("Bridgework test pad", "cc", 1, 41)]
    finally:
        pad.kill()
        pad.wait()
    wait(lambda g: "Bridgework test pad" not in g["devices"])
