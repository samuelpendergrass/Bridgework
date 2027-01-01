// ---- Arrangements: some bars of a part play other bars of the song ----
// Kept on the block as swap: [{at, bars, audio, from, vocals}], all counted from 0: `bars` bars from the block's bar `at` play the
// song section `audio` from its bar `from`. The vocal tracks are off there unless `vocals` is true (arrange.item_swaps says the same).
let barPick=null, barPal=null;      // the bars picked: {i: the part, or pal: a section not in the arrangement, a, b: first and last bar}
const secAt=x=>S.sections.find(s=>s.index===x);
const barsText=(a,n)=>n===1?"bar "+(a+1):"bars "+(a+1)+"–"+(a+n);
const blockBars=i=>{const b=arrBody()[i];return b?Math.max(1,Math.round((b.end-b.start)/(S.numerator||4))):0};
const swapsOf=x=>(typeof x==="object"&&x.swap||[]).filter(w=>secAt(w.audio));
// take bars a to b (b not included) out of what a block borrows
function swapsWithout(list,a,b){const out=[];for(const w of list){const e=w.at+w.bars;if(w.at<a)out.push({...w,bars:Math.min(e,a)-w.at});
  if(e>b){const by=Math.max(0,b-w.at);out.push({...w,at:w.at+by,bars:w.bars-by,from:w.from+by})}}return out}
function swapsSet(i,list){const a=curArr(),o=asObj(a.sequence[i]);o.swap=list.sort((x,y)=>x.at-y.at);a.sequence[i]=tidyBlock(o)}
// the borrowed bars a block shows, the same ones over and over as one: {at, bars, audio, from, one: how many before they repeat}
function swapRuns(i){const n=blockBars(i),out=[];for(const w0 of swapsOf(curArr().sequence[i])){if(w0.at>=n)continue;const w={...w0,bars:Math.min(w0.bars,n-w0.at)},l=out[out.length-1];
  if(l&&l.at+l.bars===w.at&&l.audio===w.audio&&!!l.vocals===!!w.vocals&&l.bars%l.one===0&&l.from===w.from&&w.bars<=l.one)l.bars+=w.bars;
  else if(l&&l.at+l.bars===w.at&&l.audio===w.audio&&!!l.vocals===!!w.vocals&&l.bars===l.one&&l.from+l.bars===w.from){l.bars+=w.bars;l.one=l.bars}
  else out.push({...w,one:w.bars})}return out}
// what each picked bar really plays, as stretches of the song: a part may itself have borrowed bars
function pickedFrom(p){const out=[];for(let k=p.a;k<=p.b;k++){let audio,from;
  if(p.pal!=null){audio=p.pal;from=k}else{const w=swapsOf(curArr().sequence[p.i]).find(w=>k>=w.at&&k<w.at+w.bars);audio=w?w.audio:srcOf(p.i);from=w?w.from+k-w.at:k}
  const l=out[out.length-1];if(l&&l.audio===audio&&l.from+l.bars===from)l.bars++;else out.push({audio,from,bars:1,at:k-p.a})}return out}
function barsInto(t,at,p){const a=curArr();if(isRO(a)||srcOf(t)==null)return;const n=Math.min(p.b-p.a+1,blockBars(t)-at);if(n<1)return;
 const from=pickedFrom(p);if(from.some(w=>w.audio==null))return;
 const put=from.filter(w=>w.at<n).map(w=>({at:at+w.at,bars:Math.min(w.bars,n-w.at),audio:w.audio,from:w.from}));
 // bars that are the part's own there already are just its own again
 swapsSet(t,[...swapsWithout(swapsOf(a.sequence[t]),at,at+n),...put.filter(w=>!(w.audio===srcOf(t)&&w.from===w.at))]);
 barPick=null;barPal=null;setSel([t]);markArr()}
const swapEdit=(i,r,f)=>{const all=swapsOf(curArr().sequence[i]),rest=swapsWithout(all,r.at,r.at+r.bars);swapsSet(i,[...rest,...f(all.filter(w=>w.at>=r.at&&w.at<r.at+r.bars))]);markArr()};
function swapFill(i,r,on){const n=blockBars(i),mine={at:r.at,bars:r.one,audio:r.audio,from:r.from,...(r.vocals?{vocals:true}:{})};
 if(!on)return swapEdit(i,r,()=>[mine]);
 const list=swapsWithout(swapsOf(curArr().sequence[i]),r.at,n);for(let k=r.at;k<n;k+=r.one)list.push({...mine,at:k,bars:Math.min(r.one,n-k)});swapsSet(i,list);markArr()}
// dragging the picked bars over the strip: the part under the pointer and the bar of it they'd start on
function barsOn(e){const d=dragData&&dragData.bars,el=d&&e.target.closest&&e.target.closest(".ablock[data-i]");if(!el)return null;
 const i=+el.dataset.i,n=blockBars(i),r=el.getBoundingClientRect();if(!n||srcOf(i)==null)return null;
 const len=Math.min(n,d.b-d.a+1),at=Math.max(0,Math.min(n-len,Math.floor((e.clientX-r.left)/r.width*n)-Math.min(d.grab||0,len-1)));
 return d.i===i&&at===d.a?null:{i,at,len,n,el}}
function showBars(t,e){clearDrop();let g=document.querySelector(".swapghost");if(g)g.remove();let h=document.querySelector(".rzhint.bars");if(!t){if(h)h.remove();return}
 t.el.append($("div",{class:"swapghost",style:`left:${100*t.at/t.n}%;width:${100*t.len/t.n}%`}));
 if(!h){h=$("div",{class:"rzhint bars"});document.body.append(h)}
 h.textContent="onto "+barsText(t.at,t.len)+" of "+bn(curArr().sequence[t.i]);h.style.left=e.clientX+14+"px";h.style.top=e.clientY+14+"px"}
// on the part itself: the stretch that's borrowed, in the other section's color
function swapMarks(i){const n=blockBars(i);return !n?[]:swapRuns(i).map(r=>$("div",{class:"aswap",style:`left:${100*r.at/n}%;width:${100*r.bars/n}%;--c:${secColor(secAt(r.audio).name)}`}))}
const runText=r=>barsText(r.at,r.bars).replace("bar","Bar")+(r.bars===1?" plays ":" play ")+secAt(r.audio).name+", "+barsText(r.from,r.one)+(r.bars>r.one?", repeated":"");
// under the arrangement: the bars of the part that's selected, to pick some and give them to another part
function barsPanel(a){const l=selList(),i=l.length===1?l[0]:null,pal=i==null&&barPal!=null?secAt(barPal):null;
 if(i==null&&!pal||i!=null&&(!blockBars(i)||srcOf(i)==null))return null;
 const n=pal?Math.max(1,Math.round(pal.bars)):blockBars(i),name=pal?pal.name:bn(a.sequence[i]),runs=pal?[]:swapRuns(i);
 if(barPick&&(pal?barPick.pal!==barPal:barPick.i!==i)||barPick&&barPick.b>=n)barPick=null;
 const p=barPick,own=pal?pal.name:(secAt(srcOf(i))||{}).name||name,row=$("div",{class:"barcells",role:"group","aria-label":"Bars of "+name});
 const set=(x,y)=>{barPick={...(pal?{pal:barPal}:{i}),a:Math.min(x,y),b:Math.max(x,y)}};
 const paint=()=>row.querySelectorAll(".barcell").forEach((c,k)=>{const on=!!barPick&&k>=barPick.a&&k<=barPick.b;c.classList.toggle("on",on);c.setAttribute("aria-pressed",on?"true":"false")});
 for(let k=0;k<n;k++){const r=runs.find(r=>k>=r.at&&k<r.at+r.bars),on=!!p&&k>=p.a&&k<=p.b;
  const c=$("button",{class:"barcell"+(on?" on":"")+(r?" lent":""),"aria-pressed":on?"true":"false",...(on?{draggable:"true"}:{}),style:"--c:"+secColor(r?secAt(r.audio).name:own),
   title:(r?"Bar "+(k+1)+" plays "+secAt(r.audio).name+", bar "+(r.from+(k-r.at)%r.one+1):"Bar "+(k+1))+(on?"\nDrag onto a part above":"\nDrag across bars to pick them"),
   onpointerdown:e=>{if(e.button||on||e.shiftKey)return;e.preventDefault();c.focus({preventScroll:true});set(k,k);paint();
    const mv=ev=>{const cs=[...row.querySelectorAll(".barcell")];let z=cs.findIndex(x=>ev.clientX<x.getBoundingClientRect().right);if(z<0)z=n-1;set(k,z);paint()};
    const up=()=>{window.removeEventListener("pointermove",mv);window.removeEventListener("pointerup",up);window.removeEventListener("pointercancel",up);draw()};
    window.addEventListener("pointermove",mv);window.addEventListener("pointerup",up);window.addEventListener("pointercancel",up)},
   onclick:e=>{if(e.shiftKey&&barPick)set(k<barPick.a?barPick.b:barPick.a,k);else if(on||!e.detail)set(k,k);else return;draw()},
   ondragstart:e=>{dragData={bars:{...barPick,grab:k-barPick.a}};e.dataTransfer.effectAllowed="copy";e.dataTransfer.setData("text/plain",name)},
   ondragend:()=>{dragData=null;showBars(null)}},$("span",{text:String(k+1)}),r?$("small",{text:"♪"}):null);row.append(c)}
 const box=$("div",{class:"barbox"},$("div",{class:"lbl"},$("b",{text:"Bars of "+name}),p?"":" · drag across some to use them in another part"),row);
 if(p){const from=pickedFrom(p),one=from.length===1?secAt(from[0].audio):null,len=p.b-p.a+1,body=arrBody(),names=a.sequence.map(bn);
  box.append($("div",{class:"bargo"},one?$("button",{class:"play","data-pv":-1,title:"Hear these bars",onclick:()=>pvPlay({bar:one.bar+from[0].from,bars:len},-1)},"▶"):null,
   $("span",{class:"lbl",text:barsText(p.a,len).replace("bar","Bar")+": drag onto a part above, or use in"}),
   ...names.map((m,k)=>k===i||!body[k]||body[k].index==null?null:$("button",{class:"btn small",title:"Their audio plays on "+barsText(Math.max(0,Math.min(p.a,blockBars(k)-len)),Math.min(len,blockBars(k)))+" of "+m+". The rest of it, and its lyrics, stay.",
    onclick:()=>barsInto(k,Math.max(0,Math.min(p.a,blockBars(k)-len)),p)},m,names.filter(x=>x===m).length>1?$("small",{text:" "+(names.slice(0,k).filter(x=>x===m).length+1)}):null)),
   $("button",{class:"btn small",title:"Pick no bars",onclick:()=>{barPick=null;barPal=null;draw()}},"Cancel")))}
 for(const r of runs){const room=r.at+r.one<blockBars(i),rep=r.bars>r.one;
  box.append($("div",{class:"barrun",style:"--c:"+secColor(secAt(r.audio).name)},$("span",{class:"runname",text:"♪ "+runText(r)}),
   singers()&&!lyricsOff()?$("button",{class:"btn small"+(r.vocals?" on":""),"aria-pressed":r.vocals?"true":"false",title:r.vocals?"The vocal tracks play on these bars, with "+secAt(r.audio).name+"’s words. Click to turn them off.":"The vocal tracks are off on these bars, as they'd sing "+secAt(r.audio).name+"’s words. Click to turn them on.",
    onclick:()=>swapEdit(i,r,ws=>ws.map(({vocals,...w})=>r.vocals?w:{...w,vocals:true}))},r.vocals?"Vocals on":"Vocals off"):null,
   room||rep?$("button",{class:"btn small"+(rep?" on":""),"aria-pressed":rep?"true":"false",title:rep?"Play them once. The rest of "+name+" plays its own audio again.":"Repeat these bars to the end of "+name,onclick:()=>swapFill(i,r,!rep)},"Repeat to fill"):null,
   $("button",{class:"btn small",title:name+" plays its own audio here again",onclick:()=>swapEdit(i,r,()=>[])},"Put back")))}
 return box}
