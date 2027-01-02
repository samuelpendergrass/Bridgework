// ---- Arrangements: a section up close ----
// Some of a part's bars can play other bars of the song, and it and each of its tracks can fade and crossfade (arrange.py).
// swap: [{at, bars, audio, from, vocals, in, out, track, off}], counted from 0: `bars` bars from the block's bar `at` play the song
//   section `audio` from its bar `from`. The vocal tracks are off there unless `vocals`. `in` and `out`: the crossfades where they
//   start and end, in quarter bars: before the cut (below 0), after it, or [before, after]. With `track` it's for that stem alone,
//   over what the whole part plays there; with `off` it's silent there.
// fadein, fade: bars. cross: [quarter bars before, after] the cut from the part before. fades: {stem: {in, out, cross}}, one stem's own.
// The selected part opens under the arrangement with its bars drawn large, and half as high for each track once they're opened. Rows are picked
// by their names or by dragging across them; the buttons at the top work on what's picked. Every row has dots for its fades, as Live has:
// at the beginning, at each change and at the end. A dot dragged over an edge makes a crossfade, which has one for each of its ends.
let barSel=null,           // the piece picked: its first bar
 barRange=null,            // the bars picked: [first, after the last]
 barRows=[],               // the tracks picked; none: all of them together
 barDot=null,              // the fade picked: {k: the bar line, side: "b", "a" (a crossfade's start, end) or ""}
 barPick=false,            // whether the list of sections to play is open
 cueOpen=false,            // ... or the one of what the Guide can call out (guideCuePick)
 barHold=false,            // whether the bars were picked by dragging, and nothing has been done with them yet
 barFoc="",barBody=null,barTrial=null;      // what had the focus; the part as last laid out; the sequence as it would be while something's dragged
const secAt=x=>S.sections.find(s=>s.index===x);
const secBars=s=>Math.max(1,Math.round(s.bars||1));
const barsText=(a,n)=>n===1?"bar "+(a+1):"bars "+(a+1)+"–"+(a+n);
const seqNow=()=>barTrial||curArr().sequence;
// the part as last laid out: an edit here doesn't change its length, so it stays on screen while the new layout is on its way
function partAt(i){const a=curArr(),key=arrSel+"|"+a.sequence.map(bn).join("|"),b=arrBody();if(b.length===a.sequence.length)barBody={key,b};return barBody&&barBody.key===key?barBody.b[i]||null:null}
const blockBars=i=>{const b=partAt(i),x=curArr().sequence[i];return b?Math.max(1,Math.round((b.end-b.start)/(S.numerator||4))):x==null?0:asObj(x).bars||(arrPalette().find(p=>p.name===bn(x))||{}).bars||0};      // from the song, until it's laid out
const swapsAll=x=>(typeof x==="object"&&x.swap||[]).filter(w=>secAt(w.audio)),swapsOf=x=>swapsAll(x).filter(w=>!w.track);      // those of the whole part
// take bars a to b (b not included) out of what a block borrows. A crossfade goes with its end
function swapsWithout(list,a,b){const out=[];for(const w of list){const e=w.at+w.bars;
  if(w.at<a){const l={...w,bars:Math.min(e,a)-w.at};if(e>a)delete l.out;out.push(l)}
  if(e>b){const by=Math.max(0,b-w.at),r={...w,at:w.at+by,bars:w.bars-by,from:w.from+by};if(by)delete r.in;out.push(r)}}return out}
// the pieces a block shows, the same bars over and over as one: {at, bars, audio, from, one: how many before they repeat, vocals, in, out}
function piecesOf(list,n){const out=[];for(const w0 of [...list].sort((x,y)=>x.at-y.at)){if(w0.at>=n)continue;const w={...w0,bars:Math.min(w0.bars,n-w0.at)},l=out[out.length-1];
  if(l&&l.at+l.bars===w.at&&l.audio===w.audio&&!!l.vocals===!!w.vocals&&!l.off&&!w.off&&!l.out&&!w.in&&l.bars%l.one===0&&l.from===w.from&&w.bars<=l.one){l.bars+=w.bars;if(w.out)l.out=w.out}
  else out.push({...w,one:w.bars})}return out}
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

// one track: what the whole part plays there, and its own over that. A vocal track is silent on borrowed bars unless they're sung
const SAME=["at","bars","audio","from","in","out","off"],alike=(a,b)=>SAME.every(k=>JSON.stringify(a[k]||0)===JSON.stringify(b[k]||0));
function trackBase(list,own,vocal){return list.map(w=>{const q=vocal&&!w.vocals?{at:w.at,bars:w.bars,audio:own,from:w.at,off:true}:{at:w.at,bars:w.bars,audio:w.audio,from:w.from};if(w.in)q.in=w.in;if(w.out)q.out=w.out;return q})}
function trackList(all,t,own,vocal){let l=trackBase(all.filter(w=>!w.track),own,vocal);for(const {track,vocals,...w} of all)if(track===t)l=[...swapsWithout(l,w.at,w.at+w.bars),w];
 return l.filter(w=>w.off||w.audio!==own||w.from!==w.at).sort((x,y)=>x.at-y.at)}
// the other way: what to keep for the track so that it plays `list`: only what's different from the whole part
function trackKeeps(all,t,list,own,vocal){const base=trackBase(all.filter(w=>!w.track),own,vocal),out=list.filter(w=>!base.some(b=>alike(b,w))).map(w=>({...w,track:t}));
 let gaps=base;for(const w of list)gaps=swapsWithout(gaps,w.at,w.at+w.bars);
 return [...out,...gaps.map(w=>({at:w.at,bars:w.bars,audio:own,from:w.at,track:t}))]}
const barStems=()=>S.stems.filter(s=>!s.reference&&!isClick(s)&&s!==guideStem()),isSung=t=>!!(S.stems.find(s=>s.name===t)||{}).vocal;
// what row t (a track, or null: all of them) of part i borrows in the sequence q, and putting it back
const ownOf=i=>(partAt(i)||{}).index,rowList=(q,i,t)=>t==null?swapsOf(q[i]):trackList(swapsAll(q[i]),t,ownOf(i),isSung(t));
function rowPut(q,i,t,list){const o=asObj(q[i]),all=swapsAll(o);
 o.swap=(t==null?[...list,...all.filter(w=>w.track)]:[...all.filter(w=>w.track!==t),...trackKeeps(all,t,list,ownOf(i),isSung(t))]).sort((x,y)=>x.at-y.at);q[i]=tidyBlock(o)}
// whether any vocals are heard in part i (borrowed bars have them only when they're asked for), and muting them all or turning them on
const voxFree=(q,i)=>swapsOf(q[i]).reduce((n,w)=>n-w.bars,blockBars(i))>0,voxOwn=w=>w.track&&isSung(w.track)&&!w.off;
function voxOn(q,i){return asObj(q[i]).vocals!==false&&voxFree(q,i)||swapsAll(q[i]).some(w=>w.track?voxOwn(w):w.vocals)}
function voxPut(q,i,on){const o=asObj(q[i]),all=swapsAll(o),lent=on&&!voxFree(q,i);
 if(on)delete o.vocals;else o.vocals=false;
 o.swap=on?all.map(w=>lent&&!w.track&&!w.off?{...w,vocals:true}:w):all.filter(w=>!voxOwn(w)).map(({vocals,...w})=>w);q[i]=tidyBlock(o)}
const swapRuns=i=>piecesOf(swapsOf(seqNow()[i]),blockBars(i));

// ---- fades ----
const round3=v=>Math.round(v*1000)/1000;
// a crossfade as bars before and after its cut, and back to how it's kept (quarter bars)
const endsOf=v=>Array.isArray(v)?{b:v[0]/4,a:v[1]/4}:{b:v<0?-v/4:0,a:v>0?v/4:0},endsKept=(b,a)=>b&&a?[round3(b*4),round3(a*4)]:round3(a*4)||-round3(b*4)||0;
// at the bar line k inside a part: two pieces that meet there share it
function seamAt(list,k){const x=list.find(w=>w.at===k),y=list.find(w=>w.at+w.bars===k);return endsOf(x&&x.in||y&&y.out||0)}
function withSeam(list,k,b,a){const v=endsKept(b,a);return list.map(w=>{const q={...w};if(w.at===k){if(v)q.in=v;else delete q.in}if(w.at+w.bars===k){if(v)q.out=v;else delete q.out}return q})}
// between part i and the one before it, for row t: {b, a, cut: the cut moves and there's no crossfade}
function joinAt(q,i,t){if(!i||!q[i])return {b:0,a:0};const o=asObj(q[i]),p=asObj(q[i-1]),own=t!=null&&(o.fades||{})[t];
 if(own&&own.cross)return endsOf(own.cross);if(o.cross)return {...endsOf(o.cross),cut:!!o.cut};
 if(o.fadein==="pre"&&!(own&&own.in!=null))return {b:1,a:0};
 const b=o.bleed<0?-o.bleed/4:0,a=p.bleed>0?p.bleed/4:0;if(b||a)return {b,a,cut:!!(b?o.hard:p.hard)};
 const n=blockBars(i-1),x=rowList(q,i,t).find(w=>w.at===0),y=rowList(q,i-1,t).find(w=>w.at+w.bars===n);return endsOf(x&&x.in||y&&y.out||0)}
function joinPut(q,i,t,b,a,cut){if(!i||!q[i])return;b=Math.min(16,Math.max(0,b));a=Math.min(16,Math.max(0,a));const o=asObj(q[i]),p=asObj(q[i-1]),v=[round3(b*4),round3(a*4)];
 if(t!=null){const f={...(o.fades||{})},x={...(f[t]||{})};delete x.cross;f[t]=x;o.fades=f;q[i]=tidyFades(o);const was=joinAt(q,i,t);      // what it plays without one of its own
  if(was.b!==b||was.a!==a||was.cut){o.fades={...f,[t]:{...x,cross:v}};q[i]=tidyFades(o)}}
 else{if(o.fadein==="pre")delete o.fadein;if(o.bleed<0){delete o.bleed;delete o.hard}if(p.bleed>0){delete p.bleed;delete p.hard}delete o.cut;if(b||a){o.cross=v;if(cut)o.cut=true}else delete o.cross;q[i]=tidyBlock(o);q[i-1]=tidyBlock(p);
  const n=blockBars(i-1);rowPut(q,i,null,rowList(q,i,null).map(w=>{const x={...w};if(w.at===0)delete x.in;return x}));rowPut(q,i-1,null,rowList(q,i-1,null).map(w=>{const x={...w};if(w.at+w.bars===n)delete x.out;return x}))}
 if(b||a){fadePut(q,i,t,"in",0);fadePut(q,i-1,t,"out",0)}}      // the crossfade is the fade there
// how long part i, or one track in it, fades in and out (bars): as far as its first and last change, as a fade is within one clip
function roomFor(q,i,t){const n=blockBars(i),k=changesIn(rowList(q,i,t),n,ownOf(i));return k.length?{in:k[0],out:n-k[k.length-1]}:{in:n,out:n}}
function fadesOf(q,i,t){const o=asObj(q[i]),m=roomFor(q,i,t),own=t!=null&&(o.fades||{})[t]||{},len=(v,w,k)=>Math.min(m[k],w!=null?w:v==="all"?m[k]:typeof v==="number"?v:0);return {in:len(o.fadein,own.in,"in"),out:len(o.fade,own.out,"out")}}
function tidyFades(o){const f={};for(const [t,x] of Object.entries(o.fades||{}))if(Object.keys(x).length)f[t]=x;o.fades=f;return tidyBlock(o)}
function fadePut(q,i,t,k,v){const o=asObj(q[i]),key=k==="in"?"fadein":"fade";v=Math.max(0,Math.min(roomFor(q,i,t)[k],round3(v)));
 if(t==null){if(v)o[key]=v;else if(!(o[key]==="pre"))delete o[key]}
 else{const x={...((o.fades||{})[t]||{})};delete x[k];o.fades={...(o.fades||{}),[t]:x};q[i]=tidyFades(o);if(v===fadesOf(q,i,t)[k])return;o.fades[t]={...x,[k]:v}}      // kept only where it's not the part's
 q[i]=tidyFades(o)}
// the dots of a row: {k: its bar line, side, x: where it is}. A crossfade has one for each end; a fade, or nothing yet, has one
function dotsOf(q,i,t){const n=blockBars(i),F=fadesOf(q,i,t),list=rowList(q,i,t),out=[],two=(k,e,x)=>{if(e.b||e.a)out.push({k,side:"b",x:k-e.b},{k,side:"a",x:k+e.a});else out.push({k,side:"",x})};
 two(0,joinAt(q,i,t),F.in);
 for(const k of changesIn(list,n,ownOf(i)))two(k,seamAt(list,k),k);
 two(n,joinAt(q,i+1,t),n-F.out);return out}
// the bar lines inside a part where what plays changes
const changesIn=(list,n,own)=>[...new Set(list.flatMap(w=>[w.at,w.at+w.bars]))].filter(k=>k>0&&k<n&&!continues(list,k,own)).sort((a,b)=>a-b);
// whether the same audio just runs on over the bar line k, so there's nothing to fade
function continues(list,k,own){const at=j=>{const w=list.find(w=>j>=w.at&&j<w.at+w.bars);return w?{s:w.audio,f:w.from+j-w.at,o:!!w.off}:{s:own,f:j,o:false}},x=at(k-1),y=at(k);return x.s===y.s&&x.o===y.o&&(x.o||x.f+1===y.f)}
// a dot dragged to x. Over the part's edge a fade turns into a crossfade with the part next to it, as in Live. Each end stays on its side of the cut
function dotPut(q,i,t,k,side,x){const n=blockBars(i),list=rowList(q,i,t),b=e=>side==="a"?e.b:Math.max(0,k-x),a=e=>side==="b"?e.a:Math.max(0,x-k);
 if(k>0&&k<n){const e=seamAt(list,k);rowPut(q,i,t,withSeam(list,k,b(e),a(e)));return}
 const j=k?i+1:i,e=joinAt(q,j,t),near=j>0&&j<q.length;
 if(near&&(side||(k?x>n:x<0)))return joinPut(q,j,t,side?b(e):k?0:-x,side?a(e):k?x-n:0,e.cut);
 if(near&&(e.b||e.a))joinPut(q,j,t,0,0);fadePut(q,i,t,k?"out":"in",k?n-x:x)}
// a length, in bars, as it's shown and typed: in beats, bars or seconds, whichever is picked
const UNITS=[["beats","Beats"],["bars","Bars"],["sec","Seconds"]];
let barUnit=(()=>{try{const v=localStorage.getItem("bw.lenunit");return UNITS.some(u=>u[0]===v)?v:"beats"}catch(e){return "beats"}})();
const unitBars=()=>barUnit==="bars"?1:barUnit==="beats"?1/(S.numerator||4):((curArr()||{}).bpm||S.bpm)/60/(S.numerator||4);      // one of them, in bars
const lenText=bars=>{const v=Math.round(bars/unitBars()*100)/100;return v+(barUnit==="sec"?" s":v===1?" "+barUnit.slice(0,-1):" "+barUnit)};
// the length of the fade a dot belongs to, and setting it: a crossfade keeps its sides in proportion
function dotLen(q,i,t,k){const n=blockBars(i),e=k>0&&k<n?seamAt(rowList(q,i,t),k):joinAt(q,k?i+1:i,t),F=fadesOf(q,i,t);return e.b||e.a?{v:e.b+e.a,e}:{v:k===0?F.in:k===n?F.out:0,e}}
function dotLenPut(q,i,t,k,v){const n=blockBars(i),{v:was,e}=dotLen(q,i,t,k);
 if(e.b||e.a||k>0&&k<n){const f=e.b+e.a?e.b/was:1;if(k>0&&k<n)rowPut(q,i,t,withSeam(rowList(q,i,t),k,Math.min(k,v*f),Math.min(n-k,v*(1-f))));else joinPut(q,k?i+1:i,t,v*f,v*(1-f),e.cut)}
 else fadePut(q,i,t,k?"out":"in",v)}
const ownTracks=x=>[...new Set([...swapsAll(x).filter(w=>w.track).map(w=>w.track),...Object.keys(typeof x==="object"&&x.fades||{})])];

// ---- changes ----
const picked=()=>barRows.length?barRows:[null];
// rows a drag on row t changes: all that are picked, when it's one of them
const rowsWith=t=>picked().includes(t)?picked():[t];
function barsEdit(f){const a=curArr(),q=JSON.parse(JSON.stringify(a.sequence));f(q);barTrial=null;barHold=false;if(JSON.stringify(q)===JSON.stringify(a.sequence)){draw();return}a.sequence=q;markArr()}
// the piece r changed by f, in each of those rows that has it at the same bars
function editRuns(q,i,rows,r,f){const n=blockBars(i);for(const t of rows){const list=rowList(q,i,t),x=piecesOf(list,n).find(x=>x.at===r.at&&x.bars===r.bars);if(x)rowPut(q,i,t,withRun(list,x,f(x)))}}
// bars a to b (b not included) of the picked rows play the same bars of section s: as near to the same spot as it has them
function takeBars(s,a,b,n,rows,i){const m=secBars(s),bars=Math.min(b-a,m),from=Math.max(0,Math.min(a,m-bars));
 barsEdit(q=>{for(const t of rows)rowPut(q,i,t,withRun(rowList(q,i,t),null,{at:a,bars,one:bars,audio:s.index,from}).filter(w=>w.off||w.audio!==ownOf(i)||w.from!==w.at))});return [a,a+bars]}

// ---- how it looks ----
// the waveform: all the song's tracks together (no Click or Guide), from the server's outlines of each file
const barWaveOf={};
function barWaves(files=barStems()){const key=files.map(s=>s.file).join("|");if(barWaveOf[key])return barWaveOf[key];
 const W=barWaveOf[key]={got:[],top:{}};
 (async()=>{for(const s of files){try{const r=await fetch("api/peaks?n=8000&file="+encodeURIComponent(s.file));if(!r.ok)continue;const j=await r.json();
   if(j.p&&j.p.length&&j.s){W.got.push({p:j.p,s:j.s,file:s.file,vocal:!!s.vocal,name:s.name});delete W.top[""];document.querySelectorAll("canvas.barwave").forEach(c=>{if(c._t==null||c._t===s.name)c._paint()});wavesPaint()}}catch(e){}}})();return W}
function waveAt(W,sec,sing,t){let v=0;for(const g of W.got)if(t!=null?g.name===t:sing||!g.vocal)v+=g.p[Math.floor(sec/g.s*g.p.length)]||0;return v}
// bars of the song from beat `beat`, the first `one` over and over, from `skip` bars in; for one track or all of them. ink: its color.
// It's drawn at the size it has on the page, so once it's there (barsPaint)
function barCanvas(beat,bars,one,sing,t,ink,skip=0){const cv=$("canvas",{class:"barwave","aria-hidden":"true"}),N=S.numerator||4,spb=60/S.bpm;cv._t=t;
 cv._paint=()=>{const W=barWaves(),key=t||"",w=cv.clientWidth,h=cv.clientHeight,ratio=window.devicePixelRatio||1;if(!w||!W.got.some(g=>t==null||g.name===t))return;
  if(!W.top[key]){let m=0;for(let x=0;x<S.length*spb;x+=.04)m=Math.max(m,waveAt(W,x,true,t));W.top[key]=m||1}
  cv.width=Math.round(w*ratio);cv.height=Math.round(h*ratio);const c=cv.getContext("2d");c.scale(ratio,ratio);
  c.fillStyle=ink;for(let x=0;x<w;x+=2){const y=Math.max(1,Math.min(1,waveAt(W,(beat+((skip+x/w*bars)%one)*N)*spb,sing,t)/W.top[key])*(h-4));c.fillRect(x,(h-y)/2,1.5,y)}};
 return cv}
const barsPaint=()=>document.querySelectorAll("canvas.barwave").forEach(c=>c._paint());
// whether all of part i is another section's audio, chosen for it
const lentAll=i=>{const x=curArr().sequence[i],b=partAt(i),s=x!=null&&asObj(x).audio!=null&&b&&secAt(b.index);return !!s&&s.name!==bn(x)};
// a waveform's color, as on the arrangement: white, or another section's where it plays that one's audio
function pieceInk(j,s){return lentAt(j,s)?waveInk(secAt(s.run?s.run.audio:partAt(j).index).name):tok("n74")}
// on the part itself: stripes where it plays another section's audio. Its waveform, under them, has that section's color
function swapMarks(i,all){const n=blockBars(i);return !n?[]:(all?[{at:0,bars:n}]:swapRuns(i)).map(r=>$("div",{class:"aswap",style:`left:${100*r.at/n}%;width:${100*r.bars/n}%`}))}
const runText=r=>barsText(r.at,r.bars).replace("bar","Bar")+(r.bars===1?" plays ":" play ")+secAt(r.audio).name+", "+barsText(r.from,r.one)+(r.bars>r.one?", repeated":"");
let barOpen=(()=>{try{return localStorage.getItem("bw.trackrows")==="1"}catch(e){return false}})();      // the tracks, under the whole part: folded until they're opened
// the selected part: {i, n, name, own: the section its audio is from, L, R: bars of the parts next to it that show, W: bars across}
function barView(){const l=selList(),a=curArr(),i=l.length===1?l[0]:null,b=i!=null&&a&&a.sequence[i]!=null&&partAt(i);if(!b||b.index==null||isRO(a))return null;
 const n=blockBars(i),names=barStems().map(s=>s.name);barRows=barOpen?barRows.filter(t=>names.includes(t)):[];
 const pad=j=>{if(!partAt(j))return 0;let far=0;for(const t of [null,...ownTracks(a.sequence[Math.max(i,j)])]){const e=joinAt(a.sequence,Math.max(i,j),t);far=Math.max(far,j<i?e.b:e.a)}return Math.min(blockBars(j),Math.max(n>4?2:1,Math.ceil(far)))};
 const L=i?pad(i-1):0,R=pad(i+1);if(barSel!=null&&!picked().some(t=>piecesOf(rowList(seqNow(),i,t),n).some(r=>r.at===barSel)))barSel=null;
 return {i,n,name:bn(a.sequence[i]),own:b.index,b,L,R,W:L+n+R,P:x=>100*(x+L)/(L+n+R)}}
const laneId=t=>"barlane"+(t==null?"":barStems().findIndex(s=>s.name===t));
// drag something by bars: show(d, event) while it moves, done(moved) at the end
function barDrag(e,lane,W,show,done){if(e.button)return;e.preventDefault();e.stopPropagation();const x=e.clientX,pid=e.pointerId,per=lane.getBoundingClientRect().width/W;let moved=false;
 const move=v=>{if(v.pointerId!==pid||!moved&&Math.abs(v.clientX-x)<3)return;moved=true;show((v.clientX-x)/per,v)};
 const up=v=>{if(v.pointerId!==pid)return;removeEventListener("pointermove",move);removeEventListener("pointerup",up);removeEventListener("pointercancel",up);
  if(moved){const eat=c=>{c.stopPropagation();c.preventDefault()};addEventListener("click",eat,true);setTimeout(()=>removeEventListener("click",eat,true))}done(moved&&v.type==="pointerup",moved)};
 addEventListener("pointermove",move);addEventListener("pointerup",up);addEventListener("pointercancel",up)}
// rows drawn again for a change that isn't made yet
function barsLive(V,rows,f,say){barTrial=JSON.parse(JSON.stringify(curArr().sequence));f(barTrial);const open=barOpen?barStems().map(s=>s.name):[];
 for(const t of rows.includes(null)?[null,...open]:rows){const x=document.getElementById(laneId(t));if(x)x.replaceWith(partLane(V,t,rows.includes(t)?say:null))}barTrial=null;barsPaint();barPaint()}
// the dot the pointer has, moved to x for every row picked: at the same bar line. Its own row's other dots are as far as it goes
function dotHandle(V,t,d,x0,lo,hi){const {i}=V,N=S.numerator||4,rows=rowsWith(t),has=rows.filter(r=>d.k===0||d.k===V.n||dotsOf(seqNow(),i,r).some(y=>y.k===d.k)),id=dotId(t,d);
 const put=(q,x)=>{for(const r of has)dotPut(q,i,r,d.k,d.side,x)},to=(x,free)=>Math.max(lo,Math.min(hi,free?round3(x):Math.round(x*N)/N)),says=q=>{const {v,e}=dotLen(q,i,t,d.k);return !v?"No fade":(e.b||e.a?e.cut?"Cut moved ":"Crossfade ":d.k?"Fade out ":"Fade in ")+lenText(v)};
 const take=()=>{if(!picked().includes(t))barRows=t==null?[]:[t];barDot={k:d.k,side:d.side};barSel=null;barRange=null;barFoc=id};
 const clear=()=>{barDot={k:d.k,side:""};barFoc=dotId(t,barDot);barsEdit(q=>{for(const r of has)dotLenPut(q,i,r,d.k,0)})};
 return {onpointerdown:e=>{if(e.button)return;take();if(tapTwice(id)){e.preventDefault();e.stopPropagation();clear();return}e.currentTarget.focus({preventScroll:true});let x=x0;const lane=document.getElementById(laneId(t));
   barDrag(e,lane,V.W,(m,v)=>{x=to(x0+m,v.metaKey||v.altKey);barsLive(V,has,q=>put(q,x),q=>({x,text:says(q)}))},ok=>{if(ok&&x!==x0){const near=d.side?d.side:(d.k===0&&x<0?"b":d.k===V.n&&x>V.n?"a":d.k>0&&d.k<V.n?x<d.k?"b":"a":"");barDot={k:d.k,side:near};barFoc=dotId(t,barDot);barsEdit(q=>put(q,x))}else draw()})},
  onclick:e=>e.stopPropagation(),
  onkeydown:e=>{if(e.key!=="ArrowLeft"&&e.key!=="ArrowRight"||e.metaKey||e.ctrlKey)return;e.preventDefault();e.stopPropagation();const x=to(x0+(e.key==="ArrowLeft"?-1:1)/N);if(x===x0)return;take();
   const side=d.side||(d.k===0&&x<0?"b":d.k===V.n&&x>V.n?"a":d.k>0&&d.k<V.n?x<d.k?"b":"a":"");barDot={k:d.k,side};barFoc=dotId(t,barDot);barsEdit(q=>put(q,x))}}}
// a dot pressed twice. The page is drawn again after the first, so it's the same dot by its id
let dotTap={id:"",t:0};
function tapTwice(id){const now=Date.now(),twice=dotTap.id===id&&now-dotTap.t<400;dotTap={id:twice?"":id,t:now};return twice}
const dotId=(t,d)=>laneId(t)+"dot"+d.k+d.side;
// drag the piece r (how: move, start or end), ⌥-drag to play other bars of its section in the same place, or the arrow keys
function runHandle(V,t,r,how){const m=secBars(secAt(r.audio)),rows=rowsWith(t),step=(x,h,d)=>runMoved(x,h,d,V.n,m),same=q=>["at","bars","from","one"].every(k=>q[k]===r[k]);
 const take=q=>{if(!picked().includes(t))barRows=t==null?[]:[t];barSel=q.at;barRange=[q.at,q.at+q.bars];barDot=null;barFoc=laneId(t)+"at"+q.at},edit=(h,d)=>q=>editRuns(q,V.i,rows,r,x=>step(x,h,d));
 return {onpointerdown:e=>{if(e.button||e.shiftKey||e.metaKey||e.ctrlKey)return;const h=how==="move"&&e.altKey&&!r.off?"from":how;take(r);let q=r,by=0;e.currentTarget.focus({preventScroll:true});
   barDrag(e,document.getElementById(laneId(t)),V.W,d=>{by=h==="from"?-d:d;q=step(r,h,by);barSel=q.at;barsLive(V,rows,edit(h,by),()=>({x:q.at+q.bars/2,text:h==="from"?secAt(r.audio).name+" "+barsText(q.from,q.one):barsText(q.at,q.bars).replace("bar","Bar")}))},
    ok=>{if(ok&&!same(q)){take(q);barsEdit(edit(h,by))}else{barSel=r.at;draw()}})},
  onclick:e=>e.stopPropagation(),
  onkeydown:e=>{if(e.metaKey||e.ctrlKey)return;if(e.key==="Enter"){e.preventDefault();take(r);draw();return}
   if(e.key!=="ArrowLeft"&&e.key!=="ArrowRight")return;e.preventDefault();e.stopPropagation();const h=how==="move"&&e.altKey&&!r.off?"from":how,d=e.key==="ArrowLeft"?-1:1,q=step(r,h,d);if(!same(q)){take(q);barsEdit(edit(h,d))}}}}
// what a part plays in a row, as stretches: {a, b (bars), beat, one, off, run: the borrowed piece, name}
function stretches(q,j,t){const b=partAt(j),n=blockBars(j),N=S.numerator||4,quiet=t!=null&&isSung(t)&&(b.no_vocals||b.no_lyrics),out=[];let k=0;
 const own=z=>{if(z>k)out.push({a:k,b:z,beat:b.src_start+k*N,one:z-k,off:quiet,sing:!b.no_vocals&&!b.no_lyrics})};
 for(const r of piecesOf(rowList(q,j,t),n)){own(r.at);out.push({a:r.at,b:r.at+r.bars,beat:secAt(r.audio).start+r.from*N,one:r.one,off:r.off,sing:!!r.vocals,run:r});k=r.at+r.bars}own(n);return out}
function partLane(V,t,say){const {i,n,L,R,W,P,own}=V,N=S.numerator||4,q=seqNow(),id=laneId(t),on=picked().includes(t),base=t==null?[]:trackBase(swapsOf(q[i]),own,isSung(t)),w=x=>100*x/W;
 const el=$("div",{class:"barlane"+(t==null?" sec":" half")+(on?" cur":""),id,tabindex:"-1",...rangeHandle(V,t)});
 // the parts next to it, as far as they show
 for(const [j,from,to,x] of [[i-1,blockBars(i-1)-L,blockBars(i-1),-L],[i+1,0,R,n]])if(to>from)for(const s of stretches(q,j,t)){const a=Math.max(from,s.a),b=Math.min(to,s.b);if(b>a)el.append($("div",{class:"barpiece next"+(s.off?" off":""),style:`left:${P(x+a-from)}%;width:${w(b-a)}%;--c:${secColor(bn(q[j]))}`},!s.off&&(s.run||lentAll(j))?$("i",{class:"barstripes"}):null,s.off?null:barCanvas(s.beat,b-a,s.one,s.sing,t,pieceInk(j,s),a-s.a),x+a-from===-L||x+a===n?$("span",{class:"barname",text:bn(q[j])}):null))}
 for(const s of stretches(q,i,t)){const r=s.run,sel=r&&on&&r.at===barSel,name=r&&!r.off?secAt(r.audio).name:"",says=r?r.off?"Silent":name+" · "+barsText(r.from,r.one)+(r.bars>r.one?", repeated":""):s.off?"Vocals off":"",lent=r?!r.off&&r.audio!==own:lentAll(i);
  // on the section's own track: which audio it is, and which bars of it under that, as the arrangement has the name and length
  const two=t==null&&(r?[name,barsText(r.from,r.one).replace("bar","Bar")+(r.bars>r.one?", repeated":"")]:[V.name,s.a===0&&s.b===n?n+(n===1?" bar":" bars"):barsText(s.a,s.b-s.a).replace("bar","Bar")]);
  const label=two?[$("span",{class:"barname",text:two[0]}),$("small",{class:"barof",text:two[1]})]:[$("span",{class:"barname",text:says})];
  el.append($("div",{class:"barpiece"+(r?"":" own")+(s.off?" off":"")+(sel?" on":"")+(r&&t!=null&&base.some(b=>alike(b,r))?" same":""),style:`left:${P(s.a)}%;width:${w(s.b-s.a)}%;--c:${secColor(V.name)}`,
    ...(r?{id:id+"at"+r.at,tabindex:"0",role:"button","aria-pressed":sel?"true":"false","aria-label":barsText(r.at,r.bars).replace("bar","Bar")+": "+says,onkeydown:runHandle(V,t,r,"move").onkeydown}:{})},
   lent&&!r&&!s.off?$("i",{class:"barstripes"}):null,s.off?null:barCanvas(s.beat,s.b-s.a,s.one,s.sing,t,pieceInk(i,s)),r?$("div",{class:"barband"+(lent?" lent":""),title:says+"\nDrag this bar to move it"+(r.off?"":" · ⌥-drag to play other bars of "+name)+" · Delete puts its own audio back",...runHandle(V,t,r,"move"),onkeydown:null},...label):t==null||says?label[0]:null,t==null&&!r?label[1]:null,
   ...(sel?[["start","l","Where it starts"],["end","r","Where it ends"]].map(([how,side,label])=>$("span",{class:"bargrip "+side,title:label+": drag it",...runHandle(V,t,r,how)})):[])))}
 if(on&&barRange&&barSel==null)el.append($("div",{class:"barrange",style:`left:${P(barRange[0])}%;width:${w(barRange[1]-barRange[0])}%`}));
 for(const k of [0,n])if(k?R:L)el.append($("i",{class:"baredge",style:`left:${P(k)}%`}));
 const F=fadesOf(q,i,t),dots=dotsOf(q,i,t),X='<svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true"><path d="M0 3Q70 10 100 97M0 97Q30 10 100 3"/></svg>';
 for(const d of dots)if(d.side==="b"){const z=dots.find(y=>y.k===d.k&&y.side==="a").x,cut=(d.k===0||d.k===n)&&joinAt(q,d.k?i+1:i,t).cut,x=$("div",{class:"barfade"+(cut?" cut":""),style:`left:${P(d.x)}%;width:${w(z-d.x)}%`});if(!cut)x.innerHTML=X;el.append(x)}
 if(F.in&&!dots[0].side)el.append($("div",{class:"barramp in",style:`left:${P(0)}%;width:${w(F.in)}%`}));
 if(F.out&&!dots[dots.length-1].side)el.append($("div",{class:"barramp out",style:`left:${P(n-F.out)}%;width:${w(F.out)}%`}));
 dots.forEach((d,z)=>{const before=dots.filter(y=>y.k<d.k).pop(),after=dots.find(y=>y.k>d.k),lo=d.side==="a"?d.k:before?before.x:-L,hi=d.side==="b"?d.k:after?after.x:n+R,sel=on&&barDot&&barDot.k===d.k&&barDot.side===d.side,len=dotLen(q,i,t,d.k).v;
  const label=d.side?d.side==="b"?"Crossfade starts":"Crossfade ends":d.k===0?"Fade in":d.k===n?"Fade out":"Crossfade";
  el.append($("span",{class:"bardot"+(len?" on":"")+(sel?" sel":""),id:dotId(t,d),tabindex:"0",role:"slider",style:`left:clamp(6px,${P(d.x)}%,calc(100% - 6px))`,"aria-label":label+(t==null?"":", "+t),"aria-valuemin":round3(lo),"aria-valuemax":round3(hi),"aria-valuenow":round3(d.x),"aria-valuetext":len?lenText(len):"None",
   title:label+(len?": "+lenText(len):"")+"\nDrag it"+(d.side?"":d.k===0&&L||d.k===n&&R?", or over the edge to crossfade with "+bn(q[d.k?i+1:i-1]):"")+" · double-click to remove it · ⌘-drag for any spot between beats",...dotHandle(V,t,d,d.x,lo,hi)}))});
 const s=say&&say(q);if(s)el.append($("div",{class:"barsay",style:`left:clamp(60px,${P(s.x)}%,calc(100% - 60px))`,text:s.text}));
 el.append($("div",{class:"barph",style:"display:none","data-from":V.b.start-L*N,"data-room":W*N}));return el}
// drag across a row's own bars to pick them, down over more tracks for those too; a click always puts the playhead there, and picks the row (⌘ or ⇧: one more) and what was borrowed there
function rangeHandle(V,t){const {n,L,W}=V,N=S.numerator||4,names=barStems().map(s=>s.name),at=(e,box)=>Math.max(0,Math.min(n-1,Math.floor((e.clientX-box.left)/box.width*W-L)));
 return {onpointerdown:e=>{if(e.button)return;const lane=e.currentTarget,box=lane.getBoundingClientRect(),k0=at(e,box),add=e.metaKey||e.ctrlKey||e.shiftKey;lane.focus({preventScroll:true});barFoc=laneId(t);
   barDrag(e,lane,W,(d,v)=>{const k=at(v,box);barRange=[Math.min(k0,k),Math.max(k0,k)+1];barHold=true;barSel=null;barDot=null;
     if(t==null)barRows=[];else{const over=names.findIndex(x=>{const r=document.getElementById(laneId(x)).getBoundingClientRect();return v.clientY>=r.top-4&&v.clientY<=r.bottom+4}),a=names.indexOf(t),z=over<0?a:over;if(over>=0||!barRows.includes(t))barRows=names.slice(Math.min(a,z),Math.max(a,z)+1)}
     for(const x of [null,...(barOpen?names:[])])document.getElementById(laneId(x)).replaceWith(partLane(V,x,x===t?()=>({x:(barRange[0]+barRange[1])/2,text:barsText(barRange[0],barRange[1]-barRange[0]).replace("bar","Bar")}):null));barsPaint()},
    (ok,moved)=>{if(!moved){const x=(e.clientX-box.left)/box.width*W-L,r=x>=0&&x<n&&piecesOf(rowList(seqNow(),V.i,t),n).find(r=>x>=r.at&&x<r.at+r.bars);pickRow(t,add);barRange=r?[r.at,r.at+r.bars]:null;barSel=r?r.at:null;apSeek(V.b.start+x*N)}draw()})}}}
function pickRow(t,add){barSel=null;barDot=null;if(t==null)barRows=[];else if(!add)barRows=[t];else barRows=barRows.includes(t)?barRows.filter(x=>x!==t):[...barRows,t]}
// on the arrangement itself: a part's fades and crossfades, with a dot in each of its top corners. At a crossfade they're its two ends
function stripFades(i,on){const q=seqNow(),n=blockBars(i),box=$("div",{class:"afades",id:"afades"+i}),pc=x=>100*Math.max(0,Math.min(1,x/n))+"%";if(!n)return box;
 const F=fadesOf(q,i,null),L=joinAt(q,i,null),R=joinAt(q,i+1,null),xl=L.b+L.a,xr=R.b+R.a,curve='<path d="M0 3Q70 10 100 97M0 97Q30 10 100 3"/>';
 const part=(side,w,e,z)=>{if(!w)return;const x=$("div",{class:"barfade"+(e.cut?" cut":""),style:side+":0;width:"+pc(w)});if(!e.cut)x.innerHTML='<svg viewBox="'+(side==="left"?100*e.b/z:0)+" 0 "+100*w/z+' 100" preserveAspectRatio="none" aria-hidden="true">'+curve+"</svg>";box.append(x)};
 part("left",L.a,L,xl);part("right",R.b,R,xr);
 if(F.in&&!xl)box.append($("div",{class:"barramp in",style:"left:0;width:"+pc(F.in)}));if(F.out&&!xr)box.append($("div",{class:"barramp out",style:"right:0;width:"+pc(F.out)}));
 if(on)for(const d of [{k:0,side:xl?"a":"",x:xl?L.a:F.in,len:xl||F.in},{k:n,side:xr?"b":"",x:n-(xr?R.b:F.out),len:xr||F.out}]){const label=d.side?"Crossfade with "+bn(q[d.k?i+1:i-1]):d.k?"Fade out":"Fade in",next=d.k?i<q.length-1:i>0;
  box.append($("i",{class:"bardot"+(d.len?" on":""),id:"adot"+i+(d.k?"r":"l"),tabindex:"0",role:"slider",style:`left:clamp(4px,${pc(d.x)},calc(100% - 4px))`,"aria-label":label+", "+bn(q[i]),"aria-valuemin":"0","aria-valuemax":String(n),"aria-valuenow":String(round3(d.len)),"aria-valuetext":d.len?lenText(d.len):"None",
   title:label+(d.len?": "+lenText(d.len):"")+"\nDrag it"+(next&&!d.side?", or over the edge to crossfade":"")+" · double-click to remove it",...stripDot(i,n,d)}))}
 return box}
// drag one of those dots: every selected part follows, when this is one of them
function stripDot(i,n,d){const N=S.numerator||4,parts=bsel.has(i)?selList():[i],id="adot"+i+(d.k?"r":"l"),far=x=>x==null?0:blockBars(x),room=roomFor(curArr().sequence,i,null),lo=d.k?n-room.out:d.side||!i?0:-far(i-1),hi=!d.k?room.in:!d.side&&i<curArr().sequence.length-1?n+far(i+1):n;
 const to=(x,free)=>Math.max(lo,Math.min(hi,free?round3(x):Math.round(x*N)/N)),put=(q,x)=>{for(const j of parts){const m=blockBars(j),e=joinAt(q,d.k?j+1:j,null),s=e.b||e.a?d.k?"b":"a":"";dotPut(q,j,null,d.k?m:0,s,d.k?Math.max(s?0:-Infinity,m+x-n):Math.min(x,s?m:Infinity))}};
 const clear=()=>barsEdit(q=>{for(const j of parts)dotLenPut(q,j,null,d.k?blockBars(j):0,0)});
 return {onmousedown:e=>{e.preventDefault();e.stopPropagation()},onclick:e=>e.stopPropagation(),
  onpointerdown:e=>{if(e.button)return;if(tapTwice(id)){e.preventDefault();e.stopPropagation();barFoc=id;clear();return}barFoc=id;const block=e.currentTarget.closest(".ablock");let x=d.x;const hint=$("div",{class:"rzhint",style:"display:none"});document.body.append(hint);
   barDrag(e,block,n,(m,v)=>{x=to(d.x+m,v.metaKey||v.altKey);barTrial=JSON.parse(JSON.stringify(curArr().sequence));put(barTrial,x);const {v:len,e:c}=dotLen(barTrial,i,null,d.k);
     hint.textContent=!len?"No fade":(c.b||c.a?c.cut?"Cut moved ":"Crossfade ":d.k?"Fade out ":"Fade in ")+lenText(len);hint.style.cssText="left:"+(v.clientX+12)+"px;top:"+(v.clientY+12)+"px";
     barTrial.forEach((_,j)=>{const y=document.getElementById("afades"+j);if(y)y.replaceWith(stripFades(j,true))});barTrial=null},
    ok=>{hint.remove();if(ok&&x!==d.x)barsEdit(q=>put(q,x));else draw()})},
  onkeydown:e=>{if(e.metaKey||e.ctrlKey)return;const del=e.key==="Delete"||e.key==="Backspace";if(!del&&(e.altKey||e.key!=="ArrowLeft"&&e.key!=="ArrowRight"))return;e.preventDefault();e.stopPropagation();
   barFoc=id;if(del)clear();else{const x=to(d.x+(e.key==="ArrowLeft"?-1:1)/N);if(x===d.x)return;barsEdit(q=>put(q,x))}}}}
// the page is drawn again after a change: what had the focus gets it back, so the keys go on working there
function barFocus(){const f=barFoc&&document.activeElement===document.body&&document.getElementById(barFoc);if(f)f.focus({preventScroll:true})}
function barPaint(){const b=document.getElementById("barplay");if(b){const t=ap&&apUntil!=null?"■":"▶";if(b.textContent!==t)b.textContent=t}
 document.querySelectorAll(".barph").forEach(p=>{const x=(apTime()-p.dataset.from)/p.dataset.room;p.style.display=x>=0&&x<1&&(ap||apTime()>0)?"":"none";p.style.left=100*x+"%"})}
function barPlay(V){if(ap&&apUntil!=null){apStop();return}if(ap)apStop();apP=V.b.start;apUntil=V.b.end;apPlay()}
// the song's sections to choose from, each with its color, and the bar it's at where others have its name
const pickSecs=()=>S.sections.filter(s=>s.name&&!/count/i.test(s.name)&&s.bars>0),secSw=x=>$("i",{class:"barsw",style:"background:"+secColor(x)});
const secBar=s=>pickSecs().filter(y=>y.name===s.name).length>1?$("small",{text:" bar "+s.bar}):null;
// the buttons, at the top: they work on the rows, the bars and the fade that are picked, and stay where they are whatever that is
function barTools(V){const {i,n,name}=V,q=curArr().sequence,rows=picked(),r=barSel==null?null:rows.map(t=>piecesOf(rowList(q,i,t),n).find(r=>r.at===barSel)).find(Boolean),all=!barRows.length,who=all?"all tracks":barRows.length>2?barRows.length+" tracks":barRows.join(" and ");
 const [a,b]=r?[r.at,r.at+r.bars]:barRange||[0,n],where=a===0&&b===n?"the whole section":barsText(a,b-a),btn=(text,title,on,f,lit)=>$("button",{class:"btn small"+(lit?" on":""),...(lit!=null?{"aria-pressed":lit?"true":"false"}:{}),...(on?{}:{disabled:""}),title,onclick:f},text);
 const secs=pickSecs(),lent=rows.some(t=>piecesOf(rowList(q,i,t),n).some(w=>w.at<b&&w.at+w.bars>a)),runs=f=>barsEdit(q=>editRuns(q,i,rows,r,f)),rep=r&&r.bars>r.one,m=r&&!r.off?secBars(secAt(r.audio)):0;
 const own=barRows.filter(t=>ownTracks(q[i]).includes(t)),d=barDot,got=d?dotLen(q,i,rows[0],d.k):{v:0,e:{}},cross=!!(got.e.b||got.e.a),edge=d&&(d.k===0||d.k===n),what=!d?"Fade":cross?"Crossfade":d.k===0?"Fade in":d.k===n?"Fade out":"Crossfade";
 // the section it plays, and all the others once it's opened. For the whole part it's as if one was dragged onto it
 const now=r?r.off?null:secAt(r.audio):secAt(V.own),whole=all&&!r&&!barRange,also=r||barRange?[]:swapRuns(i);
 const first=$("div",{class:"bartools"},$("span",{class:"barwhat",text:"Section audio"}),
  $("button",{class:"btn small barnow","aria-expanded":barPick?"true":"false",title:barPick?"Close the list":"Play another section here",onclick:()=>{barPick=!barPick;cueOpen=false;draw()}},now?secSw(now.name):null,now?now.name:"Silent",now?secBar(now):null,$("span",{class:"bararr",text:barPick?"▴":"▾"})),
  $("span",{class:"lbl",text:also.length?"and "+also.map(r=>secAt(r.audio).name+" on "+barsText(r.at,r.bars)).join(", "):whole?"":who[0].toUpperCase()+who.slice(1)+", "+where}));
 const list=!barPick?null:$("div",{class:"bartools barpicks"},...secs.map(s=>{const x=btn("",whole?"Play "+s.name+" here, as if you dragged it onto "+name:s.index===V.own?"Its own section again ("+who+", "+where+")":"Play "+s.name+" here ("+who+", "+where+")",true,()=>{barPick=false;
   if(whole){if(s.index===V.own&&!also.length)draw();else dropOnto(i,{add:s.name,pal:s});return}
   const z=takeBars(s,a,b,n,rows,i);barRange=z;barSel=z[0];barDot=null;draw()},now===s);x.append(secSw(s.name),s.name,secBar(s)||"");return x}));
 const second=$("div",{class:"bartools"},
  $("span",{class:"seg barslip",title:"Which bars of that section it plays"},btn("◀","A bar earlier in its section",!!m&&r.from>0,()=>runs(x=>runMoved(x,"from",-1,n,m))),$("span",{text:m?barsText(r.from,r.one).replace("bar","Bar"):"Bars"}),btn("▶","A bar later in its section",!!m&&r.from+r.one<m,()=>runs(x=>runMoved(x,"from",1,n,m)))),
  btn("Repeat to fill","Repeat these bars to the end of "+name,!!m&&(rep||r.at+r.one<n),()=>runs(x=>({...x,bars:rep?x.one:n-x.at})),!!rep),
  btn("Silence",all?"Pick one or more tracks first":"Silence "+who+" in "+where,!all,()=>{barSel=a;barRange=[a,b];barDot=null;barsEdit(q=>{for(const t of barRows)rowPut(q,i,t,withRun(rowList(q,i,t),null,{at:a,bars:b-a,one:b-a,audio:V.own,from:a,off:true}))})}),
  btn("Put back","Play its own audio again in "+where,lent,()=>barsPutBack(V)),
  own.length?btn("Undo track changes",own.join(", ")+": play like all the tracks again, without "+(own.length>1?"their":"its")+" own bars and fades",true,()=>{barSel=null;barDot=null;barsEdit(q=>{const o=asObj(q[i]);o.swap=swapsAll(o).filter(w=>!own.includes(w.track));o.fades={...(o.fades||{})};own.forEach(t=>delete o.fades[t]);q[i]=tidyBlock(o)})}):null,
  $("span",{class:"barsep"}),
  $("label",{class:"lbl barlenf",title:d?"How long it is. Type a length, or drag its dot":"Click a dot on a row to set its length here"},$("span",{class:"barfname",text:what}),$("input",{class:"txt barlen",id:"barlen",type:"number",min:"0",step:barUnit==="beats"?"1":"0.5",placeholder:"0",value:got.v?String(Math.round(got.v/unitBars()*100)/100):"",...(d?{}:{disabled:""}),
   onchange:e=>{const v=parseFloat(e.target.value),x=v>0?round3(v*unitBars()):0;barsEdit(q=>{for(const t of rows)if(edge||dotsOf(q,i,t).some(y=>y.k===d.k))dotLenPut(q,i,t,d.k,x)})}})),
  $("span",{class:"seg",role:"group","aria-label":"Lengths in"},...UNITS.map(([u,l])=>$("button",{class:barUnit===u?"on":"","aria-pressed":barUnit===u?"true":"false",title:"Show and type lengths in "+l.toLowerCase(),onclick:()=>{barUnit=u;try{localStorage.setItem("bw.lenunit",u)}catch(e){}draw()}},l))),
  all&&edge&&cross?btn("Move the cut","Cut there instead of crossfading",true,()=>barsEdit(q=>joinPut(q,d.k?i+1:i,null,got.e.b,got.e.a&&!got.e.b?got.e.a:0,!got.e.cut)),!!got.e.cut):null);
 return [first,list,second]}
// the picked bars (the picked piece, or the whole part) play their own audio again, in the picked rows
function barsPutBack(V){const q=curArr().sequence,r=barSel==null?null:picked().map(t=>piecesOf(rowList(q,V.i,t),V.n).find(r=>r.at===barSel)).find(Boolean),[a,b]=r?[r.at,r.at+r.bars]:barRange||[0,V.n],rows=picked();barSel=null;barsEdit(q=>{for(const t of rows)rowPut(q,V.i,t,swapsWithout(rowList(q,V.i,t),a,b))})}
// the panel under the arrangement: the picked part, or what several have in common
function barsPanel(l,V){if(!l.length)return $("div",{class:"arrtools arrhint"},$("span",{class:"lbl",text:"Select a section above to change its name, lyrics, Guide cue, audio or tracks."}));
 if(!V)return $("div",{class:"barbox"},partHead(l,null));
 const {i,n,name,L,W}=V,N=S.numerator||4,stems=barStems(),changed=ownTracks(curArr().sequence[i]).filter(t=>stems.some(s=>s.name===t));
 const row=(label,x)=>$("div",{class:"barrow"},label,$("div",{class:"barcol"},x));
 const fold=stems.length?$("button",{class:"btn small barfold","aria-expanded":barOpen?"true":"false",title:(barOpen?"Fold the tracks away":"Change one or several of them on their own")+(changed.length?"\nChanged on their own: "+changed.join(", "):""),onclick:()=>{barOpen=!barOpen;try{localStorage.setItem("bw.trackrows",barOpen?"1":"0")}catch(e){}draw()}},barOpen?"Show only section track":"Show all "+stems.length+(stems.length===1?" track >":" tracks >"),changed.length?$("small",{text:" • "+changed.length+" changed"}):null):null;
 const box=$("div",{class:"barbox"},partHead(l,V),
  ...barTools(V),
  row($("div",{class:"barlabel"}),$("div",{class:"barruler",style:"padding-left:"+100*L/W+"%"},...Array.from({length:n},(_,k)=>$("span",{style:"width:"+100/(W-L)+"%",text:String(k+1),title:"Click to play from here",onclick:e=>{const r=e.currentTarget.getBoundingClientRect();apSeek(V.b.start+(k+Math.max(0,Math.min(1,(e.clientX-r.left)/r.width)))*N)}})))));
 const counts=countLane(V);if(counts)box.append(row($("div",{class:"barlabel lbl",text:"Count in"}),counts));
 for(const t of [null,...(barOpen?stems.map(s=>s.name):[])]){const on=picked().includes(t);
  box.append(row($("button",{class:"barlabel"+(on?" cur":"")+(t!=null&&changed.includes(t)?" own":""),"aria-pressed":on?"true":"false",title:t==null?"Change all the tracks together":"Change "+t+" alone. ⌘-click or ⇧-click to pick several"+(changed.includes(t)?"\nIt’s changed on its own here":""),
   onclick:e=>{if(e.shiftKey&&t!=null&&barRows.length){const z=stems.map(s=>s.name),x=z.indexOf(barRows[0]),y=z.indexOf(t);barRows=[barRows[0],...z.slice(Math.min(x,y),Math.max(x,y)+1).filter(k=>k!==barRows[0])]}else{const d=barDot,g=barRange,s=barSel;pickRow(t,e.metaKey||e.ctrlKey);if(e.metaKey||e.ctrlKey){barDot=d;barRange=g;barSel=s}else barRange=g}draw()}},t==null?"All tracks":t),partLane(V,t)))}
 if(fold)box.querySelector(".bartools").append(fold);      // above the waveforms, so it's there without scrolling past them
 box.append($("div",{class:"lbl barhint",text:"Click to move the playhead. Drag across bars to pick them, then choose their section audio. Drag the dots to fade, or over an edge to crossfade."+(barOpen?" ⌘-click track names to change several at once.":"")}));
 box.addEventListener("focusin",e=>{barFoc=e.target.id||""});
 box.addEventListener("keydown",e=>{if(/^(INPUT|SELECT)$/.test(e.target.tagName)||e.metaKey||e.ctrlKey)return;
  if(e.key==="Delete"||e.key==="Backspace"){e.preventDefault();e.stopPropagation();const d=barDot;if(d&&/dot/.test(e.target.id)){barDot=null;barFoc=laneId(picked()[0]);barsEdit(q=>{for(const t of picked())if(d.k===0||d.k===n||dotsOf(q,i,t).some(y=>y.k===d.k))dotLenPut(q,i,t,d.k,0)})}else if(barSel!=null||barRange){barFoc=laneId(picked()[0]);barsPutBack(V)}}
  else if(e.key==="Escape"&&(barRange||barSel!=null||barDot||barRows.length)){e.stopPropagation();barRange=null;barSel=null;barDot=null;barRows=[];draw()}});
 queueMicrotask(barPaint);
 return box}
