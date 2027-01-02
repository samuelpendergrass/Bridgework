"""Scores a local model on how Sam asks for things, through the real chat (bridgework/chat.py):
    python3 tests/local_model/run.py <address of the model's server> <folder for the chats> [think] [only=id,id]
It needs a server on this computer with /v1/chat/completions. The songs are made up, and nothing real is read or changed."""
import json,re,sys,tempfile,time,multiprocessing as mp
from pathlib import Path
sys.path.insert(0,str(Path(__file__).parent))
import world,cases,fresh,in_service
from cases import S1
PAST=[]
def grade(c,t):
    from bridgework import chat
    ch,said,why=t.get("change"),chat.spelled(t),[]
    if c.get("question"):                               # no single reading: it has to ask
        return ["error: "+said] if t.get("error") else [f"showed a change: {ch['short']}"] if ch else [] if t.get("ask") or t.get("cut") or "?" in said else ["didn't ask: "+said[:160]]
    if c.get("past"):
        want,who=c["past"]
        if said!=(c.get("told") or "LOOKED UP") or not PAST: return ["not looked up: "+str(ch and ch["sections"] or said[:160])]
        return [] if PAST[0].lower()==want.lower() and ((who or "")==PAST[1].lower()) else [f"asked {PAST}"]
    if t.get("error"): return ["error: "+said]
    if "ask" in c:
        return [f"showed a change: {ch['short']}"] if ch else [] if t.get("ask") and c["ask"] in said.lower() else ["didn't ask: "+said[:160]]
    if c.get("quiet"):
        if ch: why.append(f"showed a change: {ch['sections'] or ch['name']}")
        why+=["answer: "+said[:160] for w in c["say"] if not any(y in said.lower().replace("’","'") for y in ((w,) if isinstance(w,str) else w))]
        if c.get("run") and any((t.get("run") or {}).get(k)!=v for k,v in c["run"].items()): why.append(f"run {t.get('run')}")
        if c.get("place") and c["place"] not in t.get("place","").lower(): why.append(f"place {t.get('place')!r}")
        return why
    if not ch: return ["no change: "+said[:160]]
    if "rows" in c:
        if ch.get("kind")!="service": return ["not a change to the service: "+str(ch["sections"] or ch["name"])]
        got={x["label"]:x for x in ch["rows"]}
        if set(got)!=set(c["rows"]) or any(not got[k]["now"].startswith(v) or c["song"] and got[k]["of"]!=c["song"] for k,v in c["rows"].items()) or not ch["service"].startswith(c.get("service",S1)): why.append(f"{ch['service']}: {ch['short']}")
        return why
    if ch.get("kind")=="service": return ["changed the service: "+ch["short"]]
    if ch["title"]!=c["song"]: why.append("song "+ch["title"])
    if "off" in c:
        if ch.get("kind")!="mix": return why+["not a mix"]
        off=sorted(n for n,x in ch["tracks"].items() if x.get("on") is False); down=sorted(n for n,x in ch["tracks"].items() if x.get("on") is not False and x.get("db",0)<0)
        return why+([] if off==sorted(c["off"]) and down==sorted(c["down"]) else [f"off {off} quieter {down}"])
    if ch.get("kind")=="mix": return why+["a mix"]
    if "secs" in c and ch["sections"] not in c["secs"]: why.append(f"sections {ch['sections']}")
    for n,x in c.get("words",{}).items():
        q=ch.get("sequence") or []; b=q[n] if n<len(q) else None
        if not(isinstance(b,dict) and b.get("lyrics")==x): why.append(f"lyrics {b}")
    if "arr" in c and not(ch["existing"] and ch["name"].lower()==c["arr"]): why.append(f"arrangement {ch['name']} {ch['sections']}")
    if c.get("shorter"):
        plays,left=[1,2,3,4,5,6,7,8,9,10,12,13],list(ch["sections"] or [])
        if not(left and left!=plays and left==[n for n in plays if n in left] and left[-1]==13): why.append(f"not a shorter one: {left}")
    if "block" in c:
        n,x=c["block"]; q=ch.get("sequence") or []; b=q[n] if n<len(q) and isinstance(q[n],dict) else {}
        if any(b.get(k)!=v for k,v in x.items()): why.append(f"block {q[n] if n<len(q) else None}")
    if "swap" in c:
        n,x=c["swap"]; q=ch.get("sequence") or []; b=q[n] if n<len(q) and isinstance(q[n],dict) else {}
        w=(b.get("swap") or [{}])
        if len(w)!=1 or any(w[0].get(k)!=v for k,v in x.items()): why.append(f"bars {b}")
    if c.get("edit") and not (ch.get("update") and ch["name"]=="Weekend"): why.append("not in Weekend: "+str(ch.get("saving")))
    if c.get("new") and ch.get("update"): why.append("changed "+ch["name"]+" in place")
    if c.get("name") and ch["name"].lower()!=c["name"]: why.append("name "+ch["name"])
    if c.get("use"):
        if not(ch["used"] and ch["service"].startswith(c["use"][0]) and ch["item"]==c["use"][1]): why.append(f"place {ch.get('service')}")
    elif ch["used"]: why.append("put in a service")
    if bool(c.get("stop"))!=bool(ch.get("stop_before")): why.append(f"stop {ch.get('stop_before')}")
    return why
def one(a):
    c,address,model,think,out=a
    root=world.build(Path(tempfile.mkdtemp()),c.get("intro",False))
    from bridgework import chat,local_model,past
    PAST.clear()
    def looked(song,person="",*x,told=None,**k):
        PAST.extend([song,person])
        if told is not None: told.update(title=song,person=person,here="",at=world.days(-54)+"T17:00:00Z")
        return c.get("told") or "LOOKED UP"
    past.last_played=looked
    local_model.configure({"address":address}); local_model.configure({"model":model,"think":think})
    C=chat.Chat(root); t0=time.time(); calls=[]
    ask=local_model.answer
    def spy(m,*a,**k):
        r=ask(m,*a,**k); calls.append({"said":r["content"],"calls":[(x["name"],x["args"]) for x in r["calls"]],"told":m[-1]["content"]}); return r
    local_model.answer=spy
    if c.get("bad"):                                    # what the chat got wrong earlier, saved and in the service
        local_model.answer=lambda *a,**k: {"content":"","calls":[{"id":"1","name":"set_order","args":{"song":c["song"],"name":"Turnaround as the intro","sections":c["bad"]}}]}
        C.send([{"text":f"play {c['song']} in another order"}],{})
        while C.state()["busy"]: time.sleep(.2)
        if C.state()["turns"][-1].get("ask"):           # whether to change the weekend's own arrangement: no
            C.send([{"text":"New arrangement"}],{})
            while C.state()["busy"]: time.sleep(.2)
        C.apply(C.state()["turns"][-1]["id"]); C.clear(); local_model.answer=spy
    def typed(x):                                       # as the chat box sends it, with the label where {intro} is
        m=re.search(r"\{(?!intro\})(.+?)\}",x)
        if m:
            got=chat.song_sections(root,c["song"]); p=next(p for p in got["sections"] if p["name"].lower()==m.group(1).lower())
            return [y for y in ({"text":x[:m.start()]},{"section":p["section"],"name":p["name"],"song":got["song"]},{"text":x[m.end():]}) if y.get("text")!=""]
        a,_,b=x.partition("{intro}")
        return [{"text":x}] if a==x else [y for y in ({"text":a},{"section":1,"name":"Intro","song":chat.song_sections(root,c["song"])["song"]},{"text":b}) if y.get("text")!=""]
    asked,where,picks=[],False,list(c["picks"]) if "picks" in c else None
    say=[typed(x) for x in c.get("before",[])+[c["say0"]]]
    while say:
        PAST.clear(); C.send(say.pop(0),{"song":chat.song_sections(root,c["open"])["song"]} if c.get("open") else {})
        while C.state()["busy"]: time.sleep(.2)
        t=C.state()["turns"][-1]
        if "or be a new arrangement?" in t["text"] and t.get("ask") and len(asked)<6:      # not one of asks: where says whether it's expected
            where=True; say.insert(0,t["ask"][0 if c.get("edit") else 1]["send"]); continue
        asked+=[t["text"]] if t.get("ask") or t.get("cut") else []
        if t.get("cut") and len(asked)<6:                    # the picker: leave out Verse 3
            r=next((r for r in t["cut"]["rows"] if r["name"].startswith("Verse 3")),t["cut"]["rows"][-1]); say.insert(0,[{"text":f"Leave out {r['name']} (#{r['n']})"}])
        if c.get("question"): break
        if t.get("ask") and "any" in c:                      # whichever of these buttons is offered
            a=next((a for a in t["ask"] if a["label"] in c["any"] or "dynamics" in t["text"] and a["label"].startswith("Drop")),None)
            if a and len(asked)<6: say.insert(0,a["send"])
        elif t.get("ask") and picks is not None:
            a=next((a for a in t["ask"] if picks and a["label"]==picks[0]),None)
            if a: picks.pop(0); say.insert(0,a["send"])
        elif len(asked)<6 and c.get("intro") and t.get("ask"): say.insert(0,next((a for a in t["ask"] if a["label"]==c.get("pick")),t["ask"][0])["send"])      # Bridgework asks about the intro
        elif c.get("apply") and say and t.get("change"): C.apply(t["id"])
    why=grade(c,t)
    if "where" in c and where!=c["where"]: why.append(("asked" if where else "didn't ask")+" whether to edit or make a new one")
    if "asks" in c and not(len(asked)==len(c["asks"]) and all(w in a for w,a in zip(c["asks"],asked))): why.append(f"asked {asked}")
    r=dict(id=c["id"],ok=not why,why=why,secs=round(time.time()-t0),calls=[x[0] for y in calls for x in y["calls"]])
    Path(out).mkdir(parents=True,exist_ok=True); (Path(out)/f"{c['id']}.json").write_text(json.dumps({"r":r,"asked":c["say0"],"answer":t,"model":calls},indent=1)); print(json.dumps(r),flush=True); return r
if __name__=="__main__":
    address,out,think=sys.argv[1],sys.argv[2],"think" in sys.argv[3:]
    only=next((x[5:].split(",") for x in sys.argv if x.startswith("only=")),None)
    L=[(c,address,"model",think,out) for c in cases.ALL+fresh.FRESH+fresh.SECOND+in_service.SERVICE if not only or c["id"] in only]
    with mp.get_context("spawn").Pool(1) as p: rs=p.map(one,L,1)
    print("PASS",sum(r["ok"] for r in rs),"of",len(rs),"| seconds each, middle one:",sorted(r["secs"] for r in rs)[len(rs)//2])
