// the app's banner (Song setup, tab marks) reads the library again after a save or a build
function tellApp(){try{if(window.parent!==window)parent.postMessage({tb:"songChanged"},"*")}catch(e){}}
async function saveSettings(){const r=await fetch("api/settings",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({...S.settings,file_tracks:S.file_tracks||[]})});
 if(r.ok){settingsDirty=false;const st=document.getElementById("status");if(st)st.textContent="Saved";tellApp()}}

async function save(){if(!S.text)return;esStrip();const r=await fetch("api/song",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(S.text)});
 const st=document.getElementById("status");if(r.ok){dirty=false;S.text.edited=true;tellApp();const j=await r.json().catch(()=>({}));st.textContent="Saved"+(j.note?" · "+j.note:"")}else st.textContent="Save failed: "+(await r.text())}
document.addEventListener("keydown",e=>{if((e.metaKey||e.ctrlKey)&&e.key==="s"){e.preventDefault();if(S)saveAll()}
 // ⌘Z / ⇧⌘Z on the lyrics page (inside a slide's text box, the browser's own text undo)
 if((e.metaKey||e.ctrlKey)&&e.key.toLowerCase()==="z"&&onRefTab()&&S&&(!/^(TEXTAREA|INPUT|SELECT)$/.test(e.target.tagName)||(e.target.dataset&&e.target.dataset.sheet&&e.target.value===e.target.defaultValue))){e.preventDefault();refGo(e.shiftKey?1:-1)}
 if((e.metaKey||e.ctrlKey)&&e.key.toLowerCase()==="z"&&tab==="lyrics"&&S&&S.text&&!/^(TEXTAREA|INPUT)$/.test(e.target.tagName)){e.preventDefault();e.shiftKey?redo():undo()}});
document.addEventListener("click",e=>{const b=e.target.closest&&e.target.closest("button");if(b&&tab==="lyrics")setTimeout(()=>b.blur(),0)});
window.onbeforeunload=()=>(dirty||settingsDirty||arrDirty)?true:undefined;
// the app asks before switching songs (and keeps the open tab)
window.bwDirty=()=>!!(dirty||settingsDirty||arrDirty);window.bwTab=()=>tab;
// opened from the app: ?embed=1 (inside its Song editor tab), ?tab=song|tracks|stems|lyrics|arrange (reference, custom: tracks), &arr=<arrangement>
const QS=new URLSearchParams(location.search);
if(QS.get("embed"))document.documentElement.classList.add("embed");
if(tabId(QS.get("tab")))tab=tabId(QS.get("tab"));
if(QS.get("open"))FOLDS["ed-"+QS.get("open")]=true;     // a song just made from a recording: its panel open, to listen
if(QS.get("es")){ver=DEF;esTrans=true}     // the Service editor's Lyrics panel: open on Español
