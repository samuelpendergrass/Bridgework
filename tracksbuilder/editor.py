"""A small lyrics editor that runs in the browser on this Mac.

    python3 -m tracksbuilder lyrics-editor "<path to Tracks/Library>"

Opens http://127.0.0.1:<port>/ (only this Mac can reach it). Pick a song to
see its sections and the lyric blocks imported from Planning Center; change
which block each section uses, and split, merge, edit, add or remove slides
for the 1 Line and 2 Line versions. Save writes the song's lyrics.json.
This page is the first piece of the app's Lyrics tab.
"""
from __future__ import annotations

import json
import threading
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import lyric_text as lt
from . import song_import as si


def _song(library: Path, folder: str) -> si.Song:
    path = (library / folder).resolve()
    if path.parent != library.resolve() or not (path / "MultiTrack.als").exists():
        raise FileNotFoundError(folder)
    return si.read_multitracks(path)


def song_payload(song: si.Song) -> dict:
    text = lt.load(song)
    secs = [{"index": i, "name": n, "bar": a / song.numerator + 1, "bars": (b - a) / song.numerator}
            for i, (n, a, b) in enumerate(si.source_sections(song)) if not si.is_count_in(n)]
    return {"title": song.title, "sections": secs,
            "text": None if text is None else {"source": text.source, "edited": text.edited, "mapping": text.mapping,
                                               "blocks": [b.__dict__ for b in text.blocks]}}


def make_handler(library: Path):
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
            url = urllib.parse.urlsplit(self.path)
            q = dict(urllib.parse.parse_qsl(url.query))
            try:
                if url.path == "/":
                    return self._send(200, PAGE.encode(), "text/html; charset=utf-8")
                if url.path == "/api/songs":
                    songs = []
                    for d in sorted(library.iterdir()):
                        if d.is_dir() and (d / "MultiTrack.als").exists():
                            has = (d / si.OUTPUT_FOLDER / "lyrics.json").exists() and \
                                  "text" in json.loads((d / si.OUTPUT_FOLDER / "lyrics.json").read_text(encoding="utf-8"))
                            songs.append({"folder": d.name, "title": si._folder_info(d)[0], "lyrics": has})
                    return self._send(200, songs)
                if url.path == "/api/song":
                    return self._send(200, song_payload(_song(library, q["folder"])))
            except (FileNotFoundError, KeyError) as e:
                return self._send(404, {"error": str(e)})
            self._send(404, {"error": "not found"})

        def do_POST(self):
            url = urllib.parse.urlsplit(self.path)
            q = dict(urllib.parse.parse_qsl(url.query))
            if url.path != "/api/song" or self.headers.get("Origin", "").split("//")[-1] not in ("", self.headers.get("Host")):
                return self._send(403, {"error": "refused"})
            try:
                song = _song(library, q["folder"])
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
                blocks = [lt.Block(b["name"], list(b.get("lines", [])),
                                   {v: [str(s) for s in b.get("slides", {}).get(v, [])] for v in lt.VERSIONS})
                          for b in body["blocks"]]
                names = {b.name for b in blocks}
                mapping = {str(k): (v if v in names else None) for k, v in body["mapping"].items()}
                old = lt.load(song)
                lt.save(song, lt.LyricText(old.source if old else "edited", blocks, mapping, True))
                self._send(200, {"saved": True})
            except (FileNotFoundError, KeyError, ValueError) as e:
                self._send(400, {"error": str(e)})

    return Handler


def serve(library: Path, port: int = 8765, open_browser: bool = True) -> None:
    server = ThreadingHTTPServer(("127.0.0.1", port), make_handler(Path(library)))
    url = f"http://127.0.0.1:{server.server_address[1]}/"
    print(f"Lyrics editor: {url}  (Ctrl-C to stop)")
    if open_browser:
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


PAGE = r"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>Tracks Builder · Lyrics</title>
<style>
:root{--bg:#15171a;--panel:#1d2024;--line:#2c3036;--text:#e8e6e1;--dim:#8d9096;--accent:#e0a84f;--blank:#5b6068}
*{box-sizing:border-box}body{margin:0;font:14px/1.4 -apple-system,BlinkMacSystemFont,"Helvetica Neue",sans-serif;background:var(--bg);color:var(--text);display:flex;height:100vh}
aside{width:230px;border-right:1px solid var(--line);overflow:auto;padding:12px 0}
aside h1{font-size:12px;letter-spacing:.08em;text-transform:uppercase;color:var(--dim);margin:0 16px 8px}
aside a{display:block;padding:7px 16px;color:var(--text);text-decoration:none;cursor:pointer}
aside a:hover,aside a.on{background:var(--panel)}aside a small{color:var(--dim);display:block;font-size:11px}
main{flex:1;overflow:auto;padding:18px 24px}
header{display:flex;align-items:center;gap:12px;margin-bottom:16px}header h2{margin:0;font-size:20px;flex:1}
button{background:var(--panel);color:var(--text);border:1px solid var(--line);border-radius:6px;padding:5px 10px;font:inherit;cursor:pointer}
button:hover{border-color:var(--dim)}button.primary{background:var(--accent);color:#1b1b1b;border-color:var(--accent);font-weight:600}
.seg button{border-radius:0}.seg button:first-child{border-radius:6px 0 0 6px}.seg button:last-child{border-radius:0 6px 6px 0}.seg button.on{background:#33373d;border-color:var(--dim)}
.cols{display:grid;grid-template-columns:300px 1fr;gap:24px;align-items:start}
.sections{background:var(--panel);border:1px solid var(--line);border-radius:8px}
.sec{display:grid;grid-template-columns:1fr 130px;gap:8px;align-items:center;padding:6px 10px;border-bottom:1px solid var(--line)}
.sec:last-child{border:0}.sec small{color:var(--dim)}select{background:var(--bg);color:var(--text);border:1px solid var(--line);border-radius:5px;padding:3px;width:100%}
.block{background:var(--panel);border:1px solid var(--line);border-radius:8px;margin-bottom:14px}
.block .head{display:flex;gap:8px;align-items:center;padding:8px 10px;border-bottom:1px solid var(--line)}
.block .head input{flex:1;background:transparent;border:0;color:var(--accent);font:600 13px/1 inherit;letter-spacing:.06em}
.block .head small{color:var(--dim)}
.slide{display:flex;gap:8px;padding:6px 10px;align-items:flex-start}
.slide .n{width:22px;color:var(--dim);font-variant-numeric:tabular-nums;padding-top:6px;text-align:right}
.slide textarea{flex:1;background:var(--bg);color:var(--text);border:1px solid var(--line);border-radius:5px;padding:6px 8px;font:inherit;resize:vertical;min-height:34px}
.slide .tools{display:flex;gap:4px;width:150px;justify-content:flex-end}.slide .tools button{padding:3px 7px;font-size:12px}
.status{color:var(--dim);font-size:12px}.empty{color:var(--dim);padding:40px 0}
.hint{color:var(--dim);font-size:12px;margin:-8px 0 14px}
</style></head><body>
<aside><h1>Songs</h1><div id="songs"></div></aside>
<main id="main"><p class="empty">Pick a song.</p></main>
<script>
let S=null, folder=null, ver="1 Line", dirty=false;
const $=(t,a={},...k)=>{const e=document.createElement(t);for(const[x,y]of Object.entries(a)){if(x.startsWith("on"))e[x]=y;else if(x==="text")e.textContent=y;else e.setAttribute(x,y)}k.forEach(c=>e.append(c));return e};
async function songs(){const r=await fetch("/api/songs");const list=await r.json();const box=document.getElementById("songs");box.innerHTML="";
 list.forEach(s=>box.append($("a",{class:s.folder===folder?"on":"",onclick:()=>open(s.folder)},s.title,$("small",{text:s.lyrics?"lyrics imported":"no lyrics yet"}))))}
async function open(f){if(dirty&&!confirm("Discard unsaved changes?"))return;folder=f;dirty=false;S=await (await fetch("/api/song?folder="+encodeURIComponent(f))).json();songs();draw()}
function mark(){dirty=true;document.getElementById("status").textContent="Unsaved changes"}
function draw(){const m=document.getElementById("main");m.innerHTML="";
 const head=$("header",{},$("h2",{text:S.title}),
  $("div",{class:"seg"},...["1 Line","2 Line"].map(v=>$("button",{class:v===ver?"on":"",onclick:()=>{ver=v;draw()}},v))),
  $("span",{class:"status",id:"status",text:dirty?"Unsaved changes":""}),$("button",{class:"primary",onclick:save},"Save"));
 m.append(head);
 if(!S.text){m.append($("p",{class:"empty",text:"No lyrics yet. Import them from Planning Center with: python3 -m tracksbuilder pc-lyrics <service type> <plan> <Library>"}));return}
 m.append($("p",{class:"hint",text:"Split puts the text after the cursor on a new slide. Merge joins a slide with the one below. Changes apply to the "+ver+" version."}));
 const names=S.text.blocks.map(b=>b.name);
 const secs=$("div",{class:"sections"});
 S.sections.forEach(s=>{const sel=$("select",{onchange:e=>{S.text.mapping[s.index]=e.target.value||null;mark()}});
  sel.append($("option",{value:"",text:"— blank —"}));names.forEach(n=>{const o=$("option",{value:n,text:n});if(S.text.mapping[s.index]===n)o.selected=true;sel.append(o)});
  secs.append($("div",{class:"sec"},$("div",{},s.name,$("br"),$("small",{text:"bar "+Math.round(s.bar*100)/100+" · "+s.bars+" bars"})),sel))});
 const blocks=$("div",{});
 S.text.blocks.forEach((b,bi)=>{const sl=b.slides[ver]=b.slides[ver]||[];
  const card=$("div",{class:"block"});
  card.append($("div",{class:"head"},$("input",{value:b.name,onchange:e=>{const old=b.name;b.name=e.target.value.trim()||old;for(const k in S.text.mapping)if(S.text.mapping[k]===old)S.text.mapping[k]=b.name;mark();draw()}}),
   $("small",{text:sl.length+" slide"+(sl.length===1?"":"s")}),
   $("button",{onclick:()=>{sl.push("");mark();draw()}},"+ Slide"),
   ver==="2 Line"?$("button",{title:"Rebuild 2-line slides by pairing the 1-line slides",onclick:()=>{const one=b.slides["1 Line"]||[];b.slides["2 Line"]=[];for(let i=0;i<one.length;i+=2)b.slides["2 Line"].push(one.slice(i,i+2).join("\n"));mark();draw()}},"Pair from 1 Line"):"",
   $("button",{onclick:()=>{if(!confirm("Delete block "+b.name+"?"))return;S.text.blocks.splice(bi,1);for(const k in S.text.mapping)if(S.text.mapping[k]===b.name)S.text.mapping[k]=null;mark();draw()}},"Delete")));
  sl.forEach((t,i)=>{const ta=$("textarea",{rows:ver==="2 Line"?2:1,oninput:e=>{sl[i]=e.target.value;mark()}});ta.value=t;
   card.append($("div",{class:"slide"},$("div",{class:"n",text:i+1}),ta,$("div",{class:"tools"},
    $("button",{title:"Split at the cursor",onclick:()=>{const p=ta.selectionStart;const a=ta.value.slice(0,p).replace(/\s+$/,""),c=ta.value.slice(p).replace(/^\s+/,"");if(!a||!c)return;sl.splice(i,1,a,c);mark();draw()}},"Split"),
    i<sl.length-1?$("button",{title:"Join with the next slide",onclick:()=>{sl.splice(i,2,sl[i]+(ver==="2 Line"?"\n":" ")+sl[i+1]);mark();draw()}},"Merge ↓"):"",
    $("button",{title:"Delete slide",onclick:()=>{sl.splice(i,1);mark();draw()}},"✕"))))});
  blocks.append(card)});
 blocks.append($("button",{onclick:()=>{const n=prompt("New block name (e.g. TAG)");if(!n)return;S.text.blocks.push({name:n.trim(),lines:[],slides:{"1 Line":[""],"2 Line":[""]}});mark();draw()}},"+ Add block"));
 m.append($("div",{class:"cols"},$("div",{},$("h3",{text:"Sections"}),secs),$("div",{},$("h3",{text:"Lyrics · "+ver}),blocks)))}
async function save(){const r=await fetch("/api/song?folder="+encodeURIComponent(folder),{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(S.text)});
 const st=document.getElementById("status");if(r.ok){dirty=false;st.textContent="Saved";songs()}else st.textContent="Save failed: "+(await r.text())}
window.onbeforeunload=()=>dirty?true:undefined;songs();
</script></body></html>
"""
