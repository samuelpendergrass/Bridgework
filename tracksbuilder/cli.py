"""Command line entry point: `python -m tracksbuilder <command> ...`"""
from __future__ import annotations

import argparse
from pathlib import Path

from . import als, lyrics, planning_center as pc, pro_write, song_import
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


def cmd_import_song(args: argparse.Namespace) -> None:
    song = song_import.read_multitracks(Path(args.folder))
    overrides = {}
    for r in args.route or []:
        stem, _, aux = r.partition("=")
        aux = aux.strip()
        if aux.lower() in ("", "none", "off"):
            overrides[stem.strip()] = None
        elif aux in song_import.AUXES:
            overrides[stem.strip()] = aux
        else:
            raise SystemExit(f"unknown aux {aux!r}; choose from: {', '.join(song_import.AUXES)}")
    song_import.route(song, overrides)

    print(f"{song.title}  key {song.key}  {song.bpm:g} bpm  {song.length / song.numerator:g} bars")
    print("Stems:")
    for s in song.stems:
        aux = s.aux or "not routed"
        print(f"  {s.name:<20} -> {aux}" + ("   (check: lead/rhythm or lead/pads)" if s.check else ""))
    print("Sections:")
    for name, start, end in song_import.sections_for_ableset(song):
        print(f"  bar {start / song.numerator + 1:5g}  {name}")
    for n in song.notes:
        print("note:", n)
    if args.dry_run:
        return
    out = Path(args.out) if args.out else song_import.output_path(song)
    if out.exists() and not args.overwrite:
        raise SystemExit(f"{out} already exists (use --overwrite)")
    out.parent.mkdir(parents=True, exist_ok=True)
    als.write_als(out, song_import.build(song, Path(args.template)))
    print(f"wrote {out}")


def cmd_pc_login(args: argparse.Namespace) -> None:
    import getpass
    print("Create a Personal Access Token at https://api.planningcenteronline.com/personal_access_tokens")
    app_id = input("Application ID: ").strip()
    secret = getpass.getpass("Secret (hidden): ").strip()
    try:
        pc.Client(app_id, secret).get("/service_types", per_page=1)
    except (pc.NotSignedIn, ConnectionError) as e:
        raise SystemExit(str(e))
    pc.save_credentials(app_id, secret)
    print("Signed in. The token is saved in this Mac's Keychain.")


def cmd_pc_plans(args: argparse.Namespace) -> None:
    client = pc.Client()
    types = pc.service_types(client)
    for st in types:
        if args.service_type and args.service_type.lower() not in (st.id, st.name.lower()):
            continue
        print(f"{st.name}  (service type {st.id})")
        for p in pc.plans(client, st.id, args.when)[: args.limit]:
            extra = f" · {p.title}" if p.title else ""
            print(f"  {p.dates:<22} plan {p.id}{extra}")


def cmd_pc_plan(args: argparse.Namespace) -> None:
    for it in pc.plan_items(pc.Client(), args.service_type, args.plan):
        if it.is_song:
            bpm = f"{it.bpm:g} bpm" if it.bpm else "no bpm"
            print(f"{it.position:3d}  SONG  {it.title}  [{it.arrangement}]  key {it.key or '?'}  {bpm}")
            if it.sequence:
                print(f"           {' / '.join(it.sequence)}")
        else:
            print(f"{it.position:3d}  {it.kind:<5} {it.title}")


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

    i = sub.add_parser("import-song", help="build a song set from a MultiTracks download and the template")
    i.add_argument("folder", help="the MultiTracks song folder (left untouched)")
    i.add_argument("template", help="Template.als")
    i.add_argument("--route", action="append", metavar='"STEM=AUX"',
                   help='override a stem\'s aux, e.g. "EG 1=Rhythm Electric" or "Keys 1=none" (repeatable)')
    i.add_argument("--out", help='output .als (default: "<folder>/Tracks Builder/<Song>.als")')
    i.add_argument("--dry-run", action="store_true", help="show routing and sections without writing")
    i.add_argument("--overwrite", action="store_true")
    i.set_defaults(func=cmd_import_song)

    sub.add_parser("pc-login", help="save a Planning Center token in the Keychain").set_defaults(func=cmd_pc_login)
    q = sub.add_parser("pc-plans", help="list upcoming Planning Center plans")
    q.add_argument("--service-type", help="name or id (default: all)")
    q.add_argument("--when", default="future", choices=["future", "past"])
    q.add_argument("--limit", type=int, default=5)
    q.set_defaults(func=cmd_pc_plans)
    q = sub.add_parser("pc-plan", help="show a plan's service order (songs, keys, BPM, arrangements)")
    q.add_argument("service_type")
    q.add_argument("plan")
    q.set_defaults(func=cmd_pc_plan)

    args = p.parse_args(argv)
    try:
        args.func(args)
    except (pc.NotSignedIn, ConnectionError) as e:
        raise SystemExit(str(e))


if __name__ == "__main__":
    main()
