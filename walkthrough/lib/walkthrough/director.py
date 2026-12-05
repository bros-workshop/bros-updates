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

from . import chapters, dolphin, env, facts as factsmod, hypr, practice, state

TURN_WAIT = 12.0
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
            raise Quit("Quickshell is not installed")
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
            msgs.append(m)
        if self.qs and self.qs.poll() is not None:
            raise Quit("overlay exited")
        return msgs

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
                raise Back()
            if k == "pause":
                self.paused = not self.paused
                self.send(ev="pause", on=self.paused)
            if k in ("next", "continue", "done"):
                if self.paused:
                    self.paused = False
                    self.send(ev="pause", on=False)
                if linger:
                    out = k
                else:
                    self.fast = True
        return out

    def wait(self, seconds: float, linger: bool = False, tick=None) -> str:
        """Wait while handling keys. Pause stops the clock. Returns 'next'/'continue' if skipped."""
        left = seconds * SPEED * (0.02 if (self.fast and not linger) else 1.0)
        last = time.monotonic()
        next_tick = last + 2.0
        while left > 0 or self.paused:
            r = self._keys(self._poll(min(0.1, max(left, 0.02))), linger)
            now = time.monotonic()
            if not self.paused:
                left -= now - last
            last = now
            if r:
                return r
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

    # ------------------------------------------------------------------ beats
    def beat_msg(self, b: dict, i: int, n: int, phase: str, **extra) -> dict:
        msg = {"ev": "beat", "i": i, "n": n, "id": b["id"], "kind": b["kind"], "phase": phase,
               "title": b.get("title", ""), "body": b.get("body", ""), "code": b.get("code", ""),
               "section": b.get("section", ""), "map": b.get("map", ""), "seconds": b.get("seconds", 0),
               "badge": b.get("badge", ""), "bro": b.get("bro", ""), "anatomy": b.get("anatomy", []),
               "line": b.get("run") or b.get("show") or b.get("type") or (b.get("paste") or "").split("\n")[0],
               "focus": "app", "rect": self.app_rect(), "peek": None}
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
        if kind == "card":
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
        nxt = meta.get("next") or ""
        next_meta = chapters.load_raw(nxt)["chapter"] if nxt else {}
        lay = layout(self.mon, meta.get("stage"), env.big_text())
        self.lay = lay
        self.send(ev="setup", chapter={**meta, "index": env.CHAPTERS.index(cid) + 1, "count": len(env.CHAPTERS),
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

    def end_card(self, ch: dict, b: dict, i: int, next_meta: dict) -> str:
        cid = ch["chapter"]["id"]
        self.done.append(cid)
        state.mark_done(cid)
        self.next_say = next_meta.get("say", "")
        self.send(**self.beat_msg(b, i, len(ch["beats"]), "end", focus="card",
                                  next={"title": next_meta.get("title", ""), "say": next_meta.get("say", ""),
                                        "auto": self.all and bool(next_meta)}, seconds=END_WAIT))
        self.shot(ch, i, b)
        auto = self.all and bool(next_meta)
        r = self.wait(8.0 if auto else END_WAIT, linger=True)
        if next_meta and (r in ("continue", "next") or (auto and r != "done")):
            return "next"
        return "done"

    def welcome_steps_aside(self) -> None:
        """One guide on screen at a time: an open Welcome tour closes (it resumes where it was next time)."""
        try:
            pid = int((env.hb_state() / "welcome" / "ui.pid").read_text().strip())
            os.kill(pid, 0)
        except (OSError, ValueError):
            return
        bro = env.ROOT / "bin" / "bro"
        try:
            subprocess.run([str(bro), "welcome", "quit"], timeout=6, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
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
                    nxt = chapters.load_raw(cid)["chapter"].get("next")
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
        return rc
