// ---- Arrangements: the section panel opening and closing ----
// The page is drawn anew when a section is picked or let go. The panel then slides open or shut from the height it had, so the page under the
// pointer eases to its new place instead of jumping.
const PANEL_MS=260;
let panelLast=null,      // the panel before the page was drawn anew: {h, open, box}
 panelGo=null,           // it's on its way: {t0, from, gone: the panel that's closing}
 apShut=false;           // closed while the song plays: it stays closed until a section is clicked
function panelClose(){apShut=!!ap;setSel([]);draw()}
function panelSeen(){const s=document.querySelector(".barslot");panelLast=s&&{h:s.getBoundingClientRect().height,open:s._open,box:s.querySelector(".barbox:not(.gone)")}}
function panelGlide(m){const s=m.querySelector(".barslot"),was=panelLast;panelLast=null;if(!s)return;if(s._open)apShut=false;
 if(!was||addGlide()==="auto"){panelGo=null;return}
 if(was.open!==s._open)panelGo={t0:performance.now(),from:was.h,gone:s._open?null:was.box};
 const go=panelGo,at=go?performance.now()-go.t0:0;if(!go||at>=PANEL_MS){panelGo=null;return}
 const to=s.getBoundingClientRect().height,time={duration:PANEL_MS,easing:"cubic-bezier(.4,0,.2,1)"},play=(el,frames)=>{const a=el.animate(frames,time);a.currentTime=at;return a};
 let room=null;
 if(go.gone){go.gone.classList.add("gone");go.gone.inert=true;go.gone.querySelectorAll("[id]").forEach(e=>e.removeAttribute("id"));s.append(go.gone);play(go.gone,{opacity:[1,0]})}
 else{room=$("div",{style:"height:"+Math.max(0,to-go.from)+"px"});m.append(room);play(s,{opacity:[0,1]})}      // room to stay scrolled where it was while it opens
 s.style.overflow="clip";
 play(s,{height:[go.from+"px",to+"px"]}).onfinish=()=>{s.style.overflow="";if(room)room.remove();if(go.gone&&go.gone.parentElement===s)go.gone.remove();if(panelGo===go)panelGo=null}}
