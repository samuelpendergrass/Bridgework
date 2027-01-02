function drawStems(){if(tab!=="stems"&&tab!=="song"){draw();return}      // the reference's own redraws, called from the Tracks tab
 const m=document.getElementById("main");const y=m.scrollTop,keep=tab==="song"?sheetKeep():null;m.innerHTML="";header(m);
 const chip=(k,v,warn)=>$("div",{class:"chipinfo"+(warn?" warn":"")},$("span",{text:k}),$("b",{text:v}));
 if(!document.documentElement.classList.contains("embed"))m.append($("div",{class:"chips"},S.template?"":chip("Template","missing — can't build",true),$("span",{style:"flex:1"}),buildLine()));
 if(tab==="song"){m.append(detailsCard(),sourceCard(),refSectionsCard(),guideCard());if((S.set_refs||[]).length)m.append(setRefsCard());m.scrollTop=y;sheetRestore(keep);stemTick();return}      // its own tab
 // sections timeline + routing
 const L=S.length||1;const tl=$("div",{class:"timeline"});
 S.sections.forEach(s=>tl.append($("div",{class:"tsecb",style:`left:${100*s.start/L}%;width:${100*(s.end-s.start)/L}%;background:${secColor(s.name)}`,title:`${s.name} · bar ${s.bar}`},s.name)));
 // a track's own lane: while one plays, clicking another track's lane switches playback to it there
 const seekBox=(el,f)=>{el.onclick=e=>{const r=el.getBoundingClientRect(),at=Math.max(0,Math.min(1,(e.clientX-r.left)/r.width))*L;
   if(f&&!soloPlay&&!soloLoad){const n=S.numerator||4;scrubBeats=Math.round(at/n)*n;solo=f;playStems(...soloArgs());return}   // stopped: play this track from here
   if(f&&soloPlay&&solo!==f){solo=f;updateSoloButtons()}seek(at)};
  el.title=f?"Click to play this track from here":"Click to move the playhead here";return el};
 const card=$("div",{class:"card"});
 if(mixSel===undefined)mixSel=S.settings.default_mix||null;
 if(mixSel&&!curMix())mixSel=null;
 const M=curMix();
 card.append($("div",{class:"cardhead mixhead"},$("h3",{text:"Stem mix"}),...mixBar()));
 const grid=$("div",{class:"routing"+(M?" withmix":"")});
 grid.append($("div",{class:"rrow rhead"},$("span",{text:"Stem"}),$("span",{text:"Send to aux"}),$("span",{}),
  M?$("span",{class:"mixh",text:"In “"+M.name+"”"}):null,
  $("span",{text:"Rehearsal",title:"Whose part each track is, for rehearsal tracks"}),
  $("div",{class:"tlwrap"},seekBox(tl),$("div",{class:"playhead"}),$("span",{id:"stemtime",class:"lbl tltime",text:fmt(scrubBeats)}))));
 const soloBtn=f=>$("button",{class:"play solo"+(solo===f&&soloPlay?" on":"")+(solo===f&&soloLoad?" loading":""),"data-f":f,onclick:()=>{if(solo===f&&(soloPlay||soloLoad)){stopSolo();solo=null;updateSoloButtons()}else{solo=f;playStems(...soloArgs())}}},solo===f&&soloPlay?"❚❚":"▶");
 S.stems.filter(s=>!s.reference).forEach(s=>{const cv=$("canvas",{width:800,height:36,class:"wave"});
  grid.append($("div",{class:"rrow"+(solo===s.file?" soloed":""),"data-f":s.file},
   $("div",{},$("div",{class:"sname",text:s.name}),$("div",{class:"lbl"+(s.check?" warn":""),text:s.check?"check: lead / rhythm or lead / pads":(s.rule||"")})),
   auxSelect(s),soloBtn(s.file),M?mixCell(s.name):null,
   /click|guide/i.test(s.name)?$("span",{class:"lbl",text:"—",title:"Click and Guide aren't anyone's part"}):partCell(s.name,stemPart(s),s.part_auto||"",p=>setStemPart(s,p)),seekBox($("div",{class:"wavebox"},cv,$("div",{class:"playhead"})),s.file)));
  if(M&&mixTrack(s.name).on===false)grid.lastChild.classList.add("mixoff");
  loadPeaks(s,cv)});
 const rc=refChoice();
 if(rc.file){const cv=$("canvas",{width:800,height:36,class:"wave","data-lane":"row"});const o=refEff();
  grid.append($("div",{class:"rrow refrow"+(solo==="refonly"?" soloed":""),"data-f":"refonly"},
   $("div",{},$("div",{class:"sname",text:refLabel()}),$("div",{class:"lbl",id:"reflbl",text:refRowText()})),
   refAuxSelect(),soloBtn("refonly"),M?$("span",{class:"lbl",text:"—",title:"The reference isn't part of mixes"}):null,$("span",{class:"lbl",text:"—"}),seekBox($("div",{class:"wavebox"},cv,$("div",{class:"playhead"})),"refonly")))}
 card.append(grid);if(M)card.append(mixCustom(M)||"");m.append(pane(card,"stemmix",{main:true}));m.scrollTop=y;drawRefCanvases();stemTick()}
// ---- mixes: each song keeps its own (which tracks play and how loud); a service picks one per song ----
let mixSel;                                   // the mix being edited (null: none, as downloaded)
const mixes=()=>(S.settings.mixes=S.settings.mixes||[]);
const curMix=()=>mixes().find(m=>m.name===mixSel)||null;
const inMixes=n=>!/click|guide/i.test(n);
// the mix window (mix-faders.js), for a new mix, or as another view of the one shown: a fader there is its level in the table
// here, changed as it moves. Save keeps it with the song, like the table's changes
async function mixFaders(M){stopSolo();solo=null;updateSoloButtons();
 let told=false;const s=S,f=M?"":(await loadMyFolder()).slice(0,40);if(S!==s)return;
 mixWindow({base:"",title:M?"Mix: "+M.name:"New mix",sub:S.title,name:M?null:f?uniqueMix(f):"",tracks:M?M.tracks:{},mixes:mixes().filter(m=>m!==M),
  note:M?"Save the song to keep your changes.":"",
  ...(M?{live:t=>{if(S===s){M.tracks=t;markSettings()}else if(!told){told=true;toast("This song was read again while that was open, so “"+M.name+"” isn't changed any more. Close the faders and open them again.",true)}},closed:()=>{if(S===s&&tab==="stems")drawStems()}}:{}),
  buttons:w=>{if(M)return [$("button",{class:"btn primary",onclick:()=>w.close()},"Done")];
   const go=$("button",{class:"btn primary",onclick:()=>{if(S!==s){toast("This song was read again while that was open. Try again.",true);return}
    const n=w.name();if(!n){w.say("Give the mix a name first.");return}
    if(mixes().some(m=>m.name.toLowerCase()===n.toLowerCase())){w.say("There's already a mix called “"+n+"”.");return}
    const t=w.tracks();w.close();addMix(n,t)}},"Add mix");
   return [$("button",{class:"btn",onclick:()=>w.close()},"Cancel"),go]}})}
// custom tracks have no row in the table, so what the mix does to them is said under it
function mixCustom(M){const all=[...((S.custom||{}).tracks||[]),...(S.file_tracks||[])],said=all.flatMap(t=>{const v=(M.tracks||{})["custom:"+t.id];return v?[t.name+(v.on===false?" off":" "+mxSay(v.db)+" dB")]:[]});
 return said.length?$("div",{class:"lbl mixcustom",text:"Custom tracks in this mix: "+said.join(", ")}):null}
function mixTrack(n){const m=curMix();return (m&&m.tracks&&m.tracks[n])||{}}
function setMixTrack(n,patch){const m=curMix();if(!m)return;m.tracks=m.tracks||{};const t=Object.assign({},m.tracks[n]||{},patch);
 if(t.on!==false)delete t.on;if(!t.db)delete t.db;if(Object.keys(t).length)m.tracks[n]=t;else delete m.tracks[n];markSettings();drawStems()}
const mixName=(title,start,old)=>named(title,start,{max:40,yes:old?"Rename":"Add",go:n=>{
 if(mixes().some(m=>m.name.toLowerCase()===n.toLowerCase()&&m.name!==old))throw new Error("There's already a mix called “"+n+"”.")}});
// your folder (Settings > Profile > My folders) names a new mix: the one this song sits in, else the first.
// Only the app knows it; the editor on its own just asks for a name.
// asked each time: it changes when you change your folders in Settings
async function loadMyFolder(){try{const r=await fetch("api/my-folder");return r.ok?((await r.json()).name||""):""}catch(e){return ""}}
async function dupMix(){const M=curMix();if(!M)return;const n=await mixName("Name the copy of “"+M.name+"”",uniqueMix(M.name+" copy"));if(!n)return;
 addMix(n,JSON.parse(JSON.stringify(M.tracks||{})))}
function uniqueMix(base){const have=n=>mixes().some(m=>m.name.toLowerCase()===n.toLowerCase());base=base.slice(0,36);if(!have(base))return base;let k=2;while(have(base+" "+k))k++;return base+" "+k}
function addMix(n,tracks){mixes().push({name:n,tracks});
 if(mixes().length===1)S.settings.default_mix=n;          // the song's first mix is its default
 mixSel=n;markSettings();drawStems()}
// the header: Stem mix · + New mix · the mixes (blue; the default green ★; the one shown outlined) … Duplicate · Default · ⋯
function mixBar(){const M=curMix(),def=S.settings.default_mix||null;
 const chip=(name,label,cls,title)=>{const on=(M?M.name:null)===name;
  return $("button",{class:"mixchip "+cls+(on?" cur":""),"aria-pressed":on?"true":"false",title,onclick:()=>{if(on)return;mixSel=name;drawStems()}},label)};
 const more=$("div",{class:"menu"});
 more.append($("button",{class:"mixbtn more",title:M?"More for “"+M.name+"”":"Pick a mix first",...(M?{}:{disabled:""}),onclick:e=>{e.stopPropagation();more.classList.toggle("open")}},"⋯"));
 if(M)more.append($("div",{class:"items"},
   $("button",{onclick:async()=>{more.classList.remove("open");const n=await mixName("Rename the mix",M.name,M.name);if(!n||n===M.name)return;if(def===M.name)S.settings.default_mix=n;M.name=n;mixSel=n;markSettings();drawStems()}},"Rename “"+M.name+"”…"),
   $("button",{class:"danger",onclick:async()=>{more.classList.remove("open");if(!(await sure("Delete the “"+M.name+"” mix? Services that picked it go back to the song's default.","Delete",{danger:true})))return;
    S.settings.mixes=mixes().filter(m=>m!==M);if(def===M.name)S.settings.default_mix=null;mixSel=null;markSettings();drawStems()}},"Delete “"+M.name+"”…")));
 const isDef=M&&M.name===def,dis=M?{}:{disabled:""};
 return [
  $("div",{class:"mixchips"},
   $("button",{class:"mixchip newmix",title:"Make a mix with a fader for each track",onclick:()=>mixFaders(null)},"+ New mix"),
   mixes().length?$("span",{class:"mixsep"}):null,
   ...mixes().map(m=>chip(m.name,(m.name===def?"★ ":"")+m.name,m.name===def?"def":"","Show and edit “"+m.name+"”"+(m.name===def?" (the default: used unless a service picks another)":". A service can pick it."))),
   mixes().length?chip(null,"Original","none","Every track on at 0 dB, as MultiTracks made it. Not a mix: nothing to edit here."):null),
  mixes().length?$("div",{class:"mixacts"},
   $("button",{class:"mixbtn",title:M?"Every track of “"+M.name+"” as a fader, heard as you move them":"Pick a mix first",...dis,onclick:()=>mixFaders(M)},"Faders"),
   $("button",{class:"mixbtn",title:M?"A copy of “"+M.name+"” to change":"Pick a mix to copy",...dis,onclick:dupMix},"Duplicate"),
   $("button",{class:"mixbtn"+(isDef?" isdef":""),...dis,title:!M?"Pick a mix first":isDef?"Used unless a service picks another. Click to stop using it by default.":"Use this mix unless a service picks another (also in the song's own set)",
    onclick:()=>{S.settings.default_mix=isDef?null:M.name;markSettings();drawStems()}},isDef?"★ Default":"Set as default"),
   more):null]}
function mixCell(n){if(!inMixes(n))return $("span",{class:"lbl",text:"—",title:"Click and Guide aren't part of mixes (they're shared by every song in a service)"});
 const t=mixTrack(n),on=t.on!==false;
 return $("span",{class:"mixcell"},
  $("button",{class:"mixon"+(on?" on":""),title:on?"Plays in this mix. Click to mute it (the track stays in the set, muted).":"Muted in this mix. Click to turn it on.",onclick:()=>setMixTrack(n,{on:!on})},on?"On":"Off"),
  $("input",{class:"txt mixdb",type:"number",step:"0.5",min:"-60",max:"6",value:String(t.db||0),title:"Volume in this mix (dB; 0 = as downloaded)",
   onchange:e=>{const v=parseFloat(e.target.value);setMixTrack(n,{db:isNaN(v)?0:Math.max(-60,Math.min(6,Math.round(v*2)/2))})}}),$("span",{class:"lbl",text:"dB"}))}
