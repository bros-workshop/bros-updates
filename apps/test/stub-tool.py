#!/usr/bin/python3 -IB
"""Flatpak stand-in. Every operation is local to the fixture."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.realpath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import json
import os
from pathlib import Path
import platform
import struct
import sys
import time
from xml.sax.saxutils import escape
import zlib

tool = Path(sys.argv[0]).name
action, *args = sys.argv[1:]
home = Path(os.environ["HOME"])
with (home / "calls.jsonl").open("a") as log:
    print(json.dumps([tool, action, *args]), file=log)
assert tool == "flatpak", "Apps reached the dormant native helper"
if "--system" in args:
    assert action in {"info", "list", "run"}
else:
    assert "--user" in args

arch = platform.machine()
apps = [
    ("Discord", "Voice, video, and text chat for friends and communities", "com.discordapp.Discord"),
    ("Discord Canary", "Try upcoming features before they reach Discord", "com.discordapp.DiscordCanary"),
    ("VLC", "Play music, videos, and streams", "org.videolan.VLC"),
    ("Obsidian", "Write notes and connect your ideas", "md.obsidian.Obsidian"),
    ("Firefox", "Browse the web", "org.mozilla.firefox"),
    ("Steam", "Play games from your Steam library", "com.valvesoftware.Steam"),
]
apps = [(name, description, f"app/{app_id}/{arch}/stable") for name, description, app_id in apps]
if action == "remotes":
    scope = "system-flathub" if "--system" in args else "flathub"
    if (home / scope).exists():
        print("flathub\thttps://dl.flathub.org/repo/\t")
elif action == "remote-add":
    assert "--if-not-exists" in args
    if (home / "offline").exists():
        sys.exit("error: Could not resolve host: dl.flathub.org")
    (home / "flathub").touch()
elif action == "update" and "--appstream" in args:
    assert args[-1] == "flathub"
    if (home / "offline").exists():
        sys.exit("error: Could not resolve host: dl.flathub.org")
    path = Path(os.environ["XDG_DATA_HOME"]) / "flatpak/appstream/flathub" / arch / "active"
    icons = path / "icons/64x64"
    icons.mkdir(parents=True, exist_ok=True)
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    for name, color, circle in [("discord.png", (95, 82, 220, 255), False),
                                ("firefox.png", (255, 138, 61, 255), True)]:
        def visible(x, y):
            if circle:
                return (x - 32) ** 2 + (y - 32) ** 2 < 28 ** 2
            return abs(x - 32) + abs(y - 32) < 29

        pixels = b"".join(b"\0" + b"".join(bytes(color) if visible(x, y) else bytes(4)
                                         for x in range(64)) for y in range(64))
        (icons / name).write_bytes(
            b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 64, 64, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(pixels)) + chunk(b"IEND", b"")
        )
    xml = []
    for name, description, ref in apps:
        extras = ('<developer id="mozilla.org"><name>Mozilla</name></developer>'
                  '<custom><value key="flathub::verification::verified">true</value></custom>'
                  '<icon type="cached" width="64" height="64">firefox.png</icon>') if name == "Firefox" else ""
        if name == "Obsidian":
            extras = "<keywords><keyword>markdown</keyword></keywords>"
        if name == "Discord":
            extras = ('<developer_name>Discord Inc.</developer_name>'
                      '<icon type="cached" width="64" height="64">discord.png</icon>')
        xml.append(f'<component type="desktop-application"><name>{escape(name)}</name>'
                   f'<summary>{escape(description)}</summary><bundle type="flatpak">{ref}</bundle>'
                   f'{extras}</component>')
    (path / "appstream.xml").write_text("<components>" + "".join(xml) + "</components>")
elif action == "info":
    assert "--show-metadata" in args
    print("[Application]\nname=org.videolan.VLC\n\n[Context]\nfilesystems=home;")
elif action == "remote-info":
    if (home / "offline").exists():
        sys.exit("error: Could not resolve host: dl.flathub.org")
    assert args[-2] == "flathub" and args[-1] in {row[2] for row in apps}
    if "--show-metadata" in args:
        print("[Application]\nname=com.discordapp.Discord\n\n[Context]\nshared=network;\nsockets=pulseaudio;fallback-x11;")
    else:
        print("\n     ID: com.discordapp.Discord\n  Download Size: 97.4 MB")
elif action == "override":
    assert args == ["--user", "--filesystem=xdg-data/Steam", "com.valvesoftware.Steam"]
elif action == "run":
    assert args[-1] in {ref.split("/")[1] for _, _, ref in apps}
elif action in {"list", "install", "uninstall", "update"}:
    installed = home / ("system-installed" if "--system" in args else "installed")
    refs = installed.read_text().splitlines() if installed.exists() else []
    if action == "list":
        for row in apps:
            if row[2] in refs:
                print(*row, "flathub", sep="\t")
    else:
        assert "--assumeyes" in args and "--" in args
        ref = args[-1]
        assert ref in {row[2] for row in apps}
        if (home / "no-space").exists():
            sys.exit("error: No space left on device")
        if action == "install":
            assert ref not in refs
            refs.append(ref)
        elif action == "uninstall":
            refs.remove(ref)
        else:
            assert set(args[args.index("--") + 1:]).issubset(refs)
        print("Installing 1/2… ███ 37%  2 MB/s", flush=True)
        if (home / "slow").exists():
            time.sleep(0.35)
        installed.write_text("\n".join(refs))
else:
    sys.exit(f"unexpected {tool} action {action}")
