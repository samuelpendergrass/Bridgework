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

// ---- section colors, as ProPresenter gets them (pro_build.py): the church's for each name, unless `own` (a song's own
// colors) has one; numbered sections not listed use their base color ("Verse 7" -> Verse)
const GROUP_COLORS=__GC__;
const colorKey=n=>(n||"").trim().toLowerCase().replace(/\s*\([^)]*\)\s*$/,"").replace(/^[12]l\s+/,"").replace(/\bpre[\s-]*chorus/,"prechorus").replace(/[^a-z0-9 ]/g," ").replace(/\s+/g," ").trim();
function sectionColor(name,own){const k=colorKey(name),base=k.replace(/ \d+$/,"");
 for(const t of [own||{},GROUP_COLORS]){if(t[k])return t[k];if(t[base])return t[base]}
 const w=Object.keys(GROUP_COLORS).find(w=>base.replace(/ /g,"").startsWith(w));return w?GROUP_COLORS[w]:"var(--n32)"}

// ---- a card that opens and closes. Cards start closed; a pinned one starts open every time, and `first` (the top card
// of a page) starts pinned. Opening one lasts until foldReset (leaving the page); pins are kept on this Mac.
let FOLDS={};
const foldReset=()=>{FOLDS={}};
const PINKEY="tb.pins",isPinned=(id,first)=>{const p=recall(PINKEY,{})[id];return p==null?!!first:p};
const PIN_SVG='<svg width="15" height="15" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path class="pinfill" d="M5.5 1.8h5M6.3 1.8v4.4L4 9.2h8L9.7 6.2V1.8"/><path d="M8 9.2v5"/></svg>';
// o: {id, title, sub, first, open: starts open whatever the pin says (something in it needs doing), body: [elements]}
function foldCard(o){const el=mk,card=el("section","card foldcard"),top=el("div","cardhead"),head=el("button","foldhead"),pin=el("button","pinbtn"),body=el("div","cardbody");
 const h2=el("h2","",o.title);h2.id=o.id;h2.style.fontSize="16px";card.setAttribute("aria-labelledby",o.id);body.id=o.id+"-body";
 const cv=el("span","cv","▶");cv.setAttribute("aria-hidden","true");head.append(cv,h2);if(o.sub)head.append(el("span","dim",o.sub));
 head.type=pin.type="button";head.setAttribute("aria-controls",body.id);pin.innerHTML=PIN_SVG;
 const draw=()=>{const p=isPinned(o.id,o.first),open=FOLDS[o.id]!=null?FOLDS[o.id]:p||!!o.open;
  card.classList.toggle("folded",!open);head.setAttribute("aria-expanded",open?"true":"false");
  pin.setAttribute("aria-pressed",p?"true":"false");pin.title=p?"Pinned: opens with the page. Click to unpin":"Pin open: always open when you come to this page";
  pin.setAttribute("aria-label","Pin "+o.title+" open");pin.querySelector(".pinfill").setAttribute("fill",p?"currentColor":"none")};
 head.onclick=()=>{FOLDS[o.id]=card.classList.contains("folded");draw()};
 pin.onclick=()=>{const p=!isPinned(o.id,o.first);store(PINKEY,{...recall(PINKEY,{}),[o.id]:p});FOLDS[o.id]=p||!card.classList.contains("folded");draw()};
 body.append(...o.body.filter(x=>x!==""&&x!=null));top.append(head,pin);card.append(top,body);draw();return card}
