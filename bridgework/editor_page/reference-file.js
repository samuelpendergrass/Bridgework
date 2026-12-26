async function detectRefTempo(){const f=refChoice().file;if(!f)return;const m=document.getElementById("tempomsg");if(m)m.textContent="Listening…";
 try{const b=await rawBuf("ref:"+f);await new Promise(r=>setTimeout(r,30));tempoOf[f]=roundTempo(detectTempo(b));drawStems()}catch(e){if(m)m.textContent="Couldn't listen to it: "+e.message}}
// stretch the file so its tempo T sits on the song's grid: its start stays where it is, and the song's end meets the file's
function warpToSong(T){const f=refChoice().file;if(!f||!(T>30))return;const end=S.sections.length?S.sections[S.sections.length-1].end:S.length,o=refAt(0);
 if(Math.abs(T-S.bpm)<0.02){setRef({marks:[],offset:o},true);return}
 setRef({marks:[[0,Math.round(o*1000)/1000],[end,Math.round((o+end*60/T)*1000)/1000]]},true)}
function songToTempo(T){if(!S.made||!(T>=30&&T<=240))return;if((refChoice().marks||[]).length)setRef({marks:[]});madeApply(F=>{F.bpm=Math.round(T*(F.denominator||4)/4*100)/100})}      // T is in quarter notes; an x/8 song's tempo is in eighths
function showKeyGuess(){const g=keyGuess[refChoice().file],e=document.getElementById("keyguess");if(e)e.textContent=g?(g.busy?"Listening for the key…":`Sounds like ${g.key} · ${g.sure}`):"";
 const t=document.getElementById("keytext");if(t)t.textContent=keyText();const sel=document.getElementById("refkey");if(sel)sel.value=refChoice().key||""}
async function guessKey(force){const rc=refChoice();if(!rc.file)return;
 const have=keyGuess[rc.file];if(have&&!force){if(have.key&&!rc.key){putRef({...rc,key:have.key});markSettings();drawStems();return}return showKeyGuess()}const f=rc.file;keyGuess[f]={busy:true};showKeyGuess();
 try{const b=await getBuf("ref:"+f);await new Promise(r=>setTimeout(r,30));const g=detectKey(b,S.key);keyGuess[f]=g;
  if(refChoice().file===f&&(force||!refChoice().key)){putRef({...refChoice(),key:g.key});markSettings();drawStems();return}}
 catch(e){keyGuess[f]=null}showKeyGuess()}
function refInfo(b){const i=document.getElementById("refinfo");if(!i)return;const rc=refChoice(),ext=(rc.file.split(".").pop()||"").toUpperCase();
 i.textContent=ext+" · "+clock(b.duration)}
function setRef(patch,redraw){const old=refChoice();let nx={...old,...patch};
 if("offset" in patch&&!("marks" in patch)&&(old.marks||[]).length){const d=(patch.offset||0)-refAt(0);nx.marks=refMarks().map(x=>[x[0],Math.round((x[1]+d)*1000)/1000])}
 if(nx.marks&&!nx.marks.length)delete nx.marks;
 if("marks" in patch||"offset" in patch)nx.offset=Math.round(refAt(0,(nx.marks||[]).map(x=>[+x[0],+x[1]]).sort((a,b)=>a[0]-b[0]),nx.offset)*1000)/1000;
 putRef(nx);if("marks" in patch||("offset" in patch&&(nx.marks||[]).length>=2)){dropRefBufs();redraw=true}markSettings();
 {const ts=document.getElementById("tstat-"+(LINE_T?LINE_T.id:"@ref"));if(ts)ts.textContent=lineStatus(refChoice())}
 if(redraw)drawStems();else{const o=document.getElementById("refoff");if(o)o.value=offBars();
  const t=document.getElementById("offtext");if(t)t.textContent=offText();drawRefRow();drawRefCanvases();
  if(soloPlay&&(solo==="ref"||solo==="refonly")){const args=soloArgs();stopSolo();playStems(...args)}}}
function offBars(){const o=refAt(0);return Math.round(o*S.bpm/60/(S.numerator||4)*100)/100}
function offText(){const b=offBars(),n=Math.abs(b),w=n+(n===1?" bar":" bars");return b>0?"Song starts "+w+" into your file":b<0?"Your file starts "+w+" into the song":"Song starts at the start of your file"}
async function uploadRef(file){if(!file)return;const st=document.getElementById("status");
 if(!/\.(wav|aiff?|mp3|m4a)$/i.test(file.name)){toast(file.name+" isn't a .wav, .aif or .mp3 file",true);return}
 const old=refChoice().file;if(old&&!(await sure(`Replace the reference with ${file.name}?\n\nA song has one reference track. `+(old.startsWith("Bridgework/Reference/")?`${old.split("/").pop()} goes to the Trash.`:`${old.split("/").pop()} stays in the song's folder but isn't used any more.`),"Replace",{danger:true})))return;
 if(old&&soloPlay&&(solo==="ref"||solo==="refonly")){stopSolo();solo=null}
 if(settingsDirty)await saveSettings();st.textContent="Copying "+file.name+" into the song's folder…";
 const r=await fetch("api/reference/upload?name="+encodeURIComponent(file.name),{method:"POST",body:file});const j=await r.json();
 if(!r.ok){st.textContent="";toast(j.error,true);return}if(old){delete bufP["ref:"+old];delete soloBuf["ref:"+old];delete keyGuess[old]}S=j;st.textContent=(old?"Replaced the reference with ":"Added ")+file.name;mapMsg="";drawStems();maybeFind();
 const nf=refChoice().file;if(nf&&/\.(mp3|m4a)$/i.test(nf))await convertRef(nf)}
// pick (or stop using) a file already in the song's folder, then reload so every tab sees it
async function useRef(f){if(soloPlay&&(solo==="ref"||solo==="refonly")){stopSolo();solo=null}
 S.settings.reference=f?{file:f,offset:0,in_set:IN_SET.test(f),key:null,name:"Reference"}:{};await saveSettings();
 S=await (await fetch("api/song")).json();mapMsg="";drawStems();if(f&&/\.(mp3|m4a)$/i.test(f))convertRef(f);else maybeFind()}
// the set's own MP3 track is the reference: copy it in, line it up at the song's start, and convert it to WAV
async function useSetMp3(){const b=document.getElementById("setmp3"),st=document.getElementById("status");if(b){b.disabled=true;b.textContent="Loading and converting…"}
 try{if(settingsDirty)await saveSettings();
  const r=await fetch("api/reference/from-set",{method:"POST",headers:{"Content-Type":"application/json"},body:"{}"});const j=await r.json();
  if(!r.ok){toast(j.error,true);if(b){b.disabled=false;b.textContent="Use it as the reference"}return}
  S=j.song;mapMsg="";drawStems();if(st)st.textContent=j.message;maybeFind()}
 catch(e){toast(e.message,true);if(b){b.disabled=false;b.textContent="Use it as the reference"}}}
async function deleteRef(f){const name=f.split("/").pop();
 if(!(await sure(`Delete ${name}?\n\nIt goes to the Trash, and this song stops using a reference until you add or pick another.`,"Delete",{danger:true})))return;
 if(soloPlay&&(solo==="ref"||solo==="refonly")){stopSolo();solo=null}
 if(settingsDirty)await saveSettings();
 const r=await fetch("api/reference/delete",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({file:f})});const j=await r.json();
 if(!r.ok){toast(j.error,true);return}delete bufP["ref:"+f];delete soloBuf["ref:"+f];delete keyGuess[f];S=j.song;drawStems();
 const st=document.getElementById("status");if(st)st.textContent=j.message}
