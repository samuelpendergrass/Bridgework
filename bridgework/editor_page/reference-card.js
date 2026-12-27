// custom .als arrangements and Live projects play their own reference track, never the song's main one.
// Found by name (a muted Song, MP3 or Reference track); when it isn't, pick one of the set's own tracks.
let setRefBusy=false;
function setRefsCard(){const card=$("div",{class:"card"},$("div",{class:"cardhead"},$("h3",{text:"Each set's reference"}),
  $("span",{class:"lbl",text:"Each set plays its own reference track (a muted Song, MP3 or Reference track), never the song's main one. If Bridgework didn't find it, pick the track that is the recording."})));
 const body=$("div",{class:"cardbody",style:"display:grid;grid-template-columns:auto auto minmax(0,1fr) auto;gap:8px 16px;align-items:center;padding:12px 16px"});
 (S.set_refs||[]).forEach(x=>{const file=x.set.split("/").pop(),tracks=x.tracks||[],dis=setRefBusy?{disabled:""}:{};
  const sel=$("select",{class:"occ","aria-label":"Reference track in "+file,...dis,...(tracks.length?{}:{disabled:""}),onchange:e=>pickSetRef(x.set,e.target.value)},
   $("option",{value:"",...(x.picked?{}:{selected:""}),text:x.picked?"Find it by name again":(x.reference?"Found: "+x.reference:"Pick a track…")}),
   ...tracks.map(n=>$("option",{value:n,...(x.picked===n?{selected:""}:{}),text:n})));
  body.append($("span",{text:x.arrangement}),$("span",{class:"lbl mono",text:x.key||""}),
   $("span",{title:x.set,style:x.reference?"":"color:var(--attn-soft)",text:(x.reference?"✓ "+x.reference+(x.picked?" (picked)":""):"No reference track")+" · "+file}),sel)});
 card.append(body);return pane(card,"setrefs",{open:(S.set_refs||[]).some(x=>!x.reference)})}
async function pickSetRef(set,track){if(setRefBusy)return;setRefBusy=true;draw();
 try{const r=await fetch("api/set-reference",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({set,track})});const j=await r.json();
  if(!r.ok)toast(j.error,true);else{S=j.song;tellApp()}}catch(e){toast("Couldn't save: "+e.message,true)}
 setRefBusy=false;draw()}
function refCard(){const rc=refChoice(),has=!!rc.file;
 const fileIn=$("input",{type:"file",accept:".wav,.aif,.aiff,.mp3,.m4a",style:"display:none",onchange:e=>uploadRef(e.target.files[0])});
 const card=$("div",{class:"card refcard"},LINE_T?$("div",{class:"cardhead"},$("h3",{text:"Line up: "+(rc.name||"")}),
   $("span",{class:"lbl",text:"Line this file up with the song, as you would the reference: by the bar and nudges, by listening, or section by section below"})):
  $("div",{class:"cardhead"},$("h3",{text:"Line up: the reference"}),
  $("span",{class:"lbl",text:has?"One per song · drop a file here to replace it":"A recording of the song, lined up with the stems · one per song · drop a file here or"}),$("span",{style:"flex:1"}),
  fileIn,$("button",{class:"addref",onclick:()=>fileIn.click()},has?"Replace…":"+ Add .wav, .aif or .mp3")));
 if(!LINE_T){card.ondragover=e=>{e.preventDefault();card.classList.add("drop")};card.ondragleave=()=>card.classList.remove("drop");
  card.ondrop=e=>{e.preventDefault();e.stopPropagation();card.classList.remove("drop");uploadRef(e.dataTransfer.files[0])}}
 if(!has){const found=S.reference_files||[];
  card.append($("div",{class:"lbl",style:"padding:14px",text:"No reference yet. Add the album or live recording you're matching; it's copied into Bridgework/Reference in the song's folder."}));
  if(S.set_mp3)card.append($("div",{class:"row",style:"padding:0 14px 14px"},$("span",{class:"lbl",text:"This set has an MP3 track ("+S.set_mp3.split("/").pop()+")."}),
   $("button",{class:"addref",id:"setmp3",onclick:useSetMp3},"Use it as the reference")));
  if(found.length)card.append($("div",{class:"row",style:"padding:0 14px 14px"},$("span",{class:"lbl",text:"Or use a file already in the song's folder:"}),
   ...found.map(f=>$("button",{onclick:()=>useRef(f)},f.split("/").pop()))));
  return card}
 const left=$("div",{class:"refleft"}),right=$("div",{class:"refright"});
 const ours=/^Bridgework\/(Reference|Audio)\//.test(rc.file);
 left.append($("div",{class:"row"},$("b",{class:"sname",text:rc.file.split("/").pop()}),$("span",{class:"lbl",id:"refinfo",text:"Loading…"}),
  LINE_T?$("button",{class:"del",title:ours?"Move this file to the Trash and take the track out":"Take the track out (the file stays in the song's folder)",onclick:()=>deleteTrack(LINE_T)},ours?"Delete":"Remove"):
  ours?$("button",{class:"del",title:"Move this file to the Trash and stop using it",onclick:()=>deleteRef(rc.file)},"Delete"):
   $("button",{class:"del",title:"Stop using this file (it stays in the song's folder)",onclick:()=>useRef(null)},"Remove")));
 if(rc.file){const g=guideStem();
  const listen=$("button",{class:"play solo-ref"+(solo==="ref"&&soloSec==null&&soloPlay?" on":"")+(solo==="ref"&&soloSec==null&&soloLoad?" loading":""),title:"Plays from the start of the bars shown below to the end of the song, with the Guide and Click",onclick:()=>{
    if(solo==="ref"&&soloSec==null&&(soloPlay||soloLoad)){stopSolo();solo=null;updateSoloButtons();return}
    solo="ref";soloSec=null;soloRange=null;playStems(...soloArgs())}},solo==="ref"&&soloSec==null&&soloLoad?"… Loading":solo==="ref"&&soloSec==null&&soloPlay?"❚❚ Stop":"▶ Play");
  const mix=$("select",{class:"aux",style:"width:auto",title:"What plays with your file, to check it's lined up",onchange:e=>{refMix=e.target.value;if(soloPlay&&solo==="ref"){const a=soloArgs();stopSolo();playStems(...a)}}},
   ...[["guide","Guide"],["click","Guide + Click"],["all","All tracks"]].map(([v,l])=>{const o=$("option",{value:v,text:l});if(v===refMix)o.selected=true;return o}));
  left.append($("div",{class:"row playbar"},listen,mix,$("span",{class:"lbl",text:"plays with your file from the start of the bars shown below, to the end"})));
  left.append($("div",{class:"lanes"},$("span",{class:"lbl",text:g?"Guide":"(no Guide stem)"}),laneBox("guide"),$("span",{class:"lbl",text:hasMap()?"Your file (by sections)":refMarks().length>=2?"Your file (stretched)":"Your file"}),laneBox("ref"),
   $("span",{class:"lbl",text:"Sections"}),secLane(),
   $("span",{}),$("div",{class:"row"},$("div",{class:"seg small"},...[["start","Start (12 bars)"],["sec","Section ("+viewBars()+" bars)"],["whole","Whole song"]].map(([k,l])=>$("button",{class:refZoom===k?"on":"",
      title:k==="sec"?"Look at the selected section (click a section above to pick one)":"",...(k==="sec"&&!S.sections.length?{disabled:""}:{}),
      onclick:()=>{refZoom=k;if(k==="sec"&&S.sections[refSecView]==null)refSecView=0;drawStems()}},l))),
    $("span",{class:"lbl",id:"offtext",text:hasMap()?"":offText()}))));
  const off=$("input",{type:"number",step:"0.25",class:"num",id:"refoff",value:offBars(),onchange:e=>setRef({offset:(parseFloat(e.target.value)||0)*(S.numerator||4)*60/S.bpm})});
  // the buttons on the right move the file right (later in the song), the ones on the left move it left
  const nud=d=>$("button",{title:"Move the file "+(d>0?"right":"left")+" by "+Math.abs(d)+" s",onclick:()=>setRef({offset:Math.round((refAt(0)-d)*1000)/1000})},(d>0?"+":"−")+Math.abs(d));
  const barStep=d=>$("button",{class:"barstep",title:d>0?"Move the file one bar right":"Move the file one bar left",
   onclick:()=>setRef({offset:Math.round((refAt(0)-d*(S.numerator||4)*60/S.bpm)*1000)/1000})},d>0?"+ bar":"− bar");
  if(!hasMap())left.append($("div",{class:"row"},$("span",{class:"lbl",text:"Song starts at bar"}),off,barStep(-1),barStep(1),$("span",{class:"lbl",text:"of your file · nudge the file left / right (s)"}),nud(-0.1),nud(-0.01),nud(0.01),nud(0.1)),
   hasMap()?null:$("div",{class:"lbl",text:"Set the bar (− bar / + bar move the file a whole bar left / right), then nudge until the two sound like one recording. Use Line up by listening below if you can't tell where the song starts."}));
  if(hasMap())left.append($("div",{class:"lbl",text:"Lined up section by section (Sections in your file, below). Clear that to line the whole file up with one offset again."}));
  else{const T=tempoOf[rc.file],ok=T>=30&&T<=240,same=ok&&Math.abs(T-S.bpm)<0.02;
   const ti=$("input",{type:"number",step:"0.1",min:"30",max:"240",class:"num",id:"reftempo",value:T?String(T):"",placeholder:"?","aria-label":"The file's tempo",onchange:e=>{const v=parseFloat(e.target.value);if(v>=30&&v<=240)tempoOf[rc.file]=v;else delete tempoOf[rc.file];drawStems()}});
   left.append($("div",{class:"row tempo"},$("span",{class:"lbl",text:"Your file's tempo"}),ti,$("span",{class:"lbl",text:"BPM"}),$("button",{title:"Listen to the file and work out its tempo (a guess: check it by ear, and half or double is common)",onclick:detectRefTempo},"Detect"),
    S.made?$("button",{class:"primary",...(ok&&!same?{}:{disabled:""}),title:"Change the song's tempo to the file's, so the grid, click and Guide follow it",onclick:()=>songToTempo(T)},ok&&!same?"Set the song to "+T+" BPM":"Song follows the file"):null,
    $("button",{...(ok&&!same?{}:{disabled:""}),title:"Stretch your file to the song's "+S.bpm+" BPM grid (a Warp in Live)",onclick:()=>warpToSong(T)},ok&&!same?"Stretch the file to "+S.bpm+" BPM":"File matches the song"),
    $("span",{class:"lbl",id:"tempomsg",text:ok?(same?"Same as the song":"The song is "+S.bpm+" BPM"):"Not sure of its tempo? Detect it, or type it if you know it."})))}
  if(!hasMap()&&refMarks().length>=2)left.append($("div",{class:"notice stretch"},$("span",{text:"Your file is stretched. With two or more marks, Bridgework warps it between the marks so it follows its own tempo. "+alTempo(refMarks())+" The bar and nudge buttons move all the marks together."}),
   $("button",{onclick:()=>setRef({marks:[]},true)},"Clear marks")));
  const name=$("input",{class:"txt",value:LINE_T?rc.name||"":refLabel(),onchange:e=>setRef({name:e.target.value.trim()||(LINE_T?rc.name:"Reference")},true)});
  const can=IN_SET.test(rc.file);       // whether it goes in the Live set is the track row's "Live set" checkbox
  const kopts=(S.key&&isMinor(S.key))?KEYNAMES.map(k=>k+"m"):KEYNAMES;
  const ksel=$("select",{class:"aux",id:"refkey",style:"width:auto",onchange:e=>{putRef({...refChoice(),key:e.target.value||null});markSettings();showKeyGuess();drawRefRow()}},
   $("option",{value:"",text:"?"}),...[...new Set([...kopts,...(rc.key?[rc.key]:[])])].map(k=>{const o=$("option",{value:k,text:k});if(rc.key===k)o.selected=true;return o}));
  right.append($("label",{class:"lbl",text:"Track name"}),name,$("label",{class:"lbl",text:"Send to aux"}),refAuxSelect(),
   $("label",{class:"lbl",text:"Key"}),$("div",{class:"row nowrap"},ksel,$("button",{onclick:()=>guessKey(true),title:"Listen to the file and pick its key"},"Detect"),$("span",{class:"lbl",id:"keyguess"})),
   $("span",{}),$("span",{class:"lbl",id:"keytext",text:keyText()}),
   ...(can?[]:[$("label",{class:"lbl",text:"Live set"}),
    $("div",{class:"row nowrap"},$("button",{id:"convertref",title:"Make a WAV copy of this file and use that, so it can go in the set",onclick:()=>convertRef(rc.file)},"Convert to WAV"),
     $("span",{class:"lbl",id:"convertmsg",text:"MP3 and M4A can't go in the set as they are"}))]))}
 card.append($("div",{class:"refbody"},left,right));if(has&&!hasMap())card.append(alignPanel());return card}
 
