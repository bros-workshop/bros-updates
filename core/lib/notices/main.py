"""Session notice receiver, Wayland surface supervisor, and preview entry point."""
import sys
# asyncio and hashlib would load OpenSSL. Nothing here uses the network or needs its hashes.
sys.modules.setdefault("ssl", None)
sys.modules.setdefault("_hashlib", None)
import asyncio
import ctypes
from dataclasses import dataclass
import fcntl
import json
import math
import os
from pathlib import Path
import signal
import socket
import stat
import struct
import subprocess
import time

from model import BASE_SECONDS, Card, DiagnosticLog, Event, PACKET_LIMIT, clickable, friendly, palette, socket_path, state_dir
from send import deliver
from settings import load
from recovery import Settings

ROOT = Path(__file__).resolve().parents[3]
ANCHORS = {"top-right": 9, "top-left": 5, "bottom-right": 10, "bottom-left": 6}
CLOSE_HEADER = struct.Struct("=21I")
CARD_HEADER = struct.Struct("=33I")
MAX_CLIENTS = 16
FRAME_TIMEOUT = .35
ADMISSION_TIMEOUT = .5
CONFIG_SOURCE = "hyprland-config"


def read_json(path):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return {}


def current_deck():
    return read_json(Path(os.environ.get("HYPRBRO_DECK") or state_dir() / "deck.json"))


def current_colors():
    return palette(current_deck())


def still():
    motion = os.environ.get("HYPRBRO_MOTION")
    if motion == "less":
        return True
    welcome = state_dir() / "welcome"
    prefs = (welcome / "preferences.json", welcome / "state.json",
             Path("/var/lib/bros-install/welcome-preferences.json"))
    for path in prefs if motion != "full" else ():
        data = read_json(path)
        if isinstance(data, dict) and data.get("motion") in ("full", "less"):
            if data["motion"] == "less":
                return True
            break
    deck = current_deck()
    resolved = deck.get("_resolved") if isinstance(deck, dict) else None
    return isinstance(resolved, dict) and resolved.get("less_motion") is True


async def command(*args, timeout=.3):
    try:
        process = await asyncio.create_subprocess_exec(*args, stdout=asyncio.subprocess.PIPE,
                                                       stderr=asyncio.subprocess.DEVNULL)
    except OSError:
        return None
    try:
        output, _ = await asyncio.wait_for(process.communicate(), timeout)
        if process.returncode == 0:
            return output.decode("utf-8", errors="replace")
    except asyncio.TimeoutError:
        return None
    finally:
        if process.returncode is None:
            try:
                process.kill()
            except ProcessLookupError:
                pass
            await process.wait()
    return None


@dataclass
class Notice:
    id: int
    card: Card
    born: float
    expires: float
    animated: bool
    opens_log: bool
    settings: bool = False


def gave_up(client):
    """Whether the sender has stopped waiting. By then it has shown its message another way."""
    try:
        return not client.recv(1, socket.MSG_PEEK | socket.MSG_DONTWAIT)
    except BlockingIOError:
        return False
    except OSError:
        return True


class Session:
    def __init__(self, surface):
        self.surface = surface
        self.log = DiagnosticLog(state_dir() / "notices.jsonl")
        self.room = asyncio.Lock()
        self.active = []
        self.next_id = 1
        self.next_frame = 1
        self.admitting = {}
        self.showing = {}
        self.changed = asyncio.Event()
        self.visible = asyncio.Event()
        self.position = "top-right"
        self.colors = current_colors()
        self.dnd_checked = float("-inf")
        self.dnd = False
        self.config_seen = None
        self.desktop = Settings(state_dir(), command)
        self.child = None
        self.card_clicks = False
        self.stop = asyncio.Event()

    async def start_surface(self):
        self.child = await asyncio.create_subprocess_exec(
            self.surface, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            env={**os.environ, "BROS_NOTICES_CARD_CLICKS": "1"})
        ready = await asyncio.wait_for(self.child.stdout.readline(), 2)
        self.card_clicks = ready == b"ready clicks\n"
        if ready not in (b"ready\n", b"ready clicks\n"):
            raise RuntimeError("notice surface didn’t start")

    async def close_surface(self):
        if self.child and self.child.returncode is None:
            self.child.stdin.close()
            try:
                await asyncio.wait_for(self.child.wait(), .5)
            except asyncio.TimeoutError:
                self.child.kill()
                await self.child.wait()

    async def quiet(self, now):
        if now - self.dnd_checked >= .4:
            answer = await command("noctalia", "msg", "notification-dnd-status", timeout=.12)
            # A shell too busy to answer hasn't changed its mind.
            if answer is not None:
                self.dnd = answer.strip() == "on"
            self.dnd_checked = now
        return self.dnd

    async def accept(self, event, *, presentation=None):
        async with self.room:
            settings = load()
            if not settings["enabled"] or self.child.returncode is not None:
                return None
            if (state_dir() / "bailed").is_file():
                return None
            if event.source == CONFIG_SOURCE and event.raw == self.config_seen:
                return b"ok"
            card = presentation or friendly(event)
            if self.card_clicks and settings["click"] == "open":
                card = clickable(card)
            now = time.monotonic()
            quiet = False
            if card.severity != "bad":
                quiet = await self.quiet(now)
                # The settings can change while the shell answers.
                settings = load()
                if not settings["enabled"]:
                    return None
                now = time.monotonic()
            if quiet:
                self.log.append(event)
                return b"ok"
            # Most sessions never show a card, so the drawing code loads with the first one, before its clock starts.
            import render  # noqa: F401
            now = time.monotonic()
            self.position = settings["position"]
            self.colors = current_colors()
            self.active = [notice for notice in self.active if notice.expires > now]
            duration = BASE_SECONDS[card.severity]
            discard = None
            if len(self.active) == 3:
                rank = {"good": 0, "warn": 1, "bad": 2}
                discard = min(self.active, key=lambda notice: rank[notice.card.severity])
                if rank[discard.card.severity] > rank[card.severity]:
                    self.log.append(event)
                    return b"ok"
                discarded_at = self.active.index(discard)
                self.active.pop(discarded_at)
            ident = self.next_id
            self.active.append(Notice(ident, card, now, now + duration * settings["duration"] / 100,
                                      card.severity == "bad" and not still(), event.source.casefold() != "preview",
                                      event.source == CONFIG_SOURCE))
            self.next_id = self.next_id % (2**32 - 1) + 1
            shown = asyncio.get_running_loop().create_future()
            self.admitting[ident] = shown
            self.changed.set()
            committed = False
            try:
                await asyncio.wait_for(shown, FRAME_TIMEOUT)
                self.log.append(event)
                committed = True
            except asyncio.TimeoutError:
                return b"retry"
            finally:
                self.admitting.pop(ident, None)
                self.showing.clear()
                if not committed:
                    # A dismissal or disable during the wait takes precedence
                    # over rolling back an unconfirmed replacement.
                    pending = any(notice.id == ident for notice in self.active)
                    self.active = [notice for notice in self.active if notice.id != ident]
                    if discard and pending and discard.expires > time.monotonic() and load()["enabled"]:
                        self.active.insert(discarded_at, discard)
                        self.active.sort(key=lambda notice: notice.born)
                    self.changed.set()
            if event.source == CONFIG_SOURCE:
                self.config_seen = event.raw
                self.settings_settled(but=ident)
            return b"ok"

    def settings_settled(self, but=None):
        """Take away a card about a mistake that is fixed, or that a newer card is about."""
        left = [notice for notice in self.active if not notice.settings or notice.id == but]
        if left != self.active:
            self.active = left
            self.changed.set()

    async def clients(self, listener):
        loop = asyncio.get_running_loop()
        pending = set()

        async def serve(client):
            with client:
                try:
                    packet = await asyncio.wait_for(loop.sock_recv(client, PACKET_LIMIT + 1), 1)
                    event = Event.load(packet)
                    if gave_up(client):
                        return
                    stop = event == Event("bros-notices-control", "info", "stop")
                    if stop:
                        await loop.sock_sendall(client, b"ok")
                        self.stop.set()
                        return
                    try:
                        response = await asyncio.wait_for(self.accept(event), ADMISSION_TIMEOUT)
                    except asyncio.TimeoutError:
                        response = b"retry"
                    if response:
                        await asyncio.wait_for(loop.sock_sendall(client, response), .08)
                except (OSError, TimeoutError, ValueError, UnicodeError):
                    pass

        try:
            while True:
                client, _ = await loop.sock_accept(listener)
                if len(pending) >= MAX_CLIENTS:
                    client.close()
                    continue
                task = asyncio.create_task(serve(client))
                pending.add(task)
                task.add_done_callback(pending.discard)
        finally:
            await cancel(pending)

    async def refresh_config(self, *, retry=True):
        before = self.config_seen
        output = await command("hyprctl", "-j", "configerrors", timeout=.4)
        if output is None:
            return
        try:
            errors = json.loads(output)
        except ValueError:
            return
        if not isinstance(errors, list) or not all(isinstance(error, str) for error in errors):
            return
        if (state_dir() / "bailed").exists():
            return
        restored = await self.desktop.update(output)
        raw = "\n".join(errors).strip("\n")
        if not raw.strip():
            async with self.room:
                # An answer from before the compositor sent a new error must not make that error new again.
                if self.config_seen == before:
                    self.config_seen = None
                    self.settings_settled()
            return
        if not restored:
            return  # The compositor's own card names the file, the line and the keys that still work.
        event = Event(CONFIG_SOURCE, "error", raw)
        if len(event.packet()) <= PACKET_LIMIT:
            try:
                card = Card("bad", "BrOS", "Some new settings didn’t work.",
                            "BrOS went back to the last ones that did.", "Details" if load()["click"] == "open" else "")
                response = await self.accept(event, presentation=card)
                if response == b"ok":
                    # The compositor may have drawn its own while nobody was here. It keeps a card that holds emergency keys.
                    await command("hyprctl", "dismissnotify", "settings")
                if retry and response == b"retry":
                    await asyncio.sleep(.25)
                    await self.refresh_config(retry=False)
            except (OSError, UnicodeError):
                pass

    async def reopen_report(self, message):
        await self.accept(Event("reopen", "info", message))

    async def config_watch(self, sock):
        loop = asyncio.get_running_loop()
        while not self.stop.is_set():
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as events:
                events.setblocking(False)
                try:
                    await loop.sock_connect(events, str(sock))
                    if not hasattr(self, "reopen") and (ROOT / "peaceout/lib/reopen.py").exists():
                        sys.path.insert(0, str(ROOT / "peaceout/lib"))
                        import reopen
                        self.reopen = reopen.Session(self.reopen_report)
                        self.recording = asyncio.create_task(self.reopen.run())
                    await self.refresh_config()
                    fragment = b""
                    while packet := await loop.sock_recv(events, 16384):
                        lines = (fragment + packet).split(b"\n")
                        fragment = lines.pop()
                        if len(fragment) > 65536:
                            fragment = b""
                        if hasattr(self, "reopen"):
                            self.reopen.feed(lines)
                        if any(line.startswith(b"configreloaded>>") for line in lines):
                            await self.refresh_config()
                    self.stop.set()
                    return
                except OSError:
                    await asyncio.sleep(1)

    async def preferences(self):
        while True:
            await self.visible.wait()
            await asyncio.sleep(.3)
            if not self.visible.is_set():
                continue
            if (state_dir() / "bailed").is_file():
                self.stop.set()
                return
            prefs = load()
            if not prefs["enabled"]:
                self.active.clear()
                self.changed.set()
            elif prefs["position"] != self.position:
                self.position = prefs["position"]
                self.changed.set()

    def open_log(self):
        try:
            subprocess.Popen(
                [sys.executable, "-I", "-B", str(ROOT / "notices/bin/log_dialog.py")],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
        except OSError as err:
            print(f"bros-notices: could not open the notice log: {err}", file=sys.stderr)

    def open_doctor(self):
        try:
            subprocess.Popen([ROOT / "bin/bro", "doctor", "--dialog"],
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             start_new_session=True)
        except OSError as err:
            print(f"bros-notices: could not open the Doctor: {err}", file=sys.stderr)

    def open_job(self, ident):
        try:
            subprocess.Popen([sys.executable, "-ISB", str(ROOT / "bigbro/job_notice.py"), ident],
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             start_new_session=True)
        except OSError as err:
            print(f"bros-notices: could not open the job: {err}", file=sys.stderr)

    async def clicks(self):
        while data := await self.child.stdout.readline():
            try:
                verb, number = data.split()
                ident = int(number)
            except ValueError:
                continue
            if verb in (b"click", b"open"):
                notice = next((item for item in self.active if item.id == ident), None)
                if notice is None or notice.expires <= time.monotonic():
                    continue
                if verb == b"open" and notice.opens_log and load()["click"] == "open":
                    if notice.card.job:
                        self.open_job(notice.card.job)
                    elif notice.card.opens == "doctor":
                        self.open_doctor()
                    else:
                        self.open_log()
                self.active = [notice for notice in self.active if notice.id != ident]
                self.changed.set()
            elif verb == b"shown":
                for future in self.showing.pop(ident, ()):
                    if not future.done():
                        future.set_result(None)
        self.stop.set()

    async def paint(self):
        while True:
            self.changed.clear()
            now = time.monotonic()
            self.active = [notice for notice in self.active if notice.expires > now]
            if self.active:
                self.visible.set()
                serial = self.next_frame
                self.next_frame = self.next_frame % (2**32 - 1) + 1
                header, pixels = self.frame(now, serial)
                pending = [self.admitting[notice.id] for notice in self.active if notice.id in self.admitting]
                if pending:
                    self.showing[serial] = pending
                self.child.stdin.write(header + pixels)
                await self.child.stdin.drain()
            elif self.visible.is_set():
                self.visible.clear()
                self.child.stdin.write(bytes(self.frame_header().size))
                await self.child.stdin.drain()
                # Cards are megabytes of pixels. Hand them back once the last one is gone.
                ctypes.CDLL(None).malloc_trim(0)
            # visible describes the frame sent. A dismissal during drain()
            # changes active and must still send a hide on the next pass.
            now = time.monotonic()
            delay = min((notice.expires - now for notice in self.active), default=None)
            if any(notice.animated and now - notice.born < 1.8 for notice in self.active):
                delay = min(delay, .085)
            try:
                await asyncio.wait_for(self.changed.wait(), delay)
            except asyncio.TimeoutError:
                pass

    def frame_header(self):
        return CARD_HEADER if self.card_clicks else CLOSE_HEADER

    def frame(self, now, serial):
        from PIL import Image
        from render import DPI, GAP, PAD, image
        items = []
        for notice in self.active if self.position.startswith("top") else reversed(self.active):
            age = now - notice.born
            pulse = .9 * math.sin(math.pi * age / 1.8)**2 if notice.animated and 0 <= age < 1.8 else 0
            raster, hit = image(notice.card, self.colors, pulse)
            items.append((notice.id, raster, hit))
        width = items[0][1].width // DPI
        height = sum(raster.height // DPI for _, raster, _ in items) - GAP * (len(items) - 1)
        sheet = Image.new("RGBA", (width * DPI, height * DPI))
        hits = []
        y = 0
        for ident, raster, (hx, hy, hw, hh) in items:
            sheet.alpha_composite(raster, (0, y * DPI))
            body = (PAD, y + PAD, raster.width // DPI - 2 * PAD, raster.height // DPI - 2 * PAD)
            hits.append(ident)
            if self.card_clicks:
                hits.extend(body)
            hits.extend((hx, hy + y, hw, hh))
            y += raster.height // DPI - GAP
        protocol = self.frame_header()
        header = protocol.pack(serial, width, height, ANCHORS[self.position], DPI, len(items),
                               *hits, *([0] * (protocol.size // 4 - 6 - len(hits))))
        return header, sheet.convert("RGBa").tobytes("raw", "BGRa" if sys.byteorder == "little" else "aRGB")


async def cancel(tasks):
    tasks = list(tasks)
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)


async def run(surface):
    sock = socket_path()
    lock_fd = os.open(sock.with_suffix(".lock"), os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_RDWR, 0o600)
    with os.fdopen(lock_fd, "rb"):
        try:
            fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        session = Session(surface)
        try:
            await session.start_surface()
            if sock.exists():
                attrs = sock.lstat()
                if not stat.S_ISSOCK(attrs.st_mode) or attrs.st_uid != os.getuid():
                    raise OSError("unsafe notice socket")
                sock.unlink()
            with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as listener:
                old = os.umask(0o177)
                try:
                    listener.bind(str(sock))
                finally:
                    os.umask(old)
                try:
                    listener.listen(MAX_CLIENTS)
                    listener.setblocking(False)
                    loop = asyncio.get_running_loop()
                    for sig in (signal.SIGINT, signal.SIGTERM):
                        loop.add_signal_handler(sig, session.stop.set)
                    events = sock.parent / "hypr" / os.environ["HYPRLAND_INSTANCE_SIGNATURE"] / ".socket2.sock"
                    workers = [asyncio.create_task(coro) for coro in
                               (session.clients(listener), session.clicks(), session.paint(),
                                session.config_watch(events), session.preferences(), session.stop.wait())]
                    try:
                        done, _ = await asyncio.wait(workers, return_when=asyncio.FIRST_COMPLETED)
                        for worker in done:
                            worker.result()
                    finally:
                        if hasattr(session, "recording"):
                            workers.append(session.recording)
                        await cancel(workers)
                finally:
                    sock.unlink(missing_ok=True)
        finally:
            await session.close_surface()


def preview(path, deck):
    from PIL import Image
    from render import DPI, image
    colors = current_colors()
    if deck:
        if not deck.replace("-", "").isalnum():
            raise ValueError("invalid preview deck")
        colors = palette(read_json(ROOT / "longboard" / "decks" / deck / "deck.json"))
    sample = Event("hyprland-config", "error", "preview", "Hold up, bro. BrOS couldn’t read a setting.",
                   "Fix the line and save it. Stuck? Super + Ctrl + Alt + B bails.", "~/.config/hypr/monitors.lua:12")
    raster, _ = image(friendly(sample), colors)
    raster.resize((raster.width // DPI, raster.height // DPI), Image.Resampling.LANCZOS).save(path)


def main():
    if len(sys.argv) == 3 and sys.argv[1] == "--surface":
        try:
            return asyncio.run(run(sys.argv[2]))
        except (OSError, ValueError, TimeoutError, RuntimeError) as err:
            sys.exit(f"bros-notices: {err}")
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--surface", metavar="PATH")
    opts = parser.add_mutually_exclusive_group()
    opts.add_argument("--preview", type=Path, metavar="PNG")
    opts.add_argument("--stop", action="store_true")
    parser.add_argument("--deck")
    args = parser.parse_args()
    try:
        if args.preview:
            preview(args.preview, args.deck)
        elif args.stop:
            deliver(Event("bros-notices-control", "info", "stop"))
        elif args.surface:
            asyncio.run(run(args.surface))
        else:
            parser.error("use --surface PATH, --preview PNG or --stop")
    except (OSError, ValueError, TimeoutError, RuntimeError) as err:
        parser.exit(1, f"bros-notices: {err}\n")


if __name__ == "__main__":
    main()
