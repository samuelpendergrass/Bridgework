"""Pack the add-on for the Claude desktop app: python3 connect/claude/pack.py [folder] writes Bridgework.mcpb there
(dist/ if left out). It's a zip of this folder's files and tools.json, the list of actions as bridgework/actions.py has it."""
import json
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))


def pack(dest: Path) -> Path:
    from bridgework import actions
    dest.mkdir(parents=True, exist_ok=True)
    out = dest / "Bridgework.mcpb"
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name in ("manifest.json", "server.js"):
            z.write(HERE / name, name)
        z.writestr("tools.json", json.dumps(actions.listing(), indent=1))
    return out


if __name__ == "__main__":
    print(pack(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE.parents[1] / "dist"))
