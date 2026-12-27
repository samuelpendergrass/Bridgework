// ---- made layouts: add, rename, chunks per slide, back to Default, delete (every lyric section carries each one) ----
function addLayout(){if(rec)return;histPush();let n=1;while(customNames().includes("Layout "+n)||BASE_LAYOUTS.includes("Layout "+n))n++;
 const name="Layout "+n;S.text.blocks.forEach(b=>b.slides[name]=[...(b.slides[DEF]||[])]);ver=name;esTrans=false;sel=null;mark();draw()}
// a made layout, one section: it follows the chunks' timing, or keeps cues of its own (needed when its slides don't start at chunks)
function layoutTiming(b){const v=ver,own=ownHas(b,v),al=layoutAligned(b,v),out=[],runs=chunkRuns(b,v);
 const wordBtn=!runs?$("button",{class:"sbtn",title:"Put this section's slides back to whole chunks of the Default (slides you reworded start over from the chunks)",onclick:async()=>{
   if(!(await sure("Put “"+b.name+"” in “"+v+"” back to the Default chunks, one chunk to a slide? Your rewording in this layout is replaced.","Put back",{danger:true})))return;
   histPush();(b.slides[v]||[]).forEach((_,i)=>delete taps[ownKey(v,b,i)]);b.slides[v]=[...chunkList(b,v)];storeTaps();mark();draw()}},"Back to chunks"):"";
 const clear=()=>{histPush();ownKeysOf(b).filter(k=>{try{return JSON.parse(k.slice(1))[0]===v}catch(e){return false}}).forEach(k=>delete taps[k]);storeTaps();mark();draw()};
 if(own){out.push($("span",{class:"lyown",title:"This section keeps its own cues in this layout. They don't follow the chunks."},"Own timing"),
   $("button",{class:"sbtn recbtn",title:"Tap this layout's slides for this section again",onclick:()=>{stopRecording();recordOwn(b)}},"● Record"),
   $("button",{class:"sbtn",...(al?{title:"Go back to the chunks' timing"}:{disabled:"",title:"Some slides don't start at a chunk, so they need cues of their own"}),onclick:clear},"Use chunk timing"))}
 else if(al){out.push($("span",{class:"lyfollow",title:"Every slide starts at a chunk, so it follows the chunks' timing"},"Follows chunks"),
   $("button",{class:"sbtn",title:"Start from the chunks' times, then tap or move them for this layout only",onclick:()=>{histPush();const t=layoutTimes(b,v);ownEntries(v,b).forEach(e=>{if(t[e.i]!=null)taps[e.key]=t[e.i]});storeTaps();mark();draw()}},"Time separately"))}
 else out.push($("span",{class:"lywarn",title:"Some slides don't start where a chunk starts, so they can't follow the chunks' timing. Tap them here."},"Needs its own timing"),
   $("button",{class:"sbtn recbtn",onclick:()=>{stopRecording();recordOwn(b)}},"● Record"));
 if(wordBtn)out.push(wordBtn);return out}
function layoutMenu(){const name=ver,es=ver===ES,more=$("div",{class:"menu"}),made=!es&&isCustom(name),shown=es?"Español":layoutLabel(name),dl=defaultLayout();
 more.append($("button",{class:"mixbtn more",title:"More for “"+shown+"”",onclick:e=>{e.stopPropagation();more.classList.toggle("open")}},"⋯"));
 const all=f=>{histPush();S.text.blocks.forEach(b=>{b.slides[name]=f(b)});mark();draw()},close=()=>more.classList.remove("open");
 const built=es?"Español is a language, not a layout":"Default is built in: builds use its name";
 const item=(label,on,fn,o={})=>$("button",{class:o.danger?"danger":"",title:on?(o.title||""):(o.why||built),...(on?{}:{disabled:""}),onclick:()=>{close();fn()}},label);
 const isDef=!es&&dl===name;
 more.append($("div",{class:"items"},
  item(isDef?"★ Default layout (click to clear)":"Set “"+shown+"” as the default layout",!es&&!rec,()=>setDefaultLayout(isDef?DEF:name),{title:"The layout used unless a service picks another",why:"Español follows a layout; pick the layout it goes with"}),
  item("Rename “"+shown+"”…",made,async()=>{const n=await named("Rename the layout",name,{max:30,yes:"Rename",go:v=>{
     if(v!==name&&(BASE_LAYOUTS.includes(v)||customNames().includes(v)||/^(default|español|espanol)$/i.test(v)))throw new Error("There's already a layout called “"+v+"”.")}});if(!n||n===name)return;
    histPush();S.text.blocks.forEach(b=>{if(b.slides[name]){b.slides[n]=b.slides[name];delete b.slides[name]}});if(dl===name)S.text.timing.default_layout=n;ver=n;mark();draw()}),
  item("Chunks per slide…",made||es,async()=>{const n=+await named("How many chunks on each slide?","2",{yes:"Regroup",note:"Every section of “"+name+"” is regrouped, and its changes in this layout are replaced.",
     go:v=>{if(!/^[1-8]$/.test(v))throw new Error("Type a number from 1 to 8.")}});if(!n)return;
    all(b=>{const o=chunkList(b,name),p=[];for(let i=0;i<o.length;i+=n)p.push(o.slice(i,i+n).join("\n"));return p})},{title:"Make every slide in this layout hold this many chunks of the Default"}),
  item("Match Default…",made,async()=>{if((await sure("Start “"+name+"” over as a copy of Default? Your changes to this layout are replaced.","Start over",{danger:true})))all(b=>[...(b.slides[DEF]||[])])},{title:"Start this layout over as a copy of Default"}),
  item("Start Español over…",es,async()=>{if(!(await sure("Start the Español slides over, grouped like the song's default layout? Its changes and its own cues are replaced.","Start over",{danger:true})))return;
    histPush();S.text.blocks.forEach(esForget);storeTaps();mark();draw()},{title:"Make the Español slides again from the translation"}),
  item("Delete “"+shown+"”…",made,async()=>{if(!(await sure("Delete the layout “"+name+"”? The Default slides and their timing stay.","Delete",{danger:true})))return;
    histPush();S.text.blocks.forEach(b=>delete b.slides[name]);if(dl===name)delete S.text.timing.default_layout;ver=DEF;mark();draw()},{danger:true})));
 return more}
function drawLyrics(m){if(!taps){loadTaps();histReset();openSecs.clear();recOpened.clear();recOpenName=null}nowKey="";const stemKey=S.stems.map(s=>s.file).join("|")+"#"+JSON.stringify(refGaps());if(!chosen||chosenKey!==stemKey){chosen=defaultStems();chosenKey=stemKey}   // the reference if there is one, else every stem
 const E=tapEntries();if(ptr>E.length)ptr=0;
 const counts={};Object.values(S.text.mapping).forEach(v=>{if(v)counts[v]=(counts[v]||0)+1});
 const order=[];S.sections.forEach(s=>{const b=block(S.text.mapping[s.index]);if(b&&!order.includes(b))order.push(b)});
 S.text.blocks.forEach(b=>{if(!order.includes(b))order.push(b)});
 if(!esTrans&&ver!==DEF&&ver!==ES&&!customNames().includes(ver))ver=DEF;
 esEnsure();
 const layoutTitle=v=>v===DEF?"The smallest chunks of lyrics. These are the ones you tap; every other layout follows their timing.":v===ES?"The Spanish slides. They start as the Spanish for each chunk, grouped like the song's default layout, and follow the Default timing until you group, reword or retap them.":"Your own grouping of the lyrics. Each slide shows when the first words on it were tapped.";
 const goLayout=v=>()=>{if(rec||(v===ver&&!esTrans))return;keepSection(topSection(),()=>{ver=v;esTrans=false;sel=null;draw()})};
 const lchip=(v,label,cls,title,on)=>$("button",{class:"mixchip "+cls+(on?" cur":""),"aria-pressed":on?"true":"false",title,onclick:goLayout(v)},label);
 const dl=defaultLayout(),dstar=v=>v===dl?"★ ":"";
 const esMiss=ver===ES&&!esTrans?S.text.blocks.reduce((n,b)=>n+esLinesAll(b).filter((x,i)=>!x&&(b.slides[DEF]||[])[i]&&(b.slides[DEF][i]||"").trim()).length,0):0;
 const hintTxt=esTrans?"The Español translation, one line for each Default slide. Pick a layout above to go back to the slides.":ver===ES?"Español has slides of its own, built like a layout from the Spanish for each chunk. It follows the Default timing until you retap it."+(esMiss?" "+esMiss+" chunk"+(esMiss>1?"s have":" has")+" no Español yet: Import lyrics ▾ › Español translation… (or type its slide below).":""):isCustom(ver)?"A layout is built from the Default chunks and follows their timing. A section whose slides don't start where a chunk starts needs its own timing: use Record on that section.":(S.text.source?"From "+S.text.source+(S.text.edited?" · edited":""):"");
 const vbar=$("div",{class:"cardhead mixhead layoutbar"},$("h3",{text:"Layouts"}),
  $("button",{class:"mixchip newmix",title:"Make another way of grouping the lyrics into slides. It starts as a copy of Default and follows its timing.",...(rec?{disabled:""}:{}),onclick:addLayout},"+ New layout"),
  $("span",{class:"mixsep"}),
  lchip(DEF,dstar(DEF)+"Default",dl===DEF?"def":"",layoutTitle(DEF)+(dl===DEF?" This is the song's default layout.":""),ver===DEF&&!esTrans),
  lchip(ES,"Español","",layoutTitle(ES),ver===ES&&!esTrans),
  ...customNames().map(v=>lchip(v,dstar(v)+v,dl===v?"def":"",layoutTitle(v)+(dl===v?" This is the song's default layout.":""),v===ver&&!esTrans)),
  $("span",{style:"flex:1"}),
  layoutMenu());
 const vhint=hintTxt?$("div",{class:"verhint",text:hintTxt}):"";
 const secbar=esTrans?"":$("div",{class:"secbar"},ver===ES?"":$("button",{onclick:async()=>{const n=await named("Name the new section","",{yes:"Add",note:"Like TAG",go:newSection});if(!n)return;
   S.text.blocks.push({name:n,lines:[],slides:{[DEF]:[""]}});openSecs.add(n);mark();draw();focusTile(n,0,0)}},"+ New section"),
  $("button",{id:"openall",title:"Open or close every lyric section",onclick:e=>setAllOpen(!e.currentTarget.dataset.on)},"Open all"));
 const panel=$("div",{class:"card lyrpanel"+(rec?" recsticky":"")});       // like the Stem mix card: layouts on top, then the recording bar, the tips and the section bar
 panel.append(vbar);
 const hint=$("p",{class:"hint"});hint.innerHTML=`<b>Record sections</b> records from the playhead (click the song bar to move it) after the pre-roll, with a count-in, then carries on into the next sections that need taps; press <kbd>Space</kbd> each time the next slide should appear and <kbd>Backspace</kbd> to undo a tap. Otherwise <kbd>Space</kbd> plays / pauses. Each section is recorded once and reused every time the song comes back to it. Click a slide, its time or its marker (<kbd>⌘</kbd>-click or <kbd>Shift</kbd>-click for more), then <kbd>←</kbd> <kbd>→</kbd> moves them a beat (in another layout that slide gets a time of its own). Double-click a slide to edit its text. In the text: <kbd>⌥ Option</kbd> + <kbd>Return</kbd> splits a slide at the cursor, <kbd>Backspace</kbd> at its start joins it to the one above.`;
 const howto=$("details",{class:"howto"},$("summary",{text:"How recording works"}),hint);
 howto.open=howtoOpen;howto.ontoggle=()=>{howtoOpen=howto.open};
 panel.append($("div",{class:"lyrbody"},...tapBar(),$("div",{class:"recplan",id:"recplan",text:planText()}),howto,vhint,songBar()));
 m.append(pane(panel,"layouts",{main:true,held:()=>!!rec}));
 if(!coreList().length)m.append($("div",{class:"notice",text:noCoreReason()}));
 if(refLooksOff()&&chosen.some(f=>f.startsWith("ref:")))m.append($("div",{class:"bscard check",role:"status"},bsMark("check"),
  $("div",{class:"grow"},$("strong",{text:refOffTitle()}),$("div",{class:"bsline",text:"Taps made against it can land in the wrong place."})),
  $("button",{onclick:refLengthOk},"It's fine"),
  $("button",{class:"bsfix",onclick:()=>{stop();tab="tracks";lineOpen="@ref";LINE_T=null;draw();if(canFind())findSections()}},canFind()?"Find its sections":"Check it")));
 if(esTrans)esDraw(m,order);else{m.append(secbar);order.forEach(b=>m.append(groupBox(b,counts[b.name]||0)))}
 updOpenAll();refreshTaps();tick()}
document.addEventListener("keydown",e=>{if(tab!=="lyrics"||!S||!S.text||e.metaKey||e.ctrlKey||e.altKey)return;
 const t=e.target.tagName;if(/^(TEXTAREA|INPUT|SELECT)$/.test(t)&&!rec)return;     // typing in the slides
 if(e.code==="Space"){e.preventDefault();if(rec)tapNow();else playing||starting?stop():play(posBeats)}
 else if(e.key==="Backspace"||e.key==="Delete"){if(rec){if(e.key==="Backspace"){e.preventDefault();untap()}}else if(e.key==="Backspace"&&unmove())e.preventDefault();else if(sel&&t!=="BUTTON"){e.preventDefault();deleteSel()}}
 else if(e.key==="Enter"){if(t==="BUTTON")return;e.preventDefault();if(rec)stopRecording();else playing||starting?stop():play(posBeats)}
 else if(e.key==="Escape"){if(sel){sel=null;refreshTaps()}else if(rec)stopRecording()}
 else if(sel&&(e.key==="ArrowLeft"||e.key==="ArrowRight")){e.preventDefault();nudge(e.key==="ArrowLeft"?-1:1)}});

