function mark(){dirty=true;const st=document.getElementById("status");if(st)st.textContent="Unsaved changes";histSoon();tellState()}
// ---- undo: snapshots of the lyrics page (slides, links, taps, stretches) ----
let hist=[],hpos=-1,histT=null;
function snap(){return JSON.stringify({text:S.text,taps,occ})}
function histReset(){clearTimeout(histT);histT=null;hist=[snap()];hpos=0;updUndo()}
function histPush(){clearTimeout(histT);histT=null;if(rec||!S||!S.text||!taps||hpos<0)return;const v=snap();if(hist[hpos]===v)return;
 hist=hist.slice(0,hpos+1);hist.push(v);if(hist.length>100)hist.shift();hpos=hist.length-1;updUndo()}
function histSoon(){if(rec)return;clearTimeout(histT);histT=setTimeout(histPush,400)}         // quick changes (typing, taps) count as one
function restore(v){const o=JSON.parse(v);S.text=o.text;taps=o.taps;occ=o.occ;sel=null;dirty=true;draw();
 const st=document.getElementById("status");if(st)st.textContent="Unsaved changes";updUndo()}
function undo(){if(rec)stopRecording();histPush();if(hpos<=0)return;hpos--;restore(hist[hpos])}
function redo(){if(hpos>=hist.length-1)return;hpos++;restore(hist[hpos])}
function updUndo(){const u=document.getElementById("undobtn"),r=document.getElementById("redobtn");if(u)u.disabled=hpos<=0&&!histT;if(r)r.disabled=hpos>=hist.length-1}
function focusTile(bname,i,pos){requestAnimationFrame(()=>{const t=document.querySelector(`.rows textarea[data-b="${CSS.escape(bname)}"][data-i="${i}"]`);if(t){t.focus();t.setSelectionRange(pos,pos);t.scrollIntoView({block:"nearest"})}})}
function editing(bname,i){document.querySelectorAll(".tile.editing").forEach(t=>t.classList.remove("editing"));
 document.querySelectorAll(`.tile[data-b="${CSS.escape(bname)}"][data-i="${i}"]`).forEach(t=>t.classList.add("editing"))}
function tile(b,i){const sl=b.slides[ver];
 const t=$("div",{class:"tile","data-b":b.name,"data-i":i,title:"Click to select (← / → moves it) · drag across slides to select several · double-click to edit",onclick:ev=>select(b,i,ev),
  onmousedown:ev=>{if(ev.button===0&&!ev.shiftKey&&!ev.metaKey&&!ev.ctrlKey){dragSel={b:b.name,i,v:ver};dragMoved=false;ev.preventDefault()}},ondblclick:()=>focusTile(b.name,i,(sl[i]||"").length)},
  $("span",{class:"n",text:i+1}),tileText(b,i));return t}
// a slide made of several chunks shows a thin line between them
function tileText(b,i){const sl=b.slides[ver],txt=$("div",{class:"txt",style:"white-space:pre-line",text:ruleText(sl[i])});
 if(!isCustom(ver))return txt;const runs=chunkRuns(b,ver),n=runs?slideIdx(b,ver).indexOf(i):-1;
 if(!runs||n<0||runs[n].length<2)return txt;const ch=chunkList(b,ver);txt.textContent="";txt.classList.add("multi");
 runs[n].forEach((j,k)=>txt.append($("div",{class:"tchunk"+(k?" cdiv":""),text:ruleText(ch[j])})));return txt}
// the export rules (Text rules menu), shown on the slide tiles; the text boxes keep what was typed
function ruleText(t){const R=S.lyric_rules||{};t=t||"";if(!R.comma_break&&!R.strip)return t;
 if(R.strip)t=t.split("\n").map(l=>[...l].filter(c=>!R.strip.includes(c)).join("").replace(/[ \t]{2,}/g," ").trim()).join("\n");
 if(R.comma_break&&!t.includes("\n")&&t.split(",").length===2){const [a,b]=t.split(",");if(a.trim()&&b.trim())t=a.replace(/\s+$/,"")+"\n"+b.replace(/^\s+/,"")}return t}
function editorRow(b,i){const sl=b.slides[ver];
 const ta=$("textarea",{"data-b":b.name,"data-i":i,rows:1,value:ruleText(sl[i]),spellcheck:"false"});    // as it will export; what was typed while you edit
 const fit=()=>{ta.style.height="auto";ta.style.height=ta.scrollHeight+"px"};requestAnimationFrame(fit);
 ta.onfocus=()=>{if(ta.value!==sl[i]){ta.value=sl[i];fit()}editing(b.name,i)};
 ta.onblur=()=>{document.querySelectorAll(".tile.editing").forEach(t=>t.classList.remove("editing"));const r=ruleText(sl[i]);if(ta.value!==r){ta.value=r;fit()}};
 ta.oninput=()=>{fit();sl[i]=ta.value;
  mark();
  document.querySelectorAll(`.tile[data-b="${CSS.escape(b.name)}"][data-i="${i}"] .txt`).forEach(o=>o.textContent=ruleText(ta.value))};
 ta.onkeydown=e=>{
  if(e.key==="Enter"&&e.altKey){e.preventDefault();const p=ta.selectionStart,a=ta.value.slice(0,p).replace(/\s+$/,""),c=ta.value.slice(p).replace(/^\s+/,"");
   const idx=k=>k,o0=sl.map((_,k)=>k);editSlides(b,[...sl.slice(0,i),a,c,...sl.slice(i+1)],[...o0.slice(0,i),i,-1,...o0.slice(i+1)],[...o0.slice(0,i),i,i,...o0.slice(i+1)]);storeTaps();mark();draw();focusTile(b.name,i+1,0);return}
  if(e.key==="Backspace"&&ta.selectionStart===0&&ta.selectionEnd===0&&i>0){e.preventDefault();const prev=sl[i-1],cur=sl[i];
   const joined=cur?(prev?prev+sep()+cur:cur):prev,o0=sl.map((_,k)=>k);editSlides(b,[...sl.slice(0,i-1),joined,...sl.slice(i+1)],[...o0.slice(0,i-1),i-1,...o0.slice(i+1)]);storeTaps();mark();draw();focusTile(b.name,i-1,cur&&prev?prev.length+1:prev.length);return}
  if(e.key==="Backspace"&&i===0&&!ta.value&&sl.length>1){e.preventDefault();const o0=sl.map((_,k)=>k);editSlides(b,sl.slice(1),o0.slice(1));storeTaps();mark();draw();focusTile(b.name,0,0);return}
  if(e.key==="ArrowDown"&&ta.selectionStart===ta.value.length){const n=document.querySelectorAll(".rows textarea"),k=[...n].indexOf(ta);if(n[k+1]){e.preventDefault();n[k+1].focus()}}
  if(e.key==="ArrowUp"&&ta.selectionStart===0){const n=document.querySelectorAll(".rows textarea"),k=[...n].indexOf(ta);if(k>0){e.preventDefault();n[k-1].focus()}}};
 const badge=$("input",{class:"t",type:"text",size:6,placeholder:"—","aria-label":"Bar where this slide shows",title:(ver===DEF?"When this slide shows (bar.beat).":"When this slide shows (follows the chunks).")+" Click to select it (← / → moves it), or type a bar like 5 or 5.3 and press Return.",
  onclick:ev=>select(b,i,ev),onkeydown:ev=>{if(ev.key==="Enter"){ev.preventDefault();ev.target.blur()}else if(ev.key==="Escape"){ev.target.dataset.skip="1";ev.target.blur()}ev.stopPropagation()},
  onblur:ev=>{const el=ev.target;if(el.dataset.skip){delete el.dataset.skip;refreshTaps();return}const x=parseBar(el.value);if(x!=null&&!(blockTimes(b,ver)[i]===x))setCueAt(b,i,x);else refreshTaps()}});
 const cut=i>0?$("button",{class:"cut",title:"Start a new lyric section with this slide (and the ones after it)",onclick:()=>splitAt(b,i)},"✂"):
  $("button",{class:"cut",title:"Join these slides onto the end of the lyric section above",onclick:()=>joinUp(b)},"⤒");
 const send=$("select",{class:"send",title:"Send this slide, and the ones after it, to another lyric section",onchange:e=>{const v=e.target.value;e.target.value="";
   if(v==="__new")splitAt(b,i);else if(v)sendTo(b,i,block(v))}},
  $("option",{value:"",text:"Send to…"}),...S.text.blocks.filter(x=>x!==b).map(x=>$("option",{value:x.name,text:x.name})),$("option",{value:"__new",text:"New section…"}));
 return $("div",{class:"r","data-b":b.name,"data-i":i},badge,ta,...(isCustom(ver)?[]:[send,cut]))}      // cutting a lyric section is for the Default chunks
// ---- chunk slides: in a made layout a slide is a run of Default chunks, kept in the song's order ----
// the words each chunk (Default slide) has in layout v: its own, or the Spanish for it in Español
const esLinesAll=b=>{const en=b.slides[DEF]||[],L=esList(b.name,en);return en.map((t,i)=>t.trim()?((L[i]||{}).es||"").trim():"")};
const chunkLines=(b,v)=>v===ES?esLinesAll(b):(b.slides[DEF]||[]);
const chunkList=(b,v=ver)=>v===ES?(b.slides[DEF]||[]).map((t,i)=>t.trim()?esLinesAll(b)[i]:null).filter(x=>x!==null):(b.slides[DEF]||[]).filter(t=>t.trim());
// the slides of layout v as runs of chunk numbers, or null when a slide isn't made of whole chunks in order (reworded, or out of order)
function runsOf(ch,slides,tail){const sl=(slides||[]).map((t,i)=>({t,i})).filter(x=>x.t.trim()),runs=[];let k=0;
 for(const x of sl){const want=norm(x.t);const acc=[];let found=false;
  for(let j=k;j<ch.length;j++){acc.push(j);if(norm(acc.map(n=>ch[n]).join("\n"))===want){found=true;k=j+1;break}}
  if(!found)return null;runs.push(acc)}
 if(tail&&runs.length)while(k<ch.length&&!(ch[k]||"").trim())runs[runs.length-1].push(k++);       // chunks with no Español yet at the end ride along
 return k===ch.length?runs:null}
function chunkRuns(b,v){return runsOf(chunkList(b,v),b.slides[v],v===ES)}
const slideIdx=(b,v)=>(b.slides[v]||[]).map((t,i)=>t.trim()?i:-1).filter(i=>i>=0);
// rewrite the layout from runs; a slide's own cues stay with the chunk it starts at
function setRuns(b,v,runs){const ch=chunkList(b,v),old=chunkRuns(b,v)||[],oi=slideIdx(b,v),by={};
 old.forEach((r,n)=>{const x=taps[ownKey(v,b,oi[n])];if(x!=null)by[r[0]]=x});
 (b.slides[v]||[]).forEach((_,i)=>delete taps[ownKey(v,b,i)]);
 b.slides[v]=runs.map(r=>r.map(j=>ch[j]).join("\n"));
 runs.forEach((r,n)=>{if(by[r[0]]!=null)taps[ownKey(v,b,n)]=by[r[0]]});
 storeTaps();mark();draw()}
// slides are runs of chunks; a run starts where a slide starts. Dragging a chunk onto another makes one slide of everything from the
// one to the other (the chunks between join in, the slides they cut through keep what is left over); dropping a chunk on
// the empty space sets it apart as a slide of its own.
const runsFromStarts=(starts,n)=>{const st=[...starts].filter(x=>x>=0&&x<n).sort((a,b)=>a-b);if(st[0]!==0)st.unshift(0);
 return st.map((x,k)=>Array.from({length:(k+1<st.length?st[k+1]:n)-x},(_,i)=>x+i))};
function groupChunks(b,v,a,c){const runs=chunkRuns(b,v);if(!runs||a===c)return;const n=chunkList(b,v).length,st=new Set(runs.map(r=>r[0])),ra=runs.find(r=>r.includes(a)),rc=runs.find(r=>r.includes(c));
 if(!ra||!rc||ra===rc)return;
 // the dragged chunk leaves its slide (the others stay together) and joins the slide it was dropped on, with any chunks in between
 const lo=a<c?a:rc[0],hi=a<c?rc[rc.length-1]:a;
 histPush();[...st].forEach(x=>{if(x>lo&&x<=hi)st.delete(x)});st.add(lo);if(hi+1<n)st.add(hi+1);setRuns(b,v,runsFromStarts(st,n))}
// pulled out: the slide splits where the chunk was (the first chunk of a slide just comes off by itself)
function setChunkApart(b,v,c){const runs=chunkRuns(b,v);if(!runs)return;const run=runs.find(r=>r.includes(c));if(!run||run.length<2)return;
 const n=chunkList(b,v).length,st=new Set(runs.map(r=>r[0]));histPush();st.add(c);if(c===run[0]&&c+1<n)st.add(c+1);setRuns(b,v,runsFromStarts(st,n))}
let dragChunk=null;
function endChunkDrag(){dragChunk=null;document.querySelectorAll(".chunk.dragging").forEach(x=>x.classList.remove("dragging"));
 document.querySelectorAll(".chunk.dropok,.rows.apart").forEach(x=>x.classList.remove("dropok","apart"));
 try{getSelection().removeAllRanges()}catch(e){}}
document.addEventListener("dragend",endChunkDrag);document.addEventListener("drop",()=>setTimeout(endChunkDrag,0));
// the slide viewer for a made layout: one tile per chunk, with a frame around the chunks that are one slide
// the words of a slide shrink to fit its box
function fitChunkTile(fr){const st=fr.querySelector(".cstack");if(!st)return;let f=14;fr.style.setProperty("--cf",f+"px");
 while(f>6.5&&(st.scrollHeight>fr.clientHeight-26||st.scrollWidth>fr.clientWidth-14)){f-=0.5;fr.style.setProperty("--cf",f+"px")}}
function chunkTiles(b,v,runs){const ch=chunkList(b,v),idx=slideIdx(b,v),box=$("div",{class:"tiles chunktiles","data-tb":b.name,"data-v":""});
 runs.forEach((run,s)=>{const fr=$("div",{class:"tile cslide"+(run.length>1?" multi":""),"data-b":b.name,"data-i":idx[s],style:`width:${Math.min(170+45*(run.length-1),340)}px`,title:"Click to select this slide (← / → moves it)",onclick:ev=>select(b,idx[s],ev)},
   $("span",{class:"n",text:s+1}),$("div",{class:"cstack"},...run.map(j=>{const el=$("div",{class:"chunk",draggable:"true","data-j":j,style:`--c:${secColor(b.name)}`,
    title:"Drag onto another chunk to join its slide; drop on empty space to pull it out of its slide"},$("span",{class:"ctx",text:ruleText(ch[j])}));
   el.ondragstart=e=>{dragChunk={b,v,j};el.classList.add("dragging");e.dataTransfer.effectAllowed="move";try{e.dataTransfer.setData("text/plain",ch[j])}catch(x){}};
   el.ondragend=endChunkDrag;
   el.ondragover=e=>{if(!dragChunk||dragChunk.b!==b||dragChunk.v!==v||dragChunk.j===j)return;e.preventDefault();e.stopPropagation();e.dataTransfer.dropEffect="move";el.classList.add("dropok")};
   el.ondragleave=()=>el.classList.remove("dropok");
   el.ondrop=e=>{e.preventDefault();e.stopPropagation();const d=dragChunk;endChunkDrag();if(!d||d.b!==b||d.v!==v||d.j===j)return;
    setTimeout(()=>groupChunks(b,v,d.j,j),0)};      // after the drag has ended: redrawing inside the drop leaves the drag picture behind
   return el})));
  box.append(fr)});
 requestAnimationFrame(()=>box.querySelectorAll(".cslide").forEach(fitChunkTile));
 box.ondragover=e=>{if(!dragChunk||dragChunk.b!==b||dragChunk.v!==v)return;e.preventDefault();e.dataTransfer.dropEffect="move";box.classList.add("apart")};
 box.ondragleave=e=>{if(!box.contains(e.relatedTarget))box.classList.remove("apart")};
 box.ondrop=e=>{e.preventDefault();const d=dragChunk;endChunkDrag();if(!d||d.b!==b||d.v!==v)return;setTimeout(()=>setChunkApart(b,v,d.j),0)};
 return box}
// beside it, one row a slide: when it shows, and its words as one slide
function chunkRows(b,v,runs){const idx=slideIdx(b,v),rows=$("div",{class:"rows"});
 runs.forEach((run,s)=>rows.append(editorRow(b,idx[s])));       // the words are always text you can edit: ⌥ Return splits a slide wherever the cursor is
 rows.append($("div",{class:"chunkhint",text:(v===ES?"In the slide viewer, every box is the Español for one chunk (Default slide) and a frame is one slide.":"In the slide viewer, every box is a chunk of the Default and a frame is one slide.")+" Drag a chunk onto another to join that slide (it leaves the one it was on). Drop a chunk on empty space to pull it out: the slide splits there. The words on the right are always editable: put the cursor where a slide should split and press ⌥ Return."}));
 return rows}
function groupBox(b,used){b.slides[ver]=b.slides[ver]||(isCustom(ver)?[...(b.slides[DEF]||[])]:[]);const sl=b.slides[ver];
 const cruns=isCustom(ver)?chunkRuns(b,ver):null;
 const tiles=cruns?chunkTiles(b,ver,cruns):$("div",{class:"tiles","data-tb":b.name,"data-v":""});
 if(!cruns){sl.forEach((_,i)=>tiles.append(tile(b,i)));if(!sl.length)tiles.append($("div",{class:"none",text:"No slides"}))}

 const rows=cruns?chunkRows(b,ver,cruns):$("div",{class:"rows"});
 if(!cruns){sl.forEach((_,i)=>rows.append(editorRow(b,i)));
  rows.append($("button",{class:"addrow",onclick:()=>{sl.push("");mark();draw();focusTile(b.name,sl.length-1,0)}},"+ slide"))}
 const name=$("input",{class:"gname",value:b.name,style:`width:${Math.max(6,b.name.length*1.25+1)}ch`,oninput:e=>{e.target.style.width=Math.max(6,e.target.value.length*1.25+1)+"ch"},onchange:e=>{const old=b.name,n=e.target.value.trim();if(!n||block(n)){e.target.value=old;return}
  for(const k in taps)if(k.startsWith(old+":")){taps[n+k.slice(old.length)]=taps[k];delete taps[k]}
  const ex=(S.text.timing||{}).extend||{};if(ex[old]!=null){ex[n]=ex[old];delete ex[old]}if(occ[old]!=null){occ[n]=occ[old];delete occ[old]}
  const AL=S.text.alternates||{};if(AL[old]){AL[n]=AL[old];delete AL[old]}if(altTab[old]!==undefined){altTab[n]=altTab[old];delete altTab[old]}
  b.name=n;for(const k in S.text.mapping)if(S.text.mapping[k]===old)S.text.mapping[k]=n;storeTaps();mark();draw()}});
 const core=coreList().includes(b),o=occurrences(b),lead=core&&leader(b),cand=core&&!lead&&leader(b,true);
 const where=!core?$("small",{text:used?"no lyrics on Default yet":"not matched to a section yet",title:used?"":"Not matched to a section yet. Select a section below to link these lyrics."}):
  o.length>1&&!lead?$("select",{class:"occ",title:"Which time through the song to tap along with",onchange:ev=>{
    const old=occOf(b);occ[b.name]=+ev.target.value;const nu=occOf(b);
    tapEntries().filter(x=>x.b===b).forEach(x=>{if(taps[x.key]!=null)taps[x.key]+=nu.start-old.start});
    shiftOwn(b,nu.start-old.start);storeTaps();mark();
    const el=document.querySelector(`.slidebar[data-b="${CSS.escape(b.name)}"]`);if(el)el.replaceWith(slideBar(b));refreshTaps()}},
    ...o.map((s,j)=>{const op=$("option",{value:j,text:`at bar ${Math.round(s.bar*100)/100}`});if(j===(occ[b.name]||0))op.selected=true;return op})):
  $("small",{text:"at bar "+Math.round(o[0].bar*100)/100});
 const tapUI=core&&!lead&&!isCustom(ver),open=secOpen(b.name),linked=S.sections.some(s=>S.text.mapping[s.index]===b.name);
 return $("div",{class:"section group"+(used?"":" unused")+(open?" ready":" collapsed"),"data-sec":b.name,onmouseenter:()=>{hoverPanel=b.name}},
  $("div",{class:"shead",title:open?"":"Click to open this section",onclick:e=>{if(e.target.closest("button,input,select,textarea,a,.smap,.menu"))return;setSecOpen(b.name,!secOpen(b.name))}},
   $("button",{class:"chev",title:"Open or close this section","aria-expanded":String(open),onclick:()=>setSecOpen(b.name,!secOpen(b.name))},$("span",{class:"cv",text:"▶"})),
   $("span",{class:"dot",style:`background:${secColor(b.name)}`}),
   core?$("button",{class:"sbtn play secplay2","data-b":b.name,title:"Play this section from a bar before it, with its slides, to check the timing",onclick:()=>playPanel(b)},"▶"):"",name,
   core?$("span",{class:"tdone","data-b":b.name}):"",core?$("span",{class:"nowat"}):"",...(core&&isCustom(ver)?layoutTiming(b):[]),
   tapUI?$("button",{class:"sbtn",title:"Clear this section's taps and length change",onclick:()=>resetBlock(b)},"Reset"):"",
   $("span",{class:"hx"},where,$("small",{text:o.length>1?`used ${o.length}× in the song`:""})),
   $("span",{class:"mini"},$("span",{class:"lbl",text:"Plays at"}),songMap(b),linked?"":$("span",{class:"lbl",text:"nowhere yet"})),
   $("span",{class:"hx"},$("span",{style:"flex:1"}),
   core&&lead?$("span",{class:"follows",title:"Its lyrics are mostly the same as "+lead.name+"’s, so it uses that timing (moved to its own time through)"},"Timing follows "+lead.name):"",
   core&&lead?$("button",{class:"sbtn",title:"Tap this section on its own",onclick:()=>{histPush();separate().push(b.name);storeTaps();mark();draw()}},"Time separately"):"",
   core&&!lead&&cand?$("button",{class:"sbtn",title:"Use "+cand.name+"’s timing instead of its own taps",onclick:()=>{histPush();S.text.timing.separate=separate().filter(n=>n!==b.name);storeTaps();mark();draw()}},"Use "+cand.name+"’s timing"):"",
   core?selBar(b):"",
   tapUI?$("button",{class:"sbtn",title:"Move every slide in this section earlier by the snap distance",onclick:()=>shiftAll(b,-1)},"←"):"",
   tapUI?$("button",{class:"sbtn",title:"Move every slide in this section later by the snap distance",onclick:()=>shiftAll(b,1)},"→"):"",
   tapUI?$("button",{class:"sbtn",title:"Space this section's slides evenly on downbeats",onclick:()=>autofill(b)},"Autofill"):"",
   tapUI?$("button",{class:"sbtn",title:"Each slide that isn't tapped yet comes 1 bar after the one before it (start by tapping the first)",onclick:()=>autoStep(b,1)},"Auto 1 bar"):"",
   tapUI?$("button",{class:"sbtn",title:"Each slide that isn't tapped yet comes 2 bars after the one before it (start by tapping the first)",onclick:()=>autoStep(b,2)},"Auto 2 bar"):"",
   tapUI?$("button",{class:"sbtn",title:"Each slide that isn't tapped yet comes 4 bars after the one before it (start by tapping the first)",onclick:()=>autoStep(b,4)},"Auto 4 bar"):"",
   tapUI?$("button",{class:"sbtn recbtn","data-b":b.name,onclick:()=>{stopRecording();recordSection(b)}},"● Record"):"",
   core&&!alts(b).length?altAdd(b):"",
   ),moreMenu(b)),
  $("div",{class:"sbody"},$("div",{class:"sinner"},
  core?altStrip(b):"",
  ...(altTab[b.name]&&curAlt(b)?[linkRow(b),$("div",{class:"pair wide"},altTiles(b),altRows(b)),core?slideBar(b):""]:
   [linkRow(b),$("div",{class:"pair"+(core&&alts(b).length?" wide":"")},tiles,rows),core?slideBar(b):""]))))}
// ---- open / closed lyric sections: closed shows one bar (dot, play, name, tapped, where it plays) ----
// Every section starts closed. Recording opens the section it's recording and closes the one it opened before.
let openSecs=new Set(),recOpened=new Set(),recOpenName=null;
const secOpen=n=>openSecs.has(n)||recOpened.has(n);
function setSecOpen(n,on,auto){if(!auto){recOpened.delete(n);if(on)openSecs.add(n);else openSecs.delete(n)}
 else if(on)recOpened.add(n);else recOpened.delete(n);
 const c=secCard(n);if(!c)return;const open=secOpen(n);if(auto)c.dataset.anim=Date.now();if(c.classList.contains("collapsed")!==open)return updOpenAll();
 c.classList.remove("ready");c.classList.toggle("collapsed",!open);
 const ch=c.querySelector(".shead .chev");if(ch)ch.setAttribute("aria-expanded",String(open));c.querySelector(".shead").title=open?"":"Click to open this section";
 if(open){const body=c.querySelector(".sbody"),done=()=>{if(secOpen(n))c.classList.add("ready")};
  body.addEventListener("transitionend",e=>{if(e.target===body)done()},{once:true});setTimeout(done,400)}
 updOpenAll()}
function setAllOpen(on){recOpened.clear();document.querySelectorAll(".section.group[data-sec]").forEach(c=>setSecOpen(c.dataset.sec,on))}
function updOpenAll(){const b=document.getElementById("openall");if(!b)return;const any=[...document.querySelectorAll(".section.group[data-sec]")].some(c=>!c.classList.contains("collapsed"));
 b.textContent=any?"Close all":"Open all";b.dataset.on=any?"1":""}
// recording opens the section being recorded; it stays open when recording stops
// When playback should move to a lyric section's card: LEAD beats before its first tap (lyrics often come in before the section starts).
const FOLLOW_LEAD=2;
function followWant(beats){const core=coreList();let want=null,at=-Infinity;
 for(const x of S.sections){const b=block(S.text.mapping[x.index]);if(!b||!core.includes(b)||runOf(x,b)[0]<x.start-1e-6)continue;      // same lyrics straight on: not a new start
  const ts=blockTimes(b,DEF).filter(t=>t!=null),first=ts.length?anchor(x,b)+(Math.min(...ts)-occOf(b).start):x.start,t=first-FOLLOW_LEAD;
  if(t<=beats+1e-6&&t>=at){at=t;want=b.name}}
 return want}
// keep the card that's taking over at a steady place on screen while the one before it closes and it opens
let followTok=0,followUntil=0;
function followCard(name){const tok=++followTok,m=document.getElementById("main"),t0=performance.now();followUntil=t0+700;
 if(/^(TEXTAREA|INPUT)$/.test((document.activeElement||{}).tagName||""))return;
 const step=now=>{if(tok!==followTok)return;const c=secCard(name);if(!c)return;
  const band=document.querySelector(".band"),top=(band?band.getBoundingClientRect().bottom:m.getBoundingClientRect().top)+12,d=c.getBoundingClientRect().top-top;
  if(Math.abs(d)>1)m.scrollTop+=d*0.22;
  if(now-t0<650||Math.abs(d)>2)requestAnimationFrame(step)};
 requestAnimationFrame(step)}
document.addEventListener("wheel",()=>{followTok++},{passive:true});document.addEventListener("touchmove",()=>{followTok++},{passive:true});
// recording opens the section being recorded, and playing follows the section it's in; each hands over to the next at one pace
function syncRecOpen(){let want=rec&&rec.b?rec.b.name:null;
 if(!want&&(playing||starting)&&!rec){if(panelPlay&&block(panelPlay))want=panelPlay;else if(playing)want=followWant(beatsNow())}      // playing: follow the lyrics
 if(want===recOpenName||(!want&&(playing||starting)&&!rec))return;const prev=recOpenName;recOpenName=want;
 if(!want)return;if(prev&&prev!==want&&recOpened.has(prev))setSecOpen(prev,false,true);
 if(!secOpen(want))setSecOpen(want,true,true);
 if(rec||playing||starting)followCard(want)}
