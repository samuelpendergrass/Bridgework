# Scoring a local model for the chat

`cases.py` holds requests in the way Sam asks for things, each with its right answer. `fresh.py` holds more, worded in ways nobody had
tuned the chat for when they were written (`r1` to `r39`, then `g1` to `g28`): write new ones like these to measure a change fairly. `world.py` makes a stand-in Library and
services (made-up sections and tracks; nothing real is read). `run.py` sends each request through the real chat
(`bridgework/chat.py`) to a model running on this computer, and checks the change it shows. pytest doesn't run these: they need a model.

    llama-server -m <model.gguf> --port 9000 -c 16384 -np 1 --jinja
    python3 tests/local_model/run.py http://127.0.0.1:9000 /tmp/scores            # add only=tag,w1 for some of them, or think

Requests whose wording Bridgework hears itself never reach the model (their `calls` are empty), so leave those out when comparing models.

Each conversation is kept in the folder given, to read what the model was told and said. When Sam reports a request that went
wrong, add it to `cases.py` with the right answer before changing the instructions, and run the others again: a wording that
fixes one can break another.
