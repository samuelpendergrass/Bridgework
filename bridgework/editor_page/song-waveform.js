// ---- the Song tab's waveform: one track of the song under the section blocks, on the same timeline, so each
// section's edge lines up with the audio. Faint lines mark the sections, the selected one is lit, and the playhead
// runs through it. A click moves the playhead there (to the beat) and plays from it. The label in its right corner picks
// the track: the reference by default (else the Guide), or any stem.
let waveTrack=null;        // a stem's file, or null for the reference (or the Guide when there's none)
function waveChoices(){const rc=refChoice(),out=[];if(rc.file)out.push({f:"ref:"+rc.file,name:"Reference"});
 (S.stems||[]).filter(x=>!x.reference).forEach(x=>out.push({f:x.file,name:x.name}));return out}
function waveNow(){const all=waveChoices();return all.find(x=>x.f===waveTrack)||all.find(x=>x.f.startsWith("ref:"))||all.find(x=>/guide/i.test(x.name))||all[0]||null}
function songWave(tot){const spb=60/S.bpm,t1=tot*spb,w=waveNow();if(!w)return "";
 const cv=$("canvas",{width:1600,height:52,class:"wave","aria-hidden":"true"});
 const box=$("div",{class:"songwave",title:"Click to play from here"},cv);
 const pct=b=>100*b/tot;
 S.sections.forEach((x,i)=>{if(i===refSel)box.append($("div",{class:"wavesel",style:`left:${pct(x.start)}%;width:${pct(x.end-x.start)}%`}));
  if(x.start>0)box.append($("div",{class:"waveline",style:`left:${pct(x.start)}%`}))});
 box.append($("div",{class:"playhead","data-t0":"0","data-t1":String(t1)}));
 const pick=$("button",{class:"wavepick",title:"Which track the waveform shows",onclick:e=>{e.stopPropagation();wavePick(pick)}},w.name+" ▾");
 box.append(pick);
 box.onclick=e=>{const r=box.getBoundingClientRect(),b=Math.max(0,Math.min(tot,Math.round(tot*(e.clientX-r.left)/r.width)));playAt(b)};
 const color=tok(w.f.startsWith("ref:")?"accent":"n59");
 getBuf(w.f).then(b=>{if(cv.isConnected)drawLane(cv,b,w.f.startsWith("ref:")?refEff():0,0,t1,color,false)}).catch(()=>{});
 return box}
function wavePick(btn){document.querySelectorAll(".colorpop").forEach(x=>x.remove());const cur=waveNow();
 const pop=$("div",{class:"colorpop wavelist",role:"listbox","aria-label":"Track to show"},
  ...waveChoices().map(x=>$("button",{class:x.f===(cur&&cur.f)?"on":"",role:"option","aria-selected":x.f===(cur&&cur.f)?"true":"false",onclick:()=>{pop.remove();waveTrack=x.f.startsWith("ref:")?null:x.f;draw()}},x.name)));
 const r=btn.getBoundingClientRect();pop.style.top=Math.round(r.bottom+window.scrollY+4)+"px";document.body.append(pop);
 pop.style.left=Math.round(Math.max(4,r.right-pop.offsetWidth)+window.scrollX)+"px";      // under the label, its right edge on the label's
 setTimeout(()=>document.addEventListener("mousedown",function off(e){if(!pop.contains(e.target)){pop.remove();document.removeEventListener("mousedown",off)}}),0)}
// play the song (Guide, Click and reference, as the Song tab plays) from beat b to the end; while it plays, jump there
function playAt(b){const spb=60/S.bpm,end=Math.max(S.length,S.sections.length?S.sections[S.sections.length-1].end:0);
 if(!(soloPlay||soloLoad)||solo!=="ref"){solo="ref";soloSec=null}soloRange=[0,end*spb];scrubBeats=b;
 if(soloPlay||soloLoad){const args=soloArgs();stopSolo();scrubBeats=b;playStems(...args)}else playStems(...soloArgs());updateSoloButtons()}
