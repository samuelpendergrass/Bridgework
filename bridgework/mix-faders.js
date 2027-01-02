
// ---- the mix window: every track of a song as a fader, heard as they move. The Song editor's Stem Mix tab and the
// service's Mix row both open it with mixWindow(); what it shows comes from the song's api/mix (editor_song.mix_view).
// A mix is {track: {on: false, db: -3}}, with only what was changed; a custom track goes by "custom:<id>".
// The fader is laid out like Live's: +6 dB at the top, 0 a little under it, and the quiet end squeezed
const mxDb=p=>{p=Math.max(0,Math.min(1,p));return Math.round((p>=.4?40*p-34:-60+42*Math.pow(p/.4,.381))*2)/2};
const mxPos=db=>db>=-18?(db+34)/40:.4*Math.pow(Math.max(0,db+60)/42,1/.381);
const mxSay=db=>(db>0?"+":db<0?"−":"")+Math.abs(db);
const mxGain=db=>Math.pow(10,db/20);

// plays all of them at once from any point: a few seconds of each are read at a time (audio/part), so it starts quickly and
// a song of thirty tracks fits in memory. `voices`: {key: {clips: [{file, at, src, len, fin, fout}]}} in seconds
function mxPlayer(base,voices,length,rate,say){
 const SPAN=4,LAP=.05,AHEAD=9,whole={},bad=new Set(),nodes={};let ac=null,run=null,place=0;
 const names=()=>[...bad].map(k=>voices[k].name);
 const gain=(k,v)=>{voices[k].gain=v;if(nodes[k])nodes[k].g.gain.setTargetAtTime(v,ac.currentTime,.012)};
 function wake(){if(ac)return;const C=window.AudioContext||window.webkitAudioContext;try{ac=new C({sampleRate:rate})}catch(e){ac=new C()}
  for(const k of Object.keys(voices)){const g=ac.createGain(),a=ac.createAnalyser();a.fftSize=1024;g.gain.value=voices[k].gain;g.connect(a);g.connect(ac.destination);nodes[k]={g,a,d:new Float32Array(1024)}}}
 const reply=async(r,file)=>{if(!r.ok){let m="";try{m=(await r.json()).error}catch(e){}throw new Error(m||"error "+r.status)}return r.arrayBuffer()};
 // from `from` seconds in a file: the buffer, and how far into it that is. A little more on both sides, so pieces meet cleanly
 async function read(file,from,secs,signal){const q="?file="+encodeURIComponent(file);
  if(!whole[file]){const a=Math.max(0,from-LAP),r=await fetch(base+"audio/part"+q+"&from="+a+"&for="+(secs+from-a+LAP),{signal});
   if(r.status!==415){const x=await reply(r,file);return x.byteLength?{buf:await ac.decodeAudioData(x),skip:from-a}:null}
   whole[file]=fetch(base+"audio"+q).then(x=>reply(x,file)).then(x=>ac.decodeAudioData(x))}        // an MP3 can't be read in parts
  return {buf:await whole[file],skip:from}}
 async function piece(k,c,a,b,signal){const s=Math.max(a,c.at),e=Math.min(b,c.at+c.len);if(!(e-s>1e-4)||bad.has(k))return null;
  try{const got=await read(c.file,c.src+s-c.at,e-s,signal);return got&&{k,c,s,e,...got}}
  catch(x){if(x.name!=="AbortError")bad.add(k);return null}}
 function put(r,p){const when=t=>r.t0+t-r.from,src=ac.createBufferSource(),c=p.c;src.buffer=p.buf;let to=nodes[p.k].g;
  if(c.fin||c.fout){const f=ac.createGain(),z=c.at+c.len,lvl=t=>Math.max(0,Math.min(1,c.fin?(t-c.at)/c.fin:1,c.fout?(z-t)/c.fout:1));
   f.gain.setValueAtTime(lvl(p.s),when(p.s));for(const t of [c.at+(c.fin||0),z-(c.fout||0),p.e])if(t>p.s&&t<=p.e)f.gain.linearRampToValueAtTime(lvl(t),when(t));f.connect(to);to=f}
  src.connect(to);src.onended=()=>r.srcs.delete(src);src.start(when(p.s),p.skip,p.e-p.s);r.srcs.add(src)}
 const now=()=>run&&run.t0!=null?Math.max(run.from,Math.min(run.next,run.from+ac.currentTime-run.t0)):place;
 async function pump(r){
  while(r===run&&r.next<length){
   if(r.t0!=null&&r.next-now()>AHEAD){await new Promise(z=>setTimeout(z,250));continue}
   const a=r.next,b=Math.min(length,a+SPAN),got=(await Promise.all(Object.entries(voices).flatMap(([k,v])=>v.clips.map(c=>piece(k,c,a,b,r.stop.signal))))).filter(Boolean);
   if(r!==run)return;
   if(r.t0==null){await Promise.race([ac.resume().catch(()=>{}),new Promise(z=>setTimeout(z,2500))]);if(r!==run)return;
    if(ac.state!=="running"){stop();say("The browser kept the sound off. Press play again.");return}}
   const due=r.t0==null?null:r.t0+a-r.from;                            // late (a slow drive): a short wait, and on from the same spot
   if(due==null||due<ac.currentTime+.02)r.t0=Math.round((ac.currentTime+.08)*rate)/rate-(a-r.from);
   got.forEach(p=>put(r,p));r.next=b;
   say(bad.size?"Playing without "+names().join(", ")+" (couldn't be read)":"")}}
 function stop(){const r=run;if(!r)return;place=now();run=null;r.stop.abort();for(const s of r.srcs)try{s.stop()}catch(e){}}
 function play(from){stop();wake();if(from!=null)place=from;if(place>=length-.05)place=0;place=Math.round(place*rate)/rate;bad.clear();
  run={from:place,next:place,t0:null,srcs:new Set(),stop:new AbortController()};say("Loading the tracks…");pump(run)}
 return {play,stop,gain,now,on:()=>!!run,waiting:()=>!!run&&run.t0==null,
  seek(t){if(run)play(t);else place=t},over:()=>!!run&&run.t0!=null&&now()>=length,
  peak(k){const n=nodes[k];if(!n||!run)return 0;n.a.getFloatTimeDomainData(n.d);let m=0;for(const v of n.d)if(v>m)m=v;else if(-v>m)m=-v;return m},
  close(){stop();if(ac)ac.close().catch(()=>{});ac=null}}}

// opens it. Options:
//   base: where the song's requests go ("" in the Song editor, "/song/…/" in the app) · title, sub, note: words
//   tracks: the levels it starts with · mixes: the song's mixes as the page has them, if they can be newer than the saved ones
//   live(tracks): the window is another view of a mix that's open: each change goes straight to it, so closing asks nothing
//   closed(): after it closed · name: a field for the mix's name, with this in it · buttons(w): its buttons, where w is {tracks(), name(), changed(),
//   close(), say(text)}
// the song's waveform: its stems together, from the outlines the Song editor keeps of each (api/peaks). Drawn as they come
async function mxWave(cv,base,stems,length,alive){const W=1600,H=cv.height=96,sum=new Float32Array(W);cv.width=W;
 for(const t of stems){if(!alive())return;
  try{const r=await fetch(base+"api/peaks?n=8000&file="+encodeURIComponent(t.file)),j=r.ok?await r.json():{},p=j.p||[];if(!p.length||!j.s)continue;
   const at=x=>x/W*length/j.s*p.length;
   for(let x=0;x<W;x++){let v=0;for(let i=Math.floor(at(x));i<Math.max(at(x)+1,at(x+1))&&i<p.length;i++)v=Math.max(v,p[i]);sum[x]+=v}
   const g=cv.getContext("2d"),top=Math.max(...sum)||1;g.clearRect(0,0,W,H);g.fillStyle=getComputedStyle(cv).color;
   sum.forEach((v,x)=>{const h=Math.max(1,v/top*H*.9);g.fillRect(x,(H-h)/2,1,h)})}catch(e){}}}
function mixWindow(o){
 const L=JSON.parse(JSON.stringify(o.tracks||{})),was=JSON.stringify(o.tracks||{}),solo=new Set(),hear={click:false,guide:false};
 let V=null,P=null,raf=0,gone=false,shown=recall("bw.mixcustom",true);const chans={};
 const btn=(cls,text,title,go)=>{const b=mk("button",cls,text);b.type="button";if(title)b.title=title;b.onclick=go;return b};
 const body=mk("div","mxbody"),status=mk("span","mxstatus left"),name=o.name==null?null:mk("input","dlgin mxname");status.setAttribute("role","status");
 const say=t=>{status.textContent=t};
 // what the mix does to a track: its level, or the track's own when the mix leaves it alone
 const db=t=>L[t.key]&&L[t.key].db!=null?L[t.key].db:t.own||0,on=t=>!(L[t.key]&&L[t.key].on===false);
 const tracks=()=>{const out={};for(const [k,v] of Object.entries(L)){const t={};if(v.on===false)t.on=false;if(v.db)t.db=v.db;if(Object.keys(t).length)out[k]=t}return out};
 const same=(a,b)=>JSON.stringify(Object.entries(a).sort().map(([k,v])=>[k,v.on!==false,v.db||0]))===JSON.stringify(Object.entries(b).sort().map(([k,v])=>[k,v.on!==false,v.db||0]));
 const changed=()=>!same(tracks(),JSON.parse(was));
 const w={tracks,changed,say,name:()=>name?name.value.trim():"",close:()=>pop.close()};
 const btns=mk("div","dlgbtns");btns.append(status,...o.buttons(w));
 if(name){name.value=o.name;name.maxLength=40;name.setAttribute("aria-label","Name of the mix");name.placeholder="Name of the mix"}
 body.append(mk("div","dlgsub","Reading the song's tracks…"));
 const pop=popup(o.title,[name||"",body,o.note?mk("div","dlgsub",o.note):"",btns],{sub:o.sub,width:1180,closed(){gone=true;cancelAnimationFrame(raf);if(P)P.close();if(o.closed)o.closed()},
  async dismiss(){if(o.live||!changed()||await ask("Close without keeping this mix? What you set here is lost.","Close",{danger:true}))pop.close()}});
 pop.box.classList.add("mxwin");
 const heard=()=>{if(!P)return;for(const t of V.tracks)P.gain(t.key,t.off||(solo.size?!solo.has(t.key):!on(t))?0:mxGain(db(t)));
  for(const k of ["click","guide"])if(V.cues[k])P.gain("cue:"+k,hear[k]?1:0)};
 function draw(t){const c=chans[t.key],d=db(t),p=mxPos(d)*100+"%";c.el.classList.toggle("off",!on(t)||!!t.off);c.el.classList.toggle("hush",solo.size>0&&!solo.has(t.key));
  c.cap.style.bottom=c.fill.style.height=p;c.cap.setAttribute("aria-valuenow",d);c.cap.setAttribute("aria-valuetext",mxSay(d)+" dB"+(on(t)?"":", off"));
  if(document.activeElement!==c.num)c.num.value=mxSay(d);
  c.on.textContent=on(t)?"On":"Off";c.on.classList.toggle("on",on(t));c.on.setAttribute("aria-pressed",on(t)?"true":"false");
  c.solo.classList.toggle("on",solo.has(t.key));c.solo.setAttribute("aria-pressed",solo.has(t.key)?"true":"false")}
 const all=()=>{V.tracks.forEach(draw);heard();recalls();customs();undos()};
 // every change can be taken back, one at a time or all since the window opened. A drag, or a held arrow key, is one change
 const back=[],ahead=[];let doing="",doneAt=0;
 function change(what,go){const before=JSON.stringify(L),from=tracks();go();if(same(from,tracks()))return;
  if(what!==doing||!what||!what.startsWith("drag")&&Date.now()-doneAt>800)back.push(before);ahead.length=0;doing=what;doneAt=Date.now();
  if(same(JSON.parse(back[back.length-1]),tracks())){back.pop();doing=""}told()}                    // back where it began: nothing to undo
 const told=()=>{if(o.live)o.live(tracks());recalls();customs();undos()};
 const put=x=>{for(const k of Object.keys(L))delete L[k];Object.assign(L,JSON.parse(x))};
 function undo(way){const [a,b]=way==="redo"?[ahead,back]:[back,ahead];if(!a.length)return;const to=way==="all"?a[0]:a[a.length-1];
  if(way==="all"){ahead.length=0;ahead.push(JSON.stringify(L),...a.slice(1).reverse());back.length=0}else{b.push(JSON.stringify(L));a.pop()}
  doing="";put(to);all();told()}
 const set=(t,patch,what)=>change(what||"",()=>adjust(t,patch));
 function adjust(t,patch){const x={...L[t.key],...patch};if(x.on!==false)delete x.on;if(x.db!=null){x.db=Math.max(-60,Math.min(6,x.db));if(t.own&&!x.db)x.db=.1;if(x.db===(t.own||0))delete x.db}      // (0 isn't kept in a mix, so a track with a level of its own gets next to it)
  if(Object.keys(x).length)L[t.key]=x;else delete L[t.key];draw(t);heard()}
 function channel(t){const el=mk("div","mxch"+(t.custom?" custom":"")),lane=mk("div","mxlane"),fill=mk("div","mxfill"),cap=mk("div","mxcap"),meter=mk("div","mxmeter"),lit=mk("i"),num=mk("input","mxnum");
  for(const d of [6,0,-6,-12,-24,-40]){const m=mk("span","mxtick"+(d?"":" zero"),d===0?"0":"");m.style.bottom=mxPos(d)*100+"%";lane.append(m)}
  const groove=mk("div","mxgroove");groove.append(fill);meter.append(lit);lane.append(groove,cap,meter);
  cap.tabIndex=0;for(const [k,v] of [["role","slider"],["aria-orientation","vertical"],["aria-label",t.name+" level"],["aria-valuemin","-60"],["aria-valuemax","6"]])cap.setAttribute(k,v);
  lane.title="Drag to set the level. Double-click for "+(t.own?"its own level":"0 dB");
  const at=y=>{const r=lane.getBoundingClientRect();return 1-(y-r.top)/r.height};let off=null,drag="",downAt=0;
  lane.onpointerdown=ev=>{if(t.off||ev.button)return;ev.preventDefault();cap.focus({preventScroll:true});lane.setPointerCapture(ev.pointerId);const here=at(ev.clientY),p=mxPos(db(t));if(ev.timeStamp-downAt>500)drag="drag"+Math.random();downAt=ev.timeStamp;      // (a double-click is one change)
   off=ev.target===cap?p-here:0;el.classList.add("held");if(!off)set(t,{db:mxDb(here)},drag)};
  lane.onpointermove=ev=>{if(off!=null)set(t,{db:mxDb(at(ev.clientY)+off)},drag)};
  lane.onpointerup=lane.onpointercancel=()=>{off=null;el.classList.remove("held")};
  lane.ondblclick=()=>{if(!t.off)set(t,{db:t.own||0},drag)};
  cap.onkeydown=ev=>{const step={ArrowUp:.5,ArrowRight:.5,ArrowDown:-.5,ArrowLeft:-.5,PageUp:3,PageDown:-3}[ev.key];if(t.off||!step&&ev.key!=="Home"&&ev.key!=="End")return;
   ev.preventDefault();set(t,{db:step?db(t)+step:ev.key==="Home"?6:-60},"key "+t.key)};
  num.inputMode="decimal";num.setAttribute("aria-label",t.name+" level in dB");num.title="Type a level in dB";num.onfocus=()=>num.select();
  num.onchange=()=>{const v=parseFloat(num.value.replace("−","-").replace(",","."));if(!isNaN(v))set(t,{db:Math.round(v*2)/2});num.value=mxSay(db(t))};
  num.onblur=()=>{num.value=mxSay(db(t))};num.onkeydown=ev=>{if(ev.key==="Enter")cap.focus({preventScroll:true})};
  const ob=btn("mxon","On","Plays in this mix. An off track stays in the Live set, muted",()=>set(t,{on:!on(t)})),
   sb=btn("mxsolo","Solo","Hear only this one (more than one can be on). It doesn't change the mix",()=>{solo.has(t.key)?solo.delete(t.key):solo.add(t.key);all()});
  ob.setAttribute("aria-label",t.name+" plays");sb.setAttribute("aria-label","Solo "+t.name);
  const label=mk("div","mxlabel",t.name);label.title=t.name+(t.custom?" (custom track)":"")+(t.steps?". Plays here in the key it was recorded in":"");
  if(t.off){el.title="Switched off in this song's Live set, so a mix can't turn it on";num.disabled=ob.disabled=sb.disabled=true;cap.tabIndex=-1}
  const row=mk("div","mxbtns");row.append(ob,sb);el.append(num,lane,row,label);chans[t.key]={el,cap,fill,num,lit,on:ob,solo:sb,lv:0};return el}
 // recall: the levels every track was recorded at, or another of the song's mixes, copied onto these faders
 const from=mk("div","mxset");let recalls=()=>{},customs=()=>{},undos=()=>{};
 function build(){body.textContent="";const mixes=o.mixes||V.mixes,stems=V.tracks.filter(t=>!t.custom),own=V.tracks.filter(t=>t.custom);
  const play=btn("btn play mxplay","▶ Play","Space plays and stops",()=>toggle()),time=mk("span","mono mxtime"),map=mk("div","mxmap"),strip=mk("div","mxstrip"),wave=mk("canvas","mxwave"),ph=mk("div","mxph");
  for(const s of V.sections){const b=mk("span","",s.name);b.title=s.name;b.style.cssText="left:"+100*s.start/V.length+"%;width:"+100*(s.end-s.start)/V.length+"%;background:"+sectionColor(s.name,V.colors);strip.append(b)}
  map.append(strip,wave,ph);wave.title="Click to play from there";wave.setAttribute("aria-hidden","true");mxWave(wave,o.base,stems,V.length,()=>!gone);
  map.onclick=ev=>{const r=map.getBoundingClientRect();P.play(Math.max(0,Math.min(1,(ev.clientX-r.left)/r.width))*V.length);tick()};
  const cue=k=>{const b=btn("mxchip",k==="click"?"Click":"Guide","Hear it while you mix. A mix doesn't change it",()=>{hear[k]=!hear[k];b.classList.toggle("on",hear[k]);b.setAttribute("aria-pressed",hear[k]?"true":"false");heard()});b.setAttribute("aria-pressed","false");return b};
  const top=mk("div","mxtop");top.append(play,time,map,...["click","guide"].filter(k=>V.cues[k]).map(cue));
  const picks=[["Original",{}],...mixes.map(m=>[m.name,m.tracks||{}])].map(([n,x])=>{const b=btn("mxchip",n,"",()=>{change("",()=>put(JSON.stringify(x)));all()});b.levels=x;return b});
  recalls=()=>picks.forEach(b=>{const is=same(tracks(),b.levels);b.classList.toggle("on",is);b.setAttribute("aria-pressed",is?"true":"false")});
  const un=btn("mxquiet","Undo","Take back the last change (⌘Z; ⇧⌘Z puts it back)",()=>undo()),unall=btn("mxquiet","Undo all","Back to how it was when this opened",()=>undo("all"));
  undos=()=>{if(back.length<(document.activeElement===unall?2:1)&&[un,unall].includes(document.activeElement))play.focus({preventScroll:true});un.hidden=!back.length;unall.hidden=back.length<2};
  const undone=mk("span","mxundo");undone.append(un,unall);from.append(mk("span","mxword","Recall"),...picks,undone);
  const grid=mk("div","mxgrid");grid.append(...V.tracks.map(channel));
  if(own.length){const b=btn("mxchip mxown","","Shows or hides their faders. Hidden ones still play, at the level they're set to",()=>{shown=!shown;store("bw.mixcustom",shown);customs()});
   customs=()=>{const n=own.filter(t=>L[t.key]).length;b.textContent="Custom tracks"+(shown?"":" ("+own.length+" hidden"+(n?", "+n+" changed":"")+")");b.classList.toggle("on",shown);b.setAttribute("aria-pressed",shown?"true":"false");own.forEach(t=>{chans[t.key].el.hidden=!shown})};from.append(b)}
  body.append(top,from,V.tracks.length?grid:mk("div","dlgsub","This song has no tracks to mix."));
  P=mxPlayer(o.base,{...Object.fromEntries(V.tracks.map(t=>[t.key,{name:t.name,clips:t.clips||[{file:t.file,at:0,src:0,len:V.length}]}])),
   ...Object.fromEntries(Object.entries(V.cues).map(([k,f])=>["cue:"+k,{name:k==="click"?"Click":"Guide",clips:[{file:f,at:0,src:0,len:V.length}]}]))},V.length,V.rate,say);
  const show=()=>{const t=P.now();ph.style.left=100*t/V.length+"%";time.textContent=clock(Math.floor(t))+" / "+clock(V.length);play.textContent=P.waiting()?"Loading…":P.on()?"❚❚ Pause":"▶ Play";play.classList.toggle("on",P.on());
   for(const x of V.tracks){const c=chans[x.key],m=P.peak(x.key),v=m>0?mxPos(Math.max(-60,Math.min(6,20*Math.log10(m)))):0;c.lv=Math.max(v,c.lv-.02);c.lit.style.height=100*c.lv+"%";c.lit.classList.toggle("hot",m>1)}};
  tick=()=>{cancelAnimationFrame(raf);if(gone)return;if(P.over()){P.stop();P.seek(0)}show();if(P.on()||V.tracks.some(x=>chans[x.key].lv>0))raf=requestAnimationFrame(tick)};
  toggle=()=>{P.on()?P.stop():P.play();if(!P.on())say("");tick()};
  all();show()}
 let tick=()=>{},toggle=()=>{};
 pop.box.addEventListener("keydown",ev=>{if((ev.metaKey||ev.ctrlKey)&&ev.key.toLowerCase()==="z"&&P&&!ev.target.closest("input")){ev.preventDefault();undo(ev.shiftKey?"redo":"");return}
  if(ev.key!==" "||!P||ev.target.closest("input,button"))return;ev.preventDefault();toggle()});
 fetch(o.base+"api/mix").then(async r=>{const j=await r.json();if(!r.ok)throw new Error(j.error||"error "+r.status);return j})
  .then(j=>{if(gone)return;V=j;build()}).catch(e=>{if(!gone){body.textContent="";body.append(mk("div","errbox","The song's tracks couldn't be read: "+e.message))}});
 return pop}
