// the app's banner (Song setup, tab marks) reads the library again after a save or a build
function tellApp(){try{if(window.parent!==window)parent.postMessage({tb:"songChanged"},"*")}catch(e){}}
async function saveSettings(){const r=await fetch("api/settings",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({...S.settings,file_tracks:S.file_tracks||[]})});
 const st=document.getElementById("status");
 if(r.ok){settingsDirty=false;if(st)st.textContent="Saved";tellApp()}else if(st)st.textContent="Not saved: "+await whyNot(r)}
// what the server said when it wouldn't save
const whyNot=async r=>{const t=await r.text();try{return JSON.parse(t).error||t}catch(e){return t}};

async function save(){if(!S.text)return;esStrip();const r=await fetch("api/song",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(S.text)});
 const st=document.getElementById("status");if(r.ok){dirty=false;S.text.edited=true;tellApp();const j=await r.json().catch(()=>({}));st.textContent="Saved"+(j.note?" · "+j.note:"")}else st.textContent="Not saved: "+await whyNot(r)}
document.addEventListener("keydown",e=>{if((e.metaKey||e.ctrlKey)&&e.key==="s"){e.preventDefault();if(S&&!VER)saveAll()}
 // ⌘Z / ⇧⌘Z on the lyrics page (inside a slide's text box, the browser's own text undo)
 if((e.metaKey||e.ctrlKey)&&e.key.toLowerCase()==="z"&&onRefTab()&&S&&(!/^(TEXTAREA|INPUT|SELECT)$/.test(e.target.tagName)||(e.target.dataset&&e.target.dataset.sheet&&e.target.value===e.target.defaultValue))){e.preventDefault();refGo(e.shiftKey?1:-1)}
 if((e.metaKey||e.ctrlKey)&&e.key.toLowerCase()==="z"&&tab==="lyrics"&&S&&S.text&&!/^(TEXTAREA|INPUT)$/.test(e.target.tagName)){e.preventDefault();e.shiftKey?redo():undo()}});
document.addEventListener("click",e=>{const b=e.target.closest&&e.target.closest("button");if(b&&tab==="lyrics")setTimeout(()=>b.blur(),0)});
window.onbeforeunload=()=>(dirty||settingsDirty||arrDirty||cuesDirty)?true:undefined;
// the app asks before switching songs (and keeps the open tab)
window.bwDirty=()=>!!(dirty||settingsDirty||arrDirty||cuesDirty);window.bwTab=()=>tab;window.bwSession=()=>SID;
// what's in front of them, for the chat's labels: the arrangement that's open, and the part picked in it or under the playhead
window.bwAt=()=>{if(!S)return {};const arr=tab==="arrange"&&curArr(),out=arr?{arrangement:arr.default?"":arr.name,shown:arr.default?arrLabel(arr).replace(/^.*\[(.*)\]$/,"$1"):arr.name}:{};
 const beats=arr?apTime():stemTime(),list=arr?(arrBlocks()||{}).blocks||[]:S.sections,one=arr?selList():[];
 const i=one.length===1?one[0]:one.length||!(beats>0)?-1:list.findIndex(x=>beats>=x.start-1e-6&&beats<x.end-1e-6),x=list[i];if(!x)return out;
 const index=arr?srcOf(i):x.index,n=S.sections.findIndex(s=>s.index===index);return n<0?out:{...out,section:n+1,name:arr?bn(arr.sequence[i]):x.name,...(arr?{nth:arr.sequence.slice(0,i).filter((y,k)=>srcOf(k)===index).length}:{}),picked:one.length===1}};
// Save in that question: saves the song, or throws with the reason, so the app doesn't leave it
window.bwSave=async()=>{if(await saveAll())return;const st=document.getElementById("status");throw new Error((st?st.textContent:"").replace(/^Not saved: /,"")||"Try again.")};
// opened from the app: ?embed=1 (inside its Song editor tab), ?tab=song|tracks|stems|lyrics|cues|arrange (reference, custom: tracks), &arr=<arrangement>
const QS=new URLSearchParams(location.search);
if(VER)document.documentElement.classList.add("verpage");
if(QS.get("embed"))document.documentElement.classList.add("embed");
if(tabId(QS.get("tab")))tab=tabId(QS.get("tab"));
if(QS.get("open"))FOLDS["ed-"+QS.get("open")]=true;     // a song just made from a recording: its panel open, to listen
if(QS.get("es")){ver=DEF;esTrans=true}     // the Service editor's Lyrics panel: open on Español
