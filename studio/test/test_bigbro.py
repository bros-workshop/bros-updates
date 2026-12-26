"""Offscreen Big Bro journey with a disposable, journaled settings owner."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
OWNER = """#!/usr/bin/python3 -IB
import json, os, sys
from pathlib import Path
args = sys.argv[1:]
with (Path.home() / "journal").open("a") as out:
    print(json.dumps(args), file=out)
path = Path.home() / "config/hyprbro/bigbro.json"
saved = json.loads(path.read_text())
if args == ["deck", "list", "--json"]:
    print("[]")
elif args == ["shelf", "get", "--studio-json"]:
    print("{}")  # The desktop map reads its meter preview on entry.
elif args[:1] == ["bigbro"] and args[1:] in (["backup"], ["brightness"], ["desk"]):
    print("Opened in the test fixture.")
elif args == ["bigbro", "get"]:
    print(json.dumps(dict(voice=False, hey_bro=False, t3_aloud=False, do_it=True, check_every_file=True,
                          wake_phrase="Hey Bro") | saved))
elif args[:3] == ["bigbro", "set", "wake_phrase"]:
    sys.path.insert(0, os.environ["HYPRBRO_ROOT"] + "/bigbro")
    import wake_phrase
    try:
        saved["wake_phrase"] = wake_phrase.check(args[3])
    except wake_phrase.Refused as error:
        sys.exit(str(error))
    path.write_text(json.dumps(saved))
elif args[:2] == ["bigbro", "set"]:
    if args[2] == "hey_bro" and not (Path.home() / "attempt").exists():
        (Path.home() / "attempt").touch()
        sys.exit("Big Bro can’t listen for “Hey Bro” until the full speech kit is here. To get it: bro get the full speech kit")
    saved[args[2]] = json.loads(args[3])
    path.write_text(json.dumps(saved))
elif args[:2] == ["bigbro", "unset"]:
    del saved[args[2]]
    path.write_text(json.dumps(saved))
else:
    sys.exit("Unexpected owner call")
"""


def check(home, out):
    ui = home / "ui"
    shutil.copytree(ROOT / "studio/ui", ui)
    shutil.copy(Path(__file__).with_name("BigBroJourney.qml"), ui)
    shell = ui / "shell.qml"
    fixture = """
    BigBroJourney {
        parent: win.contentItem
        studio: app
        host: adaptiveView
        windowRef: win.surface
        out: %s
    }
""" % json.dumps(str(out))
    shell.write_text(shell.read_text().replace("    id: app\n", "    id: app\n" + fixture))
    pages = home / "data/hyprbro/customize"
    pages.mkdir(parents=True)
    shutil.copy(ROOT / "bigbro/customize/bigbro.json", pages)
    settings = home / "config/hyprbro/bigbro.json"
    settings.parent.mkdir(parents=True)
    initial = {"voice": False}
    settings.write_text(json.dumps(initial))
    owner = home / "bro"
    owner.write_text(OWNER)
    owner.chmod(0o700)
    screen = home / "screen.json"
    screen.write_text(json.dumps({"screens": [{"name": "Sandbox", "width": 1920, "height": 1120,
                                                "logicalDpi": 96, "logicalBaseDpi": 96}]}))
    # An installed CLI makes the optional announcement controls available.
    # Detection must never execute the CLI.
    (home / "t3").write_text("#!/bin/sh\ntouch \"$HOME/started-t3\"\nexit 1\n")
    (home / "t3").chmod(0o700)
    env = dict(HOME=str(home), HYPRBRO_ROOT=str(ROOT), HYPRBRO_NO_LIVE="1", PATH=f"{home}:/usr/bin:/bin",
               STUDIO_BRO=str(owner), STUDIO_ADAPTIVE="1", STUDIO_SURFACE="toggles", STUDIO_PAGE="bigbro", LANG="C.UTF-8", HYPRBRO_MOTION="less",
               QT_QPA_PLATFORM="offscreen:configfile=" + str(screen), QT_QUICK_BACKEND="software",
               QT_QUICK_CONTROLS_STYLE="Basic", XDG_RUNTIME_DIR=os.environ["XDG_RUNTIME_DIR"])
    for key in ("CONFIG", "STATE", "CACHE", "DATA"):
        env[f"XDG_{key}_HOME"] = str(home / key.lower())
    result = subprocess.run(["qs", "-p", shell], cwd=home, env=env, timeout=75,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    print(result.stdout)
    journal = (home / "journal").read_text()
    if out:
        (out / "journal").write_text(journal)
    calls = [json.loads(line) for line in journal.splitlines()]
    assert ["bigbro", "get"] in calls
    reads = (["bigbro", "get"], ["deck", "list", "--json"], ["shelf", "get", "--studio-json"])
    writes = [call for call in calls if call not in reads]
    assert result.returncode == 0 and "BIGBRO_PASS" in result.stdout, journal
    assert "Binding loop" not in result.stdout and "ReferenceError" not in result.stdout
    assert writes == [["bigbro", *cmd.split()] for cmd in (
        "set t3_aloud true", "set voice true", "set hey_bro true", "set hey_bro true",
        "set t3_aloud false", "set t3_aloud true", "unset hey_bro", "set voice false",
        "unset t3_aloud", "set check_every_file false", "unset check_every_file",
        "backup", "brightness", "desk")] + [
        ["bigbro", "set", "wake_phrase", "thank you"], ["bigbro", "set", "wake_phrase", "hey computer"],
        ["bigbro", "unset", "wake_phrase"]], writes
    assert json.loads(settings.read_text()) == initial
    assert not (home / "started-t3").exists()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(dir=Path.home()) as folder:
        check(Path(folder), Path(sys.argv[1]) if len(sys.argv) > 1 else "")
