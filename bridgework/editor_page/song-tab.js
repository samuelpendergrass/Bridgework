// ---- the Song tab: where the song comes from, its details, then its sections and the Click and Guide ----
function lockIcon(tip){const s=$("span",{class:"lock",role:"img","aria-label":"Locked",title:tip});
 s.innerHTML='<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="5" y="11" width="14" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/></svg>';return s}
function sourceCard(){const o=S.origin||["",""],E=S.made,stems=(S.stems||[]).filter(x=>!x.reference).length,n=S.numerator||4,first=S.sections[0];
 const facts=E?["Click and Guide made by Bridgework"]:[stems+" stem"+(stems===1?"":"s"),
  first&&first.start>0?"count-in "+first.start/n+" bar"+(first.start/n===1?"":"s"):"no count-in"];
 const f=E&&refChoice().file;
 const card=$("div",{class:"card"},$("div",{class:"cardhead"},$("h3",{text:"Where the song comes from"}),
   $("span",{class:"lbl",text:(o[0]||"Song")+(E?f?" · built to "+f.split("/").pop():" · no recording yet. Open this to build it to one":" · "+facts.join(" · "))})));
 card.append($("div",{class:"srcbox"},$("b",{text:o[0]||"Song"}),$("span",{class:"lbl",text:o[1]||""}),
   $("span",{class:"lbl mono",text:facts.join(" · ")})));
 const rec=recordingCard();if(rec){rec.classList.add("subcard");card.append(...rec.childNodes)}
 return pane(card,"source")}
// A Bridgework song built to a recording: the reference (an MP3, say) gives the song its tempo and the place its
// first section starts, so the click lines up with it. Find does both (the song follows the file's tempo; the
// file is lined up so the song's first downbeat lands on the recording's), Listen plays it with the click, and the
// buttons move the downbeat, or halve or double the tempo (a guess can be off by that), keeping the downbeat put.
let fitMsg="",fitBusy=false;
// A tab's panels open, close and pin like the ones in Settings (foldable, ui.js); a closed one's title bar still says what's
// set. The top one, and the one the tab is for, start pinned (main). Opening one draws the tab again: a waveform needs
// its width. (Not while recording, which a redraw would disturb.)
const pane=(card,id,o={})=>foldable(card,{id:"ed-"+id,first:o.main,open:o.open,held:o.held,opened:()=>{if(rec||ctRec)return;
 const had=card.contains(document.activeElement);draw();if(had){const b=document.querySelector(`[data-fold="ed-${id}"] .foldhead`);if(b)b.focus({preventScroll:true})}}});
function recordingCard(){const E=S.made;if(!E)return "";const rc=refChoice(),f=rc.file;
 const head=$("div",{class:"cardhead subhead"},$("h3",{text:"From a recording"}),
  $("span",{class:"lbl",text:f?"The song's tempo and first downbeat come from your reference, "+f.split("/").pop():"Building the song to an MP3? Add it: Bridgework finds its tempo and first downbeat so the click lines up with it, then you type the sections below"}));
 const card=$("div",{class:"card"},head);
 if(!f){const inp=$("input",{type:"file",accept:".mp3,.m4a,.wav,.aif,.aiff",style:"display:none",onchange:async e=>{const x=e.target.files[0];e.target.value="";if(!x)return;await uploadRef(x);if(refChoice().file)fitRecording()}});
  card.append($("div",{class:"row",style:"padding:12px 14px;gap:10px"},$("button",{class:"primary",onclick:()=>inp.click()},"Add the recording…"),inp,
   $("span",{class:"lbl",text:"It becomes the song's Reference (on the Tracks tab). Steady tempos only: a recording that speeds up or slows down won't stay with a click."})));return card}
 if(hasMap()||refMarks().length>=2){card.append($("div",{class:"lbl",style:"padding:12px 14px",text:"Your reference is lined up "+(hasMap()?"section by section":"by marks")+" on the Tracks tab, so it follows its own timing there. Clear that on the Tracks tab to line it up from here."}));return card}
 const spb=60/S.bpm,ciQ=(E.count_in||0)*madeBar(E),down=refAt(0)+ciQ*spb,dis=fitBusy||madeBusy?{disabled:""}:{};
 const move=d=>setRef({offset:Math.round((refAt(0)+d)*1000)/1000},true);
 const tempoTo=q=>{const keep=down;songToTempo(q);setRef({offset:Math.round((keep-ciQ*60/q)*1000)/1000},true)};
 const nb=(d,l,tip)=>$("button",{...dis,title:tip,onclick:()=>move(d)},l);
 const on=solo==="ref"&&soloSec==null&&(soloPlay||soloLoad);
 const listen=$("button",{class:"play solo-ref"+(on&&soloPlay?" on":"")+(on&&soloLoad?" loading":""),title:"Plays your recording from the start with the Click and Guide",
  onclick:()=>{if(on){stopSolo();solo=null;updateSoloButtons();return}refZoom="start";refMix="click";solo="ref";soloSec=null;soloRange=null;playStems(...soloArgs())}},
  on&&soloLoad?"… Loading":on&&soloPlay?"❚❚ Stop":"▶ Listen with the click");listen.dataset.idle="▶ Listen with the click";
 card.append($("div",{class:"fitbox"},
  $("div",{class:"row",style:"gap:10px;flex-wrap:wrap"},
   $("span",{class:"lbl",text:"Tempo"}),$("b",{text:(Math.round(S.bpm*100)/100)+" BPM"+(E.denominator===8?" ("+E.bpm+" eighths)":"")}),
   $("button",{...dis,title:"Half the tempo, if the guess counted twice too many beats",onclick:()=>tempoTo(S.bpm/2)},"½"),
   $("button",{...dis,title:"Double the tempo, if the guess counted half the beats",onclick:()=>tempoTo(S.bpm*2)},"×2"),
   $("span",{class:"lbl",style:"margin-left:12px",text:"First downbeat"}),$("b",{text:fineClock(down)+" in the file"}),
   $("span",{style:"flex:1"}),
   $("button",{class:"primary",...dis,title:"Listen to the recording: its tempo, then where the first downbeat is. The song's tempo follows it.",onclick:fitRecording},fitBusy?"Listening…":"Find tempo and downbeat")),
  $("div",{class:"row",style:"gap:6px;flex-wrap:wrap"},listen,
   $("span",{class:"lbl",style:"margin-left:10px",text:"Move the downbeat"}),
   nb(-spb,"− beat","A beat earlier"),nb(-0.1,"−0.1 s","A little earlier"),nb(-0.01,"−0.01 s","A touch earlier"),
   nb(0.01,"+0.01 s","A touch later"),nb(0.1,"+0.1 s","A little later"),nb(spb,"+ beat","A beat later")),
  $("div",{class:"lbl",text:fitMsg||"Listen with the click. If it drifts, the tempo's off (try ½ or ×2, or type it in Song details); if it's steady but early or late, move the downbeat."})));
 return card}
async function fitRecording(){const f=refChoice().file,E=S.made;if(!f||!E||fitBusy)return;
 fitBusy=true;fitMsg="Listening for the tempo, then the first downbeat…";drawStems();
 try{const b=await rawBuf("ref:"+f);await new Promise(r=>setTimeout(r,30));
  const raw=detectTempo(b),T=roundTempo(raw),d=findDownbeat(b.getChannelData(0),b.sampleRate,raw,madeBar(E));
  tempoOf[f]=T;songToTempo(T);
  setRef({offset:Math.round((d.t-(E.count_in||0)*madeBar(E)*60/T)*1000)/1000},true);await saveSettings();
  fitMsg="Found "+T+" BPM and the first downbeat at "+fineClock(d.t)+(d.sure?".":" (not sure which beat is beat one: listen, and use − beat / + beat if it's off).")+" Listen with the click to check."}
 catch(e){fitMsg="Couldn't listen to it: "+e.message}
 fitBusy=false;drawStems()}
// how the Guide counts a bar (the count-in, and a full count into a section), any meter: Full (every beat), or the
// bar in 1/2, 1/3 or 1/4 (6/8's 1/2: "1, 2" on eighths 1 and 4); a meter that can't split evenly (7/8) in twos and
// threes (2+2+3). The same list as made.guide_group_options, usual one first.
function guideDefault(n,d){if(d===8&&n%3===0&&n>3)return Array(n/3).fill(3).join("+");if(d===8&&n%2&&n>=5)return [...Array((n-3)/2).fill(2),3].join("+");return "full"}
function guideGroupOpts(n,d){const out=[guideDefault(n,d)],fr=[2,3,4].filter(k=>n%k===0&&n/k>1);
 fr.forEach(k=>out.push(Array(k).fill(n/k).join("+")));
 if(!fr.length&&n>=5&&n%2){const tw=(n-3)/2;for(let at=tw;at>=0;at--)out.push([...Array(at).fill(2),3,...Array(tw-at).fill(2)].join("+"))}
 out.push("full");return [...new Set(out)]}
function guideNow(E){const n=E.numerator||4,d=E.denominator||4;return E.guide_groups||guideDefault(n,d)}
function guideLabel(g,n,d){if(g==="full")return ["Full",d===8?"every eighth":"every beat"];const sz=g.split("+").map(Number);let at=1;const on=sz.map(s=>{const a=at;at+=s;return a});
 return [sz.every(s=>s===sz[0])?"1/"+sz.length:g,"on "+on.join(", ")]}
// the words a full count into a section says: its name, then the bar's other counts
function fullCountWords(E){if(E===S.made&&S.count_words)return ["Chorus",...S.count_words].join(", ");const n=E.numerator||4,g=guideNow(E),k=g==="full"?n:g.split("+").length;
 return ["Chorus",...Array.from({length:Math.max(0,k-1)},(_,i)=>String(i+2))].join(", ")}
function guideCounts(E,dis){const n=E.numerator||4,d=E.denominator||4,opts=guideGroupOpts(n,d),cur=guideNow(E);if(opts.length<2)return [];
 return [$("div",{class:"lbl",style:"margin-top:10px",text:"Guide counts"}),
  $("div",{class:"row",style:"gap:6px;flex-wrap:wrap"},...opts.map(g=>{const on=g===cur,[a,b]=guideLabel(g,n,d);
   return $("button",{class:"pickbtn"+(on?" on":""),"aria-pressed":on?"true":"false",...dis,title:g==="full"?"A count on "+b:"The bar in "+g.split("+").length+" parts, one count each: "+b,
    onclick:()=>{if(!on)madeApply(F=>{F.guide_groups=g})}},(on?"✓ ":"")+a)})),
  $("span",{class:"dnote",text:"How the Guide counts the count-in (and a full count into a section) in "+n+"/"+d+"."})]}
function detailsCard(){const E=S.made,dis=madeBusy?{disabled:""}:{},n=S.numerator||4;
 const bars=E?E.sections.reduce((t,x)=>t+x.bars,0):Math.round(S.length/n);       // as the chips on the other tabs count it
 const projects=S.origin&&S.origin[0]==="Ableton song",from=projects?"the Ableton sets' audio":"the download";
 const lock=()=>lockIcon("Read from "+from);
 const field=(label,ctl,note)=>$("div",{class:"dfield"},$("span",{class:"lbl",text:label}),ctl,$("span",{class:"dnote",text:note}));
 const ro=(v)=>$("div",{class:"dro"},$("span",{text:v}),$("span",{style:"flex:1"}),lock());
 const keySel=$("select",{class:"occ",...dis,"aria-label":"Key",onchange:e=>setKey(e.target.value)},
  ...(KEYS_ALL.includes(S.key)?[]:[$("option",{value:S.key||"",selected:"",text:S.key||"?"})]),
  ...KEYS_ALL.map(k=>$("option",{value:k,...(k===S.key?{selected:""}:{}),text:k})));
 const fixed=!E&&S.key_detected&&S.key!==S.key_detected;
 const keyNote=E?"Used for pads, countdown key matching and the song's name.":
  fixed?"Corrected here. The folder says "+S.key_detected+".":"Read from the folder name. Change it if it's wrong: it's the key the stems are in, for pads, countdowns and changing key.";
 const keyBox=$("div",{class:"dro edit"},keySel,fixed?$("button",{...dis,onclick:()=>setKey(S.key_detected)},"Use "+S.key_detected):"");
 const tempo=E?$("input",{class:"txt",type:"number",min:"30",max:"240",step:"0.5",value:String(E.bpm),...dis,"aria-label":"Tempo",
   onchange:e=>{const v=+e.target.value;if(!(v>=30&&v<=240)){e.target.value=String(E.bpm);return}madeApply(F=>{F.bpm=Math.round(v*2)/2})}}):ro(S.bpm+" BPM");
 const meter=E?$("input",{class:"txt",style:"width:80px",value:(E.numerator||4)+"/"+(E.denominator||4),placeholder:"4/4",...dis,"aria-label":"Meter",
   onchange:e=>{const m=String(e.target.value).match(/^\s*(\d{1,2})\s*\/\s*(4|8)\s*$/),k=m?+m[1]:0;
    if(!m||k<2||k>15){toast("Type the meter as beats / note, like 4/4, 5/4, 9/4, 6/8 or 12/8 (2 to 15 beats, /4 or /8).",true);e.target.value=(E.numerator||4)+"/"+(E.denominator||4);return}
    const d=+m[2];madeApply(F=>{if(d!==(F.denominator||4))F.bpm=Math.round(F.bpm*d/(F.denominator||4)*100)/100;   // the same speed, counted in the new note
     F.numerator=k;F.denominator=d;F.click_unit=d===4?"quarter":k%3===0?"dotted":"eighth";delete F.guide_groups;      // a new meter starts from its usual count
     for(const s of F.sections)if(s.beats>15)delete s.beats})}}):ro(S.meter||n+"/4");
 return pane($("div",{class:"card"},$("div",{class:"cardhead"},$("h3",{text:"Song details"}),
   $("span",{class:"lbl",text:E?"A Bridgework song: you set these, and its click and guide follow them":"Tempo and meter come from the audio, so they're locked here"})),
  $("div",{class:"dgrid"},
   field("Key",keyBox,keyNote),
   field("Tempo",E?$("div",{class:"dro edit"},tempo,$("span",{class:"lbl",text:(E.denominator||4)===8?"BPM (eighths)":"BPM"})):tempo,E?((E.denominator||4)===8?"In eighth notes, as charts give it (Live counts quarters: "+Math.round(E.bpm/2*100)/100+"). ":"")+"The click and guide are made at this tempo. An arrangement can still have its own.":
    "Measured from "+from+". The stems were recorded at it, so it can't change here; an arrangement can have its own tempo."),
   field("Meter",E?$("div",{class:"dro edit"},meter):meter,E?"Type it as it's counted: 4/4, 5/4, 9/4, 6/8, 12/8. What the click counts is under Click and Guide.":"Read from "+from+"."),
   field("Bars",$("div",{class:"dro"},$("span",{text:String(bars)})),"The sections below add up to this. Change a section's length to change it."))),"details",{main:true})}
async function setKey(k){if(S.made){madeApply(F=>{F.key=k});return}
 try{const r=await fetch("api/key",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({key:k})});const j=await r.json();
  if(!r.ok){toast(j.error,true);draw();return}S=j.song;tellApp()}catch(e){toast("Couldn't save the key: "+e.message,true)}draw()}
function guideCard(){const E=S.made,dis=madeBusy?{disabled:""}:{},n=S.numerator||4,first=S.sections[0];
 const fullTip="Off: the Guide just says the next section's name a bar early. On: it counts the whole bar (Chorus, 2, 3, 4).";
 const col=(title,...body)=>$("div",{class:"dfield"},$("b",{text:title}),...body);
 const fold=(sum,body)=>pane($("div",{class:"card"},$("div",{class:"cardhead"},$("h3",{text:"Click and Guide"}),$("span",{class:"lbl",text:sum})),body),"guide");
 const bars=k=>k?k+" bar"+(k===1?"":"s")+" count-in":"no count-in";
 if(E){const cu=CLICK_UNITS.find(x=>x[0]===E.click_unit),[gl]=guideLabel(guideNow(E),E.numerator||4,E.denominator||4);
  return fold([bars(E.count_in),"click "+(cu?cu[2]:"on the beat"),...(guideGroupOpts(E.numerator||4,E.denominator||4).length>1?["guide counts "+gl]:[]),...(E.full_count?["full count into sections"]:[])].join(" · "),
  $("div",{class:"dgrid"},
   col("Count-in",$("div",{class:"dro edit"},$("input",{class:"txt",type:"number",min:"0",max:"4",value:String(E.count_in),...dis,"aria-label":"Count-in bars",
    onchange:e=>{const v=Math.round(+e.target.value);if(!(v>=0&&v<=4)){e.target.value=String(E.count_in);return}madeApply(F=>{F.count_in=v})}}),$("span",{class:"lbl",text:"bars"})),
    $("span",{class:"dnote",text:"Played before the first section of every arrangement."})),
   col("Click counts",$("div",{class:"row",style:"gap:6px;flex-wrap:wrap"},...clickUnits(E).map(([u,q,l])=>{const on=(E.click_unit||"")===u,per=Math.round(madeBar(E)/q);
     return $("button",{class:"pickbtn"+(on?" on":""),"aria-pressed":on?"true":"false",...dis,title:per+" a bar",onclick:()=>madeApply(F=>{F.click_unit=u})},(on?"✓ ":"")+l)})),
    $("span",{class:"dnote",text:"Half or double the click without changing the song: its sections, lyrics and arrangements stay where they are."})),
   col("Guide",$("label",{class:"lbl",title:fullTip},$("input",{type:"checkbox",...(E.full_count?{checked:""}:{}),...dis,onchange:e=>madeApply(F=>{F.full_count=e.target.checked})})," Full count into each section ("+fullCountWords(E)+")"),
    $("span",{class:"dnote",text:"Calls each section a bar early, from the cues in Config/Guide."}),
    ...guideCounts(E,dis))))}
 const ci=first&&first.start>0?first.start/n:0;
 const ownG=S.own_guide&&S.own_guide.from;
 const C=S.set_click,cl=C&&C.unit?(CLICK_UNITS.find(x=>x[0]===C.unit)||[,,C.unit])[2]:"as downloaded";
 return fold([bars(ci),"click "+cl,"guide "+(ownG?"yours":S.sections_edited?"cut by Bridgework":"as downloaded"),...(!ownG&&S.sections_edited&&S.settings.guide_full_count?["full count into sections"]:[])].join(" · "),
  $("div",{class:"dgrid"},
   col("Count-in",$("div",{class:"dro"},$("span",{text:ci?ci+" bar"+(ci===1?"":"s"):"None"}),$("span",{style:"flex:1"}),lockIcon("From the download")),
    $("span",{class:"dnote",text:"From the download, before the first section."})),
   setClickCol(col),
   col("Guide",guidePick(),S.sections_edited&&!ownG?$("label",{class:"lbl",title:fullTip},$("input",{type:"checkbox",...(S.settings.guide_full_count?{checked:""}:{}),...(secBusy?{disabled:""}:{}),onchange:e=>secSave({op:"guide-count",on:e.target.checked})})," Full count into each section (Chorus, 2, 3, 4)"):"",
    $("span",{class:"dnote",text:ownG?"Your own Guide, from your Ableton set, plays in the song and its arrangements. Where it can't call a part, cues from Config/Guide fill in.":S.sections_edited?"Your corrected sections have their own Guide, cut at the new downbeats.":
     "The download's Guide calls each section. Where it can't call a part, cues from Config/Guide fill in; changing the sections makes Bridgework cut its own."}))))}
// A song without tracks: drag a section along the strip to move it. A line shows where it will go; dropping it
// there moves it (only it: sections linked to it stay where they are). Lyrics, timing and parts chosen by hand
// follow it (the save, made.section_moves). A click without a drag still selects it.
let secMoved=false;
function secMove(e,i,blk){if(e.button||e.target.closest("button,.rsedge"))return;const strip=blk.parentNode,x0=e.clientX;let go=false,g=i;
 const tot=(S.sections.length?S.sections[S.sections.length-1].end:S.length)||1,R=()=>strip.getBoundingClientRect();
 const gaps=[...S.sections.map(s=>s.start),S.sections.length?S.sections[S.sections.length-1].end:tot];
 const line=$("div",{class:"rsins"});
 const mv=ev=>{if(!go){if(Math.abs(ev.clientX-x0)<6)return;go=true;blk.classList.add("moving");strip.append(line);try{blk.setPointerCapture(e.pointerId)}catch(_){}}
  const r=R(),at=(ev.clientX-r.left)/r.width*tot;g=gaps.reduce((b,v,k)=>Math.abs(v-at)<Math.abs(gaps[b]-at)?k:b,0);
  line.style.left=100*gaps[g]/tot+"%";line.style.marginLeft=g===0?"0":g===gaps.length-1?"-4px":"";line.classList.toggle("same",g===i||g===i+1)};
 const up=()=>{window.removeEventListener("pointermove",mv);window.removeEventListener("pointerup",up);window.removeEventListener("pointercancel",up);
  line.remove();blk.classList.remove("moving");if(!go)return;secMoved=true;setTimeout(()=>{secMoved=false},0);
  if(g===i||g===i+1)return;const to=g>i?g-1:g;refSel=to;refSecView=to;madeApply(F=>{F.sections.splice(to,0,F.sections.splice(i,1)[0])})};
 window.addEventListener("pointermove",mv);window.addEventListener("pointerup",up);window.addEventListener("pointercancel",up)}
// A download's click: its own Click stem, or one Bridgework makes counting what the band wants (eighths, dotted
// quarters...), at the song's tempo from each section's downbeat. Not for a song that changes tempo.
function setClickCol(col){const C=S.set_click;if(!C)return "";const dis=secBusy?{disabled:""}:{};
 const tip="Bridgework writes its own click at the song's tempo and uses it in place of the download's Click. The download isn't changed.";
 if(!C.steady)return col("Click counts",$("div",{class:"dro"},$("span",{text:"As downloaded"}),$("span",{style:"flex:1"}),lockIcon("This song changes tempo")),
  $("span",{class:"dnote",text:"This song changes tempo, so it keeps the download's own Click."}));
 const btn=(u,label,on)=>$("button",{class:"pickbtn"+(on?" on":""),"aria-pressed":on?"true":"false",...dis,title:u?tip:"The download's own Click track",onclick:()=>{if(!on)secSave({op:"click-unit",unit:u})}},(on?"✓ ":"")+label);
 const names=Object.fromEntries(CLICK_UNITS.map(([u,,l])=>[u,l])),q={eighth:0.5,quarter:1,dotted:1.5,half:2};
 return col("Click counts",$("div",{class:"row",style:"gap:6px;flex-wrap:wrap"},btn("","As downloaded",!C.unit),
   ...C.units.map(u=>{const b=btn(u,names[u],C.unit===u);b.title=Math.round(C.bar/q[u])+" a bar. "+tip;return b})),
  $("span",{class:"dnote",text:C.unit?(C.playing?"Bridgework's click ("+C.meter+"), accented on each downbeat and silent in the Ending. Sections, lyrics and arrangements stay where they are.":
    "Bridgework's click couldn't be made, so the download's Click plays."):"The click that came with the download. Pick a count to have Bridgework make one instead."}))}
// A finished set with a Guide of its own (a cue added or moved in Live): that one, or the one that came with the song.
function guidePick(){const G=S.own_guide;if(!G)return "";const dis=secBusy?{disabled:""}:{};
 const btn=(set,label,title)=>{const on=G.from===set;return $("button",{class:"pickbtn"+(on?" on":""),"aria-pressed":on?"true":"false",...dis,title,onclick:()=>{if(!on)secSave({op:"guide-from",set})}},(on?"✓ ":"")+label)};
 return $("div",{class:"row",style:"gap:6px;flex-wrap:wrap"},btn("",S.sections_edited?"Cut by Bridgework":"As downloaded","The Guide the song has without your Ableton set"),
  ...G.sets.map(x=>btn(x.set,G.sets.length>1?"Yours ("+x.name+")":"Yours","The Guide in "+x.set.split("/").pop()+", with the cues you added or moved. The download isn't changed.")))}
// Drag a section's right edge in whole bars. A song without tracks: the section (and the ones linked to it) gets
// longer or shorter. A download: the next section starts earlier or later (its audio can't change length).
function secDrag(e,i,blk){e.preventDefault();e.stopPropagation();const strip=blk.parentNode,E=S.made,n=S.numerator||4;
 const W=strip.getBoundingClientRect().width,tot=(S.sections.length?S.sections[S.sections.length-1].end:S.length)||1,x0=e.clientX;
 const sec=S.sections[i],nxt=S.sections[i+1],orig=E?E.sections[i].bars:Math.round(sec.bars);
 const max=E?128:Math.round(sec.bars+(nxt.end-nxt.start)/n)-1,lab=blk.querySelector(".rlen"),was=lab.textContent;let nb=orig;
 const ed=e.currentTarget;ed.setPointerCapture(e.pointerId);blk.classList.add("dragging");
 const peers=E?peersOf(E,i):[i];
 const layout=()=>{const out={};let at=E?(E.count_in||0)*n:0;
  S.sections.forEach((s,j)=>{let len;if(E){const b=peers.includes(j)?nb:E.sections[j].bars;len=madeSecLen(E,{...E.sections[j],bars:b})}
   else len=j===i?nb*n:j===i+1?(nxt.end-(sec.start+nb*n)):s.end-s.start;const a=E?at:(j===i+1?sec.start+nb*n:s.start);out[j]=[a,a+len];at+=len});return out};
 const show=()=>{const L=layout(),T=E?Math.max(...Object.values(L).map(v=>v[1])):tot;
  for(const el of strip.querySelectorAll(".rsec[data-i]")){const [a,b]=L[+el.dataset.i]||[0,0];el.style.left=100*a/T+"%";el.style.width=100*(b-a)/T+"%"}
  lab.textContent=orig===nb?was:orig+" → "+nb+" bars"+(peers.length>1?" (×"+peers.length+")":"")};
 ed.onpointermove=ev=>{const v=Math.max(1,Math.min(max,orig+Math.round((ev.clientX-x0)/W*tot/n)));if(v!==nb){nb=v;show()}};
 ed.onpointerup=ed.onpointercancel=()=>{ed.onpointermove=ed.onpointerup=ed.onpointercancel=null;blk.classList.remove("dragging");
  if(nb===orig){draw();return}
  if(E)madeEdit(i,s=>{s.bars=nb});else secSave({op:"resize",i,bars:nb})}}
// ---- the space bar: play / stop on every tab, wherever the focus is (a clicked button doesn't take it), except
// while typing in a field. While lyrics are being recorded it's the tap. It never starts a recording: record
// buttons are clicked. On the Song tab it plays from a bar before the selected section (the Guide's count-in).
// ← → on the Song tab make the selected section a bar shorter or longer when the focus isn't in a field.
const typing=t=>!!t&&(t.isContentEditable||t.tagName==="TEXTAREA"||t.tagName==="SELECT"||(t.tagName==="INPUT"&&!/^(checkbox|radio|button|submit|reset|range|color|file)$/i.test(t.type||"")));
window.addEventListener("keydown",e=>{const sp=e.code==="Space"||e.key===" ";if(!S||popOpen()||e.metaKey||e.ctrlKey)return;
 if(sp&&!e.altKey){
  if(tab==="lyrics"&&rec){e.preventDefault();e.stopPropagation();if(!e.repeat)tapNow();return}
  if(typing(e.target))return;
  e.preventDefault();e.stopPropagation();if(!e.repeat)spaceToggle();return}
 if((e.key==="ArrowLeft"||e.key==="ArrowRight")&&!e.altKey&&!e.shiftKey&&tab==="song"&&refSel!=null&&!typing(e.target)){e.preventDefault();e.stopPropagation();barStep(refSel,e.key==="ArrowRight"?1:-1)}
 if((e.key==="Backspace"||e.key==="Delete")&&!e.altKey&&tab==="song"&&refSel!=null&&!typing(e.target)){e.preventDefault();e.stopPropagation();removeSec(refSel)}},true);
// remove a section: a Bridgework song's goes (its bars with it); a download's audio stays, so its bars go to the
// section before (or, for the first, to the one after)
function removeSec(i){const E=S.made,n=E?E.sections.length:S.sections.length;if(n<2||!(i>=0&&i<n))return;
 if(E){if(madeBusy)return;refSel=Math.max(0,i-1);madeDel(i);return}
 if(secBusy)return;refSel=Math.max(0,i-1);secSave(i>0?{op:"merge",i:i-1}:{op:"merge",i:0,name:S.sections[1].name})}
window.addEventListener("keyup",e=>{if(!popOpen()&&(e.code==="Space"||e.key===" ")&&!typing(e.target)&&!(e.metaKey||e.ctrlKey))e.preventDefault()},true);
function spaceToggle(){
 if(tab==="lyrics"){if(!S.text)return;playing||starting?stop():play(posBeats);return}
 if(tab==="arrange"){apPlay();return}
 if(tab==="tracks"){if(ctRec){ctFinishRun(false,true);return}if(stopLineUp())return;ctPlay?ctStop():ctStart(ctPos).then(draw);return}
 if(tab==="cues"){soloPlay||soloLoad?(stopSolo(),updateSoloButtons()):playAt(scrubBeats);return}
 if(tab!=="song"&&tab!=="stems")return;
 if(al.src||soloPlay||soloLoad){stopLineUp();return}
 if(tab==="song"){playFrom(refSel??0);return}
 if(!solo||solo==="refonly"){solo="ref";refMix="all";soloSec=null;soloRange=null}      // nothing picked yet: the whole mix
 playStems(...soloArgs());updateSoloButtons()}
// from a bar before section i (the Guide calls it) to the end of the song
function playFrom(i){const x=S.sections[i]||S.sections[0];if(!x)return;const spb=60/S.bpm,n=S.numerator||4,end=Math.max(S.length,S.sections[S.sections.length-1].end);
 solo="ref";soloSec=null;soloRange=[Math.max(0,(x.start-n)*spb),end*spb];scrubBeats=soloRange[0]/spb;playStems(...soloArgs());updateSoloButtons()}
// the selected section a bar longer (+1) or shorter (−1): a Bridgework song's own length (and its linked ones);
// a download's moves where the next one starts, and the last one ends where the song does
function barStep(i,d){const E=S.made;
 if(E){const x=E.sections[i];if(!x||madeBusy)return;const b=x.bars+d;if(b<1||b>128)return;madeEdit(i,s=>{s.bars=b});return}
 const x=S.sections[i],nx=S.sections[i+1],n=S.numerator||4;if(!x||!nx||secBusy)return;const b=Math.round(x.bars)+d;
 if(b<1||(nx.end-nx.start)/n-d<1)return;secSave({op:"resize",i,bars:b})}
// ---- a section name's colour: the song's own (song.json "colors", by name, so every Chorus shares it, and its
// ProPresenter group too), picked from the church's group colours or any colour; Default goes back to the usual one
const PICKS=["#3375C6","#245894","#BB274F","#8C1A3C","#6C12C4","#BC3988","#BB3A33","#B1A840","#978F37","#56B158","#2E8A7A","#CC298B","#E07B39","#4A505C"];
function colorPick(btn,name){document.querySelectorAll(".colorpop").forEach(x=>x.remove());const key=colorKey(name);if(!key)return;
 const own=((S.settings||{}).colors||{})[key],set=async c=>{pop.remove();
  const r=await fetch("api/colors",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({name,color:c})});const j=await r.json();
  if(!r.ok){toast(j.error,true);return}S.settings.colors=j.colors;draw()};
 const custom=$("input",{type:"color",value:own||(/^#/.test(secColor(name))?secColor(name):"#4a505c"),"aria-label":"Any colour",onchange:e=>set(e.target.value)});
 const pop=$("div",{class:"colorpop",role:"dialog","aria-label":"Colour of "+name},
  $("div",{class:"lbl",text:"Every “"+name+"” section"}),
  $("div",{class:"colorgrid"},...PICKS.map(c=>$("button",{class:"colorsw"+(c===secColor(name)?" on":""),style:`background:${c}`,"aria-label":c,title:c,onclick:()=>set(c)}))),
  $("div",{class:"row",style:"gap:8px"},$("label",{class:"lbl",style:"display:flex;align-items:center;gap:6px"},"Any colour",custom),
   own?$("button",{onclick:()=>set(null),title:"Back to the usual colour for this name"},"Default"):""));
 const b=btn.getBoundingClientRect();pop.style.left=Math.round(b.left+window.scrollX)+"px";pop.style.top=Math.round(b.bottom+window.scrollY+6)+"px";
 document.body.append(pop);setTimeout(()=>document.addEventListener("mousedown",function off(e){if(!pop.contains(e.target)){pop.remove();document.removeEventListener("mousedown",off)}}),0)}
