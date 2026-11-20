"""Minimal schema-less Protocol Buffers wire-format reader.

ProPresenter 7 stores presentations (.pro) as protobuf messages. We only need to
read a handful of fields, so instead of shipping the full community .proto
definitions we decode the wire format directly.
"""
from __future__ import annotations

from typing import Iterator, List, Optional, Tuple, Union

Field = Tuple[int, int, Union[int, bytes]]  # (field number, wire type, value)


def _varint(buf: bytes, i: int) -> Tuple[int, int]:
    result = shift = 0
    while True:
        b = buf[i]
        i += 1
        result |= (b & 0x7F) << shift
        shift += 7
        if b < 0x80:
            return result, i


def parse(buf: bytes) -> List[Field]:
    """Decode one message into a flat list of (field, wire_type, value).

    Raises ValueError if the bytes are not a well-formed message.
    """
    out: List[Field] = []
    i = 0
    n = len(buf)
    while i < n:
        key, i = _varint(buf, i)
        field, wire = key >> 3, key & 7
        if field == 0:
            raise ValueError("field number 0")
        if wire == 0:
            value, i = _varint(buf, i)
        elif wire == 1:
            value, i = buf[i:i + 8], i + 8
        elif wire == 5:
            value, i = buf[i:i + 4], i + 4
        elif wire == 2:
            length, i = _varint(buf, i)
            value, i = buf[i:i + length], i + length
        else:
            raise ValueError(f"unsupported wire type {wire}")
        if i > n:
            raise ValueError("truncated message")
        out.append((field, wire, value))
    return out


def try_parse(buf: bytes) -> Optional[List[Field]]:
    """Like parse() but returns None for bytes that aren't a message."""
    try:
        fields = parse(buf)
    except (ValueError, IndexError):
        return None
    return fields or None


def first(fields: List[Field], number: int) -> Optional[Union[int, bytes]]:
    for f, _, v in fields:
        if f == number:
            return v
    return None


def all_of(fields: List[Field], number: int) -> Iterator[Union[int, bytes]]:
    return (v for f, _, v in fields if f == number)
