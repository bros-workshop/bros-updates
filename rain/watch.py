#!/usr/bin/env python3
"""Select rain panels and maintain a renderer only for each eligible output. On a holiday, light its fireworks or let it snow."""
import ctypes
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
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.modules.setdefault("_hashlib", None)  # OpenSSL would stay loaded all day for three wallpaper names.

import holidays
from holidays import art_paths, panel

EVENTS = {b"screencast", b"openlayer", b"closelayer", b"workspace", b"workspacev2", b"focusedmon", b"movewindow", b"openwindow",
          b"closewindow", b"activewindowv2", b"fullscreen", b"changefloatingmode", b"pin",
          b"activespecialv2", b"monitoraddedv2", b"focusedmonv2", b"activespecial", b"moveworkspace", b"monitoradded", b"monitorremoved", b"configreloaded"}
USE = {b"openwindow", b"closewindow", b"activewindowv2", b"workspacev2"}  # Somebody does something.
QUIET = {b"screencast", b"openlayer", b"closelayer"}  # Only a holiday cares about these.

LINGER = 5  # Seconds to stay after a Deck without a moving picture. rain/hooks/deck starts the watcher again.
REST = 1.4  # A living wallpaper keeps this long to come to rest once windows hide it. A closing effect plays meanwhile.
RETRY_WINDOW = 3  # A replacement that fails this quickly waits for the next input change.


def read(path):
    try:
        data = json.loads(path.read_text())
        return data if isinstance(data, dict) else {}
    except (ValueError, OSError):
        return {}


def showing(mon, win):
    """Whether this window is on this output now."""
    ws = {m.get("address", m.get("id")) for m in (mon["activeWorkspace"], mon.get("specialWorkspace", {}))} - {None, "", 0}
    return (win["mapped"] and not win["hidden"] and (win["workspace"].get("address", win["workspace"].get("id")) in ws or
            bool(win.get("pinned") and win["monitor"] == mon["id"])))


def news(mon, opened, closed, before, clients):
    """The lines a living wallpaper on this output gets about windows that just opened or closed."""
    now = {win["address"]: win for win in clients}
    for verb, addresses, windows in (("open", opened, now), ("close", closed, before)):
        for win in (windows[a] for a in addresses if a in windows):
            if showing(mon, win):
                yield f"{verb} {win['at'][0]-mon['x']} {win['at'][1]-mon['y']} {win['size'][0]} {win['size'][1]}\n"


def covered(mon, clients):
    """Union of clipped window rectangles in logical output coordinates."""
    w, h = mon["width"], mon["height"]
    if mon.get("transform", 0) % 2:
        w, h = h, w
    w, h = w/mon["scale"], h/mon["scale"]
    boxes = []
    for win in clients:
        if not showing(mon, win):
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
        sock.settimeout(6)  # A compositor that is busy with a Deck change answers late.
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


def moves(deck, choice, living=()):
    """Whether this Deck and choice have a moving picture at all. rain/due asks the same in shell."""
    return choice == "blossoms" or deck.get("live", {}).get("wallpaper") in ("rain", "blossoms", *living)


def effect_for(deck, choice, motif, picture, rain, garden, less_motion, living={}):
    if choice == "still" or less_motion:
        return ""
    if choice == "blossoms":
        return "blossoms-garden" if picture in garden else "blossoms"
    if motif == "rain" and picture in rain:
        return "rain"
    for panel_number, art in enumerate(living.get(motif, ()), 1):
        if picture in art:
            return f"{motif}-{panel_number}"
    if motif == "blossoms" and picture in garden:
        return "blossoms-garden"
    if motif == "blossoms" and deck != "gamergirl":
        return "blossoms"
    return ""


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
    # Living wallpapers and the pictures each one moves in, panel 1 first (rain/LIVING.md).
    living = {name: [art_paths(root, store, [path]) for path in paths]
              for name, paths in read(root / "rain/scenes.json").items()}
    sys.path.insert(0, str(root / "longboard/lib"))
    from longboard.optin import less_motion
    windows = {}  # What was open at the last look: a window that closed is gone from the compositor's list.
    opened, closed = [], []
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

    # ---- a holiday. Its renderers play once and end, so they are kept apart from the wallpaper's.
    # A test sets the clock ahead with this many seconds.
    ahead = float(os.environ.get("HYPRBRO_HOLIDAY_AHEAD") or 0) if os.getenv("HYPRBRO_NO_LIVE") == "1" else 0
    evening = holidays.Evening(state)
    prank, joker = holidays.Prank(state), None
    guests = {}
    snowing = {}  # What each screen's snow was last told.
    heard = [None, 0]  # Whether a call was on, and until when that answer is good enough for the snow.
    skies = {}
    alarm = os.timerfd_create(time.CLOCK_REALTIME, flags=os.TFD_NONBLOCK | os.TFD_CLOEXEC)
    selector.register(alarm, selectors.EVENT_READ, "alarm")

    def sky_of(picture):
        """What skies.json knows about the picture on this screen, if it is one of ours."""
        if not skies:
            skies.update(holidays.skies(root, store))
        return skies.get(picture)

    def send_guests_home(names=None):
        for name in list(guests) if names is None else names:
            _, child, fd, _ = guests.pop(name)
            selector.unregister(fd)
            os.close(fd)
            if child.poll() is None:
                child.terminate()
            try:
                child.wait(timeout=1)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()

    def welcome(kind, monitor, picture, palette, bare, details):
        name = monitor["name"]
        if name in guests:
            send_guests_home([name])
        wide, tall = holidays.across(monitor)
        place = sky_of(picture)
        args = [str(lib / "rain"), "--holiday", kind, name, str(monitor["scale"]), holidays.colors(palette),
                holidays.sky(place, wide, tall, hills=kind == "volley") if kind == "volley" or bare else "//",
                str(evening.chance.randrange(1, 2**31)), str(details["count"] if kind == "volley" else details["year"])]
        if details.get("midnight"):
            args.append(repr(details["midnight"] - ahead))
        child = subprocess.Popen(args, stdin=subprocess.DEVNULL)
        fd = os.pidfd_open(child.pid)
        selector.register(fd, selectors.EVENT_READ, "guest")
        guests[name] = kind, child, fd, picture

    def free():
        """BrOS may draw something extra at all."""
        send = read(state / "send.json")
        return not (any((state / f).exists() for f in ("bailed", "rain.bailed")) or less_motion()
                    or read(rigpath).get("tier") == "potato" or "locked-in" in (send.get("level"), send.get("components", {}).get("rain"))
                    or read(state / "send-desktop.json").get("game") is True)

    def busy(monitors, clients):
        """Something is going on that nothing should fall into."""
        return (holidays.full_screen(monitors, clients) or holidays.low_battery() or holidays.updating(Path.home())
                or holidays.curtain(hypr(ipc, b"layers")))

    def calling(good_for=0):
        if time.monotonic() >= heard[1]:
            graph = holidays.audio_graph()
            heard[:] = graph is None or holidays.on_air(graph), time.monotonic() + good_for
        return heard[0]

    def snow(now):
        """Christmas. -> what each screen's snow should hear. It takes the place of the Deck's own moving picture."""
        if not holidays.enabled(state) or not holidays.christmas(now) or not free():
            return {}
        monitors, clients = hypr(ipc, b"monitors"), hypr(ipc, b"clients")
        # It waits for a shared screen to be free before it starts. Once it falls, somebody may take a picture of it.
        if not snowing and holidays.watched(monitors):
            return {}
        # Behind the lock screen, or with the lid closed, the program puts itself away, and what settled gets deeper.
        away = lid_closed or holidays.away(monitors)
        gone = not away and (busy(monitors, clients) or calling(15))
        walls = read(state / "wallpapers.json")
        out = {}
        for m in monitors:
            if (ws := m["activeWorkspace"].get("id", -1)) > 0:
                remembered[m["name"]] = ws
            known = sky_of(panel(walls, remembered.get(m["name"], 1)))
            mood = "hides" if gone else "rests" if away or covered(m, clients) else "falls"
            out[m["name"]] = str(m["scale"]), holidays.snow_line(m, clients, mood, holidays.winks(known, *holidays.across(m)))
        return out

    def april(now):
        """-> whether today is the first of April and its joke is still to come, or on the screen."""
        nonlocal joker
        if joker:
            if joker[0].poll() is None:
                return True
            selector.unregister(joker[1])
            os.close(joker[1])
            joker = None

        def clear():
            monitors = hypr(ipc, b"monitors")
            send = read(state / "send.json")
            return not (any((state / f).exists() for f in ("bailed", "rain.bailed")) or "locked-in" in (send.get("level"), send.get("components", {}).get("rain"))
                        or read(state / "send-desktop.json").get("game") is True or holidays.watched(monitors) or holidays.away(monitors)
                        or busy(monitors, hypr(ipc, b"clients")) or calling())
        year, again = prank.look(now, clear)
        if year:
            child = subprocess.Popen([sys.executable, "-IB", str(root / "rain/april.py"), "real", str(year)], stdin=subprocess.DEVNULL)
            joker = child, os.pidfd_open(child.pid)
            selector.register(joker[1], selectors.EVENT_READ, "guest")
        ring(again or holidays.next_evening(now))
        return bool(joker) or holidays.april(now) != read(state / holidays.RECORD).get("april")

    def celebrate():
        """-> whether tonight is a holiday. Asks everything afresh: a call or a film can have started since."""
        for name in [n for n, (_, child, _, _) in guests.items() if child.poll() is not None]:
            send_guests_home([name])
        now = time.time() + ahead
        on = holidays.enabled(state)
        if on and (over := holidays.christmas(now)):
            # The snow itself is up to refresh(). Here it only asks again: a call begins without a word to us.
            ring(min(over, now + holidays.LISTEN))
            return True
        if on and holidays.april(now):
            return april(now)
        # Off, or an ordinary day: only the date is watched.
        if not on or not holidays.new_year(now):
            send_guests_home()
            ring(holidays.next_evening(now) if on else None)
            return False
        monitors, clients = hypr(ipc, b"monitors"), hypr(ipc, b"clients")

        showing = any(kind == "show" for kind, *_ in guests.values())

        def clear():
            # Somebody may film the show or take a picture of it. A share in a call still ends it: that is on_air.
            return free() and (showing or not holidays.watched(monitors)) and not (
                holidays.away(monitors) or busy(monitors, clients) or calling())
        what, details, again = evening.look(now, clear, showing)
        walls = read(state / "wallpapers.json")
        deck = read(state / "rain.deck") if (state / "rain.deck").exists() else read(deckpath)
        for m in monitors:
            if (ws := m["activeWorkspace"].get("id", -1)) > 0:
                remembered[m["name"]] = ws
        pictures = {m["name"]: panel(walls, remembered.get(m["name"], 1)) for m in monitors}
        hidden = {m["name"] for m in monitors if covered(m, clients)}
        # A far-off one belongs to the picture it rose from, and to a desktop somebody can see.
        send_guests_home([n for n, (kind, _, _, picture) in guests.items()
                          if what == "stop" or kind == "volley" and (n in hidden or pictures.get(n) != picture)])
        if what in ("volley", "show"):
            for m in monitors:
                name = m["name"]
                if not m.get("dpmsStatus", True) or what == "volley" and name in hidden:
                    continue
                bare = not any(w["mapped"] and not w["hidden"] and w["monitor"] == m["id"]
                               and w["workspace"]["id"] == m["activeWorkspace"]["id"] for w in clients)
                welcome(what, m, pictures[name], deck.get("palette", {}), bare, details)
        ring(again)
        return True

    def ring(when):
        """Look again then, by the wall clock. It also rings when the clock is set, and after sleep if that time has passed."""
        os.timerfd_settime(alarm, flags=os.TFD_TIMER_ABSTIME | os.TFD_TIMER_CANCEL_ON_SET,
                           initial=max(1, when - ahead) if when else 0)

    def stop_renderer(name):
        _, child, fd, _ = children.pop(name)
        resting.pop(name, None)
        places.pop(name, None)
        snowing.pop(name, None)
        selector.unregister(fd)
        os.close(fd)
        if child.stdin:
            child.stdin.close()
        child.terminate()
        try:
            child.wait(timeout=1)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait()

    def start_renderer(name, args, retry, line=""):
        if args[0] == "snow":
            snowing[name] = line
            call, hears = ["--holiday-snow", name, *args[1:], str(evening.chance.randrange(1, 2**31)), "1", line], True
        else:
            call, hears = [lib/"atlas.bin", name, *args], args[-1].partition("-")[0] in living
        child = subprocess.Popen([lib/"rain", *call], stdin=subprocess.PIPE if hears else subprocess.DEVNULL, bufsize=0)
        fd = os.pidfd_open(child.pid)
        selector.register(fd, selectors.EVENT_READ, "renderer")
        retry_until = time.monotonic() + RETRY_WINDOW if retry else 0
        children[name] = args, child, fd, retry_until

    resting = {}  # Living wallpapers that windows hide now, and when each one goes.
    places = {}

    def tell(name, line):
        try:
            children[name][1].stdin.write(line.encode())
        except OSError:
            pass  # It ended. Its own exit is handled below.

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
        leave = None if tonight or moves(deck, choice, living) else time.monotonic() + LINGER
        reduced = less_motion()
        allowed = (choice != "still" and not reduced and moves(deck, choice, living)
                   and walls.get("deck")==deck.get("name") and not lid_closed and level=="full-send"
                   and read(rigpath).get("tier")!="potato"
                   and not any((state/f).exists() for f in ("bailed", "rain.bailed")))
        wanted, hidden, messages = {}, {}, {}
        falling = snow(time.time() + ahead)
        for name, (scale, _) in falling.items():
            wanted[name] = ("snow", scale, holidays.colors(deck.get("palette", {})).split(",")[0],
                            "melts" if deck.get("name") in holidays.HOT else "falls")
        if allowed and not falling:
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
                effect = effect_for(deck.get("name"), choice, motif, picture, rain, garden, reduced, living)
                if not effect:
                    continue
                args = (str(m["scale"]), accent, bg, head, effect)
                if effect.partition("-")[0] in living:
                    messages[name] = [f"screen {m['x']} {m['y']}\n", *news(m, opened, closed, windows, clients)]
                (hidden if covered(m, clients) else wanted)[name] = args
            windows.clear()
            if messages:
                windows.update((win["address"], win) for win in clients)
        opened.clear()
        closed.clear()
        now = time.monotonic()
        for name, (args, child, _, retry_until) in list(children.items()):
            if name in messages and hidden.get(name) == args and child.poll() is None:
                if name not in resting:
                    messages[name].append("covered\n")
                    resting[name] = now + REST
                if resting[name] <= now:
                    stop_renderer(name)
            elif wanted.get(name) != args:
                stop_renderer(name)
            elif child.poll() is not None:
                stop_renderer(name)
                if time.monotonic() >= retry_until:
                    start_renderer(name, args, retry=True, line=falling.get(name, ("", ""))[1])
                else:
                    # Do not retry a broken renderer every time its PID is readable.
                    wanted.pop(name)
            elif name in falling and snowing[name] != falling[name][1]:
                snowing[name] = falling[name][1]  # The windows moved, or it has to go. Only the newest line counts.
                tell(name, snowing[name] + "\n")
        if not input_changed:
            return
        for name, args in wanted.items():
            resting.pop(name, None)
            if name not in children:
                start_renderer(name, args, retry=False, line=falling.get(name, ("", ""))[1])
        for name in children.keys() & messages.keys():
            place, *lines = messages[name]
            if places.get(name) != place:
                places[name] = place
                tell(name, place)
            for line in lines:
                tell(name, line)
    def shutdown(*_):
        raise SystemExit(0)

    signal.signal(signal.SIGTERM, shutdown)
    partial = b""
    leave = None
    tonight = False
    try:
        refresh(input_changed=True)
        tonight = celebrate()
        if tonight:
            leave = None
        while True:
            dirty = renderer_exited = party = False
            due = min((t for t in (leave, *resting.values()) if t is not None), default=None)
            ready = selector.select(None if due is None else max(0, due - time.monotonic()))
            if not ready and leave is not None and time.monotonic() >= leave:
                return
            for name in [name for name, at in resting.items() if time.monotonic() >= at]:
                stop_renderer(name)
            for key, _ in ready:
                if key.data == "ipc":
                    block = events.recv(65536)
                    if not block:
                        return
                    *lines, partial = (partial+block).split(b"\n")
                    for line in lines:
                        name, _, about = line.partition(b">>")
                        if name in USE:
                            prank.heard(time.time() + ahead)
                        party |= name in EVENTS and (tonight or name not in QUIET)
                        dirty |= name in EVENTS and name not in QUIET
                        if name in (b"openwindow", b"closewindow"):
                            (opened if name == b"openwindow" else closed).append("0x" + about.partition(b",")[0].decode())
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
                                            holidays.SETTING, "preferences.json", "state.json", "send", "send.json",
                                            deckpath.name, rigpath.name, "wallpapers.json"})
                elif key.data == "renderer":
                    renderer_exited = True
                elif key.data == "guest":
                    party = True
                elif key.data == "alarm":
                    party = True
                    try:
                        os.read(alarm, 8)
                    except OSError:  # The clock was set, or the alarm was moved meanwhile.
                        pass
            dirty |= party and holidays.christmas(time.time() + ahead) is not None
            if dirty or renderer_exited:
                refresh(input_changed=dirty)
            if dirty or party:
                tonight = celebrate()
                if tonight:
                    leave = None
                elif leave is None and not dirty:
                    refresh(input_changed=True)  # The holiday is over. The Deck's own moving picture returns, or this ends too.
    finally:
        for name in list(children):
            stop_renderer(name)
        send_guests_home()
        if joker and joker[0].poll() is None:
            joker[0].terminate()


if __name__ == "__main__":
    main()
