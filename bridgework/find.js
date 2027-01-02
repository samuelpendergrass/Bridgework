// ---- finding a place in the app, or a song, by the words someone new would use ---------------------
// The chat's box lists them as you type (chat_page.js).
// Put into app_page.html by app.app_page(). Nothing here changes anything: picking a result goes to the place, opens
// the panel it's in and outlines it for a moment (spotlight, ui.js). No AI: FIND is the list of places, findMatch picks
// from it. Anything else that wants to send someone to a place can use those two and findGo.
//
// A place: {in: its group, t: its name, at: where it is, w: other words for it, the best one first}, and how to get there by its group:
//   Service   pick(P, folder): what to select in the open service (none: what to say when it has nothing like it), or
//             press: the button that opens its menu; spot(): what to outline.
//             song: it's about one song, so "all hail key" can name it · after: about what follows that song
//   Song      tab, and pane (a panel's id in the Song editor) or press (its title bar's menu). About one song
//   Library   run() once it's there; spot(); song: about the song selected there
//   Settings  to: page/panel, as in #settings/colors/theme-h
//   Tools     to: the tool's id
const fdQ=s=>()=>document.querySelector(s);
const fdPanel=()=>document.querySelector(".insp");
// a labelled part of what's open in the service
const fdPart=(...names)=>()=>{const l=[...document.querySelectorAll(".insp .label,.insp .slabel")].find(x=>names.includes(x.textContent));return l?l.closest(".srow,.ifield,.stepper")||l:fdPanel()};
const fdButton=(box,text)=>[...document.querySelectorAll(box+" button")].find(b=>b.textContent.startsWith(text));
// which of the service's items a place is about: the song named, else the one selected, else the first
const fdRow=(P,f)=>{const ok=r=>r&&r.song&&(!f||r.folder===f),m=String(SV.sel||"").match(/^r(\d+)$/),i=m&&ok(P.items[+m[1]])?+m[1]:P.items.findIndex(ok);return i<0?null:"r"+i};
// the same for what comes between two songs: after the song named (before it, for the last one)
const fdBetween=(P,f)=>{const T=svTransitions(P),x=f?T.find(x=>x.ra.folder===f&&x.both)||T.find(x=>x.ra.folder===f)||T.find(x=>x.rb&&x.rb.folder===f):T.find(x=>"t"+x.key===SV.sel&&x.both)||T.find(x=>x.both);return x?"t"+x.key:null};
const fdCount=P=>{let i=P.items.findIndex(r=>r.countdown);if(i<0)i=P.items.findIndex(r=>!r.song&&/countdown/i.test(r.title));return i<0?null:"r"+i};
const NO_BETWEEN="This service has no two songs to go between yet. They show once every song is in the Library.",NO_SONG="This service has no songs yet.",NO_COUNT="This service has no countdown. Pick an item in it and set What it is to Countdown.";
const FIND=[
 // the open service
 {in:"Service",t:"Pad between two songs",at:"between songs",w:"pad pads drone ambient keys synth strings sound underneath transition key change swell",after:1,pick:fdBetween,none:NO_BETWEEN,spot:fdPart("Pad")},
 {in:"Service",t:"Volume of all transition pads",at:"Service",w:"pads volume pad level quieter louder turn down all transitions loud",pick:()=>SV.sel,fold:"svc-overview",spot:fdQ(".padchip")},
 {in:"Service",t:"Time between songs",at:"between songs",w:"gap space silence wait pause bars beats transition closer sooner count",after:1,pick:fdBetween,none:NO_BETWEEN,spot:fdPart("Time between")},
 {in:"Service",t:"Stop or play through after a song",at:"between songs",w:"pause stop continue playback transition flow straight automatically next wait",after:1,pick:fdBetween,none:NO_BETWEEN,spot:fdPart("Playback")},
 {in:"Service",t:"Key for this service",at:"a song",w:"key transpose pitch higher lower capo sing range semitones",song:1,pick:fdRow,none:NO_SONG,spot:fdPart("Key")},
 {in:"Service",t:"Tempo for this service",at:"a song",w:"tempo bpm speed faster slower",song:1,pick:fdRow,none:NO_SONG,spot:fdPart("Tempo")},
 {in:"Service",t:"Slow a song down partway through",at:"a song, under Sections",w:"slow down slower ritard rit end down chorus ease speed up",song:1,pick:fdRow,none:NO_SONG,spot:fdPart("Sections")},
 {in:"Service",t:"Arrangement for this service",at:"a song",w:"arrangement version order shorter structure pick choose",song:1,pick:fdRow,none:NO_SONG,spot:fdPart("Arrangement")},
 {in:"Service",t:"Change a song for this service only",at:"a song › Arrangement",w:"change edit add cut move repeat parts section down chorus tag weekend one off version arrangement once save to song",song:1,pick:fdRow,none:NO_SONG,spot:()=>document.getElementById("verchange")||fdPanel()},
 {in:"Service",t:"Mix for this service",at:"a song",w:"mix volume levels mute stems tracks pick choose",song:1,pick:fdRow,none:NO_SONG,spot:fdPart("Mix")},
 {in:"Service",t:"Lyrics earlier or later",at:"a song",w:"lyric timing early late delay offset slides words sync shift",song:1,pick:fdRow,none:NO_SONG,spot:()=>document.querySelector(".insp .lyshift")||fdPanel()},
 {in:"Service",t:"Loop a section, or hide its lyrics",at:"a song › Sections",w:"loop repeat vamp blank hide lyrics off turn trigger sections",song:1,pick:fdRow,none:NO_SONG,spot:fdPart("Sections")},
 {in:"Service",t:"Listen to the service",at:"a song",w:"listen play preview hear sound rehearse audio demo",song:1,pick:fdRow,none:NO_SONG,spot:()=>document.querySelector(".insp .songplay")||fdPanel()},
 {in:"Service",t:"Countdown",at:"the countdown",w:"countdown timer clock video preservice pre start opening key",pick:fdCount,none:NO_COUNT,spot:fdPanel},
 {in:"Service",t:"Call to worship",at:"the countdown",w:"call to worship ctw opening start pad hold welcome beginning first",pick:fdCount,none:NO_COUNT,spot:fdPart("Into the first song")},
 {in:"Service",t:"Lines of lyrics on screen",at:"Lyrics",w:"lyrics lines one line two lines 1 2 slides layout words screen spanish español translation",pick:()=>"lyr",spot:fdPanel},
 {in:"Service",t:"LTC timecode",at:"Production",w:"ltc timecode smpte lights lighting frame rate fps sync",pick:()=>"ltc",spot:fdPanel},
 {in:"Service",t:"Countdown videos",at:"Production",w:"video videos file movie audio tracks mov mp4",pick:()=>"cd",spot:fdPanel},
 {in:"Service",t:"Drum triggers",at:"Production",w:"drum trigger triggers gate gates tone enable kick snare",pick:()=>SET&&SET.production&&SET.production.trigger_tracks.length?"trig:*":null,none:"There are no drum triggers. Add them in Settings › Production tracks.",spot:fdPanel},
 {in:"Service",t:"Service timeline and length",at:"Service",w:"timeline overview length long time total bumper buffer order runtime duration",pick:()=>SV.sel,fold:"svc-overview",spot:fdQ(".overview")},
 {in:"Service",t:"Changes from Planning Center",at:"the service order",w:"planning center pco changes changed sync update refresh review different",pick:()=>SV.sel,spot:()=>document.querySelector('.pcschg,#pcside [aria-label^="Refresh from"]')||document.getElementById("pcside")},
 {in:"Service",t:"Rehearsal tracks for the whole set",at:"Export",w:"rehearsal practice mp3 export download send band musicians parts share click",press:[".planbar","Export"]},
 {in:"Service",t:"Build the Live set",at:"top right",w:"build make create ableton live als set finish generate export done propresenter playlist",pick:()=>SV.sel,spot:fdQ(".planbar .buildbar")},
 {in:"Service",t:"Builds on record",at:"⋯ beside a service, in the top bar",w:"record records history archive past builds built before last time used what we used",run:()=>{SW.open=true;swRender()},spot:fdQ("#swpop")},
 {in:"Service",t:"Switch or add a service",at:"the top bar",w:"service services open another switch date week sunday saturday weekend plan new add past previous delete reset from scratch",run:()=>{SW.open=true;swRender()},spot:fdQ("#swpop")},
 // one song
 {in:"Song",t:"Key, tempo and meter",at:"Song",tab:"song",pane:"details",w:"key tempo bpm meter time signature speed details wrong bars"},
 {in:"Song",t:"Sections",at:"Song",tab:"song",pane:"sections",w:"sections verse chorus bridge intro outro names rename markers downbeat length bars parts labels"},
 {in:"Song",t:"Click, Guide and count-in",at:"Song",tab:"song",pane:"guide",w:"click guide count in metronome cues voice counts countoff off eighths"},
 {in:"Song",t:"Where the song comes from",at:"Song",tab:"song",pane:"source",w:"source recording origin multitracks downbeat find tempo"},
 {in:"Song",t:"Reference recording",at:"Tracks",tab:"tracks",pane:"tracks",w:"reference recording original album mp3 wav audio file youtube spotify line up align listen"},
 {in:"Song",t:"Record or add a track",at:"Tracks",tab:"tracks",pane:"tracks",w:"record track add own custom microphone mic harmony instrument part overdub vocals singer sing import audio file"},
 {in:"Song",t:"Mixes: volume and mute",at:"Stem Mix",tab:"stems",pane:"stemmix",w:"mix mixes mixer volume level levels loud louder quiet quieter mute unmute solo stem stems fader balance electric acoustic guitar drums bass vocals keys"},
 {in:"Song",t:"Where each stem goes",at:"Stem Mix",tab:"stems",pane:"stemmix",w:"routing route output outputs aux auxes sends stem stems ears iem monitor rehearsal part"},
 {in:"Song",t:"Lyrics and slides",at:"Lyrics",tab:"lyrics",pane:"layouts",w:"lyrics lyric words slides slide text edit typo spelling split join fix"},
 {in:"Song",t:"Lyric timing",at:"Lyrics",tab:"lyrics",pane:"layouts",w:"lyrics lyric timing tap taps record time early late sync cue cues slides autofill"},
 {in:"Song",t:"Lyric layouts: lines on a slide",at:"Lyrics",tab:"lyrics",pane:"layouts",w:"lyrics layout layouts one line two lines 1 2 group chunks slide propresenter"},
 {in:"Song",t:"Español lyrics",at:"Lyrics",tab:"lyrics",es:1,w:"spanish español translate translation language lyrics"},
 {in:"Song",t:"Import lyrics",at:"Import",tab:"lyrics",press:[".edbar","Import"],w:"import lyrics add paste clipboard propresenter pro planning center song select ccli get bring"},
 {in:"Song",t:"MIDI and OSC cues",at:"Cues",tab:"cues",pane:"cues",w:"midi osc cue cues helix snapshot preset pedalboard lights lighting program change control device send"},
 {in:"Song",t:"Arrangements",at:"Arrangements",tab:"arrange",pane:"arrangements",w:"arrangement arrangements order structure sections shorter shorten cut skip repeat extra chorus edit rearrange version loop fade crossfade bleed"},
 {in:"Song",t:"Add a section to an arrangement",at:"Arrangements",tab:"arrange",pane:"arrangements",w:"add insert plus new section repeat again duplicate twice between start end chooser"},
 {in:"Song",t:"Count in to one section",at:"Arrangements",tab:"arrange",pane:"arrangements",w:"count in counts guide full 1 2 3 4 lead cue one single section"},
 {in:"Song",t:"Use bars from another section",at:"Arrangements",tab:"arrange",pane:"arrangements",w:"bars borrow swap replace some few first half section audio pull copy from another part"},
 {in:"Song",t:"Fade or change one track in a section",at:"Arrangements",tab:"arrange",pane:"arrangements",w:"track stem instrument drums bass keys mute silence fade in out crossfade seconds beats bars one single section"},
 {in:"Song",t:"Export rehearsal tracks, stems or lyrics",at:"Export",press:[".edbar","Export"],w:"export rehearsal practice mp3 stems aiff wav lyrics propresenter send share download band file live als"},
 {in:"Song",t:"Save & build the song",at:"top right",w:"save build make ableton live als set finish",spot:fdQ(".edbar .buildbar")},
 // the Library
 {in:"Library",t:"Add a song",at:"Add song",w:"add new song import multitracks download ableton zip upload create mp3 recording bridgework",run:()=>addSongDialog()},
 {in:"Library",t:"Sort the songs",at:"the list's headings",w:"sort order songs alphabetical most played recently played last played least year date added newest artist key bpm",spot:fdQ("#sortbtn")},
 {in:"Library",t:"Library folders",at:"the folders",w:"folder folders campus organize add planning center list browse",spot:fdQ(".libside")},
 {in:"Library",t:"Move or loan a song",at:"Folder",w:"move song folder loan borrow share campus organize put",song:1,spot:fdQ('.songopen [data-part="folder"]')},
 {in:"Library",t:"Keep a song on this Mac",at:"Google Drive",w:"offline download google drive online cloud mac available pin missing local files wifi",song:1,spot:fdQ('tr.sel [data-part="drive"]')},
 {in:"Library",t:"Open a song in Live, or its folder",at:"top right",w:"open live ableton finder folder files show reveal",song:1,spot:fdQ('.titlebar [data-part="open"]')},
 // Settings
 {in:"Settings",t:"Your name and Planning Center sign-in",at:"Profile",to:"profile/prof-h",w:"name account login log sign in out connect pco planning center user profile my folders"},
 {in:"Settings",t:"Add new plans automatically",at:"Profile › Folders",to:"profile/fold-h",w:"folders automatic auto plans services recurring weeks broadcast decode mode acronym campus planning center"},
 {in:"Settings",t:"Where the Library is",at:"Library",to:"library/gen-h",w:"library folder location path drive root tracks shared config"},
 {in:"Settings",t:"Live template",at:"Library",to:"library/tpl-h",w:"template ableton live als set default missing sounds effects pads drum pad"},
 {in:"Settings",t:"Aux Returns and their outputs",at:"Stems",to:"stems/aux-h",w:"aux auxes return returns output outputs routing sends ears iem monitor names"},
 {in:"Settings",t:"Main and headphone outputs",at:"Stems",to:"stems/outs-h",w:"main master headphones headphone cue output outputs speakers interface"},
 {in:"Settings",t:"Stem rules",at:"Stems",to:"stems/rule-h",w:"stem stems rules routing aux automatic names goes output"},
 {in:"Settings",t:"Rehearsal parts",at:"Rehearsal",to:"rehearsal/rhp-h",w:"rehearsal parts practice band musicians instruments vocals who"},
 {in:"Settings",t:"MP3 and transposing tools",at:"Rehearsal",to:"rehearsal/rht-h",w:"mp3 transpose install lame rubber band tools homebrew export key"},
 {in:"Settings",t:"Theme",at:"Colors",to:"colors/theme-h",w:"theme color colors colour dark light mode look appearance style background"},
 {in:"Settings",t:"Section colors",at:"Colors",to:"colors/sect-h",w:"section color colors colour verse chorus bridge propresenter groups"},
 {in:"Settings",t:"Live set colors",at:"Colors",to:"colors/col-h",w:"color colors colour ableton live tracks clips groups palette"},
 {in:"Settings",t:"Usual time between songs, and output",at:"Service defaults",to:"services/svc-h",w:"default defaults gap time between songs output main sends bumper buffer lyrics services every"},
 {in:"Settings",t:"Usual start after the countdown",at:"Service defaults",to:"services/open-h",w:"default countdown opening pad call to worship start first song straight length key change"},
 {in:"Settings",t:"Countdowns",at:"Production tracks",to:"production/cd-h",w:"countdown countdowns video timer default file length key files folder add remove"},
 {in:"Settings",t:"Pads and Drum Pad",at:"Production tracks",to:"production/prodt-h",w:"pad pads sound sounds default instrument template drone drum input midi aux return output"},
 {in:"Settings",t:"Video tracks",at:"Production tracks",to:"production/vid-h",w:"video videos output track file volume level"},
 {in:"Settings",t:"Drum trigger tracks",at:"Production tracks",to:"production/trg-h",w:"drum trigger triggers gate enable tone output volume"},
 {in:"Settings",t:"LTC output",at:"Production tracks",to:"production/ltc-h",w:"ltc timecode smpte lights lighting output volume"},
 {in:"Settings",t:"MIDI and OSC devices",at:"Production tracks",to:"production/cued-h",w:"midi osc device devices output channel port helix pedalboard lights lighting cues"},
 {in:"Settings",t:"MIDI controllers: pads that start songs",at:"Controllers",to:"controllers/ctl-h",w:"controller controllers midi note notes cc channel pads launchpad akai korg mpd mpk nano record keyboard shortcut shortcuts locator locators jump"},
 {in:"Settings",t:"Lyric text rules",at:"Lyrics",to:"propresenter/lr-h",w:"lyrics text rules comma punctuation characters remove question marks propresenter"},
 {in:"Settings",t:"Lyric editor snap",at:"Lyrics",to:"propresenter/le-h",w:"lyrics lyric snap grid tap timing"},
 {in:"Settings",t:"ProPresenter port, notes and library",at:"Lyrics",to:"propresenter/midi-h",w:"propresenter midi note notes slide library playlist connect cue channel output"},
 {in:"Settings",t:"Español translation model",at:"Lyrics",to:"propresenter/spe-h",w:"spanish español translation translate install model"},
 {in:"Settings",t:"Version and logs",at:"About",to:"about/abt-h",w:"about version logs log help problem error bug support"},
 {in:"Settings",t:"Updates",at:"Updates",to:"updates/upd-h",w:"update updates upgrade new version latest what's"},
 {in:"Settings",t:"Quit Bridgework",at:"bottom left",w:"quit close exit stop shut",to:"about/abt-h",spot:()=>view==="settings"&&fdButton("#view .side","Quit")||null},
 // Tools
 {in:"Tools",t:"Write song lyrics",to:"song",w:"ableset lyrics regions song propresenter pro file"},
 {in:"Tools",t:"Write set lyrics",to:"set",w:"ableset lyrics regions set propresenter playlist"},
 {in:"Tools",t:"Write ProPresenter file",to:"pro",w:"propresenter file pro playlist from ableset lyrics"},
 {in:"Tools",t:"Write Español lyrics",to:"spanish",w:"spanish español translate translation lyrics set ableset"},
 {in:"Tools",t:"Match song loudness",to:"loud",w:"loudness loud louder quiet quieter volume level even match gain set songs"},
 {in:"Tools",t:"Write sections",to:"sections",w:"sections section ableset guide track write markers set names"},
];
const FDGROUPS=["Service","Song","Library","Settings","Tools"],FDWHERE={Song:"Song editor"};
const fdWhere=p=>(FDWHERE[p.in]||p.in)+(p.at&&p.at!==p.in?" › "+p.at:"");
const fdOneSong=p=>p.in==="Song"||!!p.song;          // a place about one song

// ---- matching. Words, not letters: each one typed has to start a word of the place (one slip is let go in a longer
// word). The small ones of a question ("where do I change the pad?") don't have to be there.
const FDSMALL=new Set("where wheres what whats which when how do does did can could should would i we you me my our us the a an to of for in on at is are be it its this that these with from and or take go get find show see open change edit set make want need let put use too more just about if song songs service page tab settings app bridgework please".split(" "));
const fdWords=s=>String(s||"").toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g,"").replace(/[’']s\b/g,"").replace(/[’']/g,"").replace(/[^a-z0-9]+/g," ").trim().split(" ").filter(Boolean);
const fdStem=w=>w.length>3?w.replace(/s$/,""):w;
// one letter wrong, missing, extra or swapped with the next
function fdSlip(a,b){if(Math.abs(a.length-b.length)>1)return false;let i=0;while(i<a.length&&a[i]===b[i])i++;
 const A=a.slice(i),B=b.slice(i);return A.slice(1)===B.slice(1)||A.slice(1)===B||A===B.slice(1)||A[0]===B[1]&&A[1]===B[0]&&A.slice(2)===B.slice(2)}
// how well a typed word fits some words: 1 the word, .8 its start, .6 more than it ("looping"), .3 a slip, 0 not
function fdFit(w,words,small){let best=0;const s=fdStem(w);
 for(const x of words){const v=w===x||s===fdStem(x)?1:small?0:x.startsWith(w)&&!FDSMALL.has(x)?.8:x.length>3&&w.startsWith(fdStem(x))?.6:w.length>4&&fdSlip(w,x.length>w.length+1?x.slice(0,w.length):x)?.3:0;if(v>best)best=v}
 return best}
const fdCache=new Map();
const fdOf=p=>{let c=fdCache.get(p);if(!c)fdCache.set(p,c={t:fdWords(p.t),w:fdWords(p.w),at:fdWords(fdWhere(p))});return c};
// how well a place fits typed words: {n: how many of the ones that matter, v: how well}
function fdScore(p,words){const c=fdOf(p);let n=0,v=0,named=0;      // named: how much of its name was typed
 for(const w of words){const small=FDSMALL.has(w),t=fdFit(w,c.t,small),x=Math.max(10*t,9*fdFit(w,c.w.slice(0,1),small),7*fdFit(w,c.w,small),4*fdFit(w,c.at,small));if(small)v+=x/10;else if(x){n++;v+=x;if(t)named++}}
 if(words.join(" ")===fdWords(p.at).join(" "))v+=2*words.length;          // the name on the tab ("stem mix")
 return {n,v:v+named/Math.max(1,c.t.filter(w=>!FDSMALL.has(w)).length)}}
// what was typed → [{p, s, v}]: a place, a song, or a place in a song that was named ("all hail lyrics"), best first.
// songs: the Library's; here: the group of the page that's open, which wins a tie (Settings and Tools lose one); inService(folder): is it in the open service
function findMatch(text,{songs=[],here="",inService=()=>false}={}){let words=[...new Set(fdWords(text))];if(!words.length)return [];
 const big=words.filter(w=>!FDSMALL.has(w)),must=big.length?big:words;
 const score=big.length?fdScore:(p,ws)=>{const c=fdOf(p),f=ws.map(w=>Math.max(10*fdFit(w,c.t),7*fdFit(w,c.w)));return {n:f.filter(Boolean).length,v:f.reduce((a,b)=>a+b,0)}};
 const all=FIND.map((p,i)=>{const r=score(p,words);return {p,n:r.n,v:r.v/must.length+(p.in===here?.1:0)-(p.in==="Settings"||p.in==="Tools"?.6:0)-i/1000}}).filter(r=>r.n);
 const full=all.filter(r=>r.n===must.length),out=[...full],named=[];
 for(const s of songs){const T=fdWords(s.title),A=fdWords((s.artist||"")+" "+(s.version||""));let v=0,got=0,key=0;const rest=[];
  for(const w of words){const t=fdFit(w,T,big.length&&FDSMALL.has(w)),a=t?0:fdFit(w,A,big.length&&FDSMALL.has(w));
   if(t||a){got++;v+=t?10*t:5*a;if(must.includes(w)&&(t>=1||t>=.8&&w.length>2))key++}else if(must.includes(w))rest.push(w)}
  if(!got)continue;const cover=Math.min(1,got/T.length),fit=v/got*(.8+.2*cover);
  if(!rest.length&&(key||got===words.length)){out.push({s,v:fit+(cover===1?1:0)});continue}
  if(!key)continue;
  for(const [i,p] of FIND.entries()){if(!fdOneSong(p)&&!p.after||p.in==="Service"&&!inService(s.folder))continue;
   const r=fdScore(p,rest);if(r.n===rest.length)named.push({p,s,v:(fit*key+r.v)/(key+rest.length)*(.7+.3*cover)+1-i/1000})}}
 const by=(a,b)=>b.v-a.v;named.sort(by);out.push(...named.slice(0,8));
 if(out.length){out.sort(by);return out.filter(r=>r.v>out[0].v*.35).slice(0,12)}
 return all.sort((a,b)=>b.n-a.n||by(a,b)).slice(0,5).map(r=>({...r,near:true}))}      // nothing has every word: the nearest

// ---- going there
// the song a place is about when none was named: the one that's open or selected on this page, else the last one
function fdSong(p){const r=view==="services"&&SV.P&&SV.P.items[+(String(SV.sel||"").match(/^r(\d+)$/)||[])[1]];
 const f=r&&r.song&&r.folder||(view==="library"||p&&p.in==="Library"?sel:ed.folder)||ed.folder||sel;return song(f)||null}
function findGo(p,s){const f=s?s.folder:null;
 if(!p){openEditor(f);return}
 if(p.in==="Settings"){go("settings",p.to);const id=p.to.split("/")[1];spotlight(p.spot||(()=>{const t=view==="settings"&&document.getElementById(id);return t&&t.closest(".card")}));return}
 if(p.in==="Tools"){go("tools",p.to);return}
 if(p.in==="Library"){go("library");let done=false;
  spotlight(()=>{if(view!=="library"||!L)return null;
   if(!done){done=true;if(f)showSong(f);if(p.run)p.run()}
   return p.spot?p.spot():document.body},{quiet:!p.spot});return}
 if(p.in==="Song"){const shown=()=>view==="editor"&&ed.folder===f&&ED.tab;
  if(ed.folder===f&&ED.tab&&!p.es)go("editor",enc(f));else openEditor(f,p.es?"espanol":p.tab);
  let done=false;
  spotlight(()=>{if(!shown())return null;
   if(!done){done=true;if(p.press){const b=fdButton(...p.press);if(b)b.click()}else if(p.pane)edSend({tb:"goTab",tab:p.tab,pane:p.pane})}
   return p.spot?p.spot():document.body},{quiet:!p.spot});return}
 if(p.run){p.run();spotlight(p.spot);return}
 const ask=!SV.plan;let done=false,none=false,was=false;
 go("services");if(ask){setTimeout(()=>{SW.open=true;swRender()},0);toast("Pick a service first, and it opens there.")}
 spotlight(()=>{if(none)return document.body;if(was&&view!=="services"){SPOT++;return null}was=view==="services";if(!was||!SV.P||SV.loading)return null;
  if(!done){done=true;
   if(p.press){const b=fdButton(...p.press);if(b&&b.getAttribute("aria-expanded")!=="true")b.click();return document.body}
   const to=p.pick(SV.P,f);if(!to){none=true;toast(p.none||"");return document.body}
   if(p.fold)FOLDS[p.fold]=true;SV.sel=to;render()}
  return p.press?document.body:p.spot()},{quiet:()=>none||!!p.press,wait:ask?120000:0})}

// ---- what the chat's list shows (chat_page.js)
const fdHere=()=>({library:"Library",editor:"Song",services:"Service",settings:"Settings",tools:"Tools"})[view]||"";
const fdInService=f=>!!(f&&SV.P&&SV.P.items.some(r=>r.song&&r.folder===f));
// what was typed reads as looking for a place, so Return goes to the first one. A request or a question is the chat's to
// answer, and its places are only offered: "mute the guitar" is a mix it can make, "mute" alone is where that's done
const FDASKS=new Set("when who whom what whats why did was were has have last play plays played use skip leave without except mute cut remove drop take tag put turn make start end swap replace move give keep less more louder quieter softer instead then build export".split(" "));
const fdWhereAsk=text=>/^\s*(where|how (do|can|would|should) (i|we|you)|how to|go to|take me|open|jump to)\b/i.test(text);
function fdLooking(text){const w=fdWords(text);return fdWhereAsk(text)||w.filter(x=>!FDSMALL.has(x)).length<2&&w.length<3||!w.some(x=>FDASKS.has(x))}
// "where do I…" with nothing after it yet: everything there is
const fdAll=text=>/^\s*(where|how)( (do|can) (i|we))?[\s.…?]*$/i.test(text);
// the song a row is about, when it's one the person didn't name
const fdAbout=r=>{const p=r.p;if(r.s||!p||!fdOneSong(p))return r.s||null;const s=fdSong(p);return p.in!=="Service"||fdInService((s||{}).folder)?s:null};
