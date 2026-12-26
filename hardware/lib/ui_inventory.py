"""Serial companion of one open Hardware page.

Print choices go to the authenticated GUI owner. The chooser and mixer stay
with Top Shelf. Device labels never become commands.
"""
from collections import Counter
from contextlib import closing
from dataclasses import asdict
import json
import os
from pathlib import Path
import select
import socket
import sqlite3
import sys
import threading
import time

ROOT = Path(__file__).resolve().parents[2]
if not __package__:
    sys.path.insert(0, str(ROOT))
    from hardware.lib import inventory, printing, readings, ui_printing
else:
    from . import inventory, printing, readings, ui_printing


def queue_summary(q):
    return {"help": printing.HELP.get(q.reason, ""), "shared": q.shared, "accepting": q.accepting,
            "jobs": [{"number": j.number, "state": j.state.name.capitalize(), "reason": j.reason}
                     for j in q.jobs]}


class DeskCard:
    """Compare two visible Hardware readings. Keep no activity trail after the page closes."""
    def __init__(self, desktop, folder):
        self.desktop, self.folder = desktop, folder
        self.first = None
        self.invite = False

    def read(self, audio):
        from hardware.lib.desk import selected
        from hardware.lib.docks import DockSetups, ReviewRequired
        self.invite = False
        try:
            view = self.desktop.read(audio=False)
            if not view.key:
                self.first = None
                return None
            speaker = selected(audio) if isinstance(audio, dict) and audio.get("default", {}).get("output") else None
            if speaker:
                if not self.first or self.first[0] != view.connection:
                    self.first = view.connection, {p.workspace: p.display for p in view.places}, speaker.key
                _, before, output = self.first
                moved = any(p.workspace in before and before[p.workspace] != p.display for p in view.places)
                switched = speaker.key != output and audio["default"]["output"]["chosen_set"] is True
                if moved and switched:
                    with closing(DockSetups(self.folder, self.desktop)) as owner:
                        self.invite = owner.offer(view.key, view.connection, workspace_changed=True, output_changed=True)
            return view
        except (ReviewRequired, OSError, sqlite3.Error, KeyError, TypeError, AttributeError, ValueError):
            self.first = None
            return None


class Inventory(inventory.Inventory):
    """Extend the normal device projection with this user's visible queue state."""
    setup = None

    def refresh(self, *, queues=(), **owners):
        self.audio_available = isinstance((owners.get("audio") or {}).get("devices"), list)
        self.bluetooth_available = isinstance(owners.get("bluetooth"), dict)
        if self.setup and (view := self.setup.read(owners.get("audio"))):
            owners["docks"] = (view.snapshot(),)
            owners["dock_names"] = {view.key: " · ".join(s.label for s in view.screens if not s.internal)}
        # Join on Inventory's opaque session handle, never on a displayed label.
        self.queues = {
            self._item("printer", q.name, "", "").handle: queue_summary(q)
            for q in queues
        }
        return super().refresh(queues=queues, **owners)


def system_report():
    """Only the relevant Spotter reads. Always check current monitor connections."""
    from core.spotter import spot
    gpus = spot.detect_gpus()
    cpu = spot.cpu_info()
    # Spotter also returns an object when the process has no CPU information.
    if not (cpu.get("model") or cpu.get("threads")):
        cpu = None
    return dict(cpu=cpu, memory=spot.memory(), gpus=gpus, monitors=spot.detect_monitors(gpus))


def owner_read(program, *args):
    # Match Toggles. Use the Mixer in this release even if the launcher
    # has a minimal PATH, and respect the selected Top Shelf executable.
    if program == "bro" and args == ("mixer", "state", "--json"):
        return readings._run(str(ROOT / "mixer/bin/bro-mixer"), "state", "--json")
    if program == "noctalia":
        program = os.environ.get("HYPRBRO_NOCTALIA") or program
    return readings._run(program, *args)


class Page:
    def __init__(self, *, run=owner_read, report=system_report, desk=printing.PrintDesk.local,
                 sys_root="/sys", udev="/run/udev/data", printers=None, setup=None):
        self.book = Inventory()
        self.book.setup = setup
        self.progress = lambda _: None
        self.run, self.report, self.desk = run, report, desk
        self.paths = dict(sys_root=sys_root, udev=udev)
        self.open_printers, self.printers = printers, None

    def close(self):
        if self.printers:
            self.printers.close()
            self.printers = None

    def changed(self):
        if self.printers:
            self.printers.worker.changed()

    def read(self):
        try:
            spot = self.report()
        except (OSError, ValueError, TypeError, IndexError, KeyError, ImportError):
            spot = None
        desk = None
        if self.printers and not self.printers.access():
            self.close()
        if not self.printers:
            try:
                desk = self.desk()
                if desk and self.open_printers:
                    self.printers = self.open_printers(desk)
            except printing.PrintError:
                pass
        self.other = readings.collect(self.book, spot=spot, desk=None if self.printers else desk,
                                      run=self.run, **self.paths)
        self.snapshot = dict(scheduler=desk is not None, mixer=self.book.audio_available,
                             bluetooth=self.book.bluetooth_available, system=spot is not None)
        return self.request({"op": "read"})

    def request(self, message):
        devices = list(self.other)
        queues = dict(self.book.queues)
        offers = {}
        outcome = ""
        focus = ""
        if self.printers:
            drivers = getattr(self.printers, "drivers", None)
            if message.get("op") == "printer-home":
                outcome = self.printers.choose_home(message.get("activation"), message.get("yes"))
                message = {"op": "read"}
            if drivers and message.get("op") == "driver":
                outcome = drivers.apply(message.get("key"), self.progress)
                drivers.scan()
                self.printers.worker.changed()
                message = {"op": "read"}
            self.printers.send(message)
            state = self.printers.state
            self.snapshot.update(printing=state, scheduler=not state["incomplete"] and state["status"] != "closed")
            for card in self.printers.cards:
                devices.append(card.device)
                if card.details:
                    if outcome and drivers.selected == card.details.name:
                        focus = card.device.handle
                    summary = queue_summary(card.details)
                    for job in summary["jobs"]:
                        job.update(self.printers.documents.get(job["number"], {}))
                    queues[card.device.handle] = summary
            if drivers and state["status"] != "closed":
                for existing, name, label, offer in drivers.entries:
                    if existing:
                        matching = [c.device for c in self.printers.cards if c.details and c.details.name == existing]
                        if len(matching) != 1:
                            continue
                        item = matching[0]
                    else:
                        item = self.book._item("printer", name, label, "Needs a driver", "Connected by USB", attention=True)
                        devices.append(item)
                    offers[item.handle] = offer
            devices.sort(key=lambda d: (not d.attention, not d.recent, not d.active, d.built_in,
                                        d.kind, d.name.casefold()))
        labels = Counter((device.kind, device.name.casefold()) for device in devices)
        rows = []
        for device in devices:
            row = asdict(device)
            row["matches"] = labels[device.kind, device.name.casefold()]
            if device.kind == "dock" and self.book.setup and self.book.setup.invite:
                row["state"] = "Keep this setup for next time?"
            if device.kind == "printer":
                row["facts"] = tuple("Printing paused" if fact == "Queue paused" else fact
                                     for fact in device.facts)
                row["queue"] = queues.get(device.handle)
                if device.handle in offers:
                    row["driver"] = offers[device.handle]
            rows.append(row)
        home = getattr(self.printers, "home", None)
        return dict(self.snapshot, devices=rows, driverNotice=outcome, driverFocus=focus,
                    printerHome=home.activation if home else "")


# The kernel can announce both the USB parent and several child devices. Wait
# for udev to attach its metadata. No timers run while there are no changes.
_SUBSYSTEMS = {b"SUBSYSTEM=" + name for name in
               (b"input", b"bluetooth", b"net", b"drm", b"usb", b"block", b"power_supply", b"video4linux", b"sound")}


def device_event(payload, address):
    if address[0] != 0:  # kernel notifications only
        return False
    return not _SUBSYSTEMS.isdisjoint(payload.split(b"\0"))


def monitor():
    events = None
    try:
        events = socket.socket(socket.AF_NETLINK, socket.SOCK_DGRAM, 15)  # NETLINK_KOBJECT_UEVENT
        events.bind((0, 1))
        return events
    except OSError:
        # Sandboxes and restricted seats can still use explicit refresh.
        if events is not None:
            events.close()
        return None


class Lines:
    """The page's requests. Two can arrive in one read, and select() can't see a line Python already holds."""
    def __init__(self, stream):
        self.fd, self.data, self.closed = stream.fileno(), b"", False

    def fileno(self):
        return self.fd

    def waiting(self):
        return self.closed or b"\n" in self.data

    def ready(self):
        return self.waiting() or bool(select.select([self], [], [], 0)[0])

    def next(self):
        """One line, "" at the end, or None while a line is still arriving."""
        if not self.waiting():
            more = os.read(self.fd, 65536)
            self.data += more
            self.closed = not more
        line, end, rest = self.data.partition(b"\n")
        if end:
            self.data = rest
            return line.decode(errors="replace") + "\n"
        return "" if self.closed else None


def serve(page, names, events=None, *, guarded=False):
    """Keep one Inventory until the view closes. Stop immediately on stdin EOF."""
    typed = Lines(sys.stdin)

    def progress(percent):
        if typed.ready():
            line = typed.next()
            if line is not None and line.strip() in ("", "cancel-driver"):
                raise InterruptedError
        print(json.dumps({"driverProgress": percent}), flush=True)

    page.progress = progress

    def refresh(message=None):
        try:
            answer = page.read() if message is None else page.request(message)
        except Exception:
            # Owner errors may include private metadata. Clear stale rows.
            page.close()
            answer = dict(devices=[], error=True)
        print(json.dumps(dict(answer, products=names, guarded=guarded)), flush=True)

    # A slow stick can need minutes to finish. The list stays live meanwhile, so the answer comes from a thread.
    answers, tell = os.pipe()

    def drive(op, block):
        from hardware.lib import drives

        def say(text, **fields):
            os.write(tell, (json.dumps(dict(driveNotice=text, **fields)) + "\n").encode())

        try:
            answer = drives.act(op, block, waiting=lambda name: say(
                f"Finishing the last writes to {name}. Keep it plugged in.", waiting=True))
            say(answer.text, done=answer.done)
        except Exception:
            say("Couldn’t check this drive. Keep it plugged in and try again.", done=False)

    refresh()
    deadline = None
    while True:
        sources = [typed, answers] if events is None else [typed, answers, events]
        timeout = 0 if typed.waiting() else None if deadline is None else max(0, deadline - time.monotonic())
        ready, _, _ = select.select(sources, [], [], timeout)
        if not ready and not typed.waiting():
            deadline = None
            refresh()
            continue
        if answers in ready:
            sys.stdout.write(os.read(answers, 65536).decode())
            sys.stdout.flush()
        if events in ready:
            try:
                payload, address = events.recvfrom(8192)
                if device_event(payload, address):
                    if {b"SUBSYSTEM=usb", b"SUBSYSTEM=net"}.intersection(payload.split(b"\0")):
                        page.close()  # Recheck on attachment, never on an idle timer.
                    else:
                        page.changed()
                    deadline = time.monotonic() + 0.45
            except OSError:
                events.close()
                events = None
                page.changed()
                deadline = time.monotonic()
        if typed in ready or typed.waiting():
            line = typed.next()
            if line is None:
                continue
            if not line:
                page.close()
                return
            if line.strip() == "cancel-driver":
                continue
            if line.strip() == "read":
                deadline = None
                refresh()
            else:
                try:
                    message = json.loads(line)
                except ValueError:
                    message = {}
                if isinstance(message, dict) and message.get("op") in ("files", "eject"):
                    threading.Thread(target=drive, args=(message["op"], page.book.drives.get(message.get("handle"), "")),
                                     daemon=True).start()
                    continue
                refresh(message if isinstance(message, dict) else {})


def live_page():
    # A status handoff can list the scheduler's existing queues without
    # opening the print worker, which also discovers and configures printers.
    status_only = os.environ.get("HYPRBRO_HARDWARE_STATUS_ONLY") == "1"
    setup = None
    if not status_only and os.environ.get("HYPRLAND_INSTANCE_SIGNATURE"):
        sys.path[:0] = [str(ROOT / "mixer"), str(ROOT / "send/lib")]
        from hardware.lib.desk import local, ReviewRequired
        from send import env
        import mixer
        try:
            setup = DeskCard(local(mixer), env.state_dir() / "controls")
        except ReviewRequired:
            pass
    return Page(printers=None if status_only else ui_printing.local, setup=setup)


def main():
    from core.lib.product_names import NAMES
    names = {key: NAMES[key] for key in ("devices", "system_controls")}
    if os.environ.get("HYPRBRO_NO_LIVE") == "1" or os.environ.get("HYPRBRO_TEST_SANDBOX"):
        # A guarded desktop must never fall through to host /sys, CUPS or IPC.
        root = Path(os.environ["HOME"])
        page = Page(sys_root=root / "sys", udev=root / "run/udev/data",
                    run=lambda *_: "", report=lambda: None, desk=lambda: None)
        serve(page, names, guarded=True)
    else:
        serve(live_page(), names, monitor())


if __name__ == "__main__":
    main()
