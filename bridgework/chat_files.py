"""The files the chat can start making (commands.py): a service's Live set, and rehearsal tracks for one song or a whole set.

Nothing is made here. Both are made by the page, which mixes the songs itself, so a command answers with a `run`: what would be
made, in words, and what the page fills in when the button on it is pressed. The page then does what its own Build Live set and
Export buttons do, in the same windows (chRun in chat_page.js).
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import List, Optional, Tuple

from . import actions, chat, custom_tracks, rehearsal, service
from . import song_import as si
from .in_service import Ask, Say, Service, key_meant

SET = re.compile(r"\b(?:whole|entire|full|all|every|each)\b[^,.]{0,12}\b(?:set|setlist|service|songs?)\b|\b(?:the|this|our|\w+['’]s|youth|next week) (?:set|setlist|set list|service)\b"
                 r"|\b(?:for|this) (?:this )?(?:weekend|week|\w+day)\b|\bsongs\b|\beverything\b", re.I)
OTHER = re.compile(r"\b(stems?|lyrics?|propresenter|slides?|reference|full band|aiff?)\b", re.I)
TRACKS = re.compile(r"\b(rehears\w*|practi[cs]e\w*|parts?|tracks?|mp3s?|m4as?|focus)\b", re.I)
FOCUS = re.compile(r"\bfocus|\bisolat|\bsolo|\bup front\b|\bloud", re.I)
WITHOUT = re.compile(r"\b(?:only|just)\b[^,.]{0,20}\bpractice\b|\bpractice (?:\w+ )?only\b|\bminus|\bwithout (?:the|their|my|his|her) (?:part|own)|\bplay along\b", re.I)
VOICES = re.compile(r"vocal|soprano|alto|tenor|voice", re.I)
LEAVE = ("click", "guide", "pads")
_list = lambda x: chat._and([str(y) for y in x])


def build_set(S: Service, text: str) -> Tuple[dict, None]:
    """The service's Live set, as its Build Live set button makes it."""
    called, songs = actions._say(S.svc), [r for r in S.items if r["song"]]
    if not songs:
        raise Say(f"{called} has no songs, so there’s no Live set to build.")
    gone = [r["title"] for r in songs if r.get("error")]
    if gone:
        return {"text": f"The Live set for {called} can’t be built yet. {_list(gone)} {'isn’t' if len(gone) == 1 else 'aren’t'} in the Library, or a version has to be picked.", "place": "build the live set"}, None
    built = (S.root / "Services" / S.svc["folder"] / S.P["file"]).exists()
    todo = [r["title"] for r in S.items if r.get("checks")]
    facts = [f"{len(songs)} song{'' if len(songs) == 1 else 's'}: {_list(r['title'] for r in songs)}", "The ProPresenter playlist is written with it."]
    if built:
        facts.append("The set that’s there now is kept in the service’s History folder.")
    if todo:
        facts.append(f"Worth a look first: {_list(todo) if len(todo) < 3 else str(len(todo)) + ' items'}. Ask “what’s left to do?” to hear why.")
    alone = [t for _, t in chat.songs_in(text, [r["title"] for r in songs])]
    if len(alone) == 1:
        facts.append(f"It’s the whole service. {alone[0]} on its own is Save & build in the Song editor.")
    return _run(f"This builds the Live set for {called}.", what="build", title="Live set", name=actions._say(S.svc), button="Build Live set", facts=facts, st=S.svc["service_type_id"], plan=S.svc["plan_id"]), None


def _run(text: str, **run) -> dict:
    return {"text": text, "run": run}


def parts_of(root: Path, folder: Path) -> List[str]:
    """The rehearsal parts a song's tracks are tagged as, its own tracks too."""
    s, cur = actions._read(folder), si.load_settings(folder)
    found = {rehearsal.stem_part(x.name, cur.get("rehearsal")) for x in s.stems if not re.search(r"click|guide|reference", x.name, re.I)}
    found |= {rehearsal.custom_part(t) for t in custom_tracks.load(folder)["tracks"] if t["role"] != "reference"}
    return [p for p in rehearsal.PARTS if p in found]


def parts_meant(words: List[str], have: List[str]) -> Tuple[List[str], List[str]]:
    """(the parts someone means by "electrics" or "the vocals", the words that mean none of them)."""
    out, missed = [], []
    for w in words:
        w = re.sub(r"^(the|my|our)\s+", "", str(w).strip(), flags=re.I)
        one = re.sub(r"(?<=[^s])s$", "", w.lower())
        hit = [p for p in have if p.lower() in (w.lower(), one)]
        if not hit and re.fullmatch(r"(vocal|voice|singer|vox|bgv|(background|backing) (vocal|singer))", one):
            hit = [p for p in have if VOICES.search(p) and not (re.match(r"bgv|back", one) and re.search(r"lead", p, re.I))]
        if not hit and one == "guitar":
            hit = [p for p in have if re.search(r"acoustic|electric|guitar", p, re.I) and not re.search(r"bass", p, re.I)]
        if not hit:
            hit = [p for p in have if p == rehearsal.auto_part({"key": "piano", "keyboard": "piano"}.get(one, one))]
        out += hit
        if not hit:
            missed.append(w)
    return [p for p in have if p in out], missed


def rehearsal_tracks(root: Path, use: dict, text: str, song: str = "", parts: Optional[list] = None, files: str = "", format: str = "", leave_out: Optional[list] = None, key: str = "") -> Tuple[dict, None]:
    """Focus and practice files for the band: one song, as the service plays it, or every song in the service."""
    if OTHER.search(text) and not TRACKS.search(re.sub(r"\b(stem|lyric) tracks?\b", "", text)):
        return {"text": chat.CANT["other"], "place": "export rehearsal stems lyrics"}, None
    try:
        S: Optional[Service] = Service(root, dict(use, in_service=None))
    except ValueError:
        S = None
    mine = [r for r in S.items if r["song"]] if S else []
    named = [t for _, t in chat.songs_in(text, [r["title"] for r in mine])]
    only: List[dict] = []
    if song != "*" and not use.get("answering"):
        folder = song or use.get("song") or ""
        title = ""
        if folder:
            try:
                title = chat.song_sections(root, folder)["title"]
            except ValueError:
                if song:
                    raise
        said = bool(title and (chat.songs_in(text, [title]) or song and not chat.strayed(text, title)))
        if len(named) > 1:
            only, song = [r for r in mine if r["title"] in named], "*"
        elif said or title and re.search(r"\b(this|that|it|the) song\b|\bit\b", text, re.I) and not SET.search(re.sub(r"\b(this|that|the) song\b", "", text)):
            song = folder
        elif mine and SET.search(text) or not folder:
            song = "*"
        elif mine:
            raise Ask("Rehearsal tracks for which?", "song", [(title, folder), ("The whole set", "*")])
        else:
            song = folder
    if song == "*" and not mine:
        raise Say("Which song? Open it, or say its title. There’s no service with songs to do a whole set from." if S is None else f"{actions._say(S.svc)} has no songs to make rehearsal tracks of.")
    if isinstance(parts, str):
        parts = re.split(r"\s*(?:,|\band\b)\s*", parts)
    if isinstance(leave_out, str):
        leave_out = [leave_out]
    parts = [p for p in parts or [] if str(p).strip() and not re.fullmatch(r"(all|every|each|everyone|the band|band|everything)( parts?)?", str(p).strip(), re.I)]
    kinds = ["focus"] if files == "focus" and FOCUS.search(text) else ["practice"] if files == "practice" and WITHOUT.search(text) else None
    fmt = format if format in ("mp3", "m4a") and re.search(format + r"|\baac\b", text, re.I) else ""
    less = [x for x in LEAVE if any(x.rstrip("s") in str(y).lower() for y in leave_out or []) and re.search(rf"\b{x.rstrip('s')}", text, re.I)]
    whole = song == "*"
    if whole:
        rows = only or mine
        have = [p for p in rehearsal.PARTS if any(r.get("folder") and p in parts_of(root, root / "Library" / r["folder"]) for r in rows)]
        title, name = f"{len(only)} songs" if only else "The whole set", "rehearsal tracks"
        run = {"what": "set", "st": S.svc["service_type_id"], "plan": S.svc["plan_id"], "songs": [str(r["id"]) for r in only]}
        facts = [f"{_list(r['title'] for r in rows)}, one after another as the {chat._day(S.svc)} service plays them, each in its key there.", "Saved in the service’s Rehearsal folder. An earlier export there is written over."]
        left = [r["title"] for r in rows if r.get("error")]
        if left:
            facts.append(f"{_list(left)} {'isn’t' if len(left) == 1 else 'aren’t'} in the Library, so {'it’s' if len(left) == 1 else 'they’re'} left out.")
    else:
        got = chat.song_sections(root, song)
        folder = actions._song_folder(root, got["song"])
        have, title, name = parts_of(root, folder), got["title"], "rehearsal tracks"
        run, facts = _one(root, use, S, got, folder, key, text)
    if not have:
        raise Say(f"{'None of these songs has any' if whole else title + ' has no'} tracks tagged as a part yet, so there’s nothing to export. They’re tagged in the Song editor, under Stem Mix.")
    picked, missed = parts_meant(parts, have)
    if missed:
        raise Say(f"There’s no {chat._or(missed)} part {'in these songs' if whole else 'in ' + title}. {'They have' if whole else 'It has'}: {_list(have)}.")
    who = _list(picked) if picked else "the parts scheduled in Planning Center, or every part if no one is" if whole and not S.P.get("local") else "every part"
    facts.insert(0, f"{'A ' + kinds[0] + ' file' if kinds else 'A focus and a practice file'} for {who}.")
    if less:
        facts.append(f"Without the {_list(less)}.")
    if fmt:
        facts.append(f"As {fmt.upper()}.")
    run.update(parts=picked, kinds=kinds, format=fmt, leave_out=less, title=title, name=name, button="Export", facts=facts)
    return _run(f"This makes rehearsal tracks for {'the whole set' if whole and not only else _list(r['title'] for r in only) if only else title}.", **run), None


def _one(root: Path, use: dict, S: Optional[Service], got: dict, folder: Path, key: str, text: str) -> Tuple[dict, List[str]]:
    """One song: the arrangement, key and mix the service plays it with, or the arrangement that's open."""
    from . import app
    r = next((x for x in S.items if x.get("folder") == got["song"] and (not use.get("item") or str(x["id"]) == use["item"])), None) if S else None
    r = r or (next((x for x in S.items if x.get("folder") == got["song"]), None) if S else None)
    opened = chat._opened(root, use, got["song"])
    seq, called = opened if opened is not None else (list(r.get("sequence") or []), r["arrangement"] or "") if r else ([], "")
    saved = next((a for a in app.saved_arrangements(folder) if a["name"] == called and a["sequence"] == seq), None)
    own = str(got.get("key") or (r or {}).get("library_key") or "")
    to = str((r or {}).get("key") or own)
    if key and re.search(r"\bkey\b|\b(in|to) [A-G](b|#|♭|♯)?(?!\w)|\b(up|down|original|higher|lower|capo)\b", text, re.I):
        to = key_meant(key, to, own, str(((r or {}).get("pc") or {}).get("key") or ""))
    mix = ((S.P["state"].get("songs") or {}).get(str(r["id"])) or {}).get("mix") if r else None
    run = {"what": "song", "song": got["song"], "arrangement": called if seq else "", "sequence": None if saved or not seq else seq, "key": to, "mix": mix if isinstance(mix, str) else None}
    there = f", as the {chat._day(S.svc)} service plays it" if r and opened is None and to == str(r.get("key") or own) else ""
    facts = [(f"{called or 'Its own order'}" if seq else "The whole song") + (f" in {to}" if to else "") + there + ".", "Saved with the song, in its Rehearsal folder."]
    if own and to and service.transpose_steps(own, to) and not rehearsal.tool_status()["tools"]["rubberband"]:
        facts.append(f"It’s recorded in {own}. To change key, this Mac needs the transposer first, from Settings › Rehearsal.")
    return run, facts
