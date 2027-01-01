"""The local model behind the Spanish translation: is it on this Mac, installing it, and running it.

The packaged app can't import mlx-lm into itself, so Homebrew's `mlx-lm` is installed beside it
(Settings > Lyrics) and run as its own Python process, one JSON line in and one out per translation.
Running from source with `pip install mlx-lm` is used directly (lyric_translate). Nothing leaves the Mac;
installing downloads Homebrew's package and the model (about 4.5 GB) once.
"""
from __future__ import annotations

import importlib.util
import json
import os
import platform
import subprocess
import sys
import tempfile
import threading
from pathlib import Path
from typing import List, Optional

from .rehearsal import _tool

MODEL = "mlx-community/Qwen2.5-7B-Instruct-4bit"
MODEL_SIZE = "4.5 GB"

# run by Homebrew's Python, not Bridgework's
WORKER = r'''
import json, sys
from mlx_lm import load, generate
out, sys.stdout = sys.stdout, sys.stderr          # only answers go on stdout
model, tok = load(sys.argv[1])
print(json.dumps({"ready": True}), file=out, flush=True)
for line in sys.stdin:
    ask = json.loads(line)
    try:
        prompt = tok.apply_chat_template(ask["messages"], add_generation_prompt=True, tokenize=False)
        got = {"text": generate(model, tok, prompt=prompt, max_tokens=ask["max_tokens"], verbose=False)}
    except Exception as e:
        got = {"error": str(e)}
    print(json.dumps(got), file=out, flush=True)
'''
FETCH = "import sys\nfrom huggingface_hub import snapshot_download\nsnapshot_download(sys.argv[1])\nprint('Downloaded')"

_JOB = {"running": False, "step": "", "line": "", "error": ""}
_LOCK = threading.Lock()


def apple_silicon() -> bool:
    return sys.platform == "darwin" and platform.machine() == "arm64"


def homebrew_python() -> Optional[str]:
    """The Python inside Homebrew's mlx-lm."""
    brew = _tool("brew")
    if not brew:
        return None
    python = Path(brew).parent.parent / "opt" / "mlx-lm" / "libexec" / "bin" / "python"
    return str(python) if python.exists() else None


def in_process() -> bool:
    return importlib.util.find_spec("mlx_lm") is not None


def engine_ready() -> bool:
    return in_process() or homebrew_python() is not None


def model_ready(model: str = MODEL) -> bool:
    """Whether the model is already in this Mac's Hugging Face cache."""
    home = os.environ.get("HF_HOME") or str(Path.home() / ".cache" / "huggingface")
    repo = Path(os.environ.get("HF_HUB_CACHE") or Path(home) / "hub") / ("models--" + model.replace("/", "--"))
    if list(repo.glob("blobs/*.incomplete")):
        return False
    return any(snap.joinpath("config.json").is_file() and list(snap.glob("*.safetensors"))
               for snap in repo.glob("snapshots/*"))


def status() -> dict:
    return {"engine": engine_ready(), "model": model_ready(), "brew": _tool("brew") is not None,
            "apple_silicon": apple_silicon(), "size": MODEL_SIZE, "job": dict(_JOB)}


def _follow(cmd: List[str], env: dict, job: dict = _JOB) -> None:
    """Run one install step, keeping its latest line in `job`; raises with its last lines if it fails."""
    tail: List[str] = []
    with subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          env=env, text=True, errors="replace") as p:
        for line in p.stdout:                       # progress bars end their lines with \r, which text mode splits too
            if line.strip():
                tail = (tail + [line.strip()])[-4:]
                job["line"] = tail[-1][:200]
    if p.returncode:
        raise RuntimeError(" ".join(tail)[-400:])


def _run_install() -> None:
    try:
        env = {**os.environ, "NONINTERACTIVE": "1"}
        if not engine_ready():
            brew = _tool("brew")
            env["PATH"] = os.pathsep.join([str(Path(brew).parent), env.get("PATH", "/usr/bin:/bin")])
            _JOB.update(step="Installing the translator", line="Starting…")
            _follow([brew, "install", "mlx-lm"], env)
        python = homebrew_python() or (sys.executable if in_process() else None)
        if not python:
            raise RuntimeError("Homebrew finished, but mlx-lm isn't where Bridgework looks for it.")
        if not model_ready():
            _JOB.update(step=f"Downloading the model ({MODEL_SIZE})", line="Starting…")
            _follow([python, "-c", FETCH, MODEL], env)
    except (OSError, RuntimeError) as e:
        _JOB["error"] = f"It didn't install. {e}"
    finally:
        _JOB["running"] = False


def install() -> dict:
    """Start installing whatever is missing (the translator, then the model); status() follows it."""
    if not apple_silicon():
        raise ValueError("The translation model needs a Mac with Apple silicon.")
    if not engine_ready() and not _tool("brew"):
        raise ValueError("Homebrew isn't on this Mac. Install it from brew.sh first.")
    with _LOCK:
        if _JOB["running"]:
            raise ValueError("It's already installing.")
        _JOB.update(running=True, step="Starting", line="", error="")
    threading.Thread(target=_run_install, daemon=True).start()
    return status()


class Worker:
    """Homebrew's mlx-lm, kept running while there are lines to translate."""

    def __init__(self, python: str, model: str):
        self.log = tempfile.TemporaryFile(mode="w+", errors="replace")     # a pipe nobody reads would stall it
        self.p = subprocess.Popen([python, "-u", "-c", WORKER, model], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=self.log, text=True, encoding="utf-8")
        if not self._read().get("ready"):
            raise RuntimeError("The translation model didn't start.")

    def _read(self) -> dict:
        line = self.p.stdout.readline()
        if not line:
            self.log.seek(0)
            why = " ".join(self.log.read().split())[-400:]
            self.close()
            raise RuntimeError(f"The translation model stopped. {why}".strip())
        return json.loads(line)

    def generate(self, messages: List[dict], max_tokens: int) -> str:
        self.p.stdin.write(json.dumps({"messages": messages, "max_tokens": max_tokens}) + "\n")
        self.p.stdin.flush()
        got = self._read()
        if "error" in got:
            raise RuntimeError(got["error"])
        return got["text"]

    def close(self) -> None:
        if self.p.poll() is None:
            self.p.kill()
            self.p.wait()
