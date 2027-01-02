// ---- the Cues tab: MIDI and OSC sent to other gear (a pedalboard, the lighting desk) while the song plays ----------
// A cue belongs to a section, as beats from its downbeat, like a lyric slide: arrangements and services play it wherever
// that section lands. They're placed by beat, so there's nothing to tap: play the song and press + Cue (or C) to drop one
// at the playhead, or drag it in the picture. Saved as they're made. What a device can be told, and what's sent, is cues.py.
const CUE_TYPES={midi:["MIDI",[["program","Program change"],["cc","Control change"],["note","Note"],["snapshot","Snapshot"]]],osc:["OSC",[["message","Message"]]]};
const CUE_NEW={note:{n:60,velocity:127},program:{n:0,bank:-1},cc:{n:0,value:127},message:{text:""},snapshot:{preset:"",snap:"",p:0,s:0}};
let cueSel=null,cueDev=null,cueHist=[],cuePos=-1,cuesDirty=false,cueTimer=null,cueSaving=null;
const CUE_ROW=29;            // px between marks under each other
const cueDevs=()=>S.cue_devices||[],cueDevice=c=>cueDevs().find(d=>d.id===c.device)||null;
// the song's sections as cues count them: with the count-in, which the other tabs leave out
function cueSecs(){const f=S.sections[0];return f&&f.start>0?[{index:0,name:"Count In",start:0,end:f.start},...S.sections]:S.sections}
const cueColor=x=>x.name==="Count In"?"var(--n25)":secColor(x.name);
const cueSec=c=>cueSecs().find(x=>x.index===c.section);
function cueWords(c){const v=c.v;return {note:()=>"Note "+v.n,program:()=>"Program "+v.n+(v.bank>=0?", bank "+v.bank:""),
 cc:()=>"CC "+v.n+" = "+v.value,snapshot:()=>v.snap+" · "+v.preset}[c.do]?.()||v.text||"Nothing typed yet"}
// why a cue won't be sent, or ""
function cueBad(c){const d=cueDevice(c),x=cueSec(c),t=(c.v.text||"").trim();if(!d)return "Its device was removed. Pick another.";
 if(!CUE_TYPES[d.type][1].some(k=>k[0]===c.do))return d.name+" can't be told this. Pick what it should do.";
 if(!x||c.at>=x.end-x.start)return "It's past the end of its section, so it won't play.";
 if(c.do==="snapshot"){const b=cueBoard(d);if(b&&!cueFind(b,c.v))return '"'+(c.v.snap||"That snapshot")+'" in '+(c.v.preset||"that preset")+" isn't on "+d.name+"'s board. Pick another."}
 if(c.do==="message"&&!(t.startsWith("/")&&t.length>1))return "An OSC message starts with /, like /light/go 1.";return ""}
// ---- a pedalboard's own setlist (boards.py): its presets and snapshots, by name, to place instead of numbers
const cueBoard=d=>d&&d.type==="midi"&&(S.cue_boards||{})[d.id]||null,cueSlot=n=>String(Math.floor(n/4)+1).padStart(2,"0")+"ABCD"[n%4];
const cuePre={};             // device id -> the preset its sounds are shown from, when it was picked here
// where a sound is on the board now, as boards.find looks for it: {preset, k}, or null
function cueFind(b,v){const like=(x,y)=>x.toLowerCase()===String(y||"").toLowerCase(),named=b.presets.filter(p=>like(p.name,v.preset));
 const p=named.find(p=>p.n===v.p)||named[0]||b.presets.find(p=>p.n===b.song),at=q=>q.snaps.findIndex(s=>s&&like(s,v.snap));
 if(p){const k=at(p);return k<0?null:{preset:p,k}}
 const all=/^snapshot \d$/i.test(v.snap)?[]:b.presets.flatMap(q=>q.snaps.flatMap((s,k)=>s&&like(s,v.snap)?[{preset:q,k}]:[]));return all.length===1?all[0]:null}
// the preset shown: the one picked, the one the song's cues use, the one named for the song, else the first
function cuePreset(d){const b=cueBoard(d);if(!b)return null;const used=S.cues.filter(c=>c.device===d.id&&c.do==="snapshot").map(c=>cueFind(b,c.v)).filter(Boolean).pop();
 return b.presets.find(p=>p.n===cuePre[d.id])||(used&&used.preset)||b.presets.find(p=>p.n===b.song)||b.presets[0]}
const cueSound=(p,k)=>({preset:p.name,snap:p.snaps[k],p:p.n,s:k});
// a sound put in a section. The board is on one sound at a time, so it takes the place of one at the same spot
function cueSnap(d,p,k,x,at){S.cues=S.cues.filter(c=>!(c.device===d.id&&c.do==="snapshot"&&c.section===x.index&&Math.abs(c.at-at)<0.01));
 cuePre[d.id]=p.n;cuePut({section:x.index,at,device:d.id,do:"snapshot",v:cueSound(p,k),label:""})}
const cueSnapHere=(d,k)=>{const p=cuePreset(d);if(p&&p.snaps[k]&&cueSecs().length)cueSnap(d,p,k,...cueHere())};
let cueHeld=null;            // the sound being dragged: {d, p, k}
// let sounds be dropped on el: on a section's downbeat, or in the picture on the nearest bar
function cueDrop(el,d,where){el.addEventListener("dragover",e=>{if(cueHeld&&(!d||cueHeld.d.id===d.id)){e.preventDefault();e.dataTransfer.dropEffect="copy";el.classList.add("drop")}});
 el.addEventListener("dragleave",()=>el.classList.remove("drop"));
 el.addEventListener("drop",e=>{el.classList.remove("drop");if(!cueHeld||(d&&cueHeld.d.id!==d.id))return;e.preventDefault();const h=cueHeld;cueHeld=null;cueSnap(h.d,h.p,h.k,...where(e))});return el}
function cueBars(beat){const [x,at]=cueAt(beat),n=S.numerator||4,last=Math.max(0,Math.ceil((x.end-x.start)/n)-1);return [x,Math.min(last,Math.round(at/n))*n]}
function cuePalette(d){const b=cueBoard(d),p=cuePreset(d),keys=d.id===cueKeysFor();
 return $("div",{class:"cueboard"},$("span",{class:"cuename",text:d.name}),
  $("select",{class:"aux","aria-label":d.name+"'s preset",title:"The preset these sounds are in",onchange:e=>{cuePre[d.id]=+e.target.value;cueDev=d.id;draw()}},...b.presets.map(q=>$("option",{value:String(q.n),...(q===p?{selected:""}:{}),text:cueSlot(q.n)+" "+q.name}))),
  ...p.snaps.flatMap((s,k)=>s?[$("button",{class:"cuesnap",draggable:"true",title:"Drag onto a section, or click to put it at the playhead"+(keys?" ("+(k+1)+")":""),onclick:()=>{cueDev=d.id;cueSnapHere(d,k)},
    ondragstart:e=>{cueHeld={d,p,k};e.dataTransfer.setData("text/plain",s);e.dataTransfer.effectAllowed="copy"},ondragend:()=>{cueHeld=null}},keys?$("small",{text:String(k+1)}):"",s)]:[]),
  $("button",{class:"cueplus","aria-haspopup":"dialog",title:b.file+", imported "+b.at,onclick:e=>cueBoardOpen(d,e.currentTarget)},"Setlist…"))}
// whose sounds 1 to 8 place
const cueKeysFor=()=>{const with_=cueDevs().filter(cueBoard);return (with_.find(d=>d.id===cueDev)||with_[0]||{}).id};
async function cueBoardSend(body){const r=await fetch("api/cue-board",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)});if(!r.ok)throw new Error(await whyNot(r));
 S.cue_boards=(await r.json()).boards}
// bring in the setlist file a guitarist exported, or a newer one. Cues find their sounds by name, so the numbers follow it
function cueBoardPick(d){const f=$("input",{type:"file",accept:".hls",style:"display:none",onchange:async()=>{const x=f.files[0];f.remove();if(!x)return;
  try{const had=!!cueBoard(d);await cueBoardSend({device:d.id,file:x.name,text:await x.text()});delete cuePre[d.id];cueDev=d.id;draw();
   const lost=S.cues.filter(c=>c.device===d.id&&c.do==="snapshot"&&cueBad(c)).length,n=cueBoard(d).presets.length;
   toast(lost?lost+(lost>1?" cues in this song don't":" cue in this song doesn't")+" match the new setlist. Look for the dashed marks.":(had?"Updated: ":"Imported ")+n+(n>1?" presets":" preset"),!!lost)}catch(e){toast(e.message,true)}}});
 document.body.append(f);f.click()}
function cueBoardOpen(d,btn){const b=cueBoard(d),set=async body=>{try{await cueBoardSend({device:d.id,...body});draw()}catch(e){toast(e.message,true)}};
 const w=popup(d.name+"'s setlist",[$("div",{class:"lbl",text:b.file+" · "+b.presets.length+" presets · imported "+b.at}),
  $("label",{class:"cuefield"},$("span",{class:"lbl",text:"Setlist on the Helix"}),$("select",{class:"aux",onchange:e=>set({bank:e.target.value===""?null:+e.target.value})},
   ...[["","Stay in the one it's on"],...Array.from({length:8},(_,k)=>[k,"Setlist "+(k+1)])].map(([v,t])=>$("option",{value:String(v),...(String(b.bank??"")===String(v)?{selected:""}:{}),text:t})))),
  $("div",{class:"lbl",text:"Used by every song. Cues find their sounds by name, so a newer export only changes the numbers sent."}),
  $("div",{class:"dlgbtns"},$("button",{class:"btn",onclick:()=>{w.close();set({remove:true})}},"Remove"),$("button",{class:"btn primary",onclick:()=>{w.close();cueBoardPick(d)}},"Import a newer one…"))],{anchor:btn,width:340})}
function cueBoardRows(){const midi=cueDevs().filter(d=>d.type==="midi"),none=midi.filter(d=>!cueBoard(d));
 return [...midi.filter(cueBoard).map(cuePalette),none.length?$("div",{class:"row"},...none.map(d=>$("button",{class:"cueplus",title:"A .hls file exported from HX Edit: pick "+d.name+"'s sounds by name instead of number",onclick:()=>cueBoardPick(d)},"Import a Helix setlist"+(midi.length>1?" for "+d.name:"")+"…"))):""]}
const hasCues=()=>!!(S.cues&&S.cues.length);
// ---- changes: undo, and saving a moment after the last one
function cueInit(){const v=JSON.stringify(S.cues=S.cues||[]);if(cueHist[cuePos]!==v){cueHist=[v];cuePos=0}}      // (a section edit moved them: a new start)
function cueChanged(){S.cues.sort((a,b)=>a.section-b.section||a.at-b.at);cueHist=cueHist.slice(0,cuePos+1);cueHist.push(JSON.stringify(S.cues));
 if(cueHist.length>200)cueHist.shift();cuePos=cueHist.length-1;cueSoon();cueDraw()}
function cueGo(d){const i=cuePos+d;if(i<0||i>=cueHist.length)return;cuePos=i;S.cues=JSON.parse(cueHist[i]);cueSoon();draw()}
function cueSoon(){cuesDirty=true;tellState();clearTimeout(cueTimer);cueTimer=setTimeout(cuesFlush,600)}
// what hasn't been saved yet, now. False when it couldn't be.
async function cuesFlush(){clearTimeout(cueTimer);while(cueSaving)await cueSaving;if(!cuesDirty)return true;
 const mine=JSON.stringify(S.cues),st=document.getElementById("status");
 cueSaving=(async()=>{try{const r=await fetch("api/cues",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({cues:S.cues})});
   if(!r.ok)throw new Error(await whyNot(r));if(JSON.stringify(S.cues)===mine)cuesDirty=false;if(st)st.textContent="Saved";tellState();return true}
  catch(e){if(st)st.textContent="Not saved: "+e.message;toast("Cues not saved: "+e.message,true);return false}})();
 const ok=await cueSaving;cueSaving=null;return ok}
// drawn after the key or click that made the change is done, with the cursor where it went
function cueDraw(){setTimeout(()=>{if(tab!=="cues")return;const k=document.activeElement&&document.activeElement.dataset.ck;draw();
 const el=k&&document.querySelector(`[data-ck="${k}"]`);if(el){el.focus({preventScroll:true});if(el.select)el.select()}},0)}
// ---- adding, moving, copying
// a new note is one more than the highest this device has in the song (the lowest unused once 127 is taken), so each fires its own thing
function cueNote(device){const used=S.cues.filter(c=>c.device===device&&c.do==="note").map(c=>c.v.n);if(!used.length)return CUE_NEW.note.n;
 const top=Math.max(...used)+1;if(top<=127)return top;for(let n=0;n<128;n++)if(!used.includes(n))return n;return 127}
function cueAdd(x,at,device){const d=cueDevs().find(y=>y.id===device)||cueDevs().find(y=>y.id===cueDev)||cueDevs()[0];if(!d){cueDevicesOpen();return}
 cueDev=d.id;const last=S.cues.filter(c=>c.device===d.id&&CUE_TYPES[d.type][1].some(k=>k[0]===c.do)).pop(),what=last?last.do:CUE_TYPES[d.type][1][0][0];
 cuePut({section:x.index,at,device:d.id,do:what,v:{...(last?last.v:CUE_NEW[what]),...(what==="note"?{n:cueNote(d.id)}:{})},label:""})}
function cuePut(c){let n=1;while(S.cues.some(o=>o.id==="c"+n))n++;S.cues.push({...c,id:"c"+n});cueSel="c"+n;cueDev=c.device;cueChanged()}
function cueAt(beat){const s=cueSecs(),x=[...s].reverse().find(y=>y.start<=beat+1e-6)||s[0];return [x,Math.round((beat-x.start)*1000)/1000]}
function cueHere(){const s=cueSecs();return cueAt(Math.max(0,Math.min(s[s.length-1].end-1,Math.round(stemTime()))))}
function cueAddHere(device){if(cueSecs().length)cueAdd(...cueHere(),device)}
function cueDelete(c){S.cues=S.cues.filter(x=>x.id!==c.id);if(cueSel===c.id)cueSel=null;cueChanged()}
const cueBase=n=>n.trim().toLowerCase().replace(/\s*\d+[a-z]?$/,"");
function cueAlike(x){return S.sections.filter(y=>y.index!==x.index&&cueBase(y.name)===cueBase(x.name))}
// a section's cues given to the sections picked, in place of theirs for the same devices at the same beats. Each is its own
// from then on: a song builds, so nothing is ever repeated or kept alike on its own.
function cueCopy(x,to){const mine=S.cues.filter(c=>c.section===x.index);let n=1;
 for(const y of to){const fit=mine.filter(c=>c.at<y.end-y.start);S.cues=S.cues.filter(o=>!(o.section===y.index&&fit.some(c=>o.device===c.device&&Math.abs(o.at-c.at)<0.01)));
  for(const c of fit){while(S.cues.some(o=>o.id==="c"+n))n++;S.cues.push({...c,id:"c"+n,v:{...c.v},section:y.index})}}
 cueChanged();toast("Copied to "+to.map(y=>y.name).join(", "))}
// which sections to copy to
function cueCopyOpen(x,btn){const go=$("button",{class:"btn primary",disabled:"",onclick:()=>{const to=boxes.filter(b=>b.el.checked).map(b=>b.y);w.close();cueCopy(x,to)}},"Copy");
 const tell=()=>{go.disabled=!boxes.some(b=>b.el.checked)},boxes=cueSecs().filter(y=>y.index!==x.index).map(y=>({y,el:$("input",{type:"checkbox",onchange:tell})})),alike=x.name==="Count In"?[]:cueAlike(x).map(y=>y.index);
 const w=popup("Copy "+x.name+"'s cues to",[$("div",{class:"cuechoices"},...boxes.map(({y,el})=>$("label",{},el,$("span",{class:"swatch",style:"background:"+cueColor(y)}),y.name))),
  $("div",{class:"lbl",text:"Each copy can be changed on its own."}),
  $("div",{class:"dlgbtns"},alike.length>1?$("button",{class:"btn",onclick:()=>{boxes.forEach(b=>{if(alike.includes(b.y.index))b.el.checked=true});tell()}},"Pick every "+x.name.replace(/\s*\d+[a-z]?$/i,"")):"",go)],{anchor:btn,width:300})}
// the cues already in the song, each once, to use one again: in a section, or at the playhead
function cueAgainOpen(where,btn){const seen=new Set(),list=$("div",{class:"cuechoices"});let w;
 cueDevs().forEach(d=>{const mine=S.cues.filter(c=>{const k=JSON.stringify([c.device,c.do,c.v,c.label]);return c.device===d.id&&c.v.text!==""&&!seen.has(k)&&seen.add(k)});if(!mine.length)return;
  list.append($("div",{class:"lbl",text:d.name}),...mine.map(c=>$("button",{onclick:()=>{w.close();const [x,at]=where;cuePut({...c,v:{...c.v},section:x.index,at})}},c.label||cueWords(c),c.label?$("small",{text:cueWords(c)}):"")))});
 w=popup("Use a cue again",[list],{anchor:btn,width:300})}
// drag a cue in the picture: to the beat, or with ⌥ to a quarter of one
function cueDrag(e,c,el,tot){if(e.button)return;e.preventDefault();const box=el.parentNode,x0=e.clientX,from=cueSec(c).start+c.at;let to=from;cueSel=c.id;cueDev=c.device;el.setPointerCapture(e.pointerId);
 el.onpointermove=ev=>{const step=ev.altKey?4:1,b=from+(ev.clientX-x0)/box.getBoundingClientRect().width*tot;if(Math.abs(ev.clientX-x0)<4&&to===from)return;
  to=Math.max(0,Math.min(tot-0.25,Math.round(b*step)/step));el.style.left=100*to/tot+"%"};
 el.onpointerup=el.onpointercancel=()=>{el.onpointermove=el.onpointerup=el.onpointercancel=null;
  if(to!==from){const [x,at]=cueAt(to);c.section=x.index;c.at=at;cueChanged()}else{draw();const r=document.querySelector(".cuerow.sel");if(r)r.scrollIntoView({block:"nearest"})}}}
// ---- the picture: the sections, the waveform, and a lane for each device
function cuePicture(){const s=cueSecs(),tot=s.length?s[s.length-1].end:S.length||1,t1=String(tot*60/S.bpm),g=$("div",{class:"cuepic"});
 const from=(e,el)=>{const r=el.getBoundingClientRect();playAt(Math.max(0,Math.min(tot,tot*(e.clientX-r.left)/r.width)))};
 const line=$("div",{class:"timeline",style:"cursor:pointer",onclick:e=>from(e,line)});s.forEach(x=>line.append($("div",{class:"tsecb",style:`left:${100*x.start/tot}%;width:${100*(x.end-x.start)/tot}%;background:${x.index===0&&x.name==="Count In"?"var(--n25)":secColor(x.name)}`,title:x.name},x.name)));
 g.append($("span"),$("div",{},line,songWave(tot)));
 cueDevs().forEach(d=>{const lane=$("div",{class:"cuelane",title:"Click to play from here"});lane.onclick=e=>{if(e.target===lane)from(e,lane)};
  if(cueBoard(d))cueDrop(lane,d,e=>{const r=lane.getBoundingClientRect();return cueBars(tot*(e.clientX-r.left)/r.width)});
  s.forEach(x=>{if(x.start>0)lane.append($("div",{class:"waveline",style:`left:${100*x.start/tot}%`}))});
  const at={};let deep=1;      // cues on the same beat go under each other
  S.cues.filter(c=>c.device===d.id&&cueSec(c)).forEach(c=>{const bad=cueBad(c),b=cueSec(c).start+c.at,k=at[b]||0;at[b]=k+1;deep=Math.max(deep,k+1);
   const el=$("button",{class:"cuemark"+(c.id===cueSel?" on":"")+(bad?" bad":""),style:`left:${100*b/tot}%;top:${3+CUE_ROW*k}px`,title:(c.label?c.label+" · ":"")+cueWords(c)+(bad?"\n"+bad:"")+"\nDrag to move it",onpointerdown:e=>cueDrag(e,c,el,tot)},(bad?"! ":"")+(c.label||c.do==="snapshot"&&c.v.snap||cueWords(c)));
   el.onkeydown=e=>{if(e.key==="Enter"){cueSel=c.id;draw()}};lane.append(el)});lane.style.height=32+CUE_ROW*(deep-1)+"px";
  lane.append($("div",{class:"playhead","data-t0":"0","data-t1":t1}));
  g.append($("span",{class:"cuename",title:CUE_TYPES[d.type][0],text:d.name}),lane)});
 return g}
// ---- the list: every section, and its cues as rows
function cueNum(c,key,o){const v=o.get?o.get():c.v[key];return $("input",{class:"txt",type:"number",min:String(o.min),max:String(o.max),step:String(o.step||1),value:v===-1&&o.blank?"":String(v),placeholder:o.blank||"","data-ck":c.id+"-"+key,
  "aria-label":o.label,title:o.title||o.label,onfocus:()=>{cueSel=c.id},onchange:e=>{const t=e.target.value.trim(),x=t===""&&o.blank?-1:+t;
   if(t===""&&!o.blank||!(x>=o.min&&x<=o.max)){if(!(x===-1&&o.blank)){toast(o.label+": "+o.min+" to "+o.max,true);e.target.value=v===-1?"":String(v);return}}
   if(o.set)o.set(x);else c.v[key]=Math.round(x);cueChanged()}})}
function cuePick(c,key,label,list,now,set){return $("select",{class:"aux","data-ck":c.id+"-"+key,"aria-label":label,title:label,onfocus:()=>{cueSel=c.id},onchange:e=>{set(e.target.value);cueChanged()}},
 ...list.map(([v,t])=>$("option",{value:String(v),...(String(v)===String(now)?{selected:""}:{}),text:t})))}
function cueFields(c){const f=t=>$("span",{class:"lbl",text:t}),v=c.v;
 const typed=(key,ph,label)=>$("input",{class:"txt cuetext",value:v.text,placeholder:ph,"data-ck":c.id+"-"+key,"aria-label":label,onfocus:()=>{cueSel=c.id},onchange:e=>{v.text=e.target.value.trim();cueChanged()}});
 const note=()=>[cueNum(c,"n",{min:0,max:127,label:"Note"}),f("velocity"),cueNum(c,"velocity",{min:1,max:127,label:"Velocity"})];
 return {note,
  program:()=>[cueNum(c,"n",{min:0,max:127,label:"Program",title:"Program 0 to 127. Gear that counts from 1 shows one more."}),f("bank"),cueNum(c,"bank",{min:0,max:127,blank:"none",label:"Bank",title:"Bank (CC 32), or empty for none"})],
  cc:()=>[cueNum(c,"n",{min:0,max:127,label:"Controller"}),f("value"),cueNum(c,"value",{min:0,max:127,label:"Value"})],
  snapshot:()=>{const d=cueDevice(c),b=cueBoard(d),now=b&&cueFind(b,v),p=b&&(now?now.preset:b.presets.find(q=>q.name===v.preset));if(!b)return [f(cueWords(c))];
   return [cuePick(c,"preset","Preset",[...(p?[]:[["",v.preset||"Pick a preset"]]),...b.presets.map(q=>[q.n,cueSlot(q.n)+" "+q.name])],p?p.n:"",x=>{const q=b.presets.find(y=>y.n===+x);if(!q)return;const k=q.snaps.findIndex(s=>s&&s.toLowerCase()===v.snap.toLowerCase());c.v=cueSound(q,k<0?q.snaps.findIndex(Boolean):k)}),
    p?cuePick(c,"snap","Snapshot",[...(now?[]:[["",v.snap||"Pick a snapshot"]]),...p.snaps.flatMap((s,k)=>s?[[k,(k+1)+" "+s]]:[])],now?now.k:"",x=>{if(x!=="")c.v=cueSound(p,+x)}):""]},
  message:()=>[typed("text","/light/go 1","OSC message: an address, then its values")]}[c.do]?.()||[]}
function cueRow(c,x){const n=S.numerator||4,bar=Math.floor(c.at/n),bad=cueBad(c),d=cueDevice(c),kinds=d?CUE_TYPES[d.type][1].filter(k=>k[0]!=="snapshot"||c.do==="snapshot"||cueBoard(d)):[],tip="Bar 1, beat 1 is the section's downbeat. Bar 0 is the bar before it, for gear that needs a moment to change.";
 const put=(b,bt)=>{const at=Math.round((b*n+bt)*1000)/1000;if(x.start+at<0)toast("That's before the song starts",true);else if(at>=x.end-x.start)toast(x.name+" ends before that",true);else c.at=at};
 const row=$("div",{class:"cuerow"+(c.id===cueSel?" sel":"")},
  $("span",{class:"lbl",text:"Bar"}),cueNum(c,"bar",{min:-3,max:999,label:"Bar",title:tip,get:()=>bar+1,set:v=>put(Math.round(v)-1,c.at-bar*n)}),
  $("span",{class:"lbl",text:"beat"}),cueNum(c,"beat",{min:1,max:n+0.75,step:0.25,label:"Beat",title:tip,get:()=>Math.round((c.at-bar*n+1)*100)/100,set:v=>put(bar,v-1)}),
  cuePick(c,"device","Device",[...(d?[]:[["","Removed"]]),...cueDevs().map(y=>[y.id,y.name])],d?d.id:"",v=>{c.device=v;cueDev=v;const y=cueDevice(c);if(y&&!CUE_TYPES[y.type][1].some(k=>k[0]===c.do)){c.do=CUE_TYPES[y.type][1][0][0];c.v={...CUE_NEW[c.do]}}}),
  kinds.length>1?cuePick(c,"do","What it does",kinds,c.do,v=>{const n=cueNote(c.device);const p=v==="snapshot"&&cuePreset(d);c.do=v;c.v={...CUE_NEW[v],...(p?cueSound(p,p.snaps.findIndex(Boolean)):{}),...(v==="note"?{n}:{})}}):$("span",{class:"lbl",text:kinds.length?kinds[0][1]:""}),
  $("span",{class:"cuevals"},...cueFields(c)),
  $("input",{class:"txt cuelabel",value:c.label,placeholder:"Label",maxlength:"60","data-ck":c.id+"-label","aria-label":"Label",onfocus:()=>{cueSel=c.id},onchange:e=>{c.label=e.target.value.trim();cueChanged()}}),
  $("button",{title:"Delete this cue","aria-label":"Delete this cue",onclick:()=>cueDelete(c)},"✕"));
 return bad?$("div",{},row,$("div",{class:"cuewhy"},bsMark("fix"),$("span",{text:bad}))):row}
function cueList(){const box=$("div",{class:"cuelist"});
 cueSecs().forEach(x=>{const mine=S.cues.filter(c=>c.section===x.index);
  box.append(cueDrop($("div",{class:"cuesec"},$("div",{class:"cuehead"},$("span",{class:"swatch",style:"background:"+cueColor(x)}),$("b",{text:x.name})),
   $("div",{class:"cuerows"},...mine.map(c=>cueRow(c,x)),$("div",{class:"row"},
    $("button",{class:"cueplus",title:"Add a cue on "+x.name+"'s downbeat",onclick:()=>cueAdd(x,0)},"+ Cue"),
    S.cues.length?$("button",{class:"cueplus",title:"Add one that's already in the song, on "+x.name+"'s downbeat","aria-haspopup":"dialog",onclick:e=>cueAgainOpen([x,0],e.currentTarget)},"Use again…"):"",
    mine.length?$("button",{class:"cueplus","aria-haspopup":"dialog",onclick:e=>cueCopyOpen(x,e.currentTarget)},"Copy to…"):""))),null,()=>[x,0]))});
 const lost=S.cues.filter(c=>!cueSec(c));
 if(lost.length)box.append($("div",{class:"cuesec"},$("div",{class:"cuehead"},bsMark("fix"),$("b",{text:"No section"})),$("div",{class:"cuerows"},...lost.map(c=>$("div",{class:"row"},$("span",{text:cueWords(c)}),$("button",{onclick:()=>cueDelete(c)},"Delete"))))));
 return box}
function drawCues(m){cueInit();const ds=cueDevs();
 const card=$("div",{class:"card"},$("div",{class:"cardhead"},$("h3",{text:"Cues"}),
  $("span",{class:"lbl",text:cueKeysFor()?"Drag a sound onto a section, or play the song and press its number":ds.length?"Play the song and press C to drop a cue at the playhead, or add one to a section":"Send MIDI and OSC to other gear while the song plays"}),$("span",{style:"flex:1"}),
  ds.length?$("button",{onclick:cueDevicesOpen},"Devices…"):""));
 if(!ds.length){card.append($("div",{class:"cueempty"},$("b",{text:"Add a device to control"}),cueTypeBtns(t=>cueDevicesOpen(t)),$("span",{class:"lbl",text:"Devices are shared by every song, so you set each one up once."})));
  m.append(pane(card,"cues",{main:true,held:()=>true}));return}
 const on=solo==="ref"&&(soloPlay||soloLoad),play=$("button",{class:"play solo-ref"+(soloPlay?" on":""),onclick:spaceToggle},on?"❚❚ Stop":"▶ Play");
 card.append($("div",{class:"cuebody"},$("div",{class:"row"},play,$("span",{id:"stemtime",class:"lbl",text:fmt(Math.floor(stemTime()))}),
   ...ds.map(d=>$("button",{title:"Add a cue for "+d.name+" at the playhead"+(d.id===(cueDev||ds[0].id)?" (C)":""),onclick:()=>cueAddHere(d.id)},"+ "+d.name)),
   S.cues.length?$("button",{title:"Add one that's already in the song, at the playhead","aria-haspopup":"dialog",onclick:e=>cueAgainOpen(cueHere(),e.currentTarget)},"Use again…"):""),
  ...cueBoardRows(),cuePicture(),cueList()));
 m.append(pane(card,"cues",{main:true}));stemTick()}
// ---- devices: shared by every song. Where a MIDI one goes is picked in the app's Settings > Production tracks, with the other outputs
const cueTypeBtns=go=>$("div",{class:"row"},...Object.entries(CUE_TYPES).map(([t,[name]])=>$("button",{onclick:()=>go(t)},"+ "+name+" device")));
function cueDevicesOpen(first){const list=JSON.parse(JSON.stringify(cueDevs())),body=$("div",{class:"cuedevs"}),app=window.parent!==window;
 const add=t=>{list.push({id:"d"+Date.now().toString(36),type:t,name:"",...(t==="osc"?{host:"127.0.0.1",port:8000}:{midi_out:"",channel:1})});show();
  setTimeout(()=>{const el=[...body.querySelectorAll(".cuedev")].pop();if(el)el.querySelector("input").focus()},0)};
 const field=(d,k,label,o={})=>$("label",{class:"cuefield"},$("span",{class:"lbl",text:label}),$("input",{class:"txt",value:String(d[k]??""),...o,oninput:e=>{d[k]=e.target.value}}));
 function show(){body.innerHTML="";list.forEach((d,i)=>{const osc=d.type==="osc";
   body.append($("div",{class:"cuedev"},$("div",{class:"row"},field(d,"name","Name",{maxlength:"40",placeholder:"Device name"}),
     osc?field(d,"host","Address",{placeholder:"192.168.1.25"}):"",osc?field(d,"port","Port",{type:"number",min:"1",max:"65535"}):"",
     $("button",{title:"Remove this device","aria-label":"Remove this device",onclick:()=>{list.splice(i,1);show()}},"✕")),
    $("div",{class:"lbl",text:osc?"OSC, sent by AbleSet Pro to this address.":d.midi_out?"MIDI, to "+d.midi_out+" on channel "+d.channel+".":"MIDI. Pick its output in Settings > Production tracks."})))})}
 if(typeof first==="string")add(first);else show();
 const save=async settings=>{done.disabled=true;try{const r=await fetch("api/cue-devices",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({devices:list})});
   if(!r.ok)throw new Error(await whyNot(r));S.cue_devices=(await r.json()).devices;w.close();draw();if(app)parent.postMessage({tb:"cueDevices",settings},"*")}catch(e){done.disabled=false;toast(e.message,true)}};
 const done=$("button",{class:"btn primary",onclick:()=>save(false)},"Save");
 const w=popup("Devices",[$("div",{class:"lbl",text:"Shared by every song in the Library."}),body,$("div",{},$("div",{class:"lbl",style:"margin-bottom:6px",text:"Add"}),cueTypeBtns(add)),
  $("div",{class:"dlgbtns"},$("button",{class:"btn",onclick:()=>w.close()},"Cancel"),app?$("button",{class:"btn",onclick:()=>save(true)},"Save and pick MIDI outputs"):"",done)],{width:720})}
document.addEventListener("keydown",e=>{if(tab!=="cues"||!S||popOpen()||/^(TEXTAREA|INPUT|SELECT)$/.test(e.target.tagName))return;
 if((e.metaKey||e.ctrlKey)&&e.key.toLowerCase()==="z"){e.preventDefault();cueGo(e.shiftKey?1:-1);return}
 if(e.metaKey||e.ctrlKey||e.altKey)return;
 if(/^[1-8]$/.test(e.key)&&!e.repeat&&cueKeysFor()){e.preventDefault();cueSnapHere(cueDevs().find(d=>d.id===cueKeysFor()),+e.key-1)}
 else if(e.key.toLowerCase()==="c"&&!e.repeat&&cueDevs().length){e.preventDefault();cueAddHere()}
 else if((e.key==="Backspace"||e.key==="Delete")&&cueSel){const c=S.cues.find(x=>x.id===cueSel);if(c){e.preventDefault();cueDelete(c)}}});
