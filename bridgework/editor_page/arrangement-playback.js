// ---- playing the arrangement ----
let apShown=null,      // the part the section panel went to last, as it plays
 apHand=0,apHeld=false;      // when something was last pressed, and whether it still is
addEventListener("pointerdown",()=>{apHand=Date.now();apHeld=true},true);for(const e of ["pointerup","pointercancel","blur"])addEventListener(e,()=>apHeld=false,true);addEventListener("keydown",()=>apHand=Date.now(),true);
// the part playing at a beat: its place in the arrangement
function apPart(beat){const k=arrBody().findIndex(b=>beat>=b.start-1e-6&&beat<b.end-1e-6);return k<0?null:k}
// The section panel shows the part that plays, from where each one starts. Another picked by hand stays until the next one starts, and it
// waits while something is being changed: a drag, typing, a list that's open, bars picked and not used yet, or a change a moment ago
function apFollow(){const a=curArr();if(!a||isRO(a))return;const i=apPart(apTime());if(i==null||i===apShown)return;const f=document.activeElement;
 if(apHeld||dragData||addAt!=null||bsel.size>1||barPick||barHold&&barRange||(barSel!=null||barDot)&&Date.now()-apHand<8000||f&&/^(INPUT|TEXTAREA|SELECT)$/.test(f.tagName))return;
 apShown=i;if(bsel.size===1&&bsel.has(i))return;const r=barRows;setSel([i]);barRows=r;draw()}
let apUntil=null;      // where it stops by itself: the end of the section being played (barPlay)
function apTime(){return ap?ap.p0+(AC.currentTime-ap.at)*(ap.bpm||S.bpm)/60:apP}
function apStop(reset){if(ap){const L=arrLayout;apP=Math.min(apTime(),L&&L.beats?L.beats:0);ap.srcs.forEach(x=>{try{x.stop()}catch(e){}});ap=null;apUntil=null;apShown=null}if(reset)apP=0;apPaint()}
// runs of the song played straight on; the Guide switches a bar early at every cut
function apRegions(L,kind,name){const n=S.numerator||4,out=[];
 if((kind===""||kind==="vocal")&&L.regions)return ((L.regions.tracks||{})[name]||L.regions[kind===""?"stems":"vocal"]).map(r=>({s0:r.s0,s1:r.s1,d0:r.d0,d1:r.d1,fin:r.fin||0,fout:r.fout||0}));
 L.blocks.forEach(b=>{if(kind==="vocal"&&(b.no_lyrics||b.no_vocals))return;if(kind==="guide"&&b.guide_off)return;let s0=b.src_start,s1=b.src_end;
  if(kind==="guide"&&b.guide){s0=b.guide[0];s1=s0+Math.min(b.src_end-b.src_start,b.guide[1]-b.guide[0])}
  const l=out[out.length-1];
  if(l&&Math.abs(l.s1-s0)<1e-6&&Math.abs(l.d1-b.start)<1e-6){l.s1=s1;l.d1=b.start+(s1-s0)}else out.push({s0,s1,d0:b.start,d1:b.start+(s1-s0)})});
 if(kind==="guide"){for(let k=1;k<out.length;k++){const p=out[k-1],c=out[k],lead=Math.min(n,c.s0,p.s1-p.s0);p.s1-=lead;p.d1-=lead;c.s0-=lead;c.d0-=lead}}
 return out}
// what the arrangement plays: the stems with or without Click and Guide, or the reference (with the Guide)
const AP_MIX=[["cgt","Click + Guide + Tracks"],["gt","Guide + Tracks"],["t","Tracks"],["ref","Reference"]];
let apMix=(()=>{try{const v=localStorage.getItem("bw.apmix");return AP_MIX.some(x=>x[0]===v)?v:"cgt"}catch(e){return "cgt"}})();
const isClick=st=>st&&/click/i.test(st.name);
function hasRefMix(){return S.stems.some(x=>x.reference)}
function apFiles(sep){const g=guideStem(),mix=apMix==="ref"&&!hasRefMix()?"cgt":apMix;let files;
 if(mix==="ref"){files=defaultStems();
  if(sep){const st=S.stems.filter(x=>!x.reference).map(x=>x.file);if(st.length)files=st}}  // vocals can only be left out of the separate stems
 else files=S.stems.filter(x=>!x.reference&&(mix==="cgt"||!isClick(x))&&(mix!=="t"||!(g&&x.file===g.file))).map(x=>x.file);
 if(mix==="ref"&&files.some(f=>f.startsWith("ref:"))&&g&&!files.includes(g.file))files=[...files,g.file];
 const offs=files.map(f=>f.startsWith("ref:")?refEff():0);
 return {files,offs,g}}
function setApMix(v){apMix=v;try{localStorage.setItem("bw.apmix",v)}catch(e){}if(ap){apStop();apPlay()}}
// load them, saying which one is loading ("Keys · 2 of 9")
async function loadBufs(files,show){if(!AC)AC=new (window.AudioContext||window.webkitAudioContext)();const bufs=[];
 for(const [k,f] of files.entries()){if(!soloBuf[f])show(stemName(f)+(files.length>1?" · "+(k+1)+" of "+files.length:""));bufs.push(await getBuf(f))}
 show("");return bufs}
let apLoad="";
// a Live set's arrangement: its own clips, cut together as the build plays them (each clip: file, beat in the song, beats into the file)
async function apPlaySet(L){const pl=L.plan,bpm=L.set.bpm||S.bpm;
 try{const tracks=(pl.tracks||[]).filter(t=>t.on!==false),files=[...new Set(tracks.flatMap(t=>t.clips.map(c=>c.file)))];
  const bufs=await loadBufs(files,t=>{apLoad=t;apPaint()});const buf=Object.fromEntries(files.map((f,k)=>[f,bufs[k]]));
  if(AC.state==="suspended")AC.resume();
  if(apP>=L.beats-0.01)apP=0;
  const spb=60/bpm,at=AC.currentTime+0.05,P=apP,srcs=[];
  for(const t of tracks){
   for(const c of t.clips){const lvl=Math.pow(10,((t.db||0)+(c.gain||0))/20);const d0=c.at,d1=c.at+c.len,from=Math.max(d0,P);if(d1<=from)continue;
    let when=at+(from-P)*spb,off=(c.src+(from-d0))*spb,dur=(d1-from)*spb;if(off<0){when-=off;dur+=off;off=0}if(dur<=0)continue;
    const x=AC.createBufferSource();x.buffer=buf[c.file];const gn=AC.createGain(),t0=at+(d0-P)*spb,t1=at+(d1-P)*spb;
    const g=u=>{let v=lvl;if(c.fin)v=Math.min(v,lvl*Math.max(0,(u-t0)/(c.fin*spb)));if(c.fout)v=Math.min(v,lvl*Math.max(0,(t1-u)/(c.fout*spb)));return v};
    gn.gain.setValueAtTime(g(when),when);
    if(c.fin&&t0+c.fin*spb>when)gn.gain.linearRampToValueAtTime(lvl,t0+c.fin*spb);
    if(c.fout){const fs=Math.max(when,t1-c.fout*spb);gn.gain.setValueAtTime(g(fs),fs);gn.gain.linearRampToValueAtTime(0,t1)}
    x.connect(gn);gn.connect(AC.destination);x.start(when,off,dur);srcs.push(x)}}
  ap={srcs,at,p0:P,bpm};apSel=arrSel}catch(e){const st=document.getElementById("status");if(st)st.textContent="Can't play: "+e.message}
 apBusy=false;apPaint();apTick()}
async function apPlay(){const L=arrBlocks();if(!L||!L.beats)return;if(L.set&&!(L.plan&&L.plan.tracks&&L.plan.tracks.length))return;if(ap){apStop();return}if(apBusy)return;pvStop();apBusy=true;apPaint();
 if(L.set)return apPlaySet(L);
 try{const {files,offs,g}=apFiles(L.blocks.some(b=>b.no_lyrics||b.no_vocals||b.swap_quiet));
  const bufs=await loadBufs(files,t=>{apLoad=t;apPaint()});
  if(AC.state==="suspended")AC.resume();
  if(apP>=L.beats-0.01)apP=0;
  const spb=60/S.bpm,at=AC.currentTime+0.05,P=apP,srcs=[];
  files.forEach((f,k)=>{const st=S.stems.find(x=>x.file===f);apRegions(L,g&&f===g.file?"guide":isClick(st)?"click":st&&st.vocal?"vocal":"",st&&st.name).forEach(r=>{const from=Math.max(r.d0,P);if(r.d1<=from)return;
   let when=at+(from-P)*spb,off=(r.s0+(from-r.d0))*spb+offs[k],dur=(r.d1-from)*spb;if(off<0){when-=off;dur+=off;off=0}if(dur<=0)return;
   const x=AC.createBufferSource();x.buffer=bufs[k];
   if(r.fin||r.fout){const gn=AC.createGain(),t0=at+(r.d0-P)*spb,t1=at+(r.d1-P)*spb,lvl=t=>{let v=1;   // fades as they'll be built
     if(r.fin)v=Math.min(v,Math.max(0,(t-t0)/(r.fin*spb)));if(r.fout)v=Math.min(v,Math.max(0,(t1-t)/(r.fout*spb)));return v};
    gn.gain.setValueAtTime(lvl(when),when);
    if(r.fin&&t0+r.fin*spb>when)gn.gain.linearRampToValueAtTime(1,t0+r.fin*spb);
    if(r.fout){const fs=Math.max(when,t1-r.fout*spb);gn.gain.setValueAtTime(lvl(fs),fs);gn.gain.linearRampToValueAtTime(0,t1)}
    x.connect(gn);gn.connect(AC.destination)}else x.connect(AC.destination);
   x.start(when,off,dur);srcs.push(x)})});
  ap={srcs,at,p0:P};apSel=arrSel}catch(e){const st=document.getElementById("status");if(st)st.textContent="Can't play: "+e.message}
 apBusy=false;apLoad="";apPaint();apTick()}
// hear one song section in the chooser before adding it (the song as downloaded, that section only)
let pv=null,pvBusy=null;
function pvStop(){if(pv){pv.srcs.forEach(x=>{try{x.stop()}catch(e){}});clearTimeout(pv.timer);pv=null}pvPaint()}
function pvPaint(t){document.querySelectorAll("[data-pv]").forEach(b=>{const i=+b.dataset.pv;const on=pv&&pv.i===i,busy=pvBusy===i;
 const x=busy?"…":on?"■":"▶";if(b.textContent!==x)b.textContent=x;b.classList.toggle("on",on);b.title=busy?"Loading"+(t?" "+t:"")+"…":on?"Stop":"Hear this section"})}
async function pvPlay(p,i){if(pv&&pv.i===i){pvStop();return}pvStop();if(ap)apStop();if(pvBusy!=null)return;pvBusy=i;pvPaint();
 try{const N=S.numerator||4,s0=(p.bar-1)*N,s1=s0+p.bars*N,spb=60/S.bpm;const {files,offs}=apFiles(false);
  const bufs=await loadBufs(files,t=>pvPaint(t));if(AC.state==="suspended")AC.resume();
  const at=AC.currentTime+0.05,srcs=files.map((f,k)=>{const x=AC.createBufferSource();x.buffer=bufs[k];x.connect(AC.destination);
   let off=s0*spb+offs[k],when=at;if(off<0){when-=off;off=0}x.start(when,off,(s1-s0)*spb);return x});
  pv={i,srcs,timer:setTimeout(pvStop,(s1-s0)*spb*1000+200)}}
 catch(e){const st=document.getElementById("status");if(st)st.textContent="Can't play: "+e.message}
 pvBusy=null;pvPaint()}
function apTick(){if(!ap)return;if(tab!=="arrange"){apStop();return}const L=arrLayout;if(L&&apTime()>=L.beats){apStop(true);return}
 if(apUntil!=null&&apTime()>=apUntil){const b=L&&L.blocks.find(b=>Math.abs(b.end-apUntil)<1e-6);apStop();if(b)apP=b.start;apPaint();return}apFollow();apPaint();requestAnimationFrame(apTick)}
// to the nearest bar, or the nearest beat. While just one section plays, it goes on doing so if it's still inside it
function apSeek(beats,step=S.numerator||4){beats=Math.max(0,Math.round(beats/step)*step);const was=!!ap,u=apUntil,b=u!=null&&arrLayout&&(arrLayout.blocks||[]).find(b=>Math.abs(b.end-u)<1e-6);apStop();apP=beats;apPaint();if(was){if(b&&beats>=b.start&&beats<b.end)apUntil=u;apPlay()}}
function apPaint(){barPaint();const L=arrBlocks();const P=apTime();const pb=document.getElementById("applay");
 if(pb){const t=apBusy?"… Loading":ap?"⏸ Pause":"▶ Play";if(pb.textContent!==t)pb.textContent=t;pb.classList.toggle("on",!!ap)}
 const t=document.getElementById("aptime");if(t)t.textContent=apBusy?(apLoad?"Loading "+apLoad+"…":"Loading…"):L?fmtTime(Math.min(P,L.beats))+" / "+fmtTime(L.beats):"";
 const bar=document.getElementById("abar"),ph=bar&&bar.querySelector(".aph");if(ph&&L&&L.beats)ph.style.left=(100*Math.min(1,P/L.beats))+"%";
 const strip=document.querySelector(".astrip"),p2=strip&&strip.querySelector(".aph2");
 if(p2&&L&&L.blocks.length){p2.style.display=ap||P>0?"":"none";const els=[...strip.querySelectorAll(".ablock")];let k=L.blocks.findIndex(b=>P<b.end-1e-6);if(k<0)k=L.blocks.length-1;
  const b=L.blocks[k],el=els[k];if(el&&b){const f=Math.max(0,Math.min(1,(P-b.start)/Math.max(1e-6,b.end-b.start)));const sr=strip.getBoundingClientRect(),er=el.getBoundingClientRect();
   p2.style.left=(er.left-sr.left+strip.scrollLeft+f*er.width)+"px";p2.style.top=(er.top-sr.top+strip.scrollTop-3)+"px";p2.style.height=(er.height+6)+"px"}}}
