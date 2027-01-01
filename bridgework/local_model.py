"""The model on this Mac that answers in the chat (chat.py): which one it is, getting it, and asking it.

Ollama runs it unless another program is picked (LM Studio, mlx-lm, llama.cpp: anything that answers
/v1/chat/completions). Either way it has to be on this Mac: no other address is taken, and Ollama's own cloud models are
left out. Settings > Local model installs Ollama with Homebrew and downloads a model; Bridgework starts Ollama when it's
needed and stops the one it started when it quits. What's picked is kept for this Mac ("local_model" in app.json).
"""
from __future__ import annotations

import atexit
import http.client
import json
import os
import re
import socket
import subprocess
import threading
import time
import urllib.parse
from typing import Dict, List, Optional

from . import spanish_engine
from .rehearsal import _tool

OLLAMA = "http://127.0.0.1:11434"
# what Settings offers; anything else Ollama has on this Mac can be picked too
MODELS = [
    {"id": "qwen3.5:9b", "name": "Qwen 3.5 9B", "bytes": 7_600_000_000, "about": "Recommended. It got the most right when tried with Bridgework."},
    {"id": "gemma4:e4b-it-qat", "name": "Gemma 4 E4B", "bytes": 6_100_000_000, "about": "The smallest. Gets more wrong than Qwen."},
    {"id": "gemma4:12b-it-qat", "name": "Gemma 4 12B", "bytes": 7_200_000_000, "about": "Bigger and slower. Gets more wrong than Qwen."},
]
CONTEXT = 16384                    # Ollama's own default (4096) is less than a service, a song and a few messages
KEEP = (0, 5, 30)                  # minutes it stays in memory after an answer
ANSWER_TIMEOUT = 600
LOCAL = ("localhost", "127.0.0.1", "::1")

_JOB = {"running": False, "kind": "", "model": "", "step": "", "line": "", "part": None, "error": ""}
_LOCK = threading.Lock()
_PULL: Optional["Call"] = None     # the download under way, so it can be stopped
_SERVER: Optional[subprocess.Popen] = None


class Stopped(Exception):
    """The person pressed Stop."""


class NotReady(ValueError):
    """There's no model to ask, or it can't be reached: says what to do about it."""


# ---- what's picked on this Mac -------------------------------------------------------------------

NOTES = 1500                       # letters of the person's own notes, sent with every message


def config() -> dict:
    from . import app
    c = app.load_config().get("local_model")
    c = c if isinstance(c, dict) else {}
    keep = c.get("keep")
    try:
        address = clean_address(c.get("address") or "")
    except ValueError:
        address = ""
    return {"model": str(c.get("model") or ""), "address": address, "think": bool(c.get("think")),
            "keep": keep if keep in KEEP and not isinstance(keep, bool) else 5,
            "notes": c["notes"][:NOTES] if isinstance(c.get("notes"), str) else ""}


def configure(values: dict) -> dict:
    """Save what's given of model, address, think, keep and notes."""
    from . import app
    new = config()
    if "address" in values:
        address = clean_address(str(values["address"] or ""))
        if address != new["address"]:
            new.update(address=address, model="")          # the other program has its own models
    if "model" in values:
        new["model"] = str(values["model"] or "").strip()
    if "think" in values:
        new["think"] = bool(values["think"])
    if "keep" in values:
        if values["keep"] not in KEEP or isinstance(values["keep"], bool):
            raise ValueError("Pick one of the times.")
        new["keep"] = values["keep"]
    if "notes" in values:
        notes = str(values["notes"] or "").strip()
        if len(notes) > NOTES:
            raise ValueError(f"Keep your notes under {NOTES:,} letters. The model follows short ones better.")
        new["notes"] = notes
    cfg = app.load_config()
    cfg["local_model"] = new
    app.save_config(cfg)
    return new


def clean_address(address: str) -> str:
    """http://host:port of another program on this Mac; "" for Ollama where it always is."""
    address = address.strip()
    if not address:
        return ""
    u = urllib.parse.urlsplit(address if "//" in address else "http://" + address)
    try:
        port = u.port
    except ValueError:
        port = None
    if u.scheme != "http" or u.hostname not in LOCAL:
        raise ValueError("It has to be a program on this Mac, such as http://localhost:1234. Nothing in the chat is sent anywhere else.")
    if not port:
        raise ValueError("The address needs its port, such as http://localhost:1234.")
    out = f"http://{'[::1]' if u.hostname == '::1' else u.hostname}:{port}"
    return "" if port == 11434 else out


# ---- talking to it -------------------------------------------------------------------------------

class Call:
    """One request to the program running the model. stop() ends it from another thread, which also makes it stop working."""

    def __init__(self, address: str, timeout: float = 5):
        u = urllib.parse.urlsplit(address)
        self.conn = http.client.HTTPConnection(u.hostname, u.port, timeout=timeout)
        self.stopped = False

    def open(self, method: str, path: str, body: Optional[dict] = None) -> http.client.HTTPResponse:
        try:
            if self.stopped:
                raise Stopped
            self.conn.request(method, path, None if body is None else json.dumps(body).encode(), {"Content-Type": "application/json"})
            r = self.conn.getresponse()
        except (OSError, http.client.HTTPException):
            if self.stopped:
                raise Stopped from None
            raise
        if r.status >= 400:
            raw = self.read(r)
            try:
                why = json.loads(raw)["error"]
                why = why.get("message") if isinstance(why, dict) else why
            except (ValueError, KeyError, TypeError):
                why = f"error {r.status}"
            raise ValueError(str(why))
        return r

    def read(self, r) -> bytes:
        try:
            return r.read()
        except (OSError, http.client.HTTPException):
            if self.stopped:
                raise Stopped from None
            raise

    def json(self, method: str, path: str, body: Optional[dict] = None) -> dict:
        try:
            got = json.loads(self.read(self.open(method, path, body)) or b"{}")
        except ValueError as e:
            if isinstance(e, json.JSONDecodeError):
                raise ValueError("The program running the model gave an answer Bridgework can't read.") from None
            raise
        finally:
            self.conn.close()
        return got if isinstance(got, dict) else {}

    def stop(self) -> None:
        self.stopped = True
        sock = self.conn.sock
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass


def _get(address: str, path: str) -> Optional[dict]:
    """What it says, or None when nothing answers there."""
    try:
        return Call(address, 2).json("GET", path)
    except (OSError, http.client.HTTPException, ValueError):
        return None


def _messages(messages: List[dict], ollama: bool) -> List[dict]:
    """The conversation as each kind of program takes it. Ours: {"role", "content", "calls": [{"id", "name", "args"}]}
    and {"role": "tool", "id", "name", "content"}."""
    out = []
    for m in messages:
        row = {"role": m["role"], "content": m.get("content") or ""}
        if m.get("calls"):
            row["tool_calls"] = [{"function": {"name": c["name"], "arguments": c["args"]}} if ollama else
                                 {"id": c["id"], "type": "function", "function": {"name": c["name"], "arguments": json.dumps(c["args"])}}
                                 for c in m["calls"]]
        if m["role"] == "tool":
            row.update({"tool_name": m["name"]} if ollama else {"tool_call_id": m["id"]})
        out.append(row)
    return out


def answer(messages: List[dict], tools: List[dict], hold: Optional[callable] = None) -> dict:
    """The model's next message: {"content", "calls": [{"id", "name", "args"}]}. `hold` is given the Call, to stop it."""
    c = config()
    if not c["model"]:
        raise NotReady("There's no model picked on this Mac yet. Settings > Local model sets one up.")
    ollama = not c["address"]
    if ollama:
        start_server()
    call = Call(c["address"] or OLLAMA, ANSWER_TIMEOUT)
    if hold:
        hold(call)
    fns = [{"type": "function", "function": t} for t in tools]
    try:
        if ollama:
            got = call.json("POST", "/api/chat", {
                "model": c["model"], "messages": _messages(messages, True), "tools": fns, "stream": False, "think": c["think"],
                "keep_alive": c["keep"] * 60, "options": {"num_ctx": CONTEXT, "temperature": 0, **({} if c["think"] else {"num_predict": 700})}})
            m = got.get("message")
        else:
            got = call.json("POST", "/v1/chat/completions", {
                "model": c["model"], "messages": _messages(messages, False), "tools": fns, "temperature": 0, "stream": False,
                "max_tokens": 3000 if c["think"] else 700, "chat_template_kwargs": {"enable_thinking": c["think"]}})
            m = ((got.get("choices") or [{}])[0] or {}).get("message")
    except (OSError, http.client.HTTPException) as e:
        raise NotReady("The model didn't answer in time." if isinstance(e, TimeoutError) else
                       f"Nothing answers at {c['address']}. Open the program that runs the model." if c["address"] else
                       "The model stopped before it answered. Try again; if it keeps happening, this Mac may be short on memory.") from None
    except ValueError as e:
        if ollama and "not found" in str(e):
            raise NotReady("The picked model isn't on this Mac any more. Settings > Local model downloads it again.") from None
        raise NotReady(f"The model couldn't answer: {e}") from None
    if not isinstance(m, dict):
        raise NotReady("The program running the model gave an answer Bridgework can't read.")
    calls = []
    for i, t in enumerate(m.get("tool_calls") or []):
        f = (t or {}).get("function") or {}
        args = f.get("arguments")
        if isinstance(args, str):
            try:
                args = json.loads(args or "{}")
            except ValueError:
                args = None
        calls.append({"id": str(t.get("id") or f"call{i}"), "name": str(f.get("name") or ""), "args": args if isinstance(args, dict) else {}})
    return {"content": re.sub(r"<think>.*?(</think>|$)", "", str(m.get("content") or ""), flags=re.S).strip(), "calls": calls}


# ---- Ollama itself -------------------------------------------------------------------------------

def start_server(wait: float = 20) -> None:
    """Make sure Ollama is running: one that is already is used as it is."""
    global _SERVER
    if _get(OLLAMA, "/api/version") is not None:
        return
    tool = _tool("ollama")
    if not tool:
        raise NotReady("Ollama, the program that runs the model, isn't on this Mac. Settings > Local model installs it.")
    with _LOCK:
        if _SERVER is None or _SERVER.poll() is not None:
            env = {**os.environ, "OLLAMA_HOST": "127.0.0.1:11434"}         # never open to the network
            _SERVER = subprocess.Popen([tool, "serve"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                       stderr=subprocess.DEVNULL, env=env)
    end = time.time() + wait
    while time.time() < end:
        if _get(OLLAMA, "/api/version") is not None:
            return
        if _SERVER.poll() is not None:
            break
        time.sleep(0.2)
    raise NotReady("Ollama is installed but didn't start.")


def stop_server() -> None:
    """Stop the Ollama that Bridgework started, when Bridgework quits."""
    global _SERVER
    p, _SERVER = _SERVER, None
    if p is not None and p.poll() is None:
        p.terminate()


atexit.register(stop_server)


def status(start: bool = False) -> dict:
    """For Settings > Local model. `start`: open Ollama if it's here, so what it has can be listed."""
    c = config()
    have = _tool("ollama") is not None
    why = ""
    if start and have and not c["address"]:
        try:
            start_server()
        except NotReady as e:
            why = str(e)
    rows: List[dict] = []
    loaded = None
    if c["address"]:
        got = _get(c["address"], "/v1/models")
        running = got is not None
        for m in (got or {}).get("data") or []:
            if isinstance(m, dict) and m.get("id"):
                rows.append({"id": str(m["id"]), "name": str(m["id"]), "bytes": None, "about": "", "have": True})
        if not running:
            why = f"Nothing answers at {c['address']}. Open the program that runs the model, and start its server."
    else:
        tags = _get(OLLAMA, "/api/tags")
        running = tags is not None
        mine: Dict[str, dict] = {str(m.get("model") or m.get("name")): m for m in (tags or {}).get("models") or []
                                 if isinstance(m, dict) and not m.get("remote_host") and not m.get("remote_model")}
        rows = [dict(m, have=m["id"] in mine, bytes=(mine.pop(m["id"], None) or {}).get("size") or m["bytes"]) for m in MODELS]
        rows += [{"id": k, "name": k, "bytes": m.get("size"), "about": "Already in Ollama.", "have": True} for k, m in sorted(mine.items())]
        for m in ((_get(OLLAMA, "/api/ps") if running else None) or {}).get("models") or []:
            if (m.get("model") or m.get("name")) == c["model"]:
                loaded = m.get("size")
    return {**c, "models": rows, "installed": have or running, "running": running, "brew": _tool("brew") is not None,
            "apple_silicon": spanish_engine.apple_silicon(), "why": why, "loaded": loaded,
            "ready": running and any(m["id"] == c["model"] and m["have"] for m in rows), "job": dict(_JOB)}


def _begin(kind: str, model: str, run) -> None:
    with _LOCK:
        if _JOB["running"]:
            raise ValueError("Something is already being installed or downloaded.")
        _JOB.update(running=True, kind=kind, model=model, step="Starting", line="", part=None, error="")
    def work():
        try:
            run()
        except Stopped:
            pass
        except (OSError, http.client.HTTPException, RuntimeError, ValueError) as e:
            _JOB["error"] = ("It didn't install. " if kind == "install" else "It didn't download. ") + (str(e) or "The connection was lost.")
        finally:
            _JOB["running"] = False
    threading.Thread(target=work, daemon=True).start()


def install() -> None:
    """Install Ollama with Homebrew."""
    brew = _tool("brew")
    if not brew:
        raise ValueError("Homebrew isn't on this Mac. Install it from brew.sh first.")
    def run():
        _JOB.update(step="Installing Ollama")
        spanish_engine._follow([brew, "install", "ollama"], {**os.environ, "NONINTERACTIVE": "1", "PATH": os.pathsep.join(
            [os.path.dirname(brew), os.environ.get("PATH", "/usr/bin:/bin")])}, _JOB)
        if not _tool("ollama"):
            raise RuntimeError("Homebrew finished, but Ollama isn't where Bridgework looks for it.")
        start_server()
    _begin("install", "", run)


def _offered(model: str) -> dict:
    m = next((m for m in MODELS if m["id"] == model), None)
    if m is None:
        raise ValueError("That isn't one of the models Bridgework offers.")
    return m


def download(model: str) -> None:
    """Download one of MODELS. It's picked when it's here, if no other is. What's there of a stopped one is kept by Ollama."""
    about = _offered(model)
    def run():
        global _PULL
        _JOB.update(step=f"Downloading {about['name']}")
        start_server()
        _PULL = Call(OLLAMA, 300)
        try:
            got: Dict[str, tuple] = {}
            r = _PULL.open("POST", "/api/pull", {"model": model, "stream": True})
            last = ""
            while True:
                try:
                    line = r.readline()
                except (OSError, http.client.HTTPException):
                    if _PULL.stopped:
                        raise Stopped from None
                    raise
                if not line:
                    break
                x = json.loads(line)
                if x.get("error"):
                    raise RuntimeError(str(x["error"]))
                last = str(x.get("status") or "")
                if x.get("digest") and x.get("total"):
                    got[x["digest"]] = (x.get("completed") or 0, x["total"])
                    _JOB["part"] = min(1.0, sum(a for a, _ in got.values()) / max(about["bytes"], sum(b for _, b in got.values())))
                elif got:
                    _JOB.update(part=None, step=f"Checking {about['name']}")
            if _PULL.stopped:
                raise Stopped
            if last != "success":
                raise RuntimeError("The connection was lost. Download it again to go on from where it stopped.")
        finally:
            _PULL.conn.close()
            _PULL = None
        if not config()["model"] and not config()["address"]:
            configure({"model": model})
    _begin("download", model, run)


def stop_download() -> None:
    if _PULL is not None:
        _PULL.stop()


def remove(model: str) -> None:
    """Take a model off this Mac."""
    start_server()
    Call(OLLAMA, 30).json("DELETE", "/api/delete", {"model": model})
    if config()["model"] == model:
        configure({"model": ""})


def unload() -> None:
    """Let go of its memory now."""
    c = config()
    if c["model"] and not c["address"] and _get(OLLAMA, "/api/version") is not None:
        Call(OLLAMA, 30).json("POST", "/api/generate", {"model": c["model"], "keep_alive": 0})


def try_it() -> dict:
    """Ask the picked model for one action, as the chat does: whether it can use them, and how long it takes."""
    tool = {"name": "read_song", "description": "Read a song's sections",
            "parameters": {"type": "object", "properties": {"song": {"type": "string"}}, "required": ["song"]}}
    t = time.time()
    got = answer([{"role": "system", "content": "You are the chat inside Bridgework. Use the actions you have."},
                  {"role": "user", "content": "What sections does the song Morning Road have?"}], [tool])
    return {"seconds": round(time.time() - t, 1), "works": any(c["name"] == "read_song" and "morning road" in str(c["args"].get("song", "")).lower()
                                                               for c in got["calls"])}
