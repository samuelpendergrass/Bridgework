// a section's colour in this song: its own, else the church's (ui.js)
const secColor=n=>sectionColor(n,S&&S.settings&&S.settings.colors);
const DEF="Default",ES="Español";
// ?version=1: the Service editor shows just the Arrangements tools here, for a song changed for that one service. The app
// sends what the service plays and keeps what comes back (versionOpen, versionTell in arrangements.js). Nothing is saved
// with the song, so its editing lock isn't taken, and it has a session of its own.
const VER=!!new URLSearchParams(location.search).get("version");
let S=null, ver=DEF, dirty=false, pcList=null, pcMsg="";
const $=(t,a={},...k)=>{const e=document.createElement(t);for(const[x,y]of Object.entries(a)){if(x.startsWith("on"))e[x]=y;else if(x==="text")e.textContent=y;else if(x==="value")e.value=y;else e.setAttribute(x,y)}k.forEach(c=>c!==""&&c!=null&&e.append(c));return e};
// a question, or a name to type, about something in the song. If the song was read again while it was up (a hand-over),
// what it was about isn't the song's any more: nothing is done, and it says so
async function still(p,no){const s=S,x=await p;if(x===no||S===s)return x;toast("This song was read again while that was open. Try again.",true);return no}
const sure=(q,yes,o)=>still(ask(q,yes,o),false),named=(title,value,o)=>still(askText(title,value,o),null);
const sep=()=>ver!==DEF?"\n":" ";
// slide layouts: Default is the smallest chunks, the ones that are tapped, and layouts made here group them any way. A slide in a layout shows when the chunk its first line comes from was tapped.
const BASE_LAYOUTS=[DEF],isCustom=v=>v!==DEF;
const customNames=()=>{const o=[];S.text.blocks.forEach(b=>Object.keys(b.slides).forEach(k=>{if(isCustom(k)&&k!==ES&&!o.includes(k))o.push(k)}));return o};      // Español is the Spanish track's own layout, not one to pick
const defaultLayout=()=>{const d=((S.text&&S.text.timing)||{}).default_layout;return d&&(BASE_LAYOUTS.includes(d)||customNames().includes(d))?d:DEF};
function setDefaultLayout(v){histPush();S.text.timing=S.text.timing||{};if(v===DEF)delete S.text.timing.default_layout;else S.text.timing.default_layout=v;mark();draw()}
// timing a made layout keeps for a section of its own (a section whose slides don't start where a chunk starts)
const ownKey=(v,b,i)=>"@"+JSON.stringify([v,b.name,i]);
const ownKeysOf=b=>Object.keys(taps).filter(k=>{if(k[0]!=="@")return false;try{return JSON.parse(k.slice(1))[1]===b.name}catch(e){return false}});
const shiftOwn=(b,d)=>ownKeysOf(b).forEach(k=>{if(taps[k]!=null)taps[k]+=d});
const ownEntries=(v,b)=>(b.slides[v]||[]).map((t,i)=>t.trim()?{b,i,key:ownKey(v,b,i)}:null).filter(Boolean);
const ownHas=(b,v)=>ownEntries(v,b).some(e=>taps[e.key]!=null);
// for each slide of a layout: the chunk its first line starts at (-1: it doesn't start at one; -2: a blank slide)
function chunkMatches(b,v){const fl=chunkLines(b,v).map(firstLine);let k=0;
 return (b.slides[v]||[]).map(t=>{if(!t.trim())return -2;const f=firstLine(t);let j=-1;if(f)for(let i=k;i<fl.length;i++)if(fl[i]===f){j=i;break}if(j>=0)k=j+1;return j})}
const layoutAligned=(b,v)=>chunkMatches(b,v).every(j=>j!==-1);
const layoutTimes=(b,v)=>{const t1=(b.slides[DEF]||[]).map((t,i)=>{const k=keyFor(b,i);return k&&taps[k]!=null?taps[k]:null});return chunkMatches(b,v).map(j=>j>=0?t1[j]:null)};
const layoutName=v=>v===DEF?"Default":v;
const layoutLabel=v=>v===DEF?"Default":v;
const firstLine=t=>norm((t||"").split("\n").find(l=>l.trim())||"");
function block(n){return S.text.blocks.find(b=>b.name===n)}
async function load(){S=await (await fetch("api/song")).json();taps=null;dirty=false;LOCK.newer=S.newer||"";lockBar();draw();
 if(S.set_names&&S.set_names.ask&&!namesSeen){namesSeen=true;namesAsk()}}
// a song made of Live projects (his key copies, or sets that joined it): name its arrangements once, on first
// use. Projects with the same sections in different keys are one arrangement, so there's one name per layout.
let namesSeen=false;
function namesAsk(){const N=S.set_names;if(!N)return;
 const chip=t=>$("span",{style:"display:inline-block;padding:1px 7px;margin:0 3px 3px 0;border:1px solid var(--line);border-radius:9px;font-size:11px",text:t});
 const keys=ks=>ks&&ks.length?$("span",{style:"flex:none;width:130px",title:(ks.length>1?"Keys: ":"Key: ")+ks.join(", ")},...ks.map(chip)):$("span",{style:"flex:none;width:130px"});
 const rows=[],inputs={};let baseIn=null;
 if(N.base){baseIn=$("input",{class:"txt",style:"flex:1",value:N.base.name||"","aria-label":"The song's own arrangement"});
  rows.push($("div",{style:"display:flex;gap:10px;align-items:center"},$("span",{class:"lbl",style:"width:170px",title:"The layout most of the song's Ableton sets share",text:"The song itself"+(N.base.sets>1?" ("+N.base.sets+" sets)":"")}),baseIn,keys(N.base.keys)))}
 N.others.forEach(o=>{const i=$("input",{class:"txt",style:"flex:1",value:o.name,"aria-label":"Arrangement from "+o.set});inputs[o.set]=i;
  rows.push($("div",{style:"display:flex;gap:10px;align-items:center"},$("span",{class:"lbl",style:"width:170px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap",title:"From "+o.set,text:"From “"+o.set.split("/").pop().replace(/\.als$/i,"")+"”"}),i,keys(o.keys)))});
 const close=()=>w.close();
 const w=popup("These Live sets are arrangements of "+(S.title||"this song"),[
  $("p",{class:"lbl",style:"margin:0",text:"Bridgework found Live sets for this song and made each layout an arrangement you can pick in a service. Sets with the same parts in different keys are one arrangement, with their keys to choose from."}),
  $("p",{class:"lbl",style:"margin:0",text:"Give each one a name. These are guesses from the file names. Nothing in the sets is changed, and you can rename them any time in Arrangements."}),
  ...rows,
  $("div",{class:"dlgbtns"},$("button",{class:"btn",onclick:close,title:"Keep these names for now; this window comes back next time"},"Later"),
   $("button",{class:"btn primary",onclick:async()=>{const names={};Object.entries(inputs).forEach(([k,i])=>names[k]=i.value.trim());
    const r=await fetch("api/names",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({base:baseIn?baseIn.value.trim():null,names})});
    const j=await r.json().catch(()=>({}));if(!r.ok){toast(j.error||"Couldn't save the names",true);return}close();S=j.song;arrs=null;draw();tellApp()}},"Use these names"))],{width:640,focus:baseIn||Object.values(inputs)[0]})}
