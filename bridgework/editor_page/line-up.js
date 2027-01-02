// ---- Line up by listening: the whole file, a playhead, and marks that pin song positions to it
let refMix="click";             // Play defaults to the Guide and Click
let soloSec=null,soloRange=null;   // a section being heard, and its range (seconds); null: the lanes' bars
let al={open:false,src:null,from:0,t0:0,tick:null,pos:0,buf:null,target:"0"};
// Line up's own play, the Tracks Play, and the stem Play are one playback: starting any stops the others, and the
// space bar stops whichever is running (so two never sound at once).
function stopLineUp(){const was=!!(al.src||soloPlay||soloLoad);if(al.src){al.pos=alNow();alStop();alShow()}if(soloPlay||soloLoad){stopSolo();solo=null;updateSoloButtons();stemTick()}return was}
function alStop(){if(al.src){try{al.src.stop()}catch(e){}al.src=null}if(al.tick){clearInterval(al.tick);al.tick=null}}
function alNow(){return al.src?al.from+(AC.currentTime-al.t0):al.pos}
function alSeek(t){const was=!!al.src;alStop();al.pos=Math.max(0,Math.min(al.buf?al.buf.duration:0,t));if(was)alPlay();alShow()}
function alPlay(){if(!al.buf)return;if(ctPlay)ctStop();if(!AC)AC=new (window.AudioContext||window.webkitAudioContext)();if(AC.state==="suspended")AC.resume();
 if(soloPlay||soloLoad){stopSolo();solo=null;updateSoloButtons()}
 alStop();const s=AC.createBufferSource();s.buffer=al.buf;s.connect(AC.destination);al.from=al.pos;al.t0=AC.currentTime;s.start(0,al.pos);
 s.onended=()=>{if(al.src===s){al.pos=al.buf.duration;alStop();alShow()}};al.src=s;al.tick=setInterval(alShow,60);alShow()}
function alShow(){const t=alNow(),ph=document.getElementById("alph"),tx=document.getElementById("altime"),pb=document.getElementById("alplay");
 if(ph&&al.buf)ph.style.left=(t/al.buf.duration*100)+"%";if(tx)tx.textContent=fineClock(t);if(pb){pb.textContent=al.src?"❚❚ Pause":"▶ Play";pb.classList.toggle("on",!!al.src)}}
function alTargets(){const secs=(S.sections||[]).map((x,i)=>[String(x.start),(x.name||("Section "+(i+1)))+" · bar "+(Math.round(x.start/(S.numerator||4)*100)/100+1)]);
 return [["0","Song start"],...secs.filter(x=>x[0]!=="0"),[String(S.length),"End of the song"]]}
function alLabel(beat){const t=alTargets().find(x=>Math.abs(+x[0]-beat)<1e-6);return t?t[1]:"Beat "+beat}
function alMsg(t){const e=document.getElementById("almsg");if(e)e.textContent=t||""}
let alQ=1;       // snap, in beats like the lyric taps: 0 = off
function alMark(){const beat=+al.target;let sec=alNow();
 const old=refMarks().filter(x=>Math.abs(x[0]-beat)>1e-6);
 if(alQ>0){const k=Math.round((refBeatAt(sec,old)-beat)/alQ)*alQ;sec=refAt(beat+k,old)}
 sec=Math.round(sec*1000)/1000;const m=[...old];m.push([beat,sec]);m.sort((a,b)=>a[0]-b[0]);
 if(!marksOk(m)){alMsg("That mark would run the song backwards in your file. Marks have to go forward in both the song and the file.");return}
 setRef({marks:m},true)}
function alTempo(m){if(m.length<2)return "";const a=m[0],b=m[m.length-1],bpm=(b[0]-a[0])/(b[1]-a[1])*60,r=bpm/S.bpm;
 return "Your file runs at about "+bpm.toFixed(1)+" BPM; the song is "+S.bpm+". "+(Math.abs(r-1)<0.005?"They match.":"Live stretches it by "+((r-1)*100).toFixed(1)+"% to keep it on the grid.")}
function alignPanel(){const rc=refChoice(),m=refMarks(),box=$("div",{class:"card",style:"margin:0 14px 14px;padding:10px 12px"});
 box.append($("div",{class:"row"},$("b",{text:"Line up by listening"}),$("span",{class:"lbl",text:"For a recording that's longer, a different tempo, or drifts. Play it, then mark where parts of the song happen."}),$("span",{style:"flex:1"}),
  $("button",{onclick:()=>{al.open=!al.open;if(!al.open)alStop();drawStems()}},al.open?"Hide":m.length?"Show ("+m.length+" mark"+(m.length>1?"s":"")+")":"Open")));
 if(!al.open)return box;
 const wrap=$("div",{style:"position:relative;margin:8px 0;cursor:pointer"}),cv=$("canvas",{width:1400,height:64,class:"wave",style:"width:100%;display:block"}),
  ph=$("div",{id:"alph",style:"position:absolute;top:0;bottom:0;width:2px;background:#fff;left:0;pointer-events:none"});wrap.append(cv,ph);
 wrap.onclick=e=>{const r=cv.getBoundingClientRect();if(al.buf)alSeek((e.clientX-r.left)/r.width*al.buf.duration)};
 box.append(wrap,$("div",{class:"row",id:"alrow"},$("span",{class:"lbl",text:"Loading the whole file…"})));
 rawBuf("ref:"+rc.file).then(b=>{al.buf=b;drawLane(cv,b,0,0,b.duration,tok("accent"),false);
  m.forEach(x=>{const d=$("div",{style:"position:absolute;top:0;bottom:0;width:2px;background:var(--blue);pointer-events:none;left:"+(x[1]/b.duration*100)+"%",title:alLabel(x[0])});wrap.append(d)});
  const tg=$("select",{class:"aux",style:"width:auto",onchange:e=>{al.target=e.target.value}},...alTargets().map(([v,l])=>{const o=$("option",{value:v,text:l});if(v===al.target)o.selected=true;return o}));
  const row=document.getElementById("alrow");if(!row)return;row.textContent="";
  row.append($("button",{id:"alplay",class:"play",onclick:()=>al.src?(al.pos=alNow(),alStop(),alShow()):alPlay()},"▶ Play"),$("span",{class:"lbl",id:"altime",text:fineClock(al.pos)}),
   $("button",{onclick:()=>alSeek(alNow()-5)},"−5 s"),$("button",{onclick:()=>alSeek(alNow()+5)},"+5 s"),$("span",{style:"flex:1"}),
   $("span",{class:"lbl",text:"Snap"}),$("div",{class:"seg small"},...[[0,"Off"],[S.numerator||4,"Bar"],[(S.numerator||4)/2,"1/2"],[1,"1/4"],[0.5,"1/8"]].map(([v,l])=>$("button",{class:alQ===v?"on":"",title:v?"Snap the mark to this part of the bar, measured from the song's tempo (or the marks you already have)":"Mark exactly where the playhead is",onclick:()=>{alQ=v;drawStems()}},l))),
   $("span",{class:"lbl",text:"This is where"}),tg,$("button",{class:"primary",onclick:alMark},"Mark here"));alShow()}).catch(e=>{const r=document.getElementById("alrow");if(r)r.textContent=e.message});
 box.append($("div",{class:"lbl",id:"almsg",style:"color:var(--attn)"}));
 if(m.length){const tb=$("div",{style:"display:grid;grid-template-columns:1fr auto auto auto;gap:4px 12px;align-items:center;margin-top:6px"});
  m.forEach((x,i)=>tb.append($("span",{text:alLabel(x[0])}),$("span",{class:"lbl",text:fineClock(x[1])+" in your file"}),
   $("button",{class:"play",title:"Play from here",onclick:()=>{al.pos=Math.max(0,x[1]-1);alPlay()}},"▶"),
   $("button",{title:"Remove this mark",onclick:()=>setRef({marks:m.filter((_,k)=>k!==i)},true)},"✕")));
  box.append(tb,$("div",{class:"row",style:"margin-top:6px"},$("span",{class:"lbl",text:alTempo(m)||(m.length===1?"One mark sets the start; add a second to fit the tempo.":"")}),$("span",{style:"flex:1"}),
   $("button",{onclick:()=>setRef({marks:[]},true)},"Clear marks")))}
 else box.append($("div",{class:"lbl",style:"margin-top:6px",text:"Mark the song start first. A second mark later (such as the end) fits the tempo; add one per section to follow a band that speeds up and slows down."}));
 return box}
async function convertRef(f){const b=document.getElementById("convertref"),m=document.getElementById("convertmsg");
 if(b)b.disabled=true;if(m)m.textContent="Converting…";
 if(soloPlay&&(solo==="ref"||solo==="refonly")){stopSolo();solo=null}
 try{if(settingsDirty)await saveSettings();
  const r=await fetch("api/reference/convert",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({file:f})});const j=await r.json();
  if(!r.ok){toast(j.error,true);if(b)b.disabled=false;if(m)m.textContent="Couldn't convert it";return}
  delete bufP["ref:"+f];delete soloBuf["ref:"+f];delete refBuf["ref:"+f];delete keyGuess[f];S=j.song;drawStems();
  const st=document.getElementById("status");if(st)st.textContent=j.message;maybeFind()}
 catch(e){toast(e.message,true);if(b)b.disabled=false;if(m)m.textContent="Couldn't convert it"}}
function refAuxSelect(){const rc=refChoice();const sel=$("select",{class:"aux"+(rc.aux?"":" off"),onchange:e=>setRef({aux:e.target.value||null},true)},
 $("option",{value:"",text:"Not routed"}),...S.auxes.map((a,i)=>{const o=$("option",{value:a,text:(i+1)+" · "+a});if(a===rc.aux)o.selected=true;return o}));return sel}
function laneBox(kind){const [t0,t1]=laneSpan(),L=S.length||1,spb=60/S.bpm;const box=$("div",{class:"wavebox lane"},$("canvas",{width:1000,height:36,class:"wave","data-lane":kind}),
  $("div",{class:"playhead lanehead","data-t0":t0,"data-t1":t1}));
 box.onclick=e=>{const r=box.getBoundingClientRect();seek((t0+(t1-t0)*Math.max(0,Math.min(1,(e.clientX-r.left)/r.width)))/spb)};box.title="Click to move the playhead here";return box}
// the song's sections laid along the same bars as the lanes above them, so the reference can be checked against them
function secLane(){const [t0,t1]=laneSpan(),spb=60/S.bpm,box=$("div",{class:"wavebox lane seclane",title:"The song's sections. Click to move the playhead here"});
 const items=[];const first=S.sections[0];if(first&&first.start>0)items.push({name:"Count In",a:0,z:first.start,c:"var(--n25)"});
 S.sections.forEach(x=>items.push({name:x.name,a:x.start,z:x.end,c:secColor(x.name),bars:x.bars}));
 items.forEach(x=>{const a=x.a*spb,z=x.z*spb;if(z<=t0+1e-6||a>=t1-1e-6)return;const l=Math.max(a,t0),r=Math.min(z,t1);
  box.append($("div",{class:"seclbl",style:`left:${100*(l-t0)/(t1-t0)}%;width:${100*(r-l)/(t1-t0)}%;background:${x.c}`,title:x.name+(x.bars?" · "+x.bars+" bars":"")},x.name,x.bars?$("small",{text:" "+x.bars}):""))});
 box.append($("div",{class:"playhead lanehead","data-t0":t0,"data-t1":t1}));
 box.onclick=e=>{const r=box.getBoundingClientRect();seek((t0+(t1-t0)*Math.max(0,Math.min(1,(e.clientX-r.left)/r.width)))/spb)};return box}
// the Reference tab's Sections card: the song as blocks sized by bars, a playhead over them, a ▶ on each to hear it
// over the reference, and (for a song without tracks) the tools to build them in order
let refSel=null,secBusy=false;
// a song read from a set: correct what was detected (names, and where a section ends). Saved with the song, so the
// built set and every arrangement see it. Adding and removing sections isn't offered: arrangements refer to them in order.
async function secSave(body){if(secBusy)return;secBusy=true;draw();
 try{if(arrs&&arrDirty&&!(await saveArrs())){secBusy=false;draw();return}      // what isn't saved yet has to follow the sections too
  const r=await fetch(body.op==="guide-count"?"api/guide-count":body.op==="click-unit"?"api/click-unit":body.op==="guide-from"?"api/guide-from":"api/sections",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)});const j=await r.json();
  if(!r.ok)toast(j.error,true);else{S=j.song;
   for(const k of Object.keys(bufP))if(/(Guide|Click)\.wav$/i.test(k)){delete bufP[k];delete soloBuf[k]}       // the Guide or click may have been remade
   if(j.guide_notes&&j.guide_notes.length)tell("About the Guide",j.guide_notes.join("\n"));
   if(body.op==="merge"&&refSel!=null)refSel=Math.min(body.i,S.sections.length-1);
   if(refSel!=null&&refSel>=S.sections.length)refSel=S.sections.length-1;
   refPush();                                    // a download's section edits are undone like the rest
   if(refZoom==="sec"&&refSecView>=S.sections.length)refSecView=Math.max(0,S.sections.length-1);
   if(j.broken&&j.broken.length)tell("These arrangements need a look",j.broken.join(", ")+"\n\nOpen them in Arrangements and check the blocks that name a section that was merged or split.")}}
 catch(e){toast(e.message,true)}
 secBusy=false;draw()}
async function secReset(){if((await sure("Go back to the sections Bridgework found in the set? Your corrections to names, lengths and merges are dropped.","Go back",{danger:true})))secSave({op:"reset",i:0})}
const SEC_NAMES=["Intro","Verse","Verse 1","Verse 2","Pre-Chorus","Chorus","Bridge","Tag","Interlude","Instrumental","Ending"];
function playSection(i){const x=S.sections[i];if(!x)return;
 if(solo==="ref"&&soloSec===i&&(soloPlay||soloLoad)){stopSolo();solo=null;soloSec=null;updateSoloButtons();return}
 const spb=60/S.bpm,n=S.numerator||4;solo="ref";soloSec=i;soloRange=[Math.max(0,(x.start-n)*spb),x.end*spb];     // from a bar before it
 scrubBeats=soloRange[0]/spb;playStems(...soloArgs())}
