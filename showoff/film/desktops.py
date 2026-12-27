"""Two private compositors. Rides change the resting desktop in place."""
import html
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import threading
import time

import bar
from showoff import env, stage
from timeline import HOME
from notices import TOASTS

UI = env.COMP_DIR / "ui"
ARROW = 64      # logical px: the desktop's 48, a little larger so it reads in a film


def publish(path, data):
    tmp = path.with_name(path.name + ".new")
    tmp.write_text(json.dumps(data, separators=(",", ":")))
    tmp.replace(path)


def terminal_pages(entries: list[dict], accent: str, bg: str, max_lines: int = 21) -> list[str]:
    """The deck's terminal as rich-text pages: each entry is a prompt with the typed sentence in the real
    highlighter's colors, then its captured output, exactly as content.json holds them."""
    def span(text: str, fg: str = "", bgc: str = "", bold: bool = False, dim: bool = False) -> str:
        style = []
        if fg:
            if dim:                              # dim: halfway to the background
                f, b = int(fg[1:], 16), int(bg[1:], 16)
                fg = "#%02x%02x%02x" % tuple(((f >> s & 255) + (b >> s & 255)) // 2 for s in (16, 8, 0))
            style.append(f"color:{fg}")
        if bgc:
            style.append(f"background-color:{bgc}")
        if bold:
            style.append("font-weight:bold")
        t = html.escape(text, quote=False)
        return f'<span style="{";".join(style)}">{t}</span>' if style else t

    def line(spans: list[dict]) -> str:
        out, run = [], None
        for s in spans:                          # merge neighbors with the same look
            # The card's own fill stays out: on glass it reads as a strip behind the words.
            key = (s.get("fg", ""), "", bool(s.get("bold")), bool(s.get("dim")))
            if run and run[0] == key:
                run[1] += s["text"]
            else:
                if run:
                    out.append(span(run[1], *run[0]))
                run = [key, s["text"]]
        if run:
            out.append(span(run[1], *run[0]))
        return "".join(out)

    blocks = []
    for e in entries:
        rows = [span("❯ ", accent, bold=True) + line(e["typed_spans"])]
        if not e.get("typed_only"):
            for spans in e.get("output_spans", []):
                if sum(len(s["text"]) for s in spans) <= 72:         # the width the cards are captured at
                    rows.append(line(spans))
                else:
                    import textwrap
                    text = "".join(s["text"] for s in spans)
                    rows.extend(span(part, spans[0].get("fg")) for part in textwrap.wrap(text, 72))
        blocks.append(rows)
    pages, cur = [], []
    for rows in blocks:
        if cur and len(cur) + 1 + len(rows) > max_lines:
            pages.append(cur)
            cur = []
        cur += ([""] if cur else []) + rows[:max_lines]
    if cur:
        pages.append(cur)
    return ['<pre style="margin:0">' + "\n".join(p) + "</pre>" for p in pages]


def wait_for(show, fn, label, timeout=8):
    until = time.monotonic() + timeout
    while not show.ended.is_set() and time.monotonic() < until:
        result = fn()
        if result:
            return result
        show.ended.wait(.012)
    raise RuntimeError(f"no first paint for {label}")


def client(st, pid):
    return next((w["address"] for w in st.clients() if w["pid"] == pid and w["mapped"]), "")


def frame(st, addr):
    data = st.ctl("showoffmix", "frame", addr).split() if addr else []
    return tuple(map(int, data)) if len(data) == 3 and all(v.isdigit() for v in data) else ()


def ride_lines(output):
    """The ride's own words for the screen. The state file path and the hook
    note are for logs: a demo must never show a machine path."""
    lines = []
    for line in output.splitlines():
        line = re.sub(r"\s*\(hooks skipped\)", "", re.sub(r"\s*wrote \S+", "", line)).rstrip()
        if line:
            lines.append(line)
    return lines


def scene(show, b, serial):
    name = b.deck
    card = show.cards[name]
    pal = card["palette"]
    entries = show.content.get(name, [])
    pages = terminal_pages(entries, pal["accent"], pal["surface"])
    line = {"hackerman": "bro you got any games on your phone", "hellfire": "bro ride the hellfire deck",
            "zalgo": "bro glitch the words everything is fine"}.get(name)
    typed = next((e for group in show.content.values() for e in group if e["say"] == line), {})
    if name == "hellfire" and typed:
        typed = dict(typed, typed_only=False, output_spans=[[dict(text=line, fg=pal["fg"])]
                    for line in ride_lines(show.decks[b.stage].bar.deck.get("_film", {}).get("output", ""))])
    return dict(deck=card, serial=serial, track=show.names[name]["track"], music=b.music,
                pages=pages, typed=typed.get("typed_spans", []), message=TOASTS[0][1:],
                ending=show.content[HOME][-1]["typed_spans"],
                output=terminal_pages([typed], pal["accent"], pal["surface"])[0] if typed else "")


def private_studio(folder, spots):
    """The film's own copy of Studio, driven by StudioDriver.inc and answered by owner.py. Nothing in it can save."""
    shutil.copytree(env.ROOT / "studio/ui", folder)

    def patch(name, *pairs):
        path = folder / name
        text = path.read_text()
        for old, new in pairs:
            if text.count(old) != 1:
                raise RuntimeError(f"Studio's {name} changed: {old!r}")
            text = text.replace(old, new)
        path.write_text(text)
    patch("shell.qml",
          ('title: adaptiveView.toggles ? "BrOS Toggles" : "BrOS Studio"', 'title: "Studio warming"'),
          ("    function refreshFacts(p, gen, done) {\n", "    function refreshFacts(p, gen, done) {\n"
           "        if (filmHold) { if (done) done(); return }\n"),
          ("    function write(op, value, undoing, approved, targetPage, targetOption) {\n",
           "    function write(op, value, undoing, approved, targetPage, targetOption) {\n"
           "        if (filmHold) { filmSave(targetPage || page, targetOption || option, value); return }\n"))
    patch("StudioView.qml", ("    property alias query: find\n", "    property alias query: find\n    property alias film: onePage\n"))
    patch("Fitting.qml", ('fitting.page.try_on.map(arg => arg.replace("{root}", fitting.studio.rootPath))',
                          json.dumps([sys.executable, "-ISB", str(Path(__file__).with_name("owner.py")), str(spots)])))
    # Little Bro's stage uses the worker the driver already has running, so he's there as the page opens.
    patch("stages/LittleBro.qml", ("""    Process {
        id:worker
        command:["python3","-IB",stage.app.rootPath+"/bruddy/tools/stage.py"]
        running:!!stage.panel&&stage.visible
        stdinEnabled:true
        onStarted:{stage.waiting=false;stage.begin()}
        onExited:{stage.waiting=false;if(stage.visible)stage.failed=true}
        stdout:SplitParser {
            onRead:line=>{
""", """    readonly property var worker:app?.filmFigure
    onWorkerChanged:soon.restart()
    Item {
        Connections {
            target:stage.app?.filmLines??null
            function onRead(line) {
"""))
    shell = folder / "shell.qml"
    shell.write_text(shell.read_text().rsplit("}", 1)[0] + (UI / "StudioDriver.inc").read_text() + "}\n")
    return shell


class Deck:
    def __init__(self, show, index):
        self.show, self.index = show, index
        self.id = "AB"[index]
        self.addr = self.name = ""
        self.ready = self.cube = self.studio_ready = self.game_ready = False
        self.serial = 0
        self.pending = None
        self.parked = self.start_finished = False
        self.bar = self.rain = self.fluid = self.actor = self.ui = self.studio = self.game = None
        self.lock = threading.Lock()
        self.st = show.rig.stage("deck-" + self.id, parent=show.outer, size=show.deck_pixels, scale=show.sharp,
                                 log=show.say, extra={"HYPRBRO_BRUDDY_DEBUG": "1", "HYPRBRO_OUTLINE_FRONT": "on", "KICKFLIP_TEST": "1",
                                                      "HYPRBRO_SHOWOFF_STAGE": "1", "HYPRBRO_MOTION": "full"})
        self.st.home = show.out / ("home-" + self.id)
        self.cfg = self.st.home / "config/hyprbro"
        self.cfg.mkdir(parents=True, exist_ok=True)
        icons = self.st.home / "share/icons"
        icons.parent.mkdir(parents=True, exist_ok=True)
        icons.symlink_to(show.icons)
        self.st.extra["XCURSOR_PATH"] = str(icons) + ":" + self.st.base_env()["XCURSOR_PATH"]
        self.st.extra["XCURSOR_SIZE"] = str(ARROW)
        self.st.extra["XCURSOR_THEME"] = "HyprBro-Rainbow"
        self.st.extra["QT_LOGGING_RULES"] = "qml.debug=true"
        (self.st.home / ".local").mkdir(exist_ok=True)
        (self.st.home / ".local/share").symlink_to(self.st.home / "share")
        self.head("match")
        publish(self.cfg / "bigbro.json", {"wake_phrase": "Hey Computer"})

    def head(self, value):
        publish(self.cfg / "bruddy.json", dict(enabled="on", head=value, interactivity="edges", getting_around="on-foot", talk="off", screen_awareness="off"))

    def action(self, value, **kw):
        path = self.st.runtime / "hyprbro" / ("bruddy-action." + self.st.sig)
        path.parent.mkdir(exist_ok=True)
        publish(path, dict(action=value, **kw))

    def layer(self, name):
        return self.st.ctl("showoffmix", "layer", name) == "painted"

    def start(self):
        # Cold plugin loads can block this compositor's control socket.
        # Never replay a timed-out command that may have taken effect.
        normal = self.st.control_timeout
        self.st.control_timeout = 16.
        try:
            self._start()
        except Exception as exc:
            self.show.say(f"stage {self.id} startup: {exc}")
        finally:
            self.st.control_timeout = normal
            self.start_finished = True

    def _start(self):
        st = self.st
        if self.show.arrows.wait():
            self.show.say("the Decks' pointers were not drawn")
        st.start()
        self.addr = wait_for(self.show, lambda: client(self.show.outer, st.proc.pid), self.id, 16)
        build = json.loads(st.ctl("-j", "version"))["commit"]
        st.load_plugins()
        for comp in ("outline", "bruddy", "showoff"):
            so, why = stage.plugin_build(comp, build)
            if comp == "showoff":
                so = self.show.a.plugin
            if comp == "outline" and self.show.a.fx and (self.show.a.fx / "outline/hypr-outline.so").exists():
                so = self.show.a.fx / "outline/hypr-outline.so"
            self.show.say(f"{self.id} {comp}: " + (st.ctl("plugin", "load", str(so)) if so else why))
        st.eval('hl.gesture({ fingers = 3, direction = "horizontal", action = "workspace" })')
        st.eval('hl.window_rule({ name = "studio-split", match = { title = "^BrOS Studio$" }, '
                'suppress_event = "fullscreen maximize" })')
        # Studio warms up behind the curtain, where a closing effect has no frames to play in and would wait for the film.
        # Warm the actual split layout. At 1280 logical pixels each tile
        # gets 625 after gaps. The shelf and vertical gaps use 55 pixels.
        st.eval('hl.window_rule({ name = "studio-warming", match = { title = "^Studio warming$" }, '
                'no_anim = true, float = true, size = { "625", "%d" } })' % (self.show.deck_size[1] - 55))
        st.eval('hl.bind("mouse:272", hl.dsp.window.drag())')
        # Draw the still before the live wallpaper, regardless of map order.
        st.eval('hl.layer_rule({ name = "film-wall", match = { namespace = "^bro-showoff-backdrop-.*" }, order = 1 })')
        self.cube = st.has("kickflip")
        self.ride(next(b for b in self.show.bars if b.stage == self.index), initial=True)
        if self.ready:
            self.bar.warm_up()      # the first glass card compiles its shaders: more than a second

    def park(self, value):
        """Stop off-air frame callbacks. The nested desktop and its texture stay alive."""
        if self.parked == value or not self.addr:
            return
        ws = 2 if value else 1
        self.show.outer.dispatch('hl.dsp.window.move({window = "address:%s", workspace = "%d", follow = false})'
                                 % (self.addr, ws))
        self.parked = value

    def request(self, b):
        self.park(False)
        # The lock and Business can both ask for the first roulette
        # stage (or the outro). Keep a slow ride in flight only once.
        key = (b.deck, b.music)
        if self.pending == key:
            return
        self.pending = key
        self.ready = False

        def arrive():
            try:
                self.ride(b)
            finally:
                if self.pending == key:
                    self.pending = None
        self.show.worker(arrive)

    def ride(self, b, initial=False):
        with self.lock:
            start = time.monotonic()
            show, st = self.show, self.st
            if show.ended.is_set() or not st.alive():
                return
            self.serial += 1
            name = b.deck
            self.name = name
            self.ready = self.game_ready = False
            steps = []

            def mark(step):
                steps.append(f"{step}={time.monotonic()-start:.2f}")
            if initial:
                self.bar = bar.start_bar(st, name, st.run_dir / "bar", wallpaper=False, viz=True, speed=.4, studio=b.music == "studio",
                                         rides=tuple(show.cards),
                                         clock="SAT 4:20 PM", log=show.say, settle=0, warm=False, network=False, sound=False)
            else:
                bar.ride(self.bar, name)
            mark("files")
            self.configure(name)
            mark("compositor")
            path = st.run_dir / "scene.json"
            publish(path, scene(show, b, self.serial))
            if initial:
                self.actor = st.spawn([sys.executable, "-IB", str(env.ROOT / "bruddy/src/desktop.py")],
                                      log_name="pet.log", extra_env={
                                          "HYPRBRO_BRUDDY_SURFACE": str(self.binary("bruddy/surface"))})
                w, h = show.deck_pixels
                self.ui = st.spawn(["qs", "-p", str(UI / "film.qml")], log_name="ui.log", extra_env={
                    "FILM_CLOCK": str(show.clock_file), "FILM_SCENE": str(path), "FILM_WIDTH": str(w),
                    "FILM_TRAY_WIDTH": str(min(3840, 2 * max(w, (h * 16 + 8) // 9))), "SHOWOFF_MOTION": "full"})
            label = f"{self.id} {name} #{self.serial}"
            wait_for(show, lambda: self.layer("bro-showoff-backdrop-" + str(self.serial)), label)
            mark("wallpaper")
            wait_for(show, lambda: self.layer("noctalia-bar-"), label + " Top Shelf")
            mark("shelf")
            if initial and self.cube:
                # Trigger actual face capture and backdrop compilation behind
                # the curtain. A successful plugin load alone is insufficient.
                result = st.ctl("kickflip", "test", "pose", ".35", "1")
                before = frame(show.outer, self.addr)
                try:
                    if "ok" in result:
                        wait_for(show, lambda: frame(show.outer, self.addr) != before, "cube")
                        show.say(f"first-paint cube {self.id}")
                    else:
                        self.cube = False
                        show.say(f"cube {self.id}: {result}")
                finally:
                    st.ctl("kickflip", "test", "pose", "off")
            if b.music == "studio":
                show.worker(self.prepare_studio)

            def pet_painted():
                if self.actor.poll() is not None:
                    raise RuntimeError(f"Little Bro exited with {self.actor.returncode} on {label}")
                return self.layer("hyprbro-bruddy")
            wait_for(show, pet_painted, label + " Little Bro", 40 if initial else 12)
            mark("pet")
            if b.music in ("roulette", "outro"):
                wait_for(show, lambda: frame(st, client(st, self.ui.pid)), label + " message")
            before = frame(show.outer, self.addr)
            surface = wait_for(show, lambda: (f if (f := frame(show.outer, self.addr)) and f != before else None), label)
            elapsed = time.monotonic() - start
            if not initial and b.music not in ("roulette", "outro"):
                show.rides.append(elapsed)
            self.ready = True
            show.say(f"first-paint {label} frame={surface} ride={elapsed:.3f}s initial={initial} {' '.join(steps)}")
            if b.music == "hackerman":
                show.worker(self.prepare_game)

    def configure(self, name):
        st, card = self.st, self.show.cards[name]
        d, pal = self.bar.deck, card["palette"]
        st.eval(f'dofile({stage.lua_str(card["fragment"])})')
        st.eval('hl.config({ cursor = { inactive_timeout = 0, hide_on_key_press = false, no_warps = true, no_hardware_cursors = 1 }, '
                'general = { layout = "dwindle" }, dwindle = { force_split = 2 } })')
        drip = d.get("drip", {})
        rules = {"hyperborea": "title:^BrOS radio$ => close=shatter",
                 "hackerman": "class:.*arcade.* => close=scatter",
                 "vaporwave": "title:^Terminal$ => open=spiral",
                 "golden-era": "title:^Studio warming$ => none"}.get(name, "")
        if st.has("drip"):
            st.eval('hl.config({ plugin = { drip = { enabled = true, open = "%s", close = "%s", per_app = [==[%s]==], '
                    'glitch_opt_in = %s, quality = 1.0, fire = "%s", palette = "%s" } } })'
                    % (drip.get("open", "none"), drip.get("close", "none"), rules, str(name == "zalgo").lower(),
                       drip.get("fire", "inferno"), " ".join(pal["rainbow"])))
            st.eval('if hl.get_config("plugin.drip.sound") ~= nil then hl.config({ plugin = { drip = { sound = false } } }) end')
        kf = d.get("kickflip", {})
        if self.cube:
            st.eval('hl.config({ plugin = { kickflip = { enabled = %s, faces = "live", spin_speed = 0.65, '
                    'palette = "%s", accent = "%s", accent2 = "%s", bg = "%s", backdrop = "%s", holo = %s, '
                    'walls = true, wrap = true, wallpapers = [==[%s]==] } } })'
                    % (str(kf.get("enabled", True)).lower(), " ".join(pal["rainbow"]), pal["accent"], pal["accent2"],
                       pal["bg"], card["backdrop"], kf.get("holo", 0), ";".join(card["walls"])))
        st.ctl("setcursor", "Film-" + name, str(ARROW))
        if self.serial == 1 and name == HOME:
            # Warp before starting Fluid. Otherwise the first sample
            # paints a long stroke from the compositor's initial cursor.
            from pointer import PLASMA_START
            x, y = PLASMA_START
            st.dispatch(f"hl.dsp.cursor.move({{ x = {x}, y = {y} }})")
        self.mouse(name)
        if self.rain and self.rain.poll() is None:
            self.rain.terminate()
        effect = (d.get("live") or {}).get("wallpaper")
        if effect in ("rain", "blossoms"):
            path = self.binary("rain")
            self.rain = st.spawn([str(path / "rain"), str(path / "atlas.bin"), "WAYLAND-1", str(st.scale),
                                  *(pal[k].lstrip("#") for k in ("accent", "bg", "fg")),
                                  "blossoms-garden" if effect == "blossoms" else "rain"], log_name="rain.log")

    def mouse(self, name):
        if name == "business":
            if self.fluid and self.fluid.poll() is None:
                self.fluid.terminate()
            self.fluid = None
            return
        cfg = self.st.home / "config/cursor-fluid"
        cfg.mkdir(parents=True, exist_ok=True)
        (cfg / "config").write_text(self.show.effects[name])
        if self.fluid and self.fluid.poll() is None:
            self.fluid.send_signal(signal.SIGHUP)
        else:
            self.fluid = self.st.spawn([str(self.binary("fluid/cursor-fluid"))], log_name="fluid.log")

    def swipe(self, left=True, ms=600, dx=240):
        if self.cube:
            seg = ("m" if left else "") + f"{dx}:{ms}:40"
            self.show.say("swipe " + self.st.ctl("kickflip", "test", "swipe", "3", seg)[:70])

    def spin(self):
        """A full turn with momentum. The fingers slow down on the way and let go just short of the last face, so the
        cube comes home however busy the computer is: a harder throw stops on another face when its timing slips."""
        if self.cube:
            seg = "m480:150,m340:150,m210:150,m110:150"
            self.show.say("spin " + self.st.ctl("kickflip", "test", "swipe", "3", seg)[:70])

    def home(self):
        """The film plays on the first workspace."""
        at = json.loads(self.st.ctl("-j", "activeworkspace")).get("id")
        if at != 1:
            self.show.say(f"cube landed on {at}")
            self.st.dispatch('hl.dsp.focus({ workspace = "1" })')

    def visible(self, b):
        return (self.start_finished and self.ready and self.name == b.deck and self.st.alive() and self.bar.alive()
                and self.ui.poll() is None and self.actor.poll() is None)

    def prepare_studio(self):
        st = self.st
        st.eval('hl.config({ dwindle = { force_split = 2 } })')     # Studio on the right, under the tray it changes
        self.finish("off")
        folder = st.run_dir / "studio"
        spots = st.run_dir / "spots.json"
        publish(spots, bar.spots(st.home / "config/noctalia/topshelf.toml"))
        shell = private_studio(folder, spots)
        # Studio lists only installed pages, so give this home the ones the film visits.
        pages = st.home / "share/hyprbro/customize"
        pages.mkdir(parents=True, exist_ok=True)
        for src in ("topshelf/plugin/assets/customize/topshelf.json", "fluid/customize/mouse.json",
                    "bruddy/customize/bruddy.json", "kickflip/customize/kickflip.json"):
            (pages / Path(src).name).write_text((env.ROOT / src).read_text().replace("{root}", str(env.ROOT)))
        # Studio reads a second private copy of the settings. Nothing it does reaches the bar: the click IPC drives that.
        studio_config = st.run_dir / "studio-config"
        shutil.copytree(st.home / "config", studio_config)
        self.studio = st.spawn(["qs", "-p", str(shell)], log_name="studio.log", extra_env={
            "XDG_CONFIG_HOME": str(studio_config), "HYPRBRO_CONFIG": str(studio_config / "hyprbro"),
            "STUDIO_PAGE": "topshelf", "STUDIO_KEY": "meter_layout", "STUDIO_ADAPTIVE": "1", "STUDIO_SURFACE": "studio", "PATH": self.bar.extra["PATH"],
            "FILM_CLOCK": str(self.show.clock_file)})
        log = st.run_dir / "studio.log"
        wait_for(self.show, lambda: log.exists() and "FILM Studio painted" in log.read_text(errors="replace"), "Studio", 20)
        self.studio_ready = self.studio.poll() is None
        self.show.say("first-paint Studio")

    def log_tiles(self):
        # Record the actual clients and shelf, including any unexpected float.
        def tiles():
            windows = [(w["title"], w["at"], w["size"], w["floating"])
                       for w in self.st.clients() if w["mapped"]]
            return windows if len(windows) == 2 else None
        windows = wait_for(self.show, tiles, self.name + " split", 2)
        monitor = json.loads(self.st.ctl("-j", "monitors"))[0]
        layers = json.loads(self.st.ctl("-j", "layers"))
        shelf = [(item.get("y"), item.get("h")) for output in layers.values()
                 for layer in output["levels"].values() for item in layer
                 if item["namespace"].startswith("noctalia-bar-")]
        self.show.say(f"tiles {self.name} windows={windows} shelf={shelf} reserved={monitor['reserved']}")

    def finish(self, mode):
        start = time.monotonic()
        self.bar.ipc("plugin hyprbro/topshelf:heybro all fixture " + mode)
        self.show.say(f"shelf finish {mode} ipc={(time.monotonic()-start)*1000:.2f}ms")

    def meters(self, layout):
        start = time.monotonic()
        self.bar.ipc("plugin hyprbro/topshelf:rack all studio " + layout)
        self.show.say(f"shelf meters {layout} ipc={(time.monotonic()-start)*1000:.2f}ms")
        if layout == "labels":
            self.finish("deck")

    def closeup(self, on):
        outer = self.show.outer
        # Twice as fine while the camera is at twice the size.
        x, y = (n*(2 if on else 1) for n in self.show.deck_pixels)
        scale = self.show.sharp*(2 if on else 1)
        # Size and scale in one step, so nothing on the desktop moves. The window's own size comes second: resizing it
        # first gives the desktop a new size at the old scale, and it shows up small in a corner while it settles.
        s = self.st.eval('hl.monitor({output="WAYLAND-1", mode="%dx%d", scale=%.5f, position="0x0"})' % (x,y,scale))
        surface = wait_for(self.show, lambda: (f if (f:=frame(outer,self.addr)) and f[1:] == (x,y) else None), "tray", 2.8)
        r = outer.dispatch('hl.dsp.window.resize({window = "address:%s", x = %d, y = %d})' % (self.addr, x, y))
        self.show.say(f"first-paint tray {surface} {s} {r}")

    def flick(self, value):
        self.st.eval('hl.config({ plugin = { kickflip = { flick_mode = "%s", max_flick = 4 } } })' % value)

    def binary(self, name):
        if self.show.a.fx and (self.show.a.fx / name).exists():
            return self.show.a.fx / name
        return env.lib_dir() / name

    def crystal(self, when):
        log = self.st.run_dir / "crystal.log"
        proc = self.st.spawn(["qs", "-p", str(env.ROOT / "bigbro/ui/film.qml")], log_name=log.name, extra_env={
            "FILM_WAKE": str(round((time.time()+when-self.show.clock.now())*1000)),
            "FILM_REQUEST": "hey computer, show me the decks", "FILM_ANSWER": "Try to pick one.",
            "HYPRBRO_LIB": str(self.binary("bigbro/crystal").parents[1]),
            "FILM_PALETTE": json.dumps(self.show.cards[HOME]["palette"])})
        try:
            wait_for(self.show, lambda: log.exists() and "FILM crystal painted" in log.read_text(errors="replace"),
                     "Big Bro", when-self.show.clock.now()-.05)
        except RuntimeError:
            proc.terminate()
            raise
        self.show.say("first-paint Big Bro")

    def prepare_game(self):
        st = self.st
        adapter = self.show.a.plugin.parent / "attract.so"
        if not adapter.exists():
            adapter = self.binary("showoff/attract.so")
        self.gate = st.run_dir / "open-game"
        log = st.run_dir / "arcade.log"
        self.game = st.spawn([str(self.binary("arcade/hyprbro-arcade")), "survivors", "--attract", "--seed", "7"],
                             log_name=log.name, extra_env={"SDL_VIDEO_DRIVER": "wayland", "LD_PRELOAD": str(adapter),
                                                       "FILM_ATTRACT_GATE": str(self.gate)})
        wait_for(self.show, lambda: log.exists() and "FILM Survivors painted" in log.read_text(errors="replace"),
                 "Survivors", 12)
        self.show.say("first-paint Survivors")
        self.game_ready = True

    def game_visible(self, on):
        if on and self.game_ready:
            if not self.gate.exists():  # painted during the cue's lead-in
                self.gate.touch()
            addr = wait_for(self.show, lambda: client(self.st, self.game.pid), "game split", 3)
            self.show.say(f"Survivors split {frame(self.st, addr)}")
            self.log_tiles()
        if not on and self.game:
            self.game.terminate()

    def throw(self):
        # A real pointer grab. A tile that is picked up centers itself on the pointer, so take it low: its top edge,
        # and Little Bro on it, stay on the screen. Releasing it returns the window to the tile.
        tool = self.show.a.plugin.parent / "stagehand"
        if not tool.exists():
            tool = self.binary("showoff/stagehand")
        args = [str(tool), str(self.st.runtime / self.st.wl), "move:0.5,0.66667", "down", "sleep:1200", "up"]
        subprocess.run(args, env=self.st.client_env(), check=True, timeout=2, capture_output=True)

    def guest(self):
        _, title, body = TOASTS[1]
        self.bar.notify("BrOS", title, body, timeout_ms=1600)
