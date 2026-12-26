"""The director: plays the chapters. It owns the overlay (Quickshell, a child process talking line JSON over a
private socket), the tutorial's Dolphin and practice terminal, the clock, and pause / back / next / quit.

Acting (typing a path, running a command) is a generator of pauses; the director steps through it while it keeps
reading the overlay's keys, so Space, arrows and Esc work at any moment. Whatever ends the tutorial (the last
card, Esc, `bro tutorial stop`, Bail, Ctrl+C in the terminal that started it, the overlay dying), the windows it
opened and the practice folder go away."""
from __future__ import annotations

import json
import os
import re
import selectors
import shutil
import signal
import socket
import subprocess
import time
import tomllib
from pathlib import Path

from . import chapters, dolphin, env, facts as factsmod, house, hypr, practice, state, voice

TURN_WAIT = 12.0
HOUSE_WAIT = 16.0         # the house tour: from the last key you pressed, so nobody is cut off mid-try
TRY_WAIT = 8.0            # and never sooner than this after he stops talking
END_WAIT = 14.0
SPEED = float(os.environ.get("HYPRBRO_WALK_SPEED") or 1.0)      # tests: < 1 plays faster
SHOTS = os.environ.get("HYPRBRO_WALK_SHOTS", "")                 # tests: a screenshot at every explanation


class Quit(Exception):
    pass


class Back(Exception):
    pass


class Skip(Exception):
    pass


def map_data(f: dict) -> dict:
    with open(env.DATA / "map.toml", "rb") as fh:
        m = tomllib.load(fh)
    for d in m.get("district", []):
        d["homes"] = [h for h in d["homes"] if not h.get("needs") or os.path.exists(h["needs"])]
        for h in d["homes"]:
            tmpl = h.get("fact", "")
            names = re.findall(r"\{(\w+)\}", tmpl)
            h["fact"] = "" if any(not f.get(n) for n in names) else factsmod.fill(tmpl, f)
    return {"root": m.get("root"), "districts": m.get("district", [])}


def peek(spec: dict) -> dict | None:
    """The lines of a file shown in a peek card (cheap reads; a file we can't read shows nothing)."""
    path = env.expand(spec.get("file", ""))
    try:
        with open(path, errors="replace") as fh:
            text = fh.read(1 << 20)
    except OSError:
        return None
    lines = text.splitlines()
    if spec.get("skip"):
        lines = [l for l in lines if not re.search(spec["skip"], l)]
    if spec.get("match"):
        lines = [l for l in lines if re.search(spec["match"], l)]
    if spec.get("tail"):
        lines = lines[-int(spec["tail"]):]
    lines = lines[: int(spec.get("lines", 6))]
    cut = int(spec.get("cut", 90))
    lines = [l if len(l) <= cut else l[: cut - 1] + "…" for l in lines]
    return {"title": env.tilde(path), "lines": lines, "live": bool(spec.get("live"))}


def type_scale(h: float, big: bool = False) -> float:
    """The overlay's type scale for a screen `h` logical pixels tall (ui/shell.qml computes the same number)."""
    return max(0.62, min(1.6, h / 1080)) * (1.15 if big else 1.0)


def bar_height(h: float, big: bool = False) -> int:
    """The letterbox bar: one title line and two body lines of subtitles, with padding. The overlay draws the bars
    exactly this tall (its text shrinks to fit, the bar never grows), so the windows can be laid out around them."""
    s = type_scale(h, big)
    title, body, pad = 30 * s, 20 * s, 14 * s
    return round(title * 1.25 + 6 * s + 2 * body * 1.3 + 2 * pad)


def layout(mon: dict, stage: str, big: bool = False) -> dict:
    """Where the windows and panels go, in the monitor's logical pixels (what a scaled display really offers:
    a 1920x1080 panel at 1.5 is 1280x720 here)."""
    w, h = mon["w"], mon["h"]
    lb = bar_height(h, big)
    m = round(w * 0.025)
    top = lb + max(8, round(h * 0.018))
    ah = h - 2 * top
    if stage == "files":
        mw = round(w * (0.42 if w < 1500 else 0.40))
        return {"lb": lb, "map": [m, top, mw, ah], "app": [mw + 2 * m, top, w - mw - 3 * m, ah]}
    if stage == "house":
        # one practice panel in the middle, clear of the turn box under it
        ah = h - top - round(250 * type_scale(h, big))
        pw = min(w - 2 * m, round(ah * 1.95))
        return {"lb": lb, "app": [m, top, w - 2 * m, ah], "house": [(w - pw) // 2, top, pw, ah]}
    tw = round(w * (0.56 if w < 1500 else 0.575))
    return {"lb": lb, "app": [m, top, tw, ah], "card": [tw + 2 * m, top, w - tw - 3 * m, ah]}


class Director:
    def __init__(self, chapter_ids: list[str], start_beat: str = "", pace: str = "normal", turns: bool = True,
                 all_chapters: bool = False, ui: bool = True):
        self.queue = list(chapter_ids)
        self.start_beat = start_beat
        self.pace = pace
        self.turns = turns
        self.all = all_chapters
        self.ui_on = ui
        self.sel = selectors.DefaultSelector()
        self.srv: socket.socket | None = None
        self.conn: socket.socket | None = None
        self.buf = b""
        self.qs: subprocess.Popen | None = None
        self.paused = False
        self.fast = False
        self.mon = {}
        self.dolphin: dolphin.Dolphin | None = None
        self.term: practice.Practice | None = None
        self.facts = {}
        self.done: list[str] = []
        self.next_say = ""
        self.result = "done"
        self.log_lines: list[str] = []
        self.ui_size = (0, 0)
        self.last_section = ""
        self.house: house.House | None = None
        self.voice: voice.Voice | None = None
        self.switched = False       # the Voice button was just used: the clock on screen needs a fresh look
        self.start_space = 0        # the workspace the house tour started on
        self.held = False           # the overlay holds the shortcuts (Super+S reaches the practice Studio)
        self.playing = ""
        self.welcome_waits = False  # Welcome closed for this tour and opens again after it
        self.next_cid = self.next_beat = ""

    # ------------------------------------------------------------------ overlay
    def log(self, s: str) -> None:
        self.log_lines.append(time.strftime("%H:%M:%S ") + s)
        try:
            with open(env.runtime() / "director.log", "a") as fh:
                fh.write(self.log_lines[-1] + "\n")
        except OSError:
            pass

    def send(self, **msg) -> None:
        if not self.conn:
            return
        try:
            self.conn.sendall((json.dumps(msg, ensure_ascii=False) + "\n").encode())
        except OSError:
            raise Quit("overlay gone")

    def start_ui(self) -> None:
        rt = env.runtime()
        rt.mkdir(parents=True, exist_ok=True)
        path = rt / f"ui-{os.getpid()}.sock"
        if path.exists():
            path.unlink()
        self.srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.srv.bind(str(path))
        self.srv.listen(1)
        self.log(f"overlay layer rule: {'ok' if hypr.quiet_overlay() else 'not applied'}")
        qs = shutil.which("quickshell") or shutil.which("qs")
        if not qs:
            raise Quit("qs, which draws the guide, is not installed")
        e = dict(os.environ, WALK_SOCK=str(path), WALK_DIR=str(env.COMP), HYPRBRO_ROOT=str(env.ROOT),
                 WALK_MONITOR=self.mon.get("name", ""), QT_LOGGING_RULES="*.debug=false")
        logf = open(env.runtime() / "ui.log", "w")
        self.qs = subprocess.Popen([qs, "-p", str(env.UI)], env=e, stdin=subprocess.DEVNULL, stdout=logf,
                                   stderr=logf, start_new_session=True)
        self.srv.settimeout(15)
        try:
            self.conn, _ = self.srv.accept()
        except (socket.timeout, OSError):
            raise Quit("the overlay did not start (see " + str(env.runtime() / "ui.log") + ")")
        self.conn.setblocking(False)
        self.sel.register(self.conn, selectors.EVENT_READ)
        end = time.monotonic() + 10
        while not self.ui_size[0] and time.monotonic() < end:
            self._poll(0.1)
        if self.ui_size[0] and self.ui_size[1]:
            # the overlay's own size is what the layout must fit (the monitor's logical size, scale applied)
            self.mon["w"], self.mon["h"] = int(round(self.ui_size[0])), int(round(self.ui_size[1]))
            self.log(f"screen {self.mon['w']}x{self.mon['h']} logical (scale {self.mon.get('scale', 1)})")
        self.send(ev="hello", palette=env.palette(), less=env.motion_less(), big=env.big_text(),
                  plain=env.plain_guide())

    def stop_ui(self) -> None:
        try:
            self.send(ev="bye")
        except Quit:
            pass
        if self.qs:
            try:
                self.qs.wait(timeout=1.5)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(self.qs.pid, signal.SIGTERM)
                    self.qs.wait(timeout=2)
                except (OSError, subprocess.TimeoutExpired):
                    try:
                        os.killpg(self.qs.pid, signal.SIGKILL)
                    except OSError:
                        pass
        for s in (self.conn, self.srv):
            try:
                s and s.close()
            except OSError:
                pass

    def _poll(self, timeout: float) -> list[dict]:
        """Read whatever the overlay said within `timeout` seconds."""
        msgs = []
        if not self.conn:
            time.sleep(max(0.0, timeout))
            return msgs
        for key, _ in self.sel.select(max(0.0, timeout)):
            try:
                data = self.conn.recv(65536)
            except BlockingIOError:
                continue
            except OSError:
                raise Quit("overlay gone")
            if not data:
                raise Quit("overlay closed")
            self.buf += data
        while b"\n" in self.buf:
            line, self.buf = self.buf.split(b"\n", 1)
            try:
                m = json.loads(line)
            except ValueError:
                continue
            if m.get("ev") == "ready":
                self.ui_size = (m.get("w", 0), m.get("h", 0))
            if m.get("ev") == "held":
                self.held = bool(m.get("on"))
            if m.get("ev") == "said" and self.voice:
                self.log("voice line over" if m.get("ok") else "voice: the overlay can't play it")
                self.voice.said(m)
            msgs.append(m)
        if self.qs and self.qs.poll() is not None:
            raise Quit("overlay exited")
        return msgs

    def say(self, b: dict, part: str) -> float:
        """He says the line for this moment, if the voice is on and there is one. How many seconds that takes."""
        if not self.voice:
            return 0.0
        long = self.voice.say(b["id"], part, bool(self.house and self.house.enter_only))
        if long:
            self.log(f"voice {self.voice.line['id']} {long:.1f}s")
        return long

    def hush(self) -> None:
        try:
            if self.voice:
                self.voice.hush()
        except Quit:                # no overlay, no voice: whoever reads it next finds out
            pass

    def set_paused(self, on: bool) -> None:
        self.paused = on
        self.send(ev="pause", on=on)
        if self.voice:
            self.voice.pause(on)

    def _keys(self, msgs: list[dict], linger: bool) -> str:
        """Apply control keys; returns 'next' when the current wait should end."""
        out = ""
        for m in msgs:
            if m.get("ev") != "key":
                continue
            k = m.get("k")
            self.log(f"key {k}")
            if k == "quit":
                self.result = "stopped"
                raise Quit("esc")
            if k == "back":
                self.hush()
                if self.paused:
                    self.set_paused(False)
                raise Back()
            if k == "pause":
                self.set_paused(not self.paused)
            if k == "voice" and self.voice:
                self.voice.switch(self.paused)
                self.switched = True
                try:
                    state.put("voice", self.voice.on)
                except (OSError, PermissionError) as e:
                    self.log(f"voice choice not saved: {e}")
            if k in ("next", "continue", "done"):
                self.hush()
                if self.paused:
                    self.set_paused(False)
                if linger:
                    out = k
                else:
                    self.fast = True
        return out

    def wait(self, seconds: float, linger: bool = False, tick=None) -> str:
        """Wait while handling keys. Pause stops the clock. Returns 'next'/'continue' if skipped. An explanation never
        ends while he's still talking."""
        left = seconds * SPEED * (0.02 if (self.fast and not linger) else 1.0)
        last = time.monotonic()
        next_tick = last + 2.0
        while left > 0 or self.paused or (linger and self.voice and self.voice.talking()):
            r = self._keys(self._poll(min(0.1, max(left, 0.02))), linger)
            now = time.monotonic()
            if not self.paused:
                left -= now - last
            last = now
            if r:
                return r
            if self.switched:
                self.switched = False
                self.send(ev="clock", seconds=max(left, self.voice.left()))
            if tick and now >= next_tick:
                tick()
                next_tick = now + 2.0
        return ""

    def drive(self, gen) -> None:
        for delay in gen:
            self.wait(delay or 0.0)

    # ------------------------------------------------------------------ the stage
    def set_stage(self, ch: dict) -> None:
        stage = ch["chapter"].get("stage")
        lay = layout(self.mon, stage, env.big_text())
        self.lay = lay
        if stage == "house":
            return                  # nothing to open: its panels live in the overlay
        if stage == "files":
            if self.term:
                self.term.stop()
                self.term = None
            if not (self.dolphin and self.dolphin.alive()):
                self.dolphin = dolphin.Dolphin(self.mon, tuple(lay["app"]))
                if not self.dolphin.start("/"):
                    raise Quit("Dolphin did not open")
        else:
            if self.dolphin:
                self.dolphin.stop()
                self.dolphin = None
            if self.term:
                self.term.stop()
            self.term = practice.Practice(self.mon, tuple(lay["app"]), ch["chapter"].get("cwd", "practice"))
            if not self.term.start():
                raise Quit("the practice terminal did not open")

    def app_rect(self) -> list[int]:
        g = None
        if self.dolphin:
            g = self.dolphin.geometry()
        elif self.term:
            g = self.term.geometry()
        return list(g) if g else list(self.lay.get("app", [0, 0, 0, 0]))

    def teardown(self) -> None:
        for thing in (self.dolphin, self.term):
            try:
                thing and thing.stop()
            except Exception as e:  # noqa: BLE001 - put away everything we can
                self.log(f"teardown: {e}")
        self.dolphin = self.term = None
        self.leave_house()

    # ------------------------------------------------------------------ the house tour
    def leave_house(self) -> None:
        """Wherever the tour ends, you are on the workspace you started on."""
        if self.house and self.start_space:
            self.go_to_space(self.start_space)
        self.hush()
        self.house = self.voice = None
        self.start_space = 0

    def go_to_space(self, n: int) -> None:
        if self.look_at_spaces() != n:
            hypr.dispatch(f"hl.dsp.focus({{ workspace = {int(n)} }})")
            self.look_at_spaces()

    def look_at_spaces(self) -> int:
        self.house.ids, self.house.at = house.spaces()
        return self.house.at

    def show_house(self) -> None:
        self.send(ev="house", house=self.house.view())

    def land_cube(self) -> None:
        """Leave a beat for the turn, including slow custom springs. Keep handling the overlay while it settles."""
        self.wait(0.8)
        deadline = time.monotonic() + 6
        while time.monotonic() < deadline:
            status = hypr.query("kickflip")
            if not isinstance(status, dict) or not status.get("spinning"):
                break
            self.wait(0.1)
        self.wait(0.15)

    def house_turn(self, b: dict, i: int, n: int) -> None:
        """One thing to do. You do it, or Enter or a few seconds of nothing does it for you. Nothing it reaches is
        real except the workspace, and that one is put back."""
        h = self.house
        real = b.get("press") if str(b.get("press", "")).startswith("workspace.") else ""
        before = self.look_at_spaces() if real else 0
        extra = {}
        if h.chord() and not real and self.turns and not self.held:
            # the key must land in the tour and nowhere else: without the hold, ask for Enter instead
            self.send(**self.beat_msg(b, i, n, "turn", seconds=HOUSE_WAIT))
            end = time.monotonic() + 1.5
            while not self.held and time.monotonic() < end:
                self._poll(0.05)
            if not self.held:
                self.log("shortcuts not held: asking for Enter")
                h.enter_only = True
        if h.enter_only and h.ask and not real:
            extra["title"] = "Your turn: press Enter"
        skipped = False
        if self.turns:
            secs = self.turn_time(self.say(b, "turn"))
            self.send(**self.beat_msg(b, i, n, "turn", seconds=secs, **extra))
            self.shot(self.cur_ch, i, b, "-turn")
            deadline = time.monotonic() + secs * SPEED
            while time.monotonic() < deadline or (self.voice and self.voice.talking()):
                msgs = self._poll(0.1)
                for m in msgs:
                    if (m.get("ev") == "said" and m.get("ok") and self.voice
                            and m.get("id") == self.voice.serial and self.voice.until):
                        # A delayed player start must not eat into the time to try the shortcut.
                        deadline = max(deadline, time.monotonic() + TRY_WAIT * SPEED)
                        self.send(ev="clock", seconds=max(0, deadline - time.monotonic()))
                    if m.get("ev") == "chord":
                        self.log(f"chord {m.get('chord')}")
                        if h.heard(str(m.get("chord", ""))):
                            self.log("turn done by the person")
                            self.hush()
                            if real:
                                self.land_cube()
                            return h.finish(b)
                        if b.get("miss") and "Super" in house.split(str(m.get("chord", "")))[0]:
                            secs = self.turn_time(self.say(b, "miss"))
                            deadline = time.monotonic() + secs * SPEED
                            self.send(**self.beat_msg(b, i, n, "turn", seconds=secs, body=b["miss"], **extra))
                    elif m.get("ev") == "key" and m.get("k") in ("up", "down"):
                        self.hush()
                        h.move(-1 if m["k"] == "up" else 1)
                        deadline = time.monotonic() + HOUSE_WAIT * SPEED
                        self.show_house()
                        self.send(ev="clock", seconds=HOUSE_WAIT)
                    elif m.get("ev") == "row" and h.pick:
                        self.hush()
                        h.point(int(m.get("i", 0)))
                        deadline = time.monotonic() + HOUSE_WAIT * SPEED
                        self.show_house()
                        self.send(ev="clock", seconds=HOUSE_WAIT)
                        if h.pick == "output" and h.accepts():
                            self.log("turn done by the person")
                            return h.finish(b)
                    elif m.get("ev") == "key" and m.get("k") == "continue" and h.pick and h.accepts():
                        self.log("turn done by the person")
                        self.hush()
                        return h.finish(b)
                r = self._keys(msgs, linger=True)
                if self.paused:
                    while self.paused:
                        self._keys(self._poll(0.1), linger=True)
                    self.switched = True
                elif r:
                    skipped = True
                    break
                if self.switched:
                    self.switched = False
                    secs = self.turn_time(self.voice.left() if self.voice else 0)
                    deadline = time.monotonic() + secs * SPEED
                    self.send(ev="clock", seconds=secs)
                if real and self.look_at_spaces() not in (before, 0):
                    self.log("turn done by the person")
                    self.show_house()
                    self.hush()
                    self.land_cube()
                    if real == "workspace.previous":
                        self.go_to_space(self.start_space)
                    return h.finish(b)
        # it does it itself, where you can see it
        doing = b["title"].removeprefix("Your turn: ")
        self.send(**self.beat_msg(b, i, n, "act", title=doing[:1].upper() + doing[1:]))
        if not skipped and not (self.turns and b["id"] == "kick_go"):
            self.say(b, "help" if self.turns else "watch")
        if real:
            where = "m+1" if real == "workspace.next" else str(self.start_space)
            hypr.dispatch(f'hl.dsp.focus({{ workspace = "{where}" }})')
            self.look_at_spaces()
            self.show_house()
            self.land_cube()
        elif h.pick:
            while h.sel != h.target():
                h.move(1 if h.sel < h.target() else -1)
                self.show_house()
                self.wait(1.4 if h.pick == "deck" else 0.5)
        if not skipped:
            self.wait(0, linger=True)               # let him finish the sentence
        h.finish(b)

    @staticmethod
    def turn_time(talk: float) -> float:
        """How long a turn waits: the usual time, or long enough after what he says to try it."""
        return max(HOUSE_WAIT, talk + TRY_WAIT)

    def play_house_beat(self, ch: dict, b: dict, i: int, n: int) -> None:
        h = self.house
        h.set(b)
        self.look_at_spaces()
        if b["kind"] == "turn":
            self.house_turn(b, i, n)
            if not b.get("done"):
                return                              # straight on to the next turn
            b = {**b, "title": b.get("section", ""), "body": b["done"]}
            b["seconds"] = chapters.linger(b, self.pace)
            talk = self.say(b, "done")
        else:
            talk = self.say(b, "room")
        b = {**b, "seconds": max(b["seconds"], talk + voice.BREATH if talk else 0)}
        self.send(**self.beat_msg(b, i, n, "linger", focus="house" if h.panel else "all"))
        self.shot(ch, i, b)
        self.wait(b["seconds"], linger=True)

    # ------------------------------------------------------------------ beats
    def beat_msg(self, b: dict, i: int, n: int, phase: str, **extra) -> dict:
        msg = {"ev": "beat", "i": i, "n": n, "id": b["id"], "kind": b["kind"], "phase": phase,
               "title": b.get("title", ""), "body": b.get("body", ""), "code": b.get("code", ""),
               "section": b.get("section", ""), "map": b.get("map", ""), "seconds": b.get("seconds", 0),
               "badge": b.get("badge", ""), "bro": b.get("bro", ""), "anatomy": b.get("anatomy", []),
               "line": b.get("run") or b.get("show") or b.get("type") or (b.get("paste") or "").split("\n")[0],
               "focus": "app", "rect": self.app_rect(), "peek": None}
        if self.house:
            # every room but Kickflip holds the shortcuts while it's up; cards let go of them
            msg.update(house=self.house.view(), rect=self.lay["house"], focus="house" if self.house.panel else "none",
                       hold=b["kind"] in ("room", "turn") and self.house.panel != "sides")
        msg.update(extra)
        return msg

    def shot(self, ch: dict, i: int, b: dict, tag: str = "") -> None:
        if not SHOTS:
            return
        self.wait(1.1 / max(SPEED, 0.05), linger=False) if not self.fast else None
        Path(SHOTS).mkdir(parents=True, exist_ok=True)
        name = f"{ch['chapter']['id']}-{i:02d}-{b['id']}{tag}.png"
        try:
            subprocess.run(["grim", "-o", self.mon.get("name", ""), str(Path(SHOTS) / name)], timeout=10,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except (OSError, subprocess.TimeoutExpired):
            pass

    def act_files(self, b: dict) -> None:
        d = self.dolphin
        if not d:
            return
        if b.get("go"):
            self.drive(d.go(b["go"]))
        for a in b.get("actions") or []:
            d.action(a)
            self.wait(0.5)
        if b.get("select"):
            self.drive(d.select(b["select"]))
        if b.get("split"):
            # Dolphin's split opens the selected folder in the new pane: a link shows where it really goes
            d.action("split_view")
            self.wait(0.9)
            if isinstance(b["split"], str):
                self.drive(d.go(b["split"]))

    def act_term(self, b: dict) -> None:
        t = self.term
        if not t:
            return
        if b.get("paste"):
            t.text(b["paste"].replace("\n", "\r"))
            self.wait(0.3)
            t.keys("enter")
            self.wait(float(b.get("settle", 1.5)))
            return
        line = b.get("run") or b.get("show") or b.get("type") or ""
        if line:
            before = t.last_cmdline()
            self.drive(t.type_line(line, 0.15 if self.fast else 1.0))
            self.wait(0.25)
            if b.get("run"):
                t.keys("enter")
                if line.strip() in ("bash", "exit") or b.get("settle"):
                    self.wait(float(b.get("settle", 1.2)))
                elif b.get("wait"):
                    self.wait(float(b["wait"]))
                else:
                    self.drive(t.wait_done(before, line))
        for k in b.get("keys") or []:
            self.drive(t.press(k))
            self.wait(0.25)
        if b.get("mark"):
            t.mark(b["mark"])

    def after_term(self, b: dict) -> None:
        t = self.term
        if not t:
            return
        for k in b.get("then") or []:
            if k == "wait":
                self.wait(0.8)
            else:
                self.drive(t.press(k))
        if b.get("then"):
            self.wait(0.5)
        if b.get("show"):
            t.keys("ctrl+u")
            self.wait(0.2)
        t.unmark()

    def turn(self, b: dict, i: int, n: int, stage: str) -> None:
        if not self.turns:
            self.autopilot_turn(b, stage)
            return
        self.send(**self.beat_msg(b, i, n, "turn", seconds=TURN_WAIT))
        self.shot(self.cur_ch, i, b, "-turn")
        end = time.monotonic() + TURN_WAIT * SPEED
        before = self.term.last_cmdline() if self.term else ""
        while time.monotonic() < end:
            if self.wait(0.4, linger=True):
                break
            if stage == "files" and self.dolphin and self.dolphin.is_open(env.expand(b["turn"])):
                self.log("turn done by the person")
                break
            if stage != "files" and self.term:
                cl = self.term.last_cmdline()
                if cl != before and cl.split()[:1] == b["turn"].split()[:1]:
                    self.log("turn done by the person")
                    break
        else:
            self.autopilot_turn(b, stage)
        self.wait(0.6)

    def autopilot_turn(self, b: dict, stage: str) -> None:
        if stage == "files" and self.dolphin:
            self.drive(self.dolphin.go(b["turn"]))
        elif self.term:
            before = self.term.last_cmdline()
            self.drive(self.term.type_line(b["turn"]))
            self.term.keys("enter")
            self.drive(self.term.wait_done(before, b["turn"]))

    def play_beat(self, ch: dict, i: int, replay: bool = False) -> None:
        beats = ch["beats"]
        b, n = beats[i], len(beats)
        stage = ch["chapter"].get("stage")
        self.cur_ch = ch
        kind = b["kind"]
        self.fast = False
        self.log(f"beat {ch['chapter']['id']}/{b['id']} ({kind}){' replay' if replay else ''}")
        state.save_position(ch["chapter"]["id"], b["id"])
        if kind == "quiet":
            if not replay:
                (self.act_files if stage == "files" else self.act_term)(b)
                if stage != "files":
                    self.after_term(b)
            return
        if kind == "end":
            return
        if stage == "house" and kind != "card":
            return self.play_house_beat(ch, b, i, n)
        if kind == "card":
            if self.voice:
                talk = self.say(b, "room")
                b = {**b, "seconds": max(b["seconds"], talk + voice.BREATH if talk else 0)}
            self.send(**self.beat_msg(b, i, n, "card", focus="card"))
            self.shot(ch, i, b)
            self.wait(b.get("seconds", 4), linger=True)
            return
        if kind == "turn" and not replay:
            self.turn(b, i, n, stage)
            msg = self.beat_msg(b, i, n, "linger", body=b.get("done", ""), seconds=chapters.linger(
                {"title": b.get("title", ""), "body": b.get("done", "")}, self.pace))
            self.send(**msg)
            self.wait(msg["seconds"], linger=True)
            return
        focus = "map" if kind == "map" else ("places" if b.get("focus") == "places" else "app")
        if kind == "term" and not replay and self.term and b.get("section") and b["section"] != self.last_section:
            self.term.clear()          # a new section starts on a clean screen
            self.wait(0.25)
        if b.get("section"):
            self.last_section = b["section"]
        if kind in ("live", "term") and not replay:
            self.send(**self.beat_msg(b, i, n, "act", focus=focus))
            if kind == "live":
                self.act_files(b)
            else:
                self.act_term(b)
            if SHOTS and b["id"] in os.environ.get("HYPRBRO_WALK_ACT_SHOTS", "").split(","):
                self.shot(ch, i, b, "-act")
        pk = peek(b["peek"]) if b.get("peek") else None
        msg = self.beat_msg(b, i, n, "linger", focus=focus, peek=pk)
        self.send(**msg)
        self.shot(ch, i, b)
        tick = None
        if pk and pk.get("live"):
            def tick():
                p2 = peek(b["peek"])
                if p2:
                    self.send(ev="peek", peek=p2)
        self.wait(msg["seconds"], linger=True, tick=tick)
        if kind == "term" and not replay:
            self.after_term(b)

    def play_chapter(self, cid: str, start_beat: str = "") -> str:
        ch = chapters.build(cid, self.facts, self.pace)
        meta = ch["chapter"]
        self.playing = cid
        state.write_now(cid)
        self.leave_house()
        if cid == env.TOUR:
            self.house = house.House()
            self.start_space = self.look_at_spaces()
            shipped = house.shipped_keys()
            self.voice = voice.Voice(self.send, state.settings()["voice"], self.house.table,
                                     {n: shipped.get(slot, "") for n, slot in house.ACTIONS.items()},
                                     {"spaces": len(self.house.ids) > 1})
        self.next_cid, self.next_beat, next_meta = self.next_for(meta)
        self.send(ev="voice", has=bool(self.voice), on=bool(self.voice and self.voice.on))
        lay = layout(self.mon, meta.get("stage"), env.big_text())
        self.lay = lay
        self.send(ev="setup", chapter={**meta, "index": env.ALL.index(cid), "count": len(env.CHAPTERS),
                                       "next_title": next_meta.get("title", ""), "next_say": next_meta.get("say", "")},
                  stage=meta.get("stage"), layout=lay, sections=sorted({b["section"] for b in ch["beats"] if b["section"]},
                                                                       key=[b["section"] for b in ch["beats"]].index),
                  beats=[{"id": b["id"], "kind": b["kind"], "section": b.get("section", "")} for b in ch["beats"]],
                  map=map_data(self.facts) if meta.get("stage") == "files" else None, facts=self.facts)
        beats = ch["beats"]
        i = 0
        if start_beat:
            ids = [b["id"] for b in beats]
            i = ids.index(start_beat) if start_beat in ids else 0
        # the first card shows while the apps open behind it
        if beats and beats[i]["kind"] == "card":
            self.send(**self.beat_msg(beats[i], i, len(beats), "card", focus="card"))
        self.set_stage(ch)
        played: list[int] = []
        replay = False
        while i < len(beats):
            try:
                self.play_beat(ch, i, replay=replay)
                if beats[i]["kind"] not in ("quiet",):
                    played.append(i)
                replay = False
                if beats[i]["kind"] == "end":
                    return self.end_card(ch, beats[i], i, next_meta)
                i += 1
            except Back:
                if played and played[-1] == i:
                    played.pop()
                i = played.pop() if played else 0
                replay = True
        return "done"

    def next_for(self, meta: dict) -> tuple[str, str, dict]:
        """What the end card offers. Linux 101 goes in order; the house tour offers the place you stopped in it."""
        nxt, beat = meta.get("next") or "", ""
        if meta["id"] == env.TOUR:
            pos = state.position()
            if pos.get("chapter") in env.CHAPTERS:
                nxt, beat = pos["chapter"], pos.get("beat", "")
            else:
                nxt = next((c for c in env.CHAPTERS if c not in pos.get("done", [])), nxt)
        next_meta = dict(chapters.load_raw(nxt)["chapter"]) if nxt else {}
        if beat:
            next_meta["say"] = "bro tutorial"           # the sentence that picks it up there
        return nxt, beat, next_meta

    def end_card(self, ch: dict, b: dict, i: int, next_meta: dict) -> str:
        cid = ch["chapter"]["id"]
        self.done.append(cid)
        state.mark_done(cid)
        self.next_say = next_meta.get("say", "")
        self.send(**self.beat_msg(b, i, len(ch["beats"]), "end", focus="card",
                                  next={"title": next_meta.get("title", ""), "say": next_meta.get("say", ""),
                                        "auto": self.all and bool(next_meta)}, seconds=END_WAIT))
        self.say(b, "room")
        self.shot(ch, i, b)
        auto = self.all and bool(next_meta)
        r = self.wait(8.0 if auto else END_WAIT, linger=True)
        if next_meta and (r in ("continue", "next") or (auto and r != "done")):
            return "next"
        return "done"

    def welcome_steps_aside(self) -> None:
        """One guide on screen at a time: an open Welcome closes, and opens again where it was after this tour."""
        try:
            pid = int((env.hb_state() / "welcome" / "ui.pid").read_text().strip())
            os.kill(pid, 0)
        except (OSError, ValueError):
            return
        bro = env.ROOT / "bin" / "bro"
        try:
            subprocess.run([str(bro), "welcome", "quit"], timeout=6, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            self.welcome_waits = True
            self.log("Welcome stepped aside")
        except (OSError, subprocess.TimeoutExpired):
            pass

    # ------------------------------------------------------------------ the whole run
    def run(self) -> int:
        self.mon = hypr.focused_monitor()
        self.facts = factsmod.collect()
        env.runtime().mkdir(parents=True, exist_ok=True)
        try:
            (env.runtime() / "director.log").write_text("")
        except OSError:
            pass
        state.write_pid(os.getpid())

        def on_signal(signum, _frame):
            self.result = "stopped"
            raise Quit(f"signal {signum}")
        old = {s: signal.signal(s, on_signal) for s in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)}
        rc = 0
        try:
            self.welcome_steps_aside()
            self.start_ui()
            first = True
            while self.queue:
                cid = self.queue.pop(0)
                r = self.play_chapter(cid, self.start_beat if first else "")
                first = False
                if r == "next":
                    nxt = self.next_cid
                    if cid == env.TOUR:
                        first, self.start_beat = True, self.next_beat
                    if nxt and nxt not in self.queue:
                        self.queue.insert(0, nxt)
                    self.next_say = ""
        except Quit as e:
            self.log(f"quit: {e}")
            if self.result != "stopped":
                self.result = f"error: {e}"
                rc = 1
        finally:
            for s, h in old.items():
                signal.signal(s, h)
            self.teardown()
            self.stop_ui()
            state.clear_pid()
            if self.welcome_waits:
                subprocess.Popen([str(env.ROOT / "bin" / "bro"), "welcome"], start_new_session=True,
                                 stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return rc
