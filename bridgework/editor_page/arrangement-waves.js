// ---- Arrangements: the waveform along the bottom of each part ----
// What the built arrangement plays there, all its tracks together (no Click or Guide), with its cuts, fades and borrowed bars,
// white, and where the audio is another section's, in that section's color. A click on it plays from exactly there.
const WAVE_LIGHT=.5;      // the least light a waveform's color is, 0 to 1
const WAVE_Q=16;           // how finely it's worked out: steps to a beat
let waveL=null;            // the arrangement as last laid out, to draw from while a new layout is on its way
// what each track plays: {file, regs: [{s0, s1: beats into its file, d0, d1: beats in the arrangement, fin, fout}]}
function waveTracks(L){if(!L.set)return barStems().map(s=>({file:s.file,regs:apRegions(L,s.vocal?"vocal":"",s.name)}));
 return ((L.plan||{}).tracks||[]).filter(t=>t.on!==false&&!/click|guide/i.test(t.name)).flatMap(t=>t.clips.map(c=>({file:c.file,regs:[{s0:c.src,s1:c.src+c.len,d0:c.at,d1:c.at+c.len,fin:c.fin||0,fout:c.fout||0}]})))}
// how loud it is at each step, from the files' outlines: {v, max}. got: {p: the outline, s: the seconds it covers, file}
function waveOf(tracks,got,beats,spb){const v=new Float32Array(Math.ceil(beats*WAVE_Q));let max=0;
 for(const t of tracks){const g=got.find(g=>g.file===t.file);if(!g)continue;const per=g.p.length/g.s*spb;
  for(const r of t.regs)for(let k=Math.max(0,Math.ceil(r.d0*WAVE_Q)),e=Math.min(v.length,Math.ceil(r.d1*WAVE_Q));k<e;k++){const d=k/WAVE_Q,at=r.s0+d-r.d0;if(at<0)continue;
   const x=Math.floor(at*per),y=Math.max(x+1,Math.floor((at+1/WAVE_Q)*per));let m=0;for(let z=x;z<y;z++)m=Math.max(m,g.p[z]||0);
   v[k]+=m*Math.min(1,r.fin?(d-r.d0)/r.fin:1,r.fout?(r.d1-d)/r.fout:1)}}
 for(const x of v)max=Math.max(max,x);return {v,max}}
// the section each stretch of part i comes from: [{a, b: its bars, name, lent: it's not the part's own}]
function waveFrom(i){const b=partAt(i),own=b&&b.index!=null&&secAt(b.index),name=own?own.name:bn(curArr().sequence[i]);
 return !b?[]:own?stretches(seqNow(),i,null).map(s=>({a:s.a,b:s.b,name:s.run?secAt(s.run.audio).name:name,lent:lentAt(i,s)})):[{a:0,b:blockBars(i),name}]}
const lentAt=(i,s)=>s.run?s.run.audio!==(partAt(i)||{}).index:lentAll(i);
// whether there's anything to draw: a song that's only Click and Guide has no waveform
const hasWaves=L=>L&&L.set?!!((L.plan||{}).tracks||[]).length:!!barStems().length;
// part i's strip (null: the count-in's). play(event): plays from there
function waveStrip(i,play){const from=i==null?[]:waveFrom(i),n=i==null?0:blockBars(i),cv=$("canvas",{"aria-hidden":"true"});cv._i=i;
 return $("div",{class:"awave",title:"Click to play from here",onclick:play,onmousemove:from.length<2&&!(from[0]&&from[0].name!==bn(curArr().sequence[i]))?null:e=>{const r=e.currentTarget.getBoundingClientRect(),x=(e.clientX-r.left)/r.width*n,s=from.find(s=>x<s.b)||from[from.length-1];
   const t="Plays "+s.name+"\nClick to play from here";if(e.currentTarget.title!==t)e.currentTarget.title=t}},cv)}
// draws them all, at the size they are now
function wavesPaint(){const list=document.querySelectorAll(".awave canvas");if(!list.length)return;const L=arrBlocks()||waveL;if(!L||!L.beats)return;waveL=L;
 const tracks=L._tracks||(L._tracks=waveTracks(L)),W=barWaves(L.set?[...new Set(tracks.map(t=>t.file))].map(file=>({file})):barStems());
 if(!W.got.length)return;if(!L._wave||L._wave.n!==W.got.length)L._wave={n:W.got.length,...waveOf(tracks,W.got,L.beats,60/(L.set&&L.set.bpm||S.bpm))};
 const {v,max}=L._wave,ratio=window.devicePixelRatio||1,inks={},ink=n=>inks[n]||(inks[n]=waveInk(n)),plain=tok("n74");if(!max)return;
 list.forEach(cv=>{const b=cv._i==null?L.blocks.find(b=>b.count_in):partAt(cv._i),w=cv.clientWidth,h=cv.clientHeight;if(!b||!w)return;
  cv.width=Math.round(w*ratio);cv.height=Math.round(h*ratio);const c=cv.getContext("2d");c.scale(ratio,ratio);
  const from=cv._i==null?[]:waveFrom(cv._i),N=S.numerator||4,len=b.end-b.start;
  for(let x=0;x<w;x+=2){const at=b.start+x/w*len,to=b.start+(x+2)/w*len,bar=(x+1)/w*len/N,s=from.find(s=>bar<s.b)||from[from.length-1];let m=0;
   for(let k=Math.floor(at*WAVE_Q);k<Math.max(Math.floor(at*WAVE_Q)+1,to*WAVE_Q);k++)m=Math.max(m,v[k]||0);
   const y=Math.max(1,m/max*(h-4));c.fillStyle=s&&s.lent?ink(s.name):plain;c.fillRect(x,(h-y)/2,1.5,y)}})}
// a section's color, light enough to see on the dark strip: Verse 3 and Bridge 3 are nearly black on their own. Brighter first, then paler
function waveInk(name){const m=/^#(..)(..)(..)$/.exec(secColor(name));if(!m)return tok("n59");const light=x=>(.3*x[0]+.59*x[1]+.11*x[2])/255;let c=m.slice(1).map(x=>parseInt(x,16));
 const up=Math.max(1,Math.min(255/Math.max(1,...c),WAVE_LIGHT/Math.max(.01,light(c))));c=c.map(x=>x*up);const l=light(c),by=l<WAVE_LIGHT?(WAVE_LIGHT-l)/(1-l):0;
 return "rgb("+c.map(x=>Math.round(x+(255-x)*by)).join(",")+")"}
