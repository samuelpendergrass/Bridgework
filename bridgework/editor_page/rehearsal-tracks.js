// ---- rehearsal tracks: whose part each track is, and the focus and practice mixes made from them ----
// a part picked by hand wins while Settings still has it ("" = none); else the name decides
const partNow=(saved,auto)=>saved===""||(saved!=null&&(S.parts||[]).includes(saved))?saved:(auto||"");
const stemPart=s=>partNow((S.settings.rehearsal||{})[s.name],s.part_auto);
const ctPart=t=>partNow(t.rehearsal,t.part_auto);
function setStemPart(s,p){const tags=S.settings.rehearsal=S.settings.rehearsal||{};
 if(p===(s.part_auto||""))delete tags[s.name];else tags[s.name]=p;markSettings();drawStems()}
function setCtPart(t,p){if(p===(t.part_auto||""))delete t.rehearsal;else t.rehearsal=p;ctChanged()}
// the tag: click it to take the track out of its part (or put it back); ▾ picks another part
function partCell(name,cur,auto,set){const menu=$("div",{class:"menu rpmenu"});
 const open=e=>{e.stopPropagation();const was=menu.classList.contains("open");document.querySelectorAll(".menu.open").forEach(x=>x.classList.remove("open"));if(!was)menu.classList.add("open")};
 menu.append($("button",{class:"rpmore",title:"Pick whose part "+name+" is","aria-label":"Pick the rehearsal part for "+name,onclick:open},"▾"),
  $("div",{class:"items rpitems"},...[...(S.parts||[]),""].map(p=>$("button",{class:p===cur?"on":"",onclick:e=>{e.stopPropagation();menu.classList.remove("open");set(p)}},p||"None"))));
 const back=cur||auto;
 return $("span",{class:"rpcell"},
  $("button",{class:"rptag"+(cur?" on":""),"aria-pressed":cur?"true":"false",
   title:cur?name+" is the "+cur+" part. Click to take it out.":back?"Not part of any rehearsal part. Click to put it back in "+back+".":"Not part of any rehearsal part. Click to pick one.",
   onclick:e=>{if(cur)set("");else if(back)set(back);else open(e)}},cur?"✓ "+cur:"—"),menu)}
let rh=null;      // the export window: {arr, mix, off, kinds, click, guide, down, format, busy, msg, notes, done, plan}
const rhArrs=()=>[{name:null,label:arrLabel({default:true})},...((S.settings.arrangements)||[]).filter(a=>a.sequence&&a.sequence.length).map(a=>({name:a.name,label:arrLabel(a),sequence:a.sequence,bpm:a.bpm})),...(rh&&rh.own?[rh.own]:[])];       // rh.own: a service's own order, when the chat asked for it
const rhArr=()=>rhArrs().find(a=>a.name===rh.arr)||rhArrs()[0];
// spare tracks: untagged ones whose name says they're an instrument that has a tagged track (the guitar parts nobody plays)
const rhSpare=(part,auto,used)=>!part&&!!auto&&used.has(auto);
function rhUsed(){return new Set([...S.stems.filter(s=>!s.reference).map(stemPart),...((rh.plan&&rh.plan.tracks)||[]).map(t=>t.part)].filter(Boolean))}
function rhSpares(p){const used=rhUsed();return [...S.stems.filter(s=>!s.reference&&rhSpare(stemPart(s),s.part_auto,used)&&s.part_auto===p).map(s=>s.name),
 ...((rh.plan&&rh.plan.tracks)||[]).filter(t=>rhSpare(t.part,t.auto,used)&&t.auto===p).map(t=>t.name+" (custom)")]}
const RH_KEYS=["C","Db","D","Eb","E","F","F#","G","Ab","A","Bb","B"],RH_ROOT={C:0,"B#":0,"C#":1,Db:1,D:2,"D#":3,Eb:3,E:4,Fb:4,"E#":5,F:5,"F#":6,Gb:6,G:7,"G#":8,Ab:8,A:9,"A#":10,Bb:10,B:11,Cb:11};
const rhRoot=k=>{const m=/^[A-G][b#]?/.exec(k||"");return m?RH_ROOT[m[0]]:null};
const rhSteps=(from,to)=>{const d=((rhRoot(to)-rhRoot(from))%12+12)%12;return d>6?d-12:d};      // -5 .. +6, as services move keys
const rhSigned=n=>(n>0?"+":"")+n;
const rhKeeps=part=>(S.keep_parts||[]).includes(part);      // a part Settings says never changes key
// the key choices: the 12 keys by name, or semitones when the song's key isn't known
function rhKeyChoices(){if(rhRoot(S.key)==null)return [-5,-4,-3,-2,-1,0,1,2,3,4,5,6].map(n=>[n,n?rhSigned(n):"As is"]);
 const minor=/m$/.test(S.key)?"m":"",own=rhRoot(S.key);
 return RH_KEYS.map(k=>{const n=rhSteps(S.key,k);return [n,(RH_ROOT[k]===own?S.key:k+minor)+(n?"":" (song)")]})}
const rhKeyName=n=>{const c=rhKeyChoices().find(x=>x[0]===n);return c?c[1]:rhSigned(n)};
// 32-bit float WAV, so a loud sum isn't clipped on its way to the transposer
function rhFloatWav(l,r,n,sr,k){const buf=new ArrayBuffer(44+n*8),v=new DataView(buf),str=(o,t)=>{for(let i=0;i<t.length;i++)v.setUint8(o+i,t.charCodeAt(i))};
 str(0,"RIFF");v.setUint32(4,36+n*8,true);str(8,"WAVEfmt ");v.setUint32(16,16,true);v.setUint16(20,3,true);v.setUint16(22,2,true);
 v.setUint32(24,sr,true);v.setUint32(28,sr*8,true);v.setUint16(32,8,true);v.setUint16(34,32,true);str(36,"data");v.setUint32(40,n*8,true);
 const out=new Float32Array(buf,44);for(let i=0;i<n;i++){out[2*i]=l[i]*k;out[2*i+1]=r[i]*k}
 return new Blob([buf],{type:"audio/wav"})}
// move one group of tracks by its semitones, in place
async function rhPitch(g,n){let peak=0;for(let i=0;i<n;i++){const a=Math.abs(g.l[i]),b=Math.abs(g.r[i]);if(a>peak)peak=a;if(b>peak)peak=b}
 if(!peak)return;const k=0.5/peak;      // sent well under full level (rubberband turns a clipping result down), then put back
 const fast=!!(rh&&rh.fast),ac=new AbortController(),tm=fast?setTimeout(()=>ac.abort(),120000):0;let res;
 try{res=await fetch("api/rehearsal/pitch?"+new URLSearchParams({semitones:g.steps,vocal:g.vocal?1:0,fast:fast?1:0}),{method:"POST",body:rhFloatWav(g.l,g.r,n,AC.sampleRate,k),signal:ac.signal})}
 catch(e){throw e.name==="AbortError"?new Error("changing key took more than two minutes"):e}finally{clearTimeout(tm)}
 if(!res.ok){let m="";try{m=(await res.json()).error}catch(e){}throw new Error(m||"error "+res.status)}
 const b=await AC.decodeAudioData(await res.arrayBuffer()),x=b.getChannelData(0),y=b.getChannelData(Math.min(1,b.numberOfChannels-1)),m=Math.min(n,b.length);
 g.l.fill(0);g.r.fill(0);for(let i=0;i<m;i++){g.l[i]=x[i]/k;g.r[i]=y[i]/k}}
// every tagged part and the tracks in it
function rhParts(){const by={};for(const s of S.stems)if(!s.reference&&stemPart(s))(by[stemPart(s)]=by[stemPart(s)]||[]).push(s.name);
 for(const t of (rh.plan&&rh.plan.tracks)||[])if(t.part)(by[t.part]=by[t.part]||[]).push(t.name+" (custom)");
 return (S.parts||[]).filter(p=>by[p]).map(p=>[p,by[p]])}
async function rhPost(url,body){const r=await fetch(url,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)});const j=await r.json();if(!r.ok||j.error)throw new Error(j.error||"error "+r.status);return j}
async function rhLoadPlan(){const my=rh,a=rhArr();my.plan=null;my.msg="Reading the custom tracks…";rhDraw();
 try{const p=await rhPost("api/rehearsal/plan",{sequence:a.sequence||null});if(rh!==my||rhArr().name!==a.name)return;my.plan=p;my.msg="";
  if(!p.formats[my.format]&&p.formats.m4a&&!p.formats.mp3)my.format="m4a"}catch(e){if(rh===my)my.msg=e.message}
 rhDraw()}
const RH_TITLES={rehearsal:"Rehearsal tracks",full:"Reference: full band",recording:"Reference: your recording",stems:"Stems"};
const RH_REMEMBER=["kinds","click","guide","down","format"];      // kept for next time (the Service editor's export reads them too)
function rhState(mode){let spare=true,kept={};
 try{spare=!["play","keep"].includes(localStorage.getItem("bw.rhspare"));kept=JSON.parse(localStorage.getItem("bw.rhprefs"))||{}}catch(e){}
 const st={mode,spare,steps:0,arr:null,mix:S.settings.default_mix||"",off:{},kinds:{focus:true,practice:true},click:true,guide:true,down:12,format:"mp3",busy:false,msg:"",done:null,plan:null,bar:null};
 for(const k of RH_REMEMBER)if(kept[k]!=null)st[k]=k==="kinds"?{...kept[k]}:kept[k];
 if(![6,12,18].includes(st.down))st.down=12;
 if(mode==="full"){st.click=false;st.guide=true}      // something to listen to, not to play along to
 if(mode==="stems")Object.assign(st,{click:true,guide:true,ref:true,custom:true});
 return st}
function rhRemember(){if(!rh||rh.mode!=="rehearsal")return;try{localStorage.setItem("bw.rhprefs",JSON.stringify(Object.fromEntries(RH_REMEMBER.map(k=>[k,rh[k]]))))}catch(e){}}
async function rhOpen(mode,fill){if(LINE_T){LINE_T=null;lineOpen=null;stopSolo();solo=null;draw()}       // exports use the Reference, never the open line-up
 stop();stopSolo();solo=null;ctStop(true);apStop();
 if(ctSaveT)await ctFlush();
 rh=rhState(mode||"rehearsal");if(fill)fill();rhDraw();await rhLoadPlan()}
async function rhClose(){const my=rh;
 if(my&&my.busy&&(!(await ask("Stop exporting?","Stop exporting",{danger:true,no:"Keep going"}))||rh!==my||!my.busy))return;      // (finished meanwhile: it stays, to show what was saved)
 if(rh&&rh.bar)rh.bar.stop();rh=null;closePopup("rhx")}
// how far the recording's own key is from the song's (0 if either is unknown)
const rhRefSteps=()=>{const k=refChoice().key;return rhRoot(k)!=null&&rhRoot(S.key)!=null?rhSteps(k,S.key):0};
// lined up by playing some of it faster or slower, which moves its pitch too
function rhRefStretched(){const spb=60/S.bpm,pm=refMap(),m=refMarks(),off=x=>Math.abs(x-1)>0.005;
 if(pm.length)return pm.some(p=>p[2]!=null&&off((p[3]-p[2])/((p[1]-p[0])*spb)));
 return m.some((x,i)=>i&&off((x[1]-m[i-1][1])/((x[0]-m[i-1][0])*spb)))}
function rhDraw(){if(!rh||making){closePopup("rhx");return}
 const dis=rh.busy?{disabled:""}:{},mode=rh.mode,band=mode!=="recording",reh=mode==="rehearsal",stm=mode==="stems";
 const chip=(on,label,set,title)=>$("button",{class:"rhchip"+(on?" on":""),"aria-pressed":on?"true":"false",title:title||"",...dis,onclick:()=>{set();rhRemember();rhDraw()}},label);
 const row=(label,...kids)=>$("div",{class:"rhrow"},$("span",{class:"lbl",text:label}),$("div",{class:"rhchips"},...kids));
 const parts=band?rhParts():[],picked=parts.filter(([p])=>!rh.off[p]),kinds=["focus","practice"].filter(k=>rh.kinds[k]);
 const extra=stm?[]:parts.map(x=>x[0]).filter(p=>rhSpares(p).length);      // instruments with untagged tracks as well
 const n=reh?picked.length*kinds.length:stm?(rh.plan?rhStemJobs(rh).length:0):1,f=rh.plan&&rh.plan.formats,ready=rh.plan&&n&&(stm||f[rh.format]);
 const a=rhArr(),mixes_=(S.settings.mixes)||[];
 const notes=[...((band&&rh.plan&&rh.plan.notes)||[])];
 if(a.bpm&&a.bpm!==S.bpm)notes.push("This arrangement has its own tempo. The export plays at the song's "+S.bpm+" BPM.");
 if(!band&&rhRefStretched())notes.push("Your recording was lined up by changing its speed in places, so its pitch moves a little there.");
 if(!band&&rhRefSteps()&&rh.plan&&!rh.plan.pitch)notes.push("Your recording is in "+refChoice().key+" and the song is in "+S.key+". Without the transposer it stays in "+refChoice().key+".");
 if(f&&!f.mp3&&!stm)notes.push("This Mac can't make MP3s yet. Install the MP3 maker in Settings > Rehearsal"+(f.m4a?", or export M4A.":"."));
 let bar=null;if(rh.busy){if(!rh.bar)rh.bar=progBar();bar=rh.bar.el}
 popup(RH_TITLES[mode],[
  mode==="full"?$("div",{class:"lbl",text:"Every part together in one file, for the team to learn from."}):null,
  mode==="recording"?$("div",{class:"lbl",text:"The recording on the Tracks tab, cut to the arrangement's section order."}):null,
  stm?$("div",{class:"lbl",text:"Every track as its own file, cut to the arrangement and all starting together, at its own level."}):null,
  row("Arrangement",...rhArrs().map(x=>chip(x.name===a.name,x.label,()=>{rh.arr=x.name;rh.done=null;setTimeout(rhLoadPlan,0)}))),
  row("Key",...rhKeyChoices().map(([v,l])=>$("button",{class:"rhchip"+(rh.steps===v?" on":""),"aria-pressed":rh.steps===v?"true":"false",
    ...(rh.busy||(v&&!(rh.plan&&rh.plan.pitch))?{disabled:""}:{}),title:v?rhSigned(v)+" semitones":"No change",onclick:()=>{rh.steps=v;rh.done=null;rhDraw()}},l))),
  rh.plan&&!rh.plan.pitch?$("div",{class:"lbl warn",text:"To change key, install the transposer in Settings > Rehearsal."}):null,
  rh.steps?$("div",{class:"lbl",text:(rhRoot(S.key)==null?rhSigned(rh.steps)+" semitones":rhSigned(rh.steps)+" semitones from "+S.key)+(band?". Click, Guide and the tracks Settings > Rehearsal keeps at pitch (drums, percussion) don't move.":". The whole recording moves, drums included.")+" Changing key takes longer."}):null,
  band&&!stm&&(mixes_.length||rh.svcMix)?row("Levels from",...mixes_.map(m=>chip(rh.mix===m.name,m.name,()=>{rh.mix=m.name})),rh.svcMix?chip(rh.mix===rh.svcMix,"This service’s",()=>{rh.mix=rh.svcMix}):"",chip(!rh.mix,"Original",()=>{rh.mix=""})):null,
  reh?$("div",{class:"rhrow top"},$("span",{class:"lbl",text:"Parts"}),
   $("div",{class:"rhparts"},...(parts.length?parts.map(([p,names])=>$("div",{class:"rhpart"},chip(!rh.off[p],p,()=>{rh.off[p]=!rh.off[p]}),$("span",{class:"lbl"},names.join(", "),rhSpares(p).length?$("span",{class:rh.spare?"warn":"",text:" · "+(rh.spare?"muted: ":"also playing: ")+rhSpares(p).join(", ")}):""))):
    [$("span",{class:"lbl",text:"No tracks are tagged yet. Tag them on the Stem Mix or Tracks tab."})]))):null,
  band&&!stm&&mixes_.length?$("div",{class:"lbl",text:"Tagged tracks always play, even ones this mix turns off for the live player."}):null,
  extra.length?row("Untagged "+(extra.length>1?extra.slice(0,-1).join(", ")+" and "+extra[extra.length-1]:extra[0]),
   ...[[true,"Mute"],[false,"Play"]].map(([v,l])=>chip(rh.spare===v,l,()=>{rh.spare=v;try{localStorage.setItem("bw.rhspare",v?"mute":"play")}catch(e){}},
    v?"Leave these tracks out of every file":"Let these tracks play with the band"))):null,
  reh?row("Files",chip(rh.kinds.focus,"Focus",()=>{rh.kinds.focus=!rh.kinds.focus},"The part at full level, everything else turned down"),
   chip(rh.kinds.practice,"Practice",()=>{rh.kinds.practice=!rh.kinds.practice},"Everything except the part, to play along")):null,
  reh?row("Everything else",...[6,12,18].map(d=>chip(rh.down===d,"−"+d+" dB",()=>{rh.down=d}))):null,
  reh?$("div",{class:"lbl",text:"Only the focus part plays at full level. Everything else sits this far down in both files, so the volume doesn't jump between them."}):null,
  band?row("Also in",chip(rh.click,"Click",()=>{rh.click=!rh.click}),chip(rh.guide,"Guide",()=>{rh.guide=!rh.guide}),
   stm&&refChoice().file?chip(rh.ref,"Reference",()=>{rh.ref=!rh.ref},"Your recording from the Tracks tab"):"",
   stm&&rh.plan&&rh.plan.tracks.length?chip(rh.custom,"Custom tracks",()=>{rh.custom=!rh.custom}):""):null,
  stm?$("div",{class:"lbl",text:"24-bit AIFF, "+(AC||(AC=new (window.AudioContext||window.webkitAudioContext)())).sampleRate/1000+" kHz. Saved in the song's Bridgework > Stems folder."}):
  row("Format",chip(rh.format==="mp3","MP3",()=>{rh.format="mp3"}),chip(rh.format==="m4a","M4A",()=>{rh.format="m4a"})),
  ...notes.map(t=>$("div",{class:"lbl warn",text:t})),
  rh.done?$("div",{class:"rhdone"},$("div",{text:rh.done.files.length+(rh.done.files.length===1?" file":" files")+" saved in"}),$("div",{class:"lbl rhpath",text:rh.done.folder}),showBtn(rh.done.rel)):null,
  bar,
  $("div",{class:"dlgbtns"},$("span",{class:"status left",id:"rhstatus",text:rh.busy?"":rh.msg}),
   ...(rh.busy?[$("button",{class:"btn",onclick:()=>{rh.stop=true}},"Stop")]:[$("button",{class:"btn",onclick:rhClose},"Close"),
    $("button",{class:"btn primary",...(ready?{}:{disabled:""}),onclick:rhExport},reh||stm?(n?"Export "+n+(n===1?" file":" files"):"Export"):"Export")]))],{id:"rhx",width:640,dismiss:rhClose})}
// add a stretch of a track into a stereo mix: from `src` seconds in it, at `dst` seconds, with linear fades
function rhAdd(acc,buf,src,dst,dur,gain,fin,fout){const sr=buf.sampleRate;if(src<0){dst-=src;dur+=src;src=0}
 let s=Math.round(src*sr),d=Math.round(dst*sr);const len=Math.min(Math.round(dur*sr),buf.length-s,acc.l.length-d);if(!(len>0)||d<0)return;
 const full=Math.round(dur*sr),a=Math.round((fin||0)*sr),z=Math.round((fout||0)*sr);
 for(let c=0;c<2;c++){const x=buf.getChannelData(Math.min(c,buf.numberOfChannels-1)),y=c?acc.r:acc.l;
  for(let i=0;i<len;i++){let g=gain;if(a&&i<a)g*=i/a;if(z&&i>full-z)g*=Math.max(0,(full-i)/z);y[d+i]+=x[s+i]*g}}
 acc.end=Math.max(acc.end,d+len)}
// 16-bit stereo WAV at the export's level `k` (see rhHeadroom)
function rhWav(l,r,n,sr,k0){const k=(k0==null?1:k0)*32767,buf=new ArrayBuffer(44+n*4),v=new DataView(buf),str=(o,t)=>{for(let i=0;i<t.length;i++)v.setUint8(o+i,t.charCodeAt(i))};
 str(0,"RIFF");v.setUint32(4,36+n*4,true);str(8,"WAVEfmt ");v.setUint32(16,16,true);v.setUint16(20,1,true);v.setUint16(22,2,true);
 v.setUint32(24,sr,true);v.setUint32(28,sr*4,true);v.setUint16(32,4,true);v.setUint16(34,16,true);str(36,"data");v.setUint32(40,n*4,true);
 const out=new Int16Array(buf,44),c=x=>Math.max(-32767,Math.min(32767,Math.round(x*k)));for(let i=0;i<n;i++){out[2*i]=c(l[i]);out[2*i+1]=c(r[i])}
 return new Blob([buf],{type:"audio/wav"})}
async function rhExport(){const my=rh,a=rhArr();
 my.busy=true;my.stop=false;my.done=null;my.msg="";my.bar=progBar();my.bar.set(0,"Getting ready");rhDraw();
 try{const got=await (my.mode==="stems"?rhStems:rhRender)(my,a,(f,t)=>my.bar.set(f,t),()=>rh===my&&!my.stop);
  if(got)my.done=got;else my.msg="Stopped."}
 catch(e){my.msg="Couldn't export: "+e.message}
 my.bar.stop();my.bar=null;my.busy=false;if(rh===my)rhDraw()}
// one version of the song summed into groups (a part, apart by how far it moves in pitch), already in key.
// `my` is the choices (also in `rh`, which the part lists read), `report(fraction, text)` the progress.
// Returns {groups, n (samples), sr, moved (whether anything changed key)}, or null if stopped.
async function rhGroups(my,a,report,alive){
 const rec=my.mode==="recording";
 if(!AC)AC=new (window.AudioContext||window.webkitAudioContext)();
 report(0,"Getting ready");
 const L=a.sequence?await rhPost("api/arrangement/layout",{sequence:a.sequence}):null;guideFresh(L);
 if(L&&L.set&&!(L.plan&&L.plan.tracks.length))throw new Error("This arrangement's Live set has no audio Bridgework can read.");
 // a.window [from, to] (beats of the arrangement, count-in included): only that stretch, from 0 (the Service
 // editor's Listen). a.split: Click and Guide in groups of their own. my.comp: semitones the pitched groups
 // move on top (Listen plays the mix faster or slower to the service's tempo, which moves its pitch the other
 // way); Click, Guide and what keeps its pitch aren't moved for it, so a tempo change alone doesn't send them
 // all through the transposer
 const W=a.window,comp=my.comp||0,spb=60/((L&&L.set&&L.set.bpm)||S.bpm),sr=AC.sampleRate,size=Math.ceil(((W?W[1]-W[0]:(L?L.beats:S.length))*spb+15)*sr),groups={};
 const st=x=>Math.round(x*1000)/1000;
 const addW=(acc,buf,s0,d0,d1,gain,fin,fout)=>{if(!W)return rhAdd(acc,buf,s0*spb,d0*spb,(d1-d0)*spb,gain,fin*spb,fout*spb);
  const c0=Math.max(d0,W[0]),c1=Math.min(d1,W[1]);if(!(c1>c0))return;
  rhAdd(acc,buf,(s0+c0-d0)*spb,(c0-W[0])*spb,(c1-c0)*spb,gain,c0>d0?0:fin*spb,c1<d1?0:fout*spb)};
 // tracks are summed by part, and apart by how far they move in pitch (and whether they're voices)
 const group=(part,steps,vocal)=>{steps=st(steps);const k=part+"|"+steps+"|"+(steps&&vocal?1:0);return groups[k]||(groups[k]={part,steps,vocal:!!(steps&&vocal),l:new Float32Array(size),r:new Float32Array(size),end:0})};
 let k=0,total=1;
 const load=async(get,label)=>{report(0.5*k/total,"Loading "+label+" · "+(++k)+" of "+total);try{return await get()}catch(e){throw new Error(label+": "+e.message)}};
 if(rec){const f="ref:"+refChoice().file,buf=await load(()=>getBuf(f),"your recording"),off=refEff();if(!alive())return null;
  let steps=((my.steps+rhRefSteps())%12+12)%12;if(steps>6)steps-=12;if(!my.plan.pitch)steps=0;
  const acc=group("rest",steps,false);
  for(const r of L?apRegions(L,""):[{s0:0,d0:0,d1:S.length}])rhAdd(acc,buf,r.s0*spb+off,r.d0*spb,(r.d1-r.d0)*spb,1,(r.fin||0)*spb,(r.fout||0)*spb)}
 else if(L&&L.set){      // a Live set's own clips, cut together as the build plays them (at the set's tempo)
  const tr=L.plan.tracks.filter(t=>t.on!==false&&!(/guide/i.test(t.name)&&!my.guide)&&!(/click/i.test(t.name)&&!my.click));total=tr.length;
  for(const t of tr){const isG=/guide/i.test(t.name),isC=/click/i.test(t.name),cue=isG||isC,part=cue?(a.split?(isG?"guide":"click"):"cues"):stemPart({name:t.name})||"rest",
    acc=group(part,cue||rhKeeps(part)?0:my.steps+comp,/vocal|soprano|alto|tenor|bgv/i.test(t.name+" "+part)),gain=cue?1:Math.pow(10,(t.db||0)/20);
   for(const f of new Set(t.clips.map(c=>c.file))){const buf=await load(async()=>soloBuf[f]||decode(f),t.name);if(!alive())return null;
    for(const c of t.clips)if(c.file===f)addW(acc,buf,c.src,c.at,c.at+c.len,gain*Math.pow(10,(c.gain||0)/20),c.fin||0,c.fout||0)}}}
 else{const clickEnd=(L?L.click_end:S.click_end)??Infinity,guide=guideStem(),guideFile=guide&&((L&&L.guide_file)||guide.file);
  const levels=my.levels||(my.mix&&my.mix.tracks)||(((S.settings.mixes)||[]).find(m=>m.name===my.mix)||{}).tracks||{},exact=!!my.levels||my.exact;   // my.levels: a mix not saved yet; exact: heard as the Live set plays it
  const used=rhUsed(),drop=(part,auto)=>my.spare&&rhSpare(part,auto,used);
  const stems=S.stems.filter(s=>!s.reference).filter(s=>{const isG=guide&&s.file===guide.file;
   return isG?my.guide:isClick(s)?my.click:(!exact&&!!stemPart(s))||((levels[s.name]||{}).on!==false&&!drop(stemPart(s),s.part_auto))});   // a part plays even if the live mix turns it off
  const own=t=>levels["custom:"+t.id]||{},custom=my.plan.tracks.filter(t=>!drop(t.part,t.auto)&&(own(t).on!==false||!exact&&!!t.part)),files=new Set(custom.flatMap(t=>t.clips.map(c=>c.file)));total=stems.length+files.size;
  for(const s of stems){const isG=guide&&s.file===guide.file,cue=isG||isClick(s),file=isG?guideFile:s.file;
   const buf=await load(async()=>soloBuf[file]||decode(file),s.name);if(!alive())return null;
   const part=cue?(a.split?(isG?"guide":"click"):"cues"):stemPart(s)||"rest",acc=group(part,cue||s.unpitched||rhKeeps(part)?0:my.steps+comp,s.vocal||/vocal|soprano|alto|tenor/i.test(part)),lv=levels[s.name]||{},gain=cue||lv.on===false?1:Math.pow(10,(lv.db||0)/20);
   const to=!isG&&isClick(s)?clickEnd:Infinity;                   // the click stops at the End, as in the Live set
   if(!L)addW(acc,buf,0,0,Math.min(to,buf.duration/spb),gain,0,0);
   else for(const r of apRegions(L,isG?"guide":isClick(s)?"click":s.vocal?"vocal":""))if(r.d0<to)addW(acc,buf,r.s0,r.d0,Math.min(to,r.d1),gain,r.fin||0,r.fout||0)}
  for(const f of files){const k=f.startsWith("ref:")?f:"custom:"+f,buf=await load(async()=>soloBuf[k]||decode(k),"a custom take");if(!alive())return null;
   for(const t of custom)for(const c of t.clips)if(c.file===f)addW(group(t.part||"rest",t.unpitched||rhKeeps(t.part)?t.steps:my.steps+t.steps+comp,t.vocal),buf,c.src,c.at,c.at+c.len,own(t).on===false?1:Math.pow(10,(own(t).db||0)/20),c.fin||0,c.fout||0)}}
 const n=Math.max(0,...Object.values(groups).map(g=>g.end));if(!n)throw new Error("There's no audio to mix.");
 const move=Object.values(groups).filter(g=>g.steps&&g.end);
 if(my.fast){let done=0;report(0.5,"Changing key · "+move.length+" part"+(move.length===1?"":"s"));      // Listen: a few at once
  const next=async()=>{while(move.length){const g=move.shift();await rhPitch(g,n);done++;report(0.5+0.45*done/(done+move.length),"Changing key · "+done+" done")}};
  await Promise.all([next(),next(),next()]);if(!alive())return null}
 else for(const [j,g] of move.entries()){report(0.5+0.25*j/move.length,"Changing key · "+(j+1)+" of "+move.length);await rhPitch(g,n);if(!alive())return null}
 return {groups:Object.values(groups),n,sr,moved:move.length>0}}
// A part's file: the part itself at full level (focus) or left out (practice), and everything else, Click and
// Guide included, `down` dB below in both. Full band and the recording (no part) play as they are.
function rhSum(got,l,r,part,kind,down){l.fill(0);r.fill(0);const rest=Math.pow(10,-down/20);
 for(const g of got.groups){const gain=!part?1:g.part===part?(kind==="focus"?1:0):rest;
  if(gain)for(let x=0,m=Math.min(got.n,g.l.length);x<m;x++){l[x]+=g.l[x]*gain;r[x]+=g.r[x]*gain}}}
// one turn-down for every file of an export if any of them would clip, so they stay level with each other
async function rhHeadroom(got,l,r,mixes,down,alive){let peak=0;
 for(const [p,kind] of mixes){rhSum(got,l,r,p,kind,down);for(let i=0;i<got.n;i++){const a=Math.abs(l[i]),b=Math.abs(r[i]);if(a>peak)peak=a;if(b>peak)peak=b}
  await new Promise(done=>setTimeout(done,0));if(!alive())break}
 return peak>0.97?0.97/peak:1}
// mix and save one version of the song. Returns {files, folder, rel}, or null if stopped.
async function rhRender(my,a,report,alive){
 const reh=my.mode==="rehearsal";
 const parts=reh?rhParts().map(x=>x[0]).filter(p=>!my.off[p]):[""],kinds=reh?["focus","practice"].filter(k=>my.kinds[k]):[my.mode];
 const got=await rhGroups(my,a,report,alive);if(!got)return null;
 const n=got.n,from=got.moved?0.75:0.5,l=new Float32Array(n),r=new Float32Array(n),saved=[];let folder="",rel="",i=0;
 const mixes=[];for(const p of parts)for(const kind of kinds)mixes.push([p,kind]);
 report(from,"Setting the level");
 const k=await rhHeadroom(got,l,r,mixes,my.down,alive);if(!alive())return null;
 for(const [p,kind] of mixes){report(from+(1-from)*i/mixes.length,"Making "+(reh?p+" "+kind+" · "+(i+1)+" of "+mixes.length:"the file"));i++;
  await new Promise(done=>setTimeout(done,20));if(!alive())return null;
  rhSum(got,l,r,p,kind,my.down);
  const q=new URLSearchParams({arr:a.label+(my.steps?" in "+rhKeyName(my.steps):""),part:p,kind,format:my.format});
  const res=await fetch("api/rehearsal/save?"+q,{method:"POST",body:rhWav(l,r,n,got.sr,k)});const j=await res.json();
  if(!res.ok)throw new Error(j.error||"error "+res.status);saved.push(j.file);folder=j.folder;rel=j.rel;if(!alive())return null}
 report(1,"Done");
 return {files:saved,folder,rel}}
// Export > Stems: what goes in, one file each. Names are made unique (a second "Guide" is "Guide 2").
function rhStemJobs(my){const guide=guideStem(),jobs=[],seen={};
 const add=(name,j)=>{let x=name,i=1;while(seen[x.toLowerCase()])x=name+" "+(++i);seen[x.toLowerCase()]=1;jobs.push({...j,name:x})};
 for(const s of S.stems.filter(s=>!s.reference)){const isG=guide&&s.file===guide.file;if(isG?!my.guide:isClick(s)&&!my.click)continue;add(s.name,{s})}
 if(my.custom&&my.plan)for(const t of my.plan.tracks)if(t.clips.length)add(t.name,{t});
 if(my.ref&&refChoice().file)add("Reference",{ref:true});
 return jobs}
// 24-bit AIFF; `r` null for a mono file
function rhAiff(l,r,n,sr){const ch=r?2:1,bytes=n*ch*3,buf=new ArrayBuffer(54+bytes),v=new DataView(buf),u=new Uint8Array(buf),str=(o,t)=>{for(let i=0;i<t.length;i++)u[o+i]=t.charCodeAt(i)};
 str(0,"FORM");v.setUint32(4,46+bytes);str(8,"AIFF");str(12,"COMM");v.setUint32(16,18);v.setUint16(20,ch);v.setUint32(22,n);v.setUint16(26,24);
 const e=Math.floor(Math.log2(sr));v.setUint16(28,16383+e);v.setUint32(30,Math.round(sr*Math.pow(2,31-e))>>>0);v.setUint32(34,0);      // the rate as an 80-bit float
 str(38,"SSND");v.setUint32(42,8+bytes);v.setUint32(46,0);v.setUint32(50,0);
 let o=54;for(let i=0;i<n;i++)for(let c=0;c<ch;c++){let x=Math.round((c?r[i]:l[i])*8388607);if(x>8388607)x=8388607;else if(x<-8388608)x=-8388608;
  u[o++]=(x>>16)&255;u[o++]=(x>>8)&255;u[o++]=x&255}
 return new Blob([buf],{type:"audio/aiff"})}
// Export > Stems: every track on its own, cut to the arrangement (as the rehearsal mixes are) and in the key
// chosen, each saved as soon as it's made. Returns {files, folder, rel}, or null if stopped.
async function rhStems(my,a,report,alive){
 if(!AC)AC=new (window.AudioContext||window.webkitAudioContext)();
 report(0,"Getting ready");
 const L=a.sequence?await rhPost("api/arrangement/layout",{sequence:a.sequence}):null;guideFresh(L);
 if(L&&L.set)throw new Error("This arrangement plays a Live set's own clips, which can't be exported here yet.");
 const spb=60/S.bpm,sr=AC.sampleRate,size=Math.ceil(((L?L.beats:S.length)*spb+15)*sr),guide=guideStem();
 const jobs=rhStemJobs(my),arr=a.label+(my.steps?" in "+rhKeyName(my.steps):""),saved=[];let folder="",rel="";
 if(!jobs.length)throw new Error("There are no tracks to export.");
 for(const [i,j] of jobs.entries()){const step=(f,t)=>report((i+f)/jobs.length,t+" · "+(i+1)+" of "+jobs.length);
  step(0,"Loading "+j.name);
  const g={l:new Float32Array(size),r:new Float32Array(size),end:0,steps:0,vocal:false};let mono=true;
  const get=async f=>{let b;try{b=f.startsWith("ref:")?await getBuf(f):soloBuf[f]||await decode(f)}catch(e){throw new Error(j.name+": "+e.message)}if(b.numberOfChannels>1)mono=false;return b};
  if(j.ref){const buf=await get("ref:"+refChoice().file),off=refEff();
   let st=((my.steps+rhRefSteps())%12+12)%12;if(st>6)st-=12;g.steps=my.plan.pitch?st:0;
   for(const r of L?apRegions(L,""):[{s0:0,d0:0,d1:S.length}])rhAdd(g,buf,r.s0*spb+off,r.d0*spb,(r.d1-r.d0)*spb,1,(r.fin||0)*spb,(r.fout||0)*spb)}
  else if(j.t){const t=j.t;g.steps=t.unpitched||rhKeeps(t.part)?t.steps:my.steps+t.steps;g.vocal=!!(g.steps&&t.vocal);
   for(const c of t.clips){const buf=await get(c.file.startsWith("ref:")?c.file:"custom:"+c.file);if(!alive())return null;rhAdd(g,buf,c.src*spb,c.at*spb,c.len*spb,1,c.fin*spb,c.fout*spb)}}
  else{const s=j.s,isG=guide&&s.file===guide.file,cue=isG||isClick(s),file=isG?((L&&L.guide_file)||guide.file):s.file,part=stemPart(s);
   const buf=await get(file);
   g.steps=cue||s.unpitched||rhKeeps(part)?0:my.steps;g.vocal=!!(g.steps&&(s.vocal||/vocal|soprano|alto|tenor/i.test(part||"")));
   if(!L)rhAdd(g,buf,0,0,buf.duration,1);
   else for(const r of apRegions(L,isG?"guide":isClick(s)?"click":s.vocal?"vocal":""))rhAdd(g,buf,r.s0*spb,r.d0*spb,(r.d1-r.d0)*spb,1,(r.fin||0)*spb,(r.fout||0)*spb)}
  if(!alive())return null;
  if(!g.end)continue;      // nothing of it plays in this arrangement
  if(g.steps){step(0.4,"Changing key of "+j.name);await rhPitch(g,g.end);if(!alive())return null}
  step(0.8,"Saving "+j.name);
  const res=await fetch("api/stems/save?"+new URLSearchParams({arr,name:j.name}),{method:"POST",body:rhAiff(g.l,mono?null:g.r,g.end,sr)});
  const k=await res.json();if(!res.ok)throw new Error(k.error||"error "+res.status);
  saved.push(k.file);folder=k.folder;rel=k.rel;if(!alive())return null}
 report(1,"Done");
 return {files:saved,folder,rel}}
// The Service editor's whole-set export loads this page unseen (?render=1) and asks it for one song, mixed
// its way: the service's arrangement, key and mix. Nothing is drawn, saved or locked.
let rhReady=null;
// The chat's Export button: this window with what was asked for filled in, and started unless something in it needs a look first
window.bwRehearse=async(o,go)=>{await rhReady;if(rh&&rh.busy){toast("An export is running. Stop it first, or let it finish.");return}
 await rhOpen("rehearsal",()=>{const a=o.arrangement;
  if(o.sequence)rh.own={name:"\0service",label:a||"This service",sequence:o.sequence};rh.arr=o.sequence?"\0service":a||null;
  if(o.key&&rhRoot(o.key)!=null&&rhRoot(S.key)!=null)rh.steps=rhSteps(S.key,o.key);if(o.mix!=null)rh.mix=o.mix;if(o.mix&&o.mix.tracks)rh.svcMix=o.mix;
  if(o.kinds)rh.kinds={focus:o.kinds.includes("focus"),practice:o.kinds.includes("practice")};if(o.format)rh.format=o.format;
  for(const k of ["click","guide"])if((o.leave_out||[]).includes(k))rh[k]=false;
  if(o.parts.length)for(const p of S.parts||[])rh.off[p]=!o.parts.includes(p)});
 if(!go||!rh||rh.steps&&!(rh.plan&&rh.plan.pitch))return;
 const b=document.querySelector("#rhx .btn.primary:not([disabled])");if(b)b.click()};
window.bwRender=async(o,report,alive)=>{await rhReady;
 rh=rhState("rehearsal");Object.assign(rh,{click:o.click,guide:o.guide,spare:o.spare,steps:o.steps,comp:o.comp||0,fast:!!o.fast,exact:!!o.exact});
 if(o.mix!=null)rh.mix=o.mix;if(o.levels)rh.levels=o.levels;
 rh.plan=await rhPost("api/rehearsal/plan",{sequence:o.sequence});
 if((o.steps||o.comp)&&!rh.plan.pitch)throw new Error("it needs to change key. Install the transposer in Settings > Rehearsal.");
 const got=await rhGroups(rh,{sequence:o.sequence,window:o.window,split:o.split},report,alive);
 if(got&&o.cueEnd!=null)for(const g of got.groups)if(g.part==="cues"){const at=Math.max(0,Math.round(o.cueEnd*got.sr));if(at<g.l.length){g.l.fill(0,at);g.r.fill(0,at)}}
 return got&&Object.assign(got,{notes:rh.plan.notes,headroom:rhHeadroom,sum:rhSum,wav:rhWav})};
