"""Command line entry point: `python -m bridgework <command> ...`"""
from __future__ import annotations

import argparse
import os
import re
from pathlib import Path
from typing import Optional, Tuple

from . import build_notes, shared
from . import als, arrange, cues, lyric_regions, lyric_text, lyric_translate, lyrics, planning_center as pc, pro_playlist, pro_write, service, song_import, song_lyrics, tempo
from .propresenter import read_presentation


def cmd_slides(args: argparse.Namespace) -> None:
    pres = read_presentation(args.pro)
    print(f"{pres.name}")
    for a in pres.arrangements:
        mark = " (selected)" if a.uuid == pres.selected_arrangement else ""
        print(f"  arrangement: {a.name}{mark}")
    for i, s in enumerate(pres.slides(args.arrangement), 1):
        print(f"  {i:3d}  {s.group:<16} {s.text.replace(chr(10), ' / ')}")


def cmd_lyric_regions(args: argparse.Namespace) -> None:
    source = args.playlist
    one = source.suffix.lower() == ".pro" or args.item is not None or args.song is not None
    try:
        if one:
            if source.suffix.lower() == ".pro":
                entry = lyric_regions.pro_entry(source, args.arrangement, args.lines)
            elif args.item is not None:
                entry = lyric_regions.item_entry(source, args.item, args.lines)
            else:
                raise ValueError("with a playlist, say which item is the song: --item N")
            r = lyric_regions.convert_song(args.als, [lyric_regions.Job(entry, args.track)], args.out, args.song,
                                           write=not args.dry_run)[0]
        else:
            r = lyric_regions.convert(args.als, source, args.out, args.track, args.pro_dir, args.lines,
                                      args.name, write=not args.dry_run)
    except (KeyError, ValueError) as e:
        raise SystemExit(e.args[0] if e.args else str(e))
    print(f"{r.track}: {len(r.regions)} clips, {r.named} lyric regions named"
          + (f" ({r.cues} cues, {r.slides} slides)" if one else ""))
    for p in r.problems:
        print(f"  ! {p}")
    if not r.problems:
        print("  no problems found")
    print(f"wrote {r.out}" if r.out else "dry run: nothing written")


def cmd_lyrics_translate(args: argparse.Namespace) -> None:
    translate = None
    if args.translate:
        glossary = args.glossary.read_text(encoding="utf-8") if args.glossary else ""
        translate = lyric_translate.MlxTranslator(args.llm_model, glossary)
        print(f"translating with {translate.model} (the first run loads it, and may download it) ...")
    try:
        r = lyric_translate.convert(
            args.als, args.out, args.track, args.name, args.worksheet, translate, args.export,
            progress=lambda i, n: print(f"  {i + 1}/{n}", end="\r", flush=True) if translate else None,
            write=not args.dry_run, table=args.table)
    except (KeyError, ValueError, RuntimeError) as e:
        raise SystemExit(e.args[0] if e.args else str(e))
    lines = len(lyric_translate.unique_lines(r.regions))
    print(f"{r.track}: {len(r.regions)} lyric regions, {lines} different lines, {len(r.spanish)} with Español")
    if r.worksheet:
        print(f"worksheet: {r.worksheet}")
    if args.table:
        print(f"table: {args.table}")
    if r.out is None and not r.xml:
        print("nothing built: fill in the worksheet's \"es\" lines, then run again with --worksheet")
        return
    if r.missing:
        print(f"  ! {len(r.missing)} region(s) have no Español and get no clip, so phones show English there")
    print(f"wrote {r.out} ({r.clips} Español clips)" if r.out else "dry run: nothing written")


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
            shared.write_bytes(pro_out, result.pro)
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


def _overrides(routes) -> dict:
    overrides = {}
    for r in routes or []:
        stem, _, aux = r.partition("=")
        aux = aux.strip()
        if aux.lower() in ("", "none", "off"):
            overrides[stem.strip()] = None
        elif song_import.canon_aux(aux):
            overrides[stem.strip()] = song_import.canon_aux(aux)
        else:
            raise SystemExit(f"unknown aux {aux!r}; choose from: {', '.join(song_import.AUXES)}")
    return overrides


WHOLE = "Complete Multitracks"      # the song as downloaded, in its own order
CUSTOM_WHOLE = "Custom Song"        # a song made without tracks: its first arrangement is the song itself


def whole_label(folder) -> str:
    from . import made
    return CUSTOM_WHOLE if folder is not None and made.is_made(Path(folder)) else WHOLE


def song_set_name(title: str, arrangement: str = None, folder=None) -> str:
    """A song set's file name (no extension): "Center [Complete Multitracks]", "Center [Short]",
    "My Tag [Custom Song]" for a song made without tracks."""
    return f"{title} [{arrangement or whole_label(folder)}]"


def find_song_build(folder: Path, title: str, arrangement: str = None) -> Optional[Path]:
    """A song's set for an arrangement: "<title> [<arrangement>].als", else (built before the
    names changed) the highest "<title> vN.als" / "<title> - <arrangement> vN.als"."""
    out = Path(folder) / song_import.OUTPUT_FOLDER
    f = out / f"{song_set_name(title, arrangement, folder)}.als"
    if f.is_file():
        return f
    if not arrangement and whole_label(folder) != WHOLE:        # a custom song built before it had its own name
        f = out / f"{song_set_name(title, None)}.als"
        if f.is_file():
            return f
    old = f"{title} - {arrangement}" if arrangement else title
    best, best_n = None, -1
    for f in out.glob("*.als") if out.is_dir() else []:
        m = re.fullmatch(re.escape(old) + r"(?: v(\d+))?\.als", f.name)
        if m and int(m.group(1) or 0) > best_n:
            best, best_n = f, int(m.group(1) or 0)
    return best


def _lyric_clips(song, placements, arrangement, out: Path, quiet: bool = False) -> dict:
    """The +LYRICS clips for a song set ({"Default": [...], "<layout>": [...], "Spanish": [...]}), and the
    ProPresenter file whose arrangement matches them, written next to `out`."""
    print_ = (lambda *a, **k: None) if quiet else print
    clips, versions = {}, song_lyrics.load(song)
    from . import lyric_text as _lt
    if _lt.has_alternates(_lt.load(song)):
        versions = []            # alternates live in the Lyrics tab's lyrics: build from those, not imported cues
    end = placements[-1].dst_end + placements[-1].tail if placements else song.length
    for want in ("1 Line", "2 Line"):
        v = song_lyrics.pick(versions, want)
        if not v or (want == "2 Line" and v.name not in ("2 Line",)):
            continue
        placed = song_lyrics.place(song, placements, v)
        if not placed:
            continue
        clips[song_import.DEFAULT_LAYOUT if want == "1 Line" else want] = song_lyrics.cue_clips(placed, v.multiline, end)
        pro_out = out.with_name(f"{out.stem} ({v.name}).pro")
        shared.write_bytes(pro_out, song_lyrics.presentation(song, v, placed, arrangement or "Bridgework", pro_out.stem).pro)
        warn = f"  (over {song_lyrics.VELOCITY_LIMIT} slides!)" if len(placed) > song_lyrics.VELOCITY_LIMIT else ""
        print_(f"lyrics {want}: {len(placed)} cues from {v.name}; wrote {pro_out.name}{warn}")
    if not versions:
        from . import lyric_text, pro_build
        text = lyric_text.load(song)
        arr_name = arrangement or pro_build.imported_name(song)
        st = {ver: lyric_text.steps(song, text, placements, ver) for ver in lyric_text.layout_names(text)} if text else {}
        if st.get(lyric_text.DEFAULT):
            for ver in st:
                if st[ver]:                       # (a layout with nothing timed yet has no track clips)
                    v, placed = lyric_text.as_cues(st[ver], ver)
                    clips[ver] = song_lyrics.cue_clips(placed, v.multiline, end)
            # one .pro per song, named after it, with every arrangement in it
            seqs = [(a["name"], a["sequence"]) for a in (song_import.load_settings(song.folder).get("arrangements") or [])
                    if a.get("name") and a.get("sequence")]
            extra = [(arrangement, placements)] if arrangement and arrangement not in [n for n, _ in seqs] else []
            pro_out, _notes = pro_build.export_song(song, Path(song.folder).parent, seqs, f"{arr_name} {lyric_text.DEFAULT}", extra)
            print_("lyrics: tapped timing, " + " / ".join(f"{len(x or [])} {k}" for k, x in st.items()) + f" cues; wrote {pro_out.name}")
            # Spanish, in the layout the services use (Settings), on the English clips' times
            from . import spanish_lyrics
            ver = _lyrics_pref_for(Path(song.folder))
            clips["Spanish"] = spanish_lyrics.song_clips(song, text, placements, ver, end)
            if clips["Spanish"]:
                print_(f"Español lyrics ({ver}): {len(clips['Spanish'])} clips")
        elif text:
            print_("lyrics: imported but not tapped yet (tap them in the song editor)")
        else:
            print_("lyrics: none yet for this song")
    return clips


def latest_song_build(folder: Path, title: str) -> Optional[Path]:
    """The song's Complete Multitracks set (or its newest older "<title> vN.als")."""
    return find_song_build(folder, title)


_LYRICS_TRACK = re.compile(r'<MidiTrack Id="\d+"[^>]*>.*?</MidiTrack>', re.S)


def update_song_lyrics(folder: Path) -> Tuple[Optional[Path], str]:
    """Write the song's lyric timing into its newest song set in place: only the
    clips on the "Lyrics <layout> +LYRICS" tracks are replaced, everything
    else in the set is left as it is. The .pro next to it is rewritten to match.
    Returns (the set, a note) or (None, why not)."""
    song = song_import.read_multitracks(folder)
    target = latest_song_build(folder, song.title)
    if target is None:
        return None, "no song set built yet"
    xml = song_import.use_template(als.read_als(target))    # clips in the set's own Live version
    clips = _lyric_clips(song, song_import.straight_through(song), None, target, quiet=True)
    if not clips:
        return None, "no lyric timing yet"
    found = []
    from . import spanish_lyrics

    def swap(m):
        track = m.group(0)
        name = re.search(r'<EffectiveName Value="([^"]*)"', track)
        m2 = re.fullmatch(r"Lyrics (.+) \+LYRICS", name.group(1)) if name else None
        version = m2.group(1) if m2 else None
        if version is None and name and name.group(1) in (spanish_lyrics.NAME,) + spanish_lyrics.OLD_NAMES:
            version = "Spanish"
            if name.group(1) != spanish_lyrics.NAME:        # a set built before the rename: the track takes the new name
                track = song_import._set_name(track, spanish_lyrics.NAME)
        if version is None:
            return track
        found.append(version)
        events = "<Events>\n" + "\n".join(clips.get(version) or []) + "\n</Events>" if clips.get(version) else "<Events />"
        return song_import._ARRANGER_EVENTS.sub(lambda e: e.group(1) + events, track, count=1)

    new = _LYRICS_TRACK.sub(swap, xml)
    if not found:
        return None, f"{target.name} has no Lyrics +LYRICS tracks"
    if new != xml:
        als.write_als(target, new)          # in one step: never a half-written set
    return target, "updated " + " and ".join(found)


def _lyrics_pref_for(folder: Path) -> str:
    """The layout the services use (Settings), from the Tracks folder the song is in."""
    from . import layout as paths
    for p in Path(folder).resolve().parents:
        if p.name == "Library":
            try:
                v = paths.read_settings(p.parent).get("lyrics")
            except (OSError, ValueError):
                v = None
            return v if lyric_text.valid_layout_choice(v) else lyric_text.DEFAULT
    return lyric_text.DEFAULT


def _colors_for(folder: Path) -> dict:
    """Service defaults > Colours, from the Tracks folder the song is in (its Library's parent)."""
    from . import layout as paths
    for p in Path(folder).resolve().parents:
        if p.name == "Library":
            return song_import.clean_colors(paths.read_settings(p.parent).get("colors"))
    return dict(song_import.COLORS_DEFAULT)


def _rig_for(folder: Path) -> dict:
    """Where the set's sound and MIDI go (rig.py), from the Tracks folder the song is in."""
    from . import layout as paths, rig
    lib = next((p for p in Path(folder).resolve().parents if p.name == "Library"), None)
    return rig.load(paths.read_settings(lib.parent) if lib else {})


CUE_NOTE = "cues: note: "         # the Song editor shows these lines with what was built


def build_song(folder: Path, template: Path, routes=None, sequence=None, arrangement=None,
               out: Path = None, dry_run=False, overwrite=False, show_stems=True, bpm=None) -> Path:
    """bpm: the arrangement's own tempo (None: the song's); Live stretches the stems to it."""
    song = song_import.read_multitracks(folder)
    if sequence:
        from . import setaudio
        song = setaudio.song_for(song, sequence)       # a set arrangement plays the set's own clips
    song_import.route(song, _overrides(routes))
    label = f"{song.title} - {arrangement}" if arrangement else song.title

    placements, cuts = (arrange.place(song, sequence) if sequence else (song_import.straight_through(song), 0))
    length = placements[-1].dst_end if placements else song.length
    print(f"{label}  key {song.key}  {song.bpm:g} bpm  {length / song.numerator:g} bars"
          + (f"  ({cuts} cut point{'s' if cuts != 1 else ''})" if sequence else ""))
    if show_stems:
        print("Stems:")
        for s in song.stems:
            aux = s.aux or "not routed"
            print(f"  {s.name:<20} -> {aux}" + ("   (check: lead/rhythm or lead/pads)" if s.check else ""))
    print("Sections:")
    for p in placements:
        src = "" if abs(p.src_start - p.dst_start) < 1e-6 else f"   (from bar {p.src_start / song.numerator + 1:g})"
        print(f"  bar {p.dst_start / song.numerator + 1:5g}  {p.name}{src}")
    for n in song.notes:
        print("note:", n)
    if dry_run:
        return None
    folder_out = Path(folder) / song_import.OUTPUT_FOLDER
    if out is None:
        out = folder_out / f"{song_set_name(song.title, arrangement, folder)}.als"     # rebuilt in place
    elif out.exists() and not overwrite:
        raise SystemExit(f"{out} already exists (use --overwrite)")
    out.parent.mkdir(parents=True, exist_ok=True)
    # song sets point at their stems relative to the Live project, which is the song folder
    # (the MultiTracks download brings its "Ableton Project Info"; add it if it's missing)
    (Path(folder) / "Ableton Project Info").mkdir(exist_ok=True)
    group = f"{label} {song_import.meter_label(song)} {(bpm or song.bpm):g}bpm"

    # lyrics: one track per version, and a ProPresenter file whose arrangement matches it.
    # The clips come from skeletons for the template's Live version, so read that first
    # (build() reads it again; without this the clips use whatever the last build left).
    song_import.use_template(als.read_als(template))
    clips = _lyric_clips(song, placements, arrangement, out)
    mix = song_import.mix_for(song_import.load_settings(folder))          # the song's default mix
    cue_notes, left_out = [], []
    end = placements[-1].dst_end + placements[-1].tail if placements else song.length
    cue_tracks = cues.tracks([{"song": song, "placements": placements, "cues": cues.load(folder), "start": 0.0, "end": end,
                               "bpm": bpm or song.bpm, "tempo": tempo.of_song(placements, bpm or song.bpm, song.numerator)}],
                             cues.devices(folder), left_out)
    als.write_als(out, song_import.build(song, template, placements, group, clips, mix=mix, colors=_colors_for(folder),
                                              bpm=bpm, cue_tracks=cue_tracks, notes=cue_notes, rig=_rig_for(folder)))
    for t in cue_tracks:
        print(f"cues: {len(t['clips'])} on {t['name']}")
    for n in [text for _, text in left_out] + cue_notes:
        print(f"{CUE_NOTE}{n}")
    print(f"wrote {out}")
    return out


def cmd_lyrics_import(args: argparse.Namespace) -> None:
    song = song_import.read_multitracks(Path(args.folder))
    versions = song_lyrics.import_from_sets(song)
    if not versions:
        raise SystemExit("no ProPresenter cue tracks found in this song's sets that match its .pro files")
    secs = song_import.source_sections(song)
    for v in versions:
        print(f"{v.name}: {len(v.cues)} cues  ({v.source})")
        per = {}
        for c in v.cues:
            per.setdefault(c.section, 0)
            per[c.section] += 1
        print("   " + " | ".join(f"{secs[i][0]} {n}" for i, n in per.items()))
    if args.dry_run:
        return
    print(f"wrote {song_lyrics.save(song, versions)}")


def cmd_import_song(args: argparse.Namespace) -> None:
    sequence = [x.strip() for x in args.sequence.split("/")] if args.sequence else None
    try:
        build_song(Path(args.folder), Path(args.template), args.route, sequence, args.arrangement,
                   Path(args.out) if args.out else None, args.dry_run, args.overwrite)
    except arrange.SectionNotFound as e:
        raise SystemExit(str(e))


def _title_key(title: str) -> str:
    title = re.sub(r"\([^)]*\)", "", title)
    return re.sub(r"[^a-z0-9]+", " ", title.lower()).strip()


def _loose_key(title: str) -> str:
    """A title as words, forgiving how it's written: (Live), (feat. …) and other brackets, "feat. …",
    "&"/"and", a leading "The", "Oh"/"O", "/" or " - " between medley titles, punctuation."""
    t = title.lower().replace("&", " and ").replace("’", "'")
    t = re.sub(r"\([^)]*\)|\[[^\]]*\]", " ", t)
    t = re.sub(r"\b(feat|ft|featuring)\b.*$", " ", t)
    t = re.sub(r"'", "", t)
    words = re.sub(r"[^a-z0-9]+", " ", t).split()
    if words and words[0] == "the":
        words = words[1:]
    words = ["o" if w == "oh" else w for w in words]
    return " ".join(words)


def find_song_folders(library: Path, title: str) -> List[Path]:
    """Every song folder in the library for this title (several when a song has more than one
    version: another artist, a newer recording). The exact title first; failing that, the same words
    written differently (see _loose_key); failing that, a medley whose first song is this one (or
    the other way round), or a near spelling."""
    import difflib
    from .app import song_titles
    folders = song_titles(Path(library))
    want = _title_key(title)
    hits = [d for d, t in folders if _title_key(t) == want]
    if hits or not want:
        return hits
    loose = _loose_key(title)
    keyed = [(d, _loose_key(t)) for d, t in folders]
    hits = [d for d, k in keyed if k and k == loose]
    if hits:
        return hits
    # a medley: "King of Kings - Angels We Have Heard on High" (or "… / …") is found by its first song's
    # title, and the other way round; a title that just starts the same ("Nothing Else" / "Nothing Else
    # Matters") is not
    parts = lambda t: [_loose_key(x) for x in re.split(r"\s+-\s+|\s*/\s*", t) if _loose_key(x)]
    mine = parts(title)
    hits = [d for d, t in folders if mine and parts(t) and parts(t)[0] == mine[0] and max(len(parts(t)), len(mine)) > 1]
    if hits:
        return hits
    return [d for d, k in keyed if k and len(loose) >= 6 and difflib.SequenceMatcher(None, loose, k).ratio() >= 0.88]


def find_song_folder(library: Path, title: str) -> Path:
    hits = find_song_folders(library, title)
    if len(hits) != 1:
        found = "none" if not hits else ", ".join(h.name for h in hits)
        raise LookupError(f"{title!r}: expected one matching song folder in the library, found {found}")
    return hits[0]


def cmd_pc_build_songs(args: argparse.Namespace) -> None:
    items = [i for i in pc.plan_items(pc.Client(), args.service_type, args.plan) if i.is_song]
    for it in items:
        print()
        try:
            folder = find_song_folder(Path(args.library), it.title)
        except LookupError as e:
            print(f"SKIPPED {e}")
            continue
        if not it.sequence:
            print(f"SKIPPED {it.title}: the {it.arrangement!r} arrangement has no section order in Planning Center")
            continue
        try:
            build_song(folder, Path(args.template), args.route, it.sequence, it.arrangement,
                       dry_run=args.dry_run, show_stems=False)
        except arrange.SectionNotFound as e:
            print(f"SKIPPED {it.title}: {e}")


def _gaps(values) -> dict:
    out = {}
    for v in values or []:
        title, _, bars = v.rpartition("=")
        try:
            out[title.strip()] = float(bars)
        except ValueError:
            raise SystemExit(f'--gap-before needs "Song title=bars", got {v!r}')
    return out


def item_seconds(items, production) -> dict:
    """Room for the countdown: up to its zero point (where its clock reads zero), which is its End.
    Its file plays on past that (item_tail)."""
    from . import production as prod
    cd = countdown_item(items, production)
    zero = production.countdown_zero(cd.seconds or 0)[0] if production and cd is not None else None
    out = {cd.id: zero} if zero and cd is not None else {}
    ctw = call_to_worship(items, production)
    if ctw is not None:      # as long as Planning Center says (else the usual hold)
        out[ctw.id] = ctw.seconds or (getattr(production, "opening", None) or {}).get("hold", 180)
    return out


def item_tail(items, production) -> dict:
    """How long the countdown's file plays (its longest video), past its zero point."""
    cd = countdown_item(items, production)
    secs = production.countdown_seconds() if production and cd is not None else None
    return {cd.id: secs} if secs else {}


def countdown_item(items, production):
    """The plan item that is the countdown (the service's pick, else found by its title)."""
    from . import production as prod
    pairs = [(it.id, it.title) for it in items if it.kind not in ("song", "header")]
    cid = production.countdown_id(pairs) if production else prod.countdown_id("", pairs)
    return next((it for it in items if str(it.id) == cid), None)


def call_to_worship(items, production):
    """The Planning Center item right after the countdown that is a call to worship (before the first song)."""
    from . import production as prod
    cd = countdown_item(items, production)
    if cd is None:
        return None
    after = [it for it in items[items.index(cd) + 1:] if it.kind != "header"]
    if len(after) > 1 and after[0].kind != "song" and after[1].kind == "song" and prod.CALL_TO_WORSHIP.search(after[0].title):
        return after[0]
    return None


def item_extra(items, production) -> dict:
    """The countdown that leads straight into the first song doesn't stop: {id: seconds of pad to
    hold before the song (0 when it goes straight in)}. Empty when there is something in between or
    the service wants no automatic opening."""
    cd = countdown_item(items, production)
    op = getattr(production, "opening", None) or {}
    if cd is None:
        return {}
    after = [it for it in items[items.index(cd) + 1:] if it.kind != "header"]
    ctw = call_to_worship(items, production)
    if ctw is not None:
        return {cd.id: 0, ctw.id: 0}
    if op.get("mode") not in ("straight", "hold"):
        return {}
    if not (after and after[0].kind == "song"):
        return {}
    return {cd.id: op.get("hold", 180) if op["mode"] == "hold" else 0}


def build_service(items, library: Path, template: Path, services: Path, name: str, routes=None,
                  dry_run=False, gap: float = service.GAP_BARS, gap_before=None, lyrics_version="Default",
                  propresenter_library: str = None, out: Path = None, pro_dir: Path = None,
                  production=None, same_key_gap: float = None, report: dict = None, finish=None) -> Path:
    """`report` is filled with what the app shows after a build: the sorted notes and the picture they're marked
    on (build_notes), and `built`: what it was made from (records). `out` and `pro_dir` put the set and its loose presentations at fixed places (the service's
    own folder); without them the set is written to `services` as "<name>.als" (replaced on each build).
    `finish(xml, out, notes)` has the last word on the set before it's written."""
    propresenter_library = propresenter_library or (
        Path.home() / "Documents" / "ProPresenter" / "Libraries" / "Default").as_uri()
    layout = service.lay_out(items, lambda title: find_song_folder(library, title), _overrides(routes),
                             gap, _gaps(gap_before), item_seconds(items, production), item_extra(items, production),
                             service.key_change_rule(production, items), item_tail(items, production),
                             same_key_gap=same_key_gap)
    print(name)
    locs = {t: n for t, n in layout.locators}
    for t, n in layout.locators:
        print(f"  bar {t / service.BAR + 1:6g}  {n}")
    print()
    for ps in layout.songs:
        steps = f"{ps.transpose:+d} semitones" if ps.transpose else "no transpose"
        print(f"  {ps.label}: {ps.song.key} -> {ps.item.key or '?'} ({steps}), {ps.song.bpm:g} bpm, "
              f"bars {ps.start / service.BAR + 1:g}-{ps.end / service.BAR + 1:g}"
              + (f" (rings to {ps.audio_end / service.BAR + 1:g})" if ps.audio_end > ps.end else ""))
    for n in layout.notes:
        print("note:", n)
    if dry_run:
        return None
    if out is None:
        services.mkdir(parents=True, exist_ok=True)
        out = services / f"{name}.als"
    else:
        out = Path(out)
        out.parent.mkdir(parents=True, exist_ok=True)
    notes, spans = [], {}
    xml = service.build(layout, template, out, lyrics_version, production, notes, spans)
    als.write_als(out, finish(xml, out, notes) if finish else xml)
    for n in notes:
        print("note:", n)

    def note(*a, **k):
        notes.append(build_notes.Note(*a, **k))
        print("note:", notes[-1])
    print(f"wrote {out}")

    # ProPresenter: a playlist in plan order (no headers), one presentation per item.
    # Songs open on the arrangement built for this service; other items are blank placeholders.
    pro_dir = Path(pro_dir) if pro_dir else out.with_name(f"{out.stem} ProPresenter")
    pro_dir.mkdir(parents=True, exist_ok=True)
    all_off, all_hold = getattr(production, "lyrics_off", None) or {}, getattr(production, "lyrics_hold", None) or {}
    lyr = dict(zip((id(ps) for ps in layout.songs), service.lyrics_for(layout, lyrics_version, all_off, all_hold)))
    song_at = {ps.start: ps for ps in layout.songs}
    from .propresenter import read_presentation
    candidates = [Path(ps.song.folder) / v.pro for ps in layout.songs for v in song_lyrics.load(ps.song)]
    blank_source = next((c for c in candidates
                         if any(g.name == "Blank" for g in read_presentation(c).groups)), None)
    playlist, used = [], set()

    def unique(n: str) -> str:              # a song twice in one service: "Center", "Center (2)"
        k, i = n, 2
        while k.lower() in used:
            k, i = f"{n} ({i})", i + 1
        used.add(k.lower())
        return k

    for (t, pos, title), seg in zip(layout.items, layout.segments):
        ps = song_at.get(t) if any(abs(t - s) < 1e-6 for s in song_at) else None
        wanted = ps is not None and len(set(all_off.get(str(ps.item.id)) or [])) < len(ps.placements)   # lyrics on somewhere
        if ps is not None:
            got = lyr.get(id(ps))
            if got and len(got[1]) > song_lyrics.VELOCITY_LIMIT:
                note(f"{ps.label}: {len(got[1])} slides, and a slide cue can only count to {song_lyrics.VELOCITY_LIMIT}.",
                     "too-many-slides", ps.item.id,
                     line=f"{ps.song.title} has {len(got[1])}. Cues can only count to {song_lyrics.VELOCITY_LIMIT}.")
            name = unique(ps.song.title)    # ProPresenter files are named after the song only
            if got and got[0].source == "tapped":
                from . import lyric_text, pro_build
                from .propresenter import parse_presentation
                v, placed = got
                arr_name = ps.item.arrangement or "Service"
                text = lyric_text.load(ps.song)
                arrs = []
                for ver in lyric_text.layout_names(text):
                    st = lyric_text.steps(ps.song, text, ps.placements, ver,
                                          **service.screen_choices(ps, all_off, all_hold)) or []
                    if st or ver == lyric_text.DEFAULT:
                        arrs.append(pro_build.Arrangement(f"{arr_name} {ver}", lyric_text.arrangement_sections(st, text, ver)))
                s1, s2 = pro_build.find_style(library)
                data = pro_build.build(name, text, arrs, s1.read_bytes(), s2.read_bytes(),
                                       f"{arr_name} {lyric_text.resolve_layout(text, service.pick_for(ps.item, lyrics_version))}", exact=True,
                                       colors=pro_build.colors_for(ps.song.folder))
                playlist.append(pro_playlist.Item(name, f"{name}.pro", data,
                                                  parse_presentation(data).selected_arrangement))
                print(f"  {pos}. {name}: {len(placed)} tapped cues ({service.pick_for(ps.item, lyrics_version)})")
                continue
            if got:
                v, placed = got
                res = song_lyrics.presentation(ps.song, v, placed, ps.item.arrangement or "Service", name)
                playlist.append(pro_playlist.Item(name, f"{name}.pro", res.pro, res.arrangement_uuid))
                warn = f"  (over {song_lyrics.VELOCITY_LIMIT} slides!)" if len(placed) > song_lyrics.VELOCITY_LIMIT else ""
                print(f"  {pos}. {name}: {len(placed)} cues ({v.name}){warn}")
                continue
            from . import lyric_text, pro_build
            from .propresenter import parse_presentation
            text = lyric_text.load(ps.song)
            if text:
                arr_name = ps.item.arrangement or "Service"
                s1, s2 = pro_build.find_style(library)
                data = pro_build.build(name, text, [pro_build.arrangement_for(ps.song, text, ps.placements, arr_name)],
                                       s1.read_bytes(), s2.read_bytes(), f"{arr_name} {lyric_text.resolve_layout(text, service.pick_for(ps.item, lyrics_version))}",
                                       colors=pro_build.colors_for(ps.song.folder))
                playlist.append(pro_playlist.Item(name, f"{name}.pro", data,
                                                  parse_presentation(data).selected_arrangement))
                print(f"  {pos}. {name}: slides from its lyrics ({arr_name} {service.pick_for(ps.item, lyrics_version)}); no cue timing yet")
                if wanted:
                    note(f"{ps.label}: its lyrics aren't timed, so nothing changes its slides.", "untimed", ps.item.id,
                         line=f"{ps.song.title} has words, but they aren't timed.")
                continue
            raw = sorted(Path(ps.song.folder).glob("*.pro"))
            if raw:
                playlist.append(pro_playlist.Item(name, f"{name}.pro", pro_write.retitle(raw[0].read_bytes(), name)))
                print(f"  {pos}. {name}: no lyrics timing yet ({raw[0].name} as is)")
                if wanted:
                    note(f"{ps.label}: {raw[0].name} isn't timed, so nothing changes its slides.", "untimed", ps.item.id,
                         line=f"{ps.song.title} has a ProPresenter file, but it isn't timed.")
                continue
            if wanted:
                note(f"{ps.label}: no lyrics, so ProPresenter shows a blank slide.", "no-lyrics", ps.item.id,
                     line=f"ProPresenter shows a blank slide during {ps.song.title}.")
        name = unique(ps.song.title if ps else title)
        if blank_source is not None:
            data = pro_write.blank_presentation(blank_source.read_bytes(), name)
        else:                           # lyrics timed in Bridgework have no .pro of their own: use the saved style
            from . import lyric_text, pro_build
            try:
                s1, s2 = pro_build.find_style(library)
            except FileNotFoundError as e:
                note(f"{name} isn't in the ProPresenter playlist, so the items after it are one place off: {e}",
                     "not-in-playlist", seg.item.id, line=f"{name} isn't in it, so everything after it is one place off.")
                continue
            data = pro_build.build(name, lyric_text.LyricText("", [], {}), [pro_build.Arrangement("Placeholder", [None])],
                                   s1.read_bytes(), s2.read_bytes())
        playlist.append(pro_playlist.Item(name, f"{name}.pro", data))
        print(f"  {pos}. {name}: blank placeholder")
    for i in playlist:
        shared.write_bytes(pro_dir / i.file_name, i.pro)
    pl = out.with_suffix(".proplaylist")
    pro_playlist.write(pl, out.stem, playlist, propresenter_library)
    print(f"wrote {pl.name} ({len(playlist)} items; ProPresenter files also in {pro_dir.name}/)")
    if report is not None:
        report.update(notes=build_notes.describe(layout.notes + notes, layout), picture=build_notes.picture(layout, spans),
                      built={"layout": layout, "words": [lyr[id(ps)] for ps in layout.songs], "production": production, "notes": layout.notes + notes})
    return out


def cmd_pc_build_service(args: argparse.Namespace) -> None:
    client = pc.Client()
    st_name, plan = pc.plan_info(client, args.service_type, args.plan)
    items = [service.PlanItem(i.kind, i.title, i.arrangement, i.key, i.sequence, seconds=float(i.length or 0))
             for i in pc.plan_items(client, args.service_type, args.plan)]
    library = Path(args.library)
    services = Path(args.services) if args.services else library.parent / "Services"
    name = service.file_name(plan.sort_date[:10], st_name, plan.title or plan.dates)
    try:
        build_service(items, library, Path(args.template), services, name, args.route, args.dry_run,
                      args.gap, args.gap_before, args.lyrics, args.propresenter_library)
    except (LookupError, arrange.SectionNotFound) as e:
        raise SystemExit(str(e))


def cmd_pc_lyrics(args: argparse.Namespace) -> None:
    """Import each song's lyrics from its Planning Center arrangement and map them to sections."""
    from . import lyric_text
    client = pc.Client()
    for it in pc.plan_items(client, args.service_type, args.plan):
        if not it.is_song:
            continue
        print()
        try:
            folder = find_song_folder(Path(args.library), it.title)
        except LookupError as e:
            print(f"SKIPPED {e}")
            continue
        text = pc.arrangement_text(client, it.song_id, it.arrangement_id).get("lyrics") if it.arrangement_id else None
        if not text:
            print(f"SKIPPED {it.title}: no lyrics on the {it.arrangement!r} arrangement in Planning Center")
            continue
        song = song_import.read_multitracks(folder)
        old = lyric_text.load(song)
        lyr = lyric_text.import_text(song, text, f"Planning Center: {it.title} / {it.arrangement}", args.force)
        if old and old.edited and not args.force:
            print(f"{it.title}: kept your edited lyrics (use --force to re-import)")
            continue
        path = lyric_text.save(song, lyr)
        secs = song_import.source_sections(song)
        print(f"{it.title}: {len(lyr.blocks)} blocks ({', '.join(b.name for b in lyr.blocks)})")
        for k, v in lyr.mapping.items():
            print(f"   {secs[int(k)][0]:<14} bar {secs[int(k)][1] / song.numerator + 1:<6g} <- {v or '(blank)'}")
        unused = [b.name for b in lyr.blocks if b.lines and b.name not in lyr.mapping.values()]
        if unused:
            print(f"   not used by any section: {', '.join(unused)}")
        print(f"   saved {path}")


def cmd_lyrics_editor(args: argparse.Namespace) -> None:
    from . import editor
    editor.serve(Path(args.folder), args.port, not args.no_browser)


def cmd_app(args: argparse.Namespace) -> None:
    from . import app
    app.serve(args.folder, args.port, not args.no_browser)


def cmd_pc_lyrics_check(args: argparse.Namespace) -> None:
    """Show what lyrics Planning Center has for each song in a plan (no lyrics printed)."""
    client = pc.Client()
    for it in pc.plan_items(client, args.service_type, args.plan):
        if not it.is_song:
            continue
        print(f"{it.title} [{it.arrangement}]")
        if not (it.song_id and it.arrangement_id):
            print("   no arrangement linked")
            continue
        fields = pc.arrangement_text(client, it.song_id, it.arrangement_id)
        if not fields:
            print("   no lyrics or chart text")
        for name, text in fields.items():
            heads = pc.section_headings(text)
            lines = [l for l in text.splitlines() if l.strip()]
            print(f"   {name}: {len(lines)} lines; sections: {' / '.join(heads) or '(none found)'}")
        print(f"   sequence: {' / '.join(it.sequence) or '(none)'}")


def cmd_pc_login(args: argparse.Namespace) -> None:
    raise SystemExit("Sign in to Planning Center from the app: Settings > Profile > Sign in with Planning Center.\n"
                     "The command-line tools then use that sign-in from this Mac's Keychain.")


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


def cmd_migrate_layout(args: argparse.Namespace) -> None:
    from . import layout
    root = Path(args.tracks).expanduser()
    if not (root / "Library").is_dir():
        raise SystemExit(f"{root} has no Library folder in it")
    moves = layout.migrate(root, dry_run=args.dry_run)
    for a, b in moves:
        print(f"{'would move' if args.dry_run else 'moved'} {a.relative_to(root)}  ->  {b.relative_to(root)}")
    print("nothing to move" if not moves else ("" if args.dry_run else "done (nothing was deleted or overwritten)"))


def cmd_survey(args: argparse.Namespace) -> None:
    """What Bridgework makes of every folder in the Library, read only: each song's kind and origin, its
    sets and what each became, other recordings nested in it, and the folders that aren't songs (with why)."""
    from . import app, scan
    lib = Path(args.tracks) / "Library"
    songs, folders = app._walk(lib)
    for f in folders:
        k = scan.classify(f)
        if k.reason:
            print(f"[folder] {f.relative_to(lib)}: {k.reason}")
    for f in sorted(songs, key=lambda p: str(p).lower()):
        info = scan.found(f)
        print(f"\n{f.relative_to(lib)}  [{info['kind']}: {info['origin'][0]}]")
        for x in info["sets"]:
            print(f"   {x['file']}: {x['what'] or '-'}")
        secs = [s for s in (app.song_map(f).get("sections") or []) if not song_import.is_count_in(s[0])]
        if secs:
            print(f"   sections: {len(secs)} ({secs[0][0]} … {secs[-1][0]})")
        elif info["kind"] in ("download", "own set"):
            print("   sections: none found (its set has no named markers, and no set's Guide is cut into "
                  "labelled clips that play the song straight through)")
        if info["lyrics"]["result"]:
            print(f"   lyrics: {info['lyrics']['result']} ({info['lyrics']['why']})")
        for d in info["separate"]:
            print(f"   another recording, its own song: {d}")


def main(argv=None) -> None:
    p = argparse.ArgumentParser(prog="bridgework")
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

    r = sub.add_parser("lyrics-regions", help="name a set's ProPresenter cue track for AbleSet lyrics, from a "
                                              ".proplaylist (whole set) or a .pro (one song)")
    r.add_argument("als", type=Path, help="the .als with the cue track (note 19 = slide; note 18 = playlist item)")
    r.add_argument("playlist", type=Path, metavar="source", help="the .proplaylist the cues were made for, or one song's .pro")
    r.add_argument("--arrangement", help="one song from a .pro: its arrangement (default: the selected one)")
    r.add_argument("--item", type=int, help="one song from a playlist: which item, counted from 1")
    r.add_argument("--song", type=int, help="one song in a set with several: which, by its note-18 cue, counted from 1")
    r.add_argument("-o", "--out", type=Path, help="where to write the new .als (default: '<set> + AbleSet lyrics.als' beside it)")
    r.add_argument("--track", help="the cue track's name (default: the MIDI track with the most slide cues)")
    r.add_argument("--name", help="new track name (default: the track's name plus +LYRICS)")
    r.add_argument("--pro-dir", type=Path, help="a folder to find .pro files the playlist doesn't hold")
    r.add_argument("--lines", choices=["auto", "1", "2"], default="auto",
                   help="join a slide's lines with ' \\ ' for AbleSet (auto: when the item's arrangement is 2L)")
    r.add_argument("--dry-run", action="store_true", help="read and report; write nothing")
    r.set_defaults(func=cmd_lyric_regions)

    t = sub.add_parser("lyrics-translate", help="add an Español +LYRICS track beside the English one, for SundayBridge")
    t.add_argument("als", type=Path, help="the set with the English +LYRICS track")
    t.add_argument("-o", "--out", type=Path, help="where to write the new .als (default: '<set> + Español lyrics.als' beside it)")
    t.add_argument("--track", help="the English lyrics track (default: the +LYRICS track with the most named clips, 1 Line first)")
    t.add_argument("--name", default=lyric_translate.NAME, help="the Español track's name (default: %(default)s)")
    t.add_argument("--export", type=Path, help="write a worksheet of the English lines (each once) to fill in; "
                                               "with nothing to translate with, that's all it does")
    t.add_argument("--table", type=Path, help="write a CSV of each English line beside its Español, in service order, "
                                              "to have the translation checked (opens in Numbers, Excel, Sheets)")
    t.add_argument("--worksheet", type=Path, help="Español lines from a worksheet (the ones it has; --translate does the rest)")
    t.add_argument("--translate", action="store_true",
                   help="translate with SundayBridge's local model (MLX, Apple silicon: pip install mlx-lm)")
    t.add_argument("--llm-model", default=lyric_translate.DEFAULT_MODEL, help="the MLX model (default: %(default)s)")
    t.add_argument("--glossary", type=Path, help="a file of 'English => Español' lines the model must follow")
    t.add_argument("--dry-run", action="store_true", help="work it out and report; write no set")
    t.set_defaults(func=cmd_lyrics_translate)

    i = sub.add_parser("import-song", help="build a song set from a MultiTracks download and the template")
    i.add_argument("folder", help="the MultiTracks song folder (left untouched)")
    i.add_argument("template", help="Template.als")
    i.add_argument("--route", action="append", metavar='"STEM=AUX"',
                   help='override a stem\'s aux, e.g. "EG 1=Rhythm Electric" or "Keys 1=none" (repeatable)')
    i.add_argument("--sequence", help='section order, e.g. "Intro / Verse 1 / Chorus / Bridge / Ending" '
                                      "(default: the song straight through)")
    i.add_argument("--arrangement", help="arrangement name, used in the file and group name")
    i.add_argument("--out", help='output .als (default: "<folder>/Bridgework/<Song> [<Arrangement>].als")')
    i.add_argument("--dry-run", action="store_true", help="show routing and sections without writing")
    i.add_argument("--overwrite", action="store_true")
    i.set_defaults(func=cmd_import_song)

    v = sub.add_parser("survey", help="read only: what Bridgework makes of every folder and set in the Library")
    v.add_argument("tracks", help="the Productions/Tracks folder")
    v.set_defaults(func=cmd_survey)

    q = sub.add_parser("lyrics-import", help="read a song's hand-made ProPresenter cues into its song lyrics")
    q.add_argument("folder", help="the song folder")
    q.add_argument("--dry-run", action="store_true")
    q.set_defaults(func=cmd_lyrics_import)

    sub.add_parser("pc-login", help="how to sign in to Planning Center (from the app)").set_defaults(func=cmd_pc_login)
    q = sub.add_parser("pc-plans", help="list upcoming Planning Center plans")
    q.add_argument("--service-type", help="name or id (default: all)")
    q.add_argument("--when", default="future", choices=["future", "past"])
    q.add_argument("--limit", type=int, default=5)
    q.set_defaults(func=cmd_pc_plans)
    q = sub.add_parser("pc-build-songs", help="build each song in a plan in its Planning Center arrangement")
    q.add_argument("service_type")
    q.add_argument("plan")
    q.add_argument("library", help="the Library folder (one folder per song)")
    q.add_argument("template", help="Template.als")
    q.add_argument("--route", action="append", metavar='"STEM=AUX"')
    q.add_argument("--dry-run", action="store_true")
    q.set_defaults(func=cmd_pc_build_songs)
    q = sub.add_parser("pc-build-service", help="build the Live set for a whole Planning Center plan")
    q.add_argument("service_type")
    q.add_argument("plan")
    q.add_argument("library", help="the Library folder (one folder per song)")
    q.add_argument("template", help="Template.als")
    q.add_argument("--services", help="where to save the set (default: Services next to Library)")
    q.add_argument("--gap", type=float, default=service.GAP_BARS,
                   help="bars between a song's end and the next song's Count In (negative overlaps; default 1)")
    q.add_argument("--propresenter-library", metavar="URL",
                   help="ProPresenter library folder as a file:// URL (default: ~/Documents/ProPresenter/Libraries/Default)")
    q.add_argument("--lyrics", default="Default",
                   help="which layout goes in the set (a song without it uses its own default; \"@default\" = every song's own)")
    q.add_argument("--gap-before", action="append", metavar='"SONG=BARS"',
                   help='gap before one song, e.g. "Who Else (Live)=-2" (repeatable)')
    q.add_argument("--route", action="append", metavar='"STEM=AUX"')
    q.add_argument("--dry-run", action="store_true")
    q.set_defaults(func=cmd_pc_build_service)
    q = sub.add_parser("pc-lyrics", help="import lyrics from Planning Center for the songs in a plan")
    q.add_argument("service_type")
    q.add_argument("plan")
    q.add_argument("library", help="the Library folder")
    q.add_argument("--force", action="store_true", help="re-import even over lyrics edited in the editor")
    q.set_defaults(func=cmd_pc_lyrics)
    q = sub.add_parser("song-editor", aliases=["lyrics-editor"],
                       help="open a song in the song editor (in the browser): stems & routing, lyrics")
    q.add_argument("folder", help="the song folder")
    q.add_argument("--port", type=int, default=8765)
    q.add_argument("--no-browser", action="store_true")
    q.set_defaults(func=cmd_lyrics_editor)
    q = sub.add_parser("migrate-layout", help="move an older Tracks folder to the Config / Services layout")
    q.add_argument("tracks", type=Path, help="the Tracks folder (with Library in it)")
    q.add_argument("--dry-run", action="store_true", help="only list what would move")
    q.set_defaults(func=cmd_migrate_layout)

    q = sub.add_parser("app", help="open Bridgework (Library, Song editor, Services, Settings) in the browser")
    q.add_argument("folder", nargs="?", help="the Tracks folder with Library, Services and Template in it "
                                            "(default: the one used last time)")
    q.add_argument("--port", type=int, default=8760)
    q.add_argument("--no-browser", action="store_true")
    q.set_defaults(func=cmd_app)
    q = sub.add_parser("pc-lyrics-check", help="show which songs in a plan have lyrics in Planning Center")
    q.add_argument("service_type")
    q.add_argument("plan")
    q.set_defaults(func=cmd_pc_lyrics_check)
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
