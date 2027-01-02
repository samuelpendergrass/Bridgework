// What the app's pages have in common: the main app (app_page.html) and the Song editor (editor.py) both load this
// before their own script. The looks that go with it are in ui.css.

// kept on this Mac between visits
function store(k,v){try{v===undefined?localStorage.removeItem(k):localStorage.setItem(k,JSON.stringify(v))}catch(e){}}
function recall(k,d){try{const v=localStorage.getItem(k);return v==null?d:JSON.parse(v)}catch(e){return d}}

// a color of the theme (themes.py), for a canvas, which can't use var(--name)
const tok=n=>getComputedStyle(document.documentElement).getPropertyValue("--"+n).trim();

// a plain element, for what's made here (each page has its own fuller helper)
const mk=(t,c,x)=>{const e=document.createElement(t);if(c)e.className=c;if(x!=null)e.textContent=x;return e};

// the round sign of a mark: "fix" (!), "check" (?) or "done" (✓). The looks, and what each means, are in ui.css
const bsMark=k=>{const e=mk("span","bsdot "+k,k==="fix"?"!":k==="check"?"?":"✓");e.setAttribute("aria-hidden","true");return e};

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
const popOpen=()=>POPS.length>0,popFocus=b=>[...b.querySelectorAll("button,input,select,textarea,summary,iframe,a[href],[tabindex='0']")].filter(x=>!x.disabled&&x.offsetParent);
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
// before leaving something with unsaved changes: Save (and go), Stay, or Leave without saving. True when it's all right to go.
// `what` says what has the changes, `without` what the last button does. save() saves them; if it throws, the window says why and stays open, so nothing is lost
let LEAVING=false;
function askLeave(what,save,without="Leave without saving"){if(LEAVING)return Promise.resolve(false);LEAVING=true;
 return new Promise(done=>{let out=false,busy=false;
 const go=mk("button","btn primary","Save"),stay=mk("button","btn","Stay"),drop=mk("button","btn danger left",without),err=mk("div","errbox"),btns=mk("div","dlgbtns");
 err.hidden=true;err.setAttribute("role","alert");btns.append(drop,stay,go);
 const set=b=>{busy=b;go.disabled=stay.disabled=drop.disabled=b;go.textContent=b?"Saving…":"Save"};
 const w=popup("Save your changes?",[mk("div","dlgtext",what),err,btns],{width:460,focus:go,locked:()=>busy,closed:()=>{LEAVING=false;done(out)}});
 go.onclick=async()=>{set(true);err.hidden=true;
  try{await save();out=true;w.close()}catch(x){set(false);err.textContent="Not saved: "+x.message;err.hidden=false;go.focus()}};
 stay.onclick=()=>w.close();drop.onclick=()=>{out=true;w.close()}})}
// something to read before going on
function tell(title,text){const go=mk("button","btn primary","OK"),btns=mk("div","dlgbtns");btns.append(go);
 const w=popup(title,[mk("div","dlgtext",text),btns],{width:460,focus:go});go.onclick=()=>w.close()}
// a word at the bottom of the page that goes by itself (or at a click): what was done, or with `err` what went wrong.
// toast("") takes it away
let toastT=null;
function toast(msg,err){document.querySelectorAll(".toast").forEach(x=>x.remove());clearTimeout(toastT);if(!msg)return;
 const x=mk("div","toast"+(err?" err":""),msg);x.setAttribute("role",err?"alert":"status");x.onclick=()=>x.remove();document.body.append(x);
 toastT=setTimeout(()=>x.remove(),Math.max(err?7000:3500,String(msg).length*70))}

// ---- showing someone where something is: scrolled to and outlined for a moment. find() gives the element once it's there; it's
// asked again and again, as a page may still be loading, or be drawn again while it's outlined. A click elsewhere first
// calls it off. quiet (true, or a function): only wait for it, nothing to outline · wait: for this long (ms), whatever is clicked meanwhile
let SPOT=0;
function spotlight(find,o={}){const id=++SPOT,end=Date.now()+(o.wait||20000);let lit=0,el=null;const quiet=()=>typeof o.quiet==="function"?o.quiet():!!o.quiet;
 const off=()=>{if(el)el.classList.remove("spotlit");clearInterval(timer);window.removeEventListener("pointerdown",gone,true)};
 const gone=ev=>{if(!lit&&!o.wait&&!(ev.target.closest&&ev.target.closest(".scrim")))off()};
 const look=()=>{if(id!==SPOT||Date.now()>(lit?lit+2400:end)){off();return}
  const e=find();if(!e)return;if(quiet()){off();return}
  const drawn=e!==el;if(drawn){if(el)el.classList.remove("spotlit");el=e}      // drawn again: a scroll on its way there was lost with the old one
  e.classList.add("spotlit");
  if(drawn){const tall=e.offsetHeight>window.innerHeight*.7;e.scrollIntoView({block:tall?"start":"center",behavior:lit||matchMedia("(prefers-reduced-motion:reduce)").matches?"auto":"smooth"});lit=lit||Date.now()}};
 const timer=setInterval(look,80);window.addEventListener("pointerdown",gone,true)}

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
//   before(): on the page and about to open or close (to see where things are, for sliding them)
//   drawn(open): whenever it opens or closes, and at the start (to show something else in the title bar while it's closed;
//     controls in a .foldkeep there don't open the card)
//   held(): true while it must stay open · opened(): after it opened (to draw what needs its width)
function foldable(card,o){const top=card.firstElementChild,h=top.querySelector("h2,h3"),name=h.textContent,head=mk("button","foldhead"),pin=mk("button","pinbtn"),cv=mk("span","cv","▶");
 card.classList.add("foldcard");card.dataset.fold=o.id;cv.setAttribute("aria-hidden","true");h.replaceWith(head);head.append(cv,h);top.append(pin);
 head.type=pin.type="button";pin.innerHTML=PIN_SVG;pin.setAttribute("aria-label","Pin "+name+" open");
 const isOpen=()=>!card.classList.contains("folded");
 const draw=()=>{const p=isPinned(o.id,o.first),open=!!(o.held&&o.held())||(FOLDS[o.id]!=null?FOLDS[o.id]:p||!!o.open);
  if(o.before&&card.isConnected&&open!==isOpen())o.before();
  card.classList.toggle("folded",!open);head.setAttribute("aria-expanded",open?"true":"false");
  pin.setAttribute("aria-pressed",p?"true":"false");pin.title=p?"Pinned: opens with the page. Click to unpin":"Pin open: always open when you come to this page";
  pin.querySelector(".pinfill").setAttribute("fill",p?"currentColor":"none");if(o.drawn)o.drawn(open)};
 const set=open=>{const was=isOpen();FOLDS[o.id]=open;draw();if(!was&&isOpen()&&o.opened)o.opened()};
 pin.onclick=()=>{const p=!isPinned(o.id,o.first);store(PINKEY,{...recall(PINKEY,{}),[o.id]:p});set(p||isOpen())};
 // the whole title bar opens and closes it, except its other controls
 top.addEventListener("click",ev=>{const c=ev.target.closest("button,input,select,a,label,.menu");if(!c||c===head)set(!isOpen())});
 top.addEventListener("click",ev=>{const c=ev.target.closest("button,input,select,a,label");if(c&&c!==head&&c!==pin&&!c.closest(".foldkeep")&&!isOpen())FOLDS[o.id]=true,draw()},true);
 card.refold=draw;          // for when what o.held() says changes without the page being drawn again
 draw();return card}
// a whole one: {title, sub, body: [elements]} and foldable's
function foldCard(o){const card=mk("section","card"),top=mk("div","cardhead"),body=mk("div","cardbody"),h2=mk("h2","",o.title);
 h2.id=o.id;h2.style.fontSize="16px";card.setAttribute("aria-labelledby",o.id);top.append(h2);if(o.sub)top.append(mk("span","dim",o.sub));
 body.append(...o.body.filter(x=>x!==""&&x!=null));card.append(top,body);return foldable(card,o)}

// ---- listening to a recording: its key, its tempo (steady ones), and where its first downbeat is
const KEYNAMES=["C","Db","D","Eb","E","F","F#","G","Ab","A","Bb","B"];
function isMinor(k){return /^\s*[A-G][b#]?m(?!aj)/.test(k||"")}
function fft(re,im){const n=re.length;for(let i=1,j=0;i<n;i++){let bit=n>>1;for(;j&bit;bit>>=1)j^=bit;j^=bit;if(i<j){[re[i],re[j]]=[re[j],re[i]];[im[i],im[j]]=[im[j],im[i]]}}
 for(let len=2;len<=n;len<<=1){const a=-2*Math.PI/len,wr=Math.cos(a),wi=Math.sin(a);for(let i=0;i<n;i+=len){let cr=1,ci=0;
  for(let k=0;k<len/2;k++){const u=i+k,v=u+len/2,tr=re[v]*cr-im[v]*ci,ti=re[v]*ci+im[v]*cr;re[v]=re[u]-tr;im[v]=im[u]-ti;re[u]+=tr;im[u]+=ti;const t=cr*wr-ci*wi;ci=cr*wi+ci*wr;cr=t}}}}
// how much of each pitch class the recording has (12 numbers)
function chroma(buf){const step=Math.max(1,Math.floor(buf.sampleRate/11025)),sr=buf.sampleRate/step,N=8192;
 const chs=[...Array(Math.min(2,buf.numberOfChannels)).keys()].map(c=>buf.getChannelData(c)),len=Math.floor(buf.length/step);
 const x=new Float32Array(len);for(let i=0;i<len;i++){let v=0;for(const d of chs)for(let k=0;k<step;k++)v+=d[i*step+k]||0;x[i]=v}
 const frames=Math.floor(len/N),use=Math.min(frames,240),out=new Float64Array(12),re=new Float64Array(N),im=new Float64Array(N);
 const pcOf=new Int8Array(N/2).fill(-1);for(let b=1;b<N/2;b++){const f=b*sr/N;if(f>=55&&f<=1760)pcOf[b]=((Math.round(12*Math.log2(f/440))+9)%12+12)%12}
 for(let u=0;u<use;u++){const at=Math.floor(u*frames/use)*N;let e=0;
  for(let i=0;i<N;i++){const w=0.5-0.5*Math.cos(2*Math.PI*i/N);re[i]=x[at+i]*w;im[i]=0;e+=x[at+i]*x[at+i]}if(e<1e-6)continue;
  fft(re,im);const fr=new Float64Array(12);let tot=0;for(let b=1;b<N/2;b++){const pc=pcOf[b];if(pc<0)continue;const m=Math.hypot(re[b],im[b]);fr[pc]+=m;tot+=m}
  if(tot>0)for(let k=0;k<12;k++)out[k]+=fr[k]/tot}
 return out}
const MAJ=[6.35,2.23,3.48,2.33,4.38,4.09,2.52,5.19,2.39,3.66,2.29,2.88],MIN=[6.33,2.68,3.52,5.38,2.60,3.53,2.54,4.75,3.98,2.69,3.34,3.17];
function corr(a,b){const n=a.length,ma=a.reduce((x,y)=>x+y)/n,mb=b.reduce((x,y)=>x+y)/n;let s=0,sa=0,sb=0;for(let i=0;i<n;i++){s+=(a[i]-ma)*(b[i]-mb);sa+=(a[i]-ma)**2;sb+=(b[i]-mb)**2}return s/Math.sqrt(sa*sb||1)}
// the most likely key; `key`, the song's own if it's known, settles major vs minor
function detectKey(buf,key){const c=chroma(buf),modes=key?[isMinor(key)]:[false,true],scores=[];
 for(const minor of modes)for(let r=0;r<12;r++){const prof=minor?MIN:MAJ;scores.push({key:KEYNAMES[r]+(minor?"m":""),v:corr([...c],prof.map((_,i)=>prof[(i-r+12)%12]))})}
 scores.sort((a,b)=>b.v-a.v);const gap=scores[0].v-scores[1].v;return {key:scores[0].key,sure:gap>0.08?"sure":gap>0.03?"fairly sure":"not sure",v:scores[0].v}}
// loudness jumps (onsets), then the tempo whose beat spacing lines them up best (70-180 BPM)
function roundTempo(T){const w=Math.round(T),h=Math.round(T*2)/2;return h!==w&&Math.abs(T-h)<=0.1?h:w}
function detectTempo(buf){const sr=buf.sampleRate,d=buf.getChannelData(0),hop=Math.round(sr/100),n=Math.min(Math.floor(d.length/hop),100*120);   // up to two minutes at 100 frames a second
 const env=new Float32Array(n);for(let i=0;i<n;i++){let e=0;const a=i*hop,z=Math.min(d.length,a+2*hop);for(let k=a;k<z;k+=2)e+=d[k]*d[k];env[i]=Math.sqrt(e/Math.max(1,(z-a)/2))}
 const on=new Float32Array(n);let mean=0;for(let i=1;i<n;i++){on[i]=Math.max(0,env[i]-env[i-1]);mean+=on[i]}mean/=n;for(let i=0;i<n;i++)on[i]=Math.max(0,on[i]-mean);
 // how steadily the onsets repeat at this tempo, over the whole stretch (a Fourier sum at the beat's period, plus its half),
 // which stays sharp over minutes, so a steady recording gives its tempo to a hundredth
 const score=bpm=>{let t=0;for(const h of [1,2]){const w=2*Math.PI*bpm*h/6000;let re=0,im=0;for(let i=0;i<n;i++){if(on[i]>0){const a=w*i;re+=on[i]*Math.cos(a);im+=on[i]*Math.sin(a)}}t+=Math.hypot(re,im)/h}return t};
 let best=0,bb=0;for(let b=70;b<=180;b+=0.1){const v=score(b);if(v>best){best=v;bb=b}}
 let fine=bb,fv=0;for(let b=bb-0.15;b<=bb+0.15;b+=0.01){const v=score(b);if(v>fv){fv=v;fine=b}}
 return Math.round(fine*100)/100}
// ---- the first downbeat -------------------------------------------------------------------------
// Where a steady recording's first downbeat is, given its tempo (quarter notes) and the bar's length in quarters.
// The beat grid's phase is where the onsets line up best; the bar's phase is the beat of the bar with the most bass
// on it (how loud the low end gets there, not how sharply it rises: a snare's bit of bass rises sharply too),
// as songs usually have a kick or bass note on beat one; the first downbeat is the first one at or after
// the music starts (a pickup before it doesn't count). {t: seconds, sure: whether the bar's phase stood out}.
function findDownbeat(x,sr,bpm,barQ){const fps=100,hs=Math.max(1,Math.round(sr/fps)),n=Math.min(Math.floor(x.length/hs),fps*90);
 const env=new Float32Array(n),low=new Float32Array(n),a=1-Math.exp(-2*Math.PI*150/sr);let y=0;
 for(let i=0;i<n;i++){let s=0,l=0;for(let k=i*hs;k<(i+1)*hs;k++){const v=x[k];s+=v*v;y+=a*(v-y);l+=y*y}env[i]=Math.sqrt(s/hs);low[i]=Math.sqrt(l/hs)}
 const rise=e=>{const o=new Float32Array(n);for(let i=1;i<n;i++)o[i]=Math.max(0,Math.log(1e-4+e[i])-Math.log(1e-4+e[i-1]));return o};
 const on=rise(env),lo=new Float32Array(n);for(let i=1;i<n;i++)lo[i]=Math.max(0,low[i]-low[i-1]);
 const at=(o,f)=>{const i=Math.floor(f),w=f-i;return i<0||i+1>=n?0:o[i]*(1-w)+o[i+1]*w};
 // the beat grid: the unit is a quarter, or an eighth when the bar isn't whole quarters (6/8, 7/8)
 const unit=Number.isInteger(barQ)?1:0.5,per=fps*60/bpm*unit,B=Math.round(barQ/unit);
 let ph=0,best=-1;for(let f=0;f<per;f+=0.25){let s=0;for(let k=f;k<n;k+=per)s+=Math.max(at(on,k-1),at(on,k),at(on,k+1));if(s>best){best=s;ph=f}}
 const sc=[];for(let j=0;j<B;j++){let s=0;for(let k=ph+j*per;k<n;k+=per*B)s+=Math.max(at(lo,k-1),at(lo,k),at(lo,k+1),at(lo,k+2));sc.push(s)}
 const order=[...sc.keys()].sort((p,q)=>sc[q]-sc[p]),j=order[0],sure=B<2||sc[order[1]]<0.8*sc[j];
 // the music starts where it first gets to a tenth of its loud parts
 const loud=[...env].sort((p,q)=>p-q)[Math.floor(n*0.95)]||0;let s0=0;while(s0<n&&env[s0]<0.1*loud)s0++;
 let f=ph+j*per;while(f-per*B>=s0-per*0.5)f-=per*B;while(f<s0-per*0.5)f+=per*B;
 return {t:Math.round(f/fps*1000)/1000,sure}}
// a tempo can be heard at half or double: the one of the three nearest `hint` (a tempo from Planning Center, say) when
// that's within 4% of it, else as it was heard
function tempoNear(T,hint){if(!(hint>0))return T;const o=[T,T/2,T*2].filter(x=>Math.abs(x/hint-1)<=0.04);return o.length?o[0]:T}
// ---- end of listening
