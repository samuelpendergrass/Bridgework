// ---- Español: one Español slide beside each English chunk, on the same timing --------------
// Kept in S.text.spanish = {source, slides: {"<lyric section>": [{en, es, state, by, at, split}]}} (spanish_lyrics.py).
// Published versions come first (CCLI covers translating only when there's none); Translate fills empty slides only.
let esTrans=false,esLoad=null,esJob=null,esMsg="",esWarn=false;
const esNorm=t=>(t||"").toLowerCase().replace(/[^\p{L}\p{N}]+/gu," ").trim();
function esSp(){return S.text.spanish=S.text.spanish&&typeof S.text.spanish==="object"?S.text.spanish:{slides:{}}}
function esSections(order){const out=[];order.forEach(b=>{out.push({name:b.name,b,en:b.slides[DEF]||[]});
 ((S.text.alternates||{})[b.name]||[]).forEach(a=>out.push({name:b.name+" · "+a.name,b,alt:a.name,en:(a.slides||[]).map(x=>x.text||"")}))});return out}
// the saved list put back beside the English it was written for (slides added, removed or moved since)
function esList(name,en){const sp=esSp(),old=sp.slides[name]||[];
 if(old.length===en.length&&old.every((e,i)=>esNorm(e.en)===esNorm(en[i])))return old;
 const used=new Set(),out=en.map(t=>{const k=old.findIndex((e,j)=>!used.has(j)&&esNorm(e.en)===esNorm(t));if(k<0)return {en:t,es:""};used.add(k);return Object.assign({},old[k],{en:t})});
 out.forEach((e,i)=>{if(!e.es&&old[i]&&!used.has(i)&&old[i].es&&!en.some(t=>esNorm(t)===esNorm(old[i].en))){out[i]=Object.assign({},old[i],{en:en[i]});used.add(i)}});
 if(out.some(e=>e.es))sp.slides[name]=out;else delete sp.slides[name];return out}
// ---- the Español layout: a section's Spanish slides, made of whole chunks' Spanish or typed by hand ----
// Until someone groups, rewords or retaps them they are made fresh from the translation (and the song's default layout) every time, and
// aren't saved: only a section that was changed by hand keeps its Español slides.
const esSeen={},esCache={};
const esJoin=p=>p.length&&p.every(x=>x)?p.join("\n"):"";
function esDerive(b,lines){const dl=defaultLayout(),def=b.slides[DEF]||[];if(dl===DEF||!(b.slides[dl]||[]).length)return lines.slice();
 const st=chunkMatches(b,dl);return st.map((j,n)=>{if(j<0)return "";const nx=st.slice(n+1).find(x=>x>=0),end=nx==null?def.length:nx,idx=[];
  for(let i=j;i<end;i++)if((def[i]||"").trim())idx.push(i);return esJoin(idx.map(i=>lines[i]))})}
function esSync(b){const cur=esLinesAll(b),old=esSeen[b.name]||cur;esSeen[b.name]=cur;const sl=b.slides[ES];
 if(!sl||(JSON.stringify(sl)===esCache[b.name]&&!ownHas(b,ES))){b.slides[ES]=esDerive(b,cur);esCache[b.name]=JSON.stringify(b.slides[ES]);return}   // not changed by hand: follows the words
 if(old.length!==cur.length||old.every((x,i)=>x===cur[i]))return;
 const idx=(b.slides[DEF]||[]).map((t,i)=>t.trim()?i:-1).filter(i=>i>=0),runs=runsOf(idx.map(i=>old[i]),sl,true);
 if(!runs)return;const oi=slideIdx(b,ES);runs.forEach((r,n)=>{sl[oi[n]]=esJoin(r.map(j=>cur[idx[j]]))})}                  // whole chunks: they take the new words; reworded ones stay
function esEnsure(){if(S.text)S.text.blocks.forEach(esSync)}
function esForget(b){delete b.slides[ES];delete esCache[b.name];Object.keys(taps).forEach(k=>{if(k[0]==="@"&&k.includes('"'+ES+'"')&&k.includes(JSON.stringify(b.name)))delete taps[k]})}
function esStrip(){if(S.text)S.text.blocks.forEach(b=>{if(b.slides[ES]&&JSON.stringify(b.slides[ES])===esCache[b.name]&&!ownHas(b,ES))delete b.slides[ES]})}
function esCounts(order){const c={slides:0,filled:0,published:0,translated:0,checked:0,split:0};
 esSections(order).forEach(s=>{const L=esList(s.name,s.en);s.en.forEach((t,i)=>{if(!t.trim())return;c.slides++;const e=L[i]||{};if(e.es){c.filled++;c[e.state||"translated"]++;if(e.split)c.split++}})});return c}
function esSet(name,en,i,v){const sp=esSp();let L=esList(name,en);if(!sp.slides[name]){L=en.map(t=>({en:t,es:""}));sp.slides[name]=L}
 const e=L[i],was=e.es;e.es=v.replace(/\s+/g," ").trim();delete e.split;
 if(!e.es){delete e.state;delete e.by;delete e.at}else if(!was||e.state==="checked"&&was!==e.es){e.state=e.state==="published"&&was?"published":"translated";delete e.by;delete e.at}
 mark()}
const ES_CHIP={published:["Published","var(--green-bg2)","var(--green2)","From the published Español version"],translated:["Translated","var(--tint1)","var(--blue3)","Not checked by someone who speaks Español yet. Click once someone has checked it."],
 checked:["Checked","var(--green-bg2)","var(--green2)",""],split:["Check split","var(--attn-bg2)","var(--attn-soft)","Lines were joined or split to fit the English slides. Click when it reads right."]};
function esChip(name,en,i){const L=esList(name,en),e=L[i]||{};if(!e.es)return $("span",{class:"eschip none",text:"Empty"});
 const k=e.split?"split":e.state||"translated",[label,bg,fg,tip]=ES_CHIP[k];
 const t=k==="checked"?("Checked"+(e.by?" by "+e.by:"")+(e.at?" on "+e.at:"")+". Click to mark it not checked."):tip;
 return $("button",{class:"eschip",style:`background:${bg};color:${fg}`,title:t,onclick:()=>{
  if(k==="split")delete e.split;else if(k==="translated"){e.state="checked";e.at=new Date().toLocaleDateString("en-CA")}else if(k==="checked"){e.state="translated";delete e.by;delete e.at}else return;
  esSp().slides[name]=L;mark();draw()}},label)}
function esBox(s){const en=s.en;if(!en.some(t=>t.trim()))return null;const L=esList(s.name,en);
 const rows=$("div",{class:"esrows"},$("div",{class:"esrow eshead"},$("span",{text:"#"}),$("span",{text:"English (Default)"}),$("span",{text:"Español"}),$("span")));
 en.forEach((t,i)=>{if(!t.trim())return;const e=L[i]||{};
  rows.append($("div",{class:"esrow"+(e.split?" warn":"")},$("span",{class:"esn",text:String(i+1)}),$("span",{class:"esen",text:t.replace(/\n/g," / ")}),
   $("input",{class:"esin",lang:"es",value:e.es||"",placeholder:"No Español yet","aria-label":"Español for "+s.name+" slide "+(i+1),onchange:ev=>{esSet(s.name,en,i,ev.target.value);draw()}}),esChip(s.name,en,i)))});
 return $("div",{class:"section group"},$("div",{class:"shead"},$("span",{class:"dot",style:`background:${secColor(s.b.name)}`}),$("b",{text:s.name}),
  $("span",{style:"flex:1"}),$("small",{text:s.alt?"Alternate":""})),rows)}
function esStatusBar(order){const c=esCounts(order),src=(esSp().source||"");
 const kids=[];if(src)kids.push($("span",{class:"eschip",style:"background:var(--green-bg2);color:var(--green2)",text:"From "+src.replace(/^Published: /,"")}));
 kids.push($("span",{text:c.filled+" of "+c.slides+" slides have Español"}));
 if(c.translated)kids.push($("span",{class:"esamber",text:c.translated+" translated, not checked yet"}));
 if(c.split)kids.push($("span",{class:"esamber",text:c.split+" to check where lines were joined or split"}));
 if(esJob)kids.push($("span",{class:"esamber",text:esJob.msg||"Translating…"}));
 kids.push($("span",{style:"flex:1"}),$("span",{class:"lbl",text:"Every build adds an Español +LYRICS track"}));
 const out=[$("div",{class:"esstatus"},...kids)];if(esMsg)out.push($("div",{class:"notice"},$("span",{text:esMsg}),$("span",{style:"flex:1"}),$("button",{onclick:()=>{esMsg="";draw()}},"OK")));return out}
// Español import/export lives in the top Import and Export menus; each one shows the Español view so its result is seen
function esShow(){if(!S.text||rec)return false;tab="lyrics";ver=DEF;esTrans=true;sel=null;return true}
function esTransOpen(){if(!esShow())return;draw()}
function esLoadOpen(){if(!esShow())return;esLoad={mode:"paste",words:"",keep:true,meaning:!!S.spanish_engine};esWarn=false;esClip();draw()}
function esTranslateOpen(){if(!esShow())return;esWarn=true;esLoad=null;draw()}
function esReviewOpen(){if(!esShow())return;draw();esReview()}
function esCheckedOpen(){if(!esShow())return;draw();esChecked()}
async function esPost(url,body){const r=await fetch(url,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)});const j=await r.json().catch(()=>({}));if(!r.ok)throw new Error(j.error||("HTTP "+r.status));return j}
function esLoadCard(){const L=esLoad;const mode=(m,label)=>$("button",{class:L.mode===m?"on":"",onclick:()=>{L.mode=m;L.result=null;L.err="";if(m==="paste")esClip();if(m==="pc"&&!L.pc)esPcFind("");draw()}},label);
 const pick=(accept,fn)=>{const f=$("input",{type:"file",accept,style:"display:none",onchange:async ev=>{const file=ev.target.files[0];if(file)await fn(file)}});document.body.append(f);f.click();setTimeout(()=>f.remove(),60000)};
 const b64=async file=>{const buf=new Uint8Array(await file.arrayBuffer());let bin="";for(let i=0;i<buf.length;i+=32768)bin+=String.fromCharCode.apply(null,buf.subarray(i,i+32768));return btoa(bin)};
 const run=async body=>{L.busy=true;L.err="";L.prog="";L.last=body;draw();try{
   const meaning=!!(L.meaning&&S.spanish_engine),base=Object.assign({text:S.text,keep:L.keep,meaning},body);
   let r=await esPost("api/spanish/match",base);
   if(r.need){L.back=await esBack(r.need,L);r=await esPost("api/spanish/match",Object.assign({},base,{back:L.back}))}
   L.result=r}catch(e){L.err=e.message}L.busy=false;L.prog="";draw()};
 const busy=L.busy?{disabled:"true"}:{};
 const left=$("div",{class:"esleft"},$("div",{class:"seg"},mode("paste","Clipboard"),mode("txt","Text file"),mode("pdf","PDF"),mode("pc","Planning Center"),mode("pro","ProPresenter")));
 if(L.mode==="paste"){const ta=$("textarea",{class:"espaste",placeholder:"Paste the Español song with its section names (Verso 1, Coro, Puente…). SongSelect's lyrics copy straight in.",oninput:ev=>{L.words=ev.target.value}});ta.value=L.words||"";
  left.append(ta,$("button",Object.assign({class:"primary",onclick:()=>run({words:L.words,name:"pasted words"})},busy),"Line them up"))}
 else if(L.mode==="pc"){const q=$("input",{class:"esin",placeholder:"Español title, if it's its own song in Planning Center",value:L.q||"",oninput:ev=>{L.q=ev.target.value},onkeydown:ev=>{if(ev.key==="Enter")esPcFind(L.q)}});
  left.append($("div",{class:"esq"},q,$("button",{onclick:()=>esPcFind(L.q)},"Search")),$("p",{class:"hint",text:L.pcMsg||"Arrangements of this song (a Español arrangement shows here), or search for the Español title."}));
  (L.pc||[]).forEach(a=>left.append($("button",Object.assign({class:"espc",onclick:()=>run({pc:{song_id:a.song_id,id:a.id},name:"Planning Center: "+a.song+" / "+a.name})},busy),
   $("b",{text:a.song+" · "+a.name}),$("small",{text:a.lines+" lines"+(a.sections&&a.sections.length?" · "+a.sections.slice(0,6).join(", "):"")}))))}
 else{const what={txt:[".txt,.text","Choose a text file"],pdf:[".pdf","Choose a PDF (SongSelect's lyrics or chord sheet)"],pro:[".pro","Choose a ProPresenter file"]}[L.mode];
  left.append($("button",Object.assign({class:"primary",onclick:()=>pick(what[0],async file=>{
   if(L.mode==="pdf")run({pdf:await b64(file),name:file.name});else if(L.mode==="pro")run({data:await b64(file),name:file.name});else run({words:await file.text(),name:file.name})})},busy),what[1]))}
 const right=$("div",{class:"esright"},$("span",{class:"lbl",text:"How it lines up with the English"}));
 if(L.err)right.append($("div",{class:"notice warn",text:L.err}));
 if(L.busy)right.append($("p",{class:"hint",text:L.prog||"Lining up…"}));
 if(L.result){L.result.rows.forEach(r=>right.append($("div",{class:"esmatch"+(/check|order/.test(r.what)?" warn":r.lines?"":" miss")},$("b",{text:r.es||"—"}),$("span",{text:"→"}),$("b",{text:r.en}),$("span",{text:r.what}))));
  if(L.result.unused.length)right.append($("p",{class:"hint",text:"Not used: "+L.result.unused.join(", ")}))}
 else if(!L.busy)right.append($("p",{class:"hint",text:"Sections pair by name (Verso → Verse, Coro → Chorus, Puente → Bridge). Then the Español words are spread over the English slides: each slide gets about its English share of the words, breaking at the end of an Español line where it can, else at punctuation. Slides that had to break inside an Español line, or join lines, are marked Check split. A section the Español song doesn't have stays empty."}));
 const keep=$("input",{type:"checkbox",onchange:ev=>{L.keep=ev.target.checked;L.result=null;draw()}});keep.checked=L.keep;
 const mean=$("input",{type:"checkbox",onchange:ev=>{L.meaning=ev.target.checked;L.result=null;draw()}});mean.checked=L.meaning&&!!S.spanish_engine;if(!S.spanish_engine)mean.disabled=true;
 return $("div",{class:"section esload"},$("div",{class:"shead"},$("b",{text:"Load published Español"}),$("span",{style:"flex:1"}),$("button",{onclick:()=>{esLoad=null;draw()}},"Cancel")),
  $("div",{class:"esgrid"},left,right),$("div",{class:"esfoot"},$("label",{},keep," Keep Español already typed"),
   $("label",{title:S.spanish_engine?"Puts each Español line into English on this Mac, and matches sections and slides by what they say, not by their names. It never comes back word for word, but it gets close. Takes a minute.":"Needs the translation model: install it in Settings › Lyrics."},mean," Match by meaning (needs the translation model)"),$("span",{style:"flex:1"}),
   $("button",Object.assign({class:"primary",onclick:()=>{S.text.spanish=L.result.spanish;esLoad=null;esMsg="Published Español loaded. Look over any slide marked Check split.";mark();draw()}},L.result?{}:{disabled:"true"}),"Use these")))}
// the Español lines put into English on this Mac, to match sections and slides by what they say
async function esBack(lines,L){const have=L.back||{},want=lines.filter(l=>!have[l]);if(!want.length)return have;
 L.prog="Reading the Español into English… 0 of "+want.length;draw();
 await esPost("api/spanish/translate",{lines:want,known:{},direction:"en"});
 for(;;){await new Promise(r=>setTimeout(r,800));const d=await esPost("api/spanish/progress",{});
  L.prog="Reading the Español into English… "+Math.min(d.done||0,want.length)+" of "+want.length;if(esLoad===L)draw();
  if(!d.running){if(d.error)throw new Error("The translation model stopped: "+d.error);const out=Object.assign({},have);want.forEach(l=>{if(d.spanish&&d.spanish[l])out[l]=d.spanish[l]});return out}}}
async function esClip(){if(!esLoad||esLoad.words)return;try{const t=await navigator.clipboard.readText();if(esLoad&&t&&t.trim()&&!esLoad.words){esLoad.words=t;draw()}}catch(e){}}
async function esPcFind(q){const L=esLoad;if(!L)return;L.pcMsg="Looking in Planning Center…";L.pc=[];draw();
 try{L.pc=await esPost("api/spanish/pc",{q:q||""});L.pcMsg=L.pc.length?"":"Nothing with that title in Planning Center."}catch(e){L.pcMsg=e.message}draw()}
async function esTranslate(){const order=esOrder(),want=[],known={};
 esSections(order).forEach(s=>{const L=esList(s.name,s.en);s.en.forEach((t,i)=>{if(!t.trim())return;const e=L[i]||{};if(e.es)known[t]=e.es;else if(!want.includes(t))want.push(t)})});
 if(!want.length){esMsg="Every slide already has Español.";draw();return}
 esJob={msg:"Translating "+want.length+" lines…"};draw();
 try{await esPost("api/spanish/translate",{lines:want,known})}catch(e){esJob=null;esMsg=e.message;draw();return}
 const poll=async()=>{let d;try{d=await esPost("api/spanish/progress",{})}catch(e){setTimeout(poll,2000);return}
  let n=0;esSections(esOrder()).forEach(s=>{const L=esList(s.name,s.en);s.en.forEach((t,i)=>{const es=d.spanish&&d.spanish[t];if(es&&t.trim()&&!(L[i]||{}).es){esSet(s.name,s.en,i,es);n++}})});
  esJob={msg:"Translating: "+(d.done||0)+" of "+(d.total||want.length)};
  if(d.running){if(tab==="lyrics"&&esTrans&&!(document.activeElement&&document.activeElement.classList.contains("esin")))draw();setTimeout(poll,1000);return}
  esJob=null;esMsg=d.error?"Translation stopped: "+d.error:"Translated. It's a machine translation of song words: have someone who speaks Español check it (Send for review).";draw()};
 setTimeout(poll,800)}
function esOrder(){const order=[];S.sections.forEach(s=>{const b=block(S.text.mapping[s.index]);if(b&&!order.includes(b))order.push(b)});S.text.blocks.forEach(b=>{if(!order.includes(b))order.push(b)});return order}
async function esReview(){try{const r=await esPost("api/spanish/review",{text:S.text});
 esMsg="Wrote “"+r.name+"” in the song's Bridgework folder. Send it to someone who speaks Español: they fix the Español column and put an x under OK for each line that's right. Then use Import lyrics › Checked Español sheet."}catch(e){esMsg=e.message}draw()}
function esChecked(){const f=$("input",{type:"file",accept:".csv,text/csv",style:"display:none",onchange:async ev=>{const file=ev.target.files[0];if(!file)return;
  const by=await named("Who checked it?",localStorage.getItem("esCheckedBy")||"",{blank:true});if(by==null)return;if(by)localStorage.setItem("esCheckedBy",by);
  try{const r=await esPost("api/spanish/checked",{text:S.text,csv:await file.text(),by});S.text.spanish=r.spanish;mark();
   esMsg=r.checked+" slides marked checked"+(r.changed?", "+r.changed+" changed":"")+"."}catch(e){esMsg=e.message}draw()}});
 document.body.append(f);f.click();setTimeout(()=>f.remove(),60000)}
function esWarnCard(){return $("div",{class:"notice eswarn"},$("div",{},$("b",{text:"Translate only when there's no published Español version."}),
  $("p",{text:"CCLI's licence covers translating a song only when no published version exists, and the translation stays in your own services. Check SongSelect and MultiTracks first. If there is one, use Load published Español instead. Translated slides stay marked Translated until someone who speaks Español checks them."})),
 $("div",{class:"eswarnbtns"},$("button",{onclick:()=>{esWarn=false;draw()}},"Cancel"),$("button",{class:"primary",onclick:()=>{esWarn=false;esTranslate()}},"No published version: translate")))}
function esDraw(m,order){m.append(...esStatusBar(order));if(esWarn)m.append(esWarnCard());if(esLoad)m.append(esLoadCard());esSections(order).forEach(s=>{const x=esBox(s);if(x)m.append(x)})}
