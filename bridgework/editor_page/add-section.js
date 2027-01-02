// ---- Arrangements: adding a section where it goes ----
// Pointing between two parts opens a gap there with a + in it; the one at the end always shows. It opens the chooser: the parts on either
// side of it at the top, copied as they are here, then the song's sections as they came. The two parts at the gap give way, and nothing else:
// it's for the eye only, so the playhead and the other parts stay where they are.
let addAt=null,            // where the chooser adds: before this part. null: it's closed
 addGap=null,addWait=0;    // the gap that's open: {at, put: [[part, side, width]]}
const ADD_ROOM=15;
// a part to add again: with its own changes, without what it shared with the parts next to it, or a slowdown into it (the song has slowed already)
function addCopy(x,n){const o=JSON.parse(JSON.stringify(asObj(x)));for(const k of ["cross","cut","bleed","hard","slow"])delete o[k];if(o.fadein==="pre")delete o.fadein;
 if(o.fades)for(const t of Object.keys(o.fades)){delete o.fades[t].cross;if(!Object.keys(o.fades[t]).length)delete o.fades[t]}
 if(o.swap)for(const w of o.swap){if(w.at===0)delete w.in;if(w.at+w.bars===n)delete w.out}
 return tidyBlock(o)}
// put x before part `at`. The parts that touched there don't any more, so a crossfade between them goes
function addPut(q,at,x){if(at>0&&at<q.length){joinPut(q,at,null,0,0);const o=asObj(q[at]);if(o.fades){for(const f of Object.values(o.fades))delete f.cross;q[at]=tidyFades(o)}}q.splice(at,0,x)}
function addPart(x){const at=addAt;addAt=null;pvStop();const q=JSON.parse(JSON.stringify(curArr().sequence));addPut(q,at,x);curArr().sequence=q;setSel([at]);markArr()}
// the parts before and after, once if they're the same
function addNear(q,at){const near=[];for(const [i,tag] of [[at-1,"before"],[at,"after"]])if(q[i]!=null){const x=addCopy(q[i],blockBars(i));if(!near.some(y=>JSON.stringify(y.x)===JSON.stringify(x)))near.push({x,tag})}return near}

// where the pointer is between parts: the edge of the part on the right, and a little of the one on the left, whose own edge is for dragging.
// Above it are the dots, and under it the waveforms, which play from where they're clicked
function addSpot(strip,x,y){for(const el of strip.querySelectorAll(".ablock[data-i]")){const r=el.getBoundingClientRect(),w=el.querySelector(".awave");if(y>r.top+14&&y<(w?w.getBoundingClientRect().top:r.bottom)&&x>r.left-7&&x<r.left+10)return +el.dataset.i}return null}
function addShut(now){clearTimeout(addWait);const g=addGap;addGap=null;if(!g)return;g.box.remove();
 for(const [el,side,flex] of g.put){const back=()=>{if(addGap&&addGap.put.some(p=>p[0]===el))return;el.classList.remove("agiving");el.style.margin="";el.style.flex=flex};
  if(now||!el.isConnected){back();continue}el.style[side]="0px";el.style.flexBasis=el._w+"px";setTimeout(back,150)}}
function addOpen(at,now){if(addGap&&addGap.at===at)return;addShut(true);const strip=document.querySelector(".astrip"),R=strip&&strip.querySelector('.ablock[data-i="'+at+'"]');if(!R)return;
 const L=R.previousElementSibling,put=[];      // none: it's the first in its row
 for(const [el,side] of [[L,"marginRight"],[R,"marginLeft"]])if(el){const w=el.getBoundingClientRect().width,give=Math.min(L?ADD_ROOM:2*ADD_ROOM,w*.6);el._w=w;put.push([el,side,el.style.flex,give]);}
 const r=R.getBoundingClientRect(),s=strip.getBoundingClientRect(),x=r.left-s.left-strip.clientLeft+strip.scrollLeft,a=L?put[0][3]+3:0,b=put[put.length-1][3];
 for(const [el,side,,give] of put){el.style.flex="0 0 "+el._w+"px";el.style[side]="0px";el.offsetWidth;el.classList.toggle("agiving",!now);el.style.flexBasis=el._w-give+"px";el.style[side]=give+"px"}
 // the gap took the place of the left part's edge: a drag from it still trims that part, and a click opens the chooser
 const box=$("div",{class:"agap"+(now?" now":""),onmousedown:e=>{if(at&&L&&addAt==null)rzStart(e,at-1,L)},style:`left:${x-a}px;width:${a+b}px;top:${r.top-s.top-strip.clientTop}px;height:${r.height}px`,onclick:e=>{e.stopPropagation();addChoose(at)}},
  $("button",{class:"aplus",title:"Add a section here","aria-label":"Add a section here"}));
 box._left=L;strip.append(box);addGap={at,put,box}}
function addHover(strip){
 // waits a moment, so passing across does nothing; and holds while the chooser is open
 const to=at=>{clearTimeout(addWait);addWait=setTimeout(()=>{if(addAt!=null||dragData)return;if(at==null)addShut();else addOpen(at)},at==null?140:90)};let want=null;
 strip.addEventListener("pointermove",e=>{if(e.pointerType==="touch"||addAt!=null)return;
  if(e.buttons){clearTimeout(addWait);want=null;return}      // dragging: nothing opens, and a part's edge stays where it was taken
  const edge=e.target.closest(".rz"),over=addGap&&(e.target.closest(".agap")||edge&&edge.parentElement===addGap.box._left),at=e.target.closest(".bardot")?null:over?addGap.at:addSpot(strip,e.clientX,e.clientY);if(at===want)return;want=at;to(at)});
 strip.addEventListener("pointerleave",()=>{want=null;if(addAt==null)to(null)});
 strip.addEventListener("pointerdown",e=>{clearTimeout(addWait);if(!e.target.closest(".agap,.rz")){want=null;if(addAt==null)addShut()}})}
// the + that's always there, after the last part
function addEnd(){return $("button",{class:"aplus end",title:"Add a section at the end","aria-label":"Add a section at the end",onclick:e=>{e.stopPropagation();addChoose(curArr().sequence.length)}})}
function addChoose(at){addAt=addAt===at?null:at;if(addAt==null)pvStop();addDraw()}
const addGlide=()=>matchMedia("(prefers-reduced-motion:reduce)").matches?"auto":"smooth";
// closed again: the page is shorter without the chooser, so it glides back instead of jumping
function addGone(old){const m=document.querySelector("main"),at=m.scrollTop;old.remove();const to=m.scrollTop;if(to>=at||addGlide()==="auto")return;
 const room=$("div",{style:"height:"+(at-to)+"px"});m.append(room);m.scrollTop=at;m.scrollTo({top:to,behavior:"smooth"});
 const done=()=>{m.removeEventListener("scrollend",done);clearTimeout(t);room.remove()},t=setTimeout(done,900);m.addEventListener("scrollend",done)}
function addDraw(){const old=document.querySelector(".achoose");if(old){if(addAt==null)addGone(old);else old.remove()}const a=curArr(),slot=document.querySelector(".arrslot");
 if(addAt!=null&&(!a||isRO(a)||addAt>a.sequence.length||!slot))addAt=null;if(addAt==null){addShut();return}
 if(addAt<a.sequence.length)addOpen(addAt,true);else addShut(true);
 const had=!!old,from=addGap?addGap.box:slot.querySelector(".aplus.end");if(!from){addAt=null;return}
 const q=a.sequence,near=addNear(q,addAt),sw=n=>$("i",{class:"barsw",style:"background:"+secColor(n)});
 const box=$("div",{class:"achoose",role:"dialog","aria-label":"Add a section",onclick:e=>e.stopPropagation()},
  ...(near.length?[$("p",{class:"lbl",text:near.length>1?"Repeat the one before or after, as it is here":"Repeat the one next to it, as it is here"}),
   $("div",{class:"agrid anear"},...near.map(({x,tag})=>$("button",{class:"btn",title:"Add "+bn(x)+" again, with the changes made to it here",onclick:()=>addPart(x)},sw(bn(x)),$("span",{text:bn(x)}),near.length>1?$("small",{text:tag}):null)))]:[]),
  $("p",{class:"lbl",text:"Song sections, as they came"}),
  $("div",{class:"agrid"},...arrPalette().map((p,pi)=>$("span",{class:"apick"},$("button",{class:"play","data-pv":pi,title:"Hear this section",onclick:()=>pvPlay(p,pi)},"▶"),
   $("button",{class:"btn",title:"Add "+p.name,onclick:()=>addPart(p.first?p.name:{name:p.name,audio:p.index})},sw(p.name),$("span",{text:p.name}),$("small",{text:p.bars+" bars"+(p.first?"":" · bar "+p.bar)}))))));
 slot.append(box);const f=from.getBoundingClientRect(),row=(from.closest(".arow")||from).getBoundingClientRect(),s=slot.getBoundingClientRect(),w=box.offsetWidth;
 box.style.left=Math.max(0,Math.min(s.width-w,f.left+f.width/2-s.left-w/2))+"px";box.style.top=row.bottom-s.top+8+"px";pvPaint();if(!had)box.scrollIntoView({block:"nearest",behavior:addGlide()})}
document.addEventListener("click",e=>{if(addAt!=null&&!e.target.closest(".achoose,.agap,.aplus")){addAt=null;pvStop();addDraw()}},true);
document.addEventListener("keydown",e=>{if(addAt!=null&&e.key==="Escape"){e.preventDefault();e.stopPropagation();addAt=null;pvStop();addDraw()}},true);
