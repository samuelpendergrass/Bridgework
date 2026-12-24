// What the app's pages have in common: the main app (app_page.html) and the Song editor (editor.py) both load this
// before their own script. The looks that go with it are in ui.css.

// kept on this Mac between visits
function store(k,v){try{v===undefined?localStorage.removeItem(k):localStorage.setItem(k,JSON.stringify(v))}catch(e){}}
function recall(k,d){try{const v=localStorage.getItem(k);return v==null?d:JSON.parse(v)}catch(e){return d}}

// a color of the theme (themes.py), for a canvas, which can't use var(--name)
const tok=n=>getComputedStyle(document.documentElement).getPropertyValue("--"+n).trim();

// a plain element, for what's made here (each page has its own fuller helper)
const mk=(t,c,x)=>{const e=document.createElement(t);if(c)e.className=c;if(x!=null)e.textContent=x;return e};

// ---- times. Rounded before they're split into minutes and seconds, so 239.7 is 4:00 (not 3:00 or 3:60)
const pad2=n=>String(n).padStart(2,"0");
// 4:05, 1:04:05 from an hour on, −0:30 before zero; nothing for no time
function clock(s){if(s==null||isNaN(s))return "";const t=Math.round(Math.abs(s)),hh=Math.floor(t/3600),m=Math.floor(t%3600/60);
 return (s<0&&t?"−":"")+(hh?hh+":"+pad2(m):m)+":"+pad2(t%60)}
// to the hundredth, for lining things up: 1:02.35
function fineClock(s){const c=Math.round(Math.abs(s)*100),m=Math.floor(c/6000);
 return (s<0&&c?"−":"")+m+":"+pad2(Math.floor(c%6000/100))+"."+pad2(c%100)}

// ---- a progress bar: made once, then moved, so it slides rather than jumps. set(0 to 1, "what it's doing"); set(null, …)
// when there's no telling how far along it is. Put `el` in the page, and stop() it when the work ends.
function progBar(){const fill=mk("div","progfill"),text=mk("span"),pct=mk("b"),time=mk("div","progtime"),track=mk("div","progtrack"),top=mk("div","progtop"),el=mk("div","prog"),t0=Date.now();
 track.setAttribute("role","progressbar");track.setAttribute("aria-valuemin","0");track.setAttribute("aria-valuemax","100");
 top.append(text,pct);track.append(fill);el.append(top,track,time);
 const tick=()=>{time.textContent=clock((Date.now()-t0)/1000)+" so far"},timer=setInterval(tick,1000);tick();
 return {el,stop(){clearInterval(timer);time.textContent=time.textContent.replace("so far","in all")},
  set(f,t){if(t!=null)text.textContent=t;track.classList.toggle("busy",f==null);
   if(f==null){fill.style.width="";pct.textContent="";track.removeAttribute("aria-valuenow");return}
   const p=Math.round(Math.max(0,Math.min(1,f))*100);fill.style.width=p+"%";pct.textContent=p+"%";track.setAttribute("aria-valuenow",p)}}}

// ---- pop-up windows. popup("Title", [what's in it], {options}) opens one and gives {box, close()}. Escape and a click beside
// it close the top one, and keys don't reach the page under it. Options:
//   sub: words beside the title · label: its name for a screen reader when there's no title · width: in px, 520 if left out
//   anchor: open beside this control, not in the middle · focus: what gets the cursor
//   id: opening it again redraws it in place, for one drawn from the page's state (closePopup(id) when it's over)
//   flush: no space around what's in it
//   locked(): true while it mustn't be closed · dismiss(): instead of closing, on Escape or a click beside it
//   closed(): after it closed, however that happened
let POPS=[];
const popOpen=()=>POPS.length>0,popFocus=b=>[...b.querySelectorAll("button,input,select,textarea,summary,a[href],[tabindex='0']")].filter(x=>!x.disabled&&x.offsetParent);
function popup(title,kids,o={}){const box=mk("div","dialog"+(o.flush?" flush":"")),was=o.id&&POPS.find(p=>p.o.id===o.id);
 box.setAttribute("role","dialog");box.setAttribute("aria-modal","true");box.setAttribute("aria-label",title||o.label||"");box.tabIndex=-1;
 if(o.width)box.style.width=o.width+"px";
 if(title){const head=mk("div","dlghead");head.append(mk("h2","",title));if(o.sub)head.append(mk("span","dlgsub",o.sub));box.append(head)}
 box.append(...kids.flat().filter(k=>k!=null&&k!==""&&k!==false));
 if(was){const at=popFocus(was.box).indexOf(document.activeElement),top=was.box.scrollTop,inside=was.box.contains(document.activeElement);
  was.box.replaceWith(box);was.box=box;was.o=o;if(o.anchor)anchorBox(box,o.anchor,o.width);box.scrollTop=top;if(inside)(popFocus(box)[at]||box).focus({preventScroll:true});return was}
 const scrim=mk("div","scrim"+(o.anchor?" anch":"")),back=document.activeElement;let down=null;if(o.id)scrim.id=o.id;
 const p={box,o,scrim,close(){if(!POPS.includes(p))return;POPS=POPS.filter(x=>x!==p);scrim.remove();if(back&&back.isConnected&&back!==document.body)back.focus({preventScroll:true});if(p.o.closed)p.o.closed()}};
 scrim.addEventListener("mousedown",ev=>{down=ev.target});
 scrim.addEventListener("click",ev=>{if(ev.target===scrim&&down===scrim)popDismiss(p)});      // (not a drag that began in the window)
 scrim.addEventListener("keydown",ev=>ev.stopPropagation());
 POPS.push(p);scrim.append(box);document.body.append(scrim);if(o.anchor)anchorBox(box,o.anchor,o.width);
 (o.focus||box).focus();return p}
function popDismiss(p){if(p.o.locked&&p.o.locked())return;p.o.dismiss?p.o.dismiss():p.close()}
function closePopup(id){const p=POPS.find(x=>x.o.id===id);if(p)p.close()}
window.addEventListener("keydown",ev=>{const p=POPS[POPS.length-1];if(!p||ev.isComposing)return;
 if(ev.key==="Escape"){ev.preventDefault();ev.stopImmediatePropagation();popDismiss(p);return}
 if((ev.metaKey||ev.ctrlKey)&&ev.key.toLowerCase()==="s")ev.preventDefault();
 const inside=p.box.contains(ev.target);
 if(ev.key==="Tab"){const f=popFocus(p.box),end=ev.shiftKey?f[0]:f[f.length-1];      // Tab goes round inside it
  if(!inside||!f.length||document.activeElement===end||document.activeElement===p.box&&ev.shiftKey){ev.preventDefault();(f[ev.shiftKey?f.length-1:0]||p.box).focus()}}
 else if(!inside&&!ev.metaKey&&!ev.ctrlKey)ev.preventDefault();
 if(!inside)ev.stopImmediatePropagation()},true);
// a question with two answers, true for `yes` (the button's word: say what it does, "Delete"). What follows the question
// mark, or a blank line, goes under it. Options: danger (it takes something away), no (the other button's word)
function ask(question,yes,o={}){return new Promise(done=>{let out=false;const m=question.match(/^([\s\S]*?\?)(?=\s|$)([\s\S]*)$/)||[0,question,""],more=m[2].trim();
 const go=mk("button","btn "+(o.danger?"danger":"primary"),yes||"OK"),no=mk("button","btn",o.no||"Cancel"),btns=mk("div","dlgbtns");btns.append(no,go);
 const w=popup(m[1].trim(),[more?mk("div","dlgtext",more):"",btns],{width:460,focus:go,closed:()=>done(out)});go.onclick=()=>{out=true;w.close()};no.onclick=()=>w.close()})}
// something to read before going on
function tell(title,text){const go=mk("button","btn primary","OK"),btns=mk("div","dlgbtns");btns.append(go);
 const w=popup(title,[mk("div","dlgtext",text),btns],{width:460,focus:go});go.onclick=()=>w.close()}
// a word at the bottom of the page that goes by itself (or at a click): what was done, or with `err` what went wrong.
// toast("") takes it away
let toastT=null;
function toast(msg,err){document.querySelectorAll(".toast").forEach(x=>x.remove());clearTimeout(toastT);if(!msg)return;
 const x=mk("div","toast"+(err?" err":""),msg);x.setAttribute("role",err?"alert":"status");x.onclick=()=>x.remove();document.body.append(x);
 toastT=setTimeout(()=>x.remove(),Math.max(err?7000:3500,String(msg).length*70))}

// asks for a line of text, `value` to start with, and gives what was typed, or null if it was left. Options: yes (the
// button's word), max (letters), note (words over the field), anchor, blank (nothing typed is an answer too), and go(text), which runs
// before the window closes: if it throws, the window says why and stays open
function askText(title,value,o={}){return new Promise(done=>{let out=null;
 const inp=mk("input","dlgin"),err=mk("div","errbox"),yes=mk("button","btn primary",o.yes||"OK"),no=mk("button","btn","Cancel"),btns=mk("div","dlgbtns");
 const able=()=>{yes.disabled=!o.blank&&!inp.value.trim()};
 const send=async()=>{if(yes.disabled)return;const v=inp.value.trim();yes.disabled=true;err.hidden=true;
  try{if(o.go)await o.go(v);out=v;w.close()}catch(x){err.textContent=x.message;err.hidden=false;able()}};
 inp.value=value||"";if(o.max)inp.maxLength=o.max;inp.setAttribute("aria-label",title);inp.oninput=able;inp.onkeydown=ev=>{if(ev.key==="Enter"&&!ev.isComposing){ev.preventDefault();send()}};err.hidden=true;err.setAttribute("role","alert");
 yes.onclick=send;no.onclick=()=>w.close();btns.append(no,yes);able();
 const w=popup(title,[o.note?mk("div","dlgsub",o.note):"",inp,err,btns],{width:o.anchor?340:460,anchor:o.anchor,focus:inp,closed:()=>done(out)});inp.select()})}
// beside the control that asked for it (the sidebar "+" buttons), instead of the middle of the page
function anchorBox(box,anchor,width){const r=anchor.getBoundingClientRect(),w=width||520;
 const left=Math.min(r.right+10,window.innerWidth-w-12),top=Math.max(12,Math.min(r.top-6,window.innerHeight-(box.offsetHeight||300)-12));
 box.style.cssText+=";position:fixed;left:"+Math.max(12,left)+"px;top:"+top+"px;width:min("+w+"px,calc(100vw - 24px));max-width:none"}

// ---- section colors, as ProPresenter gets them (pro_build.py): the church's for each name, unless `own` (a song's own
// colors) has one; numbered sections not listed use their base color ("Verse 7" -> Verse)
const GROUP_COLORS=__GC__;
const colorKey=n=>(n||"").trim().toLowerCase().replace(/\s*\([^)]*\)\s*$/,"").replace(/^[12]l\s+/,"").replace(/\bpre[\s-]*chorus/,"prechorus").replace(/[^a-z0-9 ]/g," ").replace(/\s+/g," ").trim();
function sectionColor(name,own){const k=colorKey(name),base=k.replace(/ \d+$/,"");
 for(const t of [own||{},GROUP_COLORS]){if(t[k])return t[k];if(t[base])return t[base]}
 const w=Object.keys(GROUP_COLORS).find(w=>base.replace(/ /g,"").startsWith(w));return w?GROUP_COLORS[w]:"var(--n32)"}

// ---- cards that open and close. Cards start closed; a pinned one starts open every time, and `first` (the top card of
// a page, or the one the page is for) starts pinned. Opening one lasts until foldReset (leaving the page); pins are kept on
// this Mac.
let FOLDS={};
const foldReset=()=>{FOLDS={}};
const PINKEY="tb.pins",isPinned=(id,first)=>{const p=recall(PINKEY,{})[id];return p==null?!!first:p};
const PIN_SVG='<svg width="15" height="15" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path class="pinfill" d="M5.5 1.8h5M6.3 1.8v4.4L4 9.2h8L9.7 6.2V1.8"/><path d="M8 9.2v5"/></svg>';
// foldable(card, o) does it to a .card whose first child is its .cardhead, title first; the rest shows only while it's open.
// Controls in the title bar keep working, and using one opens the card. o:
//   id: its pin's name · first · open: starts open whatever the pin says (something in it needs doing)
//   held(): true while it must stay open · opened(): after it opened (to draw what needs its width)
function foldable(card,o){const top=card.firstElementChild,h=top.querySelector("h2,h3"),name=h.textContent,head=mk("button","foldhead"),pin=mk("button","pinbtn"),cv=mk("span","cv","▶");
 card.classList.add("foldcard");card.dataset.fold=o.id;cv.setAttribute("aria-hidden","true");h.replaceWith(head);head.append(cv,h);top.append(pin);
 head.type=pin.type="button";pin.innerHTML=PIN_SVG;pin.setAttribute("aria-label","Pin "+name+" open");
 const isOpen=()=>!card.classList.contains("folded");
 const draw=()=>{const p=isPinned(o.id,o.first),open=!!(o.held&&o.held())||(FOLDS[o.id]!=null?FOLDS[o.id]:p||!!o.open);
  card.classList.toggle("folded",!open);head.setAttribute("aria-expanded",open?"true":"false");
  pin.setAttribute("aria-pressed",p?"true":"false");pin.title=p?"Pinned: opens with the page. Click to unpin":"Pin open: always open when you come to this page";
  pin.querySelector(".pinfill").setAttribute("fill",p?"currentColor":"none")};
 const set=open=>{const was=isOpen();FOLDS[o.id]=open;draw();if(!was&&isOpen()&&o.opened)o.opened()};
 pin.onclick=()=>{const p=!isPinned(o.id,o.first);store(PINKEY,{...recall(PINKEY,{}),[o.id]:p});set(p||isOpen())};
 // the whole title bar opens and closes it, except its other controls
 top.addEventListener("click",ev=>{const c=ev.target.closest("button,input,select,a,label,.menu");if(!c||c===head)set(!isOpen())});
 top.addEventListener("click",ev=>{const c=ev.target.closest("button,input,select,a,label");if(c&&c!==head&&c!==pin&&!isOpen())FOLDS[o.id]=true,draw()},true);
 card.refold=draw;          // for when what o.held() says changes without the page being drawn again
 draw();return card}
// a whole one: {title, sub, body: [elements]} and foldable's
function foldCard(o){const card=mk("section","card"),top=mk("div","cardhead"),body=mk("div","cardbody"),h2=mk("h2","",o.title);
 h2.id=o.id;h2.style.fontSize="16px";card.setAttribute("aria-labelledby",o.id);top.append(h2);if(o.sub)top.append(mk("span","dim",o.sub));
 body.append(...o.body.filter(x=>x!==""&&x!=null));card.append(top,body);return foldable(card,o)}
