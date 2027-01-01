// ---- Arrangements: some bars of a part play other bars of the song ----
// Kept on the block as swap: [{at, bars, audio, from, vocals, in, out}], all counted from 0: `bars` bars from the block's bar `at`
// play the song section `audio` from its bar `from`. The vocal tracks are off there unless `vocals` is true. `in` and `out` are the
// crossfades where they start and end, in quarter bars as a block's own bleed (arrange.item_swaps says the same).
// One with a `track` is for that stem alone, over what the whole part plays there; with `off` it's silent there.
// The selected part opens under the arrangement with its bars drawn large, and half as high for each track. A row is picked at a
// time. Drag across another section's bars and they drop in at the same spot; drag a piece to move it, a white end to change its
// length, its label at an end for the crossfade there, and a row's round handles to fade it in or out.
let barSel, barTrack=null, barFrom=null, barFoc="", barBody=null;      // the piece picked (its first bar; undefined: not chosen yet), the row (a stem's name; null: all tracks), the section to take bars from, what had the focus
const secAt=x=>S.sections.find(s=>s.index===x);
const secBars=s=>Math.max(1,Math.round(s.bars||1));
const barsText=(a,n)=>n===1?"bar "+(a+1):"bars "+(a+1)+"–"+(a+n);
// the part as last laid out: an edit here doesn't change its length, so it stays on screen while the new layout is on its way
function partAt(i){const a=curArr(),key=arrSel+"|"+a.sequence.map(bn).join("|"),b=arrBody();if(b.length)barBody={key,b};return barBody&&barBody.key===key?barBody.b[i]||null:null}
const blockBars=i=>{const b=partAt(i);return b?Math.max(1,Math.round((b.end-b.start)/(S.numerator||4))):0};
const swapsAll=x=>(typeof x==="object"&&x.swap||[]).filter(w=>secAt(w.audio)),swapsOf=x=>swapsAll(x).filter(w=>!w.track);      // those of the whole part
// take bars a to b (b not included) out of what a block borrows. A crossfade goes with its end
function swapsWithout(list,a,b){const out=[];for(const w of list){const e=w.at+w.bars;
  if(w.at<a){const l={...w,bars:Math.min(e,a)-w.at};if(e>a)delete l.out;out.push(l)}
  if(e>b){const by=Math.max(0,b-w.at),r={...w,at:w.at+by,bars:w.bars-by,from:w.from+by};if(by)delete r.in;out.push(r)}}return out}
function swapsSet(i,list){const a=curArr(),o=asObj(a.sequence[i]);o.swap=[...list,...swapsAll(o).filter(w=>w.track)].sort((x,y)=>x.at-y.at);a.sequence[i]=tidyBlock(o)}
// the pieces a block shows, the same bars over and over as one: {at, bars, audio, from, one: how many before they repeat, vocals, in, out}
function piecesOf(list,n){const out=[];for(const w0 of [...list].sort((x,y)=>x.at-y.at)){if(w0.at>=n)continue;const w={...w0,bars:Math.min(w0.bars,n-w0.at)},l=out[out.length-1];
  if(l&&l.at+l.bars===w.at&&l.audio===w.audio&&!!l.vocals===!!w.vocals&&!l.off&&!w.off&&!l.out&&!w.in&&l.bars%l.one===0&&l.from===w.from&&w.bars<=l.one){l.bars+=w.bars;if(w.out)l.out=w.out}
  else out.push({...w,one:w.bars})}return out}
const swapRuns=i=>piecesOf(swapsOf(curArr().sequence[i]),blockBars(i));
// the block's swaps with the piece `old` (or null) now as `r` (or null)
function withRun(list,old,r){if(old)list=swapsWithout(list,old.at,old.at+old.bars);if(!r)return list;const end=r.at+r.bars;list=swapsWithout(list,r.at,end);
 for(let k=r.at;k<end;k+=r.one){const w={at:k,bars:Math.min(r.one,end-k),audio:r.audio,from:r.from};if(r.vocals)w.vocals=true;if(r.off)w.off=true;if(r.in&&k===r.at)w.in=r.in;if(r.out&&k+w.bars===end)w.out=r.out;list.push(w)}
 return list}
// a piece dragged by d bars, in a part of n bars, from a section of m. how: move (where it plays), start or end (its own ends),
// from (which bars it plays), first or last (the ends of those: the same as its own, unless it repeats)
function runMoved(r,how,d,n,m){if(r.off){const q=runMoved({...r,off:false,from:r.at},how,d,n,n);return {...q,off:true,from:q.at}}      // silence has no bars of its own
 const q={...r},lim=(v,a,b)=>Math.max(a,Math.min(b,v)),loop=r.bars>r.one,room=Math.max(r.one,m-r.from);d=Math.round(d);
 if(!loop&&how==="first")how="start";if(!loop&&how==="last")how="end";
 if(how==="move")q.at=lim(r.at+d,0,Math.max(0,n-r.bars));
 else if(how==="from")q.from=lim(r.from+d,0,Math.max(r.from,m-r.one));
 else if(how==="end"){q.bars=lim(r.bars+d,1,loop?n-r.at:Math.min(n-r.at,room));q.one=loop?Math.min(r.one,q.bars):q.bars}
 else if(how==="start"){d=lim(d,loop?-r.at:-Math.min(r.at,r.from),r.bars-1);q.at+=d;q.bars-=d;if(loop)q.one=Math.min(r.one,q.bars);else{q.from+=d;q.one=q.bars}}
 else if(how==="last")q.one=lim(r.one+d,1,Math.min(room,r.bars));
 else if(how==="first"){d=lim(d,Math.max(-r.from,r.one-r.bars),r.one-1);q.from+=d;q.one-=d}
 return q}
// bars a to b of a section, as a piece of a part of n bars: at the same spot, or next to them when they're the part's own
function barsPiece(audio,a,b,n,own){const bars=Math.min(b-a+1,n);let at=Math.min(a,n-bars);if(audio===own&&at===a)at=b+1+bars<=n?b+1:a-bars;
 return at<0?null:{at,bars,one:bars,audio,from:a}}
// one track: what the whole part plays there, and its own over that. A vocal track is silent on borrowed bars unless they're sung
const SAME=["at","bars","audio","from","in","out","off"],alike=(a,b)=>SAME.every(k=>(a[k]||0)===(b[k]||0));
function trackBase(list,own,vocal){return list.map(w=>{const q=vocal&&!w.vocals?{at:w.at,bars:w.bars,audio:own,from:w.at,off:true}:{at:w.at,bars:w.bars,audio:w.audio,from:w.from};if(w.in)q.in=w.in;if(w.out)q.out=w.out;return q})}
function trackList(all,t,own,vocal){let l=trackBase(all.filter(w=>!w.track),own,vocal);for(const {track,vocals,...w} of all)if(track===t)l=[...swapsWithout(l,w.at,w.at+w.bars),w];
 return l.filter(w=>w.off||w.audio!==own||w.from!==w.at).sort((x,y)=>x.at-y.at)}
// the other way: what to keep for the track so that it plays `list`: only what's different from the whole part
function trackKeeps(all,t,list,own,vocal){const base=trackBase(all.filter(w=>!w.track),own,vocal),out=list.filter(w=>!base.some(b=>alike(b,w))).map(w=>({...w,track:t}));
 let gaps=base;for(const w of list)gaps=swapsWithout(gaps,w.at,w.at+w.bars);
 return [...out,...gaps.map(w=>({at:w.at,bars:w.bars,audio:own,from:w.at,track:t}))]}
// the crossfade at the part's bar line k: two pieces that meet there share it
const fadeAt=(list,k)=>{const x=list.find(w=>w.at===k),y=list.find(w=>w.at+w.bars===k);return x&&x.in||y&&y.out||0};
const withFade=(list,k,v)=>list.map(w=>{const q={...w};if(w.at===k){if(v)q.in=v;else delete q.in}if(w.at+w.bars===k){if(v)q.out=v;else delete q.out}return q});
// the crossfade between part i and the one before: on either of them (a bleed back from i, or on from the one before)
function joinAt(i){const q=curArr().sequence,o=asObj(q[i]),p=i?asObj(q[i-1]):{};return o.bleed<0?(o.hard?0:-o.bleed/4):p.bleed>0?(p.hard?0:p.bleed/4):0}
function joinSet(i,bars){const q=curArr().sequence,o=asObj(q[i]),p=asObj(q[i-1]),v=Math.min(64,round3(bars*4)),put=(k,x,b)=>{if(b)x.bleed=b;else delete x.bleed;delete x.hard;q[k]=tidyBlock(x)};
 if(!(o.bleed<0)&&(p.bleed>0||o.bleed>0&&!p.bleed))put(i-1,p,v);      // on the one before already, or this one's is used at its other end
 else if(o.bleed>0){toast("There’s no room for a crossfade here: "+bn(o)+" and "+bn(p)+" have theirs at their other ends.",true);draw();return}
 else put(i,o,-v);markArr()}
// how long a part, or one track in it, fades in or out (bars)
function fadesOf(i,t){const o=asObj(curArr().sequence[i]),n=blockBars(i),len=v=>v==="all"?n:typeof v==="number"?Math.min(n,v):0,own=t!=null&&(o.fades||{})[t]||{};
 return {in:own.in!=null?own.in:len(o.fadein),out:own.out!=null?own.out:len(o.fade),base:{in:len(o.fadein),out:len(o.fade)}}}
function fadeSet(i,t,k,v){const a=curArr(),o=asObj(a.sequence[i]),n=blockBars(i),key=k==="in"?"fadein":"fade";v=Math.max(0,Math.min(n,round3(v)));
 if(t==null){if(v)o[key]=v;else delete o[key]}
 else{const f={...(o.fades||{})},x={...(f[t]||{}),[k]:v};if(v===fadesOf(i,null)[k])delete x[k];if(Object.keys(x).length)f[t]=x;else delete f[t];o.fades=f}
 a.sequence[i]=tidyBlock(o);markArr()}
// a length, in bars, as it's shown and typed: in beats, bars or seconds, whichever is picked
const UNITS=[["beats","Beats"],["bars","Bars"],["sec","Seconds"]],round3=v=>Math.round(v*1000)/1000;
let barUnit=(()=>{try{const v=localStorage.getItem("bw.lenunit");return UNITS.some(u=>u[0]===v)?v:"beats"}catch(e){return "beats"}})();
const unitBars=()=>barUnit==="bars"?1:barUnit==="beats"?1/(S.numerator||4):((curArr()||{}).bpm||S.bpm)/60/(S.numerator||4);      // one of them, in bars
const lenText=bars=>{const v=Math.round(bars/unitBars()*100)/100;return v+(barUnit==="sec"?" s":v===1?" "+barUnit.slice(0,-1):" "+barUnit)};
const fadeSays=v=>v?lenText(Math.abs(v)/4)+(v<0?" before":" after"):"Cut";
// why there's no crossfade to set at the part's own start or end, or ""
function edgeTaken(i,k,n){const q=curArr().sequence,o=asObj(q[i]),p=i?asObj(q[i-1]):{},x=i<q.length-1?asObj(q[i+1]):null;
 if(k===n&&!x)return "Nothing plays after this.";
 return k===0&&(o.bleed<0||o.fadein||p.bleed>0||p.fade)||k===n&&(o.bleed>0||o.fade||x.bleed<0||x.fadein)?"The section’s own fade or crossfade is here.":""}
const barStems=()=>S.stems.filter(s=>!s.reference&&!isClick(s)&&s!==guideStem()),isSung=t=>!!(S.stems.find(s=>s.name===t)||{}).vocal;
const listOf=(i,t)=>t==null?swapsOf(curArr().sequence[i]):trackList(swapsAll(curArr().sequence[i]),t,(partAt(i)||{}).index,isSung(t));
function barsSave(i,t,list,at){const a=curArr(),o=asObj(a.sequence[i]),all=swapsAll(o);
 if(t==null)swapsSet(i,list);else{o.swap=[...all.filter(w=>w.track!==t),...trackKeeps(all,t,list,partAt(i).index,isSung(t))].sort((x,y)=>x.at-y.at);a.sequence[i]=tidyBlock(o)}
 barTrack=t;barSel=at;markArr()}
const ownTracks=x=>[...new Set([...swapsAll(x).filter(w=>w.track).map(w=>w.track),...Object.keys(typeof x==="object"&&x.fades||{})])];
function trackReset(i,t){const a=curArr(),o=asObj(a.sequence[i]);o.swap=swapsAll(o).filter(w=>w.track!==t);o.fades={...(o.fades||{})};delete o.fades[t];a.sequence[i]=tidyBlock(o);barSel=null;markArr()}

// ---- how it looks ----
const hueOf=c=>{const m=/^#(..)(..)(..)$/.exec(c);if(!m)return null;const [r,g,b]=m.slice(1).map(x=>parseInt(x,16)),hi=Math.max(r,g,b),d=hi-Math.min(r,g,b);
 return d<12?null:60*(hi===r?((g-b)/d+6)%6:hi===g?(b-r)/d+2:(r-g)/d+4)};
const hueNear=(a,b,by)=>{const d=Math.abs(a-b)%360;return Math.min(d,360-d)<by};
// a borrowed piece's color: its section's, unless that's too close to the part's own to tell them apart
function lentColor(own,name){const a=secColor(own),b=secColor(name),x=hueOf(a),y=hueOf(b);return a!==b&&(x==null||y==null?x!==y:!hueNear(x,y,18))?b:x!=null&&hueNear(x,155,45)?"var(--violet-strong)":"var(--green-strong)"}
// the waveform: all the song's tracks together (no Click or Guide), from the server's outlines of each file
let barWave=null;
function barWaves(){const files=barStems(),key=files.map(s=>s.file).join("|");if(barWave&&barWave.key===key)return barWave;
 const W=barWave={key,got:[],top:{}};
 (async()=>{for(const s of files){try{const r=await fetch("api/peaks?n=8000&file="+encodeURIComponent(s.file));if(!r.ok)continue;const j=await r.json();if(barWave!==W)return;
   if(j.p&&j.p.length&&j.s){W.got.push({p:j.p,s:j.s,vocal:!!s.vocal,name:s.name});delete W.top[""];document.querySelectorAll("canvas.barwave").forEach(c=>{if(c._t==null||c._t===s.name)c._paint()})}}catch(e){}}})();return W}
function waveAt(W,sec,sing,t){let v=0;for(const g of W.got)if(t!=null?g.name===t:sing||!g.vocal)v+=g.p[Math.floor(sec/g.s*g.p.length)]||0;return v}
// bars of the song from beat `beat`, the first `one` over and over, for one track or all of them
function barCanvas(beat,bars,one,sing,t){const PX=64,cv=$("canvas",{class:"barwave",width:Math.max(1,Math.round(bars*PX)),height:64,"aria-hidden":"true"}),N=S.numerator||4,spb=60/S.bpm;cv._t=t;
 cv._paint=()=>{const W=barWaves(),c=cv.getContext("2d"),key=t||"";c.clearRect(0,0,cv.width,64);if(!W.got.some(g=>t==null||g.name===t))return;
  if(!W.top[key]){let m=0;for(let x=0;x<S.length*spb;x+=.04)m=Math.max(m,waveAt(W,x,true,t));W.top[key]=m||1}
  c.fillStyle="#fff";c.globalAlpha=.6;for(let x=0;x<cv.width;x+=2){const h=Math.max(1,Math.min(1,waveAt(W,(beat+(x/PX%one)*N)*spb,sing,t)/W.top[key])*58);c.fillRect(x,32-h/2,1.5,h)}};
 cv._paint();return cv}
// on the part itself: the stretch that's borrowed
function swapMarks(i){const n=blockBars(i);return !n?[]:swapRuns(i).map(r=>$("div",{class:"aswap",style:`left:${100*r.at/n}%;width:${100*r.bars/n}%;--c:${lentColor(bn(curArr().sequence[i]),secAt(r.audio).name)}`}))}
const runText=r=>barsText(r.at,r.bars).replace("bar","Bar")+(r.bars===1?" plays ":" play ")+secAt(r.audio).name+", "+barsText(r.from,r.one)+(r.bars>r.one?", repeated":"");
const barRuler=(n,W,go)=>$("div",{class:"barruler"},...Array.from({length:n},(_,k)=>$("span",{style:"width:"+100/W+"%",text:String(k+1),...(go?{title:"Click to play from here",onclick:()=>go(k)}:{})})));

// the selected part: {i, n, own: the section its audio is from, name, src: the section to take bars from, W: the bars both lanes have room for}
function barView(){const l=selList(),a=curArr(),i=l.length===1?l[0]:null,b=i!=null&&a&&a.sequence[i]!=null&&partAt(i);if(!b||b.index==null||isRO(a))return null;
 const n=blockBars(i),name=bn(a.sequence[i]),own=b.index;if(barTrack!=null&&!(barOpen&&barStems().some(s=>s.name===barTrack)))barTrack=null;
 const runs=piecesOf(listOf(i,barTrack),n);if(barSel===undefined)barSel=runs.length?runs[0].at:null;
 const r=runs.find(r=>r.at===barSel)||null;
 if(barFrom==null){const base=x=>x.replace(/ \d+$/,""),twin=S.sections.find(s=>s.index!==own&&s.name&&base(s.name)===base((secAt(own)||{}).name||name));barFrom=r&&!r.off?r.audio:twin?twin.index:null}
 const src=secAt(barFrom)||null;return {i,n,name,own,src,b,W:Math.max(n,src?secBars(src):0)}}
let barOpen=(()=>{try{return localStorage.getItem("bw.bartracks")!=="0"}catch(e){return true}})();
// a row of the part: all its tracks (t null), or one
const laneId=t=>"barlane"+(t==null?"":barStems().findIndex(s=>s.name===t)),pick=(t,r)=>{barTrack=t;barSel=r?r.at:null;if(r&&!r.off)barFrom=r.audio};
// drag something by bars: show(d) while it moves, done(moved) at the end
function barDrag(e,lane,W,show,done){if(e.button)return;e.preventDefault();e.stopPropagation();const x=e.clientX,pid=e.pointerId,per=lane.getBoundingClientRect().width/W;let moved=false;
 const move=v=>{if(v.pointerId!==pid||!moved&&Math.abs(v.clientX-x)<3)return;moved=true;show((v.clientX-x)/per)};
 const up=v=>{if(v.pointerId!==pid)return;removeEventListener("pointermove",move);removeEventListener("pointerup",up);removeEventListener("pointercancel",up);
  if(moved){const eat=c=>{c.stopPropagation();c.preventDefault()};addEventListener("click",eat,true);setTimeout(()=>removeEventListener("click",eat,true))}done(moved&&v.type==="pointerup",moved)};
 addEventListener("pointermove",move);addEventListener("pointerup",up);addEventListener("pointercancel",up)}
// a row, and the bars it's taken from, drawn again for a change that isn't made yet
function barsLive(V,t,list,at,say,fades){const x=document.getElementById(laneId(t)),s=document.getElementById("barsrc");if(x)x.replaceWith(partLane(V,t,list,at,say,fades));if(s&&t===barTrack)s.replaceWith(sourceLane(V,list,at));barPaint()}
// drag the piece r by `how`, or move it with the arrow keys
function runHandle(V,t,list,r,how,lane){const m=secBars(secAt(r.audio)),step=d=>runMoved(r,how,d,V.n,m),same=q=>["at","bars","from","one"].every(k=>q[k]===r[k]);
 return {onpointerdown:e=>{if(e.button)return;barFoc=e.currentTarget.id;e.currentTarget.focus({preventScroll:true});let q=r;
   barDrag(e,lane(),V.W,d=>{q=step(d);barsLive(V,t,withRun(list,r,q),q.at,how==="from"||how==="first"||how==="last"?"":barsText(q.at,q.bars).replace("bar","Bar"))},
    (ok,moved)=>{if(ok&&!same(q))barsSave(V.i,t,withRun(list,r,q),q.at);else if(moved||barTrack!==t||barSel!==r.at||barFrom!==r.audio&&!r.off){pick(t,r);draw()}})},
  onclick:e=>e.stopPropagation(),
  onkeydown:e=>{if(e.metaKey||e.ctrlKey||e.altKey)return;if(e.key==="Delete"||e.key==="Backspace"){e.preventDefault();e.stopPropagation();barsSave(V.i,t,withRun(list,r,null),null);return}
   if(e.key==="Enter"){e.preventDefault();pick(t,r);draw();return}
   if(e.key!=="ArrowLeft"&&e.key!=="ArrowRight")return;e.preventDefault();e.stopPropagation();const q=step(e.key==="ArrowLeft"?-1:1);if(!same(q))barsSave(V.i,t,withRun(list,r,q),q.at)}}}
const barGrip=(V,t,list,r,how,side,label,lane)=>$("span",{class:"bargrip "+side,id:"bar"+how,tabindex:"0",role:"slider","aria-label":label,title:label+": drag it, or ← →",
 "aria-valuemin":1,"aria-valuemax":V.W,"aria-valuenow":how==="start"?r.at+1:how==="end"?r.at+r.bars:how==="first"?r.from+1:r.from+r.one,...runHandle(V,t,list,r,how,lane)});
function partLane(V,t,list,at,say,fades){const {i,n,W,own}=V,N=S.numerator||4,P=x=>100*x/W,all=t==null,sings=!V.b.no_vocals&&!V.b.no_lyrics,quiet=!all&&isSung(t)&&!sings,runs=piecesOf(list,n),id=laneId(t),lane=()=>document.getElementById(id),mineRow=barTrack===t;
 const base=all?[]:trackBase(swapsOf(curArr().sequence[i]),own,isSung(t)),F=fades||fadesOf(i,t);
 const el=$("div",{class:"barlane"+(all?"":" half")+(mineRow?" cur":""),id,onclick:e=>{const r=el.getBoundingClientRect(),k=Math.floor((e.clientX-r.left)/r.width*W);if(k<0||k>=n)return;if(!mineRow||barSel!=null){pick(t,null);draw()}apSeek(V.b.start+k*N)}});
 const mine=(a,b)=>{if(b>a)el.append($("div",{class:"barpiece own"+(quiet?" off":""),title:(quiet?"Vocals are off here":"Its own audio")+". Click to play from here",style:`left:${P(a)}%;width:${P(b-a)}%;--c:${secColor(V.name)}`},quiet?null:barCanvas(V.b.src_start+a*N,b-a,b-a,sings,t)))};
 let k=0;for(const r of runs){mine(k,r.at);k=r.at+r.bars;const s=secAt(r.audio),on=mineRow&&r.at===at,says=r.off?"Silent":s.name+" · "+barsText(r.from,r.one)+(r.bars>r.one?", repeated":"");
  el.append($("div",{class:"barpiece"+(on?" on":"")+(r.off?" off":"")+(!all&&base.some(b=>alike(b,r))?" same":""),id:id+"at"+r.at,tabindex:"0",role:"button","aria-pressed":on?"true":"false","aria-label":barsText(r.at,r.bars).replace("bar","Bar")+": "+says,title:says+"\nDrag to move it · Delete puts its own audio back",
    style:`left:${P(r.at)}%;width:${P(r.bars)}%;--c:${lentColor(V.name,s.name)}`,...runHandle(V,t,list,r,"move",lane)},
   r.off?null:barCanvas(s.start+r.from*N,r.bars,r.one,!!r.vocals,t),$("span",{class:"barname",text:says}),
   ...(on?[barGrip(V,t,list,r,"start","l","Where it starts",lane),barGrip(V,t,list,r,"end","r","Where it ends",lane)]:[])))}
 mine(k,n);
 for(const k of new Set(runs.flatMap(r=>[r.at,r.at+r.bars]))){const v=edgeTaken(i,k,n)?0:fadeAt(list,k),a=Math.max(0,k+Math.min(0,v)/4),b=Math.min(n,k+Math.max(0,v)/4);
  if(v&&b>a){const x=$("div",{class:"barfade",style:`left:${P(a)}%;width:${P(b-a)}%`});x.innerHTML='<svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true"><path d="M0 3Q70 10 100 97M0 97Q30 10 100 3"/></svg>';el.append(x)}}
 for(const k of ["in","out"]){const v=F[k],x=k==="in"?0:n-v;
  if(v)el.append($("div",{class:"barramp "+k,style:`left:${P(x)}%;width:${P(v)}%`}));
  if(mineRow){const beat=x=>Math.max(0,Math.min(n,Math.round(x*N)/N)),show=q=>barsLive(V,t,list,at,"",{...F,[k]:q,say:k,open:1}),set=q=>{if(round3(q)!==v)fadeSet(i,t,k,q);else draw()};
   el.append($("span",{class:"barfadeh"+(v?" on":"")+(F.say===k?" drag":""),id:"barfade"+k,tabindex:"0",role:"slider",style:`left:clamp(7px,${P(k==="in"?v:n-v)}%,calc(100% - 7px))`,"aria-label":k==="in"?"Fade in":"Fade out","aria-valuemin":0,"aria-valuemax":n,"aria-valuenow":v,"aria-valuetext":v?lenText(v):"None",
    title:(k==="in"?"Fade in":"Fade out")+(v?": "+lenText(v):"")+". Drag it, or ← →",onclick:e=>e.stopPropagation(),
    onpointerdown:e=>{if(e.button)return;barFoc="barfade"+k;e.currentTarget.focus({preventScroll:true});let q=v;barDrag(e,lane(),W,d=>{q=beat(v+(k==="in"?d:-d));show(q)},(ok,moved)=>{if(ok)set(q);else if(moved)draw()})},
    onkeydown:e=>{if(e.key!=="ArrowLeft"&&e.key!=="ArrowRight"||e.metaKey||e.ctrlKey||e.altKey)return;e.preventDefault();e.stopPropagation();set(beat(v+((e.key==="ArrowRight")===(k==="in")?1:-1)/N))}}));
   if(F.say===k)el.append($("div",{class:"barsay",style:`left:clamp(40px,${P(k==="in"?v:n-v)}%,calc(100% - 40px))`,text:v?"Fade "+k+" "+lenText(v):"No fade"}))}}
 const r=mineRow&&runs.find(r=>r.at===at);if(r)for(const [k,id] of [[r.at,"barin"],[r.at+r.bars,"barout"]]){if(edgeTaken(i,k,n))continue;const v=fadeAt(list,k),lo=k?-Math.min(64,4*k):-16,hi=k<n?Math.min(64,4*(n-k)):16,lim=x=>Math.max(lo,Math.min(hi,round3(Math.round(x/4*N)/N*4)));
  el.append($("span",{class:"barx"+(v?" on":""),id,tabindex:"0",role:"slider",style:`left:clamp(24px,${P(k)}%,calc(100% - 24px))`,text:v?lenText(Math.abs(v)/4):"Cut","aria-label":k===r.at?"Crossfade at the start":"Crossfade at the end","aria-valuemin":lo,"aria-valuemax":hi,"aria-valuenow":v,"aria-valuetext":fadeSays(v),
   title:"Crossfade: drag left and it’s over by the bar line, right and it starts there. ← → too",onclick:e=>e.stopPropagation(),
   onpointerdown:e=>{if(e.button)return;barFoc=id;e.currentTarget.focus({preventScroll:true});let q=v;barDrag(e,lane(),W,d=>{q=lim(v+d*4);barsLive(V,t,withFade(list,k,q),at,fadeSays(q));const g=document.getElementById(id);if(g)g.classList.add("drag")},(ok,moved)=>{if(ok&&q!==v)barsSave(i,t,withFade(list,k,q),at);else if(moved)draw()})},
   onkeydown:e=>{if(e.key!=="ArrowLeft"&&e.key!=="ArrowRight"||e.metaKey||e.ctrlKey||e.altKey)return;e.preventDefault();e.stopPropagation();const q=lim(v+(e.key==="ArrowLeft"?-4:4)/N);if(q!==v)barsSave(i,t,withFade(list,k,q),at)}}))}
 if(say&&r)el.append($("div",{class:"barsay",style:`left:clamp(40px,${P(r.at+r.bars/2)}%,calc(100% - 40px))`,text:say}));
 el.append($("div",{class:"barph",style:"display:none","data-from":V.b.start,"data-room":W*N,"data-len":n*N}));return el}
function sourceLane(V,list,at){const s=V.src,t=barTrack,m=secBars(s),P=x=>100*x/V.W,r=piecesOf(list,V.n).find(r=>r.at===at&&!r.off&&r.audio===s.index),lane=()=>document.getElementById("barsrc");
 const el=$("div",{class:"barlane from"+(t==null?"":" half"),id:"barsrc",onpointerdown:e=>{const box=el.getBoundingClientRect(),k0=Math.floor((e.clientX-box.left)/box.width*V.W);if(k0<0||k0>=m)return;let q=null;
   const pick=d=>{const z=Math.max(0,Math.min(m-1,Math.floor((e.clientX-box.left)/box.width*V.W+d)));q=barsPiece(s.index,Math.min(k0,z),Math.max(k0,z),V.n,V.own)};
   pick(0);barDrag(e,el,V.W,d=>{pick(d);if(q)barsLive(V,t,withRun(list,null,q),q.at,barsText(q.at,q.bars).replace("bar","Bar"))},(ok,moved)=>{if(moved&&!ok){draw();return}
    if(!q){toast("There’s no room next to those bars.",true);draw();return}barFoc=laneId(t)+"at"+q.at;barsSave(V.i,t,withRun(list,null,q),q.at)})}},
  $("div",{class:"barpiece src",style:`left:0;width:${P(m)}%;--c:${s.index===V.own?secColor(V.name):lentColor(V.name,s.name)}`},barCanvas(s.start,m,m,true,t)),
  ...Array.from({length:m-1},(_,k)=>$("i",{class:"barline",style:`left:${P(k+1)}%`})));
 if(r)el.append($("div",{class:"barbox2",id:"barwin",tabindex:"0",role:"slider","aria-label":"Which bars it plays","aria-valuemin":1,"aria-valuemax":m,"aria-valuenow":r.from+1,"aria-valuetext":barsText(r.from,r.one),title:"Plays "+barsText(r.from,r.one)+". Drag to play other bars, or ← →",
   style:`left:${P(r.from)}%;width:${P(r.one)}%`,...runHandle(V,t,list,r,"from",lane)},barGrip(V,t,list,r,"first","l","The first bar it plays",lane),barGrip(V,t,list,r,"last","r","The last bar it plays",lane)));
 return el}
function barPaint(){const b=document.getElementById("barplay");if(b){const t=ap&&apUntil!=null?"■ Stop":"▶ Play this section";if(b.textContent!==t)b.textContent=t}
 document.querySelectorAll(".barph").forEach(p=>{const x=apTime()-p.dataset.from;p.style.display=x>=0&&x<+p.dataset.len&&(ap||x>0)?"":"none";p.style.left=100*x/p.dataset.room+"%"})}
function barPlay(V){if(ap&&apUntil!=null){apStop();return}if(ap)apStop();apP=V.b.start;apUntil=V.b.end;apPlay()}
// a length to type, in the unit picked
function lenField(label,bars,set,tip,why){const inp=$("input",{class:"txt barlen",type:"number",min:"0",step:barUnit==="beats"?"1":"0.5",placeholder:"0",value:bars?String(Math.round(bars/unitBars()*100)/100):"","aria-label":label+" in "+(barUnit==="sec"?"seconds":barUnit),...(why?{disabled:""}:{}),
  onchange:e=>{const v=parseFloat(e.target.value);set(v>0?round3(v*unitBars()):0)}});return $("label",{class:"lbl barlenf",title:why||tip},label+" ",inp)}
// what can be done to the row that's picked, and to the piece that's picked in it
function barTools(V,t,list,r){const {i,n,name}=V,a=curArr(),last=a.sequence.length-1,F=fadesOf(i,t),o=asObj(a.sequence[i]),who=t==null?name:t,out=[];
 const join=(k,label)=>lenField(label,joinAt(k),v=>joinSet(k,v),"Crossfade between "+bn(a.sequence[k-1])+" and "+bn(a.sequence[k])+": both play while one fades out and the other in, over by the bar line");
 out.push($("div",{class:"bartools"},$("b",{text:who}),lenField("Fade in",F.in,v=>fadeSet(i,t,"in",v),"How long "+who+" takes to fade in at the start"+(t==null?" (Click and Guide don’t fade)":"")),
  lenField("Fade out",F.out,v=>fadeSet(i,t,"out",v),"How long "+who+" takes to fade out at the end"+(t==null?" (Click and Guide don’t fade)":"")),
  ...(t==null?[i?join(i,"Crossfade from "+bn(a.sequence[i-1])):null,i<last?join(i+1,"Crossfade into "+bn(a.sequence[i+1])):null]:
   [$("button",{class:"btn small",title:"Silence "+t+" in "+name+". Drag an end to keep some of it",onclick:()=>barsSave(i,t,withRun(list,null,{at:0,bars:n,one:n,audio:V.own,from:0,off:true}),0)},"Silence"),
    ownTracks(o).includes(t)?$("button",{class:"btn small",title:"Undo everything changed for "+t+" here: it plays what the section plays",onclick:()=>trackReset(i,t)},"Same as the section"):null]),
  $("span",{class:"seg",role:"group","aria-label":"Lengths in"},...UNITS.map(([u,l])=>$("button",{class:barUnit===u?"on":"","aria-pressed":barUnit===u?"true":"false",title:"Show and type lengths in "+l.toLowerCase(),onclick:()=>{barUnit=u;try{localStorage.setItem("bw.lenunit",u)}catch(e){}draw()}},l)))));
 if(!r)return out;
 const fade=(label,k)=>{const why=edgeTaken(i,k,n),v=why?0:fadeAt(list,k);return lenField(label,Math.abs(v)/4,x=>barsSave(i,t,withFade(list,k,round3(Math.min(64,x*4))*(v>0?1:-1)),r.at),"Crossfade between these bars and what’s next to them, over by the bar line. Drag its label above to the right to start it there instead.",why)};
 const rep=r.bars>r.one,sec=secAt(r.audio).name;
 out.push($("div",{class:"bartools"},$("b",{text:barsText(r.at,r.bars).replace("bar","Bar")}),fade("Crossfade at the start",r.at),fade("at the end",r.at+r.bars),
  t==null&&singers()&&!lyricsOff()?$("button",{class:"btn small"+(r.vocals?" on":""),"aria-pressed":r.vocals?"true":"false",title:r.vocals?"The vocal tracks play on these bars, with "+sec+"’s words. Click to turn them off.":"The vocal tracks are off on these bars, as they'd sing "+sec+"’s words. Click to turn them on.",
   onclick:()=>barsSave(i,t,withRun(list,r,{...r,vocals:!r.vocals}),r.at)},r.vocals?"Vocals on":"Vocals off"):null,
  !r.off&&(rep||r.at+r.one<n)?$("button",{class:"btn small"+(rep?" on":""),"aria-pressed":rep?"true":"false",title:rep?"Play them once. The rest plays its own audio again.":"Repeat these bars to the end of "+name,onclick:()=>barsSave(i,t,withRun(list,r,{...r,bars:rep?r.one:n-r.at}),r.at)},"Repeat to fill"):null,
  $("button",{class:"btn small",title:who+" plays its own audio here again",onclick:()=>barsSave(i,t,withRun(list,r,null),null)},"Put back")));
 return out}
function barsPanel(){const V=barView();if(!V)return null;const {i,n,name,W}=V,N=S.numerator||4,stems=barStems(),changed=ownTracks(curArr().sequence[i]);
 const row=(label,...x)=>$("div",{class:"barrow"},typeof label==="string"?$("div",{class:"barlabel",text:label}):label,$("div",{class:"barcol"},...x));
 const box=$("div",{class:"barbox"},
  $("div",{class:"barhead"},$("b",{text:name}),$("span",{class:"lbl",text:n+(n===1?" bar":" bars")}),$("button",{class:"play",id:"barplay",onclick:()=>barPlay(V)},"▶ Play this section"),$("span",{style:"flex:1"}),
   stems.length?$("button",{class:"btn small"+(barOpen?" on":""),"aria-expanded":barOpen?"true":"false",title:barOpen?"Show only the whole section":"Show each track, to change one at a time",onclick:()=>{barOpen=!barOpen;try{localStorage.setItem("bw.bartracks",barOpen?"1":"0")}catch(e){}draw()}},"Tracks"):null),
  row("",barRuler(n,W,k=>apSeek(V.b.start+k*N))));
 const secs=S.sections.filter(s=>s.name&&!/count/i.test(s.name)&&s.bars>0),names=secs.map(s=>s.name);
 for(const t of [null,...(barOpen?stems.map(s=>s.name):[])]){const list=listOf(i,t),cur=barTrack===t,r=cur&&piecesOf(list,n).find(r=>r.at===barSel)||null;
  box.append(row($("button",{class:"barlabel"+(cur?" cur":"")+(t!=null&&changed.includes(t)?" own":""),"aria-pressed":cur?"true":"false",title:t==null?"Change all the tracks together":changed.includes(t)?t+" is changed on its own here. Click to work on it":"Work on "+t+" alone",onclick:()=>{if(cur&&barSel==null)return;pick(t,null);draw()}},t==null?"All tracks":t),partLane(V,t,list,barSel)));
  if(!cur)continue;
  box.append($("div",{class:"barwork"},row("",...barTools(V,t,list,r)),
   row("Take bars from",$("div",{class:"barfrom"},...secs.map(s=>$("button",{class:"btn small"+(V.src===s?" on":""),"aria-pressed":V.src===s?"true":"false",onclick:()=>{barFrom=s.index;if(!r||r.audio!==s.index)barSel=null;draw()}},s.name,names.filter(x=>x===s.name).length>1?$("small",{text:" bar "+s.bar}):null)))),
   V.src?row(V.src.name,sourceLane(V,list,barSel),barRuler(secBars(V.src),W)):null,
   row("",$("div",{class:"lbl",text:!V.src?"Pick a section to take bars from.":r&&!r.off?"Drag the piece to move it, or a white end to make it longer or shorter. Drag the box on "+secAt(r.audio).name+" to play other bars of it.":"Drag across the bars you want. They drop in above, at the same spot."}))))}
 box.addEventListener("focusin",e=>{barFoc=e.target.id||""});
 queueMicrotask(()=>{barPaint();const f=barFoc&&document.activeElement===document.body&&document.getElementById(barFoc);if(f)f.focus({preventScroll:true})});
 return box}
