"""Pins for offline use, read from a stand-in for Google Drive's database."""
import sqlite3
import subprocess
import sys

import pytest

from bridgework import drive_pins


@pytest.fixture
def drive(tmp_path, monkeypatch):
    base = tmp_path / "Drive FS"                     # a space, as in Application Support
    monkeypatch.setattr(drive_pins, "base", lambda: base)

    def make(rows, account="1"):
        (base / account).mkdir(parents=True)
        con = sqlite3.connect(base / account / "metadata_sqlite_db")
        con.execute("CREATE TABLE items (stable_id INTEGER PRIMARY KEY, id TEXT)")
        con.execute("CREATE TABLE item_properties (item_stable_id INTEGER, key TEXT, value BLOB, value_type INTEGER)")
        for n, (fid, key, value) in enumerate(rows):
            con.execute("INSERT INTO items VALUES (?, ?)", (n, fid))
            con.execute("INSERT INTO item_properties VALUES (?, ?, ?, 1)", (n, key, value))
        con.commit()
        con.close()
    make.base = base
    return make


def test_pinned_ids(drive):
    assert drive_pins.pinned_ids() is None           # no Google Drive here
    drive([("int", drive_pins.PIN_KEY, 1), ("text", drive_pins.PIN_KEY, "1"), ("blob", drive_pins.PIN_KEY, b"1"),
           ("off", drive_pins.PIN_KEY, 0), ("other", "folder_queried", 1)])
    assert drive_pins.pinned_ids() == {"int", "text", "blob"}


def test_a_database_that_cant_be_read_is_not_known(drive):
    (drive.base / "1").mkdir(parents=True)
    db = drive.base / "1" / "metadata_sqlite_db"
    db.write_bytes(b"not a database" * 100)
    assert drive_pins.pinned_ids() is None
    db.unlink()
    sqlite3.connect(db).close()                      # no such tables: Google changed it
    assert drive_pins.pinned_ids() is None


def test_pinned_when_the_folder_or_one_above_is(tmp_path, monkeypatch):
    song = tmp_path / "Library" / "Victorville" / "Center"
    song.mkdir(parents=True)
    ids = {song.resolve(): "song", song.resolve().parent: "folder"}
    monkeypatch.setattr(drive_pins, "drive_id", ids.get)
    assert drive_pins.is_pinned(song, {"song"}) is True
    assert drive_pins.is_pinned(song, {"folder"}) is True
    assert drive_pins.is_pinned(song, {"else"}) is False
    assert drive_pins.is_pinned(song, None) is None
    ids.clear()                                      # no Drive id: not in Google Drive
    assert drive_pins.is_pinned(song, {"song"}) is None


@pytest.mark.skipif(sys.platform != "darwin", reason="reads a Mac's file attributes")
def test_drive_id_is_read_from_the_folder(tmp_path):
    assert drive_pins.drive_id(tmp_path) is None
    subprocess.run(["/usr/bin/xattr", "-w", drive_pins.ID_ATTR.decode(), "abc123", str(tmp_path)], check=True)
    assert drive_pins.drive_id(tmp_path) == "abc123"
