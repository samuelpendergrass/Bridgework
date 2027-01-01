"""Requests written before the command list's instructions were, to compare it with phrase matching (chat.py at PR 360) on
wordings neither was fixed against. Don't tune on these: when one goes wrong, add a new one like it to cases.py."""
from cases import S1, S2, Y, H, S, G
LORD="Lord Almighty"
SAMS=dict(intro="sams",song=H,use=(S1,"102")); V3=dict(intro="v3",song=H,use=(S1,"102")); LA=dict(intro=True,song=LORD,use=(S1,"101"))
OFF=dict(lyrics=-1,vocals=False); WHOLE=[1,2,3,4,5,6,7,8,9,10,12,13]; W3=[1,2,3,4,5,9,10,11]; BARS=["Turnaround","All 4 bars"]
FRESH=[
 # another intro: which section is asked unless it's said
 dict(SAMS,id="r1",kind="intro",say0="the top of all hail king jesus feels weak, can it come in with the full band",any=["Chorus 2"],asks=["intro use","dynamics"],secs=[[9,*WHOLE[1:]]]),
 dict(SAMS,id="r2",kind="intro",say0="i'd love all hail king jesus to kick off huge before verse 1",any=["Chorus 2"],asks=["intro use","dynamics"],secs=[[9,*WHOLE[1:]]]),
 dict(SAMS,id="r3",kind="intro",say0="swap whatever opens all hail king jesus for the refrain chords",any=[],secs=[[10,*WHOLE[1:]]]),
 dict(LA,id="r4",kind="intro",say0="have lord almighty open on the second bridge instead of what it has",any=[],secs=[[7,2,3,5,6,7,9,10]]),
 # one section's dynamics in others
 dict(V3,id="r5",kind="dynamics",say0="verse 1 should hit as hard as verse 3 on all hail king jesus",secs=[[1,7,3,4,5,9,10,11]],words={1:2}),
 dict(V3,id="r6",kind="dynamics",say0="give the first verse of all hail king jesus the same build verse 3 has",secs=[[1,7,3,4,5,9,10,11]],words={1:2}),
 dict(V3,id="r7",kind="dynamics",say0="all hail king jesus verses 1 and 2 feel thin, have the band play them how they play verse 3",secs=[[1,7,3,7,5,9,10,11]],words={1:2,3:4}),
 # tags: from a section to the end, asked unless it's said
 dict(SAMS,id="r8",kind="tag",say0="after lord almighty just go into the end of all hail king jesus, pick it up at the refrain",asks=[],secs=[[10,12,13],[10,11,12,13]],new=True),
 dict(SAMS,id="r9",kind="tag",say0="we're only tagging all hail king jesus, not doing the whole song",any=["Refrain"],asks=["start"],secs=[[10,12,13],[10,11,12,13]],new=True),
 dict(SAMS,id="r10",kind="tag",say0="hit just the tail of all hail king jesus, from the vamp on",asks=[],secs=[[11,12,13]],new=True),
 # shorter: what goes is asked unless it's said
 dict(SAMS,id="r11",kind="shorter",say0="all hail king jesus is running long this sunday, what can we do",shorter=True,asks=[""]),
 dict(SAMS,id="r12",kind="shorter",say0="all hail king jesus has to lose about a minute",shorter=True,asks=[""]),
 dict(SAMS,id="r13",kind="shorter",say0="we're short on time so lose the turnaround and verse 3 on all hail king jesus",asks=[],secs=[[1,2,3,4,5,8,9,10,12,13]]),
 # a section made instrumental
 dict(LA,id="r14",kind="instrumental",say0="let the band play the first bridge of lord almighty with nobody singing",any=["Its own music","Lyrics off too"],secs=[[1,2,3,5,6,7,9,10]],block=(4,OFF)),
 dict(LA,id="r15",kind="instrumental",say0="first bridge of lord almighty, band only please",any=["Its own music","Lyrics off too"],secs=[[1,2,3,5,6,7,9,10]],block=(4,OFF)),
 dict(LA,id="r16",kind="instrumental",say0="have the singers sit out the first bridge in lord almighty but keep the words up",any=[],secs=[[1,2,3,5,6,7,9,10]],block=(4,dict(vocals=False,lyrics=None))),
 dict(SAMS,id="r17",kind="instrumental",say0="verse 3 of all hail king jesus should just be music, put the turnaround's audio there",asks=[],secs=[[1,2,3,4,5,6,6,8,9,10,12,13]],block=(6,OFF)),
 # a section added: what it's made of and how much of it are asked unless they're said
 dict(V3,id="r18",kind="add",say0="can we get a turnaround in after chorus 2 of all hail king jesus",any=BARS,asks=["Which section","some of its bars"],secs=[[1,2,3,4,5,6,9,10,11]],block=(5,OFF)),
 dict(V3,id="r19",kind="add",say0="all hail king jesus needs a breather between chorus 2 and the bridge, just some music",any=BARS,asks=["Which section","some of its bars"],secs=[[1,2,3,4,5,6,9,10,11]],block=(5,OFF)),
 dict(V3,id="r20",kind="add",say0="i need two bars of just band following the second chorus of all hail king jesus, pull them from the front of the bridge",asks=[],secs=[[1,2,3,4,5,9,9,10,11]],block=(5,dict(OFF,bars=2))),
 dict(V3,id="r21",kind="add",say0="slide a little instrumental in before the bridge on all hail king jesus",any=BARS,asks=["Which section","some of its bars"],secs=[[1,2,3,4,5,6,9,10,11]],block=(5,OFF)),
 # some bars of one section in another
 dict(V3,id="r22",kind="bars",say0="lift the last two bars of verse 3 and drop them on the end of verse 2 in all hail king jesus",any=[],secs=[W3],swap=(3,dict(at=2,bars=2,audio=7,**{"from":2}))),
 dict(V3,id="r23",kind="bars",say0="all hail king jesus: first half of chorus 2 should be the bridge's first half",any=[],secs=[W3],swap=(4,dict(at=0,bars=2,audio=9,**{"from":0}))),
 # parts left out, repeated, a whole order
 dict(id="r24",kind="order",say0="all hail on sunday, i don't think we need the instrumental",song=H,secs=[[1,2,3,4,6,7,8,9]],use=(S1,"103")),
 dict(id="r25",kind="order",say0="we're gonna sing the bridge of i speak jesus a second time sunday",song=S,secs=[[1,2,3,4,5,6,6,7,8]],use=(S1,"102")),
 dict(id="r26",kind="order",say0="can goodness of god wrap up after the second bridge",song=G,secs=[[1,2,3,4,5,6,7]],use=(S1,"101")),
 dict(id="r27",kind="order",say0="goodness of god this week: v1, ch1, both bridges, last chorus, ending",song=G,secs=[[2,3,6,7,9,10]],use=(S1,"101")),
 dict(id="r28",kind="order",say0="next sunday jump into i speak jesus at the bridge and ride it out",song=S,secs=[[6,7,8]],use=(S2,"301")),
 dict(id="r29",kind="saved",say0="wednesday let's go back to the short all hail",song=H,arr="short",use=(Y,"201")),
 # mixes, the past, questions, and what the chat can't do
 dict(id="r30",kind="mix",say0="nobody's playing electric sunday so kill those on goodness of god",song=G,off=["EG 1","EG 2"],down=[]),
 dict(id="r31",kind="mix",say0="bgvs way down on i speak jesus",song=S,off=[],down=["BGVs"]),
 dict(id="r32",kind="past",say0="have we done goodness of god lately",past=(G,None)),
 dict(id="r33",kind="past",say0="when was marcus last on i speak jesus",past=(S,"marcus")),
 dict(id="r34",kind="ask",say0="what comes after i speak jesus this sunday",quiet=True,say=["all hail"]),
 dict(id="r35",kind="cant",say0="take all hail up a whole step",quiet=True,say=[("can't","cannot","unable","not able")]),
 dict(id="r36",kind="cant",say0="stick goodness of god at the end of the set instead",quiet=True,say=[("can't","cannot","unable","not able","planning center")]),
 # no single reading: something has to be asked, and nothing shown
 dict(SAMS,id="r37",kind="unsure",say0="make all hail king jesus bigger",question=True),
 dict(LA,id="r38",kind="unsure",say0="do something different with the bridge on lord almighty",question=True),
 dict(SAMS,id="r39",kind="unsure",say0="all hail king jesus, do the chorus one more time",question=True),
]
# A second round, written after the first was read and before the commands were changed for what it got wrong
AN=dict(intro="another",open="Amazing!",song="Amazing!",use=(S1,"101"))
SECOND=[
 dict(SAMS,id="g1",kind="intro",say0="let's walk in on the vamp for all hail king jesus and then everything else like we normally do it",any=[],secs=[[11,*WHOLE[1:]]]),
 dict(LA,id="g2",kind="intro",say0="don't like how lord almighty starts, use chorus 1's music up front",any=[],secs=[[3,2,3,5,6,7,9,10]]),
 dict(SAMS,id="g3",kind="intro",say0="all hail king jesus needs a more exciting opening",any=["Chorus 2"],asks=["intro use","dynamics"],secs=[[9,*WHOLE[1:]]]),
 dict(id="g4",kind="order",say0="i speak jesus this weekend, be done once we've sung the bridge",song=S,secs=[[1,2,3,4,5,6]],use=(S1,"102")),
 dict(id="g5",kind="order",say0="goodness of god should finish on chorus 2 sunday",song=G,secs=[[1,2,3,4,5]],use=(S1,"101")),
 dict(id="g6",kind="order",say0="pick up goodness of god from the second verse this sunday",song=G,secs=[[4,5,6,7,8,9,10]],use=(S1,"101")),
 dict(id="g7",kind="order",say0="we don't have time for verse 2 or the second chorus in i speak jesus",song=S,secs=[[1,2,3,6,7,8]],use=(S1,"102")),
 dict(id="g8",kind="order",say0="run the last chorus of i speak jesus two times through",song=S,secs=[[1,2,3,4,5,6,7,7,8]],use=(S1,"102")),
 dict(V3,id="g9",kind="dynamics",say0="bring verse 2 up to where verse 3 is on all hail king jesus",secs=[[1,2,3,7,5,9,10,11]],words={3:4}),
 dict(SAMS,id="g10",kind="tag",say0="all hail king jesus is only a quick tag out of lord almighty",any=["Refrain"],asks=["start"],secs=[[10,12,13],[10,11,12,13]],new=True),
 dict(SAMS,id="g11",kind="tag",say0="roll right into all hail king jesus at chorus 2 as a tag",asks=[],secs=[[9,10,12,13],[9,10,11,12,13]],new=True),
 dict(SAMS,id="g12",kind="shorter",say0="all hail king jesus is six minutes and we have four",shorter=True,asks=[""]),
 dict(LA,id="g13",kind="instrumental",say0="nobody sings over the first bridge in lord almighty, just players",any=["Its own music","Lyrics off too"],secs=[[1,2,3,5,6,7,9,10]],block=(4,OFF)),
 dict(SAMS,id="g14",kind="instrumental",say0="i want verse 3 of all hail king jesus to be an instrumental with chorus 1's tracks",asks=[],secs=[[1,2,3,4,5,6,5,8,9,10,12,13]],block=(6,OFF)),
 dict(V3,id="g15",kind="add",say0="give us four bars to breathe after the bridge in all hail king jesus",any=["Turnaround","All 4 bars"],secs=[[1,2,3,4,5,9,6,10,11]],block=(6,OFF)),
 dict(V3,id="g16",kind="add",say0="all hail king jesus should have a turnaround leading into the bridge",any=BARS,asks=["Which section","some of its bars"],secs=[[1,2,3,4,5,6,9,10,11]],block=(5,OFF)),
 dict(AN,id="g17",kind="add",say0="one more turnaround once we finish refrain 1",edit=True,any=BARS,asks=["Which section","some of its bars"],secs=[[1,2,3,4,5,4,6,7]],block=(5,OFF)),
 dict(AN,id="g18",kind="order",say0="take {refrain 1} out",edit=True,secs=[[1,2,3,4,6,7]]),
 dict(V3,id="g19",kind="bars",say0="all hail king jesus, have the last two bars of the bridge come from verse 3's ending two",any=[],secs=[W3],swap=(5,dict(at=2,bars=2,audio=7,**{"from":2}))),
 dict(id="g20",kind="saved",say0="switch goodness of god over to the no intro arrangement this week",song=G,arr="no intro",use=(S1,"101")),
 dict(id="g21",kind="saved",say0="short all hail on wednesday please",song=H,arr="short",use=(Y,"201")),
 dict(id="g22",kind="mix",say0="turn the pad down some on all hail",song=H,off=[],down=["Pad"]),
 dict(id="g23",kind="mix",say0="no drums or bass on i speak jesus",song=S,off=["Bass","Drums"],down=[]),
 dict(id="g24",kind="past",say0="did robin ever lead goodness of god",past=(G,"robin")),
 dict(id="g25",kind="ask",say0="what's the first song sunday",quiet=True,say=["goodness"]),
 dict(id="g26",kind="cant",say0="swap the order of all hail and goodness of god",quiet=True,say=[("can't","cannot","unable","not able","planning center")]),
 dict(SAMS,id="g27",kind="unsure",say0="make all hail king jesus feel different",question=True),
 dict(LA,id="g28",kind="unsure",say0="change the chorus in lord almighty",question=True),
]
