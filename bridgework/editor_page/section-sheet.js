// ---- the section sheet (Song tab): a row per section, typed like the lyric editor's lines ----------------------
// Name, bars and (a Bridgework song's) odd last bar are typed; Tab goes name → bars → last bar, Return to the next
// section (or a new one after the last), ⌥ Return adds a section under the one you're in, ↑ ↓ previous / next,
// ⌫ in an empty name deletes it. Only the selected section's row shows until "Show all". A Bridgework song's new
// section starts as long as the one above it; a download's splits the one it's typed in (its audio can't grow), and
// its bars move where the next section starts. Linked sections (the same name) change together, as on the strip.
// A new section is a draft row until it has a name (a nameless section isn't kept), then it's added.
let sheetAll=false;              // "Show all": for this visit to the tab
let sheetFocus=null,sheetDraft=null;       // where the cursor goes after the next draw; {at, bars} of a new row
function sheetKeep(){if(sheetFocus)return sheetFocus;const a=document.activeElement;    // a move asked for (Tab, Return) wins
 if(a&&a.dataset&&a.dataset.sheet)return {k:a.dataset.sheet,v:a.value,s:a.selectionStart,e:a.selectionEnd,dirty:a.value!==a.defaultValue};
 return sheetFocus}
function sheetRestore(k){if(!k)return;const el=document.querySelector(`[data-sheet="${k.k}"]`);if(!el||el.disabled)return;
 sheetFocus=null;if(k.dirty&&k.v!=null)el.value=k.v;el.focus();
 try{if(k.all)el.select();else{const p=k.s!=null?Math.min(k.s,el.value.length):el.value.length;el.setSelectionRange(p,k.e!=null?Math.min(k.e,el.value.length):p)}}catch(e){}}
function sheetGo(k,all){sheetFocus={k,all:!!all}}
function lastBar(text,E){const t=String(text||"").trim(),nm=E.numerator||4,dn=E.denominator||4;if(!t)return nm;
 const m=t.match(/^(\d{1,2})(?:\s*\/\s*(\d))?$/);if(!m||(m[2]&&+m[2]!==dn))return null;const k=+m[1];return k>=1&&k<=15?k:null}
function secSheet(){const E=S.made,count=E?E.sections.length:S.sections.length,n=S.numerator||4;if(!count)return "";
 const busy=E?madeBusy:secBusy,dis=busy?{disabled:""}:{},D=sheetDraft;
 if(refSel==null||refSel>=count)refSel=Math.min(refSel==null?0:refSel,count-1);
 // the rows in order, a draft among them
 const list=[];let bar=E?(E.count_in||0)+1:0;
 for(let i=0;i<count;i++){
  const x=E?E.sections[i]:S.sections[i],bars=E?x.bars:Math.round(x.bars),start=E?bar:Math.round(S.sections[i].bar);
  list.push({i,x,bars,start});if(E)bar+=x.bars;
  if(D&&D.at===i+1)list.push({draft:true,i:i+1,bars:D.bars,start:E?bar:D.above?Math.round(S.sections[i+1].bar):start+bars-D.bars})}
 if(D&&D.at===0)list.unshift({draft:true,i:0,bars:D.bars,start:E?(E.count_in||0)+1:1});
 const shown=sheetAll?list:list.filter(r=>D?r.draft:r.i===refSel);
 const cols=E?"34px 10px minmax(150px,1fr) 80px 96px 84px 84px 132px":"34px 10px minmax(150px,1fr) 80px 84px 100px";
 const row=r=>{const key=f=>(r.draft?"d":r.i)+":"+f,x=r.x,i=r.i;
  const fields=E?["name","bars","last"]:["name","bars"];
  // move the cursor: another row (same field, or its name), or a new draft after this row
  const toRow=(j,f)=>{if(j<0||j>=count)return false;sheetDraft=null;refSel=j;sheetGo(j+":"+f);draw();return true};
  const addAfter=()=>addAt(i+1,"",false);
  // this section and the one before become one, with this one's name and both lengths, in the one before's place
  const mergeUp=(i,nm)=>{const at=i-1;refSel=at;sheetFocus={k:at+":name",s:0,e:0};
   if(E){const p0=E.sections[at];if(p0.beats){toast(p0.name+" ends on an odd bar, so it can't be joined to "+nm+". Make its last bar whole first.",true);sheetFocus=null;return}
    const linked=E.sections.some((y,j)=>j!==i&&j!==at&&secKey(y)===secKey({...E.sections[i],name:nm}));madeApply(F=>{const p=F.sections[at],c=F.sections[i];c.name=nm;c.bars+=p.bars;if(linked)c.linked=false;F.sections.splice(at,1)},[at]);return}
   secSave({op:"merge",i:at,name:nm})};
  // a new section's draft at `at` (above this one, or after it): a Bridgework song's starts as long as this one;
  // a download's takes half of this one (the start of it when above, the end when after)
  const addAt=(at,nm,above)=>{const b=E?x.bars:Math.floor(x.bars/2);
   if(!E&&b<1){toast(x.name+" is too short to split.",true);return}
   sheetDraft={at,bars:b,name:nm||"",above:!!above&&!E};sheetGo("d:name");draw()};
  const commit=(f,v)=>{                                     // true when something is being saved (it redraws then)
   v=String(v).trim();
   if(r.draft){if(!sheetDraft)return false;                // (already added: the field's change event after a key)
    if(f==="bars"){const b=Math.round(+v),from=S.sections[D.above?D.at:D.at-1];if(b>=1&&b<=(E?128:Math.round(from.bars)-1))sheetDraft.bars=b;return false}
    if(f!=="name"||!v)return false;
    const at=D.at,b=D.bars,above=D.above;sheetDraft=null;refSel=at;
    if(E){const g=E.sections.find(y=>y.linked!==false&&secKey(y)===secKey({name:v}));      // "Chorus": as long as the other Choruses
     madeApply(F=>{F.sections.splice(at,0,g?{name:v,bars:g.bars,...(g.beats?{beats:g.beats}:{}),...("click" in g?{click:g.click}:{})}:{name:v,bars:b})},[at])}
    else if(above){const x0=S.sections[at];      // the section keeps its name on its later bars; the new one takes its first bars
     secSave({op:"add",i:at,name:x0.name,bars:Math.round(x0.bars)-b}).then(()=>{if(S.sections[at]&&S.sections[at+1]&&S.sections[at+1].name===x0.name)return secSave({op:"rename",i:at,name:v})})}
    else secSave({op:"add",i:at-1,name:v,bars:b});
    return true}
   if(E){
    if(f==="name"){if(!v||v===x.name)return false;const g=x.linked===false?null:E.sections.find((y,j)=>j!==i&&y.linked!==false&&secKey(y)===secKey({name:v}));
     madeApply(F=>{const s=F.sections[i];s.name=v;if(g){s.bars=g.bars;if(g.beats)s.beats=g.beats;else delete s.beats;if("click" in g)s.click=g.click;else delete s.click}});return true}      // only this one: a new name is how it stops being linked (Chorus → Chorus 2)
    if(f==="bars"){const b=Math.round(+v);if(!(b>=1&&b<=128)||b===x.bars)return false;madeEdit(i,s=>{s.bars=b});return true}
    if(f==="last"){const k=lastBar(v,E);if(k==null){toast("Type the last bar as beats, like 2 or 2/"+(E.denominator||4)+". Leave it empty for an ordinary bar.",true);return false}
     if(k===(x.beats||E.numerator||4))return false;madeEdit(i,s=>{if(k===(E.numerator||4))delete s.beats;else s.beats=k});return true}
    return false}
   if(f==="name"){if(!v||v===x.name)return false;secSave({op:"rename",i,name:v});return true}
   if(f==="bars"){const b=Math.round(+v),last=i===count-1,nx=S.sections[i+1];
    if(b===r.bars)return false;
    if(last||!(b>=1)||!(nx&&(nx.end-nx.start)/n-(b-r.bars)>=1)){toast(last?"The last section ends where the song does.":"There isn't room: the next section would have no bars left.",true);return false}
    secSave({op:"resize",i,bars:b});return true}
   return false};
  const keys=f=>e=>{const k=e.key,v=e.target.value,fi=fields.indexOf(f);
   if(["Enter","Tab","ArrowUp","ArrowDown","Escape"].includes(k))e.target.dataset.done=v;      // saved by the key: not again by the change event
   if(k==="Enter"&&e.altKey){e.preventDefault();if(r.draft){commit(f,v);return}
    const pos=e.target.selectionStart,txt=v.trim();
    if(f==="name"&&txt&&pos===0){addAt(i,"",true);return}                                   // cursor before the name: above
    if(f==="name"&&txt&&pos<v.length){const left=v.slice(0,pos).trim(),right=v.slice(pos).trim();
     if(!left){addAt(i,right,true);return}
     if(left!==x.name){if(E)madeApply(F=>{F.sections[i].name=left});else{sheetDraft={at:i+1,bars:Math.floor(x.bars/2),name:right};sheetGo("d:name");secSave({op:"rename",i,name:left});return}}
     addAt(i+1,right,false);return}
    const saved=commit(f,v);if(saved&&!E)return;addAfter();return}
   if(k==="Enter"){e.preventDefault();if(r.draft){if(f==="name"&&v.trim()){sheetGo((D.at)+":bars",true);commit(f,v)}return}
    const j=i+1;if(j<count){sheetGo(j+":name");refSel=j;if(!commit(f,v))draw()}else{if(!commit(f,v)||E)addAfter()}return}
   if(k==="Tab"){const g=fields[fi+(e.shiftKey?-1:1)];if(!g)return;e.preventDefault();
    if(r.draft){if(f==="name"&&v.trim()){sheetGo(D.at+":"+g,true);commit(f,v)}else{commit(f,v);sheetGo(key(g),true);draw()}return}
    sheetGo(key(g),true);if(!commit(f,v))draw();return}
   if(k==="ArrowDown"||k==="ArrowUp"){if(k==="ArrowDown"&&e.target.selectionStart!==v.length)return;if(k==="ArrowUp"&&e.target.selectionStart!==0)return;
    if(r.draft)return;e.preventDefault();const j=i+(k==="ArrowDown"?1:-1);if(j<0||j>=count)return;sheetGo(j+":"+f);refSel=j;if(!commit(f,v))draw();return}
   if(k==="Escape"&&r.draft){e.preventDefault();sheetDraft=null;refSel=Math.max(0,D.at-1);sheetGo(refSel+":name");draw();return}
   if(k==="Backspace"&&f==="name"&&v.trim()&&!r.draft&&i>0&&e.target.selectionStart===0&&e.target.selectionEnd===0){
    e.preventDefault();e.target.dataset.done=v;mergeUp(i,v.trim());return}
   if(k==="Backspace"&&f==="name"&&!v){
    if(r.draft){e.preventDefault();sheetDraft=null;refSel=Math.max(0,D.at-1);sheetGo(refSel+":name");draw();return}
    if(E&&count>1){e.preventDefault();const j=Math.max(0,i-1);sheetGo(j+":name");refSel=j;madeDel(i)}}};
  const inp=(f,val,attrs)=>{const el=$("input",{class:"txt sheetin","data-sheet":key(f),value:String(val??""),...dis,...attrs,onkeydown:keys(f),
   onfocus:()=>{if(!r.draft&&refSel!==i){refSel=i;document.querySelectorAll(".rsec[data-i]").forEach(b=>b.classList.toggle("sel",+b.dataset.i===i))}},
   onchange:e=>{const v=e.target.value;if(e.target.dataset.done===v)return;setTimeout(()=>commit(f,v),0)}});
   el.defaultValue=String(val??"");return el};       // what's saved, so typed-but-unsaved text can be told apart
  const name=inp("name",r.draft?(D.name||""):x.name,{list:"secnames",placeholder:r.draft?"New section's name":"Name","aria-label":"Section name"});
  const bars=inp("bars",r.bars,{inputmode:"numeric","aria-label":"Bars",style:"text-align:right",...(!E&&!r.draft&&i===count-1?{disabled:"",title:"The last section ends where the song does"}:{})});
  const cells=[$("span",{class:"lbl",text:String(i+1)}),r.draft?$("span",{class:"sheetsw",style:"background:var(--n25)"}):
   $("button",{class:"sheetsw",tabindex:"-1",style:`background:${secColor(x.name)}`,title:"The colour of every "+x.name+" section (and its ProPresenter group). Click to change it.","aria-label":"Colour of "+x.name,onclick:e=>colorPick(e.currentTarget,x.name)})];
  let chip="";
  if(E&&!r.draft){const others=sameName(E,i),ps=peersOf(E,i).length;
   chip=x.linked===false?(others?$("button",{class:"sheetchip own",tabindex:"-1",title:"Edited on its own. Click to change with the other "+x.name+" sections again (it takes their length and settings).",...dis,onclick:()=>linkSec(i)},"own"):""):
    ps>1?$("button",{class:"sheetchip",tabindex:"-1",title:"Linked: the "+ps+" "+x.name+" sections change length together. Click to edit this one on its own.",...dis,onclick:()=>unlinkSec(i)},"⛓ ×"+ps):""}
  cells.push($("div",{class:"sheetname"},name,chip),bars);
  if(E){cells.push(r.draft?$("span"):inp("last",x.beats?x.beats+"/"+(E.denominator||4):"",{placeholder:(E.numerator||4)+"/"+(E.denominator||4),"aria-label":"Last bar, when it's odd",title:"An odd last bar: 5/4 ending a 4/4 section, or a 2/4 push. Empty is an ordinary bar.",...(x.beats?{style:"color:var(--attn2)"}:{})}));
   const on=r.draft?true:clickOn(x);
   cells.push(r.draft?$("span"):$("button",{class:"sheettog"+(on?" on":""),"aria-pressed":on?"true":"false",tabindex:"-1",...dis,title:on?"The click plays in this section":"No click in this section",onclick:()=>madeEdit(i,s=>{s.click=!on})},on?"Click on":"No click"))}
  cells.push($("span",{class:"lbl",text:"bar "+r.start}));
  const acts=$("div",{class:"sheetacts"});
  if(!r.draft){acts.append($("button",{class:"ib play",tabindex:"-1",title:"Hear this section","aria-label":"Play "+x.name,onclick:()=>playSection(i)},"▶"));
   if(E)acts.append($("button",{class:"ib",tabindex:"-1",title:"Copy it in after itself","aria-label":"Copy "+x.name,...dis,onclick:()=>{refSel=i+1;madeApply(F=>{F.sections.splice(i+1,0,secCopy(F.sections[i]))})}},"⧉"),
    $("button",{class:"ib",tabindex:"-1",title:"Delete this section","aria-label":"Delete "+x.name,...dis,...(count>1?{}:{disabled:""}),onclick:()=>{refSel=Math.max(0,i-1);madeDel(i)}},"✕"));
   else if(count>1){const into=i>0?i-1:0;
    acts.append($("button",{class:"ib",tabindex:"-1",...dis,title:i>0?"Merge into "+S.sections[i-1].name+", the section before":"Merge "+S.sections[1].name+" into this one","aria-label":"Merge "+x.name,
     onclick:async()=>{const keep=S.sections[into].name,gone=S.sections[into+1].name;if((await sure("Merge "+keep+" and "+gone+" into one section called "+keep+"?\n\nArrangements that name "+gone+" will use "+keep+" instead.","Merge"))){refSel=into;secSave({op:"merge",i:into})}}},i>0?"⤒":"⤓"))}}
  else acts.append($("span",{class:"lbl",text:E?"new":"split"}));
  cells.push(acts);
  return $("div",{class:"sheetrow"+(!r.draft&&i===refSel?" sel":"")+(r.draft?" draft":""),style:`grid-template-columns:${cols}`},...cells)};
 const head=$("div",{class:"sheetrow sheethead",style:`grid-template-columns:${cols}`},$("span",{text:"#"}),$("span"),$("span",{text:"SECTION"}),$("span",{text:"BARS"}),
  ...(E?[$("span",{text:"LAST BAR"}),$("span",{text:"CLICK"})]:[]),$("span",{text:"STARTS"}),$("span"));
 const foot=$("div",{class:"sheetfoot"},
  E?$("button",{...dis,onclick:()=>{sheetDraft={at:count,bars:E.sections[count-1].bars};sheetGo("d:name");draw()}},"+ Add section"):"",
  !E&&S.sections_edited?$("button",{...dis,onclick:secReset,title:"Go back to the sections Bridgework found in the set"},"Reset to detected"):"",
  $("span",{class:"lbl sheetkeys"},$("kbd",{text:"⌥ Return"}),E?" adds a section where the cursor is (before the name: above) · ":" splits this section where the cursor is · ",$("kbd",{text:"← →"})," bars (section selected) · ",$("kbd",{text:"Return"})," next · ",$("kbd",{text:"Tab"})," name → bars"+(E?" → last bar":"")+" · ",$("kbd",{text:"↑ ↓"})," previous / next"+(E?" · ":""),E?$("kbd",{text:"⌫"}):"",E?" in an empty name deletes it, at the start of a name joins it to the one before; with a section selected, removes it":""));
 return $("div",{class:"sheet"},head,...shown.map(row),foot)}
function refSectionsCard(){const E=S.made,dis=madeBusy?{disabled:""}:{},n=S.numerator||4,first=S.sections[0];
 if(refSel!=null&&!madeBusy&&refSel>=(E?E.sections.length:S.sections.length))refSel=null;        // (while saving, the new section isn't in S yet)
 const card=$("div",{class:"card secscard"},$("div",{class:"cardhead"},$("h3",{text:"Sections"}),
  $("span",{class:"lbl",text:E?"Build the song's sections in order. ▶ plays one with the Guide and Click"+(refChoice().file?" and your reference":""):"From "+(S.origin&&S.origin[0]==="Ableton song"?"the Ableton sets":"the MultiTracks download")+". ▶ plays a section with the Guide and Click"+(refChoice().file?" and your reference":"")}),$("span",{style:"flex:1"}),
  E?$("span",{class:"playnote"+(heardOld?" warn":""),title:"Edits save and remake the Click and Guide straight away. What's playing carries on with the old ones until you stop (space) and play again.",
    text:heardOld?"Changed while playing: stop and play again to hear it":"Playing keeps the old Click and Guide until you stop and play again"}):"",
  $("button",{class:"foldbtn"+(sheetAll?" on":""),"aria-expanded":sheetAll?"true":"false",onclick:()=>{sheetAll=!sheetAll;draw()}},
   sheetAll?"Only the selected one ▴":"Show all "+(E?E.sections.length:S.sections.length)+" sections ▾"),
  $("datalist",{id:"secnames"},...SEC_NAMES.map(v=>$("option",{value:v})))));
 const strip=$("div",{class:"secstrip2"}),tot=(S.sections.length?S.sections[S.sections.length-1].end:S.length)||1;
 // blocks are placed by percentage, not flex: flex gives short ones a minimum width and shoves the rest out from under the playhead
 const at=(a,b)=>`position:absolute;top:0;bottom:0;overflow:hidden;left:${100*a/tot}%;width:${100*(b-a)/tot}%`;
 if(first&&first.start>0)strip.append($("div",{class:"rsec ci",style:at(0,first.start),title:"The count-in"},$("span",{text:"Count In"}),$("small",{text:first.start/n+" bar"+(first.start/n===1?"":"s")})));
 S.sections.forEach((x,i)=>{const on=solo==="ref"&&soloSec===i,ms=E&&E.sections[i];
  const label=ms?ms.bars+" bars"+(ms.beats?" · ends "+ms.beats+"/"+(E.denominator||4):"")+(clickOn(ms)?"":" · no click")+(ms.linked===false?" · own":""):x.bars+" bars";
  const canDrag=E?!!ms:(i<S.sections.length-1&&!secBusy);
  const blk=$("div",{class:"rsec"+(ms?" movable":"")+(refSel===i?" sel":"")+(refZoom==="sec"&&refSecView===i?" viewing":""),"data-i":String(i),style:at(x.start,x.end)+`;background:${secColor(x.name)}`,title:x.name+" · "+label+" · click to look at it below and edit it"+(ms?" · drag it to move it":"")+(canDrag?" · drag its right edge to change its length":""),
   onclick:()=>{if(secMoved){secMoved=false;return}if(!madeBusy&&!secBusy){refSel=i;sheetDraft=null}refZoom="sec";refSecView=i;draw()},
   ...(ms&&!madeBusy?{onpointerdown:e=>secMove(e,i,blk)}:{})},
   $("span",{text:x.name}),$("small",{class:"rlen",text:label}),
   $("button",{class:"secplay"+(on&&soloPlay?" on":"")+(on&&soloLoad?" loading":""),"data-i":String(i),title:on&&soloLoad?"Loading… click to cancel":on&&soloPlay?"Stop":"Hear this section",
    onclick:e=>{e.stopPropagation();playSection(i)}},on&&soloLoad?"…":on&&soloPlay?"❚❚":"▶"));
  if(canDrag)blk.append($("div",{class:"rsedge",role:"separator","aria-label":"Drag to change the length of "+x.name,onpointerdown:e=>secDrag(e,i,blk)}));
  strip.append(blk)});
 strip.append($("div",{class:"playhead","data-t0":"0","data-t1":String((S.sections.length?S.sections[S.sections.length-1].end:S.length)*60/S.bpm)}));
 card.append($("div",{class:"secwrap"},strip,songWave(tot)));
 card.append(secSheet());
 if(E&&madeMsg)card.append($("div",{class:"lbl",style:"padding:0 14px 12px",text:madeMsg}));
 return pane(card,"sections",{main:true})}
