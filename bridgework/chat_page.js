// ---- the chat (chat.py) -------------------------------------------------------------
// One conversation in two places: the whole page (#chat, from the logo) and the strip along the bottom of the Song
// editor and the service. The box it's typed in is one element that moves between them, so what's typed comes along.
// A change is only shown: Apply saves it. Put into app_page.html by app.app_page().
let CH={rev:-1,busy:false,seconds:0,steps:[],turns:[],model:null},chT=null,chHid=0,chDoing="",chErr="",chDrawn="",chLastTurn=0;
const CHP={id:0,srcs:[],timer:null,bar:null};          // a change being listened to
const CHICON={up:'<path d="M12 19V5M5 12l7-7 7 7"/>',out:'<path d="M15 4h5v5M20 4l-6 6M9 20H4v-5M4 20l6-6"/>',check:'<path d="M5 12l5 5L20 7"/>',x:'<path d="M6 6l12 12M18 6L6 18"/>'};
const chEl=id=>document.getElementById(id),chStripped=()=>view==="editor"||view==="services";
const chSet=s=>{CH=s;clearTimeout(chT);if(s.busy)chT=setTimeout(chLoad,400)};
// the change waiting for Apply, and whether a row of the service is the one it's to
const chPending=()=>{const t=[...CH.turns].reverse().find(t=>t.change);return t&&t.change.status==="new"?t.change:null};
const chIsFor=r=>{const c=chPending();return !!(c&&c.used&&r&&SV.plan===c.plan&&String(r.id)===c.item)};
async function chLoad(){let s;try{s=await api("/api/chat")}catch(e){clearTimeout(chT);if(CH.busy)chT=setTimeout(chLoad,2000);return}chTake(s)}
function chTake(s){const was=JSON.stringify(chPending());chSet(s);if(was!==JSON.stringify(chPending()))render();else chDraw()}
async function chDo(what,body){chErr="";try{chTake(await api("/api/chat/"+what,body||{}));return true}catch(e){chErr=e.message;chDraw();return false}}

// what a message is about when it doesn't say: the open service, and the song that's open or selected
function chContext(){const P=SV.P,rows=P?P.items:[],m=String(SV.sel||"").match(/^r(\d+)$/);let r=m?rows[+m[1]]:null;
 if(view==="editor"&&ed.folder){if(!r||r.folder!==ed.folder)r=rows.find(x=>x.folder===ed.folder)||null;const s=song(ed.folder);
  return {service:P?P.folder:"",song:ed.folder,item:r?String(r.id):"",title:s?s.title:""}}
 const on=r&&r.song&&r.folder;return {service:P?P.folder:"",song:on?r.folder:"",item:on?String(r.id):"",title:on?r.title:""}}

// ---- typing. A section picked from the list is a label in the box that holds the song's exact section
const chInput=h("div",{class:"chinput",id:"chinput",contenteditable:"true",role:"textbox","aria-label":"Ask Bridgework","aria-haspopup":"listbox",spellcheck:"false",
 oninput:()=>{if(!chInput.textContent.trim()&&!chInput.querySelector(".chsec"))chInput.textContent="";chErr="";chReady();chAsk()},onkeydown:chKey,onblur:()=>setTimeout(()=>{if(document.activeElement!==chInput)chMenuShut()},150),
 onpaste:e=>{e.preventDefault();document.execCommand("insertText",false,(e.clipboardData.getData("text/plain")||"").replace(/\s+/g," "))},
 ondrop:e=>e.preventDefault()});
const chSend=h("button",{class:"chsend",title:"Send","aria-label":"Send",onclick:()=>chGo()},svg(CHICON.up,17));
const chParts=()=>[...chInput.childNodes].map(n=>n.dataset&&n.dataset.section?{section:+n.dataset.section,name:n.textContent,song:n.dataset.song}:{text:n.textContent.replace(/\u00a0/g," ")});
const chReady=()=>{const on=!!chInput.textContent.trim();chSend.classList.toggle("on",on);chSend.disabled=!on};
async function chGo(){const parts=chParts();if(CH.busy||!parts.map(p=>p.text||p.name).join("").trim())return;
 chMenuShut();chHid=0;if(await chDo("send",{parts,context:chContext()})){chInput.textContent="";chReady()}}
function chSay(text){chInput.textContent=text;chReady();chFocus();chAsk()}
function chFocus(){if(view!=="chat"&&!chStripped()){go("chat");setTimeout(chFocus,0);return}
 chInput.focus();const s=getSelection();s.selectAllChildren(chInput);s.collapseToEnd()}
document.addEventListener("keydown",e=>{if((e.metaKey||e.ctrlKey)&&!e.shiftKey&&!e.altKey&&e.key.toLowerCase()==="k"){e.preventDefault();chFocus()}});
window.addEventListener("message",e=>{const fr=chEl("ed");if(e.data&&e.data.tb==="chat"&&fr&&e.source===fr.contentWindow){window.focus();chFocus()}});

// the song's sections, over the box, when what was just typed is shorthand for one ("ch2", "down chorus")
let chHit=null,chAskT=null,chAskN=0;
const chCaret=()=>{const s=getSelection(),n=s.anchorNode;return s.isCollapsed&&n&&n.nodeType===3&&n.parentNode===chInput?{node:n,at:s.anchorOffset}:null};
function chAsk(){clearTimeout(chAskT);const c=chCaret();if(!c){chAskN++;chMenuShut();return}
 // a space or a comma just after a word: whether the word was a clear one, asked at once so the next letters don't get in first
 const past=/[\w)][\s,.]$/.test(c.node.data.slice(0,c.at));
 chAskT=setTimeout(async()=>{const n=++chAskN,head=c.node.data.slice(0,c.at-(past?1:0));c.at=head.length;let before="";
  for(const k of chInput.childNodes){if(k===c.node)break;before+=k.textContent}
  let got={};if(/[\w]$/.test(head))try{got=await api("/api/chat/sections",{text:(before+head).replace(/\u00a0/g," "),context:chContext()})}catch(e){}
  const now=chCaret(),ok=got.typed&&got.typed.length<=head.length&&c.node.isConnected&&c.node.data.startsWith(head);
  // already typed on past a clear one: put it in where it was
  if(ok&&got.sure&&now&&now.node===c.node&&now.at>c.at&&/^[\s,.]/.test(c.node.data.slice(c.at))){chPut(got,got.options[0],c.node,c.at,now.at-c.at);return}
  if(n!==chAskN)return;
  if(!ok||!now||now.node!==c.node||now.at!==c.at){chMenuShut();return}
  chHit={...got,node:c.node,at:c.at,i:0};chMenu()},past?0:70)}
function chMenuShut(){chHit=null;const m=chEl("chmenu");if(m)m.remove();chInput.removeAttribute("aria-activedescendant")}
function chMenu(){const H=chHit,old=chEl("chmenu");if(!H){if(old)old.remove();return}
 const r=document.createRange();r.setStart(H.node,Math.max(0,H.at-H.typed.length));r.setEnd(H.node,H.at);const box=r.getBoundingClientRect(),cur=H.options[H.i],are=new Set(H.options.map(o=>o.section));
 const m=h("div",{id:"chmenu",onmousedown:e=>e.preventDefault()},
  h("div",{class:"chmini","aria-hidden":"true"},...H.sections.map(s=>h("span",{class:s.section===cur.section?"on":are.has(s.section)?"":"off",style:"flex-grow:"+s.bars+";background:"+sectionColor(s.name),title:s.name},s.bars>3?secTiny(s.name):""))),
  h("div",{role:"listbox","aria-label":"Sections of "+H.title},...H.options.map((o,i)=>h("button",{role:"option",id:"chopt"+i,class:i===H.i?"on":"","aria-selected":i===H.i?"true":"false",onclick:()=>{chPick(o)}},
   h("i",{style:"background:"+sectionColor(o.name)}),h("span",{text:o.name}),h("em",{text:o.why})))),
  h("div",{class:"chfoot",text:H.sure&&!H.i?"Keep typing to use "+cur.name+(H.options.length>1?", or pick another":""):"Return to pick "+cur.name+", Esc to leave it as typed"}));
 if(old)old.replaceWith(m);else document.body.append(m);
 chInput.setAttribute("aria-activedescendant","chopt"+H.i);
 m.style.left=Math.max(8,Math.min(box.left-14,innerWidth-m.offsetWidth-8))+"px";m.style.bottom=innerHeight-box.top+8+"px"}
// the typed words become the label; `on`: how far past them the cursor is
function chPut(hit,o,node,at,on){const tail=node.splitText(at);node.data=node.data.slice(0,at-hit.typed.length);
 const s=h("span",{class:"chsec",contenteditable:"false","data-section":o.section,"data-song":hit.song,style:"background:"+sectionColor(o.name),title:o.name+" of "+hit.title},o.name);
 node.after(s);if(!node.data)node.remove();if(!tail.data)tail.data="\u00a0",on=1;chMenuShut();getSelection().collapse(tail,Math.min(on,tail.data.length));chReady()}
function chPick(o,then){const H=chHit;if(!H)return;if(then)H.node.insertData(H.at,then);chPut(H,o,H.node,H.at,then?then.length:/^[\s\u00a0]/.test(H.node.data.slice(H.at))?1:0);chInput.focus()}
function chKey(e){if(e.isComposing)return;if(!(e.metaKey||e.ctrlKey))e.stopPropagation();           // the page's own keys (space plays, arrows move) aren't for here
 const H=chHit;
 if(H){if(e.key==="ArrowDown"||e.key==="ArrowUp"){e.preventDefault();H.i=(H.i+(e.key==="ArrowDown"?1:-1)+H.options.length)%H.options.length;chMenu();return}
  if(e.key==="Enter"||e.key==="Tab"){e.preventDefault();chPick(H.options[H.i]);return}
  if(e.key==="Escape"){e.preventDefault();chAskN++;chMenuShut();return}
  if(H.sure&&!H.i&&(e.key===" "||e.key===","||e.key===".")){e.preventDefault();chPick(H.options[0],e.key===" "?"\u00a0":e.key);return}}
 if(e.key==="Enter"){e.preventDefault();chGo()}}

// ---- a change: listen, look, apply, undo
const chMixed=c=>c.kind==="mix",chWord=c=>chMixed(c)?"Mix: "+c.short:c.short+", "+clock(c.seconds);
const chDone=c=>chMixed(c)?(c.used?c.day+" now plays "+c.title+" with the mix “"+c.name+"”":"The mix “"+c.name+"” is saved with "+c.title):c.used?c.day+" now plays "+c.name:c.name+" is saved with "+c.title;
// the song's window when the Song editor has it: saved first, since it reads the song again afterwards
async function chSave(what,t){const c=t.change,w=openInEditor({folder:c.song});let session="";
 if(w){if(w.bwDirty()&&!(await askLeave("“"+c.title+"” is open in the Song editor with unsaved changes. It opens again after this.",()=>w.bwSave())))return;session=w.bwSession()}
 chDoing=what;chDraw();const ok=await chDo(what,{id:t.id,session});chDoing="";
 if(ok){chHush();if(w)loadEditor(c.song,null,what==="apply"&&!chMixed(c)?c.name:null,true,true);secsNow++;loadLibrary(true);if(SV.P&&SV.plan===c.plan)await loadPlanQuiet()}
 chDraw();if(!ok&&chErr)toast(chErr,true)}
function chShow(c,where){if(where==="song"){if(chMixed(c)||view!=="editor"||ed.folder!==c.song)openEditor(c.song,chMixed(c)?"stems":"arrange");return}
 if(SV.plan!==c.plan)setService(c.st,c.plan);const i=SV.P?SV.P.items.findIndex(r=>String(r.id)===c.item):-1;if(i>=0)SV.sel="r"+i;if(view==="services")render();else go("services")}
function chHush(){clearTimeout(CHP.timer);for(const s of CHP.srcs)try{s.stop()}catch(e){}const was=CHP.id;if(CHP.bar){LS.cancel=true;LS.busy=false;CHP.bar.stop();CHP.bar=null}
 CHP.srcs=[];CHP.id=0;if(was)chDraw()}
// what the change would sound like: the song mixed in its new order, in the service's key and tempo, as Listen does it
async function chListen(t){const c=t.change;if(CHP.id){const same=CHP.id===t.id;chHush();if(same)return}
 if(LS.busy){toast("Another mix is being made. Stop that one first.");return}
 lsStop();lsWake();const job=LS.job=(LS.job||0)+1;CHP.id=t.id;LS.busy=true;LS.cancel=false;LS.key="chat";LS.err="";const bar=CHP.bar=progBar();bar.set(0.01,"Getting ready");chDraw();
 const mine=()=>CHP.id===t.id&&CHP.bar===bar;
 try{let S={id:c.song,title:c.title,steps:0,mix:null,bpm:c.tempo,play_bpm:c.tempo},pitch=false;
  if(c.used&&SV.plan===c.plan){const info=await lsListen([c.item]),x=info.songs[c.item];if(x){S=x;pitch=info.pitch}}
  const mix=await lsMix(chMixed(c)?{...S,mix:c.tracks}:{...S,sequence:c.sequence},null,pitch,(f,x)=>{if(mine())bar.set(f,x)},0.05,0.95);if(!mine())return;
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
// both orders on one scale, so a shorter one looks shorter
function chBars(c){const own=(SECS[c.song]&&SECS[c.song].got||{}).colors,sum=x=>x.reduce((n,y)=>n+y[1],0),most=Math.max(sum(c.now),sum(c.then));
 const bar=(name,x)=>[h("span",{text:name}),h("div",{class:"chbar",role:"img","aria-label":name+": "+x.map(y=>y[0]).join(", ")},h("div",{style:"width:"+100*sum(x)/most+"%"},
  ...x.map(([n,b])=>h("span",{style:"flex-grow:"+b+";background:"+sectionColor(n,own),title:n+" · "+fmtBpm(b)+(b===1?" bar":" bars")},h("i",{text:secTiny(n.replace(/ \(.* music\)$/,""))})))))];
 return h("div",{class:"chbars"},...bar("Now",c.now),...bar(c.name,c.then))}
// a mix: every track, the ones that are off or changed told apart, and outlined where that's new
const chMix=c=>h("div",{class:"chmix",role:"list","aria-label":"Tracks in "+c.name},...c.rows.map(r=>{const moved=r.on!==r.was_on||r.on&&r.db!==r.was_db;
 return h("span",{role:"listitem",class:(r.on?"":"off")+(moved?" moved":""),title:r.name+(r.on?" plays"+(r.db?", "+r.db+" dB":""):" is off")+(moved?" (different from now)":"")},r.name+(r.on&&r.db?" "+(r.db>0?"+":"−")+Math.abs(r.db)+" dB":""))}));
// a question with its answers as buttons; typing an answer works too
const chAsks=t=>h("div",{class:"chasks",role:"group","aria-label":"Answers"},...t.ask.map(a=>h("button",{class:"chsug",disabled:CH.busy||null,title:a.why||null,onclick:()=>{chHid=0;chDo("send",{parts:a.send,context:chContext()})}},
 a.send[0].section?h("i",{style:"background:"+sectionColor(a.label)}):"",a.label,a.why?h("em",{text:a.why}):"")));
const chLook=c=>chMixed(c)?chMix(c):chBars(c);
function chCard(t){const c=t.change,d=c.seconds-c.was_seconds,open=c.status==="new",facts=chMixed(c)?[c.used?"Used in "+c.called:"Saved with the song, not used in a service",c.first?"It’s the song’s first mix, so other services use it too unless they pick another":""].filter(Boolean):[c.follows,d?clock(Math.abs(d))+(d<0?" shorter":" longer")+" than "+(c.used?"now":"the whole song"):"",c.used?"":"Saved with the song, not used in a service"].filter(Boolean);
 return h("section",{class:"chcard"+(open||c.status==="applied"?"":" past"),"aria-label":c.title+": "+c.name},
  h("div",{class:"chcardhead"},h("strong",{text:c.title+": "+c.name}),h("span",{class:"dim",text:chMixed(c)?"Mix":clock(c.seconds)}),h("span",{class:"grow"}),chState(c)),
  chLook(c),facts.length?h("div",{class:"chfacts"},...facts.map(f=>h("div",{text:f}))):"",
  open&&CHP.id===t.id&&CHP.bar?CHP.bar.el:"",
  open?h("div",{class:"chbtns"},chListenBtn(t),c.used?h("button",{class:"btn",onclick:()=>chShow(c,"service")},"Show in service"):h("button",{class:"btn",onclick:()=>chShow(c,"song")},"Show song"),h("span",{class:"grow"}),...chBtns(t)):
   c.status==="applied"?h("div",{class:"chbtns"},chUndo(t),c.used?h("button",{class:"btn",onclick:()=>chShow(c,"service")},"Open service"):h("button",{class:"btn",onclick:()=>chShow(c,"song")},"Open song")):"")}

// ---- drawing it. Only what changed since is drawn again, so the page keeps its place while it works
const chTime=()=>h("span",{class:"chtime dim",text:clock(CH.seconds)}),chNeeds=()=>h("button",{class:"btn small warn",onclick:()=>go("settings","model")},"Set up the model");
const chOpen=()=>h("button",{class:"chopen",title:"The same conversation, over the whole page",onclick:()=>go("chat")},svg(CHICON.out,14),"Open in Chat");
function chLog(){const out=[];
 for(const t of CH.turns){if(t.who==="you"){out.push(h("div",{class:"chyou"},...t.parts.map(p=>p.section?h("span",{class:"chsec",style:"background:"+sectionColor(p.name),text:p.name}):p.text)));continue}
  out.push(h("div",{class:"chthem"},h("div",{class:t.error&&t.error!=="stopped"?"amber":"",text:t.text}),t.error==="model"?h("div",{},chNeeds()):"",t.ask&&t===CH.turns[CH.turns.length-1]?chAsks(t):"",t.change?chCard(t):"",t.change&&t.change.status==="applied"?h("div",{text:"Done. "+chDone(t.change)+"."+(t.change.used?" Build the Live set when you’re ready.":"")}):""))}
 if(CH.busy)out.push(h("div",{class:"chthem",role:"status"},...CH.steps.map(s=>h("div",{class:"chstep"+(s.done?" done":"")},s.done?svg(CHICON.check,17):h("span",{class:"spinr"}),h("span",{text:s.text}),s.done?"":chTime())),h("div",{},h("button",{class:"btn",onclick:()=>chDo("stop")},"Stop"))));
 return out}
// the rows over the strip's box: what it's doing, the change, or the answer
function chRows(){const t=CH.turns[CH.turns.length-1],wait=CH.turns.find(t=>t.change&&t.change.status==="new");if(!t)return [];
 return [...(wait?chRow(wait):[]),...(t===wait||t.who==="you"||t.id<=chHid?[]:chRow(t))]}
function chRow(t){const c=t.change;
 const shut=h("button",{class:"chopen",title:"Close","aria-label":"Close",onclick:()=>{chHid=t.id;chDraw()}},svg(CHICON.x,15));
 if(c&&c.status==="new"){const at=view==="editor"?"song":"service";return [h("div",{class:"chrow chchange"},h("strong",{class:"chname",text:c.title+": "+c.name}),h("span",{class:"chwhat",text:chWord(c),title:t.text}),chState(c),h("span",{class:"grow"}),chListenBtn(t,true),
   c.used?h("div",{class:"seg",role:"group","aria-label":"Where to look at it"},...[["service","Service"],["song","Song"]].map(([k,l])=>h("button",{class:at===k?"on":"","aria-pressed":at===k?"true":"false",onclick:()=>chShow(c,k)},l))):"",...chBtns(t,true)),
  h("div",{class:"chrow chlook"},CHP.id===t.id&&CHP.bar?CHP.bar.el:chLook(c))]}
 if(c&&c.status==="applied")return [h("div",{class:"chrow"},svg(CHICON.check,18),h("span",{class:"chname",text:chDone(c)}),chUndo(t,true),h("span",{class:"grow"}),shut)];
 if(c&&c.status!=="undone")return [];
 if(t.ask)return [h("div",{class:"chrow chtext",role:"status"},h("span",{class:"chsaid",text:t.text}),shut),h("div",{class:"chrow"},chAsks(t))];
 return [h("div",{class:"chrow chtext"+(t.error&&t.error!=="stopped"?" amber":""),role:"status"},h("span",{class:"chsaid",text:c?"Undone. "+c.title+" is as it was.":t.text}),t.error==="model"?chNeeds():"",shut)]}
function chDraw(){const full=chEl("chatview"),strip=chEl("chstrip"),on=view==="chat",brand=chEl("brand");
 full.hidden=!on;strip.hidden=!chStripped();document.body.classList.toggle("haschat",!strip.hidden);brand.classList.toggle("on",on);on?brand.setAttribute("aria-current","page"):brand.removeAttribute("aria-current");
 if(CH.rev<0&&!CH.asked){CH.asked=true;chLoad()}
 if(!on&&strip.hidden){chMenuShut();return}
 document.querySelectorAll(".chtime").forEach(e=>{e.textContent=clock(CH.seconds)});
 const ctx=chContext(),P=SV.P,sig=JSON.stringify([view,CH.rev,CH.busy,CH.model,ctx,P&&P.plan.dates,chHid,chDoing,chErr,CHP.id,!!CHP.bar,CHP.srcs.length]);if(sig===chDrawn)return;
 const moved=chDrawn&&JSON.parse(chDrawn)[0]!==view;chDrawn=sig;
 const typing=document.activeElement===chInput,chips=[P?h("span",{class:"chctx",title:"Changes are to this service unless you name another",text:[P.plan.dates,svcFolder()].filter(Boolean).join(" · ")}):"",ctx.title?h("span",{class:"chctx",title:"The song it means unless you name another",text:ctx.title}):""];
 const err=chErr?h("div",{class:"chrow chtext amber",role:"alert"},h("span",{class:"chsaid",text:chErr})):"",set=CH.model===""?chNeeds():"";
 if(on){const empty=!CH.turns.length&&!CH.busy,was=full.querySelector(".chlog"),top=was?was.scrollTop:0,end=was&&was.scrollHeight-was.scrollTop-was.clientHeight<40;
  chInput.dataset.ph=empty?"Ask for a change to a song or service":"Ask for a change, like “skip the instrumental”";
  const box=h("div",{class:"chbox"},chInput,h("div",{class:"chunder"},h("span",{class:"dim",text:"Working on"}),...chips,P||ctx.title?"":h("span",{class:"chctx",text:"No service open"}),h("span",{class:"grow"}),set,chSend));
  full.className=empty?"fresh":"";const log=empty?"":h("div",{class:"chlog"},h("div",{class:"chcol"},...chLog()));
  full.replaceChildren(...[empty?h("h1",{text:"What are we changing?"}):h("div",{class:"chtop"},h("button",{class:"btn small",onclick:()=>{chHush();chDo("clear")}},"New chat")),log,
   h("div",{class:"chcol chdock"},err,box,empty?h("div",{class:"chsugs"},...(ctx.title?[["Tag "+ctx.title,"Tag "+ctx.title+", starting from "],["Leave out a section","Play "+ctx.title+" without the "],["Make a mix","Make a mix of "+ctx.title+" without the "],["When was it last played?","When was "+ctx.title+" last played, and in what key?"]]:[["Tag a song","Tag "]]).concat([["What’s in this service?","What’s in this service?"]]).map(([l,t])=>h("button",{class:"chsug",onclick:()=>chSay(t)},l))):"")].filter(Boolean));
  const last=CH.turns.length?CH.turns[CH.turns.length-1].id:0;if(log)log.scrollTop=!was||moved||end||last!==chLastTurn?log.scrollHeight:top;chLastTurn=last}
 else{chInput.dataset.ph=view==="editor"?"Ask for a change to this song or service":"Ask for a change to this service or a song";
  strip.replaceChildren(...(CH.busy?[h("div",{class:"chrow",role:"status"},h("span",{class:"spinr"}),h("span",{class:"chname",text:(CH.steps[CH.steps.length-1]||{text:"Starting"}).text}),chTime(),h("span",{class:"chwhat dim",text:([...CH.turns].reverse().find(t=>t.who==="you")||{}).text||""}),h("span",{class:"grow"}),chOpen(),h("button",{class:"btn small",onclick:()=>chDo("stop")},"Stop"))]:
   [...chRows(),err,h("div",{class:"chrow chtype"},chInput,set||h("span",{class:"dim chkey",text:"⌘K"}),chips[1],chOpen(),chSend)].filter(Boolean)))}
 if(typing&&chInput.isConnected&&document.activeElement!==chInput)chFocus()}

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
