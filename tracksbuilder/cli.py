"""Command line entry point: `python -m tracksbuilder <command> ...`"""
from __future__ import annotations

import argparse
from pathlib import Path

from . import als, lyrics
from .propresenter import read_presentation


def cmd_slides(args: argparse.Namespace) -> None:
    pres = read_presentation(args.pro)
    print(f"{pres.name}")
    for a in pres.arrangements:
        mark = " (selected)" if a.uuid == pres.selected_arrangement else ""
        print(f"  arrangement: {a.name}{mark}")
    for i, s in enumerate(pres.slides(args.arrangement), 1):
        print(f"  {i:3d}  {s.group:<16} {s.text.replace(chr(10), ' / ')}")


def cmd_combine_lyrics(args: argparse.Namespace) -> None:
    xml = als.read_als(args.als)
    end = round(als.song_end(xml))
    jobs = [
        (args.one_line_track, "Lyrics 1 Line +LYRICS", read_presentation(args.one_line_pro), False),
        (args.two_line_track, "Lyrics 2 Line +LYRICS", read_presentation(args.two_line_pro), True),
    ]
    for old_name, new_name, pres, multiline in jobs:
        span = als.find_track(xml, old_name, "MidiTrack")
        body, n = lyrics.rebuild_track(span.body(xml), new_name, pres.slides(args.arrangement), multiline, end)
        xml = lyrics.replace_track(xml, span, body)
        print(f"{new_name}: {n} clips")
    if args.locator:
        xml = als.add_locator(xml, 0, args.locator)
    als.write_als(args.out, xml)
    print(f"wrote {args.out}")


def main(argv=None) -> None:
    p = argparse.ArgumentParser(prog="tracksbuilder")
    sub = p.add_subparsers(dest="command", required=True)

    s = sub.add_parser("slides", help="list a ProPresenter file's slides in arrangement order")
    s.add_argument("pro", type=Path)
    s.add_argument("--arrangement", help="arrangement name (default: the one selected in ProPresenter)")
    s.set_defaults(func=cmd_slides)

    c = sub.add_parser("combine-lyrics", help="turn ProPresenter cue tracks into AbleSet +LYRICS tracks")
    c.add_argument("als", type=Path, help="song .als with the cue tracks")
    c.add_argument("one_line_pro", type=Path, help="1-line ProPresenter file")
    c.add_argument("two_line_pro", type=Path, help="2-line ProPresenter file")
    c.add_argument("out", type=Path, help="where to write the new .als")
    c.add_argument("--one-line-track", default="lyrics midi (1 Line)")
    c.add_argument("--two-line-track", default="lyrics midi (2 Line)")
    c.add_argument("--arrangement", help="ProPresenter arrangement (default: the selected one)")
    c.add_argument("--locator", help="add a song locator with this name at bar 1 (for AbleSet)")
    c.set_defaults(func=cmd_combine_lyrics)

    args = p.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
