async function pcFind(){pcList=[];pcMsg="Looking in Planning Center…";draw();
 const r=await fetch("api/pc/arrangements");const j=await r.json();if(!r.ok){pcMsg=j.error;pcList=[];draw();return}
 pcList=j;pcMsg=j.length?"":"No song with this title in Planning Center.";draw()}
async function pcImport(a){if(S.text&&!(await sure("Replace this song's lyrics with the "+a.name+" arrangement from Planning Center? Your edits will be lost.","Replace",{danger:true})))return;
 const r=await fetch("api/pc/import",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(a)});const j=await r.json();
 if(!r.ok){pcMsg=j.error;draw();return}S=j;taps=null;pcList=null;pcMsg="";dirty=false;draw();document.getElementById("status").textContent="Imported from Planning Center"}
function importMenu(){const wrap=$("div",{class:"menu"});
 const pick=(accept,handler)=>{const f=$("input",{type:"file",accept,style:"display:none"});f.onchange=()=>{if(f.files[0])handler(f.files[0])};document.body.append(f);f.click()};
 const items=$("div",{class:"items"},
  $("button",{onclick:()=>{wrap.classList.remove("open");pcFind()}},"From Planning Center…"),
  $("button",{onclick:()=>{wrap.classList.remove("open");pick(".pro",fromPro)}},"From a ProPresenter file (.pro)…"),
  $("button",{onclick:()=>{wrap.classList.remove("open");clipOpen()}},"From the clipboard…"),
  $("button",{onclick:()=>{wrap.classList.remove("open");linkOpen()}},"From a finished set: link its lyrics track to a .pro…"),
  $("button",{...(S.text?{}:{disabled:"",title:"No lyrics yet"}),onclick:()=>{wrap.classList.remove("open");esLoadOpen()}},"Published Español (text, PDF, clipboard…)…"),
  $("button",{...(S.text?{}:{disabled:"",title:"No lyrics yet"}),onclick:()=>{wrap.classList.remove("open");esCheckedOpen()}},"Checked Español sheet…"),
  $("button",{...(S.text?{title:"The Español for each Default slide, line by line: type or check it here"}:{disabled:"",title:"No lyrics yet"}),onclick:()=>{wrap.classList.remove("open");esTransOpen()}},"Español translation, line by line…"),
  $("button",{...(S.text&&S.spanish_engine?{title:"Fills only the slides with no Español, on this Mac. Only when no published Español version exists."}:{disabled:"",title:S.text?"Install the translation model in Settings › Lyrics first.":"No lyrics yet"}),onclick:()=>{wrap.classList.remove("open");esTranslateOpen()}},"Translate empty Español slides…"));
 wrap.append($("button",{onclick:e=>{e.stopPropagation();wrap.classList.toggle("open")}},"Import lyrics ▾"),items);return wrap}
document.addEventListener("click",()=>document.querySelectorAll(".menu.open,.stempop.open").forEach(m=>m.classList.remove("open")));
async function importFile(url,payload){if(S.text&&!(await sure("Replace this song's lyrics with the imported ones? Your edits will be lost.","Replace",{danger:true})))return;
 const r=await fetch(url,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(payload)});const j=await r.json();
 if(!r.ok){toast(j.error,true);return}S=j;taps=null;pcList=null;dirty=false;draw();document.getElementById("status").textContent="Imported"}
// Show in Finder: a folder of this song (off a Mac, say where it is)
function showBtn(rel){return $("button",{onclick:async e=>{e.stopPropagation();try{const j=await rhPost("api/reveal",{path:rel});if(j.message)toast(j.message)}catch(x){toast(x.message,true)}}},"Show in Finder")}
// a small summary window for an export that has no window of its own
function exportDone(title,text){const ok=$("button",{class:"btn primary",onclick:()=>w.close()},"Close");
 const w=popup(title,[$("div",{text,style:"word-break:break-word"}),$("div",{class:"dlgbtns"},showBtn("Bridgework"),ok)],{focus:ok})}
async function exportPro(){if(dirty&&!(await ask("Export the last saved lyrics? You have unsaved changes.","Export")))return;
 const st=document.getElementById("status");st.textContent="Exporting…";
 const r=await fetch("api/export",{method:"POST",headers:{"Content-Type":"application/json"},body:"{}"});const j=await r.json();
 st.textContent=r.ok?"Exported":"Export failed";if(r.ok)exportDone("ProPresenter file",j.message);else toast(j.error,true)}
async function fromPro(file){const buf=new Uint8Array(await file.arrayBuffer());let bin="";for(let i=0;i<buf.length;i+=32768)bin+=String.fromCharCode.apply(null,buf.subarray(i,i+32768));
 importFile("api/import/pro",{name:file.name,data:btoa(bin)})}
// link a finished set's lyrics MIDI track to a .pro by hand (when the automatic import didn't)
let LINK=null,CLIP=null;
// paste lyrics: filled from the clipboard when the browser allows it, otherwise paste (⌘V) into the box
async function clipOpen(){CLIP={text:"",msg:""};draw();
 try{const t=await navigator.clipboard.readText();if(CLIP&&t&&t.trim()){CLIP.text=t;CLIP.msg="Filled from your clipboard."}}catch(e){}
 if(CLIP&&!CLIP.text)CLIP.msg="Paste the lyrics here (⌘V).";draw();const ta=document.getElementById("cliptext");if(ta)ta.focus()}
function clipPanel(){const ta=$("textarea",{id:"cliptext",class:"cliptext",rows:"12",spellcheck:"false",placeholder:"VERSE 1\nLine one\nLine two\n\nCHORUS\n…",oninput:e=>{CLIP.text=e.target.value;CLIP.msg="";const n=document.getElementById("clipn");if(n)n.textContent=""},value:CLIP.text});
 ta.value=CLIP.text;
 return $("div",{class:"pcpanel"},$("div",{class:"shead"},$("b",{text:"Import lyrics from the clipboard"}),$("small",{text:"headings like VERSE 1, [Chorus] or Bridge: start a section; a blank line inside a section splits 2-line slides"}),
   $("button",{style:"margin-left:auto",onclick:()=>{CLIP=null;draw()}},"Close")),
  ta,$("div",{class:"arr"},$("div",{},$("small",{id:"clipn",text:CLIP.msg})),
   $("button",{onclick:async()=>{try{const t=await navigator.clipboard.readText();ta.value=CLIP.text=t;CLIP.msg=t.trim()?"Filled from your clipboard.":"The clipboard is empty.";document.getElementById("clipn").textContent=CLIP.msg}catch(e){document.getElementById("clipn").textContent="The browser won't let Bridgework read the clipboard. Paste into the box with ⌘V.";ta.focus()}}},"Paste from clipboard"),
   $("button",{class:"primary",onclick:async()=>{if(!CLIP.text.trim()){document.getElementById("clipn").textContent="Nothing to import yet.";return}
     if(S.text&&!(await sure("Replace this song's lyrics with the pasted ones? Your edits will be lost.","Replace",{danger:true})))return;
     const r=await fetch("api/import/text",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({name:"clipboard",text:CLIP.text})});const j=await r.json();
     if(!r.ok){document.getElementById("clipn").textContent=j.error;return}
     const note=j.note;S=j;taps=null;pcList=null;CLIP=null;dirty=false;draw();document.getElementById("status").textContent=note?"Imported from the clipboard. "+note:"Imported from the clipboard"}},"Import")))}
async function linkOpen(){LINK={busy:true};draw();try{const r=await fetch("api/link/options");LINK=await r.json();LINK.sel={}}catch(e){LINK={error:"Couldn't read the song's sets."}}draw()}
function linkPanel(){const p=$("div",{class:"pcpanel"},$("div",{class:"shead"},$("b",{text:"Link a lyrics track to a ProPresenter file"}),
  $("small",{text:"for a finished set whose lyrics weren't picked up by themselves"}),
  $("button",{style:"margin-left:auto",onclick:()=>{LINK=null;draw()}},"Close")));
 if(LINK.busy){p.append($("div",{class:"none",text:"Reading the song's sets…"}));return p}
 if(LINK.error){p.append($("div",{class:"none",text:LINK.error}));return p}
 if(!LINK.sets.length||!LINK.pros.length){p.append($("div",{class:"none",text:!LINK.sets.length?"No MIDI track with notes in this song's sets.":"No .pro file in this song's folder."}));return p}
 const sel=LINK.sel,tracks=[];LINK.sets.forEach(s=>s.tracks.forEach(t=>tracks.push({set:s.file,track:t.name,cues:t.cues})));
 if(sel.t==null)sel.t=0;if(sel.p==null)sel.p=0;
 const pro=LINK.pros[sel.p]||LINK.pros[0];
 const tSel=$("select",{onchange:e=>{sel.t=+e.target.value}},...tracks.map((t,i)=>$("option",{value:i,selected:i===sel.t?"":null,text:t.set+" / "+t.track+" ("+t.cues+" cues)"})));
 const pSel=$("select",{onchange:e=>{sel.p=+e.target.value;sel.a="";draw()}},...LINK.pros.map((x,i)=>$("option",{value:i,selected:i===sel.p?"":null,text:x.file})));
 const aSel=$("select",{onchange:e=>{sel.a=e.target.value}},$("option",{value:"",text:"Whichever arrangement fits best"}),...pro.arrangements.map(a=>$("option",{value:a,selected:sel.a===a?"":null,text:a})));
 p.append($("div",{class:"arr"},$("div",{},$("small",{text:"Lyrics MIDI track"}),$("br"),tSel)),
  $("div",{class:"arr"},$("div",{},$("small",{text:"ProPresenter file and arrangement it was made for"}),$("br"),pSel," ",aSel)),
  $("div",{class:"arr"},$("div",{}),$("button",{class:"primary",onclick:async()=>{const t=tracks[sel.t];
    if(S.text&&!(await sure("Replace this song's lyrics with the ones from "+t.track+"? Your edits will be lost.","Replace",{danger:true})))return;
    const r=await fetch("api/import/link",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({set:t.set,track:t.track,pro:pro.file,arrangement:sel.a||""})});
    const j=await r.json();if(!r.ok){toast(j.error,true);return}
    const note=j.note;S=j;taps=null;LINK=null;dirty=false;draw();document.getElementById("status").textContent=note||"Imported"}},"Import")));
 return p}
function pcPanel(){const p=$("div",{class:"pcpanel"},$("div",{class:"shead"},$("b",{text:"Import from Planning Center"}),$("small",{text:"read only"}),
  $("button",{style:"margin-left:auto",onclick:()=>{pcList=null;pcMsg="";draw()}},"Close")));
 if(pcMsg)p.append($("div",{class:"none",text:pcMsg}));
 (pcList||[]).forEach(a=>p.append($("div",{class:"arr"},$("div",{},$("b",{text:S.title+" ["+a.name+"]"}),$("br"),
  $("small",{text:a.lines?`${a.lines} lines · ${a.sections.join(" / ")||"no section headings"}`:"no lyrics"})),
  a.lines?$("button",{onclick:()=>pcImport(a)},"Import"):"")));return p}
