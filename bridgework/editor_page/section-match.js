// ---- section matching: where each song section is in a reference recording -------------------
// Pure functions on mono signals (Float32Array at `sr`), so they can be checked outside the page.
// smFeatures: pitch classes (chroma) and loudness every `hop` seconds. smMatch: for each song section,
// the place in the recording that sounds most like it, choosing the whole layout at once (a section
// may be missing, sections usually follow straight on, a jump costs a little), so a chorus that
// repeats lands on the right time through. smPieces: each section's exact start, on finer features.
function smFeatures(x,sr,hop){const N=2048,hs=Math.max(1,Math.round(hop*sr)),F=Math.max(0,Math.floor((x.length-N)/hs)+1);
 const c=new Float32Array(F*12),e=new Float32Array(F),re=new Float64Array(N),im=new Float64Array(N),win=new Float64Array(N);
 for(let i=0;i<N;i++)win[i]=0.5-0.5*Math.cos(2*Math.PI*i/N);
 const pc=new Int8Array(N/2).fill(-1);for(let b=1;b<N/2;b++){const f=b*sr/N;if(f>=80&&f<=2500)pc[b]=((Math.round(12*Math.log2(f/440))+9)%12+12)%12}
 for(let f=0;f<F;f++){const at=f*hs;let en=0;for(let i=0;i<N;i++){const v=x[at+i];en+=v*v;re[i]=v*win[i];im[i]=0}
  e[f]=Math.sqrt(en/N);if(en<1e-9)continue;fft(re,im);
  for(let b=1;b<N/2;b++){const p=pc[b];if(p>=0)c[f*12+p]+=Math.sqrt(Math.hypot(re[b],im[b]))}}
 return {c,e,F,hop:hs/sr}}
// the signal's onsets (rises in loudness), 100 a second
function smOnsets(x,sr){const hs=Math.max(1,Math.round(sr/100)),n=Math.floor(x.length/hs),env=new Float32Array(n),on=new Float32Array(n);
 for(let i=0;i<n;i++){let s=0;for(let k=i*hs;k<(i+1)*hs;k++)s+=x[k]*x[k];env[i]=Math.log(1e-6+Math.sqrt(s/hs))}
 for(let i=1;i<n;i++)on[i]=Math.max(0,env[i]-env[i-1]);return on}
// semitones to move the recording's pitch classes so they line up with the song's (its key against the song's)
function smRotation(a,b){const pa=new Float64Array(12),pb=new Float64Array(12);
 for(let f=0;f<a.F;f++)for(let k=0;k<12;k++)pa[k]+=a.c[f*12+k];for(let f=0;f<b.F;f++)for(let k=0;k<12;k++)pb[k]+=b.c[f*12+k];
 let best=0,bv=-2;for(let r=0;r<12;r++){const q=[...Array(12)].map((_,k)=>pb[(k+r)%12]);const v=corr([...pa],q);if(v>bv){bv=v;best=r}}return best}
// unit vectors with the recording's average sound taken out (so only what changes from part to part counts);
// a frame much quieter than the rest is silent (all zeros)
function smPrep(ft,rot){const {c,e,F}=ft,out=new Float32Array(F*12),loud=[...e].filter(v=>v>0).sort((p,q)=>p-q),med=loud.length?loud[Math.floor(loud.length*0.6)]:0;
 const on=new Uint8Array(F),mean=new Float64Array(12);let n=0;
 for(let f=0;f<F;f++){if(!(e[f]>med*0.08))continue;let s=0;for(let k=0;k<12;k++)s+=c[f*12+k];if(s<=0)continue;on[f]=1;n++;
  for(let k=0;k<12;k++){const v=c[f*12+(k+rot)%12]/s;out[f*12+k]=v;mean[k]+=v}}
 for(let k=0;k<12;k++)mean[k]/=Math.max(1,n);
 for(let f=0;f<F;f++){if(!on[f])continue;let s=0;for(let k=0;k<12;k++){const v=out[f*12+k]-mean[k];out[f*12+k]=v;s+=v*v}s=Math.sqrt(s)||1;for(let k=0;k<12;k++)out[f*12+k]/=s}
 return {v:out,on,F,hop:ft.hop}}
// sections: [{start,end}] in song beats; spb: song seconds a beat; ratio: the recording's tempo over the song's.
// Returns {at:[recording seconds at each section's downbeat, or null = not in the recording], score:[0..1|null], cost}
function smMatch(song,ref,sections,spb,ratio){const H=ref.hop,MISS=0.72,JUMP=3,SIL=0.6;
 const n=sections.length,T=ref.F,step=0.5*spb/ratio/H;
 // each section's half-beats in the song (feature frame), and whether it has enough sound to go by
 const samp=sections.map(s=>{const out=[];for(let b=s.start;b<s.end-1e-6;b+=0.5){const f=Math.round(b*spb/song.hop);out.push(f>=0&&f<song.F&&song.on[f]?f:-1)}return out});
 const silent=samp.map(a=>a.filter(f=>f<0).length>a.length*SIL);
 const cost=(i,t)=>{const a=samp[i];let c=0;for(let k=0;k<a.length;k++){const sf=a[k];if(sf<0){c+=MISS;continue}const rf=Math.round(t+k*step);
   if(rf>=T){c+=1.3;continue}if(!ref.on[rf]){c+=1;continue}let d=0;for(let q=0;q<12;q++)d+=song.v[sf*12+q]*ref.v[rf*12+q];c+=1-d}return c*0.5};
 const len=i=>(sections[i].end-sections[i].start)*spb/ratio/H;
 const idx=[...Array(n).keys()].filter(i=>!silent[i]),m=idx.length;
 const M=[],X=[],fromM=[],fromX=[];let prevNext=null,prevMin=0,prevArg=null;
 for(let j=0;j<m;j++){const i=idx[j],beats=sections[i].end-sections[i].start,dm=new Float64Array(T),dx=new Float64Array(T),bm=new Int32Array(T),bx=new Int32Array(T);
  // straight on (within a frame), or a jump forward over part of the recording; never back into audio already used
  const entry=t=>{if(!prevNext)return [0,-1];let v=Infinity,w=-1;for(let d=-1;d<=1;d++){const u=t+d;if(u>=0&&u<T&&prevNext[0][u]<v){v=prevNext[0][u];w=prevNext[1][u]}}
   return v<=prevNext[2][t]+JUMP?[v,w]:[prevNext[2][t]+JUMP,prevNext[3][t]]};
  for(let t=0;t<T;t++){const [v,w]=entry(t);dm[t]=v+cost(i,t);bm[t]=w;dx[t]=v+MISS*beats;bx[t]=w}
  M.push(dm);X.push(dx);fromM.push(bm);fromX.push(bx);
  // where the next section would start straight on: after this one played (t+len) or after it was left out (t)
  const nv=new Float64Array(T).fill(Infinity),nw=new Int32Array(T).fill(-1),L=len(i);
  for(let t=0;t<T;t++){if(dx[t]<nv[t]){nv[t]=dx[t];nw[t]=2*t+1}const u=Math.round(t+L);if(u<T&&dm[t]<nv[u]){nv[u]=dm[t];nw[u]=2*t}}
  const pv=new Float64Array(T),pw=new Int32Array(T);let bv=Infinity,bw=-1;for(let t=0;t<T;t++){if(nv[t]<bv){bv=nv[t];bw=nw[t]}pv[t]=bv;pw[t]=bw}
  prevNext=[nv,nw,pv,pw];prevMin=Infinity;for(let t=0;t<T;t++){if(dm[t]<prevMin){prevMin=dm[t];prevArg=2*t}if(dx[t]<prevMin){prevMin=dx[t];prevArg=2*t+1}}}
 // back from the best end: each state is 2t (played starting at t) or 2t+1 (left out, the recording at t)
 const at=Array(n).fill(null),score=Array(n).fill(null);if(!m)return {at,score,cost:0,silent};
 let s=prevArg;const total=prevMin;
 for(let j=m-1;j>=0;j--){const i=idx[j],t=s>>1,played=!(s&1);
  if(played){at[i]=t*H;const a=samp[i];let d=0,c=0;for(let k=0;k<a.length;k++){const sf=a[k],rf=Math.round(t+k*step);if(sf<0||rf>=T||!ref.on[rf])continue;let x=0;for(let q=0;q<12;q++)x+=song.v[sf*12+q]*ref.v[rf*12+q];d+=x;c++}score[i]=c?Math.max(0,Math.min(1,d/c)):0}
  const w=(played?fromM:fromX)[j][t];if(j===0)break;
  s=w}
 return {at,score,cost:total/Math.max(1,sections.reduce((a,x)=>a+x.end-x.start,0)),silent}}
// the layout as pieces [song beat from, to, file seconds at from, at to] (null: not in the recording). Each section's
// start is fine-tuned within 0.4 s on finer features (sF, rF: smPrep at a short hop), since a different performance
// of the song pushes and pulls; one that ends up within 30 ms of following straight on from the section before is
// made to (it plays on as one piece). A section too quiet to match (a count-in) carries on the section next to it.
function smPieces(sections,res,spb,ratio,sF,rF){const n=sections.length,rate=spb/ratio,s0=res.at.slice();
 if(sF&&rF){const H=rF.hop,W=Math.round(0.4/H);
  for(let i=0;i<n;i++){if(s0[i]==null||res.silent[i])continue;const f0=Math.round(sections[i].start*spb/sF.hop),K=Math.round((sections[i].end-sections[i].start)*spb/sF.hop),c=Math.round(s0[i]/H);
   const fit=t=>{let v=0;for(let k=0;k<K;k+=2){const sf=f0+k,rf=Math.round(t/H+k*sF.hop/H/ratio);if(sf>=sF.F||rf<0||rf>=rF.F||!sF.on[sf]||!rF.on[rf])continue;
     for(let q=0;q<12;q++)v+=sF.v[sf*12+q]*rF.v[rf*12+q]}return v};
   let best=-1e9,bt=s0[i];for(let d=-W;d<=W;d++){const v=fit((c+d)*H);if(v>best){best=v;bt=(c+d)*H}}
   // straight on from the section before, when that fits about as well (a repeated part sounds alike a beat apart)
   const on=i>0&&s0[i-1]!=null&&!res.silent[i-1]&&Math.abs(sections[i-1].end-sections[i].start)<1e-6?s0[i-1]+(sections[i-1].end-sections[i-1].start)*rate:null;
   s0[i]=on!=null&&Math.abs(on-bt)<0.45&&fit(on)>=best-Math.abs(best)*0.04?on:bt}}
 const touch=(i,j)=>Math.abs(sections[i].end-sections[j].start)<1e-6,len=i=>(sections[i].end-sections[i].start)*rate;
 for(let i=1;i<n;i++)if(s0[i]!=null&&s0[i-1]!=null&&!res.silent[i]&&!res.silent[i-1]&&touch(i-1,i)&&Math.abs(s0[i]-(s0[i-1]+len(i-1)))<0.03)s0[i]=s0[i-1]+len(i-1);
 for(let i=n-1;i>=0;i--)if(res.silent[i]&&i+1<n&&s0[i+1]!=null&&!res.silent[i+1]&&touch(i,i+1))s0[i]=s0[i+1]-len(i);     // a quiet count-in
 for(let i=0;i<n;i++)if(res.silent[i]&&s0[i]==null&&i>0&&s0[i-1]!=null&&touch(i-1,i))s0[i]=s0[i-1]+len(i-1);              // a quiet tail
 const r3=v=>Math.round(v*1000)/1000;
 return sections.map((x,i)=>s0[i]==null?[x.start,x.end,null,null]:[x.start,x.end,r3(s0[i]),r3(s0[i]+len(i))])}
// the whole search: song and recording as mono signals at sr; refBpm: the recording's tempo if known (else the
// song's and, when it differs, a detected one are both tried); steps: semitones from the recording up to the song
// (null: found from the sound). Returns {map, scores, tempo, steps}. onStep(text) reports progress.
async function smFind(songX,refX,sr,sections,bpm,refBpm,steps,onStep){const spb=60/bpm,say=async t=>{if(onStep)onStep(t);await new Promise(r=>setTimeout(r,0))};
 await say("Listening to the stems…");const sc=smFeatures(songX,sr,0.1);await say("Listening to your file…");const rc=smFeatures(refX,sr,0.1);
 const rot=steps==null?smRotation(sc,rc):((-steps%12)+12)%12;
 const a=smPrep(sc,0),b=smPrep(rc,rot);
 const tempos=[...new Set([bpm,...(refBpm>0?[refBpm]:[])].map(t=>Math.round(t*100)/100))];
 let best=null;for(const t of tempos){await say("Matching the sections"+(tempos.length>1?" at "+t+" BPM":"")+"…");const res=smMatch(a,b,sections,spb,t/bpm);if(!best||res.cost<best.res.cost)best={res,t}}
 await say("Fine-tuning where each section starts…");
 const map=smPieces(sections,best.res,spb,best.t/bpm,smPrep(smFeatures(songX,sr,0.025),0),smPrep(smFeatures(refX,sr,0.025),rot));
 return {map,scores:best.res.score,tempo:best.t,steps:((12-rot)%12+18)%12-6}}
// ---- end of section matching
