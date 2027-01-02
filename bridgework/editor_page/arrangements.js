// ---- Arrangements: section orders kept with the song, built like Planning Center's ----
// A block is a section name, or {name, audio, lyrics}: audio = a song section chosen by hand, lyrics = a section index,
// -1 for none, missing = the lyrics that go with the audio.
let arrs=null, arrSel=0, arrDirty=false, arrLayout=null, arrLayoutKey="", pcSeqs=null, pcSeqMsg="", bsel=new Set(), banchor=null, arrBuild=null, dragData=null;
let ap=null, apP=0, apBusy=false, apSel=0;
const bn=x=>typeof x==="string"?x:x.name;
const asObj=x=>typeof x==="string"?{name:x}:{...x};
function tidyBlock(o){const r={name:o.name};if(o.audio!=null)r.audio=o.audio;if(o.lyrics!=null)r.lyrics=o.lyrics;if(o.audio!=null&&o.guide)r.guide=true;if(o.vocals===false)r.vocals=false;if(o.bars)r.bars=o.bars;if(o.fade)r.fade=o.fade;if(o.fadein)r.fadein=o.fadein;if(o.bleed)r.bleed=o.bleed;if(o.bleed&&o.hard)r.hard=true;if(o.cross){r.cross=o.cross;if(o.cut)r.cut=true}if(o.swap&&o.swap.length)r.swap=o.swap;if(o.fades&&Object.keys(o.fades).length)r.fades=o.fades;if(o.slow)r.slow=o.slow;if(o.cue!=null)r.cue=o.cue;if(o.count&&o.count.at.length)r.count=o.count;if(o.alt!=null)r.alt=o.alt;return Object.keys(r).length>1?r:r.name}
const selList=()=>[...bsel].sort((x,y)=>x-y);
function setSel(list){barSel=null;barRange=null;barRows=[];barDot=null;barPick=false;cueOpen=false;barHold=false;barFoc="";bsel=new Set(list);banchor=list.length?list[list.length-1]:null}
// the first arrangement is always the song as imported: named after its MultiTracks folder, in order, read only
function defaultArr(){// a song without tracks carries its sections' fades, so the ramps show on the strip
 const ms=S.made?S.made.sections:null;
 return {name:S.folder,sequence:S.sections.map((s,i)=>{const m=ms&&ms[i];return m&&(m.fade||m.fadein)?tidyBlock({name:s.name,fade:m.fade,fadein:m.fadein}):s.name}),locked:true,default:true}}
// Parts point at sections by number, and saving a change to the sections moves those numbers in the saved arrangements. So they're read
// again when either isn't what it was, and undo starts over: a step from before would bring the old numbers back
let arrFrom=null;
const arrSaved=()=>JSON.stringify((S.settings&&S.settings.arrangements)||[]),arrSecs=()=>JSON.stringify(S.sections.map(s=>[s.name,s.start]));
function arrInit(){const now=[arrSaved(),arrSecs()];
 if(!arrs||!VER&&!arrDirty&&arrFrom&&(arrFrom[0]!==now[0]||arrFrom[1]!==now[1])){const open=arrs&&arrSel?arrs[arrSel-1].name:"";
  arrs=JSON.parse(now[0]);arrFrom=now;arrLayoutKey="";const k=arrs.findIndex(a=>a.name===open);if(k>=0)arrSel=k+1;arrHist=[arrSnap()];arrPos=0}
 if(arrSel>arrs.length)arrSel=arrs.length}
function allArrs(){return [defaultArr(),...(arrs||[])]}      // arrs is loaded when the Arrangements tab opens; a custom song's sections can be edited before that
function curArr(){return allArrs()[arrSel]||null}
function isRO(a){return !!(a&&(a.locked||a.default))}
// shown as "Song Name [Arrangement]"; the song as downloaded is [Complete Multitracks]
function arrLabel(a){return S.title+" ["+(a.default?(S.made?"Custom Song":S.set_names&&S.set_names.base?(S.set_names.base.name||"Live projects"):"Complete Multitracks"):a.name)+"]"}
// undo: after each change, all the arrangements, the one it was made on (at), and the one open before it (was)
let arrHist=[],arrPos=-1,arrOpen=0;      // arrOpen: the arrangement on the page
const arrSnap=()=>({arrs:JSON.stringify(arrs),at:arrSel,was:arrOpen});
function arrPush(){const x=arrSnap();if(arrHist[arrPos].arrs===x.arrs)return;arrHist=arrHist.slice(0,arrPos+1);arrHist.push(x);if(arrHist.length>200)arrHist.shift();arrPos=arrHist.length-1}
// where an undone (or redone) change leaves them: on the open arrangement, unless the change was on another, or that one comes or goes
function arrAfter(step,undo,grew){const [from,to]=undo?[step.at,step.was]:[step.was,step.at];
 return grew>0?to:grew<0?(arrSel===from?to:arrSel>from?arrSel-1:arrSel):step.at}
function markArr(){if(VER){arrPush();versionTell();draw();return}arrDirty=true;arrPush();const st=document.getElementById("status");if(st)st.textContent="Unsaved changes";draw()}
function arrGo(d){if(!d||arrPos+d<0||arrPos+d>=arrHist.length)return;const step=arrHist[d<0?arrPos:arrPos+d],l=selList(),k=arrSel,n=(curArr()||{sequence:[]}).sequence.length,had=arrs.length,keep=[barRange,barRows,barDot];
 arrPos+=d;arrs=JSON.parse(arrHist[arrPos].arrs);const grew=arrs.length-had;arrSel=arrAfter(step,d<0,grew);
 if(!grew&&arrSel!==k)toast((d<0?"Undone":"Redone")+" in “"+curArr().name+"”, where that change was made.");
 if(!grew&&arrSel===k&&l.length&&curArr().sequence.length===n){setSel(l);[barRange,barRows,barDot]=keep}else setSel([]);arrBuild=null;if(VER)versionTell();else arrDirty=true;draw()}
// a song changed for one service (?version=1): the app says what it plays, and is told each change
window.addEventListener("message",e=>{const d=e.data;if(!VER||e.source!==window.parent||!d)return;
 if(d.tb==="version"&&S)versionOpen(d);else if(d.tb==="quiet"){apStop();pvStop()}});
function versionOpen(d){apStop(true);pvStop();arrs=[{name:d.name,sequence:d.sequence,locked:false}];arrSel=1;setSel([]);arrHist=[arrSnap()];arrPos=0;tab="arrange";draw()}
function versionTell(){parent.postMessage({tb:"versionChanged",sequence:arrs[0].sequence,start:arrPos===0},"*")}
if(VER)window.addEventListener("keydown",e=>{if(e.key==="Escape"&&!e.defaultPrevented&&!popOpen())parent.postMessage({tb:"versionClose"},"*")});
const arrUndo=()=>arrGo(-1),arrRedo=()=>arrGo(1);
// names as they're saved (editor_arrangements.clean_arrangements refuses the rest). What's wrong with one, for `a` itself; "" if nothing
const arrTidy=n=>String(n).replace(/\s+/g," ").trim().slice(0,60).trim();
function nameWhy(n,a){n=arrTidy(n);const same=x=>arrTidy(x.name).toLowerCase()===n.toLowerCase();
 return !n?"An arrangement needs a name.":/[/\\:*?"<>|]/.test(n)?"A name can't have / \\ : * ? \" < > or | in it.":
  same(defaultArr())?"That's the name of the song as downloaded. Pick another name.":arrs.some(x=>x!==a&&same(x))?"Another arrangement is called “"+n+"”. Pick another name.":""}
// a name that's free, from `base` and what goes after it (" copy"), which is never what's cut off when it's long
function uniqueName(base,end=""){const have=new Set(allArrs().map(a=>arrTidy(a.name).toLowerCase()));
 base=arrTidy(arrTidy(base.replace(/[/\\:*?"<>|]/g,"-")).slice(0,52-end.length))+end;
 if(!have.has(base.toLowerCase()))return base;let n=2;while(have.has((base+" "+n).toLowerCase()))n++;return base+" "+n}
function addArr(a){arrs.push(a);arrSel=arrs.length;setSel([]);arrBuild=null;markArr()}
// the song's sections, each name once (an arrangement picks the copies with the fewest cuts)
function arrPalette(){const seen=new Set();return S.sections.filter(s=>s.name).map(s=>{const first=!seen.has(s.name);seen.add(s.name);return {name:s.name,bars:s.bars,index:s.index,bar:s.bar,first}})}
function arrBlocks(){const a=curArr();return a&&arrLayout&&arrLayout.blocks&&arrLayoutKey===JSON.stringify(a.sequence)?arrLayout:null}
function arrBody(){const L=arrBlocks();return L?L.blocks.filter(b=>!b.count_in):[]}
// the Guide's audio is loaded again once cues were added to it: the file grows, often under the same name
let guideRev=null;
function guideFresh(L){const g=guideStem();if(!g||!L||!L.guide_file||L.guide_rev===guideRev)return;guideRev=L.guide_rev;for(const f of [g.file,L.guide_file]){delete bufP[f];delete soloBuf[f];delete peaksCache[f]}}
// a count that waits because another Mac is editing the song: looks again now and then, and puts it in once they've closed it
function arrWait(key){setTimeout(async()=>{if(key!==arrLayoutKey||!arrLayout||!arrLayout.held)return;const f=document.activeElement;
  if(tab==="arrange"&&!ap&&!apHeld&&!(f&&/^(INPUT|TEXTAREA|SELECT)$/.test(f.tagName)))try{const r=await fetch("api/arrangement/layout",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({sequence:JSON.parse(key)})}),j=await r.json();
   if(r.ok&&!j.held&&key===arrLayoutKey&&!ap){arrLayoutKey="";arrRelayout();return}}catch(e){}
  arrWait(key)},5000)}
let arrLaid=-1;       // the arrangement the playhead is in
async function arrRelayout(){const a=curArr();const key=a?JSON.stringify(a.sequence):"";if(key===arrLayoutKey)return;arrLayoutKey=key;
 // playing: keep going through an edit (same arrangement), picking up again at the same time in the new layout
 const keep=ap&&apSel===arrSel&&a&&a.sequence.length?apTime():null,stay=keep===null&&!ap&&arrLaid===arrSel?apP:0;arrLaid=arrSel;if(keep===null){apStop(true);apP=stay}      // stopped: the playhead stays where it was put
 if(!a||!a.sequence.length){arrLayout=null;return}
 const r=await fetch("api/arrangement/layout",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({sequence:a.sequence})});
 const j=await r.json();if(key!==arrLayoutKey)return;arrLayout=r.ok?j:{error:j.error,blocks:[]};arrLayout.of=key;
 guideFresh(j);const g=guideStem();if(g&&j.guide_file)g.file=j.guide_file;      // cues added from the cue folder
 if(arrLayout.held)arrWait(key);
 if(keep!==null){const u=apUntil;apStop();apUntil=u;if(arrLayout.beats){apP=Math.min(keep,Math.max(0,arrLayout.beats-(S.numerator||4)));apPlay();apShown=apPart(apP)}else apP=0}
 else if(!ap)apP=Math.min(apP,Math.max(0,(arrLayout.beats||0)-(S.numerator||4)));
 if(tab==="arrange")draw()}
// Arrangements › Add Ableton set: the Mac's file window picks a set; Bridgework says what it plays, then copies it
// (and the audio from its own project) into the song's Sets folder. It plays as cut, as a new arrangement, or as
// another key of the arrangement whose sections it shares. The picked set isn't moved or changed.
async function addAbleton(){
 if(arrDirty&&!(await saveArrs()))return;
 const post=async(u,b)=>{const r=await fetch(u,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(b||{})});const j=await r.json();if(!r.ok)throw new Error(j.error||("HTTP "+r.status));return j};
 let c;try{const p=await post("api/sets/pick");if(p.unsupported){toast("Picking a file needs the Mac app.",true);return}if(p.cancelled||!p.path)return;c=await post("api/sets/check",{path:p.path})}
 catch(e){toast(e.message,true);return}
 const mb=c.bytes/1048576,close=()=>w.close();let busy=false;
 const nm=$("input",{class:"txt",style:"width:100%",value:c.arrangement,"aria-label":"Arrangement name"}),msg=$("div",{class:"notice",style:"display:none"});
 const go=$("button",{class:"btn primary",...(c.problem?{disabled:""}:{}),onclick:async()=>{busy=go.disabled=true;go.textContent="Copying…";msg.style.display="none";
   try{const j=await post("api/sets/add",{path:c.path,name:nm.value});close();S=j.song;arrs=null;arrInit();
    const k=arrs.findIndex(a=>a.name===j.arrangement);if(k>=0)arrSel=k+1;draw();
    toast(j.joined?(j.arrangement?"Added as another key of “"+j.arrangement+"”: its sections are the same.":"Added as another key of the song itself: its sections are the same."):"Added the arrangement “"+j.arrangement+"”. It plays the set as it was cut.")}
   catch(e){msg.textContent=e.message;msg.style.display="";busy=go.disabled=false;go.textContent="Add to this song"}}},"Add to this song");
 const w=popup("Add Ableton set",[
  $("div",{},$("div",{style:"font-family:monospace;word-break:break-all",text:c.name}),$("div",{class:"lbl",text:c.files+" audio file"+(c.files===1?"":"s")+" · "+(mb>=1024?(mb/1024).toFixed(1)+" GB":Math.max(1,Math.round(mb))+" MB")})),
  c.problem?$("div",{class:"notice",text:c.problem}):$("label",{class:"lbl"},"Arrangement name",nm),
  c.warning&&!c.problem?$("div",{class:"notice",text:c.warning}):"",
  $("div",{class:"lbl",text:"It's copied into this song's Sets folder and plays as it was cut. If its sections match an arrangement it already has, it becomes another key of that one. The set you picked isn't moved or changed."}),
  msg,$("div",{class:"dlgbtns"},$("button",{class:"btn",onclick:close},"Cancel"),go)],{focus:c.problem?go:nm,locked:()=>busy});if(!c.problem)nm.select()}
async function saveArrs(){
 // one with a name that can't be saved holds up all of them: say which, and have it open to rename
 const k=arrs.findIndex(a=>nameWhy(a.name,a));
 if(k>=0){const why="“"+arrs[k].name+"” needs another name. "+nameWhy(arrs[k].name,arrs[k]);if(arrSel!==k+1){arrSel=k+1;setSel([])}tab="arrange";draw();
  const st=document.getElementById("status");if(st)st.textContent="Not saved: "+why;return false}
 const r=await fetch("api/arrangements",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({arrangements:arrs})});
 const j=await r.json();const st=document.getElementById("status");
 if(!r.ok){if(st)st.textContent="Not saved: "+j.error;return false}
 S.settings.arrangements=j.arrangements;arrs=JSON.parse(JSON.stringify(j.arrangements));if(arrFrom)arrFrom[0]=arrSaved();arrDirty=false;if(st)st.textContent="Saved";return true}
async function loadPcSeqs(){pcSeqs=[];pcSeqMsg="Looking in Planning Center…";draw();
 const r=await fetch("api/pc/sequences");const j=await r.json();if(!r.ok){pcSeqMsg=j.error;draw();return}
 pcSeqs=j;pcSeqMsg=j.length?"":"No arrangements with a sequence for this song in Planning Center.";draw()}
async function buildArr(){const a=curArr();if(!a||!a.sequence.length)return;if(arrDirty&&!(await saveArrs()))return;
 arrBuild={msg:"Building "+arrLabel(a)+"…"};draw();
 try{const r=await fetch("api/arrangement/build",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(a.default?{default:true}:a)});const j=await r.json();
  arrBuild=r.ok?{msg:j.message,log:j.log,ok:true}:{msg:j.error,ok:false}}catch(e){arrBuild={msg:"Build failed: "+e.message,ok:false}}
 S=await (await fetch("api/song")).json();draw();tellApp()}
// ---- editing the selected blocks ----
function seqRemoveSel(){const a=curArr();if(isRO(a)||!bsel.size)return;const l=selList();a.sequence=a.sequence.filter((_,i)=>!bsel.has(i));
 setSel(a.sequence.length?[Math.min(l[0],a.sequence.length-1)]:[]);markArr()}
function seqMoveSel(at,copy,mod){const a=curArr();if(isRO(a)||!bsel.size)return;const l=selList();
 const items=l.map(i=>{const x=JSON.parse(JSON.stringify(a.sequence[i]));return mod?mod(x,i):x});let to=at;
 if(copy)a.sequence.splice(to,0,...items);
 else{to=at-l.filter(i=>i<at).length;for(let k=l.length-1;k>=0;k--)a.sequence.splice(l[k],1);a.sequence.splice(to,0,...items)}
 setSel(items.map((_,k)=>to+k));markArr()}
function seqNudge(dir){const l=selList();if(!l.length)return;const at=dir<0?l[0]-1:l[l.length-1]+2;if(at>=0&&at<=curArr().sequence.length)seqMoveSel(at,false)}
function srcOf(i){const b=arrBody()[i];return b?b.index:null}
function copyNoLyrics(){const l=selList();if(!l.length)return;seqMoveSel(l[l.length-1]+1,true,(x,i)=>{const o=asObj(x);if(o.audio==null&&srcOf(i)!=null)o.audio=srcOf(i);o.lyrics=-1;return tidyBlock(o)})}
// lyrics on or off for the selected blocks; turning them back on gives a block the lyrics of its own name
function lyricsOff(){const a=curArr();const l=selList();return l.length&&l.every(i=>asObj(a.sequence[i]).lyrics===-1)}
function toggleLyrics(){const a=curArr();const off=lyricsOff();selList().forEach(i=>{const o=asObj(a.sequence[i]);
 if(!off)o.lyrics=-1;else{delete o.lyrics;if(o.audio!=null){const s=S.sections.find(x=>x.name===o.name&&S.text&&S.text.mapping[String(x.index)]);if(s)o.lyrics=s.index}}
 a.sequence[i]=tidyBlock(o)});markArr()}
// drop a section onto another: the target plays that audio and keeps its own lyrics. The vocal tracks are off there, as they'd
// sing the other section's words, until they're turned on
const singers=()=>S.stems.some(s=>s.vocal&&!s.reference)||((S.custom||{}).tracks||[]).some(t=>t.role==="harmony");
function borrows(i){const b=arrBody()[i];return !!(b&&b.lyrics>=0&&b.index!=null&&b.lyrics!==b.index)}
function dropOnto(t,d){const a=curArr();if(isRO(a))return;let src=null;
 if(d.add)src=d.pal.index;else{const l=selList();src=l.length===1?srcOf(l[0]):null}
 if(src==null||(!d.add&&selList()[0]===t))return;
 const o=asObj(a.sequence[t]);if(o.lyrics==null){const bt=arrBody()[t];o.lyrics=bt?bt.lyrics:-1}o.audio=src;delete o.swap;delete o.fades;if(o.lyrics>=0&&o.lyrics!==src)o.vocals=false;else delete o.vocals;a.sequence[t]=tidyBlock(o);setSel([t]);markArr()}
// the Guide of a block whose audio was taken from elsewhere stays its own; this switches to the audio's Guide
function guideOwn(){const a=curArr();const l=selList().filter(i=>asObj(a.sequence[i]).audio!=null);return l.length?l.every(i=>asObj(a.sequence[i]).guide):null}
function toggleGuide(){const a=curArr();const on=!guideOwn();selList().forEach(i=>{const o=asObj(a.sequence[i]);if(o.audio==null)return;if(on)o.guide=true;else delete o.guide;a.sequence[i]=tidyBlock(o)});markArr()}
function setAlt(v){const a=curArr();const i=selList()[0];if(i==null)return;const o=asObj(a.sequence[i]);
 if(v==null)delete o.alt;else o.alt=v;a.sequence[i]=tidyBlock(o);markArr()}
function setCue(v){const a=curArr();const i=selList()[0];if(i==null)return;const o=asObj(a.sequence[i]);
 if(v==null)delete o.cue;else o.cue=v;a.sequence[i]=tidyBlock(o);markArr()}
// where the Guide counts in to the part: {at: [[bar, beat], …], by}, [1, 1] being its start. `by` is how, as the Song tab's Guide counts
function setCount(at,by){const a=curArr(),i=selList()[0];if(i==null)return;const o=asObj(a.sequence[i]),seen=new Set();
 at=at.filter(p=>!seen.has(p.join())&&seen.add(p.join())).sort((x,y)=>x[0]-y[0]||x[1]-y[1]);
 if(at.length)o.count={at,by};else delete o.count;a.sequence[i]=tidyBlock(o);markArr()}
function countMeter(){if(S.made)return S.made;const m=String(S.meter||"").match(/^(\d+)\/(\d+)$/);return {numerator:m?+m[1]:4,denominator:m?+m[2]:4}}
const fadeText=f=>f==="all"?"the whole part":f==="pre"?"a bar before it (pre-fade)":Math.round(f*100)/100+(f===1?" bar":" bars");
function setLabel(t){const a=curArr();const i=selList()[0];t=t.trim();if(i==null||!t)return;const o=asObj(a.sequence[i]);
 if(o.audio==null&&srcOf(i)!=null)o.audio=srcOf(i);o.name=t;a.sequence[i]=tidyBlock(o);markArr()}
// drag a part's right edge: left cuts it in half (again for a quarter), right repeats it (a trimmed part goes back to full length first)
function rzStart(e,i,el){e.preventDefault();e.stopPropagation();const a=curArr();if(isRO(a))return;const b=arrBody()[i];if(!b)return;
 const N=S.numerator||4,cur=Math.round((b.end-b.start)/N),sec=S.sections.find(s=>s.index===b.index),full=sec?sec.bars:cur;
 const x0=e.clientX,w=el.getBoundingClientRect().width;el.draggable=false;let act=null;
 const hint=$("div",{class:"rzhint"});document.body.append(hint);
 const calc=f=>{if(f<=-0.3){const n=Math.max(1,Math.floor(cur/(f<=-0.65?4:2)));return n<cur?{trim:n,text:"cut to "+n+(n===1?" bar":" bars")}:null}
  if(f>=0.3){if(cur<full)return {trim:null,text:"back to the full "+full+" bars"};const c=1+Math.floor((f-0.3)/0.8);return {copies:c,text:c===1?"repeat it once":"repeat it "+c+" times"}}return null};
 const mv=ev=>{act=calc((ev.clientX-x0)/w);hint.textContent=act?act.text:"";hint.style.display=act?"":"none";hint.style.left=ev.clientX+12+"px";hint.style.top=ev.clientY+12+"px"};
 const up=()=>{window.removeEventListener("mousemove",mv);window.removeEventListener("mouseup",up);hint.remove();el.draggable=true;if(!act)return;
  const o=asObj(a.sequence[i]);
  if(act.copies){const c=JSON.parse(JSON.stringify(a.sequence[i]));for(let k=0;k<act.copies;k++)a.sequence.splice(i+1,0,JSON.parse(JSON.stringify(c)));setSel([i])}
  else{if(act.trim==null||act.trim>=full)delete o.bars;else o.bars=act.trim;a.sequence[i]=tidyBlock(o);setSel([i])}
  markArr()};
 window.addEventListener("mousemove",mv);window.addEventListener("mouseup",up)}
const fmtTime=beats=>clock(beats*60/S.bpm);
