// what each tab still needs: ok (green ✓), miss (amber !), opt (optional, nothing needed). Read from the song as edited.
function tabState(k){const ok=n=>({st:"ok",note:n}),miss=n=>({st:"miss",note:n}),opt=n=>({st:"opt",note:n});
 if(k==="song"){const sr=S.set_refs||[],none=sr.filter(x=>!x.reference);
  if(!S.sections.length)return miss("No sections yet");
  if(sr.length&&sr[0].arrangement==="The song itself"&&none.length)      // a song made of Live projects: each plays its own reference
   return miss(none.length+" of its sets ha"+(none.length>1?"ve":"s")+" no reference track");
  return ok((S.origin&&S.origin[0]?S.origin[0]+" · ":"")+S.sections.length+" section"+(S.sections.length>1?"s":""))}
 if(k==="tracks"){const r=refChoice(),sr=S.set_refs||[],n=((S.custom&&S.custom.tracks)||[]).length,more=n?" · "+n+" custom track"+(n>1?"s":""):"";
  if(sr.length&&sr[0].arrangement==="The song itself"&&!r.file)return ok("Each set plays its own reference track"+more);
  return r.file?ok("Reference: "+String(r.file).split("/").pop()+more):miss("No reference recording chosen yet"+more)}
 if(k==="stems"){const real=(S.stems||[]).filter(x=>!x.reference);
  if(!S.made&&!real.length)return miss("No stems in the MultiTracks folder");
  const ms=(S.settings&&S.settings.mixes)||[],def=S.settings&&S.settings.default_mix;
  if(!ms.length)return miss("No mix yet. Every song should have one: + New mix");
  if(!def||!ms.some(m=>m.name===def))return miss("No default mix: services that don't pick one play it with none");
  return ok(ms.length+" mix"+(ms.length>1?"es":"")+" · ★ "+def)}
 if(k==="lyrics"){const bl=S.text&&S.text.blocks||[];
  if(!bl.length)return miss("No lyrics yet");
  if(!hasTiming())return miss("Lyric timing not tapped, so no lyric cues");
  return ok("Lyrics and timing done")}
 if(k==="cues"){const cs=S.cues||[],bad=cs.filter(cueBad).length;if(bad)return miss(bad+" cue"+(bad>1?"s":"")+" won't be sent");
  return cs.length?ok(cs.length+" cue"+(cs.length>1?"s":"")):opt("Optional: MIDI and OSC for other gear")}
 if(k==="arrange"){const n=((S.settings&&S.settings.arrangements)||[]).length;
  return n?ok(n+" arrangement"+(n>1?"s":"")+" besides the song as downloaded"):opt("Optional: the song as downloaded is always there")}
 return opt("")}
// each tab opens small: the line-up closed, the section sheet on one row, How recording works closed
function goTab(k){if(k===tab||!S)return;stop();stopSolo();solo=null;alStop();LINE_T=null;lineOpen=null;sheetAll=false;foldReset();howtoOpen=false;if(tab==="cues")cuesFlush();if(ctRec)ctFinishRun(false,true);ctStop(true);tab=k;draw()}
// the app's banner asks for a tab (Song setup → the tab that needs work)
window.addEventListener("message",e=>{const d=e.data;if(e.source===window.parent&&d&&d.tb==="cueDevices"&&S){S.cue_devices=d.devices;if(tab==="cues")draw();return}
 if(e.source!==window.parent||!d||d.tb!=="goTab")return;
 const k=tabId(d.tab);if(!k)return;goTab(k);
 if(d.pane&&S){FOLDS["ed-"+d.pane]=true;draw();spotlight(()=>document.querySelector(`[data-fold="ed-${d.pane}"]`))}});     // a place picked in the chat box: this panel, open
// tab names: "reference" and "custom" (before the Song and Tracks tabs) open Tracks, where the reference and custom tracks are now
const TABS=[["song","Song"],["tracks","Tracks"],["stems","Stem Mix"],["lyrics","Lyrics"],["cues","Cues"],["arrange","Arrangements"]];
function tabId(k){k={reference:"tracks",custom:"tracks"}[k]||k;return TABS.some(x=>x[0]===k)?k:null}
const onRefTab=()=>tab==="song"||tab==="tracks";
function header(m){if(VER){const u=undoFor(),b=(t,tip,f)=>$("button",{class:"mxquiet",title:tip,onclick:f},t);      // in a window of the service: as the mix's
  document.getElementById("edtop").replaceChildren($("header",{},$("span",{class:"status",id:"status"}),$("span",{style:"flex:1"}),
   ...(u.canUndo?[b("Undo","Take back the last change (⌘Z; ⇧⌘Z puts it back)",arrUndo)]:[]),...(arrPos>1?[b("Undo all","Back to how it was when this opened",()=>arrGo(-arrPos))]:[])));return}
 m.append($("div",{class:"crumb",text:"Song editor"}));
 const lyr=tab==="lyrics",emb=document.documentElement.classList.contains("embed");
 const tabs=$("div",{class:"tabs"},...TABS.map(([k,l])=>
  {const t=tabState(k);return $("span",{class:tab===k?"on":"",title:l+": "+t.note,onclick:()=>goTab(k)},
   $("i",{class:"tmark "+t.st,"aria-label":t.st==="ok"?"done":t.st==="miss"?"needs something":"optional"}),l)}));
 // in the app, the title bar above holds Import, Export, Save and Save & build; this row is the tabs, then
 // undo and redo, always in the same place (greyed out on a tab with nothing to undo)
 const top=document.getElementById("edtop");top.replaceChildren();
 if(emb){const u=undoFor(),ids=lyr?["undobtn","redobtn"]:onRefTab()?["refundo","refredo"]:["tbundo","tbredo"];
  top.append($("header",{},tabs,$("span",{style:"flex:1"}),
   $("span",{class:"status",id:"status",text:bwDirty()?"Unsaved changes":""}),
   $("button",{id:ids[0],title:"Undo (⌘Z)",onclick:u.undo||(()=>{}),...(u.canUndo?{}:{disabled:""})},"↶"),
   $("button",{id:ids[1],title:"Redo (⇧⌘Z)",onclick:u.redo||(()=>{}),...(u.canRedo?{}:{disabled:""})},"↷")));
  m.append(songStrip());tellState();return}
 m.append($("header",{},emb?tabs:$("h2",{text:S.title}),emb?$("span",{style:"flex:1"}):"",
  lyr?importMenu():"",
  tab==="arrange"?$("button",{title:"Undo (⌘Z)",onclick:arrUndo,...(arrPos<=0?{disabled:""}:{})},"↶"):"",
  tab==="arrange"?$("button",{title:"Redo (⇧⌘Z)",onclick:arrRedo,...(arrPos>=arrHist.length-1?{disabled:""}:{})},"↷"):"",
  tab==="cues"?$("button",{title:"Undo (⌘Z)",onclick:()=>cueGo(-1),...(cuePos<=0?{disabled:""}:{})},"↶"):"",
  tab==="cues"?$("button",{title:"Redo (⇧⌘Z)",onclick:()=>cueGo(1),...(cuePos>=cueHist.length-1?{disabled:""}:{})},"↷"):"",
  onRefTab()?$("button",{id:"refundo",title:"Undo (⌘Z)",onclick:()=>refGo(-1),...(refPos<=0?{disabled:""}:{})},"↶"):"",
  onRefTab()?$("button",{id:"refredo",title:"Redo (⇧⌘Z)",onclick:()=>refGo(1),...(refPos>=refHist.length-1?{disabled:""}:{})},"↷"):"",
  lyr&&S.text?$("button",{id:"undobtn",title:"Undo (⌘Z)",onclick:undo,...(hpos<=0?{disabled:""}:{})},"↶"):"",
  lyr&&S.text?$("button",{id:"redobtn",title:"Redo (⇧⌘Z)",onclick:redo,...(hpos>=hist.length-1?{disabled:""}:{})},"↷"):"",
  songMenu(),
  $("span",{class:"status",id:"status",text:bwDirty()?"Unsaved changes":""}),
  exportMenu(),
  $("button",{id:"savebtn",class:bwDirty()?"primary":"",onclick:saveAll,title:"Save everything in this song (⌘S)"},"Save"),
  $("button",{class:"primary",...(canBuild()?{}:{disabled:""}),onclick:buildAll,title:canBuild()?"Save, then build the Live sets and the ProPresenter file":buildWhy()},"Save & build")));
 if(!emb)m.append(tabs);
 if(tab!=="song")m.append(songStrip())}
// this tab's undo and redo, for the tab row
function undoFor(){if(tab==="arrange")return {undo:arrUndo,redo:arrRedo,canUndo:arrPos>0,canRedo:arrPos<arrHist.length-1};
 if(onRefTab())return {undo:()=>refGo(-1),redo:()=>refGo(1),canUndo:refPos>0,canRedo:refPos<refHist.length-1};
 if(tab==="cues")return {undo:()=>cueGo(-1),redo:()=>cueGo(1),canUndo:cuePos>0,canRedo:cuePos<cueHist.length-1};
 if(tab==="lyrics"&&S.text)return {undo,redo,canUndo:hpos>0,canRedo:hpos<hist.length-1};
 return {}}
// what the app's title bar shows for this song: unsaved changes, whether it can build, the last build
let toldState="";
function tellState(){const sv=document.getElementById("savebtn");if(sv)sv.classList.toggle("primary",bwDirty());     // (the editor on its own has Save in its header)
 if(window.parent===window)return;
 const st={tb:"edState",dirty:bwDirty(),canBuild:canBuild(),why:canBuild()?"":buildWhy(),template:!!S.template,
  built:S.builds&&S.builds.length?S.builds[S.builds.length-1]:"",made:!!S.made,hasText:!!S.text,tab};
 const k=JSON.stringify(st);if(k===toldState)return;toldState=k;try{parent.postMessage(st,"*")}catch(e){}}
// the app's title bar asks for Import, Export, Save, Save & build, or ⋯ (Rename song)
let barMenu=null;
function openBarMenu(which,right){if(barMenu)barMenu.remove();
 const wrap=which==="import"?importMenu():which==="more"?songMenu():exportMenu();if(!wrap)return;
 wrap.classList.add("barmenu");wrap.style.right=(right||16)+"px";barMenu=wrap;document.body.append(wrap);
 const b=wrap.querySelector(":scope>button");if(b)b.style.display="none";wrap.classList.add("open")}
window.addEventListener("message",async e=>{const d=e.data;if(e.source!==window.parent||!d)return;
 if(d.tb==="look"){document.getElementById("theme").textContent=d.css;Object.assign(GROUP_COLORS,d.colors);if(S)draw();return}    // Settings > Colors
 if(d.tb==="barMenu"){if(d.which==="import"&&tab!=="lyrics")goTab("lyrics");openBarMenu(d.which,d.right)}
 else if(d.tb==="save")saveAll().then(()=>tellState());
 else if(d.tb==="build"){if(canBuild())buildAll()}});
// the same facts about the song at the top of every tab
function songStrip(){const n=S.numerator||4,chip=(k,v,t)=>$("div",t?{class:"chipinfo",title:t}:{class:"chipinfo"},$("span",{text:k}),$("b",{text:v}));
 const bars=S.made?S.made.sections.reduce((t,x)=>t+x.bars,0):Math.round(S.length/n);
 return $("div",{class:"chips songstrip"},chip("Key",S.key||"?"),chip("BPM",S.made&&(S.made.denominator||4)===8?S.made.bpm+" ♪":String(S.bpm)),chip("Meter",S.meter||n+"/4"),chip("Bars",String(bars)),filesChip(chip),
)}
// Files: where the audio the set plays lives (the open arrangement's own set, on Arrangements; else the song's set)
function filesChip(chip){const F=S.files||{},a=tab==="arrange"&&typeof arrSel==="number"?(allArrs()[arrSel]||{}):{};
 const f=a.set&&F[a.set]||F[""];
 if(!f)return chip("Files",S.made?"Made in Bridgework":"—",S.made?"A click and guide Bridgework makes from the sections you set":(S.origin&&S.origin[1])||"");
 const top=[...f.folders].sort((x,y)=>y[1]-x[1])[0];
 const where=f.folder||(top?top[0]+" + "+(f.folders.length-1)+" more":"No audio");
 const tip="Library/"+S.folder_path+"\n"+f.set+" plays "+f.files+" file"+(f.files===1?"":"s")+(f.missing?", "+f.missing+" missing":"")+":\n"+f.folders.map(([d,n])=>"• "+d+" ("+n+")").join("\n")+
  (S.origin&&S.origin[0]?"\n\n"+S.origin[0]+": "+S.origin[1]:"");
 const last=f.folders.length?f.folders[f.folders.length-1][0]:"";       // the last folder in the list above
 const c=chip("Files",where+(f.missing?" · "+f.missing+" missing":""),tip+(last?"\n\nClick to open "+last+" in Finder":""));
 const open=last;
 if(last){c.classList.add("chiplink");c.setAttribute("role","button");c.tabIndex=0;
  const go=async()=>{try{const r=await fetch("api/reveal",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({path:open})});
   const j=await r.json();if(!r.ok)throw new Error(j.error||"Couldn't open it");if(j.message)toast(j.message)}catch(e){toast(e.message,true)}};
  c.onclick=go;c.onkeydown=e=>{if(e.key==="Enter"||e.key===" "){e.preventDefault();go()}}}
 return c}
// the ⋯ menu at the end of the banner: things that apply to the whole song but aren't needed often
function songMenu(){if(!S.made)return "";const wrap=$("div",{class:"menu"});
 wrap.append($("button",{class:"sbtn",title:"More",onclick:e=>{e.stopPropagation();wrap.classList.toggle("open")}},"⋯"),
  $("div",{class:"items"},$("button",{onclick:()=>{wrap.classList.remove("open");renameSong()},title:"Its title, folder and built sets"},"Rename song…")));return wrap}
// a custom song's title is the song's name everywhere, so the app renames its folder and sets too
async function renameSong(name){if(!S.made||!(await saveAll()))return;
 if(window.parent!==window)parent.postMessage({tb:"renameSong",name:name||null},"*");
 else{const v=name||await named("Rename song",S.title,{yes:"Rename"});if(v&&v!==S.title)madeApply(E=>{E.title=v})}}
// Export: one thing at a time. (Save & build makes the lot.)
function exportMenu(){const wrap=$("div",{class:"menu exportmenu"});
 const item=(label,why,go)=>$("button",{...(why?{disabled:"",title:why}:{}),onclick:e=>{e.stopPropagation();wrap.classList.remove("open");go()}},label,why?$("small",{text:why}):"");
 const real=S.stems.some(x=>!x.reference),noAudio=real?"":"This song has no tracks";
 wrap.append($("button",{title:"Make one of this song's files","aria-haspopup":"true",onclick:e=>{e.stopPropagation();const was=wrap.classList.contains("open");document.querySelectorAll(".menu.open").forEach(x=>x.classList.remove("open"));if(!was)wrap.classList.add("open")}},"Export ▾"),
  $("div",{class:"items"},
   item("Reference: full band…",noAudio,()=>rhOpen("full")),
   item("Reference: your recording…",refChoice().file?"":"No recording on the Tracks tab",()=>rhOpen("recording")),
   item("Rehearsal tracks…",noAudio,()=>rhOpen("rehearsal")),
   item("Stems (AIFF)…",noAudio,()=>rhOpen("stems")),
   item("Lyrics (ProPresenter)",S.text?"":"No lyrics yet",exportPro),
   item("Español review sheet",S.text?"":"No lyrics yet",esReviewOpen),
   item("Live sets (.als)",canBuild()?"":buildWhy(),buildSets)));
 return wrap}
function canBuild(){return !!S.template&&(hasTiming()||(S.settings.arrangements||[]).some(a=>(a.sequence||[]).length)||!!S.made||hasCues())}
function buildWhy(){return S.template?"Tap the lyric timing on the Lyrics tab, or add cues or an arrangement with sections, first":"No Template.als found, so it can't build"}
// Save is the same on every tab: everything in this song
async function saveAll(){const st=document.getElementById("status");
 if(S.text&&dirty){await save();if(dirty)return false}       // (the status line says why)
 if(settingsDirty){await saveSettings();if(settingsDirty)return false}
 if(arrs&&arrDirty&&!(await saveArrs()))return false;
 await ctFlush();
 if(!(await cuesFlush()))return false;
 if(st)st.textContent="Saved";tellState();return true}
// Save & build: the whole song (once its lyric timing is tapped) and each arrangement as Live sets, and the
// ProPresenter file. Rehearsal tracks take too long for this: they're made from Export.
// Export > Live sets (.als) makes the sets alone.
const buildAll=()=>makeFiles(true),buildSets=()=>makeFiles(false);
let making=null;
async function makeFiles(all){if(making||(rh&&rh.busy))return;if(soloPlay){stopSolo();solo=null}stop();apStop(true);ctStop(true);
 if(!(await saveAll()))return;arrInit();
 const jobs=[];
 if(hasTiming())jobs.push({label:arrLabel({default:true}),url:"api/build",body:{}});
 else if((S.made||hasCues())&&S.sections.length)jobs.push({label:arrLabel({default:true}),url:"api/arrangement/build",body:{default:true}});
 arrs.forEach(a=>{if(a.sequence.length)jobs.push({label:arrLabel(a),url:"api/arrangement/build",body:a})});
 if(!jobs.length)return;
 const bar=progBar(),result=$("div",{class:"runlog"});
 const hint=$("div",{class:"lbl",text:"Stay on this song until it finishes."});
 const btn=$("button",{class:"btn",onclick:()=>{if(!making){w.close();return}making.stop=true;btn.disabled=true;btn.textContent="Stopping…"}},"Stop");
 const w=popup(all?"Save & build":"Live sets",[bar.el,hint,result,$("div",{class:"dlgbtns"},btn)],{width:640,locked:()=>!!making});making={stop:false};
 const log=[];let bad=0,sets=0,done=0;
 if(!S.made&&!hasTiming()&&!hasCues())log.push("No Live set for "+arrLabel({default:true})+": tap its lyric timing on the Lyrics tab first.");
 const total=jobs.length+(all&&S.text?1:0);
 const at=(f,t)=>bar.set((done+f)/total,t);
 try{for(const [i,j] of jobs.entries()){if(making.stop)break;at(0,"Building set "+(i+1)+" of "+jobs.length+": "+j.label);
   try{const x=await rhPost(j.url,j.body);sets++;log.push(x.message||("Built "+j.label))}catch(e){bad++;log.push(j.label+": "+e.message)}done++}
  if(all&&S.text&&!making.stop){at(0,"Writing the ProPresenter file");
   try{log.push((await rhPost("api/export",{})).message)}catch(e){bad++;log.push("ProPresenter file: "+e.message)}done++}
  S=await (await fetch("api/song")).json()}
 catch(e){bad++;log.push(e.message)}
 const stopped=making.stop;making=null;bar.stop();
 if(!stopped)bar.set(1,"Done");
 const made=sets+(sets===1?" set":" sets");
 const msg=stopped?"Stopped after building "+made:bad?"Built "+made+"; "+bad+(bad===1?" step failed":" steps failed"):"Built "+made;
 w.box.querySelector("h2").textContent=msg;w.box.setAttribute("aria-label",msg);hint.remove();result.append(...[...new Set(log)].map(t=>$("div",{text:t})));btn.disabled=false;btn.textContent="Close";
 if(sets)btn.before(showBtn("Bridgework"));
 lastBuild=arrBuild={msg,log:log.join("\n"),ok:!bad&&!stopped};
 draw();tellApp();const s2=document.getElementById("status");if(s2)s2.textContent=msg}
function draw(){const m=document.getElementById("main");if(onRefTab())refInit();if(tab==="cues")cueInit();const y=m.scrollTop;
 if(VER&&!arrs)return;                    // the app hasn't said what the service plays yet
 if(tab==="stems"||tab==="song"){drawStems();return}
 if(tab==="arrange")panelSeen();m.innerHTML="";header(m);
 if(tab==="arrange"){drawArrange(m);panelGlide(m);m.scrollTop=y;return}
 if(tab==="cues"){drawCues(m);m.scrollTop=y;return}
 if(tab==="tracks"){drawCustom(m);m.scrollTop=y;return}
 if(pcList!==null)m.append(pcPanel());
 if(LINK)m.append(linkPanel());
 if(CLIP)m.append(clipPanel());
 if(!S.text){m.append($("p",{class:"empty",text:"No lyrics yet. Use Import to bring in this song's lyrics."}));return}
 drawLyrics(m);m.scrollTop=y}
