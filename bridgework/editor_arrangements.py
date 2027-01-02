"""A song's arrangements as the song editor keeps them (settings.json "arrangements"): cleaned before they're saved,
laid out against the song's sections, and kept pointing at the right section when sections are merged or moved."""
from __future__ import annotations

import re
from pathlib import Path

from . import cues
from . import custom_tracks as ct
from . import lyric_text as lt
from . import song_import as si
from . import tempo


def _swap_places(song: si.Song, arrangements: list) -> dict:
    """Where borrowed bars sit in the song's audio: {id(block): [(from, to, where they come from, the swap)]}, in beats."""
    from . import arrange
    out = {}
    for a in arrangements or []:
        items = [w for w in a.get("sequence") or [] if not si.is_count_in(arrange.item_parts(w)[0])]
        if not any(arrange.item_swaps(w) for w in items):
            continue
        try:
            placed = [p for p in arrange.place(song, items)[0] if not si.is_count_in(p.name)]
        except ValueError:
            continue
        secs = si.source_sections(song)
        for w, p in zip(items, placed):
            rows = [(p.src_start + s["at"] * song.numerator, p.src_start + (s["at"] + s["bars"]) * song.numerator,
                     secs[s["audio"]][1] + s["from"] * song.numerator, s) for s in arrange.item_swaps(w) if s["audio"] < len(secs)]
            if rows:
                out[id(w)] = rows
    return out


def _put_swaps(song: si.Song, arrangements: list, places: dict, halves: dict) -> bool:
    """After a section's start or end moved: borrowed bars stay on the same audio, and keep playing the same audio.
    `halves`: {id(block): the block after it}, where its section was split in two."""
    from . import arrange
    secs, bar, changed = si.source_sections(song), song.numerator, False
    for a in arrangements or []:
        seq = a.get("sequence") or []
        if not any(id(w) in places for w in seq):
            continue
        items = [(k, w) for k, w in enumerate(seq) if not si.is_count_in(arrange.item_parts(w)[0])]
        try:
            placed = [p for p in arrange.place(song, [w for _, w in items])[0] if not si.is_count_in(p.name)]
        except ValueError:
            continue
        todo, rows_after = {}, None
        for (k, w), p in zip(items, placed):
            rows = places.get(id(w)) or rows_after or []
            rows_after = places.get(id(w)) if id(w) in halves else None
            if not rows:
                continue
            new = []
            for t0, t1, src, s in rows:
                lo, hi = max(t0, p.src_start), min(t1, p.src_end)
                src += lo - t0
                i = next((i for i, (_, x, y) in enumerate(secs) if x - 1e-6 <= src < y - 1e-6), None)
                if hi - lo > 1e-6 and i is not None:
                    gone = {k for k, cut in (("in", lo > t0 + 1e-6), ("out", hi < t1 - 1e-6)) if cut}       # that end is in another part
                    new.append({**{k: v for k, v in s.items() if k not in gone}, "at": round((lo - p.src_start) / bar), "bars": max(1, round((hi - lo) / bar)), "audio": i,
                                "from": round((src - secs[i][1]) / bar)})
            todo[k] = new
        for k, new in todo.items():
            w = seq[k] if isinstance(seq[k], dict) else {"name": seq[k]}
            if new != arrange.item_swaps(w):
                w = {n: v for n, v in w.items() if n != "swap"}
                seq[k], changed = (dict(w, swap=new) if new else w if len(w) > 1 else w["name"]), True
    return changed


def fix_section_references(song_folder: Path, res: dict, before: si.Song = None) -> list:
    """After sections were merged, split or put back: arrangements that named the absorbed section use the surviving one's
    name, blocks (their audio, lyrics and Guide cue) and takes that point at a section by number follow it, and any
    arrangement that still can't be laid out is listed.
    `before`: the song as it was, when the audio stays where it is, so that borrowed bars keep to theirs."""
    from . import arrange
    song_folder = Path(song_folder)
    mapping, renamed = res.get("map"), {k.strip().lower(): v for k, v in (res.get("renamed") or {}).items()}
    if mapping is None and before:              # an undo or a reset: the audio stays, so by where each section starts
        was, now = si.source_sections(before), si.source_sections(si.read_multitracks(song_folder))
        mapping = {i: max((j for j, (_, t, _e) in enumerate(now) if t <= a + 1e-6), default=0) for i, (_, a, _e) in enumerate(was)}
        if len(was) == len(now):                # as many as before: one only starts sooner or later
            mapping = {i: i for i in mapping}
    cur = si.load_settings(song_folder)
    changed = False
    places, halves = _swap_places(before, cur.get("arrangements")) if before else {}, {}
    for a in cur.get("arrangements") or []:
        for n, w in enumerate(a.get("sequence") or []):
            nm = arrange.item_parts(w)[0].strip().lower()
            if isinstance(w, dict):
                if nm in renamed:
                    w["name"], changed = renamed[nm], True
                for k in ("audio", "lyrics", "cue") if mapping else ():      # (-1, none, is in no mapping)
                    if isinstance(w.get(k), int) and mapping.get(w[k], w[k]) != w[k]:
                        w[k], changed = mapping[w[k]], True
                for s in arrange.item_swaps(w) if mapping and not before else []:
                    if mapping.get(s["audio"], s["audio"]) != s["audio"]:
                        w["swap"] = [dict(x, audio=mapping.get(x["audio"], x["audio"])) for x in arrange.item_swaps(w)]
                        changed = True
                        break
            elif nm in renamed and str(w).strip().lower() == nm:
                a["sequence"][n], changed = renamed[nm], True
    split, extra = res.get("split"), []
    if split:
        # a section was split in two: an arrangement that plays it plays both halves, so the new one follows it
        old = split["name"].strip().lower()
        for a in cur.get("arrangements") or []:
            seq, out = a.get("sequence") or [], []
            for w in seq:
                out.append(w)
                if arrange.item_parts(w)[0].strip().lower() == old and split["unique"]:
                    nxt = {"name": split["new"]}
                    if isinstance(w, dict) and "fade" in w:      # a fade-out belongs at the end of the whole section
                        nxt["fade"] = w.pop("fade")
                    out.append(nxt if "fade" in nxt else split["new"])
                    halves[id(w)] = True
                    changed = True
                elif arrange.item_parts(w)[0].strip().lower() == old and a["name"] not in extra:
                    extra.append(a["name"])
            if split["unique"]:
                a["sequence"] = out
        extra = [f"{n} (plays {split['name']} in more than one place; check each)" for n in extra]
    if places:
        changed = _put_swaps(si.read_multitracks(song_folder), cur.get("arrangements"), places, halves) or changed
    if changed:
        si.save_settings(song_folder, cur)
    if mapping:
        custom = ct.load(song_folder)
        moved = False
        for tr in ct.recorded(custom):
            for tk in (tr.get("takes") or {}).values():
                if isinstance(tk.get("section"), int) and mapping.get(tk["section"], tk["section"]) != tk["section"]:
                    tk["section"], moved = mapping[tk["section"]], True
        if moved:
            ct.save(song_folder, custom)
    song = si.read_multitracks(song_folder)
    broken = list(extra)
    for a in si.load_settings(song_folder).get("arrangements") or []:
        if a.get("sequence"):
            try:
                arrange.place(song, list(a["sequence"]))
            except Exception:
                broken.append(a.get("name") or "an arrangement")
    return broken


def follow_made_moves(song_folder: Path, moves: dict, before: si.Song) -> list:
    """A song without tracks had sections moved, deleted or added ({old index: new index}, made.section_moves):
    what points at a section by its place in the song follows it. Lyrics and their timing per section, an
    arrangement's part chosen by hand, recorded takes, and the lining up of a file track by sections (its map
    pieces move with their section). A deleted section's lyrics and pieces go; a new one's lyrics are matched by
    its name. Returns the arrangements that need a look (fix_section_references)."""
    from . import arrange
    song_folder = Path(song_folder)
    after = si.read_multitracks(song_folder)
    # arrangements' parts chosen by hand: a deleted section's goes back to being found by name; words taken from
    # another section (`lyrics`, -1 for none) follow that section
    cur = si.load_settings(song_folder)
    gone = False
    for a in cur.get("arrangements") or []:
        for w in a.get("sequence") or []:
            if not isinstance(w, dict):
                continue
            if isinstance(w.get("audio"), int) and w["audio"] not in moves:
                del w["audio"]
                gone = True
            swaps = arrange.item_swaps(w)
            if any(s["audio"] not in moves for s in swaps):      # bars borrowed from a deleted section: its own again
                w["swap"] = [s for s in swaps if s["audio"] in moves]
                if not w["swap"]:
                    del w["swap"]
                gone = True
            for k in ("lyrics", "cue"):
                if isinstance(w.get(k), int) and not isinstance(w[k], bool) and w[k] >= 0 and w[k] not in moves:
                    del w[k]
                    gone = True
    if gone:
        si.save_settings(song_folder, cur)
    broken = fix_section_references(song_folder, {"map": moves, "renamed": {}, "split": None})
    # lyrics: the words and timing for each section by its place in the song
    text = lt.load(after)
    if text is not None:
        new_n = len(si.source_sections(after))
        remap = lambda d: {str(moves[int(k)]): v for k, v in (d or {}).items()
                           if str(k).isdigit() and int(k) in moves and moves[int(k)] < new_n}
        mapping = remap(text.mapping)
        fresh = lt.auto_map(after, text.blocks)              # a section that's new: its words by its name
        for k, v in fresh.items():
            if int(k) not in moves.values():
                mapping[k] = v
        text.mapping = mapping
        for key in ("slides", "blank", "alt_at", "again"):
            if isinstance(text.timing.get(key), dict):
                text.timing[key] = remap(text.timing[key])
        lt.save(after, text)
    old_cues = cues.load(song_folder)
    if old_cues:
        cues.save(song_folder, cues.follow(old_cues, si.source_sections(before), si.source_sections(after), moves, drop=True))
    # file tracks lined up by sections: each piece moves with the section it's in
    old_secs, new_secs = si.source_sections(before), si.source_sections(after)
    data = ct.load(song_folder)
    moved = False
    for tr in data["tracks"]:
        m = si.clean_ref_map(tr.get("map")) if tr.get("file") else []
        if not m:
            continue
        out = []
        for b0, b1, s0, s1 in m:
            k = next((i for i, (_, a, b) in enumerate(old_secs) if a - 1e-6 <= b0 and b1 <= b + 1e-6), None)
            if k is None:
                out.append((b0, b1, s0, s1))            # across sections: left where it is
            elif k in moves and moves[k] < len(new_secs):
                d = new_secs[moves[k]][1] - old_secs[k][1]
                out.append((b0 + d, b1 + d, s0, s1))
        out.sort(key=lambda r: r[0])
        new = [list(r) for r in si.clean_ref_map(out)]
        if new != [list(r) for r in m]:
            tr["map"], moved = new, True
            if not new:
                tr.pop("map", None)
                tr.pop("map_auto", None)
    if moved:
        ct.save(song_folder, data)
    return broken


def clean_bpm(v):
    """A tempo between 30 and 240 BPM (to the half beat), or None."""
    try:
        v = round(float(v) * 2) / 2
    except (TypeError, ValueError):
        return None
    return v if 30 <= v <= 240 else None


def _safe_set(rel: str) -> str:
    """A set's path inside the song folder (no way out of it), or ""."""
    rel = str(rel).replace("\\", "/").strip()
    parts = [p for p in rel.split("/") if p not in ("", ".")]
    return "/".join(parts) if parts and ".." not in parts and rel.lower().endswith(".als") else ""


def clean_arrangements(items, imported: str = "") -> list:
    """[{name, sequence}] as saved: names trimmed, usable in a file name, unique;
    sequences are lists of section names (as Planning Center writes them)."""
    from . import arrange
    out, seen = [], set()
    for a in items or []:
        if not isinstance(a, dict):
            raise ValueError("bad arrangement")
        name = re.sub(r"\s+", " ", str(a.get("name") or "")).strip()[:60]
        if not name:
            raise ValueError("every arrangement needs a name")
        if re.search(r'[/\\:*?"<>|]', name):
            raise ValueError(f"{name!r}: a name can't contain / \\ : * ? \" < > |")
        if imported and name.lower() == imported.lower():
            raise ValueError(f"{name!r} is the song as downloaded (Complete Multitracks); pick another name")
        if name.lower() in seen:
            raise ValueError(f"two arrangements are called {name!r}")
        seen.add(name.lower())
        seq = []
        for x in (a.get("sequence") or []):
            if isinstance(x, dict):             # a block with its audio and/or lyrics chosen by hand
                nm = re.sub(r"\s+", " ", str(x.get("name") or "")).strip()[:60]
                item = {"name": nm}
                for k in ("audio", "lyrics"):
                    v = x.get(k)
                    if isinstance(v, int) and not isinstance(v, bool) and (v >= 0 or k == "lyrics" and v == -1):
                        item[k] = v
                if x.get("guide") is True and "audio" in item:      # use the audio's own Guide too
                    item["guide"] = True
                if x.get("vocals") is False:                        # the vocal tracks silent: muted, or they'd sing the other section's words
                    item["vocals"] = False
                if isinstance(x.get("bars"), int) and not isinstance(x.get("bars"), bool) and 0 < x["bars"] <= 200:
                    item["bars"] = x["bars"]                         # a shortened section
                if arrange.item_swaps(x):
                    item["swap"] = arrange.item_swaps(x)             # some of its bars play other bars of the song
                f = x.get("fade")
                if f == "all" or (arrange.amount(f, 200) or 0) > 0:
                    item["fade"] = f if f == "all" else arrange.amount(f, 200)        # the stems fade out at its end
                if arrange.track_fades(x):
                    item["fades"] = arrange.track_fades(x)           # one track's own, in place of those
                if isinstance(x.get("alt"), str):                   # alternate lyrics chosen ("" = the original)
                    item["alt"] = re.sub(r"\s+", " ", x["alt"]).strip()[:40]
                if isinstance(x.get("cue"), int) and not isinstance(x.get("cue"), bool) and x["cue"] >= -1:
                    item["cue"] = x["cue"]                           # the Guide cue chosen by hand (-1: none)
                if arrange.item_count(x):
                    item["count"] = arrange.item_count(x)            # the Guide counts into it, or into some of its bars
                f = x.get("fadein")
                if f in ("all", "pre") or (arrange.amount(f, 200) or 0) > 0:
                    item["fadein"] = f if f in ("all", "pre") else arrange.amount(f, 200)        # ... and in at its start (or a bar early)
                f = x.get("bleed")
                if arrange.amount(f, 64):
                    item["bleed"] = arrange.amount(f, 64)            # crossfade: quarter bars into the part before (−) or after (+)
                    if x.get("hard") is True:
                        item["hard"] = True                          # ... as a plain cut that much early or late, no crossfade
                if arrange.item_cross(x) is not None:
                    item["cross"] = arrange.item_cross(x)            # the crossfade with the part before, by both ends
                    if x.get("cut") is True and any(item["cross"]):
                        item["cut"] = True
                if tempo.clean(x.get("slow")):
                    item["slow"] = tempo.clean(x["slow"])            # the song slows down into it
                if isinstance(x.get("set"), str) and _safe_set(x["set"]):
                    item["set"] = _safe_set(x["set"])                # a set arrangement's part
                if nm:
                    seq.append(item if len(item) > 1 else nm)
            elif str(x).strip():
                seq.append(str(x).strip()[:60])
        arr = {"name": name, "sequence": seq[:200], "locked": bool(a.get("locked"))}
        if isinstance(a.get("set"), str) and _safe_set(a["set"]):
            arr["set"], arr["locked"] = _safe_set(a["set"]), True      # plays the set's own clips: not rearranged here
            if a.get("named") is False:
                arr["named"] = False                 # named from its file: asked once, on first use
        bpm = clean_bpm(a.get("bpm"))
        if bpm:
            arr["bpm"] = bpm                     # plays at this tempo instead of the song's own
        out.append(arr)
    return out


def arrangement_layout(song: si.Song, sequence) -> dict:
    """Where each section of an arrangement comes from in the song, and the cuts."""
    from . import arrange
    if not [w for w in sequence if not si.is_count_in(arrange.item_parts(w)[0])]:
        return {"blocks": [], "cuts": 0, "beats": 0.0}
    from . import setaudio
    set_rel = setaudio.set_of(sequence)
    try:
        placements, cuts = arrange.place(song, list(sequence))
    except ValueError as e:                # a set arrangement whose set is gone or can't be read
        return {"blocks": [], "cuts": 0, "beats": 0.0, "error": str(e)}
    secs = si.source_sections(song)
    index = {round(a, 6): i for i, (_, a, _) in enumerate(secs)}
    names = [n for n, _, _ in secs if not si.is_count_in(n)]

    items = [w for w in sequence if not si.is_count_in(arrange.item_parts(w)[0])]

    def has_cue(name: str) -> bool:      # the song has a section by that name, so its Guide says it
        try:
            arrange.candidates(name, names)
            return True
        except arrange.SectionNotFound:
            return False

    def says(p):                         # the section whose Guide cue plays before this part
        if p.guide_off:
            return None
        if p.guide_lib:                  # a cue from Config/Guide (made.ensure_cue_guide)
            return p.guide_lib
        k = index.get(round(p.guide[0] if p.guide else p.src_start, 6))
        return secs[k][0] if k is not None else None
    blocks = [{"name": p.name, "index": index.get(round(p.src_start, 6)), "src_start": p.src_start,
               "src_end": p.src_end, "start": p.dst_start, "end": p.dst_end,
               "lyrics": (lambda v: -1 if v is None else v)(si.lyric_section(p, index)),
               "no_lyrics": p.lyric_src == -1, "no_vocals": p.no_vocals,
               "swap_quiet": bool(p.tracks or p.fades) or any(not w[3] for w in p.swap),      # borrowed bars with the vocal tracks off
               "guide": [p.guide[0], p.guide[1]] if p.guide else None,
               "guide_off": p.guide_off, "guide_says": says(p), "alt": p.lyric_alt, "guide_lib": bool(p.guide_lib),
               "guide_missing": not p.guide_off and not p.guide_lib and w is not None and not has_cue(p.name)
               and arrange.item_cue(w) is None,
               "counts": p.counts,
               "count_in": i == 0 and si.is_count_in(p.name)}
              for i, (p, w) in enumerate(zip(placements, [None] * (len(placements) - len(items)) + items))]
    # what the stems actually play, with the pre-fades and bleeds worked out, for listening in the browser
    def play(ps):
        out = []
        for r in si.prefaded(si.audio_regions(ps)):
            x = r.xin if out else 0.0       # a crossfade partner starts early, fading in under the clip before
            out.append({"s0": r.src_start - x, "s1": r.src_end, "d0": r.dst_start - x, "d1": r.dst_end,
                        "fin": x or r.fade_in, "fout": max(r.fade, r.xout)})
        return out
    beats = placements[-1].dst_end if placements else 0.0
    if set_rel:                          # plays the set's own clips: not something the browser can cut together
        ss = setaudio.song_for(song, sequence)
        for b in blocks:
            b["guide_missing"] = False
        return {"blocks": blocks, "cuts": 0, "beats": beats, "regions": None,
                "set": {"file": set_rel, "key": ss.key, "bpm": ss.bpm,
                        "notes": [n.split("] ", 1)[-1] for n in ss.notes if n.startswith("[")]},
                "plan": setaudio.play_plan(ss)}
    guide = [{"s0": r.src_start, "s1": r.src_end, "d0": r.dst_start, "d1": r.dst_end}
             for r in si.stem_regions("Guide", placements, song.numerator)]
    regions = {"guide": guide, "stems": play(si.swapped(placements)), "vocal": play(si.swapped(placements, vocal=True)),
               "tracks": {t: play(si.swapped(placements, vocal=si.is_vocal(t), track=t)) for t in sorted({t for p in placements for t in (*p.tracks, *p.fades)})}}
    return {"blocks": blocks, "cuts": cuts, "beats": beats, "regions": regions, "click_end": si.click_end(song, placements)}
