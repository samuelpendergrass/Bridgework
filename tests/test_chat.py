"""The chat (chat.py) with a stand-in for the model: what it's told, what it may do, and that only Apply saves."""
import datetime
import gzip
import json
import re
import shutil
import subprocess
import threading
import time
import urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from bridgework import actions, app, chat, commands, local_model, past, shared
from bridgework import planning_center as pc
from bridgework import song_import as si
from test_actions import _day, _plan, _state, root  # noqa: F401  (the library with Hail, whose last chorus is a down one)

HAIL = "Hail-The Examples-C-120.00bpm"


@pytest.fixture
def model(root, monkeypatch):  # noqa: F811
    """A program on this Mac that answers what it's told to, either way a real one does, and keeps what it was asked."""
    class Model:
        says, asked, paths, wait, ps = [], [], [], None, []
    m = Model()
    m.says, m.asked, m.paths = [], [], []

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, data, code=200):
            b = json.dumps(data).encode()
            self.send_response(code)
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)

        def do_GET(self):
            self._send({"/api/version": {"version": "1"}, "/v1/models": {"data": [{"id": "some-model"}]},
                        "/api/ps": {"models": [{"model": "gemma4:e4b-it-qat", "size": 7_000_000_000}]},
                        "/api/tags": {"models": [{"model": "gemma4:e4b-it-qat", "size": 6_123_000_000}, {"model": "mine:latest", "size": 5},
                                                 {"model": "big:cloud", "remote_host": "https://ollama.com"}]}}.get(self.path, {}))

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            m.asked.append(body)
            m.paths.append(self.path)
            if self.path == "/api/pull":
                self.send_response(200)
                self.end_headers()
                for x in m.says.pop(0):
                    self.wfile.write(json.dumps(x).encode() + b"\n")
                return
            if m.wait:
                m.wait.wait(10)
            says = m.says.pop(0)
            if isinstance(says, int):
                return self._send({"error": "model not found"}, says)
            text, calls = (says, []) if isinstance(says, str) else ("", [says])
            if self.path == "/api/chat":
                return self._send({"message": {"role": "assistant", "content": text, "tool_calls": [{"function": {"name": n, "arguments": a}} for n, a in calls]}})
            self._send({"choices": [{"message": {"content": text, "tool_calls": [
                {"id": "x1", "function": {"name": n, "arguments": json.dumps(a)}} for n, a in calls]}}]})
    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    m.address = f"http://127.0.0.1:{srv.server_address[1]}"
    monkeypatch.setattr(local_model, "OLLAMA", m.address)
    monkeypatch.setattr(local_model, "_tool", lambda name: None)          # never one that's really here
    monkeypatch.setattr(chat, "_SERVICE", {})
    monkeypatch.setattr(chat, "_SECTIONS", {})
    local_model.configure({"model": "gemma4:e4b-it-qat"})
    yield m
    srv.shutdown()
    srv.server_close()


def _say(c, text, context=None):
    c.send(text if isinstance(text, list) else [{"text": text}], context or {})
    return _wait(c)


def _wait(c):
    end = time.time() + 20
    while c.state()["busy"]:
        assert time.time() < end
        time.sleep(0.01)
    return c.state()["turns"][-1]


TAG = ("set_order", {"song": HAIL, "sections": [4, 5, 6, 7, 8], "name": "Tag"})


def test_a_change_is_shown_then_saved_by_apply_and_taken_back_by_undo(root, model):  # noqa: F811
    c = chat.Chat(root)
    before, settings = _state(root), si.load_settings(root / "Library" / HAIL)
    model.says = [TAG]
    t = _say(c, "tag hail after morning road, starting from ch2, through the bridge and ending with a down ch")
    told = model.asked[0]["messages"]
    assert '"ch2" is section 4 (Chorus 2).' in told[-1]["content"] and '"down ch" is section 7 (Chorus 3).' in told[-1]["content"]
    assert "7 Chorus 3 (down, no Drums)" in told[-1]["content"] and "8 Ending" in told[-1]["content"]
    assert {x["function"]["name"] for x in model.asked[0]["tools"]} == {"read_service", "read_song", *commands.BY, "propose_mix", "last_played", "cant_do"}      # nothing that saves
    assert model.asked[0]["options"]["num_ctx"] >= 8192 and model.asked[0]["think"] is False
    assert t["text"] == "That’s the song from Chorus 2 to its own ending, so nothing is moved or repeated."
    ch = t["change"]
    assert (ch["name"], ch["status"], ch["item"], ch["follows"]) == ("Tag", "new", "b", "Straight after Morning Road, no stop")
    assert [x[0] for x in ch["then"]] == ["Chorus 2", "Instrumental", "Bridge", "Chorus 3", "Ending"] and len(ch["now"]) == 8
    assert (ch["was_seconds"], ch["seconds"]) == (64, 40)
    assert _state(root) == before and si.load_settings(root / "Library" / HAIL) == settings       # nothing saved yet
    c.apply(t["id"])
    assert _state(root)["songs"]["b"]["arrangement"]["name"] == "Tag"
    assert [a["name"] for a in si.load_settings(root / "Library" / HAIL)["arrangements"]] == ["Short", "Tag"]
    with pytest.raises(ValueError, match="isn't waiting"):
        c.apply(t["id"])
    c.undo(t["id"])
    assert not (_state(root).get("songs") or {}).get("b", {}).get("arrangement")
    assert [a["name"] for a in si.load_settings(root / "Library" / HAIL)["arrangements"]] == ["Short"]
    assert c.state()["turns"][-1]["change"]["status"] == "undone"


def test_apply_works_beside_the_open_song_but_not_over_someone_else(root, model):  # noqa: F811
    c = chat.Chat(root)
    model.says = [TAG]
    t = _say(c, "do hail from ch2 on")
    locks = shared.Locks(root / "Library" / HAIL / si.OUTPUT_FOLDER)
    locks.acquire("this-page")
    with pytest.raises(ValueError, match="open in the Song editor"):
        c.apply(t["id"], "another-page")
    assert c.state()["turns"][-1]["change"]["status"] == "new"
    c.apply(t["id"], "this-page")
    assert locks.current()["session"] == "this-page"           # the editor still has its song
    c.undo(t["id"], "this-page")
    assert locks.current()["session"] == "this-page"


def test_it_is_all_saved_or_none_of_it(root, model, monkeypatch):  # noqa: F811
    c = chat.Chat(root)
    model.says = [TAG]
    t = _say(c, "do hail from ch2 on")
    def no(*a):
        raise ValueError("Someone saved this service just now")
    monkeypatch.setattr(actions, "use_arrangement", no)
    with pytest.raises(ValueError, match="just now"):
        c.apply(t["id"])
    assert [a["name"] for a in si.load_settings(root / "Library" / HAIL)["arrangements"]] == ["Short"]
    assert c.state()["turns"][-1]["change"]["status"] == "new"


def test_undo_leaves_what_was_changed_after_it(root, model):  # noqa: F811
    c = chat.Chat(root)
    model.says = [TAG]
    t = _say(c, "do hail from ch2 on")
    c.apply(t["id"])
    actions.add_arrangement(root, HAIL, "Other", [1])
    with pytest.raises(ValueError, match="Something else was changed"):
        c.undo(t["id"])
    actions.undo(root)
    c.undo(t["id"])


def test_names_and_places_are_bridgeworks_to_work_out(root, model):  # noqa: F811
    use = {"service": "", "item": "", "song": HAIL}
    got = chat.propose(root, use, name="short", sections=[1, 2, 3])
    assert got["name"] == "short 2" and not got["existing"]                          # the name is taken by another arrangement
    assert got["what"].startswith("That’s the song from Verse 1 through Verse 2.") and "own ending" in got["what"]
    got = chat.propose(root, use, name="Short")
    assert got["existing"] and got["sections"] is None and [x[0] for x in got["then"]] == ["Verse 1", "Chorus 1", "Ending"]
    assert chat.propose(root, use, name="No Inst", sections=[1, 2, 3, 4, 6, 7, 8])["what"] == "That’s the song without Instrumental."
    short = lambda *n: chat._short(list(n), ["V1", "C1", "B1", "C2", "End"])
    assert [short(2, 3, 4, 5), short(1, 2, 4, 5), short(2, 4), short(4), short(4, 2)] == [
        "C1 to the ending", "Without B1", "C1 to C2, without B1", "C2", "2 sections, in a new order"]
    assert chat.propose(root, use, name="Mix", sections=[7, 4, 8])["what"] == "The song jumps from Chorus 3 to Chorus 2 and from Chorus 2 to Ending."
    assert chat.propose(root, use, name="Tag", sections=[7, 8], only_save=True)["used"] is False
    with pytest.raises(ValueError, match="no arrangement called"):
        chat.propose(root, use, name="Nope")
    with pytest.raises(ValueError, match="no section 9"):
        chat.propose(root, use, name="Tag", sections=[9])


def test_what_a_small_model_gets_wrong_is_settled_for_it(root, model):  # noqa: F811
    _plan(root, "Youth", [("z", "Hail", "C")], _day(5))
    _plan(root, "Sunday", [("y", "Hail", "C")], _day(9))
    told = lambda text: chat.look_up(root, text, {}, [], "", lambda *a, **k: None)
    sunday = lambda n: f"Sunday/{_day(n)} Sunday - Example"
    for text, service in (("short hail", sunday(2)), ("for youth do the short hail", f"Youth/{_day(5)} Youth - Example"),
                          ("next week hail with no bridge", sunday(9)), ("hail on sunday", sunday(2))):
        assert told(text)[1]["service"] == service                                       # the service they name
    assert "Playing straight on from section 4 to the end is sections 4, 5, 6, 7, 8." in told("tag hail starting from ch2 and ending with a down ch")[0]
    assert "straight on" not in told("hail without ch2")[0]
    assert '"chorus" is section 2 (Chorus 1) and section 4 (Chorus 2) and section 7 (Chorus 3).' in told("hail with no chorus")[0]
    assert "use_arrangement with 'Short'" in told("for youth do the short hail")[0] and "use_arrangement" not in told("short hail, no bridge")[0]
    assert chat.songs_in("lose the intro on goodness", ["Goodness Of God", "Great Are You Lord"]) == [(18, "Goodness Of God")]
    assert chat.songs_in("great, do it", ["Great Are You Lord"]) == []
    service = ["Amazing!", "Another One Like You", "At The Cross", "This Is Our God", "Goodness Of God", "More"]
    named = lambda t: [x for _, x in chat.songs_in(t, service)]
    for t in ("add another turnaround after Refrain 1", "Another turnaround after refrain 1", "add another one", "at the end, add a tag", "this is too long", "make it more quiet",
              "that's amazing, now add a tag"):
        assert named(t) == [], t
    for t, want in (("make Amazing shorter", "Amazing!"), ("add a tag to amazing", "Amazing!"), ("amazing! needs another turnaround", "Amazing!"), ("add a tag to another one like you", "Another One Like You"),
                    ("shorten Another One", "Another One Like You"), ("add a turnaround to at the cross", "At The Cross"), ("tag “more”", "More"), ("play More twice", "More"), ("slow goodness down", "Goodness Of God")):
        assert named(t) == [want], t
    assert chat.strayed("add another turnaround after refrain 1", "Another One Like You") and not chat.strayed("now the same on the next song", "Another One Like You")
    assert not chat.strayed("shorten speak jesus", "I Speak Jesus") and not chat.strayed("shorten gog", "Goodness Of God")
    use = {"service": "", "item": "", "song": HAIL}
    got = chat.propose(root, use, arrangement="short", sections=[1, 2, 3], name="Short version")
    assert got["existing"] and got["name"] == "Short"                                    # a saved one that's named wins
    c = chat.Chat(root)
    model.says = [("set_order", dict(TAG[1], stop_before=True))] * 2 + [("cant_do", {"about": "delete"}), ("cant_do", {"about": "?"})]
    assert _say(c, "do hail from ch2")["change"]["stop_before"] is None                 # a stop nobody asked for
    assert _say(c, "do hail from ch2 and stop before it")["change"]["stop_before"] is True
    assert "under Arrangements" in _say(c, "delete the short one")["text"] and _say(c, "do my taxes")["text"] == chat.CANT["other"]


def test_a_change_that_is_only_talked_about_is_asked_for_once(root, model):  # noqa: F811
    c = chat.Chat(root)
    model.says = ["Got it. I’ll propose Hail from Chorus 2 to the end.", TAG]
    assert _say(c, "do hail from ch2")["change"]["sections"] == [4, 5, 6, 7, 8]
    model.says = ["I propose the same again.", "I propose it."]
    assert _say(c, "again")["text"] == "I propose it." and not model.says                 # once, not for ever


def test_leaving_out_several_parts_or_the_wrong_one(root, model):  # noqa: F811
    c = chat.Chat(root)
    part = lambda *p, **k: ("leave_out", {"song": HAIL, "sections": list(p), **k})
    plays = lambda t: t["change"]["sections"]
    model.says = [part("Chorus 2"), part("Chorus 2", "Chorus 3")]
    t = _say(c, "on hail take out ch2 and ch3")                # only half of it: it's told what else was named
    assert plays(t) == [1, 2, 3, 5, 6, 8] and t["text"].startswith("That’s without Chorus 2 and Chorus 3.")
    assert "they also named Chorus 3" in model.asked[1]["messages"][-1]["content"]
    c.clear()
    model.says = [part("ending"), part("Chorus 3")]
    assert plays(_say(c, "hail again, but leave the last chorus off")) == [1, 2, 3, 4, 5, 6, 8]
    assert 'didn\'t say. They said Chorus 3. Call leave_out again, with sections: ["Chorus 3"]' in json.loads(model.asked[3]["messages"][-1]["content"])["error"]
    c.clear()
    model.says = [("use_arrangement", {"song": HAIL, "arrangement": "Short"})]
    assert _say(c, "use short for hail, the one with no intro")["change"]["name"] == "Short"
    c.clear()
    model.says = [part("Verse 2"), part("Verse 2")]                      # it was right the first time
    assert plays(_say(c, "hail without v2, but keep ch2")) == [1, 2, 4, 5, 6, 7, 8]
    c.clear()
    model.says = [("repeat_section", {"song": HAIL, "section": "Chorus 3"})]
    assert plays(_say(c, "hail, repeat the last chorus before the ending")) == [1, 2, 3, 4, 5, 6, 7, 7, 8]
    c.apply(c.state()["turns"][-1]["id"])
    s = si.read_multitracks(root / "Library" / HAIL)
    from bridgework import arrange
    use = {"service": "", "item": "", "song": HAIL}
    got = chat.change_parts(root, use, part=["Chorus 1", "Chorus 3"])     # from that arrangement, by the names it has now
    assert got["sections"] == [1, 3, 4, 5, 6, 7, 8]
    assert [p.src_start for p in arrange.place(s, got["sequence"])[0]][-2:] == [100, 116]
    with pytest.raises(ValueError, match="Give one part"):
        chat.change_parts(root, use, part=["Chorus 1", "Chorus 3"], play=["2"])


def test_a_past_service_is_looked_up_and_never_made_up(root, model, monkeypatch):  # noqa: F811
    monkeypatch.setattr(past, "last_played", lambda song, person="", *a, **k: f"{song}, {person}")
    c = chat.Chat(root)
    model.says = ["Robin last sang it in C.", ("last_played", {"song": "Hail", "person": "Robin"})]
    assert _say(c, "what key did robin sing hail in last time?")["text"] == "Hail, Robin"
    for text in ("when did we last do hail", "who led hail last time", "what key do we usually do hail in"):
        assert chat.PAST.search(text)
    for text in ("leave the last chorus off", "end on the last ch", "what key is hail in sunday", "use the last chorus twice"):
        assert not chat.PAST.search(text)


def test_a_picked_section_and_the_change_before_reach_the_model(root, model):  # noqa: F811
    c = chat.Chat(root)
    model.says = [TAG, ("set_order", {"song": HAIL, "sections": [4, 6, 7, 8], "name": "Tag"})]
    first = _say(c, [{"text": "Start from "}, {"section": 4, "name": "Chorus 2", "song": HAIL}])
    assert c.state()["turns"][0]["text"] == "Start from Chorus 2"
    assert '"Chorus 2" is section 4.' in model.asked[0]["messages"][-1]["content"]
    t = _say(c, "skip the instrumental")                      # no song named or selected: the one that's waiting
    told = model.asked[1]["messages"]
    assert "sections [4, 5, 6, 7, 8]. Not applied yet." in told[2]["content"] and '"instrumental" is section 5' in told[-1]["content"]
    assert t["text"] == "That’s the song from Chorus 2 to its own ending, without Instrumental."
    assert next(x for x in c.state()["turns"] if x["id"] == first["id"])["change"]["status"] == "replaced"


def test_it_answers_looks_things_up_and_is_told_what_went_wrong(root, model):  # noqa: F811
    c = chat.Chat(root)
    model.says = [("read_song", {"song": "Quiet Harbor"}), ("add_arrangement", {"song": HAIL, "name": "x", "sections": [1]}), "It’s in E."]
    assert _say(c, "what key is it in?")["text"] == "It’s in E."
    said = model.asked[2]["messages"]
    assert json.loads(said[3]["content"])["key"] == "E" and said[3]["tool_name"] == "read_song"
    assert "no action 'add_arrangement'" in said[5]["content"]
    model.says = [("set_order", {"song": HAIL, "sections": [99], "name": "x"})] * 3
    assert _say(c, "fix it")["text"].startswith("I couldn’t work that out.")          # it isn't asked for ever


def test_stop_ends_it_while_the_model_is_thinking(root, model):  # noqa: F811
    c = chat.Chat(root)
    model.wait, model.says = threading.Event(), [TAG]
    c.send([{"text": "do hail from ch2 on"}], {})
    end = time.time() + 10
    while not model.asked:
        assert time.time() < end
        time.sleep(0.01)
    assert c.state()["steps"][-1] == {"text": "Working it out", "done": False}
    with pytest.raises(ValueError, match="still working"):
        c.send([{"text": "and another"}], {})
    c.stop()
    assert _wait(c)["error"] == "stopped"
    model.wait.set()


def test_another_program_on_this_mac_can_run_it(root, model):  # noqa: F811
    local_model.configure({"address": model.address + "/v1"})
    assert local_model.config()["model"] == ""                 # it has its own models
    st = local_model.status()
    assert [m["id"] for m in st["models"]] == ["some-model"] and st["running"] and not st["ready"]
    local_model.configure({"model": "some-model"})
    model.says = [("read_service", {}), "All set."]
    assert _say(chat.Chat(root), "what's this week?")["text"] == "All set."
    assert set(model.paths) == {"/v1/chat/completions"}
    assert model.asked[1]["messages"][-1]["tool_call_id"] == "x1"
    for bad in ("https://api.example.com", "http://192.168.1.4:1234", "http://localhost"):
        with pytest.raises(ValueError):
            local_model.configure({"address": bad})


def test_without_a_model_it_says_where_to_get_one(root, model, monkeypatch):  # noqa: F811
    local_model.configure({"model": ""})
    with pytest.raises(ValueError, match="Settings > Local model"):
        chat.Chat(root).send([{"text": "hi"}], {})
    local_model.configure({"model": "gone"})
    model.says = [404]
    assert "isn't on this Mac any more" in _say(chat.Chat(root), "hi")["text"]
    monkeypatch.setattr(local_model, "OLLAMA", "http://127.0.0.1:9")
    assert "Ollama, the program that runs the model, isn't on this Mac" in _say(chat.Chat(root), "hi")["text"]


def test_settings_lists_downloads_and_picks_models(root, model):  # noqa: F811
    st = local_model.status()
    have = {m["id"]: m["have"] for m in st["models"]}
    assert have == {"gemma4:e4b-it-qat": True, "gemma4:12b-it-qat": False, "qwen3.5:9b": False, "mine:latest": True}     # no cloud ones
    assert st["ready"] and st["loaded"] == 7_000_000_000
    local_model.configure({"model": ""})
    model.says = [[{"status": "pulling manifest"}, {"status": "pulling", "digest": "a", "total": 100, "completed": 100}, {"status": "success"}]]
    local_model.download("qwen3.5:9b")
    end = time.time() + 10
    while local_model._JOB["running"]:
        assert time.time() < end
        time.sleep(0.01)
    assert not local_model._JOB["error"] and local_model.config()["model"] == "qwen3.5:9b"
    model.says = [[{"error": "no such model"}]]
    local_model.download("gemma4:12b-it-qat")
    while local_model._JOB["running"]:
        assert time.time() < end
        time.sleep(0.01)
    assert "no such model" in local_model._JOB["error"]
    with pytest.raises(ValueError):
        local_model.download("anything")
    model.says = [("read_song", {"song": "Morning Road"})]
    assert local_model.try_it()["works"] is True


def _row(name, fullness=None, **kw):
    return dict({"name": name, "bars": 8}, **({} if fullness is None else {"fullness": fullness}), **kw)


def test_shorthand_means_the_songs_own_sections():
    def said(which, word, number, secs):
        hits, sure = chat.meant(which, word, number, secs)
        return [secs[i]["name"] for i in hits], sure
    plain = [dict(x, section=i) for i, x in enumerate(chat.label([_row("Intro"), _row("Verse 1"), _row("Chorus", 90), _row("Verse 2"), _row("Chorus", 100),
                                                                  _row("Bridge"), _row("Chorus", 30, out=["Drums"]), _row("Ending")]), 1)]
    assert [x["name"] for x in plain if "Chorus" in x["name"]] == ["Chorus 1", "Chorus 2", "Chorus 3"] and plain[6]["down"]
    assert said("", "ch", "2", plain) == (["Chorus 2", "Chorus 1", "Chorus 3"], True)
    assert said("down", "chorus", "", plain) == (["Chorus 3", "Chorus 1", "Chorus 2"], False)       # has to be picked
    assert said("last", "chorus", "", plain)[0][0] == "Chorus 3" and said("second", "verse", "", plain)[0][0] == "Verse 2"
    assert said("", "chrous", "", plain)[0] == ["Chorus 1", "Chorus 2", "Chorus 3"]
    assert said("", "outro", "", plain) == (["Ending"], True) and said("", "bridge", "", plain) == (["Bridge"], True)
    assert said("", "tag", "", plain) == ([], False) and said("", "song", "", plain) == ([], False)
    twice = chat.label([_row("Chorus 1"), _row("Chorus 1"), _row("Chorus 2")])
    assert [x["name"] for x in twice] == ["Chorus 1", "Chorus 1 (2nd time)", "Chorus 2"]
    got, sure = said("", "ch", "2", twice)
    assert set(got[:2]) == {"Chorus 2", "Chorus 1 (2nd time)"} and not sure          # the one called that, or the second one sung


def test_typing_shorthand_offers_the_sections_of_the_song_meant(root, model):  # noqa: F811
    got = chat.sections_for(root, "Tag Hail after Morning Road. Start from ch2", {})
    assert (got["typed"], got["start"], got["title"], got["sure"]) == ("ch2", 40, "Hail", True) and got["options"][0] == {"section": 4, "name": "Chorus 2", "why": "Full band"}
    got = chat.sections_for(root, "and end with the down chorus", {"song": HAIL})
    assert got["typed"] == "down chorus" and not got["sure"] and got["options"][0] == {"section": 7, "name": "Chorus 3", "why": "Quietest, drums drop out"}
    for text in ("ch", "change", "start from ch2 ", "tag", ""):
        assert chat.sections_for(root, text, {"song": HAIL}) == {}
    assert chat.sections_for(root, "ch2", {}) == {}                       # no song to mean


def test_the_page_can_reach_it(root, model):  # noqa: F811
    assert chat.get(root, "/api/chat", {})["turns"] == [] and chat.get(root, "/api/chat/model", {})["ready"]
    assert chat.post(root, "/api/chat/sections", {"text": "ch2", "context": {"song": HAIL}})["sure"]
    model.says = ["Hello."]
    chat.post(root, "/api/chat/send", {"parts": [{"text": "hi"}], "context": {}})
    assert _wait(chat.chat(root))["text"] == "Hello."
    assert chat.post(root, "/api/chat/clear", {})["turns"] == []
    assert chat.post(root, "/api/chat/model", {"keep": 30, "think": True})["keep"] == 30 and app.load_config()["local_model"]["think"] is True
    with pytest.raises(KeyError):
        chat.post(root, "/api/chat/nope", {})


def test_what_it_knows_is_the_very_text_the_model_is_sent(root, model):  # noqa: F811
    c = chat.chat(root)
    c.clear()
    assert chat.get(root, "/api/chat/knows", {})["told"] == ""
    model.says = ["Three songs."]
    _say(c, "what's in this service?")
    k, sent = chat.get(root, "/api/chat/knows", {}), model.asked[0]
    assert sent["messages"][0]["content"] == k["instructions"] and k["told"] in sent["messages"][-1]["content"] and "Service: " in k["told"]
    assert [a["about"] for a in k["actions"]] == [t["function"]["description"] for t in sent["tools"]]
    c.clear()
    assert chat.get(root, "/api/chat/knows", {})["told"] == ""
    # the person's own notes go with the next message, after Bridgework's instructions, and can be taken out again
    chat.post(root, "/api/chat/model", {"notes": " Kick-off means the first song. "})
    model.says = ["Hail."]
    _say(c, "what's the kick-off?")
    told = model.asked[1]["messages"][0]["content"]
    assert told.startswith(k["instructions"]) and told.endswith("\nKick-off means the first song.")
    assert chat.get(root, "/api/chat/knows", {})["notes"] == "Kick-off means the first song." and local_model.config()["model"]
    with pytest.raises(ValueError, match="under 1,500"):
        chat.post(root, "/api/chat/model", {"notes": "x" * 1501})
    chat.post(root, "/api/chat/model", {"notes": ""})
    assert chat.instructions() == k["instructions"]


# ---- one part of what a song plays now ------------------------------------------------------------

def _weekend(root, sequence, name="Weekend"):  # noqa: F811
    """Hail in the service plays this arrangement."""
    f = next((root / "Services" / "Sunday").glob("*/service.json"))
    state = json.loads(f.read_text())
    state.setdefault("songs", {}).setdefault("b", {})["arrangement"] = {"name": name, "sequence": sequence, "library": True}
    f.write_text(json.dumps(state))


def _plays(ch):
    return [x[0] for x in ch["then"]]


def _last_sequence(root, name):  # noqa: F811
    return next(a for a in si.load_settings(root / "Library" / HAIL)["arrangements"] if a["name"] == name)["sequence"]


def test_an_alternate_intro_keeps_the_song_going_from_verse_1(root, model):  # noqa: F811
    # the weekend's own order, with a fade; its Intro is really the instrumental
    _weekend(root, [{"name": "Intro", "audio": 5}, "Verse 1", {"name": "Verse 2", "audio": 3, "fade": 1}, "Bridge", "Chorus", "Ending"])
    c = chat.Chat(root)
    t = _say(c, "add a down chorus intro to the beginning of hail")
    assert not model.asked                                          # Bridgework hears it itself
    assert t["text"] == "After the intro, should Verse 1 and Verse 2 drop all the way down, or play with Verse 2’s dynamics and their own lyrics?"
    assert [a["label"] for a in t["ask"]] == ["Drop all the way down", "Verse 2 dynamics"] and not t.get("change")
    t = _say(c, t["ask"][0]["send"])
    ch = t["change"]
    assert _plays(ch) == ["Intro (Chorus 3 music)", "Verse 1", "Verse 2", "Bridge", "Chorus 3", "Ending"]
    assert t["text"] == ("That’s the music of Chorus 3 as the intro, without lyrics or vocals, instead of Intro. "
                         "The rest plays as it does now, from the arrangement “Weekend”.")
    c.apply(t["id"])
    seq = _last_sequence(root, "Chorus 3 intro")
    assert seq[0] == {"name": "Intro", "audio": 7, "lyrics": -1} and seq[2]["fade"] == 1
    assert _state(root)["songs"]["b"]["arrangement"]["name"] == "Chorus 3 intro"
    c.undo(t["id"])
    assert _state(root)["songs"]["b"]["arrangement"]["name"] == "Weekend"


def test_verse_1_can_play_on_verse_2s_tracks_with_its_own_lyrics(root, model):  # noqa: F811
    c = chat.Chat(root)
    _say(c, "use the instrumental as the intro to hail")
    t = _say(c, "verse 2 dynamics with verse 1 lyrics")
    assert _plays(t["change"])[:3] == ["Intro (Instrumental music)", "Verse 1 (Verse 2 music)", "Chorus 1"]
    assert "Verse 1 plays with Verse 2’s dynamics and Verse 1’s lyrics." in t["text"] and "vocal tracks" not in t["text"]      # it has none
    assert t["change"]["sequence"][1] == {"name": "Verse 1", "audio": 3, "lyrics": 1, "vocals": False}
    # asked again with the answer in it: no questions, and verse 1 goes back to its own tracks
    t = _say(c, "actually use the bridge as the intro, and drop all the way down to verse 1")
    assert _plays(t["change"])[:3] == ["Intro (Bridge music)", "Verse 1", "Chorus 1"]
    model.says = [("leave_out", {"song": HAIL, "sections": ["Bridge"]})]
    t = _say(c, "and leave out the bridge")                            # from the change that's waiting, not the service
    assert _plays(t["change"]) == ["Intro (Bridge music)", "Verse 1", "Chorus 1", "Verse 2", "Chorus 2", "Instrumental", "Chorus 3", "Ending"]


def test_it_asks_which_section_an_alternate_intro_uses(root, model):  # noqa: F811
    c = chat.Chat(root)
    t = _say(c, "let's do an alternate intro for hail")
    assert t["text"] == "Which part of Hail should the intro use? It plays the music only, without the lyrics."
    assert [a["label"] for a in t["ask"]] == ["Verse 1", "Chorus 1", "Verse 2", "Chorus 2", "Instrumental", "Bridge", "Chorus 3"]
    t = _say(c, "chorus chords")
    assert t["text"] == "Which one should Hail’s intro use?" and [a["label"] for a in t["ask"]] == ["Chorus 1", "Chorus 2", "Chorus 3"]
    t = _say(c, t["ask"][1]["send"])
    assert "dynamics" in t["text"]
    assert _plays(_say(c, "drop it down")["change"])[:2] == ["Intro (Chorus 2 music)", "Verse 1"]
    assert _say(c, "give hail a turnaround intro")["text"].startswith("Hail has no turnaround. Which part")
    assert _say(c, "never mind")["text"] == "All right. Nothing was changed."
    _say(c, "alternate intro for hail")                                 # something else instead of an answer goes to the model
    model.says = ["Three songs."]
    assert _say(c, "what's in this service?")["text"] == "Three songs." and not c.flow


def test_what_sounds_like_an_alternate_intro():
    from bridgework import alt_intro
    yes = ["add a down chorus intro to the beginning of lord almighty", "use the turnaround as the intro to all hail king jesus", "alt intro for goodness",
           "I want a different intro on this one", "swap the intro for the bridge", "start with chorus chords", "open hail with the turnaround", "make the turnaround the intro", "bridge 2 intro"]
    no = ["skip the intro", "play it without the intro", "what's the intro?", "add the bridge before the intro", "intro, verse 1, chorus, then tag the bridge",
          "add the intro again at the end", "tag hail starting from ch2 and ending with a down ch", "make a mix with no drums in the intro", "keep the intro and repeat the chorus"]
    assert [t for t in yes if not alt_intro.wanted(t)] == [] and [t for t in no if alt_intro.wanted(t)] == []


def test_an_intro_the_model_heard_is_worked_out_the_same_way(root, model):  # noqa: F811
    _weekend(root, [{"name": "Intro", "audio": 5}, "Verse 1", "Chorus", "Ending"])
    c = chat.Chat(root)
    model.says = [("new_intro", {"song": HAIL, "made_from": "6"})]
    assert "dynamics" in _say(c, "could the bridge open hail this week?")["text"]
    assert _plays(_say(c, "verse 1")["change"]) == ["Intro (Bridge music)", "Verse 1", "Chorus 1", "Ending"]
    use = {"service": _service_folder(root), "item": "b", "song": HAIL}
    both = chat.change_part(root, use, "add the bridge before the intro", part="intro", play=["bridge"], how="before")
    assert _plays(both) == ["Bridge", "Intro (Instrumental music)", "Verse 1", "Chorus 1", "Ending"]


def test_changing_a_part_says_what_it_cant_find(root, model):  # noqa: F811
    _weekend(root, ["Verse 1", "Chorus", "Verse 2", "Chorus", "Ending"])
    use = {"service": _service_folder(root), "item": "b", "song": HAIL}
    part = lambda **k: chat.change_part(root, use, **k)
    with pytest.raises(ValueError, match="no section 'turnaround'. It has: Verse 1"):
        part(part="intro", play=["turnaround"])
    with pytest.raises(ValueError, match="has no 'bridge'. It plays: Verse 1"):
        part(part="bridge")
    with pytest.raises(ValueError, match="more than one: Chorus 1, Chorus 2"):
        part(part="chorus", play=["6"])
    assert _plays(part(part="Chorus 2", play=["6"], how="after")) == ["Verse 1", "Chorus 1", "Verse 2", "Chorus 2", "Bridge", "Ending"]
    assert _plays(part(part="end", play=["7"], how="after"))[-2:] == ["Ending", "Chorus 3"]
    assert _plays(part(part="beginning", play=["6"]))[:2] == ["Bridge", "Verse 1"]


def _seqs(root):  # noqa: F811
    return {a["name"]: a["sequence"] for a in si.load_settings(root / "Library" / HAIL)["arrangements"]}


def test_a_follow_up_changes_the_arrangement_the_chat_just_made(root, model):  # noqa: F811
    c = chat.Chat(root)
    _say(c, "use the instrumental as the intro to hail")
    t = _say(c, "drop all the way down")
    assert t["change"]["saving"] == "Saved as a new arrangement, starting from the whole song."
    c.apply(t["id"])
    first, order = _seqs(root), _plays(t["change"])
    t = _say(c, "actually use chorus 3 dynamics for chorus 1 and chorus 2")       # no song named, and no model
    ch = t["change"]
    assert not model.asked and ch["update"] and ch["name"] == "Instrumental intro"
    assert ch["saving"] == "Changes “Instrumental intro” itself, so there’s no new arrangement."
    assert t["text"] == "Chorus 1 and Chorus 2 play with Chorus 3’s dynamics and their own lyrics. The rest plays as it does now, from the arrangement “Instrumental intro”."
    assert [x.replace(" (Chorus 3 music)", "") for x in _plays(ch)] == order      # nothing else moved
    c.apply(t["id"])
    now = _seqs(root)
    assert list(now) == list(first) and [x for x in now["Instrumental intro"] if isinstance(x, dict) and x.get("audio") == 7] == [
        {"name": "Chorus", "audio": 7, "lyrics": 2, "vocals": False}, {"name": "Chorus", "audio": 7, "lyrics": 4, "vocals": False}]
    c.undo(t["id"])
    assert _seqs(root) == first and _state(root)["songs"]["b"]["arrangement"]["sequence"] == first["Instrumental intro"]
    # a part left out after Apply changes the same one; asked for a copy, it makes one
    model.says = [("leave_out", {"song": HAIL, "sections": ["Bridge"]})]
    assert _say(c, "take the bridge out")["change"]["update"]
    model.says = [("leave_out", {"song": HAIL, "sections": ["Ending"]})]
    t = _say(c, "and without the ending")                                  # what's waiting, still that arrangement
    assert t["change"]["update"] and t["change"]["was_sequence"] == first["Instrumental intro"] and len(_plays(t["change"])) == len(order) - 2
    c.cancel(t["id"])
    model.says = [("leave_out", {"song": HAIL, "sections": ["Bridge"]})]
    t = _say(c, "save it as a new arrangement without the bridge")
    assert not t["change"].get("update") and t["change"]["saving"] == "Saved as a new arrangement, starting from “Instrumental intro”, which stays as it is."


def test_a_change_to_a_named_section_is_made_in_the_arrangement_theyre_on(root, model):  # noqa: F811
    folder = root / "Library" / HAIL
    cur = si.load_settings(folder)
    own = ["Verse 1", "Chorus", "Verse 2", "Chorus", "Ending"]
    si.save_settings(folder, dict(cur, arrangements=cur["arrangements"] + [{"name": "Weekend", "sequence": own}]))
    _weekend(root, own)
    c = chat.Chat(root)
    ch = _say(c, "use chorus 3 dynamics for chorus 1 in hail")["change"]
    assert ch["update"] and ch["name"] == "Weekend" and ch["saving"] == "Changes “Weekend” itself, so there’s no new arrangement."
    c.cancel(c.state()["turns"][-1]["id"])
    ch = _say(c, "use chorus 3 dynamics for chorus 1 in hail as a new arrangement")["change"]
    assert not ch.get("update") and ch["name"] == "Chorus 3 dynamics" and ch["saving"] == "Saved as a new arrangement, starting from “Weekend”, which stays as it is."
    ch = _say(c, "chorus 3 dynamics for chorus 2 too")["change"]            # added to what's waiting
    assert ch["name"] == "Chorus 3 dynamics" and [x for x in _plays(ch) if "music" in x] == ["Chorus 1 (Chorus 3 music)", "Chorus 2 (Chorus 3 music)"]
    c.cancel(c.state()["turns"][-1]["id"])
    t = _say(c, "change this arrangement: use chorus 3 dynamics for chorus 1 in hail")
    assert t["change"]["update"] and t["change"]["name"] == "Weekend"
    cur = si.load_settings(folder)                                          # changed by hand before Apply
    cur["arrangements"][-1]["sequence"] = own[:-1]
    si.save_settings(folder, cur)
    with pytest.raises(ValueError, match="changed in Bridgework since"):
        c.apply(t["id"])
    c.cancel(t["id"])
    cur["arrangements"][-1].update(sequence=own, locked=True)
    si.save_settings(folder, cur)
    assert "is locked" in _say(c, "change this arrangement: use chorus 3 dynamics for chorus 1 in hail")["change"]["saving"]


def test_what_another_service_plays_isnt_changed_under_it(root, model):  # noqa: F811
    c = chat.Chat(root)
    _say(c, "use the instrumental as the intro to hail")
    t = _say(c, "drop it down")
    c.apply(t["id"])
    _plan(root, "Youth", [("y", "Hail", "C")], date=_day(4))
    f = next((root / "Services" / "Youth").glob("*/service.json"))
    f.write_text(json.dumps(dict(json.loads(f.read_text()), songs={"y": {"arrangement": {"name": "Instrumental intro", "sequence": [], "library": True}}})))
    t = _say(c, "use chorus 3 dynamics for chorus 1")                       # it would change there too: asked
    assert not t.get("change") and re.search(r"be a new arrangement\? .* \(Youth\) plays “Instrumental intro” too, and would change with it\.", t["text"])
    ch = _say(c, t["ask"][1]["send"])["change"]
    assert not ch.get("update") and ch["saving"].startswith("Saved as a new arrangement")
    c.cancel(c.state()["turns"][-1]["id"])
    ch = _say(c, "don't make a new arrangement, use chorus 3 dynamics for chorus 2")["change"]
    c.cancel(c.state()["turns"][-1]["id"])
    ch = _say(c, "don't make a new arrangement, use chorus 3 dynamics for chorus 2")["change"]
    assert ch["update"] and "(Youth) plays it too, and changes with it." in ch["saving"]


def test_dynamics_are_heard_asked_about_and_worked_out_for_the_model(root, model):  # noqa: F811
    from bridgework import alt_intro, dynamics
    hear = lambda t: (lambda a, b, g, _: (a and a.group(0).strip(), [x.group(0).strip() for x in b], g))(*dynamics._parts(t))
    for t in ("use verse 3 dynamics for verse 1 and verse 2", "play verses 1 and 2 with verse 3's dynamics", "make verse 1 and verse 2 sound like verse 3",
              "change verse 1 and verse 2 dynamics to verse 3", "apply verse 3's energy to verse 1 & 2", "make verse 1 and verse 2 as big as verse 3",
              "I want verse 3 dynamics instead of verse 4 for verse 1, 2", "put verse 3's band under verse 1 and verse 2"):
        assert dynamics.wanted(t) and hear(t) == ("verse 3", ["verse 1", "verse 2"], []), t
    assert hear("give all the verses verse 3 dynamics") == ("verse 3", [], ["Verse"])
    for word in ("feel", "vibe", "volume", "energy", "intensity", "level", "mood", "groove", "power"):
        for t in (f"use verse 3 {word} for verse 1 and verse 2", f"give verse 1 and verse 2 the same {word} as verse 3", f"verse 1 and verse 2 with verse 3's {word}",
                  f"change the {word} of verse 1 and verse 2 to match verse 3"):
            assert dynamics.wanted(t) and hear(t)[:2] == ("verse 3", ["verse 1", "verse 2"]), t
    assert dynamics.wanted("make verse 1 match verse 3") and dynamics.wanted("how about verse 3 vibes for verse 1")
    for t in ("turn the keys volume down", "turn verse 1 volume down", "turn the keys volume down in verse 1 and verse 2", "keys volume in verse 1 and verse 2",
              "drums volume in verse 1 like verse 3", "raise the volume of verse 1", "i feel like verse 1 is too long", "volume", "bring verse 2 energy down"):
        assert not dynamics.wanted(t), t
    assert alt_intro._feel("turnaround intro with verse 3 vibe", "Verse 1", ["Verse 2", "Verse 3"], False) == 1
    for t in ("what dynamics does verse 1 have?", "turn the drums off in verse 1", "tag the last chorus", "play it like last week", "make a mix with verse 3 levels"):
        assert not dynamics.wanted(t), t
    c = chat.Chat(root)
    t = _say(c, "use chorus 3 dynamics on hail")
    assert t["text"] == "Which section should play with Chorus 3’s dynamics?" and [a["label"] for a in t["ask"]] == ["Chorus 1", "Chorus 2", "All the choruses"]
    t = _say(c, t["ask"][2]["send"])
    assert [x for x in _plays(t["change"]) if "music" in x] == ["Chorus 1 (Chorus 3 music)", "Chorus 2 (Chorus 3 music)"]
    t = _say(c, "actually bridge dynamics")                                 # for the ones that are on borrowed tracks
    assert [x for x in _plays(t["change"]) if "music" in x] == ["Chorus 1 (Bridge music)", "Chorus 2 (Bridge music)"]
    assert "has no verse 4" in _say(c, "use verse 4 dynamics for verse 1")["text"]
    assert not model.asked
    # a new order would lose them: the model is sent to the right action
    model.says = [("set_order", {"song": HAIL, "sections": [2, 4]}), ("use_dynamics", {"song": HAIL, "like": "Verse 2", "sections": ["Verse 1"]})]
    t = _say(c, "could the first verse be fuller, as in the second")
    assert "Verse 1 (Verse 2 music)" in _plays(t["change"]) and "Chorus 1 (Bridge music)" in _plays(t["change"])


def test_vocal_tracks_are_off_on_another_sections_audio_unless_kept(root, model, monkeypatch):  # noqa: F811
    monkeypatch.setattr(actions, "mix_tracks", lambda s: ["Drums", "BGVs"])
    blocks = lambda ch: [x.get("vocals") for x in ch["sequence"] if isinstance(x, dict) and "audio" in x and x.get("lyrics", -1) >= 0]
    c = chat.Chat(root)
    t = _say(c, "use chorus 3 dynamics for chorus 1 in hail")
    assert "The vocal tracks are off there, as they’d sing Chorus 3’s words." in t["text"] and blocks(t["change"]) == [False]
    c.cancel(t["id"])
    t = _say(c, "use chorus 3 dynamics for chorus 1 in hail and keep the vocals")
    assert "stay on there, and sing Chorus 3’s words" in t["text"] and blocks(t["change"]) == [None]
    for say in ("with the vocals off", "without vocals", "mute the vocals"):
        assert not actions.KEEP_VOCALS.search(say), say
    for say in ("don't mute the vocals", "leave the vocals on", "with vocals"):
        assert actions.KEEP_VOCALS.search(say), say


def test_a_version_starts_over_and_leaves_what_the_chat_made_before(root, model):  # noqa: F811
    c = chat.Chat(root)
    model.says = [("set_order", {"song": HAIL, "name": "Wrong", "sections": [5, 1, 3, 6]})]       # opens on the instrumental, no choruses between
    c.apply(_say(c, "play hail in another order")["id"])
    wrong = _seqs(root)["Wrong"]
    c.clear()
    # another intro in a new conversation could be either
    t = _say(c, "use the bridge as the intro to hail and drop all the way down")
    assert t["text"] == "Bridge as the intro. Should that change “Wrong”, or be a new arrangement?" and [a["label"] for a in t["ask"]] == ["Change Wrong", "New arrangement"]
    t = _say(c, t["ask"][0]["send"])
    assert t["change"]["update"] and t["change"]["name"] == "Wrong"
    c.cancel(t["id"])
    _say(c, "use the bridge as the intro to hail and drop all the way down")
    t = _say(c, "make it a new one")
    assert not t["change"].get("update") and t["change"]["saving"].startswith("Saved as a new arrangement, starting from “Wrong”, which stays")
    assert _plays(t["change"])[:2] == ["Intro (Bridge music)", "Verse 1"]          # in place of what it opened on, not ahead of it
    c.cancel(t["id"])
    t = _say(c, "build a version of hail with a big intro")
    t = _say(c, next(a for a in t["ask"] if a["label"] == "Chorus 3")["send"])
    while t.get("ask"):
        t = _say(c, t["ask"][0]["send"])
    ch = t["change"]
    assert not ch.get("update") and "Wrong" not in ch["name"] and ch["start"] != "Wrong"
    assert [x for x in _plays(ch) if x.startswith("Chorus")] == ["Chorus 1", "Chorus 2", "Chorus 3"] and ch["now_name"] == "Wrong"
    c.apply(t["id"])
    assert _seqs(root)["Wrong"] == wrong
    # asked for again, it starts over again; said about this one, it goes on from it
    t = _say(c, "make another version of hail with the bridge as the intro")
    while t.get("ask"):
        t = _say(c, t["ask"][0]["send"])
    assert _plays(t["change"])[0] == "Intro (Bridge music)" and not t["change"].get("update")
    for say, new in (("build a version with a big intro", True), ("give me a shorter version without the bridge", True), ("make a new arrangement", True),
                     ("make a version of this without the bridge", False), ("save it as a new arrangement", False), ("make this a new arrangement", False),
                     ("don't make a new arrangement, take the bridge out", False)):
        assert chat._afresh({"text": say}) is new, say


def test_the_intros_question_covers_every_verse_before_the_first_chorus(root, model):  # noqa: F811
    _weekend(root, ["Verse 1", "Verse 2", "Chorus", "Bridge", "Ending"])
    c = chat.Chat(root)
    for say in ("hail with a big intro", "hail needs a better intro", "how about a bigger intro for hail", [{"text": "give hail a big "}, {"section": 1, "name": "Intro", "song": HAIL}]):
        t = _say(c, say)
        assert t["text"].startswith("Which part of Hail should the intro use?"), say
    assert not model.asked
    _say(c, "bridge")
    t = _say(c, "verse 2 dynamics")
    assert _plays(t["change"]) == ["Intro (Bridge music)", "Verse 1 (Verse 2 music)", "Verse 2", "Chorus 2", "Bridge", "Ending"]
    t = _say(c, "use the bridge as the intro and drop all the way down")      # both go back to their own
    assert _plays(t["change"])[:3] == ["Intro (Bridge music)", "Verse 1", "Verse 2"]
    # the model filled in a section nobody named: asked all the same
    c.clear()
    model.says = [("set_order", {"song": HAIL, "sections": [5, 1, 2]})]
    assert _say(c, "hail, intro: go big")["text"].startswith("Which part of Hail should the intro use?")


def test_a_described_intro_isnt_turned_into_the_one_it_has(root):  # noqa: F811
    at = lambda t: [o["name"] for o in chat.sections_for(root, t, {"song": HAIL}).get("options", [])]
    for t in ("add a turnaround", "make the bridge an instrumental", "make the bridge instrumental", "add another short instrumental", "big intro", "build a version with a big intro", "do an alternate intro", "a new intro", "give it a big ending"):
        assert not at(t), t
    assert at("skip the instrumental") == ["Instrumental"] and at("big chorus") and at("ch2")[0] == "Chorus 2"


def test_a_tag_asks_where_to_start_then_plays_to_the_end(root, model):  # noqa: F811
    from bridgework import versions
    for t in ("use hail as a tag", "tag hail", "tag hail after morning road", "do a tag of hail", "tag it from chorus 2", "make hail into a quick tag"):
        assert versions.wanted(t, "Hail") == "tag", t
    for t in ("tag the last chorus", "use the last chorus as a tag at the end", "add a tag", "skip the tag", "when did we last tag hail?", "tag the ending twice",
              "tag hail starting from ch2 and ending with a down ch", "make a mix for the tag"):
        assert not versions.wanted(t, "Hail"), t
    c = chat.Chat(root)
    t = _say(c, "use hail as a tag")
    assert t["text"] == "Where should the Hail tag start? It plays from there to the song’s own ending."
    assert [a["label"] for a in t["ask"]][:2] == ["Verse 1", "Chorus 1"] and "Ending" not in [a["label"] for a in t["ask"]] and t["ask"][0]["why"] == "1:04 to the end"
    ch = _say(c, "the bridge")["change"]
    assert ch["sections"] == [6, 7, 8] and ch["name"] == "Tag from Bridge" and ch["used"] and not ch.get("update")
    assert [a["label"] for a in _say(c, "tag hail from a chorus")["ask"]] == ["Chorus 1", "Chorus 2", "Chorus 3"]
    assert _say(c, "tag hail from ch2")["change"]["sections"] == [4, 5, 6, 7, 8]                       # said: no question
    assert _say(c, [{"text": "tag hail from "}, {"section": 7, "name": "Chorus 3", "song": HAIL}])["change"]["sections"] == [7, 8]
    assert not model.asked


def test_a_shorter_one_asks_what_to_leave_out_and_never_picks(root, model):  # noqa: F811
    from bridgework import versions
    for t in ("make hail shorter", "shorten it", "cut it to about 4 minutes", "hail is too long", "get hail under 4 minutes", "a shorter version of hail", "cut hail down",
              "we only have time for 3 minutes of hail, cut it down", "hail needs to be 3 and a half minutes", "take a minute off of hail"):
        assert versions.wanted(t, "Hail") == "shorter", t
    for t in ("use the short version", "make the intro shorter", "cut the bridge", "how long is it?", "trim the mix", "add 2 minutes of pad", "play hail for the offering"):
        assert not versions.wanted(t, "Hail"), t
    assert [versions._length(t, 300) for t in ("about 4 minutes", "under 4:30", "three and a half minutes", "a minute shorter", "take 30 seconds off", "shorter")] == [240, 270, 210, 240, 270, None]
    _weekend(root, ["Verse 1", "Chorus", {"name": "Verse 2", "audio": 3, "fade": 1}, "Chorus", "Bridge", "Chorus", "Ending"])
    before = _seqs(root)
    c = chat.Chat(root)
    t = _say(c, "make hail shorter, like 40 seconds")
    cut = t["cut"]
    assert t["text"] == "Hail is 0:56 now. Which sections should it leave out?" and (cut["now"], cut["to"]) == (56, 40)
    assert [(r["n"], r["name"], r["seconds"]) for r in cut["rows"]][:2] == [(1, "Verse 1", 8), (2, "Chorus 1", 8)] and "on" not in cut["rows"][0]       # nothing picked ahead
    t = _say(c, "Leave out Chorus 2 (#4) and Bridge (#5)")                         # what the buttons send
    assert t["text"].startswith("That’s without Chorus 2 and Bridge, which makes it 0:40 instead of 0:56.")
    ch = t["change"]
    assert _plays(ch) == ["Verse 1", "Chorus 1", "Verse 2", "Chorus 3", "Ending"] and not ch.get("update") and ch["sequence"][2]["fade"] == 1
    c.apply(t["id"])
    assert {k: v for k, v in _seqs(root).items() if k in before} == before and "Shorter" in _seqs(root)
    t = _say(c, "make it shorter, drop verse 2")                                    # said: no question, and the one just made stays too
    assert _plays(t["change"]) == ["Verse 1", "Chorus 1", "Chorus 3", "Ending"] and not t["change"].get("update")
    c.cancel(t["id"])
    t = _say(c, "shorten it but keep the bridge")
    assert t["cut"]
    assert "more than one chorus" in _say(c, "take out a chorus")["text"]
    assert _say(c, "the first chorus")["change"]
    assert not model.asked


def test_a_shorter_one_can_go_from_one_section_straight_to_another(root, model):  # noqa: F811
    _weekend(root, ["Verse 1", "Chorus", "Verse 2", "Chorus", "Bridge", "Chorus", "Ending"])
    c = chat.Chat(root)
    for say, plays in (("make hail shorter by going from the first chorus straight to the bridge", ["Verse 1", "Chorus 1", "Bridge", "Chorus 3", "Ending"]),
                       ("shorten hail, skip from verse 1 to chorus 2", ["Verse 1", "Chorus 2", "Bridge", "Chorus 3", "Ending"]),
                       ("shorten hail, go from chorus 1 straight to the bridge and drop the ending", ["Verse 1", "Chorus 1", "Bridge", "Chorus 3"])):
        t = _say(c, say)
        assert _plays(t["change"]) == plays, say
        c.cancel(t["id"])
    assert "more than one chorus" in _say(c, "shorten hail, go from verse 1 straight to the chorus")["text"]
    t = _say(c, "go from verse 1 straight to chorus 2")                            # the answer to that question
    assert _plays(t["change"]) == ["Verse 1", "Chorus 2", "Bridge", "Chorus 3", "Ending"]
    c.cancel(t["id"])
    assert "already goes from Verse 1 straight to Chorus 1" in _say(c, "shorten hail, go from verse 1 straight to chorus 1")["text"]
    assert "no chorus 1 after Bridge." in _say(c, "shorten hail, go from the bridge straight to chorus 1")["text"]
    assert not model.asked


def test_it_borrows_a_few_bars_from_another_section(root, model):  # noqa: F811
    from bridgework import borrow
    read = lambda t: (lambda p: p and (p["src"].group(0).strip(), p["take"], [m.group(0).strip() for m in p["to"]], p["place"]))(borrow._parts(t, "Hail"))
    first4 = {"from": "first", "n": 4}
    for t in ("use the first 4 bars of pre ch 2 for pre ch 1", "pull the first 4 bars of pre ch 2 and use them as the audio fro pre ch 1", "for pre ch 1, use the first four bars of pre ch 2",
              "pre ch 1 should use pre ch 2's first 4 bars", "replace pre ch 1 with the first 4 bars of pre ch 2"):
        assert read(t) == ("pre-chorus 2", first4, ["pre-chorus 1"], None), t
    assert read("put the last 2 bars of ch 3 on the last 2 bars of ch 1") == ("ch 3", {"from": "last", "n": 2}, ["ch 1"], {"from": "last", "n": 2})
    assert read("make the first 4 bars of ch 1 sound like ch 3") == ("ch 3", None, ["ch 1"], first4)
    for t in ("cut the last 4 bars of ch 2", "repeat the last 4 bars of ch 2", "play the first 4 bars of ch 2 and then the bridge", "use only the first 4 bars of ch 2", "add 2 bars between ch 1 and v 2",
              "use the first 4 bars of ch 2 after the bridge", "use verse 3 dynamics for verse 1", "pull the drums from the first 4 bars of ch 2 for ch 1", "use ch 2 for ch 1"):
        assert read(t) is None, t

    _weekend(root, ["Verse 1", "Chorus", "Verse 2", "Chorus", "Bridge", "Chorus", "Ending"])
    c = chat.Chat(root)
    src = {x["name"]: i for i, x in enumerate(chat.song_sections(root, HAIL)["sections"])}
    have = actions._sections(actions._read(actions._song_folder(root, HAIL)))

    def swaps(t):
        seq = t["change"]["sequence"]
        return {i: [(x["at"], x["bars"], x["from"]) for x in b["swap"]] for i, b in enumerate(seq) if isinstance(b, dict) and b.get("swap")}
    t = _say(c, "use the first 2 bars of verse 2 for verse 1 in hail")
    assert t["text"].startswith("Verse 1 plays the first 2 bars of Verse 2. It keeps its length and lyrics, and the other bars stay its own. Vocals are off in those bars.")
    assert swaps(t) == {0: [(0, 2, 0)]} and t["change"]["sequence"][0]["swap"][0]["audio"] == have[src["Verse 2"]][0] and not t["change"].get("update")
    assert _plays(t["change"])[1:] == ["Chorus 1", "Verse 2", "Chorus 2", "Bridge", "Chorus 3", "Ending"]
    assert t["change"]["then"][0] == ["Verse 1", 4, [[0, 2, "Verse 2"]]] and len(t["change"]["then"][1]) == 2
    c.cancel(t["id"])
    for say, want in (("use the first 2 bars of verse 2 for the last 2 bars of verse 1 in hail", [(2, 2, 0)]), ("use the first bar of verse 2 for verse 1 in hail and repeat it", [(i, 1, 0) for i in range(4)])):
        t = _say(c, say)
        assert swaps(t) == {0: want}, say
        c.cancel(t["id"])
    t = _say(c, "use the first 2 bars of verse 2 for verse 1 in hail with the vocals")
    assert t["change"]["sequence"][0]["swap"][0]["vocals"] is True and "The borrowed vocals play too." in t["text"]
    c.cancel(t["id"])
    t = _say(c, "use the last bar of verse 2 for verse 1 in hail")                       # which bars of verse 1?
    assert [a["label"] for a in t["ask"]] == ["The first bar", "The last bar"]
    t = _say(c, t["ask"][-1]["send"])
    assert swaps(t) == {0: [(3, 1, 3)]}
    c.cancel(t["id"])
    t = _say(c, "borrow some bars from verse 2 for verse 1 in hail")
    assert t["text"].startswith("How many bars of Verse 2 should Verse 1 play?")
    assert swaps(_say(c, "first 2")) == {0: [(0, 2, 0)]}
    c.cancel(c.state()["turns"][-1]["id"])
    t = _say(c, "grab the first 2 bars of chorus 3 in hail")
    assert t["text"] == "Which section should play bars from Chorus 3?"
    assert swaps(_say(c, t["ask"][0]["send"])) == {1: [(0, 2, 0)]}
    c.cancel(c.state()["turns"][-1]["id"])
    assert "is only" in _say(c, "use the first 9 bars of verse 2 for verse 1 in hail")["text"]
    assert "has no pre-chorus 2" in _say(c, "use the first 4 bars of pre ch 2 for verse 1 in hail")["text"]
    assert not model.asked


def _hail(root, plays):  # noqa: F811
    """Hail plays an arrangement of its own, "Weekend"."""
    folder = root / "Library" / HAIL
    cur = si.load_settings(folder)
    si.save_settings(folder, dict(cur, arrangements=cur["arrangements"] + [{"name": "Weekend", "sequence": plays}]))
    _weekend(root, plays)


def test_edit_or_new_is_asked_only_when_it_could_be_either(root, model):  # noqa: F811
    own = ["Verse 1", "Chorus", "Verse 2", "Chorus", "Bridge", "Ending"]
    _hail(root, own)
    c = chat.Chat(root)
    for say, update in (("make the bridge in hail sound like chorus 3", True), ("change this arrangement, hail bridge with chorus 3 dynamics", True),
                        ("build a version of hail with chorus 3 dynamics for the bridge", False), ("hail bridge with chorus 3 dynamics, just for this week", None)):
        t = _say(c, say)
        assert (bool(t["change"].get("update")) if t.get("change") else None) is update, (say, t["text"])
        if t.get("change"):
            c.cancel(t["id"])
    assert _say(c, "never mind")["text"] == "All right. Nothing was changed."
    model.says = [("set_order", {"song": HAIL, "sections": [1, 2, 6, 8]})]     # a whole order
    t = _say(c, "hail should be v1 ch1 bridge ending")
    assert t["ask"][0]["label"] == "Change Weekend" and not t.get("change")
    t = _say(c, t["ask"][0]["send"])
    assert t["change"]["update"] and _plays(t["change"]) == ["Verse 1", "Chorus 1", "Bridge", "Ending"]
    c.apply(t["id"])
    assert _seqs(root)["Weekend"] != own and list(_seqs(root)) == ["Short", "Weekend"]
    c.undo(t["id"])
    assert _seqs(root)["Weekend"] == own


def test_a_section_is_made_instrumental(root, model, monkeypatch):  # noqa: F811
    from bridgework import instrumental
    monkeypatch.setattr(actions, "mix_tracks", lambda s: ["Drums", "BGVs"])
    for t in ("make the instrumental shorter", "use the instrumental as the intro", "play the instrumental after chorus 2", "skip the instrumental", "make the bridge the instrumental"):
        assert not instrumental.wanted(t, "Hail"), t
    _hail(root, ["Verse 1", "Chorus", "Verse 2", "Chorus", "Bridge", "Ending"])
    c = chat.Chat(root)
    t = _say(c, "let's make the first bridge in hail an instrumental")
    assert t["text"] == "Should Bridge use another section’s audio, or keep its own music with the vocals and lyrics off?"
    t2 = _say(c, t["ask"][1]["send"])
    ch = t2["change"]
    assert ch["update"] and ch["name"] == "Weekend" and t2["text"].startswith("Bridge keeps its own music, with the vocals and lyrics off. The rest")
    assert ch["sequence"][4] == {"name": "Bridge", "lyrics": -1, "vocals": False} and _plays(ch)[4] == "Bridge (instrumental)"
    c.cancel(t2["id"])
    _say(c, "make the bridge in hail an instrumental")
    t = _say(c, "another section")
    assert t["text"] == "Whose audio should Bridge play?" and "Bridge" not in [a["label"] for a in t["ask"]]
    ch = _say(c, "the instrumental")["change"]
    assert ch["sequence"][4]["audio"] == 5 and ch["sequence"][4]["lyrics"] == -1 and _plays(ch)[4] == "Bridge (Instrumental music)"
    c.cancel(c.state()["turns"][-1]["id"])
    for say, n in (("make the bridge in hail instrumental using chorus 3", 7), ("make verse 2 in hail an instrumental, just turn off the vocals", None)):       # said: not asked
        ch = _say(c, say)["change"]
        assert [x.get("audio") for x in ch["sequence"] if isinstance(x, dict) and x.get("vocals") is False] == [n], say
        c.cancel(c.state()["turns"][-1]["id"])
    t = _say(c, "make the chorus in hail instrumental")
    assert [a["label"] for a in t["ask"]] == ["Chorus 1", "Chorus 2", "Both"]
    _say(c, "both")
    assert [i for i, x in enumerate(_say(c, "its own music")["change"]["sequence"]) if isinstance(x, dict) and x.get("lyrics") == -1] == [1, 3]
    assert not model.asked


def test_a_new_section_is_added(root, model, monkeypatch):  # noqa: F811
    from bridgework import add_section
    monkeypatch.setattr(actions, "mix_tracks", lambda s: ["Drums", "BGVs"])
    for t in ("play the instrumental after chorus 2", "add the last chorus again", "add a down chorus intro", "add a turnaround intro", "do a tag of hail", "add 2 minutes of pad after ch 2", "make a turnaround mix"):
        assert not add_section.wanted(t, "Hail"), t
    _hail(root, ["Verse 1", "Chorus", "Verse 2", "Chorus", "Bridge", "Ending"])
    c = chat.Chat(root)
    t = _say(c, [{"text": "let's add a turnaround to hail after "}, {"section": 4, "name": "Chorus 2", "song": HAIL}])       # a place, not what it's made of
    assert t["text"] == "Which section should the turnaround after Chorus 2 use?" and len(t["ask"]) == 8
    t = _say(c, "instrumental")
    assert t["text"] == "All of Instrumental, or only some of its bars?" and [a["label"] for a in t["ask"]] == ["All 4 bars", "The first 2 bars", "The last 2 bars"]
    t2 = _say(c, t["ask"][0]["send"])
    ch = t2["change"]
    assert ch["update"] and t2["text"].startswith("That’s a turnaround after Chorus 2, made of all 4 bars of Instrumental. The vocals and lyrics are off in it.")
    assert ch["sequence"][4] == {"name": "Turnaround", "audio": 5, "lyrics": -1, "vocals": False} and len(ch["sequence"]) == 7
    c.cancel(t2["id"])
    ch = _say(c, "add a turnaround to hail after chorus 2 using the last 2 bars of the instrumental")["change"]                  # said: not asked
    assert ch["sequence"][4] == {"name": "Turnaround", "audio": 5, "bars": 2, "swap": [{"at": 0, "bars": 2, "audio": 5, "from": 2}], "lyrics": -1, "vocals": False}
    assert ch["then"][4][1] == 2
    c.cancel(c.state()["turns"][-1]["id"])
    t = _say(c, "add a 2 bar turnaround to hail")
    assert t["text"] == "Where should the turnaround go?"
    _say(c, "after verse 1")
    assert _say(c, "bridge")["text"] == "Which 2 bars of Bridge?"
    ch = _say(c, "the first 2")["change"]
    assert ch["sequence"][1] == {"name": "Turnaround", "audio": 6, "bars": 2, "lyrics": -1, "vocals": False}
    assert not model.asked


def test_vocals_off_in_a_section_asks_about_its_lyrics_and_other_wordings_are_heard(root, model, monkeypatch):  # noqa: F811
    from bridgework import add_section, instrumental
    monkeypatch.setattr(actions, "mix_tracks", lambda s: ["Drums", "BGVs"])
    for t in ("turnaround after chorus 2", "maybe a quick turnaround after ch 2", "can we get a turnaround after chorus 2", "there should be a turnaround after ch2", "let's have 4 bars of instrumental after ch 2"):
        assert add_section.wanted(t, "Hail"), t
    for t in ("can the first bridge of hail be instrumental this week", "no vocals on the bridge", "take the vocals out of the bridge", "bridge with the vocals off"):
        assert instrumental.wanted(t, "Hail"), t
    for t in ("play the instrumental after chorus 2", "the instrumental after chorus 2 is too long", "no turnaround after chorus 2", "bridge with the vocals", "without the vocals",
              "make a mix with no vocals in the bridge", "turn off the background vocals in the bridge", "use verse 2 dynamics for verse 1 without vocals", "use the first 2 bars of ch 2 for ch 1 with no vocals"):
        assert not add_section.wanted(t, "Hail") and not instrumental.wanted(t, "Hail"), t
    _hail(root, ["Verse 1", "Chorus", "Bridge", "Ending"])
    c = chat.Chat(root)
    t = _say(c, "no vocals on the bridge in hail")
    assert t["text"] == "With the vocals off in Bridge, should the lyrics stay up so people can sing, or go off too?"
    t2 = _say(c, t["ask"][0]["send"])
    assert t2["change"]["sequence"][2] == {"name": "Bridge", "vocals": False} and "with the vocals off and the lyrics on." in t2["text"]
    assert _plays(t2["change"])[2] == "Bridge (no vocals)"
    c.cancel(t2["id"])
    _say(c, "no vocals on the bridge in hail")
    assert _say(c, t["ask"][1]["send"])["change"]["sequence"][2] == {"name": "Bridge", "vocals": False, "lyrics": -1}
    c.cancel(c.state()["turns"][-1]["id"])
    assert _say(c, "turn off the vocals and lyrics in the bridge in hail")["change"]["sequence"][2]["lyrics"] == -1
    assert not model.asked


@pytest.mark.parametrize("order", [[1, 2, 3, 4, 6, 5, 8], [1, 2, 3, 5, 6, 4, 8], [1, 5, 6, 8]])
@pytest.mark.parametrize("called", ["Chorus 2", "Chorus 3"])
def test_a_section_picked_from_the_list_is_that_section(root, model, order, called):  # noqa: F811
    """Two Chorus 2s, in either order, or the second one under another name: the pick is the section, not its name."""
    names = ["Verse 1", "Chorus 1", "Verse 2", "Chorus 2", "Chorus 2", "Bridge", "Chorus 3", "Ending"]
    _rename(root, names)
    have = chat.song_sections(root, HAIL)["sections"]
    _hail(root, [{"name": called if i == 5 else names[i - 1], "audio": i} for i in order])
    c, chip = chat.Chat(root), lambda n: {"section": n, "name": have[n - 1]["name"], "song": HAIL}
    for n in {4, 5} & set(order):
        at = order.index(n)
        _say(c, [{"text": "add a turnaround after "}, chip(n)], {"song": HAIL})
        _say(c, "the bridge")
        t = _say(c, "the first 2 bars")
        assert [isinstance(x, dict) and x.get("bars") == 2 for x in t["change"]["sequence"]].index(True) == at + 1, (n, t["text"])
        c.cancel(t["id"])
        t = _say(c, [{"text": "make "}, chip(n), {"text": " instrumental with its own music"}], {"song": HAIL})
        assert [x.get("vocals") is False for x in map(lambda x: x if isinstance(x, dict) else {}, t["change"]["sequence"])] == [i == at for i in range(len(order))]
        c.cancel(t["id"])
        t = _say(c, [{"text": "use the first 2 bars of the bridge for "}, chip(n)], {"song": HAIL})
        while t.get("ask"):
            t = _say(c, t["ask"][0]["send"])
        assert [bool(isinstance(x, dict) and x.get("swap")) for x in t["change"]["sequence"]] == [i == at for i in range(len(order))]
        c.cancel(t["id"])
        t = _say(c, [{"text": "use the bridge dynamics for "}, chip(n)], {"song": HAIL})
        assert [x.get("audio") == 6 and x.get("lyrics") == n for x in map(lambda x: x if isinstance(x, dict) else {}, t["change"]["sequence"])] == [i == at for i in range(len(order))]
        c.cancel(t["id"])
        t = _say(c, [{"text": "make it shorter without "}, chip(n)], {"song": HAIL})
        assert t["change"]["sections"] == [i for i in order if i != n]
        c.cancel(t["id"])
    assert not model.asked


def test_the_labels_say_what_this_section_here_and_the_arrangement_are(root, model):  # noqa: F811
    have = chat.song_sections(root, HAIL)["sections"]
    chorus = next(x["section"] for x in have if x["name"].startswith("Chorus"))
    again = {"name": "Chorus", "audio": chorus}
    _hail(root, ["Verse 1", again, "Verse 2", again, "Bridge", "Ending"])
    cur = si.load_settings(root / "Library" / HAIL)
    si.save_settings(root / "Library" / HAIL, dict(cur, arrangements=cur["arrangements"] + [{"name": "Compact", "sequence": ["Verse 1", again, "Bridge", again]}]))
    at = lambda nth, **more: {"song": HAIL, "section": {"section": chorus, "name": "Chorus", "nth": nth}, **more}
    c = chat.Chat(root)
    off = lambda t: [i for i, x in enumerate(t["change"]["sequence"]) if isinstance(x, dict) and x.get("vocals") is False]
    for nth, row in ((0, 1), (1, 3)):                   # that time it plays
        for say in ("make this section instrumental with its own music", "make this chorus instrumental with its own music"):
            t = _say(c, say, at(nth))
            assert off(t) == [row], (say, t["text"])
            c.cancel(t["id"])
        for say in ("add a turnaround here", "add a turnaround after this section", "can we add a turnaround right after this part"):
            t = _say(c, say, at(nth))
            _say(c, "the bridge")
            t = _say(c, "the first 2 bars")
            assert [isinstance(x, dict) and x.get("bars") == 2 for x in t["change"]["sequence"]].index(True) == row + 1, (say, t["text"])
            c.cancel(t["id"])
    assert [p.get("name") for p in c.state()["turns"][-6]["parts"]].count("Chorus") == 1       # shown as the section it was taken as
    # the arrangement that's open is what a change starts from, and a service that plays another keeps it
    t = _say(c, "make this section instrumental with its own music", at(1, arrangement="Compact"))
    assert len(t["change"]["sequence"]) == 4 and off(t) == [3] and not t["change"]["used"] and "keeps playing “Weekend”" in t["change"]["note"]
    c.cancel(t["id"])
    t = _say(c, "make the bridge instrumental with its own music", {"song": HAIL, "arrangement": "Weekend"})
    assert t["change"]["used"] and len(t["change"]["sequence"]) == 6
    c.cancel(t["id"])
    t = _say(c, "make the bridge instrumental with its own music", {"song": HAIL, "arrangement": ""})        # its label taken off: the whole song
    assert len(t["change"]["sequence"]) == len(have)
    c.cancel(t["id"])
    assert not model.asked
    told = lambda say, **more: [p.get("name") or p["text"] for p in chat.pointed([{"text": say}], at(0, **more))]
    assert told("is this week here in the list") == ["is this week here in the list"] and told("use this verse for the intro") == ["use this verse for the intro"]
    assert not chat.sections_for(root, "make this section instrumental", at(0)) and chat.sections_for(root, "make this section ch 2", at(0))
    assert told("play it from here to the end") == ["play it from ", "Chorus", " to the end"]


def _rename(root, names):  # noqa: F811
    """Hail's sections, called something else in its set."""
    f = root / "Library" / HAIL / "MultiTrack.als"
    xml = gzip.decompress(f.read_bytes()).decode()
    have = iter(names)
    swap = {"Verse 1", "Verse 2", "Chorus", "Instrumental", "Bridge", "Ending"}
    xml = re.sub(r'<Name Value="([^"]*)" />', lambda m: f'<Name Value="{next(have)}" />' if m.group(1) in swap else m.group(0), xml)
    f.write_bytes(gzip.compress(xml.encode()))


@pytest.mark.parametrize("names", [["Verse 1", "Chorus 1", "Verse 2", "Chorus 2A", "Chorus 2B", "Bridge", "Chorus 3", "Ending"],
                                   ["Verse 1", "Chorus 1", "Verse 2", "Chorus 2", "Chorus 2", "Bridge", "Chorus 3", "Ending"]])
def test_an_answered_question_is_never_asked_again(root, model, names):  # noqa: F811
    _rename(root, names)
    have = chat.song_sections(root, HAIL)["sections"]
    assert [x["name"] for x in have][3:5] in (["Chorus 2A", "Chorus 2B"], ["Chorus 2", "Chorus 2 (2nd time)"])
    _hail(root, [{"name": x, "audio": i} for i, x in enumerate(names, 1)])
    c = chat.Chat(root)
    for n in (4, 5):                                    # picked from the list: that one, and no question about where
        chip = {"section": n, "name": have[n - 1]["name"], "song": HAIL}
        for parts in ([{"text": "add a turnaround after "}, chip], [{"text": "add a turnaround after"}, chip], [{"text": "add a turnaround "}, chip]):
            t = _say(c, parts, {"song": HAIL})
            assert t["text"] == f"Which section should the turnaround after {chat.play(chip['name'], [x['name'] for x in have])} use?", parts
    assert [a["label"] for a in t["ask"]] == [chat.play(x["name"], [y["name"] for y in have]) for x in have]
    _say(c, next(a for a in t["ask"] if a["label"] == have[4]["name"])["send"])
    t = _say(c, "all of it")
    assert t["change"]["sequence"][5]["name"] == "Turnaround" and t["change"]["sequence"][5]["audio"] == 5
    c.cancel(t["id"])
    if names[3] == "Chorus 2":                          # typed, it could be either: asked once, and the first is the first
        t = _say(c, "add a turnaround to hail after ch 2")
        assert t["text"] == "After which chorus?" and [a["label"] for a in t["ask"]] == ["After Chorus 2 (1st time)", "After Chorus 2 (2nd time)"]
        for i, which in enumerate(("1st", "2nd")):
            t = _say(c, "add a turnaround to hail after ch 2")
            assert _say(c, t["ask"][i]["send"])["text"] == f"Which section should the turnaround after Chorus 2 ({which} time) use?"
            assert _say(c, "the bridge")["text"] == "All of Bridge, or only some of its bars?"
            t = _say(c, "the first 2 bars")
            assert [x.get("bars") if isinstance(x, dict) else None for x in t["change"]["sequence"]].index(2) == 4 + i
            c.cancel(t["id"])
    cur = si.load_settings(root / "Library" / HAIL)
    plays = [{"name": names[i - 1], "audio": i} for i in (1, 2, 4, 6, 4, 8)]
    si.save_settings(root / "Library" / HAIL, dict(cur, arrangements=[dict(a, sequence=plays) if a["name"] == "Weekend" else a for a in cur["arrangements"]]))      # one section the arrangement plays twice
    t = _say(c, f"add a turnaround to hail after {names[3]}")
    assert t["text"] == "After which chorus?" and len(t["ask"]) == 2 and all(a["label"].startswith(f"After {names[3]} ") for a in t["ask"])
    _say(c, t["ask"][1]["send"])
    _say(c, "the bridge")
    t = _say(c, "all of it")
    assert t["change"]["then"][5][0] == "Turnaround (Bridge music)" and len(t["change"]["then"]) == 7
    c.cancel(t["id"])
    si.save_settings(root / "Library" / HAIL, cur)
    # every question, answered with each of its own buttons, gets somewhere
    for say in ("add a turnaround to hail after a chorus", "make a chorus in hail an instrumental", "use hail as a tag", "use a chorus as the intro to hail", "use the first 2 bars of a chorus for the bridge in hail",
                "borrow 2 bars from the bridge for a chorus in hail", "use chorus 2 dynamics for the bridge in hail", "use a chorus dynamics for the bridge in hail", "make the bridge in hail instrumental with a chorus's music"):
        first = _say(c, say)
        assert not model.asked, say
        for k in range(len(first.get("ask") or [])):
            t, seen = first if not k else _say(c, say), []
            while t.get("ask"):
                assert t["text"] not in seen, (say, seen)
                seen.append(t["text"])
                t = _say(c, t["ask"][min(k, len(t["ask"]) - 1) if len(seen) == 1 else 0]["send"])
            assert t["text"] != chat.AGAIN and (t.get("change") or "already" in t["text"] or "only" in t["text"]), (say, k, seen, t["text"])
            if t.get("change"):
                c.cancel(t["id"])
    assert not model.asked


def _service_folder(root):  # noqa: F811
    return actions.read_service(root)["service"]


# ---- mixes ---------------------------------------------------------------------------------------

def _mixes(root):  # noqa: F811
    cur = si.load_settings(root / "Library" / HAIL)
    return cur.get("mixes") or [], cur.get("default_mix")


def test_a_mix_is_shown_then_saved_used_and_taken_back(root, model):  # noqa: F811
    c = chat.Chat(root)
    before, settings = _state(root), si.load_settings(root / "Library" / HAIL)
    model.says = [("propose_mix", {"song": HAIL, "name": "Soft", "off": ["the drums"], "levels": [{"track": "piano", "db": -6}]})]
    t = _say(c, "make a mix of hail with the drums off and the piano quieter")
    assert "Its tracks: Drums, Piano. Its mixes: none yet." in model.asked[0]["messages"][-1]["content"]
    assert t["text"] == "In this mix: no Drums, Piano 6 dB quieter. Everything else plays as it was recorded."
    ch = t["change"]
    assert ch["tracks"] == {"Drums": {"on": False}, "Piano": {"db": -6.0}} and ch["used"] and ch["first"]
    assert ch["rows"][0] == {"name": "Drums", "on": False, "db": 0, "was_on": True, "was_db": 0}
    assert _state(root) == before and si.load_settings(root / "Library" / HAIL) == settings       # nothing saved yet
    c.apply(t["id"])
    assert _mixes(root) == ([{"name": "Soft", "tracks": {"Drums": {"on": False}, "Piano": {"db": -6.0}}}], "Soft")
    assert _state(root)["songs"]["b"]["mix"] == "Soft"
    c.undo(t["id"])
    assert _mixes(root) == ([], None) and "mix" not in (_state(root).get("songs") or {}).get("b", {})


def test_a_mix_with_nothing_said_is_shown_with_every_track_on_then_changed(root, model):  # noqa: F811
    c = chat.Chat(root)
    model.says = [("propose_mix", {"song": "hail"}), ("propose_mix", {"song": "hail", "only": ["piano"]})]
    first = _say(c, "create a new mix for hail")
    assert first["text"].startswith("This mix starts with every track on.") and first["change"]["name"] == "New mix"
    second = _say(c, "just the keys part")
    assert "a mix with every track on. Not applied yet." in model.asked[1]["messages"][-2]["content"]
    assert "Its tracks: Drums, Piano" in model.asked[1]["messages"][-1]["content"]            # still about the mix
    assert second["change"]["tracks"] == {"Drums": {"on": False}}
    assert [x["change"]["status"] for x in c.state()["turns"] if x.get("change")] == ["replaced", "new"]


def test_which_tracks_are_meant():
    t = ["Drums", "Drum Loop", "Bass", "Synth Bass", "Acoustic", "EG 1", "EG 2", "Keys", "Lead", "BGV 1", "Bass Vocal", "Choir"]
    said = {"the electrics": ["EG 1", "EG 2"], "electric guitars": ["EG 1", "EG 2"], "guitars": ["Acoustic", "EG 1", "EG 2"], "drums": ["Drums"], "eg 2": ["EG 2"],
            "bass": ["Bass"], "bgvs": ["BGV 1", "Bass Vocal", "Choir"], "vocals": ["Lead", "BGV 1", "Bass Vocal", "Choir"], "loops": [], "keys": ["Keys"], "tuba": []}
    got = {k: chat.tracks_meant(k, t) for k in said}
    assert got.pop("loops") == ["Drum Loop"] and got == {k: v for k, v in said.items() if k != "loops"}


def test_it_stops_asking_the_same_question(root, model):  # noqa: F811
    c = chat.Chat(root)
    ask = "Which arrangement would you like to use for the mix?"
    model.says = [ask, ask, ("propose_mix", {"song": "hail"})]
    assert _say(c, "create a new mix for hail")["text"] == ask
    assert _say(c, "the whole song")["change"]["kind"] == "mix"                 # told that it had asked, it acts
    assert "you asked that already" in model.asked[2]["messages"][-1]["content"]
    c.clear()
    model.says = [ask, ask, ask]
    _say(c, "create a new mix for hail")
    assert _say(c, "the whole song")["text"] == chat.STUCK


# ---- past services, from Planning Center ---------------------------------------------------------

@pytest.fixture
def church(monkeypatch):
    """A Planning Center with Hail played on four past Sundays and one to come. `plans`: id -> (date, key, notes, team)."""
    class Church:
        asked = []
        titles = {"1": "Hail (Live)", "2": "Hail The Morning", "3": "Morning Road"}
        plans = {"95": ("2099-01-04", "B", [], []),
                 "94": ("2026-11-29", "A", [("Leader", "Mark")], [("Robin Reed", "Vocals", "C"), ("Mark Hill", "Vocals", "C")]),
                 "93": ("2026-11-22", "Bb", [], [("Robin Reed", "Vocals", "D")]),
                 "92": ("2026-11-08", "G", [], [("Robin Reed", "Vocals", "C"), ("Ann Lee", "Drums", "C")]),
                 "91": ("2026-09-06", "F", [("Vocals", "robin leading, big ending")], [])}

    c = Church()
    c.asked, c.plans = [], dict(Church.plans)
    rel = lambda **k: {n: {"data": {"type": n, "id": i}} for n, i in k.items()}

    c.last = "2026-11-29T17:00:00Z"

    def get(self, url, **params):
        c.asked.append(url)
        part = url.strip("/").split("/")
        if url == "/songs":
            return {"data": [{"type": "Song", "id": i, "attributes": {"title": t, "last_scheduled_at": c.last if i == "1" else None}} for i, t in c.titles.items()]}
        if url == "/service_types":
            return {"data": [{"type": "ServiceType", "id": i, "attributes": {"name": n}} for i, n in (("7", "Sunday"), ("8", "Youth"))]}
        assert part[-1] != "song_schedules"                       # only the services to come: it found nothing in a real account
        if part[-1] == "plans":                                   # as if "before" did nothing: the one to come is there too
            return {"data": [{"type": "Plan", "id": p, "attributes": {"dates": d, "sort_date": d + "T17:00:00Z"}} for p, (d, *_) in c.plans.items()] if part[1] == c.kind else []}
        _, key, notes, team = c.plans[part[3]]
        if part[-1] == "team_members":
            return {"data": [{"type": "PlanPerson", "id": str(i), "attributes": {"name": n, "team_position_name": pos, "status": st}} for i, (n, pos, st) in enumerate(team)]}
        me = "i" + part[3]
        return {"data": [{"type": "Item", "id": me, "attributes": {"title": "Hail", "item_type": "song", "key_name": key}, "relationships": rel(song="1")},
                         {"type": "Item", "id": "other", "attributes": {"title": "Something Else", "item_type": "song"}, "relationships": rel(song="9")},
                         {"type": "Item", "id": "talk", "attributes": {"title": "Message", "item_type": "item"}, "relationships": {}}],
                "included": [{"type": "ItemNote", "id": str(i), "attributes": {"category_name": a, "content": b}, "relationships": rel(item=me)} for i, (a, b) in enumerate(notes)]
                + [{"type": "ItemNote", "id": "x", "attributes": {"category_name": "Leader", "content": "Robin"}, "relationships": rel(item="other")}]}
    c.kind = "7"
    monkeypatch.setattr(pc.Client, "get", get)
    monkeypatch.setattr(pc, "load_oauth", lambda: {"access_token": "T", "expires_at": 4e9})
    monkeypatch.setattr(past, "_SONGS", {})
    monkeypatch.setattr(past, "_READ", {})
    monkeypatch.setattr(past, "_TEAM", {})
    monkeypatch.setattr(past, "_PLANS", {})
    return c


def test_who_sang_it_last_goes_by_the_schedule_and_says_so_then_by_a_note(root, model, church):  # noqa: F811
    c = chat.Chat(root)
    model.says = [("last_played", {"song": HAIL, "person": "Robin"})]
    t = _say(c, "what key did Robin sing hail in last time?")
    # not the 29th, which Mark led, nor the 22nd, which Robin declined, nor the one to come
    assert past.last_played("hail", "Robin") == ("Probably G, on 2026-11-08 (Sunday). Robin was scheduled for Vocals that day, but no note says who led the song. "
                                                 "The last time a note names Robin: F, on 2026-09-06 (Sunday). The song’s note says “robin leading, big ending”.")
    assert t["text"] == "Probably G, on 2026-11-08 (Sunday). Robin was scheduled, but no note says who led. Robin led it on 2026-09-06 (Sunday), in F."
    assert [r[:3] for r in t["table"]["rows"]] == [["2026-11-08", "Not noted", "G"], ["2026-09-06", "Robin", "F"]] and t["table"]["on"] == 0
    assert len(model.asked) == 1 and not t.get("change")                   # the model doesn't get to reword it
    church.plans["92"] = ("2026-11-08", "G", [("", "Robin")], [])
    past._READ.clear(), past._TEAM.clear(), past._PLANS.clear()
    assert past.last_played("hail", "Robin") == "G, on 2026-11-08 (Sunday). The song’s note says “Robin”."


def test_when_it_was_last_played_and_by_nobody_by_that_name(root, model, church):  # noqa: F811
    assert past.last_played("Hail") == "You last played Hail (Live) on 2026-11-29 (Sunday), in A. The song’s note says “Mark”."
    assert past.last_played("Hail", "Zoe").startswith("I didn’t find Zoe with Hail (Live), in its notes or on the schedule. I looked at the last 4 times")
    assert past.last_played("Morning Road") == "I didn’t find Morning Road in your last 4 services, back to 2026-09-06."


def test_past_services_are_read_once_and_an_old_song_from_its_last_date(root, model, church, monkeypatch):  # noqa: F811
    church.last = "2026-11-08T17:00:00Z"                                  # every service counts, whatever date the song gives
    assert "on 2026-11-29 (Sunday), in A" in past.last_played("Hail")
    church.asked.clear()
    past.last_played("Hail")
    assert not any(u.endswith("/items") for u in church.asked)          # read already
    monkeypatch.setattr(past, "LOOK", 0)
    assert past.last_played("Hail") == "I didn’t find Hail (Live) in any past service I can see in Planning Center."


def test_past_services_are_kept_on_this_mac_once_settled(root, model, church, monkeypatch):  # noqa: F811
    def again():                                                          # as if Bridgework was closed and opened
        for x in ("_READ", "_TEAM", "_PLANS", "_SONGS"):
            monkeypatch.setattr(past, x, {})
        monkeypatch.setattr(past, "_OLD", {"songs": set(), "team": set()})
        monkeypatch.setattr(past, "_from", None)
        church.asked.clear()
        return past.last_played("hail", "Robin")
    lately = (datetime.date.today() - datetime.timedelta(days=2)).isoformat()
    church.plans["96"] = (lately, "D", [("Leader", "Mark")], [("Mark Hill", "Vocals", "C")])
    first = again()
    assert first.startswith("Probably G, on 2026-11-08") and len([u for u in church.asked if u.endswith("/items")]) == 5
    assert json.loads(past.path().read_text())["songs"].keys() == {"91", "92", "93", "94"} and past.path().stat().st_mode & 0o77 == 0
    assert again() == first                                               # only the one that may still be changed is read again
    assert [u for u in church.asked if u.endswith(("/items", "/team_members"))] == ["/service_types/7/plans/96/items"]
    past.path().write_text("not json")
    assert again() == first


def test_a_question_after_one_about_the_past_goes_on_from_it(root, model, church):  # noqa: F811
    c = chat.Chat(root)
    model.says = [("last_played", {"song": HAIL})]
    first = _say(c, "when did we last play hail")["text"]
    assert first == "Mark led Hail (Live) in A on 2026-11-29."
    church.asked.clear()
    # the model gives the song that's open and leaves the name out: still Hail, and Robin
    model.says = ["Robin sang it in D.", ("last_played", {"song": "Morning Road"})]
    t = _say(c, "what key robin sung it in")["text"]
    assert t.startswith("Probably G, on 2026-11-08 (Sunday). Robin was scheduled, but")
    assert not any(u.endswith(("/items", "/7/plans", "/94/team_members")) for u in church.asked)        # what was read isn't read again
    model.says = [("last_played", {"song": "hail"})]
    assert "on 2026-11-29" in _say(c, "what key did we last do it in")["text"]                   # "we": not Robin any more
    for day in ("2026-11-22", "2026-11-08", "2026-09-06"):
        model.says = [("last_played", {"song": "hail"})]
        assert f"on {day}" in _say(c, "and when did we do it before that?")["text"]
    model.says = [("last_played", {"song": "hail"})]
    assert _say(c, "and before that?")["text"] == "I didn’t find Hail (Live) before that in the services I looked through."
    # another song that they name is another song, and this weekend isn't the past
    model.says = [("last_played", {"song": "Morning Road"})]
    assert "I didn’t find Morning Road" in _say(c, "when did we last play morning road")["text"]
    model.says = ["It’s in C."]
    assert _say(c, "what key is it in this weekend?")["text"] == "It’s in C."


def test_a_busy_planning_center_is_waited_for(root, model, church, monkeypatch):  # noqa: F811
    real, busy, slept = pc.Client.get, ["once"], []
    def get(self, url, **k):
        if url.endswith("/items") and busy:
            busy.pop()
            raise urllib.error.HTTPError(url, 429, "slow down", {"Retry-After": "3"}, None)
        return real(self, url, **k)
    monkeypatch.setattr(pc.Client, "get", get)
    monkeypatch.setattr(past.time, "sleep", slept.append)
    assert "in A" in past.last_played("Hail") and slept == [3]


def test_a_tag_is_named_and_the_last_full_one_given_too(root, model, church, monkeypatch):  # noqa: F811
    """The song in several kinds of service, last as a tag, with one to come."""
    play = lambda key, arrangement="Default Arrangement", item="Hail", song="1", title="Hail (Live)", notes=(): {
        "song_id": song, "title": title, "item": item, "arrangement": arrangement, "key": key, "notes": list(notes)}
    plans = {("7", "4"): ("2099-01-03", [play("F")]), ("8", "3"): ("2026-12-20", [play("B", "Tag")]),
             ("7", "2"): ("2026-10-04", [play("A", "Full with tag", notes=[("", "tag the chorus twice")])]),
             ("8", "1"): ("2026-10-04", [play("G")]), ("7", "0"): ("2026-09-06", [play("C")])}
    monkeypatch.setattr(pc, "plans_before", lambda c, t, before: [pc.Plan(p, t, "", d, d + "T17:00:00Z") for (k, p), (d, _) in plans.items() if k == t and d < before])
    monkeypatch.setattr(pc, "plan_songs", lambda c, t, p: plans[t, p][1])
    monkeypatch.setattr(pc, "plan_team", lambda c, t, p: [])
    who = " Planning Center doesn’t say who led it."
    full = f" The last full one was 2026-10-04 (Sunday), in A. The same day, Youth in G.{who}"
    assert past.last_played("Hail") == f"You last played Hail (Live) on 2026-12-20 (Youth), as a tag, in B.{who}{full}"
    # "last time" is at this service, unless they name another, ask about any, or it never had it
    sunday = f"You last played Hail (Live) on 2026-10-04 (Sunday), in A.{who}"
    assert past.last_played("Hail", here="sunday") == past.last_played("Hail", here="7") == sunday
    assert "2026-12-20 (Youth)" in past.last_played("Hail", text="when did youth last do hail", here="sunday")
    assert "2026-12-20 (Youth)" in past.last_played("Hail", text="last time in any service", here="sunday")
    c = chat.Chat(root)
    model.says = [("last_played", {"song": HAIL})]
    t = _say(c, "what key did we do hail in last time")
    assert t["text"] == "You last played Hail (Live) in A on 2026-10-04." and t["table"]["rows"][0] == ["2026-10-04", "Not noted", "A", "Full with tag"]
    told = {}
    past.last_played("Hail", told=told)
    assert told["shown"]["line"] == "You last played Hail (Live) in B on 2026-12-20 (Youth), as a tag. The last full one was 2026-10-04 (Sunday), in A."
    assert [r[0] for r in told["shown"]["table"]["rows"]] == ["2026-12-20 · Youth", "2026-10-04 · Sunday", "2026-10-04 · Youth", "2026-09-06 · Sunday"]
    kept = {k: plans.pop(k) for k in (("7", "2"), ("7", "0"))}
    past._READ.clear(), past._TEAM.clear(), past._PLANS.clear()
    assert past.last_played("Hail", here="sunday").startswith("I didn’t find Hail (Live) in Sunday. In your other services: you last played Hail (Live) on 2026-12-20 (Youth)")
    plans.update(kept)
    for x in (play("B", item="Hail (Tag)"), play("B", notes=[("", "tag only")]), play("B", item="Morning Road / Hail (Live) tag", song="3", title="Morning Road")):
        plans["8", "3"] = ("2026-12-20", [x])
        past._READ.clear(), past._TEAM.clear(), past._PLANS.clear()
        assert ", as a tag, in B." in past.last_played("Hail") and full in past.last_played("Hail")
    plans["8", "3"] = ("2026-12-20", [play("B", "Tag", notes=[("Leader", "Robin")])])
    plans["7", "0"] = ("2026-09-06", [play("C", notes=[("Leader", "Robin")])])
    past._READ.clear(), past._TEAM.clear(), past._PLANS.clear()
    assert past.last_played("Hail", "Robin", here="sunday") == ("B, on 2026-12-20 (Youth), as a tag. The song’s note says “Robin”. "
                                                "For the full song: C, on 2026-09-06 (Sunday). The song’s note says “Robin”.")


TEAM = [{"name": "Robin Reed", "position": "Vocals"}, {"name": "Mark Hill", "position": "Vocals"}, {"name": "Ann Lee", "position": "Drums"}]


LISTED = ("Lead: Robin\nAlto: Nikki (Below Robin)\nSoprano: Jo (Above Robin)\nTenor: Mark (Below Nikki)\n\nDouble Chorus\nDown Chorus\n\n"
          "I will build a big intro. It's a tag but it flows right in.\n\nIntro\n| E / / / | A / / C#m | B / / / |")


def test_who_led_comes_from_the_lead_line_and_not_everyone_named(root, model, church):  # noqa: F811
    team = [("Robin Reed", "Vocals", "C"), ("Nicole Fox", "Vocals", "C"), ("Mark Hill", "Vocals", "C"), ("Jo Day", "Vocals", "C")]
    church.plans["94"] = ("2026-11-29", "A", [("", LISTED)], team)
    church.plans["93"] = ("2026-11-22", "Bb", [], team)
    c = chat.Chat(root)
    model.says = []
    asked = len(model.asked)
    t = _say(c, "who sang hail last time?")
    assert t["text"] == "Robin led Hail (Live) in A on 2026-11-29." and len(model.asked) == asked                      # nothing for the model to work out
    assert t["table"]["note"] == "2026-11-29: Nikki on alto, Jo on soprano and Mark on tenor."
    t = _say(c, "and who sang it before that?")
    assert t["text"].startswith("Before that, you played Hail (Live) in Bb on 2026-11-22. Nothing written on the song says who led it.")
    assert not any(n in chat.spelled(t) for n in ("Nicole", "Jo"))                                                    # never everyone who was scheduled


def test_the_table_reads_few_more_services(root, model, church, monkeypatch):  # noqa: F811
    monkeypatch.setattr(past, "WORTH", 0)
    told = {}
    past.last_played("Hail", told=told)
    assert len(told["shown"]["table"]["rows"]) == 4                                                       # read together with the latest
    church.plans = {str(900 - i): (f"{datetime.date(2026, 11, 29) - datetime.timedelta(days=7 * i)}", "A", [], []) for i in range(12)}
    for more, n in ((0, 4), (past.LOOK, 4)):                                                             # with enough, more only if they're here already
        past._READ.clear(), past._TEAM.clear(), past._PLANS.clear()
        monkeypatch.setattr(past, "WORTH", more)
        past.last_played("Hail", told=told)
        assert len(told["shown"]["table"]["rows"]) == n


def test_the_year_is_said_when_its_a_while_ago():
    ago = lambda n: datetime.date.today() - datetime.timedelta(days=n)
    for n, year in ((30, False), (400, True)):
        d = ago(n)
        for short in (False, True):
            said = past.day(f"{d:%B} {d.day}, {d.year}", d.isoformat(), short)
            assert (str(d.year) in said) == year and said.startswith(f"{d:%b} " if short else f"{d:%B} ")


def test_a_table_is_told_to_the_model_in_words():
    assert chat.spelled({"text": "Two songs.", "table": {"head": ["Song", "Key"], "rows": [["Hail", "C"], ["Road", "D"]], "note": "So."}}) == "Two songs.\nHail, key C\nRoad, key D\nSo."


def test_a_made_up_past_is_never_shown(root, model, church):  # noqa: F811
    c = chat.Chat(root)
    model.says = ["Robin last sang it in C.", "It was in the key of C."]
    assert _say(c, "what key did Robin sing hail in last time?")["text"] == chat.NOT_LOOKED_UP
    model.says = ["Robin last sang it in C.", ("last_played", {"song": "hail", "person": "Robin"})]
    assert "Probably G" in _say(c, "what key did Robin sing hail in last time?")["text"]


def test_every_song_written_out_is_shown_as_a_table(root, model):  # noqa: F811
    from bridgework import in_service
    use = {"service": "", "item": "", "song": ""}
    titles = [r["title"] for r in in_service.Service(root, use).items if r["song"]]
    assert in_service.lists(root, use, "You have " + ", ".join(titles) + ".") == (len(set(titles)) > 2) and not in_service.lists(root, use, f"{titles[0]} is in C.")


def test_which_song_is_meant():
    songs = [{"id": str(i), "title": t} for i, t in enumerate(["All Hail King Jesus", "All Hail the Power", "Goodness", "I Speak Jesus", "I Speak Jesus (Live)"])]
    with pytest.raises(ValueError, match="All Hail King Jesus, All Hail the Power. Which one"):
        past.find(songs, "all hail", "what key was all hail in", [])
    assert past.find(songs, "all hail", "what key was all hail in", ["All Hail King Jesus (Live)"])[1] == ["0"]
    assert past.find(songs, "I Speak Jesus", "when did we do it", [])[1] == ["3", "4"]
    assert past.find(songs, "Goodness", "who sang I speak Jesus last", [])[1] == ["3", "4"]      # the model picked the selected song
    with pytest.raises(ValueError, match="couldn’t find Nope"):
        past.find(songs, "Nope", "nope", [])


def test_planning_center_out_of_reach_is_said_plainly(root, model, church, monkeypatch):  # noqa: F811
    c = chat.Chat(root)
    monkeypatch.setattr(pc, "load_oauth", lambda: None)
    model.says = [("last_played", {"song": "hail"}), ("last_played", {"song": "hail"})]
    assert "Sign in in Settings > Profile" in _say(c, "when did we last play hail")["text"]
    monkeypatch.setattr(pc, "load_oauth", lambda: {"access_token": "T", "expires_at": 4e9})
    def down(*a, **k):
        raise ConnectionError("no")
    monkeypatch.setattr(pc.Client, "get", down)
    assert _say(c, "when did we last play hail")["text"] == "Planning Center didn’t answer. Try again in a minute."


def test_hearing_a_request_for_another_intro():
    """Started at a section and carried on from there is another thing: coming back after the message, or a tag."""
    from bridgework import alt_intro
    for t in ("start from the turnaround then go to verse 1", "open hail with the down chorus instead of the regular intro", "intro should be the instrumental",
              "start with the down chorus then goes into verse 1", "play the turnaround in place of the intro", "chorus chords up front then verse 1",
              "for the intro do the turnaround", "have the intro be the last chorus", "use turnaround instead of intro"):
        assert alt_intro.wanted(t), t
    for t in ("start at the turnaround when we come back after the message", "start from the bridge", "tag from the bridge", "no intro this week",
              "skip the intro and start with verse 1", "how long is the intro", "turn the electrics off in the intro", "repeat the intro",
              "come back in at the bridge and go out"):
        assert not alt_intro.wanted(t), t


def test_leaving_out_the_intro_isnt_another_intro(root, model):  # noqa: F811
    _weekend(root, [{"name": "Intro", "audio": 5}, "Verse 1", "Chorus", "Ending"])
    c = chat.Chat(root)
    model.says = [("new_intro", {"song": HAIL, "made_from": "1"})]        # what Gemma 4 E4B asked for
    assert _plays(_say(c, "lose the intro on hail but keep everything else")["change"]) == ["Verse 1", "Chorus 1", "Ending"]


def test_leaving_out_the_right_parts(root, model):  # noqa: F811
    _weekend(root, ["Verse 1", "Chorus", "Bridge", "Chorus", "Ending"])
    c = chat.Chat(root)
    use = {"service": _service_folder(root), "item": "b", "song": HAIL}
    assert _plays(chat.change_parts(root, use, "", part=["Verse 2", "Bridge"])) == ["Verse 1", "Chorus 1", "Chorus 3", "Ending"]    # Verse 2 is out already
    for part in (["Verse 2"], ["Verse 2", "Instrumental"]):
        with pytest.raises(ValueError, match="has no .*It plays: Verse 1"):
            chat.change_parts(root, use, "", part=part)
    assert "named Chorus 3." in chat.missed(root, use, "end it on the bridge, no last chorus or ending", part=["ending"])
    assert 'with sections: ["Chorus 3", "Ending"], and nothing more' in chat.missed(root, use, "end it on the bridge, no last chorus or ending", part=["ending"])
    assert "also leaves out Chorus 3, which" in chat.over(root, use, "hail without the bridge and only verse 1", sections=[1, 2, 8])
    assert not chat.over(root, use, "hail from the bridge, no ending", sections=[6, 7])
    assert "keep Chorus 1" in chat.missed(root, use, "only needs one chorus", part=["Chorus 1", "Chorus 3"])
    assert not chat.missed(root, use, "only needs one chorus", part=["Chorus 3"])
    model.says = [("set_order", {"song": HAIL, "name": "Short", "sections": [1, 2]})]
    ch = _say(c, "use short for hail this sunday")["change"]
    assert ch["existing"] and ch["name"] == "Short"


def test_another_isnt_the_song_another_one_like_you(root, model, monkeypatch):  # noqa: F811
    """In one song, with one in the service whose title starts with an everyday word: the drop-down and the change stay on the open song."""
    real = actions.read_service

    def read(*a, **k):
        svc = real(*a, **k)
        for i in svc["items"]:
            i["title"] = {"Morning Road": "Another One Like You"}.get(i["title"], i["title"])
        return svc
    monkeypatch.setattr(actions, "read_service", read)
    other = next(i["song"] for i in read(root)["items"] if i["title"] == "Another One Like You")
    assert other and other != HAIL
    here = {"song": HAIL}
    assert chat.sections_for(root, "add another turnaround after ch 1", here)["song"] == HAIL
    assert chat._song_meant(root, "add a turnaround to another one like you after ch 1", here) == other
    c = chat.Chat(root)
    for say in ("add another turnaround after ch 1", [{"text": "add another turnaround after "}, {"section": 2, "name": "Chorus 1", "song": HAIL}]):
        t = _say(c, say, here)
        assert t["text"] == "Which section should the turnaround after Chorus 1 use?" and all(x["send"][0]["song"] == HAIL for x in t["ask"] if x["send"][0].get("song")), t
        assert c.used["song"] == HAIL
        c.clear()
    # the model's own guess at that song is put right, unless they pointed away from this one
    model.says = [("set_order", {"song": other, "sections": [4, 5, 6, 7, 8], "name": "Tag"})]
    assert _say(c, "play another chorus 2 through the end", here)["change"]["song"] == HAIL


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node")
def test_each_message_says_how_long_ago_it_was(root, model):  # noqa: F811
    c, began = chat.Chat(root), time.time()
    model.says = ["It’s in E."]
    _say(c, "what key is it in?")
    asked, said = [t["at"] for t in c.state()["turns"]]
    assert began <= asked <= said <= time.time()
    js = (Path(chat.__file__).parent / "chat_page.js").read_text()
    js = js[js.index("function chAgo("):js.index("const chWhen=")] + """
const at=new Date(2027,0,10,20,0),real=Date;globalThis.Date=class extends real{constructor(...a){a.length?super(...a):super(at)}static now(){return +at}};
console.log(JSON.stringify([-5,20,60,59*60,3600,23*3600,26*3600,45*3600,24*3600*5].map(s=>chAgo({at:at/1000-s}))))"""
    r = subprocess.run(["node", "-e", js], capture_output=True, text=True, timeout=60)
    assert json.loads(r.stdout) == ["just now", "just now", "1 minute ago", "59 minutes ago", "1 hour ago", "23 hours ago", "yesterday", "2 days ago", "5 days ago"], r.stderr
