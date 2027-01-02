// ---- a song without tracks: its tempo, key and sections; Bridgework writes its click and guide ----
const KEYS_ALL=["C","Db","D","Eb","E","F","F#","G","Ab","A","Bb","B","Cm","C#m","Dm","Ebm","Em","Fm","F#m","Gm","G#m","Am","Bbm","Bm"];
let madeMsg="",madeBusy=false,madeAdd=null;
// A song without tracks: its sections are edited on the first arrangement. Each change is saved
// and its Click and Guide made again straight away.
let madeTimer=null,madeSeq=0;
// The song's sections and timings as the page shows them, worked out from S.made (no wait for the server)
// a song without tracks' meter as written (6/8) and its sections' lengths in quarter notes (6/8: 3 a bar)
const madeQ=E=>4/(E.denominator||4),madeBar=E=>(E.numerator||4)*madeQ(E);
const madeSecLen=(E,x)=>((x.bars-1)*(E.numerator||4)+(x.beats||E.numerator||4))*madeQ(E);
function madeDerive(){const E=S.made;if(!E)return;const n=madeBar(E);let at=(E.count_in||0)*n;
 S.sections=E.sections.map((x,i)=>{const b=madeSecLen(E,x),s={index:i,name:x.name,bar:at/n+1,bars:b/n,start:at,end:at+b};at+=b;return s});
 S.length=Math.max(at,S.ref_end||0);S.bpm=E.bpm*madeQ(E);S.numerator=n;S.key=E.key;S.meter=(E.numerator||4)+"/"+(E.denominator||4)}
// what the click can count in a meter (units that divide its bar), as Bridgework makes it
const CLICK_UNITS=[["eighth",0.5,"1/8"],["quarter",1,"1/4"],["dotted",1.5,"Dotted 1/4"],["half",2,"1/2"]];
function clickUnits(E){const bar=madeBar(E);return CLICK_UNITS.filter(([u,q])=>Math.abs(bar/q-Math.round(bar/q))<1e-9&&bar/q>=1&&!((E.denominator||4)===4&&u==="dotted"))}
function madeApply(fn,sel){const E=JSON.parse(JSON.stringify(S.made));fn(E);
 if(JSON.stringify(E)===JSON.stringify(S.made))return Promise.resolve();
 apStop(true);if(soloPlay||soloLoad)heardOld=true;   // the song's own playback carries on: only space (or Stop) stops it
 S.made=E;madeDerive();madeSeq++;madeMsg="Saving…";arrLayoutKey="";arrLayout=null;if(sel)setSel(sel);refPush();draw();
 madeSaving=true;clearTimeout(madeTimer);return new Promise(res=>{madeTimer=setTimeout(()=>madeSave().then(res),450)})}
async function madeSave(){const seq=madeSeq;
 try{if(arrs&&arrDirty&&!(await saveArrs()))throw new Error("an arrangement needs another name first.");      // what isn't saved yet has to follow the sections too
  const r=await fetch("api/made",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({song:S.made})});
  const j=await r.json();if(!r.ok)throw new Error(j.error||("HTTP "+r.status));
  for(const k in soloBuf)if(/Click|Guide/i.test(k))delete soloBuf[k];for(const k in bufP)if(/Click|Guide/i.test(k))delete bufP[k];peaksCache={};
  if(seq!==madeSeq)return;                         // more edits came in: their save brings the song back
  const keep=S.made,mine=settingsDirty?{settings:S.settings,file_tracks:S.file_tracks}:null;
  if(mine)mine.settings.arrangements=j.song.settings.arrangements;      // (they follow the sections)
  S=j.song;if(mine)Object.assign(S,mine);if(JSON.stringify(S.made)!==JSON.stringify(keep))madeDerive();
  if(!refBusy&&refHist.length&&refPos>=0)refHist[refPos]=refSnapStr();      // the latest step is the song as saved, so undo goes back one real step
  arrLayoutKey="";arrLayout=null;madeMsg=j.notes&&j.notes.length?j.notes.join(" "):"Saved. Click and Guide made.";tellApp()}
 catch(e){madeMsg="Couldn't save: "+e.message}
 if(seq===madeSeq){madeSaving=false;draw()}}
// Linked sections: those with the same name change together (length, last bar, click; never a rename, which is
// how one becomes its own section, nor fades,
// which are an arrangement's: they belong to the one part they're set on),
// unless one is set to go on its own ("linked": false).
const secKey=x=>String((x&&x.name)||"").trim().toLowerCase();
function peersOf(E,i){const x=E.sections[i];if(!x||x.linked===false)return [i];
 return E.sections.map((_,j)=>j).filter(j=>j===i||(E.sections[j].linked!==false&&secKey(E.sections[j])===secKey(x)))}
function madeEdit(i,fn,sel){return madeApply(E=>{for(const j of peersOf(E,i))fn(E.sections[j],j)},sel)}
function sameName(E,i){return E.sections.filter((y,j)=>j!==i&&secKey(y)===secKey(E.sections[i])).length}
function unlinkSec(i){madeApply(E=>{E.sections[i].linked=false})}
function linkSec(i){madeApply(E=>{const x=E.sections[i];delete x.linked;
 const g=E.sections.find((y,j)=>j!==i&&y.linked!==false&&secKey(y)===secKey(x));
 if(g){x.bars=g.bars;for(const k of ["beats","click"]){if(k in g)x[k]=g[k];else delete x[k]}}})}
const clickDefault=name=>!/^\s*(ending|end|outro)\b/i.test(name||"");
const clickOn=x=>("click" in x)?!!x.click:clickDefault(x.name);
// drag a song's sections to reorder them (the selected ones, or the one being dragged)
function madeMoveSel(at){const l=selList();if(!l.length)return;const to=at-l.filter(i=>i<at).length;
 madeApply(E=>{const items=l.map(i=>E.sections[i]);for(let k=l.length-1;k>=0;k--)E.sections.splice(l[k],1);E.sections.splice(to,0,...items)},l.map((_,k)=>to+k))}
const secCopy=x=>{const c={...x};delete c.id;return c};      // a copy gets its own id (made.clean)
function madeDel(i){if(S.made.sections.length<2)return;setSel([]);madeApply(E=>{E.sections.splice(i,1)},[])}
// per-section fades of a song without tracks (they act on the reference and custom tracks, never the Click or Guide)
function madeFades(x,idx,dis){return [["Fade in","fadein",[[1,"1 bar"],[2,"2 bars"],["all","Whole"],["pre","Pre-fade","Start a bar early with what was recorded before this section, fading in, so it's full on the downbeat"]],
      "Fade the reference and custom tracks in at the start of this section (Click and Guide never fade). Click a lit choice again to remove it."],
     ["Fade out","fade",[[1,"1 bar"],[2,"2 bars"],["all","Whole"]],
      "Fade the reference and custom tracks out at the end of this section (Click and Guide never fade). A faded last section ends silent. Click a lit choice again to remove it."]]
     .map(([label,key,opts,tip])=>$("span",{class:"lbl fadeset",title:tip},label+" ",...opts.map(([v,t,tt])=>{const f=x[key]||null;
       return $("button",{class:f===v?"on":"","aria-pressed":f===v?"true":"false",title:tt||"",...dis,onclick:()=>madeApply(F=>{if(f===v)delete F.sections[idx][key];else F.sections[idx][key]=v},[idx])},t)})))}
function madeTools(l){const E=S.made,one=l.length===1?l[0]:null,x=one!=null?E.sections[one]:null,dis=madeBusy?{disabled:""}:{};
 const num=(lbl,v,min,max,f,w)=>$("label",{class:"lbl",style:"white-space:nowrap"},lbl+" ",$("input",{class:"txt mbars",style:"width:64px",type:"number",min:String(min),max:String(max),step:lbl==="BPM"?"0.5":"1",value:String(v),...dis,
  onchange:e=>{const n=+e.target.value;if(!(n>=min&&n<=max)){e.target.value=String(v);return}f(n)}}),w||"");
 const song=$("div",{class:"arrtools"},$("b",{text:"Bridgework song"}),
  $("span",{class:"lbl",text:"Its key, tempo, meter and count-in are on the Song tab."}),$("button",{onclick:()=>goTab("song")},"Song tab →"),
  $("span",{style:"flex:1"}),madeMsg?$("span",{class:"lbl",text:madeMsg}):null);
 let tools;
 if(madeAdd){const nm=$("input",{class:"txt",style:"width:130px",value:madeAdd.name,placeholder:"e.g. Chorus","aria-label":"New section name",oninput:e=>{madeAdd.name=e.target.value}});
  const bars=$("input",{class:"txt mbars",style:"width:64px",type:"number",min:"1",max:"128",value:String(madeAdd.bars),"aria-label":"Bars in the new section",oninput:e=>{madeAdd.bars=+e.target.value}});
  const go=()=>{const n=(madeAdd.name||"").trim(),b=Math.round(madeAdd.bars);if(!n){nm.focus();return}if(!(b>=1&&b<=128)){bars.focus();return}
   const at=one!=null?one+1:E.sections.length;madeAdd=null;madeApply(F=>{F.sections.splice(at,0,{name:n,bars:b})},[at])};
  [nm,bars].forEach(i=>i.onkeydown=e=>{if(e.key==="Enter"){e.preventDefault();go()}else if(e.key==="Escape"){madeAdd=null;draw()}});
  tools=$("div",{class:"arrtools"},$("b",{text:"New section"+(one!=null?" after "+x.name:"")}),$("label",{class:"lbl"},"Name ",nm),$("label",{class:"lbl"},"Bars ",bars),
   $("button",{class:"primary",...dis,onclick:go},"Add"),$("button",{onclick:()=>{madeAdd=null;draw()}},"Cancel"));
  setTimeout(()=>nm.focus(),0)}
 else{const add=$("button",{...dis,title:"Add a section"+(one!=null?" after the selected one":" at the end"),onclick:()=>{madeAdd={name:"",bars:8};draw()}},"+ Add section");
  // the add bar stays put; a selected section gets its own bar under it
  tools=[$("div",{class:"arrtools"},add,$("span",{class:"lbl",text:one==null?"Click a section to change its name or bars, move it or copy it. Drag sections to reorder them.":"New sections go in after "+x.name+"."})),
   one==null?null:$("div",{class:"arrtools"},$("b",{text:x.name}),
    $("label",{class:"lbl"},"Name ",$("input",{class:"txt",style:"width:130px",value:x.name,...dis,"aria-label":"Section name",onchange:e=>{const v=e.target.value.trim();if(!v){e.target.value=x.name;return}madeEdit(one,s=>{s.name=v},[one])}})),
    num("Bars",x.bars,1,128,n=>madeEdit(one,s=>{s.bars=Math.round(n)},[one])),
    ...madeFades(x,one,dis),
    $("button",{title:"Move earlier",...dis,...(one?{}:{disabled:""}),onclick:()=>madeApply(F=>{F.sections.splice(one-1,0,F.sections.splice(one,1)[0])},[one-1])},"←"),
    $("button",{title:"Move later",...dis,...(one<E.sections.length-1?{}:{disabled:""}),onclick:()=>madeApply(F=>{F.sections.splice(one+1,0,F.sections.splice(one,1)[0])},[one+1])},"→"),
    $("button",{title:"Copy it in after itself",...dis,onclick:()=>madeApply(F=>{F.sections.splice(one+1,0,secCopy(F.sections[one]))},[one+1])},"Copy"),
    $("span",{class:"arrright"},$("button",{class:"del",...dis,...(E.sections.length>1?{}:{disabled:""}),onclick:()=>madeDel(one)},"Delete")))]}
 return $("div",{},song,...(Array.isArray(tools)?tools:[tools]))}
function updateSoloButtons(){document.querySelectorAll("button.solo").forEach(b=>{const me=b.dataset.f===solo,on=soloPlay&&me,ld=soloLoad&&me;b.classList.toggle("on",!!on);b.classList.toggle("loading",!!ld);b.textContent=ld?"…":on?"❚❚":"▶";b.title=ld?"Loading… click to cancel":on?"Stop":"Play"});
 document.querySelectorAll("button.solo-ref").forEach(b=>{const me=solo==="ref"&&soloSec==null,on=soloPlay&&me,ld=soloLoad&&me;b.classList.toggle("on",!!on);b.classList.toggle("loading",!!ld);b.textContent=ld?"… Loading":on?"❚❚ Stop":(b.dataset.idle||"▶ Play")});
 document.querySelectorAll("button.secplay,button.mapplay").forEach(b=>{const me=solo==="ref"&&soloSec===+b.dataset.i,on=soloPlay&&me,ld=soloLoad&&me;b.classList.toggle("on",!!on);b.classList.toggle("loading",!!ld);const idle=b.dataset.idle;b.textContent=ld?"…"+(idle?" Loading":""):on?"❚❚"+(idle?" Stop":""):idle||"▶";b.title=ld?"Loading… click to cancel":on?"Stop":"Hear this section"});
 document.querySelectorAll(".rrow[data-f]").forEach(r=>r.classList.toggle("soloed",r.dataset.f===solo))}
function seek(beats){if(ctRec)return;      // exactly where it was clicked
 if(ctPlay){ctStart(beats);scrubBeats=beats;return}
 if(soloPlay){const args=soloArgs();stopSolo();scrubBeats=beats;ctPos=beats;playStems(...args)}else{scrubBeats=beats;ctPos=beats;stemTick()}}
function soloArgs(){const rc=refChoice(),g=guideStem();if(solo==="ref"){const real=S.stems.filter(x=>!x.reference),
  base=refMix==="all"?real.map(x=>x.file):[...(g?[g.file]:[]),...(refMix==="click"?real.filter(x=>/click/i.test(x.name)).map(x=>x.file):[])];
  return rc.file?[["ref:"+rc.file,...base],[refEff(),...base.map(()=>0)]]:[base,base.map(()=>0)]}
 if(solo==="refonly")return [["ref:"+rc.file],[refEff()]];return [[solo],[0]]}
