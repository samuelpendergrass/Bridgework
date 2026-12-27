// ---- alternate lyrics: other slides for a section, for a time through that sings it differently ----
// Each alternate's slides point at the original chunk they come from, so they keep its timing.
let altTab={};                               // lyric section -> the alternate open on its card (absent: Original)
const alts=b=>((S.text.alternates=S.text.alternates||{})[b.name]=S.text.alternates[b.name]||[]);
const altAt=()=>((S.text.timing=S.text.timing||{}).alt_at=S.text.timing.alt_at||{});
function altOne(b){return (b.slides[DEF]||[])}
const altName=(b,start,title)=>named(title,start,{max:40,yes:start?"Rename":"Add",go:n=>{if(n.includes("·"))throw new Error("Leave out the “·” in the name.");
 if(alts(b).some(a=>a.name.toLowerCase()===n.toLowerCase()&&a.name!==start))throw new Error("“"+b.name+"” already has an alternate called “"+n+"”.")}});
function altAdd(b,chip){const L=alts(b),cur=altTab[b.name]||null;
 return $("button",{class:chip?"mixchip newmix":"sbtn",title:"Other slides for this section, for a time through that sings it differently. It starts as a copy of "+(cur?"“"+cur+"”":"the original")+".",onclick:async()=>{
   const n=await altName(b,"",cur?"Name the new alternate (copied from “"+cur+"”)":"Name the alternate, like Last time");if(!n)return;histPush();
   const from=cur&&L.find(a=>a.name===cur);
   L.push({name:n,slides:from?JSON.parse(JSON.stringify(from.slides)):altOne(b).map((t,i)=>({src:i,text:t})).filter(x=>x.text.trim())});
   altTab[b.name]=n;mark();keepSection(b.name,draw)}},"+ Alternate")}
// version colours: the Original grey, each alternate its own (chips and the where-it-plays track match)
// (alternates skip colours too close to the section's own, so they never look like the Original)
const ALTC=["#b9771f","#23806f","#a83f6c","#3d6fb0","#6d3fc4","#7a8a2a"];
const rgbOf=h=>{const m=/^#?([0-9a-f]{6})$/i.exec(String(h||"").trim());if(!m)return null;const n=parseInt(m[1],16);return[n>>16,(n>>8)&255,n&255]};
function altColor(b,v){const own=secColor(b.name);if(!v)return own;const o=rgbOf(own);
 const pal=ALTC.filter(c=>{const q=rgbOf(c);return !o||Math.hypot(q[0]-o[0],q[1]-o[1],q[2]-o[2])>110});
 const i=alts(b).findIndex(a=>a.name===v);return (pal.length?pal:ALTC)[Math.max(0,i)%(pal.length||ALTC.length)]}
// the versions as chips (like Stem Mix's mixes), then the song with each time through these lyrics play
function altStrip(b){const L=alts(b),cur=altTab[b.name]||null;if(!L.length)return null;
 const o=occurrences(b),uses=v=>o.filter(s=>versionAt(b,s)===v).length;
 const chip=(v,label)=>{const on=(cur||"")===v,n=uses(v),c=altColor(b,v);
  return $("button",{class:"mixchip altchip"+(on?" cur":""),"aria-pressed":on?"true":"false",style:`background:${c};border-color:${c}`,
   title:(v?"Open “"+v+"”":"Open the original slides")+(n?" · plays "+n+"×":" · not played anywhere yet"),
   onclick:()=>{if(!on)keepSection(b.name,()=>{altTab[b.name]=v||null;draw()})}},label+(n?" · "+n+"×":""))};
 return $("div",{class:"altstrip"},
  $("div",{class:"mixchips"},$("span",{class:"lbl",text:"Lyrics"}),chip("","Original"),...L.map(a=>chip(a.name,a.name)),altAdd(b,true),
   cur?$("span",{class:"mixsep"}):"",cur?altButtons(b):"",
   $("span",{class:"lbl althint",title:"An arrangement can still pick another version for a part.",text:"Click a time through in the song strip below to give it "+(cur?"“"+cur+"”":"the Original")+"."})))}
const curAlt=b=>{const a=alts(b).find(x=>x.name===altTab[b.name]);if(!a)altTab[b.name]=null;return a||null};
// the alternate's slides as they'll show (its own chunks). On Default each tile
// lights up with the original slide it takes its timing from.
function altTiles(b){const a=curAlt(b),box=$("div",{class:"tiles alttiles","data-tb":b.name,"data-v":a.name});box.append(...altTileEls(b,a));return box}
// an alternate's slides as tiles (data-ai: its own slide number)
function altTileEls(b,a){const kept=a.slides.filter(x=>(x.text||"").trim()),out=[];
 const tl=(i,txt)=>$("div",{class:"tile alt","data-b":b.name,"data-ai":i,title:"“"+a.name+"”"},$("span",{class:"n",text:i+1}),$("div",{class:"txt",style:"white-space:pre-line",text:ruleText(txt)}));
 kept.forEach((x,i)=>out.push(tl(i,x.text)));
 if(!kept.length)out.push($("div",{class:"none",text:"No slides"}));return out}
// which version a time through plays in the editor: the default set under Plays at ("" = the original)
function versionAt(b,s){const v=((S.text.timing||{}).alt_at||{})[s.index]||"";return v&&alts(b).some(a=>a.name===v)?v:""}
// the alternate's slide showing when the original's slide i is up: the last one it keeps at or before i
// (a slide it leaves out holds the one before it, as the export does)
function altIndex(b,v,i){const a=alts(b).find(x=>x.name===v);if(!a||i<0)return -1;let j=-1;
 a.slides.filter(x=>(x.text||"").trim()).forEach((x,k)=>{if(x.src<=i)j=k});return j<0?-1:j}
// show version v's slides in a card's tile viewer (playback switches it to the version playing)
function showTiles(b,v){document.querySelectorAll(".tiles[data-tb]").forEach(box=>{if(box.dataset.tb!==b.name||box.dataset.v===v)return;
 const a=v&&alts(b).find(x=>x.name===v);box.innerHTML="";box.dataset.v=v;
 if(a)box.append(...altTileEls(b,a));else{(b.slides[ver]||[]).forEach((_,i)=>box.append(tile(b,i)));refreshTaps()}})}
// Rename / Delete for the open alternate, at the right end of the song strip's row
function altButtons(b){const a=curAlt(b);if(!a)return null;const AT=altAt(),L=alts(b);
 return $("span",{class:"altbtns"},
  $("button",{class:"sbtn",onclick:async()=>{const nn=await altName(b,a.name,"Rename the alternate");if(!nn||nn===a.name)return;histPush();
    for(const k in AT)if(AT[k]===a.name&&S.text.mapping[k]===b.name)AT[k]=nn;a.name=nn;altTab[b.name]=nn;mark();keepSection(b.name,draw)}},"Rename"),
  $("button",{class:"sbtn del",onclick:async()=>{if(!(await sure("Delete the “"+a.name+"” alternate of "+b.name+"? Times through that use it go back to the original.","Delete",{danger:true})))return;histPush();
    S.text.alternates[b.name]=L.filter(z=>z!==a);for(const k in AT)if(AT[k]===a.name&&S.text.mapping[k]===b.name)delete AT[k];altTab[b.name]=null;mark();keepSection(b.name,draw)}},"Delete alternate"))}
// an alternate's slides where the reflow editor sits: edit the words, Leave out / Put back
function altRows(b){const a=curAlt(b),one=altOne(b),byi={};a.slides.forEach(x=>byi[x.src]=x);
 const toggle=i=>{histPush();if(byi[i])a.slides=a.slides.filter(x=>x.src!==i);else{a.slides.push({src:i,text:one[i]});a.slides.sort((p,q)=>p.src-q.src)}mark();keepSection(b.name,draw)};
 const kept=a.slides.map(x=>x.src),lastKept=kept.length?Math.max(...kept):-1;
 const tagOf=(i,x)=>!x?["left out","out"]:norm(x.text)!==norm(one[i])?["words changed","ch"]:i===lastKept&&lastKept<one.length-1?["held until the next section",""]:["",""];
 const box=$("div",{class:"rows altrows"});
 one.forEach((t,i)=>{if(!t.trim())return;const x=byi[i],[tg,tc]=tagOf(i,x);
  const tag=$("span",{class:"alttag "+tc,text:tg});
  const row=$("div",{class:"altrow"+(x?"":" out")+(tc==="ch"?" changed":"")},
   $("span",{class:"lbl mono",text:String(i+1)}),
   x?$("input",{class:"txt",value:x.text,"aria-label":"Slide "+(i+1)+" in "+a.name,onchange:e=>{x.text=e.target.value;mark();
     const [g,c]=tagOf(i,x);tag.textContent=g;tag.className="alttag "+c;row.classList.toggle("changed",c==="ch");
     const tb=document.querySelector(`.tiles[data-tb="${CSS.escape(b.name)}"]`);if(tb&&tb.dataset.v===a.name){tb.innerHTML="";tb.append(...altTileEls(b,a))}}}):$("s",{text:t}),
   tag,$("button",{class:"sbtn",onclick:()=>toggle(i)},x?"Leave out":"Put back"));
  box.append(row)});
 box.append($("div",{class:"lbl",text:"Every slide keeps the original's timing, so nothing needs tapping."}));
 return box}
