"""Open BrOS pages off screen, listen to each over a private accessibility bus, and fail on what stays silent.

A page fails when something a person can press, fill in or read isn't spoken, or can't be reached by key.
Name pages to hear only those: `t_heard.py toggles hardware`. With HEAR=1 it prints what each page says.
"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import re
import shutil
import socket
import sys
import tempfile
import threading
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
import listen

TOGGLES, STUDIO = "studio/ui/toggles/shell.qml", "studio/ui/shell.qml"
WELCOME, PIPEUP = "welcome/ui/shell.qml", "pipeup/ui/shell.qml"
APPS, REOPEN = "apps/ui/shell.qml", "peaceout/lib/reopen.qml"
INSTALLER = "reader/test/installer_page.py"
PAGES = {
    "toggles": (TOGGLES, {}),
    "hardware": (TOGGLES, {"TOGGLES_PAGE": "hardware"}),
    "clock": (TOGGLES, {"TOGGLES_PAGE": "clock"}),
    "caps": (TOGGLES, {"TOGGLES_PAGE": "caps"}),
    "afterglow": (TOGGLES, {"TOGGLES_PAGE": "afterglow"}),
    "home base": (TOGGLES, {"TOGGLES_PAGE": "home-base"}),
    "notifications": (TOGGLES, {"TOGGLES_PAGE": "notifications"}),
    "launcher": (TOGGLES, {"TOGGLES_PAGE": "launcher"}),
    "popups": (TOGGLES, {"TOGGLES_PAGE": "osd"}),
    "studio": (STUDIO, {}),
    **{f"welcome {chapter}": (WELCOME, {"WELCOME_CHAPTER": chapter}) for chapter in ("hello", "deck", "sound", "apps", "done")},
    "apps": (APPS, {}),
    **{f"installer {name}": (INSTALLER, {"page": str(at)}) for at, name in enumerate(("hello", "wifi", "where", "disk", "you", "check"))},
    "reopen": (REOPEN, {"BROS_RETURN": "Firefox, Files and two terminals"}),
    "password dialog": (PIPEUP, {"kind": "secret", "title": "Join Wi-Fi", "prompt": "Password for Home"}),
    "question dialog": (PIPEUP, {"kind": "line", "title": "Name this deck", "prompt": "Name"}),
    "text dialog": (PIPEUP, {"kind": "text", "title": "What happened", "text": "The first line.\nThe second line."}),
}

# Every settings page a component brings, in the window it belongs to. One whose settings all live on other pages has none.
_pages = [json.loads(_file.read_text()) for _file in sorted(ROOT.glob("*/customize/*.json"))]
_lent = {(_from["page"], _key) for _page in _pages for _from in _page.get("borrow", []) for _key in _from["keys"]}
for _page in _pages:
    _own = [_opt["key"] for _part in _page.get("sections", []) for _opt in _part["options"]]
    if not _page.get("own_editor") and (not _own or any((_page["id"], _key) not in _lent for _key in _own)):
        _window = _page.get("window", "studio")
        PAGES[f"{_window} {_page['id']}"] = (STUDIO, {"STUDIO_PAGE": _page["id"], "STUDIO_SURFACE": _window})


def on_a_plain_window(path, folder):
    """A copy of a page that lives on the desktop's own layer, in an ordinary window: off screen has no layers."""
    page = Path(folder) / Path(path).parent.name
    shutil.copytree((ROOT / path).parent, page)
    shell = page / Path(path).name
    text = re.sub(r"^\s*(WlrLayershell\.\w+:|exclusionMode:|anchors \{ top: true).*\n(\s*: .*\n)?", "", shell.read_text(), flags=re.M)
    size = "" if re.search(r"PanelWindow \{[^{]*implicitWidth:|implicitWidth: card", text) else "\n        implicitWidth: 1600; implicitHeight: 1000"
    shell.write_text(text.replace("PanelWindow {", "FloatingWindow {" + size, 1))
    return shell


def ask(folder, request):
    """The program that asked for a dialog: sends the question and holds the line."""
    door = socket.socket(socket.AF_UNIX)
    door.bind(folder + "/ask")
    door.listen(1)
    lines = []

    def serve():
        lines.append(door.accept()[0])
        lines[0].sendall(json.dumps({"version": 1, "source": "Bro Signal", "root": str(ROOT), "font": "Inter", **request}).encode() + b"\n")

    threading.Thread(target=serve, daemon=True).start()
    return door, lines


def heard(name, folder, bridge):
    path, extra = PAGES[name]
    ear = listen.Ear(folder, bridge)
    try:
        home = Path(tempfile.mkdtemp(dir=os.environ["HOME"]))
        env = {**os.environ, "HYPRBRO_ROOT": str(ROOT), "HYPRBRO_NO_LIVE": "1",
               "STUDIO_SURFACE": "studio", "STUDIO_ADAPTIVE": "1", "STUDIO_BRO": str(ROOT / "bin/bro"), "HOME": str(home), **ear.environment(), **extra}
        for var, part in (("CONFIG", ".config"), ("DATA", ".local/share"), ("STATE", ".local/state"), ("CACHE", ".cache")):
            env[f"XDG_{var}_HOME"] = str(home / part)
            (home / part).mkdir(parents=True, exist_ok=True)
        pages = home / ".local/share/hyprbro/customize"
        pages.mkdir(parents=True)
        for page in ROOT.glob("*/customize/*.json"):
            (pages / page.name).write_text(page.read_text().replace("{root}", str(ROOT)))
        shell = ROOT / path
        if path == WELCOME:
            shell = on_a_plain_window(path, folder)
            env |= {"WELCOME_DIR": str(ROOT / "welcome"), "WELCOME_STATE": str(home), "WELCOME_BRO": str(ROOT / "welcome/test/fakebro.py"),
                    "WELCOME_ENGINE_ARGV": json.dumps([sys.executable, "-I", str(ROOT / "welcome/lib/welcome/__main__.py"), "serve"])}
        if path == PIPEUP:
            shell = on_a_plain_window(path, folder)
            held = ask(folder, extra)
            env = {k: v for k, v in env.items() if k not in extra} | {"PIPEUP_SOCKET": folder + "/ask"}
        if path == REOPEN:
            shell = on_a_plain_window(path, folder)
        if path == APPS:        # with the Apps suite's own Flatpak stand-in, never the real one
            (home / "bin").mkdir()
            (home / "bin/flatpak").symlink_to(ROOT / "apps/test/stub-tool.py")
            (home / "installed").write_text("app/org.videolan.VLC/x86_64/stable\n")
            env["PATH"] = f"{home / 'bin'}:/usr/bin:/bin"
        log = Path(folder) / "log"
        argv = ["qs", "-p", str(shell)]
        if path == INSTALLER:   # GTK, drawn on a display of its own. It must never reach the real sudo.
            tools = home / "stand-ins"
            tools.mkdir()
            for tool in ("sudo", "pkexec", "systemctl", "nmcli", "localectl"):
                (tools / tool).write_text("#!/bin/sh\nexit 1\n")
                (tools / tool).chmod(0o755)
            env = {k: v for k, v in env.items() if k not in ("LD_PRELOAD", "GTK_A11Y", "page")} | {
                "PATH": f"{tools}:{env['PATH']}", "STAND_INS": str(tools), "GDK_BACKEND": "broadway", "BROADWAY_DISPLAY": f":{5 + int(extra['page'])}"}
            door = Path(env["XDG_RUNTIME_DIR"]) / f"broadway{6 + int(extra['page'])}.socket"    # one each: two pages open at a time
            ear.start(["broadwayd", "-u", str(door), env["BROADWAY_DISPLAY"]], env, Path(folder) / "display")
            for _ in range(100):
                if door.exists():
                    break
                time.sleep(.1)
            argv = [sys.executable, "-B", str(shell), extra["page"]]
        page = ear.start(argv, env, log)
        # Studio fills its pages from the owners' answers. A page isn't heard until that's done.
        enough = 25 if path == STUDIO else 8 if path == WELCOME else 4
        rows = ear.settled(lambda r: (shown := sum(x["shown"] for x in r)) >= enough or shown >= 8 and not listen.silent(r),
                           90 if path == STUDIO else 25)
        missed = ear.unheard()
        ended = page.poll()
    finally:
        ear.close()
    wrong = [f"no name: {r['role']} (says {r['about']!r}, does {r['actions']})" for r in listen.silent(rows)]
    wrong += ["%(kind)s: %(at)s %(id)s %(w)sx%(h)s %(text)r" % u for u in sorted(missed, key=lambda u: (u["kind"], u["at"]))]
    wrong += [r["name"] for r in rows if r["name"].startswith("Page unavailable")]
    if len(rows) < 4 or ended is not None:
        wrong.append(f"the page never opened (exit {ended}): " + log.read_text()[-600:])
    return rows, wrong


def main(names):
    unknown = [n for n in names if n not in PAGES]
    if unknown:
        sys.exit(f"no page called {', '.join(unknown)}; there are: {', '.join(PAGES)}")
    names = names or list(PAGES)
    failed = 0
    with tempfile.TemporaryDirectory(dir=os.environ["XDG_RUNTIME_DIR"]) as work:
        bridge = listen.bridge(work + "/bridge")
        if bridge is None:
            print("heard: skipped, no compiler or Qt headers here")
            return 0
        # Each page has a process of its own: libatspi keeps one bus for its whole life.
        def one(name):
            import subprocess
            run = subprocess.run([sys.executable, "-B", __file__, "--one", name, f"{work}/{list(PAGES).index(name)}"], text=True,
                                 capture_output=True, env={**os.environ, "BROS_TEST_BRIDGE": bridge}, timeout=90)
            return name, run
        with ThreadPoolExecutor(2) as pool:
            for name, run in pool.map(one, names):
                print(run.stdout + run.stderr[-1500:] if run.returncode or os.environ.get("HEAR") else f"heard: {name}", flush=True)
                failed += run.returncode != 0
    print(f"heard: {len(names) - failed} of {len(names)} pages say everything on them")
    return 1 if failed else 0


if __name__ == "__main__":
    if sys.argv[1:2] == ["--one"]:
        rows, wrong = heard(sys.argv[2], sys.argv[3], os.environ["BROS_TEST_BRIDGE"])
        if os.environ.get("HEAR"):
            print(f"--- {sys.argv[2]}\n" + listen.said([r for r in rows if r["shown"] or os.environ["HEAR"] == "all"]))
        if wrong:
            print(f"SILENT on {sys.argv[2]}:\n  " + "\n  ".join(wrong))
        sys.exit(1 if wrong else 0)
    sys.exit(main(sys.argv[1:]))
