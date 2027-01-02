// ---- selecting slides in bulk: drag across them, ⌘A, copy / paste into another section, delete, shift a whole section ----
let slideClip=[],dragSel=null,dragMoved=false,hoverPanel=null;
const selIn=b=>(sel||[]).filter(x=>x.b===b.name&&x.v===ver).map(x=>x.i).sort((a,c)=>a-c);
const lastSel=b=>{const l=selIn(b);return l.length?l[l.length-1]:null};
function selectAll(b){const n=(b.slides[ver]||[]).length;sel=n?Array.from({length:n},(_,i)=>({b:b.name,v:ver,i})):null;selFrom=sel?sel[0]:null;hoverPanel=b.name;
 if(document.activeElement&&document.activeElement.blur)document.activeElement.blur();refreshTaps()}
function selBar(b){const w=$("span",{class:"selbar","data-b":b.name,style:"display:none"});
 w.append($("span",{class:"lbl selcount"}),$("button",{class:"sbtn",title:"Copy the selected slides (⌘C)",onclick:copySel},"Copy"),
  $("button",{class:"sbtn pastebtn",title:"Paste the copied slides after the selected one, or at the end of this section (⌘V)",onclick:()=>pasteInto(b,lastSel(b))},"Paste"),
  $("button",{class:"sbtn",title:"Delete the selected slides (Delete)",onclick:deleteSel},"Delete"));return w}
function updSelBar(){document.querySelectorAll(".selbar[data-b]").forEach(w=>{const b=block(w.dataset.b);if(!b)return;const n=selIn(b).length,bt=w.querySelectorAll(".sbtn");
  w.style.display=n||slideClip.length?"":"none";w.querySelector(".selcount").textContent=n?n+" selected":"";
  bt[0].style.display=n?"":"none";bt[2].style.display=n?"":"none";bt[1].style.display=slideClip.length?"":"none";bt[1].textContent="Paste "+slideClip.length})}
function copySel(){const list=(sel||[]).filter(x=>x.v===ver);if(!list.length)return;
 const order=S.text.blocks.map(x=>x.name);list.sort((a,c)=>order.indexOf(a.b)-order.indexOf(c.b)||a.i-c.i);
 slideClip=list.map(x=>{const b=block(x.b);return b?(b.slides[ver]||[])[x.i]||"":""}).filter(t=>t.trim());
 try{navigator.clipboard&&navigator.clipboard.writeText(slideClip.join("\n\n"))}catch(e){}
 const st=document.getElementById("tapstatus");if(st)st.textContent="Copied "+slideClip.length+" slide"+(slideClip.length===1?"":"s")+". Select a slide in another section and press ⌘V.";updSelBar()}
// change a section's slides (this layout) and keep each slide's cues with it: origin[k] = where the new slide k was before (-1: new)
function editSlides(b,ns,origin,grp){const old=b.slides[ver]||[];
 if(ver===DEF){const oldT=old.map((t,i)=>{const k=keyFor(b,i);return k&&taps[k]!=null?taps[k]:null});
  Object.keys(taps).forEach(k=>{if(k.startsWith(b.name+":"))delete taps[k]});b.slides[DEF]=ns;let n=0;
  ns.forEach((t,i)=>{if(!t.trim())return;const o=origin[i];if(o>=0&&oldT[o]!=null)taps[b.name+":"+n]=oldT[o];n++});b.lines=ns.filter(t=>t.trim())}
 else{const oldO=old.map((_,i)=>taps[ownKey(ver,b,i)]);old.forEach((_,i)=>delete taps[ownKey(ver,b,i)]);b.slides[ver]=ns;
  origin.forEach((from,i)=>{if(from>=0&&oldO[from]!=null)taps[ownKey(ver,b,i)]=oldO[from]})}}
function deleteSel(){const list=(sel||[]).filter(x=>x.v===ver);if(!list.length)return;const by={};list.forEach(x=>(by[x.b]=by[x.b]||new Set()).add(x.i));histPush();
 for(const bn in by){const b=block(bn);if(!b)continue;const old=b.slides[ver]||[],keep=old.map((_,i)=>i).filter(i=>!by[bn].has(i));editSlides(b,keep.map(i=>old[i]),keep)}
 sel=null;selFrom=null;storeTaps();mark();draw()}
// the panel the pointer is over (a selection may still be in the panel it was copied from)
function panelUnder(){const el=document.querySelector(".section.group:hover"),n=el&&el.querySelector(".gname");return (n&&block(n.value))||block(hoverPanel)}
function pasteInto(b,after){if(!slideClip.length||rec)return;const old=b.slides[ver]||[],at=after==null?old.length:after+1;histPush();
 const origin=[...old.slice(0,at).map((_,i)=>i),...slideClip.map(()=>-1),...old.slice(at).map((_,i)=>at+i)];
 editSlides(b,[...old.slice(0,at),...slideClip,...old.slice(at)],origin);
 sel=slideClip.map((_,k)=>({b:b.name,v:ver,i:at+k}));selFrom=sel[0];storeTaps();mark();draw()}
function shiftAll(b,dir){if(rec||leader(b))return;const d=dir*Q,ks=Object.keys(taps).filter(k=>k.startsWith(b.name+":"));if(!ks.length)return;
 if(Math.min(...ks.map(k=>taps[k]))+d<0)return;histPush();ks.forEach(k=>taps[k]+=d);
 storeTaps();mark();refreshTaps()}
function playPanel(b){if(rec)return;if(panelPlay===b.name&&(playing||starting)){panelPlay=null;panelStop=null;stop();return}
 const o=occOf(b);if(!o)return;play(Math.max(0,o.start-(S.numerator||4)),undefined,secEnd(b),b.name)}
document.addEventListener("mousemove",e=>{if(!dragSel)return;const el=document.elementFromPoint(e.clientX,e.clientY),t=el&&el.closest&&el.closest(".tile[data-b]");
 if(!t||t.dataset.b!==dragSel.b||dragSel.v!==ver)return;const j=+t.dataset.i;if(j===dragSel.i&&!dragMoved)return;dragMoved=true;
 const lo=Math.min(dragSel.i,j),hi=Math.max(dragSel.i,j);sel=[];for(let k=lo;k<=hi;k++)sel.push({b:dragSel.b,v:ver,i:k});selFrom={b:dragSel.b,v:ver,i:dragSel.i};refreshTaps()});
document.addEventListener("mouseup",()=>{if(dragSel){dragSel=null;setTimeout(()=>{dragMoved=false},80)}});
// dragging from empty space draws a box; every slide tile it touches is selected (⌘ or shift keeps what was selected)
let marq=null;
document.addEventListener("mousedown",e=>{if(tab!=="lyrics"||!S||!S.text||e.button!==0||rec)return;const main=document.getElementById("main");
 if(!main||!main.contains(e.target)||e.target.closest("button,input,textarea,select,a,label,.tile,.slidebar,.songbar,.smap,.menu,.stempop,.band,[contenteditable]"))return;
 marq={x:e.clientX,y:e.clientY+main.scrollTop,cx:e.clientX,cy:e.clientY,on:false,base:(e.shiftKey||e.metaKey||e.ctrlKey)&&sel?sel.slice():[],box:null,raf:0}});
function marqTick(){if(!marq)return;const main=document.getElementById("main"),r=main.getBoundingClientRect();
 if(marq.on){if(marq.cy<r.top+60)main.scrollTop-=18;else if(marq.cy>r.bottom-60)main.scrollTop+=18}
 const x0=marq.x,y0=marq.y-main.scrollTop,x1=marq.cx,y1=marq.cy,L=Math.min(x0,x1),T=Math.min(y0,y1),W=Math.abs(x1-x0),H=Math.abs(y1-y0);
 if(!marq.on&&W<5&&H<5){marq.raf=requestAnimationFrame(marqTick);return}
 if(!marq.on){marq.on=true;marq.box=$("div",{style:"position:fixed;pointer-events:none;z-index:50;border:1px solid var(--blue);background:rgb(var(--blue-rgb)/.15)"});document.body.append(marq.box);
  document.body.style.userSelect="none";if(document.activeElement&&document.activeElement.blur)document.activeElement.blur()}
 Object.assign(marq.box.style,{left:L+"px",top:T+"px",width:W+"px",height:H+"px"});
 const hit=[];document.querySelectorAll(".tile[data-b]").forEach(t=>{const q=t.getBoundingClientRect();
  if(q.right>=L&&q.left<=L+W&&q.bottom>=T&&q.top<=T+H)hit.push({b:t.dataset.b,v:ver,i:+t.dataset.i})});
 const have=new Set(marq.base.map(x=>x.b+"|"+x.i));sel=[...marq.base,...hit.filter(x=>!have.has(x.b+"|"+x.i))];if(!sel.length)sel=null;
 selFrom=sel?sel[0]:null;refreshTaps();marq.raf=requestAnimationFrame(marqTick)}
document.addEventListener("mousemove",e=>{if(!marq)return;marq.cx=e.clientX;marq.cy=e.clientY;if(!marq.raf)marq.raf=requestAnimationFrame(marqTick)});
document.addEventListener("mouseup",()=>{if(!marq)return;cancelAnimationFrame(marq.raf);if(marq.box)marq.box.remove();document.body.style.userSelect="";marq=null});
document.addEventListener("keydown",e=>{if(tab!=="lyrics"||!S||!S.text||!(e.metaKey||e.ctrlKey)||e.altKey||rec)return;
 if(/^(TEXTAREA|INPUT|SELECT)$/.test(e.target.tagName))return;const k=e.key.toLowerCase();
 if(k==="a"){const b=panelUnder()||(sel&&sel.length?block(sel[sel.length-1].b):null)||coreList()[0];if(b){e.preventDefault();selectAll(b)}}
 else if(k==="c"&&sel){e.preventDefault();copySel()}
 else if(k==="v"&&slideClip.length){const b=panelUnder()||(sel&&sel.length?block(sel[sel.length-1].b):null);if(b){e.preventDefault();pasteInto(b,lastSel(b))}}});
const NUDGE=1;      // ← / → move slides one beat (a quarter note), whatever the snap
function nudge(dir){if(!sel)return;let moved=false;
 // work out every new time first, so moving one slide can't shift another's
 const plan=sel.filter(x=>x.v===ver).map(x=>{const b=block(x.b);if(!b||leader(b))return null;const t=blockTimes(b,ver)[x.i];return t==null?null:{x,b,t:Math.max(0,t+dir*NUDGE)}}).filter(Boolean);
 plan.forEach(({x,b,t})=>{if(x.v===DEF){const k=keyFor(b,x.i);if(k&&taps[k]!=null){taps[k]=t;moved=true}}
  else{if(!ownHas(b,x.v)){const t0=layoutTimes(b,x.v);ownEntries(x.v,b).forEach(e=>{if(t0[e.i]!=null)taps[e.key]=t0[e.i]})}      // moving a slide gives the section cues of its own
   taps[ownKey(x.v,b,x.i)]=t;moved=true}});
 if(moved){mark();storeTaps();refreshTaps()}}
// a slide's cue put at a chosen spot (clicking the section's bar, or typing its bar in the row): in the Default it is the chunk's tap; in a layout
// the section keeps cues of its own
function setCueAt(b,i,beats,v=ver){if(rec||leader(b))return false;beats=Math.max(0,beats);
 if(v===DEF){const k=keyFor(b,i);if(!k)return false;taps[k]=beats}
 else{if(!ownHas(b,v)){const t0=layoutTimes(b,v);ownEntries(v,b).forEach(e=>{if(t0[e.i]!=null)taps[e.key]=t0[e.i]})}taps[ownKey(v,b,i)]=beats}
 mark();storeTaps();refreshTaps();return true}
// "5" is bar 5; "5.3" is bar 5, beat 3 (and "5.3½" half a beat on)
function parseBar(t){const n=S.numerator||4,m=/^\s*(\d+)(?:\.(\d+)(½)?)?\s*$/.exec(t||"");if(!m)return null;const bar=+m[1],bt=m[2]?+m[2]:1;
 if(bar<1||bt<1||bt>n)return null;return (bar-1)*n+(bt-1)+(m[3]?0.5:0)}
function unmove(){return false}
function countIn(at,from,to){const n=S.numerator||4,spb=60/S.bpm;
 for(let bt=Math.ceil(Math.max(from,to-n)-1e-6);bt<to-1e-6;bt++){const o=AC.createOscillator(),g=AC.createGain(),t=at+(bt-from)*spb;
  o.frequency.value=((bt%n)+n)%n===0?1600:1100;clicks.push(o);
  g.gain.setValueAtTime(0,t);g.gain.linearRampToValueAtTime(0.6,t+0.002);g.gain.exponentialRampToValueAtTime(0.001,t+0.06);
  o.connect(g);g.connect(AC.destination);o.start(t);o.stop(t+0.08)}}
let clickedAt=null;      // where the last click put the playhead: recording from there starts on the nearest bar (recordBeat)
function recordBeat(){const n=S.numerator||4;return playing?beatsNow():posBeats===clickedAt?Math.round(posBeats/n)*n:posBeats}
function seekTap(beats){posBeats=clickedAt=Math.max(0,beats);
 if(playing&&!rec)play(posBeats);else tick()}
// the whole song: every section, lyric sections in their group colour, a mark for each slide change
// a stretched part: the section's colour in diagonal stripes with dark lines
const stripes=c=>`background:repeating-linear-gradient(135deg,${c} 0 6px,rgba(0,0,0,.55) 6px 10px)`;
function songBar(){const L=S.length||1;const bar=$("div",{class:"songbar",title:"Click to move the playhead here"});
 S.sections.forEach(s=>{const b=block(S.text.mapping[s.index]);const core=b&&(b.slides[DEF]||[]).some(t=>t.trim());
  bar.append($("div",{class:"sb"+(core?" core":""),style:`left:${100*s.start/L}%;width:${100*(s.end-s.start)/L}%;`+(core?`background:${secColor(b.name)}`:""),
   title:`${s.name} · bar ${Math.round(s.bar*100)/100}`+(b?` · ${b.name}`:" · no lyrics")},s.name))});
 coreList().forEach(b=>S.sections.filter(s=>S.text.mapping[s.index]===b.name).forEach(s=>{const z=runOf(s,b)[1];if(!near(z,s.end))return;   // once, after the run
  const ex=extAt(s,b);if(ex>0)bar.append($("div",{class:"sbext",style:`left:${100*z/L}%;width:${100*ex/L}%;${stripes(secColor(b.name))}`,title:`${b.name} runs on ${ex/(S.numerator||4)} bar(s)`}))}));
 bar.append($("div",{id:"songmarks"}),$("div",{class:"playhead",id:"songhead"}));
 bar.onclick=e=>{const r=bar.getBoundingClientRect();seekTap(Math.max(0,Math.min(1,(e.clientX-r.left)/r.width))*L)};return bar}
function drawSongMarks(){const box=document.getElementById("songmarks");if(!box)return;box.innerHTML="";const L=S.length||1;
 S.sections.forEach(s=>{const b=block(S.text.mapping[s.index]);if(!b||!coreList().includes(b))return;const base=occOf(b).start;
  [0,...againAt(s)].forEach(a=>blockTimes(b,ver).forEach((t,k)=>{if(t==null||a.slides&&ver===DEF&&!a.slides.includes(k))return;const at=anchor(s,b)+(t-base)+(a.beats||0);if(at<s.start-0.01||at>s.end+(near(runOf(s,b)[1],s.end)?extAt(s,b):0)+0.01)return;
   box.append($("div",{class:"mk",style:`left:${100*at/L}%`}))}))})}
// under each lyric section: the time through the song it's tapped against (from a bar
// before, for pickups), with bar lines, a mark per slide change and the reference
function baseEnd(b){const sec=occOf(b);return spills(b)?runOf(sec,b)[1]:sec.end}
function secEnd(b){return baseEnd(b)+extendOf(b)}
let dragging=null;
// always the section's own length plus 2 bars before it and 2 bars after it
function barSpan(b){const sec=occOf(b),n=S.numerator||4,end=secEnd(b);
 return [Math.max(0,sec.start-2*n),Math.max(end,Math.min(S.length,end+2*n)),sec,end]}
function slideBar(b){const [a,z,sec,end]=barSpan(b),n=S.numerator||4,W=z-a,pc=x=>100*(x-a)/W;
 const box=$("div",{class:"slidebar","data-b":b.name,"data-z":z,title:"Click to move the playhead here. With a slide selected (blue), click to put its cue here."});
 if(sec.start>a)box.append($("div",{class:"lead",style:`width:${pc(sec.start)}%`}));
 const rc=refChoice();if(rc.file){const cv=$("canvas",{width:1200,height:46,class:"wave"});box.append(cv);
  getBuf("ref:"+rc.file).then(buf=>drawLane(cv,buf,refEff(),a*60/S.bpm,z*60/S.bpm,`rgb(${tok("accent-rgb")}/.55)`,false)).catch(()=>{})}
 for(let t=Math.ceil(a/n)*n;t<z-0.01;t+=n)box.append($("div",{class:"bl"+(t===sec.start?" down":""),style:`left:${pc(t)}%`},$("span",{text:String(Math.round(t/n)+1)})));
 S.sections.forEach(x=>{if(x.start>=a-1e-6&&x.start<z-1e-6)box.append($("div",{class:"sname",style:`left:${pc(x.start)}%`},x.name))});
 if(end>baseEnd(b)+1e-6)box.append($("div",{class:"ext",style:`left:${pc(baseEnd(b))}%;width:${pc(end)-pc(baseEnd(b))}%;${stripes(secColor(b.name))};opacity:.45`}));
 box.append($("div",{class:"after",style:`left:${pc(end)}%`}),$("div",{class:"marks"}),$("div",{class:"playhead",style:"display:none"}));
 // drag the end to make the section longer or shorter (whole bars); slides past it are left out
 const lbl=$("span",{class:"endlbl"}),hd=$("div",{class:"endh",style:`left:${pc(end)}%`,title:"Drag to change where these lyrics end"},lbl);box.append(hd);
 const base=baseEnd(b),show=e=>{lbl.textContent=`${Math.round((e-sec.start)/n*100)/100} bars`};show(end);
 hd.onmousedown=ev=>{ev.preventDefault();ev.stopPropagation();const r=box.getBoundingClientRect();dragging=b.name;
  const move=m=>{let e=a+W*(m.clientX-r.left)/r.width;e=Math.max(sec.start+n,Math.min(S.length,Math.round(e/n)*n));
   S.text.timing=S.text.timing||{};const ex=S.text.timing.extend=S.text.timing.extend||{};if(e-base)ex[b.name]=e-base;else delete ex[b.name];
   hd.style.left=Math.min(100,pc(e))+"%";box.querySelector(".after").style.left=Math.min(100,pc(e))+"%";show(e);refreshTaps()};
  const up=()=>{document.removeEventListener("mousemove",move);document.removeEventListener("mouseup",up);dragging=null;box.dataset.dragged="1";storeTaps();mark();draw()};
  document.addEventListener("mousemove",move);document.addEventListener("mouseup",up)};
 box.onclick=e=>{if(e.target.closest(".smk,.endh"))return;const r=box.getBoundingClientRect(),at=a+W*Math.max(0,Math.min(1,(e.clientX-r.left)/r.width));
  const one=selIn(b);if(one.length===1&&!rec&&(!sel||sel.length===1)){const q=Q||(S.numerator||4)/2;if(setCueAt(b,one[0],Math.round(at/q)*q))return}     // a slide is selected: its cue goes here
  seekTap(at)};
 return box}
function drawSlideMarks(){const E=tapEntries();document.querySelectorAll(".slidebar[data-b]").forEach(box=>{const b=block(box.dataset.b);if(!b)return;
 if(dragging!==b.name&&+box.dataset.z!==barSpan(b)[1]){const nb=slideBar(b);box.replaceWith(nb);box=nb}      // its span changed
 const [a,z]=barSpan(b),W=z-a,marks=box.querySelector(".marks");marks.innerHTML="";
 blockTimes(b,ver).forEach((t,i)=>{if(t==null)return;const k=ver===DEF?keyFor(b,i):null,n=k?E.findIndex(e=>e.key===k):-1;
  const m=$("div",{class:"smk"+(t>=secEnd(b)-1e-6?" out":"")+(isSel(b,i)?" sel":"")+(n>=0&&n===lastTap&&rec?" cur":""),style:`left:${100*(Math.min(z,Math.max(a,t))-a)/W}%;border-color:${secColor(b.name)}`,
   title:`Slide ${i+1} · ${fmt(t)}`+" · click, then ← / → to move it"},$("span",{text:String(i+1)}));
  m.onclick=e=>{e.stopPropagation();select(b,i,e)};
  marks.append(m)})})}
// where the song is: the section playing, its lyric section, and the same moment in the
// time through that section is tapped against (repeats reuse that timing)
function playingAt(beats){let s=S.sections.find(x=>beats>=x.start&&beats<x.end);if(!s)return null;
 let b=block(S.text.mapping[s.index]);
 if(!b||!coreList().includes(b)){const i=S.sections.indexOf(s);                       // in the bars a section before runs on into?
  for(let k=i-1;k>=0;k--){const p=S.sections[k],pb=block(S.text.mapping[p.index]);if(pb&&coreList().includes(pb)){if(beats<runOf(p,pb)[1]+extAt(p,pb)){s=p;b=pb}break}}}
 if(!b||!coreList().includes(b))return {s,b:null,local:null};
 return {s,b,local:beats-anchor(s,b)+occOf(b).start}}
let nowKey="";
// the slide up now: {b, s (the time through), i (its chunk by the original's timing)}.
// A section's first slide may come before its downbeat (a pickup): then it's up already.
function slideNow(beats,at){const n=S.numerator||4,core=coreList(),last=(b,local,v)=>{let i=-1;blockTimes(b,v||ver).forEach((t,k)=>{if(t!=null&&t<=local+1e-6)i=k});return i};
 for(const x of S.sections){if(x.start<=beats+1e-6)continue;if(x.start-beats>2*n)break;
  const b2=block(S.text.mapping[x.index]);if(!b2||!core.includes(b2))continue;
  if(runOf(x,b2)[0]<x.start-1e-6)break;                       // the same lyrics straight on: not a new start
  const loc=beats-anchor(x,b2)+occOf(b2).start,i=last(b2,loc);if(i>=0)return {b:b2,s:x,i,i1:last(b2,loc,DEF)};break}
 if(!at||!at.b)return null;const go=v=>last(at.b,inPass(at.b,at.s,at.local,v),v);return {b:at.b,s:at.s,i:go(ver),i1:go(DEF)}}
function moveSlideHeads(beats){syncRecOpen();const at=playingAt(beats);
 document.querySelectorAll(".slidebar[data-b]").forEach(box=>{const b=block(box.dataset.b);if(!b)return;const [a,z]=barSpan(b);
  let t=null;const n=S.numerator||4,base=occOf(b).start;
  for(const o of occurrences(b))if(beats>=o.start-2*n&&beats<Math.max(o.end,runOf(o,b)[1]+extAt(o,b))){t=beats-anchor(o,b)+base;if(beats>=o.start)break}
  const h=box.querySelector(".playhead"),on=t!=null&&t>=a&&t<=z&&(playing||beats>0);h.style.display=on?"":"none";if(on)h.style.left=(100*(t-a)/(z-a))+"%"});
 // the slide showing now (by time, not while recording: then the taps are highlighted)
 let key="",now=playing?slideNow(beats,at):null;
 if(now){const v=versionAt(now.b,now.s);key=now.b.name+"|"+now.i+"|"+now.s.index+"|"+v+"|"+now.i1}
 if(key===nowKey)return;const prevSec=nowKey.split("|")[2];nowKey=key;
 document.querySelectorAll(".now").forEach(e=>e.classList.remove("now"));
 document.querySelectorAll(".section.playing").forEach(e=>e.classList.remove("playing"));
 // tile viewers: the version playing in the card that's playing, each other card its own tab's
 document.querySelectorAll(".tiles[data-tb]").forEach(t=>{const b=block(t.dataset.tb);if(!b)return;
  showTiles(b,now&&now.b===b?versionAt(b,now.s):(altTab[b.name]&&curAlt(b)?altTab[b.name]:""))});
 if(!key)return;const [bn,i,,v,i1]=key.split("|"),q=`[data-b="${CSS.escape(bn)}"][data-i="${i}"]`,nb=block(bn);
 document.querySelectorAll(`.rows .r${q}`+(v?"":`,.tile${q}`)).forEach(e=>e.classList.add("now"));
 if(v){const j=altIndex(nb,v,+i1);if(j>=0)document.querySelectorAll(`.tile.alt[data-b="${CSS.escape(bn)}"][data-ai="${j}"]`).forEach(e=>e.classList.add("now"))}
 const box=document.querySelector(`.slidebar[data-b="${CSS.escape(bn)}"]`),sec=box&&box.closest(".section");
 if(sec){sec.classList.add("playing");const lbl=sec.querySelector(".nowat");if(lbl)lbl.textContent=`▶ bar ${Math.round(now.s.bar*100)/100}`+(v?" · "+v:"");
  }}
// keep everything that shows taps or playback in step, without redrawing the editor
function refreshTaps(){if(tab!=="lyrics"||!S||!S.text||!taps)return;{const lp=document.querySelector(".lyrpanel");if(lp&&lp.classList.contains("recsticky")!==!!rec){lp.classList.toggle("recsticky",!!rec);lp.refold()}}{const rp=document.getElementById("recplan");if(rp&&rp.textContent!==planText())rp.textContent=planText()}const E=tapEntries();const idx={};E.forEach((e,i)=>idx[e.key]=i);
 document.querySelectorAll(".rows .r[data-b]").forEach(r=>{const b=block(r.dataset.b);if(!b)return;const i=+r.dataset.i;
  const t=blockTimes(b,ver)[i];const k=ver===DEF?keyFor(b,i):null;const n=k!=null&&idx[k]!=null?idx[k]:-1;
  const badge=r.querySelector(".t");if(badge.tagName==="INPUT"){if(document.activeElement!==badge)badge.value=t!=null?fmt(t):""}else badge.textContent=t!=null?fmt(t):"—";badge.classList.toggle("set",t!=null);
  const core=coreList().includes(b),any=core&&blockTimes(b,ver).some(x=>x!=null),out=core&&(t!=null?t>=secEnd(b)-1e-6:any&&(sl(b)[i]||"").trim()!=="");
  const nx=rec&&rec.own&&ver===rec.lay&&rec.b===b?ownEntries(rec.lay,b)[ptr]:null;
  r.classList.toggle("next",(n>=0&&n===ptr&&!!rec&&!rec.auto&&!rec.own)||(!!nx&&nx.i===i));r.classList.toggle("sel",isSel(b,i));r.classList.toggle("out",out);
  badge.title=out?(t!=null?"Past the end of this section: not included. Drag the section's end out to include it.":isCustom(ver)?"Needs timing: this slide doesn't start where a chunk starts, so it has no tap to follow. Use Record on this section to give the layout its own timing.":"Not tapped: not included."):badge.title;
  document.querySelectorAll(`.tile[data-b="${CSS.escape(b.name)}"][data-i="${i}"]`).forEach(tl=>{tl.classList.toggle("sel",isSel(b,i));tl.classList.toggle("out",out)})});
 document.querySelectorAll(".tdone[data-b]").forEach(d=>{const b=block(d.dataset.b);d.textContent=b&&sectionDone(leader(b)||b)?"✓ tapped":""});
 document.querySelectorAll(".recbtn[data-b]").forEach(d=>{const b=block(d.dataset.b);d.textContent=b&&sectionDone(b)?"● Record again":"● Record"});
 drawSongMarks();drawSlideMarks();syncRecOpen();
 const cur=document.querySelector(".rows .r.next")||document.querySelector(".rows .r.now");if(cur&&(playing||rec)&&!cur.closest(".collapsed")&&performance.now()>followUntil)cur.scrollIntoView({block:"nearest",behavior:"smooth"});
 document.querySelectorAll(".secplay2[data-b]").forEach(x=>{const on=panelPlay===x.dataset.b&&!!(playing||starting);x.textContent=on?(starting&&!playing?"…":"■"):"▶";x.classList.toggle("on",on&&!!playing)});
 updSelBar();
 const pb=document.getElementById("playbtn");if(pb){pb.textContent=starting&&!rec?"… Loading":playing&&!rec?"❚❚ Pause":"▶ Play";pb.classList.toggle("on",!!playing&&!rec)}
 const ra=document.querySelector(".recall");if(ra){ra.textContent=rec?"■ Stop recording":"● Record sections";ra.classList.toggle("on",!!rec)}}
function noCoreReason(){return S.sections.filter(s=>!/^count/i.test(s.name)).length<2?
 "This song has no section markers and no labelled Guide clips, so its lyrics can't be matched to parts of the song yet.":
 "None of these lyric sections is matched to a section of the song. Their names have to match the song's (VERSE 1 ↔ Verse 1, PRE CHORUS ↔ Pre-Chorus)."}
