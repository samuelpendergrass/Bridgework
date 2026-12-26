// ---- the section map: where each section of the song is in your file, or that your file doesn't have it ----
// map = [[song beat from, to, seconds in your file at from, at to | null, null]]: each piece plays on its own, so a
// recording laid out differently (a part left out, an extra chorus, an edit) still lines up section by section
let mapBusy=false,mapMsg="";
function refMap(){const m=(refChoice().map||[]).filter(x=>Array.isArray(x)&&x.length===4&&+x[1]>+x[0]).map(x=>[+x[0],+x[1],x[2]==null?null:+x[2],x[3]==null?null:+x[3]]);m.sort((a,b)=>a[0]-b[0]);return m}
function hasMap(){return !!refChoice().file&&refMap().length>0}
// the stretches of the song (seconds of song time, up to the end of its last section) with none of your file under them
function refGaps(){if(!hasMap())return [];const spb=60/S.bpm,end=S.sections.length?S.sections[S.sections.length-1].end:S.length,raw=[];let b=0;
 for(const p of refMap()){if(p[0]>b+1e-6)raw.push([b,p[0]]);if(p[2]==null)raw.push([p[0],p[1]]);b=Math.max(b,p[1])}if(b<end-1e-6)raw.push([b,end]);
 const g=[];for(const x of raw){const y=[Math.max(0,x[0]),Math.min(end,x[1])];if(!(y[1]>y[0]))continue;if(g.length&&y[0]<=g[g.length-1][1]+1e-6)g[g.length-1][1]=Math.max(g[g.length-1][1],y[1]);else g.push(y)}
 const first=S.sections[0];return g.filter(x=>!(first&&x[1]<=first.start+1e-6)).map(x=>[x[0]*spb,x[1]*spb])}      // (a count-in doesn't count)
function mapRate(){const a=refChoice().map_auto;return 60/((a&&a.tempo)||S.bpm)}          // seconds of your file a song beat
function pieceFor(x){return refMap().find(p=>Math.abs(p[0]-x.start)<1e-6&&Math.abs(p[1]-x.end)<1e-6)}
function setMap(m,auto){const r={...refChoice()};
 if(m&&m.length){r.map=m.map(p=>p.map(v=>v==null?null:Math.round(v*1000)/1000));if(auto!==undefined)r.map_auto=auto}else{delete r.map;delete r.map_auto}
 putRef(r);dropRefBufs();refBuf={};markSettings();drawStems()}
// put section i at s0 seconds of your file (null: not in your file); its pace stays what it was
function setPiece(i,s0){const x=S.sections[i],old=pieceFor(x),rate=old&&old[2]!=null?(old[3]-old[2])/(old[1]-old[0]):mapRate();
 const m=refMap().filter(p=>!(p[0]<x.end-1e-6&&p[1]>x.start+1e-6));m.push(s0==null?[x.start,x.end,null,null]:[x.start,x.end,s0,s0+(x.end-x.start)*rate]);
 m.sort((a,b)=>a[0]-b[0]);const auto=refChoice().map_auto;setMap(m,auto?{...auto,ok:[...new Set([...(auto.ok||[]),i])]}:undefined)}      // (set by hand: nothing left to ask)
// where your file would be if section i followed straight on from the last part before it that plays
function straightOn(i){const x=S.sections[i],prev=refMap().filter(p=>p[1]<=x.start+1e-6&&p[2]!=null).pop();return prev?prev[3]:null}
function shiftMap(d){setMap(refMap().map(p=>p[2]==null?p:[p[0],p[1],p[2]+d,p[3]+d]))}
// the reference ends well before or after the song (as lined up now): probably laid out differently
function refLooksOff(){const rc=refChoice();if(LINE_T||!rc.file||rc.length_ok||hasMap()||!(S.ref_end>0)||!S.sections.length)return false;      // (S.ref_end is the reference's)
 const end=S.sections[S.sections.length-1].end,bar=S.numerator||4;return S.ref_end<end-2*bar||S.ref_end>end+12*bar}
const songEnd=()=>S.sections.length?S.sections[S.sections.length-1].end:S.length;
const refOffBy=()=>clock(Math.abs(S.ref_end-songEnd())*60/S.bpm);
function refOffTitle(){return S.ref_end<songEnd()?"Your reference ends "+refOffBy()+" early":"Your reference runs "+refOffBy()+" longer"}
function refLengthOk(){putRef({...refChoice(),length_ok:true});markSettings();drawStems()}
function canFind(){return S.stems.some(s=>!s.reference&&!/click|guide/i.test(s.name))}
function mapStems(){const all=S.stems.filter(s=>!s.reference&&!/click|guide|count/i.test(s.name)),
  tonal=all.filter(s=>!/drum|perc|kick|snare|cymbal|hat|tom|loop|fx|sfx|clap|shaker|tamb/i.test(s.name));return (tonal.length?tonal:all).slice(0,12)}
async function findSections(){const rc=refChoice();if(mapBusy||!rc.file)return;
 if(!canFind()){mapMsg="Finding sections needs the song's stems to compare with.";drawStems();return}
 if(soloPlay||soloLoad){stopSolo();solo=null}
 const f=rc.file;mapBusy=true;const say=t=>{mapMsg=t;const e=document.getElementById("mapmsg");if(e)e.textContent=t};say("Loading…");drawStems();
 try{const SR=11025,low=new OfflineAudioContext(1,1,SR);
  const get=async file=>{const ac=new AbortController(),tm=setTimeout(()=>ac.abort(),LOAD_TIMEOUT);let x;
   try{const r=await fetch("audio?file="+encodeURIComponent(file),{signal:ac.signal});if(!r.ok)throw new Error(r.status===404?"file not found":"error "+r.status);x=await r.arrayBuffer()}
   catch(e){throw e.name==="AbortError"?new Error("didn't load within a minute"):e}finally{clearTimeout(tm)}
   const b=await low.decodeAudioData(x),o=new Float32Array(b.length);for(let c=0;c<b.numberOfChannels;c++){const d=b.getChannelData(c);for(let i=0;i<o.length;i++)o[i]+=d[i]}return o};
  const use=mapStems(),fails=[];let mix=null,k=0;
  for(const st of use){k++;say(`Loading stems ${k} of ${use.length}: ${st.name}…`);let x;try{x=await get(st.file)}catch(e){fails.push(st.name);continue}
   if(!mix)mix=new Float32Array(Math.ceil((S.length*60/S.bpm+2)*SR));const L=Math.min(x.length,mix.length);for(let i=0;i<L;i++)mix[i]+=x[i]}
  if(!mix)throw new Error("none of the stems would load");
  say("Loading your file…");const rx=await get("ref:"+f);
  let T=tempoOf[f];if(!(T>0)){say("Listening for your file's tempo…");await new Promise(r=>setTimeout(r,0));T=detectTempo({sampleRate:SR,length:rx.length,getChannelData:()=>rx})}
  while(T>S.bpm*1.25)T/=2;while(T<S.bpm*0.8)T*=2;if(Math.abs(T/S.bpm-1)<0.003)T=S.bpm;
  const first=S.sections[0],lead=first&&first.start>0?[{start:0,end:first.start}]:[];
  const secs=[...lead,...S.sections.map(x=>({start:x.start,end:x.end}))];
  const r=await smFind(mix,rx,SR,secs,S.bpm,T,rc.key&&S.key?steps(rc.key,S.key):null,say);
  if(refChoice().file!==f){mapBusy=false;return}
  const scores=S.sections.map((_,i)=>r.scores[i+lead.length]==null?null:Math.round(r.scores[i+lead.length]*1000)/1000);
  const gone=S.sections.filter((x,i)=>r.map[i+lead.length][2]==null);
  mapBusy=false;
  if(gone.length===S.sections.length){mapMsg="None of the song's sections were found in your file.";drawStems();return}      // (an empty map would only silence it)
  mapMsg=(gone.length?`Found ${S.sections.length-gone.length} of ${S.sections.length} sections.`:"Found every section.")+(fails.length?" (Couldn't load "+fails.join(", ")+".)":"")+" Play a few to check.";
  if(!refChoice().key&&S.key&&r.steps!=null){const ki=keyRoot(S.key);if(ki!=null)putRef({...refChoice(),key:KEYNAMES[((ki-r.steps)%12+12)%12]+(isMinor(S.key)?"m":"")})}
  setMap(r.map,{scores,tempo:r.tempo,steps:r.steps})}
 catch(e){mapBusy=false;mapMsg="Couldn't finish: "+e.message;drawStems()}}
// what needs a look, each at its place on the picture: the file's length against the song's, sections your file is silent
// in (neighbours together), and weak matches. Saying it's right keeps it from being asked again.
let mapSel="";
const mapSpan=()=>Math.max(songEnd(),!hasMap()&&!LINE_T&&S.ref_end>0?S.ref_end:0);          // beats the picture shows
function mapMarks(){const end=songEnd();
 if(!hasMap())return refLooksOff()?[S.ref_end<end?
   {key:"length",from:S.ref_end,to:end,short:refOffBy()+" short",title:"Your file ends "+refOffBy()+" early",line:"It may skip a section."}:
   {key:"length",from:end,to:S.ref_end,short:refOffBy()+" extra",title:"Your file runs "+refOffBy()+" longer",line:"It may repeat a section."}]:[];
 const auto=refChoice().map_auto||{},ok=auto.ok||[],out=[];let run=null;
 S.sections.forEach((x,i)=>{const p=pieceFor(x),sc=(auto.scores||[])[i];
  if(p&&p[2]!=null||ok.includes(i)){run=null;
   if(p&&p[2]!=null&&sc!=null&&sc<0.3&&!ok.includes(i))out.push({key:"s"+i,secs:[i],from:x.start,to:x.end,weak:true,short:"Is this it?",title:"Is this "+(/\d/.test(x.name)?"":"the ")+x.name+"?",line:"Only a weak match. Have a listen."});return}
  if(run){run.secs.push(i);run.to=x.end}else{run={key:"s"+i,secs:[i],from:x.start,to:x.end,short:"Missing",line:"Your file is silent here."};out.push(run)}});
 for(const m of out)if(!m.weak){const names=[...new Set(m.secs.map(i=>S.sections[i].name))];
  m.title=m.secs.length>1&&(names.length>3||names.length<m.secs.length)?m.secs.length+" sections are missing":(names.length>1?names.slice(0,-1).join(", ")+" and ":"")+names[names.length-1]+(names.length>1?" are":" is")+" missing"}
 return out}
// these sections are right as they are
function mapOk(secs){const auto=refChoice().map_auto||{};setMap(refMap(),{scores:[],...auto,ok:[...new Set([...(auto.ok||[]),...secs])]})}
function mapPicture(marks,open){const span=mapSpan()||1,at=(a,b)=>`left:${100*a/span}%;width:${100*(b-a)/span}%`,
  look=i=>{refZoom="sec";refSecView=i;const m=marks.find(k=>k.secs&&k.secs.includes(i));if(m)mapSel=m.key;drawStems()};
 const song=$("div",{class:"mapsong"},...S.sections.map((x,i)=>$("button",{class:"mapsec"+(refZoom==="sec"&&refSecView===i?" on":""),style:at(x.start,x.end)+`;background:${secColor(x.name)}`,
   title:x.name+"\nClick to hear it or move it","aria-label":x.name+", bar "+(x.start/(S.numerator||4)+1),"aria-pressed":refZoom==="sec"&&refSecView===i?"true":"false",onclick:()=>look(i)},x.name)));
 const file=$("div",{class:"mapfile"},$("canvas",{width:1600,height:52,"data-lane":"map"}),
  ...marks.map(m=>$("button",{class:"bsm check"+(m===open?" on":""),style:at(m.from,m.to),title:m.title,"aria-label":"To check: "+m.title,"aria-pressed":m===open?"true":"false",
   onclick:()=>{mapSel=m.key;if(m.secs){refZoom="sec";refSecView=m.secs[0]}drawStems()}},bsMark("check"),$("span",{text:m.short}))));
 return $("div",{class:"mappic"},$("span",{class:"lbl",text:"Song"}),song,$("span",{class:"lbl",text:"Your file"}),file)}
function mapAsk(m){const dis=mapBusy?{disabled:""}:{},i=m.secs?m.secs[0]:-1,on=m.weak&&solo==="ref"&&soloSec===i&&soloPlay,so=i>=0?straightOn(i):null,b=(t,go,main,more)=>$("button",{class:main?"bsfix":"",...dis,onclick:go,...(more||{})},t);
 return $("div",{class:"bscard check",role:"status"},bsMark("check"),$("div",{class:"grow"},$("strong",{text:m.title}),$("div",{class:"bsline",text:m.line})),
  ...(m.key==="length"?[b("It's fine",refLengthOk),canFind()?b(mapBusy?"Finding…":"Find sections",findSections,true):null]:
   m.weak?[b(on?"❚❚ Stop":"▶ Play it",()=>playSection(i),true,{class:"bsfix mapplay","data-i":String(i),"data-idle":"▶ Play it"}),b("Not in my file",()=>setPiece(i,null)),b("It's right",()=>mapOk([i]))]:
   [so!=null?b("It's in there",()=>{refZoom="sec";refSecView=i;setPiece(i,so)},false,{title:"Play on from where the part before it ends in your file, then move it into place"}):null,b("That's right",()=>mapOk(m.secs),true)]))}
function mapCard(){const rc=refChoice();if(!rc.file)return null;const has=hasMap(),dis=mapBusy?{disabled:""}:{},n=S.numerator||4,auto=rc.map_auto||{};
 const marks=mapMarks(),open=marks.find(m=>m.key===mapSel)||marks[0];
 const card=$("div",{class:"card mapcard"},$("div",{class:"cardhead",title:has?"Each section plays from its own place in your file, here, on the Lyrics tab and in Live":"Matches each section of the song to your file, for a recording laid out differently (an album or radio version, an edit)"},$("h3",{text:"Sections in your file"}),
  $("span",{style:"flex:1"}),
  open&&open.key==="length"&&canFind()?null:$("button",{...dis,...(canFind()?{}:{disabled:"",title:"Needs the song's stems to compare with"}),onclick:findSections},mapBusy?"Finding…":has?"Find again":"Find sections"),
  has?$("button",{...dis,title:"Go back to lining up the whole file with one offset",onclick:async()=>{if((await sure("Stop lining up your file section by section?\n\nIt goes back to one offset for the whole file.","Stop",{danger:true})))setMap(null)}},"Clear"):null));
 const body=$("div",{class:"mapbody"});card.append(body);
 if(S.sections.length)body.append(mapPicture(marks,open));
 body.append($("div",{class:"lbl",id:"mapmsg",role:"status",text:mapMsg}));
 if(open)body.append(mapAsk(open));
 else if(has)body.append($("div",{class:"bscard done",role:"status"},bsMark("done"),$("div",{class:"grow"},$("strong",{text:"Lined up"}))));
 if(!has)return card;
 const rate=mapRate(),i=refZoom==="sec"?refSecView:-1,x=S.sections[i];
 const mini=(l,go,t,off)=>$("button",{class:"mini",...(t?{title:t}:{}),...dis,...(off?{disabled:""}:{}),onclick:go},l);
 if(x){const p=pieceFor(x),sc=(auto.scores||[])[i],on=solo==="ref"&&soloSec===i,isIn=!!(p&&p[2]!=null),so=straightOn(i),jump=isIn&&so!=null&&Math.abs(p[2]-so)>0.05;
  const nudge=(d,l,t)=>mini(l,()=>setPiece(i,p[2]+d),t,!isIn);
  body.append($("div",{class:"maprow"},$("span",{class:"swatch",style:`background:${secColor(x.name)}`}),$("b",{text:x.name}),
   $("button",{class:"mini play mapplay"+(on&&soloPlay?" on":""),"data-i":String(i),title:"Hear it with your file, the Guide and Click (from a bar before)",onclick:()=>playSection(i)},on&&soloPlay?"❚❚":"▶"),
   $("span",{class:"mono",text:isIn?fineClock(p[2]):"—"}),
   $("span",{class:"mapstate",text:(isIn?(sc!=null?Math.round(sc*100)+"% alike":"")+(jump?(sc!=null?" · ":"")+"from another place in your file":""):"Not in your file"),title:sc!=null?"How alike the stems and your file sound here":""}),$("span",{style:"flex:1"}),
   nudge(-n*rate,"− bar","Earlier in your file by a bar"),nudge(-rate,"− beat","Earlier by a beat"),nudge(-0.02,"−.02 s","Earlier by 0.02 s"),nudge(0.02,"+.02 s","Later by 0.02 s"),nudge(rate,"+ beat","Later by a beat"),nudge(n*rate,"+ bar","Later by a bar"),
   so!=null&&jump?mini("Straight on",()=>setPiece(i,so),"Play on from where the part before it ends in your file"):null,
   open&&open.weak&&open.secs[0]===i?null:isIn?mini("Not in file",()=>setPiece(i,null),"Your file doesn't have this part: nothing of it plays here (the Lyrics tab plays the stems)"):
    mini("In file",()=>setPiece(i,so!=null?so:x.start*rate),"Your file has this part: put it back")))}
 else body.append($("div",{class:"lbl",text:"Click a section to hear it or move it."}));
 body.append($("div",{class:"row"},$("span",{class:"lbl",text:"Move everything"}),
  ...[[-n*rate,"− bar"],[-rate,"− beat"],[-0.02,"−0.02 s"],[0.02,"+0.02 s"],[rate,"+ beat"],[n*rate,"+ bar"]].map(([d,l])=>mini(l,()=>shiftMap(d))),
  auto.tempo&&Math.abs(auto.tempo-S.bpm)>0.01?$("span",{class:"lbl",text:"Your file is about "+auto.tempo+" BPM, stretched to the song's "+S.bpm+"."}):null));
 return card}
async function maybeFind(){if(refLooksOff()&&canFind()&&!mapBusy)findSections()}
function refRowText(){const rc=refChoice(),o=rc.offset||0,n=rc.key&&S.key?steps(rc.key,S.key):0;
 return "your reference · "+(o?(o>0?"+":"")+o.toFixed(3)+" s":"no offset")+(rc.key?" · in "+rc.key+(n?` (${n>0?"+":""}${n})`:""):"")+(IN_SET.test(rc.file)&&rc.in_set!==false?"":" · not in the set")}
function drawRefRow(){const e=document.getElementById("reflbl");if(e)e.textContent=refRowText()}
function buildLine(){const d=$("details",{class:"buildline",id:"buildline"});
 if(lastBuild){d.append($("summary",{class:lastBuild.ok===false?"warn":"",text:lastBuild.msg}));if(lastBuild.log)d.append($("pre",{class:"buildlog",text:lastBuild.log}))}
 else d.append($("summary",{class:"lbl nolog",text:S.builds&&S.builds.length?"Last built: "+S.builds[S.builds.length-1]:"Not built yet",title:(S.builds||[]).join("\n")}));return d}
// at least one lyric section tapped (building needs it)
function hasTiming(){const b=(S.text&&S.text.timing&&S.text.timing.blocks)||{};return Object.values(b).some(v=>v&&(v.offsets||[]).some(x=>x!=null))}
async function buildSong(){if(!hasTiming())return;if(soloPlay){stopSolo();solo=null}if(dirty)await save();await saveSettings();lastBuild={msg:"Building…"};const old=document.getElementById("buildline");if(old)old.replaceWith(buildLine());
 try{const r=await fetch("api/build",{method:"POST",headers:{"Content-Type":"application/json"},body:"{}"});const j=await r.json();
  lastBuild=r.ok?{msg:j.message,log:j.log,ok:true}:{msg:j.error,ok:false}}catch(e){lastBuild={msg:"Build failed: "+e.message,ok:false}}
 S=await (await fetch("api/song")).json();drawStems()}
