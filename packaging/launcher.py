"""Entry point of the packaged Mac app (Tracks Builder.app).

Double-click: open the app in the browser (starting it if it isn't running). If the first
run has no Tracks folder yet, ask for it with the normal Mac folder picker. With arguments
(e.g. from Terminal: "Tracks Builder.app/Contents/MacOS/Tracks Builder" import-song ...) it
behaves like `python3 -m tracksbuilder`.
"""
import os
import socket
import subprocess
import sys
import webbrowser

PORT = 8760


def already_running() -> bool:
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", PORT)) == 0


def pick_folder() -> str:
    script = ('POSIX path of (choose folder with prompt '
              '"Choose the Tracks folder (the one with Library in it, on the shared drive)")')
    r = subprocess.run(["osascript", "-e", script], capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 else ""


def main() -> None:
    # Finder passes a "-psn_…" argument on older macOS; it isn't a command.
    args = [a for a in sys.argv[1:] if not a.startswith("-psn")]
    if args:
        from tracksbuilder.cli import main as cli_main
        cli_main(args)
        return
    if already_running():
        webbrowser.open(f"http://127.0.0.1:{PORT}/")
        return
    from tracksbuilder import app
    folder = None
    if not app.load_config().get("root"):
        folder = pick_folder()
        if not folder:
            return
    try:
        app.serve(folder, PORT, True)
    except OSError as e:   # port taken by something else
        subprocess.run(["osascript", "-e", f'display alert "Tracks Builder can’t start" message "{e}"'])
    finally:
        sys.stdout.flush()
        os._exit(0)   # don't wait on background threads


if __name__ == "__main__":
    main()
