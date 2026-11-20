"""Just enough RTF to pull slide text out of ProPresenter text elements."""
from __future__ import annotations

import re

_SKIP_GROUPS = ("{\\fonttbl", "{\\colortbl", "{\\*", "{\\expandedcolortbl")
_HEX = re.compile(r"\\'([0-9a-fA-F]{2})")
_UNICODE = re.compile(r"\\u(-?\d+) ?\??")
_WORD = re.compile(r"\\([a-zA-Z]+)(-?\d+)? ?")


def rtf_to_text(rtf: str) -> str:
    """Convert RTF to plain text. Paragraph and line breaks become newlines."""
    # A backslash followed by a newline is an RTF line break inside a paragraph.
    rtf = rtf.replace("\\\r\n", "\\line ").replace("\\\n", "\\line ")
    out = []
    i = 0
    depth = 0
    skip_depth = None
    while i < len(rtf):
        c = rtf[i]
        if c == "{":
            depth += 1
            if skip_depth is None and rtf.startswith(_SKIP_GROUPS, i):
                skip_depth = depth
            i += 1
            continue
        if c == "}":
            if skip_depth == depth:
                skip_depth = None
            depth -= 1
            i += 1
            continue
        if skip_depth is not None:
            i += 1
            continue
        if c == "\\":
            rest = rtf[i:]
            m = _HEX.match(rest)
            if m:
                out.append(bytes([int(m.group(1), 16)]).decode("cp1252"))
                i += len(m.group(0))
                continue
            m = _UNICODE.match(rest)
            if m:
                out.append(chr(int(m.group(1)) % 65536))
                i += len(m.group(0))
                continue
            m = _WORD.match(rest)
            if m:
                word = m.group(1)
                if word in ("par", "line"):
                    out.append("\n")
                elif word == "tab":
                    out.append("\t")
                i += len(m.group(0))
                continue
            # Escaped literal such as \{ \} \\
            if i + 1 < len(rtf):
                out.append(rtf[i + 1])
            i += 2
            continue
        if c in "\r\n":
            i += 1
            continue
        out.append(c)
        i += 1
    return "".join(out).strip()
