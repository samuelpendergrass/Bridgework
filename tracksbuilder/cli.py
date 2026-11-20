"""Command line entry point: `python -m tracksbuilder <command> ...`"""
from __future__ import annotations

import argparse
from pathlib import Path

from . import als, lyrics, pro_write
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
        (args.one_line_track, "Lyrics 1 Line +LYRICS", args.one_line_pro, False),
        (args.two_line_track, "Lyrics 2 Line +LYRICS", args.two_line_pro, True),
    ]
    for old_name, new_name, pro_path, multiline in jobs:
        span = als.find_track(xml, old_name, "MidiTrack")
        renumber = bool(args.new_arrangement)
        if renumber:
            # Build a ProPresenter arrangement that follows this track exactly
            cues = lyrics.read_cues(span.body(xml))
            result = pro_write.rebuild_arrangement(Path(pro_path).read_bytes(), [v for _, v in cues],
                                                   args.new_arrangement)
            pro_out = Path(args.out).parent / f"{Path(pro_path).stem} [{args.new_arrangement}].pro"
            pro_out.write_bytes(result.pro)
            print(f"wrote {pro_out}  ({result.slide_count} slides)")
            for name, count, is_new in result.sections:
                print(f"    {name:<28} {count:2d}" + ("   new group" if is_new else ""))
            pro_path = pro_out
        pres = read_presentation(pro_path)
        body, n = lyrics.rebuild_track(span.body(xml), new_name, pres.slides(args.new_arrangement or args.arrangement),
                                       multiline, end, renumber=renumber)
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
    c.add_argument("--new-arrangement", metavar="NAME",
                   help="also write ProPresenter files with a new arrangement that follows the track exactly, "
                        "and renumber the cues 1, 2, 3 ... (saved next to the output .als)")
    c.set_defaults(func=cmd_combine_lyrics)

    args = p.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
