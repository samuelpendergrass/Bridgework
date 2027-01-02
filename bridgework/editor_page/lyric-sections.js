// ---- which slides belong to which section ------------------------------------------
const barOf=s=>Math.round(s.bar*100)/100;
// change which song sections lyric sections play at, keeping each one's taps on the
// time through it was tapped against (or moving them to its first one if that's gone)
function relink(fn,stay){if(stay){keepSection(stay,()=>relink(fn));return}const keep={};coreList().forEach(b=>keep[b.name]=occOf(b));const was={...S.text.mapping};fn();
 const more=(S.text.timing||{}).again;if(more)for(const k in more)if(S.text.mapping[k]!==was[k])delete more[k];       // other words there now
 coreList().forEach(b=>{const was=keep[b.name];if(!was)return;const o=occurrences(b);let i=o.indexOf(was);
  if(i<0){i=0;const d=o[0].start-was.start;shiftOwn(b,d);tapEntries().filter(e=>e.b===b).forEach(e=>{if(taps[e.key]!=null)taps[e.key]+=d});}
  occ[b.name]=i});storeTaps();mark();draw()}
function linkRow(b){const linked=S.sections.filter(s=>S.text.mapping[s.index]===b.name);
 const n=S.numerator||4,occ0=linked.length&&coreList().includes(b)?occOf(b):null;
 const len=occ0?$("span",{class:"lenbox",title:"How long these lyrics run. Drag the end of the bar under the slides to change it."},
  $("span",{class:"lbl",text:"Length"}),$("b",{text:`${Math.round((secEnd(b)-occ0.start)/n*100)/100} bars`}),
  extendOf(b)?$("span",{class:"lbl",text:`(${extendOf(b)>0?"+":"−"}${Math.abs(extendOf(b))/n} ${extendOf(b)>0?"past":"before the end of"} ${occ0.name})`}):"",
  extendOf(b)?$("button",{class:"mini",title:"Back to the song section's own length",onclick:()=>{delete S.text.timing.extend[b.name];storeTaps();mark();draw()}},"✕"):""):"";
 return $("div",{class:"links"},len,$("span",{class:"lbl",text:"Plays at"}),songMap(b),
  $("span",{class:"lbl",text:linked.length?`${linked.length}×`:"nowhere yet"}),...againChips(linked))}
// where the words are sung again inside one section, each to take off
function againChips(linked){const n=S.numerator||4,out=linked.flatMap(s=>againAt(s).map(a=>$("span",{class:"lenbox"},
   $("b",{text:`${s.name} · bar ${Math.round((s.bar+a.beats/n)*100)/100}`}),
   $("button",{class:"mini",title:"Take this repeat off","aria-label":`Take the repeat in ${s.name} off`,onclick:()=>{histPush();S.text.timing.again[s.index]=againAt(s).filter(x=>x!==a);mark();draw()}},"✕"))));
 return out.length?[$("span",{class:"lbl",text:"Sung again at"}),...out]:[]}
// the whole song in a strip: click a part to play these lyrics there (or not); shift-click
// links every part from the last one linked before it
// with alternates, each time through is coloured by the version it plays; clicking one gives it the version open
// on the card (one that already plays it goes back to the Original; the Original's click takes the lyrics off, as before)
function songMap(b){const L=S.length||1,map=$("div",{class:"smap"});
 const occ0=coreList().includes(b)?occOf(b):null,hasAlt=alts(b).length>0,open=hasAlt?(altTab[b.name]||""):"";
 S.sections.forEach((s,i)=>{const cur=S.text.mapping[s.index],mine=cur===b.name,v=mine?versionAt(b,s):"",here=mine&&v===open;
  const tip=!mine?(cur?`plays ${cur}: click to repeat these here instead`:"no lyrics: click to repeat these lyrics here"):
   !hasAlt?"repeats these lyrics: click to take them off":
   here?(open?`plays “${open}”: click to play the Original here`:"plays the Original: click to take these lyrics off"):`plays ${v?"“"+v+"”":"the Original"}: click to play ${open?"“"+open+"”":"the Original"} here`;
  const seg=$(mine?"button":"div",{class:"sm"+(mine?" on":"")+(here?" here":"")+(cur&&!mine?" other":""),style:`left:${100*s.start/L}%;width:${100*(s.end-s.start)/L}%;`+(mine?`background:${altColor(b,v)}`:""),
   title:`${s.name} · bar ${barOf(s)} · ${tip} · shift-click: every part from the last linked one · to carry the slides on into the next parts, drag the white handle`},
   ...(mine?[$("span",{class:"mono",text:"bar "+barOf(s)+(occ0&&s===occ0?" · tapped":"")}),$("b",{text:hasAlt?(v||"Original"):s.name})]:[$("span",{text:s.name})]));
  seg.onclick=ev=>{if(mine&&hasAlt&&!(here&&!open)){histPush();const AT=altAt();if(here||!open)delete AT[s.index];else AT[s.index]=open;mark();keepSection(b.name,draw);return}
   relink(()=>{if(ev.shiftKey&&!mine){let k=i-1;while(k>=0&&S.text.mapping[S.sections[k].index]!==b.name)k--;
    for(let j=Math.max(0,k+1);j<=i;j++)S.text.mapping[S.sections[j].index]=b.name}else S.text.mapping[s.index]=mine?null:b.name},b.name)};
  map.append(seg)});
 if(occ0){
  // drag the end of the stretch across the parts after it: the slides carry on into them
  const n=S.numerator||4,base=baseEnd(b),ends=[...new Set(S.sections.map(x=>x.end))].filter(e=>e>=occ0.start+n);
  const ov=$("div",{class:"smext",style:`left:${100*base/L}%;width:${100*Math.max(0,extendOf(b))/L}%;${stripes(secColor(b.name))}`});
  const h=$("div",{class:"smh",style:`left:${100*secEnd(b)/L}%`,title:"Drag to stretch these lyrics across the parts after them (the slides carry on into them)"});
  h.onmousedown=ev=>{ev.preventDefault();ev.stopPropagation();const r=map.getBoundingClientRect();dragging=b.name;
   const move=m=>{const x=L*(m.clientX-r.left)/r.width;const e=ends.reduce((p,c)=>Math.abs(c-x)<Math.abs(p-x)?c:p,ends[0]);
    S.text.timing=S.text.timing||{};const ex=S.text.timing.extend=S.text.timing.extend||{};if(e-base)ex[b.name]=e-base;else delete ex[b.name];
    h.style.left=100*e/L+"%";ov.style.width=100*Math.max(0,e-base)/L+"%";refreshTaps()};
   const up=()=>{document.removeEventListener("mousemove",move);document.removeEventListener("mouseup",up);dragging=null;storeTaps();mark();draw()};
   document.addEventListener("mousemove",move);document.addEventListener("mouseup",up)};
  map.append(ov,h)}
 return map}
// the slides of a made layout that start inside chunks a..z (none made yet: the chunks themselves), for splitting and sending sections
function slidesFor(b,a,z,key){const src=b.slides[key],ch=(b.slides[DEF]||[]).slice(a,z);
 if(!src)return ch.filter(t=>t.trim());const inside=new Set(ch.map(firstLine));return src.filter(t=>inside.has(firstLine(t)))}
async function resetBlock(b){if(!(await sure(`Reset ${b.name}? Its taps and length change are cleared; its slides stay.`,"Reset",{danger:true})))return;
 Object.keys(taps).forEach(k=>{if(k.startsWith(b.name+":"))delete taps[k]});
 if(S.text.timing&&S.text.timing.extend)delete S.text.timing.extend[b.name];if(rec&&rec.b===b)stopRecording();storeTaps();mark();draw()}
function moreMenu(b){const wrap=$("div",{class:"menu"});
 wrap.append($("button",{class:"sbtn",title:"More",onclick:e=>{e.stopPropagation();wrap.classList.toggle("open")}},"⋯"),
  $("div",{class:"items"},coreList().includes(b)?$("button",{title:"The slides stay; link them to a song section again from the song map or the section list",onclick:async()=>{wrap.classList.remove("open");
    if(!(await sure("Unlink "+b.name+" from the song? Its slides stay here, with no song section to play at.","Unlink")))return;histPush();
    relink(()=>{for(const k in S.text.mapping)if(S.text.mapping[k]===b.name)S.text.mapping[k]=null})}},"Unlink these lyrics"):"",
   $("button",{onclick:async()=>{wrap.classList.remove("open");if(!(await sure("Delete "+b.name+"? Its slides go too.","Delete",{danger:true})))return;
   S.text.blocks=S.text.blocks.filter(x=>x!==b);for(const k in S.text.mapping)if(S.text.mapping[k]===b.name)S.text.mapping[k]=null;
   Object.keys(taps).forEach(k=>{if(k.startsWith(b.name+":"))delete taps[k]});storeTaps();mark();draw()}},"Delete these lyrics")));
 return wrap}
async function sendTo(b,i,t){if(!t)return;if(ver!==DEF){toast("Send slides on Default.",true);return}
 const one=b.slides[DEF]||[],moving=one.slice(i);if(!moving.length)return;
 const ta=(occurrences(t)[0]||{}).start,ba=(occurrences(b)[0]||{}).start;const ahead=ta==null||ba==null||ta>ba;   // later in the song: they go first
 if(!(await sure(`Move ${moving.filter(x=>x.trim()).length} slide(s) to the ${ahead?"start":"end"} of ${t.name}?`,"Move")))return;
 esForget(b);esForget(t);
 const keep=one.slice(0,i).filter(x=>x.trim()).length,m=moving.filter(x=>x.trim()).length;
 Object.keys(taps).forEach(k=>{if(k.startsWith(b.name+":")&&+k.slice(b.name.length+1)>=keep)delete taps[k]});
 if(ahead){const tk=Object.keys(taps).filter(k=>k.startsWith(t.name+":")).map(k=>[+k.slice(t.name.length+1),taps[k]]);
  tk.forEach(([k])=>delete taps[t.name+":"+k]);tk.forEach(([k,v])=>taps[t.name+":"+(k+m)]=v)}
 const tOld=(t.slides[DEF]||[]).filter(x=>x.trim());
 t.slides[DEF]=ahead?[...moving,...(t.slides[DEF]||[])]:[...(t.slides[DEF]||[]),...moving];
 const cu=customNames().filter(k=>b.slides[k]||t.slides[k]),mvC={},restC={};cu.forEach(k=>{mvC[k]=slidesFor(b,i,one.length,k);restC[k]=slidesFor(b,0,i,k);
  const base=t.slides[k]||tOld;t.slides[k]=ahead?[...mvC[k],...base]:[...base,...mvC[k]]});
 b.slides={[DEF]:one.slice(0,i)};cu.forEach(k=>b.slides[k]=restC[k]);
 b.lines=b.slides[DEF].filter(x=>x.trim());t.lines=t.slides[DEF].filter(x=>x.trim());storeTaps();mark();draw()}
const newSection=n=>{if(block(n))throw new Error("There's already a lyric section called "+n+".")};
async function splitAt(b,i){const one=b.slides[DEF]||[];if(ver!==DEF){toast("Split on Default: switch to Default and use ✂ on the slide that starts the new section.",true);return}
 if(i<=0||i>=one.length)return;
 // suggest the next song section after this one that has no lyrics yet (e.g. REFRAIN after the BRIDGE)
 const mine=S.sections.filter(s=>S.text.mapping[s.index]===b.name);const after=mine.length?S.sections.find(s=>s.start>=mine[0].end&&!S.text.mapping[s.index]):null;
 const name=await named("Name the new lyric section",after?after.name.toUpperCase():"",{yes:"Split",note:"It starts at this slide.",go:newSection});if(!name)return;
 const keepTaps=one.slice(0,i).filter(t=>t.trim()).length;
 esForget(b);
 Object.keys(taps).forEach(k=>{if(k.startsWith(b.name+":")&&+k.slice(b.name.length+1)>=keepTaps)delete taps[k]});
const rest1=one.slice(i),cu=customNames().filter(k=>b.slides[k]),firstC={},restC={};
 cu.forEach(k=>{firstC[k]=slidesFor(b,0,i,k);restC[k]=slidesFor(b,i,one.length,k)});
 b.slides={[DEF]:one.slice(0,i)};cu.forEach(k=>b.slides[k]=firstC[k]);b.lines=b.slides[DEF].filter(t=>t.trim());
 const nb={name,lines:rest1.filter(t=>t.trim()),slides:{[DEF]:rest1}};cu.forEach(k=>nb.slides[k]=restC[k]);openSecs.add(name);
 S.text.blocks.splice(S.text.blocks.indexOf(b)+1,0,nb);
 // link it to the song sections with its name that have no lyrics yet
 const want=norm(name).replace(/ \d+$/,"");
 relink(()=>S.sections.forEach(s=>{if(!S.text.mapping[s.index]&&norm(s.name).replace(/ \d+$/,"")===want)S.text.mapping[s.index]=name}))}
async function joinUp(b){if(ver!==DEF){toast("Join on Default: switch to Default and use ⤒ on the first slide.",true);return}
 const order=[...document.querySelectorAll(".section .gname")].map(e=>e.value);const k=order.indexOf(b.name);const prev=k>0?block(order[k-1]):null;
 if(!prev){toast("There's no lyric section above this one.",true);return}
 if(!(await sure(`Join ${b.name}'s slides onto the end of ${prev.name}? ${b.name} goes away, and the song sections it played at are left without lyrics.`,"Join")))return;
 Object.keys(taps).forEach(t=>{if(t.startsWith(b.name+":")||t.startsWith(prev.name+":"))delete taps[t]});
 esForget(b);esForget(prev);
 customNames().filter(k=>prev.slides[k]||b.slides[k]).forEach(k=>{const ch=x=>(x.slides[DEF]||[]).filter(t=>t.trim());prev.slides[k]=[...(prev.slides[k]||ch(prev)),...(b.slides[k]||ch(b))]});
 prev.slides[DEF]=[...(prev.slides[DEF]||[]),...(b.slides[DEF]||[])];
 prev.lines=prev.slides[DEF].filter(t=>t.trim());
 relink(()=>{S.text.blocks=S.text.blocks.filter(x=>x!==b);for(const m in S.text.mapping)if(S.text.mapping[m]===b.name)S.text.mapping[m]=null})}
function tapBar(){const N=S.numerator||4;if(Q==null)Q=(S.lyric_snap||0.5)*N;      // the default snap is a fraction of a bar (Settings > Lyrics)      // snap: ½ bar by default
 const qsel=$("div",{class:"seg"},...[[N,"Bar"],[N/2,"1/2"],[1,"1/4"],[0.5,"1/8"]].map(([v,l])=>$("button",{class:Q===v?"on":"",onclick:()=>{Q=v;draw()}},l)));
 const ra=$("select",{class:"occ",title:"In the exported ProPresenter cues, slides show this much before the beat you tapped, so people can read ahead. Taps stay on the grid.",
   onchange:e=>{S.text.timing=S.text.timing||{};S.text.timing.read_ahead=parseFloat(e.target.value);mark()}},
   ...[[0,"on the beat"],[0.5,"½ beat early"],[1,"1 beat early"],[2,"2 beats early"]].map(([v,l])=>{const o=$("option",{value:v,text:l});if(readAhead()===v)o.selected=true;return o}));
 const stemLabel=()=>{const st=S.stems.filter(s=>!s.reference).map(s=>s.file),rf=S.stems.filter(s=>s.reference).map(s=>s.file);
  const allSt=st.length&&st.every(f=>chosen.includes(f)),anySt=st.some(f=>chosen.includes(f)),hasRf=rf.some(f=>chosen.includes(f));
  if(fillGaps())return "Play: reference (stems where it's missing) ▾";
  return "Play: "+(!chosen.length?"nothing":hasRf&&!anySt?"reference":allSt&&!hasRf?"all stems":allSt&&hasRf?"reference + all stems":`${chosen.length} of ${S.stems.length}`)+" ▾"};
 const sbtn=$("button",{title:"Which stems play here",onclick:e=>{e.stopPropagation();pop.classList.toggle("open")}},stemLabel());
 const boxes=S.stems.map(s=>{const c=$("input",{type:"checkbox"});c.checked=chosen.includes(s.file);
  c.onchange=()=>{chosen=c.checked?[...chosen,s.file]:chosen.filter(f=>f!==s.file);sbtn.textContent=stemLabel();if(playing)play(beatsNow())};return [s.file,c,$("label",{class:s.reference?"ref":""},c,s.name)]});
 const setAll=on=>{chosen=on?S.stems.map(s=>s.file):[];boxes.forEach(([f,c])=>c.checked=on);sbtn.textContent=stemLabel();if(playing)on?play(beatsNow()):stop()};
 const setOnly=list=>{chosen=list.map(s=>s.file);boxes.forEach(([f,c])=>c.checked=chosen.includes(f));sbtn.textContent=stemLabel();if(playing)chosen.length?play(beatsNow()):stop()};
 const pop=$("div",{class:"stempop",onclick:e=>e.stopPropagation()},$("div",{class:"row",style:"margin-bottom:8px"},$("span",{class:"lbl",text:"Play these stems"}),
   S.stems.some(s=>s.reference)?$("button",{class:"mini",onclick:()=>setOnly(S.stems.filter(s=>s.reference))},"Reference"):"",
   $("button",{class:"mini",onclick:()=>setOnly(S.stems.filter(s=>!s.reference))},"All stems"),$("button",{class:"mini",onclick:()=>setAll(false)},"None")),
  $("div",{class:"stems"},...boxes.map(x=>x[2])));
 const stems=$("div",{class:"stemwrap"},sbtn,pop);
 return [$("div",{class:"tapbar"},
  $("div",{class:"seg lmode",title:"Quick: record only the sections that still need taps, straight on into the very next part, otherwise a jump with the pre-roll. Complete: straight through from the playhead."},
   ...[["complete","Complete"],["quick","Quick"]].map(([v,l])=>$("button",{class:LMODE===v?"on":"",...(rec?{disabled:""}:{}),onclick:()=>{LMODE=v;try{localStorage.setItem("tb.lyrmode",v)}catch(e){}draw()}},l))),
  $("button",{class:"recall",title:LMODE==="quick"?"Record the sections that still need taps, from the first one, each with the pre-roll and a count-in":"Record from the playhead, straight through (pre-roll with a count-in). Move the playhead by clicking the song bar.",onclick:()=>{if(rec){stopRecording();return}
   if(!coreList().length){const st=document.getElementById("tapstatus");if(st)st.textContent=noCoreReason();return}LMODE==="quick"?recordNext():recordFrom(recordBeat())}},rec?"■ Stop recording":"● Record sections"),
  $("button",{id:"playbtn",class:"play",onclick:()=>{rec=null;playing||starting?stop():play(posBeats)}},"▶ Play"),
  $("button",{title:"Back to the start",onclick:()=>{stop();posBeats=0;refreshTaps();tick()}},"⏮"),$("span",{class:"pos",id:"pos",text:fmt(Math.floor(posBeats*2)/2)}),
  $("span",{class:"lbl",text:"Pre-roll"}),$("select",{class:"occ",title:"How long recording plays before the slides to tap, with a count-in in the last bar",
   onchange:e=>{PRE=+e.target.value;try{localStorage.setItem("tb.preroll",PRE)}catch(x){}}},...[0.5,1,1.5,2,2.5,3].map(v=>{const o=$("option",{value:v,text:(v===0.5?"½":String(v).replace(".5","½"))+(v>1?" bars":" bar")});if(v===PRE)o.selected=true;return o})),
  $("span",{class:"lbl",text:"Snap"}),qsel,$("span",{class:"lbl",text:"Export shift"}),ra,
  $("button",{title:"Space the slides of every section that isn't tapped yet evenly, on downbeats",onclick:autofillAll},"Autofill"),stems,
  $("span",{class:"status",id:"tapstatus"}))]}
// Play uses the reference recording when the song has one, otherwise all the full stems.
// With a section map that leaves parts out, the stems play there (fillGaps).
function defaultStems(){const r=S.stems.filter(s=>s.reference);if(r.length&&refGaps().length)return S.stems.map(s=>s.file);return (r.length?r:S.stems).map(s=>s.file)}
function fillGaps(){if(!refGaps().length||!chosen||!chosen.some(f=>f.startsWith("ref:")))return false;const d=defaultStems();return d.length===chosen.length&&d.every(f=>chosen.includes(f))}
// keep a lyric section's card where it is on screen through a redraw (changing layout changes the cards' heights;
// linking can move a card to another place in the song order)
const secCard=n=>n==null?null:[...document.querySelectorAll(".section.group[data-sec]")].find(e=>e.dataset.sec===n)||null;
function topSection(){const m=document.getElementById("main").getBoundingClientRect(),band=document.querySelector(".band"),top=band?band.getBoundingClientRect().bottom:m.top;
 const y=top+Math.min(160,(m.bottom-top)/4),cs=[...document.querySelectorAll(".section.group[data-sec]")];      // the card a little below the pinned bar
 const c=cs.find(e=>e.getBoundingClientRect().bottom>y)||cs[cs.length-1];return c?c.dataset.sec:null}
function keepSection(name,fn){const m=document.getElementById("main"),el=secCard(name),y0=el?el.getBoundingClientRect().top:null;fn();
 if(y0==null)return;const fix=()=>{const nu=secCard(name);if(nu)m.scrollTop+=nu.getBoundingClientRect().top-y0};
 fix();requestAnimationFrame(fix)}          // and again once the slide text boxes have grown to fit (next frame)
