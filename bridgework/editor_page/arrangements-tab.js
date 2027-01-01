function drawArrange(m){arrInit();arrRelayout();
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
    const n=await named("Rename the arrangement",ca.name,{yes:"Rename"});if(!n||n===ca.name)return;ca.name=n;markArr()}),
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
  $("div",{class:"mixacts"},ca?$("button",{class:"mixbtn",title:"Make an editable copy of “"+(S.made&&ca.default?S.made.title:ca.name)+"”",onclick:()=>addArr({name:uniqueName((S.made&&ca.default?S.made.title:ca.name)+" copy"),sequence:JSON.parse(JSON.stringify(ca.sequence)),locked:false})},"Duplicate"):null,amore)));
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
  $("input",{class:"txt arrname",value:a.name,"aria-label":"Arrangement name",...(ro&&!a.set?{disabled:""}:{}),onchange:e=>{const v=e.target.value.trim();if(!v){e.target.value=a.name;return}a.name=v;markArr()}});
 const bpmBox=a.default||VER?null:$("label",{class:"lbl",style:"display:flex;align-items:center;gap:6px;white-space:nowrap",title:"Play this arrangement at another tempo (Live stretches the stems). Blank: the song's own "+S.bpm+" BPM. A service can still set its own."},"BPM ",
  $("input",{class:"txt mbars",style:"width:72px",type:"number",step:"0.5",min:"30",max:"240",placeholder:String(S.bpm),value:a.bpm?String(a.bpm):"","aria-label":"Arrangement BPM",...(ro?{disabled:""}:{}),
   onchange:e=>{const v=Math.round(parseFloat(e.target.value)*2)/2;if(v>=30&&v<=240&&Math.abs(v-S.bpm)>0.01)a.bpm=v;else{delete a.bpm;e.target.value=""}markArr()}}));
 main.append($("div",{class:"arrhead"},VER?null:name,$("span",{class:"lbl",text:stats}),bpmBox,$("span",{style:"flex:1"}),
  made||VER?null:a.default?$("span",{class:"lbl",text:"🔒 Read only"}):a.set?$("span",{class:"lbl",title:a.set,text:"🎛 From a Live set"}):
   $("button",{title:a.locked?"Allow changes again":"Protect this arrangement from changes",onclick:()=>{a.locked=!a.locked;markArr()}},a.locked?"🔒 Unlock":"Lock"),
  null));
 if(made)main.append(madeTools(selList()));       // the song bar, then the section bar, then the arrangement under them
 if(arrBuild){const d=$("details",{class:"buildline",style:"margin-bottom:10px"},$("summary",{class:arrBuild.ok===false?"warn":"",text:arrBuild.msg}));if(arrBuild.log)d.append($("pre",{class:"buildlog",text:arrBuild.log}));main.append(d)}
 // progress bar for the whole arrangement: play it, click to jump to a bar
 if(L&&L.beats){const bar=$("div",{class:"abar",id:"abar",title:"Click to jump there",onclick:e=>{const r=bar.getBoundingClientRect();apSeek((e.clientX-r.left)/r.width*L.beats)}},
   ...L.blocks.map(b=>$("span",{style:`flex:${b.end-b.start} 1 0;background:${b.count_in?"var(--n25)":secColor(b.name)}`,title:b.name})),$("div",{class:"aph"}));
  if(L.set){main.append($("div",{class:"notice"},$("span",{text:"Plays “"+L.set.file.split("/").pop()+"” as it was cut in Live"+(L.set.key?", in "+L.set.key:"")+", at "+L.set.bpm+" BPM. Its parts are named from its Guide clips and can't be moved here: change them in the set, in Live. Lyrics follow the part names."+(L.set.notes.length?" "+L.set.notes.join(" "):"")+(L.plan&&L.plan.notes.length?" "+L.plan.notes.join(" "):"")})));
   if(L.plan&&L.plan.tracks.length)main.append($("div",{class:"atrans"},$("button",{id:"applay",class:"play",onclick:apPlay,title:"Play the set's clips together, as the built set plays them (Space)"},"▶ Play"),$("span",{id:"aptime",class:"lbl"}),bar))}
  else main.append($("div",{class:"atrans"},$("button",{id:"applay",class:"play",onclick:apPlay,title:"Play the arrangement, cut together as it will be built (Space)"},"▶ Play"),
   $("select",{class:"aux",style:"width:auto",title:"What you hear. Fades, pre-fades and bleeds play as they'll be built",onchange:e=>setApMix(e.target.value)},
    ...AP_MIX.map(([v,l])=>{const o=$("option",{value:v,text:l});if(v==="ref"&&!hasRefMix()){o.disabled=true;o.text=l+" (none yet)"}if(v===apMix)o.selected=true;return o})),
   $("span",{id:"aptime",class:"lbl"}),bar))}
 // what the selected blocks can do: right under the whole-song bar, above the arrangement (always there, so the
 // arrangement doesn't move when a part is selected)
 const l=selList(),one=l.length===1;
 if(made){}
 else if(ro)main.append($("p",{class:"lbl",text:a.default?"The song exactly as it came from MultiTracks. Duplicate it to make changes.":a.set?"":"Read only. Unlock it to make changes."}));
 else if(!l.length)main.append($("div",{class:"arrtools arrhint"},$("span",{class:"lbl",text:"Select a part below to set its lyrics, name, Guide cue and fades."})));
 else if(l.length){
  const fades=(label,key,opts,tip)=>{const f=asObj(a.sequence[l[0]])[key]||null;return $("span",{class:"lbl fadeset",title:tip},label,
    $("span",{class:"seg"},...opts.map(([v,t,tt])=>$("button",{class:f===v?"on":"","aria-pressed":f===v?"true":"false",title:tt||"",onclick:()=>setFadeKey(key,f===v?null:v)},t))))};
  main.append($("div",{class:"arrtools one"},
   one?$("label",{class:"lbl"},"Name ",$("input",{class:"txt",style:"width:120px",value:bn(a.sequence[l[0]]),title:"What this part is called in Live and AbleSet (e.g. Intro). Its Guide cue follows the name.",onchange:e=>setLabel(e.target.value)})):null,
   $("button",{class:lyricsOff()?"":"on",title:lyricsOff()?"Lyrics are off here. Click to turn them back on.":"Lyrics are on. Click to turn them off here (and silence the vocal tracks), e.g. to make a chorus an instrumental.",onclick:toggleLyrics},"Lyrics"),
   singers()&&!lyricsOff()&&l.every(i=>borrows(i)||asObj(a.sequence[i]).vocals===false)?$("button",{class:"vox"+(vocalsOff()?"":" on"),title:vocalsOff()?"The vocal tracks are off here, as they'd sing the words of the section this audio is from. Click to turn them on.":"The vocal tracks play here, with the words of the section this audio is from. Click to turn them off.",onclick:toggleVocals},"Vocals"):null,
   one?(()=>{const o=asObj(a.sequence[l[0]]),b=body[l[0]]||{},cur=o.cue!=null?String(o.cue):"";
    return $("label",{class:"lbl"+(b.guide_missing?" gwarn":""),title:"What the Guide calls out a bar before this part. Automatic uses the song's own cue for its name; if the song has none, the cue from Config/Guide; else the one its audio comes from."},"Guide cue ",
     $("select",{class:"occ",onchange:e=>setCue(e.target.value===""?null:+e.target.value)},
      $("option",{value:"",...(cur===""?{selected:""}:{}),text:"Auto ("+(b.guide_says||"?")+(b.guide_lib?" · cue folder":"")+(b.guide_missing?", no “"+bn(a.sequence[l[0]])+"” cue":"")+")"}),
      ...S.sections.filter(x=>x.name&&!/count/i.test(x.name)).map(x=>$("option",{value:String(x.index),...(cur===String(x.index)?{selected:""}:{}),text:x.name+" · bar "+x.bar})),
      $("option",{value:"-1",...(cur==="-1"?{selected:""}:{}),text:"None (no Guide here)"})))})():null,
   one?(()=>{const o=asObj(a.sequence[l[0]]),b=body[l[0]]||{},par=b.lyrics!=null&&b.lyrics>=0&&S.text?S.text.mapping[b.lyrics]:null,
     L=par&&S.text.alternates&&S.text.alternates[par]||[];if(!L.length)return null;
     const def=((S.text.timing||{}).alt_at||{})[b.lyrics]||"",cur=o.alt==null?"@":o.alt;
     return $("label",{class:"lbl",title:"Which version of "+par+"'s lyrics this part shows. Default follows the Lyrics tab's pick for this time through."},"Section lyrics ",
      $("select",{class:"occ",onchange:e=>setAlt(e.target.value==="@"?null:e.target.value)},
       $("option",{value:"@",...(cur==="@"?{selected:""}:{}),text:"Default · "+(def||"Original")}),
       $("option",{value:"",...(cur===""?{selected:""}:{}),text:"Original"}),
       ...L.map(z=>$("option",{value:z.name,...(cur===z.name?{selected:""}:{}),text:z.name}))))})():null,
   one?fades("Fade in","fadein",keepOld([[1,"1 bar"],["pre","Pre","Start a bar early with the song's audio before this section, fading in, so it's full on the downbeat (the part before loses its last bar)"]],asObj(a.sequence[l[0]]).fadein),
    "Fade the stems in at the start of this part (Click and Guide keep playing). Click a lit choice again to remove it."):null,
   one?fades("Fade out","fade",keepOld([[1,"1 bar"]],asObj(a.sequence[l[0]]).fade),
    "Fade the stems out at the end of this part (Click and Guide keep playing). A faded last part ends silent, without its ring-out. Click a lit choice again to remove it."):null,
   one?bleedCtl(a,l[0]):null,
   $("span",{class:"arrright"},
    $("button",{title:"Copy after the selection (⌥-drag copies anywhere)",onclick:()=>seqMoveSel(l[l.length-1]+1,true)},"Copy"),
    $("button",{class:"del",onclick:seqRemoveSel},"Delete"))));
 }
 const arrSlot=$("div",{class:"arrslot"});main.append(arrSlot);       // the arrangement, under Play and the part's settings
 const barSlot=$("div",{});main.append(barSlot);      // the selected part's bars (barsPanel)
 // palette: click adds at the end (or after the selection), drag to drop anywhere
 if(!ro){main.append($("div",{class:"lbl",text:"Song sections · click to add"+(bsel.size?" after the selection":" at the end")+", drag between parts to insert, or onto a part to give it that audio (its lyrics stay)"}));
  main.append($("div",{class:"palette"},...arrPalette().map((p,pi)=>{const c=secColor(p.name);
   return $("span",{class:"pwrap"},$("button",{class:"play pplay","data-pv":pi,title:"Hear this section",onclick:e=>{e.stopPropagation();pvPlay(p,pi)}},"▶"),$("button",{class:"pchip",draggable:"true",style:`border-left-color:${c}`,onclick:()=>seqInsert(bsel.size?selList().pop()+1:a.sequence.length,p),
    ondragstart:e=>{dragData={add:p.name,pal:p};e.dataTransfer.effectAllowed="copy";e.dataTransfer.setData("text/plain",p.name)},ondragend:()=>{dragData=null;clearDrop()}},
    p.name,$("small",{text:p.bars+" bars"+(p.first?"":" · bar "+p.bar)})),
    L&&!body.some(b=>b.index===p.index)?$("button",{class:"pbars"+(barPal===p.index?" on":""),title:"Use some of its bars in a part, without adding it",onclick:()=>{const on=barPal!==p.index;setSel([]);if(on)barPal=p.index;draw()}},"Bars"):null)})));
  const box=L&&!L.error?barsPanel(a):null;if(box)barSlot.append(box);pvPaint()}
 // the arrangement strip, sized by bars (it always fits the window), with the Guide and the lyric section each part plays
 const bars=i=>body[i]?(body[i].end-body[i].start)/N:((arrPalette().find(p=>p.name===bn(a.sequence[i]))||{}).bars||4);
 const pairs=[];const ra=S.text&&S.text.timing&&S.text.timing.read_ahead||0;
 const nb=n=>n+" beat"+(n===1?"":"s");
 if(ci){const w=(ci.end-ci.start)/N;pairs.push({w,el:$("div",{class:"ablock lock",style:"background:var(--n25)",title:"The count-in always comes first"},$("span",{text:"Count In"}),$("small",{text:w+" bars"})),g:$("span",{})})}
 a.sequence.forEach((item,i)=>{const n=bn(item),o=asObj(item),b=body[i],prev=i?body[i-1]:ci;const cut=b&&prev&&Math.abs(prev.src_end-b.src_start)>1e-6;
  const srcSec=b&&b.index!=null?S.sections.find(s=>s.index===b.index):null;
  const from=b?"bar "+(b.src_start/N+1):"";
  const el=$("div",{class:"ablock"+(o.bleed?" hasbleed":"")+(bsel.has(i)?" sel":"")+(cut?" cut":"")+(ro&&!made?" ro":""),...(ro&&!made?{}:{draggable:"true"}),"data-i":i,style:`background:${secColor(n)}`,
   title:(b?`${n} · ${bars(i)} bars, from bar ${b.src_start/N+1} of the song`+(o.audio!=null&&srcSec?` (the audio of ${srcSec.name})`:""):n)+(o.lyrics===-1?" · no lyrics":"")+(o.vocals===false&&singers()?" · vocal tracks off":"")+(o.fadein?" · the stems fade in over "+fadeText(o.fadein):"")+(o.fade?" · the stems fade out over "+fadeText(o.fade):"")+(L&&b?swapRuns(i).map(r=>"\n♪ "+runText(r)).join(""):"")+(cut?` · cut (jumps from bar ${prev.src_end/N+1} to bar ${b.src_start/N+1})`:"")+(ro?"":"\nClick to select · ⌘-click adds · ⇧-click a range\nDrag to move · ⌥-drag to copy · Delete to remove"),
   onclick:e=>{e.stopPropagation();if(b&&!ap&&!apBusy)apSeek(b.start);       // stopped: the playhead goes to the part clicked (playing: it plays on)
    if(made){if(madeBusy)return;setSel(bsel.size===1&&bsel.has(i)?[]:[i]);draw();return}if(ro)return;
    if(e.shiftKey&&banchor!=null){const x=Math.min(banchor,i),y=Math.max(banchor,i);bsel=new Set(Array.from({length:y-x+1},(_,k)=>x+k))}
    else if(e.metaKey||e.ctrlKey){if(bsel.has(i))bsel.delete(i);else bsel.add(i);banchor=i}
    else{if(bsel.size===1&&bsel.has(i))return;setSel([i])}
    draw()},
   ondragstart:e=>{if(!bsel.has(i)){setSel([i]);el.classList.add("sel")}dragData={copy:e.altKey};e.dataTransfer.effectAllowed="copyMove";e.dataTransfer.setData("text/plain",n)},ondragend:()=>{dragData=null;clearDrop()}},
   $("span",{text:n}),$("small",{text:bars(i)+" bars"+(from?" · "+from:"")+(o.lyrics===-1?" · no lyrics":o.vocals===false&&singers()?" · vocals off":"")}),
   o.audio!=null&&srcSec&&srcSec.name!==n?$("small",{class:"aplays",text:"♪ plays "+srcSec.name}):null,
   (()=>{if(!b||b.lyrics==null||b.lyrics<0||!S.text)return null;const par=S.text.mapping[b.lyrics];if(!par||!(S.text.alternates||{})[par]||!S.text.alternates[par].length)return null;
    const def=((S.text.timing||{}).alt_at||{})[b.lyrics]||"",v=o.alt==null?def:o.alt;
    return o.alt!=null&&o.alt!==def?$("small",{class:"gwarn",title:"Chosen here; the Lyrics tab's default for this time through is "+(def||"the original"),text:"✎ lyrics: "+(v||"Original")}):
     v?$("small",{class:"aplays",text:"lyrics: "+v}):null})(),
   b&&b.guide_missing?$("small",{class:"gwarn",title:"Neither the song's Guide nor the cue folder (Config/Guide) has a “"+n+"” cue, so it calls out “"+b.guide_says+"”. Pick a Guide cue for this part.",text:"⚠ Guide: "+b.guide_says}):
    b&&b.guide_lib&&o.cue==null?$("small",{class:"aplays",title:"The song's own Guide has no “"+n+"” cue, so it comes from the cue folder (Config/Guide)",text:"Guide: "+b.guide_says+" · cue folder"}):
    b&&o.cue!=null?$("small",{class:"aplays",text:b.guide_off?"Guide: none":"Guide: "+b.guide_says}):null,
   ...swapMarks(i),...(L&&b?swapRuns(i).slice(0,2).map(r=>$("small",{class:"aplays",text:"♪ "+(r.bars===1?r.at+1:(r.at+1)+"–"+(r.at+r.bars))+" "+secAt(r.audio).name})):[]),
   o.fadein?$("div",{class:"afadein"+(o.fadein==="pre"?" pre":""),style:"width:"+(o.fadein==="pre"?12:Math.min(100,o.fadein==="all"?100:o.fadein/Math.max(1,bars(i))*100))+"%"}):null,
   o.fade?$("div",{class:"afade",style:"width:"+Math.min(100,o.fade==="all"?100:o.fade/Math.max(1,bars(i))*100)+"%"}):null,
   o.bleed?$("div",{class:"ableed "+(o.bleed<0?"l":"r"),style:"width:"+(Math.abs(o.bleed)/4/Math.max(0.25,bars(i))*100)+"%;--c:"+secColor(n),title:(o.hard?"Cuts ":"Crossfades ")+qBars(o.bleed)+(o.bleed<0?" into the part before":" into the next part")+(ro?"":" · drag the arrow to change it")},
    $("span",{class:"bleedarrow",text:o.bleed<0?"◀":"▶",onmousedown:ro?null:e=>bleedDrag(e,i,el,bars(i))})):null,
   ...(!ro&&bsel.size===1&&bsel.has(i)&&!o.bleed?[$("span",{class:"bleedgrip l",title:"Drag left to crossfade into the part before",onmousedown:e=>bleedDrag(e,i,el,bars(i))},"◀"),
    $("span",{class:"bleedgrip r",title:"Drag right to crossfade into the next part",onmousedown:e=>bleedDrag(e,i,el,bars(i))},"▶")]:[]),
   ...(made&&S.made.sections.length>1?[$("button",{class:"x",title:"Remove",onclick:e=>{e.stopPropagation();madeDel(i)}},"×")]:[]),
   ...(ro?[]:[$("button",{class:"x",title:"Remove",onclick:e=>{e.stopPropagation();setSel([i]);seqRemoveSel()}},"×"),
    $("div",{class:"rz",title:"Drag left to cut it in half, right to repeat it",onmousedown:e=>rzStart(e,i,el)})]));
  const li=b?b.lyrics:-1,ln=li>=0&&S.text?S.text.mapping[String(li)]:null;
  const early=cut&&ln&&ra;
  pairs.push({w:bars(i),el,g:$("span",{class:cut?"early":"",title:cut?`The Guide switches 1 bar early here, so it calls out ${n} before you get there`+(early?`, and its first slide shows ${nb(ra)} early`:""):"",text:cut?"◂ 1 bar"+(early?" · "+ra:""):""})})});
 const rows=$("div",{class:"arows"});
 const strip=$("div",{class:"astrip",onclick:()=>{if(bsel.size){setSel([]);draw()}},ondragover:e=>{if(!dragData||(ro&&!made))return;if(dragData.bars){const t=barsOn(e);if(t){e.preventDefault();e.dataTransfer.dropEffect="copy"}showBars(t,e);return}e.preventDefault();const on=made?null:dropOn(strip,e);e.dataTransfer.dropEffect=on!=null||dragData.add||dragData.copy||e.altKey?"copy":"move";showDrop(strip,dropIndex(strip,e.clientX,e.clientY),on)},
  ondragleave:e=>{if(!strip.contains(e.relatedTarget)){clearDrop();showBars(null)}},
  ondrop:e=>{e.preventDefault();if(ro&&!made)return;const d=dragData;if(d&&d.bars){const t=barsOn(e);dragData=null;showBars(null);if(t)barsInto(t.i,t.at,d.bars);return}const on=made?null:dropOn(strip,e);dragData=null;clearDrop();if(!d)return;const at=dropIndex(strip,e.clientX,e.clientY);
   if(made){if(!d.add&&!madeBusy)madeMoveSel(at)}
   else if(on!=null)dropOnto(on,d);else if(d.add)seqInsert(at,d.pal);else seqMoveSel(at,d.copy||e.altKey)}},rows,$("div",{class:"alyrlbl lbl",text:"◂ marks where the Guide switches 1 bar early at a cut"+(ra?" · lyrics show "+nb(ra)+" early (set on the Lyrics tab)":"")}),$("div",{class:"aph2",style:"display:none"}));
 strip._pairs=pairs;if(!a.sequence.length)rows.append($("div",{class:"lbl",style:"padding:18px 6px",text:"Drag song sections here, or click them below."}));
 arrSlot.append($("div",{class:"lbl",style:"margin-top:4px",text:made?"Arrangement · click a section to edit it · drag to reorder":ro?"Arrangement":"Arrangement · click, ⌘-click or ⇧-click to select · drag to move · ⌥-drag to copy · drop a part onto another to give it that audio, or just some of its bars (select it, then pick them below) · drag a part's right edge left to cut it in half, right to repeat it · Delete removes the selection"}),strip);
 if(L&&L.error)arrSlot.append($("div",{class:"warnbox",text:L.error}));
 else if(arrLayout&&arrLayout.error&&!L)arrSlot.append($("div",{class:"warnbox",text:arrLayout.error}));
 else if(body.length&&!made&&!(L&&L.set))arrSlot.append($("p",{class:"lbl",text:"The song's audio is cut together in this order, picking the copy of each section that needs the fewest cuts (a dashed line marks each cut; ♪ marks audio taken from another section). Where it cuts, the Guide switches a bar early and lyric slides show a beat or two early, so everyone is ready."}));
 bad=!!(L&&L.error||arrLayout&&arrLayout.error||arrBuild&&arrBuild.ok===false);
 side.append(main);m.append(whole());arrFit();apPaint()}
// the strip keeps one scale for every part; when they don't all fit across the window they carry on in another row
function arrFit(){const strip=document.querySelector(".astrip");if(!strip||!strip._pairs)return;const rows=strip.querySelector(".arows"),P=strip._pairs;if(!P.length)return;      // nothing in it yet: its hint stays
 rows.replaceChildren();const W=rows.clientWidth||600,GAP=3,MIN=15,T=P.reduce((x,p)=>x+p.w,0);
 let ppb=(W-GAP*(P.length-1))/T;const fits=ppb>=MIN;let chunks=[P];
 if(!fits){ppb=MIN;chunks=[[]];let used=0;P.forEach(p=>{const w=p.w*ppb,cur=chunks[chunks.length-1];if(cur.length&&used+GAP+w>W){chunks.push([]);used=0}chunks[chunks.length-1].push(p);used+=(used?GAP:0)+w})}
 chunks.forEach(ch=>{const r=$("div",{class:"arow"}),g=$("div",{class:"alyr"});
  ch.forEach(p=>{const f=fits?p.w+" 1 0":"0 0 "+(p.w*ppb)+"px";p.el.style.flex=f;p.g.style.flex=f;r.append(p.el);g.append(p.g)});rows.append(r,g)});apPaint()}
window.addEventListener("resize",()=>{if(typeof tab!=="undefined"&&tab==="arrange"&&S)arrFit()});
// the drop position among all the rows: before the first part that is below the pointer, or to the right of it in its row
function dropIndex(strip,x,y){const els=[...strip.querySelectorAll(".ablock[data-i]")];for(const el of els){const r=el.getBoundingClientRect();if(y<r.top-2||(y<=r.bottom+2&&x<r.left+r.width/2))return +el.dataset.i}return els.length}
// over the middle of a block = drop onto it (its audio is replaced); over an edge or a gap = insert there
function dropOn(strip,e){if(!dragData||!(dragData.add||selList().length===1))return null;const el=e.target.closest&&e.target.closest(".ablock[data-i]");if(!el)return null;
 const r=el.getBoundingClientRect(),f=(e.clientX-r.left)/r.width,i=+el.dataset.i;if(f<0.2||f>0.8||(!dragData.add&&selList()[0]===i))return null;return i}
function clearDrop(){document.querySelectorAll(".dropon").forEach(e=>e.classList.remove("dropon"));document.querySelectorAll(".dropb").forEach(e=>e.classList.remove("dropb"));document.querySelectorAll(".dropend").forEach(e=>e.classList.remove("dropend"))}
function showDrop(row,at,on){clearDrop();if(on!=null){const t=row.querySelector(`.ablock[data-i="${on}"]`);if(t)t.classList.add("dropon");return}const el=row.querySelector(`.ablock[data-i="${at}"]`);if(el)el.classList.add("dropb");else{const r=row.querySelectorAll(".arow");if(r.length)r[r.length-1].classList.add("dropend")}}
document.addEventListener("keydown",e=>{if(tab!=="arrange"||!S||e.target.isContentEditable||/^(TEXTAREA|INPUT|SELECT)$/.test(e.target.tagName))return;const a=curArr();
 if((e.metaKey||e.ctrlKey)&&e.key.toLowerCase()==="z"){e.preventDefault();e.shiftKey?arrRedo():arrUndo();return}
 if(e.target.tagName==="BUTTON")return;
 if(e.key===" "&&!e.metaKey&&!e.ctrlKey){e.preventDefault();apPlay();return}
 if(a&&a.default&&S.made&&bsel.size===1&&(e.key==="Delete"||e.key==="Backspace")&&!madeBusy){e.preventDefault();madeDel(selList()[0]);return}
 if(a&&a.default&&S.made&&e.key==="Escape"){setSel([]);draw();return}
 if(!a||isRO(a))return;
 if((e.metaKey||e.ctrlKey)&&e.key.toLowerCase()==="a"){e.preventDefault();setSel(a.sequence.map((_,i)=>i));draw();return}
 if(e.metaKey||e.ctrlKey||!bsel.size)return;
 if(e.key==="Delete"||e.key==="Backspace"){e.preventDefault();seqRemoveSel()}
 else if(e.key==="Escape"){setSel([]);draw()}
 else if((e.key==="ArrowLeft"||e.key==="ArrowRight")&&e.altKey){e.preventDefault();seqNudge(e.key==="ArrowLeft"?-1:1)}});
