"""Pack the add-on for the Claude desktop app: python3 connect/claude/pack.py [folder] writes Bridgework.mcpb there
(dist/ if left out). It's a zip of this folder's files and tools.json, the list of actions as bridgework/actions.py has it.
Its version is Bridgework's own, which the Release workflow sets."""
import json
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))


def pack(dest: Path) -> Path:
    from bridgework import __version__, actions
    dest.mkdir(parents=True, exist_ok=True)
    out = dest / "Bridgework.mcpb"
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        about = json.loads((HERE / "manifest.json").read_text(encoding="utf-8"))
        z.writestr("manifest.json", json.dumps(dict(about, version=__version__), indent=2))
        z.write(HERE / "server.js", "server.js")
        z.writestr("tools.json", json.dumps(actions.listing(), indent=1))
    return out


if __name__ == "__main__":
    print(pack(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE.parents[1] / "dist"))
