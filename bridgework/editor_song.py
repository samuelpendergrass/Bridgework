"""The song as the song editor's page gets it (song_payload): its sections, stems, lyrics, arrangements, sets and
custom tracks, and its arrangements in Planning Center (read only)."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Optional

from . import custom_tracks as ct
from . import guide_choice
from . import cues
from . import lyric_text as lt
from . import made as made_mod
from . import planning_center as pc
from . import rehearsal
from . import shared
from . import song_import as si
from . import spanish_engine, spanish_lyrics
from .editor_arrangements import _safe_set
from .editor_files import config_for, references, template_for


def clean_map_auto(raw) -> dict:
    """What the Reference tab's Find sections worked out, kept with the map so the tab can show how sure
    it was: {"scores": [0..1 or None per song section], "tempo": the file's BPM, "steps": semitones,
    "ok": the sections (by place in the song) someone has checked, so the tab doesn't ask about them again}."""
    if not isinstance(raw, dict) or not isinstance(raw.get("scores"), list):
        return {}
    out = {"scores": [round(float(v), 3) if isinstance(v, (int, float)) and 0 <= v <= 1 else None
                      for v in raw["scores"][:400]]}
    ok = sorted({i for i in raw["ok"] if type(i) is int and 0 <= i < 400}) if isinstance(raw.get("ok"), list) else []
    if ok:
        out["ok"] = ok
    for k, lo, hi in (("tempo", 20, 400), ("steps", -11, 11)):
        if isinstance(raw.get(k), (int, float)) and lo <= raw[k] <= hi:
            out[k] = round(float(raw[k]), 3)
    return out


def rule_label(name: str, settings: dict) -> str:
    """Why a stem goes where it goes, in words: set by hand, or the name rule that matched."""
    if name in (settings.get("routes") or {}):
        return "set by hand"
    for pattern, aux, _ in si.RULES:
        m = re.search(pattern, name, re.I)
        if m:
            word = m.group(0).strip() or pattern
            return f'name has "{word}"' + ("" if aux else " · played live")
    return "no rule matched · not routed"


def has_lyric_timing(text) -> bool:
    """True once at least one lyric section has been tapped on the Lyrics tab."""
    blocks = ((text.timing or {}).get("blocks") or {}) if text is not None else {}
    return any(x is not None for b in blocks.values() if isinstance(b, dict) for x in (b.get("offsets") or []))


def _set_refs(folder: Path, settings: dict) -> list:
    """Each custom .als the song can play and its own reference track, for the Reference tab:
    [{"arrangement", "set", "key", "reference"}] ("" reference: none plays with it). Every key copy counts."""
    from . import setaudio, setsong
    named = []
    try:
        if setsong.is_set_song(folder):
            ls = setsong.layouts(folder)
            chosen = settings.get("set_main")
            main = chosen if any(chosen == r for g in ls for r, _ in g["sets"]) else (ls[0]["sets"][0][0] if ls else "")
            if main:
                named.append(("The song itself", main))
    except (OSError, ValueError):
        pass
    for a in settings.get("arrangements") or []:
        rel = setaudio.set_of(a.get("sequence")) if isinstance(a, dict) else ""
        rel = rel or (a.get("set") if isinstance(a, dict) and isinstance(a.get("set"), str) else "")
        if rel and _safe_set(rel):
            named.append((a.get("name") or Path(rel).stem, rel))
    out, seen = [], set()
    for name, rel in named:
        try:
            g = setsong.layout_of(folder, rel)
        except (OSError, ValueError):
            g = None
        for r, k in (g["sets"] if g else [(rel, setsong.key_of(rel))]):
            if (name, r) in seen:
                continue
            seen.add((name, r))
            out.append({"arrangement": name, "set": r, "key": k or "", "reference": setaudio.reference_name(folder, r),
                        "picked": setaudio.chosen_reference(folder, folder / r),
                        "tracks": setaudio.audio_track_names(folder, r)})
    return out


def _lib_path(folder: Path) -> str:
    """The song folder from the Library ("Victorville/How Great Thou Art ..."), else its name."""
    lib = next((d for d in folder.parents if d.name == "Library"), None)
    return folder.relative_to(lib).as_posix() if lib else folder.name


def _played(folder: Path, settings: dict) -> dict:
    """The files each set the song plays from: its main set ("" key) and each set arrangement's own set."""
    from . import scan
    out = {}
    main = scan.classify(folder).main
    if not main:                         # a song made of Live projects: the project it plays as itself
        from . import setsong
        try:
            if setsong.is_set_song(folder):
                ls = setsong.layouts(folder)
                chosen = settings.get("set_main")
                main = chosen if any(chosen == r for g in ls for r, _ in g["sets"]) else (ls[0]["sets"][0][0] if ls else "")
        except (OSError, ValueError):
            main = ""
    if main:
        out[""] = scan.played_files(folder, main)
    for a in settings.get("arrangements") or []:
        rel = a.get("set") if isinstance(a, dict) else None
        if isinstance(rel, str) and rel and rel not in out and _safe_set(rel):
            out[rel] = scan.played_files(folder, rel)
    return {k: v for k, v in out.items() if v}


def _set_names(song: si.Song, write: bool):
    """A song with Live projects as arrangements (a folder of his key copies, or sets that joined it): the
    names to ask for once (setsong.naming); its new layouts are added as arrangements first."""
    from . import setsong
    try:
        folder = Path(song.folder)
        if not (song.set_path or (folder / setsong.SETS).is_dir()):
            return None
        if write:
            setsong.sync(folder)
        return setsong.naming(folder)
    except (OSError, ValueError, shared.NewerFormat):
        return None


def mix_view(song: si.Song) -> dict:
    """What the mix window (mix-faders.js) shows and plays: the song straight through, in seconds. "tracks" have a fader:
    the stems, by name, then the custom tracks that go in the Live set ("custom:<id>", with clips of their own: a take
    plays at every repeat). "cues" are the Click and Guide, which no mix changes."""
    spb = 60.0 / song.bpm
    settings = si.load_settings(song.folder)
    tracks, cue = [], {}
    for st in song.stems:
        if si.in_mixes(st.name):
            tracks.append({"key": st.name, "name": st.name, "file": st.file,
                           **({"own": st.db} if st.db else {}), **({} if st.on else {"off": True})})
        else:
            cue.setdefault("click" if re.search("click", st.name, re.I) else "guide", st.file)
    if not song.set_path:                            # an arrangement that is a Live set plays only its own tracks
        for t in rehearsal.custom_clips(song, None, any_key=True)["tracks"]:
            if t["in_set"]:
                tracks.append({"key": si.CUSTOM_MIX + t["id"], "name": t["name"], "custom": True, "steps": t["steps"],
                               "clips": [{"file": c["file"] if c["file"].startswith("ref:") else "custom:" + c["file"],
                                          **{k: c[k] * spb for k in ("at", "src", "len")},
                                          "fin": (c.get("fin") or 0) * spb, "fout": (c.get("fout") or 0) * spb} for c in t["clips"]]})
    mixes, default = si.clean_mixes(settings.get("mixes"), settings.get("default_mix"))
    return {"title": song.title, "length": song.length * spb, "rate": next((st.rate for st in song.stems if st.rate), 44100),
            "sections": [{"name": n, "start": a * spb, "end": b * spb} for n, a, b in si.source_sections(song)],
            "colors": settings.get("colors") or {}, "tracks": tracks, "cues": cue, "mixes": mixes, "default": default}


def custom_view(data: dict) -> dict:
    """Custom tracks as the page gets them: with the rehearsal part each name suggests."""
    return {**data, "tracks": [{**t, "part_auto": rehearsal.auto_part(t["name"])} for t in ct.recorded(data)]}


def _count_words(song: si.Song, spec: dict) -> list:
    """What a full count into a section of a song without tracks says after its name, with the numbers the cue folder has."""
    from . import made
    n = len(made.guide_ticks(spec, song.numerator))
    return made.spec_words(spec, n, made.cue_library(config_for(Path(song.folder)), spec.get("voice") or made.DEFAULT_VOICE))[1:]


def song_payload(song: si.Song, write: bool = True) -> dict:
    """Everything the editor shows. `write` is False for a read-only view (someone
    else is editing the song): tidying the lyrics is then left to them."""
    text = lt.load(song)
    if text is not None and lt.merge_identical(text) and write:   # e.g. CHORUS 1 and CHORUS 2 with the same words
        lt.save(song, text)
    if text is not None:
        # sections changed since the lyrics were matched (e.g. a song without markers
        # now read from its Guide's labels): match them again by name
        want = {str(i) for i, (n, _, _) in enumerate(si.source_sections(song)) if not si.is_count_in(n)}
        if set(text.mapping) != want or not any(text.mapping.values()):
            fresh = lt.auto_map(song, text.blocks)
            if fresh != text.mapping and any(fresh.values()):
                text.timing.pop("again", None)               # it was for the sections as they were
                text.mapping = fresh
                if write:
                    lt.save(song, text)
    secs = [{"index": i, "name": n, "bar": a / song.numerator + 1, "bars": (b - a) / song.numerator,
             "start": a, "end": b}
            for i, (n, a, b) in enumerate(si.source_sections(song)) if not si.is_count_in(n)]
    si.route(song)
    ref = ct.reference(Path(song.folder))          # (moves an old song.json reference into the tracks first)
    settings = dict(si.load_settings(song.folder), reference=ref)       # the page reads it here
    chosen = ref.get("file")
    found = [str(f.relative_to(song.folder)) for f in references(Path(song.folder))]
    stems = [{"name": f"Reference: {Path(chosen).stem}", "file": "ref:" + chosen, "reference": True}] if chosen in found else []
    stems += [{"name": st.name, "file": st.file, "aux": st.aux, "check": st.check,
               "rule": rule_label(st.name, settings), "vocal": si.is_vocal(st.name),
              "part_auto": rehearsal.auto_part(st.name), "unpitched": rehearsal.unpitched(st.name)} for st in song.stems]
    template = template_for(Path(song.folder))
    made_spec = __import__("bridgework.made", fromlist=["load"]).load(song.folder)
    # a song without tracks has a bar of room after its last section in its audio; the editor shows only the song
    return {"title": song.title, "key": song.key, "key_detected": getattr(song, "key_detected", song.key), "bpm": song.bpm, "numerator": song.numerator, "meter": si.meter_label(song),
            "length": max(si.song_end(song) if made_spec else song.length,
                          si.reference_end_beats(Path(song.folder), song.bpm) or 0), "sections": secs, "stems": stems, "auxes": si.AUXES,
            # where a download's click stops in a mix (a song without tracks has its click made to stop there)
            "click_end": None if made_spec or song.set_path else si.click_end(song, si.straight_through(song)),
            "settings": settings, "folder": Path(song.folder).name, "set_names": _set_names(song, write),
            "made": made_spec, "count_words": _count_words(song, made_spec) if made_spec else None, "sections_edited": bool(settings.get("sections")),
            "own_guide": guide_choice.info(song) if not made_spec else None,
            "set_click": _set_click_info(song) if not made_spec else None,
            "origin": list(__import__("bridgework.scan", fromlist=["origin"]).origin(song.folder, song)),
            "files": _played(Path(song.folder), settings),
            "set_refs": _set_refs(Path(song.folder), settings),
            "ref_end": si.reference_end_beats(Path(song.folder), song.bpm) if chosen in found else None,
            "folder_path": _lib_path(Path(song.folder)),
            "lyric_rules": lt.load_rules(config_for(Path(song.folder))),
            "lyric_snap": lt.load_snap(config_for(Path(song.folder))),
            "template": template.name if template.exists() else None,
            "reference_files": found if chosen not in found else [],
            "set_mp3": si.mp3_track_source(Path(song.folder)) if not chosen else None,
            "ref_id": next((t["id"] for t in ct.load(Path(song.folder))["tracks"] if t["role"] == "reference"), None),
            "file_tracks": [dict(ct.as_reference(t), id=t["id"], role=t["role"], part_auto=rehearsal.auto_part(t["name"]),
                                 **({"rehearsal": t["rehearsal"]} if "rehearsal" in t else {}))
                            for t in ct.files(ct.load(Path(song.folder)))],
            "custom": custom_view(ct.load(Path(song.folder))), "parts": rehearsal.PARTS, "keep_parts": rehearsal.keep_pitch_parts(),
            "cores": [{"name": n, "sections": idx} for n, idx in ct.cores(song, text.mapping if text else {})],
            "builds": [p.name for p in sorted((Path(song.folder) / si.OUTPUT_FOLDER).glob("*.als"),
                                               key=lambda p: p.stat().st_mtime)],
            "cues": cues.load(song.folder), "cue_devices": cues.devices(song.folder),
            "text": None if text is None else {"source": text.source, "edited": text.edited, "mapping": text.mapping,
                                               "blocks": [b.__dict__ for b in text.blocks],
                                               "timing": text.timing, "alternates": text.alternates,
                                               "spanish": spanish_lyrics.realign(text) or {"slides": {}}},
            "spanish_engine": spanish_engine.engine_ready(), "spanish_model": spanish_engine.model_ready()}


def _text_from_body(t: dict, saved):
    """The lyrics as the page has them (unsaved edits included), for the Spanish to line up with."""
    if not t.get("blocks"):
        if saved is None:
            raise ValueError("This song has no lyrics yet.")
        return saved
    blocks = [lt.Block(str(b["name"]), list(b.get("lines", [])),
                       {v: [str(x) for x in sl] for v, sl in {lt.DEFAULT: [], **(b.get("slides") or {})}.items()}) for b in t["blocks"]]
    alts = lt.clean_alternates(t.get("alternates") or {}, {b.name: len(b.slides.get(lt.DEFAULT) or []) for b in blocks})
    return lt.LyricText(str(t.get("source") or ""), blocks, dict(t.get("mapping") or {}), True, dict(t.get("timing") or {}),
                        alts, spanish_lyrics.clean(t.get("spanish")))


def _key(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", re.sub(r"\([^)]*\)", "", title.lower())).strip()


def pc_sequences(song: si.Song) -> list:
    """(arrangement name, section order) for this song's Planning Center arrangements."""
    client = pc.Client()
    want = _key(song.title)
    found = client.get("/songs", **{"where[title]": want, "per_page": 25}).get("data", [])
    exact = [s for s in found if _key(s["attributes"].get("title", "")) == want]
    out = []
    for s in (exact or found)[:1]:
        for a, _ in client.all(f"/songs/{s['id']}/arrangements"):
            seq = a["attributes"].get("sequence") or []
            if seq:
                out.append((a["attributes"].get("name", "Arrangement"), list(seq)))
    return out


def pc_arrangements(song: si.Song, title: Optional[str] = None) -> list:
    """Planning Center songs matching this song's title (or `title`), with their arrangements (read only)."""
    client = pc.Client()
    want = _key(title or song.title)
    found = client.get("/songs", **{"where[title]": want, "per_page": 25}).get("data", [])
    exact = [s for s in found if _key(s["attributes"].get("title", "")) == want]
    out = []
    for s in exact or found:
        for a, _ in client.all(f"/songs/{s['id']}/arrangements"):
            lyrics = a["attributes"].get("lyrics") or ""
            out.append({"song_id": s["id"], "song": s["attributes"].get("title", ""), "id": a["id"],
                        "name": a["attributes"].get("name", ""),
                        "lines": len([l for l in lyrics.splitlines() if l.strip()]),
                        "sections": pc.section_headings(lyrics)})
    return out


def _set_click_info(song) -> Optional[dict]:
    """For a download: what Bridgework's click can count, what's chosen, and whether it's playing."""
    if not si.main_set(Path(song.folder)) or made_mod.click_stem(song) is None:
        return None
    num, den = made_mod.song_meter(song)
    c = made_mod.click_stem(song)
    return {"units": made_mod.click_units(num, den), "unit": made_mod.set_click_unit(Path(song.folder), song),
            "bar": made_mod.bar_quarters(num, den), "meter": f"{num}/{den}",
            "steady": not made_mod.tempo_changes(Path(song.folder)),
            "playing": c.file.endswith(made_mod.SET_CLICK)}
