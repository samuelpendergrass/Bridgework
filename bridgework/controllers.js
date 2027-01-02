// Saved MIDI controllers (controllers.py): their drawings, Settings > Controllers, and picking one for a service.
// Part of the app's page: app_page.html puts it in, and it uses the page's h(), popup(), ask() and api().
const CT_DOES=[...[1,2,3,4,5,6,7,8,9].map(n=>[String(n),String(n)]),["play","Play"],["stop","Stop"],["0","Call to Worship"]];
const ctSays=d=>d==="play"?"Play":d==="stop"?"Stop":d==="0"?"Call to Worship":"Song "+d;
const noteName=n=>["C","C♯","D","D♯","E","F","F♯","G","G♯","A","A♯","B"][n%12]+(Math.floor(n/12)-2);     // as Live writes it: 60 is C3
const ctSends=p=>p.number==null?"not set":(p.type==="cc"?"CC ":"note ")+p.number;
const ctKey=p=>p.type+"/"+p.channel+"/"+p.number;
const ctBanks=c=>c.model==="mpd218"?["A","B","C"]:/^mpkmini/.test(c.model)?["A","B"]:[];
const CT_NANO={tprev:["◂","Track back"],tnext:["▸","Track forward"],cycle:["⟲","Cycle"],mset:["SET","Marker set"],mprev:["◂","Marker back"],mnext:["▸","Marker forward"],rew:["◂◂","Rewind"],ff:["▸▸","Fast forward"],stop:["■","Stop button"],play:["▶","Play button"],rec:["●","Record button"]};
function ctName(c,p){const banks=ctBanks(c);if(banks.length)return "Pad "+p.id.slice(1)+", bank "+p.id[0];
 if(CT_NANO[p.id])return CT_NANO[p.id][1];return c.model==="nanokontrol2"?p.id[0]+" button "+p.id.slice(1):(c.model==="photo"?"Button ":"Pad ")+(c.controls.indexOf(p)+1)}
// what a controller looks like. o: {bank, face(p): {cls, big, small}, pick(p), on: the picked one's id, at(x,y): a click beside the marks on a photo}.
// Without pick it's only a picture.
function ctDraw(c,o){const by=Object.fromEntries(c.controls.map(p=>[p.id,p])),banks=ctBanks(c),bank=o.bank||banks[0];
 const pad=(p,cls,own)=>{if(!p)return "";const f=o.face(p)||{},live=!!o.pick,kids=[f.big||own?h("b",{text:f.big||own}):"",f.small?h("span",{text:f.small}):""];
  const k="ctpad "+(cls||"")+(f.cls?" "+f.cls:"")+(o.on===p.id?" sel":"");
  return live?h("button",{class:k,"data-pad":p.id,"aria-pressed":o.on===p.id?"true":"false","aria-label":ctName(c,p)+", "+ctSends(p)+(p.does?", "+ctSays(p.does):""),onclick:ev=>{ev.stopPropagation();o.pick(p)}},...kids):h("span",{class:k},...kids)};
 const knob=(d,r)=>h("i",{class:"ctknob",style:`width:${d}px;height:${d}px;--ctr:${r}deg`}),btn=t=>h("i",{class:"ctbtn",text:t});
 if(c.model==="mpd218"){const at=[];for(let r=3;r>=0;r--)for(let k=1;k<=4;k++)at.push(by[bank+(r*4+k)]);
  return h("div",{class:"ctdev ctmpd"},h("div",{class:"ctside"},h("div",{class:"ctknobs"},...[20,-60,80,-20,110,-100].map(r=>knob(38,r))),
   h("div",{class:"ctbtns"},...["CTRL BANK","PAD BANK","FULL LEVEL","NOTE REPEAT","NR CONFIG","PROG SELECT"].map(btn))),
   h("div",{class:"ctgrid",style:"grid-template-columns:repeat(4,1fr)"},...at.map(p=>pad(p))))}
 if(/^mpkmini/.test(c.model))return h("div",{class:"ctdev ctmpk"},h("div",{class:"cttop"},h("div",{class:"ctstick"},h("i",{class:"ctknob stick",style:"width:44px;height:44px"}),btn("BANK "+bank)),
   h("div",{class:"ctgrid",style:"grid-template-columns:repeat(4,1fr)"},...[5,6,7,8,1,2,3,4].map(n=>pad(by[bank+n]))),
   h("div",{class:"ctknobs four"},...[20,-60,80,-20,110,-100,0,40].map(r=>knob(27,r)))),
   h("div",{class:"ctkeys"},...[...Array(15)].map(()=>h("i",{})),...[1,2,4,5,6,8,9,11,12,13].map(i=>h("i",{class:"bk",style:`left:${i/15*100}%`}))));
 if(c.model==="nanokontrol2"){const t=i=>pad(by[i],"flat",CT_NANO[i][0]),gap=()=>h("i",{});
  return h("div",{class:"ctdev ctnano"},h("div",{class:"cttrans"},t("tprev"),t("tnext"),gap(),gap(),gap(),t("cycle"),gap(),t("mset"),t("mprev"),t("mnext"),t("rew"),t("ff"),t("stop"),t("play"),t("rec")),
   ...[1,2,3,4,5,6,7,8].map(n=>h("div",{class:"ctstrip"},knob(24,n*31-140),h("div",{class:"ctsmr"},...["S","M","R"].map(r=>pad(by[r+n],"flat",r)),h("i",{class:"ctfader",style:`--ctf:${18+(n*37)%60}%`})))))}
 if(c.model==="photo"){const img=h("img",{src:"api/app/controller-picture?f="+enc(c.picture),alt:c.name,draggable:"false"});
  return h("div",{class:"ctphoto"+(o.at?" add":""),onclick:o.at?ev=>{const b=ev.currentTarget.getBoundingClientRect();o.at((ev.clientX-b.left)/b.width,(ev.clientY-b.top)/b.height)}:null},img,
   ...c.controls.map(p=>{const e=pad(p,"dot","?");e.style.left=p.x*100+"%";e.style.top=p.y*100+"%";return e}))}
 return h("div",{class:"ctdev"},h("div",{class:"ctgrid",style:`grid-template-columns:repeat(${c.across},minmax(0,1fr))`},...c.controls.map(p=>pad(p))))}
const ctFace=p=>({cls:p.does==="play"?"go":p.does==="stop"?"st":p.does?"s":"",big:p.does==="play"?"▶":p.does==="stop"?"■":p.does==="0"?"CW":p.does,small:ctSends(p)});
const ctThumb=c=>h("span",{class:"ctth "+(c.model==="nanokontrol2"?"nano":/^mpkmini/.test(c.model)?"mpk":c.model==="photo"?"photo":c.model==="grid"&&c.down<c.across/2?"wide":""),"aria-hidden":"true"},
 h("span",{},ctDraw(c,{face:p=>({...ctFace(p),small:""})})));
// "9 songs, Play, Stop": what a controller has
function ctHas(c){const d=c.controls.filter(p=>p.does&&p.number!=null).map(p=>p.does),n=d.filter(x=>+x>0).length;
 return [n?n+" song"+(n===1?"":"s"):"",d.includes("play")?"Play":"",d.includes("stop")?"Stop":""].filter(Boolean).join(", ")||"Nothing set yet"}
const ctCard=(c,on,pick,sub)=>h("button",{class:"ctcard"+(on?" on":""),"aria-pressed":on?"true":"false",onclick:pick},ctThumb(c),h("b",{text:c.name}),h("small",{text:sub||ctHas(c)}));

// ---- Settings > Controllers. CT: the page's copy of what's saved, which controller, pad and bank are open, and the recording.
let CT=null;
const ctCopy=x=>JSON.parse(JSON.stringify(x));
function ctState(){if(!CT||CT.base!==SET.controllers){const was=CT;CT={base:SET.controllers,D:ctCopy(SET.controllers),id:null,pad:null,bank:"A",rec:null,say:""};
  CT.id=was&&CT.D.list.some(c=>c.id===was.id)?was.id:CT.D.default==="none"?(CT.D.list[0]||{}).id:CT.D.default;if(was&&was.id===CT.id){CT.pad=was.pad;CT.bank=was.bank}}
 return CT}
const ctNow=()=>CT&&CT.D.list.find(c=>c.id===CT.id);
function ctOpen(id){CT.id=id;CT.pad=null;CT.bank="A";CT.rec=null;CT.say="";render()}
function ctPick(p){CT.pad=p?p.id:null;const c=ctNow();if(p&&ctBanks(c).length)CT.bank=p.id[0];render()}
const ctFree=c=>CT_DOES.map(d=>d[0]).find(d=>d!=="0"&&!c.controls.some(p=>p.does===d))||"";
const ctNewId=()=>{let n=1;while(CT.D.list.some(c=>c.id==="c"+n)||CT.base.list.some(c=>c.id==="c"+n))n++;return "c"+n};
const ctNewName=t=>{let out=t,n=2;while(CT.D.list.some(c=>c.name.toLowerCase()===out.toLowerCase()))out=t+" "+n++;return out};
function ctAdd(c){c.id=ctNewId();c.name=ctNewName(c.name);CT.D.list.push(c);if(CT.D.list.length===1)CT.D.default=c.id;closePopup("ctadd");ctOpen(c.id)}

function controllerPage(save,m){const S=ctState(),c=ctNow();ctListen();
 settingsBar(m,{dirty:()=>CT.D.default!==CT.base.default||JSON.stringify(CT.D.list)!==JSON.stringify(CT.base.list),undo:()=>{CT=null;render()},
  save:()=>{CT.rec=null;return save({controllers:CT.D},"Saved for every Mac. Sets built from now on use these.")}});
 const p=c&&c.controls.find(x=>x.id===S.pad);
 return h("div",{},h("div",{class:"ctcards"},...S.D.list.map(x=>ctCard(x,x.id===S.id,()=>ctOpen(x.id),ctHas(x)+(x.id===S.D.default?" · used by default":""))),
   h("button",{class:"ctcard add",onclick:ctAddDialog},h("span",{style:"font-size:26px","aria-hidden":"true",text:"+"}),h("span",{text:"Add controller"}))),
  c?ctEditor(c,p):h("p",{class:"ro-note",text:"No controllers. Songs in the Live set still have the keys 1 to 9."}),
  h("p",{class:"ro-note",style:"margin:16px 0 0",text:"Songs are numbered as in the service order; other items don't count. The keys 1 to 9 always work too, and 0 goes to the Call to Worship. A service uses the default controller unless you pick another one there. In Live, turn on Remote for the controller's input under Settings > Link, Tempo & MIDI. Sets that are already built keep what they have."}))}

function ctEditor(c,p){const S=CT,name=h("input",{class:"in",id:"ctname",value:c.name,maxlength:40,"aria-label":"Name",style:"font-weight:700;width:230px",oninput:e=>{c.name=e.target.value}}),isDef=S.D.default===c.id;
 const banks=ctBanks(c),rec=!!S.rec;
 return h("div",{class:"cted"},
  h("div",{class:"optrow",style:"margin-bottom:12px"},name,isDef?h("span",{class:"green",text:"✓ Used by default"}):h("button",{class:"btn small",onclick:()=>{S.D.default=c.id;render()}},"Use by default"),h("span",{style:"flex:1"}),
   h("button",{class:"btn small",onclick:()=>{const x=ctCopy(c);ctAdd(x)}},"Duplicate"),
   h("button",{class:"btn small danger",onclick:async()=>{if(!await ask("Remove "+(c.name||"this controller")+"? Services that picked it use the default one instead. Nothing changes until you save.","Remove",{danger:true}))return;
     S.D.list=S.D.list.filter(x=>x!==c);if(isDef)S.D.default=(S.D.list[0]||{id:"none"}).id;ctOpen((S.D.list[0]||{}).id)}},"Remove")),
  h("div",{class:"ctrec"+(rec?" on":"")},
   h("button",{class:"btn"+(rec?" danger":" primary"),id:"ctrec",onclick:()=>rec?ctStop():ctRecord()},rec?"■ Done":"● Record"),
   h("div",{},h("div",{id:"ctsay",role:"status",text:ctSaying()}),h("div",{class:"dim",id:"ctin",style:"font-size:12.5px",text:ctInputs()}))),
  h("div",{class:"ctwork"+(c.model==="nanokontrol2"?" tall":"")},
   h("div",{},banks.length?h("div",{class:"optrow",style:"margin-bottom:10px"},h("span",{class:"dim",text:"Pad bank"}),h("span",{class:"seg"},...banks.map(b=>h("button",{class:S.bank===b?"on":"","aria-pressed":S.bank===b?"true":"false",onclick:()=>{S.bank=b;S.pad=null;render()}},b)))):"",
    ctDraw(c,{bank:S.bank,face:ctFace,pick:ctPick,on:S.pad,at:c.model==="photo"?(x,y)=>ctMark(c,x,y):null}),
    c.model==="photo"?h("p",{class:"dim",style:"font-size:12.5px;margin:8px 0 0",text:"Click the picture where a pad or button is to add it."}):""),
   p?ctPanel(c,p):h("div",{class:"dim",style:"padding-top:6px",text:"Pick a pad or button to see what it does."})))}

function ctPanel(c,p){const row=(t,...k)=>h("div",{class:"ctrow"},h("span",{class:"dim",text:t}),h("div",{},...k));
 const own=d=>c.controls.find(x=>x.does===d&&x!==p);
 const set=d=>{const o=d&&own(d);if(o)o.does="";p.does=d;render()};
 const nm=h("span",{class:"dim mono",text:p.type==="note"&&p.number!=null?noteName(p.number):""});
 const num=h("input",{class:"in",id:"ctnum",type:"number",min:0,max:127,value:p.number==null?"":String(p.number),placeholder:"Not set",style:"width:92px","aria-label":"Number",
  oninput:e=>{const t=e.target.value.trim(),n=+t;p.number=t===""?null:Number.isInteger(n)?n:t;nm.textContent=p.type==="note"&&n>=0&&n<=127&&t!==""?noteName(n):""},onchange:()=>render()});
 const ch=h("input",{class:"in",id:"ctch",type:"number",min:1,max:16,value:String(p.channel),style:"width:70px","aria-label":"MIDI channel",oninput:e=>{p.channel=+e.target.value},onchange:()=>render()});
 const mixed=c.controls.some(x=>x.channel!==p.channel);
 return h("div",{class:"ctpanel"},h("h3",{text:ctName(c,p)}),
  row("Does",h("div",{class:"ctdoes",role:"group","aria-label":"What it does"},...[...CT_DOES,["","Nothing"]].map(([d,t])=>{const o=d&&own(d);
   return h("button",{class:"chip"+(p.does===d?" on":"")+(o?" used":""),"aria-pressed":p.does===d?"true":"false","aria-label":d?ctSays(d):"Nothing",title:o?ctSays(d)+" is on "+ctName(c,o)+" now. Click to move it here.":d?ctSays(d):null,onclick:()=>set(d)},t)}))),
  row("Sends",h("div",{class:"optrow"},h("span",{class:"seg"},...[["note","Note"],["cc","CC"]].map(([k,t])=>h("button",{class:p.type===k?"on":"","aria-pressed":p.type===k?"true":"false",onclick:()=>{p.type=k;render()}},t))),num,nm)),
  row("Channel",h("div",{class:"optrow"},ch,mixed?h("button",{class:"btn small",onclick:()=>{c.controls.forEach(x=>{x.channel=p.channel});render()}},"Use for all of them"):"")),
  c.model==="photo"?row("",h("button",{class:"btn small",onclick:()=>{c.controls=c.controls.filter(x=>x!==p);CT.pad=null;render()}},"Remove this button")):"")}

function ctMark(c,x,y){let n=1;while(c.controls.some(p=>p.id==="b"+n))n++;const last=c.controls[c.controls.length-1];
 const p={id:"b"+n,type:"note",channel:last?last.channel:10,number:null,does:ctFree(c),x:Math.round(x*1e4)/1e4,y:Math.round(y*1e4)/1e4};c.controls.push(p);CT.say="";ctPick(p)}

// adding one: a ready-made controller, pads in a grid, or a photo
function ctAddDialog(){const M=SET.controller_models,own=c=>({...ctCopy(c)});
 const kind=(c,t,sub,pick)=>h("button",{class:"ctcard",onclick:pick},c?ctThumb(c):h("span",{class:"ctth",style:"font-size:34px","aria-hidden":"true",text:"▣"}),h("b",{text:t}),h("small",{text:sub}));
 const file=h("input",{type:"file",accept:"image/*",hidden:true,onchange:async e=>{const f=e.target.files[0];if(!f)return;try{ctAdd({name:"My controller",model:"photo",picture:await ctUpload(f),controls:[]})}catch(x){toast(x.message,{err:true})}}});
 popup("Add a controller",[h("div",{class:"ctcards three"},
   ...Object.entries(M).map(([k,x])=>{const c={name:x.name,model:k,controls:x.controls};return kind(c,x.name,x.sub||"",()=>ctAdd(own(c)))}),
   kind({name:"",model:"grid",across:4,down:2,controls:ctGrid(4,2)},"Something else: pads","Say how many; record what they send",ctGridDialog),
   kind(null,"Something else: a photo","Use your own picture and mark its buttons",()=>file.click())),file,
  h("div",{class:"dlgbtns"},h("button",{class:"btn",onclick:()=>closePopup("ctadd")},"Cancel"))],{id:"ctadd",width:760})}
const ctGrid=(across,down)=>[...Array(across*down)].map((_,i)=>({id:"p"+(i+1),type:"note",channel:10,number:null,does:CT_DOES[i]&&CT_DOES[i][0]!=="0"?CT_DOES[i][0]:""}));
function ctGridDialog(){const nm=h("input",{class:"in",value:"My controller",maxlength:40,style:"width:240px","aria-label":"Name"}),n=(v,max,l)=>h("input",{class:"in",type:"number",min:1,max,value:String(v),style:"width:70px","aria-label":l}),a=n(4,16,"Pads across"),d=n(2,8,"Rows"),err=h("div",{class:"errbox",role:"alert",hidden:true});
 const go=()=>{const x=+a.value,y=+d.value;if(!nm.value.trim()||!(Number.isInteger(x)&&x>=1&&x<=16&&Number.isInteger(y)&&y>=1&&y<=8)){err.textContent="It needs a name, 1 to 16 pads across and 1 to 8 rows.";err.hidden=false;return}
  ctAdd({name:nm.value.trim(),model:"grid",across:x,down:y,controls:ctGrid(x,y)})};
 const line=(t,e)=>h("div",{class:"optrow",style:"margin-bottom:10px"},h("span",{class:"dim",style:"width:100px",text:t}),e);
 popup("Add a controller",[line("Name",nm),line("Pads across",a),line("Rows",d),err,h("div",{class:"dlgbtns"},h("button",{class:"btn",onclick:ctAddDialog},"Back"),h("button",{class:"btn primary",onclick:go},"Add"))],{id:"ctadd",width:460})}
// a photo, made small enough to keep with the settings
async function ctUpload(file){let img;try{img=await createImageBitmap(file)}catch(e){throw new Error("That picture can't be read here. Try a JPEG or PNG.")}
 const k=Math.min(1,1400/Math.max(img.width,img.height)),cv=document.createElement("canvas");cv.width=Math.round(img.width*k);cv.height=Math.round(img.height*k);cv.getContext("2d").drawImage(img,0,0,cv.width,cv.height);
 const blob=await new Promise(r=>cv.toBlob(r,"image/jpeg",.86)),r=await fetch("api/app/controller-picture",{method:"POST",body:blob}),j=await r.json();if(!r.ok)throw new Error(j.error||"Couldn't keep that picture.");return j.picture}

// ---- what a connected controller sends. The app listens (midi_listen.py), so it works in Safari too; where it can't (not a
// Mac), the browser does, after Record is pressed (it asks first). Away from Record, a press finds its pad on the drawing.
let CTL={on:false,ok:null,n:null,devices:[],web:null};
const ctHere=()=>view==="settings"&&setTab==="controllers";
function ctInputs(){if(CTL.ok===null)return "Looking for controllers…";if(CTL.ok===false&&!CTL.web)return "Press Record to let this browser listen to your controller, or type the numbers.";
 return CTL.devices.length?"Connected: "+CTL.devices.join(", "):"No controller connected. Plug one in, or type the numbers."}
function ctSaying(){if(CT.say)return CT.say;const c=ctNow(),p=c&&c.controls.find(x=>x.id===CT.pad);
 if(CT.rec)return p?"Now press "+(p.does?"the one for "+ctSays(p.does):ctName(c,p))+" on your controller.":c.model==="photo"?"Click the picture where the next button is, then press it on your controller.":"Pick a pad, then press it on your controller.";
 return "Press Record, then each pad on your controller. Bridgework fills in what it sends."}
function ctShow(){const a=document.getElementById("ctsay"),b=document.getElementById("ctin");if(a)a.textContent=ctSaying();if(b&&b.textContent!==ctInputs())b.textContent=ctInputs()}
async function ctListen(){if(CTL.on||CTL.ok===false)return;CTL.on=true;CTL.n=null;
 try{while(ctHere()){if(!document.hidden){const r=await api("/api/midi/heard"+(CTL.n==null?"":"?since="+CTL.n)).catch(()=>null);
    if(r){if(r.ok===false){CTL.ok=false;ctShow();break}CTL.ok=r.ready?true:CTL.ok;CTL.n=r.n;CTL.devices=r.devices;ctShow();if(ctHere())r.heard.forEach(ctHeard)}
    else await new Promise(f=>setTimeout(f,2000))}
   await new Promise(f=>setTimeout(f,150))}}finally{CTL.on=false}}
async function ctWeb(){if(CTL.ok!==false||CTL.web)return;
 if(!navigator.requestMIDIAccess){CT.say="This browser can't listen to a controller. Type the numbers instead.";return}
 try{const a=await navigator.requestMIDIAccess();CTL.web=a;const join=()=>{CTL.devices=[...a.inputs.values()].filter(x=>x.state!=="disconnected").map(x=>x.name);a.inputs.forEach(i=>{i.onmidimessage=e=>{const d=e.data,k=d[0]&0xF0;if(ctHere()&&(k===0x90&&d[2]>0||k===0xB0&&d[2]>=64))ctHeard({type:k===0x90?"note":"cc",channel:(d[0]&15)+1,number:d[1]})}});ctShow()};a.onstatechange=join;join()}
 catch(e){CT.say="The browser wasn't allowed to listen. Type the numbers instead."}}
// Record starts at the picked pad, or the first one
async function ctRecord(){const c=ctNow();CT.say="";await ctWeb();if(CT.say||!c)return render();CT.rec={got:{}};
 if(!c.controls.some(p=>p.id===CT.pad)){const first=ctOrder(c)[0];CT.pad=first?first.id:null;if(first&&ctBanks(c).length)CT.bank=first.id[0]}render()}
function ctStop(){CT.rec=null;CT.say="";render()}
// the order Record goes in: what does something first (songs 1 to 9, Play, Stop), then the rest
const ctOrder=c=>{const at=p=>{const i=CT_DOES.findIndex(d=>d[0]===p.does);return i<0?99:i};return c.controls.map((p,i)=>[at(p),i,p]).sort((a,b)=>a[0]-b[0]||a[1]-b[1]).map(x=>x[2])};
function ctHeard(x){const c=ctNow();if(!c)return;const k=ctKey(x),what=(x.type==="cc"?"CC ":"note ")+x.number+" on channel "+x.channel;
 if(!CT.rec){const p=c.controls.find(q=>ctKey(q)===k);CT.say=p?ctName(c,p)+" sends "+what+".":"That sent "+what+", which isn't on "+(c.name||"this controller")+". Pick a pad and press Record to set it.";if(p)ctPick(p);else ctShow();return}
 const p=c.controls.find(q=>q.id===CT.pad);
 if(!p){CT.say="";ctShow();return}
 const was=CT.rec.got[k]&&c.controls.find(q=>q.id===CT.rec.got[k]);
 if(was&&was!==p){CT.say="";CT.say="That one is already "+(was.does?ctSays(was.does):ctName(c,was))+". "+ctSaying();ctShow();return}
 // the pad that had this message before gives it up: every pad sends something of its own
 const old={type:p.type,channel:p.channel,number:CT.rec.got[ctKey(p)]?null:p.number};
 for(const g in CT.rec.got)if(CT.rec.got[g]===p.id)delete CT.rec.got[g];
 if(ctKey(p)!==k)c.controls.forEach(q=>{if(q!==p&&ctKey(q)===k)Object.assign(q,old)});
 Object.assign(p,{type:x.type,channel:x.channel,number:x.number});CT.rec.got[k]=p.id;
 const done=new Set(Object.values(CT.rec.got)),next=ctOrder(c).find(q=>!done.has(q.id));CT.say="";
 if(next){CT.pad=next.id;if(ctBanks(c).length)CT.bank=next.id[0]}
 else if(c.model==="photo")CT.pad=null;
 else{CT.rec=null;CT.say="That's every pad. Save to keep it."}
 render()}

// ---- a service's controller: the default, another one, or the keyboard only (service.json production.controller)
function svController(){const L=SET&&SET.controllers;if(!L)return null;const want=((SV.P&&SV.P.state&&SV.P.state.production)||{}).controller;
 if(want==="none")return null;return L.list.find(c=>c.id===want)||L.list.find(c=>c.id===L.default)||null}
function ctChip(){const c=svController();return h("button",{class:"chip",id:"svctl","aria-haspopup":"dialog",title:"The MIDI controller the Live set is made for",onclick:ctService},(c?c.name:"Keyboard only")+" ▾")}
function ctService(){const L=SET.controllers,c=svController(),songs=SV.P.items.filter(r=>r.song),st={bank:"A"};
 const pick=id=>{svEdit(s=>{if(id===L.default)delete s.production.controller;else s.production.controller=id});draw()};
 const face=c2=>p=>{const s=+p.does>0&&songs[+p.does-1];if(p.number==null)return {cls:"off"};return s?{cls:"s",big:p.does,small:c2.model==="nanokontrol2"?"":s.title}:p.does==="play"?{cls:"go",big:"▶",small:"Play"}:p.does==="stop"?{cls:"st",big:"■",small:"Stop"}:p.does==="0"?{cls:"s",big:"CW",small:"Call to Worship"}:{cls:"off"}};
 function draw(){const c=svController(),has=c?new Set(c.controls.filter(p=>p.number!=null).map(p=>p.does)):null,left=c?songs.slice(0,9).map((r,i)=>[i+1,r.title]).filter(([n])=>!has.has(String(n))):[],banks=c?ctBanks(c).filter(b=>b==="A"||c.controls.some(p=>p.id[0]===b&&p.does)):[];
  popup("Controller for this service",[h("div",{class:"ctcards three"},...L.list.map(x=>ctCard(x,c===x,()=>pick(x.id),ctHas(x)+(x.id===L.default?" · default":""))),
    h("button",{class:"ctcard"+(c?"":" on"),"aria-pressed":c?"false":"true",onclick:()=>pick("none")},h("span",{class:"ctth",style:"font-size:30px","aria-hidden":"true",text:"⌨"}),h("b",{text:"Keyboard only"}),h("small",{text:"Keys 1 to 9"}))),
   c?h("div",{class:"ctlive"},banks.length>1?h("div",{class:"optrow",style:"margin-bottom:8px"},h("span",{class:"dim",text:"Pad bank"}),h("span",{class:"seg"},...banks.map(b=>h("button",{class:st.bank===b?"on":"","aria-pressed":st.bank===b?"true":"false",onclick:()=>{st.bank=b;draw()}},b)))):"",ctDraw(c,{bank:banks.includes(st.bank)?st.bank:banks[0],face:face(c)}),c.model==="nanokontrol2"?h("div",{class:"dim",style:"font-size:12.5px;margin-top:8px",text:songs.slice(0,9).map((r,i)=>(i+1)+". "+r.title).join(" · ")}):""):"",
   left.length?h("div",{class:"note amber",style:"margin-top:10px",text:"No pad or button for "+left.map(([n,t])=>n+". "+t).join(", ")+"."}):"",
   h("div",{class:"dim",style:"font-size:12.5px;margin-top:10px",text:"The Live set gets this when you build it. The keys 1 to 9 work with any of them."}),
   h("div",{class:"dlgbtns"},h("button",{class:"btn left",onclick:()=>{closePopup("ctsvc");go("settings","controllers")}},"Edit controllers"),h("button",{class:"btn primary",onclick:()=>closePopup("ctsvc")},"Done"))],{id:"ctsvc",width:720})}
 draw()}
