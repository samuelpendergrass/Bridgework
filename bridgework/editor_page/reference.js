// ---- reference alignment: marks = [[song beat, seconds in your file], ...]
function refMarks(){const m=(refChoice().marks||[]).filter(x=>Array.isArray(x)&&x.length===2).map(x=>[+x[0],+x[1]]);m.sort((a,b)=>a[0]-b[0]);return m}
function marksOk(m){for(let i=1;i<m.length;i++)if(!(m[i][0]>m[i-1][0]&&m[i][1]>m[i-1][1]))return false;return true}
// seconds in the file at a song beat (same rule as the build: one tempo, or the line through the marks)
function refAt(beat,m,off){m=m||refMarks();const spb=60/S.bpm;if(!m.length)return (off==null?(refChoice().offset||0):off)+beat*spb;
 if(m.length===1)return m[0][1]+(beat-m[0][0])*spb;
 let i=1;while(i<m.length-1&&beat>m[i][0])i++;const a=m[i-1],b=m[i];return a[1]+(beat-a[0])*(b[1]-a[1])/(b[0]-a[0])}
// the song beat at a time in the file (the inverse of refAt)
function refBeatAt(sec,m){m=m||refMarks();const spb=60/S.bpm;if(m.length<2)return (m.length?m[0][0]:0)+(sec-(m.length?m[0][1]:(refChoice().offset||0)))/spb;
 let i=1;while(i<m.length-1&&sec>m[i][1])i++;const a=m[i-1],b=m[i];return a[0]+(sec-a[1])*(b[0]-a[0])/(b[1]-a[1])}
function refEff(){const r=refChoice();return r.file&&(refMap().length||refMarks().length>=2)?0:refOff()}      // offset of the buffers getBuf gives
function dropRefBufs(){const r=refChoice();if(!r.file)return;const f="ref:"+r.file;delete bufP[f];delete soloBuf[f];delete refBuf[f]}
async function conform(b){const pm=refChoice().file?refMap():[];
 if(pm.length){const spb=60/S.bpm,L=S.length*spb,oc=new OfflineAudioContext(b.numberOfChannels,Math.max(1,Math.ceil(L*b.sampleRate)),b.sampleRate);
  for(const p of pm){if(p[2]==null)continue;const t0=p[0]*spb,t1=p[1]*spb,s0=p[2],s1=p[3];if(!(t1>t0)||!(s1>s0)||s1<=0||s0>=b.duration)continue;
   const rate=(s1-s0)/(t1-t0),from=Math.max(0,s0),lead=(from-s0)/rate,g=oc.createGain(),src=oc.createBufferSource(),a=t0+lead,z=Math.min(t1,a+(b.duration-from)/rate);
   src.buffer=b;src.playbackRate.value=rate;src.connect(g);g.connect(oc.destination);       // 10 ms fades where one piece meets the next
   g.gain.setValueAtTime(0,a);g.gain.linearRampToValueAtTime(1,a+0.01);g.gain.setValueAtTime(1,Math.max(a+0.01,z-0.01));g.gain.linearRampToValueAtTime(0,z);
   src.start(a,from);src.stop(t1)}
  return oc.startRendering()}
 const m=refMarks();if(m.length<2)return b;
 const L=S.length*60/S.bpm,spb=60/S.bpm,pts=[...new Set([0,S.length,...m.map(x=>x[0])])].sort((a,c)=>a-c);
 const oc=new OfflineAudioContext(b.numberOfChannels,Math.max(1,Math.ceil(L*b.sampleRate)),b.sampleRate);
 for(let i=0;i+1<pts.length;i++){const t0=pts[i]*spb,t1=pts[i+1]*spb,s0=refAt(pts[i],m),s1=refAt(pts[i+1],m);
  if(!(t1>t0)||!(s1>s0)||s1<=0||s0>=b.duration)continue;const rate=(s1-s0)/(t1-t0),from=Math.max(0,s0),lead=(from-s0)/rate;
  const src=oc.createBufferSource();src.buffer=b;src.playbackRate.value=rate;src.connect(oc.destination);src.start(t0+lead,from);src.stop(t1)}
 return oc.startRendering()}
function guideStem(){return S.stems.find(s=>!s.reference&&/guide/i.test(s.name))}
function refLabel(){return (refChoice().name||"Reference").trim()||"Reference"}
// the span (seconds of song time) the reference lanes show
// what the reference lanes show: a window (12 bars) at the start of the song (where the file gets lined up), 12 bars around a section
// (it starts 2 bars in, so an 8-bar section has 2 bars on either side), or the whole song. Playback doesn't depend on it.
function laneSpan(){const spb=60/S.bpm,n=S.numerator||4,L=S.length*spb;if(refZoom==="whole")return [0,L];
 const sec=refZoom==="sec"?S.sections[refSecView]:null,first=S.sections[0];
 const t0=Math.max(0,sec?(sec.start-2*n)*spb:((first?first.start:0)-n)*spb);return [t0,Math.min(L,t0+(sec?viewBars():12)*n*spb)]}
// a section view is 12 bars, or the longest section plus 2 bars either side when a song has sections longer than 8 (the start view stays 12)
function viewBars(){const n=S.numerator||4;return Math.max(12,Math.ceil(Math.max(0,...S.sections.map(x=>(x.end-x.start)/n)))+4)}
// draw a waveform of buf onto canvas: song time t is file time t+off
function drawLane(cv,buf,off,t0,t1,color,bars){const c=cv.getContext("2d"),w=cv.width,h=cv.height;c.clearRect(0,0,w,h);
 if(bars){const spb=60/S.bpm,n=S.numerator||4;c.fillStyle=tok("n20");for(let b=Math.ceil(t0/(spb*n));b*spb*n<=t1;b++){const x=(b*spb*n-t0)/(t1-t0)*w;c.fillRect(Math.round(x),0,1,h)}}
 if(!buf)return;const d=buf.getChannelData(0),sr=buf.sampleRate,vals=new Float32Array(w);let top=0;
 for(let i=0;i<w;i++){const a=Math.floor((t0+(t1-t0)*i/w+off)*sr),z=Math.floor((t0+(t1-t0)*(i+1)/w+off)*sr);
  let m=0;const st=Math.max(1,Math.floor((z-a)/2000));for(let k=Math.max(0,a);k<Math.min(d.length,z);k+=st){const v=Math.abs(d[k]);if(v>m)m=v}vals[i]=m;if(m>top)top=m}
 c.fillStyle=color;for(let i=0;i<w;i++){const bh=Math.max(vals[i]>0?1:0,vals[i]/(top||1)*h*0.9);c.fillRect(i,(h-bh)/2,1,bh)}}
function drawRefCanvases(){const rc=refChoice();if(!rc.file)return;const g=guideStem(),[t0,t1]=laneSpan();
 document.querySelectorAll("canvas[data-lane]").forEach(cv=>{const k=cv.dataset.lane;
  if(k==="guide"&&g)getBuf(g.file).then(b=>drawLane(cv,b,0,t0,t1,tok("n46"),true)).catch(()=>{});
  if(k==="ref")getBuf("ref:"+rc.file).then(b=>{drawLane(cv,b,refEff(),t0,t1,tok("accent"),true);return rawBuf("ref:"+rc.file).then(refInfo)}).catch(e=>{const i=document.getElementById("refinfo");if(i)i.textContent=e.message});
  if(k==="map")getBuf("ref:"+rc.file).then(b=>drawLane(cv,b,refEff(),0,mapSpan()*60/S.bpm,tok("accent"),false)).catch(()=>{});
  if(k==="row")getBuf("ref:"+rc.file).then(b=>drawLane(cv,b,refEff(),0,S.length*60/S.bpm,tok(solo==="refonly"?"accent":rc.aux?"n46":"n32"),false)).catch(()=>{})})}
// ---- key of the reference -------------------------------------------------
const KEYIDX={C:0,"C#":1,Db:1,D:2,"D#":3,Eb:3,E:4,F:5,"F#":6,Gb:6,G:7,"G#":8,Ab:8,A:9,"A#":10,Bb:10,B:11,Cb:11};
function keyRoot(k){const m=/^\s*([A-G][b#]?)/.exec(k||"");return m&&KEYIDX[m[1]]!=null?KEYIDX[m[1]]:null}
function steps(from,to){const a=keyRoot(from),b=keyRoot(to);if(a==null||b==null)return 0;const d=((b-a)%12+12)%12;return d>6?d-12:d}
let keyGuess={};
function keyText(){const rc=refChoice();if(!rc.key)return "Pick the key your file is in";if(!S.key)return "The song's key isn't known, so it won't be pitched";
 const n=steps(rc.key,S.key);return n?`Built ${n>0?"up":"down"} ${Math.abs(n)} semitone${Math.abs(n)>1?"s":""} to ${S.key} (not while listening here)`:"Same key as the song"}
// ---- the file's tempo, when it isn't known: found from the beats in the audio, then either the song follows it
// (a song without tracks) or the file is stretched to the song's grid
let tempoOf={};          // file -> BPM typed or detected
