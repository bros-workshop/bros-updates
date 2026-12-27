"""Remember which apps are open and where, and start bringing them back at sign-in. Runs inside the Notices event loop.

Nothing here runs on a timer. A change on the desktop is looked at once it has settled, over Halfpipe's own socket, and
written only when the answer differs from the last one.
"""
import asyncio
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import apps_back
import desk
import places
import work
import viewers

ERRORS = (OSError, ValueError, TypeError, KeyError, IndexError, AttributeError, subprocess.SubprocessError)
# What moves a window is looked at soon. What only changes the view, a title or the focus can wait a little.
SOON = {b"openwindow", b"closewindow", b"movewindow", b"changefloatingmode", b"fullscreen", b"pin", b"togglegroup",
        b"moveintogroup", b"moveoutofgroup", b"monitoradded", b"monitorremoved", b"moveworkspace", b"brosresize"}
LATER = {b"workspace", b"activewindow", b"focusedmon"}
LINGER = 5  # seconds it may wait
MENU = b"hyprbro-peace"
ASKED = 120  # seconds an app that asked "save changes?" at shutdown may take to close and still come back


def shutting_down():
    # Restarts without the power menu also pass through logind. Asked only when windows went away, never on a timer.
    try:
        call = ["busctl", "--system", "--auto-start=no", "--timeout=0.3", "get-property", "org.freedesktop.login1",
                "/org/freedesktop/login1", "org.freedesktop.login1.Manager", "PreparingForShutdown"]
        return subprocess.check_output(call, stderr=subprocess.DEVNULL, timeout=2, text=True).strip() == "b true"
    except (OSError, subprocess.SubprocessError):
        return False


class Memory:
    """The record of this desktop. save() runs in a worker thread, one at a time."""

    def __init__(self, record=None):
        self.apps = apps_back.Apps()
        self.salt = record["salt"] if record else secrets.token_hex(4)
        self.boot = work.boot()
        # Where each workspace belongs while its display is away.
        self.belongs = {row["id"]: row["display"] for row in record["desks"] if row["display"]} if record else {}
        self.windows, self.trees, self.titled = {}, {}, set()   # as last saved: {address: window}, {workspace: split}
        self.held, self.closed, self.kept, self.until = False, set(), {}, 0
        self.moved = set()
        self.last = None

    def close(self, address):
        """Called as a window closes. If everything is being closed, this one was not closed by the person."""
        if work.frozen():
            self.held = True
        elif time.monotonic() > self.until:
            return
        self.closed.add(address)

    def save(self):
        if work.mode() == "fresh" or work.frozen():
            return
        if self.held:
            # The shutdown stopped, because an app asked something. What had already closed stays in the record.
            self.held, self.until = False, time.monotonic() + ASKED
        monitors, workspaces, clients = work.look("monitors", "workspaces", "clients")
        here = {client["address"] for client in clients}
        for address in self.closed & self.windows.keys() - here:
            self.kept[address] = self.windows[address], dict(self.trees)
        self.closed.clear()
        consent = work.consent()
        found = self.apps.know(clients, self.salt, consent)
        again = {found[a]["app"] for a in found if a not in self.windows}
        self.kept = {a: row for a, row in self.kept.items() if row[0][1]["app"] not in again and a not in here
                     and row[0][1].get("consent", consent) == consent}

        homes, keys = {}, {screen.key: screen.port for screen in places.displays(monitors)}
        ports = {port: key for key, port in keys.items()}
        for row in workspaces:
            name, now = desk.desk(row), ports.get(row.get("monitor"))
            home = self.belongs.get(name)
            if home and home not in keys and name not in self.moved:
                homes[name] = home
            elif now:
                self.belongs[name] = now
        self.moved.clear()

        everyone, known, trees = list(clients), dict(found), {}
        for address, ((client, row), before) in self.kept.items():
            everyone.append(client)
            known[address] = row
            trees = {**before, **trees}  # the oldest split knows the most windows
        live = {c["address"] for c in everyone}
        for name in list(trees):
            # An old split serves only while nothing new has joined it.
            if any(c["address"] not in trees[name] for c in clients
                   if c["address"] in found and not c["floating"] and desk.desk(c["workspace"]) == name):
                del trees[name]
        record = {**desk.picture(monitors, workspaces, everyone, known, homes, trees), "salt": self.salt, "boot": self.boot}
        self.titled = {a for a in found if found[a].keys() & {"mark", "folder"} or found[a]["app"] == apps_back.FILES}
        if consent:
            # A viewer may have opened empty and only now loaded its first file.
            self.titled.update(c["address"] for c in clients if c.get("class") in viewers.PROGRAMS)

        data = json.dumps(record, separators=(",", ":"), ensure_ascii=False).encode()
        if data != self.last or not (work.state()/"windows").exists():
            with work.locked() as folder:
                if (work.frozen() or work.mode() == "fresh" or consent != work.consent()
                        or self.windows.keys() - live and shutting_down()):
                    return
                work.atomic(folder/"windows", data)
            self.last = data
        self.windows = {c["address"]: (c, found[c["address"]]) for c in clients if c["address"] in found}
        self.trees = {desk.desk(row): row["tiles"] for row in workspaces if row.get("tiles")}

    def came_back(self):
        """A display is here again. Its workspaces go home, unless the person has put them somewhere since."""
        monitors, workspaces = work.look("monitors", "workspaces")
        ports = {screen.key: screen.port for screen in places.displays(monitors)}
        for row in workspaces:
            name = desk.desk(row)
            port = ports.get(self.belongs.get(name))
            if port and row.get("monitor") != port and desk.named(name):
                work.ask(f"/dispatch hl.dsp.workspace.move({{ workspace = {json.dumps(name, ensure_ascii=False)}, "
                         f"monitor = {json.dumps(port)} }})")


class Session:
    def __init__(self, report):
        self.report = report
        self.change, self.soon = asyncio.Event(), asyncio.Event()
        self.display = False
        self.memory = None
        self.unplugged = 0

    def feed(self, lines):
        for line in lines:
            event, _, rest = line.partition(b">>")
            if not self.memory:
                continue
            if event == b"closewindow":
                self.memory.close("0x" + rest.decode())
            elif event == b"monitorremoved":
                self.unplugged = time.monotonic()
                self.memory.moved.clear()  # what moved just now was moved by the display going away
            elif event == b"monitoradded":
                self.display = True
            elif event == b"moveworkspace" and time.monotonic() - self.unplugged > 3 and not self.display:
                self.memory.moved.add(name if (name := rest.partition(b",")[0].decode(errors="replace")).isdigit()
                                      or name.startswith("special:") else "name:" + name)
            if event in SOON or event == b"openlayer" and rest == MENU:
                self.soon.set()
                self.change.set()
            elif event in LATER or event == b"windowtitle" and "0x" + rest.decode() in self.memory.titled:
                self.change.set()

    async def run(self):
        record = None
        try:
            record, stopped = await asyncio.to_thread(work.claim)
            if record and stopped is not None:
                record = await self.question(record, stopped)
            if record and record["windows"]:
                await self.bring_back(record)
        except ERRORS:
            await self.report("BrOS couldn’t bring your apps back. Open them from the launcher.")
        self.memory = Memory(record)
        self.display = bool(record)  # a display may have come on while the apps did
        self.soon.set()
        self.change.set()
        while True:
            await self.change.wait()
            try:
                await asyncio.wait_for(self.soon.wait(), LINGER)
            except TimeoutError:
                pass
            self.change.clear()
            self.soon.clear()
            await asyncio.sleep(.8)
            if self.soon.is_set():
                continue
            try:
                if self.display:
                    self.display = False
                    await asyncio.to_thread(self.memory.came_back)
                await asyncio.to_thread(self.memory.save)
            except ERRORS:
                pass

    async def question(self, record, stopped):
        """After a crash, once: bring back the rest, everything, or nothing."""
        apps = apps_back.Apps()
        names = [entry.name() for app in stopped if (entry := apps.entry(app))][:2]
        rest = [row for row in record["windows"] if row["app"] not in stopped]
        what = "BrOS stopped unexpectedly."
        if names:
            what = f"BrOS stopped while {' and '.join(names)} {'were' if names[1:] else 'was'} opening."
        choices = ["all=Everything" if names and rest else "all=Bring them back", "fresh=Start fresh"]
        if names and rest:
            choices.insert(0, "rest=All but " + names[0] if len(names) == 1 and len(names[0]) < 15 else "rest=All the others")
        card = await asyncio.create_subprocess_exec(str(ROOT/"pipeup/libexec/pipeup"), "pick", "BrOS", "Bring your apps back?",
                                                    what, *choices, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        try:
            answer = (await card.stdout.read()).strip()
            await card.wait()
        finally:
            if card.returncode is None:
                card.terminate()
        if answer == b"rest":
            return desk.only(record, {i for i, row in enumerate(record["windows"]) if row["app"] not in stopped})
        return record if answer == b"all" else None

    async def bring_back(self, record):
        """A program of its own, so that if it breaks it breaks alone. Remembering starts again once all are placed."""
        child = await asyncio.create_subprocess_exec(
            sys.executable or "python3", "-IB", str(Path(__file__).with_name("bring_back.py")),
            stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        child.stdin.write(json.dumps(record).encode())
        child.stdin.close()
        ready = await child.stdout.readline()
        if ready != b"ready\n":
            await child.wait()
            if child.returncode and not work.frozen():
                await asyncio.to_thread(work.look, "monitors")  # the desktop is still here, so it was not what broke
                (work.state()/"opening").unlink(missing_ok=True)
                raise ValueError("Bringing apps back broke")
        self.child = asyncio.create_task(child.wait())
