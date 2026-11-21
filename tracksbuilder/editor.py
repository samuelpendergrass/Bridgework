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


def song_payload(song: si.Song) -> dict:
    text = lt.load(song)
    secs = [{"index": i, "name": n, "bar": a / song.numerator + 1, "bars": (b - a) / song.numerator,
             "start": a, "end": b}
            for i, (n, a, b) in enumerate(si.source_sections(song)) if not si.is_count_in(n)]
    stems = [{"name": f"Reference: {f.stem}", "file": "ref:" + str(f.relative_to(song.folder)), "reference": True}
             for f in references(Path(song.folder))]
    stems += [{"name": st.name, "file": st.file} for st in song.stems]
    return {"title": song.title, "key": song.key, "bpm": song.bpm, "numerator": song.numerator,
            "length": song.length, "sections": secs, "stems": stems,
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
                    return self._send(200, PAGE.encode(), "text/html; charset=utf-8")
                if path == "/api/song":
                    return self._send(200, song_payload(song()))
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
                    kind = {".mp3": "audio/mpeg", ".m4a": "audio/mp4", ".aif": "audio/aiff",
                            ".aiff": "audio/aiff"}.get(f.suffix.lower(), "audio/wav")
                    return self._send(200, f.read_bytes(), kind)
                if path == "/api/pc/arrangements":
                    return self._send(200, pc_arrangements(song()))
            except (pc.NotSignedIn, ConnectionError) as e:
                return self._send(400, {"error": str(e)})
            self._send(404, {"error": "not found"})

        def do_POST(self):
            path = urllib.parse.urlsplit(self.path).path
            if self.headers.get("Origin", "").split("//")[-1] not in ("", self.headers.get("Host")):
                return self._send(403, {"error": "refused"})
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
                    clean = {"blocks": {str(k): {"offsets": [float(x) for x in (v.get("offsets") or [])],
                                                 "section": str(v.get("section", ""))}
                                        for k, v in (timing.get("blocks") or {}).items() if isinstance(v, dict)},
                             "slides": {str(k): [float(x) for x in v] for k, v in (timing.get("slides") or {}).items()},
                             "blank": {str(k): float(v) for k, v in (timing.get("blank") or {}).items()},
                             "reference_offset": float(timing.get("reference_offset") or 0.0),
                             "read_ahead": float(timing.get("read_ahead") or 0.0)}
                    lt.save(s, lt.LyricText(old.source if old else "typed", blocks, mapping, True, clean))
                    return self._send(200, {"saved": True})
                if path == "/api/export":
                    from . import pro_build
                    try:
                        seqs, note = pc_sequences(s), ""
                    except (pc.NotSignedIn, ConnectionError) as e:
                        seqs, note = [], f" (Planning Center arrangements left out: {e})"
                    out, notes = pro_build.export_song(s, song_folder.parent, seqs)
                    msg = f"Saved {out.name} in Tracks Builder with arrangements: Song" + \
                          "".join(f", {n}" for n, _ in seqs) + " (each in 1 Line and 2 Line)." + note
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


PAGE = r"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>Tracks Builder · Lyrics</title>
<style>
:root{--bg:#121417;--panel:#1b1e22;--panel2:#22262b;--line:#2d3238;--text:#ecebe7;--dim:#8b9097;--accent:#e0a84f}
*{box-sizing:border-box}body{margin:0;font:14px/1.4 -apple-system,BlinkMacSystemFont,"Helvetica Neue",sans-serif;background:var(--bg);color:var(--text);display:flex;height:100vh}
main{flex:1;overflow:auto;padding:20px 28px 60px;max-width:1500px;margin:0 auto}
.crumb{font-size:11px;letter-spacing:.1em;text-transform:uppercase;color:var(--dim)}
.tabs{display:flex;gap:4px;margin:4px 0 14px;border-bottom:1px solid var(--line)}
.tabs span{padding:8px 12px;color:#5d6269;font-size:13px;border-bottom:2px solid transparent}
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
.shead select{margin-left:auto;background:var(--bg);color:var(--text);border:1px solid var(--line);border-radius:7px;padding:4px 6px;font:inherit;max-width:220px}
.repeat{color:var(--dim);font-size:12px;margin-left:4px}
.tiles{display:flex;flex-wrap:wrap;gap:10px}
.tile{position:relative;width:170px;aspect-ratio:16/9;background:#0b0c0e;border:1px solid var(--line);border-radius:10px;display:flex;align-items:center;justify-content:center;padding:18px 10px 10px}
.tile:focus-within{border-color:var(--accent);box-shadow:0 0 0 2px rgba(224,168,79,.25)}
.tile .n{position:absolute;top:5px;left:8px;font-size:10px;color:var(--dim);font-variant-numeric:tabular-nums}
.tile .x{position:absolute;top:3px;right:5px;border:0;background:none;color:var(--dim);padding:0 4px;font-size:13px;display:none}
.tile:hover .x{display:block}.tile .x:hover{color:var(--text)}

.add{width:60px;aspect-ratio:auto;align-self:stretch;min-height:60px;border:1px dashed var(--line);border-radius:10px;background:none;color:var(--dim);font-size:20px}
.add:hover{color:var(--text);border-color:var(--dim)}
.empty{color:var(--dim);padding:40px 0}
.tapbar{display:flex;align-items:center;gap:10px;background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:10px 12px}
.tapbar .pos{font:600 22px/1 ui-monospace,Menlo,monospace;min-width:90px;color:var(--accent)}
.lbl{color:var(--dim);font-size:12px}.num{width:80px;background:var(--bg);color:var(--text);border:1px solid var(--line);border-radius:6px;padding:5px 7px;font:inherit}.stems{display:flex;flex-wrap:wrap;gap:6px 14px;margin-bottom:12px}
.stems label{display:flex;gap:5px;align-items:center;font-size:13px;color:var(--dim)}.stems label.ref{color:var(--accent);font-weight:600}
.taprows{background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:6px 0;max-height:calc(100vh - 330px);overflow:auto}
.tsec{display:flex;align-items:center;gap:10px;padding:10px 14px 4px}.tsec small{color:var(--dim)}.tsec .tdone{color:#6cc070;font-size:12px}
.tsec button{margin-left:auto;padding:3px 9px;font-size:12px}.tsec .dot{width:9px;height:9px}
.tsec select.occ{background:var(--bg);color:var(--text);border:1px solid var(--line);border-radius:6px;padding:2px 4px;font-size:12px}
.trow{display:flex;gap:14px;padding:5px 14px;cursor:pointer;border-left:3px solid transparent}
.trow.cur{background:#3a2f1c;border-left-color:var(--accent)}.trow.sel{background:#262c35;border-left-color:#7aa7e0}.trow{cursor:pointer}.trow.next{border-left-color:#5b4a2a}
.recall{background:#b8322e;border-color:#b8322e;color:#fff;font-weight:600}.recbtn{color:#e46a65}
.trow .tt{width:60px;color:var(--dim);font:13px ui-monospace,Menlo,monospace}.trow.cur .tt{color:var(--accent)}
.trow.tblank .tx{color:var(--dim);font-style:italic}.none{color:var(--dim);font-size:12px;padding:2px 0}
.pair{display:grid;grid-template-columns:minmax(0,1fr) 400px;gap:18px;align-items:start}
.group.unused{opacity:.75}.shead .gname{background:transparent;border:0;color:var(--accent);font-family:inherit;font-weight:600;font-size:12px;letter-spacing:.1em;padding:2px 0;width:200px}
.shead .del{margin-left:auto;padding:3px 9px;font-size:12px;color:var(--dim)}
.strip{display:flex;flex-wrap:wrap;gap:8px;margin-bottom:8px}
.chip{background:var(--panel);border:1px solid var(--line);border-left-width:4px;border-radius:10px;padding:7px 9px;min-width:118px}
.chip.blank{opacity:.7}.chip .cn{font-weight:600;font-size:13px}
.chip .cb{color:var(--dim);font-size:11px;margin:1px 0 5px}.chip select{width:100%;font-size:12px;padding:2px 4px;background:var(--bg);color:var(--text);border:1px solid var(--line);border-radius:6px}
.tile .txt{white-space:pre-wrap;text-align:center;color:#fff;font-weight:600;font-size:12.5px;line-height:1.35;overflow:hidden;max-height:100%}
.tile{cursor:pointer}.tile.sel{border-color:var(--accent);box-shadow:0 0 0 2px rgba(224,168,79,.25)}
.rows{background:var(--bg);border:1px solid var(--line);border-radius:10px;padding:6px 0}
.rows .bh{display:flex;align-items:center;gap:8px;padding:10px 14px 4px;font-size:11px;letter-spacing:.1em;color:var(--accent);font-weight:600}
.rows .bh .dot{width:8px;height:8px}
.rows .r{display:flex;gap:8px;padding:2px 14px 2px 10px;align-items:flex-start}
.rows .r .n{width:20px;text-align:right;color:var(--dim);font-size:11px;padding-top:6px;font-variant-numeric:tabular-nums}
.rows .r textarea{flex:1;background:var(--panel2);color:var(--text);border:1px solid transparent;border-radius:6px;padding:5px 8px;font:inherit;font-size:13px;resize:none;overflow:hidden}
.rows .r textarea:focus{outline:0;border-color:var(--accent)}
.rows .r:hover textarea{border-color:var(--line)}
.rows .addrow{margin:4px 0 0 38px;padding:2px 8px;font-size:12px;color:var(--dim);background:none;border:0}
h3{font-size:12px;letter-spacing:.1em;text-transform:uppercase;color:var(--dim);margin:26px 0 10px}
</style></head><body>
<main id="main"><p class="empty">Loading…</p></main>
<script>
let S=null, ver="1 Line", dirty=false, pcList=null, pcMsg="";
const $=(t,a={},...k)=>{const e=document.createElement(t);for(const[x,y]of Object.entries(a)){if(x.startsWith("on"))e[x]=y;else if(x==="text")e.textContent=y;else if(x==="value")e.value=y;else e.setAttribute(x,y)}k.forEach(c=>c!==""&&c!=null&&e.append(c));return e};
const sep=()=>ver==="2 Line"?"\n":" ";
function hue(name){let h=0;for(const c of name.replace(/\s*\d+$/,""))h=(h*31+c.charCodeAt(0))%360;return `hsl(${h} 55% 58%)`}
function block(n){return S.text.blocks.find(b=>b.name===n)}
async function load(){S=await (await fetch("/api/song")).json();dirty=false;draw()}
async function pcFind(){pcList=[];pcMsg="Looking in Planning Center…";draw();
 const r=await fetch("/api/pc/arrangements");const j=await r.json();if(!r.ok){pcMsg=j.error;pcList=[];draw();return}
 pcList=j;pcMsg=j.length?"":"No song with this title in Planning Center.";draw()}
async function pcImport(a){if(S.text&&!confirm("Replace this song's lyrics with the "+a.name+" arrangement from Planning Center? Your edits will be lost."))return;
 const r=await fetch("/api/pc/import",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(a)});const j=await r.json();
 if(!r.ok){pcMsg=j.error;draw();return}S=j;pcList=null;pcMsg="";dirty=false;draw();document.getElementById("status").textContent="Imported from Planning Center"}
function importMenu(){const wrap=$("div",{class:"menu"});
 const pick=(accept,handler)=>{const f=$("input",{type:"file",accept,style:"display:none"});f.onchange=()=>{if(f.files[0])handler(f.files[0])};document.body.append(f);f.click()};
 const items=$("div",{class:"items"},
  $("button",{onclick:()=>{wrap.classList.remove("open");pcFind()}},"From Planning Center…"),
  $("button",{onclick:()=>{wrap.classList.remove("open");pick(".pro",fromPro)}},"From a ProPresenter file (.pro)…"),
  $("button",{onclick:()=>{wrap.classList.remove("open");pick(".txt,.text,.md,text/plain",fromText)}},"From a text file…"));
 wrap.append($("button",{onclick:e=>{e.stopPropagation();wrap.classList.toggle("open")}},"Import lyrics ▾"),items);return wrap}
document.addEventListener("click",()=>document.querySelectorAll(".menu.open").forEach(m=>m.classList.remove("open")));
async function importFile(url,payload){if(S.text&&!confirm("Replace this song's lyrics with the imported ones? Your edits will be lost."))return;
 const r=await fetch(url,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(payload)});const j=await r.json();
 if(!r.ok){alert(j.error);return}S=j;pcList=null;dirty=false;draw();document.getElementById("status").textContent="Imported"}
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
function mark(){dirty=true;const st=document.getElementById("status");if(st)st.textContent="Unsaved changes"}
function focusTile(bname,i,pos){requestAnimationFrame(()=>{const t=document.querySelector(`.rows textarea[data-b="${CSS.escape(bname)}"][data-i="${i}"]`);if(t){t.focus();t.setSelectionRange(pos,pos);t.scrollIntoView({block:"nearest"})}})}
function sel(bname,i){document.querySelectorAll(".tile.sel").forEach(t=>t.classList.remove("sel"));
 document.querySelectorAll(`.tile[data-b="${CSS.escape(bname)}"][data-i="${i}"]`).forEach(t=>t.classList.add("sel"))}
function tile(b,i){const sl=b.slides[ver];
 const t=$("div",{class:"tile","data-b":b.name,"data-i":i,onclick:()=>focusTile(b.name,i,(sl[i]||"").length)},
  $("span",{class:"n",text:i+1}),$("div",{class:"txt",text:sl[i]}));return t}
function editorRow(b,i){const sl=b.slides[ver];
 const ta=$("textarea",{"data-b":b.name,"data-i":i,rows:1,value:sl[i],spellcheck:"false"});
 const fit=()=>{ta.style.height="auto";ta.style.height=ta.scrollHeight+"px"};requestAnimationFrame(fit);
 ta.onfocus=()=>sel(b.name,i);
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
 return $("div",{class:"r"},$("span",{class:"n",text:i+1}),ta)}
function groupBox(b,used){b.slides[ver]=b.slides[ver]||[];const sl=b.slides[ver];
 const tiles=$("div",{class:"tiles"});sl.forEach((_,i)=>tiles.append(tile(b,i)));
 if(!sl.length)tiles.append($("div",{class:"none",text:"No slides"}));
 const rows=$("div",{class:"rows"});sl.forEach((_,i)=>rows.append(editorRow(b,i)));
 rows.append($("button",{class:"addrow",onclick:()=>{sl.push("");mark();draw();focusTile(b.name,sl.length-1,0)}},"+ slide"));
 const name=$("input",{class:"gname",value:b.name,onchange:e=>{const old=b.name,n=e.target.value.trim();if(!n||block(n)){e.target.value=old;return}
  b.name=n;for(const k in S.text.mapping)if(S.text.mapping[k]===old)S.text.mapping[k]=n;mark();draw()}});
 return $("div",{class:"section group"+(used?"":" unused")},
  $("div",{class:"shead"},$("span",{class:"dot",style:`background:${hue(b.name)}`}),name,
   $("small",{text:used?"":"not matched to a section yet"}),
   $("button",{class:"del",title:"Delete these lyrics",onclick:()=>{if(!confirm("Delete "+b.name+"?"))return;S.text.blocks=S.text.blocks.filter(x=>x!==b);
    for(const k in S.text.mapping)if(S.text.mapping[k]===b.name)S.text.mapping[k]=null;mark();draw()}},"Delete")),
  $("div",{class:"pair"},tiles,rows))}
function draw(){const m=document.getElementById("main");const y=m.scrollTop;m.innerHTML="";
 m.append($("div",{class:"crumb",text:"Song editor"}));
 m.append($("header",{},$("h2",{text:S.title}),
  $("div",{class:"seg"},...["1 Line","2 Line"].map(v=>$("button",{class:v===ver?"on":"",onclick:()=>{ver=v;draw()}},v))),
  importMenu(),$("button",{onclick:exportPro,title:"Write this song's ProPresenter file (1 Line and 2 Line) into its Tracks Builder folder"},"Export to ProPresenter"),
  $("span",{class:"status",id:"status",text:dirty?"Unsaved changes":""}),$("button",{class:"primary",onclick:save},"Save")));
 m.append($("div",{class:"tabs"},$("span",{text:"Stems & routing"}),$("span",{text:"Arrange"}),$("span",{class:"on",text:"Lyrics"}),$("span",{text:"Custom tracks"})));
 if(pcList!==null)m.append(pcPanel());
 if(!S.text){m.append($("p",{class:"empty",text:"No lyrics yet. Use Import from Planning Center to bring in this song's lyrics."}));return}
 m.append($("div",{class:"seg",style:"margin-bottom:12px"},...[["edit","Edit slides"],["tap","Tap timing"]].map(([k,l])=>$("button",{class:mode===k?"on":"",onclick:()=>{if(k!==mode){stop();mode=k;draw()}}},l))));
 if(mode==="tap"){drawTap(m);return}
 if(S.text.source)m.append($("p",{class:"hint",style:"margin-bottom:4px",text:"From "+S.text.source+(S.text.edited?" · edited":"")}));
 const counts={};Object.values(S.text.mapping).forEach(v=>{if(v)counts[v]=(counts[v]||0)+1});
 const order=[];S.sections.forEach(s=>{const b=block(S.text.mapping[s.index]);if(b&&!order.includes(b))order.push(b)});
 S.text.blocks.forEach(b=>{if(!order.includes(b))order.push(b)});
 const hint=$("p",{class:"hint"});hint.innerHTML=`Editing the <b>${ver}</b> slides. <kbd>⌥ Option</kbd> + <kbd>Return</kbd> splits at the cursor · <kbd>Backspace</kbd> at the start of a slide joins it to the one above (in an empty slide it removes it) · click a slide to edit it. Each arrangement builds its slides from these sections.`;
 m.append($("h3",{text:"Lyrics"}),hint);
 order.forEach(b=>m.append(groupBox(b,counts[b.name]||0)));
 m.append($("button",{style:"margin-top:4px",onclick:()=>{const n=(prompt("Name for the new section (e.g. TAG)")||"").trim();if(!n||block(n))return;
  S.text.blocks.push({name:n,lines:[],slides:{"1 Line":[""],"2 Line":[""]}});mark();draw();focusTile(n,0,0)}},"+ New section"));
 if(ver==="2 Line")m.append($("button",{style:"margin:4px 0 0 8px",title:"Rebuild every 2-line slide by pairing the 1-line slides",onclick:()=>{if(!confirm("Replace all 2-line slides with pairs of the 1-line slides?"))return;
  S.text.blocks.forEach(b=>{const one=b.slides["1 Line"]||[];b.slides["2 Line"]=[];for(let i=0;i<one.length;i+=2)b.slides["2 Line"].push(one.slice(i,i+2).join("\n"))});mark();draw()}},"Rebuild 2 Line from 1 Line"));
 m.scrollTop=y}
// ---- tap timing --------------------------------------------------------------
let mode="edit", Q=null, taps=null, selTap=-1, ptr=0, AC=null, chosen=null, playing=null, posBeats=0, mix=null, mixKey="", refBuf={}, out=null;
let occ={};   // lyric section -> index (into its occurrences) of the one being tapped
function coreList(){const order=[];S.sections.forEach(s=>{const n=S.text.mapping[s.index];const b=block(n);
  if(b&&(b.slides["1 Line"]||[]).some(t=>t.trim())&&!order.includes(b))order.push(b)});return order}
function occurrences(b){return S.sections.filter(s=>S.text.mapping[s.index]===b.name)}
function occOf(b){const o=occurrences(b);return o[Math.min(occ[b.name]||0,o.length-1)]}
function tapEntries(){const out=[];coreList().forEach(b=>{const sec=occOf(b);
  (b.slides["1 Line"]||[]).filter(t=>t.trim()).forEach((t,k)=>out.push({b,sec,k,text:t,key:b.name+":"+k}))});return out}
function loadTaps(){taps={};const bt=(S.text.timing||{}).blocks||{};
 coreList().forEach(b=>{const t=bt[b.name];if(!t)return;const o=occurrences(b);const i=Math.max(0,o.findIndex(s=>String(s.index)===String(t.section)));
  occ[b.name]=i;const sec=o[i];(t.offsets||[]).forEach((x,k)=>taps[b.name+":"+k]=sec.start+x)})}
function storeTaps(){const blocks={};const E=tapEntries();
 coreList().forEach(b=>{const mine=E.filter(e=>e.b===b);if(mine.length&&mine.every(e=>taps[e.key]!=null)){const sec=occOf(b);
  blocks[b.name]={offsets:mine.map(e=>taps[e.key]-sec.start),section:String(sec.index)}}});
 S.text.timing={blocks,slides:{},blank:{},reference_offset:refOff(),read_ahead:readAhead()}}
function readAhead(){return (S.text.timing&&S.text.timing.read_ahead)||0}
function refOff(){return (S.text.timing&&S.text.timing.reference_offset)||0}
const fmt=b=>{if(b==null)return"—";const n=S.numerator||4,bar=Math.floor(b/n)+1,beat=b-(bar-1)*n;return bar+"."+(Math.floor(beat)+1)+(beat%1?"½":"")};
function beatsNow(){if(!playing)return posBeats;const t=playing.offset+(AC.currentTime-playing.at)-(AC.outputLatency||0);return Math.max(0,t*S.bpm/60)}
// Stems are summed into one buffer as they load (32 stems would not fit in memory
// one by one); the reference recording stays separate so it can be offset.
async function decode(f){const r=await fetch("/audio?file="+encodeURIComponent(f));return AC.decodeAudioData(await r.arrayBuffer())}
async function loadAudio(){if(!AC){AC=new (window.AudioContext||window.webkitAudioContext)();
  const comp=AC.createDynamicsCompressor();comp.threshold.value=-6;comp.ratio.value=8;out=AC.createGain();out.connect(comp);comp.connect(AC.destination)}
 const st=document.getElementById("tapstatus");const stems=chosen.filter(f=>!f.startsWith("ref:")).sort();const key=stems.join("|");
 if(key!==mixKey){mix=null;mixKey="";let n=0;
  for(const f of stems){n++;st.textContent=`Loading stems ${n} of ${stems.length}…`;const buf=await decode(f);
   if(!mix)mix=AC.createBuffer(2,buf.length,buf.sampleRate);
   for(let c=0;c<2;c++){const src=buf.getChannelData(Math.min(c,buf.numberOfChannels-1)),dst=mix.getChannelData(c);const L=Math.min(src.length,dst.length);for(let i=0;i<L;i++)dst[i]+=src[i]}}
  mixKey=key}
 for(const f of chosen.filter(f=>f.startsWith("ref:")))if(!refBuf[f]){st.textContent="Loading the reference…";refBuf[f]=await decode(f)}
 out.gain.value=stems.length>1?Math.min(1,1.6/Math.sqrt(stems.length)):1;st.textContent=""}
async function play(fromBeats,count){stop();await loadAudio();const off=Math.max(0,fromBeats*60/S.bpm);const at=AC.currentTime+0.08;
 if(count)countIn(at+(S.numerator||4)*60/S.bpm);      // two bars of pre-roll; the clicks count in the second
 const bufs=[];if(mix&&mixKey)bufs.push([mix,off]);
 chosen.filter(f=>f.startsWith("ref:")).forEach(f=>bufs.push([refBuf[f],off+refOff()]));
 const srcs=bufs.map(([b,o])=>{const s=AC.createBufferSource();s.buffer=b;s.connect(out);if(o>=0)s.start(at,o);else s.start(at-o,0);return s});
 playing={srcs,at,offset:off};tick();drawTapRows()}
function stop(){if(playing){posBeats=beatsNow();playing.srcs.forEach(s=>{try{s.stop()}catch(e){}});playing=null;drawTapRows()}}
function tick(){const el=document.getElementById("pos");const b=beatsNow();if(el)el.textContent=fmt(Math.floor(b*2)/2);
 if(rec&&playing&&!rec.ending){const sec=occOf(rec.b);if(b>=sec.end+0.5)endSection(false)}
 if(playing)requestAnimationFrame(tick)}
let rec=null, lastTap=-1;     // rec: the section being recorded
function tapNow(){const E=tapEntries();if(ptr>=E.length||!playing)return;if(rec&&E[ptr].b!==rec.b)return;
 const q=Math.round(beatsNow()/Q)*Q;taps[E[ptr].key]=q;lastTap=ptr;ptr++;mark();storeTaps();drawTapRows();
 if(rec&&(ptr>=E.length||E[ptr].b!==rec.b))endSection(true)}
function untap(){const E=tapEntries();if(ptr<=0)return;if(rec&&E[ptr-1].b!==rec.b)return;ptr--;delete taps[E[ptr].key];lastTap=ptr-1;mark();storeTaps();drawTapRows()}
// Recording: one section at a time, a one-bar count-in, a short pause, then the next section that still needs taps.
function firstOf(b){return tapEntries().findIndex(e=>e.b===b)}
function sectionDone(b){return tapEntries().filter(e=>e.b===b).every(e=>taps[e.key]!=null)}
async function recordSection(b){const E=tapEntries();E.filter(e=>e.b===b).forEach(e=>delete taps[e.key]);storeTaps();
 rec={b,ending:false};ptr=firstOf(b);lastTap=-1;const sec=occOf(b);
 drawTapRows();await play(Math.max(0,sec.start-2*(S.numerator||4)),true);
 const st=document.getElementById("tapstatus");if(st&&rec&&rec.b===b)st.textContent="Recording "+b.name}
function endSection(complete){if(!rec||rec.ending)return;rec.ending=true;const done=rec.b;
 setTimeout(()=>{stop();const st=document.getElementById("tapstatus");
  if(!complete&&!sectionDone(done)){rec=null;st.textContent=done.name+" ended before every slide was tapped. Record it again.";drawTapRows();return}
  const order=coreList(),i=order.indexOf(done);const next=[...order.slice(i+1),...order.slice(0,i)].find(b=>!sectionDone(b));
  if(!next){rec=null;st.textContent="Every section is tapped. Save to keep it.";drawTapRows();return}
  st.textContent="Next: "+next.name+"…";drawTapRows();setTimeout(()=>{if(mode==="tap")recordSection(next)},2500)},complete?700:0)}
function stopRecording(){rec=null;stop();const st=document.getElementById("tapstatus");if(st)st.textContent="";drawTapRows()}
function startAt(i){recordSection(tapEntries()[i].b)}
function fillEvenly(b){const n=S.numerator||4,sec=occOf(b),mine=tapEntries().filter(e=>e.b===b);if(!mine.length)return;
 const bars=Math.max(1,Math.floor(Math.round((sec.end-sec.start)/n)/mine.length));
 mine.forEach((e,k)=>taps[e.key]=sec.start+k*bars*n);mark();storeTaps();drawTapRows()}
function fillAllEvenly(){coreList().filter(b=>!sectionDone(b)).forEach(fillEvenly)}
function nudge(dir){const E=tapEntries();if(selTap<0||selTap>=E.length)return;const e=E[selTap];if(taps[e.key]==null)return;
 taps[e.key]=Math.max(0,taps[e.key]+dir*Q);mark();storeTaps();drawTapRows()}
function countIn(at){const n=S.numerator||4,spb=60/S.bpm;           // a bar of clicks before the section
 for(let i=0;i<n;i++){const o=AC.createOscillator(),g=AC.createGain(),t=at+i*spb;o.frequency.value=i===0?1600:1100;
  g.gain.setValueAtTime(0,t);g.gain.linearRampToValueAtTime(0.6,t+0.002);g.gain.exponentialRampToValueAtTime(0.001,t+0.06);
  o.connect(g);g.connect(AC.destination);o.start(t);o.stop(t+0.08)}}
function drawTapRows(){const box=document.getElementById("taprows");if(!box)return;const E=tapEntries();box.innerHTML="";let last=null;
 E.forEach((e,i)=>{if(e.b!==last){last=e.b;const done=E.filter(x=>x.b===e.b).every(x=>taps[x.key]!=null);const o=occurrences(e.b);
   const pick=o.length>1?$("select",{class:"occ",title:"Which time through the song to tap along with",onchange:ev=>{
     const old=occOf(e.b);occ[e.b.name]=+ev.target.value;const nu=occOf(e.b);
     E.filter(x=>x.b===e.b).forEach(x=>{if(taps[x.key]!=null)taps[x.key]+=nu.start-old.start});storeTaps();mark();drawTapRows()}},
     ...o.map((s,j)=>{const op=$("option",{value:j,text:`at bar ${Math.round(s.bar*100)/100}`});if(j===(occ[e.b.name]||0))op.selected=true;return op})):
     $("small",{text:"at bar "+Math.round(e.sec.bar*100)/100});
   box.append($("div",{class:"tsec"},$("span",{class:"dot",style:`background:${hue(e.b.name)}`}),$("b",{text:e.b.name}),pick,
    $("small",{text:o.length>1?`used ${o.length}× in the song`:""}),
    $("span",{class:"tdone",text:done?"✓ tapped":""}),$("button",{title:"Space this section's slides evenly on downbeats",onclick:()=>fillEvenly(e.b)},"Fill evenly"),$("button",{class:"recbtn",onclick:()=>{stopRecording();recordSection(e.b)}},done?"● Record again":"● Record")))}
  box.append($("div",{class:"trow"+(i===lastTap&&playing?" cur":"")+(i===ptr&&rec?" next":"")+(i===selTap&&!playing?" sel":""),
    onclick:()=>{selTap=i;drawTapRows()},title:"Click, then ← / → to move this slide"},
   $("span",{class:"tt",text:taps[e.key]!=null?fmt(taps[e.key]):"—"}),$("span",{class:"tx",text:e.text})))});
 const cur=box.querySelector(".cur")||box.querySelector(".next");if(cur)cur.scrollIntoView({block:"center",behavior:"smooth"});
 const pb=document.getElementById("playbtn");if(pb)pb.textContent=playing&&!rec?"❚❚ Pause":"▶ Play";
 const ra=document.querySelector(".recall");if(ra)ra.textContent=rec?"■ Stop recording":"● Record sections"}
function drawTap(m){if(!taps)loadTaps();const N=S.numerator||4;if(Q==null)Q=N;
 if(!chosen)chosen=S.stems.map(s=>s.file);          // everything on by default
 const E=tapEntries();if(ptr>E.length)ptr=0;
 const hint=$("p",{class:"hint"});hint.innerHTML=`Each lyric section is recorded once and reused every time the song comes back to it (blanks go on the downbeat of sections without lyrics). <b>Record sections</b> plays one section at a time with a one-bar count-in, then moves on to the next one that still needs taps. Press <kbd>Space</kbd> each time the next slide should appear · <kbd>Backspace</kbd> undoes the last tap · <kbd>Return</kbd> plays / pauses. Taps snap to the nearest ${Q===N?"downbeat":Q===N/2?"half bar":Q===1?"beat":"eighth note"}. Click a tapped slide and use <kbd>←</kbd> <kbd>→</kbd> to move it. 2-line slides follow the 1-line taps.`;
 const stems=$("div",{class:"stems"},...S.stems.map(s=>{const c=$("input",{type:"checkbox"});c.checked=chosen.includes(s.file);
  c.onchange=()=>{chosen=c.checked?[...chosen,s.file]:chosen.filter(f=>f!==s.file);if(playing)play(beatsNow())};return $("label",{class:s.reference?"ref":""},c,s.name)}));
 const qsel=$("div",{class:"seg"},...[[N,"Bar"],[N/2,"½ bar"],[1,"1/4"],[0.5,"1/8"]].map(([v,l])=>$("button",{class:Q===v?"on":"",onclick:()=>{Q=v;draw()}},l)));
 const ra=$("select",{class:"occ",title:"Slides show this much before the beat you tapped, so people can read ahead (applied when sets are built; taps stay on the grid)",
   onchange:e=>{S.text.timing=S.text.timing||{};S.text.timing.read_ahead=parseFloat(e.target.value);mark()}},
   ...[[0,"on the beat"],[1,"1 beat early"],[N/2,"½ bar early"]].map(([v,l])=>{const o=$("option",{value:v,text:l});if(readAhead()===v)o.selected=true;return o}));
 m.append($("div",{class:"tapbar"},
  $("button",{class:"recall",onclick:()=>{if(rec){stopRecording();return}const first=coreList().find(b=>!sectionDone(b))||coreList()[0];if(first)recordSection(first)}},rec?"■ Stop recording":"● Record sections"),
  $("button",{id:"playbtn",onclick:()=>{rec=null;playing?stop():play(posBeats)}},"▶ Play"),
  $("button",{onclick:()=>{stop();posBeats=0;drawTapRows();tick()}},"⏮"),$("span",{class:"pos",id:"pos",text:fmt(posBeats)}),
  $("span",{class:"lbl",text:"Snap"}),qsel,$("span",{class:"lbl",text:"Slides show"}),ra,
  $("button",{title:"Space the slides of every section that isn't tapped yet evenly, on downbeats",onclick:fillAllEvenly},"Fill untapped evenly"),
  S.stems.some(s=>s.reference)?$("span",{class:"lbl",title:"If the reference recording starts earlier or later than the stems, shift it here (seconds; + = the reference starts later in its file)"},"Reference offset"):"",
  S.stems.some(s=>s.reference)?$("input",{type:"number",step:"0.01",value:refOff(),class:"num",onchange:e=>{S.text.timing=S.text.timing||{};S.text.timing.reference_offset=parseFloat(e.target.value)||0;mark();if(playing)play(beatsNow())}}):"",
  $("span",{class:"status",id:"tapstatus"})),
  $("div",{class:"lbl",style:"margin:10px 0 4px"},"Play these stems ",
   $("button",{style:"padding:1px 7px;font-size:11px;margin-left:6px",onclick:()=>{chosen=S.stems.map(s=>s.file);draw();if(playing)play(beatsNow())}},"All"),
   $("button",{style:"padding:1px 7px;font-size:11px;margin-left:4px",onclick:()=>{chosen=[];draw();stop()}},"None")),stems,hint,$("div",{id:"taprows",class:"taprows"}));
 drawTapRows();tick()}
document.addEventListener("keydown",e=>{if(mode!=="tap"||!S||!S.text)return;
 if(e.code==="Space"){e.preventDefault();tapNow()}else if(e.key==="Backspace"){e.preventDefault();untap()}
 else if(e.key==="Enter"){e.preventDefault();if(rec)stopRecording();else playing?stop():play(posBeats)}
 else if(e.key==="Escape"){stopRecording()}
 else if(!playing&&(e.key==="ArrowLeft"||e.key==="ArrowRight")&&e.target.tagName!=="SELECT"&&e.target.tagName!=="INPUT"){e.preventDefault();nudge(e.key==="ArrowLeft"?-1:1)}});

async function save(){if(!S.text)return;const r=await fetch("/api/song",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(S.text)});
 const st=document.getElementById("status");if(r.ok){dirty=false;S.text.edited=true;st.textContent="Saved"}else st.textContent="Save failed: "+(await r.text())}
document.addEventListener("keydown",e=>{if((e.metaKey||e.ctrlKey)&&e.key==="s"){e.preventDefault();if(S&&S.text)save()}});
window.onbeforeunload=()=>dirty?true:undefined;load();
</script></body></html>
"""
