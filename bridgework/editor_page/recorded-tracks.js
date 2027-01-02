// ---- Custom tracks: parts recorded once per core section, played at every repeat ----
let ctArm=null;   // the track the tap bar's Record records (click a track to pick it)
function ctLeft(t){return t.full?0:S.cores.filter(c=>!t.skip.includes(c.name)&&!t.takes[c.name]).length}
function ctArmed(){const T=S.custom.tracks;return T.find(t=>t.id===ctArm)||T.find(t=>ctLeft(t))||T[0]||null}
// what Record will do for the armed track, like the Lyrics tab's line
function ctPlanText(){const t=ctArmed();if(!t)return "Add a track, then Record.";
 if(ctMode==="complete")return "Complete: records "+t.name+" through the whole song in one pass.";
 const runs=ctRuns(t);if(!runs.length)return t.name+" has every section it needs. Use ● on a section to record it again.";
 return "Quick records "+t.name+": "+runs.map(r=>r.map(x=>ctTitle(ctCoreOf(x.index)||x.name)).join(" → ")).join(", then ")+"."}
let ctSaveT=null, ctRec=null, ctPlay=null, ctPos=0, ctMsg="", ctMute={}, ctBufs={}, ctDevices=null;
let ctMode="quick";try{ctMode=localStorage.getItem("tb.recmode")==="complete"?"complete":"quick"}catch(e){}
let ctIn={device:"",channel:0,latency:0};try{Object.assign(ctIn,JSON.parse(localStorage.getItem("tb.input")||"{}"))}catch(e){}
function ctSaveIn(){try{localStorage.setItem("tb.input",JSON.stringify(ctIn))}catch(e){}}
const CT_PICKUPS=[[0,"none"],[0.5,"½ beat"],[1,"1 beat"],[2,"2 beats"],[4,"1 bar"]];
function ctTitle(n){return /[a-z]/.test(n)?n:n.toLowerCase().replace(/\b\w/g,c=>c.toUpperCase())}
function ctSec(i){return S.sections.find(s=>s.index===i)}
function ctCoreOf(i){const c=S.cores.find(c=>c.sections.includes(i));return c?c.name:null}
function ctStatus(t){ctMsg=t;const e=document.getElementById("ctstatus");if(e)e.textContent=t}
// changes save straight away (takes are saved as they're recorded)
function ctChanged(redraw){clearTimeout(ctSaveT);ctSaveT=setTimeout(ctFlush,300);if(redraw!==false)draw()}
async function ctFlush(){clearTimeout(ctSaveT);ctSaveT=null;
 const r=await fetch("api/custom",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({custom:S.custom})});
 const j=await r.json();if(!r.ok){ctStatus("Not saved: "+j.error);return}if(!ctRec)S.custom=j.custom}
function ctNewTrack(){FOLDS["ed-recorded"]=true;const ids=new Set([...S.custom.tracks.map(t=>t.id),...mixes().flatMap(m=>Object.keys(m.tracks||{})).filter(k=>k.startsWith("custom:")).map(k=>k.slice(7))]);let n=1;while(ids.has("t"+n))n++;
 S.custom.tracks.push({id:"t"+n,name:"Custom track "+n,key:S.key||"",in_set:true,aux:null,pickup:1,skip:[],takes:{}});ctFlush().then(draw);draw()}
// where a track's takes play in the song (straight through), like custom_tracks.clip_regions
function ctRegions(t){const out=[];let last=-Infinity;
 S.sections.forEach(s=>{const core=ctCoreOf(s.index);if(!core||t.skip.includes(core))return;let tk=t.takes[core];
  if(!tk&&t.full&&t.full.start<=s.start&&s.end<=t.full.end+1e-6)tk={file:t.full.file,start:t.full.start,section:s.index};
  if(!tk)return;const o=ctSec(tk.section);if(!o)return;
  const len=Math.min(o.end-o.start,s.end-s.start);let head=Math.max(0,Math.min(t.pickup,o.start-tk.start,s.start-Math.max(last,0)));
  out.push({tk,src:o.start-head,dst:s.start-head,len:len+head,core,sec:s});last=s.start+len});return out}
// ---- audio: backing (as on the Lyrics tab) + the other custom tracks ----
async function ctBuf(file){if(!ctBufs[file])ctBufs[file]=getBuf("custom:"+file).catch(e=>{delete ctBufs[file];throw e});return ctBufs[file]}
function ctBeats(){if(!ctPlay)return ctPos;const t=ctPlay.offset+(AC.currentTime-ctPlay.at)-(AC.outputLatency||0);return Math.max(0,t*S.bpm/60)}
async function ctStart(from,opts={}){ctStop(true);if(al.src||soloPlay||soloLoad)stopLineUp();const my=++playGen;if(!chosen)chosen=defaultStems();ctStatus("Loading…");
 ctLoading=true;try{await loadAudio()}finally{ctLoading=false}ctLoading=true;const spb=60/S.bpm;const bufs={};
 for(const t of S.custom.tracks){if(ctMute[t.id]||(opts.except===t.id))continue;for(const r of ctRegions(t))try{bufs[r.tk.file]=await ctBuf(r.tk.file)}catch(e){}}
 ctLoading=false;if(my!==playGen)return false;ctStatus("");
 const at=AC.currentTime+0.12,off=from*spb,srcs=[];
 if(opts.countTo!=null)countIn(at,from,opts.countTo);
 if(mix){const s=AC.createBufferSource();s.buffer=mix;s.connect(out);s.start(at,Math.max(0,off));srcs.push(s)}
 chosen.filter(f=>f.startsWith("ref:")).forEach(f=>{const b=refBuf[f];if(!b)return;const o=off+refEff();const s=AC.createBufferSource();s.buffer=b;s.connect(out);if(o>=0)s.start(at,o);else s.start(at-o,0);srcs.push(s)});
 for(const t of S.custom.tracks){if(ctMute[t.id]||opts.except===t.id)continue;
  for(const r of ctRegions(t)){const b=bufs[r.tk.file];if(!b)continue;const end=r.dst+r.len;if(end<=from)continue;
   const skip=Math.max(0,from-r.dst),when=at+Math.max(0,r.dst-from)*spb,fileOff=(r.src+skip-r.tk.start)*spb,dur=(r.len-skip)*spb;
   if(fileOff<0||dur<=0)continue;const s=AC.createBufferSource();s.buffer=b;s.connect(out);s.start(when,fileOff,dur);srcs.push(s)}}
 ctPlay={srcs,at,offset:off};ctTick();return true}
function ctStop(quiet){playGen++;clicks.forEach(o=>{try{o.stop()}catch(e){}});clicks=[];
 if(ctPlay){ctPos=ctBeats();scrubBeats=ctPos;ctPlay.srcs.forEach(s=>{try{s.stop()}catch(e){}});ctPlay=null}if(!quiet)draw()}
function ctTick(){const b=ctBeats(),el=document.getElementById("ctpos");if(el)el.textContent=fmt(Math.floor(b*2)/2);
 const h=document.getElementById("cthead");if(h)h.style.left=(100*Math.min(1,b/(S.length||1)))+"%";
 if(ctRec&&ctPlay&&b>=ctRec.until){ctFinishRun(true);return}
 if(ctPlay&&b>=S.length){ctStop();ctPos=0;scrubBeats=0;stemTick();return}
 if(ctPlay){stemTick();requestAnimationFrame(ctTick)}}
// ---- recording: an AudioWorklet copies the chosen input channel ----
const CT_WORKLET=`class R extends AudioWorkletProcessor{constructor(){super();this.on=true;this.port.onmessage=e=>{if(e.data==="stop")this.on=false}}
process(i){const c=i[0]&&i[0][0];if(c&&this.on)this.port.postMessage({t:currentTime,d:c.slice(0)});return this.on}}registerProcessor("ct-rec",R)`;
let ctWorkletP=null;
async function ctOpenInput(){if(!AC)AC=new (window.AudioContext||window.webkitAudioContext)();if(AC.state==="suspended")await AC.resume();
 if(!ctWorkletP)ctWorkletP=AC.audioWorklet.addModule(URL.createObjectURL(new Blob([CT_WORKLET],{type:"application/javascript"})));await ctWorkletP;
 const stream=await navigator.mediaDevices.getUserMedia({audio:{deviceId:ctIn.device?{exact:ctIn.device}:undefined,echoCancellation:false,noiseSuppression:false,autoGainControl:false,channelCount:{ideal:Math.max(2,ctIn.channel+1)}}});
 const track=stream.getAudioTracks()[0],chs=(track.getSettings().channelCount)||1;
 if(ctDevices===null||ctDevices.some(d=>!d.label))ctDevices=(await navigator.mediaDevices.enumerateDevices()).filter(d=>d.kind==="audioinput");
 const src=AC.createMediaStreamSource(stream),split=AC.createChannelSplitter(Math.max(chs,1)),node=new AudioWorkletNode(AC,"ct-rec",{numberOfInputs:1,numberOfOutputs:1,channelCount:1,channelCountMode:"explicit"});
 const sink=AC.createGain();sink.gain.value=0;src.connect(split);split.connect(node,Math.min(ctIn.channel,Math.max(chs,1)-1),0);node.connect(sink);sink.connect(AC.destination);
 const cap={chunks:[],t0:null,node,stream,inLat:track.getSettings().latency||0};
 node.port.onmessage=e=>{if(cap.t0==null)cap.t0=e.data.t;cap.chunks.push(e.data.d)};return cap}
function ctCloseInput(cap){try{cap.node.port.postMessage("stop");cap.node.disconnect()}catch(e){}cap.stream.getTracks().forEach(t=>t.stop())}
function ctWav(chunks,rate){const n=chunks.reduce((a,c)=>a+c.length,0),buf=new ArrayBuffer(44+n*3),v=new DataView(buf);
 const w=(o,s)=>{for(let i=0;i<s.length;i++)v.setUint8(o+i,s.charCodeAt(i))};
 w(0,"RIFF");v.setUint32(4,36+n*3,true);w(8,"WAVE");w(12,"fmt ");v.setUint32(16,16,true);v.setUint16(20,1,true);v.setUint16(22,1,true);
 v.setUint32(24,rate,true);v.setUint32(28,rate*3,true);v.setUint16(32,3,true);v.setUint16(34,24,true);w(36,"data");v.setUint32(40,n*3,true);
 let o=44;for(const c of chunks)for(let i=0;i<c.length;i++){let x=Math.max(-1,Math.min(1,c[i]));x=Math.round(x<0?x*8388608:x*8388607);v.setUint8(o,x&255);v.setUint8(o+1,(x>>8)&255);v.setUint8(o+2,(x>>16)&255);o+=3}
 return new Blob([buf],{type:"audio/wav"})}
// the core sections a track still needs, as runs of back-to-back song sections (each core's first time through)
function ctRuns(t,only){const want=[];S.cores.forEach(c=>{if(only?c.name!==only:(t.full||t.skip.includes(c.name)||t.takes[c.name]))return;
  const s=ctSec(c.sections[0]);if(s)want.push(s)});
 want.sort((a,b)=>a.start-b.start);const runs=[];
 want.forEach(s=>{const r=runs[runs.length-1];if(r&&Math.abs(r[r.length-1].end-s.start)<1e-6)r.push(s);else runs.push([s])});return runs}
async function ctRecord(t,only){if(ctRec){ctFinishRun(false,true);return}if(t)ctArm=t.id;ctStop(true);await ctFlush();
 if(ctMode==="complete"&&!only){if((t.full||Object.keys(t.takes).length)&&!(await sure(`Record ${t.name} again, the whole song? Its takes are replaced.`,"Record again")))return;
  ctRec={t,runs:[S.sections.slice()],i:0,full:true};draw();ctNextRun();return}
 const runs=ctRuns(t,only);if(!runs.length){ctStatus("Nothing left to record on "+t.name+". Use ● on a section to record it again.");return}
 ctRec={t,runs,i:0};draw();ctNextRun()}
async function ctNextRun(){const R=ctRec;if(!R)return;if(R.i>=R.runs.length){ctRec=null;ctStatus("Done: "+R.t.name+" is recorded.");draw();return}
 const run=R.runs[R.i],n=S.numerator||4,first=run[0],last=run[run.length-1];
 const from=Math.max(0,first.start-PRE*n);R.until=last.end+n;R.cur=run;
 let cap;try{cap=await ctOpenInput()}catch(e){ctRec=null;ctStatus("Can't open the input: "+e.message);draw();return}
 if(ctRec!==R){ctCloseInput(cap);return}R.cap=cap;R.from=from;
 const ok=await ctStart(from,{countTo:first.start,except:R.t.id});if(!ok||ctRec!==R){ctCloseInput(cap);return}R.at=ctPlay.at;
 ctStatus("Recording "+run.map(s=>s.name).join(" → ")+"…");draw()}
// finish the run in progress: complete = it reached its end; stopping keeps the sections already played through
async function ctFinishRun(complete,stopAll){const R=ctRec;if(!R||!R.cap||R.saving)return;R.saving=true;const b=ctBeats();ctStop(true);ctCloseInput(R.cap);
 const done=R.cur.filter(s=>complete||b>=s.end);const spb=60/S.bpm;
 if(done.length&&R.cap.t0!=null){const lat=(AC.outputLatency||0)+(AC.baseLatency||0)+R.cap.inLat+(ctIn.latency||0)/1000;
  const start=R.from+(R.cap.t0-R.at-lat)/spb;
  const spans=done.map(s=>[ctCoreOf(s.index),s.index]);ctStatus("Saving the take…");
  const q=new URLSearchParams({track:R.t.id,start:String(start),cores:JSON.stringify(spans)});
  if(R.full){q.set("full","1");q.set("end",String(done[done.length-1].end))}
  const r=await fetch("api/custom/take?"+q,{method:"POST",body:ctWav(R.cap.chunks,AC.sampleRate)});const j=await r.json();
  if(!r.ok){ctRec=null;ctStatus("Take not saved: "+j.error);draw();return}S.custom=j.custom;R.t=S.custom.tracks.find(x=>x.id===R.t.id)||R.t}
 R.saving=false;R.cap=null;
 if(stopAll||!complete){ctRec=null;ctStatus(done.length?"Stopped. Kept "+done.map(s=>s.name).join(", ")+".":"Stopped. Nothing kept.");draw();return}
 R.i++;draw();ctNextRun()}
async function ctDevicesLoad(){try{ctDevices=(await navigator.mediaDevices.enumerateDevices()).filter(d=>d.kind==="audioinput");draw()}catch(e){ctDevices=[]}}
function ctBar(){const n=S.numerator||4;
 const dev=$("select",{class:"occ",title:"Audio input (your interface)",onchange:e=>{ctIn.device=e.target.value;ctSaveIn()}},$("option",{value:"",text:"Default input"}),
  ...(ctDevices||[]).map(d=>{const o=$("option",{value:d.deviceId,text:d.label||"Input "+d.deviceId.slice(0,6)});if(d.deviceId===ctIn.device)o.selected=true;return o}));
 const ch=$("select",{class:"occ",title:"Which input on the interface",onchange:e=>{ctIn.channel=+e.target.value;ctSaveIn()}},
  ...Array.from({length:16},(_,i)=>{const o=$("option",{value:i,text:"in "+(i+1)});if(i===ctIn.channel)o.selected=true;return o}));
 const lat=$("input",{class:"num",type:"number",step:"1",value:String(ctIn.latency||0),title:"If takes land late, raise this; early, lower it (milliseconds)",onchange:e=>{ctIn.latency=+e.target.value||0;ctSaveIn()}});
 const pre=$("select",{class:"occ",title:"How long it plays before each section you record, with a count-in",onchange:e=>{PRE=+e.target.value;try{localStorage.setItem("tb.preroll",PRE)}catch(x){}}},
  ...[0.5,1,1.5,2,2.5,3].map(v=>{const o=$("option",{value:v,text:(v===0.5?"½":String(v).replace(".5","½"))+(v>1?" bars":" bar")});if(v===PRE)o.selected=true;return o}));
 const hasRef=S.stems.some(s=>s.reference);const back=$("select",{class:"occ",title:"What plays behind you (the other custom tracks play too)",onchange:e=>{chosen=e.target.value==="ref"?S.stems.filter(s=>s.reference).map(s=>s.file):S.stems.filter(s=>!s.reference).map(s=>s.file);chosenKey=S.stems.map(s=>s.file).join("|")}},
  ...(hasRef?[["ref","Reference"]]:[]).concat([["stems","All stems"]]).map(([v,l])=>{const o=$("option",{value:v,text:l});if((v==="ref")===((chosen||defaultStems()).some(f=>f.startsWith("ref:"))))o.selected=true;return o}));
 const mode=$("div",{class:"seg",title:"Complete: record the whole song in one pass, every repeat as played. Quick: record each section once; it plays at every repeat."},
  ...[["complete","Complete"],["quick","Quick"]].map(([v,l])=>$("button",{class:ctMode===v?"on":"",...(ctRec?{disabled:""}:{}),onclick:()=>{ctMode=v;try{localStorage.setItem("tb.recmode",v)}catch(e){}draw()}},l)));
 const arm=ctArmed();
 const recAll=$("button",{class:"recall"+(ctRec?" on":""),...(!arm?{disabled:"",title:"Add a track first"}:{title:ctMode==="complete"?"Record "+arm.name+" through the whole song in one pass":"Record the sections "+arm.name+" still needs, each run with the pre-roll and a count-in. Click a track to pick another."}),
  onclick:()=>{if(ctRec){ctFinishRun(false,true);return}if(arm)ctRecord(arm)}},ctRec?"■ Stop recording":"● Record"+(arm?" "+arm.name:""));
 return $("div",{class:"tapbar ctbar"},mode,recAll,
  $("button",{id:"ctplay",class:"play"+(ctPlay&&!ctRec?" on":""),onclick:()=>{if(ctRec)return;ctPlay?ctStop():ctStart(ctPos).then(draw)}},ctPlay&&!ctRec?"❚❚ Pause":"▶ Play"),
  $("button",{title:"Back to the start",onclick:()=>{if(ctRec)return;ctStop(true);stopLineUp();ctPos=0;scrubBeats=0;draw()}},"⏮"),$("span",{class:"pos",id:"ctpos",text:fmt(Math.floor(ctBeats()*2)/2)}),
  $("span",{class:"lbl",text:"Backing"}),back,$("span",{class:"lbl",text:"Pre-roll"}),pre,
  $("span",{class:"lbl",text:"Input"}),dev,ch,$("span",{class:"lbl",text:"Latency ms"}),lat,
  $("span",{class:"status",id:"ctstatus",text:ctMsg}))}
function ctSongBar(){const L=S.length||1;const bar=$("div",{class:"timeline ctsong",title:"Click to move the playhead here",onclick:e=>{if(ctRec)return;const r=bar.getBoundingClientRect();
  seek(Math.max(0,Math.min(1,(e.clientX-r.left)/r.width))*L);if(!ctPlay&&!soloPlay)draw()}});
 S.sections.forEach(s=>bar.append($("div",{class:"tsecb",style:`left:${100*s.start/L}%;width:${100*(s.end-s.start)/L}%;background:${secColor(ctCoreOf(s.index)||s.name)}`,text:s.name})));
 bar.append($("div",{class:"playhead",id:"cthead",style:`left:${100*Math.min(1,ctBeats()/L)}%`}));return bar}
function ctKeySelect(t){const minor=/m$/.test(S.key||"");const sel=$("select",{class:"aux ctkey",title:"The key this track was recorded in. If it isn't the song's key, the set moves it to match.",onchange:e=>{t.key=e.target.value;ctChanged()}},
  ...KEYNAMES.map(k=>k+(minor?"m":"")).map(k=>{const o=$("option",{value:k,text:"in "+k});if(k===t.key)o.selected=true;return o}));return sel}
function ctDest(t){const cb=$("input",{type:"checkbox","aria-label":"Add "+t.name+" to the Live sets"});cb.checked=!!t.in_set;
 const sel=$("select",{class:"aux"+(t.in_set?"":" off"),title:"Which aux return it feeds in the Live set",onchange:e=>{t.aux=e.target.value||null;ctChanged()}},
  $("option",{value:"",text:"Not routed"}),...S.auxes.map(a=>$("option",{value:a,text:"→ "+a})));
 sel.value=t.aux||"";sel.disabled=!t.in_set;
 cb.onchange=()=>{t.in_set=cb.checked;sel.disabled=!cb.checked;sel.classList.toggle("off",!cb.checked);ctChanged()};
 return $("span",{class:"row nowrap",title:"Ticked: in the song's set and every service set. Unticked: rehearsal only."},
  $("label",{class:"row nowrap"},cb,$("span",{text:"Live set"})),sel)}
function ctTrack(t){const recOn=ctRec&&ctRec.t.id===t.id;const L=S.length||1;
 const name=$("input",{class:"txt ctname",value:t.name,"aria-label":"Track name",onchange:e=>{t.name=e.target.value.trim()||t.name;ctChanged()}});
 const pick=$("select",{class:"aux",title:"Keep this much before each section, for breaths and early entries",onchange:e=>{t.pickup=+e.target.value;ctChanged()}},
  ...CT_PICKUPS.map(([v,l])=>{const o=$("option",{value:v,text:"Pickup: "+l});if(v===t.pickup)o.selected=true;return o}));
 const left=t.full?0:S.cores.filter(c=>!t.skip.includes(c.name)&&!t.takes[c.name]).length;
 const role=$("select",{class:"aux",style:"width:auto","aria-label":"Role of "+t.name,onchange:e=>{t.role=e.target.value;ctChanged()}},
  ...ROLES.filter(x=>x[0]!=="reference").map(([v,l])=>$("option",{value:v,...(t.role===v?{selected:""}:{}),text:l})));
 const head=$("div",{class:"cthead"},name,role,ctKeySelect(t),ctDest(t),pick,
  $("span",{class:"row nowrap"},$("span",{class:"lbl",text:"Rehearsal"}),partCell(t.name,ctPart(t),t.part_auto||"",p=>setCtPart(t,p))),$("span",{style:"flex:1"}),
  $("button",{class:"recall"+(recOn?" on":""),...(ctRec&&!recOn?{disabled:""}:{}),title:ctMode==="complete"?"Record the whole song in one pass":"Record every section this track still needs, with pre-roll",onclick:()=>ctRecord(t)},recOn?"■ Stop":ctMode==="complete"?"● Record complete":"● Record"+(left?` (${left})`:"")),
  $("button",{class:"solo"+(ctMute[t.id]?" on":""),title:"Mute this track while playing",onclick:()=>{ctMute[t.id]=!ctMute[t.id];if(ctPlay)ctStart(ctBeats());else draw()}},"M"),
  $("button",{class:"del",title:"Delete this track and its takes",onclick:async()=>{if(!(await sure(`Delete ${t.name} and its takes?`,"Delete",{danger:true})))return;S.custom.tracks=S.custom.tracks.filter(x=>x.id!==t.id);ctChanged()}},"×"));
 const chips=$("div",{class:"ctchips"},...S.cores.map(c=>{const sk=t.skip.includes(c.name),tk=t.takes[c.name],cur=recOn&&ctRec.cur&&ctRec.cur.some(s=>ctCoreOf(s.index)===c.name);
  const reps=c.sections.length>1?` ×${c.sections.length}`:"";
  return $("div",{class:"cchip"+(sk?" skip":tk?" done":t.full?" full":" need")+(cur?" now":""),style:`border-left-color:${secColor(c.name)}`},
   $("div",{class:"cn",text:ctTitle(c.name)+reps}),
   $("div",{class:"cs",text:sk?"Nothing here":tk?"Recorded":t.full?"In the complete take":"To record"}),
   $("div",{class:"row"},
    sk?$("button",{class:"mini",title:"This track plays here after all",onclick:()=>{t.skip=t.skip.filter(x=>x!==c.name);ctChanged()}},"Needs a part"):
    $("button",{class:"mini recbtn",...(ctRec?{disabled:""}:{}),title:tk?"Record this section again":"Record just this section",onclick:()=>ctRecord(t,c.name)},"●"),
    sk?"":$("button",{class:"mini",title:"This track doesn't play in this section (e.g. no harmonies on Verse 1)",onclick:()=>{t.skip=[...t.skip,c.name];ctChanged()}},"Nothing here"),
    tk&&!sk?$("button",{class:"mini",title:"Delete this take",onclick:()=>{delete t.takes[c.name];ctChanged()}},"×"):""))}));
 const lane=$("div",{class:"ctlane"});ctRegions(t).forEach(r=>lane.append($("div",{class:"ctclip",style:`left:${100*r.dst/L}%;width:${100*r.len/L}%`,title:ctTitle(r.core)+" · from the take of bar "+r.sec.bar})));
 const armed=ctArmed()===t&&S.custom.tracks.length>1;
 return $("div",{class:"cttrack"+(recOn?" rec":"")+(armed?" armed":""),title:armed?"":"Click to record this track with the Record button above",
  onclick:e=>{if(ctRec||e.target.closest("button,input,select"))return;if(ctArm!==t.id){ctArm=t.id;draw()}}},head,lane,chips)}
function drawCustom(m){if(!chosen||chosenKey!==S.stems.map(s=>s.file).join("|")){chosen=defaultStems();chosenKey=S.stems.map(s=>s.file).join("|")}
 if(ctDevices===null&&navigator.mediaDevices){ctDevices=[];ctDevicesLoad()}
 m.append(pane($("div",{class:"card lyrpanel"},$("div",{class:"cardhead mixhead"},$("h3",{text:"Recording"})),       // the same panel as the Lyrics tab: the recording bar, its tip, then the section bar
  $("div",{class:"lyrbody"},ctBar(),$("div",{class:"recplan",text:ctPlanText()}),$("div",{class:"tlwrap",style:"margin:8px 0 6px"},ctSongBar()))),"recording",{main:true,held:()=>!!ctRec}));
 LINE_T=lineOpen&&lineOpen!=="@ref"?(S.file_tracks||[]).find(x=>x.id===lineOpen)||null:null;     // (S may have been reloaded)
 if(lineOpen&&lineOpen!=="@ref"&&!LINE_T)lineOpen=null;
 m.append(tracksCard());
 if(!S.cores.length){m.append($("p",{class:"empty",text:"This song has no sections yet."}));refAfter();return}
 const card=$("div",{class:"card"},$("div",{class:"cardhead"},$("h3",{text:"Recorded tracks"}),
  $("span",{class:"lbl",text:(S.custom.tracks.length?S.custom.tracks.length+" track"+(S.custom.tracks.length===1?"":"s")+" · ":"")+(ctMode==="complete"?"Complete: record the whole song in one pass; every repeat plays as you played it. ● on a section patches just that section.":
   "Quick: record each section once; it plays at every repeat and in every arrangement.")+" Mark the sections a track sits out as “Nothing here”."}),
  $("span",{style:"flex:1"}),$("button",{class:"addref",onclick:ctNewTrack},"● Record a track")));
 if(!S.custom.tracks.length)card.append($("p",{class:"empty",style:"padding:24px 14px",text:"Nothing recorded yet. Record a harmony, a house bass part, anything the stems don't have."}));
 S.custom.tracks.forEach(t=>card.append(ctTrack(t)));m.append(pane(card,"recorded",{held:()=>!!ctRec}));refAfter()}
function refAfter(){drawRefCanvases();stemTick();if(refChoice().file)guessKey(false)}
