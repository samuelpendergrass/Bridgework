// ---- the Tracks tab's list: the reference and added files (each lined up with the song), then recorded tracks ----
const ROLES=[["reference","Reference"],["harmony","Harmony"],["instrument","Instrument"]];
let addRole="harmony",trackBusy=false;
function lineStatus(r){const m=(r.map||[]).filter(x=>Array.isArray(x)),mk=(r.marks||[]).length;
 if(m.length){const all=S.sections.length,miss=m.filter(x=>x[2]==null).length;return "Lined up section by section"+(miss?" · "+miss+" part"+(miss>1?"s":"")+" not in the file":"")}
 if(mk>=2)return "Stretched to follow its own tempo ("+mk+" marks)";
 const o=+r.offset||0;return o?"One offset: the song starts "+Math.abs(o).toFixed(2)+" s "+(o>0?"into":"before")+" the file":"Lined up from the file's start"}
async function trackPost(path,body){if(trackBusy)return;trackBusy=true;draw();
 try{const r=await fetch(path,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)});const j=await r.json();
  if(!r.ok)toast(j.error,true);else{S=j.song;if(j.message)mapMsg=j.message;tellApp()}}catch(e){toast("Couldn't save: "+e.message,true)}
 trackBusy=false;draw()}
function setRole(id,role){if(settingsDirty)saveSettings().then(()=>trackPost("api/tracks/role",{id,role}));else trackPost("api/tracks/role",{id,role})}
async function deleteTrack(t){if(!(await sure("Take “"+(t.name||"this track")+"” out of the song?","Take out",{danger:true})))return;
 if(lineOpen===t.id){lineOpen=null;LINE_T=null}stopSolo();solo=null;trackPost("api/tracks/delete",{id:t.id})}
async function addTrackFile(f){if(!f)return;FOLDS["ed-tracks"]=true;if(addRole==="reference"){lineOpen="@ref";LINE_T=null;return uploadRef(f)}
 if(trackBusy)return;trackBusy=true;mapMsg="Copying "+f.name+"…";draw();
 try{const r=await fetch("api/tracks/add?"+new URLSearchParams({name:f.name,role:addRole}),{method:"POST",body:f});const j=await r.json();
  if(!r.ok)toast(j.error,true);else{S=j;const n=(S.file_tracks||[])[S.file_tracks.length-1];if(n){lineOpen=n.id;LINE_T=n}mapMsg="";tellApp()}}
 catch(e){toast("Couldn't add it: "+e.message,true)}trackBusy=false;draw()}
function fileRow(r,id,isRef){const open=lineOpen===(isRef?"@ref":id),dis=trackBusy?{disabled:""}:{};
 const role=$("select",{class:"aux",style:"width:auto","aria-label":"Role of "+(r.name||"the track"),...dis,onchange:e=>setRole(id,e.target.value)},
  ...ROLES.map(([v,l])=>$("option",{value:v,...((isRef?"reference":r.role)===v?{selected:""}:{}),text:l})));
 const can=IN_SET.test(r.file||""),cb=$("input",{type:"checkbox","aria-label":"In the Live set",...(can&&r.in_set!==false?{checked:""}:{}),...(can?{}:{disabled:""}),
  onchange:e=>{if(isRef){S.settings.reference={...S.settings.reference,in_set:e.target.checked}}else r.in_set=e.target.checked;markSettings();draw()}});
 return $("div",{class:"trow"+(open?" open":"")},$("span",{class:"rolechip "+(isRef?"reference":r.role)},isRef?"★ Reference":(r.role==="harmony"?"Harmony":"Instrument")),
  $("div",{class:"tname"},$("b",{text:r.name||"Reference"}),$("span",{class:"lbl",text:(r.file||"").split("/").pop()+(r.key?" · "+r.key:"")})),
  $("span",{class:"lbl tstat",id:"tstat-"+(isRef?"@ref":id),text:lineStatus(r)}),role,
  $("label",{class:"lbl row nowrap",title:can?"In the song's Live set and every service set":"MP3 and M4A can't go in the set as they are: open Line up to convert it"},cb," Live set"),
  $("button",{class:open?"on":"","aria-expanded":open?"true":"false",onclick:()=>openLine(isRef?"@ref":id)},open?"Line up ▴":"Line up ▾"))}
function tracksCard(){const ref=S.settings.reference||{},files=S.file_tracks||[],dis=trackBusy?{disabled:""}:{};
 const fileIn=$("input",{type:"file",accept:".wav,.aif,.aiff,.mp3,.m4a",style:"display:none",onchange:e=>addTrackFile(e.target.files[0])});
 const as=$("select",{class:"aux",style:"width:auto","aria-label":"Add the file as",onchange:e=>{addRole=e.target.value}},
  ...ROLES.map(([v,l])=>$("option",{value:v,...(v===addRole?{selected:""}:{}),text:"as "+l})));
 const card=$("div",{class:"card"},$("div",{class:"cardhead"},$("h3",{text:"Tracks"}),
  $("span",{class:"lbl",text:"Recordings added from files and parts recorded here, each lined up with the song. One reference per song: it's what Lyrics plays and the service's Reference track."}),
  $("span",{style:"flex:1"}),fileIn,as,$("button",{class:"primary",style:"white-space:nowrap",...dis,onclick:()=>fileIn.click()},"+ Add audio file"),$("button",{class:"addref",style:"white-space:nowrap",...dis,onclick:ctNewTrack},"● Record a track")));
 card.ondragover=e=>{e.preventDefault();card.classList.add("drop")};card.ondragleave=()=>card.classList.remove("drop");
 card.ondrop=e=>{e.preventDefault();card.classList.remove("drop");addTrackFile(e.dataTransfer.files[0])};
 const body=$("div",{class:"tlist"});
 // the open track's line-up tools (the Reference card and Sections in your file) sit under its row, in one box with it
 const lineup=()=>{const box=$("div",{class:"lineup"},refCard());const mc=mapCard();if(mc)box.append(mc);return box};
 const item=(row,key)=>{if(lineOpen!==key)return row;row.classList.add("open");return $("div",{class:"titem"},row,lineup())};
 if(ref.file)body.append(item(fileRow(ref,S.ref_id,true),"@ref"));
 else body.append(item($("div",{class:"trow"},$("span",{class:"rolechip reference"},"★ Reference"),$("span",{class:"lbl",text:"No reference yet: add the album or live recording you're matching"}),$("span",{style:"flex:1"}),
  $("button",{class:lineOpen==="@ref"?"on":"",onclick:()=>openLine("@ref")},lineOpen==="@ref"?"Hide ▴":"Add one ▾")),"@ref"));
 files.forEach(t=>body.append(item(fileRow(t,t.id,false),t.id)));
 if(mapMsg&&trackBusy)body.append($("div",{class:"lbl",style:"padding:8px 0",text:mapMsg}));
 card.append(body);return pane(card,"tracks",{main:true})}

// (the space bar is handled once, by spaceToggle above)
document.addEventListener("keydown",e=>{if(tab!=="tracks"||/^(TEXTAREA|INPUT|SELECT)$/.test(e.target.tagName)||e.metaKey||e.ctrlKey||e.altKey)return;
 if(e.key==="Escape"&&ctRec){ctFinishRun(false,true)}});
