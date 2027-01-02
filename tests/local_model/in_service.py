"""Requests about a service besides a song's sections (bridgework/in_service.py), written before its commands were first tried
on a model. rows: what the change says it would be, {label: how its new value starts}, in any order. ask: words in the
question Bridgework asks. place: a word in where the chat says something is done."""
from cases import S1, Y, H, S, G
GS,SH=f"{G} → {S}",f"{S} → {H}"
SERVICE=[
 dict(id="sv1",say0="put goodness of god in A this week",song=G,rows={"Key":"A"}),
 dict(id="sv2",say0="take i speak jesus down a half step",song=S,rows={"Key":"Eb"}),
 dict(id="sv3",say0="all hail is too high for sarah",song=H,ask="key"),
 dict(id="sv4",say0="goodness of god feels a little rushed, do it at 116",song=G,rows={"Tempo":"116"}),
 dict(id="sv5",say0="slow all hail down by 4 bpm",song=H,rows={"Tempo":"116"}),
 dict(id="sv6",say0="i speak jesus in F and 124 bpm",song=S,rows={"Key":"F","Tempo":"124"}),
 dict(id="sv7",say0="slow down into the last chorus of goodness of god",song=G,ask="slower"),
 dict(id="sv8",say0="loop the instrumental on all hail so the pastor can talk",song=H,rows={"Loops":"Instrumental"}),
 dict(id="sv9",say0="don't show the words on the last chorus of i speak jesus",song=S,rows={"Lyrics off in":"Chorus 3"}),
 dict(id="sv10",say0="make the gap between goodness of god and i speak jesus 4 bars",song=GS,rows={"Time between":"4 bars"}),
 dict(id="sv11",say0="there's too much time after i speak jesus, tighten it up",song=SH,ask="shorter"),
 dict(id="sv12",say0="stop after goodness of god so we can pray",song=GS,rows={"Playback":"pauses"}),
 dict(id="sv13",say0="put a pad between goodness of god and i speak jesus",song=GS,rows={"Pad":"in E"}),
 dict(id="sv14",say0="can we get pads between all the songs",song=None,rows={"Pad":"in "}),
 dict(id="sv15",say0="what keys are we in sunday",quiet=True,say=["goodness of god, key g","i speak jesus, key e"]),
 dict(id="sv16",say0="what still has to get done before sunday",quiet=True,say=[("ready","can't","missing")]),
 dict(id="sv17",say0="how long are the songs in this service",quiet=True,say=["come to"]),
 dict(id="sv18",say0="open the service with a 2 minute call to worship",quiet=True,say=["no countdown"]),
 dict(id="sv19",say0="the lyrics on i speak jesus are coming up late, show them a beat earlier",song=S,rows={"Lyrics":"1 beat earlier"}),
 dict(id="sv20",say0="leave i speak jesus out of the set this week",quiet=True,say=["delete item"]),
 dict(id="sv21",say0="export rehearsal tracks for goodness of god",quiet=True,say=["rehearsal tracks for goodness"],run={"what":"song","parts":[],"kinds":None,"format":""}),
 dict(id="sv22",say0="fix a typo in the lyrics of all hail",quiet=True,say=["can't do that"],place="lyric"),
 dict(id="sv23",say0="build the live set",quiet=True,say=["builds the live set"],run={"what":"build"}),
 dict(id="sv24",say0="for youth, do all hail in D",song=H,rows={"Key":"D"},service=Y),
 dict(id="sv26",say0="ok we're good, make the ableton file for sunday",quiet=True,say=["builds the live set"],run={"what":"build"}),
 dict(id="sv27",say0="practice tracks for the whole set please",quiet=True,say=["the whole set"],run={"what":"set","parts":[],"songs":[]}),
 dict(id="sv28",say0="can you make mp3s of goodness of god for the drummer and the bass player, no click",quiet=True,say=["rehearsal tracks for goodness"],run={"what":"song","parts":["Drums","Bass"],"format":"mp3","leave_out":["click"]}),
 dict(id="sv29",say0="export the stems for goodness of god",quiet=True,say=["can't do that"],place="stem"),
 dict(id="sv30",say0="i need something the singers can practice all hail with",quiet=True,say=[("rehearsal tracks for","no singer","no vocal")]),
 dict(id="sv31",say0="rehearsal tracks for goodness of god in A",quiet=True,say=["rehearsal tracks for goodness"],run={"what":"song","key":"A"}),
 dict(id="sv25",say0="how do i change the click sound",quiet=True,say=["can't do that"],place="click"),
]
