"""ProPresenter 7 playlists (.proplaylist).

A .proplaylist is a zip holding the presentations (.pro) and a `data` file:
a protobuf describing the playlist. Each item points at a presentation by its
library path and names the arrangement to use, so the playlist opens every
song on the arrangement built for this service.

ProPresenter writes slightly malformed zip64 archives, so reading walks the
local file headers directly. We write an ordinary zip.
"""
from __future__ import annotations

import io
import struct
import urllib.parse
import uuid as uuidlib
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional

from . import shared
from .pro_write import _uuid_msg, encode
from .protobuf import all_of, first, parse

# The app-info block ProPresenter 7 writes at the top of `data` (copied from a
# real export; ProPresenter reads newer files the same way).
APP_INFO = bytes.fromhex("08011206081b100218011801220f081510042209333532353833373035")
DEFAULT_LIBRARY = "Libraries/Default"


def read(path: Path) -> Dict[str, bytes]:
    """Every file in a .proplaylist, by name."""
    d = Path(path).read_bytes()
    out, pos = {}, 0
    while d[pos:pos + 4] == b"PK\x03\x04":
        _, _, method, _, _, _, csize, usize, nlen, elen = struct.unpack("<HHHHHIIIHH", d[pos + 4:pos + 30])
        name = d[pos + 30:pos + 30 + nlen].decode()
        extra = d[pos + 30 + nlen:pos + 30 + nlen + elen]
        if csize == 0xFFFFFFFF:
            i = 0
            while i + 4 <= len(extra):
                hid, hs = struct.unpack("<HH", extra[i:i + 4])
                if hid == 1:
                    usize, csize = struct.unpack("<QQ", extra[i + 4:i + 20])
                i += 4 + hs
        start = pos + 30 + nlen + elen
        if method != 0:
            raise ValueError(f"{name}: compressed entries aren't supported")
        out[name] = d[start:start + csize]
        pos = start + csize
    return out


@dataclass
class Item:
    name: str                   # shown in the playlist
    file_name: str              # the .pro inside the playlist
    pro: bytes
    arrangement_uuid: Optional[str] = None


def items(path: Path) -> List[Item]:
    """The playlist's items in order, as `data()` writes them: the name shown, the .pro it opens (with its
    bytes, empty when the playlist doesn't hold it) and the arrangement it names. An item that isn't a
    presentation keeps its place with no file, because cue numbers count every item."""
    files = read(path)
    root = parse(files["data"])
    doc = parse(first(root, 3))
    playlist = parse(first(parse(first(doc, 12)), 1))
    out: List[Item] = []
    for raw in all_of(parse(first(playlist, 13) or b""), 1):
        it = parse(raw)
        name = (first(it, 2) or b"").decode("utf-8", "replace")
        pres_raw = first(it, 4)
        file_name, arrangement = "", None
        if pres_raw:
            pres = parse(pres_raw)
            ref = first(pres, 1)
            if ref:
                r = parse(ref)
                where = first(r, 4)
                rel = (first(parse(where), 2) or b"").decode("utf-8", "replace") if where else ""
                file_name = rel.rsplit("/", 1)[-1] or urllib.parse.unquote((first(r, 1) or b"").decode().rsplit("/", 1)[-1])
            arr = first(pres, 2)
            if arr:
                arrangement = (first(parse(arr), 1) or b"").decode() or None
        out.append(Item(name, file_name, files.get(file_name, b""), arrangement))
    return out


def _new_uuid() -> str:
    return str(uuidlib.uuid4()).upper()


def _item(item: Item, library_url: str, library: str) -> bytes:
    rel = f"{library}/{item.file_name}"
    url = library_url.rstrip("/") + "/" + urllib.parse.quote(item.file_name)
    doc = encode([(1, 2, url.encode()), (3, 0, 1), (4, 2, encode([(1, 0, 10), (2, 2, rel.encode())]))])
    pres = [(1, 2, doc)]
    if item.arrangement_uuid:
        pres.append((2, 2, _uuid_msg(item.arrangement_uuid)))
    pres.append((4, 2, encode([(1, 0, 7)])))
    return encode([(1, 2, _uuid_msg(_new_uuid())), (2, 2, item.name.encode()), (4, 2, encode(pres))])


def data(name: str, items: List[Item], library_url: str, library: str = DEFAULT_LIBRARY) -> bytes:
    playlist = encode([(1, 2, _uuid_msg(_new_uuid())), (2, 2, name.encode()),
                       (13, 2, encode([(1, 2, _item(i, library_url, library)) for i in items]))])
    root = encode([(1, 2, _uuid_msg(_new_uuid())), (2, 2, b"PLAYLIST"), (4, 0, 1),
                   (12, 2, encode([(1, 2, playlist)]))])
    return encode([(1, 2, APP_INFO), (2, 0, 1), (3, 2, root)])


def write(path: Path, name: str, items: List[Item], library_url: str) -> None:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as z:
        seen = set()
        for i in items:
            if i.file_name not in seen:
                z.writestr(i.file_name, i.pro)
                seen.add(i.file_name)
        z.writestr("data", data(name, items, library_url))
    shared.write_bytes(path, buf.getvalue())
