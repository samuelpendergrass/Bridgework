// ---- several people: this window's editing lock, and saves that would replace someone else's ----
// Every request carries this window's session. The server says who holds the song (423 when it's
// someone else) and refuses a save when the file changed since this window loaded it (409).
const SID=(()=>{if(VER)return "version-"+Math.random().toString(36).slice(2)+Date.now().toString(36);const mk=()=>(self.crypto&&crypto.randomUUID)?crypto.randomUUID():Math.random().toString(36).slice(2)+Date.now().toString(36);try{let v=sessionStorage.getItem("bw-editor-sid");if(!v){v=mk();sessionStorage.setItem("bw-editor-sid",v)}return v}catch(_){return mk()}})();
let REVS=null, LOCK={mine:false,holder:"",conflict:false}, lockT=null, lockC=null;
const _fetch=window.fetch.bind(window);
window.fetch=async(u,o={})=>{const url=String(u);if(!url.startsWith("api/"))return _fetch(u,o);
 const hd=new Headers(o.headers||{});hd.set("X-Editor-Session",SID);if(REVS)hd.set("X-Revs",JSON.stringify(REVS));
 const r=await _fetch(u,{...o,headers:hd});const v=r.headers.get("X-Revs");if(v){try{REVS=JSON.parse(v)}catch(e){}}
 if(r.status===423||r.status===409)r.clone().json().then(j=>{if(r.status===423){LOCK.mine=false;LOCK.holder=j.lock||LOCK.holder;lockBar()}else{LOCK.conflict=j.error;lockBar()}}).catch(()=>{});
 return r};
// Asking to edit: the Mac editing a song keeps it until it hands it over. Only that Mac writes
// the lock; a Mac that wants the song writes a request, and the editing Mac answers.
let PEND=null;        // handed to this window: the files' revisions to wait for (Google Drive is slow)
function lockBar(){const b=document.getElementById("lockbar");b.innerHTML="";b.className="";
 const btn=(t,f,cls)=>$("button",{class:cls||"",onclick:f},t);
 if(LOCK.conflict){b.className="conflict";b.append($("span",{text:LOCK.conflict}),btn("Reload",()=>{dirty=false;settingsDirty=false;arrDirty=false;cuesDirty=false;location.reload()}));b.hidden=false;return}
 if(LOCK.newer){b.className="ask";b.append($("span",{text:LOCK.newer}));b.hidden=false;return}
 if(PEND){b.className="ask";b.append($("span",{text:(PEND.by||"They")+" handed you this song. Getting their latest changes from Google Drive…"}));b.hidden=false;return}
 if(LOCK.mine&&LOCK.request){b.className="ask";
  b.append($("span",{text:LOCK.request.who+" wants to edit this song."}),btn("Hand over",handOver,"primary"),btn("Keep editing",declineAsk));b.hidden=false;return}
 if(LOCK.mine||!LOCK.holder){b.hidden=true;return}
 let msg=LOCK.handed?"You handed this song to "+LOCK.holder+". ":LOCK.lost?LOCK.holder+" took over this song. Anything you hadn't saved wasn't saved. ":LOCK.holder+" is editing this song. ";
 msg+="You can look and listen here, but changes won't be saved.";
 if(LOCK.asked)msg+=" Asked them to hand it over…";
 if(LOCK.declined)msg+=" They're still editing.";
 if(LOCK.quiet)msg+=" Their Mac hasn't checked in for a few minutes (asleep or closed?).";
 b.append($("span",{text:msg}));
 if(LOCK.asked)b.append(btn("Cancel",cancelAsk));else b.append(btn(LOCK.declined?"Ask again":"Ask to edit",askToEdit,"primary"));
 if(LOCK.can_force)b.append(btn("Take over anyway",takeOver));
 b.hidden=false}
async function lockAsk(body){try{const r=await fetch("api/lock",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body||{})});
  return await r.json()}catch(e){return null}}
async function lockStart(){const j=await lockAsk({});if(!j)return;LOCK.mine=j.ok;LOCK.holder=j.ok?"":j.holder;lockBar();
 clearInterval(lockT);lockT=setInterval(lockBeat,(j.heartbeat||60)*1000);
 clearInterval(lockC);lockC=setInterval(lockCheck,(j.check||10)*1000);if(!j.ok)lockCheck()}
// every few seconds, look (without writing): requests, answers, a hand-over, someone else's save
async function lockCheck(){const j=await lockAsk({check:true});if(!j)return;     // also while hidden: a request must be seen
 if(j.changed&&j.changed.length&&LOCK.mine&&!LOCK.conflict){LOCK.conflict="Another Mac saved this song's "+j.changed.join(" and ")+" after this window loaded it. Reload to get their version; anything you haven't saved here would need doing again.";lockBar()}
 if(PEND){const ready=Object.keys(PEND.revs).every(k=>!PEND.revs[k]||(j.revs||{})[k]===PEND.revs[k]);
  if(ready||Date.now()-PEND.t>90000){PEND=null;LOCK.mine=true;LOCK.holder="";LOCK.lost=LOCK.handed=false;lockBar();await load();lockBeat()}
  return}
 if(LOCK.mine){
  if(!j.ok){LOCK.lost=!LOCK.handed;LOCK.mine=false;LOCK.holder=j.holder;LOCK.request=null;lockBar();return}
  const had=LOCK.request&&LOCK.request.session;LOCK.request=j.request||null;
  if((LOCK.request&&LOCK.request.session)!==had){lockBar();if(LOCK.request)try{window.focus()}catch(e){}}
  return}
 if(j.ok){                                  // free, or handed to this window
  if(j.handed_revs){PEND={revs:j.handed_revs,by:(j.handed_by||"").replace(/ \(since.*$/,""),t:Date.now()};lockBar();return}
  lockBeat();return}
 const was=JSON.stringify([LOCK.holder,LOCK.asked,LOCK.declined,LOCK.can_force,LOCK.quiet]);
 Object.assign(LOCK,{holder:j.holder,asked:!!j.asked,declined:!!j.declined,can_force:!!j.can_force,quiet:!!j.quiet});
 if(JSON.stringify([LOCK.holder,LOCK.asked,LOCK.declined,LOCK.can_force,LOCK.quiet])!==was)lockBar()}
async function lockBeat(){if(PEND||LOCK.handed&&!LOCK.mine)return;const was=LOCK.mine,j=await lockAsk({refresh:true});if(!j)return;
 if(j.ok&&!was){LOCK.mine=true;LOCK.holder="";LOCK.lost=false;lockBar();load();return}   // they're done: it's yours now, with their latest
 if(!j.ok){LOCK.lost=LOCK.lost||was&&!LOCK.handed;LOCK.mine=false;LOCK.holder=j.holder;lockBar()}}
async function askToEdit(){const j=await lockAsk({ask:true});if(j&&j.ok){LOCK.asked=true;LOCK.declined=false;lockBar()}}
async function cancelAsk(){await lockAsk({cancel:true});LOCK.asked=false;lockBar()}
async function declineAsk(){const r=LOCK.request;if(!r)return;LOCK.request=null;lockBar();await lockAsk({decline:r.session})}
async function handOver(){const r=LOCK.request;if(!r)return;
 const st=document.getElementById("status");if(st)st.textContent="Saving before handing over…";
 try{if(dirty)await save();if(settingsDirty)await saveSettings();if(arrDirty)await saveArrs();await cuesFlush()}catch(e){}
 if(dirty||settingsDirty||arrDirty||cuesDirty){if(!(await ask("Hand over anyway? Some changes didn't save, and they'll be lost.","Hand over",{danger:true})))return}
 const j=await lockAsk({handover:r.session});
 if(!j||j.error){toast((j&&j.error)||"Couldn't hand over.",true);return}
 LOCK.mine=false;LOCK.handed=true;LOCK.request=null;LOCK.holder=r.who;if(st)st.textContent="";lockBar()}
async function takeOver(){if(!(await ask("Take over anyway? "+LOCK.holder+" has this song open"+(LOCK.quiet?" but their Mac hasn't checked in for a few minutes":" and hasn't answered")+". Anything they haven't saved will be lost.","Take over",{danger:true})))return;
 const j=await lockAsk({force:true});if(j&&j.ok){LOCK.mine=true;LOCK.holder="";LOCK.lost=false;LOCK.asked=false;lockBar();load()}else if(j&&j.error)toast(j.error,true)}
window.addEventListener("pagehide",()=>{if(LOCK.mine)_fetch("api/lock/release",{method:"POST",keepalive:true,headers:{"X-Editor-Session":SID},body:"{}"}).catch(()=>{})});
if(QS.get("render"))rhReady=fetch("api/song").then(r=>r.json()).then(j=>{if(j.error)throw new Error(j.error);S=j});
else if(VER)load().then(()=>parent.postMessage({tb:"versionReady"},"*"),e=>{document.getElementById("main").textContent="Couldn't open the song: "+e.message});
else{lockStart();
load().then(()=>{const n=QS.get("arr");if(n&&tab==="arrange"){arrInit();const i=allArrs().findIndex(a=>a.name===n);if(i>=0){arrSel=i;draw()}}})}
