// ---- the chat (chat.py) -------------------------------------------------------------
// One conversation in two places: the whole page (#chat, from the logo) and the strip along the bottom of the
// Library, the Song editor and the service. The box it's typed in is one element that moves between them, so what's typed comes along.
// A change is only shown: Apply saves it. Put into app_page.html by app.app_page().
let CH={rev:-1,busy:false,seconds:0,steps:[],turns:[],model:null},chT=null,chHid=0,chDoing="",chErr="",chDrawn="",chLastTurn=0;
const CHP={id:0,srcs:[],timer:null,bar:null};          // a change being listened to
const CHICON={up:'<path d="M12 19V5M5 12l7-7 7 7"/>',out:'<path d="M15 4h5v5M20 4l-6 6M9 20H4v-5M4 20l6-6"/>',check:'<path d="M5 12l5 5L20 7"/>',x:'<path d="M6 6l12 12M18 6L6 18"/>'};
const chEl=id=>document.getElementById(id),chStripped=()=>view==="library"||view==="editor"||view==="services";
const chSet=s=>{CH=s;clearTimeout(chT);if(s.busy)chT=setTimeout(chLoad,400)};
// the change waiting for Apply, and whether a row of the service is the one it's to
// the song's change that waits. One to the service itself (a key, a gap, a loop) waits beside it, and has no arrangement to show
const chPending=()=>{const t=[...CH.turns].reverse().find(t=>t.change&&!chServed(t.change));return t&&t.change.status==="new"?t.change:null};
const chIsFor=r=>{const c=chPending();return !!(c&&c.used&&r&&SV.plan===c.plan&&String(r.id)===c.item)};
async function chLoad(){let s;try{s=await api("/api/chat")}catch(e){clearTimeout(chT);if(CH.busy)chT=setTimeout(chLoad,2000);return}chTake(s)}
const chServed=c=>c.kind==="service";
function chTake(s){const was=JSON.stringify(chPending());chSet(s);if(was!==JSON.stringify(chPending()))render();else chDraw()}
async function chDo(what,body){chErr="";try{chTake(await api("/api/chat/"+what,body||{}));return true}catch(e){chErr=e.message;chDraw();return false}}

// what a message is about when it doesn't say: the open service, and the song that's open (in the Library: in its list) or selected
function chScreen(){const P=SV.P,rows=P?P.items:[],m=String(SV.sel||"").match(/^r(\d+)$/);let r=m?rows[+m[1]]:null;
 const f=view==="editor"?ed.folder:view==="library"?(openSong()||{}).folder||"":null;
 if(f){if(!r||r.folder!==f)r=rows.find(x=>x.folder===f)||null;const s=song(f);return {service:P?P.folder:"",song:f,item:r?String(r.id):"",title:s?s.title:""}}
 if(view==="library")return {service:P?P.folder:"",song:"",item:"",title:""};
 const on=r&&r.song&&r.folder;return {service:P?P.folder:"",song:on?r.folder:"",item:on?String(r.id):"",title:on?r.title:""}}

// once a song is named, the conversation stays on it: until another is named or opened, or its label is taken off
let chLeft=0;
function chContext(){const on=chScreen(),a=CH.about||{},P=SV.P;
 if(!a.song||a.id===chLeft||on.song===a.song||on.song&&on.song!==a.screen)return {...on,screen:on.song};
 const r=P&&P.items.find(x=>x.folder===a.song);return {service:on.service,song:a.song,item:r?String(r.id):"",title:a.title,screen:on.song,stays:true}}

// what's on screen besides: the arrangement, and the section that's picked or playing. A label taken off stays off until it would say something else
const chOff={};let chLooks={};
// the arrangement clicked in the Library's open song; until one is, it's what the service plays
function chLibAt(){const s=openSong(),x=s&&s.arrangements[selArr];return !x?{}:selPick!==s.folder?{shown:arrName(s,s.arrangements[0])}:x.default?{whole:true,shown:arrName(s,x)}:{arrangement:x.name}}
function chLooking(){const ctx=chContext(),w=view==="editor"&&ed.folder?openInEditor({folder:ed.folder}):null,at=ctx.stays?{}:w&&w.bwAt?w.bwAt():view==="library"?chLibAt():{},c=chPending(),r=((SV.P||{}).items||[]).find(x=>String(x.id)===ctx.item);
 const out={song:ctx.title?{key:ctx.song,text:ctx.title,...(ctx.stays?{title:"The song you’re talking about, until you name or open another",off:()=>{chLeft=CH.about.id}}:{title:"The song it means unless you name another"})}:null,
  arrangement:c&&c.song===ctx.song&&!chMixed(c)?{key:c.name,text:c.name,fixed:true,title:"The change that’s waiting: another one adds to it"}:at.arrangement?{key:at.arrangement,text:at.arrangement,open:true,title:"The arrangement that’s open: changes start from it"}:
   at.whole?{key:"",text:at.shown,fixed:true,open:true,title:"The whole song: changes start from it"}:r&&r.arrangement?{key:r.arrangement,text:r.arrangement,title:"What the service plays: changes start from it. Leave it out to start from the whole song"}:at.shown?{key:at.shown,text:at.shown,fixed:true,title:"The whole song"}:null,
  section:at.section?{key:at.name+"/"+at.section+"/"+at.nth,at:{section:at.section,name:at.name,nth:at.nth},text:at.name,color:sectionColor(at.name),title:(at.picked?"The section that’s picked":"Where playback is")+": “this section” and “here” mean it"}:null};
 for(const k in out)if(out[k]&&chOff[k]===out[k].key||k!=="song"&&!out.song)out[k]=null;else if(out[k])delete chOff[k];
 return out}
const chLabel=(k,x)=>h("span",{class:"chctx",title:x.title},x.color?h("i",{style:"background:"+x.color}):"",h("span",{text:x.text}),x.fixed?"":h("button",{title:"Leave this out","aria-label":"Leave out "+x.text,onclick:()=>{if(x.off)x.off();else chOff[k]=x.key;chDraw()}},svg(CHICON.x,11)));

// what goes along with a message: what the labels say, and nothing they don't
function chSends(){const ctx=chContext(),x=chLooking();if(!x.song)return {service:ctx.service,song:"",item:"",title:"",screen:""};
 return {...ctx,...(x.arrangement?x.arrangement.open?{arrangement:x.arrangement.key}:{}:chOff.arrangement?{arrangement:""}:{}),...(x.section?{section:x.section.at}:{})}}

// ---- typing. A section picked from the list is a label in the box that holds the song's exact section
const chInput=h("div",{class:"chinput",id:"chinput",contenteditable:"true",role:"textbox","aria-label":"Ask Bridgework","aria-haspopup":"listbox",spellcheck:"false",
 oninput:()=>{if(!chInput.textContent.trim()&&!chInput.querySelector(".chsec"))chInput.textContent="";chErr="";chReady();chFind();chAsk()},onkeydown:chKey,onblur:()=>setTimeout(()=>{if(document.activeElement!==chInput)chMenuShut()},150),
 onpaste:e=>{e.preventDefault();document.execCommand("insertText",false,(e.clipboardData.getData("text/plain")||"").replace(/\s+/g," "))},
 ondrop:e=>e.preventDefault()});
const chSend=h("button",{class:"chsend",title:"Send","aria-label":"Send",onclick:()=>chGo()},svg(CHICON.up,17));
const chParts=()=>[...chInput.childNodes].map(n=>n.dataset&&n.dataset.section?{section:+n.dataset.section,name:n.textContent,song:n.dataset.song}:{text:n.textContent.replace(/\u00a0/g," ")});
const chReady=()=>{const on=!!chInput.textContent.trim();chSend.disabled=!on};
// the chat reads what's saved: what's changed in the open Song editor and isn't yet is asked about first, once
let chAsIs=false;
async function chSaved(){const w=ed.folder&&openInEditor({folder:ed.folder}),s=w&&song(ed.folder);if(!w||!w.bwDirty()){chAsIs=false;return true}
 if(chAsIs||view!=="editor"&&chContext().song!==ed.folder)return true;let kept=false;
 const ok=await askLeave((s?"“"+s.title+"”":"This song")+" has changes in the Song editor that aren't saved. The chat works from what's saved.",async()=>{await w.bwSave();kept=true},"Ask without saving");
 chAsIs=ok&&!kept;return ok}
async function chGo(){const parts=chParts();if(CH.busy||!parts.map(p=>p.text||p.name).join("").trim())return;
 chMenuShut();if(!(await chSaved()))return;chHid=0;if(await chDo("send",{parts,context:chSends()})){chInput.textContent="";chReady()}}
function chSay(text){chInput.textContent=text;chReady();chFocus();chFind();chAsk()}
function chFocus(){if(view!=="chat"&&!chStripped()){go("chat");setTimeout(chFocus,0);return}
 chInput.focus();const s=getSelection();s.selectAllChildren(chInput);s.collapseToEnd()}

// the song's sections, over the box, when what was just typed is shorthand for one ("ch2", "down chorus")
let chHit=null,chAskT=null,chAskN=0;
// the places and songs what's typed could mean (find.js), under the sections in the same list. chAt: the row Return picks,
// -1 for none, when it reads as something to ask. chNeed: a place that's waiting to hear which song
let chPlaces=[],chHead="",chAt=0,chNeed=null;
const chRest=()=>chHit||!chPlaces.length||chNeed||fdLooking(chInput.textContent)&&!chHead?0:-1;
const chList=()=>[...(chHit?chHit.options.map(o=>({o})):[]),...(chHit?chPlaces.slice(0,3):chPlaces)];
function chFind(){const text=chInput.textContent.replace(/\u00a0/g," "),songs=(L&&L.songs)||[],last=CH.turns[CH.turns.length-1];chHead="";
 if(chNeed){const p=chNeed;chHead=p.t+": which song?";
  chPlaces=(text.trim()?findMatch(text,{songs}).filter(r=>r.s&&!r.p).map(r=>r.s):songs.slice().sort((a,b)=>a.title.localeCompare(b.title))).map(s=>({p,s}))}
 // an answer to its question, or a message with a section in it, isn't looking for a place
 else if(!text.trim()||last&&last.ask||chInput.querySelector(".chsec"))chPlaces=[];
 else if(fdAll(text)){const here=fdHere();chHead="Where do you want to go?";chPlaces=[here,...FDGROUPS.filter(g=>g!==here)].filter(Boolean).flatMap(g=>FIND.filter(p=>p.in===g).map(p=>({p})))}
 else{chPlaces=findMatch(text,{songs,here:fdHere(),inService:fdInService});
  if(chPlaces.length&&chPlaces[0].near){if(fdWhereAsk(text))chHead="Closest to that";else chPlaces=[]}
  chPlaces=chPlaces.slice(0,7)}
 chAt=chRest();chMenu()}
function chWhich(p){chNeed=p;chInput.textContent="";chReady();chPh();chInput.focus();chFind()}
function chUnneed(){if(!chNeed)return;chNeed=null;chPh()}
const CHASK="Ask for a change, or type a place to go, like “pad”";
const chPh=()=>{chInput.dataset.ph=chNeed?"Which song?":chInput.dataset.ask||"";chInput.dataset.long=chNeed?"Which song?":CHASK};
// a click in the strip: its buttons leave the typing where it is, and anywhere else in the field is the field
function chDown(e){if(e.target.closest("#chinput"))return;const field=e.target.closest(".chtype")&&!e.target.closest("button");if(field)chFocus();if(field||document.activeElement===chInput)e.preventDefault()}
// off to a place: the words were only to find it
function chThere(r){const p=r.p;let s=fdAbout(r);
 if(p&&p.in==="Song"&&!s||p&&p.in==="Library"&&p.song&&!s){chWhich(p);return}
 chMenuShut();chInput.textContent="";chReady();chInput.blur();findGo(p,s)}
const chCaret=()=>{const s=getSelection(),n=s.anchorNode;return s.isCollapsed&&n&&n.nodeType===3&&n.parentNode===chInput?{node:n,at:s.anchorOffset}:null};
function chAsk(){clearTimeout(chAskT);const c=chCaret();if(!c||chNeed){chAskN++;chHit=null;chMenu();return}
 // a space or a comma just after a word: whether the word was a clear one, asked at once so the next letters don't get in first
 const past=/[\w)][\s,.]$/.test(c.node.data.slice(0,c.at));
 chAskT=setTimeout(async()=>{const n=++chAskN,head=c.node.data.slice(0,c.at-(past?1:0));c.at=head.length;let before="";
  for(const k of chInput.childNodes){if(k===c.node)break;before+=k.textContent}
  let got={};if(/[\w]$/.test(head))try{got=await api("/api/chat/sections",{text:(before+head).replace(/\u00a0/g," "),context:chSends()})}catch(e){}
  const now=chCaret(),ok=got.typed&&got.typed.length<=head.length&&c.node.isConnected&&c.node.data.startsWith(head);
  // already typed on past a clear one: put it in where it was
  if(ok&&got.sure&&now&&now.node===c.node&&now.at>c.at&&/^[\s,.]/.test(c.node.data.slice(c.at))){chPut(got,got.options[0],c.node,c.at,now.at-c.at);return}
  if(n!==chAskN)return;
  if(!ok||!now||now.node!==c.node||now.at!==c.at){if(chHit){chHit=null;chAt=chRest()}chMenu();return}
  chHit={...got,node:c.node,at:c.at};chAt=0;chMenu()},past?0:70)}
function chMenuShut(){chHit=null;chPlaces=[];chUnneed();const m=chEl("chmenu");if(m)m.remove();chInput.removeAttribute("aria-activedescendant")}
function chMenu(){const H=chHit,rows=chList(),old=chEl("chmenu");if(!rows.length&&!chNeed){if(old)old.remove();chInput.removeAttribute("aria-activedescendant");return}
 let box=chInput.getBoundingClientRect(),mini="";const on=rows[chAt];
 if(H){const r=document.createRange(),cur=on&&on.o||H.options[0],are=new Set(H.options.map(o=>o.section));r.setStart(H.node,Math.max(0,H.at-H.typed.length));r.setEnd(H.node,H.at);box=r.getBoundingClientRect();
  mini=h("div",{class:"chmini","aria-hidden":"true"},...H.sections.map(s=>h("span",{class:s.section===cur.section?"on":are.has(s.section)?"":"off",style:"flex-grow:"+s.bars+";background:"+sectionColor(s.name),title:s.name},s.bars>3?secTiny(s.name):"")))}
 const all=!chNeed&&chHead&&rows.length>7,list=[];let group="";
 if(chHead&&!H)list.push(h("div",{class:"lpk-h",role:"presentation",text:chHead}));
 rows.forEach((r,i)=>{const at={role:"option",id:"chopt"+i,tabindex:"-1",class:(r.o?"":"chplace")+(i===chAt?" on":""),"aria-selected":i===chAt?"true":"false",onclick:()=>chPickRow(r)};
  if(r.o){list.push(h("button",at,h("i",{style:"background:"+sectionColor(r.o.name)}),h("span",{text:r.o.name}),h("em",{text:r.o.why})));return}
  const p=chNeed?null:r.p,s=p?fdAbout(r):r.s;
  if(all&&p.in!==group)list.push(h("div",{class:"lpk-h",role:"presentation",text:FDWHERE[group=p.in]||p.in}));
  list.push(h("button",at,p?"":svg(ICON.music,15),h("strong",{text:p?p.t:s.title}),p&&s&&p.in!=="Library"?h("span",{text:(p.after?"after ":"in ")+s.title}):"",h("em",{text:p?fdWhere(p):[s.artist,s.key,foldName(s.group)].filter(Boolean).join(" · ")})))});
 if(!rows.length)list.push(h("div",{class:"chfoot",text:"No song by that name."}));
 const foot=on&&on.o?(H.sure&&!chAt?"Keep typing to use "+on.o.name+(rows.length>1?", or pick another":""):"Return to pick "+on.o.name+", Esc to leave it as typed"):on?"Return to go there"+(chNeed?", Esc to go back":""):rows.length?"Return to ask the chat, ↓ to go to one of these":"";
 const m=h("div",{id:"chmenu",class:chPlaces.length||chNeed?"chfar":"",onmousedown:e=>e.preventDefault()},mini,h("div",{class:"chlist",role:"listbox","aria-label":H?"Sections of "+H.title:"Places and songs"},...list),foot?h("div",{class:"chfoot",text:foot}):"");
 const was=old&&old.querySelector(".chlist").scrollTop;if(old)old.replaceWith(m);else document.body.append(m);
 if(on)chInput.setAttribute("aria-activedescendant","chopt"+chAt);else chInput.removeAttribute("aria-activedescendant");
 m.style.maxHeight=Math.max(160,Math.min(460,box.top-76))+"px";m.style.left=Math.max(8,Math.min(box.left-14,innerWidth-m.offsetWidth-8))+"px";m.style.bottom=innerHeight-box.top+8+"px";
 const scroll=m.querySelector(".chlist");scroll.scrollTop=was||0;if(on)chEl("chopt"+chAt).scrollIntoView({block:"nearest"});if(chAt<1)scroll.scrollTop=0}
const chPickRow=r=>r.o?chPick(r.o):chThere(r);
// the typed words become the label; `on`: how far past them the cursor is
function chPut(hit,o,node,at,on){const tail=node.splitText(at);node.data=node.data.slice(0,at-hit.typed.length);
 const s=h("span",{class:"chsec",contenteditable:"false","data-section":o.section,"data-song":hit.song,style:"background:"+sectionColor(o.name),title:o.name+" of "+hit.title},o.name);
 node.after(s);if(!node.data)node.remove();if(!tail.data)tail.data="\u00a0",on=1;chMenuShut();getSelection().collapse(tail,Math.min(on,tail.data.length));chReady()}
function chPick(o,then){const H=chHit;if(!H)return;if(then)H.node.insertData(H.at,then);chPut(H,o,H.node,H.at,then?then.length:/^[\s\u00a0]/.test(H.node.data.slice(H.at))?1:0);chInput.focus()}
function chKey(e){if(e.isComposing)return;if(!(e.metaKey||e.ctrlKey))e.stopPropagation();           // the page's own keys (space plays, arrows move) aren't for here
 const H=chHit,rows=chList(),n=rows.length,low=chRest();
 if(n||chNeed){if(e.key==="ArrowDown"||e.key==="ArrowUp"){e.preventDefault();if(n){const k=n-low;chAt=(chAt-low+(e.key==="ArrowDown"?1:-1)+k)%k+low;chMenu()}return}
  if(e.key==="Enter"&&(chNeed||rows[chAt])||e.key==="Tab"&&rows[chAt]){e.preventDefault();if(rows[chAt])chPickRow(rows[chAt]);return}
  if(e.key==="Escape"||e.key==="Backspace"&&chNeed&&!chInput.textContent){e.preventDefault();chAskN++;chMenuShut();return}
  if(H&&H.sure&&!chAt&&(e.key===" "||e.key===","||e.key===".")){e.preventDefault();chPick(H.options[0],e.key===" "?"\u00a0":e.key);return}}
 if(e.key==="Enter"){e.preventDefault();chGo()}}

// ---- a change: listen, look, apply, undo
const chMixed=c=>c.kind==="mix",chWord=c=>chServed(c)?c.day:chMixed(c)?"Mix: "+c.short:c.short+", "+clock(c.seconds)+(c.update?" · changes this arrangement":c.saving?" · new arrangement"+(c.start?" from "+c.start:""):"");
const chDone=c=>chServed(c)?(c.rows.length>2?c.day+" has the "+c.name:c.day+" is changed: "+c.short):chMixed(c)?(c.used?c.day+" now plays "+c.title+" with the mix “"+c.name+"”":"The mix “"+c.name+"” is saved with "+c.title):c.used?c.day+" now plays "+c.name:c.name+" is saved with "+c.title;
// the song's window when the Song editor has it: saved first, since it reads the song again afterwards
async function chSave(what,t){const c=t.change,w=chServed(c)?null:openInEditor({folder:c.song});let session="";
 if(w){if(w.bwDirty()&&!(await askLeave("“"+c.title+"” is open in the Song editor with unsaved changes. It opens again after this.",()=>w.bwSave())))return;session=w.bwSession()}
 chDoing=what;chDraw();const ok=await chDo(what,{id:t.id,session});chDoing="";
 if(ok){chHush();if(w)loadEditor(c.song,null,what==="apply"&&!chMixed(c)?c.name:null,true,true);secsNow++;loadLibrary(true);if(SV.P&&SV.plan===c.plan)await loadPlanQuiet()}
 chDraw();if(!ok&&chErr)toast(chErr,true)}
function chShow(c,where){if(chServed(c)&&c.at.between&&where!=="song"){if(SV.plan!==c.plan)setService(c.st,c.plan);if(SV.P)SV.sel="t"+c.at.between;else SV.selAfterLoad=c.at.between;if(view==="services")render();else go("services");return}
 if(where==="song"){if(chMixed(c)||view!=="editor"||ed.folder!==c.song)openEditor(c.song,chMixed(c)?"stems":"arrange");return}
 if(SV.plan!==c.plan)setService(c.st,c.plan);const i=SV.P?SV.P.items.findIndex(r=>String(r.id)===c.item):-1;if(i>=0)SV.sel="r"+i;else if(!SV.P)SV.selAfterLoad=c.item;if(view==="services")render();else go("services")}
function chHush(){clearTimeout(CHP.timer);for(const s of CHP.srcs)try{s.stop()}catch(e){}const was=CHP.id;if(CHP.bar){LS.cancel=true;LS.busy=false;CHP.bar.stop();CHP.bar=null}
 CHP.srcs=[];CHP.id=0;if(was)chDraw()}
// what the change would sound like: the song mixed in its new order, in the service's key and tempo, as Listen does it
async function chListen(t){const c=t.change;if(CHP.id){const same=CHP.id===t.id;chHush();if(same)return}
 if(LS.busy){toast("Another mix is being made. Stop that one first.");return}
 lsStop();lsWake();const job=LS.job=(LS.job||0)+1;CHP.id=t.id;LS.busy=true;LS.cancel=false;LS.key="chat";LS.err="";const bar=CHP.bar=progBar();bar.set(0.01,"Getting ready");chDraw();
 const mine=()=>CHP.id===t.id&&CHP.bar===bar;
 try{let S={id:c.song,title:c.title,steps:0,mix:null,bpm:c.tempo,play_bpm:c.tempo},pitch=false;
  if(c.used&&SV.plan===c.plan){const info=await lsListen([c.item]),x=info.songs[c.item];if(x){S=x;pitch=info.pitch}}
  const mix=await lsMix(chMixed(c)?{...S,mix:{tracks:c.tracks}}:{...S,sequence:c.sequence},null,pitch,(f,x)=>{if(mine())bar.set(f,x)},0.05,0.95);if(!mine())return;
  const ac=lsCtx();await lsResume(ac);if(!mine())return;const gains=lsGains(ac),t0=ac.currentTime+0.05,rate=S.play_bpm/S.bpm;let len=0;
  for(const k of ["song","click","guide"]){if(!mix[k])continue;const s=ac.createBufferSource();s.buffer=mix[k];s.playbackRate.value=rate;s.connect(gains[k]);s.start(t0);CHP.srcs.push(s);len=Math.max(len,mix[k].duration/rate)}
  CHP.timer=setTimeout(chHush,len*1000+100)}
 catch(e){if(mine()){CHP.id=0;toast("Couldn't play it: "+e.message,true)}}
 finally{if(CHP.bar===bar){bar.stop();CHP.bar=null;if(job===LS.job)LS.busy=false}chDraw()}}
const chListenBtn=(t,small)=>{const on=CHP.id===t.id,busy=on&&!!CHP.bar;return h("button",{class:"btn play"+(small?" small":"")+(on&&!busy?" on":""),title:busy?"Stop mixing":"Hear it before you apply it",onclick:()=>chListen(t)},busy?"Stop mixing":on?"■ Stop":"▶ Listen")};
const chBtns=(t,small)=>[h("button",{class:"btn"+(small?" small":""),disabled:!!chDoing||null,onclick:()=>{chHush();chDo("cancel",{id:t.id})}},"Cancel"),
 h("button",{class:"btn primary"+(small?" small":""),disabled:!!chDoing||null,onclick:()=>chSave("apply",t)},chDoing==="apply"?"Saving…":"Apply")];
const chUndo=(t,small)=>h("button",{class:"btn"+(small?" small":""),disabled:!!chDoing||null,onclick:()=>chSave("undo",t)},chDoing==="undo"?"Undoing…":"Undo");
const chState=c=>({new:h("span",{class:"chtag attn",text:"Not saved yet"}),applied:h("span",{class:"chtag ok"},svg(CHICON.check,13),"Applied"),undone:h("span",{class:"chtag",text:"Undone"}),cancelled:h("span",{class:"chtag",text:"Cancelled"}),replaced:h("span",{class:"chtag",text:"Replaced below"})}[c.status]);
// both orders on one scale, so a shorter one looks shorter; a part on another one's tracks says whose ("V1 ♪V3")
function chBars(c){const own=(SECS[c.song]&&SECS[c.song].got||{}).colors,sum=x=>x.reduce((n,y)=>n+y[1],0),most=Math.max(sum(c.now),sum(c.then));
 const bar=(name,x)=>[h("span",{text:name}),h("div",{class:"chbar",role:"img","aria-label":name+": "+x.map(y=>y[0]+(y[2]?" with bars from "+[...new Set(y[2].map(z=>z[2]))].join(" and "):"")).join(", ")},h("div",{style:"width:"+100*sum(x)/most+"%"},
  ...x.map(([n,b,lent])=>h("span",{style:"flex-grow:"+b+";background:"+sectionColor(n,own),class:lent?"lent":null,title:n+" · "+fmtBpm(b)+(b===1?" bar":" bars")+(lent?lent.map(([a,k,w])=>"\n"+(k===1?"Bar "+(a+1):"Bars "+(a+1)+" to "+(a+k))+" from "+w).join(""):"")},h("i",{text:secTiny(n.replace(/ \((.* music|instrumental|no vocals)\)$/,""))}),/ \((instrumental|no vocals)\)$/.test(n)?h("small",{text:"no vocals"}):"",(m=>m?h("small",{text:"♪"+secTiny(m[1])}):"")(/ \((.*) music\)$/.exec(n)),...(lent||[]).map(([a,k,w])=>h("b",{style:"left:"+100*a/b+"%;width:"+100*k/b+"%;background:"+sectionColor(w,own)})),lent?h("small",{text:"♪"+[...new Set(lent.map(z=>secTiny(z[2])))].join(" ")}):""))))];
 return h("div",{class:"chbars"},...bar("Now",c.now),...bar(c.name,c.then))}
// a mix: every track, the ones that are off or changed told apart, and outlined where that's new
const chMix=c=>h("div",{class:"chmix",role:"list","aria-label":"Tracks in "+c.name},...c.rows.map(r=>{const moved=r.on!==r.was_on||r.on&&r.db!==r.was_db;
 return h("span",{role:"listitem",class:(r.on?"":"off")+(moved?" moved":""),title:r.name+(r.on?" plays"+(r.db?", "+r.db+" dB":""):" is off")+(moved?" (different from now)":"")},r.name+(r.on&&r.db?" "+(r.db>0?"+":"−")+Math.abs(r.db)+" dB":""))}));
// a question with its answers as buttons; typing an answer works too
const chAsks=t=>h("div",{class:"chasks",role:"group","aria-label":"Answers"},...t.ask.map(a=>h("button",{class:"chsug",disabled:CH.busy||null,title:a.why||null,onclick:async()=>{if(!(await chSaved()))return;chHid=0;chDo("send",{parts:a.send,context:chSends()})}},
 a.send[0].section?h("i",{style:"background:"+sectionColor(a.label)}):"",a.label,a.why?h("em",{text:a.why}):"")));
// what a shorter version leaves out: nothing is picked ahead. Each section says the time it saves, and the new length follows the picks
const CHCUT={id:0,on:new Set()};
function chCut(t){const c=t.cut;if(CHCUT.id!==t.id){CHCUT.id=t.id;CHCUT.on=new Set()}
 const says=h("span",{class:"chcutsay",role:"status"}),go=h("button",{class:"btn small primary",onclick:async()=>{const out=c.rows.filter(r=>CHCUT.on.has(r.n));if(!out.length||!(await chSaved()))return;
  chHid=0;chDo("send",{parts:[{text:"Leave out "+out.map(r=>r.name+" (#"+r.n+")").join(", ")}],context:chSends()})}},"Leave these out");
 const tally=()=>{const left=c.rows.reduce((n,r)=>n+(CHCUT.on.has(r.n)?0:r.seconds),0),over=c.to?left-c.to:0;go.disabled=CH.busy||!CHCUT.on.size||CHCUT.on.size===c.rows.length;
  says.textContent=CHCUT.on.size===c.rows.length?"That leaves nothing to play":(CHCUT.on.size?clock(left)+" without "+(CHCUT.on.size===1?"it":"these"):clock(c.now)+" now")+(c.to?over>.5?", "+clock(over)+" over "+clock(c.to):", within "+clock(c.to):"")};
 const list=h("div",{class:"chasks chcut",role:"group","aria-label":"Sections to leave out"},...c.rows.map(r=>h("button",{class:"chsug"+(CHCUT.on.has(r.n)?" on":""),"aria-pressed":CHCUT.on.has(r.n)?"true":"false",disabled:CH.busy||null,
  onclick:e=>{const b=e.currentTarget,on=!CHCUT.on.has(r.n);CHCUT.on[on?"add":"delete"](r.n);b.classList.toggle("on",on);b.setAttribute("aria-pressed",on?"true":"false");tally()}},h("i",{style:"background:"+sectionColor(r.name)}),h("span",{text:r.name}),h("em",{text:clock(r.seconds)}))));
 tally();return h("div",{class:"chcutbox"},list,h("div",{class:"chcutgo"},says,go))}
// a change to the service: what each thing was, and would be
const chWas=c=>h("dl",{class:"chwas"},...c.rows.flatMap((r,i)=>[c.rows.some(x=>x.of!==c.rows[0].of)&&(!i||c.rows[i-1].of!==r.of)?h("dt",{class:"chof",text:r.of}):"",h("dt",{text:r.label}),h("dd",{},h("span",{class:"dim",text:r.was}),h("span",{class:"dim","aria-label":"becomes",text:"→"}),h("strong",{text:r.now}))].filter(Boolean)));
// an answer's facts as a table Bridgework filled in: the first few rows, and the rest when asked for
const CHALL=new Set();
function chTable(t){const T=t.table,all=CHALL.has(t.id)||T.rows.length<=T.first+1,more=T.rows.length-T.first;
 return h("div",{class:"chtable"},h("table",{},h("thead",{},h("tr",{},...T.head.map(x=>h("th",{scope:"col",text:x})))),h("tbody",{},...(all?T.rows:T.rows.slice(0,Math.max(T.first,(T.on||0)+1))).map((r,i)=>h("tr",{class:i===T.on?"on":null},...r.map(x=>h("td",{text:x})))))),
  T.note?h("div",{class:"chnote",text:T.note}):"",T.rows.length>T.first+1?h("button",{class:"chmorerows","aria-expanded":all?"true":"false",onclick:()=>{all?CHALL.delete(t.id):CHALL.add(t.id);chDraw()}},all?"Show fewer":"Show "+more+" more "+T.of):"")}
// what the chat can't do itself: buttons to where it's done, the ones typing it would find
function chWhere(t){const at=findMatch(t.place,{here:fdHere(),inService:fdInService}).filter(r=>r.p).slice(0,3);
 return at.length?h("div",{class:"chasks",role:"group","aria-label":"Where it’s done"},...at.map(r=>h("button",{class:"chsug",onclick:()=>chThere({p:r.p})},r.p.t,h("em",{text:r.p.in+(r.p.at?" › "+r.p.at:"")})))):""}
// what the page makes itself (chat_files.py): nothing starts until its button is pressed, and then it's the page's own Build or
// Export, in its own window. `go` false: the window only, to change something first
let chMaking=false;
const chUntil=(ok,ms)=>new Promise(done=>{const end=Date.now()+ms,look=()=>{let got=null;try{got=ok()}catch(e){}if(got||Date.now()>end)done(got||null);else setTimeout(look,120)};look()});
async function chMake(t,go_){const r=t.run;if(chMaking)return;
 if(SV.building||SX&&SX.busy){toast(SV.building?"The Live set is being built. This can start when it’s done.":"Rehearsal tracks are being exported. This can start when they’re done.");return}
 if(!(await chSaved()))return;chHush();chHid=t.id;chMaking=true;chDraw();
 try{if(r.what==="song"){const there=()=>{const w=view==="editor"&&ED.tab&&openInEditor({folder:r.song});return w&&w.bwRehearse?w:null};
   if(ed.folder===r.song)go("editor",enc(r.song));else openEditor(r.song);
   const w=await chUntil(there,60000);if(w)await w.bwRehearse(r,go_);else if(view==="editor")toast("The Song editor didn’t open. Try again.",true);return}
  if(SV.plan!==r.plan)setService(r.st,r.plan);go("services");
  const P=await chUntil(()=>SV.plan===r.plan&&!SV.loading&&!SV.saving&&SV.P,60000);if(!P){toast("The service didn’t open. Try again.",true);return}
  if(r.what==="build"){if(P.missing)toast("A song here isn’t in the Library yet, so the set can’t be built.",true);else buildService();return}
  await setExportOpen(r);if(go_&&SX&&SX.asked===r){const b=document.querySelector("#setx .btn.primary:not([disabled])");if(b)b.click()}}
 finally{chMaking=false;chDraw()}}
const chMakeBtns=(t,small)=>[t.run.what==="build"?"":h("button",{class:"btn"+(small?" small":""),disabled:chMaking||null,title:"Opens the export window with this filled in",onclick:()=>chMake(t,false)},"Options…"),
 h("button",{class:"btn primary"+(small?" small":""),disabled:chMaking||null,onclick:()=>chMake(t,true)},t.run.button)];
const chRunCard=(t,last)=>h("section",{class:"chcard"+(last?"":" past"),"aria-label":t.run.title+": "+t.run.name},
 h("div",{class:"chcardhead"},h("strong",{text:t.run.title+": "+t.run.name})),h("div",{class:"chfacts"},...t.run.facts.map(f=>h("div",{text:f})),chWaits()?h("div",{class:"amber",text:"A change above isn’t applied yet, so it won’t be in this."}):""),
 h("div",{class:"chbtns"},h("span",{class:"grow"}),...chMakeBtns(t)));
const chWaits=()=>CH.turns.some(t=>t.change&&t.change.status==="new");
const chLook=c=>chServed(c)?chWas(c):chMixed(c)?chMix(c):chBars(c);
function chCard(t){const c=t.change,d=c.seconds-c.was_seconds,open=c.status==="new",facts=chServed(c)?["In "+c.called+". The song and other services stay as they are."]:chMixed(c)?[c.used?"Used in "+c.called:"Saved with the song, not used in a service",c.first?"It’s the song’s first mix, so other services use it too unless they pick another":""].filter(Boolean):[c.saving,c.follows,d?clock(Math.abs(d))+(d<0?" shorter":" longer")+" than "+(c.used?"now":"the whole song"):"",c.used?"":c.update?"Not used in a service":"Saved with the song, not used in a service"].filter(Boolean);
 return h("section",{class:"chcard"+(open||c.status==="applied"?"":" past"),"aria-label":c.title+": "+c.name},
  h("div",{class:"chcardhead"},h("strong",{text:c.title+": "+c.name}),h("span",{class:"dim",text:chServed(c)?"This service":chMixed(c)?"Mix":clock(c.seconds)}),h("span",{class:"grow"}),chState(c)),
  chLook(c),facts.length?h("div",{class:"chfacts"},...facts.map(f=>h("div",{text:f}))):"",
  open&&CHP.id===t.id&&CHP.bar?CHP.bar.el:"",
  open?h("div",{class:"chbtns"},chServed(c)?"":chListenBtn(t),c.used?h("button",{class:"btn",onclick:()=>chShow(c,"service")},"Show in service"):h("button",{class:"btn",onclick:()=>chShow(c,"song")},"Show song"),h("span",{class:"grow"}),...chBtns(t)):
   c.status==="applied"?h("div",{class:"chbtns"},chUndo(t),c.used?h("button",{class:"btn",onclick:()=>chShow(c,"service")},"Open service"):h("button",{class:"btn",onclick:()=>chShow(c,"song")},"Open song")):"")}

// ---- drawing it. Only what changed since is drawn again, so the page keeps its place while it works
const chTime=()=>h("span",{class:"chtime dim",text:clock(CH.seconds)}),chNeeds=()=>h("button",{class:"btn small warn",onclick:()=>go("settings","model")},"Set up the model");
const chOpen=()=>h("button",{class:"chopen",title:"Open in Chat: the same conversation, over the whole page","aria-label":"Open in Chat",onclick:()=>go("chat")},svg(CHICON.out,15));
// how long ago a message was: shown while it's pointed at, and worked out again each time it is
function chAgo(t){const at=new Date(t.at*1000),m=Math.floor((Date.now()-at)/60000),H=Math.floor(m/60),d=Math.round((new Date().setHours(0,0,0,0)-new Date(at).setHours(0,0,0,0))/864e5);
 return m<1?"just now":m<60?m+(m===1?" minute ago":" minutes ago"):H<24?H+(H===1?" hour ago":" hours ago"):d===1?"yesterday":d+" days ago"}
const chWhen=t=>new Date(t.at*1000).toLocaleString([],{weekday:"short",month:"short",day:"numeric",hour:"numeric",minute:"2-digit"});
function chTimed(el,t){const when=h("time",{class:"chago",title:chWhen(t),text:chAgo(t)});el.append(when);el.addEventListener("pointerenter",()=>{when.textContent=chAgo(t)});return el}
const chSaid=(t,text)=>h("span",{class:"chsaid",onpointerenter:e=>{e.currentTarget.title=chAgo(t)},text});
function chLog(){const out=[];
 for(const t of CH.turns){if(t.who==="you"){out.push(chTimed(h("div",{class:"chyou"},...t.parts.map(p=>p.section?h("span",{class:"chsec",style:"background:"+sectionColor(p.name),text:p.name}):p.text.replace(/ \(#\d+\)/g,""))),t));continue}
  out.push(chTimed(h("div",{class:"chthem"},h("div",{class:t.error&&t.error!=="stopped"?"amber":"",text:t.text}),t.error==="model"?h("div",{},chNeeds()):"",t.ask&&t===CH.turns[CH.turns.length-1]?chAsks(t):"",t.cut&&t===CH.turns[CH.turns.length-1]?chCut(t):"",t.place?chWhere(t):"",t.table?chTable(t):"",t.run?chRunCard(t,t===CH.turns[CH.turns.length-1]):"",t.change?chCard(t):"",t.change&&t.change.status==="applied"?h("div",{text:"Done. "+chDone(t.change)+"."+(t.change.used?" Build the Live set when you’re ready.":"")}):""),t))}
 if(CH.busy)out.push(h("div",{class:"chthem",role:"status"},...CH.steps.map(s=>h("div",{class:"chstep"+(s.done?" done":"")},s.done?svg(CHICON.check,17):h("span",{class:"spinr"}),h("span",{text:s.text}),s.done?"":chTime())),h("div",{},h("button",{class:"btn",onclick:()=>chDo("stop")},"Stop"))));
 return out}
// the rows over the strip's box: what it's doing, the change, or the answer
function chRows(){const t=CH.turns[CH.turns.length-1],wait=CH.turns.filter(t=>t.change&&t.change.status==="new");if(!t)return [];
 return [...wait.flatMap(chRow),...(wait.includes(t)||t.who==="you"||t.id<=chHid?[]:chRow(t))]}
function chRow(t){const c=t.change;
 const shut=h("button",{class:"chopen",title:"Close","aria-label":"Close",onclick:()=>{chHid=t.id;chDraw()}},svg(CHICON.x,15));
 if(c&&c.status==="new"){const at=view==="editor"?"song":view==="services"?"service":"";return [h("div",{class:"chrow chchange"},h("strong",{class:"chname",text:c.title+": "+c.name}),h("span",{class:"chwhat",text:chWord(c),title:t.text}),chState(c),h("span",{class:"grow"}),chServed(c)?"":chListenBtn(t,true),
   chServed(c)?h("button",{class:"btn small",onclick:()=>chShow(c,"service")},"Show in service"):c.used?h("div",{class:"seg",role:"group","aria-label":"Where to look at it"},...[["service","Service"],["song","Song"]].map(([k,l])=>h("button",{class:at===k?"on":"","aria-pressed":at===k?"true":"false",onclick:()=>chShow(c,k)},l))):"",...chBtns(t,true)),
  h("div",{class:"chrow chlook"},CHP.id===t.id&&CHP.bar?CHP.bar.el:chLook(c))]}
 if(c&&c.status==="applied")return [h("div",{class:"chrow"},svg(CHICON.check,18),h("span",{class:"chname",text:chDone(c)}),chUndo(t,true),h("span",{class:"grow"}),shut)];
 if(c&&c.status!=="undone")return [];
 if(t.cut)return [h("div",{class:"chrow chtext",role:"status"},chSaid(t,t.text),shut),h("div",{class:"chrow"},chCut(t))];
 if(t.ask)return [h("div",{class:"chrow chtext",role:"status"},chSaid(t,t.text),shut),h("div",{class:"chrow"},chAsks(t))];
 if(t.run)return [h("div",{class:"chrow"},h("strong",{class:"chname",text:t.run.title+": "+t.run.name}),h("span",{class:"chwhat",text:t.run.facts.join(" "),title:t.run.facts.join("\n")}),h("span",{class:"grow"}),...chMakeBtns(t,true),shut)];
 if(t.table)return [h("div",{class:"chrow chtext",role:"status"},chSaid(t,t.text),shut),h("div",{class:"chrow chtablerow"},chTable(t))];
 if(t.place)return [h("div",{class:"chrow chtext",role:"status"},chSaid(t,t.text),shut),h("div",{class:"chrow"},chWhere(t))];
 return [h("div",{class:"chrow chtext"+(t.error&&t.error!=="stopped"?" amber":""),role:"status"},chSaid(t,c?"Undone. "+c.title+" is as it was.":t.text),t.error==="model"?chNeeds():"",shut)]}
function chDraw(){const full=chEl("chatview"),strip=chEl("chstrip"),on=view==="chat",brand=chEl("brand");
 full.hidden=!on;strip.hidden=!chStripped();document.body.classList.toggle("haschat",!strip.hidden);brand.classList.toggle("on",on);on?brand.setAttribute("aria-current","page"):brand.removeAttribute("aria-current");
 if(CH.rev<0&&!CH.asked){CH.asked=true;chLoad()}
 if(!on&&strip.hidden){chMenuShut();return}
 document.querySelectorAll(".chtime").forEach(e=>{e.textContent=clock(CH.seconds)});
 const ctx=chContext(),P=SV.P,looks=chLooks=chLooking(),sig=JSON.stringify([view,looks,CH.rev,CH.busy,CH.model,ctx,P&&P.plan.dates,chHid,chDoing,chErr,CHP.id,!!CHP.bar,CHP.srcs.length,[...CHALL],chMaking]);if(sig===chDrawn)return;
 const moved=chDrawn&&JSON.parse(chDrawn)[0]!==view;chDrawn=sig;
 const typing=document.activeElement===chInput,chips=[P?h("span",{class:"chctx"+(on?"":" chmore"),title:"Changes are to this service unless you name another",text:[P.plan.dates,svcFolder()].filter(Boolean).join(" · ")}):"",...["song","arrangement","section"].filter(k=>looks[k]).map(k=>chLabel(k,looks[k]))];
 const err=chErr?h("div",{class:"chrow chtext amber",role:"alert"},h("span",{class:"chsaid",text:chErr})):"",set=CH.model===""?chNeeds():"";
 if(on){const empty=!CH.turns.length&&!CH.busy,was=full.querySelector(".chlog"),top=was?was.scrollTop:0,end=was&&was.scrollHeight-was.scrollTop-was.clientHeight<40;
  chInput.dataset.ask=empty?CHASK:"Ask for a change, like “skip the instrumental”, or type a place to go";chPh();
  const box=h("div",{class:"chbox"},chInput,h("div",{class:"chunder"},h("span",{class:"dim",text:"Working on"}),...chips,P||ctx.title?"":h("span",{class:"chctx",text:"No service open"}),h("span",{class:"grow"}),set,chSend));
  full.className=empty?"fresh":"";const log=empty?"":h("div",{class:"chlog"},h("div",{class:"chcol"},...chLog()));
  full.replaceChildren(...[empty?h("h1",{text:"What are we changing?"}):h("div",{class:"chtop"},h("button",{class:"btn small",onclick:()=>{chHush();chDo("clear")}},"New chat")),log,
   h("div",{class:"chcol chdock"},err,box,empty?h("div",{class:"chsugs"},...(ctx.title?[["Tag "+ctx.title,"Tag "+ctx.title+", starting from "],["Leave out a section","Play "+ctx.title+" without the "],["Make a mix","Make a mix of "+ctx.title+" without the "],["When was it last played?","When was "+ctx.title+" last played, and in what key?"]]:[["Tag a song","Tag "]]).concat([["What’s in this service?","What’s in this service?"],["Where do I…?","Where do I "]]).map(([l,t])=>h("button",{class:"chsug",onclick:()=>chSay(t)},l))):"")].filter(Boolean));
  const last=CH.turns.length?CH.turns[CH.turns.length-1].id:0;if(log)log.scrollTop=!was||moved||end||last!==chLastTurn?log.scrollHeight:top;chLastTurn=last}
 else{chInput.dataset.ask="Ask for a change";chPh();
  strip.replaceChildren(...(CH.busy?[h("div",{class:"chrow",role:"status"},h("span",{class:"spinr"}),h("span",{class:"chname",text:(CH.steps[CH.steps.length-1]||{text:"Starting"}).text}),chTime(),h("span",{class:"chwhat dim",text:([...CH.turns].reverse().find(t=>t.who==="you")||{}).text||""}),h("span",{class:"grow"}),chOpen(),h("button",{class:"btn small",onclick:()=>chDo("stop")},"Stop"))]:
   [...chRows(),err,h("div",{class:"chrow chtype"},chInput,set,h("span",{class:"chctxs"},h("span",{class:"chmore chwork dim",text:"Working on"}),...chips),chOpen(),chSend)].filter(Boolean)))}
 if(typing&&chInput.isConnected&&document.activeElement!==chInput)chFocus()}

setInterval(()=>{if(view==="editor"&&!document.hidden&&JSON.stringify(chLooking())!==JSON.stringify(chLooks))chDraw()},300);         // the editor doesn't say when its playhead or its pick moves

// ---- Settings > Local model
let LM=null,lmT=null,lmTry=null;
async function loadModel(){clearTimeout(lmT);let next;try{next=await api("/api/chat/model?start=1")}catch(e){next={error:e.message}}lmTake(next)}
function lmTake(next){clearTimeout(lmT);const same=JSON.stringify(next)===JSON.stringify(LM);LM=next;CH.model=next.model==null?CH.model:next.model;
 if(next.job&&next.job.running)lmT=setTimeout(async()=>{let n;try{n=await api("/api/chat/model")}catch(e){return}lmTake(n)},700);
 if(!same&&view==="settings"&&setTab==="model")keepFocus(render)}
async function lmDo(what,body){lmTry=null;try{lmTake(await api("/api/chat/model"+(what?"/"+what:""),body||{}))}catch(e){LM=Object.assign({},LM,{failed:e.message})}render()}
async function lmTest(){lmTry={busy:true};render();try{lmTry=await api("/api/chat/model/try",{})}catch(e){lmTry={error:e.message}}await loadModel();render()}
function modelSettings(sec){if(!LM){loadModel();return [sec("lm-h","Model","What answers in the chat",h("p",{class:"empty",text:"Looking…"}))]}
 if(LM.error)return [sec("lm-h","Model","What answers in the chat",h("p",{class:"empty",text:LM.error}))];
 const M=LM,job=M.job||{},other=!!M.address,pick=M.models.find(m=>m.id===M.model),choose=(on,label,val,body)=>h("button",{class:"btn small"+(on?" on":""),"aria-pressed":on?"true":"false",onclick:()=>lmDo("",body)},label);
 const need=!M.installed&&!other;
 const row=m=>{const on=m.id===M.model,busy=job.running&&job.model===m.id;
  return h("div",{class:"lmrow"+(on?" on":"")},h("div",{class:"grow"},h("div",{},h("strong",{text:m.name}),m.bytes?h("span",{class:"dim",text:"  "+fmtBytes(m.bytes)}):""),m.about?h("div",{class:"dim",style:"font-size:12px",text:m.about}):"",
    busy?h("div",{role:"status",style:"margin-top:8px"},h("div",{class:"progtrack"+(job.part==null?" busy":"")},h("div",{class:"progfill",style:job.part==null?null:"width:"+100*job.part+"%"})),h("div",{class:"dim",style:"font-size:12px;margin-top:4px",text:job.step+(job.part==null?"…":" · "+Math.floor(100*job.part)+"%")})):""),
   busy?h("button",{class:"btn small",onclick:()=>lmDo("stop")},"Stop"):
   !m.have?h("button",{class:"btn small",disabled:job.running||need||null,onclick:()=>lmDo("download",{model:m.id})},"Download"):
   [on?h("span",{class:"green",text:"● In use"}):h("button",{class:"btn small",onclick:()=>lmDo("",{model:m.id})},"Use"),
    other?"":h("button",{class:"btn small",title:"Delete it from this Mac",onclick:async()=>{if(await ask("Delete "+m.name+" from this Mac? It can be downloaded again.","Delete",{danger:true}))lmDo("remove",{model:m.id})}},"Delete")])};
 const say=LM.failed||(job.error&&!job.running?job.error:"")||M.why;
 const model=sec("lm-h","Model","What answers in the chat, on this Mac",h("div",{class:"lmlist"},
  need?h("div",{class:"lmrow"},h("div",{class:"grow"},h("strong",{text:"Ollama"}),h("div",{class:"dim",style:"font-size:12px",text:"The program that runs the model. Installed with Homebrew."}),
    job.running&&job.kind==="install"?h("div",{role:"status",class:"mono dim",style:"font-size:12px;word-break:break-all",text:job.step+"… "+job.line}):""),
   h("button",{class:"btn primary",disabled:job.running||!M.brew||null,onclick:()=>lmDo("install")},job.running&&job.kind==="install"?"Installing…":"Install")):"",
  need&&!M.brew?h("div",{class:"ro-note"},"Installing needs Homebrew, which isn't on this Mac. Get it from ",h("a",{href:"https://brew.sh",target:"_blank",rel:"noopener"},"brew.sh"),", then ",h("button",{class:"btn small",onclick:loadModel},"check again"),"."):"",
  ...M.models.map(row),!M.models.length?h("p",{class:"empty",text:M.running?"That program has no models yet.":"No models to show."}):"",
  say?h("div",{class:"errbox",role:"alert",text:say}):"",
  h("div",{class:"ro-note",text:"Which model is best for this isn't settled yet. They run on this Mac with nothing sent anywhere, and there's no account. One uses roughly its download size in memory while it's loaded, so on a 16 GB Mac close what you can before using it next to Ableton."})));
 const T=lmTry,test=sec("lmt-h","Try it","Asks the model for something small, the way the chat does",h("div",{class:"optrow"},
  h("button",{class:"btn",disabled:!M.ready||T&&T.busy||null,onclick:lmTest},T&&T.busy?"Asking…":"Ask it something"),
  !M.ready?h("span",{class:"dim",text:pick&&!pick.have?"Download it first.":"Pick a model first."}):!T||T.busy?h("span",{class:"dim",text:"The first answer takes longest, while the model loads."}):
  T.error?h("span",{class:"amber",role:"alert",text:T.error}):h("span",{class:T.works?"green":"amber",role:"status",text:T.works?"● It works. Answered in "+T.seconds+" seconds.":"It answered in "+T.seconds+" seconds, but didn't use the action it was given. Try another model."})),
  M.loaded?h("div",{class:"optrow",style:"margin-top:12px"},h("span",{class:"dim",text:"It's using "+fmtBytes(M.loaded)+" of memory now."}),h("button",{class:"btn small",onclick:()=>lmDo("unload")},"Free it now")):"");
 const addr=h("input",{class:"in wide mono",id:"lmaddr",value:M.address,placeholder:"http://localhost:1234"});
 const how=sec("lmh-h","How it runs","",h("div",{class:"form"},
  ...(other?[]:[h("span",{class:"dim",text:"Stays loaded"}),h("div",{class:"optrow",role:"group","aria-label":"Stays loaded"},...[[0,"Not at all"],[5,"5 minutes"],[30,"30 minutes"]].map(([v,l])=>choose(M.keep===v,l,v,{keep:v})),h("span",{class:"dim",text:"after an answer. Longer answers the next one sooner, but keeps the memory."}))]),
  h("span",{class:"dim",text:"Thinks first"}),h("div",{class:"optrow",role:"group","aria-label":"Thinks first"},choose(!M.think,"No",0,{think:false}),choose(M.think,"Yes",1,{think:true}),h("span",{class:"dim",text:"Yes is slower, and not every model can."})),
  h("label",{class:"dim",for:"lmaddr",text:"Another program"}),h("div",{class:"optrow",style:"flex-wrap:nowrap"},addr,h("button",{class:"btn small",style:"white-space:nowrap",onclick:()=>lmDo("",{address:addr.value})},"Use it"),other?h("button",{class:"btn small",style:"white-space:nowrap",onclick:()=>lmDo("",{address:""})},"Back to Ollama"):""),
  h("div",{class:"full ro-note",text:"For a model you already run with LM Studio, mlx-lm or llama.cpp: start its server, then put its address here. It has to be on this Mac."})));
 return [model,test,knowsSettings(sec),how]}
// the very text the model is sent, to read. Asked for again each time the page opens: the last message changes it
let LK=null,lkAt=0,lkNotes=null,lkSaid="";          // lkNotes: notes typed and not saved yet
async function loadKnows(){try{LK=await api("/api/chat/knows")}catch(e){LK={error:e.message}}if(view==="settings"&&setTab==="model")keepFocus(render)}
function knowsSettings(sec){if(Date.now()-lkAt>3000){lkAt=Date.now();loadKnows()}
 const draft=()=>lkNotes!=null&&LK&&lkNotes!==LK.notes,save=h("button",{class:"btn primary",onclick:async()=>{const sent=lkNotes;lkSaid="";try{await api("/api/chat/model",{notes:sent});if(lkNotes===sent)lkNotes=null;lkSaid="Saved"}catch(e){lkSaid=e.message}await loadKnows()}},"Save notes"),
  said=h("span",{class:lkSaid==="Saved"?"green":"amber",role:"status",text:lkSaid});save.disabled=!draft();
 const part=(title,about,...body)=>h("div",{class:"lkpart"},h("h4",{text:title}),h("div",{class:"dim",text:about}),...body),K=LK;
 return sec("lmk-h","What it knows","Your notes, and what the model is told",...(!K||K.error?[h("p",{class:"empty",text:K?K.error:"Looking…"})]:[
  part("Your notes","What your words mean and how you like things done. They’re added to the instructions below, from your next message on.",
   h("textarea",{class:"in wide lknotes",id:"lknotes",rows:"4",maxlength:"1500","aria-label":"Your notes",placeholder:"One per line, like: Down chorus means the quiet one",value:lkNotes??K.notes,oninput:e=>{lkNotes=e.target.value;lkSaid="";said.textContent="";save.disabled=!draft()}}),
   h("div",{class:"optrow",style:"margin-top:8px"},save,said)),
  part("Its instructions","Sent with every message, word for word. These come with Bridgework and can’t be changed here.",h("div",{class:"lktext",tabindex:"0",role:"region","aria-label":"Its instructions",text:K.instructions})),
  part("What it can use","It can look things up and show you a change. Only you can apply one.",h("dl",{class:"lkacts"},...K.actions.flatMap(a=>[h("dt",{text:a.name}),h("dd",{text:a.about})]))),
  part("What it was told with your last message","Bridgework looks up the service and song first, so the model doesn’t have to.",K.told?h("div",{class:"lktext",tabindex:"0",role:"region","aria-label":"Told with your last message",text:K.told}):h("p",{class:"empty",text:"Nothing yet. Ask something in the chat, then look here."})),
  h("div",{class:"ro-note",text:"It also gets the last few messages of the chat, and can look up your other songs and services. Your notes stay. The rest starts over with a new chat, or when Bridgework quits."})]))}
