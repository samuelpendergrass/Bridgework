// ---- stems & routing ---------------------------------------------------------
let tab="song", peaksCache={}, solo=null, soloBuf={}, soloPlay=null, soloGen=0, soloLoad=false, scrubBeats=0, settingsDirty=false;

function markSettings(){settingsDirty=true;const st=document.getElementById("status");if(st)st.textContent="Unsaved changes";if(onRefTab())refPush();tellState()}
// ---- undo on the Reference tab: the reference's file settings (offset, marks, output) and a song without tracks' sections/fades ----
let refHist=[],refPos=-1,refBusy=false;
const refSnapStr=()=>JSON.stringify({r:(S.settings||{}).reference||null,f:S.file_tracks||[],m:S.made||null,d:S.made?null:((S.settings||{}).sections||null)});
function refInit(){if(refPos<0&&S){refHist=[refSnapStr()];refPos=0}}
function refPush(){if(refBusy||!S)return;refInit();const v=refSnapStr();if(refHist[refPos]===v)return;
 const cur=JSON.parse(refHist[refPos]),nx=JSON.parse(v);
 if(((cur.r||{}).file||null)!==((nx.r||{}).file||null)){refHist=[v];refPos=0;updRefUndo();return}      // another file: start over, its history is its own
 refHist=refHist.slice(0,refPos+1);refHist.push(v);if(refHist.length>200)refHist.shift();refPos=refHist.length-1;updRefUndo()}
function updRefUndo(){const u=document.getElementById("refundo"),r=document.getElementById("refredo");if(u)u.disabled=refPos<=0;if(r)r.disabled=refPos>=refHist.length-1}
async function refGo(d){if(refBusy||madeBusy||!S)return;refInit();refPush();const i=refPos+d;if(i<0||i>=refHist.length)return;
 refBusy=true;try{const o=JSON.parse(refHist[i]);
  if(S.made&&o.m&&JSON.stringify(o.m)!==JSON.stringify(S.made))await madeApply(F=>{for(const k of Object.keys(F))delete F[k];Object.assign(F,o.m)});
  if(!S.made&&JSON.stringify(o.d||null)!==JSON.stringify((S.settings||{}).sections||null))await secSave({op:"restore",sections:o.d||null});
  if(o.r)S.settings.reference=o.r;else delete S.settings.reference;
  S.file_tracks=o.f||[];LINE_T=lineOpen&&lineOpen!=="@ref"?S.file_tracks.find(x=>x.id===lineOpen)||null:null;
  refPos=i;dropRefBufs();markSettings();draw()}
 finally{refBusy=false;updRefUndo()}}
function auxSelect(s){const sel=$("select",{class:"aux"+(s.aux?"":" off"),onchange:e=>{s.aux=e.target.value||null;s.check=false;s.rule="set by hand";
  S.settings.routes=S.settings.routes||{};S.settings.routes[s.name]=s.aux;markSettings();drawStems()}},
  $("option",{value:"",text:"Not routed"}),...S.auxes.map((a,i)=>{const o=$("option",{value:a,text:(i+1)+" · "+a});if(a===s.aux)o.selected=true;return o}));return sel}
// drawn to the song's timeline: the lane spans the song (S.length beats), and the stem's file
// time is song time, so a file longer or shorter than the song isn't stretched to fit
async function loadPeaks(s,canvas){if(!peaksCache[s.file]){peaksCache[s.file]=fetch("api/peaks?file="+encodeURIComponent(s.file)).then(r=>r.json())}
 const j=await peaksCache[s.file],p=Array.isArray(j)?j:(j.p||[]);const c=canvas.getContext("2d"),w=canvas.width,h=canvas.height;c.clearRect(0,0,w,h);if(!p.length)return;
 const song=(S.length||1)*60/S.bpm,span=(!Array.isArray(j)&&j.s)?j.s/song:1;
 c.fillStyle=tok(solo===s.file?"accent":s.aux?"n46":"n32");const bw=w*span/p.length;
 p.forEach((v,i)=>{const x=i*bw;if(x>w)return;const bh=Math.max(1,v*h*0.9);c.fillRect(x,(h-bh)/2,Math.max(1,bw-0.5),bh)})}
function stemTime(){if(!soloPlay)return scrubBeats;const t=soloPlay.offset+(AC.currentTime-soloPlay.at);return t*S.bpm/60}
// stopSolo also cancels a play that is still loading its audio (soloGen), so a second click never leaves two playing
function stopSolo(){soloGen++;if(soloLoad){soloLoad=false;const st=document.getElementById("status");if(st&&/^Loading/.test(st.textContent))st.textContent=settingsDirty?"Unsaved changes":""}
 if(soloPlay){scrubBeats=stemTime();ctPos=scrubBeats;soloPlay.srcs.forEach(x=>{try{x.stop()}catch(e){}});soloPlay=null}}
// playback reached the end of its range: stop, and park the playhead at the start of the range
function endSolo(){const r=soloPlay?soloPlay.start:0;stopSolo();solo=null;soloSec=null;soloRange=null;scrubBeats=r*S.bpm/60;ctPos=scrubBeats;updateSoloButtons();stemTick()}
// ---- what the editor is busy with, shown where it can't be missed: loading audio for a play (the first play of a
// song reads each track, so it says which and how many), remaking the Click and Guide after an edit, saving
// sections, listening to a recording. Checked a few times a second, and only redrawn when the words change.
let loadTxt="",madeSaving=false,ctLoading=false,busyShown="";
function busyNow(){if(fitBusy)return "Listening to the recording…";
 if(soloLoad||ctLoading||apBusy)return loadTxt||"Loading the audio…";
 if(secBusy)return "Saving the sections and remaking the Guide…";
 if(madeSaving)return "Saving and remaking the Click and Guide…";
 if(mapBusy)return "Finding the sections in your reference…";return ""}
setInterval(()=>{const tx=busyNow();if(tx===busyShown)return;busyShown=tx;let el=document.getElementById("busy");
 if(!el){el=$("div",{id:"busy",role:"status","aria-live":"polite"},$("div",{class:"busybar"}),$("div",{class:"busypill"},$("span",{class:"busyspin","aria-hidden":"true"}),$("span",{class:"busytxt"})));document.body.append(el)}
 el.classList.toggle("on",!!tx);if(tx)el.querySelector(".busytxt").textContent=tx},120);
let heardOld=false;           // a Bridgework song was changed while it played: what's playing is the old Click and Guide
async function playStems(files,offsets){stopSolo();if(ctPlay)ctStop();if(heardOld){heardOld=false;if(tab==="song")setTimeout(draw,0)}if(!AC)AC=new (window.AudioContext||window.webkitAudioContext)();
 const my=soloGen,st=document.getElementById("status");const bufs=[];alStop();alShow();soloLoad=true;updateSoloButtons();
 if(AC.state==="suspended")AC.resume();
 const fails=[],offs=[];let n=0;
 const cold=files.filter(f=>!soloBuf[f]).length;loadTxt=cold?"Loading the audio for the first play…":"";
 for(const [i,f] of files.entries()){n++;if(!soloBuf[f]){st.textContent=`Loading ${files.length>1?n+" of "+files.length+": ":""}${stemName(f)}…`;loadTxt=`Loading the audio: ${stemName(f)}${files.length>1?" ("+n+" of "+files.length+")":""}`+(cold===files.length?". The first play reads each track, then it's quick.":"…")}
  try{bufs.push(await getBuf(f));offs.push(offsets[i])}catch(e){fails.push(stemName(f)+" ("+e.message+")")}
  if(my!==soloGen)return}               // stopped (or something else started) while loading
 offsets=offs;soloLoad=false;loadTxt="";
 st.textContent=fails.length?"Playing without "+fails.join(", "):settingsDirty?"Unsaved changes":"";
 // playback runs from the start of what the reference lanes show to the end of the song (or the file, if it is longer);
 // a section played on its own stops at its end
 const [r0,r1]=solo==="ref"?(soloRange||[laneSpan()[0],S.length*60/S.bpm]):[0,S.length*60/S.bpm];
 let off=scrubBeats*60/S.bpm;if(off>=r1-0.05||(solo==="ref"&&off<r0))off=r0;
 const at=AC.currentTime+0.05,stopAt=at+(r1-off);
 const srcs=bufs.map((b,i)=>{const x=AC.createBufferSource();x.buffer=b;x.connect(AC.destination);const o=off+(offsets[i]||0);if(o>=0)x.start(at,o);else x.start(at-o,0);x.stop(stopAt);return x});
 soloPlay={srcs,at,offset:off,start:r0,stopAt};updateSoloButtons();
 if(srcs[0])srcs[0].onended=()=>{if(soloPlay&&soloPlay.srcs===srcs&&AC.currentTime>=stopAt-0.1)endSolo()};stemTick()}
// the playhead is one thing on the Tracks tab: the Tracks transport (ctPos) and the lanes' play (scrubBeats) keep the same
// position when stopped, and whichever is sounding drives every playhead on the page
function stemTick(){const ph=document.querySelectorAll(".playhead"),b=ctPlay?ctBeats():stemTime(),L=S.length||1,sec=b*60/S.bpm;
 if(tab!=="cues"&&((soloPlay&&solo==="ref")||ctPlay)&&refZoom==="sec"){          // the 12-bar view follows the section the playhead is in
  const at=S.sections.findIndex(x=>b>=x.start&&b<x.end);if(at>=0&&at!==refSecView&&!secBusy&&!madeBusy){refSecView=at;draw()}}
 ph.forEach(p=>{if(p.dataset.t0!=null){const a=+p.dataset.t0,z=+p.dataset.t1,f=(sec-a)/(z-a);p.style.left=(100*f)+"%";p.style.display=f<0||f>1?"none":""}else p.style.left=(100*b/L)+"%"});
 const t=document.getElementById("stemtime");if(t)t.textContent=fmt(Math.floor(b));
 if(soloPlay){if(AC.currentTime>=soloPlay.stopAt)endSolo();else requestAnimationFrame(stemTick)}}
// The line-up tools (Reference card, Sections in your file) work on refChoice(): the Reference, or the added
// file whose Line up is open on the Tracks tab (LINE_T). What must always be the Reference reads S.settings.reference.
let LINE_T=null,lineOpen=null;
function refChoice(){return LINE_T||S.settings.reference||{}}
function putRef(nx){if(LINE_T){for(const k of Object.keys(LINE_T))delete LINE_T[k];Object.assign(LINE_T,nx)}else S.settings.reference=nx}
function openLine(id){stop();stopSolo();solo=null;lineOpen=lineOpen===id?null:id;
 LINE_T=lineOpen&&lineOpen!=="@ref"?(S.file_tracks||[]).find(x=>x.id===lineOpen)||null:null;mapMsg="";draw()}
const IN_SET=/\.(wav|aiff?)$/i;
let lastBuild=null, refZoom="start", refSecView=0, bufP={};
let rawP={};
function rawBuf(f){if(!AC)AC=new (window.AudioContext||window.webkitAudioContext)();
 if(!rawP[f])rawP[f]=decode(f).catch(e=>{delete rawP[f];throw e});return rawP[f]}
function getBuf(f){if(!AC)AC=new (window.AudioContext||window.webkitAudioContext)();
 if(!bufP[f])bufP[f]=(f.startsWith("ref:")?rawBuf(f).then(conform):decode(f)).then(b=>soloBuf[f]=b,e=>{delete bufP[f];throw e});   // a failure can be tried again later
 return bufP[f]}
