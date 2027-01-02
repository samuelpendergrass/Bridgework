// the top row of the section panel: play it, its name, and what goes for the whole part. For several parts, what they can share
function partHead(l,V){const a=curArr(),body=arrBody(),one=l.length===1,cue=one?guideCuePick(asObj(a.sequence[l[0]]),body[l[0]]||{}):null;
 return $("div",{class:"barhead"},
   V?$("button",{class:"play",id:"barplay",title:"Play this section","aria-label":"Play this section",onclick:()=>barPlay(V)},"▶"):null,
   one?$("input",{class:"txt barnm","aria-label":"Name",value:bn(a.sequence[l[0]]),title:"What this part is called in Live and AbleSet (e.g. Intro). Its Guide cue follows the name.",onchange:e=>setLabel(e.target.value)}):$("b",{text:l.length+" sections"}),
   V?$("span",{class:"lbl",text:V.n+(V.n===1?" bar":" bars")}):null,
   $("button",{class:lyricsOff()?"":"on",title:lyricsOff()?"Lyrics are off here. Click to turn them back on.":"Lyrics are on. Click to turn them off here (and silence the vocal tracks), e.g. to make a chorus an instrumental.",onclick:toggleLyrics},"Lyrics"),
   voxButton(l,V),
   ...(cue?[$("span",{class:"lbl",text:"Guide cue"}),cue.now]:[]),
   one?countPick(l[0],asObj(a.sequence[l[0]]),body[l[0]]):null,
   one?(()=>{const o=asObj(a.sequence[l[0]]),b=body[l[0]]||{},par=b.lyrics!=null&&b.lyrics>=0&&S.text?S.text.mapping[b.lyrics]:null,
     L=par&&S.text.alternates&&S.text.alternates[par]||[];if(!L.length)return null;
     const def=((S.text.timing||{}).alt_at||{})[b.lyrics]||"",cur=o.alt==null?"@":o.alt;
     return $("label",{class:"lbl",title:"Which version of "+par+"'s lyrics this part shows. Default follows the Lyrics tab's pick for this time through."},"Section lyrics ",
      $("select",{class:"occ",onchange:e=>setAlt(e.target.value==="@"?null:e.target.value)},
       $("option",{value:"@",...(cur==="@"?{selected:""}:{}),text:"Default · "+(def||"Original")}),
       $("option",{value:"",...(cur===""?{selected:""}:{}),text:"Original"}),
       ...L.map(z=>$("option",{value:z.name,...(cur===z.name?{selected:""}:{}),text:z.name}))))})():null,
   $("span",{class:"arrright"},
    $("button",{title:"Copy after the selection (⌥-drag copies anywhere)",onclick:()=>seqMoveSel(l[l.length-1]+1,true)},"Copy"),
    $("button",{class:"del",onclick:seqRemoveSel},"Delete")),
  $("button",{class:"barx",title:"Close (Esc)","aria-label":"Close the section panel",onclick:panelClose},"Close"),cue&&cue.list)}
// what the Guide calls out before the part, chosen as its section audio is: the button says what it is, and opens all there are
function guideCuePick(o,b){const secs=pickSecs(),cur=o.cue!=null?o.cue:null,at=cur>=0&&cur!==null?secAt(cur):null,says=b.guide_says||"",name=cur===-1?"None":at?at.name:says||"…";
 const why=b.guide_missing?"Neither the song's Guide nor the cue folder (Config/Guide) has a “"+o.name+"” cue, so it calls out “"+says+"”. ":b.guide_lib?"From the cue folder (Config/Guide), as the song's own Guide doesn't have it. ":"";
 const now=$("button",{id:"cuenow",class:"btn small barnow"+(b.guide_missing?" gwarn":""),"aria-expanded":cueOpen?"true":"false",title:why+(cueOpen?"Close the list":"Choose what the Guide calls out a bar before this section"),onclick:()=>{cueOpen=!cueOpen;barPick=false;barFoc="cuenow";draw()}},
  cur===-1||!name||name==="…"?null:secSw(name),(b.guide_missing?"⚠ ":"")+name,at?secBar(at):cur===null?$("small",{text:" auto"}):null,$("span",{class:"bararr",text:cueOpen?"▴":"▾"}));
 const pick=(v,title,...x)=>$("button",{class:"btn small"+(cur===v?" on":""),"aria-pressed":cur===v?"true":"false",title,onclick:()=>{cueOpen=false;barFoc="cuenow";if(cur===v)draw();else setCue(v)}},...x);
 return {now,list:!cueOpen?null:$("div",{class:"bartools barpicks cuepicks"},pick(null,"The song's own cue for this section's name. If it has none, the one in the cue folder (Config/Guide), or else the one its audio comes with","Auto"),
  ...secs.map(s=>pick(s.index,"Call out “"+s.name+"”",secSw(s.name),s.name,secBar(s)||"")),pick(-1,"The Guide calls out nothing here","None"))}}
// the Guide counts in here: the button is for the part's start, its arrow picks the bars (1 is the start) and how a bar is counted, as on the
// Song tab. A count's marker over the waveform (countLane) can be moved to any beat
let countOpen=false;
addEventListener("pointerdown",e=>{if(countOpen&&!(e.target.closest&&e.target.closest(".countin")))countShut()},true);
addEventListener("keydown",e=>{if(countOpen&&e.key==="Escape"){e.preventDefault();e.stopImmediatePropagation();countShut()}},true);
function countShut(){countOpen=false;document.querySelectorAll(".countin.open").forEach(x=>x.classList.remove("open"))}
const countAt=([k,t])=>"bar "+k+(t>1?", beat "+t:""),bigFirst=s=>s[0].toUpperCase()+s.slice(1);
const countAll=l=>l.every(p=>p[1]===1)?"bar"+(l.length===1?" ":"s ")+l.map(p=>p[0]).join(", "):l.length>2?l.length+" places":l.map(countAt).join(" · ");
function countHow(c){const E=countMeter(),opts=guideGroupOpts(E.numerator||4,E.denominator||4);return !c?guideNow(E):opts.includes(c.by)?c.by:opts[0]}
function countPick(i,o,b){const E=countMeter(),n=E.numerator||4,d=E.denominator||4,opts=guideGroupOpts(n,d),c=o.count,at=c?c.at:[],by=countHow(c);
 const first=!!b&&b.start<1e-6,len=b?Math.ceil((b.end-b.start)/(S.numerator||4)-1e-6):0,says=(b&&b.counts||[]).filter(x=>x.ok).map(x=>"\n"+bigFirst(countAt([x.bar,x.beat]))+": “"+x.says+"”").join("");
 const all=S.made?S.made.full_count:S.sections_edited&&S.settings.guide_full_count&&!(S.own_guide&&S.own_guide.from);
 const has=p=>at.some(q=>q.join()===p.join()),flip=p=>setCount(has(p)?at.filter(q=>q.join()!==p.join()):[...at,p],by),odd=at.filter(p=>p[1]>1);
 const chip=(text,on,title,go,off)=>$("button",{class:on?"on":"","aria-pressed":on?"true":"false",...(off?{disabled:""}:{}),title,onclick:go},text);
 const open=()=>{countOpen=!countOpen;box.classList.toggle("open",countOpen)};
 const box=$("span",{class:"menu countin"+(countOpen?" open":""),onclick:e=>e.stopPropagation()},
  $("button",{id:"countin",class:"cmain"+(c?" on":""),"aria-pressed":c?"true":"false",title:c?"The Guide counts in here. Click to turn it off"+says:first?"Pick the bars to count in to":"Have the Guide count the bar before this section"+(all?". The Song tab already counts into every section; this sets how for this one":", in place of what it says there"),
   onclick:()=>{if(c)setCount([]);else if(first)open();else setCount([[1,1]],by)}},"Count in"+(c&&at.join()!=="1,1"?": "+countAll(at):"")),
  $("button",{class:"carrow"+(c?" on":""),"aria-label":"Where to count in","aria-expanded":countOpen?"true":"false",title:"Choose where to count in, and how",onclick:open},"▾"),
  $("div",{class:"items"},
   $("div",{class:"lbl",text:"Count in to bar"}),
   $("div",{class:"cbars"},...Array.from({length:len},(_,k)=>k+1).map(k=>chip(String(k),has([k,1]),k===1?(first?"There's nothing before this section to count over":"The start of the section"):"The count is in bar "+(k-1)+" and leads to bar "+k,()=>flip([k,1]),k===1&&first&&!has([1,1])))),
   ...(odd.length?[$("div",{class:"lbl",text:"And to"}),$("div",{class:"cbars"},...odd.map(p=>chip(bigFirst(countAt(p))+" ✕",true,"Take this count away",()=>flip(p))))]:[]),
   $("div",{class:"lbl chint",text:"For another beat, drag a count's marker above the waveform, or click it and press ← or →."}),
   ...(opts.length>1?[$("div",{class:"lbl",text:"Guide counts"}),$("div",{class:"cbars"},...opts.map(g=>{const [t,w]=guideLabel(g,n,d);return chip(t,g===by&&!!c,g==="full"?"A count on "+w:"The bar in "+g.split("+").length+" parts, one count each: "+w,()=>setCount(at.length?at:first?[]:[[1,1]],g),!c&&first)}))]:[])));
 return box}
// under the part's name: where it's counted in, or why it isn't
function countNote(o,b){if(!o.count||!b||arrLayout.of!==arrLayoutKey)return null;const got=b.counts||[],at=got.map(x=>[x.bar,x.beat]),lost=o.count.at.filter(p=>!at.some(q=>q.join()===p.join())),odd=got.find(x=>!x.named);
 const say=(w,title,text)=>$("small",{class:w?"gwarn":"aplays",title,text});
 if(lost.length)return lost[0].join()==="1,1"?say(1,"There's nothing before this section to count over, so the Guide can't count in to its start.","⚠ No count in to bar 1"):say(1,"This section is shorter than that now.","⚠ No count in to "+countAll(lost));
 if(arrLayout.held)return say(1,arrLayout.held+" is editing this song, so the count can't be added to its Guide yet. It goes in by itself once they close the song.","⚠ Count in waits for the other editor");
 if(got.some(x=>!x.ok))return say(1,"The cue folder (Config/Guide) doesn't have the numbers this count needs, so the Guide stays as it was.","⚠ No count in");
 if(odd)return say(1,"The cue folder (Config/Guide) has no “"+odd.name+"” cue, so the count starts with “1” instead of the name.","Count in: "+odd.says);
 const why=got.some(x=>x.grouped)?"\nThe cue folder (Config/Guide) doesn't have all the numbers in this bar, so it's counted in groups: each group starts with its own number.":"";
 return say(0,got.map(x=>bigFirst(countAt([x.bar,x.beat]))+": “"+x.says+"”").join("\n")+why,"Count in: "+(at.join()==="1,1"?got[0].says:countAll(at)))}
// over the waveforms: each count as a line over the beats it takes, with a marker where it leads. A click picks the marker (blue), then ← → move it
// a quarter note, as they do a slide on the Lyrics tab, and Delete takes it away. It can be dragged there too
function countLane(V){const o=asObj(curArr().sequence[V.i]),c=o.count;if(!c)return null;const {W,P,n}=V,N=S.numerator||4,q=4/(countMeter().denominator||4),by=countHow(c),beats=V.b.end-V.b.start;
 const row=$("div",{class:"countlane"}),at=([k,t])=>(k-1)*N+(t-1)*q,spots=[];
 for(let k=0;k<n;k++)for(let y=0;y<N-1e-6;y+=NUDGE)if(k*N+y<beats-1e-6&&(k||y||V.b.start>1e-6))spots.push([k+1,Math.round(y/q)+1]);
 for(const p of c.at){const got=(V.b.counts||[]).find(y=>y.bar===p[0]&&y.beat===p[1]),x=at(p);if(x>=beats-1e-6)continue;
  const from=Math.max(-V.L*N,got?got.from:x),put=l=>setCount([...c.at.filter(y=>y!==p),...l],by);
  const free=spots.filter(z=>!c.at.some(y=>y!==p&&y.join()===z.join())),go=to=>{if(!to)return;barFoc="cmark"+to.join("-");put([to])};
  const label=z=>z[1]>1?z.join("."):String(z[0]);
  row.append($("i",{style:`left:${P(from/N)}%;width:${100*(x-from)/N/W}%`}),
   $("span",{class:"countmark",id:"cmark"+p.join("-"),tabindex:"0",role:"slider","aria-label":"Count in to","aria-valuemin":"0","aria-valuemax":String(beats),"aria-valuenow":String(x),"aria-valuetext":countAt(p),style:`left:${P(x/N)}%`,
    title:"Count in to "+countAt(p)+(got&&got.ok?": “"+got.says+"”":"")+"\nDrag it, or click it and press ← →, to move it a quarter note · Delete removes it",onclick:e=>{e.stopPropagation();e.currentTarget.focus()},
    onpointerdown:e=>{const m=e.currentTarget;let to=p;barDrag(e,row,W,d=>{to=free.reduce((l,z)=>Math.abs(at(z)-x-d*N)<Math.abs(at(l)-x-d*N)?z:l,p);m.style.left=P(at(to)/N)+"%";m.querySelector("b").textContent=label(to);m.previousElementSibling.style.display="none"},
     (ok,moved)=>{if(!moved)m.focus();else if(ok&&to!==p)go(to);else draw()})},
    onkeydown:e=>{if(e.metaKey||e.ctrlKey||e.altKey)return;const d=e.key==="ArrowLeft"?-1:e.key==="ArrowRight"?1:0;if(!d&&e.key!=="Delete"&&e.key!=="Backspace")return;e.preventDefault();e.stopPropagation();if(d)go(d<0?free.filter(z=>at(z)<x-1e-6).pop():free.find(z=>at(z)>x+1e-6));else put([])}},$("b",{text:label(p)})))}
 return row}
// the vocal tracks, on or muted, in the whole part or in the picked bars that are another section's. With the lyrics off they're silent
// whatever this says, and it's as it was once the lyrics are back
function voxButton(l,V){if(!singers())return null;if(lyricsOff())return $("button",{class:"vox",disabled:"",title:"Turning the lyrics off mutes the vocal tracks too. They’re back as they were when the lyrics are on again."},"Vocals off with Lyrics");
 const q=curArr().sequence,runs=V&&(barSel!=null||barRange)?swapRuns(V.i).filter(r=>!r.off&&(barSel!=null?r.at===barSel:r.at<barRange[1]&&r.at+r.bars>barRange[0])):[],on=runs.length?runs.every(r=>r.vocals):l.some(i=>voxOn(q,i));
 return $("button",{class:"vox"+(on?" on":""),"aria-pressed":on?"true":"false",title:"The vocal tracks "+(on?"play":"are muted")+(runs.length?" on those bars":" here")+(!on&&(runs.length||l.some(borrows))?", as they’d sing the words of the section the audio is from":"")+". Click to "+(on?"mute them. The lyrics stay on.":"turn them on."),
  onclick:()=>barsEdit(q=>{for(const r of runs)editRuns(q,V.i,[null],r,({vocals,...x})=>on?x:{...x,vocals:true});if(!runs.length)for(const i of l)voxPut(q,i,!on)})},"Vocals")}
function drawArrange(m){arrInit();arrOpen=arrSel;arrRelayout();
 // the header, like the Stem mix and Layouts ones: + New arrangement, then a chip for each arrangement, and ⋯ for the rest
 const arrShort=x=>x.default?arrLabel(x).replace(/^.*\[(.*)\]$/,"$1"):x.name;
 const side=$("div",{class:"card arrside"});
 const amore=$("div",{class:"menu"}),ca=curArr();
 amore.append($("button",{class:"mixbtn more",title:"Rename or delete this arrangement, add an Ableton set, import from Planning Center",onclick:e=>{e.stopPropagation();amore.classList.toggle("open")}},"⋯"));
 const aitem=(label,tip,f)=>$("button",{title:tip,onclick:()=>{amore.classList.remove("open");f()}},label);
 amore.append($("div",{class:"items"},
  ...(S.made?[]:[aitem("Add Ableton set…","An Ableton set made by hand that plays this song its own way: it's copied into the song and plays as it was cut",addAbleton)]),
  ...(S.set_names?[aitem("Name the Ableton set arrangements…","The names of the arrangements that come from the Ableton sets",namesAsk)]:[]),
  aitem("Import from Planning Center…","Read this song's arrangements from Planning Center (read only)",()=>{if(pcSeqs===null)loadPcSeqs();else{pcSeqs=null;pcSeqMsg="";draw()}}),
  ...(ca&&!ca.default?[aitem("Rename “"+ca.name+"”…",ca.locked&&!ca.set?"Unlock it to rename":"Give this arrangement another name",async()=>{
    if(ca.locked&&!ca.set){toast("“"+ca.name+"” is read only. Unlock it to rename it.",true);return}
    const n=await named("Rename the arrangement",ca.name,{yes:"Rename",go:v=>{const w=nameWhy(v,ca);if(w)throw new Error(w)}});if(!n||n===ca.name)return;ca.name=n;markArr()}),
   Object.assign(aitem("Delete “"+ca.name+"”…",ca.locked&&!ca.set?"Unlock it to delete":"Delete this arrangement (sets already built from it stay)",async()=>{
    if(ca.locked&&!ca.set){toast("“"+ca.name+"” is read only. Unlock it to delete it.",true);return}
    if(!(await sure("Delete the “"+ca.name+"” arrangement? (Sets already built from it stay.)","Delete",{danger:true})))return;arrs.splice(arrSel-1,1);arrSel=Math.max(0,arrSel-1);setSel([]);arrBuild=null;markArr()}),{className:"danger"})]:[])));
 if(!VER)side.append($("div",{class:"cardhead mixhead"},$("h3",{text:"Arrangements"}),
  $("div",{class:"mixchips"},
   $("button",{class:"mixchip newmix",title:"Make a new arrangement: its own order of the song's sections",onclick:()=>addArr({name:uniqueName("New arrangement"),sequence:[],locked:false})},"+ New arrangement"),
   $("span",{class:"mixsep"}),
   ...allArrs().map((a,i)=>$("button",{class:"mixchip"+(i===arrSel?" cur":""),"aria-pressed":i===arrSel?"true":"false",
     title:arrLabel(a)+" · "+(a.default?(S.made?"the whole song: set its sections here":"the whole song, as downloaded"):a.set?"plays its Ableton set as cut":a.sequence.length+" sections"),
     onclick:()=>{if(i===arrSel)return;arrSel=i;setSel([]);arrBuild=null;draw()}},(isRO(a)&&!(a.default&&S.made)?"🔒 ":"")+arrShort(a)))),
  $("div",{class:"mixacts"},ca?$("button",{class:"mixbtn",title:"Make an editable copy of “"+(S.made&&ca.default?S.made.title:ca.name)+"”",onclick:()=>addArr({name:uniqueName((S.made&&ca.default?S.made.title:ca.name)," copy"),sequence:JSON.parse(JSON.stringify(ca.sequence)),locked:false})},"Duplicate"):null,amore)));
 if(!VER)side.append($("p",{class:"lbl arrnote",text:S.made?"The ProPresenter file has exactly these arrangements. The first one is the whole song, made from the sections you set; duplicate it to start from it.":"The ProPresenter file has exactly these arrangements. The first one is the song as it came from MultiTracks and can't be changed; duplicate it to start from it."}));
 if(pcSeqs!==null){const pcl=$("div",{class:"arrlist pcbody"},$("span",{class:"lbl caps",text:"Planning Center"}));
  if(pcSeqMsg)pcl.append($("small",{class:"lbl",text:pcSeqMsg}));
  pcSeqs.forEach(p=>pcl.append($("div",{class:"arritem pc",title:p.sequence.join(" · ")},$("span",{text:S.title+" ["+p.name+"]"}),
   $("button",{class:"mini",title:"Add this arrangement here (Planning Center isn't changed)",onclick:async()=>{
    const have=arrs.findIndex(a=>a.name.toLowerCase()===p.name.toLowerCase());
    if(have>=0){if(arrs[have].locked){toast("“"+arrs[have].name+"” is read only. Unlock it to replace it, or duplicate it first.",true);return}
     if(!(await sure("Replace your “"+arrs[have].name+"” with Planning Center's sequence?","Replace",{danger:true})))return;
     arrs[have].sequence=[...p.sequence];arrSel=have+1;setSel([]);arrBuild=null;markArr()}
    else addArr({name:uniqueName(p.name),sequence:[...p.sequence],locked:false})}},"Import"))));
  pcl.append($("button",{class:"mini",style:"align-self:flex-start;margin-top:4px",onclick:()=>{pcSeqs=null;pcSeqMsg="";draw()}},"Close"));side.append(pcl)}
 const main=$("div",{class:"cardbody"});      // everything about the arrangement picked in the title bar
 const a=curArr();
 let bad=false;const whole=()=>VER?side:pane(side,"arrangements",{main:true,held:()=>pcSeqs!==null||bad});
 if(!a){m.append(whole());return}
 const ro=isRO(a);
 const L=arrBlocks();const N=S.numerator||4;
 const body=L?L.blocks.filter(b=>!b.count_in):[];const ci=L?L.blocks.find(b=>b.count_in):null;
 const stats=L&&L.beats?`${Math.round(L.beats/N)} bars · ${fmtTime(L.beats)} · ${L.cuts} cut${L.cuts===1?"":"s"}`:"";
 const made=!!(a.default&&S.made);      // a song without tracks: its first arrangement is the song, edited right here
 const name=made?$("input",{class:"txt arrname",value:S.made.title,"aria-label":"Song title",title:"The song's title",...(madeBusy?{disabled:""}:{}),onchange:e=>{const v=e.target.value.trim();if(!v||v===S.made.title){e.target.value=S.made.title;return}renameSong(v)}}):
  $("input",{class:"txt arrname",value:a.name,"aria-label":"Arrangement name",...(ro&&!a.set?{disabled:""}:{}),onchange:e=>{const v=arrTidy(e.target.value),w=v&&nameWhy(v,a);if(!v||w){if(w)toast(w,true);e.target.value=a.name;return}a.name=v;markArr()}});
 const bpmBox=a.default||VER?null:$("label",{class:"lbl",style:"display:flex;align-items:center;gap:6px;white-space:nowrap",title:"Play this arrangement at another tempo (Live stretches the stems). Blank: the song's own "+S.bpm+" BPM. A service can still set its own."},"BPM ",
  $("input",{class:"txt mbars",style:"width:72px",type:"number",step:"0.5",min:"30",max:"240",placeholder:String(S.bpm),value:a.bpm?String(a.bpm):"","aria-label":"Arrangement BPM",...(ro?{disabled:""}:{}),
   onchange:e=>{const v=Math.round(parseFloat(e.target.value)*2)/2;if(v>=30&&v<=240&&Math.abs(v-S.bpm)>0.01)a.bpm=v;else{delete a.bpm;e.target.value=""}markArr()}}));
 main.append($("div",{class:"arrhead"},VER?null:name,$("span",{class:"lbl",text:stats}),bpmBox,$("span",{style:"flex:1"}),
  made||VER?null:a.default?$("span",{class:"lbl",text:"🔒 Read only"}):a.set?$("span",{class:"lbl",title:a.set,text:"🎛 From a Live set"}):
   $("button",{title:a.locked?"Allow changes again":"Protect this arrangement from changes",onclick:()=>{a.locked=!a.locked;markArr()}},a.locked?"🔒 Unlock":"Lock"),
  null));
 if(made)main.append(madeTools(selList()));       // the song bar, then the section bar, then the arrangement under them
 if(arrBuild){const d=$("details",{class:"buildline",style:"margin-bottom:10px"},$("summary",{class:arrBuild.ok===false?"warn":"",text:arrBuild.msg}));if(arrBuild.log)d.append($("pre",{class:"buildlog",text:arrBuild.log}));main.append(d)}
 // progress bar for the whole arrangement: play it, click to jump there
 if(L&&L.beats){const bar=$("div",{class:"abar",id:"abar",title:"Click to jump there",onclick:e=>{const r=bar.getBoundingClientRect();apSeek((e.clientX-r.left)/r.width*L.beats)}},
   ...L.blocks.map(b=>$("span",{style:`flex:${b.end-b.start} 1 0;background:${b.count_in?"var(--n25)":secColor(b.name)}`,title:b.name})),$("div",{class:"aph"}));
  if(L.set){main.append($("div",{class:"notice"},$("span",{text:"Plays “"+L.set.file.split("/").pop()+"” as it was cut in Live"+(L.set.key?", in "+L.set.key:"")+", at "+L.set.bpm+" BPM. Its parts are named from its Guide clips and can't be moved here: change them in the set, in Live. Lyrics follow the part names."+(L.set.notes.length?" "+L.set.notes.join(" "):"")+(L.plan&&L.plan.notes.length?" "+L.plan.notes.join(" "):"")})));
   if(L.plan&&L.plan.tracks.length)main.append($("div",{class:"atrans"},$("button",{id:"applay",class:"play",onclick:apPlay,title:"Play the set's clips together, as the built set plays them (Space)"},"▶ Play"),$("span",{id:"aptime",class:"lbl"}),bar))}
  else main.append($("div",{class:"atrans"},$("button",{id:"applay",class:"play",onclick:apPlay,title:"Play the arrangement, cut together as it will be built (Space)"},"▶ Play"),
   $("select",{class:"aux",style:"width:auto",title:"What you hear. Fades and crossfades play as they'll be built",onchange:e=>setApMix(e.target.value)},
    ...AP_MIX.map(([v,l])=>{const o=$("option",{value:v,text:l});if(v==="ref"&&!hasRefMix()){o.disabled=true;o.text=l+" (none yet)"}if(v===apMix)o.selected=true;return o})),
   $("span",{id:"aptime",class:"lbl"}),bar))}
 const l=selList();
 if(!made&&ro)main.append($("p",{class:"lbl",text:a.default?"The song exactly as it came from MultiTracks. Duplicate it to make changes.":a.set?"":"Read only. Unlock it to make changes."}));
 const arrSlot=$("div",{class:"arrslot"});main.append(arrSlot);       // the arrangement, under Play
 const barSlot=$("div",{class:"barslot"});barSlot._open=!ro&&l.length>0;main.append(barSlot);      // the selected part: its name and settings, its audio and its bars, drawn large (barsPanel)
 if(!ro){barSlot.append(barsPanel(l,L&&(L.error||L.set)?null:barView()));pvPaint()}
 // the arrangement strip, sized by bars (it always fits the window), with the Guide and the lyric section each part plays
 const bars=i=>body[i]?(body[i].end-body[i].start)/N:((arrPalette().find(p=>p.name===bn(a.sequence[i]))||{}).bars||4);
 // the playhead goes to the spot clicked, and plays on from there (from the keyboard: to the part's start). Only a part's waveform
 // does that: the rest of it just selects it, playing or not. In a song with no waveforms to click, the whole part does both
 const goTo=(b,e)=>{const r=e.currentTarget.getBoundingClientRect(),f=r.width?(e.clientX-r.left)/r.width:0;apSeek(b.start+Math.max(0,Math.min(1,f))*(b.end-b.start))};
 // on its waveform it always plays from there (⌘- or ⇧-click still picks parts)
 const waves=hasWaves(L),playTo=b=>e=>{if(!b||e.shiftKey||e.metaKey||e.ctrlKey)return;e.stopPropagation();goTo(b,e);if(!ap&&!apBusy)apPlay()};
 const pairs=[];const ra=S.text&&S.text.timing&&S.text.timing.read_ahead||0;
 const nb=n=>n+" beat"+(n===1?"":"s");
 if(ci){const w=(ci.end-ci.start)/N;pairs.push({w,el:$("div",{class:"ablock lock"+(waves?" waved":""),style:"background:var(--n25)",title:"The count-in always comes first",onclick:e=>{if(!waves)goTo(ci,e)}},$("span",{text:"Count In"}),barCount(w),waves?waveStrip(null,playTo(ci)):null),g:$("span",{})})}
 a.sequence.forEach((item,i)=>{const n=bn(item),o=asObj(item),b=body[i],prev=i?body[i-1]:ci;const cut=b&&prev&&Math.abs(prev.src_end-b.src_start)>1e-6;
  const srcSec=b&&b.index!=null?S.sections.find(s=>s.index===b.index):null;
  const el=$("div",{class:"ablock"+(bsel.has(i)?" sel":"")+(cut?" cut":"")+(ro&&!made?" ro":"")+(waves?" waved":""),...(ro&&!made?{}:{draggable:"true"}),"data-i":i,style:`background:${secColor(n)}`,
   title:(b?`${n} · ${bars(i)} bars, from bar ${b.src_start/N+1} of the song`+(o.audio!=null&&srcSec?` (the audio of ${srcSec.name})`:""):n)+(o.lyrics===-1?" · no lyrics":"")+(o.vocals===false&&singers()?" · vocal tracks off":"")+(o.fadein?" · the stems fade in over "+fadeText(o.fadein):"")+(o.fade?" · the stems fade out over "+fadeText(o.fade):"")+(L&&b?swapRuns(i).map(r=>"\n♪ "+runText(r)).join(""):"")+(cut?` · cut (jumps from bar ${prev.src_end/N+1} to bar ${b.src_start/N+1})`:"")+(ro?"":"\nDrag the dots in its top corners to fade it in and out, or over an edge to crossfade\nClick to select · ⌘-click adds · ⇧-click a range\nDrag to move · ⌥-drag to copy · Delete to remove"),
   onclick:e=>{e.stopPropagation();if(!waves&&b&&!(ap&&(e.shiftKey||e.metaKey||e.ctrlKey)))goTo(b,e);if(ap)apShown=apPart(apTime());      // (stays selected until the next part starts)
    if(made){if(madeBusy)return;setSel(bsel.size===1&&bsel.has(i)?[]:[i]);draw();return}if(ro)return;
    if(e.shiftKey&&banchor!=null){const x=Math.min(banchor,i),y=Math.max(banchor,i);bsel=new Set(Array.from({length:y-x+1},(_,k)=>x+k))}
    else if(e.metaKey||e.ctrlKey){if(bsel.has(i))bsel.delete(i);else bsel.add(i);banchor=i}
    else{if(bsel.size===1&&bsel.has(i))return;setSel([i])}
    draw()},
   ondragstart:e=>{if(!bsel.has(i)){setSel([i]);el.classList.add("sel")}dragData={copy:e.altKey};e.dataTransfer.effectAllowed="copyMove";e.dataTransfer.setData("text/plain",n)},ondragend:()=>{dragData=null;clearDrop()}},
   $("span",{text:n}),barCount(bars(i)),o.lyrics===-1||o.vocals===false&&singers()?$("small",{text:o.lyrics===-1?"no lyrics":"vocals off"}):null,
   (()=>{if(!b||b.lyrics==null||b.lyrics<0||!S.text)return null;const par=S.text.mapping[b.lyrics];if(!par||!(S.text.alternates||{})[par]||!S.text.alternates[par].length)return null;
    const def=((S.text.timing||{}).alt_at||{})[b.lyrics]||"",v=o.alt==null?def:o.alt;
    return o.alt!=null&&o.alt!==def?$("small",{class:"gwarn",title:"Chosen here; the Lyrics tab's default for this time through is "+(def||"the original"),text:"✎ lyrics: "+(v||"Original")}):
     v?$("small",{class:"aplays",text:"lyrics: "+v}):null})(),
   b&&b.guide_missing?$("small",{class:"gwarn",title:"Neither the song's Guide nor the cue folder (Config/Guide) has a “"+n+"” cue, so it calls out “"+b.guide_says+"”. Pick a Guide cue for this part.",text:"⚠ Guide: "+b.guide_says}):
    b&&b.guide_lib&&o.cue==null?$("small",{class:"aplays",title:"The song's own Guide has no “"+n+"” cue, so it comes from the cue folder (Config/Guide)",text:"Guide: "+b.guide_says+" · cue folder"}):
    b&&o.cue!=null?$("small",{class:"aplays",text:b.guide_off?"Guide: none":"Guide: "+b.guide_says}):null,
   countNote(o,b),
   ...(lentAll(i)?swapMarks(i,true):[]),...swapMarks(i),
   (k=>k?$("small",{class:"aplays",title:"Changed on their own: "+ownTracks(item).join(", "),text:"✎ "+k+(k===1?" track":" tracks")}):null)(ownTracks(item).length),
   waves?waveStrip(i,playTo(b)):null,stripFades(i,!ro),
   ...(ro?[]:[$("div",{class:"rz",title:"Drag left to cut it in half, right to repeat it",onmousedown:e=>rzStart(e,i,el)})]));
  const li=b?b.lyrics:-1,ln=li>=0&&S.text?S.text.mapping[String(li)]:null;
  const early=cut&&ln&&ra;
  pairs.push({w:bars(i),el,g:$("span",{class:cut?"early":"",title:cut?`The Guide switches 1 bar early here, so it calls out ${n} before you get there`+(early?`, and its first slide shows ${nb(ra)} early`:""):"",text:cut?"◂ 1 bar"+(early?" · "+ra:""):""})})});
 const rows=$("div",{class:"arows"});
 const strip=$("div",{class:"astrip",onclick:()=>{if(bsel.size)panelClose()},ondragover:e=>{if(!dragData||(ro&&!made))return;e.preventDefault();const on=made?null:dropOn(strip,e);e.dataTransfer.dropEffect=on!=null||dragData.copy||e.altKey?"copy":"move";showDrop(strip,dropIndex(strip,e.clientX,e.clientY),on)},
  ondragleave:e=>{if(!strip.contains(e.relatedTarget))clearDrop()},
  ondrop:e=>{e.preventDefault();if(ro&&!made)return;const d=dragData;const on=made?null:dropOn(strip,e);dragData=null;clearDrop();if(!d)return;const at=dropIndex(strip,e.clientX,e.clientY);
   if(made){if(!madeBusy)madeMoveSel(at)}
   else if(on!=null)dropOnto(on,d);else seqMoveSel(at,d.copy||e.altKey)}},rows,$("div",{class:"alyrlbl lbl",text:"◂ marks where the Guide switches 1 bar early at a cut"+(ra?" · lyrics show "+nb(ra)+" early (set on the Lyrics tab)":"")}),$("div",{class:"aph2",style:"display:none"}));
 strip._pairs=pairs;if(!ro){strip._end=addEnd();addHover(strip)}
 if(!a.sequence.length&&!pairs.length)rows.append($("div",{class:"arow"},strip._end||null,$("div",{class:"lbl",style:"align-self:center",text:"Nothing here yet."+(ro?"":" Click + to add a section.")})));
 arrSlot.append($("div",{class:"lbl",style:"margin-top:4px",text:made?"Arrangement · click a section to edit it · drag to reorder":ro?"Arrangement":"Arrangement · click, ⌘-click or ⇧-click to select · click a waveform to play from there · point between two sections to add one · drag the dots to fade or crossfade · drag to move · ⌥-drag to copy · drop a part onto another to give it that audio · drag a part's right edge left to cut it in half, right to repeat it · Delete removes the selection"}),strip);
 if(L&&L.error)arrSlot.append($("div",{class:"warnbox",text:L.error}));
 else if(arrLayout&&arrLayout.error&&!L)arrSlot.append($("div",{class:"warnbox",text:arrLayout.error}));
 else if(body.length&&!made&&!(L&&L.set))arrSlot.append($("p",{class:"lbl",text:"The song's audio is cut together in this order, picking the copy of each section that needs the fewest cuts (a dashed line marks each cut; stripes mark audio taken from another section, and its waveform has that section's color). Where it cuts, the Guide switches a bar early and lyric slides show a beat or two early, so everyone is ready."}));
 bad=!!(L&&L.error||arrLayout&&arrLayout.error||arrBuild&&arrBuild.ok===false);
 side.append(main);m.append(whole());arrFit();apPaint();barFocus()}
// how long a part is, under its name; in a very narrow one just the number
const barCount=n=>$("small",{class:"alen"},String(n),$("i",{text:n===1?" bar":" bars"}));
// the strip keeps one scale for every part; when they don't all fit across the window they carry on in another row
function arrFit(){const strip=document.querySelector(".astrip");if(!strip||!strip._pairs)return;const rows=strip.querySelector(".arows"),P=strip._pairs;if(!P.length){if(addAt!=null)addDraw();return}      // nothing in it yet: its hint stays
 addShut(true);rows.replaceChildren();const END=strip._end?34:0,W=(rows.clientWidth||600)-END,GAP=3,MIN=15,T=P.reduce((x,p)=>x+p.w,0);
 let ppb=(W-GAP*(P.length-1))/T;const fits=ppb>=MIN;let chunks=[P];
 if(!fits){ppb=MIN;chunks=[[]];let used=0;P.forEach(p=>{const w=p.w*ppb,cur=chunks[chunks.length-1];if(cur.length&&used+GAP+w>W){chunks.push([]);used=0}chunks[chunks.length-1].push(p);used+=(used?GAP:0)+w})}
 chunks.forEach(ch=>{const r=$("div",{class:"arow"}),g=$("div",{class:"alyr"});
  ch.forEach(p=>{const f=fits?p.w+" 1 0":"0 0 "+(p.w*ppb)+"px";p.el.style.flex=f;p.g.style.flex=f;p.el.classList.toggle("thin",p.w*ppb<46);r.append(p.el);g.append(p.g)});if(END&&ch===chunks[chunks.length-1]){r.append(strip._end);if(fits)g.append($("i",{style:"flex:none;width:"+(END-3)+"px"}))}rows.append(r,g)});wavesPaint();barsPaint();apPaint();if(addAt!=null)addDraw()}
window.addEventListener("resize",()=>{if(typeof tab!=="undefined"&&tab==="arrange"&&S)arrFit()});
// the drop position among all the rows: before the first part that is below the pointer, or to the right of it in its row
function dropIndex(strip,x,y){const els=[...strip.querySelectorAll(".ablock[data-i]")];for(const el of els){const r=el.getBoundingClientRect();if(y<r.top-2||(y<=r.bottom+2&&x<r.left+r.width/2))return +el.dataset.i}return els.length}
// over the middle of a block = drop onto it (its audio is replaced); over an edge or a gap = insert there
function dropOn(strip,e){if(!dragData||selList().length!==1)return null;const el=e.target.closest&&e.target.closest(".ablock[data-i]");if(!el)return null;
 const r=el.getBoundingClientRect(),f=(e.clientX-r.left)/r.width,i=+el.dataset.i;if(f<0.2||f>0.8||selList()[0]===i)return null;return i}
function clearDrop(){document.querySelectorAll(".dropon").forEach(e=>e.classList.remove("dropon"));document.querySelectorAll(".dropb").forEach(e=>e.classList.remove("dropb"));document.querySelectorAll(".dropend").forEach(e=>e.classList.remove("dropend"))}
function showDrop(row,at,on){clearDrop();if(on!=null){const t=row.querySelector(`.ablock[data-i="${on}"]`);if(t)t.classList.add("dropon");return}const el=row.querySelector(`.ablock[data-i="${at}"]`);if(el)el.classList.add("dropb");else{const r=row.querySelectorAll(".arow");if(r.length)r[r.length-1].classList.add("dropend")}}
document.addEventListener("keydown",e=>{if(tab!=="arrange"||!S||e.target.isContentEditable||/^(TEXTAREA|INPUT|SELECT)$/.test(e.target.tagName))return;const a=curArr();
 if((e.metaKey||e.ctrlKey)&&e.key.toLowerCase()==="z"){e.preventDefault();e.shiftKey?arrRedo():arrUndo();return}
 if(e.key==="Escape"&&bsel.size&&a&&!isRO(a)){e.preventDefault();panelClose();return}
 if(e.target.tagName==="BUTTON")return;
 if(e.key===" "&&!e.metaKey&&!e.ctrlKey){e.preventDefault();apPlay();return}
 if(a&&a.default&&S.made&&bsel.size===1&&(e.key==="Delete"||e.key==="Backspace")&&!madeBusy){e.preventDefault();madeDel(selList()[0]);return}
 if(a&&a.default&&S.made&&e.key==="Escape"){e.preventDefault();setSel([]);draw();return}
 if(!a||isRO(a))return;
 if((e.metaKey||e.ctrlKey)&&e.key.toLowerCase()==="a"){e.preventDefault();setSel(a.sequence.map((_,i)=>i));draw();return}
 if(e.metaKey||e.ctrlKey||!bsel.size)return;
 if(e.key==="Delete"||e.key==="Backspace"){e.preventDefault();seqRemoveSel()}
 else if((e.key==="ArrowLeft"||e.key==="ArrowRight")&&e.altKey){e.preventDefault();seqNudge(e.key==="ArrowLeft"?-1:1)}});
