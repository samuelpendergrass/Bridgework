"""The song editor's Lyrics page, in the browser on this Mac.

    python3 -m tracksbuilder lyrics-editor "<song folder>"

Opens http://127.0.0.1:<port>/ (only this Mac can reach it) for that one song.
Lyrics belong to the song: they're saved in its Tracks Builder/lyrics.json and
reused by every arrangement and service. The page can import them from the
song's Planning Center arrangements (read only), map them to the song's
sections, and split, merge, edit and add slides for the 1 Line and 2 Line
versions. This is the first piece of the app's song editor.
"""
from __future__ import annotations

import base64
import json
import re
import threading
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import lyric_text as lt
from . import planning_center as pc
from . import song_import as si


AUDIO = (".wav", ".aif", ".aiff", ".mp3", ".m4a")


def references(folder: Path) -> list:
    """Reference recordings kept with the song: audio files in the song folder
    itself or in Tracks Builder/Reference (never the MultiTracks stems)."""
    found = []
    for d in (folder, folder / si.OUTPUT_FOLDER / "Reference"):
        if d.is_dir():
            found += [f for f in sorted(d.iterdir()) if f.is_file() and f.suffix.lower() in AUDIO]
    return found


def peaks(path: Path, buckets: int = 400) -> list:
    """A waveform overview (0..1 per bucket) of a 16/24-bit WAV, cached next to
    the song's other Tracks Builder files."""
    import array
    import wave
    cache = path.parent.parent / si.OUTPUT_FOLDER / "peaks" / (path.name + ".json")
    try:
        if cache.stat().st_mtime >= path.stat().st_mtime:
            return json.loads(cache.read_text())
    except OSError:
        pass
    out = []
    try:
        with wave.open(str(path)) as w:
            n, ch, width = w.getnframes(), w.getnchannels(), w.getsampwidth()
            per = max(1, n // buckets)
            for _ in range(buckets):
                raw = w.readframes(per)
                if not raw:
                    break
                if width == 2:
                    a = array.array("h", raw)
                    top = max(max(a), -min(a)) / 32768 if a else 0
                elif width == 3:       # 24-bit: look at the high bytes only
                    hi = array.array("b", raw[2::3])
                    top = max(max(hi), -min(hi)) / 128 if hi else 0
                else:
                    top = 0
                out.append(round(min(1.0, top), 3))
    except (OSError, wave.Error, EOFError):
        return []
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(out))
    return out


def aiff_as_wav(path: Path) -> bytes:
    """An uncompressed AIFF as WAV bytes, for browsers that can't play AIFF (Chrome)."""
    import io
    import struct
    import wave
    data = Path(path).read_bytes()
    if data[:4] != b"FORM" or data[8:12] not in (b"AIFF", b"AIFC"):
        raise ValueError("not an AIFF file")
    i, comm, ssnd = 12, None, None
    while i + 8 <= len(data):
        cid, size = data[i:i + 4], struct.unpack(">I", data[i + 4:i + 8])[0]
        if cid == b"COMM":
            comm = data[i + 8:i + 8 + size]
        elif cid == b"SSND":
            off = struct.unpack(">I", data[i + 8:i + 12])[0]
            ssnd = data[i + 16 + off:i + 8 + size]
        i += 8 + size + (size & 1)
    if comm is None or ssnd is None:
        raise ValueError("AIFF file without audio")
    ch, frames, bits = struct.unpack(">hIh", comm[:8])
    exp, mant = struct.unpack(">HQ", comm[8:18])
    rate = int(round(mant * 2.0 ** ((exp & 0x7FFF) - 16383 - 63)))
    kind = comm[18:22] if data[8:12] == b"AIFC" else b"NONE"
    width = (bits + 7) // 8
    if kind not in (b"NONE", b"sowt", b"twos") or width not in (2, 3, 4):
        raise ValueError("compressed AIFF isn't supported")
    pcm = bytearray(ssnd[:frames * ch * width])
    if kind != b"sowt":                       # big-endian samples -> little-endian
        for k in range(width):
            pcm[k::width] = ssnd[width - 1 - k:len(pcm):width]
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(ch)
        w.setsampwidth(width)
        w.setframerate(rate)
        w.writeframes(bytes(pcm))
    return out.getvalue()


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


def template_for(song_folder: Path) -> Path:
    return Path(song_folder).parent.parent / "Template" / "Template.als"


def save_reference(song_folder: Path, name: str, data: bytes) -> Path:
    """Copy an uploaded recording into the song's Tracks Builder/Reference folder
    (never over an existing file)."""
    base = re.sub(r"[^\w .()&'-]+", "_", Path(name).name).strip(" .") or "Reference"
    stem, suffix = Path(base).stem, Path(base).suffix.lower()
    if suffix not in AUDIO:
        raise ValueError(f"{name} isn't a .wav, .aif or .mp3 file")
    folder = Path(song_folder) / si.OUTPUT_FOLDER / "Reference"
    folder.mkdir(parents=True, exist_ok=True)
    out, n = folder / f"{stem}{suffix}", 2
    while out.exists():
        out, n = folder / f"{stem} {n}{suffix}", n + 1
    out.write_bytes(data)
    return out


def delete_reference(song_folder: Path, rel: str) -> str:
    """Remove a reference recording Tracks Builder copied in (Tracks Builder/Reference
    only; files you put in the song's folder yourself are left alone). It goes to
    the Trash when there is one, so it can be put back."""
    import shutil
    folder = (Path(song_folder) / si.OUTPUT_FOLDER / "Reference").resolve()
    f = (Path(song_folder) / rel).resolve()
    if f.parent != folder or not f.is_file():
        raise ValueError("Only references added here (in Tracks Builder/Reference) can be deleted. "
                         "Move other files out of the song's folder in Finder.")
    trash = Path.home() / ".Trash"
    if trash.is_dir():
        out, n = trash / f.name, 2
        while out.exists():
            out, n = trash / f"{f.stem} {n}{f.suffix}", n + 1
        shutil.move(str(f), str(out))
        where = "moved to the Trash"
    else:
        f.unlink()
        where = "deleted"
    cur = si.load_settings(song_folder)
    if (cur.get("reference") or {}).get("file") == rel:
        cur["reference"] = {}
        si.save_settings(song_folder, cur)
    return f"{f.name} {where}."


def has_lyric_timing(text) -> bool:
    """True once at least one lyric section has been tapped on the Lyrics tab."""
    blocks = ((text.timing or {}).get("blocks") or {}) if text is not None else {}
    return any(x is not None for b in blocks.values() if isinstance(b, dict) for x in (b.get("offsets") or []))


# ---- arrangements kept with the song (settings.json "arrangements") ----------------

def clean_arrangements(items) -> list:
    """[{name, sequence}] as saved: names trimmed, usable in a file name, unique;
    sequences are lists of section names (as Planning Center writes them)."""
    out, seen = [], set()
    for a in items or []:
        if not isinstance(a, dict):
            raise ValueError("bad arrangement")
        name = re.sub(r"\s+", " ", str(a.get("name") or "")).strip()[:60]
        if not name:
            raise ValueError("every arrangement needs a name")
        if re.search(r'[/\\:*?"<>|]', name):
            raise ValueError(f"{name!r}: a name can't contain / \\ : * ? \" < > |")
        if name.lower() == "song":
            raise ValueError('"Song" is the song straight through; pick another name')
        if name.lower() in seen:
            raise ValueError(f"two arrangements are called {name!r}")
        seen.add(name.lower())
        seq = [str(x).strip()[:60] for x in (a.get("sequence") or []) if str(x).strip()]
        out.append({"name": name, "sequence": seq[:200]})
    return out


def arrangement_layout(song: si.Song, sequence) -> dict:
    """Where each section of an arrangement comes from in the song, and the cuts."""
    from . import arrange
    if not [w for w in sequence if not si.is_count_in(w)]:
        return {"blocks": [], "cuts": 0, "beats": 0.0}
    placements, cuts = arrange.place(song, list(sequence))
    index = {round(a, 6): i for i, (_, a, _) in enumerate(si.source_sections(song))}
    blocks = [{"name": p.name, "index": index.get(round(p.src_start, 6)), "src_start": p.src_start,
               "src_end": p.src_end, "start": p.dst_start, "end": p.dst_end,
               "count_in": i == 0 and si.is_count_in(p.name)} for i, p in enumerate(placements)]
    return {"blocks": blocks, "cuts": cuts, "beats": placements[-1].dst_end if placements else 0.0}


def song_payload(song: si.Song) -> dict:
    text = lt.load(song)
    if text is not None and lt.merge_identical(text):       # e.g. CHORUS 1 and CHORUS 2 with the same words
        lt.save(song, text)
    if text is not None:
        # sections changed since the lyrics were matched (e.g. a song without markers
        # now read from its Guide's labels): match them again by name
        want = {str(i) for i, (n, _, _) in enumerate(si.source_sections(song)) if not si.is_count_in(n)}
        if set(text.mapping) != want or not any(text.mapping.values()):
            fresh = lt.auto_map(song, text.blocks)
            if fresh != text.mapping and any(fresh.values()):
                text.mapping = fresh
                lt.save(song, text)
    secs = [{"index": i, "name": n, "bar": a / song.numerator + 1, "bars": (b - a) / song.numerator,
             "start": a, "end": b}
            for i, (n, a, b) in enumerate(si.source_sections(song)) if not si.is_count_in(n)]
    si.route(song)
    settings = si.load_settings(song.folder)
    chosen = (settings.get("reference") or {}).get("file")
    found = [str(f.relative_to(song.folder)) for f in references(Path(song.folder))]
    stems = [{"name": f"Reference: {Path(chosen).stem}", "file": "ref:" + chosen, "reference": True}] if chosen in found else []
    stems += [{"name": st.name, "file": st.file, "aux": st.aux, "check": st.check,
               "rule": rule_label(st.name, settings)} for st in song.stems]
    template = template_for(Path(song.folder))
    return {"title": song.title, "key": song.key, "bpm": song.bpm, "numerator": song.numerator,
            "length": song.length, "sections": secs, "stems": stems, "auxes": si.AUXES,
            "settings": settings, "folder": Path(song.folder).name,
            "template": template.name if template.exists() else None,
            "reference_files": found if chosen not in found else [],
            "builds": [p.name for p in sorted((Path(song.folder) / si.OUTPUT_FOLDER).glob("*.als"),
                                               key=lambda p: p.stat().st_mtime)],
            "text": None if text is None else {"source": text.source, "edited": text.edited, "mapping": text.mapping,
                                               "blocks": [b.__dict__ for b in text.blocks],
                                               "timing": text.timing}}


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


def pc_arrangements(song: si.Song) -> list:
    """Planning Center songs matching this song's title, with their arrangements (read only)."""
    client = pc.Client()
    want = _key(song.title)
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


def make_handler(song_folder: Path):
    def song():
        return si.read_multitracks(song_folder)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):  # quiet
            pass

        def _send(self, code: int, body, kind="application/json"):
            data = body if isinstance(body, bytes) else json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            path = urllib.parse.urlsplit(self.path).path
            try:
                if path == "/":
                    return self._send(200, page().encode(), "text/html; charset=utf-8")
                if path == "/api/song":
                    return self._send(200, song_payload(song()))
                if path == "/api/pc/sequences":
                    try:
                        return self._send(200, [{"name": n, "sequence": q} for n, q in pc_sequences(song())])
                    except (pc.NotSignedIn, ConnectionError) as e:
                        return self._send(400, {"error": str(e)})
                if path == "/favicon.ico":
                    return self._send(204, b"", "image/x-icon")
                if path == "/audio":
                    name = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(self.path).query)).get("file", "")
                    if name.startswith("ref:"):
                        refs = {"ref:" + str(f.relative_to(song_folder)): f for f in references(song_folder)}
                        f = refs.get(name)
                    else:
                        f = song_folder / "MultiTracks" / name if name in {st.file for st in song().stems} else None
                    if f is None or not f.is_file():
                        return self._send(404, {"error": "no such audio"})
                    if f.suffix.lower() in (".aif", ".aiff"):
                        try:
                            return self._send(200, aiff_as_wav(f), "audio/wav")
                        except ValueError as e:
                            return self._send(415, {"error": f"{f.name}: {e}"})
                    kind = {".mp3": "audio/mpeg", ".m4a": "audio/mp4"}.get(f.suffix.lower(), "audio/wav")
                    return self._send(200, f.read_bytes(), kind)
                if path == "/api/peaks":
                    name = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(self.path).query)).get("file", "")
                    if name not in {st.file for st in song().stems}:
                        return self._send(404, {"error": "no such stem"})
                    return self._send(200, peaks(song_folder / "MultiTracks" / name))
                if path == "/api/pc/arrangements":
                    return self._send(200, pc_arrangements(song()))
            except (pc.NotSignedIn, ConnectionError) as e:
                return self._send(400, {"error": str(e)})
            self._send(404, {"error": "not found"})

        def do_POST(self):
            path = urllib.parse.urlsplit(self.path).path
            if self.headers.get("Origin", "").split("//")[-1] not in ("", self.headers.get("Host")):
                return self._send(403, {"error": "refused"})
            if path == "/api/reference/upload":
                size = int(self.headers.get("Content-Length", 0))
                if not 0 < size <= 1 << 30:
                    return self._send(400, {"error": "That file is empty or too big."})
                name = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(self.path).query)).get("name", "")
                try:
                    out = save_reference(song_folder, name, self.rfile.read(size))
                except (ValueError, OSError) as e:
                    return self._send(400, {"error": str(e)})
                cur = si.load_settings(song_folder)
                old = cur.get("reference") or {}
                if old.get("file") and old["file"].startswith(si.OUTPUT_FOLDER + "/Reference/") and \
                        (song_folder / old["file"]).is_file():
                    try:
                        delete_reference(song_folder, old["file"])     # one reference per song
                    except (ValueError, OSError):
                        pass
                cur["reference"] = {"file": str(out.relative_to(song_folder)), "offset": 0.0,
                                    "in_set": out.suffix.lower() in si.IN_SET,
                                    "name": old.get("name") or "Reference", "aux": old.get("aux")}
                si.save_settings(song_folder, cur)
                return self._send(200, song_payload(song()))
            try:
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
                s = song()
                if path == "/api/song":
                    blocks = [lt.Block(b["name"], list(b.get("lines", [])),
                                       {v: [str(x) for x in b.get("slides", {}).get(v, [])] for v in lt.VERSIONS})
                              for b in body["blocks"]]
                    names = {b.name for b in blocks}
                    mapping = {str(k): (v if v in names else None) for k, v in body["mapping"].items()}
                    old = lt.load(s)
                    timing = body.get("timing") if isinstance(body.get("timing"), dict) else (old.timing if old else {})
                    clean = {"blocks": {str(k): {"offsets": [None if x is None else float(x) for x in (v.get("offsets") or [])],
                                                 "section": str(v.get("section", "")),
                                                 **({"two": {str(int(i)): float(x) for i, x in v["two"].items()}}
                                                    if isinstance(v.get("two"), dict) and v["two"] else {})}
                                        for k, v in (timing.get("blocks") or {}).items() if isinstance(v, dict)},
                             "slides": {str(k): [float(x) for x in v] for k, v in (timing.get("slides") or {}).items()},
                             "blank": {str(k): float(v) for k, v in (timing.get("blank") or {}).items()},
                             "extend": {str(k): float(v) for k, v in (timing.get("extend") or {}).items() if float(v or 0)},
                             "reference_offset": float(timing.get("reference_offset") or 0.0),
                             "read_ahead": float(timing.get("read_ahead") or 0.0)}
                    lt.save(s, lt.LyricText(old.source if old else "typed", blocks, mapping, True, clean))
                    note = ""
                    try:                    # lyric timing goes straight into the song's set
                        from .cli import update_song_lyrics
                        target, why = update_song_lyrics(song_folder)
                        if target is not None:
                            note = f"lyric timing written into {target.name}"
                    except Exception as e:  # saving the lyrics still counts
                        note = f"couldn't update the song set: {e}"
                    return self._send(200, {"saved": True, "note": note})
                if path == "/api/settings":
                    cur = si.load_settings(song_folder)
                    routes = {str(k): (v if v in si.AUXES else None) for k, v in (body.get("routes") or {}).items()}
                    cur["routes"] = routes
                    ref = body.get("reference") or {}
                    refs = {str(f.relative_to(song_folder)) for f in references(song_folder)}
                    cur["reference"] = ({"file": ref["file"], "offset": float(ref.get("offset") or 0),
                                         "in_set": bool(ref.get("in_set", True)),
                                         "name": str(ref.get("name") or "Reference")[:60],
                                         "aux": ref.get("aux") if ref.get("aux") in si.AUXES else None,
                                         "key": ref["key"] if re.fullmatch(r"[A-G][b#]?m?", str(ref.get("key") or "")) else None}
                                        if ref.get("file") in refs else {})
                    si.save_settings(song_folder, cur)
                    return self._send(200, {"saved": True})
                if path == "/api/reference/delete":
                    msg = delete_reference(song_folder, str(body["file"]))
                    return self._send(200, {"message": msg, "song": song_payload(song())})
                if path == "/api/arrangements":
                    cur = si.load_settings(song_folder)
                    cur["arrangements"] = clean_arrangements(body.get("arrangements"))
                    si.save_settings(song_folder, cur)
                    return self._send(200, {"saved": True, "arrangements": cur["arrangements"]})
                if path == "/api/arrangement/layout":
                    from . import arrange
                    try:
                        return self._send(200, arrangement_layout(s, [str(x) for x in body.get("sequence") or []]))
                    except arrange.SectionNotFound as e:
                        return self._send(200, {"error": str(e), "blocks": [], "cuts": 0, "beats": 0.0})
                if path == "/api/arrangement/build":
                    from .cli import build_song
                    from . import arrange
                    a = clean_arrangements([body])[0]
                    if not a["sequence"]:
                        return self._send(400, {"error": "Add some sections first."})
                    template = template_for(song_folder)
                    if not template.exists():
                        return self._send(400, {"error": f"No template at {template}"})
                    import contextlib
                    import io
                    log = io.StringIO()
                    try:
                        with contextlib.redirect_stdout(log):
                            out = build_song(song_folder, template, sequence=a["sequence"], arrangement=a["name"],
                                             show_stems=False)
                    except arrange.SectionNotFound as e:
                        return self._send(400, {"error": str(e)})
                    return self._send(200, {"message": f"Built {out.name} in Tracks Builder.", "log": log.getvalue()})
                if path == "/api/build":
                    from .cli import build_song
                    template = template_for(song_folder)
                    if not template.exists():
                        return self._send(400, {"error": f"No template at {template}"})
                    if not has_lyric_timing(lt.load(s)):
                        return self._send(400, {"error": "Tap the lyric timing on the Lyrics tab first, then build."})
                    import contextlib
                    import io
                    log = io.StringIO()
                    with contextlib.redirect_stdout(log):
                        out = build_song(song_folder, template, show_stems=False)
                    return self._send(200, {"message": f"Built {out.name} in Tracks Builder.", "log": log.getvalue()})
                if path == "/api/export":
                    from . import pro_build
                    mine = [(a["name"], a["sequence"]) for a in (si.load_settings(song_folder).get("arrangements") or [])
                            if a.get("sequence")]
                    try:
                        seqs, note = pc_sequences(s), ""
                    except (pc.NotSignedIn, ConnectionError) as e:
                        seqs, note = [], f" (Planning Center arrangements left out: {e})"
                    # an arrangement saved here wins over the Planning Center one with the same name
                    names = {n.lower() for n, _ in mine}
                    seqs = mine + [(n, q) for n, q in seqs if n.lower() not in names]
                    out, notes = pro_build.export_song(s, song_folder.parent, seqs)
                    msg = f"Saved {out.name} in Tracks Builder with arrangements: Song" + \
                          "".join(f", {n}" for n, _ in seqs) + " (each as 1L and 2L)." + note
                    if notes:
                        msg += " Skipped: " + "; ".join(notes)
                    return self._send(200, {"message": msg})
                if path == "/api/import/pro":
                    from .propresenter import parse_presentation
                    pres = parse_presentation(base64.b64decode(body["data"]))
                    blocks = lt.from_presentation(pres)
                    if not blocks:
                        return self._send(400, {"error": "No lyrics found in that ProPresenter file."})
                    lt.save(s, lt.import_blocks(s, blocks, f"ProPresenter: {body.get('name', pres.name)}", True))
                    return self._send(200, song_payload(s))
                if path == "/api/import/text":
                    blocks = lt.parse_lyrics(str(body["text"]))
                    if not blocks:
                        return self._send(400, {"error": "No lyrics found in that text."})
                    lt.save(s, lt.import_blocks(s, blocks, f"Text file: {body.get('name', 'pasted')}", True))
                    return self._send(200, song_payload(s))
                if path == "/api/pc/import":
                    client = pc.Client()
                    a = client.get(f"/songs/{int(body['song_id'])}/arrangements/{int(body['id'])}")["data"]["attributes"]
                    text = lt.import_text(s, a.get("lyrics") or "",
                                          f"Planning Center: {body.get('song', '')} / {a.get('name', '')}", True)
                    lt.save(s, text)
                    return self._send(200, song_payload(s))
            except (pc.NotSignedIn, ConnectionError) as e:
                return self._send(400, {"error": str(e)})
            except (KeyError, ValueError, IndexError, TypeError) as e:
                return self._send(400, {"error": str(e)})
            self._send(404, {"error": "not found"})

    return Handler


def serve(song_folder: Path, port: int = 8765, open_browser: bool = True) -> None:
    song_folder = Path(song_folder)
    if not (song_folder / "MultiTrack.als").exists():
        raise SystemExit(f"{song_folder} isn't a song folder (no MultiTrack.als)")
    server = ThreadingHTTPServer(("127.0.0.1", port), make_handler(song_folder))
    url = f"http://127.0.0.1:{server.server_address[1]}/"
    print(f"Song editor · Lyrics: {url}  (Ctrl-C to stop)")
    if open_browser:
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


def page() -> str:
    from .pro_build import GROUP_COLORS
    colors = dict(GROUP_COLORS, instrumental="#56B158")
    return PAGE.replace("__GC__", json.dumps(colors))


PAGE = r"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>Tracks Builder · Lyrics</title>
<style>
:root{--bg:#121417;--panel:#1b1e22;--panel2:#22262b;--line:#2d3238;--text:#ecebe7;--dim:#8b9097;--accent:#e0a84f}
*{box-sizing:border-box}body{margin:0;font:14px/1.4 -apple-system,BlinkMacSystemFont,"Helvetica Neue",sans-serif;background:var(--bg);color:var(--text);display:flex;height:100vh}
main{flex:1;overflow:auto;padding:20px 28px 60px;max-width:1500px;margin:0 auto}
.crumb{font-size:11px;letter-spacing:.1em;text-transform:uppercase;color:var(--dim)}
.tabs{display:flex;gap:4px;margin:4px 0 14px;border-bottom:1px solid var(--line)}
.tabs span{padding:8px 12px;color:var(--dim);font-size:13px;border-bottom:2px solid transparent;cursor:pointer}.tabs span:hover{color:var(--text)}
.tabs span.on{color:var(--text);border-bottom-color:var(--accent)}
.menu{position:relative}.menu .items{display:none;position:absolute;right:0;top:calc(100% + 6px);background:var(--panel2);border:1px solid var(--line);border-radius:10px;padding:5px;z-index:5;min-width:260px;box-shadow:0 10px 30px rgba(0,0,0,.4)}
.menu.open .items{display:block}.menu .items button{display:block;width:100%;text-align:left;border:0;background:none;padding:8px 10px;border-radius:7px}
.menu .items button:hover{background:#30353b}
.pcpanel{background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:12px 14px;margin-bottom:16px}
.pcpanel .arr{display:flex;align-items:center;gap:12px;padding:8px 0;border-top:1px solid var(--line)}
.pcpanel .arr:first-of-type{border-top:0}.pcpanel .arr div{flex:1}.pcpanel small{color:var(--dim)}
header{display:flex;align-items:center;gap:12px;margin-bottom:6px;position:sticky;top:-20px;background:var(--bg);padding:14px 0 10px;z-index:2}
header h2{margin:0;font-size:22px;flex:1}
button{background:var(--panel);color:var(--text);border:1px solid var(--line);border-radius:8px;padding:6px 12px;font:inherit;cursor:pointer}
button:hover{border-color:var(--dim)}button.primary{background:var(--accent);color:#1b1b1b;border-color:var(--accent);font-weight:600}
.seg{display:flex}.seg button{border-radius:0}.seg button:first-child{border-radius:8px 0 0 8px}.seg button:last-child{border-radius:0 8px 8px 0;border-left:0}
.seg button.on{background:#383d44;border-color:#4a5058}
.status{color:var(--dim);font-size:12px}.hint{color:var(--dim);font-size:12px;margin:0 0 18px}
kbd{font:11px ui-monospace,Menlo,monospace;background:var(--panel2);border:1px solid var(--line);border-radius:4px;padding:1px 5px;color:var(--text)}
.section{background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:12px 14px 14px;margin-bottom:12px}
.section.blank{opacity:.72}
.shead{display:flex;align-items:center;gap:10px;margin-bottom:10px}
.dot{width:10px;height:10px;border-radius:50%;flex:none}
.shead b{font-size:14px}.shead small{color:var(--dim)}
.shead select{background:var(--bg);color:var(--text);border:1px solid var(--line);border-radius:7px;padding:4px 6px;font:inherit;max-width:220px}
.repeat{color:var(--dim);font-size:12px;margin-left:4px}
.tiles{display:flex;flex-wrap:wrap;gap:10px}
.tile{position:relative;width:170px;aspect-ratio:16/9;background:#0b0c0e;border:1px solid var(--line);border-radius:10px;display:flex;align-items:center;justify-content:center;padding:18px 10px 10px}

.tile .n{position:absolute;top:5px;left:8px;font-size:10px;color:var(--dim);font-variant-numeric:tabular-nums}
.tile .x{position:absolute;top:3px;right:5px;border:0;background:none;color:var(--dim);padding:0 4px;font-size:13px;display:none}
.tile:hover .x{display:block}.tile .x:hover{color:var(--text)}

.add{width:60px;aspect-ratio:auto;align-self:stretch;min-height:60px;border:1px dashed var(--line);border-radius:10px;background:none;color:var(--dim);font-size:20px}
.add:hover{color:var(--text);border-color:var(--dim)}
.empty{color:var(--dim);padding:40px 0}
.chips{display:flex;gap:8px;margin-bottom:14px}.chipinfo{background:var(--panel);border:1px solid var(--line);border-radius:9px;padding:7px 12px;display:flex;gap:8px;font-size:13px}.chipinfo span{color:var(--dim)}.chipinfo b{font-family:ui-monospace,Menlo,monospace}
.card{background:var(--panel);border:1px solid var(--line);border-radius:14px;margin-bottom:16px}
.cardhead{display:flex;align-items:baseline;gap:12px;padding:12px 14px;border-bottom:1px solid var(--line)}.cardhead h3{margin:0;font-size:15px;letter-spacing:0;text-transform:none;color:var(--text)}
.routing{display:flex;flex-direction:column}.rrow{display:grid;grid-template-columns:190px 190px 44px minmax(0,1fr);gap:12px;align-items:center;padding:6px 14px;border-top:1px solid var(--line)}
.rrow.rhead{border-top:0;background:var(--panel2);color:var(--dim);font-size:12px}.rrow.soloed{background:#262a31}.sname{font-weight:500}
.lbl.warn{color:#e0b062}select.aux{background:var(--bg);color:var(--text);border:1px solid var(--line);border-radius:7px;padding:5px 6px;font:inherit;font-size:13px;width:100%}select.aux.off{color:var(--dim);border-style:dashed}
button.solo{width:40px;height:32px;padding:0}button.solo.on{background:var(--accent);color:#1b1b1b;border-color:var(--accent)}
.wavebox{position:relative;height:36px;background:var(--bg);border-radius:5px;overflow:hidden}.wave{width:100%;height:36px;display:block}
.playhead{position:absolute;top:0;bottom:0;width:2px;background:#fff;left:0;pointer-events:none}
.timeline{position:relative;height:18px}.tsecb{position:absolute;top:0;height:18px;border-radius:3px;font-size:10px;font-weight:600;color:#fff;padding:2px 4px;overflow:hidden;white-space:nowrap;box-sizing:border-box;border-right:1px solid var(--panel2)}
.tlwrap{position:relative}.tlwrap .timeline{cursor:pointer}.tltime{position:absolute;right:0;top:20px}
.rrow.rhead{position:sticky;top:44px;z-index:3;height:44px}.wavebox{cursor:pointer}
.refbody{display:flex;flex-wrap:wrap;gap:18px;padding:12px 14px}.refleft{flex:999 1 560px;min-width:0;display:flex;flex-direction:column;gap:10px}
.refright{flex:0 0 330px;display:grid;grid-template-columns:90px 1fr;gap:8px 10px;align-items:center;align-content:start}
.lanes{display:grid;grid-template-columns:70px minmax(0,1fr);gap:6px 10px;align-items:center}.lane{height:36px}
.refcard.drop{border-color:var(--accent);background:#23211c}button.addref{border-style:dashed}
input.txt{background:var(--bg);color:var(--text);border:1px solid var(--line);border-radius:7px;padding:5px 7px;font:inherit;font-size:13px;width:100%}
.refleft button.del{color:var(--dim)}.refleft button.del:hover{color:#e07a6a;border-color:#e07a6a}button:disabled{opacity:.45;cursor:default}.row.nowrap{flex-wrap:nowrap;white-space:nowrap}.seg.small button{padding:3px 9px;font-size:12px}.refleft select.aux{width:auto;max-width:420px}.rrow.refrow{background:#1f1d19}
.chips{align-items:center;flex-wrap:wrap}.chipinfo.warn b{color:#e0b062}.buildline{font-size:13px;max-width:560px}.buildline summary{cursor:pointer;color:var(--text)}
.buildline summary.warn{color:#e0b062}.buildline summary.nolog{list-style:none;cursor:default}.buildline .buildlog{margin:6px 0 0;max-height:300px}.row{display:flex;gap:8px;align-items:center;flex-wrap:wrap}
.buildlog{margin:0 14px 14px;color:var(--dim);font-size:12px;white-space:pre-wrap;max-height:240px;overflow:auto}.buildlog:empty{display:none}
.tapbar{display:flex;align-items:center;gap:10px;background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:10px 12px}
.tapbar .pos{font:600 22px/1 ui-monospace,Menlo,monospace;min-width:90px;color:var(--accent)}
.lbl{color:var(--dim);font-size:12px}.num{width:80px;background:var(--bg);color:var(--text);border:1px solid var(--line);border-radius:6px;padding:5px 7px;font:inherit}.stems{display:flex;flex-wrap:wrap;gap:6px 14px;margin-bottom:12px}
.stems label{display:flex;gap:5px;align-items:center;font-size:13px;color:var(--dim)}.stems label.ref{color:var(--accent);font-weight:600}
.recall{color:#e46a65;font-weight:600}.recall.on{background:#b8322e;border-color:#b8322e;color:#fff}.recbtn{color:#e46a65}
.none{color:var(--dim);font-size:12px;padding:2px 0}
.pair{display:grid;grid-template-columns:minmax(0,1fr) 400px;gap:18px;align-items:start}
.group.unused{opacity:.75}.shead .gname{background:transparent;border:0;color:var(--accent);font-family:inherit;font-weight:600;font-size:12px;letter-spacing:.1em;padding:2px 0;width:200px}
.shead .del{margin-left:auto;padding:3px 9px;font-size:12px;color:var(--dim)}
.strip{display:flex;flex-wrap:wrap;gap:8px;margin-bottom:8px}
.chip{background:var(--panel);border:1px solid var(--line);border-left-width:4px;border-radius:10px;padding:7px 9px;min-width:118px}
.chip.blank{opacity:.7}.chip .cn{font-weight:600;font-size:13px}
.chip .cb{color:var(--dim);font-size:11px;margin:1px 0 5px}.chip select{width:100%;font-size:12px;padding:2px 4px;background:var(--bg);color:var(--text);border:1px solid var(--line);border-radius:6px}
.tile .txt{white-space:pre-wrap;text-align:center;color:#fff;font-weight:600;font-size:12.5px;line-height:1.35;overflow:hidden;max-height:100%}
.tile{cursor:pointer}.tile.editing{border-color:#7aa7e0;box-shadow:0 0 0 2px rgba(122,167,224,.35)}.tile.sel{border-color:#7aa7e0;box-shadow:0 0 0 2px rgba(122,167,224,.35)}
.rows{background:var(--bg);border:1px solid var(--line);border-radius:10px;padding:6px 0}
.rows .bh{display:flex;align-items:center;gap:8px;padding:10px 14px 4px;font-size:11px;letter-spacing:.1em;color:var(--accent);font-weight:600}
.rows .bh .dot{width:8px;height:8px}
.rows .r{display:flex;gap:8px;padding:2px 14px 2px 10px;align-items:flex-start}
.rows .r .n{width:20px;text-align:right;color:var(--dim);font-size:11px;padding-top:6px;font-variant-numeric:tabular-nums}
.rows .r textarea{flex:1;background:var(--panel2);color:var(--text);border:1px solid transparent;border-radius:6px;padding:5px 8px;font:inherit;font-size:13px;resize:none;overflow:hidden}
.rows .r textarea:focus{outline:0;border-color:#7aa7e0;box-shadow:0 0 0 1px #7aa7e0}
.rows .r:hover textarea{border-color:var(--line)}
.rows .addrow{margin:4px 0 0 38px;padding:2px 8px;font-size:12px;color:var(--dim);background:none;border:0}
h3{font-size:12px;letter-spacing:.1em;text-transform:uppercase;color:var(--dim);margin:26px 0 10px}
.songbar{position:relative;height:30px;background:var(--panel);border:1px solid var(--line);border-radius:8px;overflow:hidden;cursor:pointer;margin-bottom:14px}
.songbar .sb{position:absolute;top:0;bottom:0;background:#262a30;border-right:1px solid var(--bg);font-size:10px;font-weight:600;color:var(--dim);padding:3px 4px;overflow:hidden;white-space:nowrap}
.songbar .sb.core{color:#fff}.songbar .mk{position:absolute;bottom:0;height:9px;width:2px;margin-left:-1px;background:rgba(255,255,255,.85);pointer-events:none}
.songbar .playhead{background:var(--accent)}
select.occ{background:var(--bg);color:var(--text);border:1px solid var(--line);border-radius:6px;padding:2px 4px;font:inherit;font-size:12px}
.slidebar{position:relative;height:46px;margin-top:10px;background:var(--bg);border:1px solid var(--line);border-radius:8px;overflow:hidden;cursor:pointer}
.slidebar .wave{position:absolute;inset:0;width:100%;height:100%}.slidebar .lead{position:absolute;left:0;top:0;bottom:0;background:rgba(255,255,255,.04);border-right:1px dashed var(--line)}
.slidebar .bl{position:absolute;top:0;bottom:0;width:1px;background:#2d3238}.slidebar .bl.down{background:#4a505c}
.slidebar .bl span{position:absolute;top:1px;left:3px;font:9px ui-monospace,Menlo,monospace;color:var(--dim)}
.slidebar .smk{position:absolute;top:12px;bottom:0;width:0;border-left:2px solid;cursor:pointer}
.slidebar .smk span{position:absolute;top:-1px;left:0;font:600 10px ui-monospace,Menlo,monospace;color:#fff;background:#0b0c0e;border-radius:3px;padding:0 3px}
.slidebar .smk.sel{border-color:#7aa7e0!important}.slidebar .smk.sel span{background:#7aa7e0;color:#10161e}
.slidebar .smk.cur span{background:var(--accent);color:#1b1b1b}.slidebar .smk::before{content:"";position:absolute;left:-7px;right:-7px;top:0;bottom:0}
.stemwrap{position:relative}.stempop{display:none;position:absolute;right:0;top:calc(100% + 6px);z-index:6;background:var(--panel2);border:1px solid var(--line);border-radius:10px;padding:10px 12px;width:360px;box-shadow:0 10px 30px rgba(0,0,0,.4)}
.stempop.open{display:block}.stempop .stems{display:grid;grid-template-columns:1fr 1fr;gap:6px 12px;margin:0}button.mini{padding:1px 7px;font-size:11px}
.notice.needtiming span{flex:1}.notice{display:flex;align-items:center;gap:12px;background:#2b2416;border:1px solid #5c4518;color:#f5d59e;border-radius:10px;padding:10px 14px;margin:0 0 14px;font-size:13px}
.section{scroll-margin-top:215px}.section.playing{border-color:#5c4a2a}.shead .nowat{display:none;color:var(--accent);font-size:12px;font-weight:600}
.section.playing .shead .nowat{display:inline}.tile.now{border-color:var(--accent);box-shadow:0 0 0 2px rgba(224,168,79,.35)}.rows .r.now{background:#3a2f1c}.rows .r.now .t{color:var(--accent)}
.band{position:sticky;top:37px;z-index:3;background:var(--bg);padding:8px 0 2px}.band .songbar{margin:8px 0 0}
.rows .r .t.moved::after{content:"•";color:#7aa7e0;margin-left:2px}.slidebar .smk.moved span{outline:1px dashed #7aa7e0}
.slidebar .after{position:absolute;top:0;bottom:0;right:0;background:repeating-linear-gradient(135deg,rgba(0,0,0,.35) 0 6px,rgba(0,0,0,.15) 6px 12px);border-left:2px solid var(--dim);pointer-events:none}
.slidebar .endh{position:absolute;top:0;bottom:0;width:12px;margin-left:-6px;cursor:ew-resize;z-index:2}.slidebar .endh::after{content:"";position:absolute;left:4px;top:8px;bottom:8px;width:4px;border-radius:2px;background:var(--text);opacity:.7}
.slidebar .endh:hover::after{opacity:1;background:var(--accent)}.slidebar .endlbl{position:absolute;right:12px;bottom:2px;font:600 10px ui-monospace,Menlo,monospace;color:var(--dim);white-space:nowrap}
.slidebar .smk.out{opacity:.35}.rows .r.out textarea{opacity:.45}.rows .r.out .t{text-decoration:line-through}.tile.out{opacity:.35}
.smap{position:relative;flex:1;min-width:320px;max-width:900px;height:22px;background:var(--bg);border:1px solid var(--line);border-radius:6px;overflow:hidden}
.smap .sm{position:absolute;top:0;bottom:0;border-right:1px solid var(--panel);background:#2a2e35;cursor:pointer;overflow:hidden;white-space:nowrap;font-size:9px;line-height:22px;padding-left:3px;color:var(--dim)}
.smap .sm.other{background:repeating-linear-gradient(135deg,#2a2e35 0 4px,#23262c 4px 8px)}.smap .sm.on{color:#fff;font-weight:600}.smap .sm:hover{outline:1px solid var(--text);outline-offset:-1px;z-index:1}
.smap .smext{position:absolute;top:0;bottom:0;pointer-events:none}.songbar .sbext{position:absolute;top:0;bottom:0;pointer-events:none}.slidebar .ext{position:absolute;top:0;bottom:0;pointer-events:none}
.smap .smh{position:absolute;top:0;bottom:0;width:12px;margin-left:-6px;cursor:ew-resize;z-index:2}.smap .smh::after{content:"";position:absolute;left:4px;top:3px;bottom:3px;width:4px;border-radius:2px;background:var(--text)}.smap .smh:hover::after{background:var(--accent)}
.smap .smtap{position:absolute;bottom:0;height:3px;background:var(--text);pointer-events:none}
.slidebar .sname{position:absolute;bottom:2px;margin-left:3px;font:600 9px -apple-system,sans-serif;color:var(--dim);pointer-events:none;white-space:nowrap}
.rows .r .send{display:none;flex:none;width:96px;margin-left:4px;background:var(--bg);color:var(--text);border:1px solid var(--line);border-radius:6px;font-size:11px;padding:2px}.rows .r.out .send{display:inline-block}
.lenbox{display:inline-flex;align-items:center;gap:5px;margin-right:12px}.lenbox .nb{padding:1px 0;width:24px}.lenbox b{font-size:12px;font-variant-numeric:tabular-nums}
.links{display:flex;flex-wrap:wrap;align-items:center;gap:8px;margin:-4px 0 10px 20px}
.lchip{display:inline-flex;align-items:center;gap:4px;background:var(--panel2);border:1px solid var(--line);border-left-width:4px;border-radius:7px;padding:2px 4px 2px 8px;font-size:12px}
.lchip button{border:0;background:none;color:var(--dim);padding:0 4px;font-size:11px}.lchip button:hover{color:var(--text)}
.rows .r .cut{flex:none;width:26px;border:0;background:none;color:var(--dim);padding:4px 0 0;font-size:12px;visibility:hidden}.rows .r:hover .cut{visibility:visible}.rows .r .cut:hover{color:var(--accent)}
#playbtn.going{background:#2f9e55;border-color:#2f9e55;color:#fff;font-weight:600}
.verbar{display:flex;align-items:center;gap:12px;padding:8px 0 4px}
.shead .sbtn{padding:3px 9px;font-size:12px}.shead .del{margin-left:0}.shead .tdone{color:#6cc070;font-size:12px}
.rows .r .t{width:52px;flex:none;border:0;background:none;padding:6px 0 0;text-align:right;color:var(--dim);font:11px ui-monospace,Menlo,monospace}
.rows .r .t.set{color:var(--text)}.rows .r .t:focus{outline:0}
.rows .r.next{box-shadow:inset 3px 0 #5b4a2a}
.rows .r.sel{background:#262c35}.rows .r.sel .t{color:#7aa7e0}.tile.cur{border-color:var(--accent);box-shadow:0 0 0 2px rgba(224,168,79,.35)}
.arrgrid{display:grid;grid-template-columns:270px minmax(0,1fr);gap:18px;align-items:start}.arrside .cardhead{padding:10px 12px}
.arrlist{padding:6px;display:flex;flex-direction:column;gap:2px}.arritem{display:flex;justify-content:space-between;align-items:center;gap:8px;padding:8px 10px;border-radius:8px;cursor:pointer}
.arritem:hover{background:var(--panel2)}.arritem.on{background:#30353b;font-weight:600}.arritem small{color:var(--dim);font-weight:400}.arritem.pc{cursor:default}
.arrside h4{margin:12px 16px 2px;font-size:11px;letter-spacing:.1em;text-transform:uppercase;color:var(--dim)}button.addarr{border-style:dashed;margin-top:6px}button.mini{padding:3px 9px;font-size:12px}
.arrhead{display:flex;align-items:center;gap:12px;flex-wrap:wrap;margin-bottom:12px}input.arrname{font-size:18px;font-weight:700;width:300px;padding:6px 10px}
.arrhead button.del{color:var(--dim)}.arrhead button.del:hover{color:#e07a6a;border-color:#e07a6a}
.palette{display:flex;flex-wrap:wrap;gap:6px;margin:6px 0 16px}.pchip{border-left-width:5px;background:var(--panel2);padding:7px 10px;cursor:grab;font-weight:600;font-size:13px}
.pchip small{font-weight:400;color:var(--dim);margin-left:6px;font-family:ui-monospace,Menlo,monospace;font-size:11px}
.astrip{padding:8px;background:var(--bg);border:1px solid var(--line);border-radius:10px;overflow-x:auto;margin-top:6px}
.arow{display:flex;gap:3px;min-height:58px}.arow.dropend{box-shadow:inset -4px 0 0 var(--accent);border-radius:6px}
.ablock{position:relative;flex:1 1 0;min-width:78px;border-radius:7px;padding:6px 8px;display:flex;flex-direction:column;justify-content:space-between;font-size:12px;font-weight:600;color:#fff;cursor:grab;user-select:none;border:2px solid transparent;overflow:hidden}
.ablock span{white-space:nowrap;overflow:hidden;text-overflow:ellipsis;padding-right:10px}.ablock small{font-weight:400;opacity:.8;font-family:ui-monospace,Menlo,monospace;font-size:10.5px;white-space:nowrap}
.ablock.sel{border-color:#fff;box-shadow:0 0 0 2px rgba(122,167,224,.6)}.ablock.lock{cursor:default;opacity:.65}
.ablock.cut{border-left:2px dashed var(--accent)}
.ablock .x{position:absolute;top:1px;right:2px;border:0;background:none;color:#fff;padding:0 4px;display:none;font-size:13px}.ablock:hover .x{display:block}
.ablock.dropb{box-shadow:-5px 0 0 var(--accent)}
.alyrlbl{margin:8px 0 2px}.alyr{display:flex;gap:3px}.alyr span{flex:1 1 0;min-width:78px;font-size:11px;color:var(--dim);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;padding:0 4px}
.warnbox{background:#2b2416;border:1px solid #5c4518;color:#f5d59e;border-radius:8px;padding:8px 12px;margin:10px 0;font-size:13px}
</style></head><body>
<main id="main"><p class="empty">Loading…</p></main>
<script>
// ProPresenter group colours (the church's defaults, as in pro_build.GROUP_COLORS);
// numbered sections not listed use their base colour ("Verse 7" -> Verse)
const GROUP_COLORS=__GC__;
function secColor(n){const k=(n||"").trim().toLowerCase().replace(/^[12]l\s+/,"").replace(/\bpre[\s-]*chorus/,"prechorus").replace(/[^a-z0-9 ]/g," ").replace(/\s+/g," ").trim();
 if(GROUP_COLORS[k])return GROUP_COLORS[k];const base=k.replace(/ \d+$/,"");if(GROUP_COLORS[base])return GROUP_COLORS[base];
 const w=Object.keys(GROUP_COLORS).find(w=>base.replace(/ /g,"").startsWith(w));return w?GROUP_COLORS[w]:"#4a505c"}
let S=null, ver="1 Line", dirty=false, pcList=null, pcMsg="";
const $=(t,a={},...k)=>{const e=document.createElement(t);for(const[x,y]of Object.entries(a)){if(x.startsWith("on"))e[x]=y;else if(x==="text")e.textContent=y;else if(x==="value")e.value=y;else e.setAttribute(x,y)}k.forEach(c=>c!==""&&c!=null&&e.append(c));return e};
const sep=()=>ver==="2 Line"?"\n":" ";
function block(n){return S.text.blocks.find(b=>b.name===n)}
async function load(){S=await (await fetch("/api/song")).json();taps=null;dirty=false;draw()}
async function pcFind(){pcList=[];pcMsg="Looking in Planning Center…";draw();
 const r=await fetch("/api/pc/arrangements");const j=await r.json();if(!r.ok){pcMsg=j.error;pcList=[];draw();return}
 pcList=j;pcMsg=j.length?"":"No song with this title in Planning Center.";draw()}
async function pcImport(a){if(S.text&&!confirm("Replace this song's lyrics with the "+a.name+" arrangement from Planning Center? Your edits will be lost."))return;
 const r=await fetch("/api/pc/import",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(a)});const j=await r.json();
 if(!r.ok){pcMsg=j.error;draw();return}S=j;taps=null;pcList=null;pcMsg="";dirty=false;draw();document.getElementById("status").textContent="Imported from Planning Center"}
function importMenu(){const wrap=$("div",{class:"menu"});
 const pick=(accept,handler)=>{const f=$("input",{type:"file",accept,style:"display:none"});f.onchange=()=>{if(f.files[0])handler(f.files[0])};document.body.append(f);f.click()};
 const items=$("div",{class:"items"},
  $("button",{onclick:()=>{wrap.classList.remove("open");pcFind()}},"From Planning Center…"),
  $("button",{onclick:()=>{wrap.classList.remove("open");pick(".pro",fromPro)}},"From a ProPresenter file (.pro)…"),
  $("button",{onclick:()=>{wrap.classList.remove("open");pick(".txt,.text,.md,text/plain",fromText)}},"From a text file…"));
 wrap.append($("button",{onclick:e=>{e.stopPropagation();wrap.classList.toggle("open")}},"Import lyrics ▾"),items);return wrap}
document.addEventListener("click",()=>document.querySelectorAll(".menu.open,.stempop.open").forEach(m=>m.classList.remove("open")));
async function importFile(url,payload){if(S.text&&!confirm("Replace this song's lyrics with the imported ones? Your edits will be lost."))return;
 const r=await fetch(url,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(payload)});const j=await r.json();
 if(!r.ok){alert(j.error);return}S=j;taps=null;pcList=null;dirty=false;draw();document.getElementById("status").textContent="Imported"}
async function exportPro(){if(dirty&&!confirm("Export the last saved lyrics? (You have unsaved changes.)"))return;
 const st=document.getElementById("status");st.textContent="Exporting…";
 const r=await fetch("/api/export",{method:"POST",headers:{"Content-Type":"application/json"},body:"{}"});const j=await r.json();
 st.textContent=r.ok?"Exported":"Export failed";alert(r.ok?j.message:j.error)}
async function fromPro(file){const buf=new Uint8Array(await file.arrayBuffer());let bin="";for(let i=0;i<buf.length;i+=32768)bin+=String.fromCharCode.apply(null,buf.subarray(i,i+32768));
 importFile("/api/import/pro",{name:file.name,data:btoa(bin)})}
async function fromText(file){importFile("/api/import/text",{name:file.name,text:await file.text()})}
function pcPanel(){const p=$("div",{class:"pcpanel"},$("div",{class:"shead"},$("b",{text:"Import from Planning Center"}),$("small",{text:"read only"}),
  $("button",{style:"margin-left:auto",onclick:()=>{pcList=null;pcMsg="";draw()}},"Close")));
 if(pcMsg)p.append($("div",{class:"none",text:pcMsg}));
 (pcList||[]).forEach(a=>p.append($("div",{class:"arr"},$("div",{},$("b",{text:a.name}),$("br"),
  $("small",{text:a.lines?`${a.lines} lines · ${a.sections.join(" / ")||"no section headings"}`:"no lyrics"})),
  a.lines?$("button",{onclick:()=>pcImport(a)},"Import"):"")));return p}
function mark(){dirty=true;const st=document.getElementById("status");if(st)st.textContent="Unsaved changes";histSoon()}
// ---- undo: snapshots of the lyrics page (slides, links, taps, 2 Line moves, stretches) ----
let hist=[],hpos=-1,histT=null;
function snap(){return JSON.stringify({text:S.text,taps,two,occ})}
function histReset(){clearTimeout(histT);histT=null;hist=[snap()];hpos=0;updUndo()}
function histPush(){clearTimeout(histT);histT=null;if(rec||!S||!S.text||!taps||hpos<0)return;const v=snap();if(hist[hpos]===v)return;
 hist=hist.slice(0,hpos+1);hist.push(v);if(hist.length>100)hist.shift();hpos=hist.length-1;updUndo()}
function histSoon(){if(rec)return;clearTimeout(histT);histT=setTimeout(histPush,400)}         // quick changes (typing, taps) count as one
function restore(v){const o=JSON.parse(v);S.text=o.text;taps=o.taps;two=o.two;occ=o.occ;sel=null;dirty=true;draw();
 const st=document.getElementById("status");if(st)st.textContent="Unsaved changes";updUndo()}
function undo(){if(rec)stopRecording();histPush();if(hpos<=0)return;hpos--;restore(hist[hpos])}
function redo(){if(hpos>=hist.length-1)return;hpos++;restore(hist[hpos])}
function updUndo(){const u=document.getElementById("undobtn"),r=document.getElementById("redobtn");if(u)u.disabled=hpos<=0&&!histT;if(r)r.disabled=hpos>=hist.length-1}
function focusTile(bname,i,pos){requestAnimationFrame(()=>{const t=document.querySelector(`.rows textarea[data-b="${CSS.escape(bname)}"][data-i="${i}"]`);if(t){t.focus();t.setSelectionRange(pos,pos);t.scrollIntoView({block:"nearest"})}})}
function editing(bname,i){document.querySelectorAll(".tile.editing").forEach(t=>t.classList.remove("editing"));
 document.querySelectorAll(`.tile[data-b="${CSS.escape(bname)}"][data-i="${i}"]`).forEach(t=>t.classList.add("editing"))}
function tile(b,i){const sl=b.slides[ver];
 const t=$("div",{class:"tile","data-b":b.name,"data-i":i,title:"Click to select (← / → moves it) · double-click to edit",onclick:ev=>select(b,i,ev),ondblclick:()=>focusTile(b.name,i,(sl[i]||"").length)},
  $("span",{class:"n",text:i+1}),$("div",{class:"txt",text:sl[i]}));return t}
function editorRow(b,i){const sl=b.slides[ver];
 const ta=$("textarea",{"data-b":b.name,"data-i":i,rows:1,value:sl[i],spellcheck:"false"});
 const fit=()=>{ta.style.height="auto";ta.style.height=ta.scrollHeight+"px"};requestAnimationFrame(fit);
 ta.onfocus=()=>editing(b.name,i);ta.onblur=()=>document.querySelectorAll(".tile.editing").forEach(t=>t.classList.remove("editing"));
 ta.oninput=()=>{fit();sl[i]=ta.value;mark();
  document.querySelectorAll(`.tile[data-b="${CSS.escape(b.name)}"][data-i="${i}"] .txt`).forEach(o=>o.textContent=ta.value)};
 ta.onkeydown=e=>{
  if(e.key==="Enter"&&e.altKey){e.preventDefault();const p=ta.selectionStart,a=ta.value.slice(0,p).replace(/\s+$/,""),c=ta.value.slice(p).replace(/^\s+/,"");
   sl.splice(i,1,a,c);mark();draw();focusTile(b.name,i+1,0);return}
  if(e.key==="Backspace"&&ta.selectionStart===0&&ta.selectionEnd===0&&i>0){e.preventDefault();const prev=sl[i-1],cur=sl[i];
   const joined=cur?(prev?prev+sep()+cur:cur):prev;sl.splice(i-1,2,joined);mark();draw();focusTile(b.name,i-1,cur&&prev?prev.length+1:prev.length);return}
  if(e.key==="Backspace"&&i===0&&!ta.value&&sl.length>1){e.preventDefault();sl.splice(0,1);mark();draw();focusTile(b.name,0,0);return}
  if(e.key==="ArrowDown"&&ta.selectionStart===ta.value.length){const n=document.querySelectorAll(".rows textarea"),k=[...n].indexOf(ta);if(n[k+1]){e.preventDefault();n[k+1].focus()}}
  if(e.key==="ArrowUp"&&ta.selectionStart===0){const n=document.querySelectorAll(".rows textarea"),k=[...n].indexOf(ta);if(k>0){e.preventDefault();n[k-1].focus()}}};
 const badge=$("button",{class:"t",title:ver==="1 Line"?"When this slide shows. Click, then ← / → to move it.":"When this slide shows (follows 1 Line). Click, then ← / → to move just this 2-line slide.",
  onclick:ev=>select(b,i,ev)},"—");
 const cut=i>0?$("button",{class:"cut",title:"Start a new lyric section with this slide (and the ones after it)",onclick:()=>splitAt(b,i)},"✂"):
  $("button",{class:"cut",title:"Join these slides onto the end of the lyric section above",onclick:()=>joinUp(b)},"⤒");
 const send=$("select",{class:"send",title:"Send this slide, and the ones after it, to another lyric section",onchange:e=>{const v=e.target.value;e.target.value="";
   if(v==="__new")splitAt(b,i);else if(v)sendTo(b,i,block(v))}},
  $("option",{value:"",text:"Send to…"}),...S.text.blocks.filter(x=>x!==b).map(x=>$("option",{value:x.name,text:x.name})),$("option",{value:"__new",text:"New section…"}));
 return $("div",{class:"r","data-b":b.name,"data-i":i},badge,ta,send,cut)}
function groupBox(b,used){b.slides[ver]=b.slides[ver]||[];const sl=b.slides[ver];
 const tiles=$("div",{class:"tiles"});sl.forEach((_,i)=>tiles.append(tile(b,i)));
 if(!sl.length)tiles.append($("div",{class:"none",text:"No slides"}));
 const rows=$("div",{class:"rows"});sl.forEach((_,i)=>rows.append(editorRow(b,i)));
 rows.append($("button",{class:"addrow",onclick:()=>{sl.push("");mark();draw();focusTile(b.name,sl.length-1,0)}},"+ slide"));
 const name=$("input",{class:"gname",value:b.name,onchange:e=>{const old=b.name,n=e.target.value.trim();if(!n||block(n)){e.target.value=old;return}
  for(const k in taps)if(k.startsWith(old+":")){taps[n+k.slice(old.length)]=taps[k];delete taps[k]}
  if(two[old]){two[n]=two[old];delete two[old]}const ex=(S.text.timing||{}).extend||{};if(ex[old]!=null){ex[n]=ex[old];delete ex[old]}if(occ[old]!=null){occ[n]=occ[old];delete occ[old]}
  b.name=n;for(const k in S.text.mapping)if(S.text.mapping[k]===old)S.text.mapping[k]=n;storeTaps();mark();draw()}});
 const core=coreList().includes(b),o=occurrences(b);
 const where=!core?$("small",{text:used?"no lyrics on 1 Line yet":"not matched to a section yet"}):
  o.length>1?$("select",{class:"occ",title:"Which time through the song to tap along with",onchange:ev=>{
    const old=occOf(b);occ[b.name]=+ev.target.value;const nu=occOf(b);
    tapEntries().filter(x=>x.b===b).forEach(x=>{if(taps[x.key]!=null)taps[x.key]+=nu.start-old.start});
    for(const k in two[b.name]||{})two[b.name][k]+=nu.start-old.start;storeTaps();mark();
    const el=document.querySelector(`.slidebar[data-b="${CSS.escape(b.name)}"]`);if(el)el.replaceWith(slideBar(b));refreshTaps()}},
    ...o.map((s,j)=>{const op=$("option",{value:j,text:`at bar ${Math.round(s.bar*100)/100}`});if(j===(occ[b.name]||0))op.selected=true;return op})):
  $("small",{text:"at bar "+Math.round(o[0].bar*100)/100});
 return $("div",{class:"section group"+(used?"":" unused")},
  $("div",{class:"shead"},$("span",{class:"dot",style:`background:${secColor(b.name)}`}),name,where,
   $("small",{text:o.length>1?`used ${o.length}× in the song`:""}),core?$("span",{class:"nowat"}):"",
   core?$("span",{class:"tdone","data-b":b.name}):"",$("span",{style:"flex:1"}),
   core?$("button",{class:"sbtn",title:"Space this section's slides evenly on downbeats",onclick:()=>autofill(b)},"Autofill"):"",
   core?$("button",{class:"sbtn recbtn","data-b":b.name,onclick:()=>{stopRecording();recordSection(b)}},"● Record"):"",
   core?$("button",{class:"sbtn",title:"Clear this section's taps, 2 Line moves and length change",onclick:()=>resetBlock(b)},"Reset"):"",
   moreMenu(b)),
  linkRow(b),$("div",{class:"pair"},tiles,rows),core?slideBar(b):"")}
function header(m){m.append($("div",{class:"crumb",text:"Song editor"}));
 const lyr=tab==="lyrics";
 m.append($("header",{},$("h2",{text:S.title}),
  lyr?importMenu():"",lyr?$("button",{onclick:exportPro,title:"Write this song's ProPresenter file (1 Line and 2 Line) into its Tracks Builder folder"},"Export to ProPresenter"):"",
  lyr&&S.text?$("button",{id:"undobtn",title:"Undo (⌘Z)",onclick:undo,...(hpos<=0?{disabled:""}:{})},"↶"):"",
  lyr&&S.text?$("button",{id:"redobtn",title:"Redo (⇧⌘Z)",onclick:redo,...(hpos>=hist.length-1?{disabled:""}:{})},"↷"):"",
  $("span",{class:"status",id:"status",text:(tab==="arrange"?arrDirty:(dirty||settingsDirty))?"Unsaved changes":""}),
  $("button",{class:tab==="stems"||tab==="arrange"?"":"primary",onclick:()=>tab==="arrange"?saveArrs():lyr?save():saveSettings()},"Save"),
  tab==="stems"?(hasTiming()?$("button",{class:"primary",onclick:buildSong,title:"Save, then build the song straight through into its Tracks Builder folder"},"Save & build"):
   $("button",{class:"primary",disabled:"",title:"Building needs the lyric timing: tap it on the Lyrics tab first"},"Save & build")):""));
 m.append($("div",{class:"tabs"},...[["stems","Stems & routing"],["lyrics","Lyrics"],["custom","Custom tracks"],["arrange","Arrangements"]].map(([k,l])=>
  $("span",{class:tab===k?"on":"",onclick:()=>{if(k===tab)return;stop();stopSolo();solo=null;tab=k;draw()}},l))))}
function draw(){const m=document.getElementById("main");const y=m.scrollTop;
 if(tab==="stems"){drawStems();return}
 m.innerHTML="";header(m);
 if(tab==="arrange"){drawArrange(m);m.scrollTop=y;return}
 if(tab==="custom"){m.append($("p",{class:"empty",text:"Custom tracks (recorded parts, imported audio, MIDI) come next."}));return}
 if(pcList!==null)m.append(pcPanel());
 if(!S.text){m.append($("p",{class:"empty",text:"No lyrics yet. Use Import lyrics to bring in this song's lyrics."}));return}
 drawLyrics(m);m.scrollTop=y}
// ---- the lyric editor: tap timing on top, then the song, then the slides ---------
let PRE=2;try{PRE=+localStorage.getItem("tb.preroll")||2}catch(e){}
let Q=null, taps=null, sel=null, two={}, ptr=0, AC=null, chosen=null, chosenKey="", playing=null, posBeats=0, mix=null, mixKey="", refBuf={}, out=null;
let occ={};   // lyric section -> index (into its occurrences) of the one being tapped
function coreList(){const order=[];S.sections.forEach(s=>{const n=S.text.mapping[s.index];const b=block(n);
  if(b&&(b.slides["1 Line"]||[]).some(t=>t.trim())&&!order.includes(b))order.push(b)});return order}
function occurrences(b){return S.sections.filter(s=>S.text.mapping[s.index]===b.name)}
function occOf(b){const o=occurrences(b);return o[Math.min(occ[b.name]||0,o.length-1)]}
function tapEntries(){const out=[];coreList().forEach(b=>{const sec=occOf(b);
  (b.slides["1 Line"]||[]).filter(t=>t.trim()).forEach((t,k)=>out.push({b,sec,k,text:t,key:b.name+":"+k}))});return out}
// the tap key of 1-line slide i of block b (empty slides aren't tapped)
function keyFor(b,i){const sl=b.slides["1 Line"]||[];if(!(sl[i]||"").trim())return null;let k=0;for(let j=0;j<i;j++)if((sl[j]||"").trim())k++;return b.name+":"+k}
const norm=t=>(t||"").toLowerCase().replace(/[^a-z0-9 ]/g,"").replace(/\s+/g," ").trim();
// when each slide of version v shows (beats in the tapped occurrence; null = not tapped).
// 2 Line follows 1 Line: a 2-line slide changes with the 1-line slide that starts it.
function blockTimes(b,v){const one=b.slides["1 Line"]||[];const t1=one.map((t,i)=>{const k=keyFor(b,i);return k&&taps[k]!=null?taps[k]:null});
 if(v==="1 Line")return t1;const ones=one.map(norm),out=[];let k=0;
 // the 2-line slides are the 1-line lines in order: match by position (a repeated line can't fool it)
 const filled=ones.map((t,i)=>t?i:-1).filter(i=>i>=0),twos=(b.slides["2 Line"]||[]).map(t=>t.split("\n").filter(l=>l.trim()).map(norm));
 if(JSON.stringify(twos.flat())===JSON.stringify(filled.map(i=>ones[i]))){let at=0;
  twos.forEach(ls=>{const j=ls.length&&at<filled.length?filled[at]:null;out.push(j!=null?t1[j]:(out.length?out[out.length-1]:null));at+=ls.length});
  const o=two[b.name]||{};for(const i in o)if(+i<out.length&&out[+i]!=null)out[+i]=o[i];return out}
 (b.slides["2 Line"]||[]).forEach(t=>{const f=norm(t.split("\n")[0]);let j=-1;
  for(let i=k;i<ones.length;i++)if(ones[i]===f||(f&&ones[i].startsWith(f.slice(0,12)))){j=i;break}
  if(j<0)j=Math.min(k,one.length-1);out.push(j>=0&&j<t1.length?t1[j]:(out.length?out[out.length-1]:null));k=j+1});
 const o=two[b.name]||{};for(const i in o)if(+i<out.length&&out[+i]!=null)out[+i]=o[i];return out}
const sl=b=>b.slides[ver]||[];
function moved(b,i){return !!(ver==="2 Line"&&two[b.name]&&two[b.name][i]!=null)}
function loadTaps(){taps={};two={};const bt=(S.text.timing||{}).blocks||{};
 coreList().forEach(b=>{const t=bt[b.name];if(!t)return;const o=occurrences(b);const i=Math.max(0,o.findIndex(s=>String(s.index)===String(t.section)));
  occ[b.name]=i;const sec=o[i];(t.offsets||[]).forEach((x,k)=>{if(x!=null)taps[b.name+":"+k]=sec.start+x});
  for(const k in t.two||{})(two[b.name]=two[b.name]||{})[k]=sec.start+t.two[k]})}
function storeTaps(){histSoon();const blocks={};const E=tapEntries();
 coreList().forEach(b=>{const mine=E.filter(e=>e.b===b);if(mine.length&&mine.some(e=>taps[e.key]!=null)){const sec=occOf(b);
  blocks[b.name]={offsets:mine.map(e=>taps[e.key]!=null?taps[e.key]-sec.start:null),section:String(sec.index)};
  const o=two[b.name]||{},n2=(b.slides["2 Line"]||[]).length;const t2={};for(const k in o)if(+k<n2)t2[k]=o[k]-sec.start;if(Object.keys(t2).length)blocks[b.name].two=t2}});
 S.text.timing={blocks,slides:{},blank:{},extend:(S.text.timing&&S.text.timing.extend)||{},reference_offset:refOff(),read_ahead:readAhead()}}
function readAhead(){return (S.text.timing&&S.text.timing.read_ahead)||0}
function refOff(){const r=(S.settings&&S.settings.reference)||{};return r.offset!=null&&r.file?r.offset:((S.text&&S.text.timing&&S.text.timing.reference_offset)||0)}
const fmt=b=>{if(b==null)return"—";const n=S.numerator||4,bar=Math.floor(b/n)+1,beat=b-(bar-1)*n;return bar+"."+(Math.floor(beat)+1)+(beat%1?"½":"")};
function beatsNow(){if(!playing)return posBeats;const t=playing.offset+(AC.currentTime-playing.at)-(AC.outputLatency||0);return Math.max(0,t*S.bpm/60)}
// Stems are summed into one buffer as they load (32 stems would not fit in memory
// one by one); the reference recording stays separate so it can be offset.
async function decode(f){const r=await fetch("/audio?file="+encodeURIComponent(f));return AC.decodeAudioData(await r.arrayBuffer())}
// one load at a time: pressing Play again while the stems load must not start a second copy
let loadP=null,starting=false,playGen=0;
function loadAudio(){if(!loadP)loadP=loadAudioNow().finally(()=>{loadP=null});return loadP}
async function loadAudioNow(){if(!AC)AC=new (window.AudioContext||window.webkitAudioContext)();
 if(!out){const comp=AC.createDynamicsCompressor();comp.threshold.value=-6;comp.ratio.value=8;out=AC.createGain();out.connect(comp);comp.connect(AC.destination)}
 if(AC.state==="suspended")AC.resume();
 const st=document.getElementById("tapstatus")||{};const stems=chosen.filter(f=>!f.startsWith("ref:")).sort();const key=stems.join("|");
 if(key!==mixKey){mix=null;mixKey="";let n=0;
  for(const f of stems){n++;st.textContent=`Loading stems ${n} of ${stems.length}…`;const buf=await decode(f);
   if(!mix)mix=AC.createBuffer(2,buf.length,buf.sampleRate);
   for(let c=0;c<2;c++){const src=buf.getChannelData(Math.min(c,buf.numberOfChannels-1)),dst=mix.getChannelData(c);const L=Math.min(src.length,dst.length);for(let i=0;i<L;i++)dst[i]+=src[i]}}
  mixKey=key}
 for(const f of chosen.filter(f=>f.startsWith("ref:")))if(!refBuf[f]){st.textContent="Loading the reference…";refBuf[f]=await getBuf(f)}
 out.gain.value=stems.length>1?Math.min(1,1.6/Math.sqrt(stems.length)):1;st.textContent=""}
// play from fromBeats; with clickTo, count in (a click a beat) through the last bar before it
async function play(fromBeats,clickTo){stop();const my=++playGen;starting=true;refreshTaps();
 try{await loadAudio()}finally{if(my===playGen)starting=false}
 if(my!==playGen)return;                         // stopped (or started again) while the stems loaded
 const off=Math.max(0,fromBeats*60/S.bpm);const at=AC.currentTime+0.08;
 if(clickTo!=null)countIn(at,fromBeats,clickTo);
 const bufs=[];if(mix&&mixKey)bufs.push([mix,off]);
 chosen.filter(f=>f.startsWith("ref:")).forEach(f=>bufs.push([refBuf[f],off+refOff()]));
 const srcs=bufs.map(([b,o])=>{const s=AC.createBufferSource();s.buffer=b;s.connect(out);if(o>=0)s.start(at,o);else s.start(at-o,0);return s});
 playing={srcs,at,offset:off};
 // when the audio runs out by itself (end of the song), stop for real so Play doesn't stay green
 if(srcs[0])srcs[0].onended=()=>{if(playing&&playing.srcs===srcs){if(rec&&!rec.ending)endSection(false);else{stop();if(posBeats>=S.length-0.5){posBeats=0;tick()}}}};
 tick();refreshTaps()}
let clicks=[];
function stop(){playGen++;if(starting){starting=false;refreshTaps()}clicks.forEach(o=>{try{o.stop()}catch(e){}});clicks=[];if(playing){posBeats=beatsNow();playing.srcs.forEach(s=>{try{s.stop()}catch(e){}});playing=null;refreshTaps();moveSlideHeads(posBeats)}}
function tick(){const el=document.getElementById("pos");const b=beatsNow();if(el)el.textContent=fmt(Math.floor(b*2)/2);
 const h=document.getElementById("songhead");if(h)h.style.left=(100*Math.min(1,b/(S.length||1)))+"%";moveSlideHeads(b);
 if(rec&&playing&&!rec.ending){if(b>=recEnd(rec.b)+0.5)endSection(false)}      // may run on into a back-to-back repeat
 if(playing)requestAnimationFrame(tick)}
let rec=null, lastTap=-1;     // rec: the section being recorded
function tapNow(){const E=tapEntries();if(ptr>=E.length||!playing)return;if(rec&&E[ptr].b!==rec.b)return;
 const q=Math.round(beatsNow()/Q)*Q;taps[E[ptr].key]=q;lastTap=ptr;ptr++;mark();storeTaps();refreshTaps();nowKey="";
 if(rec&&(ptr>=E.length||E[ptr].b!==rec.b)){const f=followOn(rec.b);if(f)continueInto(f);else endSection(true)}}
// The lyric section the song plays next, if it still needs taps (past at most 8 bars
// without lyrics): recording carries straight on into it instead of stopping and jumping.
// Back-to-back song sections with the same lyrics (e.g. two Choruses the Guide calls
// separately): when a lyric section's taps run past the end of the section they were
// tapped in, they carry on into the next one, and the pair counts as one stretch.
const near=(a,b)=>Math.abs(a-b)<1e-6;
function runOf(s,b){let a=S.sections.indexOf(s),z=a;
 while(a>0&&S.text.mapping[S.sections[a-1].index]===b.name&&near(S.sections[a-1].end,S.sections[a].start))a--;
 while(z<S.sections.length-1&&S.text.mapping[S.sections[z+1].index]===b.name&&near(S.sections[z].end,S.sections[z+1].start))z++;
 return [S.sections[a].start,S.sections[z].end]}
// extra bars a lyric section runs on past the end of its song section (set with Length)
function extendOf(b){return ((S.text.timing||{}).extend||{})[b.name]||0}
// the stretch after the time through that s is in: only over parts with no lyrics of their
// own (it stops where the next lyrics start, so elsewhere it may be shorter or none)
function extAt(s,b){const ex=extendOf(b);if(ex<=0)return ex;const z=runOf(s,b)[1],core=coreList();let room=0;
 for(const x of S.sections){if(x.start<z-1e-6)continue;const m=block(S.text.mapping[x.index]);if(m&&core.includes(m))break;room=x.end-z}
 return Math.min(ex,room)}
function recEnd(b){return runOf(occOf(b),b)[1]+extendOf(b)}
function spills(b){const end=runOf(occOf(b),b)[0]===occOf(b).start&&runOf(occOf(b),b)[1]>occOf(b).end+1e-6?occOf(b).end:Infinity;return blockTimes(b,"1 Line").some(t=>t!=null&&t>=end-1e-6)}
// where song section s's copy of b's taps is measured from
function anchor(s,b){return spills(b)?runOf(s,b)[0]+(occOf(b).start-runOf(occOf(b),b)[0]):s.start}
function followOn(b){const n=S.numerator||4,core=coreList();let gap=0;
 const from=spills(b)?S.sections.findIndex(x=>near(x.end,recEnd(b))):S.sections.indexOf(occOf(b));
 for(let k=from+1;k<S.sections.length;k++){const s=S.sections[k],nb=block(S.text.mapping[s.index]);
  if(nb&&core.includes(nb)&&nb!==b)return !sectionDone(nb)?{b:nb,s}:null;
  gap+=s.end-s.start;if(gap>8*n)return null}
 return null}
function continueInto(f){const o=occurrences(f.b);occ[f.b.name]=Math.max(0,o.indexOf(f.s));        // tap along with this time through
 tapEntries().filter(e=>e.b===f.b).forEach(e=>delete taps[e.key]);delete two[f.b.name];
 rec={b:f.b,ending:false};ptr=firstOf(f.b);lastTap=-1;storeTaps();
 const y=document.getElementById("main").scrollTop;draw();document.getElementById("main").scrollTop=y;
 const st=document.getElementById("tapstatus");if(st)st.textContent="Recording "+f.b.name}
function untap(){const E=tapEntries();if(ptr<=0)return;if(rec&&E[ptr-1].b!==rec.b)return;ptr--;delete taps[E[ptr].key];lastTap=ptr-1;mark();storeTaps();refreshTaps()}
// Recording: one section at a time, a one-bar count-in, a short pause, then the next section that still needs taps.
function firstOf(b){return tapEntries().findIndex(e=>e.b===b)}
function sectionDone(b){const mine=tapEntries().filter(e=>e.b===b);return mine.length>0&&mine.every(e=>taps[e.key]!=null)}
// Record from the playhead: the lyric section under it (or the next one), 2 bars of pre-roll
// with a count-in; taps before the playhead are kept and the rest are recorded again.
async function recordFrom(beats){histPush();const n=S.numerator||4,st=()=>document.getElementById("tapstatus")||{};
 let at=playingAt(beats),b=at&&at.b,s=at&&at.s,start=beats;
 if(!b){const nx=S.sections.find(x=>x.start>=beats-1e-6&&coreList().includes(block(S.text.mapping[x.index])));
  if(!nx){st().textContent="No lyrics after the playhead. Move it back by clicking the song bar.";return}
  b=block(S.text.mapping[nx.index]);s=nx;start=nx.start;at=null}
 stop();if(ver!=="1 Line"){ver="1 Line";draw()}
 if(document.activeElement&&document.activeElement.blur)document.activeElement.blur();
 const o=occurrences(b),i=o.indexOf(s);
 if(i>=0&&o[i]!==occOf(b)){const old=occOf(b);occ[b.name]=i;const d=s.start-old.start;      // tap along with this time through
  tapEntries().filter(e=>e.b===b).forEach(e=>{if(taps[e.key]!=null)taps[e.key]+=d});for(const k in two[b.name]||{})two[b.name][k]+=d;draw()}
 const from=at?beats-anchor(s,b)+occOf(b).start:occOf(b).start;        // the playhead, in the stretch these taps are on
 tapEntries().filter(e=>e.b===b).forEach(e=>{if(taps[e.key]!=null&&taps[e.key]>=from-1e-6)delete taps[e.key]});delete two[b.name];storeTaps();
 rec={b,ending:false};ptr=tapEntries().findIndex(e=>e.b===b&&taps[e.key]==null);if(ptr<0){rec=null;st().textContent=b.name+" has no slides after the playhead.";refreshTaps();return}
 lastTap=-1;sel=null;refreshTaps();await play(Math.max(0,start-PRE*n),start);if(rec&&rec.b===b)st().textContent="Recording "+b.name+" from bar "+fmt(start).split(".")[0]}
async function recordSection(b){histPush();if(ver!=="1 Line"){ver="1 Line";draw()}      // taps go on the 1-line slides
 if(document.activeElement&&document.activeElement.blur)document.activeElement.blur();
 const E=tapEntries();E.filter(e=>e.b===b).forEach(e=>delete taps[e.key]);storeTaps();
 delete two[b.name];rec={b,ending:false};ptr=firstOf(b);lastTap=-1;sel=null;const sec=occOf(b);
 refreshTaps();await play(Math.max(0,sec.start-PRE*(S.numerator||4)),sec.start);
 const st=document.getElementById("tapstatus");if(st&&rec&&rec.b===b)st.textContent="Recording "+b.name}
function endSection(complete){if(!rec||rec.ending)return;rec.ending=true;const done=rec.b;
 setTimeout(()=>{stop();const st=document.getElementById("tapstatus")||{};
  if(!complete&&!sectionDone(done)){rec=null;histPush();st.textContent=done.name+" ended before every slide was tapped. Record it again.";refreshTaps();return}
  const order=coreList(),i=order.indexOf(done);const next=[...order.slice(i+1),...order.slice(0,i)].find(b=>!sectionDone(b));
  if(!next){rec=null;histPush();st.textContent="Every section is tapped. Save to keep it.";refreshTaps();return}
  st.textContent="Next: "+next.name+"…";refreshTaps();setTimeout(()=>{if(tab==="lyrics"&&rec)recordSection(next)},2500)},complete?700:0)}
function stopRecording(){const was=!!rec;rec=null;if(was)histPush();stop();const st=document.getElementById("tapstatus");if(st)st.textContent="";refreshTaps()}
function autofill(b){const n=S.numerator||4,sec=occOf(b),mine=tapEntries().filter(e=>e.b===b);if(!mine.length)return;delete two[b.name];
 const bars=Math.max(1,Math.floor(Math.round((sec.end-sec.start)/n)/mine.length));
 mine.forEach((e,k)=>taps[e.key]=sec.start+k*bars*n);mark();storeTaps();refreshTaps()}
function autofillAll(){coreList().filter(b=>!sectionDone(b)).forEach(autofill)}
// selected slides (blue): a list of {b, v, i}. Click picks one; ⌘/Ctrl-click adds or
// removes one; shift-click picks the run from the last one clicked in the same section.
let selFrom=null;
function select(b,i,ev){const t=blockTimes(b,ver)[i];if(t==null)return;const one={b:b.name,v:ver,i};
 const list=(sel||[]).filter(x=>x.v===ver),has=list.some(x=>x.b===b.name&&x.i===i);
 if(ev&&(ev.metaKey||ev.ctrlKey))sel=has?list.filter(x=>!(x.b===b.name&&x.i===i)):[...list,one];
 else if(ev&&ev.shiftKey&&selFrom&&selFrom.b===b.name&&selFrom.v===ver){const times=blockTimes(b,ver),lo=Math.min(selFrom.i,i),hi=Math.max(selFrom.i,i);
  const run=[];for(let k=lo;k<=hi;k++)if(times[k]!=null)run.push({b:b.name,v:ver,i:k});
  sel=[...list.filter(x=>!(x.b===b.name&&x.i>=lo&&x.i<=hi)),...run]}
 else sel=has&&list.length===1?[]:[one];
 if(!(ev&&ev.shiftKey))selFrom=one;if(!sel.length)sel=null;
 if(document.activeElement&&document.activeElement.blur)document.activeElement.blur();refreshTaps()}
function isSel(b,i){return !!sel&&sel.some(x=>x.b===b.name&&x.v===ver&&x.i===i)}
const NUDGE=1;      // ← / → move slides one beat (a quarter note), whatever the snap
function nudge(dir){if(!sel)return;let moved=false;
 // work out every new time first, so moving one 2-line slide can't shift another's
 const plan=sel.filter(x=>x.v===ver).map(x=>{const b=block(x.b);if(!b)return null;const t=blockTimes(b,ver)[x.i];return t==null?null:{x,b,t:Math.max(0,t+dir*NUDGE)}}).filter(Boolean);
 plan.forEach(({x,b,t})=>{if(x.v==="1 Line"){const k=keyFor(b,x.i);if(k&&taps[k]!=null){taps[k]=t;moved=true}}
  else{(two[b.name]=two[b.name]||{})[x.i]=t;moved=true}});
 if(moved){mark();storeTaps();refreshTaps()}}
function unmove(){if(!sel)return false;let done=false;
 sel.filter(x=>x.v==="2 Line").forEach(x=>{const o=two[x.b];if(o&&o[x.i]!=null){delete o[x.i];if(!Object.keys(o).length)delete two[x.b];done=true}});
 if(done){mark();storeTaps();refreshTaps()}return done}
function countIn(at,from,to){const n=S.numerator||4,spb=60/S.bpm;
 for(let bt=Math.ceil(Math.max(from,to-n)-1e-6);bt<to-1e-6;bt++){const o=AC.createOscillator(),g=AC.createGain(),t=at+(bt-from)*spb;
  o.frequency.value=((bt%n)+n)%n===0?1600:1100;clicks.push(o);
  g.gain.setValueAtTime(0,t);g.gain.linearRampToValueAtTime(0.6,t+0.002);g.gain.exponentialRampToValueAtTime(0.001,t+0.06);
  o.connect(g);g.connect(AC.destination);o.start(t);o.stop(t+0.08)}}
function seekTap(beats){const n=S.numerator||4;posBeats=Math.max(0,Math.round(beats/n)*n);
 if(playing&&!rec)play(posBeats);else tick()}
// the whole song: every section, lyric sections in their group colour, a mark for each slide change
// a stretched part: the section's colour in diagonal stripes with dark lines
const stripes=c=>`background:repeating-linear-gradient(135deg,${c} 0 6px,rgba(0,0,0,.55) 6px 10px)`;
function songBar(){const L=S.length||1;const bar=$("div",{class:"songbar",title:"Click to move the playhead here"});
 S.sections.forEach(s=>{const b=block(S.text.mapping[s.index]);const core=b&&(b.slides["1 Line"]||[]).some(t=>t.trim());
  bar.append($("div",{class:"sb"+(core?" core":""),style:`left:${100*s.start/L}%;width:${100*(s.end-s.start)/L}%;`+(core?`background:${secColor(b.name)}`:""),
   title:`${s.name} · bar ${Math.round(s.bar*100)/100}`+(b?` · ${b.name}`:" · no lyrics")},s.name))});
 coreList().forEach(b=>S.sections.filter(s=>S.text.mapping[s.index]===b.name).forEach(s=>{const z=runOf(s,b)[1];if(!near(z,s.end))return;   // once, after the run
  const ex=extAt(s,b);if(ex>0)bar.append($("div",{class:"sbext",style:`left:${100*z/L}%;width:${100*ex/L}%;${stripes(secColor(b.name))}`,title:`${b.name} runs on ${ex/(S.numerator||4)} bar(s)`}))}));
 bar.append($("div",{id:"songmarks"}),$("div",{class:"playhead",id:"songhead"}));
 bar.onclick=e=>{const r=bar.getBoundingClientRect();seekTap(Math.max(0,Math.min(1,(e.clientX-r.left)/r.width))*L)};return bar}
function drawSongMarks(){const box=document.getElementById("songmarks");if(!box)return;box.innerHTML="";const L=S.length||1;
 S.sections.forEach(s=>{const b=block(S.text.mapping[s.index]);if(!b||!coreList().includes(b))return;const base=occOf(b).start;
  blockTimes(b,ver).forEach(t=>{if(t==null)return;const at=anchor(s,b)+(t-base);if(at<s.start-0.01||at>s.end+(near(runOf(s,b)[1],s.end)?extAt(s,b):0)+0.01)return;
   box.append($("div",{class:"mk",style:`left:${100*at/L}%`}))})})}
// under each lyric section: the time through the song it's tapped against (from a bar
// before, for pickups), with bar lines, a mark per slide change and the reference
function baseEnd(b){const sec=occOf(b);return spills(b)?runOf(sec,b)[1]:sec.end}
function secEnd(b){return baseEnd(b)+extendOf(b)}
let dragging=null;
function barSpan(b){const sec=occOf(b),n=S.numerator||4,end=secEnd(b);let room=end+2*n;
 for(const x of S.sections){if(x.end<=end+1e-6||x.start<baseEnd(b)-1e-6)continue;const m=S.text.mapping[x.index];if(m&&m!==b.name)break;room=Math.max(room,Math.min(x.end,end+16*n))}
 return [Math.max(0,sec.start-n),Math.max(end,Math.min(S.length,room)),sec,end]}
function slideBar(b){const [a,z,sec,end]=barSpan(b),n=S.numerator||4,W=z-a,pc=x=>100*(x-a)/W;
 const box=$("div",{class:"slidebar","data-b":b.name,"data-z":z,title:"Click to move the playhead here"});
 if(sec.start>a)box.append($("div",{class:"lead",style:`width:${pc(sec.start)}%`}));
 const rc=refChoice();if(rc.file){const cv=$("canvas",{width:1200,height:46,class:"wave"});box.append(cv);
  getBuf("ref:"+rc.file).then(buf=>drawLane(cv,buf,rc.offset||0,a*60/S.bpm,z*60/S.bpm,"rgba(224,168,79,.55)",false)).catch(()=>{})}
 for(let t=Math.ceil(a/n)*n;t<z-0.01;t+=n)box.append($("div",{class:"bl"+(t===sec.start?" down":""),style:`left:${pc(t)}%`},$("span",{text:String(Math.round(t/n)+1)})));
 S.sections.forEach(x=>{if(x.start>=a-1e-6&&x.start<z-1e-6)box.append($("div",{class:"sname",style:`left:${pc(x.start)}%`},x.name))});
 if(end>baseEnd(b)+1e-6)box.append($("div",{class:"ext",style:`left:${pc(baseEnd(b))}%;width:${pc(end)-pc(baseEnd(b))}%;${stripes(secColor(b.name))};opacity:.45`}));
 box.append($("div",{class:"after",style:`left:${pc(end)}%`}),$("div",{class:"marks"}),$("div",{class:"playhead",style:"display:none"}));
 // drag the end to make the section longer or shorter (whole bars); slides past it are left out
 const lbl=$("span",{class:"endlbl"}),hd=$("div",{class:"endh",style:`left:${pc(end)}%`,title:"Drag to change where these lyrics end"},lbl);box.append(hd);
 const base=baseEnd(b),show=e=>{lbl.textContent=`${Math.round((e-sec.start)/n*100)/100} bars`};show(end);
 hd.onmousedown=ev=>{ev.preventDefault();ev.stopPropagation();const r=box.getBoundingClientRect();dragging=b.name;
  const move=m=>{let e=a+W*(m.clientX-r.left)/r.width;e=Math.max(sec.start+n,Math.min(S.length,Math.round(e/n)*n));
   S.text.timing=S.text.timing||{};const ex=S.text.timing.extend=S.text.timing.extend||{};if(e-base)ex[b.name]=e-base;else delete ex[b.name];
   hd.style.left=Math.min(100,pc(e))+"%";box.querySelector(".after").style.left=Math.min(100,pc(e))+"%";show(e);refreshTaps()};
  const up=()=>{document.removeEventListener("mousemove",move);document.removeEventListener("mouseup",up);dragging=null;box.dataset.dragged="1";storeTaps();mark();draw()};
  document.addEventListener("mousemove",move);document.addEventListener("mouseup",up)};
 box.onclick=e=>{if(e.target.closest(".smk,.endh"))return;const r=box.getBoundingClientRect();seekTap(a+W*Math.max(0,Math.min(1,(e.clientX-r.left)/r.width)))};
 return box}
function drawSlideMarks(){const E=tapEntries();document.querySelectorAll(".slidebar[data-b]").forEach(box=>{const b=block(box.dataset.b);if(!b)return;
 if(dragging!==b.name&&+box.dataset.z!==barSpan(b)[1]){const nb=slideBar(b);box.replaceWith(nb);box=nb}      // its span changed
 const [a,z]=barSpan(b),W=z-a,marks=box.querySelector(".marks");marks.innerHTML="";
 blockTimes(b,ver).forEach((t,i)=>{if(t==null)return;const k=ver==="1 Line"?keyFor(b,i):null,n=k?E.findIndex(e=>e.key===k):-1;
  const m=$("div",{class:"smk"+(t>=secEnd(b)-1e-6?" out":"")+(isSel(b,i)?" sel":"")+(n>=0&&n===lastTap&&rec?" cur":"")+(moved(b,i)?" moved":""),style:`left:${100*(Math.min(z,Math.max(a,t))-a)/W}%;border-color:${secColor(b.name)}`,
   title:`Slide ${i+1} · ${fmt(t)}`+(moved(b,i)?" · moved by hand (Backspace puts it back)":"")+" · click, then ← / → to move it"},$("span",{text:String(i+1)}));
  m.onclick=e=>{e.stopPropagation();select(b,i,e)};
  marks.append(m)})})}
// where the song is: the section playing, its lyric section, and the same moment in the
// time through that section is tapped against (repeats reuse that timing)
function playingAt(beats){let s=S.sections.find(x=>beats>=x.start&&beats<x.end);if(!s)return null;
 let b=block(S.text.mapping[s.index]);
 if(!b||!coreList().includes(b)){const i=S.sections.indexOf(s);                       // in the bars a section before runs on into?
  for(let k=i-1;k>=0;k--){const p=S.sections[k],pb=block(S.text.mapping[p.index]);if(pb&&coreList().includes(pb)){if(beats<runOf(p,pb)[1]+extAt(p,pb)){s=p;b=pb}break}}}
 if(!b||!coreList().includes(b))return {s,b:null,local:null};
 return {s,b,local:beats-anchor(s,b)+occOf(b).start}}
let nowKey="";
function moveSlideHeads(beats){const at=playingAt(beats);
 document.querySelectorAll(".slidebar[data-b]").forEach(box=>{const b=block(box.dataset.b);if(!b)return;const [a,z]=barSpan(b);
  let t=null;const n=S.numerator||4,base=occOf(b).start;
  for(const o of occurrences(b))if(beats>=o.start-n&&beats<Math.max(o.end,runOf(o,b)[1]+extAt(o,b))){t=beats-anchor(o,b)+base;if(beats>=o.start)break}
  const h=box.querySelector(".playhead"),on=t!=null&&t>=a&&t<=z&&(playing||beats>0);h.style.display=on?"":"none";if(on)h.style.left=(100*(t-a)/(z-a))+"%"});
 // the slide showing now (by time, not while recording: then the taps are highlighted)
 let key="";if(at&&at.b&&playing){const times=blockTimes(at.b,ver);let i=-1;times.forEach((t,k)=>{if(t!=null&&t<=at.local+1e-6)i=k});key=at.b.name+"|"+i+"|"+at.s.index}
 if(key===nowKey)return;const prevSec=nowKey.split("|")[2];nowKey=key;
 document.querySelectorAll(".now").forEach(e=>e.classList.remove("now"));
 document.querySelectorAll(".section.playing").forEach(e=>e.classList.remove("playing"));
 if(!key)return;const [bn,i]=key.split("|"),q=`[data-b="${CSS.escape(bn)}"][data-i="${i}"]`;
 document.querySelectorAll(`.tile${q},.rows .r${q}`).forEach(e=>e.classList.add("now"));
 const box=document.querySelector(`.slidebar[data-b="${CSS.escape(bn)}"]`),sec=box&&box.closest(".section");
 if(sec){sec.classList.add("playing");const lbl=sec.querySelector(".nowat");if(lbl)lbl.textContent=`▶ bar ${Math.round(at.s.bar*100)/100}`;
  const typing=/^(TEXTAREA|INPUT)$/.test((document.activeElement||{}).tagName||"");
  if(prevSec!==String(at.s.index)&&!typing)sec.scrollIntoView({block:"start",behavior:"smooth"})}}
// keep everything that shows taps or playback in step, without redrawing the editor
function refreshTaps(){if(tab!=="lyrics"||!S||!S.text||!taps)return;const E=tapEntries();const idx={};E.forEach((e,i)=>idx[e.key]=i);
 document.querySelectorAll(".rows .r[data-b]").forEach(r=>{const b=block(r.dataset.b);if(!b)return;const i=+r.dataset.i;
  const t=blockTimes(b,ver)[i];const k=ver==="1 Line"?keyFor(b,i):null;const n=k!=null&&idx[k]!=null?idx[k]:-1;
  const badge=r.querySelector(".t");badge.textContent=t!=null?fmt(t):"—";badge.classList.toggle("set",t!=null);badge.classList.toggle("moved",moved(b,i));
  const core=coreList().includes(b),any=core&&blockTimes(b,ver).some(x=>x!=null),out=core&&(t!=null?t>=secEnd(b)-1e-6:any&&(sl(b)[i]||"").trim()!=="");
  r.classList.toggle("next",n>=0&&n===ptr&&!!rec);r.classList.toggle("sel",isSel(b,i));r.classList.toggle("out",out);
  badge.title=out?(t!=null?"Past the end of this section: not included. Drag the section's end out to include it.":"Not tapped: not included."):badge.title;
  document.querySelectorAll(`.tile[data-b="${CSS.escape(b.name)}"][data-i="${i}"]`).forEach(tl=>{tl.classList.toggle("sel",isSel(b,i));tl.classList.toggle("out",out)})});
 document.querySelectorAll(".tdone[data-b]").forEach(d=>{const b=block(d.dataset.b);d.textContent=b&&sectionDone(b)?"✓ tapped":""});
 document.querySelectorAll(".recbtn[data-b]").forEach(d=>{const b=block(d.dataset.b);d.textContent=b&&sectionDone(b)?"● Record again":"● Record"});
 drawSongMarks();drawSlideMarks();
 const cur=document.querySelector(".rows .r.next")||document.querySelector(".rows .r.now");if(cur&&(playing||rec))cur.scrollIntoView({block:"nearest",behavior:"smooth"});
 const pb=document.getElementById("playbtn");if(pb){pb.textContent=starting&&!rec?"… Loading":playing&&!rec?"❚❚ Pause":"▶ Play";pb.classList.toggle("going",!!playing&&!rec)}
 const ra=document.querySelector(".recall");if(ra){ra.textContent=rec?"■ Stop recording":"● Record sections";ra.classList.toggle("on",!!rec)}}
function noCoreReason(){return S.sections.filter(s=>!/^count/i.test(s.name)).length<2?
 "This song has no section markers and no labelled Guide clips, so its lyrics can't be matched to parts of the song yet.":
 "None of these lyric sections is matched to a section of the song. Their names have to match the song's (VERSE 1 ↔ Verse 1, PRE CHORUS ↔ Pre-Chorus)."}
// ---- which slides belong to which section ------------------------------------------
const barOf=s=>Math.round(s.bar*100)/100;
// change which song sections lyric sections play at, keeping each one's taps on the
// time through it was tapped against (or moving them to its first one if that's gone)
function relink(fn){const keep={};coreList().forEach(b=>keep[b.name]=occOf(b));fn();
 coreList().forEach(b=>{const was=keep[b.name];if(!was)return;const o=occurrences(b);let i=o.indexOf(was);
  if(i<0){i=0;const d=o[0].start-was.start;tapEntries().filter(e=>e.b===b).forEach(e=>{if(taps[e.key]!=null)taps[e.key]+=d});for(const k in two[b.name]||{})two[b.name][k]+=d}
  occ[b.name]=i});storeTaps();mark();draw()}
function linkRow(b){const linked=S.sections.filter(s=>S.text.mapping[s.index]===b.name);
 const n=S.numerator||4,occ0=linked.length&&coreList().includes(b)?occOf(b):null;
 const len=occ0?$("span",{class:"lenbox",title:"How long these lyrics run. Drag the end of the bar under the slides to change it."},
  $("span",{class:"lbl",text:"Length"}),$("b",{text:`${Math.round((secEnd(b)-occ0.start)/n*100)/100} bars`}),
  extendOf(b)?$("span",{class:"lbl",text:`(${extendOf(b)>0?"+":"−"}${Math.abs(extendOf(b))/n} ${extendOf(b)>0?"past":"before the end of"} ${occ0.name})`}):"",
  extendOf(b)?$("button",{class:"mini",title:"Back to the song section's own length",onclick:()=>{delete S.text.timing.extend[b.name];storeTaps();mark();draw()}},"✕"):""):"";
 return $("div",{class:"links"},len,$("span",{class:"lbl",text:"Plays at"}),songMap(b),
  $("span",{class:"lbl",text:linked.length?`${linked.length}×`:"nowhere yet"}))}
// the whole song in a strip: click a part to play these lyrics there (or not); shift-click
// links every part from the last one linked before it
function songMap(b){const L=S.length||1,map=$("div",{class:"smap"});
 const occ0=coreList().includes(b)?occOf(b):null;
 S.sections.forEach((s,i)=>{const cur=S.text.mapping[s.index],mine=cur===b.name;
  const seg=$("div",{class:"sm"+(mine?" on":"")+(cur&&!mine?" other":""),style:`left:${100*s.start/L}%;width:${100*(s.end-s.start)/L}%;`+(mine?`background:${secColor(b.name)}`:""),
   title:`${s.name} · bar ${barOf(s)} · `+(mine?"repeats these lyrics: click to take them off":cur?`plays ${cur}: click to repeat these here instead`:"no lyrics: click to repeat these lyrics here")+" · shift-click: every part from the last linked one · to carry the slides on into the next parts, drag the white handle"},
   $("span",{text:s.name}));
  seg.onclick=ev=>relink(()=>{if(ev.shiftKey&&!mine){let k=i-1;while(k>=0&&S.text.mapping[S.sections[k].index]!==b.name)k--;
    for(let j=Math.max(0,k+1);j<=i;j++)S.text.mapping[S.sections[j].index]=b.name}else S.text.mapping[s.index]=mine?null:b.name});
  map.append(seg)});
 if(occ0){
  map.append($("div",{class:"smtap",style:`left:${100*occ0.start/L}%;width:${100*(secEnd(b)-occ0.start)/L}%`,title:"Tapped here"}));
  // drag the end of the stretch across the parts after it: the slides carry on into them
  const n=S.numerator||4,base=baseEnd(b),ends=[...new Set(S.sections.map(x=>x.end))].filter(e=>e>=occ0.start+n);
  const ov=$("div",{class:"smext",style:`left:${100*base/L}%;width:${100*Math.max(0,extendOf(b))/L}%;${stripes(secColor(b.name))}`});
  const h=$("div",{class:"smh",style:`left:${100*secEnd(b)/L}%`,title:"Drag to stretch these lyrics across the parts after them (the slides carry on into them)"});
  h.onmousedown=ev=>{ev.preventDefault();ev.stopPropagation();const r=map.getBoundingClientRect();dragging=b.name;
   const move=m=>{const x=L*(m.clientX-r.left)/r.width;const e=ends.reduce((p,c)=>Math.abs(c-x)<Math.abs(p-x)?c:p,ends[0]);
    S.text.timing=S.text.timing||{};const ex=S.text.timing.extend=S.text.timing.extend||{};if(e-base)ex[b.name]=e-base;else delete ex[b.name];
    h.style.left=100*e/L+"%";ov.style.width=100*Math.max(0,e-base)/L+"%";map.querySelector(".smtap").style.width=100*(e-occ0.start)/L+"%";refreshTaps()};
   const up=()=>{document.removeEventListener("mousemove",move);document.removeEventListener("mouseup",up);dragging=null;storeTaps();mark();draw()};
   document.addEventListener("mousemove",move);document.addEventListener("mouseup",up)};
  map.append(ov,h)}
 return map}
// the 2-line slides that go with 1-line slides [a, z): the ones whose first line is among them
function twoFor(b,a,z){const one=(b.slides["1 Line"]||[]).map(norm),first=t=>norm(t.split("\n")[0]);
 const inside=new Set(one.slice(a,z));const out=(b.slides["2 Line"]||[]).filter(t=>inside.has(first(t)));
 if(out.length)return out;const sl=(b.slides["1 Line"]||[]).slice(a,z),p=[];for(let i=0;i<sl.length;i+=2)p.push(sl.slice(i,i+2).join("\n"));return p}
function resetBlock(b){if(!confirm(`Reset ${b.name}? Its taps, 2 Line moves and length change are cleared; its slides stay.`))return;
 Object.keys(taps).forEach(k=>{if(k.startsWith(b.name+":"))delete taps[k]});delete two[b.name];
 if(S.text.timing&&S.text.timing.extend)delete S.text.timing.extend[b.name];if(rec&&rec.b===b)stopRecording();storeTaps();mark();draw()}
function moreMenu(b){const wrap=$("div",{class:"menu"});
 wrap.append($("button",{class:"sbtn",title:"More",onclick:e=>{e.stopPropagation();wrap.classList.toggle("open")}},"⋯"),
  $("div",{class:"items"},$("button",{onclick:()=>{wrap.classList.remove("open");if(!confirm("Delete "+b.name+"? Its slides go too."))return;
   S.text.blocks=S.text.blocks.filter(x=>x!==b);for(const k in S.text.mapping)if(S.text.mapping[k]===b.name)S.text.mapping[k]=null;
   Object.keys(taps).forEach(k=>{if(k.startsWith(b.name+":"))delete taps[k]});delete two[b.name];storeTaps();mark();draw()}},"Delete these lyrics")));
 return wrap}
function sendTo(b,i,t){if(!t)return;if(ver!=="1 Line"){alert("Send slides on 1 Line.");return}
 const one=b.slides["1 Line"]||[],moving=one.slice(i);if(!moving.length)return;
 const ta=(occurrences(t)[0]||{}).start,ba=(occurrences(b)[0]||{}).start;const ahead=ta==null||ba==null||ta>ba;   // later in the song: they go first
 if(!confirm(`Move ${moving.filter(x=>x.trim()).length} slide(s) to the ${ahead?"start":"end"} of ${t.name}?`))return;
 const keep=one.slice(0,i).filter(x=>x.trim()).length,m=moving.filter(x=>x.trim()).length;
 Object.keys(taps).forEach(k=>{if(k.startsWith(b.name+":")&&+k.slice(b.name.length+1)>=keep)delete taps[k]});
 if(ahead){const tk=Object.keys(taps).filter(k=>k.startsWith(t.name+":")).map(k=>[+k.slice(t.name.length+1),taps[k]]);
  tk.forEach(([k])=>delete taps[t.name+":"+k]);tk.forEach(([k,v])=>taps[t.name+":"+(k+m)]=v)}
 const mv2=twoFor(b,i,one.length),rest2=twoFor(b,0,i),t2=t.slides["2 Line"]||[];
 t.slides["1 Line"]=ahead?[...moving,...(t.slides["1 Line"]||[])]:[...(t.slides["1 Line"]||[]),...moving];
 t.slides["2 Line"]=ahead?[...mv2,...t2]:[...t2,...mv2];
 b.slides={"1 Line":one.slice(0,i),"2 Line":rest2};delete two[b.name];delete two[t.name];
 b.lines=b.slides["1 Line"].filter(x=>x.trim());t.lines=t.slides["1 Line"].filter(x=>x.trim());storeTaps();mark();draw()}
function splitAt(b,i){const one=b.slides["1 Line"]||[];if(ver!=="1 Line"){alert("Split on 1 Line: switch to 1 Line and use ✂ on the slide that starts the new section.");return}
 if(i<=0||i>=one.length)return;
 // suggest the next song section after this one that has no lyrics yet (e.g. REFRAIN after the BRIDGE)
 const mine=S.sections.filter(s=>S.text.mapping[s.index]===b.name);const after=mine.length?S.sections.find(s=>s.start>=mine[0].end&&!S.text.mapping[s.index]):null;
 const name=(prompt("Name for the new lyric section, starting at this slide:",after?after.name.toUpperCase():"")||"").trim();if(!name)return;
 if(block(name)){alert("There's already a lyric section called "+name+".");return}
 const keepTaps=one.slice(0,i).filter(t=>t.trim()).length;
 Object.keys(taps).forEach(k=>{if(k.startsWith(b.name+":")&&+k.slice(b.name.length+1)>=keepTaps)delete taps[k]});delete two[b.name];
 const first2=twoFor(b,0,i),rest2=twoFor(b,i,one.length),rest1=one.slice(i);
 b.slides={"1 Line":one.slice(0,i),"2 Line":first2};b.lines=b.slides["1 Line"].filter(t=>t.trim());
 const nb={name,lines:rest1.filter(t=>t.trim()),slides:{"1 Line":rest1,"2 Line":rest2}};
 S.text.blocks.splice(S.text.blocks.indexOf(b)+1,0,nb);
 // link it to the song sections with its name that have no lyrics yet
 const want=norm(name).replace(/ \d+$/,"");
 relink(()=>S.sections.forEach(s=>{if(!S.text.mapping[s.index]&&norm(s.name).replace(/ \d+$/,"")===want)S.text.mapping[s.index]=name}))}
function joinUp(b){if(ver!=="1 Line"){alert("Join on 1 Line: switch to 1 Line and use ⤒ on the first slide.");return}
 const order=[...document.querySelectorAll(".section .gname")].map(e=>e.value);const k=order.indexOf(b.name);const prev=k>0?block(order[k-1]):null;
 if(!prev){alert("There's no lyric section above this one.");return}
 if(!confirm(`Join ${b.name}'s slides onto the end of ${prev.name}? ${b.name} goes away, and the song sections it played at are left without lyrics.`))return;
 Object.keys(taps).forEach(t=>{if(t.startsWith(b.name+":")||t.startsWith(prev.name+":"))delete taps[t]});delete two[b.name];delete two[prev.name];
 prev.slides["1 Line"]=[...(prev.slides["1 Line"]||[]),...(b.slides["1 Line"]||[])];prev.slides["2 Line"]=[...(prev.slides["2 Line"]||[]),...(b.slides["2 Line"]||[])];
 prev.lines=prev.slides["1 Line"].filter(t=>t.trim());
 relink(()=>{S.text.blocks=S.text.blocks.filter(x=>x!==b);for(const m in S.text.mapping)if(S.text.mapping[m]===b.name)S.text.mapping[m]=null})}
function tapBar(){const N=S.numerator||4;if(Q==null)Q=N/2;      // snap: ½ bar by default
 const qsel=$("div",{class:"seg"},...[[N,"Bar"],[N/2,"1/2"],[1,"1/4"],[0.5,"1/8"]].map(([v,l])=>$("button",{class:Q===v?"on":"",onclick:()=>{Q=v;draw()}},l)));
 const ra=$("select",{class:"occ",title:"In the exported ProPresenter cues, slides show this much before the beat you tapped, so people can read ahead. Taps stay on the grid.",
   onchange:e=>{S.text.timing=S.text.timing||{};S.text.timing.read_ahead=parseFloat(e.target.value);mark()}},
   ...[[0,"on the beat"],[1,"1 beat early"],[2,"2 beats early"]].map(([v,l])=>{const o=$("option",{value:v,text:l});if(readAhead()===v)o.selected=true;return o}));
 const stemLabel=()=>{const st=S.stems.filter(s=>!s.reference).map(s=>s.file),rf=S.stems.filter(s=>s.reference).map(s=>s.file);
  const allSt=st.length&&st.every(f=>chosen.includes(f)),anySt=st.some(f=>chosen.includes(f)),hasRf=rf.some(f=>chosen.includes(f));
  return "Play: "+(!chosen.length?"nothing":hasRf&&!anySt?"reference":allSt&&!hasRf?"all stems":allSt&&hasRf?"reference + all stems":`${chosen.length} of ${S.stems.length}`)+" ▾"};
 const sbtn=$("button",{title:"Which stems play here",onclick:e=>{e.stopPropagation();pop.classList.toggle("open")}},stemLabel());
 const boxes=S.stems.map(s=>{const c=$("input",{type:"checkbox"});c.checked=chosen.includes(s.file);
  c.onchange=()=>{chosen=c.checked?[...chosen,s.file]:chosen.filter(f=>f!==s.file);sbtn.textContent=stemLabel();if(playing)play(beatsNow())};return [s.file,c,$("label",{class:s.reference?"ref":""},c,s.name)]});
 const setAll=on=>{chosen=on?S.stems.map(s=>s.file):[];boxes.forEach(([f,c])=>c.checked=on);sbtn.textContent=stemLabel();if(playing)on?play(beatsNow()):stop()};
 const setOnly=list=>{chosen=list.map(s=>s.file);boxes.forEach(([f,c])=>c.checked=chosen.includes(f));sbtn.textContent=stemLabel();if(playing)chosen.length?play(beatsNow()):stop()};
 const pop=$("div",{class:"stempop",onclick:e=>e.stopPropagation()},$("div",{class:"row",style:"margin-bottom:8px"},$("span",{class:"lbl",text:"Play these stems"}),
   S.stems.some(s=>s.reference)?$("button",{class:"mini",onclick:()=>setOnly(S.stems.filter(s=>s.reference))},"Reference"):"",
   $("button",{class:"mini",onclick:()=>setOnly(S.stems.filter(s=>!s.reference))},"All stems"),$("button",{class:"mini",onclick:()=>setAll(false)},"None")),
  $("div",{class:"stems"},...boxes.map(x=>x[2])));
 const stems=$("div",{class:"stemwrap"},sbtn,pop);
 return [$("div",{class:"tapbar"},
  $("button",{class:"recall",title:"Record from the playhead (2 bars of pre-roll with a count-in). Move the playhead by clicking the song bar.",onclick:()=>{if(rec){stopRecording();return}
   if(!coreList().length){const st=document.getElementById("tapstatus");if(st)st.textContent=noCoreReason();return}recordFrom(playing?beatsNow():posBeats)}},rec?"■ Stop recording":"● Record sections"),
  $("button",{id:"playbtn",onclick:()=>{rec=null;playing||starting?stop():play(posBeats)}},"▶ Play"),
  $("button",{title:"Back to the start",onclick:()=>{stop();posBeats=0;refreshTaps();tick()}},"⏮"),$("span",{class:"pos",id:"pos",text:fmt(posBeats)}),
  $("span",{class:"lbl",text:"Pre-roll"}),$("select",{class:"occ",title:"How long recording plays before the slides to tap, with a count-in in the last bar",
   onchange:e=>{PRE=+e.target.value;try{localStorage.setItem("tb.preroll",PRE)}catch(x){}}},...[0.5,1,1.5,2,2.5,3].map(v=>{const o=$("option",{value:v,text:(v===0.5?"½":String(v).replace(".5","½"))+(v>1?" bars":" bar")});if(v===PRE)o.selected=true;return o})),
  $("span",{class:"lbl",text:"Snap"}),qsel,$("span",{class:"lbl",text:"Slides show on export"}),ra,
  $("button",{title:"Space the slides of every section that isn't tapped yet evenly, on downbeats",onclick:autofillAll},"Autofill"),stems,
  $("span",{class:"status",id:"tapstatus"}))]}
// Play uses the reference recording when the song has one, otherwise all the full stems.
function defaultStems(){const r=S.stems.filter(s=>s.reference);return (r.length?r:S.stems).map(s=>s.file)}
function drawLyrics(m){if(!taps){loadTaps();histReset()}nowKey="";const stemKey=S.stems.map(s=>s.file).join("|");if(!chosen||chosenKey!==stemKey){chosen=defaultStems();chosenKey=stemKey}   // the reference if there is one, else every stem
 const E=tapEntries();if(ptr>E.length)ptr=0;
 const counts={};Object.values(S.text.mapping).forEach(v=>{if(v)counts[v]=(counts[v]||0)+1});
 const order=[];S.sections.forEach(s=>{const b=block(S.text.mapping[s.index]);if(b&&!order.includes(b))order.push(b)});
 S.text.blocks.forEach(b=>{if(!order.includes(b))order.push(b)});
 const vbar=$("div",{class:"verbar"},$("div",{class:"seg"},...["1 Line","2 Line"].map(v=>$("button",{class:v===ver?"on":"",onclick:()=>{if(rec)return;ver=v;sel=null;draw()}},v))),
  $("span",{class:"lbl",text:ver==="2 Line"?"2-line slides change with the 1-line slide that starts them unless you move one. Taps are recorded on 1 Line.":
   (S.text.source?"From "+S.text.source+(S.text.edited?" · edited":""):"")}),$("span",{style:"flex:1"}),
  ver==="2 Line"?$("button",{title:"Rebuild every 2-line slide by pairing the 1-line slides",onclick:()=>{if(!confirm("Replace all 2-line slides with pairs of the 1-line slides?"))return;
   S.text.blocks.forEach(b=>{const one=b.slides["1 Line"]||[];b.slides["2 Line"]=[];for(let i=0;i<one.length;i+=2)b.slides["2 Line"].push(one.slice(i,i+2).join("\n"))});two={};storeTaps();mark();draw()}},"Rebuild 2 Line from 1 Line"):"",
  $("button",{onclick:()=>{const n=(prompt("Name for the new section (e.g. TAG)")||"").trim();if(!n||block(n))return;
   S.text.blocks.push({name:n,lines:[],slides:{"1 Line":[""],"2 Line":[""]}});mark();draw();focusTile(n,0,0)}},"+ New section"));
 m.append($("div",{class:"band"},...tapBar(),songBar(),vbar));
 const hint=$("p",{class:"hint"});hint.innerHTML=`<b>Record sections</b> records from the playhead (click the song bar to move it) after the pre-roll, with a count-in, then carries on into the next sections that need taps; press <kbd>Space</kbd> each time the next slide should appear and <kbd>Backspace</kbd> to undo a tap. Otherwise <kbd>Space</kbd> plays / pauses. Each section is recorded once and reused every time the song comes back to it. Click a slide, its time or its marker (<kbd>⌘</kbd>-click or <kbd>Shift</kbd>-click for more), then <kbd>←</kbd> <kbd>→</kbd> moves them a beat (on 2 Line just that slide moves, marked <span style=\"color:#7aa7e0\">•</span>, and <kbd>Backspace</kbd> puts it back). Double-click a slide to edit its text. In the text: <kbd>⌥ Option</kbd> + <kbd>Return</kbd> splits a slide at the cursor, <kbd>Backspace</kbd> at its start joins it to the one above.`;
 m.append(hint);
 if(!coreList().length)m.append($("div",{class:"notice",text:noCoreReason()}));
 order.forEach(b=>m.append(groupBox(b,counts[b.name]||0)));
 refreshTaps();tick()}
document.addEventListener("keydown",e=>{if(tab!=="lyrics"||!S||!S.text||e.metaKey||e.ctrlKey||e.altKey)return;
 const t=e.target.tagName;if(/^(TEXTAREA|INPUT|SELECT)$/.test(t)&&!rec)return;     // typing in the slides
 if(e.code==="Space"){e.preventDefault();if(rec)tapNow();else playing||starting?stop():play(posBeats)}
 else if(e.key==="Backspace"){if(rec){e.preventDefault();untap()}else if(unmove())e.preventDefault()}
 else if(e.key==="Enter"){if(t==="BUTTON")return;e.preventDefault();if(rec)stopRecording();else playing||starting?stop():play(posBeats)}
 else if(e.key==="Escape"){if(sel){sel=null;refreshTaps()}else if(rec)stopRecording()}
 else if(sel&&(e.key==="ArrowLeft"||e.key==="ArrowRight")){e.preventDefault();nudge(e.key==="ArrowLeft"?-1:1)}});

// ---- stems & routing ---------------------------------------------------------
let tab="stems", peaksCache={}, solo=null, soloBuf={}, soloPlay=null, scrubBeats=0, settingsDirty=false;

function markSettings(){settingsDirty=true;const st=document.getElementById("status");if(st)st.textContent="Unsaved changes"}
function auxSelect(s){const sel=$("select",{class:"aux"+(s.aux?"":" off"),onchange:e=>{s.aux=e.target.value||null;s.check=false;s.rule="set by hand";
  S.settings.routes=S.settings.routes||{};S.settings.routes[s.name]=s.aux;markSettings();drawStems()}},
  $("option",{value:"",text:"Not routed"}),...S.auxes.map((a,i)=>{const o=$("option",{value:a,text:(i+1)+" · "+a});if(a===s.aux)o.selected=true;return o}));return sel}
async function loadPeaks(s,canvas){if(!peaksCache[s.file]){peaksCache[s.file]=fetch("/api/peaks?file="+encodeURIComponent(s.file)).then(r=>r.json())}
 const p=await peaksCache[s.file];const c=canvas.getContext("2d"),w=canvas.width,h=canvas.height;c.clearRect(0,0,w,h);
 c.fillStyle=solo===s.file?"#e0a84f":(s.aux?"#6f7c91":"#4a505c");const bw=w/p.length;
 p.forEach((v,i)=>{const bh=Math.max(1,v*h*0.9);c.fillRect(i*bw,(h-bh)/2,Math.max(1,bw-0.5),bh)})}
function stemTime(){if(!soloPlay)return scrubBeats;const t=soloPlay.offset+(AC.currentTime-soloPlay.at);return t*S.bpm/60}
function stopSolo(){if(soloPlay){scrubBeats=stemTime();soloPlay.srcs.forEach(x=>{try{x.stop()}catch(e){}});soloPlay=null}}
async function playStems(files,offsets){stopSolo();if(!AC)AC=new (window.AudioContext||window.webkitAudioContext)();
 const st=document.getElementById("status");const bufs=[];
 if(AC.state==="suspended")AC.resume();
 for(const f of files){if(!soloBuf[f])st.textContent="Loading "+f.replace(/^ref:(Tracks Builder\/Reference\/)?/,"")+"…";bufs.push(await getBuf(f))}
 st.textContent=settingsDirty?"Unsaved changes":"";
 const off=scrubBeats*60/S.bpm,at=AC.currentTime+0.05;
 const srcs=bufs.map((b,i)=>{const x=AC.createBufferSource();x.buffer=b;x.connect(AC.destination);const o=off+(offsets[i]||0);if(o>=0)x.start(at,o);else x.start(at-o,0);return x});
 soloPlay={srcs,at,offset:off};if(tab==="stems")updateSoloButtons();stemTick()}
function stemTick(){const ph=document.querySelectorAll(".playhead"),b=stemTime(),L=S.length||1,sec=b*60/S.bpm;
 ph.forEach(p=>{if(p.dataset.t0!=null){const a=+p.dataset.t0,z=+p.dataset.t1,f=(sec-a)/(z-a);p.style.left=(100*f)+"%";p.style.display=f<0||f>1?"none":""}else p.style.left=(100*b/L)+"%"});
 const t=document.getElementById("stemtime");if(t)t.textContent=fmt(Math.floor(b));
 if(soloPlay)requestAnimationFrame(stemTick)}
function refChoice(){return S.settings.reference||{}}
const IN_SET=/\.(wav|aiff?)$/i;
let lastBuild=null, refZoom="start", bufP={};
function getBuf(f){if(!AC)AC=new (window.AudioContext||window.webkitAudioContext)();
 if(!bufP[f])bufP[f]=fetch("/audio?file="+encodeURIComponent(f)).then(r=>{if(!r.ok)throw new Error("can't load "+f);return r.arrayBuffer()}).then(x=>AC.decodeAudioData(x)).then(b=>soloBuf[f]=b);
 return bufP[f]}
function guideStem(){return S.stems.find(s=>!s.reference&&/guide/i.test(s.name))}
function refLabel(){return (refChoice().name||"Reference").trim()||"Reference"}
// the span (seconds of song time) the reference lanes show
function laneSpan(){const spb=60/S.bpm,n=S.numerator||4,L=S.length*spb;if(refZoom==="whole")return [0,L];
 const first=S.sections[0];const t0=Math.max(0,((first?first.start:0)-n)*spb);return [t0,Math.min(L,t0+12*n*spb)]}
// draw a waveform of buf onto canvas: song time t is file time t+off
function drawLane(cv,buf,off,t0,t1,color,bars){const c=cv.getContext("2d"),w=cv.width,h=cv.height;c.clearRect(0,0,w,h);
 if(bars){const spb=60/S.bpm,n=S.numerator||4;c.fillStyle="#2d3238";for(let b=Math.ceil(t0/(spb*n));b*spb*n<=t1;b++){const x=(b*spb*n-t0)/(t1-t0)*w;c.fillRect(Math.round(x),0,1,h)}}
 if(!buf)return;const d=buf.getChannelData(0),sr=buf.sampleRate,vals=new Float32Array(w);let top=0;
 for(let i=0;i<w;i++){const a=Math.floor((t0+(t1-t0)*i/w+off)*sr),z=Math.floor((t0+(t1-t0)*(i+1)/w+off)*sr);
  let m=0;const st=Math.max(1,Math.floor((z-a)/2000));for(let k=Math.max(0,a);k<Math.min(d.length,z);k+=st){const v=Math.abs(d[k]);if(v>m)m=v}vals[i]=m;if(m>top)top=m}
 c.fillStyle=color;for(let i=0;i<w;i++){const bh=Math.max(vals[i]>0?1:0,vals[i]/(top||1)*h*0.9);c.fillRect(i,(h-bh)/2,1,bh)}}
function drawRefCanvases(){const rc=refChoice();if(!rc.file)return;const g=guideStem(),[t0,t1]=laneSpan();
 document.querySelectorAll("canvas[data-lane]").forEach(cv=>{const k=cv.dataset.lane;
  if(k==="guide"&&g)getBuf(g.file).then(b=>drawLane(cv,b,0,t0,t1,"#6f7c91",true)).catch(()=>{});
  if(k==="ref")getBuf("ref:"+rc.file).then(b=>{drawLane(cv,b,rc.offset||0,t0,t1,"#e0a84f",true);refInfo(b)}).catch(e=>{const i=document.getElementById("refinfo");if(i)i.textContent=e.message});
  if(k==="row")getBuf("ref:"+rc.file).then(b=>drawLane(cv,b,rc.offset||0,0,S.length*60/S.bpm,solo==="refonly"?"#e0a84f":(rc.aux?"#6f7c91":"#4a505c"),false)).catch(()=>{})})}
// ---- key of the reference -------------------------------------------------
const KEYNAMES=["C","Db","D","Eb","E","F","F#","G","Ab","A","Bb","B"];
const KEYIDX={C:0,"C#":1,Db:1,D:2,"D#":3,Eb:3,E:4,F:5,"F#":6,Gb:6,G:7,"G#":8,Ab:8,A:9,"A#":10,Bb:10,B:11,Cb:11};
function keyRoot(k){const m=/^\s*([A-G][b#]?)/.exec(k||"");return m&&KEYIDX[m[1]]!=null?KEYIDX[m[1]]:null}
function isMinor(k){return /^\s*[A-G][b#]?m(?!aj)/.test(k||"")}
function steps(from,to){const a=keyRoot(from),b=keyRoot(to);if(a==null||b==null)return 0;const d=((b-a)%12+12)%12;return d>6?d-12:d}
let keyGuess={};
function fft(re,im){const n=re.length;for(let i=1,j=0;i<n;i++){let bit=n>>1;for(;j&bit;bit>>=1)j^=bit;j^=bit;if(i<j){[re[i],re[j]]=[re[j],re[i]];[im[i],im[j]]=[im[j],im[i]]}}
 for(let len=2;len<=n;len<<=1){const a=-2*Math.PI/len,wr=Math.cos(a),wi=Math.sin(a);for(let i=0;i<n;i+=len){let cr=1,ci=0;
  for(let k=0;k<len/2;k++){const u=i+k,v=u+len/2,tr=re[v]*cr-im[v]*ci,ti=re[v]*ci+im[v]*cr;re[v]=re[u]-tr;im[v]=im[u]-ti;re[u]+=tr;im[u]+=ti;const t=cr*wr-ci*wi;ci=cr*wi+ci*wr;cr=t}}}}
// how much of each pitch class the recording has (12 numbers)
function chroma(buf){const step=Math.max(1,Math.floor(buf.sampleRate/11025)),sr=buf.sampleRate/step,N=8192;
 const chs=[...Array(Math.min(2,buf.numberOfChannels)).keys()].map(c=>buf.getChannelData(c)),len=Math.floor(buf.length/step);
 const x=new Float32Array(len);for(let i=0;i<len;i++){let v=0;for(const d of chs)for(let k=0;k<step;k++)v+=d[i*step+k]||0;x[i]=v}
 const frames=Math.floor(len/N),use=Math.min(frames,240),out=new Float64Array(12),re=new Float64Array(N),im=new Float64Array(N);
 const pcOf=new Int8Array(N/2).fill(-1);for(let b=1;b<N/2;b++){const f=b*sr/N;if(f>=55&&f<=1760)pcOf[b]=((Math.round(12*Math.log2(f/440))+9)%12+12)%12}
 for(let u=0;u<use;u++){const at=Math.floor(u*frames/use)*N;let e=0;
  for(let i=0;i<N;i++){const w=0.5-0.5*Math.cos(2*Math.PI*i/N);re[i]=x[at+i]*w;im[i]=0;e+=x[at+i]*x[at+i]}if(e<1e-6)continue;
  fft(re,im);const fr=new Float64Array(12);let tot=0;for(let b=1;b<N/2;b++){const pc=pcOf[b];if(pc<0)continue;const m=Math.hypot(re[b],im[b]);fr[pc]+=m;tot+=m}
  if(tot>0)for(let k=0;k<12;k++)out[k]+=fr[k]/tot}
 return out}
const MAJ=[6.35,2.23,3.48,2.33,4.38,4.09,2.52,5.19,2.39,3.66,2.29,2.88],MIN=[6.33,2.68,3.52,5.38,2.60,3.53,2.54,4.75,3.98,2.69,3.34,3.17];
function corr(a,b){const n=a.length,ma=a.reduce((x,y)=>x+y)/n,mb=b.reduce((x,y)=>x+y)/n;let s=0,sa=0,sb=0;for(let i=0;i<n;i++){s+=(a[i]-ma)*(b[i]-mb);sa+=(a[i]-ma)**2;sb+=(b[i]-mb)**2}return s/Math.sqrt(sa*sb||1)}
// the most likely key; the song's own key settles major vs minor
function detectKey(buf){const c=chroma(buf),modes=S.key?[isMinor(S.key)]:[false,true],scores=[];
 for(const minor of modes)for(let r=0;r<12;r++){const prof=minor?MIN:MAJ;scores.push({key:KEYNAMES[r]+(minor?"m":""),v:corr([...c],prof.map((_,i)=>prof[(i-r+12)%12]))})}
 scores.sort((a,b)=>b.v-a.v);const gap=scores[0].v-scores[1].v;return {key:scores[0].key,sure:gap>0.08?"sure":gap>0.03?"fairly sure":"not sure",v:scores[0].v}}
function keyText(){const rc=refChoice();if(!rc.key)return "Pick the key your file is in";if(!S.key)return "The song's key isn't known, so it won't be pitched";
 const n=steps(rc.key,S.key);return n?`Built ${n>0?"up":"down"} ${Math.abs(n)} semitone${Math.abs(n)>1?"s":""} to ${S.key} (not while listening here)`:"Same key as the song"}
function showKeyGuess(){const g=keyGuess[refChoice().file],e=document.getElementById("keyguess");if(e)e.textContent=g?(g.busy?"Listening for the key…":`Sounds like ${g.key} · ${g.sure}`):"";
 const t=document.getElementById("keytext");if(t)t.textContent=keyText();const sel=document.getElementById("refkey");if(sel)sel.value=refChoice().key||""}
async function guessKey(force){const rc=refChoice();if(!rc.file)return;
 const have=keyGuess[rc.file];if(have&&!force){if(have.key&&!rc.key){S.settings.reference={...rc,key:have.key};markSettings();drawStems();return}return showKeyGuess()}const f=rc.file;keyGuess[f]={busy:true};showKeyGuess();
 try{const b=await getBuf("ref:"+f);await new Promise(r=>setTimeout(r,30));const g=detectKey(b);keyGuess[f]=g;
  if(refChoice().file===f&&(force||!refChoice().key)){S.settings.reference={...refChoice(),key:g.key};markSettings();drawStems();return}}
 catch(e){keyGuess[f]=null}showKeyGuess()}
function refInfo(b){const i=document.getElementById("refinfo");if(!i)return;const rc=refChoice(),ext=(rc.file.split(".").pop()||"").toUpperCase(),t=Math.round(b.duration);
 i.textContent=ext+" · "+Math.floor(t/60)+":"+String(t%60).padStart(2,"0")}
function setRef(patch,redraw){S.settings.reference={...refChoice(),...patch};markSettings();
 if(redraw)drawStems();else{const o=document.getElementById("refoff");if(o)o.value=refChoice().offset||0;
  const t=document.getElementById("offtext");if(t)t.textContent=offText();drawRefRow();drawRefCanvases();
  if(soloPlay&&(solo==="ref"||solo==="refonly")){const args=soloArgs();stopSolo();playStems(...args)}}}
function offText(){const o=refChoice().offset||0;return o?(o>0?"Your file's music starts "+o.toFixed(3)+" s in":"Your file starts "+(-o).toFixed(3)+" s into the song"):"Lined up at the start of the file"}
async function uploadRef(file){if(!file)return;const st=document.getElementById("status");
 if(!/\.(wav|aiff?|mp3|m4a)$/i.test(file.name)){alert(file.name+" isn't a .wav, .aif or .mp3 file");return}
 const old=refChoice().file;if(old&&!confirm(`Replace the reference with ${file.name}?\n\nA song has one reference track. `+(old.startsWith("Tracks Builder/Reference/")?`${old.split("/").pop()} goes to the Trash.`:`${old.split("/").pop()} stays in the song's folder but isn't used any more.`)))return;
 if(old&&soloPlay&&(solo==="ref"||solo==="refonly")){stopSolo();solo=null}
 if(settingsDirty)await saveSettings();st.textContent="Copying "+file.name+" into the song's folder…";
 const r=await fetch("/api/reference/upload?name="+encodeURIComponent(file.name),{method:"POST",body:file});const j=await r.json();
 if(!r.ok){st.textContent="";alert(j.error);return}if(old){delete bufP["ref:"+old];delete soloBuf["ref:"+old];delete keyGuess[old]}S=j;st.textContent=(old?"Replaced the reference with ":"Added ")+file.name;drawStems()}
// pick (or stop using) a file already in the song's folder, then reload so every tab sees it
async function useRef(f){if(soloPlay&&(solo==="ref"||solo==="refonly")){stopSolo();solo=null}
 S.settings.reference=f?{file:f,offset:0,in_set:IN_SET.test(f),key:null,name:"Reference"}:{};await saveSettings();
 S=await (await fetch("/api/song")).json();drawStems()}
async function deleteRef(f){const name=f.split("/").pop();
 if(!confirm(`Delete ${name}?\n\nIt goes to the Trash, and this song stops using a reference until you add or pick another.`))return;
 if(soloPlay&&(solo==="ref"||solo==="refonly")){stopSolo();solo=null}
 if(settingsDirty)await saveSettings();
 const r=await fetch("/api/reference/delete",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({file:f})});const j=await r.json();
 if(!r.ok){alert(j.error);return}delete bufP["ref:"+f];delete soloBuf["ref:"+f];delete keyGuess[f];S=j.song;drawStems();
 const st=document.getElementById("status");if(st)st.textContent=j.message}
function refAuxSelect(){const rc=refChoice();const sel=$("select",{class:"aux"+(rc.aux?"":" off"),onchange:e=>setRef({aux:e.target.value||null},true)},
 $("option",{value:"",text:"Not routed"}),...S.auxes.map((a,i)=>{const o=$("option",{value:a,text:(i+1)+" · "+a});if(a===rc.aux)o.selected=true;return o}));return sel}
function laneBox(kind){const [t0,t1]=laneSpan(),L=S.length||1,spb=60/S.bpm;const box=$("div",{class:"wavebox lane"},$("canvas",{width:1000,height:36,class:"wave","data-lane":kind}),
  $("div",{class:"playhead lanehead","data-t0":t0,"data-t1":t1}));
 box.onclick=e=>{const r=box.getBoundingClientRect();seek((t0+(t1-t0)*Math.max(0,Math.min(1,(e.clientX-r.left)/r.width)))/spb)};box.title="Click to move the playhead here";return box}
function refCard(){const rc=refChoice(),has=!!rc.file;
 const fileIn=$("input",{type:"file",accept:".wav,.aif,.aiff,.mp3,.m4a",style:"display:none",onchange:e=>uploadRef(e.target.files[0])});
 const card=$("div",{class:"card refcard"},$("div",{class:"cardhead"},$("h3",{text:"Reference track"}),
  $("span",{class:"lbl",text:has?"One per song · drop a file here to replace it":"A recording of the song, lined up with the stems · one per song · drop a file here or"}),$("span",{style:"flex:1"}),
  fileIn,$("button",{class:"addref",onclick:()=>fileIn.click()},has?"Replace…":"+ Add .wav, .aif or .mp3")));
 card.ondragover=e=>{e.preventDefault();card.classList.add("drop")};card.ondragleave=()=>card.classList.remove("drop");
 card.ondrop=e=>{e.preventDefault();card.classList.remove("drop");uploadRef(e.dataTransfer.files[0])};
 if(!has){const found=S.reference_files||[];
  card.append($("div",{class:"lbl",style:"padding:14px",text:"No reference yet. Add the album or live recording you're matching; it's copied into Tracks Builder/Reference in the song's folder."}));
  if(found.length)card.append($("div",{class:"row",style:"padding:0 14px 14px"},$("span",{class:"lbl",text:"Or use a file already in the song's folder:"}),
   ...found.map(f=>$("button",{onclick:()=>useRef(f)},f.split("/").pop()))));
  return card}
 const left=$("div",{class:"refleft"}),right=$("div",{class:"refright"});
 const ours=rc.file.startsWith("Tracks Builder/Reference/");
 left.append($("div",{class:"row"},$("b",{class:"sname",text:rc.file.split("/").pop()}),$("span",{class:"lbl",id:"refinfo",text:"Loading…"}),
  ours?$("button",{class:"del",title:"Move this file to the Trash and stop using it",onclick:()=>deleteRef(rc.file)},"Delete"):
   $("button",{class:"del",title:"Stop using this file (it stays in the song's folder)",onclick:()=>useRef(null)},"Remove")));
 if(rc.file){const g=guideStem();
  left.append($("div",{class:"lanes"},$("span",{class:"lbl",text:g?"Guide":"(no Guide stem)"}),laneBox("guide"),$("span",{class:"lbl",text:"Your file"}),laneBox("ref"),
   $("span",{}),$("div",{class:"row"},$("div",{class:"seg small"},...[["start","Start (12 bars)"],["whole","Whole song"]].map(([k,l])=>$("button",{class:refZoom===k?"on":"",onclick:()=>{refZoom=k;drawStems()}},l))),
    $("span",{class:"lbl",id:"offtext",text:offText()}))));
  const off=$("input",{type:"number",step:"0.001",class:"num",id:"refoff",value:rc.offset||0,onchange:e=>setRef({offset:parseFloat(e.target.value)||0})});
  const nud=d=>$("button",{onclick:()=>setRef({offset:Math.round(((refChoice().offset||0)+d)*1000)/1000})},(d>0?"+":"−")+Math.abs(d));
  const listen=$("button",{class:"solo-ref",onclick:()=>{if(soloPlay&&solo==="ref"){stopSolo();solo=null;updateSoloButtons();return}
    solo="ref";playStems(...soloArgs())}},soloPlay&&solo==="ref"?"❚❚ Stop":"▶ Listen with the Guide");
  left.append($("div",{class:"row"},$("span",{class:"lbl",text:"Start offset (s)"}),off,nud(-0.1),nud(-0.01),nud(0.01),nud(0.1),listen),
   $("div",{class:"lbl",text:"Nudge until the two sound like one recording. + means the music starts later in your file."}));
  const name=$("input",{class:"txt",value:refLabel(),onchange:e=>setRef({name:e.target.value.trim()||"Reference"},true)});
  const can=IN_SET.test(rc.file);const cb=$("input",{type:"checkbox"});cb.checked=can&&rc.in_set!==false;cb.disabled=!can;cb.onchange=()=>setRef({in_set:cb.checked});
  const kopts=(S.key&&isMinor(S.key))?KEYNAMES.map(k=>k+"m"):KEYNAMES;
  const ksel=$("select",{class:"aux",id:"refkey",style:"width:auto",onchange:e=>{S.settings.reference={...refChoice(),key:e.target.value||null};markSettings();showKeyGuess();drawRefRow()}},
   $("option",{value:"",text:"?"}),...[...new Set([...kopts,...(rc.key?[rc.key]:[])])].map(k=>{const o=$("option",{value:k,text:k});if(rc.key===k)o.selected=true;return o}));
  right.append($("label",{class:"lbl",text:"Track name"}),name,$("label",{class:"lbl",text:"Send to aux"}),refAuxSelect(),
   $("label",{class:"lbl",text:"Key"}),$("div",{class:"row nowrap"},ksel,$("button",{onclick:()=>guessKey(true),title:"Listen to the file and pick its key"},"Detect"),$("span",{class:"lbl",id:"keyguess"})),
   $("span",{}),$("span",{class:"lbl",id:"keytext",text:keyText()}),
   $("label",{class:"lbl",text:"Live set"}),$("label",{class:"row nowrap"},cb,$("span",{text:"Add it to the song's set"})),
   $("span",{}),$("span",{class:"lbl"+(can?"":" warn"),text:can?"Lined up with the stems, in the Tracks Builder group":"MP3 and M4A are for listening and tapping only. Add a WAV or AIFF to put it in the set."}))}
 card.append($("div",{class:"refbody"},left,right));return card}
function refRowText(){const rc=refChoice(),o=rc.offset||0,n=rc.key&&S.key?steps(rc.key,S.key):0;
 return "your reference · "+(o?(o>0?"+":"")+o.toFixed(3)+" s":"no offset")+(rc.key?" · in "+rc.key+(n?` (${n>0?"+":""}${n})`:""):"")+(IN_SET.test(rc.file)&&rc.in_set!==false?"":" · not in the set")}
function drawRefRow(){const e=document.getElementById("reflbl");if(e)e.textContent=refRowText()}
function buildLine(){const d=$("details",{class:"buildline",id:"buildline"});
 if(lastBuild){d.append($("summary",{class:lastBuild.ok===false?"warn":"",text:lastBuild.msg}));if(lastBuild.log)d.append($("pre",{class:"buildlog",text:lastBuild.log}))}
 else d.append($("summary",{class:"lbl nolog",text:S.builds&&S.builds.length?"Last built: "+S.builds[S.builds.length-1]:"Not built yet",title:(S.builds||[]).join("\n")}));return d}
// at least one lyric section tapped (building needs it)
function hasTiming(){const b=(S.text&&S.text.timing&&S.text.timing.blocks)||{};return Object.values(b).some(v=>v&&(v.offsets||[]).some(x=>x!=null))}
async function buildSong(){if(!hasTiming())return;if(soloPlay){stopSolo();solo=null}if(dirty)await save();await saveSettings();lastBuild={msg:"Building…"};const old=document.getElementById("buildline");if(old)old.replaceWith(buildLine());
 try{const r=await fetch("/api/build",{method:"POST",headers:{"Content-Type":"application/json"},body:"{}"});const j=await r.json();
  lastBuild=r.ok?{msg:j.message,log:j.log,ok:true}:{msg:j.error,ok:false}}catch(e){lastBuild={msg:"Build failed: "+e.message,ok:false}}
 S=await (await fetch("/api/song")).json();drawStems()}
function drawStems(){const m=document.getElementById("main");const y=m.scrollTop;m.innerHTML="";header(m);
 const chip=(k,v,warn)=>$("div",{class:"chipinfo"+(warn?" warn":"")},$("span",{text:k}),$("b",{text:v}));
 m.append($("div",{class:"chips"},chip("Key",S.key||"?"),chip("BPM",String(S.bpm)),chip("Meter",(S.numerator||4)+"/4"),chip("Bars",String(Math.round(S.length/(S.numerator||4)))),
  S.template?"":chip("Template","missing — can't build",true),$("span",{style:"flex:1"}),buildLine()));
 if(!hasTiming())m.append($("div",{class:"notice needtiming"},$("span",{text:S.text?"Save & build needs the lyric timing. Tap it on the Lyrics tab, then come back here to build.":"Save & build needs lyrics with timing. Import the lyrics and tap their timing on the Lyrics tab, then come back here to build."}),
  $("button",{class:"primary",onclick:()=>{stopSolo();solo=null;tab="lyrics";draw()}},"Go to Lyrics →")));
 m.append(refCard());
 // sections timeline + routing
 const L=S.length||1;const tl=$("div",{class:"timeline"});
 S.sections.forEach(s=>tl.append($("div",{class:"tsecb",style:`left:${100*s.start/L}%;width:${100*(s.end-s.start)/L}%;background:${secColor(s.name)}`,title:`${s.name} · bar ${s.bar}`},s.name)));
 const seekBox=el=>{el.onclick=e=>{const r=el.getBoundingClientRect();seek(Math.max(0,Math.min(1,(e.clientX-r.left)/r.width))*L)};el.title="Click to move the playhead here";return el};
 const card=$("div",{class:"card"});
 card.append($("div",{class:"cardhead"},$("h3",{text:"Stem routing"}),$("span",{class:"lbl",text:"Matched by name rules · pick an aux to change it · ▶ listens to one stem from the playhead"})));
 const grid=$("div",{class:"routing"});
 grid.append($("div",{class:"rrow rhead"},$("span",{text:"Stem"}),$("span",{text:"Send to aux"}),$("span",{}),
  $("div",{class:"tlwrap"},seekBox(tl),$("div",{class:"playhead"}),$("span",{id:"stemtime",class:"lbl tltime",text:fmt(scrubBeats)}))));
 const soloBtn=f=>$("button",{class:"solo"+(solo===f&&soloPlay?" on":""),"data-f":f,onclick:()=>{if(solo===f&&soloPlay){stopSolo();solo=null;updateSoloButtons()}else{solo=f;playStems(...soloArgs())}}},solo===f&&soloPlay?"❚❚":"▶");
 S.stems.filter(s=>!s.reference).forEach(s=>{const cv=$("canvas",{width:800,height:36,class:"wave"});
  grid.append($("div",{class:"rrow"+(solo===s.file?" soloed":""),"data-f":s.file},
   $("div",{},$("div",{class:"sname",text:s.name}),$("div",{class:"lbl"+(s.check?" warn":""),text:s.check?"check: lead / rhythm or lead / pads":(s.rule||"")})),
   auxSelect(s),soloBtn(s.file),seekBox($("div",{class:"wavebox"},cv,$("div",{class:"playhead"})))));
  loadPeaks(s,cv)});
 const rc=refChoice();
 if(rc.file){const cv=$("canvas",{width:800,height:36,class:"wave","data-lane":"row"});const o=rc.offset||0;
  grid.append($("div",{class:"rrow refrow"+(solo==="refonly"?" soloed":""),"data-f":"refonly"},
   $("div",{},$("div",{class:"sname",text:refLabel()}),$("div",{class:"lbl",id:"reflbl",text:refRowText()})),
   refAuxSelect(),soloBtn("refonly"),seekBox($("div",{class:"wavebox"},cv,$("div",{class:"playhead"})))))}
 card.append(grid);m.append(card);m.scrollTop=y;drawRefCanvases();stemTick();if(refChoice().file)guessKey(false)}
function updateSoloButtons(){document.querySelectorAll("button.solo").forEach(b=>{const on=soloPlay&&b.dataset.f===solo;b.classList.toggle("on",!!on);b.textContent=on?"❚❚":"▶"});
 document.querySelectorAll(".rrow[data-f]").forEach(r=>r.classList.toggle("soloed",r.dataset.f===solo))}
function seek(beats){const n=S.numerator||4;beats=Math.round(beats/n)*n;     // land on a downbeat
 if(soloPlay){const args=soloArgs();stopSolo();scrubBeats=beats;playStems(...args)}else{scrubBeats=beats;stemTick()}}
function soloArgs(){const rc=refChoice(),g=guideStem();if(solo==="ref")return [["ref:"+rc.file,...(g?[g.file]:[])],[rc.offset||0,0]];
 if(solo==="refonly")return [["ref:"+rc.file],[rc.offset||0]];return [[solo],[0]]}
// ---- Arrangements: section orders kept with the song, built like Planning Center's ----
let arrs=null, arrSel=0, arrDirty=false, arrLayout=null, arrLayoutKey="", pcSeqs=null, pcSeqMsg="", blockSel=null, arrBuild=null, dragData=null;
function arrInit(){if(!arrs)arrs=JSON.parse(JSON.stringify((S.settings&&S.settings.arrangements)||[]));if(arrSel>=arrs.length)arrSel=Math.max(0,arrs.length-1)}
function curArr(){return arrs[arrSel]||null}
function markArr(){arrDirty=true;const st=document.getElementById("status");if(st)st.textContent="Unsaved changes";draw()}
function uniqueName(base){const have=new Set(arrs.map(a=>a.name.toLowerCase()));if(!have.has(base.toLowerCase()))return base;let n=2;while(have.has((base+" "+n).toLowerCase()))n++;return base+" "+n}
// the song's sections, each name once (an arrangement picks the copies with the fewest cuts)
function arrPalette(){const seen=new Map();S.sections.forEach(s=>{if(s.name&&!seen.has(s.name))seen.set(s.name,s.bars)});return [...seen].map(([name,bars])=>({name,bars}))}
async function arrRelayout(){const a=curArr();const key=a?JSON.stringify(a.sequence):"";if(key===arrLayoutKey)return;arrLayoutKey=key;
 if(!a||!a.sequence.length){arrLayout=null;return}
 const r=await fetch("/api/arrangement/layout",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({sequence:a.sequence})});
 const j=await r.json();if(key!==arrLayoutKey)return;arrLayout=r.ok?j:{error:j.error,blocks:[]};if(tab==="arrange")draw()}
async function saveArrs(){const r=await fetch("/api/arrangements",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({arrangements:arrs})});
 const j=await r.json();const st=document.getElementById("status");
 if(!r.ok){if(st)st.textContent="Not saved: "+j.error;return false}
 S.settings.arrangements=j.arrangements;arrs=JSON.parse(JSON.stringify(j.arrangements));arrDirty=false;if(st)st.textContent="Saved";return true}
async function loadPcSeqs(){pcSeqs=[];pcSeqMsg="Looking in Planning Center…";draw();
 const r=await fetch("/api/pc/sequences");const j=await r.json();if(!r.ok){pcSeqMsg=j.error;draw();return}
 pcSeqs=j;pcSeqMsg=j.length?"":"No arrangements with a sequence for this song in Planning Center.";draw()}
async function buildArr(){const a=curArr();if(!a||!a.sequence.length)return;if(arrDirty&&!(await saveArrs()))return;
 arrBuild={msg:"Building "+a.name+"…"};draw();
 try{const r=await fetch("/api/arrangement/build",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(a)});const j=await r.json();
  arrBuild=r.ok?{msg:j.message,log:j.log,ok:true}:{msg:j.error,ok:false}}catch(e){arrBuild={msg:"Build failed: "+e.message,ok:false}}
 S=await (await fetch("/api/song")).json();draw()}
function seqInsert(at,name){const a=curArr();a.sequence.splice(at,0,name);blockSel=at;markArr()}
function seqRemove(i){const a=curArr();a.sequence.splice(i,1);blockSel=a.sequence.length?Math.min(i,a.sequence.length-1):null;markArr()}
function seqMove(from,to,copy){const a=curArr();const name=a.sequence[from];
 if(copy){a.sequence.splice(to,0,name);blockSel=to}else{a.sequence.splice(from,1);if(to>from)to--;a.sequence.splice(to,0,name);blockSel=to}markArr()}
function fmtTime(beats){const s=Math.round(beats*60/S.bpm);return Math.floor(s/60)+":"+String(s%60).padStart(2,"0")}
function drawArrange(m){arrInit();arrRelayout();
 const side=$("div",{class:"card arrside"},$("div",{class:"cardhead"},$("h3",{text:"Arrangements"})));
 const list=$("div",{class:"arrlist"});
 arrs.forEach((a,i)=>list.append($("div",{class:"arritem"+(i===arrSel?" on":""),onclick:()=>{if(i===arrSel)return;arrSel=i;blockSel=null;arrBuild=null;draw()}},
  $("span",{text:a.name}),$("small",{text:a.sequence.length+" sections"}))));
 list.append($("button",{class:"addarr",onclick:()=>{arrs.push({name:uniqueName("New arrangement"),sequence:[]});arrSel=arrs.length-1;blockSel=null;arrBuild=null;markArr()}},"+ New arrangement"));
 side.append(list,$("h4",{text:"From Planning Center"}));
 const pcl=$("div",{class:"arrlist"});
 if(pcSeqs===null)pcl.append($("button",{onclick:loadPcSeqs,title:"Read this song's arrangements from Planning Center (read only)"},"Show Planning Center arrangements"));
 else{if(pcSeqMsg)pcl.append($("small",{class:"lbl",text:pcSeqMsg}));
  pcSeqs.forEach(p=>pcl.append($("div",{class:"arritem pc",title:p.sequence.join(" · ")},$("span",{text:p.name}),
   $("button",{class:"mini",title:"Make a copy here that you can change (Planning Center isn't changed)",onclick:()=>{
    const have=arrs.findIndex(a=>a.name.toLowerCase()===p.name.toLowerCase());
    if(have>=0&&!confirm("Replace your “"+arrs[have].name+"” with Planning Center's sequence?"))return;
    if(have>=0){arrs[have].sequence=[...p.sequence];arrSel=have}else{arrs.push({name:p.name,sequence:[...p.sequence]});arrSel=arrs.length-1}
    blockSel=null;arrBuild=null;markArr()}},"Copy to edit"))))}
 side.append(pcl,$("p",{class:"lbl",style:"margin:8px 12px 12px",text:"An arrangement saved here is used instead of Planning Center's when it has the same name."}));
 const main=$("div",{class:"arrmain"});
 const a=curArr();
 if(!a){main.append($("p",{class:"empty",text:"No arrangements yet. Make one, or copy one from Planning Center to change it."}));m.append($("div",{class:"arrgrid"},side,main));return}
 const L=arrLayout&&arrLayoutKey===JSON.stringify(a.sequence)?arrLayout:null;const N=S.numerator||4;
 const body=L&&L.blocks?L.blocks.filter(b=>!b.count_in):[];const ci=L&&L.blocks?L.blocks.find(b=>b.count_in):null;
 const stats=L&&L.beats?`${Math.round(L.beats/N)} bars · ${fmtTime(L.beats)} · ${L.cuts} cut${L.cuts===1?"":"s"}`:"";
 const name=$("input",{class:"txt arrname",value:a.name,"aria-label":"Arrangement name",onchange:e=>{const v=e.target.value.trim();if(!v){e.target.value=a.name;return}a.name=v;markArr()}});
 main.append($("div",{class:"arrhead"},name,$("span",{class:"lbl",text:stats}),$("span",{style:"flex:1"}),
  $("button",{class:"del",onclick:()=>{if(!confirm("Delete the “"+a.name+"” arrangement? (Sets already built from it stay.)"))return;arrs.splice(arrSel,1);arrSel=Math.max(0,arrSel-1);blockSel=null;arrBuild=null;markArr()}},"Delete"),
  a.sequence.length&&S.template?$("button",{class:"primary",onclick:buildArr,title:"Save, then build “"+S.title+" - "+a.name+" vN.als” and its ProPresenter file in Tracks Builder"},"Save & build"):
   $("button",{class:"primary",disabled:"",title:S.template?"Add some sections first":"No Template.als found, so it can't build"},"Save & build")));
 if(arrBuild){const d=$("details",{class:"buildline",style:"margin-bottom:10px"},$("summary",{class:arrBuild.ok===false?"warn":"",text:arrBuild.msg}));if(arrBuild.log)d.append($("pre",{class:"buildlog",text:arrBuild.log}));main.append(d)}
 // palette: click adds at the end (or after the selected block), drag to drop anywhere
 main.append($("div",{class:"lbl",text:"Song sections · click to add"+(blockSel!=null?" after the selected one":" at the end")+", or drag into the arrangement"}));
 main.append($("div",{class:"palette"},...arrPalette().map(p=>{const c=secColor(p.name);
  const b=$("button",{class:"pchip",draggable:"true",style:`border-left-color:${c}`,onclick:()=>seqInsert(blockSel!=null?blockSel+1:a.sequence.length,p.name),
   ondragstart:e=>{dragData={add:p.name};e.dataTransfer.effectAllowed="copy";e.dataTransfer.setData("text/plain",p.name)},ondragend:()=>{dragData=null;clearDrop()}},
   p.name,$("small",{text:p.bars+" bars"}));return b})));
 // the arrangement strip, sized by bars, with the lyric section each part plays under it
 const bars=i=>body[i]?(body[i].end-body[i].start)/N:((arrPalette().find(p=>p.name===a.sequence[i])||{}).bars||4);
 const row=$("div",{class:"arow"}),lyr=$("div",{class:"alyr"});
 if(ci){row.append($("div",{class:"ablock lock",style:`flex:${(ci.end-ci.start)/N} 1 0;background:#3a3f49`,title:"The count-in always comes first"},$("span",{text:"Count In"}),$("small",{text:(ci.end-ci.start)/N+" bars"})));lyr.append($("span",{style:`flex:${(ci.end-ci.start)/N} 1 0`}))}
 a.sequence.forEach((n,i)=>{const b=body[i],prev=i?body[i-1]:ci;const cut=b&&prev&&Math.abs(prev.src_end-b.src_start)>1e-6;
  const from=b?"bar "+(b.src_start/N+1):"";
  const el=$("div",{class:"ablock"+(blockSel===i?" sel":"")+(cut?" cut":""),draggable:"true","data-i":i,style:`flex:${bars(i)} 1 0;background:${secColor(n)}b3`,
   title:(b?`${n} · ${bars(i)} bars, from bar ${b.src_start/N+1} of the song`:n)+(cut?` · cut (jumps from bar ${prev.src_end/N+1} to bar ${b.src_start/N+1})`:"")+"\nDrag to move · ⌥-drag to copy · Delete to remove",
   onclick:e=>{e.stopPropagation();if(blockSel!==i){blockSel=i;draw()}},
   ondragstart:e=>{dragData={from:i,copy:e.altKey};e.dataTransfer.effectAllowed=e.altKey?"copy":"move";e.dataTransfer.setData("text/plain",n)},ondragend:()=>{dragData=null;clearDrop()}},
   $("span",{text:n}),$("small",{text:bars(i)+" bars"+(from?" · "+from:"")}),
   $("button",{class:"x",title:"Remove",onclick:e=>{e.stopPropagation();seqRemove(i)}},"×"));
  row.append(el);
  const ln=b&&b.index!=null&&S.text?S.text.mapping[String(b.index)]:null;
  lyr.append($("span",{style:`flex:${bars(i)} 1 0`,title:ln?"Lyrics: "+ln:"No lyrics",text:ln?ln.toLowerCase().replace(/\b\w/g,c=>c.toUpperCase()):"—"}))});
 if(!a.sequence.length)row.append($("div",{class:"lbl",style:"padding:18px 6px",text:"Drag song sections here, or click them above."}));
 const strip=$("div",{class:"astrip",onclick:()=>{if(blockSel!=null){blockSel=null;draw()}},ondragover:e=>{if(!dragData)return;e.preventDefault();e.dataTransfer.dropEffect=dragData.add||dragData.copy||e.altKey?"copy":"move";showDrop(row,dropIndex(row,e.clientX))},
  ondragleave:e=>{if(!strip.contains(e.relatedTarget))clearDrop()},
  ondrop:e=>{e.preventDefault();const d=dragData;dragData=null;clearDrop();if(!d)return;const at=dropIndex(row,e.clientX);
   if(d.add)seqInsert(at,d.add);else seqMove(d.from,at,d.copy||e.altKey)}},row,$("div",{class:"alyrlbl lbl",text:"Lyrics"}),lyr);
 main.append($("div",{class:"lbl",style:"margin-top:4px",text:"Arrangement · drag to reorder · ⌥-drag to copy · Delete removes the selected part"}),strip);
 if(L&&L.error)main.append($("div",{class:"warnbox",text:L.error}));
 else if(body.length)main.append($("p",{class:"lbl",text:"The song's audio is cut together in this order, picking the copy of each section that needs the fewest cuts (a dashed line marks each cut). The Guide switches a bar early at every cut, and lyrics follow their sections."}));
 m.append($("div",{class:"arrgrid"},side,main))}
function dropIndex(row,x){const els=[...row.querySelectorAll(".ablock[data-i]")];for(const el of els){const r=el.getBoundingClientRect();if(x<r.left+r.width/2)return +el.dataset.i}return els.length}
function clearDrop(){document.querySelectorAll(".dropb").forEach(e=>e.classList.remove("dropb"));document.querySelectorAll(".dropend").forEach(e=>e.classList.remove("dropend"))}
function showDrop(row,at){clearDrop();const el=row.querySelector(`.ablock[data-i="${at}"]`);if(el)el.classList.add("dropb");else row.classList.add("dropend")}
document.addEventListener("keydown",e=>{if(tab!=="arrange"||blockSel==null||/^(TEXTAREA|INPUT|SELECT)$/.test(e.target.tagName)||e.metaKey||e.ctrlKey)return;
 if(e.key==="Delete"||e.key==="Backspace"){e.preventDefault();seqRemove(blockSel)}
 else if(e.key==="Escape"){blockSel=null;draw()}
 else if((e.key==="ArrowLeft"||e.key==="ArrowRight")&&e.altKey){e.preventDefault();const to=blockSel+(e.key==="ArrowLeft"?-1:2);if(to>=0&&to<=curArr().sequence.length)seqMove(blockSel,to,false)}});
async function saveSettings(){const r=await fetch("/api/settings",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(S.settings)});
 if(r.ok){settingsDirty=false;const st=document.getElementById("status");if(st)st.textContent="Saved"}}

async function save(){if(!S.text)return;const r=await fetch("/api/song",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(S.text)});
 const st=document.getElementById("status");if(r.ok){dirty=false;S.text.edited=true;const j=await r.json().catch(()=>({}));st.textContent="Saved"+(j.note?" · "+j.note:"")}else st.textContent="Save failed: "+(await r.text())}
document.addEventListener("keydown",e=>{if((e.metaKey||e.ctrlKey)&&e.key==="s"){e.preventDefault();if(tab==="arrange"&&S)saveArrs();else if(S&&S.text)save()}
 // ⌘Z / ⇧⌘Z on the lyrics page (inside a slide's text box, the browser's own text undo)
 if((e.metaKey||e.ctrlKey)&&e.key.toLowerCase()==="z"&&tab==="lyrics"&&S&&S.text&&!/^(TEXTAREA|INPUT)$/.test(e.target.tagName)){e.preventDefault();e.shiftKey?redo():undo()}});
document.addEventListener("click",e=>{const b=e.target.closest&&e.target.closest("button");if(b&&tab==="lyrics")setTimeout(()=>b.blur(),0)});
window.onbeforeunload=()=>(dirty||settingsDirty||arrDirty)?true:undefined;load();
</script></body></html>
"""
