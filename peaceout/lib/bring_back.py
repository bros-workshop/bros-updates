"""Put the apps of the last session back where they were. reopen.py starts this at sign-in with the record on stdin.

It says "ready" once everything has been started and placed, watches a few seconds more for windows that only now tell
which one they are, and ends. The workspace in view comes first. The moment the person goes somewhere else, the view and
the focus are theirs. If this breaks, apps stay where they opened; nothing else is touched.

In view, every window glides into a place that was kept for it (glide.py), so nobody has to move when the next one comes.
Halfpipe keeps the places, draws an outline where one stays empty, and turns from one rule to the next by itself.
"""
from datetime import datetime
import json
import os
import re
import select
import shlex
import socket
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import apps_back
import desk
import glide
import places
import settings
import work
import viewers

FIRST = 20  # seconds an app has for its first window. Then its empty place closes. It still finds its way if it comes later.
QUIT, NEXT, SETTLE, LIMIT = 3, 8, 15, 300  # after it ended without one, for each one after it, to watch at the end, in all
# One rule for each window that is coming. Of one kind of window only the first rule is on, and Halfpipe turns to the next
# the moment a window has opened, because an app can open several before anybody else gets a word in.
RULES = """local b = rawget(_G, 'BrosBack') or { q = {} }; _G.BrosBack = b
if not b.turn then
    function b.turn(q, off)
        local on = {}
        for _, r in ipairs(q) do
            local now = not off and not r.used and not on[r.class]
            if now then on[r.class] = true end
            if now ~= r.on then r.on = now; r.rule:set_enabled(now) end
        end
    end
    -- The edge stays lit until the window has nearly landed. Then the tag goes, and it cools the way every edge changes.
    function b.light(w)
        local one = 'address:' .. w.address
        hl.dispatch(hl.dsp.window.tag({ tag = '+bros-lit', window = one }))
        hl.timer(function() hl.dispatch(hl.dsp.window.tag({ tag = '-bros-lit', window = one })) end, { timeout = b.lit, type = 'oneshot' })
    end
    b.ears = { hl.on('window.open', function(w)
        for _, q in pairs(b.q) do
            for _, r in ipairs(q) do
                if r.on and r.class == w.class then
                    r.used = true
                    if r.lit then pcall(b.light, w) end
                    return b.turn(q)
                end
            end
        end
    end), hl.on('input.keyboard.key', function()
        local w = hl.get_active_window()
        if w then b.typed = w.address end
    end) }
end
"""


def lua(text):
    return json.dumps(text, ensure_ascii=False)


class Bring:
    def __init__(self, record, apps=None):
        self.record, self.apps = record, apps or apps_back.Apps()
        self.slots = [dict(row, n=str(i), window=None, sure=False) for i, row in enumerate(record["windows"])]
        self.desks = {row["id"]: row for row in record["desks"]}
        self.view, self.theirs, self.count, self.told = set(), False, 0, []
        self.glide = None if settings.arrive() == "place" or settings.less_motion() else glide.Glide(datetime.now().hour)
        self.jobs = self.plan()
        # Every place in a split has a number. The windows of a group share one.
        self.spots = {}
        for row in self.desks.values():
            for names in desk.spots(desk.read(row["tiles"])) if "tiles" in row else ():
                self.spots.update({name: int(names[0]) + 1 for name in names})

    # -------------------------------------------------------------------------------------- what to start
    def plan(self):
        """One start for each process an app had; one for a whole browser, which knows its own windows; one for each
        terminal and Files window, because those have a folder of their own."""
        jobs = {}
        for slot in self.slots:
            entry = self.apps.entry(slot["app"])
            if not entry or not entry.runnable():
                continue
            viewer = entry.id in viewers.PROGRAMS
            if viewer:
                if (slot["class"] != entry.id or not slot.get("consent")
                        or slot["consent"] != work.consent() or "file" not in slot):
                    continue
            elif "file" in slot:
                continue  # no file row may fall through to a general-purpose launcher
            single = viewer or "TerminalEmulator" in entry.categories or entry.id == apps_back.FILES
            key = entry.id, slot["n"] if single else "" if entry.browser else slot["proc"]
            job = jobs.setdefault(key, dict(app=entry.id, entry=entry, single=single, slots=[], state="waiting", since=0))
            job["slots"].append(slot)
        shown = {row["id"] for row in self.desks.values() if row.get("shown")}
        for job in jobs.values():
            job["view"] = any(slot["desk"] in shown for slot in job["slots"])
            # The big window of an app opens before its small ones.
            job["slots"].sort(key=lambda s: (s.get("float", 0), -round(s["box"][2] * s["box"][3], 1)))
        jobs = sorted(jobs.values(), key=lambda job: not job["view"])
        # The window that had the focus gets it back. If it is not coming, the first one on that workspace.
        front = max(self.desks.values(), key=lambda row: row.get("shown", 0), default={}).get("id")
        coming = [slot["n"] for job in jobs for slot in job["slots"] if slot["desk"] == front]
        had = str(self.record.get("focus"))
        self.front = had if had in coming else coming[0] if coming else None
        if self.glide:  # another one goes first every time
            shown = [job for job in jobs if job["view"]]
            self.glide.rand.shuffle(shown)
            jobs[:len(shown)] = shown
        return jobs

    # -------------------------------------------------------------------------------------- talking to Halfpipe
    def do(self, action):
        return work.ask("/dispatch hl.dsp." + action).strip() == "ok"

    def look(self):
        self.monitors, rows = work.look("monitors", "workspaces")
        self.live = {desk.desk(row): row for row in rows}
        self.tells = any("tiles" in row for row in rows)
        self.ports = {screen.key: screen.port for screen in places.displays(self.monitors)}

    def clients(self):
        return {client["address"]: client for client in work.look("clients")[0]}

    # -------------------------------------------------------------------------------------- the view
    def go_home(self, name):
        """The workspace to its own display, if that is here and the workspace is somewhere else."""
        port = self.ports.get(self.desks.get(name, {}).get("display"))
        if port and name in self.live and self.live[name].get("monitor") != port:
            self.do(f"workspace.move({{ workspace = {lua(name)}, monitor = {lua(port)} }})")
        return port

    def show(self):
        for row in sorted(self.desks.values(), key=lambda row: row.get("shown", 0)):
            only = self.monitors[0]["name"] if len(self.monitors) == 1 and not row["display"] else None
            if row.get("shown") and (port := self.go_home(row["id"]) or only):
                self.do(f"focus({{ monitor = {lua(port)} }})")
                self.do(f"focus({{ workspace = {lua(row['id'])} }})")
                self.view.add(row["id"])

    # -------------------------------------------------------------------------------------- starting
    def expect(self, job):
        """Say where this app's next windows belong, so that none is seen anywhere else first. The rules end by themselves."""
        key = lua(job["app"])
        text = RULES + f"if b.q[{key}] then b.turn(b.q[{key}], true) end\nlocal q = {{}}; b.q[{key}] = q\n"
        for slot in job["slots"] if job["state"] not in ("waiting", "done") else ():
            if not slot["window"]:
                lit = "lit = true, " if self.glide and self.seen(slot) else ""
                text += f"q[#q+1] = {{ class = {lua(slot['class'])}, on = true, {lit}rule = hl.window_rule({{ {self.rule(slot)} }}) }}\n"
        work.ask("/eval " + text + f"b.turn(q); hl.timer(function() if b.q[{key}] == q then b.turn(q, true) end end, "
                 f"{{ timeout = {(FIRST + SETTLE + 10)*1000}, type = \"oneshot\" }})")

    def rule(self, slot):
        self.count += 1  # never a name of an earlier return: Halfpipe would add to that rule
        screen = self.screen(slot["desk"])
        rule = (f"name = \"bros-back-{os.getpid()}-{self.count}\", match = {{ class = {lua('^' + re.escape(slot['class']) + '$')} }}, "
                f"workspace = {lua(slot['desk'] + ' silent')}, no_initial_focus = true, "
                f"{'float' if slot.get('float') else 'tile'} = true")
        if port := self.ports.get(self.desks.get(slot["desk"], {}).get("display")):
            rule += f", monitor = {lua(port)}"
        if slot.get("float") and screen:
            x, y, w, h = self.box(slot, screen)
            rule += f", size = {{ {w}, {h} }}, move = {{ {x - screen['x']}, {y - screen['y']} }}"
        elif slot["n"] in self.spots:
            rule += f", tag = \"+place:{self.spots[slot['n']]}\""
        if self.seen(slot):
            way = "glide 0 0"  # it fades in where it belongs
            if self.glide:
                way = self.glide.start(slot["box"], desk.extent(screen), self.home(screen), slot.get("float", False))
                rule += f", border_color = {lua(self.glide.light())}"
            rule += f", animation = {lua(way)}"
        return rule

    def seen(self, slot):
        return slot["desk"] in self.view and self.screen(slot["desk"])

    def screen(self, name):
        port = self.ports.get(self.desks.get(name, {}).get("display")) or self.live.get(name, {}).get("monitor")
        return next((m for m in self.monitors if m["name"] == port), None)

    def home(self, screen):
        """The side a display is on, seen from the first one."""
        first = min(self.monitors, key=lambda m: m["id"])
        across, down = screen["x"] - first["x"], screen["y"] - first["y"]
        return ((across > 0) - (across < 0), 0) if abs(across) >= abs(down) else (0, (down > 0) - (down < 0))

    def box(self, slot, screen):
        (w, h), box = desk.extent(screen), slot["box"]
        return screen["x"] + round(w*box[0]), screen["y"] + round(h*box[1]), max(1, round(w*box[2])), max(1, round(h*box[3]))

    def launch(self, job, now):
        slot = job["slots"][0]
        job.update(state="opening", since=now, ended=None)
        self.expect(job)
        if job["app"] in viewers.PROGRAMS:
            try:
                with work.locked():
                    if slot["consent"] != work.consent():
                        raise ValueError("Files forgotten")
                    job["viewer"] = viewers.launch(slot)
            except (OSError, ValueError):
                job["state"] = "done"
                self.expect(job)
                self.close(job)
                self.finish(job)
            return
        argv, env, folder = apps_back.command(job["entry"], slot.get("folder"))
        # Its process number, to know when it ends without a window. The app takes the shell's place, so no shell stays.
        note = work.runtime()/f".bros-started-{job['slots'][0]['n']}"
        note.unlink(missing_ok=True)
        job["note"] = note
        start = (f"cd {shlex.quote(folder)} && echo $$ > {shlex.quote(str(note))} && exec env "
                 + "".join(f"{key}={shlex.quote(value)} " for key, value in env.items()))
        # The same way a shortcut starts an app, so it gets the same surroundings.
        work.ask(f"/eval hl.dispatch(hl.dsp.exec_cmd({lua(start)} .. "
                 "(rawget(_G, 'HyprShortcuts') and HyprShortcuts.launch_prefix or '') .. "
                 f"{lua(shlex.join(argv))}))")

    def gone(self, job, now):
        """It ended without a window. One that hands over to a program already running ends too, so give that a moment."""
        if "viewer" in job:
            return job["viewer"].poll() is not None
        if job["ended"] is None:
            try:
                os.kill(int(job["note"].read_text()), 0)
            except ProcessLookupError:
                job["ended"] = now
            except (OSError, ValueError):
                pass
        return job["ended"] is not None and now - job["ended"] > QUIT

    def step(self, now):
        """Start what may start. True when nothing is left to wait for."""
        for job in self.jobs:
            if job["state"] in ("opening", "filling"):
                wait = NEXT if job["state"] == "filling" else FIRST
                here = all(slot["window"] for slot in job["slots"])
                if here or now - job["since"] > wait or job["state"] == "opening" and self.gone(job, now):
                    job["state"] = "done"
                    self.close(job)
                    self.finish(job)
        for job in self.jobs:
            running = [j for j in self.jobs if j["state"] in ("opening", "filling")]
            if job["state"] != "waiting" or any(j["app"] == job["app"] for j in running):
                continue
            if not job["view"] and any(j["view"] or j["state"] == "opening" for j in running):
                break
            self.launch(job, now)
            self.note(now)
        return all(job["state"] == "done" for job in self.jobs)

    def note(self, now):
        """If the desktop stops now, these are the apps it stopped with."""
        apps = [job["app"] for job in self.jobs if job["state"] == "opening" or job["state"] != "waiting" and now - job["since"] < 3]
        with work.locked() as folder:
            work.atomic(folder/"opening", json.dumps(list(dict.fromkeys(apps))).encode())

    # -------------------------------------------------------------------------------------- placing
    def coming(self, name):
        """The windows a place is kept for on this workspace: nobody sees the others fill."""
        return {slot["n"]: f"_{self.spots[slot['n']]}" for job in self.jobs if job["state"] != "done" for slot in job["slots"]
                if name in self.view and slot["desk"] == name and not slot["window"] and slot["n"] in self.spots}

    def close(self, job):
        """What has not come by now is not waited for. Halfpipe closes a place once nobody is typing."""
        for slot in job["slots"]:
            if not slot["window"] and slot["n"] in self.spots and slot["desk"] in self.view:
                place = f"_{self.spots[slot['n']]}"
                if place not in self.coming(slot["desk"]).values():
                    self.do(f"layout({lua('closeplaces ' + place[1:])}, {{ workspace = {lua(slot['desk'])} }})")

    def tell(self, over=False):
        """Which places are still open, and until when. Little Bro reads this: a hole in the screen is worth a look."""
        kept = {}
        for job in self.jobs if not over else ():
            for slot in job["slots"] if job["state"] in ("opening", "filling") else ():
                screen = self.screen(slot["desk"])
                if not slot["window"] and slot["n"] in self.spots and slot["desk"] in self.view and screen:
                    until = job["since"] + (NEXT if job["state"] == "filling" else FIRST)
                    kept[self.spots[slot["n"]]] = dict(screen=screen["id"], box=self.box(slot, screen), since=job["since"], until=until)
        kept = [dict(place=place, **row) for place, row in kept.items()]
        if kept == self.told:
            return
        self.told, home = kept, work.runtime()
        note = home.parents[1]/"hyprbro"/f"kept-places.{home.name}"
        if kept:
            work.atomic(note, json.dumps({"open": kept}).encode())
        else:
            note.unlink(missing_ok=True)

    def opened(self, address, now):
        client = self.clients().get(address)
        if not client or any(slot["window"] == address for slot in self.slots):
            return
        app = self.apps.of(client)
        for job in self.jobs:
            free = [slot for slot in job["slots"] if not slot["window"]]
            if app in viewers.PROGRAMS and ("viewer" not in job or client["pid"] != job["viewer"].pid):
                continue
            if job["app"] != app or job["state"] == "waiting" or not free:
                continue
            seen = desk.mark(self.record["salt"], client["title"])
            # Halfpipe has already put it in the first place for its kind. Its title may know better.
            took = next((slot for slot in free if slot["class"] == client["class"]), free[0])
            slot = took if took.get("mark") == seen else next((slot for slot in free if slot.get("mark") == seen), took)
            slot.update(window=address, sure=slot.get("mark") == seen)
            if job["state"] != "done":
                job.update(state="filling", since=now)
            if slot is not took:
                self.expect(job)
            self.place(slot, client)
            return

    def place(self, slot, client):
        window, name = f'window = "address:{slot["window"]}"', slot["desk"]
        if desk.desk(client["workspace"]) != name:
            self.do(f"window.move({{ {window}, workspace = {lua(name)}, follow = false }})")
        self.look()
        self.go_home(name)
        if bool(client["floating"]) != bool(slot.get("float")):
            self.do(f"window.float({{ {window}, action = \"{'set' if slot.get('float') else 'unset'}\" }})")
        if slot.get("float"):
            if screen := self.screen(name):
                x, y, w, h = self.box(slot, screen)
                if any(abs(a - b) > 2 for a, b in zip((x, y, w, h), (*client["at"], *client["size"]))):
                    self.do(f"window.resize({{ {window}, x = {w}, y = {h} }})")
                    self.do(f"window.move({{ {window}, x = {x}, y = {y} }})")
            if slot.get("pin"):
                self.do(f"window.pin({{ {window}, action = \"set\" }})")
        else:
            self.split(name)
        self.focus(slot)

    def split(self, name):
        """The whole split in one step, without what is not here yet. Halfpipe says no if somebody else is on it."""
        here = {slot["n"]: slot for slot in self.slots if slot["desk"] == name and slot["window"] and not slot.get("float")}
        if self.tells and "tiles" in self.desks.get(name, {}):
            tree, windows = desk.read(self.desks[name]["tiles"]), {n: slot["window"] for n, slot in here.items()}
            now, tree = desk.rename(tree, windows), desk.keep(tree, windows, self.coming(name))
            if live := self.live.get(name, {}).get("tiles"):  # with somebody in it whom we haven't heard of yet, perhaps
                live = desk.rename(desk.read(live), {window: window for window in windows.values()})
            if now and live == now or not tree or len(desk.spots(tree)) < 2 and not here:
                return  # everybody is in their place, or there is nobody to share with
            self.do(f"layout({lua('arrange ' + desk.write(tree))}, {{ workspace = {lua(name)} }})")
            return
        if len(here) < 2:
            return
        screen = next((m for m in self.monitors if m["name"] == self.live.get(name, {}).get("monitor")), None)
        for slot in here.values() if screen else ():
            w, h = desk.extent(screen)
            self.do(f"window.resize({{ window = \"address:{slot['window']}\", x = {round(w*slot['box'][2])}, "
                    f"y = {round(h*slot['box'][3])} }})")

    def finish(self, job):
        """Maximized windows last: they cover the split the others are still finding their place in."""
        for name in {slot["desk"] for slot in job["slots"]}:
            if any(j["state"] != "done" and any(s["desk"] == name for s in j["slots"]) for j in self.jobs):
                continue
            for j in self.jobs:
                for slot in j["slots"]:
                    # A film or a game asks for the whole screen itself. Bringing the empty player back that way is no help.
                    screen = slot.get("full") == 2 and not j["entry"].browser and "AudioVideo" not in j["entry"].categories
                    if slot["desk"] == name and slot["window"] and (slot.get("full") == 1 or screen):
                        self.do(f"window.fullscreen({{ window = \"address:{slot['window']}\", action = \"set\", "
                                f"mode = \"{'fullscreen' if screen else 'maximized'}\" }})")

    def retitled(self, address, title):
        """A window has only now said which one it is. Give it its own place, and the one that was there the other."""
        seen = desk.mark(self.record["salt"], title)
        slot = next((slot for slot in self.slots if slot["window"] == address), None)
        if not slot or slot["sure"] or "mark" not in slot:
            return
        if slot["mark"] == seen:
            slot["sure"] = True
            return
        right = next((s for s in self.slots if s["app"] == slot["app"] and s.get("mark") == seen and not s["sure"]), None)
        if not right:
            return
        if slot["desk"] in self.view or right["desk"] in self.view:
            # Not under the hands of somebody who has started typing in it.
            typed = f"b.typed == {lua(address)} or b.typed == {lua(right['window'] or '')}"
            if work.ask("/eval " + RULES + f"if {typed} then error('typed') end").strip() != "ok":
                slot["sure"] = right["sure"] = True
                return
        slot["window"], right["window"], right["sure"] = right["window"], address, True
        clients = self.clients()
        for each in (right, slot):
            if each["window"] in clients:
                self.place(each, clients[each["window"]])

    # -------------------------------------------------------------------------------------- the focus
    def focus(self, slot):
        """The focus goes back where it was, unless the person has moved on or is in a window of their own. Where they went
        ahead and nothing was open yet, the first window to arrive gets it."""
        if self.theirs:
            waiting = any(m["focused"] and desk.desk(m["activeWorkspace"]) == slot["desk"] for m in self.monitors)
        else:
            waiting = slot["n"] == self.front and slot["desk"] in self.view
        if not waiting:
            return
        active = json.loads(work.ask("j/activewindow") or "{}").get("address")
        if not active or not self.theirs and any(s["window"] == active for s in self.slots):
            self.do(f"focus({{ window = \"address:{slot['window']}\" }})")

    # -------------------------------------------------------------------------------------- the run
    def hear(self, line, now):
        event, _, rest = line.decode(errors="replace").partition(">>")
        if event == "openwindow":
            self.opened("0x" + rest.partition(",")[0], now)
        elif event == "windowtitlev2":
            address, _, title = rest.partition(",")
            self.retitled("0x" + address, title)
        elif event == "closewindow":
            # A splash screen, say. The real window is still to come.
            for job in self.jobs:
                for slot in job["slots"]:
                    if slot["window"] == "0x" + rest:
                        slot.update(window=None, sure=False)
                        job.update(state="filling", since=now)
                        self.expect(job)
        elif event == "configreloaded":
            self.way()
            for job in self.jobs:
                self.expect(job)
        elif event == "workspace" and rest not in {name.removeprefix("name:") for name in self.view}:
            self.theirs = True
        elif event.startswith("monitor"):
            self.look()

    def way(self):
        if self.glide:
            work.ask("/eval " + RULES + self.glide.lua() + f"; b.lit = {self.glide.lit}; "
                     f"hl.window_rule({{ name = \"bros-lit-{os.getpid()}\", match = {{ tag = \"bros-lit\" }}, border_color = {lua(self.glide.light())} }})")

    def run(self, say=lambda: print("ready", flush=True)):
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as events:
            events.connect(str(work.runtime()/".socket2.sock"))
            self.look()
            self.show()
            while select.select([events], [], [], 0)[0] and events.recv(65536):
                pass  # what show() itself did
            begin, rest, end = time.monotonic(), b"", None
            # An app that starts at every sign-in may be here already. It is not started twice.
            for client in self.clients().values():
                app = self.apps.of(client)
                for job in self.jobs:
                    if job["app"] == app and not job["single"]:
                        job.update(state="filling", since=begin)
                self.opened(client["address"], begin)
            self.way()
            for name in self.view:
                self.split(name)
            while not work.frozen():
                now = time.monotonic()
                done = self.step(now)
                self.tell()
                if done:
                    if end is None:
                        end = now + SETTLE
                        self.note(now + 3)
                        say()
                    if now >= end:
                        break
                elif now - begin > LIMIT:
                    break
                if select.select([events], [], [], .5 if end is None or now > end else end - now)[0]:
                    packet = events.recv(65536)
                    if not packet:
                        raise OSError("The desktop is gone")
                    *lines, rest = (rest + packet).split(b"\n")
                    for line in lines:
                        self.hear(line, time.monotonic())
        work.ask("/eval " + RULES + "for _, q in pairs(b.q) do b.turn(q, true) end; for _, e in ipairs(b.ears) do e:remove() end; _G.BrosBack = nil")
        self.tell(over=True)
        for job in self.jobs:
            if "note" in job:
                job["note"].unlink(missing_ok=True)
        with work.locked() as folder:
            (folder/"opening").unlink(missing_ok=True)


if __name__ == "__main__":
    try:
        Bring(desk.check(json.load(sys.stdin))).run()
    except OSError:
        sys.exit(1)  # the desktop went away
