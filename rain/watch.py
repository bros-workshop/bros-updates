#!/usr/bin/env python3
"""Select rain panels and maintain a renderer only for each eligible output."""
import ctypes
import hashlib
import json
import os
from pathlib import Path
import re
import selectors
import signal
import socket
import struct
import subprocess
import sys
import time

sys.dont_write_bytecode = True
sys.modules.setdefault("_hashlib", None)  # OpenSSL would stay loaded all day for three wallpaper names.

EVENTS = {b"workspace", b"workspacev2", b"focusedmon", b"movewindow", b"openwindow",
          b"closewindow", b"activewindowv2", b"fullscreen", b"changefloatingmode", b"pin",
          b"activespecialv2", b"monitoraddedv2", b"focusedmonv2", b"activespecial", b"moveworkspace", b"monitoradded", b"monitorremoved", b"configreloaded"}

LINGER = 5  # Seconds to stay after a Deck without a moving picture. rain/hooks/deck starts the watcher again.
RETRY_WINDOW = 3  # A replacement that fails this quickly waits for the next input change.


def read(path):
    try:
        data = json.loads(path.read_text())
        return data if isinstance(data, dict) else {}
    except (ValueError, OSError):
        return {}


def panel(walls, workspace):
    cycle = walls.get("cycle") or []
    if not cycle:
        return ""
    if workspace < 1:
        workspace = 1
    return walls.get("by_workspace", {}).get(str(workspace)) or cycle[
        0 if walls.get("rule") == "first" and workspace > len(cycle) else (workspace-1) % len(cycle)]


def covered(mon, clients):
    """Union of clipped window rectangles in logical output coordinates."""
    ws = {m.get("address", m.get("id")) for m in (mon["activeWorkspace"], mon.get("specialWorkspace", {}))} - {None, "", 0}
    w, h = mon["width"], mon["height"]
    if mon.get("transform", 0) % 2:
        w, h = h, w
    w, h = w/mon["scale"], h/mon["scale"]
    boxes = []
    for win in clients:
        if not win["mapped"] or win["hidden"] or not (win["workspace"].get("address", win["workspace"].get("id")) in ws or
                (win.get("pinned") and win["monitor"] == mon["id"])):
            continue
        if win.get("fullscreen", 0) & 2 and win["monitor"] == mon["id"]:
            return True
        x, y = win["at"]
        x, y = x-mon["x"], y-mon["y"]
        a, b = win["size"]
        box = max(0,x), max(0,y), min(w,x+a), min(h,y+b)
        if box[0] < box[2] and box[1] < box[3]:
            boxes.append(box)
    edges = sorted({x for x0, _, x1, _ in boxes for x in (x0, x1)})
    area = 0
    for left, right in zip(edges, edges[1:]):
        bottom = 0
        for y, end in sorted((y, end) for x, y, x1, end in boxes if x <= left < x1):
            area += (right-left)*max(0, end-max(y, bottom))
            bottom = max(bottom, end)
    return area >= w*h*.85


def color(value, default):
    return value[1:] if isinstance(value, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", value) else default


def hypr(directory, command):
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(1)
        sock.connect(str(directory / ".socket.sock"))
        sock.sendall(b"j/" + command)
        chunks = []
        while data := sock.recv(65536):
            chunks.append(data)
    return json.loads(b"".join(chunks))


def changes(fd):
    data = os.read(fd, 65536)
    pos = 0
    while pos < len(data):
        _, _, _, n = struct.unpack_from("iIII", data, pos)
        pos += 16
        yield os.fsdecode(data[pos:pos+n].rstrip(b"\0"))
        pos += n


def moves(deck, choice):
    """Whether this Deck and choice have a moving picture at all. rain/hooks/install asks the same with grep."""
    return choice == "blossoms" or deck.get("live", {}).get("wallpaper") in ("rain", "blossoms")


def effect_for(deck, choice, motif, picture, rain, garden, less_motion):
    if choice == "still" or less_motion:
        return ""
    if choice == "blossoms":
        return "blossoms-garden" if picture in garden else "blossoms"
    if motif == "rain" and picture in rain:
        return "rain"
    if motif == "blossoms" and picture in garden:
        return "blossoms-garden"
    if motif == "blossoms" and deck != "gamergirl":
        return "blossoms"
    return ""


def art_paths(root, store, paths):
    out = set()
    for path in paths:
        art = root / "longboard/decks" / path
        try:
            digest = hashlib.sha256(art.read_bytes()).hexdigest()[:16]
        except OSError:
            continue
        out.update((str(art), str(store / (digest + ".jpg")), str(art.resolve())))
    return out


def main():
    root = Path(os.environ["HYPRBRO_ROOT"])
    lib = Path(os.environ.get("HYPRBRO_LIB", Path.home()/".local/lib/hyprbro")) / "rain"
    state = Path(os.environ.get("HYPRBRO_STATE", Path(os.getenv("XDG_STATE_HOME", Path.home()/".local/state"))/"hyprbro"))
    config = Path(os.environ.get("HYPRBRO_CONFIG", Path(os.getenv("XDG_CONFIG_HOME", Path.home()/".config"))/"hyprbro"))
    deckpath = Path(os.getenv("HYPRBRO_DECK", state/"deck.json"))
    rigpath = Path(os.getenv("HYPRBRO_RIG", config/"rig.json"))
    ipc = Path(os.environ["XDG_RUNTIME_DIR"])/"hypr"/os.environ["HYPRLAND_INSTANCE_SIGNATURE"]
    if os.getenv("HYPRBRO_NO_LIVE") == "1" and not ipc.resolve().is_relative_to(Path.home().parent):
        raise RuntimeError("sandbox requires private runtime directory")
    store = Path(os.getenv("XDG_DATA_HOME", Path.home()/".local/share"))/"hyprbro/wallpapers/files"
    rain = art_paths(root, store, ["hackerman/wallpaper.jpg"])
    garden = art_paths(root, store, ["gamergirl/wallpaper.jpg", "gamergirl/wallpaper-2.jpg"])
    sys.path.insert(0, str(root / "longboard/lib"))
    from longboard.optin import less_motion
    remembered = {}
    children = {}
    selector = selectors.DefaultSelector()
    events = socket.socket(socket.AF_UNIX)
    events.connect(str(ipc/".socket2.sock"))
    selector.register(events, selectors.EVENT_READ, "ipc")
    libc = ctypes.CDLL(None, use_errno=True)
    fd = libc.inotify_init1(os.O_CLOEXEC)
    for path in {state, state / "welcome", config, deckpath.parent, rigpath.parent}:
        if path.is_dir() and libc.inotify_add_watch(fd, os.fsencode(path), 0x3CC) < 0:
            raise OSError(ctypes.get_errno(), "inotify_add_watch", str(path))
    selector.register(fd, selectors.EVENT_READ, "files")
    # Send already carries a small selector-friendly system D-Bus client in the release.
    sys.path.insert(0, str(root/"send/lib"))
    from send import dbus
    upower = "org.freedesktop.UPower"
    upath = "/org/freedesktop/UPower"
    lid_closed = False
    bus = None
    try:
        bus = dbus.Bus(system=True)
        bus.add_match(f"type='signal',sender='{upower}',path='{upath}',member='PropertiesChanged'")
        if bus.name_has_owner(upower):
            lid_closed = bool(bus.get_property(upower, upath, upower, "LidIsClosed"))
        selector.register(bus, selectors.EVENT_READ, "lid")
    except (OSError, dbus.DBusError):
        if bus:
            bus.close()

    def stop_renderer(name):
        _, child, fd, _ = children.pop(name)
        selector.unregister(fd)
        os.close(fd)
        child.terminate()
        try:
            child.wait(timeout=1)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait()

    def start_renderer(name, args, retry):
        child = subprocess.Popen([lib/"rain", lib/"atlas.bin", name, *args])
        fd = os.pidfd_open(child.pid)
        selector.register(fd, selectors.EVENT_READ, "renderer")
        retry_until = time.monotonic() + RETRY_WINDOW if retry else 0
        children[name] = args, child, fd, retry_until

    def refresh(input_changed=False):
        deck = read(state/"rain.deck") if (state/"rain.deck").exists() else read(deckpath)
        walls = read(state/"wallpapers.json")
        send = read(state/"send.json")
        level = send.get("components", {}).get("rain", send.get("level", "full-send"))
        for file in ("send", "rain.level"):
            if (state/file).exists() and (file=="rain.level" or not send):
                level=(state/file).read_text().strip()
        choice = read(state/"rain-choice.json").get("rain_choice", "auto")
        if (state/"rain.still").exists():
            choice = "still"
        motif = deck.get("live", {}).get("wallpaper")
        nonlocal leave
        leave = None if moves(deck, choice) else time.monotonic() + LINGER
        reduced = less_motion()
        allowed = (choice != "still" and not reduced and (choice == "blossoms" or motif in ("rain", "blossoms"))
                   and walls.get("deck")==deck.get("name") and not lid_closed and level=="full-send"
                   and read(rigpath).get("tier")!="potato"
                   and not any((state/f).exists() for f in ("bailed", "rain.bailed")))
        wanted = {}
        if allowed:
            palette = deck.get("palette", {})
            accent = color(palette.get("accent"), "00ff55")
            rainbow = palette.get("rainbow")
            if isinstance(rainbow, list) and rainbow:
                tint = color(rainbow[0], accent)
                accent = "".join(f"{(int(accent[i:i+2],16) + int(tint[i:i+2],16))//2:02x}"
                                 for i in (0, 2, 4))
            bg = color(palette.get("bg"), "020a04")
            head = color(palette.get("fg"), "d8ffe6")
            clients = hypr(ipc, b"clients")
            for m in hypr(ipc, b"monitors"):
                name = m["name"]
                ws = m["activeWorkspace"].get("id", -1)
                if ws > 0:
                    remembered[name] = ws
                picture = panel(walls, remembered.get(name, 1))
                effect = effect_for(deck.get("name"), choice, motif, picture, rain, garden, reduced)
                if effect and not covered(m, clients):
                    wanted[name] = (str(m["scale"]), accent, bg, head, effect)
        for name, (args, child, _, retry_until) in list(children.items()):
            if wanted.get(name) != args:
                stop_renderer(name)
            elif child.poll() is not None:
                stop_renderer(name)
                if time.monotonic() >= retry_until:
                    start_renderer(name, args, retry=True)
                else:
                    # Do not retry a broken renderer every time its PID is readable.
                    wanted.pop(name)
        if not input_changed:
            return
        for name, args in wanted.items():
            if name not in children:
                start_renderer(name, args, retry=False)
    def shutdown(*_):
        raise SystemExit(0)

    signal.signal(signal.SIGTERM, shutdown)
    partial = b""
    leave = None
    try:
        refresh(input_changed=True)
        while True:
            dirty = renderer_exited = False
            ready = selector.select(None if leave is None else max(0, leave - time.monotonic()))
            if not ready and leave is not None and time.monotonic() >= leave:
                return
            for key, _ in ready:
                if key.data == "ipc":
                    block = events.recv(65536)
                    if not block:
                        return
                    *lines, partial = (partial+block).split(b"\n")
                    dirty |= any(line.partition(b">>")[0] in EVENTS for line in lines)
                elif key.data == "lid":
                    try:
                        for msg in bus.feed():
                            body = msg["body"]
                            if len(body) >= 2 and body[0] == upower and "LidIsClosed" in body[1]:
                                lid_closed = bool(body[1]["LidIsClosed"])
                                dirty = True
                    except (OSError, dbus.DBusError):
                        selector.unregister(bus)
                        bus.close()
                        lid_closed = False
                        dirty = True
                elif key.data == "files":
                    names = set(changes(fd))
                    dirty |= bool(names & {"rain.deck", "bailed", "rain.bailed", "rain.level", "rain.still", "rain-choice.json",
                                            "preferences.json", "state.json", "send", "send.json",
                                            deckpath.name, rigpath.name, "wallpapers.json"})
                elif key.data == "renderer":
                    renderer_exited = True
            if dirty or renderer_exited:
                refresh(input_changed=dirty)
    finally:
        for name in list(children):
            stop_renderer(name)


if __name__ == "__main__":
    main()
