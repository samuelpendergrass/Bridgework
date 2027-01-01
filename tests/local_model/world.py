"""A stand-in Library and three services, with made-up sections, for the real actions in bridgework/actions.py."""
import array, datetime, json, os, re, sys, wave
from pathlib import Path
R = Path(__file__).resolve().parents[2]; sys.path[:0] = [str(R), str(R/"tests")]
def days(n): return (datetime.date.today()+datetime.timedelta(days=n)).isoformat()
def next_dow(d):  # days to the next weekday d (Mon=0)
    return (d-datetime.date.today().weekday()) % 7 or 7
SUN, WED = next_dow(6), next_dow(2)
# name, down?
SONGS = {
 "All Hail King Jesus": ("C", ["Verse 1","Chorus","Verse 2","Chorus","Instrumental","Bridge","Bridge","Chorus*","Ending"], [("Short", ["Verse 1","Chorus","Ending"])]),
 "I Speak Jesus": ("E", ["Intro","Verse 1","Chorus","Verse 2","Chorus","Bridge","Chorus","Ending"], []),
 "Goodness Of God": ("G", ["Intro","Verse 1","Chorus","Verse 2","Chorus","Bridge*","Bridge","Chorus*","Chorus","Ending"], [("No Intro", ["Verse 1","Chorus","Ending"])]),
}
# Sam's two: the weekend plan already plays an arrangement, and only its intro should change
INTRO = {
 "All Hail King Jesus": ("C", ["Intro","Verse 1","Chorus","Turnaround","Verse 2","Chorus","Instrumental","Bridge","Chorus*","Ending"], [("Weekend", ["Intro","Verse 1","Chorus","Verse 2","Chorus 2nd","Bridge","Chorus 3rd","Ending"])]),
 "Lord Almighty": ("D", ["Intro","Verse 1","Chorus","Verse 2","Chorus","Bridge","Bridge","Chorus*","Chorus","Ending"], [("Weekend", ["Intro","Verse 1","Chorus","Chorus 2nd","Bridge","Bridge 2nd","Chorus 4th","Ending"])]),
}
# Sam's All Hail went from the turnaround to Verse 3, the section recorded after it, instead of Verse 1
VERSE3 = dict(INTRO, **{"All Hail King Jesus": ("C", ["Intro","Verse 1","Chorus","Verse 2","Chorus","Turnaround","Verse 3","Chorus","Bridge","Chorus*","Ending"],
    [("Weekend", ["Intro","Verse 1","Chorus","Verse 2","Chorus 2nd","Bridge","Chorus 4th","Ending"])])})
# shaped like Sam's All Hail: two verses before the first chorus, and the turnaround before Verse 3
LIKE_SAMS = dict(INTRO, **{"All Hail King Jesus": ("C", ["Intro","Verse 1","Verse 2","Pre Chorus","Chorus","Turnaround","Verse 3","Pre Chorus","Chorus","Refrain","Vamp","Chorus*","Ending"],
    [("Weekend", ["Intro","Verse 1","Verse 2","Pre Chorus","Chorus","Turnaround","Verse 3","Pre Chorus 2nd","Chorus 2nd","Refrain","Chorus 3rd","Ending"])])})
# Sam's Amazing!: "another turnaround" was taken for the other song in the service
ANOTHER = {
 "Amazing!": ("C", ["Intro","Verse 1","Chorus","Turnaround","Refrain 1","Bridge","Ending"], [("Weekend", ["Intro","Verse 1","Chorus","Turnaround","Refrain 1","Bridge","Ending"])]),
 "Another One Like You": ("D", ["Intro","Verse 1","Chorus","Refrain","Ending"], []),
}
STEMS = {"Click": None, "Guide": None, "Drums": 0.0, "Bass": 0.1, "Piano": 0.35, "EG 1": 0.3, "EG 2": 0.3, "Keys": 0.5, "Pad": 1, "BGVs": 0.5}
def place(secs, said):
    """"Chorus 2nd" as the Arrangements tab saves it: the name, and which place in the recording's own list."""
    m = re.fullmatch(r"(.+) (\d)(?:nd|rd|th)", said)
    name, k = (m.group(1), int(m.group(2))) if m else (said, 1)
    at = [i for i, s in enumerate(secs) if s.rstrip("*") == name][k-1]
    return {"name": name, "audio": at+1} if m else name            # +1: the count-in comes first
def build(root: Path, intro=False):
    os.environ["HOME"] = str(root/"home"); (root/"home").mkdir(parents=True)
    from test_full_service import _tracks_folder, _write_set
    from bridgework import song_import as si, libcache, songcache
    libcache._mem = None; songcache._facts = None
    tr = _tracks_folder(root/"Tracks")
    songs = ANOTHER if intro == "another" else LIKE_SAMS if intro == "sams" else VERSE3 if intro == "v3" else INTRO if intro else SONGS
    for title,(key,secs,arrs) in songs.items():
        f = tr/"Library"/f"{title}-The Examples-{key}-120.00bpm"; (f/"MultiTracks").mkdir(parents=True)
        marks=[("Count Off",0)]; down=[]
        for i,s in enumerate(secs):
            b=4+16*i; marks.append((s.rstrip("*"),b))
            if s.endswith("*"): down.append((b,b+16))
        end=4+16*len(secs); marks.append(("",end))
        for name,d in STEMS.items():
            lv=lambda beat: 0 if beat<4 else 20000*(d if d is not None and any(a<=beat<b for a,b in down) else 1)
            with wave.open(str(f/"MultiTracks"/f"{name}.wav"),"wb") as w:
                w.setnchannels(1); w.setsampwidth(2); w.setframerate(1000)
                w.writeframes(array.array("h",[int(lv(i/500))*(1 if i%2 else -1) for i in range(end*500)]).tobytes())
        _write_set(f/"MultiTrack.als","".join(f'<AudioTrack Id="{i}"><Name><EffectiveName Value="{s}" /></Name><Color Value="3" /><RelativePath Value="MultiTracks/{s}.wav" /></AudioTrack>' for i,s in enumerate(STEMS,1)),120,marks)
        si.save_settings(f,{"arrangements":[{"name":n,"sequence":[place(secs,x) for x in q]} for n,q in arrs]})
    songs_ = songs
    def plan(kind,n,songs,plays={}):
        d=days(n); p=tr/"Services"/kind/f"{d} {kind} - Example"; p.mkdir(parents=True)
        (p/"service.json").write_text(json.dumps({"plan":{"id":f"made-up {kind} {d}","local":True,"service_type":kind,"title":"","date":d,"dates":""},
          "plan_items":[{"id":i,"position":k,"kind":"song","title":t,"key":y} for k,(i,t,y) in enumerate(songs,1)],
          **({"songs":{i:{"arrangement":{"name":n,"sequence":[place(songs_[t][1],x) for x in q],"library":True}} for i,(t,n,q) in plays.items()}} if plays else {})}))
    if intro == "another":
        A="Amazing!"
        plan("Sunday",SUN,[("101",A,"C"),("102","Another One Like You","D")],{"101":(A,*songs[A][2][0])})
        return tr
    if intro:
        A,L="All Hail King Jesus","Lord Almighty"
        plan("Sunday",SUN,[("101",L,"D"),("102",A,"C")],{"101":(L,*songs[L][2][0]),"102":(A,*songs[A][2][0])})
        return tr
    H,S,G=("All Hail King Jesus","C"),("I Speak Jesus","E"),("Goodness Of God","G")
    plan("Sunday",SUN,[("101",*G),("102",*S),("103",*H)])
    plan("Youth",WED,[("201",*H),("202",*G)])
    plan("Sunday",SUN+7,[("301",*S),("302",*G),("303",*H)])
    return tr
