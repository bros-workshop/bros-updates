"""Phone: photos, files and links between a phone and this PC.

    bro phone                    open the window. The first time, it has a button that turns Phone on
    bro phone off                turn Phone off: no port, no notices, no firewall helper
    bro phone send [FILE ...]    hold files out to the phone
    bro phone folder             open what came in
    bro phone forget             forget every remembered phone
    bro phone notices [on|off|android]   your phone's notices as BrOS notices

This process owns the window, the files and the port. The program that talks to the phone runs in a locked room of its own
(lib/server.py), and SECURITY.md says why. The port is open while the window is, and shuts after five minutes without a
phone. When the window closes, a running transfer may finish, and then it's all gone. Until somebody turns Phone on, the
window is all there is: no port, no helper, no notices.
"""
import asyncio
import contextlib
import json
import mimetypes
import os
from pathlib import Path
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path[:0] = [str(HERE / "lib"), str(ROOT / "core/lib")]

SUBS = ("send", "folder", "forget", "text", "notices", "on", "off")
DOOR = Path("/run/bros-phone-door.sock")   # The firewall helper (door/).
UNITS = Path("/etc/systemd/system")
ROOTS = Path("/usr/lib/hyprbro/phone-door")   # Root's folder: the switch for that helper, and "on" while it's in this PC.
PKEXEC = "/usr/bin/pkexec"
SERVICES = "bros-phone-notices.service", "bros-phone-android.service"
SHOWN = 60
QUIET = 300     # seconds without a phone before the port shuts
LETTERS = "asking", "accepted", "matched"    # an Android phone and this PC show the same letters: nobody said yes yet, the phone did, you did
ENDED = "refused", "different", "tired"      # and it came to nothing
OPENS = (".jpg .jpeg .png .gif .heic .heif .webp .avif .bmp .tif .tiff .dng .mov .mp4 .m4v .mkv .webm .avi .mp3 .m4a .wav .flac .ogg .aac "
         ".pdf .txt .md .csv .odt .ods .odp .docx .xlsx .pptx .epub").split()   # Anything else shows its folder. It could be a program.
mimetypes.add_type("image/heic", ".heic")
mimetypes.add_type("image/heif", ".heif")


def runtime():
    return Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}")


def state():
    return Path(os.environ.get("HYPRBRO_STATE") or Path.home() / ".local/state/hyprbro") / "phone"


def kind(path):
    return mimetypes.guess_type(str(path))[0] or "application/octet-stream"


def colors():
    """The Deck's own colors, on the phone too."""
    try:
        palette = json.loads((Path(os.environ.get("HYPRBRO_STATE") or Path.home() / ".local/state/hyprbro")
                              / "deck.json").read_text())["palette"]
        return {"edge": palette["accent"], "side": palette["accent2"]}
    except (OSError, ValueError, KeyError, TypeError):
        return {}


def calm():
    sys.path.insert(0, str(ROOT / "longboard/lib"))
    try:
        from longboard import optin
        return optin.less_motion()
    except Exception:   # A broken preference file never keeps the window shut.
        return False
    finally:
        sys.path.remove(str(ROOT / "longboard/lib"))


def deliver(message):
    """Hand a request to the Phone window that's open already. False when there is none."""
    line = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    line.settimeout(3)
    try:
        line.connect(str(runtime() / "bros-phone.sock"))
        line.sendall(json.dumps(message).encode() + b"\n")
        line.shutdown(socket.SHUT_WR)
        line.recv(1)
        return True
    except OSError:
        return False
    finally:
        line.close()


# What Phone's iPhone page and `bro phone notices` say, by where the notices' helper is: one line, what to do on the phone, and
# what's good to know. {pc} is this PC's name, as the phone lists it.
CLEAR = "Clear one here and it’s cleared on your phone. The lock screen only shows how many there are."
IPHONE = {
    "off": ("Your iPhone’s notices stay on your iPhone", [], "Pair once, and your iPhone’s notices show up here whenever it’s near. No app, no account."),
    "asleep": ("Waiting for Bluetooth", [], ""),
    "dark": ("Bluetooth is off", [], ""),
    "waiting": ("Looking for your iPhone",
                ["On your iPhone, open Settings, then Bluetooth", "Tap {pc}, then Pair if it asks", "Tap Allow when it asks about notifications"],
                "{pc} can take a few seconds to show up in that list. Pair once, and your notices come by themselves whenever your iPhone is near."),
    "again": ("Your iPhone is here", ["Tap Allow when it asks about notifications"], ""),
    "allow": ("One tap to go", ["Tap Allow on your iPhone"],
              "No question there? In your iPhone’s Settings, open Bluetooth, tap the ⓘ beside {pc} and turn on Share System Notifications."),
    "sound": ("Connected for sound only", ["On your iPhone, open Settings, then Bluetooth", "Switch Bluetooth off and on again"],
              "Still only sound? On that screen, tap the ⓘ beside {pc} and turn on Share System Notifications."),
    "ready": ("Your iPhone said yes", [], "The next notice it gets shows up here."),
    "on": ("Your iPhone is here and sharing", [], CLEAR),
}


def said(word):
    line, steps, note = IPHONE.get(word, IPHONE["asleep"])
    pc = socket.gethostname()
    return {"line": line, "steps": [step.format(pc=pc) for step in steps], "note": note.format(pc=pc)}


def notices():
    """off, waiting for the phone, on, or refused by it. The small helper says which."""
    if not (state() / "notices").exists():
        return "off"
    try:
        return (runtime() / "bros-phone-notices").read_text().strip() or "asleep"
    except OSError:
        return "asleep"      # Bluetooth is off, or there is none.


def android_notices():
    """The same for an Android phone, and the eight letters both screens show until both have said yes."""
    known = (state() / "android/print").exists()
    try:
        name, _, word = (runtime() / "bros-phone-android").read_text().strip().partition(" ")
    except OSError:
        name, word = "", ""
    # The helper takes "on" away when it asks the phone to pair, and puts an empty one back after a yes.
    if not (state() / "android/on").exists() and name not in ("looking", "noapp", *LETTERS, *ENDED):
        return {"state": "off", "word": "", "known": known}
    return {"state": name or "asleep", "word": word, "known": known}


def set_android(on, address=""):
    import android
    home, mark = state() / "android", state() / "android/on"
    if live():     # Stopped first: a fresh start is also how the phone is asked again.
        subprocess.run(["systemctl", "--user", "stop", "bros-phone-android.service"], stdin=subprocess.DEVNULL, capture_output=True, timeout=20)
    (runtime() / "bros-phone-android").unlink(missing_ok=True)
    if not on:
        mark.unlink(missing_ok=True)
        return
    if address:
        android.choose(home, address)
    mark.write_text("" if (home / "print").exists() else "ask\n")     # The helper asks a phone to pair only for this word, once.
    if live():
        subprocess.run(["systemctl", "--user", "start", "bros-phone-android.service"], stdin=subprocess.DEVNULL, capture_output=True, timeout=20)


def helper():
    return Path(os.environ.get("HYPRBRO_LIB") or Path.home() / ".local/lib/hyprbro") / "phone/bros-phone-notices"


def live():
    return os.environ.get("HYPRBRO_NO_LIVE") != "1" and not os.environ.get("HYPRBRO_TEST_SANDBOX")


def is_on():
    """Phone is on when this person turned it on and the firewall helper is in this PC. Neither alone starts anything."""
    return (state() / "on").exists() and (ROOTS / "on").exists()


def in_the_pc():
    """Anything of the helper that takes root to remove, also after an "off" that was stopped halfway: its note goes first."""
    return any(p.exists() for p in (ROOTS / "on", ROOTS / "phone-door", UNITS / "bros-phone-door.socket"))


def ask_root(word, card=lambda job: None):
    """Have root's switch put the helper in or take it out. polkit asks for the password. "" when it's done, else why it isn't."""
    if not (ROOTS / "switch").exists():
        return "Phone’s system part isn’t on this PC. Update BrOS and try again."
    here = [] if sys.stdin and sys.stdin.isatty() else ["--disable-internal-agent"]
    job = subprocess.Popen([PKEXEC, *here, str(ROOTS / "switch"), word], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                           stderr=subprocess.DEVNULL, text=True)
    card(job)
    said = job.communicate()[0].strip()
    if job.returncode in (0, 126, -signal.SIGTERM):      # Done, or the password card was closed.
        return "" if not job.returncode else "closed"
    return "BrOS couldn’t check your password. Try again." if job.returncode == 127 else said or "Something stopped it halfway. Try again."


def turn(word, card=lambda job: None):
    """Turn Phone on or off. Off is off at once, whatever happens to the password card after it."""
    mark = state() / "on"
    if word == "on":
        mark.parent.mkdir(parents=True, exist_ok=True)
        mark.touch()
        if not (ROOTS / "on").exists() and (trouble := ask_root("on", card)):
            mark.unlink(missing_ok=True)
            return trouble
    else:
        mark.unlink(missing_ok=True)
    if live():     # Turning on starts only the notices somebody asked for. The units look for that themselves.
        subprocess.run(["systemctl", "--user", "--no-block", "start" if word == "on" else "stop", *SERVICES],
                       stdin=subprocess.DEVNULL, capture_output=True, timeout=20)
    return ask_root("off", card) if word == "off" and in_the_pc() else ""


def set_notices(on):
    mark = state() / "notices"
    if on:
        mark.parent.mkdir(parents=True, exist_ok=True)
        mark.touch()
    else:
        mark.unlink(missing_ok=True)
        (runtime() / "bros-phone-notices").unlink(missing_ok=True)
    if live():
        subprocess.run(["systemctl", "--user", "start" if on else "stop", "bros-phone-notices.service"],
                       stdin=subprocess.DEVNULL, capture_output=True, timeout=20)


def bluetooth_on():
    if live():
        subprocess.run(["busctl", "--system", "--timeout=5", "set-property", "org.bluez", "/org/bluez/hci0", "org.bluez.Adapter1", "Powered", "b", "true"],
                       stdin=subprocess.DEVNULL, capture_output=True, timeout=8)


class Desk:
    def __init__(self, port=None, window=True, find=None, start="", then=()):
        import front
        import inbox
        import network
        import phones
        import previews
        self.inbox, self.network, self.phones = inbox, network, phones
        self.find = find or network.find
        self.port = network.PORT if port is None else port
        self.window = window
        self.folder = inbox.folder()
        self.book = phones.Book(state() / "phones.json")
        self.colors, self.calm = colors(), calm()
        self.server = front.Front(self.folder, self, self.book.read(), lambda: {"pc": socket.gethostname(), "colors": self.colors})
        self.previews = previews.Previews()
        self.place = None        # the network we're on
        self.anyway = False      # the person chose an open Wi-Fi
        self.trouble = ""
        self.code = None         # the one on screen
        self.rows = []
        self.arrivals = []       # newest first
        self.words = []
        self.guests = []         # windows listening to us
        self.active = False
        self.fresh = 0           # landed since the last notice
        self.dirty = asyncio.Event()
        self.over = asyncio.Event()
        self.looking = asyncio.Lock()
        self.wanted = asyncio.Event()   # The port is ours, so the firewall may open.
        self.door = None
        self.rest = ""           # why the port is shut while the window is open: "quiet" or "lost"
        self.noted = -60         # when the remembered phones were last written down
        self.last = 0            # when a phone was here, or a code went up
        self.notices, self.android = notices(), android_notices()
        self.pairing = False     # the iPhone page is open
        self.held = ""           # and what for: "found" or "notices"
        self.finder = self.pull = None
        self.tending = asyncio.Lock()
        self.start = start       # the page the window opens on
        self.power = "on" if is_on() else "off"      # "turning on" or "turning off" while the password card is up
        self.why = ""            # what came of the last try
        self.card = None
        self.then = list(then)   # what somebody asked for that waits for Phone to be on
        self.tasks = set()

    # ---- what the server tells us ----
    def hello(self, code):
        if code is self.code:
            self.code = None
        if code.kept and time.monotonic() - self.noted > 60:
            self.noted = time.monotonic()
            self.book.write(self.server.codes.values())
        self.dirty.set()

    def begin(self, code, arrivals):
        for arrival in arrivals:
            arrival.id, arrival.source, arrival.when = secrets.token_hex(6), code.name, time.time()
        self.arrivals[:0] = reversed(arrivals)
        self.dirty.set()

    def moved(self, code, arrival):
        self.arrivals = [a for a in self.arrivals if a.path or a.live]
        self.dirty.set()

    def arrived(self, code, arrival):
        arrival.when = time.time()
        self.fresh += 1
        self.dirty.set()
        self.task(self.show(arrival, None if self.server.moving() else code))

    async def show(self, arrival, code=None):
        """Its small picture, made in a room of its own. Nothing here opens what a phone sent."""
        arrival.preview = await self.previews.of(arrival.path, arrival.kind or kind(arrival.path))
        self.dirty.set()
        if code:
            self.say(code)

    def text(self, code, text):
        link = text.strip() if text.strip().lower().startswith(("http://", "https://")) and len(text.split()) == 1 else ""
        self.words.insert(0, {"id": secrets.token_hex(6), "text": text, "link": link, "from": code.name})
        del self.words[20:]
        self.dirty.set()
        if not self.active and self.chatter() < 3:
            self.task(self.notice(f"From your {code.name}", text.strip()[:300],
                                  {"open": "Open"} if link else {"copy": "Copy"}, {"open": lambda: launch(link),
                                                                                   "copy": lambda: copy(text)}))

    def taken(self, code, offer):
        offer["taken"] = True
        self.dirty.set()

    def gone(self, code):
        self.dirty.set()

    def lost(self):
        """The page server stopped by itself, or stopped making sense."""
        self.sleep("lost")

    # ---- notices ----
    def say(self, code):
        landed, self.fresh = self.fresh, 0
        if self.active or not landed:
            return
        done = [a for a in self.arrivals if a.path][:landed]
        if not done:
            return
        photos = all(a.kind.startswith("image/") for a in done)
        title = done[0].path.name if landed == 1 else f"{landed} {'photos' if photos else 'files'}"
        if self.chatter() > 2:
            return
        one = landed == 1 and done[0].path.suffix.lower() in OPENS
        self.task(self.notice(title, f"From your {code.name}", {"open": "Open"} if one else {"folder": "Show"},
                              {"open": lambda: launch(done[0].path), "folder": lambda: reveal(done[0].path)},
                              getattr(done[0], "preview", "")))

    def chatter(self):
        return sum(t.get_coro().__name__ == "notice" for t in self.tasks)

    async def notice(self, title, body, buttons, acts, picture=""):
        command = ["notify-send", "--app-name=Phone", "--expire-time=12000", "--wait", "--icon", picture or "phone"]
        command += [f"--action={key}={label}" for key, label in buttons.items()]
        command += [f"--action=default={next(iter(buttons.values()))}"] if buttons else []
        body = body.replace("&", "&amp;").replace("<", "&lt;")
        try:
            tool = await asyncio.create_subprocess_exec(*command, "--", title, body, stdin=asyncio.subprocess.DEVNULL,
                                                        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
            out, _ = await asyncio.wait_for(tool.communicate(), 30)
        except (OSError, asyncio.TimeoutError):
            return
        picked = out.decode().strip()
        act = acts.get(next(iter(buttons), "") if picked == "default" else picked)
        if act:
            act()

    def task(self, work):
        job = asyncio.ensure_future(work)
        self.tasks.add(job)
        job.add_done_callback(self.tasks.discard)

    # ---- what the window asks ----
    async def offer(self, paths):
        for path in paths[:500]:
            path = Path(path)
            if path.is_dir():
                paths = sorted(p for p in path.iterdir() if p.is_file() and not p.name.startswith("."))[:500]
                await self.offer(paths)
                continue
            try:
                size = path.stat().st_size
                with open(path, "rb"):
                    pass
            except OSError:
                self.trouble = f"Couldn’t read {path.name}."
                continue
            if not path.is_file() or any(o.get("file") == str(path) for o in self.server.offers.values()):
                continue
            name = secrets.token_hex(6)
            self.server.offers[name] = {"id": name, "name": path.name, "size": size, "kind": kind(path), "file": str(path)}
        self.server.show()
        self.dirty.set()

    async def handle(self, ask):
        op, name = ask.get("op"), ask.get("id")
        if op in ("notices", "android") and ask.get("on") and self.power != "on":
            self.then.append(ask)
            return
        arrival = next((a for a in self.arrivals if a.id == name and a.path), None)
        code = next((c for c in self.server.codes.values() if c.token == name), None)
        word = next((w for w in self.words if w["id"] == name), None)
        if op == "offer":
            await self.offer([p for p in ask.get("paths", []) if isinstance(p, str)])
        elif op == "offer-text" and str(ask.get("text", "")).strip():
            fresh = secrets.token_hex(6)
            text = str(ask["text"])[:200000]
            self.server.offers[fresh] = {"id": fresh, "name": str(ask.get("name") or text)[:80], "size": len(text), "kind": "text", "text": text}
            self.server.show()
        elif op == "take-back":
            self.server.offers.pop(name, None)
            self.server.show()
        elif op == "open" and arrival:
            (launch if arrival.path.suffix.lower() in OPENS else reveal)(arrival.path)
        elif op == "show" and arrival:
            reveal(arrival.path)
        elif op == "folder":
            self.folder.mkdir(parents=True, exist_ok=True)
            launch(self.folder)
        elif op == "open-link" and word and word["link"]:
            launch(word["link"])
        elif op == "copy" and word:
            copy(word["text"])
        elif op == "drop-word":
            self.words = [w for w in self.words if w is not word]
        elif op == "another":
            shut, before = self.door == "shut", self.code
            await self.look(wake=True)
            if self.code is before and not shut:
                self.renew()
        elif op == "anyway":
            self.anyway = True
            await self.look()
        elif op == "wifi":
            subprocess.Popen([str(ROOT / "bin/bro"), "wifi"], stdin=subprocess.DEVNULL, start_new_session=True)
        elif op == "remember" and code:
            code.kept = bool(ask.get("on"))
            self.book.write(self.server.codes.values())
            self.server.tell_code(code)
        elif op == "forget" and code:
            self.server.forget(code)
            self.book.write(self.server.codes.values())
        elif op == "active":
            self.active = bool(ask.get("on"))
            if self.active:
                self.fresh = 0
                if self.door == "shut":
                    self.task(self.look())
        elif op == "notices":
            if ask.get("on"):
                await asyncio.to_thread(bluetooth_on)
            await asyncio.to_thread(set_notices, bool(ask.get("on")))
            self.notices = notices()
            await self.tend()
        elif op == "bluetooth":
            await asyncio.to_thread(bluetooth_on)
        elif op == "iphone":
            self.pairing = bool(ask.get("on"))
            await self.tend()
        elif op == "android":
            guests = [c for c in self.server.codes.values() if c.kind == "android" and c.session and c.peer]
            guest = max(guests, key=lambda c: c.session.heard, default=None)
            paired = (state() / "android/print").exists()
            # Only a phone that was here with our code gets asked, never whoever has its old address now.
            await asyncio.to_thread(set_android, bool(ask.get("on")) and bool(guest or paired), guest.peer if guest else "")
            if ask.get("on") and guest and not paired:
                import android       # Not paired yet, so the way to the app waits on the phone's page.
                if not any(o.get("text") == android.STORE for o in self.server.offers.values()):
                    await self.handle({"op": "offer-text", "text": android.STORE, "name": "KDE Connect, the app for notices"})
        elif op == "letters":
            import android
            android.answer(state() / "android", str(ask.get("word", "")) if ask.get("same") is True else "no")
        elif op == "page":
            self.start = str(ask.get("name", ""))
        elif op == "forget-all":
            for kept in [c for c in self.server.codes.values() if c.kept]:
                self.server.forget(kept)
            self.book.write([])
        elif op == "raise":
            raise_window()
        elif op in ("on", "off") and not self.power.startswith("turning"):
            self.power, self.why = f"turning {op}", ""
            self.task(self.switch(op))
        self.dirty.set()

    async def switch(self, word):
        await self.look()        # Off shuts the port before anything else.
        why = await asyncio.to_thread(turn, word, lambda job: setattr(self, "card", job if word == "on" else None))
        self.card = None
        self.why = "left" if word == "off" and why else "" if why == "closed" else why
        await self.powered()

    async def powered(self):
        """Phone went on or off, here or somewhere else."""
        self.power = "on" if is_on() else "off"
        self.notices, self.android = notices(), android_notices()
        await self.look()
        if self.power == "on":
            waiting, self.then = self.then, []
            for ask in waiting:
                await self.handle(ask)
        self.dirty.set()

    # ---- the code on screen, and the port behind it ----
    def renew(self):
        if self.code:
            self.server.forget(self.code)
        self.code, self.rows, self.last = None, [], time.monotonic()
        if self.server.listener and self.place:
            import squares
            self.code = self.phones.Code()
            self.server.add(self.code)
            self.rows = squares.squares(self.code.address(self.place["address"], self.listening))
        self.dirty.set()

    async def look(self, wake=False):
        """Find the network again, and listen on it. A new address needs a new code."""
        async with self.looking:
            if self.power != "on":
                await self.shut()
                return
            place = await asyncio.to_thread(self.find)
            allowed = place and (not place["open"] or self.anyway)
            if wake:
                self.rest = ""
            same = self.place and place and all(place[k] == self.place[k] for k in ("interface", "address", "network"))
            if self.server.listener and allowed and same and not self.crowded():
                self.place = place
                self.wanted.set()      # A door that stayed shut gets another try.
                return
            await self.shut()
            self.place, self.trouble = place, ""
            if allowed and not self.rest:
                try:
                    self.listening = await self.server.listen(place["address"], self.port, place["network"])
                    self.wanted.set()
                except RuntimeError:
                    self.trouble = "The part that talks to your phone didn’t start. Restart the PC and open Phone again."
                except OSError:
                    self.trouble = "Something else on this PC is using Phone’s spot. Close it, or restart, and open Phone again."
            self.renew()

    def crowded(self):
        """Somebody else listens on our port too. On a PC without IPv6, claim() leaves another program one instant to get there."""
        return self.server.listener and self.network.listeners(self.listening) != 1

    async def shut(self):
        """The firewall first, then the port. A phone that isn't remembered needs a new code afterward."""
        await self.let_go()
        await self.server.close()
        for code in [c for c in self.server.codes.values() if not c.kept]:
            self.server.forget(code)
        self.code, self.rows = None, []
        self.dirty.set()

    def sleep(self, why):
        async def work():
            async with self.looking:
                self.rest = why
                await self.shut()
        self.task(work())

    async def follow_network(self):
        while True:
            watch = await asyncio.create_subprocess_exec("ip", "-4", "monitor", "address", "route",
                                                         stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE,
                                                         stderr=asyncio.subprocess.DEVNULL)
            try:
                while await watch.stdout.readline():
                    await asyncio.sleep(1)
                    await self.look()
            finally:
                if watch.returncode is None:
                    watch.kill()
            await asyncio.sleep(5)

    async def follow_code(self):
        """A code lasts five minutes, and only a click makes a new one. Five minutes without a phone, and the port shuts too."""
        before = None
        while True:
            now, here = time.monotonic(), [c.token for c in self.server.codes.values() if c.session and c.session.here()]
            if here:
                self.last = now
            if self.code and not self.code.alive():
                self.server.forget(self.code)
                self.code, self.rows = None, []
                self.dirty.set()
            if self.server.listener and now - self.last > QUIET and not self.rest:
                self.sleep("quiet")
            if here != before:
                before = here
                self.dirty.set()
            if self.crowded():
                await self.look()      # It shuts, finds the port taken and says so.
            await asyncio.sleep(2)

    async def follow_notices(self):
        """Only while the window is open: has the phone said yes yet? And is Phone still on?"""
        while True:
            if not self.power.startswith("turning") and is_on() != (self.power == "on"):
                await self.powered()
            if (now := (notices(), android_notices())) != (self.notices, self.android):
                self.notices, self.android = now
                self.dirty.set()
            await self.tend()
            await asyncio.sleep(1)

    async def tend(self):
        """While the iPhone page is open, new phones can find this PC. With notices on, their helper sees to that and presses on until
        they arrive. Before, one that can do nothing else. Both stop when our line breaks, so also when we do."""
        async with self.tending:
            want = "" if not self.pairing or self.power != "on" else "found" if self.notices == "off" else "notices"
            if want != self.held:
                self.held = want
                if self.pull:
                    self.pull.close()
                if self.finder:     # It hides this PC again before anything else shows it.
                    with contextlib.suppress(asyncio.TimeoutError):
                        await asyncio.wait_for(self.finder.wait(), 3)
                self.finder = self.pull = None
                if want == "found" and live():
                    with contextlib.suppress(OSError):
                        self.finder = await asyncio.create_subprocess_exec(str(helper()), "found", stdin=asyncio.subprocess.PIPE)
                        self.pull = self.finder.stdin
            if want == "notices" and (not self.pull or self.pull.is_closing()):      # It comes and goes with Bluetooth.
                with contextlib.suppress(OSError):
                    reader, self.pull = await asyncio.open_unix_connection(str(runtime() / "bros-phone-notices.sock"))
                    self.task(self.hung_up(reader, self.pull))

    async def hung_up(self, reader, pull):
        with contextlib.suppress(OSError):
            await reader.read()
        pull.close()

    async def hold_door(self):
        """While this line is held the firewall lets the home network reach our port. It shuts by itself when we let go."""
        self.line = None
        if not self.network.firewall():
            self.door = "none"
            return
        while True:
            await self.wanted.wait()
            for again in range(5):     # It takes a second's rest after every line.
                reader = await self.knock()
                if reader or not self.wanted.is_set() or not DOOR.exists():
                    break
                await asyncio.sleep(1.2)
            self.door = "open" if reader else "shut" if DOOR.exists() else "later"
            self.dirty.set()
            if reader:
                await reader.read()    # Until it shuts: another network, fifteen minutes, or we hung up.
                self.hang_up()
            else:
                self.wanted.clear()    # The next look at the network tries again.
            if self.wanted.is_set():
                await asyncio.sleep(1.2)
            else:
                self.door = None if reader else self.door
            self.dirty.set()

    async def knock(self):
        try:
            reader, self.line = await asyncio.wait_for(asyncio.open_unix_connection(str(DOOR)), 5)
            if await asyncio.wait_for(reader.readline(), 10) == b"open\n" and self.wanted.is_set():
                return reader      # Otherwise the port went away while we knocked.
        except (OSError, asyncio.TimeoutError):
            pass
        self.hang_up()

    async def let_go(self):
        """The port stays ours until the helper has hung up too."""
        self.wanted.clear()
        line, self.line = getattr(self, "line", None), None
        if line:
            try:
                await self.network.goodbye(line.get_extra_info("socket"))
            except (OSError, ValueError):
                pass         # It broke by itself.
            finally:
                line.transport.abort()

    def hang_up(self):
        line, self.line = getattr(self, "line", None), None
        if line:
            line.transport.abort()

    # ---- the window ----
    def picture(self):
        def one(arrival):
            row = {"id": arrival.id, "name": arrival.path.name if arrival.path else arrival.name, "size": arrival.size,
                   "have": arrival.have, "kind": arrival.kind or kind(arrival.name), "from": arrival.source}
            shown = getattr(arrival, "preview", None)    # None while it's being made, "" when there's nothing to see
            return row | ({"path": str(arrival.path), "uri": arrival.path.as_uri(), "waits": shown is None,
                           "preview": Path(shown).as_uri() if shown else ""} if arrival.path else {})
        phones = [{"id": c.token, "name": c.name, "kind": c.kind, "kept": c.kept,
                   "here": bool(c.session and c.session.here())} for c in self.server.codes.values()
                  if c.session or c.kept]
        return {"colors": self.colors, "calm": self.calm, "network": self.place, "refused": bool(self.place and self.place["open"] and not self.anyway),
                "trouble": self.trouble, "door": self.door, "rest": self.rest, "code": self.rows if self.code else [],
                "address": self.code.address(self.place["address"], self.listening).partition("#")[0] if self.code else "",
                "phones": phones, "arrivals": [one(a) for a in self.arrivals[:SHOWN]], "landed": len(self.arrivals),
                "words": self.words, "folder": str(self.folder), "notices": self.notices, "iphone": said(self.notices), "android": self.android, "start": self.start, "pc": socket.gethostname(),
                "power": self.power, "why": self.why,
                "offers": [{k: v for k, v in o.items() if k != "text"} | ({"kind": "link"} if o.get("text", "").startswith(("http://", "https://")) else {})
                           for o in reversed(self.server.offers.values())]}

    async def paint(self):
        while True:
            await self.dirty.wait()
            self.dirty.clear()
            if self.guests:
                line = json.dumps(self.picture()).encode() + b"\n"
                for guest in list(self.guests):
                    guest.write(line)
            await asyncio.sleep(.08)

    async def guest(self, reader, writer):
        """The window, or a `bro phone send` that found us open."""
        try:
            while line := await reader.readline():
                try:
                    ask = json.loads(line)
                except ValueError:
                    continue
                if ask.get("op") == "watch":
                    self.guests.append(writer)
                    self.dirty.set()
                else:
                    await self.handle(ask)
        except (OSError, ValueError):
            pass
        finally:
            if writer in self.guests:
                self.guests.remove(writer)
                self.pairing = False
                await self.tend()
            writer.close()

    def recent(self):
        """What came in before, so the window never opens empty."""
        try:
            files = [p for p in self.folder.iterdir() if p.is_file() and not p.name.startswith(".")]
            files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
        except OSError:
            return
        for path in files[:24]:
            old = self.inbox.Arrival.__new__(self.inbox.Arrival)
            size = path.stat().st_size
            old.__dict__.update(id=secrets.token_hex(6), path=path, name=path.name, size=size, have=size,
                                kind=kind(path), source="", live=False, when=0)
            self.arrivals.append(old)
            self.task(self.show(old))
        self.previews.tidy(files[:SHOWN])

    async def run(self, paths=(), words=()):
        self.inbox.sweep(self.folder)
        self.recent()
        spot = runtime() / "bros-phone.sock"
        spot.unlink(missing_ok=True)
        old = os.umask(0o177)
        try:
            gate = await asyncio.start_unix_server(self.guest, str(spot), limit=1 << 22)
        finally:
            os.umask(old)
        for work in (self.paint(), self.follow_network(), self.follow_code(), self.follow_notices(), self.hold_door()):
            self.task(work)
        try:
            await self.look()
            await self.offer(list(paths))
            for text in words:
                await self.handle({"op": "offer-text", "text": text})
            window = None
            if self.window:
                window = await asyncio.create_subprocess_exec("qs", "-p", str(HERE / "ui/shell.qml"),
                                                              env=dict(os.environ, BROS_PHONE=str(spot), HYPRBRO_ROOT=str(ROOT)),
                                                              stdin=asyncio.subprocess.DEVNULL)
            closed = asyncio.ensure_future(window.wait()) if window else asyncio.ensure_future(self.over.wait())
            await asyncio.wait({closed, asyncio.ensure_future(self.over.wait())}, return_when=asyncio.FIRST_COMPLETED)
            self.active = False
            if self.card:       # Closing the window is a no to the password card. Once it's answered it's root's, and finishes.
                with contextlib.suppress(OSError):
                    self.card.terminate()
            # Closing the window mid-transfer keeps the transfer. A phone that went quiet doesn't hold us.
            while not self.over.is_set() and self.server.moving():
                await asyncio.sleep(.5)
            await self.shut()       # Nothing more can come, whatever the notices still wait for.
            pictures = [t for t in self.tasks if t.get_coro().__name__ == "show"]
            if pictures and not self.over.is_set():
                await asyncio.wait(pictures, timeout=20)
            notes = [t for t in self.tasks if t.get_coro().__name__ == "notice"]
            if notes and not self.over.is_set():
                await asyncio.wait(notes, timeout=30)
        finally:
            gate.close()
            spot.unlink(missing_ok=True)
            await self.shut()
            for job in list(self.tasks):
                job.cancel()


def launch(thing):
    subprocess.Popen(["xdg-open", str(thing)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, start_new_session=True)


def reveal(path):
    """The folder, with the file picked out."""
    done = subprocess.run(["gdbus", "call", "--session", "--dest", "org.freedesktop.FileManager1", "--object-path",
                           "/org/freedesktop/FileManager1", "--method", "org.freedesktop.FileManager1.ShowItems",
                           json.dumps([Path(path).as_uri()]), ""], stdin=subprocess.DEVNULL, capture_output=True, timeout=10)
    if done.returncode:
        launch(Path(path).parent)


def copy(text):
    subprocess.run(["wl-copy"], input=text.encode(), timeout=5, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def raise_window():
    if shutil.which("hyprctl") and os.environ.get("HYPRLAND_INSTANCE_SIGNATURE"):
        subprocess.run(["hyprctl", "dispatch", "focuswindow", "title:^Phone$"], stdin=subprocess.DEVNULL,
                       capture_output=True, timeout=3)


async def stay(paths, words, start, then):
    desk = Desk(start=start, then=then)
    for number in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        asyncio.get_running_loop().add_signal_handler(number, desk.over.set)
    await desk.run(paths, words)


def main(args):
    act, rest = (args[0], args[1:]) if args and args[0] in SUBS else ("", args)
    if args and args[0] in ("--help", "-h"):
        print(__doc__.split("\n\n")[1])
        return 0
    if act == "folder":
        import inbox
        inbox.folder().mkdir(parents=True, exist_ok=True)
        launch(inbox.folder())
        return 0
    if act == "notices":
        want = rest[0] if rest else ""
        if want not in ("", "on", "off", "android") or len(rest) > 1:
            print("Try bro phone notices on, or bro phone notices off.", file=sys.stderr)
            return 1
        paired = (state() / "android/print").exists()
        if want in ("on", "android") and not is_on():       # The window has the button, and goes on from there.
            droid = want == "android" or paired
            return open_window([], [], "android" if droid else "iphone", [{"op": "android" if droid else "notices", "on": True}] if paired or not droid else [])
        if not want and not is_on():
            print("Phone is off, so your phone’s notices stay on your phone. To turn it on: bro turn on phone")
            return 0
        if want == "android" and not paired:
            return open_window([], [], "android")   # It needs the phone on the send page once, to know which one it is.
        if want == "android" or (want == "on" and paired):
            set_android(True)
        elif want == "on" and notices() != "on":     # An open page is what shows this PC to the phone.
            return open_window([], [], "iphone", [{"op": "notices", "on": True}])
        elif want == "off":
            set_notices(False)
            set_android(False)
        if (droid := android_notices()["state"]) not in ("off", *ENDED):
            print("Your phone and Phone’s window show eight letters. If they’re the same, say yes on both." if droid in LETTERS
                  else "Your Android phone’s notices show up here." if droid in ("on", "flowing")
                  else "Your Android phone’s notices show up here whenever it’s on the same Wi-Fi.")
            if notices() == "off":
                return 0
        line, steps, note = said(notices()).values()
        print("Your phone’s notices stay on your phone." if notices() == "off" else " ".join([*(f"{s}." for s in (line, *steps)), note]).strip())
        return 0
    if act == "off" and not rest:
        why = turn("off")      # An open window hears of it within a second.
        print("Phone is off." if not why else "Phone is off. Its firewall helper is still in this PC. Say bro turn off phone "
              "again, and your password takes it out.")
        return 1 if why else 0
    if act == "forget":
        import phones
        import android
        book = phones.Book(state() / "phones.json")
        known = book.read() or (state() / "android/print").exists()
        set_android(False)
        android.forget(state() / "android")
        if not deliver({"op": "forget-all"}):
            book.write([])
        print("No phone is remembered now." if known else "No phone was remembered.")
        return 0
    if rest and act in ("", "on", "off"):
        print("Try bro phone, or bro phone send with a file.", file=sys.stderr)
        return 1
    paths, words = [], []
    if act == "text":
        words = [" ".join(rest)] if rest else []
    for item in rest if act == "send" else []:
        path = Path(item).expanduser().absolute()
        if path.exists():
            paths.append(str(path))
        elif item.startswith(("http://", "https://")):
            words.append(item)
        else:
            print(f"There’s no file called {item} here.", file=sys.stderr)
            return 1
    return open_window(paths, words)


def open_window(paths, words, start="", then=()):
    asks = ([{"op": "offer", "paths": paths}] if paths else []) + [{"op": "offer-text", "text": w} for w in words]
    asks += [{"op": "page", "name": start}] if start else []
    asks += then
    if deliver({"op": "raise"}):
        for ask in asks:
            deliver(ask)
        return 0
    asyncio.run(stay(paths, words, start, then))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
