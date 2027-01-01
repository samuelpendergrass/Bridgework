// ---- the lyric editor: tap timing on top, then the song, then the slides ---------
let howtoOpen=false;             // the Lyrics tab's How recording works: for this visit to the tab
let PRE=2;try{PRE=+localStorage.getItem("tb.preroll")||2}catch(e){}
// Quick: record only the lyric sections that still need taps; straight on only into the very next
// part, otherwise stop and jump there with the pre-roll. Complete: straight through from the playhead.
let LMODE="quick";try{LMODE=localStorage.getItem("tb.lyrmode")==="complete"?"complete":"quick"}catch(e){}
function separate(){const t=S.text.timing=S.text.timing||{};return t.separate=t.separate||[]}
// A lyric section that's a variant of an earlier one (as many slides, at least half of them the same:
// CHORUS 1 / CHORUS 2 with a changed first line) uses that one's timing, unless it's timed separately.
function leader(b,evenIfSeparate){if(!b||(!evenIfSeparate&&separate().includes(b.name)))return null;
 const words=x=>(x.slides[DEF]||[]).filter(t=>t.trim()).map(norm),mine=words(b);if(!mine.length)return null;
 const core=coreList(),i=core.indexOf(b);
 for(let j=0;j<i;j++){const a=core[j],theirs=words(a);if(theirs.length!==mine.length)continue;
  if(mine.filter((t,k)=>t===theirs[k]).length*2>=mine.length)return leader(a)||a}
 return null}
// copy each leader's taps onto its followers, measured from their own time through
function syncFollowers(){coreList().forEach(b=>{const a=leader(b);if(!a)return;const d=occOf(b).start-occOf(a).start;
 (b.slides[DEF]||[]).forEach((t,i)=>{const kb=keyFor(b,i);if(!kb)return;const ka=a.name+kb.slice(b.name.length);if(taps[ka]!=null)taps[kb]=taps[ka]+d;else delete taps[kb]});
})}
let Q=null, taps=null, sel=null, ptr=0, AC=null, chosen=null, chosenKey="", playing=null, posBeats=0, mix=null, mixKey="", refBuf={}, out=null;
let occ={};   // lyric section -> index (into its occurrences) of the one being tapped
function coreList(){const order=[];S.sections.forEach(s=>{const n=S.text.mapping[s.index];const b=block(n);
  if(b&&(b.slides[DEF]||[]).some(t=>t.trim())&&!order.includes(b))order.push(b)});return order}
function occurrences(b){return S.sections.filter(s=>S.text.mapping[s.index]===b.name)}
function occOf(b){const o=occurrences(b);return o[Math.min(occ[b.name]||0,o.length-1)]}
function tapEntries(){const out=[];coreList().filter(b=>!leader(b)).forEach(b=>{const sec=occOf(b);
  (b.slides[DEF]||[]).filter(t=>t.trim()).forEach((t,k)=>out.push({b,sec,k,text:t,key:b.name+":"+k}))});return out}
// the tap key of chunk i of block b (empty slides aren't tapped)
function keyFor(b,i){const sl=b.slides[DEF]||[];if(!(sl[i]||"").trim())return null;let k=0;for(let j=0;j<i;j++)if((sl[j]||"").trim())k++;return b.name+":"+k}
const norm=t=>(t||"").toLowerCase().replace(/[^a-z0-9 ]/g,"").replace(/\s+/g," ").trim();
// when each slide of version v shows (beats in the tapped occurrence; null = not tapped).
// the times a layout's slides show: the chunks' (Default), a layout's own cues where it has them, else the chunks' times it starts at
function blockTimes(b,v){const one=b.slides[DEF]||[];const t1=one.map((t,i)=>{const k=keyFor(b,i);return k&&taps[k]!=null?taps[k]:null});
 if(v===DEF)return t1;
 if(ownHas(b,v))return (b.slides[v]||[]).map((_,k)=>{const x=taps[ownKey(v,b,k)];return x!=null?x:null});return layoutTimes(b,v)}      // its own cues, else the chunks' times; none: needs timing
const sl=b=>b.slides[ver]||[];
function loadTaps(){taps={};const bt=(S.text.timing||{}).blocks||{};
 coreList().forEach(b=>{const t=bt[b.name];if(!t)return;const o=occurrences(b);const i=Math.max(0,o.findIndex(s=>String(s.index)===String(t.section)));
  occ[b.name]=i;const sec=o[i];(t.offsets||[]).forEach((x,k)=>{if(x!=null)taps[b.name+":"+k]=sec.start+x})});
 const ow=(S.text.timing||{}).own||{};for(const v in ow)for(const bn in ow[v]){const b=block(bn);if(!b||!coreList().includes(b)||!b.slides[v])continue;const sec=occOf(b);
  (ow[v][bn].offsets||[]).forEach((x,k)=>{if(x!=null)taps[ownKey(v,b,k)]=sec.start+x})}
 syncFollowers()}
function storeTaps(){histSoon();syncFollowers();const blocks={};const sep=separate().filter(n=>block(n));
 const E=coreList().flatMap(b=>(b.slides[DEF]||[]).map((t,i)=>keyFor(b,i)).filter(Boolean).map(key=>({b,key})));
 coreList().forEach(b=>{const mine=E.filter(e=>e.b===b);if(mine.length&&mine.some(e=>taps[e.key]!=null)){const sec=occOf(b);
  blocks[b.name]={offsets:mine.map(e=>taps[e.key]!=null?taps[e.key]-sec.start:null),section:String(sec.index)}}});
 const own={};Object.keys(taps).forEach(k=>{if(k[0]!=="@"||taps[k]==null)return;let a;try{a=JSON.parse(k.slice(1))}catch(e){return}
  const [v,bn,i]=a,b=block(bn);if(!b||!b.slides[v]||!coreList().includes(b))return;const sec=occOf(b);
  const o=(own[v]=own[v]||{})[bn]=own[v][bn]||{offsets:b.slides[v].map(()=>null),section:String(sec.index)};if(i<o.offsets.length)o.offsets[i]=taps[k]-sec.start});
 const dflt=(S.text.timing&&S.text.timing.default_layout)||null,at=(S.text.timing&&S.text.timing.alt_at)||null,more=(S.text.timing&&S.text.timing.again)||null;          // which version each time through plays (Plays at)
 S.text.timing={blocks,slides:{},blank:{},extend:(S.text.timing&&S.text.timing.extend)||{},reference_offset:refOff(),read_ahead:readAhead(),separate:sep};
 if(more&&Object.keys(more).length)S.text.timing.again=more;if(at&&Object.keys(at).length)S.text.timing.alt_at=at;if(dflt)S.text.timing.default_layout=dflt;if(Object.keys(own).length)S.text.timing.own=own}
function readAhead(){return (S.text.timing&&S.text.timing.read_ahead)||0}
function refOff(){const r=(S.settings&&S.settings.reference)||{};return r.offset!=null&&r.file?r.offset:((S.text&&S.text.timing&&S.text.timing.reference_offset)||0)}
const fmt=b=>{if(b==null)return"—";const n=S.numerator||4,bar=Math.floor(b/n)+1,beat=b-(bar-1)*n;return bar+"."+(Math.floor(beat)+1)+(beat%1?"½":"")};
function beatsNow(){if(!playing)return posBeats;const t=playing.offset+(AC.currentTime-playing.at)-(AC.outputLatency||0);return Math.max(0,t*S.bpm/60)}
// Stems are summed into one buffer as they load (32 stems would not fit in memory
// one by one); the reference recording stays separate so it can be offset.
// Every file gets a minute: one that's missing, unreadable or stuck (Google Drive still
// fetching it) is skipped with a note, and playback goes on without it.
const LOAD_TIMEOUT=60000;
const stemName=f=>f.replace(/^ref:(Bridgework\/Reference\/)?/,"").replace(/^custom:/,"").split("/").pop().replace(/\.(wav|aiff?|mp3|m4a|flac)$/i,"");
async function decode(f){const ac=new AbortController(),t=setTimeout(()=>ac.abort(),LOAD_TIMEOUT);let x;
 try{const r=await fetch("audio?file="+encodeURIComponent(f),{signal:ac.signal});
  if(!r.ok){let m="";try{m=(await r.json()).error}catch(e){}throw new Error(r.status===404?"file not found":m||"error "+r.status)}
  x=await r.arrayBuffer()}
 catch(e){throw e.name==="AbortError"?new Error("didn't load within a minute (still downloading from Google Drive?)"):e}
 finally{clearTimeout(t)}
 try{return await AC.decodeAudioData(x)}catch(e){throw new Error("not an audio file the browser can read")}}
// where loading progress and problems show: the tab's own status line
function loadStatus(t){const el=["tapstatus","ctstatus","status"].map(i=>document.getElementById(i)).find(Boolean);if(el)el.textContent=t}
let stemFails=[];
// one load at a time: pressing Play again while the stems load must not start a second copy
let loadP=null,starting=false,playGen=0;
function loadAudio(){if(!loadP)loadP=loadAudioNow().finally(()=>{loadP=null});return loadP}
async function loadAudioNow(){if(!AC)AC=new (window.AudioContext||window.webkitAudioContext)();
 if(!out){const comp=AC.createDynamicsCompressor();comp.threshold.value=-6;comp.ratio.value=8;out=AC.createGain();out.connect(comp);comp.connect(AC.destination)}
 if(AC.state==="suspended")AC.resume();
 const stems=chosen.filter(f=>!f.startsWith("ref:")).sort();const key=stems.join("|");
 if(key!==mixKey){mix=null;mixKey="";stemFails=[];let n=0;
  for(const f of stems){n++;loadStatus(`Loading stems ${n} of ${stems.length}: ${stemName(f)}…`);let buf;
   try{buf=await decode(f)}catch(e){stemFails.push(stemName(f)+" ("+e.message+")");continue}
   if(!mix)mix=AC.createBuffer(2,buf.length,buf.sampleRate);
   for(let c=0;c<2;c++){const src=buf.getChannelData(Math.min(c,buf.numberOfChannels-1)),dst=mix.getChannelData(c);const L=Math.min(src.length,dst.length);for(let i=0;i<L;i++)dst[i]+=src[i]}}
  mixKey=key}
 const fails=[...stemFails];
 for(const f of chosen.filter(f=>f.startsWith("ref:")))if(!refBuf[f]){loadStatus("Loading the reference: "+stemName(f)+"…");
  try{refBuf[f]=await getBuf(f)}catch(e){fails.push("the reference "+stemName(f)+" ("+e.message+")")}}
 out.gain.value=stems.length>1?Math.min(1,1.6/Math.sqrt(stems.length)):1;
 loadStatus(fails.length?"Playing without "+fails.join(", ")+". Reload the song to try again.":"")}
// play from fromBeats; with clickTo, count in (a click a beat) through the last bar before it
let panelPlay=null,panelStop=null;       // a section's own Play: which one, and the beat it stops at
async function play(fromBeats,clickTo,until,owner){stop();panelPlay=owner||null;panelStop=until==null?null:until;const my=++playGen;starting=true;refreshTaps();
 try{await loadAudio()}finally{if(my===playGen)starting=false}
 if(my!==playGen)return;                         // stopped (or started again) while the stems loaded
 const off=Math.max(0,fromBeats*60/S.bpm);const at=AC.currentTime+0.08;
 if(clickTo!=null)countIn(at,fromBeats,clickTo);
 const bufs=[];if(mix&&mixKey)bufs.push([mix,off]);
 chosen.filter(f=>f.startsWith("ref:")).forEach(f=>bufs.push([refBuf[f],off+refEff()]));
 const gaps=fillGaps()?refGaps():null;
 const srcs=bufs.map(([b,o],k)=>{const s=AC.createBufferSource();s.buffer=b;
  if(gaps&&k===0&&mixKey){const g=AC.createGain(),inGap=t=>gaps.some(([a,z])=>t>=a&&t<z);g.gain.setValueAtTime(inGap(off)?1:0,at);       // the stems only where the
   for(const [a,z] of gaps){if(z<=off)continue;if(a>off){g.gain.setValueAtTime(0,at+a-off-0.03);g.gain.linearRampToValueAtTime(1,at+a-off)}       // reference has nothing
    g.gain.setValueAtTime(1,at+z-off-0.03);g.gain.linearRampToValueAtTime(0,at+z-off)}s.connect(g);g.connect(out)}else s.connect(out);
  if(o>=0)s.start(at,o);else s.start(at-o,0);return s});
 playing={srcs,at,offset:off};
 // when the audio runs out by itself (end of the song), stop for real so Play doesn't stay green
 if(srcs[0])srcs[0].onended=()=>{if(playing&&playing.srcs===srcs){if(rec&&!rec.ending)endSection(false);else{stop();if(posBeats>=S.length-0.5){posBeats=0;tick()}}}};
 tick();refreshTaps()}
let clicks=[];
function stop(){playGen++;if(starting){starting=false;refreshTaps()}clicks.forEach(o=>{try{o.stop()}catch(e){}});clicks=[];if(playing){posBeats=beatsNow();playing.srcs.forEach(s=>{try{s.stop()}catch(e){}});playing=null;refreshTaps();moveSlideHeads(posBeats)}}
function tick(){const el=document.getElementById("pos");const b=beatsNow();
 if(panelStop!=null&&playing&&b>=panelStop){panelStop=null;panelPlay=null;stop();return}if(el)el.textContent=fmt(Math.floor(b*2)/2);
 const h=document.getElementById("songhead");if(h)h.style.left=(100*Math.min(1,b/(S.length||1)))+"%";moveSlideHeads(b);
 if(rec&&playing&&!rec.ending){
  if(rec.auto&&rec.next){if(b>=rec.at-1e-6)continueInto(rec.next)}   // the next section's pre-roll: back to recording
  else if(b>=recEnd(rec.b)+0.5)endSection(false)}      // may run on into a back-to-back repeat
 if(playing)requestAnimationFrame(tick)}
let rec=null, lastTap=-1;     // rec: the section being recorded
function tapOwn(){const E=ownEntries(rec.lay,rec.b);if(ptr>=E.length||!playing)return;
 const q=Math.round(beatsNow()/Q)*Q;taps[E[ptr].key]=q;lastTap=ptr;ptr++;mark();storeTaps();refreshTaps();nowKey="";
 if(ptr>=E.length)setTimeout(()=>{if(!rec||!rec.own)return;const nm=rec.b.name,lay=rec.lay;stop();rec=null;histPush();
  const st=document.getElementById("tapstatus");if(st)st.textContent="Timed "+nm+" in "+layoutName(lay)+". Save to keep it.";refreshTaps()},700)}
// time one section of a made layout by itself: its slides tapped here, for a section whose slides don't start at chunks
async function recordOwn(b){const v=ver;if(!isCustom(v))return;if(rec)stopRecording();histPush();
 if(document.activeElement&&document.activeElement.blur)document.activeElement.blur();
 const O=ownEntries(v,b);if(!O.length)return;O.forEach(e=>delete taps[e.key]);storeTaps();
 rec={b,own:true,lay:v,ending:false};ptr=0;lastTap=-1;sel=null;const sec=occOf(b);refreshTaps();
 await play(Math.max(0,sec.start-PRE*(S.numerator||4)),sec.start);
 const st=document.getElementById("tapstatus");if(st&&rec&&rec.b===b)st.textContent="Timing "+b.name+" in "+layoutName(v)}
function tapNow(){if(rec&&rec.own)return tapOwn();const E=tapEntries();if(ptr>=E.length||!playing||(rec&&rec.auto))return;if(rec&&E[ptr].b!==rec.b)return;
 const q=Math.round(beatsNow()/Q)*Q;taps[E[ptr].key]=q;lastTap=ptr;ptr++;mark();storeTaps();refreshTaps();nowKey="";
 if(rec&&(ptr>=E.length||E[ptr].b!==rec.b)){const f=followOn(rec.b);if(f)continueInto(f);else endSection(true)}}
// The lyric section the song plays next, if it still needs taps (past at most 8 bars
// without lyrics): recording carries straight on into it instead of stopping and jumping.
// Back-to-back song sections with the same lyrics (e.g. two Choruses the Guide calls
// separately): when a lyric section's taps run past the end of the section they were
// tapped in, they carry on into the next one, and the pair counts as one stretch.
const near=(a,b)=>Math.abs(a-b)<1e-6;
function runOf(s,b){let a=S.sections.indexOf(s),z=a;
 while(a>0&&S.text.mapping[S.sections[a-1].index]===b.name&&near(S.sections[a-1].end,S.sections[a].start))a--;
 while(z<S.sections.length-1&&S.text.mapping[S.sections[z+1].index]===b.name&&near(S.sections[z].end,S.sections[z+1].start))z++;
 return [S.sections[a].start,S.sections[z].end]}
// extra bars a lyric section runs on past the end of its song section (set with Length)
// the words sung again inside one song section (a Tag twice in a Refrain): the same timing, so many beats later
function againAt(s){return ((S.text.timing||{}).again||{})[s.index]||[]}
// how far into the lyrics a moment in section s is: counted from the latest time through that has started
function inPass(b,s,local,v){const ts=blockTimes(b,v);let out=local;
 for(const a of againAt(s)){const f=ts.filter((t,k)=>t!=null&&(v!==DEF||!a.slides||a.slides.includes(k)));if(f.length&&local-a.beats>=Math.min(...f)-1e-6)out=local-a.beats}
 return out}
function extendOf(b){return ((S.text.timing||{}).extend||{})[b.name]||0}
// the stretch after the time through that s is in: only over parts with no lyrics of their
// own (it stops where the next lyrics start, so elsewhere it may be shorter or none)
function extAt(s,b){const ex=extendOf(b);if(ex<=0)return ex;const z=runOf(s,b)[1],core=coreList();let room=0;
 for(const x of S.sections){if(x.start<z-1e-6)continue;const m=block(S.text.mapping[x.index]);if(m&&core.includes(m))break;room=x.end-z}
 return Math.min(ex,room)}
function recEnd(b){return runOf(occOf(b),b)[1]+extendOf(b)}
function spills(b){const end=runOf(occOf(b),b)[0]===occOf(b).start&&runOf(occOf(b),b)[1]>occOf(b).end+1e-6?occOf(b).end:Infinity;return blockTimes(b,DEF).some(t=>t!=null&&t>=end-1e-6)}
// where song section s's copy of b's taps is measured from
function anchor(s,b){return spills(b)?runOf(s,b)[0]+(occOf(b).start-runOf(occOf(b),b)[0]):s.start}
function afterIdx(b){return spills(b)?S.sections.findIndex(x=>near(x.end,recEnd(b))):S.sections.indexOf(occOf(b))}
function followOn(b){const core=coreList();
 for(let k=afterIdx(b)+1;k<S.sections.length;k++){const s=S.sections[k],nb=block(S.text.mapping[s.index]);
  if(nb&&core.includes(nb)&&nb!==b&&!sectionDone(nb))return {b:nb,s};
  if(LMODE==="quick")return null}        // Quick: a repeat or a part with no lyrics next means stop and jump
 return null}
function continueInto(f){const o=occurrences(f.b),old0=occOf(f.b);occ[f.b.name]=Math.max(0,o.indexOf(f.s));shiftOwn(f.b,occOf(f.b).start-old0.start);        // tap along with this time through
 tapEntries().filter(e=>e.b===f.b).forEach(e=>delete taps[e.key]);
 rec={b:f.b,ending:false};ptr=firstOf(f.b);lastTap=-1;storeTaps();
 const y=document.getElementById("main").scrollTop;draw();document.getElementById("main").scrollTop=y;
 const st=document.getElementById("tapstatus");if(st)st.textContent="Recording "+f.b.name}
function untap(){if(rec&&rec.own){const O=ownEntries(rec.lay,rec.b);if(ptr<=0)return;ptr--;delete taps[O[ptr].key];lastTap=ptr-1;mark();storeTaps();refreshTaps();return}
 const E=tapEntries();if(ptr<=0||(rec&&rec.auto))return;if(rec&&E[ptr-1].b!==rec.b)return;ptr--;delete taps[E[ptr].key];lastTap=ptr-1;mark();storeTaps();refreshTaps()}
// Recording: one section at a time, a one-bar count-in, a short pause, then the next section that still needs taps.
function firstOf(b){return tapEntries().findIndex(e=>e.b===b)}
function sectionDone(b){if(leader(b))return true;const mine=tapEntries().filter(e=>e.b===b);return mine.length>0&&mine.every(e=>taps[e.key]!=null)}
// Record from the playhead: the lyric section under it (or the next one), 2 bars of pre-roll
// with a count-in; taps before the playhead are kept and the rest are recorded again.
async function recordFrom(beats){histPush();const n=S.numerator||4,st=()=>document.getElementById("tapstatus")||{};
 let at=playingAt(beats),b=at&&at.b,s=at&&at.s,start=beats;if(b&&leader(b)){at=null;b=null}
 if(!b){const nx=S.sections.find(x=>x.start>=beats-1e-6&&coreList().includes(block(S.text.mapping[x.index])));
  if(!nx){st().textContent="No lyrics after the playhead. Move it back by clicking the song bar.";return}if(leader(block(S.text.mapping[nx.index])))ownTiming(block(S.text.mapping[nx.index]));
  b=block(S.text.mapping[nx.index]);s=nx;start=nx.start;at=null}
 stop();if(ver!==DEF||esTrans){ver=DEF;esTrans=false;draw()}
 if(document.activeElement&&document.activeElement.blur)document.activeElement.blur();
 const o=occurrences(b),i=o.indexOf(s);
 if(i>=0&&o[i]!==occOf(b)){const old=occOf(b);occ[b.name]=i;const d=s.start-old.start;      // tap along with this time through
  shiftOwn(b,d);tapEntries().filter(e=>e.b===b).forEach(e=>{if(taps[e.key]!=null)taps[e.key]+=d});draw()}
 const from=at?beats-anchor(s,b)+occOf(b).start:occOf(b).start;        // the playhead, in the stretch these taps are on
 tapEntries().filter(e=>e.b===b).forEach(e=>{if(taps[e.key]!=null&&taps[e.key]>=from-1e-6)delete taps[e.key]});storeTaps();
 rec={b,ending:false};ptr=tapEntries().findIndex(e=>e.b===b&&taps[e.key]==null);if(ptr<0){rec=null;st().textContent=b.name+" has no slides after the playhead.";refreshTaps();return}
 lastTap=-1;sel=null;refreshTaps();await play(Math.max(0,start-PRE*n),start);if(rec&&rec.b===b)st().textContent="Recording "+b.name+" from bar "+fmt(start).split(".")[0]}
function ownTiming(b){if(leader(b)){separate().push(b.name);storeTaps();mark()}}
async function recordSection(b){ownTiming(b);histPush();if(ver!==DEF||esTrans){ver=DEF;esTrans=false;draw()}      // taps go on the chunks
 if(document.activeElement&&document.activeElement.blur)document.activeElement.blur();
 const E=tapEntries();E.filter(e=>e.b===b).forEach(e=>delete taps[e.key]);storeTaps();
 rec={b,ending:false};ptr=firstOf(b);lastTap=-1;sel=null;const sec=occOf(b);
 refreshTaps();await play(Math.max(0,sec.start-PRE*(S.numerator||4)),sec.start);
 const st=document.getElementById("tapstatus");if(st&&rec&&rec.b===b)st.textContent="Recording "+b.name}
function endSection(complete){if(!rec||rec.ending)return;rec.ending=true;const done=rec.b;
 setTimeout(()=>{stop();const st=document.getElementById("tapstatus")||{};
  if(!complete&&!sectionDone(done)){rec=null;histPush();st.textContent=done.name+" ended before every slide was tapped. Record it again.";refreshTaps();return}
  const order=coreList().filter(b=>!leader(b)),i=order.indexOf(done);const next=[...order.slice(i+1),...order.slice(0,i)].find(b=>!sectionDone(b));
  if(!next){rec=null;histPush();st.textContent="Every section is tapped. Save to keep it.";refreshTaps();return}
  st.textContent="Next: "+next.name+"…";refreshTaps();setTimeout(()=>{if(tab==="lyrics"&&rec)recordSection(next)},1200)},complete?700:0)}
function recordNext(){const nx=coreList().find(b=>!leader(b)&&!sectionDone(b));
 if(!nx){const st=document.getElementById("tapstatus");if(st)st.textContent="Every section is tapped. Use ● Record on a section to record it again.";return}recordSection(nx)}
// what Quick will record, in order: runs straight through, a jump (with pre-roll) between runs
function planText(){if(LMODE==="complete")return "Complete: plays straight through from the playhead and records each section that still needs taps as it comes.";
 const todo=coreList().filter(b=>!leader(b)&&!sectionDone(b)).sort((x,y)=>occOf(x).start-occOf(y).start);
 const follow=coreList().filter(b=>leader(b)).map(b=>b.name+" uses "+leader(b).name+"’s timing");
 if(!todo.length)return "Every section is tapped."+(follow.length?" "+follow.join(" · ")+".":"");
 const runs=[];todo.forEach(b=>{const r=runs[runs.length-1],prev=r&&r[r.length-1];
  if(prev&&S.sections[afterIdx(prev)+1]===occOf(b))r.push(b);else runs.push([b])});
 return "Quick records "+runs.map(r=>r.map(b=>b.name).join(" → ")).join(", then ")+"."+(follow.length?" "+follow.join(" · ")+".":"")}
function stopRecording(){const was=!!rec;rec=null;if(was)histPush();stop();const st=document.getElementById("tapstatus");if(st)st.textContent="";refreshTaps()}
function autofill(b){const n=S.numerator||4,sec=occOf(b),mine=tapEntries().filter(e=>e.b===b);if(!mine.length)return;
 const bars=Math.max(1,Math.floor(Math.round((sec.end-sec.start)/n)/mine.length));
 mine.forEach((e,k)=>taps[e.key]=sec.start+k*bars*n);mark();storeTaps();refreshTaps()}
// each slide that isn't tapped follows the one before it by 1 or 2 bars; with nothing tapped yet the first goes on the section's downbeat
function autoStep(b,bars){if(leader(b))return;if(rec&&rec.b===b){if(!rec.auto&&!rec.ending)autoRec(b,bars);return}
 const n=S.numerator||4,one=b.slides[DEF]||[],keys=one.map((_,i)=>keyFor(b,i)).filter(Boolean);if(!keys.length)return;
 let prev=keys.some(k=>taps[k]!=null)?null:occOf(b).start-bars*n,changed=false;histPush();
 keys.forEach(k=>{if(taps[k]!=null){prev=taps[k];return}if(prev==null)return;taps[k]=prev+bars*n;prev=taps[k];changed=true});
 if(changed){mark();storeTaps();refreshTaps()}}
// Auto 1 / 2 / 4 bar on the section being recorded: its remaining slides are filled in, recording turns into
// playback for the rest of it (Space doesn't tap), and recording picks up again when the next section's
// pre-roll starts. If the next section isn't straight on (Quick), it jumps there with the pre-roll as usual.
function autoRec(b,bars){const n=S.numerator||4,mine=tapEntries().filter(e=>e.b===b);
 let prev=null;mine.forEach(e=>{if(taps[e.key]!=null){prev=taps[e.key];return}taps[e.key]=prev==null?occOf(b).start:prev+bars*n;prev=taps[e.key]});
 ptr=firstOf(b)+mine.length;lastTap=-1;storeTaps();mark();
 const f=followOn(b),st=document.getElementById("tapstatus");
 rec={b,ending:false,auto:true,next:f,at:f?Math.max(beatsNow(),f.s.start-PRE*n):null};
 if(st)st.textContent="Playing "+b.name+" back"+(f?" · recording "+f.b.name+" from bar "+fmt(f.s.start).split(".")[0]:"");
 refreshTaps()}
function autofillAll(){coreList().filter(b=>!sectionDone(b)).forEach(autofill)}
// selected slides (blue): a list of {b, v, i}. Click picks one; ⌘/Ctrl-click adds or
// removes one; shift-click picks the run from the last one clicked in the same section.
let selFrom=null;
function select(b,i,ev){if(dragMoved){dragMoved=false;return}hoverPanel=b.name;const one={b:b.name,v:ver,i};
 const list=(sel||[]).filter(x=>x.v===ver),has=list.some(x=>x.b===b.name&&x.i===i);
 if(ev&&(ev.metaKey||ev.ctrlKey))sel=has?list.filter(x=>!(x.b===b.name&&x.i===i)):[...list,one];
 else if(ev&&ev.shiftKey&&selFrom&&selFrom.b===b.name&&selFrom.v===ver){const lo=Math.min(selFrom.i,i),hi=Math.max(selFrom.i,i);
  const run=[];for(let k=lo;k<=hi;k++)run.push({b:b.name,v:ver,i:k});
  sel=[...list.filter(x=>!(x.b===b.name&&x.i>=lo&&x.i<=hi)),...run]}
 else sel=has&&list.length===1?[]:[one];
 if(!(ev&&ev.shiftKey))selFrom=one;if(!sel.length)sel=null;
 if(document.activeElement&&document.activeElement.blur)document.activeElement.blur();refreshTaps()}
function isSel(b,i){return !!sel&&sel.some(x=>x.b===b.name&&x.v===ver&&x.i===i)}
