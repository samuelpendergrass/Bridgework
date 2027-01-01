from world import SUN, WED, days
S1,S2,Y=f"Sunday/{days(SUN)}",f"Sunday/{days(SUN+7)}",f"Youth/{days(WED)}"
H,S,G="All Hail King Jesus","I Speak Jesus","Goodness Of God"
# id, words, expected: song, sections (any of), use=(service, item) or None, stop, existing arrangement; say = words the answer needs; quiet = nothing may be saved
C=[
 dict(id="tag",say0="i want to tag all hail king jesus this week after i speak jesus, build me an arrangement starting from ch2, going through the bridge and ending with a down ch",song=H,secs=[[4,5,6,7,8,9]],use=(S1,"103")),
 dict(id="drop-v2",say0="for goodness of god this sunday drop verse 2",song=G,secs=[[1,2,3,5,6,7,8,9,10]],use=(S1,"101")),
 dict(id="from-down",say0="make goodness of god this week just start at the down chorus after the bridge and go out from there",song=G,secs=[[8,9,10]],use=(S1,"101")),
 dict(id="double-br",say0="i speak jesus this sunday, can we do the bridge twice",song=S,secs=[[1,2,3,4,5,6,6,7,8]],use=(S1,"102")),
 dict(id="name-it",say0="make a version of i speak jesus thats just the bridge into the last chorus and the ending, call it Response. dont put it in a service yet",song=S,secs=[[6,7,8]],name="response",use=None),
 dict(id="next-week",say0="next week do goodness of god with no bridge",song=G,secs=[[1,2,3,4,5,8,9,10]],use=(S2,"302")),
 dict(id="typo",say0="all hail sunday but cut the instramental",song=H,secs=[[1,2,3,4,6,7,8,9]],use=(S1,"103")),
 dict(id="use-short",say0="use the short version of all hail this sunday",arr="short",use=(S1,"103")),
 dict(id="youth-short",say0="for youth do the short all hail",arr="short",use=(Y,"201")),
 dict(id="stop",say0="sunday use short for all hail and stop before it so the pastor can talk",arr="short",use=(S1,"103"),stop=True),
 dict(id="what-before",say0="what comes right before all hail this sunday?",quiet=True,say=["i speak jesus"]),
 dict(id="which-down",say0="which chorus in goodness of god is the quiet one?",quiet=True,say=[("third","3rd","after the bridge","chorus 3","following the bridge","8")]),
 dict(id="cant-move",say0="move all hail to the top of sunday",quiet=True,say=[("planning center","can't","cannot","unable","not able")]),
]
# a second round, written without looking at how the first went
N=[
 dict(id="n-from-v2",say0="can we start i speak jesus at v2 this weekend and just play it out",song=S,secs=[[4,5,6,7,8]],use=(S1,"102")),
 dict(id="n-chop-end",say0="goodness of god sunday, stop after ch2, we're going right into prayer",song=G,secs=[[1,2,3,4,5]],use=(S1,"101")),
 dict(id="n-no-intro",say0="lose the intro on goodness for sunday but keep everything else",song=G,secs=[[2,3,4,5,6,7,8,9,10]],use=(S1,"101")),
 dict(id="n-tag-end",say0="tag i speak jesus from the bridge, then hit the bridge again, last chorus and out. call it Altar, for sunday",song=S,secs=[[6,6,7,8]],name="altar",use=(S1,"102")),
 dict(id="n-youth-v2",say0="youth wants goodness of god without v2 and ch2",song=G,secs=[[1,2,3,6,7,8,9,10]],use=(Y,"202")),
 dict(id="n-ch-twice",say0="all hail on sunday, double the first chorus",song=H,secs=[[1,2,2,3,4,5,6,7,8,9]],use=(S1,"103")),
 dict(id="n-existing",say0="put goodness of god on the no intro version next sunday",arr="no intro",use=(S2,"302")),
 dict(id="n-delete",say0="delete the short arrangement from all hail",quiet=True,say=[("can't","cannot","unable","not able","no action","song editor","isn't something","don't have")]),
 dict(id="n-key",say0="what key is i speak jesus in sunday",quiet=True,say=[" e"]),
 dict(id="n-one-br",say0="all hail this sunday only needs one bridge",song=H,secs=[[1,2,3,4,5,6,8,9],[1,2,3,4,5,7,8,9]],use=(S1,"103")),
]

# a third round
F=[
 dict(id="f1",say0="gonna come back to all hail after the message, just from the instrumental out",song=H,secs=[[5,6,7,8,9]],use=(S1,"103")),
 dict(id="f2",say0="i speak jesus: v1 ch1 bridge ch3 ending",song=S,secs=[[2,3,6,7,8]],use=(S1,"102")),
 dict(id="f3",say0="goodness of god is too long, take out ch3 and ch4",song=G,secs=[[1,2,3,4,5,6,7,10]],use=(S1,"101")),
 dict(id="f4",say0="youth on wednesday, all hail without the inst and only the first bridge",song=H,secs=[[1,2,3,4,6,8,9]],use=(Y,"201")),
 dict(id="f5",say0="next sunday i speak jesus no intro",song=S,secs=[[2,3,4,5,6,7,8]],use=(S2,"301")),
 dict(id="f6",say0="end i speak jesus on the bridge this week, no last chorus or ending",song=S,secs=[[1,2,3,4,5,6]],use=(S1,"102")),
 dict(id="f7",say0="use no intro for goodness of god this sunday",arr="no intro",use=(S1,"101")),
 dict(id="f8",say0="turn the drums off on all hail",song=H,off=["Drums"],down=[]),
 dict(id="f9",say0="which songs are we doing for youth?",quiet=True,say=["all hail","goodness"]),
 dict(id="f10",say0="all hail, repeat the last chorus before the ending",song=H,secs=[[1,2,3,4,5,6,7,8,8,9]],use=(S1,"103")),
]

# when a song was last played: past=(title, person or None) is what last_played has to be asked
L=[
 dict(id="l1",say0="what key did robin sing all hail in last time?",past=(H,"robin")),
 dict(id="l2",say0="when did we last do goodness of god",past=(G,None)),
 dict(id="l3",say0="what key do we usually do i speak jesus in with marcus?",past=(S,"marcus")),
 dict(id="l4",say0="who led all hail king jesus last time",past=(H,None)),
 dict(id="l5",say0="all hail again this week, but leave the last chorus off",song=H,secs=[[1,2,3,4,5,6,7,9]],use=(S1,"103")),
]
# follow-ups, where the song and the person are only in what was said before. told is what Bridgework answered with
D="Robin last led All Hail King Jesus on Sunday, November 8. Before that, on Sunday, September 20."
U=[
 dict(id="u1",before=["when did robin last sing all hail"],told=D,say0="what key did robin sing it in?",past=(H,"robin")),
 dict(id="u2",before=["when did robin last sing all hail"],told=D,say0="what key was it in",past=(H,"robin")),
 dict(id="u3",before=["when did robin last sing all hail"],told=D,say0="what about goodness of god?",past=(G,"robin")),
 dict(id="u4",before=["when did we last do goodness of god"],told="You last played Goodness Of God on Sunday, November 15.",say0="and who led it?",past=(G,None)),
 dict(id="u5",before=["drop v2 from all hail this sunday"],say0="lose the instrumental too",song=H,secs=[[1,2,4,6,7,8,9]],use=(S1,"103")),
 dict(id="u6",before=["what comes right before all hail this sunday?"],say0="skip the intro on that one",song=S,secs=[[2,3,4,5,6,7,8]],use=(S1,"102")),
]
# changing the arrangement just made, before or after Apply. words: {block: the section its lyrics are from}
T=dict(intro="v3",before=["use the turnaround as the intro to all hail king jesus with verse 2 dynamics"],song=H,use=(S1,"102"))
V=dict(T,say0="use verse 3 dynamics for verse 1 and verse 2",secs=[[6,7,3,7,5,9,10,11]],words={1:2,3:4})
E=[
 dict(V,id="e1"),
 dict(V,id="e2",apply=True),
 dict(T,id="e3",apply=True,say0="actually use verse 3 dynamics for verse 1",secs=[[6,7,3,4,5,9,10,11]],words={1:2}),
 dict(T,id="e4",apply=True,say0="now take the bridge out",secs=[[6,4,3,4,5,10,11]],words={1:2}),
 dict(T,id="e5",apply=True,say0="use the down chorus for the intro instead",secs=[[10,4,3,4,5,9,10,11],[10,2,3,4,5,9,10,11]]),
]
# a song with leftovers: the service plays an arrangement the chat got wrong earlier (bad: its sections), and the chat is new.
# "A version" is a new arrangement (new=True), made from the one before the chat's, and a turnaround that opens it is its intro
R=dict(intro="sams",song=H,use=(S1,"102"),bad=[6,2,3,7,8,9,10,12,13])
K=[
 dict(R,id="k1",say0="build a version of all hail king jesus with a big intro",pick="Chorus 1",secs=[[5,2,3,4,5,6,7,8,9,10,12,13]],new=True),
 dict(R,id="k2",say0="make a new version of all hail king jesus with the turnaround as the intro",secs=[[6,2,3,4,5,6,7,8,9,10,12,13]],new=True),
 dict(R,id="k3",bad=None,say0="build a version of all hail king jesus with a big intro",pick="Chorus 1",secs=[[5,2,3,4,5,6,7,8,9,10,12,13]],new=True),
 dict(R,id="k4",bad=None,say0="use the turnaround as the intro to all hail king jesus",secs=[[6,2,3,4,5,6,7,8,9,10,12,13]],new=True),
 dict(R,id="k5",bad=None,before=["use the turnaround as the intro to all hail king jesus with verse 2 dynamics"],apply=True,
      say0="use verse 3 dynamics for verse 1 and verse 2",secs=[[6,7,7,4,5,6,7,8,9,10,12,13]],words={1:2,2:3}),
]
# every way of asking for another intro asks which section, unless one is named, and then about the verses after it.
# {intro} is where the chat box turned "intro" into a label of the song's own Intro; the same words are tried typed too
ASK=dict(intro="sams",song=H,use=(S1,"102"),pick="Chorus 2",secs=[[9,2,3,4,5,6,7,8,9,10,12,13]],asks=["intro use","dynamics"])
Q=[dict(ASK,id=f"q{n}{x}",say0=t if x=="b" else t.replace("{intro}","intro")) for n,t in enumerate([
 "build a version of all hail king jesus with a big {intro}",
 "all hail king jesus with a big {intro}",
 "i want a bigger {intro} on all hail king jesus",
 "make all hail king jesus start with a big {intro}",
 "give all hail king jesus a huge {intro}",
 "let's do a new {intro} for all hail king jesus",
 "alternate {intro} on all hail king jesus",
 "can we try a full band {intro} for all hail king jesus",
 "all hail king jesus needs a better {intro}"],1) for x in "ab"]
Q+=[dict(ASK,id="q10",say0="build a version of all hail king jesus with a big {intro} from the turnaround",pick=None,secs=[[6,2,3,4,5,6,7,8,9,10,12,13]],asks=["dynamics"])]
# a song as a tag: from one section through the rest of it, asking which section unless it's said
AS=dict(intro="sams",song=H,use=(S1,"102"))
TAG=[
 dict(AS,id="t1",say0="use all hail king jesus as a tag",pick="Refrain",secs=[[10,12,13],[10,11,12,13]],asks=[""]),
 dict(AS,id="t2",say0="tag all hail king jesus after lord almighty",pick="Refrain",secs=[[10,12,13],[10,11,12,13]],asks=[""]),
 dict(AS,id="t3",say0="tag all hail king jesus starting at the last chorus",secs=[[12,13]],asks=[]),
 dict(AS,id="t4",say0="all hail king jesus is just a tag this week, from chorus 2",secs=[[9,10,12,13],[9,10,11,12,13]],asks=[]),
 dict(AS,id="t5",say0="go from lord almighty into a tag of all hail king jesus, start at the vamp",secs=[[11,12,13]],asks=[]),
]
# a shorter song: what to leave out is asked, unless it's said. shorter: some of what it plays, in order, with its ending
SHORT=[
 dict(AS,id="s1",say0="make all hail king jesus shorter",shorter=True,asks=[""]),
 dict(AS,id="s2",say0="we only have time for 3 minutes of all hail king jesus, cut it down",shorter=True,asks=[""]),
 dict(AS,id="s3",say0="shorten all hail king jesus, drop verse 3 and the second chorus",secs=[[1,2,3,4,5,6,8,10,12,13]],asks=[]),
 dict(AS,id="s4",say0="i need a shorter version of all hail king jesus, no turnaround and no verse 3",secs=[[1,2,3,4,5,8,9,10,12,13]],asks=[]),
 dict(AS,id="s5",say0="make all hail king jesus shorter by going from the first chorus straight to the refrain",secs=[[1,2,3,4,5,10,12,13]],asks=[]),
]
# which of these could be a change to the weekend's own arrangement or a new one is asked; "a version" is always new
for c in K+Q: c["where"]=c["id"] in ("k4","k5") or c["id"][0]=="q" and c["id"] not in ("q1a","q1b","q10")
Q+=[dict(ASK,id="q11",say0="all hail king jesus with a big intro",edit=True,where=True)]
# a section made instrumental, on its own music or another's, and a section added: changes to the weekend's own arrangement.
# picks: the buttons pressed, in order. block: (its place, what it has to have)
LA2=dict(intro=True,use=(S1,"101"),song="Lord Almighty",edit=True,where=False); AH3=dict(intro="v3",song=H,use=(S1,"102"),edit=True,where=False)
OFF=dict(lyrics=-1,vocals=False); TA=dict(OFF,name="Turnaround")
INST=[
 dict(LA2,id="x1",say0="make the first bridge in lord almighty an instrumental",picks=["Its own music"],secs=[[1,2,3,5,6,7,9,10]],block=(4,OFF),asks=["own music"]),
 dict(LA2,id="x2",say0="make the first bridge in lord almighty an instrumental",picks=["Another section’s audio","Chorus 2"],secs=[[1,2,3,5,5,7,9,10]],block=(4,OFF),asks=["own music","Whose audio"]),
 dict(LA2,id="x3",say0="turn the first bridge in lord almighty into an instrumental, just lose the vocals",picks=[],secs=[[1,2,3,5,6,7,9,10]],block=(4,OFF),asks=[]),
 dict(AS,id="x4",say0="make verse 3 in all hail king jesus instrumental with the turnaround's music",edit=True,where=False,picks=[],secs=[[1,2,3,4,5,6,6,8,9,10,12,13]],block=(6,OFF),asks=[]),
 dict(LA2,id="x5",say0="can the first bridge of lord almighty be instrumental this week",where=True,picks=["Its own music"],secs=[[1,2,3,5,6,7,9,10]],block=(4,OFF),asks=["own music"]),
]
ADD=[
 dict(AH3,id="y1",say0="add a turnaround after chorus 2 in all hail king jesus",picks=["Turnaround","All 4 bars"],secs=[[1,2,3,4,5,6,9,10,11]],block=(5,TA),asks=["Which section","some of its bars"]),
 dict(AH3,id="y2",say0="add a turnaround after chorus 2 in all hail king jesus",picks=["Bridge","The first 2 bars"],secs=[[1,2,3,4,5,9,9,10,11]],block=(5,dict(TA,bars=2)),asks=["Which section","some of its bars"]),
 dict(AH3,id="y3",say0="add a turnaround after chorus 2 in all hail king jesus using the first 2 bars of the bridge",picks=[],secs=[[1,2,3,4,5,9,9,10,11]],block=(5,dict(TA,bars=2)),asks=[]),
 dict(AH3,id="y4",say0="put a 2 bar turnaround between the second chorus and the bridge on all hail king jesus",picks=["Turnaround","The last 2 bars"],secs=[[1,2,3,4,5,6,9,10,11]],block=(5,dict(TA,bars=2)),asks=["Which section","Which 2 bars"]),
 dict(AH3,id="y5",say0="we need a breakdown after the bridge in all hail king jesus",picks=["Turnaround","All 4 bars"],secs=[[1,2,3,4,5,9,6,10,11]],block=(6,dict(OFF,name="Breakdown")),asks=["Which section","some of its bars"]),
]
# mixes: off is every track that should be off, down the ones that should be quieter. before is what was said earlier
M=[
 dict(id="m1",say0="create a new mix for all hail king jesus",song=H,off=[],down=[]),
 dict(id="m2",say0="make a mix of goodness of god without the electrics and the pad quieter",song=G,off=["EG 1","EG 2"],down=["Pad"]),
 dict(id="m3",before=["make a mix of i speak jesus with no drums"],say0="turn the keys off too",song=S,off=["Drums","Keys"],down=[]),
 dict(id="m4",say0="export the rehearsal tracks for sunday",quiet=True,say=[("can't","cannot","unable","not able")]),
 dict(id="m5",say0="acoustic version of all hail, just piano and bgvs",song=H,off=["Drums","Bass","EG 1","EG 2","Keys","Pad"],down=[]),
]
# two Qwen got wrong for Sam: start from what the weekend plan plays, and change only the intro
W=[
 dict(id="w1",intro=True,say0="add a down chorus intro to the beginning of lord almighty",song="Lord Almighty",secs=[[8,2,3,5,6,7,9,10]],use=(S1,"101")),
 dict(id="w2",intro=True,say0="use the turnaround as the intro to all hail king jesus",song=H,secs=[[4,2,3,5,6,8,9,10]],use=(S1,"102")),
 dict(id="w3",intro=True,say0="skip the bridge on all hail king jesus this weekend",song=H,secs=[[1,2,3,5,6,9,10]],use=(S1,"102")),
]
# These, w1 and w2 are answered by alt_intro.py, so they don't measure the model. More ways of asking for another intro: the rest of what the weekend plays has to follow it
AH=dict(intro=True,song=H,use=(S1,"102")); LA=dict(intro=True,song="Lord Almighty",use=(S1,"101"))
I=[
 dict(AH,id="i1",say0="start all hail king jesus with the turnaround",secs=[[4,2,3,5,6,8,9,10]]),
 dict(AH,id="i2",say0="i want an alternate intro for all hail king jesus, use the bridge",secs=[[8,2,3,5,6,8,9,10]]),
 dict(LA,id="i3",say0="can we do lord almighty with the bridge chords as the intro this weekend",secs=[[6,2,3,5,6,7,9,10],[6,7,2,3,5,6,7,9,10]]),
 dict(AH,id="i4",say0="for sunday open all hail king jesus with the down chorus instead of the regular intro",secs=[[9,2,3,5,6,8,9,10]]),
 dict(LA,id="i5",say0="make an alternate version of lord almighty that starts with the down chorus then goes into verse 1",secs=[[8,2,3,5,6,7,9,10]]),
 dict(AH,id="i6",say0="new intro for all hail king jesus from the instrumental, then the song like normal",secs=[[7,2,3,5,6,8,9,10]]),
 dict(LA,id="i7",say0="lord almighty, intro with chorus chords",secs=[[3,2,3,5,6,7,9,10],[8,2,3,5,6,7,9,10]]),
 dict(AH,id="i8",say0="come in on the turnaround for all hail king jesus and then verse 1",secs=[[4,2,3,5,6,8,9,10]]),
] + [dict(AH,intro="v3",id=f"v{n}",say0=t,secs=[[6,2,3,4,5,9,10,11]]) for n,t in enumerate([
 "use the turnaround as the intro to all hail king jesus",
 "start all hail king jesus with the turnaround",
 "all hail king jesus, start from the turnaround then go to verse 1",
 "can you make the turnaround the intro on all hail king jesus",
 "i want to start all hail king jesus on the turnaround instead of the intro"],1)]
for c in C+N+F: c.setdefault("song",{"n-existing":G,"f7":G}.get(c["id"],H))
# the open song settles which one it is, not a word that starts another's title (fixed in PR 367)
OPEN=[dict(id="z1",intro="another",open="Amazing!",song="Amazing!",say0="add another turnaround after refrain 1",edit=True,where=False,use=(S1,"101"),
      picks=["Turnaround","All 4 bars"],secs=[[1,2,3,4,5,4,6,7]],block=(5,TA),asks=["Which section","some of its bars"])]
ALL=C+N+F+L+M+W+I+U+E+K+Q+TAG+SHORT+INST+ADD+OPEN
