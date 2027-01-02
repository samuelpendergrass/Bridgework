"""The song editor, in the browser on this Mac.

    python3 -m bridgework lyrics-editor "<song folder>"

Opens http://127.0.0.1:<port>/ (only this Mac can reach it) for that one song.
Lyrics belong to the song: they're saved in its Bridgework/lyrics.json and
reused by every arrangement and service. The page can import them from the
song's Planning Center arrangements (read only), map them to the song's
sections, and split, merge, edit and add slides for the layouts. The app (app.py) shows this same page in its Song editor tab, served
at /song/<song folder>/, so the page's own requests use relative URLs.

This file is the server: what each request does, the editing lock, and the page put together. The page's own
code is in editor_page/ (PAGE_JS says what each file is). What the requests work with is in editor_files.py
(recordings and waveforms), editor_arrangements.py and editor_song.py (the song as the page gets it).
"""
from __future__ import annotations

import base64
import json
import os
import re
import subprocess
import sys
import threading
import wave
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import shared
from . import boards, cues
from . import lyric_text as lt
from . import layout as paths
from . import guide_choice
from . import spanish_lyrics
from . import themes
from . import planning_center as pc
from . import song_import as si
from . import made as made_mod
from . import custom_tracks as ct
from . import rehearsal
from .editor_arrangements import (_safe_set, arrangement_layout, clean_arrangements, fix_section_references,
                                  follow_made_moves)
from .editor_files import (ADDED, aiff_as_wav, audio_part, config_for, convert_reference, delete_reference, peaks, peaks_seconds,
                           references, save_reference, template_for, use_set_mp3)
from .editor_song import (_text_from_body, clean_map_auto, custom_view, has_lyric_timing,
                          mix_view, pc_arrangements, pc_sequences, song_payload)


# ---- several people: the editing lock and the files each save changes ------------------

# the song's source files, by kind (each checked against the revision the editor loaded)
SOURCES = {"settings": si.SETTINGS, "lyrics": "lyrics.json", "custom": "Custom/custom.json",
           "cues": cues.FILE}
SOURCE_LABELS = {"settings": "routing, reference and arrangements", "lyrics": "lyrics and timing",
                 "custom": "custom tracks", "cues": "cues"}
# what each request changes: source files it writes ([] = builds and exports, which only need the lock)
WRITES = {"/api/song": ["lyrics"], "/api/import/pro": ["lyrics"], "/api/import/text": ["lyrics"],
          "/api/import/link": ["lyrics"],
          "/api/pc/import": ["lyrics"], "/api/settings": ["settings", "custom"], "/api/arrangements": ["settings"], "/api/names": ["settings"],
          "/api/reference/upload": ["settings", "custom"], "/api/reference/delete": ["settings", "custom"], "/api/reference/convert": ["settings", "custom"], "/api/reference/from-set": ["settings", "custom"], "/api/key": ["settings"], "/api/tracks/add": ["custom"], "/api/tracks/use": ["custom"],
          "/api/tracks/role": ["custom"], "/api/tracks/delete": ["custom"], "/api/set-reference": ["settings"], "/api/sections": ["settings", "cues"], "/api/cues": ["cues"], "/api/cue-devices": [], "/api/cue-board": [], "/api/guide-count": ["settings"],
          "/api/custom": ["custom"], "/api/custom/take": ["custom"],
          "/api/sets/add": ["settings"], "/api/colors": ["settings"], "/api/build": [], "/api/arrangement/build": [], "/api/export": [], "/api/made": ["settings", "lyrics", "custom", "cues"], "/api/rehearsal/save": [], "/api/stems/save": []}
# requests whose answer is the whole song again (the page replaces what it had)
RELOADS = {"/api/sets/add", "/api/made", "/api/tracks/add", "/api/import/pro", "/api/import/text", "/api/import/link", "/api/pc/import", "/api/reference/upload",
           "/api/reference/delete"}


def revisions(song_folder: Path) -> dict:
    out = Path(song_folder) / si.OUTPUT_FOLDER
    return {k: shared.revision(out / f) for k, f in SOURCES.items()}


def cue_notes_in(log: str) -> str:
    """What a build said about cues that won't be sent, to follow its message."""
    from .cli import CUE_NOTE
    return "".join(f" {ln[len(CUE_NOTE):]}." for ln in log.splitlines() if ln.startswith(CUE_NOTE))


def make_handler(song_folder: Path):
    def song():
        return si.read_multitracks(song_folder)

    def cue_guide(s, extra=()) -> list:
        """Add cues from Config/Guide to Bridgework/Guide cues.wav for parts of the saved arrangements (and
        `extra` sequences) that the song's own Guide can't call out. Returns notes; [] if nothing changed."""
        seqs = [a.get("sequence") for a in si.load_settings(song_folder).get("arrangements") or []] + list(extra)
        try:
            return made_mod.ensure_cue_guide(s, config_for(song_folder), seqs)
        except (OSError, ValueError) as e:
            return [f"Guide: couldn't add cues from the cue folder ({e})"]

    locks = shared.Locks(Path(song_folder) / si.OUTPUT_FOLDER)
    mutex = threading.RLock()          # one save at a time for this song
    heard: set = set()                 # the song's stem files, as /audio has been asked for them
    seen: dict = {}                    # editor session -> {kind: revision it has}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):  # quiet
            pass

        def _session(self) -> str:
            return str(self.headers.get("X-Editor-Session") or "")[:64]

        def _send(self, code: int, body, kind="application/json"):
            after = getattr(self, "_after", None)
            if after is not None:           # a request that may have written files
                self._after = None
                path, pre = after
                sid = self._session()
                if code == 200 and sid:
                    now = revisions(song_folder)
                    if path in RELOADS:     # the page takes the whole song again
                        seen[sid] = now
                    else:                   # it has what it just wrote: every file it was in step with before the
                        have = seen.setdefault(sid, {})     # request and that the request then changed (a section
                        for k in SOURCES:                   # edit also rewrites the lyrics and custom tracks)
                            if k in WRITES.get(path, []) or have.get(k) == pre.get(k):
                                have[k] = now[k]
            data = body if isinstance(body, bytes) else json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            sid = self._session()
            if sid and sid in seen:
                self.send_header("X-Revs", json.dumps(seen[sid]))
            self.end_headers()
            self.wfile.write(data)

        def _baseline(self, sid: str) -> dict:
            """The revisions this editor session has: remembered here, or (after the
            app restarted) what the page says it has."""
            if sid in seen:
                return seen[sid]
            try:
                got = json.loads(self.headers.get("X-Revs") or "null")
            except ValueError:
                got = None
            if isinstance(got, dict):
                seen[sid] = {k: str(got.get(k) or "") for k in SOURCES}
                return seen[sid]
            return {}

        def _lock_api(self, path: str, body: dict):
            sid = self._session()
            if not sid:
                return self._send(400, {"error": "no editor session"})
            if path == "/api/lock/release":
                locks.release(sid)
                return self._send(200, {"ok": True})
            if body.get("check"):           # only look; nothing is written
                lock, other = locks.current(), locks.other(sid)
                now = revisions(song_folder)
                out = {"ok": other is None, "holder": shared.holder(other) if other else "", "changed": [],
                       "revs": now}
                if other is None:
                    # has another Mac saved this song since this window loaded it? (a late takeover)
                    base = self._baseline(sid)
                    out["changed"] = [SOURCE_LABELS[k] for k in SOURCES if base.get(k) and base[k] != now[k]]
                if lock and lock.get("session") == sid:
                    req = locks.pending_request(sid)
                    if req:
                        out["request"] = {"session": req["session"],
                                          "who": f"{req.get('person') or 'Someone'} on {req.get('mac') or 'another Mac'}"}
                    if lock.get("revs"):
                        out["handed_revs"], out["handed_by"] = lock["revs"], lock.get("handed_by") or ""
                else:
                    out.update(locks.asker_state(sid))
                return self._send(200, out)
            if body.get("ask"):
                locks.request(sid)
                return self._send(200, {"ok": True})
            if body.get("cancel"):
                locks.cancel_request(sid)
                return self._send(200, {"ok": True})
            if body.get("handover"):
                with mutex:                   # no save is half-done while the song changes hands
                    res = locks.hand_over(sid, str(body["handover"]), revisions(song_folder))
                return self._send(200 if res["ok"] else 409, res if res["ok"] else {"error": res["error"]})
            if body.get("decline"):
                return self._send(200, locks.decline(sid, str(body["decline"])))
            if body.get("force") and locks.other(sid) and not locks.asker_state(sid).get("can_force"):
                return self._send(409, {"error": "Ask to edit first. Take over is for when nobody answers."})
            res = locks.refresh(sid) if body.get("refresh") else locks.acquire(sid, bool(body.get("force")))
            out = {"ok": res["ok"], "holder": shared.holder(res["lock"]), "lock": res["lock"],
                   "heartbeat": shared.HEARTBEAT, "check": shared.CHECK}
            if res.get("took_over"):
                out["took_over"] = shared.holder(res["took_over"])
            return self._send(200, out)

        def do_GET(self):
            path = urllib.parse.urlsplit(self.path).path
            try:
                if path == "/":
                    return self._send(200, page(song_folder).encode(), "text/html; charset=utf-8")
                if path == "/api/song":
                    sid = self._session()
                    newer = [SOURCE_LABELS[k] for k, f in SOURCES.items()
                             if shared.newer(song_folder / si.OUTPUT_FOLDER / f)]
                    with mutex:
                        if locks.other(sid) is None and made_mod.set_click_stale(song_folder):
                            try:
                                made_mod.render_set_click(song_folder, config_for(song_folder))
                            except (OSError, ValueError, wave.Error):
                                pass
                        if locks.other(sid) is None and guide_choice.stale(song_folder):      # its set was saved again in Live
                            try:
                                guide_choice.write(song_folder, si.load_settings(song_folder)["guide_from"])
                                cue_guide(song())
                            except (OSError, ValueError, wave.Error):
                                pass
                        payload = song_payload(song(), write=locks.other(sid) is None and not newer)
                        if sid:
                            seen[sid] = revisions(song_folder)
                    payload["editing"] = None if not locks.other(sid) else shared.holder(locks.other(sid))
                    payload["newer"] = ("This song's " + " and ".join(newer) + " were saved by a newer version of "
                                        "Bridgework, so this Mac can show them but won't change them. Update this "
                                        "Mac (Settings > About & updates).") if newer else ""
                    return self._send(200, payload)
                if path == "/api/link/options":
                    from . import song_lyrics as sl
                    return self._send(200, sl.link_options(song_folder))
                if path == "/api/pc/sequences":
                    try:
                        return self._send(200, [{"name": n, "sequence": q} for n, q in pc_sequences(song())])
                    except (pc.NotSignedIn, ConnectionError) as e:
                        return self._send(400, {"error": str(e)})
                if path == "/favicon.ico":
                    return self._send(204, b"", "image/x-icon")
                if path == "/api/mix":                     # the mix window: the tracks, and what they play
                    return self._send(200, mix_view(song()))
                if path in ("/audio", "/audio/part"):
                    ask = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(self.path).query))
                    name = ask.get("file", "")
                    if name.startswith("ref:"):
                        refs = {"ref:" + str(f.relative_to(song_folder)): f for f in references(song_folder)}
                        f = refs.get(name)
                    elif name.startswith("set:"):       # a clip of a Live set's arrangement: any audio inside this song's folder
                        f = Path(os.path.normpath(song_folder / "MultiTracks" / name[4:]))
                        root = os.path.realpath(song_folder)
                        if f.suffix.lower() not in (".wav", ".aif", ".aiff", ".mp3", ".m4a", ".flac") or os.path.commonpath([root, os.path.realpath(f)]) != root:
                            f = None
                    elif name.startswith("custom:"):
                        rel = ct._safe_rel(song_folder, name[7:])
                        f = ct.folder(song_folder) / rel if rel else None
                    else:
                        if name not in heard:              # (kept: the mix window asks for every track every few seconds)
                            heard.update(st.file for st in song().stems)
                        f = Path(os.path.normpath(song_folder / "MultiTracks" / name)) \
                            if name in heard else None      # a project's audio: ../(C) …
                    if f is None or not f.is_file():
                        return self._send(404, {"error": "no such audio"})
                    if path == "/audio/part":              # a few seconds of it, for the mix window
                        try:
                            part = audio_part(f, float(ask.get("from") or 0), min(60.0, float(ask.get("for") or 0)))
                        except ValueError as e:
                            return self._send(415, {"error": f"{f.name}: {e}"})
                        return self._send(200, part, "audio/wav")
                    if f.suffix.lower() in (".aif", ".aiff"):
                        try:
                            return self._send(200, aiff_as_wav(f), "audio/wav")
                        except ValueError as e:
                            return self._send(415, {"error": f"{f.name}: {e}"})
                    kind = {".mp3": "audio/mpeg", ".m4a": "audio/mp4"}.get(f.suffix.lower(), "audio/wav")
                    return self._send(200, f.read_bytes(), kind)
                if path == "/api/peaks":
                    ask = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(self.path).query))
                    name, n = ask.get("file", ""), 8000 if ask.get("n") == "8000" else 400      # drawn large, or the whole song small
                    if name not in {st.file for st in song().stems}:
                        return self._send(404, {"error": "no such stem"})
                    f = Path(os.path.normpath(song_folder / "MultiTracks" / name))
                    return self._send(200, {"p": peaks(f, n, song_folder), "s": peaks_seconds(f, n)})
                if path == "/api/pc/arrangements":
                    return self._send(200, pc_arrangements(song()))
            except (pc.NotSignedIn, ConnectionError) as e:
                return self._send(400, {"error": str(e)})
            self._send(404, {"error": "not found"})

        def do_POST(self):
            path = urllib.parse.urlsplit(self.path).path
            if self.headers.get("Origin", "").split("//")[-1] not in ("", self.headers.get("Host")):
                return self._send(403, {"error": "refused"})
            if path in ("/api/lock", "/api/lock/release"):
                try:
                    body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
                except ValueError:
                    body = {}
                return self._lock_api(path, body if isinstance(body, dict) else {})
            if path not in WRITES:
                sid = self._session()
                if not sid:
                    return self._post(path)
                self._after = (path, revisions(song_folder))
                try:
                    return self._post(path)
                finally:
                    self._after = None
            sid = self._session()
            other = locks.other(sid)
            if other:
                return self._send(423, {"error": f"{shared.holder(other)} is editing this song, so nothing can "
                                                 "be changed here until they're done (or you take over).",
                                        "lock": shared.holder(other)})
            with mutex:
                base, now = self._baseline(sid), revisions(song_folder)
                for k in WRITES[path]:
                    if k in base and base[k] != now[k]:
                        return self._send(409, {"error": str(shared.Conflict(k, SOURCE_LABELS[k])),
                                                "conflict": k})
                if sid:
                    locks.acquire(sid)
                    seen.setdefault(sid, dict(now))
                self._after = (path, now)
                try:
                    return self._post(path)
                finally:
                    self._after = None

        def _post(self, path: str):
            if path == "/api/rehearsal/save":
                size = int(self.headers.get("Content-Length", 0))
                if not 0 < size <= 1 << 29:
                    return self._send(400, {"error": "That mix is empty or too big."})
                q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(self.path).query))
                try:
                    out = rehearsal.save_mix(song_folder, q.get("arr", ""), q.get("part", ""), q.get("kind", ""),
                                             q.get("format", "mp3"), self.rfile.read(size))
                except (ValueError, OSError, subprocess.SubprocessError) as e:
                    return self._send(400, {"error": str(e)})
                return self._send(200, {"file": out.name, "folder": str(out.parent),
                                        "rel": out.parent.relative_to(song_folder).as_posix()})
            if path == "/api/stems/save":
                size = int(self.headers.get("Content-Length", 0))
                if not 0 < size <= 1 << 30:
                    return self._send(400, {"error": "That track is empty or too big."})
                q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(self.path).query))
                try:
                    out = rehearsal.save_stem(song_folder, q.get("arr", ""), q.get("name", ""), self.rfile.read(size))
                except (ValueError, OSError) as e:
                    return self._send(400, {"error": str(e)})
                return self._send(200, {"file": out.name, "folder": str(out.parent),
                                        "rel": out.parent.relative_to(song_folder).as_posix()})
            if path == "/api/rehearsal/pitch":
                size = int(self.headers.get("Content-Length", 0))
                if not 0 < size <= 1 << 29:
                    return self._send(400, {"error": "That audio is empty or too big."})
                q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(self.path).query))
                try:
                    out = rehearsal.pitch(self.rfile.read(size), float(q.get("semitones", "")), q.get("vocal") == "1",
                                          fast=q.get("fast") == "1")
                except (ValueError, OSError, subprocess.SubprocessError) as ex:
                    return self._send(400, {"error": str(ex)})
                return self._send(200, out, "audio/wav")
            if path == "/api/custom/take":
                size = int(self.headers.get("Content-Length", 0))
                if not 0 < size <= 1 << 30:
                    return self._send(400, {"error": "That take is empty or too big."})
                q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(self.path).query))
                try:
                    start = float(q["start"])
                    spans = [(str(c), int(i)) for c, i in json.loads(q["cores"])]
                    data = ct.load(song_folder)
                    track = next(t for t in data["tracks"] if t["id"] == q["track"])
                    if q.get("full"):           # Complete: the whole song in one take, replacing the section takes
                        rel = ct.save_take(song_folder, track["id"], "Complete", self.rfile.read(size))
                        end = start + ct.take_beats(song_folder, rel, song().bpm)
                        track["full"] = {"file": rel, "start": start, "end": min(end, float(q.get("end") or end))}
                        track["takes"] = {}
                        return self._send(200, {"custom": custom_view(ct.save(song_folder, data))})
                    rel = ct.save_take(song_folder, track["id"], " + ".join(c for c, _ in spans), self.rfile.read(size))
                    for core, idx in spans:
                        track["takes"][core] = {"file": rel, "start": start, "section": idx}
                    return self._send(200, {"custom": custom_view(ct.save(song_folder, data))})
                except StopIteration:
                    return self._send(400, {"error": "Save the track first."})
                except (KeyError, ValueError, TypeError, OSError) as e:
                    return self._send(400, {"error": str(e)})
            if path == "/api/tracks/add":            # a harmony or instrument file, copied into Bridgework/Audio
                size = int(self.headers.get("Content-Length", 0))
                if not 0 < size <= 1 << 30:
                    return self._send(400, {"error": "That file is empty or too big."})
                q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(self.path).query))
                try:
                    out = save_reference(song_folder, q.get("name", ""), self.rfile.read(size), ADDED)
                except (ValueError, OSError) as e:
                    return self._send(400, {"error": str(e)})
                ct.add_file(song_folder, out.relative_to(song_folder).as_posix(), out.stem[:60], q.get("role", ""))
                return self._send(200, song_payload(song()))
            if path == "/api/reference/upload":
                size = int(self.headers.get("Content-Length", 0))
                if not 0 < size <= 1 << 30:
                    return self._send(400, {"error": "That file is empty or too big."})
                name = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(self.path).query)).get("name", "")
                try:
                    out = save_reference(song_folder, name, self.rfile.read(size))
                except (ValueError, OSError) as e:
                    return self._send(400, {"error": str(e)})
                old = ct.reference(song_folder)
                if old.get("file") and old["file"].startswith(si.OUTPUT_FOLDER + "/Reference/") and \
                        (song_folder / old["file"]).is_file():
                    try:
                        delete_reference(song_folder, old["file"])     # one reference per song
                    except (ValueError, OSError):
                        pass
                ct.set_reference(song_folder, {"file": out.relative_to(song_folder).as_posix(), "offset": 0.0,
                                               "in_set": out.suffix.lower() in si.IN_SET,
                                               "name": old.get("name") or "Reference", "aux": old.get("aux")})
                return self._send(200, song_payload(song()))
            try:
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
                s = song()
                if path == "/api/song":
                    blocks = [lt.Block(b["name"], list(b.get("lines", [])),
                                       {v: [str(x) for x in sl] for v, sl in {lt.DEFAULT: [], **(b.get("slides") or {})}.items()})
                              for b in body["blocks"]]
                    names = {b.name for b in blocks}
                    mapping = {str(k): (v if v in names else None) for k, v in body["mapping"].items()}
                    old = lt.load(s)
                    timing = body.get("timing") if isinstance(body.get("timing"), dict) else (old.timing if old else {})
                    clean = {"blocks": {str(k): {"offsets": [None if x is None else float(x) for x in (v.get("offsets") or [])],
                                                 "section": str(v.get("section", ""))}
                                        for k, v in (timing.get("blocks") or {}).items() if isinstance(v, dict)},
                             "slides": {str(k): [float(x) for x in v] for k, v in (timing.get("slides") or {}).items()},
                             "blank": {str(k): float(v) for k, v in (timing.get("blank") or {}).items()},
                             "extend": {str(k): float(v) for k, v in (timing.get("extend") or {}).items() if float(v or 0)},
                             "reference_offset": float(timing.get("reference_offset") or 0.0),
                             "read_ahead": float(timing.get("read_ahead") or 0.0)}
                    # cues a made layout keeps for a section of its own (when its slides don't start at chunks)
                    own = {}
                    for lay, per in (timing.get("own") or {}).items():
                        if not isinstance(per, dict) or lay == lt.DEFAULT or not any(lay in b.slides for b in blocks):
                            continue
                        for bn, o in per.items():
                            if bn in names and isinstance(o, dict) and isinstance(o.get("offsets"), list):
                                own.setdefault(str(lay), {})[str(bn)] = {
                                    "offsets": [None if x is None else float(x) for x in o["offsets"]],
                                    "section": str(o.get("section", ""))}
                    if own:
                        clean["own"] = own
                    # words sung again inside one section (an older copy of the app drops it: keep what's saved)
                    more = lt.clean_again(timing.get("again") if "again" in timing else (old.timing.get("again") if old else {}), mapping)
                    if more:
                        clean["again"] = more
                    # alternates (an older copy of the app doesn't send them: keep what's saved)
                    alts = lt.clean_alternates(body["alternates"] if "alternates" in body else (old.alternates if old else {}),
                                               {b.name: len(b.slides.get(lt.DEFAULT) or []) for b in blocks})
                    have = {(p, a["name"]) for p, xs in alts.items() for a in xs}
                    clean["alt_at"] = {str(k): str(v) for k, v in (timing.get("alt_at") or {}).items()
                                       if isinstance(v, str) and (mapping.get(str(k)), v) in have}
                    if not clean["alt_at"]:
                        del clean["alt_at"]
                    # the layout used unless a service picks another (Default when unset or gone)
                    dl = str(timing.get("default_layout") or "")
                    if dl and dl != lt.DEFAULT and any(dl in b.slides for b in blocks):
                        clean["default_layout"] = dl
                    # Spanish (an older copy of the app doesn't send it: keep what's saved)
                    sp = spanish_lyrics.clean(body["spanish"] if "spanish" in body else (old.spanish if old else {}))
                    lt.save(s, lt.LyricText(old.source if old else "typed", blocks, mapping, True, clean, alts, sp))
                    note = ""
                    try:                    # lyric timing goes straight into the song's set
                        from .cli import update_song_lyrics
                        target, why = update_song_lyrics(song_folder)
                        if target is not None:
                            note = f"lyric timing written into {target.name}"
                    except Exception as e:  # saving the lyrics still counts
                        note = f"couldn't update the song set: {e}"
                    return self._send(200, {"saved": True, "note": note})
                if path == "/api/cues":
                    return self._send(200, {"cues": cues.save(song_folder, body.get("cues"))})
                if path == "/api/cue-devices":   # shared by every song (Config)
                    return self._send(200, {"devices": cues.save_devices(song_folder, body.get("devices"))})
                if path == "/api/cue-board":     # a pedalboard's setlist file for a device ("text"), its place on the Helix, or gone
                    config, did = config_for(song_folder), str(body.get("device") or "")
                    if not any(d["id"] == did and d["type"] == "midi" for d in cues.devices(song_folder)):
                        raise ValueError("That device was removed.")
                    b = boards.load(config, did)
                    if "text" in body:
                        b = dict(boards.read(str(body["text"]), str(body.get("file") or "")), bank=(b or {}).get("bank"))
                    if "bank" in body and b:
                        b["bank"] = body["bank"]
                    boards.save(config, did, None if body.get("remove") else b)
                    return self._send(200, {"boards": cues.boards_for(song())})
                if path == "/api/reveal":        # the Files chip: open a folder the set plays from in Finder
                    rel = str(body.get("path") or "")
                    lib = next((d for d in song_folder.parents if d.name == "Library"), None)
                    target = (lib / rel[len("Library/"):]) if rel.startswith("Library/") and lib else song_folder / rel
                    target = target.resolve()
                    base = (lib or song_folder).resolve()
                    if target != base and base not in target.parents or not target.is_dir():
                        raise ValueError(f"{rel or 'That folder'} isn't a folder in the Library.")
                    if sys.platform == "darwin":
                        subprocess.run(["open", str(target)], check=False)
                        return self._send(200, {"message": ""})
                    return self._send(200, {"message": str(target)})
                if path == "/api/made":          # a song without tracks: its tempo, key and sections
                    from . import made
                    if not made.is_made(song_folder):
                        raise ValueError("This song has its MultiTracks download; its sections come from there.")
                    old, before = made.load(song_folder), song()
                    notes = made.update(song_folder, config_for(song_folder), body.get("song") or {})
                    moves = made.section_moves(old, made.load(song_folder))
                    broken = follow_made_moves(song_folder, moves, before) if moves else []
                    if broken:
                        notes.append("These arrangements need a look after that change: " + ", ".join(broken) + ".")
                    return self._send(200, {"notes": notes, "song": song_payload(song())})
                if path == "/api/settings":
                    cur = si.load_settings(song_folder)
                    routes = {str(k): si.canon_aux(v) for k, v in (body.get("routes") or {}).items()}
                    cur["routes"] = routes
                    ref = body.get("reference") or {}
                    refs = {str(f.relative_to(song_folder)) for f in references(song_folder)}
                    marks = si.clean_marks(ref.get("marks"))
                    offset = si.reference_map({"offset": ref.get("offset"), "marks": marks}, s.bpm)[0](0.0)
                    newref = ({"file": Path(ref["file"]).as_posix(), "offset": round(offset, 4),
                                         **({"marks": [list(m) for m in marks]} if marks else {}),
                                         **({"map": [list(m) for m in si.clean_ref_map(ref.get("map"))]}
                                            if si.clean_ref_map(ref.get("map")) else {}),
                                         **({"map_auto": clean_map_auto(ref.get("map_auto"))}
                                            if clean_map_auto(ref.get("map_auto")) and si.clean_ref_map(ref.get("map")) else {}),
                                         **({"length_ok": True} if ref.get("length_ok") else {}),
                                         "in_set": bool(ref.get("in_set", True)),
                                         "name": str(ref.get("name") or "Reference")[:60],
                                         "aux": si.canon_aux(ref.get("aux")),
                                         "key": ref["key"] if re.fullmatch(r"[A-G][b#]?m?", str(ref.get("key") or "")) else None}
                                        if ref.get("file") in refs else {})
                    cur.pop("reference", None)
                    if newref != ct.reference(song_folder):
                        ct.set_reference(song_folder, newref)
                    have = {x["id"]: x for x in ct.files(ct.load(song_folder))}
                    for ft in body.get("file_tracks") or []:
                        if not isinstance(ft, dict) or ft.get("id") not in have:
                            continue
                        marks = si.clean_marks(ft.get("marks"))
                        offset = si.reference_map({"offset": ft.get("offset"), "marks": marks}, s.bpm)[0](0.0)
                        m = si.clean_ref_map(ft.get("map"))
                        fields = {"offset": round(offset, 4), "marks": [list(x) for x in marks] or None,
                                  "map": [list(x) for x in m] or None,
                                  "map_auto": (clean_map_auto(ft.get("map_auto")) or None) if m else None,
                                  "in_set": bool(ft.get("in_set", True)), "aux": si.canon_aux(ft.get("aux")),
                                  "name": str(ft.get("name") or have[ft["id"]]["name"])[:60],
                                  "key": ft["key"] if re.fullmatch(r"[A-G][b#]?m?", str(ft.get("key") or "")) else ""}
                        if isinstance(ft.get("rehearsal"), str):
                            fields["rehearsal"] = ft["rehearsal"][:30]
                        ct.update(song_folder, ft["id"], fields)
                    if "mixes" in body:              # an older copy of the app doesn't send them: keep them
                        cur["mixes"], cur["default_mix"] = si.clean_mixes(body.get("mixes"), body.get("default_mix"))
                    if "rehearsal" in body:          # likewise
                        cur["rehearsal"] = rehearsal.clean_tags(body.get("rehearsal"))
                    si.save_settings(song_folder, cur)
                    return self._send(200, {"saved": True})
                if path == "/api/reference/convert":
                    msg = convert_reference(song_folder, str(body["file"]))
                    return self._send(200, {"message": msg, "song": song_payload(song())})
                if path == "/api/sections":
                    old_secs, old_cues = si.source_sections(s), cues.load(song_folder)
                    res = si.edit_sections(song_folder, body)
                    if old_cues:                  # the audio stays; its cues keep to their sections
                        cues.save(song_folder, cues.follow(old_cues, old_secs, si.source_sections(song()), res.get("map")))
                    broken = fix_section_references(song_folder, res, s)
                    from . import made
                    try:
                        gnotes = made.render_set_guide(song_folder, config_for(song_folder))   # the Guide follows the new names
                    except (OSError, ValueError, wave.Error) as e:
                        gnotes = [f"Guide: couldn't be remade ({e})"]
                    try:
                        gnotes += made.render_set_click(song_folder, config_for(song_folder))  # and Bridgework's click
                    except (OSError, ValueError, wave.Error) as e:
                        gnotes.append(f"Click: couldn't be remade ({e})")
                    cue_guide(song())             # the cue-folder cues follow the new Guide
                    return self._send(200, {"song": song_payload(song()), "broken": broken, "guide_notes": gnotes})
                if path == "/api/click-unit":           # a download: Bridgework's click, or "" for the download's own
                    from . import made
                    unit = str(body.get("unit") or "")
                    s0 = si._read_multitracks(song_folder)
                    if unit and unit not in made.click_units(*made.song_meter(s0)):
                        raise ValueError("The click can't count that in this song's meter.")
                    cur = si.load_settings(song_folder)
                    if unit:
                        cur["click_unit"] = unit
                    else:
                        cur.pop("click_unit", None)
                    si.save_settings(song_folder, cur)
                    gnotes = made.render_set_click(song_folder, config_for(song_folder))
                    return self._send(200, {"song": song_payload(song()), "guide_notes": gnotes})
                if path == "/api/guide-from":           # a download: the finished set's own Guide, or "" for the download's
                    gnotes = guide_choice.choose(song_folder, str(body.get("set") or ""))
                    cue_guide(song())             # the cue-folder cues follow the Guide in use
                    return self._send(200, {"song": song_payload(song()), "guide_notes": gnotes})
                if path == "/api/guide-count":
                    from . import made
                    cur = si.load_settings(song_folder)
                    cur["guide_full_count"] = bool(body.get("on"))
                    si.save_settings(song_folder, cur)
                    gnotes = made.render_set_guide(song_folder, config_for(song_folder))
                    cue_guide(song())
                    return self._send(200, {"song": song_payload(song()), "guide_notes": gnotes})
                if path == "/api/reference/from-set":
                    return self._send(200, {"message": use_set_mp3(song_folder), "song": song_payload(song())})
                if path == "/api/tracks/use":           # a file already in the song's folder, as a track
                    rel = Path(str(body.get("file") or "")).as_posix()
                    if rel not in {f.relative_to(song_folder).as_posix() for f in references(song_folder)}:
                        raise ValueError("That file isn't in the song's folder.")
                    if any(x.get("file") == rel for x in ct.load(song_folder)["tracks"]):
                        raise ValueError(f"{Path(rel).name} is already a track.")
                    ct.add_file(song_folder, rel, Path(rel).stem[:60], str(body.get("role") or ""))
                    return self._send(200, {"song": song_payload(song())})
                if path == "/api/tracks/role":
                    ct.set_role(song_folder, str(body.get("id") or ""), str(body.get("role") or ""))
                    return self._send(200, {"song": song_payload(song())})
                if path == "/api/tracks/delete":         # an added file goes to the Trash if Bridgework copied it in
                    gone = ct.remove(song_folder, str(body.get("id") or ""))
                    msg = ""
                    if gone and gone.get("file") and not any(x.get("file") == gone["file"] for x in ct.load(song_folder)["tracks"]):
                        try:
                            msg = delete_reference(song_folder, gone["file"])
                        except ValueError:
                            msg = f"{Path(gone['file']).name} stays in the song's folder."
                    return self._send(200, {"message": msg, "song": song_payload(song())})
                if path == "/api/set-reference":        # a Live set's reference, picked from its own tracks
                    from . import setaudio
                    rel = _safe_set(str(body.get("set") or ""))
                    track = str(body.get("track") or "").strip()
                    if not rel or not (song_folder / rel).is_file():
                        raise ValueError("That set isn't in the song's folder.")
                    if track and track not in setaudio.audio_track_names(song_folder, rel):
                        raise ValueError(f"{Path(rel).stem} has no audio track named {track}.")
                    cur = si.load_settings(song_folder)
                    picks = dict(cur.get("set_reference") or {})
                    if track:
                        picks[rel] = track
                    else:
                        picks.pop(rel, None)                 # back to finding it by name (Song, MP3, Reference)
                    if picks:
                        cur["set_reference"] = picks
                    else:
                        cur.pop("set_reference", None)
                    si.save_settings(song_folder, cur)
                    return self._send(200, {"song": song_payload(song())})
                if path == "/api/key":                  # the key corrected on the Song tab (not a song without tracks)
                    if made_mod.is_made(song_folder):
                        raise ValueError("A Bridgework song keeps its key with its sections.")
                    key = si.clean_song_key(body.get("key"))
                    if not key:
                        raise ValueError("Pick a key, e.g. Bb or F#m.")
                    cur = si.load_settings(song_folder)
                    if key == song().key_detected:
                        cur.pop("key", None)                 # back to what was read from the folder
                    else:
                        cur["key"] = key
                    si.save_settings(song_folder, cur)
                    return self._send(200, {"song": song_payload(song())})
                if path == "/api/reference/delete":
                    msg = delete_reference(song_folder, str(body["file"]))
                    return self._send(200, {"message": msg, "song": song_payload(song())})
                if path == "/api/rehearsal/plan":
                    seq = body.get("sequence")
                    if seq:
                        seq = clean_arrangements([{"name": "x", "sequence": seq}])[0]["sequence"]
                    out = rehearsal.custom_clips(song(), seq or None)
                    return self._send(200, {**out, "formats": rehearsal.formats(), "pitch": rehearsal.tool_status()["tools"]["rubberband"]})
                if path == "/api/custom":
                    files = [x for x in ct.load(song_folder)["tracks"] if x.get("file")]
                    sent = [x for x in ((body.get("custom") or {}).get("tracks") or []) if isinstance(x, dict) and not x.get("file")]
                    return self._send(200, {"custom": custom_view(ct.save(song_folder, {"tracks": files + sent}))})
                if path == "/api/names":                # the first-use names of a song made of Live projects
                    from . import setsong
                    setsong.set_names(song_folder, body.get("base"), {str(k): str(v) for k, v in (body.get("names") or {}).items()})
                    return self._send(200, {"song": song_payload(song())})
                if path == "/api/colors":               # a section name's own colour (all sections of that name)
                    from . import pro_build
                    key = pro_build.color_key(str(body.get("name") or ""))
                    c = body.get("color")
                    if not key:
                        raise ValueError("Which section?")
                    if c is not None and not (isinstance(c, str) and re.fullmatch(r"#[0-9A-Fa-f]{6}", c)):
                        raise ValueError("That isn't a colour.")
                    cur = si.load_settings(song_folder)
                    cols = {k: v for k, v in (cur.get("colors") or {}).items() if k != key}
                    if c:
                        cols[key] = c.upper()
                    if cols:
                        cur["colors"] = cols
                    else:
                        cur.pop("colors", None)
                    si.save_settings(song_folder, cur)
                    return self._send(200, {"colors": cols})
                if path == "/api/sets/pick":             # Arrangements › Add Ableton set: the Mac's file window
                    from . import tools
                    return self._send(200, tools.pick_file("set"))
                if path == "/api/sets/check":
                    from . import ableton_import
                    return self._send(200, ableton_import.check_set(song_folder, body.get("path")))
                if path == "/api/sets/add":
                    from . import ableton_import
                    r = ableton_import.add_set(song_folder, body.get("path"), str(body.get("name") or ""))
                    return self._send(200, dict(r, song=song_payload(song())))
                if path == "/api/arrangements":
                    cur = si.load_settings(song_folder)
                    cur["arrangements"] = clean_arrangements(body.get("arrangements"), song_folder.name)
                    si.save_settings(song_folder, cur)
                    cue_guide(s)                    # cues from Config/Guide for renamed parts
                    return self._send(200, {"saved": True, "arrangements": cur["arrangements"]})
                if path == "/api/arrangement/layout":
                    from . import arrange
                    seq = clean_arrangements([{"name": "x", "sequence": body.get("sequence") or []}])[0]["sequence"]
                    if locks.other(self._session()) is None:      # (only the Mac editing the song writes the cues)
                        with mutex:
                            before = s.cue_slots
                            cue_guide(s, [seq])
                            if made_mod.cue_slots_changed(song_folder, before):
                                s = song()
                    try:
                        out = arrangement_layout(s, seq)
                    except arrange.SectionNotFound as e:
                        out = {"error": str(e), "blocks": [], "cuts": 0, "beats": 0.0}
                    g = made_mod.guide_stem(s)
                    out["guide_file"] = g.file if g else None
                    return self._send(200, out)
                if path == "/api/arrangement/build":
                    from .cli import build_song
                    from . import arrange
                    if body.get("default"):         # the song as imported: straight through, named after its folder
                        a = {"name": None, "sequence": None}
                    else:
                        a = clean_arrangements([body], song_folder.name)[0]
                        if not a["sequence"]:
                            return self._send(400, {"error": "Add some sections first."})
                    template = template_for(song_folder)
                    if not template.exists():
                        return self._send(400, {"error": f"No template at {template}"})
                    cue_notes = cue_guide(s, [a["sequence"]] if a["sequence"] else [])
                    import contextlib
                    import io
                    log = io.StringIO()
                    try:
                        with contextlib.redirect_stdout(log):
                            out = build_song(song_folder, template, sequence=a["sequence"], arrangement=a["name"],
                                             show_stems=False, bpm=a.get("bpm"))
                    except arrange.SectionNotFound as e:
                        return self._send(400, {"error": str(e)})
                    return self._send(200, {"message": f"Built {out.name} in Bridgework." + cue_notes_in(log.getvalue()),
                                            "log": "".join(n + "\n" for n in cue_notes) + log.getvalue()})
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
                    return self._send(200, {"message": f"Built {out.name} in Bridgework." + cue_notes_in(log.getvalue()), "log": log.getvalue()})
                if path == "/api/export":
                    from . import pro_build
                    # the .pro mirrors the Arrangements tab: the song as imported, then each saved arrangement
                    seqs = [(a["name"], a["sequence"]) for a in (si.load_settings(song_folder).get("arrangements") or [])
                            if a.get("sequence")]
                    try:
                        out, notes = pro_build.export_song(s, song_folder.parent, seqs)
                    except OSError as e:                # no style file, a Drive file not there yet …
                        return self._send(400, {"error": str(e)})
                    msg = f"Saved {out.name} in Bridgework with arrangements: {song_folder.name}" + \
                          "".join(f", {n}" for n, _ in seqs) + " (each as 1L and 2L)."
                    if notes:
                        msg += " Skipped: " + "; ".join(notes)
                    return self._send(200, {"message": msg})
                if path == "/api/spanish/match":       # a published Spanish song laid over the English (not saved)
                    cur = _text_from_body(body.get("text") or {}, lt.load(s))
                    if body.get("pdf"):
                        found = spanish_lyrics.blocks_from_text(spanish_lyrics.pdf_text(base64.b64decode(body["pdf"])))
                    elif body.get("data"):
                        found = spanish_lyrics.blocks_from_pro(base64.b64decode(body["data"]))
                    elif body.get("pc"):              # a Planning Center arrangement's lyrics (read only)
                        a = pc.Client().get(f"/songs/{int(body['pc']['song_id'])}/arrangements/{int(body['pc']['id'])}")
                        found = spanish_lyrics.blocks_from_text(a["data"]["attributes"].get("lyrics") or "")
                    else:
                        found = spanish_lyrics.blocks_from_text(str(body.get("words") or ""))
                    if not found:
                        return self._send(400, {"error": "No words found in that."})
                    if body.get("meaning") and not body.get("back"):     # the page back-translates these, then asks again
                        lines = []
                        for b, _o in found:
                            lines += [l.strip() for l in b.lines if l.strip() and l.strip() not in lines]
                        return self._send(200, {"need": lines})
                    back = {str(k): str(v) for k, v in (body.get("back") or {}).items()} or None
                    m = spanish_lyrics.match_published(cur, found, back)
                    return self._send(200, dict(m, spanish=spanish_lyrics.apply_match(
                        cur, m, "Published: " + (str(body.get("name") or "pasted")), bool(body.get("keep", True)))))
                if path == "/api/spanish/pc":          # Planning Center songs to take Spanish from (read only)
                    return self._send(200, pc_arrangements(s, str(body.get("q") or "").strip() or None))
                if path == "/api/spanish/translate":   # the slides with no Spanish, on this Mac's model (tools' job)
                    from . import tools
                    return self._send(200, tools.translate_start({"lines": body.get("lines") or [], "known": body.get("known") or {},
                                                                  "path": str(song_folder), "direction": body.get("direction") or ""}))
                if path == "/api/spanish/progress":
                    from . import tools
                    return self._send(200, tools.translate_progress({}))
                if path == "/api/spanish/review":      # a sheet beside the song for a Spanish speaker to check
                    cur = _text_from_body(body.get("text") or {}, lt.load(s))
                    out = song_folder / si.OUTPUT_FOLDER / f"{s.title} Español review.csv"
                    out.parent.mkdir(parents=True, exist_ok=True)
                    out.write_text(spanish_lyrics.review_csv(cur), encoding="utf-8")
                    if sys.platform == "darwin":
                        subprocess.run(["open", "-R", str(out)], check=False)
                    return self._send(200, {"wrote": str(out), "name": out.name})
                if path == "/api/spanish/checked":     # the sheet read back (not saved)
                    cur = _text_from_body(body.get("text") or {}, lt.load(s))
                    sp, changed, checked = spanish_lyrics.read_review(cur, str(body.get("csv") or ""), str(body.get("by") or "").strip(), s.title)
                    return self._send(200, {"spanish": sp, "changed": changed, "checked": checked})
                if path == "/api/import/pro":
                    from .propresenter import parse_presentation
                    pres = parse_presentation(base64.b64decode(body["data"]))
                    blocks = lt.from_presentation(pres)
                    if not blocks:
                        return self._send(400, {"error": "No lyrics found in that ProPresenter file."})
                    lt.save(s, lt.import_blocks(s, blocks, f"ProPresenter: {body.get('name', pres.name)}", True))
                    return self._send(200, song_payload(s))
                if path == "/api/import/link":     # a finished set's lyrics MIDI track + a .pro, picked by hand
                    from . import song_lyrics as sl, existing_lyrics
                    from .propresenter import read_presentation
                    v = sl.link_version(s, str(body["set"]), str(body["track"]), str(body["pro"]),
                                        str(body.get("arrangement") or ""))
                    pres = read_presentation(song_folder / v.pro)
                    lt.save(s, existing_lyrics.text_from_version(s, v, pres, v.source))
                    out = song_payload(s)
                    out["note"] = f"Linked {body['track']} to {v.pro} ({v.score:.0%} of the cues line up with the sections)."
                    return self._send(200, out)
                if path == "/api/import/text":
                    blocks = lt.parse_lyrics(str(body["text"]))
                    if not blocks:
                        return self._send(400, {"error": "No lyrics found in that text."})
                    text = lt.import_blocks(s, blocks, ("Pasted from the clipboard" if body.get("name") == "clipboard" else f"Text file: {body.get('name', 'pasted')}"), True)
                    lt.save(s, text)
                    out = song_payload(s)
                    out["note"] = lt.link_report(s, text)
                    return self._send(200, out)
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
    if not si.is_song(song_folder):
        raise SystemExit(f"{song_folder} isn't a song folder (no MultiTrack.als, and no set beside a MultiTracks folder)")
    server = ThreadingHTTPServer(("127.0.0.1", port), make_handler(song_folder))
    url = f"http://127.0.0.1:{server.server_address[1]}/"
    print(f"Song editor · Lyrics: {url}  (Ctrl-C to stop)")
    if open_browser:
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


def page(song_folder: Path) -> str:
    """The editor's page, with this Mac's theme and the church's section colours."""
    from .app import load_config
    from .pro_build import section_colors
    cfg = paths.read_settings(paths.config_for_song(song_folder).parent)
    return themes.dress(PAGE, "editor", load_config().get("theme"), section_colors(cfg))


PAGE_FOLDER = Path(__file__).parent / "editor_page"
# The page's code, joined in this order into one script (later files use what earlier ones set up, so the order
# matters). They share one scope: a name is only declared once across all of them.
PAGE_JS = (
    "page",                  # what everything else uses: the song (S), layouts, $() to make elements, load
    "import-lyrics",         # Import lyrics: Planning Center, a .pro, the clipboard, a finished set
    "lyric-slides",          # undo on the Lyrics tab, slide tiles and rows, sections that open and close
    "lyric-alternates",      # alternate lyrics for a section
    "top-bar",               # the tabs and their marks, the menus, Save & build, draw
    "lyric-timing",          # tapping: playing the stems, recording, filling in, which section comes next
    "lyric-selection",       # selecting slides in bulk, moving cues, the song strip and slide bar
    "lyric-sections",        # which slides belong to which section, the tap bar
    "espanol",               # the Español translation and layout
    "lyrics-tab",            # made layouts, and the Lyrics tab itself
    "cues-tab",              # MIDI and OSC cues: the picture, the list, the devices
    "playback",              # playing on the Song, Tracks and Stem Mix tabs; undo there; what the editor is busy with
    "reference",             # where the reference sits against the song, its waveforms and key
    "section-match",         # Find sections: matching the song's sections to a recording
    "reference-file",        # the reference's tempo and key, and picking, adding or deleting its file
    "line-up",               # Line up by listening, and saving section changes
    "song-tab",              # the Song tab's cards, dragging sections, the space bar, section colors
    "section-sheet",         # the section sheet: sections typed like lines
    "song-waveform",         # the waveform under the section blocks
    "reference-card",        # each set's reference, and the Reference card
    "section-map",           # where each section is in your file; the song's build
    "stem-mix",              # the Stem Mix tab and mixes
    "rehearsal-tracks",      # Export: rehearsal tracks and stems
    "bridgework-song",       # a song without tracks: tempo, key, sections; the play buttons
    "arrangements",          # arrangements: the list, undo, saving, editing blocks
    "borrow-bars",           # arrangements: some bars of a part playing other bars of the song
    "add-section",           # arrangements: the + between two parts, and its chooser
    "arrangement-playback",  # playing an arrangement
    "arrangements-tab",      # the Arrangements tab itself, dragging blocks
    "recorded-tracks",       # tracks recorded here
    "tracks-tab",            # the Tracks tab's list of files and recordings
    "saving",                # saving, and what the page was opened with (?tab=, ?arr= ...)
    "editing-lock",          # who's editing the song, handing it over; starts the page
)


def _read_page() -> str:
    """page.html with the styles and every script put in."""
    def read(name: str) -> str:
        return (PAGE_FOLDER / name).read_text(encoding="utf-8")
    return read("page.html").replace("__EDITOR_CSS__", read("editor.css"), 1) \
        .replace("__EDITOR_JS__", "".join(read(f"{n}.js") for n in PAGE_JS), 1)


PAGE = _read_page()
