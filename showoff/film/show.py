"""The show, live: every deck in a stage of its own, the beat sheet as the timeline, the mixer cutting and wiping.

    showoff/film/run.sh WORK python3 -I showoff/film/show.py OUTDIR --plugin hypr-showoff-mixer.so --score DIR
                        [--clips DIR] [--bars 7-30] [--record] [--both-live] [--no-bar] [--icons DIR]

This is the capture rig's director and the shape of `bro show off`'s: an OUTER stage holds one resting deck stage
per deck (rig.py); the mixer plugin (showoff/plugin) shows one at a time and runs the Prism wipe between two.
A deck stage that is not on show rests on a workspace nobody sees, so it draws nothing and costs nothing; it wakes a
moment before its cue. By default the leaving deck freezes the instant its wipe starts and its still dissolves into
the live arriving deck under the wipe (one live stage at a time: the picture stays at full rate on a laptop GPU);
`--both-live` keeps both running through the wipe.

The timeline is film/shots.json (bars at 120 BPM); names come from film/names.json; the terminal shows real sentences
and their captured output from film/terminal/content.json; the LED bars play the score's own spectrum.
Clips are not played here yet: their slots hold the last picture, and film/assemble.py lays the clips in afterwards.
"""
import argparse
import html
import json
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "bar"))
sys.path.insert(0, str(HERE.parent / "lib"))
import pointer as pointermod  # noqa: E402
import sheet as sheetmod  # noqa: E402
import rig as rigmod  # noqa: E402
import take  # noqa: E402
from showoff import env, reel, stage as stagemod  # noqa: E402

W, H, SCALE = take.W, take.H, take.SCALE
BAR = 2.0
STRETCH, K = 1.25, 3.5
CENTER_AT = 0.20668 * STRETCH            # s into a wipe at which the front crosses the middle of the frame
WIPE_S = 0.96 * STRETCH
FADE_MS = 620                            # formation-clock ms over which a frozen leaving deck dissolves under the wipe
LEAD = 0.35                              # s before its cue at which a resting deck stage wakes
# Each deck's own cursor look. Rainbow and Brimstone are the installed themes; the others are built for the show from
# Fit's own renderer (fit/cursors/render_looks.py build --look ...) into the directory given as --cursors.
CURSORS = {"hellfire": "HyprBro-Brimstone", "hackerman": "Film-hackerman", "hyperborea": "Film-hyperborea",
           "vaporwave": "Film-vaporwave", "business": "Film-business"}
LW, LH = take.LW, take.LH                # the deck stage in logical px
VINPUT = env.ROOT / "bouncer" / "build" / "test" / "vinput"     # the lock screen's own test pointer and keyboard



LOOK_THEMES = {"rainbow": "HyprBro-Rainbow", "brimstone": "HyprBro-Brimstone", "phosphor": "HyprBro-Phosphor",
               "ice": "HyprBro-Ice", "chrome": "HyprBro-Chrome", "neon": "HyprBro-Neon", "pink": "HyprBro-Pink"}


def cursor_theme(deck: str, built: Path | None) -> str:
    """The deck's own cursor look as a theme name: one built for the film (--cursors DIR/Film-<deck>), else the theme
    Fit installed for that look on this machine (read only), else the house Rainbow. Fit's "deck" look is drawn in
    the colors of the deck being ridden, so its installed theme is only right for that one deck: not used here."""
    film = CURSORS.get(deck, "")
    if film.startswith("Film-") and built and (built / film).is_dir():
        return film
    try:
        import mouse  # noqa: E402  (fluid/lib, on sys.path once take.mouse_conf has run; else resolved below)
    except ImportError:
        sys.path.insert(0, str(env.ROOT / "fluid" / "lib"))
        import mouse  # noqa: E402
    look = ((mouse.named_deck(deck).get("cursor") or {}).get("look") or "rainbow")
    want = LOOK_THEMES.get(look, "")
    dirs = [env.xdg("XDG_DATA_HOME", ".local/share") / "icons", env.home() / ".icons", Path("/usr/share/icons")]
    if built:
        dirs.insert(0, built)
    if want and any((d / want / "cursors").is_dir() for d in dirs):
        return want
    return "HyprBro-Rainbow"


def stagehand() -> Path | None:
    """Show Off's own pointer for its own stages (showoff/tools/stagehand.c): installed, or where HYPRBRO_SHOWOFF_STAGEHAND says."""
    v = os.environ.get("HYPRBRO_SHOWOFF_STAGEHAND", "")
    for f in ((Path(v),) if v.startswith("/") else ()) + (env.lib_dir() / "showoff" / "stagehand",):
        if f.is_file():
            return f
    return None


FILM_CLOCK = 1796487600                  # Saturday 4:20 PM (UTC): what a lock screen's clock reads, as the bar's does
CURSOR_SIZE = 72                         # logical px: larger than the desktop's 48 so the cursor reads in a film
LIVE_LEAD = 7.0                          # s from the stage being up to film time 0 in the live show
START_AHEAD = 24.0                       # the live show starts a deck stage this long before its first cue (10 to 14 s to come up)
RETIRE_GAP = 40.0                        # ...and stops it after a cue when its next one is further off than this
PLAYER = (64, 76, 440, 440)              # the player and the terminal, logical px on the 1280x720 stage
TERMINAL = (524, 76, 692, 440)


def glitched(word: str, seed: int = 7, depth: int = 9) -> str:
    """A word buried in combining marks until it cannot be read: Zalgo's own way of writing."""
    import random
    r = random.Random(seed)
    marks = [chr(c) for c in list(range(0x0300, 0x0370)) + list(range(0x1AB0, 0x1ABE)) + list(range(0x20D0, 0x20F0))]
    return "".join(ch + "".join(r.choice(marks) for _ in range(depth + r.randrange(6))) for ch in word)


def mem_available_mb() -> int:
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemAvailable:"):
                return int(line.split()[1]) // 1024
    except OSError:
        pass
    return 0


def bar_t(bar: float) -> float:
    return (bar - 1) * BAR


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
            key = (s.get("fg", ""), s.get("bg", ""), bool(s.get("bold")), bool(s.get("dim")))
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
            rows += [line(l) for l in e.get("output_spans", [])]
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


LOCK_LEAD = 4.0                    # the lock screen goes up this long before its shot (its own arrival is not the shot)
KNOB = ((413.0, 658.0), (922.0, 658.0))        # the slider's knob at rest and at the end of its track, logical px
LOCK_WAIT = (1010.0, 560.0)        # where the pointer waits on the lock screen
LOCK_GLIDE = 1.0                   # seconds from there to the knob, arriving just before the drag
HAND_PRE = 0.3                     # a virtual hand is started this long before its first move
VIN_START = 0.14                   # the virtual pointer tool's own start-up (it sleeps 100 ms after connecting)


def hand_acts(wait_ms: float, start: tuple, grab: tuple, glide_ms: float, path: list) -> list[str]:
    """The lock screen's test pointer (vinput) as one hand: wait, glide from `start` to `grab`, press, follow `path`
    ([(x, y, ms), ...], logical px), let go. A real pointer device on the stage: what it presses is really pressed."""
    ease = lambda u: u * u * (3 - 2 * u)  # noqa: E731
    acts = ["sleep:%d" % max(0, int(wait_ms))]
    n = max(1, int(glide_ms / 12))
    for i in range(1, n + 1):
        k = ease(i / n)
        acts += ["move:%.5f,%.5f" % ((start[0] + (grab[0] - start[0]) * k) / LW, (start[1] + (grab[1] - start[1]) * k) / LH), "sleep:11"]
    acts += ["sleep:100", "down", "sleep:20"]
    x0, y0 = grab
    for x1, y1, ms in path:
        n = max(1, int(ms / 12))
        for i in range(1, n + 1):
            k = 0.5 * ease(i / n) + 0.5 * (i / n)
            acts += ["move:%.5f,%.5f" % ((x0 + (x1 - x0) * k) / LW, (y0 + (y1 - y0) * k) / LH), "sleep:11"]
        x0, y0 = x1, y1
    return acts + ["sleep:60", "up"]


class Deck:
    """One deck's stage on the outer stage, with its scene, its mouse effect and its bar."""

    def __init__(self, show: "Show", name: str):
        self.show, self.name = show, name
        a = show.a
        self.card = reel.deck_card(name)
        meta = show.names.get(name, {})
        theme = cursor_theme(name, a.cursors)
        st = show.rig.stage(f"deck-{name}", parent=show.outer, size=show.deck_size, scale=show.deck_scale, log=show.say,
                            extra={"HYPRBRO_OUTLINE_FRONT": "on", "XCURSOR_THEME": theme, "XCURSOR_SIZE": str(show.cursor_size),
                                   "KICKFLIP_TEST": "1"})      # the cube's own swipe simulation: three fingers, no touchpad
        self.st = st
        reel.write_assets({"decks": {name: self.card}, "motion": "full"}, st.run_dir)
        rigmod.install_cursor(st, a.cursors if theme.startswith("Film-") else a.icons, theme)   # (the film rig's sealed homes)
        conf = st.home / "config" / "cursor-fluid"
        conf.mkdir(parents=True, exist_ok=True)
        for f in conf.glob("config*"):
            f.unlink()
        (conf / "config").write_text(take.mouse_conf(name))
        st.start()
        cues = [c for c in show.shots.get("cues", []) if c.get("deck") == name]
        self.cube = any(c.get("do") in ("workspace", "swipe") for c in cues)
        burn = next((c for c in cues if c.get("do") == "burn"), None)       # {"do": "burn", "fx": "burn"|"shatter", ...}
        typed = next((c for c in cues if c.get("do") == "type"), None)
        self.lock = next((c for c in cues if c.get("do") == "lock"), None)
        self.drags = [c for c in cues if c.get("do") == "dragwin"]      # a window taken by the pointer and thrown about
        want = (("kickflip",) if self.cube else ()) + (("drip",) if burn else ())
        if want:                                 # before the deck: loading a plugin re-reads the stage's config
            st.load_plugins(want)
            show.say(f"{name} plugins: {st.plugins}")
        # The mouse effects are a daemon (cursor-fluid) and a compositor plugin (Outline) that must come from the same
        # sources: --fx names a directory with matched builds (fx/outline/hypr-outline.so, fx/fluid/cursor-fluid).
        fx = a.fx if a.fx else None
        if fx:
            outline_so, self.fluid_bin = fx / "outline" / "hypr-outline.so", fx / "fluid" / "cursor-fluid"
        else:                                    # the installed pair, else the checkout's builds
            try:
                commit = json.loads(st.ctl("-j", "version")).get("commit", "")
            except (ValueError, OSError):
                commit = ""
            outline_so = stagemod.plugin_build("outline", commit)[0] or env.ROOT / "outline" / "build" / "hypr-outline.so"
            self.fluid_bin = env.lib_dir() / "fluid" / "cursor-fluid"
            if not self.fluid_bin.is_file():
                self.fluid_bin = env.ROOT / "fluid" / "cursor-fluid"
        show.say(f"{name} outline: " + st.ctl("plugin", "load", str(outline_so))[:60])
        st.eval(f'dofile({stagemod.lua_str(self.card["fragment"])})')
        st.eval('hl.config({ cursor = { inactive_timeout = 0, hide_on_key_press = false, no_warps = true, no_hardware_cursors = 1 } })')
        if burn and st.has("drip"):
            fx = burn.get("fx", "burn")
            st.eval('hl.config({ plugin = { drip = { enabled = true, open = "none", close = "none", per_app = [==[%s]==], '
                    'glitch_opt_in = false, quality = 1.0, fire = "%s", palette = "%s" } } })'
                    % (("title:-%s$ => close=%s ; " % (fx, fx) if fx != "burn" else "") + reel.per_app_rules(),
                       self.card.get("fire", "inferno"), " ".join(self.card["palette"].get("rainbow") or [])))
            st.eval('if hl.get_config("plugin.drip.sound") ~= nil then hl.config({ plugin = { drip = { sound = false } } }) end')
        if burn and st.has("drip") and os.environ.get("HYPRBRO_SHOWOFF_NO_WARM") != "1":
            # play this deck's window effects once now, out of sight, so their shaders are built before the show needs them
            fxn = burn.get("fx", "burn")
            for title in [f"bro-showoff-term-none-{fxn}"] + (["bro-showoff-term-portal-none"] if burn.get("reopen_bar") else []):
                st.spawn(["qs", "-p", str(env.COMP_DIR / "ui" / "warm.qml")], log_name="warm.log", extra_env={"FILM_WARM_TITLE": title})
        for kind, (x, y, w, h) in (("tunes", PLAYER), ("term-(none|portal)", TERMINAL)):
            st.eval('hl.window_rule({ name = "film-%s", match = { title = "^bro-showoff-%s-.*$" }, float = true, '
                    'size = { "%d", "%d" }, move = { "%d", "%d" } })' % (kind.split("-")[0], kind, w, h, x, y))
        if self.cube and st.has("kickflip"):
            pal = self.card["palette"]
            for kind, ws in (("pics", 2), ("term-face", 3)):
                st.eval('hl.window_rule({ name = "film-%s", match = { title = "^bro-showoff-%s-.*$" }, float = true, '
                        'workspace = "%d silent", size = { "960", "500" }, move = { "160", "76" } })' % (kind, kind, ws))
            st.eval('hl.gesture({ fingers = 3, direction = "horizontal", action = "workspace" })')   # as BrOS binds it
            st.eval('hl.config({ plugin = { kickflip = { enabled = true, faces = "live", spin_speed = 0.65, '
                    'palette = "%s", accent = "%s", accent2 = "%s", bg = "%s", backdrop = "%s" } } })'
                    % (" ".join(pal.get("rainbow") or []), pal.get("accent", ""), pal.get("accent2", ""), pal.get("bg", ""), self.card.get("backdrop", "starfield")))
            st.eval('if hl.get_config("plugin.kickflip.walls") ~= nil then hl.config({ plugin = { kickflip = { walls = true, wrap = true, '
                    'wallpapers = [==[%s]==] } } }) end' % ";".join(self.card.get("walls") or []))
        if self.drags:                               # BrOS binds this to SUPER + drag; the stage has no keyboard to hold
            st.eval('hl.bind("mouse:272", hl.dsp.window.drag())')
        st.ctl("setcursor", theme, str(show.cursor_size))
        x0, y0 = take.pointer(-10)
        st.dispatch(f"hl.dsp.cursor.move({{ x = {x0:.1f}, y = {y0:.1f} }})")
        self.addr = ""
        for _ in range(80):
            for c in show.outer.clients():
                if c.get("pid") == st.proc.pid:
                    self.addr = c["address"]
            if self.addr:
                break
            time.sleep(0.1)
        if not self.addr:
            raise SystemExit(f"{name}: the deck stage did not map on the outer stage")
        self.bar = None
        if not a.no_bar:
            import bar as barmod
            self.bar = barmod.start_bar(st, name, st.run_dir / "bar", wallpaper=False, viz=True, speed=a.toast_speed,
                                        clock=show.bar_clock, log=show.say)
        pal = self.card["palette"]
        track = meta.get("track", "")
        if meta.get("track_glitch"):
            track = track.replace(meta["track_glitch"], glitched(meta["track_glitch"]))
        scene = {"deck": self.card, "title": meta.get("title", self.card.get("title", name)), "track": track,
                 "pages": terminal_pages(show.content.get(name, []), pal.get("accent", "#38d9de"), pal.get("surface", "#161a22")),
                 "page_seconds": 4 * BAR, "cube": bool(self.cube and st.has("kickflip"))}
        if burn and st.has("drip"):
            scene["burn"] = {"close": bar_t(burn["bar"]), "open": bar_t(burn.get("reopen_bar", 9999)), "fx": burn.get("fx", "burn")}
        if typed:                                    # one sentence typed live, in the real highlighter's colors
            entry = next((e for es in [show.content.get(name, [])] + list(show.content.values()) for e in es if e["say"] == typed["say"]), None)
            if entry:
                scene["typed"] = {"at": bar_t(typed["bar"]), "cps": typed.get("cps", 14), "spans": entry["typed_spans"],
                                  "accent": pal.get("accent", "#38d9de")}
                scene["pages"] = terminal_pages([e for e in show.content.get(name, []) if e["say"] != typed["say"]],
                                                pal.get("accent", "#38d9de"), pal.get("surface", "#161a22"), max_lines=18)
        scene["swipes"] = [{"at": bar_t(c["bar"]), "ms": c["ms"], "left": c.get("left", True)} for c in cues if c.get("do") == "swipe"]
        (st.run_dir / "scene.json").write_text(json.dumps(scene))
        st.spawn(["qs", "-p", str(env.COMP_DIR / "ui" / "film.qml")], log_name="ui.log", extra_env={
            "FILM_T0_FILE": str(show.clock_file), "FILM_SCENE": str(st.run_dir / "scene.json"),
            "FILM_SPECTRUM": str(show.spectrum), "HYPRBRO_ROOT": str(env.ROOT), "SHOWOFF_MOTION": "full"})
        import mouse  # noqa: E402  (on sys.path since take.mouse_conf)
        resolved = mouse.named_deck(name)
        (st.run_dir / "deck.json").write_text(json.dumps(resolved))      # what the lock screen reads its look from
        self.effect = mouse.current(mouse.catalog(), {}, resolved)[0]
        if self.effect == "plasma" and (resolved.get("plasma") or {}).get("enabled") is False:
            self.effect = "none"                     # the deck ships with nothing following the mouse (Business)
        if self.effect != "none":
            st.spawn([str(self.fluid_bin)], log_name="fluid.log")
        if (resolved.get("live") or {}).get("wallpaper") == "rain":      # the deck's own moving wallpaper (Rain)
            rain = env.lib_dir() / "rain"                      # as installed, else the checkout's build
            if not (rain / "rain").is_file():
                rain = env.ROOT / "rain" / "build"
            if (rain / "rain").is_file() and (rain / "atlas.bin").is_file():
                st.spawn([str(rain / "rain"), str(rain / "atlas.bin"), "WAYLAND-1", str(show.deck_scale),
                          pal.get("accent", "#00ff53").lstrip("#"), pal.get("bg", "#020a04").lstrip("#"), "c9ffd9"], log_name="rain.log")
        self.awake = True
        roul = next((x for x in show.shots["sections"] if x["id"] == "roulette"), None)
        self.roulette = (bar_t(roul["bar"]), bar_t(roul["bar"] + roul["bars"])) if roul else (1e9, 1e9)
        # this deck's desk shots outside the roulette, in show order: (start, end) film seconds
        self.desk_shots = [(bar_t(x["bar"]), bar_t(x["bar"] + x["bars"])) for x in show.shots["shots"]
                           if x["kind"] == "desk" and x.get("deck") == name and not x.get("locked") and not self.roulette[0] <= bar_t(x["bar"]) < self.roulette[1]]
        self.rainbow = [c.lstrip("#") for c in (pal.get("rainbow") or [])][:8]
        self.ready = False                       # set by whoever started it, once it has settled

    def stop(self) -> None:
        """The live show retires a deck whose cues are over: its bar, its clients and its compositor exit."""
        self.ready = False
        try:
            if self.bar:
                self.bar.stop()
        finally:
            self.st.stop()
            if self.st in self.show.rig.stages:
                self.show.rig.stages.remove(self.st)

    def pointer_at(self, t: float) -> tuple[float, float] | None:
        """Where the scripted pointer is at film second t, or None while a virtual hand has it."""
        lp = self.lock_pointer(t)
        if lp:
            return None if lp[0] < 0 else lp
        for c in self.drags:
            t0 = bar_t(c["bar"]) - c.get("glide_ms", 500) / 1000.0 - HAND_PRE
            if t0 <= t < bar_t(c["bar"]) + sum(p[2] for p in c["path"]) / 1000.0 + 0.45:
                return None
        if self.roulette[0] - 1.0 <= t < self.roulette[1]:
            return pointermod.pointer(self.name, 0, 0.0, t - self.roulette[0] + 1.0)
        # the latest of its desk shots to have begun (a moment early: it wakes before its cue)
        i = max((k for k, (a0, _) in enumerate(self.desk_shots) if a0 - 1.0 <= t), default=0)
        after_lock = self.lock and i == 0 and self.desk_shots and self.desk_shots[0][0] >= bar_t(self.lock["bar"])
        return pointermod.pointer(self.name, i, t - self.desk_shots[i][0] if self.desk_shots else 0.0,
                                  start=self.lock_leaves() if after_lock else None)

    def lock_leaves(self) -> tuple[float, float]:
        """Where the locked shot leaves the pointer for the shot after it."""
        tos = [x for x in (self.lock or {}).get("after", []) if x[0] == "to"]
        return (float(tos[-1][2]), float(tos[-1][3])) if tos else KNOB[1]

    def lock_pointer(self, t: float) -> tuple[float, float] | None:
        """The pointer around this deck's lock shot, or None when the script (or the drag itself) has it.
        It waits off to one side, comes to the knob, and after the drag stays where the knob was let go."""
        c = self.lock
        if not c:
            return None
        at, drag = bar_t(c["bar"]), bar_t(c["drag_bar"])
        done = drag + c.get("drag_ms", 600) / 1000.0
        end = bar_t(c.get("end_bar", c["until_bar"]))
        if t < at - LOCK_LEAD or t >= end:
            return None
        if t >= bar_t(c["until_bar"]):                # unlocked, still in the shot: what the pointer does next
            return pointermod.run([tuple(x) for x in c.get("after", [])] + [("rest", 99)], t - bar_t(c["until_bar"]), KNOB[1])
        if drag - LOCK_GLIDE - HAND_PRE <= t < done + 0.3:
            return (-1.0, -1.0)                      # the virtual pointer has it (the glide to the knob, the drag): hands off
        return KNOB[1] if t >= done else LOCK_WAIT

    def rest(self, on: bool) -> None:
        """Resting: on a workspace nobody sees. No frame callbacks reach the stage, so nothing in it draws."""
        if self.awake == (not on):
            return
        self.show.outer.dispatch('hl.dsp.window.move({ window = "address:%s", workspace = "%d", follow = false })'
                                 % (self.addr, 2 if on else 1))
        self.awake = not on
        self.show.phase("rest" if on else "wake", self.name)


class Show:
    def __init__(self, a):
        self.a = a
        self.out = a.out.resolve()
        shutil.rmtree(self.out, ignore_errors=True)
        self.out.mkdir(parents=True)
        self._log = open(self.out / "show.log", "w")
        off = {k: False for k in (getattr(a, "no", "") or "").split(",") if k}
        self.shots = sheetmod.load(off)          # the beat sheet with Little Bro's switches applied (film/sheet.py)
        self.names = {d["id"]: d for d in json.loads((HERE / "names.json").read_text())["decks"]}
        self.content = json.loads((HERE / "terminal" / "content.json").read_text())
        alt = a.score / ("spectrum" + sheetmod.score_name(self.shots)[5:] + ".json")     # the show's files: one per length
        self.spectrum = (alt if alt.is_file() else a.score / "spectrum.json").resolve()
        self.clock_file = self.out / "clock"
        self.clock_file.write_text("0")
        self.phases: list = []
        self.decks: dict[str, Deck] = {}
        self.t0 = 0.0
        self.shown = ""                          # the deck on show ("" = nothing yet, "clip" = the clip player)
        self.want = ""                           # what should be on show now (a deck that is late is cut to when it is up)
        self.ended = threading.Event()           # the live show: a key, lost focus, a signal
        self.deck_size, self.deck_scale = (W, H), SCALE
        self.cursor_size = CURSOR_SIZE           # the film's liberties; the live show uses the product's own values
        self.bar_clock = "SAT 4:20 PM"
        self.clips_addr = ""
        self.ui_addr = ""
        self.late: list = []
        self.first_cue: dict = {}
        self.peak_mb = 0

    def say(self, msg: str) -> None:
        self._log.write(f"{time.monotonic():.2f} {msg}\n")
        self._log.flush()

    def phase(self, what: str, who: str) -> None:
        self.phases.append((round(time.clock_gettime(time.CLOCK_MONOTONIC) * 1000, 1), round(time.time() - self.t0, 3) if self.t0 else None, what, who))

    def mix(self, *args: str) -> str:
        return self.outer.ctl("showoffmix", *args).strip()

    # ------------------------------------------------------------------------------------------ the timeline
    def events(self, first: float, last: float) -> list[tuple[float, str, tuple]]:
        """(film time, what, args) for the shots that overlap [first, last) film seconds."""
        ev: list[tuple[float, str, tuple]] = []
        prev = None
        for s in self.shots["shots"]:
            t, end = bar_t(s["bar"]), bar_t(s["bar"] + s["bars"])
            if end <= first or t >= last:
                prev = s
                continue
            live = lambda x: bool(x) and self.is_live(x)  # noqa: E731
            if s["kind"] == "ui":                            # drawn by the show's own UI (the cold open)
                ev.append((t, "ui", (s["ui"],)))
                prev = s
                continue
            deck = s.get("deck") if live(s) else None
            leaving = prev.get("deck") if live(prev) else None
            from_clip = self.a.lazy and prev is not None and not leaving
            if deck and deck == leaving:
                pass                                         # the same deck carries on
            elif deck and s["in"] == "prism" and (leaving or from_clip) and t > first:
                start = t - CENTER_AT
                ev.append((start - LEAD, "wake", (deck,)))
                ev.append((start - 0.25, "wipe", (deck, start)))
                if leaving:
                    ev.append((start if not self.a.both_live else start + WIPE_S + 0.15, "rest", (leaving,)))
            elif deck:                                       # a cut, or a wipe out of a clip (laid in afterwards)
                at = t - CENTER_AT if s["in"] == "prism" and t > first else t
                ev.append((at - LEAD, "wake", (deck,)))
                ev.append((at, "show", (deck,)))
                if leaving:
                    ev.append((at + 0.05, "rest", (leaving,)))
            elif leaving:                                    # a clip slot: the deck that was on show rests
                if self.a.lazy:
                    ev.append((t, "clip", ()))
                ev.append((t + 0.05, "rest", (leaving,)))
            elif self.a.lazy and (prev is None or t <= first or prev["kind"] == "ui"):
                ev.append((t, "clip", ()))                   # the show opens on a clip, or a clip follows the cold open
            prev = s
        for c in self.shots.get("cues", []):
            t = bar_t(c["bar"])
            host = next((x for x in self.shots["shots"] if x["bar"] <= c["bar"] < x["bar"] + x["bars"]), None)
            if not (host and self.is_live(host)):
                continue                                     # its shot is a clip in this run: the cue is in the clip
            if c["do"] == "lock":                            # the lock goes up early; the drag and the password are the shot
                if first <= t < last:
                    ev.append((t - LOCK_LEAD, "wake", (c["deck"],)))
                    ev.append((t - LOCK_LEAD + 0.5, "lock", (c,)))
                    ev.append((bar_t(c["drag_bar"]) - LOCK_GLIDE - HAND_PRE, "drag", (c,)))
                    ev.append((bar_t(c["type_bar"]) - 0.1, "password", (c,)))
            elif c["do"] == "dragwin":
                if first <= t < last:
                    ev.append((t - c.get("glide_ms", 500) / 1000.0 - HAND_PRE, "dragwin", (c,)))
            elif first <= t < last:
                ev.append((t, c["do"], (c,)))
        return sorted(ev, key=lambda e: e[0])

    def do(self, what: str, args: tuple) -> None:
        d = self.decks.get(args[0]) if args and isinstance(args[0], str) else None
        if d is not None and not d.ready:
            d = None
        if what == "wake":
            if d:
                d.rest(False)
        elif what == "rest":
            if d and self.shown != d.name:           # never put away the picture that is still on show
                d.rest(True)
        elif what == "ui":
            self.want = "ui"
            if self.ui_addr:
                self.say("show ui: " + self.mix("show", self.ui_addr))
                self.shown = "ui"
                self.phase("show", "ui")
        elif what == "clip":
            self.want = "clip"
            if self.clips_addr:
                self.say("show clips: " + self.mix("show", self.clips_addr))
                self.shown = "clip"
                self.phase("show", "clip")
        elif what in ("show", "wipe") and d is None:     # its stage is not up: the picture stays, and cuts over when it is
            self.want = args[0]
            self.late.append((round(time.time() - self.t0, 2), what, args[0]))
            self.say(f"LATE {what} {args[0]}: its stage is not up; holding the picture")
        elif what == "show":
            self.want = d.name
            self.say(f"show {d.name}: " + self.mix("show", d.addr))
            self.shown = d.name
            self.phase("show", d.name)
        elif what == "wipe":
            self.want = d.name
            if not d.awake:
                d.rest(False)
            start = max(self.t0 + args[1], time.time() + 0.05)
            fade = [] if self.a.both_live else [f"fade={FADE_MS}"]
            self.say(f"wipe to {d.name}: " + self.mix("wipe", d.addr, f"{start * 1000:.1f}", str(STRETCH), str(K), *fade, *d.rainbow))
            self.shown = d.name
            self.phase("wipe", d.name)
        elif what == "workspace":
            c = args[0]
            d = self.decks.get(c["deck"])
            if d:
                d.st.dispatch('hl.dsp.focus({ workspace = "%d" })' % c["ws"])
        elif what == "swipe":                            # three fingers across the touchpad, through the cube's own gesture path
            c = args[0]
            d = self.decks.get(c["deck"])
            if d and d.st.has("kickflip"):
                seg = "%s%d:%d:%d" % ("m" if c.get("left", True) else "", c.get("dx", 220), c["ms"], c.get("hold", 40))
                self.say("swipe: " + d.st.ctl("kickflip", "test", "swipe", "3", seg).strip()[:60])
        elif what == "lock":                             # the deck's own lock screen, locking its own stage and nothing else
            c = args[0]
            d = self.decks.get(c["deck"])
            lock_bin = env.ROOT / "bouncer" / "build" / "bouncer-test"      # the test build: a fixed password, never PAM
            if d and lock_bin.is_file() and VINPUT.is_file():
                ours = {st.proc.pid for st in self.rig.stages if st.proc}
                others = [p for p in subprocess.run(["pgrep", "-x", "Hyprland"], capture_output=True, text=True).stdout.split()
                          if int(p) not in ours]
                meta = self.names.get(d.name, {})
                e = {"BOUNCER_TEST_ALLOW": "1", "BOUNCER_TEST_FORBID_PID": ",".join(others),
                     "BOUNCER_RUNTIME_DIR": str(d.st.run_dir / "lock"), "HYPRBRO_STATE": str(d.st.run_dir / "lock-state"),
                     "HYPRBRO_DECK": str(d.st.run_dir / "deck.json"), "BOUNCER_MAIN_OUTPUT": "WAYLAND-1",
                     "BOUNCER_TEST_MEDIA": "%s|BrOS|" % meta.get("track", ""), "BOUNCER_TEST_BATTERY": "87 charging",
                     "BOUNCER_TEST_NOTIFS": "3", "TZ": "UTC", "BOUNCER_DEBUG": "1"}
                if self.a.fixclock and self.a.fixclock.is_file():
                    e.update({"LD_PRELOAD": str(self.a.fixclock.resolve()), "FILM_CLOCK": str(FILM_CLOCK)})
                for sub in ("lock", "lock-state"):
                    (d.st.run_dir / sub).mkdir(exist_ok=True)
                # a pointer device on the stage's seat before the lock screen looks for one (a stage has no mouse of its own)
                d.st.spawn([str(VINPUT), "--output", "WAYLAND-1", "sleep:900000"], extra_env={"BOUNCER_TEST_ALLOW": "1"}, log_name="vinput.log")
                time.sleep(0.25)
                toml = d.st.run_dir / "lock.toml"            # the cue's own choices, as the user's bouncer.toml would make them
                toml.write_text("".join("[%s]\n%s\n" % (sec, "".join("%s = %s\n" % (k, json.dumps(v)) for k, v in kv.items()))
                                        for sec, kv in (c.get("config") or {}).items()))
                e["BOUNCER_CONFIG"] = str(toml)
                d.st.spawn([str(lock_bin), "lock"], extra_env=e, log_name="lock.log")
                self.phase("lock", d.name)
            else:
                self.say("lock: no test build of the lock screen here (bouncer/build/bouncer-test, build/test/vinput)")
        elif what in ("drag", "password"):
            c = args[0]
            d = self.decks.get(c["deck"])
            if d and VINPUT.is_file():
                if what == "drag":                       # one hand: across to the knob, take it, slide it, let go
                    late = time.time() - self.t0 - (bar_t(c["drag_bar"]) - LOCK_GLIDE - HAND_PRE)
                    acts = hand_acts((HAND_PRE - VIN_START - late) * 1000, LOCK_WAIT, KNOB[0], (LOCK_GLIDE - 0.12) * 1000,
                                     [(*KNOB[1], c.get("drag_ms", 600))])
                else:                                    # the test build's password, a key at a time, then Return on its cue
                    gap = int(1000 / c.get("cps", 14))
                    acts = [x for ch in "hunter2" for x in (f"type:{ch}", f"sleep:{gap}")]
                    typed_s = 0.1 + 7 * (gap + 20) / 1000.0
                    acts += ["sleep:%d" % max(0, int((bar_t(c["enter_bar"]) - bar_t(c["type_bar"]) - typed_s) * 1000)), "key:Return"]
                d.st.spawn([str(VINPUT), "--output", "WAYLAND-1", *acts], extra_env={"BOUNCER_TEST_ALLOW": "1"}, log_name="vinput.log")
                self.phase(what, d.name)
        elif what == "dragwin":                          # the pointer takes a window and throws it about: it jiggles
            c = args[0]
            d = self.decks.get(c["deck"])
            hand = stagehand()
            if d and hand:
                glide = c.get("glide_ms", 500)
                t_start = bar_t(c["bar"]) - glide / 1000.0 - HAND_PRE
                start = d.pointer_at(t_start - 0.02) or tuple(c["from"])
                late = time.time() - self.t0 - t_start
                acts = hand_acts((HAND_PRE - VIN_START - late) * 1000, start, tuple(c["from"]), glide - 120, [tuple(p) for p in c["path"]])
                d.st.spawn([str(hand), str(Path(d.st.runtime) / d.st.wl), "--output", "WAYLAND-1", *acts], log_name="stagehand.log")
            elif d:
                self.say("dragwin: no stagehand here (make -C showoff tools); the window stays where it is")
                self.phase(what, d.name)
        elif what == "toast":
            c = args[0]
            d = self.decks.get(c["deck"])
            if d and d.bar:
                d.bar.notify(c.get("app", "Messages"), c["title"], c.get("body", ""), timeout_ms=int(c.get("seconds", 5.0) * 1000))

    # ------------------------------------------------------------------------------------------ what is live
    def is_live(self, shot: dict) -> bool:
        """Does this shot run on a deck stage in this run (or is it a clip, or played from a clip of itself)?"""
        if shot["kind"] != "desk":
            return False
        if self.a.shoot_clips:
            return True
        if shot.get("as_clip"):
            return False
        return not (self.a.lazy and self.section_clip(shot))

    def section_clip(self, shot: dict) -> str:
        """The live show plays some sections from one clip (the roulette: six stages at once is more than it keeps up)."""
        for sec in self.shots["sections"]:
            if sec.get("as_clip") and sec["bar"] <= shot["bar"] < sec["bar"] + sec["bars"]:
                return sec["as_clip"]
        return ""

    def playlist(self, first: float, last: float) -> list[dict]:
        """The clip player's entries for [first, last): every clip slot, on the film clock."""
        out: list[dict] = []
        shots = self.shots["shots"]
        for i, s in enumerate(shots):
            t, end = bar_t(s["bar"]), bar_t(s["bar"] + s["bars"])
            if end <= first or t >= last or self.is_live(s) or s["kind"] == "ui":
                continue
            sec = self.section_clip(s) if s["kind"] == "desk" and not s.get("as_clip") else ""
            name = sec or s.get("as_clip") or s.get("clip")
            frm = float(s.get("clip_from", 0.0))
            if sec:                                          # one clip across the section's shots
                start = next(bar_t(x["bar"]) for x in self.shots["sections"] if x.get("as_clip") == sec)
                frm = t - start
            f = self.a.clips / f"{name}.mp4"
            if not f.is_file():
                self.say(f"clip {name} is not here: its slot holds the picture before it")
                continue
            nxt = shots[i + 1] if i + 1 < len(shots) else None   # (a clip before a live deck holds its last frame)
            hold = bool(nxt is None or self.is_live(nxt))
            pe = out[-1] if out else None
            if pe and pe["file"] == str(f.resolve()) and abs(pe["at"] + pe["seconds"] - t) < 1e-3 \
                    and abs(pe["from"] + pe["seconds"] - frm) < 1e-3:           # the same clip carrying on: one entry
                pe["seconds"] = round(pe["seconds"] + end - t, 4)
                pe["hold"] = hold
                continue
            out.append({"file": str(f.resolve()), "at": round(t, 4), "from": round(frm, 4), "seconds": round(end - t, 4),
                        "hold": hold})
        return out

    def stage_tasks(self, first: float, last: float) -> list[tuple[float, str, str]]:
        """(film time, "start"|"stop", deck) for the live show: a stage comes up START_AHEAD before its cues and is
        retired after them when its next cue is more than RETIRE_GAP away."""
        spans: dict[str, list[list[float]]] = {}
        for s in self.shots["shots"]:
            t, end = bar_t(s["bar"]), bar_t(s["bar"] + s["bars"])
            if end <= first or t >= last or not self.is_live(s):
                continue
            sp = spans.setdefault(s["deck"], [])
            lead = LOCK_LEAD + 1.0 if s.get("locked") else 0.0
            if sp and t - lead - sp[-1][1] < RETIRE_GAP:
                sp[-1][1] = end
            else:
                sp.append([t - lead, end])
        tasks = []
        self.first_cue = {name: sp[0][0] for name, sp in spans.items()}
        for name, sp in spans.items():
            for a0, a1 in sp:
                tasks.append((a0 - START_AHEAD, "start", name))
                tasks.append((a1 + WIPE_S + 1.0, "stop", name))
        return sorted(tasks)

    def start_deck(self, name: str) -> None:
        t = time.monotonic()
        if os.environ.get("HYPRBRO_SHOWOFF_NO_DECKS") == "1":        # tests: the show when no stage will start
            raise RuntimeError("no deck stages in this run (HYPRBRO_SHOWOFF_NO_DECKS)")
        if mem_available_mb() < 1800:                    # never push the machine into swapping for a demo
            self.say(f"SKIP {name}: this machine has {mem_available_mb()} MB of memory free and a deck stage wants 1800 MB "
                     f"clear, so the {name} deck is left out of this show; the picture before it holds through its part")
            return
        d = Deck(self, name)
        time.sleep(2.5)                                  # it settles awake, then rests (shorter settles were tried for
        #                                                  the opening deck: its bar was then still warming up on screen)
        d.rest(True)
        d.ready = True
        if d.bar and self.t0:
            d.bar.play_spectrum(self.spectrum, self.t0)
        self.decks[name] = d
        self.say(f"{name} ready in {time.monotonic() - t:.1f} s; memory: " + self.memory())
        if self.t0 and self.want == name and self.shown != name:     # it was wanted before it was up: cut to it now
            d.rest(False)
            time.sleep(0.25)
            self.say(f"late cut to {name}: " + self.mix("show", d.addr))
            prev, self.shown = self.shown, name
            self.phase("show", name)
            if prev in self.decks:
                self.decks[prev].rest(True)

    def stage_worker(self, tasks: list) -> None:
        for at, what, name in tasks:
            if self.ended.wait(max(0.0, self.t0 + at - time.time())):
                return
            try:
                if what == "start" and name not in self.decks:
                    self.start_deck(name)
                elif what == "stop" and name in self.decks and self.shown != name and self.want != name:
                    d = self.decks.pop(name)
                    d.stop()
                    self.say(f"{name} retired; memory: " + self.memory())
            except Exception as e:  # noqa: BLE001  a stage that will not start must not end the show
                self.say(f"stage {what} {name} failed: {e}")

    # ------------------------------------------------------------------------------------------ the run
    def start_ui(self, shot: dict) -> None:
        """A shot the show draws itself (ui/<name>.qml on the outer stage, on the film clock), put on show at once."""
        self.outer.spawn(["qs", "-p", str(env.COMP_DIR / "ui" / f"{shot['ui']}.qml")], log_name="ui-shot.log", extra_env={
            "FILM_T0": str(int(self.t0 * 1000)), "FILM_COLDOPEN_SECONDS": str(shot["bars"] * BAR), "HYPRBRO_ROOT": str(env.ROOT),
            **({"FILM_WORDMARK": str(mark)} if (mark := self.a.score / "brand" / "BrOS-wordmark-cap128.png").is_file() else {})})
        for _ in range(80):
            self.ui_addr = next((c["address"] for c in self.outer.clients() if c.get("title") == f"bro-showoff-{shot['ui']}"), "")
            if self.ui_addr:
                break
            time.sleep(0.03)
        if self.ui_addr:
            self.do("ui", (shot["ui"],))
        else:
            self.say(f"the {shot['ui']} window did not map")

    def make_rig(self):
        return rigmod.Rig(self.out)

    def make_outer(self):
        """The stage the picture is on. The film: a headless output nobody sees. (The live show: lib/showoff/live.py.)"""
        return self.rig.stage("outer", size=(W, H), scale=1.0, log=self.say, extra={"HYPRBRO_SHOWOFF_STAGE": "1"})

    def on_stage(self) -> None:
        """Once the outer stage is up (the live show places its window and starts listening for a key)."""

    def on_finish(self) -> None:
        """The last cue has played and the stages are about to go (the live show: this is the show ending well)."""

    def on_clock(self) -> None:
        """Once film time 0 is set (the live show starts the sound)."""

    def run(self) -> int:
        a = self.a
        first_bar, last_bar = (int(x) for x in a.bars.split("-")) if a.bars else (1, self.shots["bars"])
        first, last = bar_t(first_bar), bar_t(last_bar + 1)
        ev = self.events(first, last)
        need = []
        for _, what, args in ev:
            if what in ("wake", "show", "wipe") and args[0] not in need:
                need.append(args[0])
        # the deck already on show when the range starts
        opening = None
        for s in self.shots["shots"]:
            if bar_t(s["bar"]) <= first < bar_t(s["bar"] + s["bars"]) and self.is_live(s):
                opening = s["deck"]
        if opening and opening not in need:
            need.insert(0, opening)
        self.say(f"bars {first_bar}-{last_bar}: decks {need}, {len(ev)} events" + (", live" if a.lazy else ""))
        stop = threading.Event()
        rec = None
        rec_at = 0.0
        with self.make_rig() as rig:
            self.rig = rig
            self.outer = self.make_outer()
            self.outer.start()
            self.say("mixer: " + self.outer.ctl("plugin", "load", str(a.plugin.resolve()))[:120])
            answer = self.mix("status")
            if not answer or "unknown" in answer.lower():    # the plugin did not load (or is not the mixer): no picture
                raise stagemod.StageError(f"the show's mixer did not load into its stage ({(answer or 'no answer')[:80]})")
            self.outer.eval('hl.config({ general = { border_size = 0, gaps_in = 0, gaps_out = 0 }, '
                            'decoration = { rounding = 0, shadow = { enabled = false }, blur = { enabled = false } }, '
                            'animations = { enabled = false }, cursor = { inactive_timeout = 1 } })')
            for name, match in (("showoff-decks", 'class = "^aquamarine$"'), ("showoff-clips", 'title = "^bro-showoff-(clips|coldopen)$"')):
                self.outer.eval('hl.window_rule({ name = "%s", match = { %s }, float = true, '
                                'size = { "monitor_w", "monitor_h" }, move = { "0", "0" } })' % (name, match))
            self.on_stage()
            ui = next((s for s in self.shots["shots"] if s["kind"] == "ui" and bar_t(s["bar"]) <= first < bar_t(s["bar"] + s["bars"])), None)
            if a.lazy:
                # the live show: film time 0 comes first, clips carry the opening, stages come up behind them
                # LIVE_LEAD: the opening deck has only this and the intro's clips (12 s) to come up behind, and it
                # takes 13 to 16 s on a loaded laptop; the worker starts it now
                self.t0 = time.time() + (2.0 if ui else LIVE_LEAD) - (first - (1.5 if not opening else 0.0))
                self.clock_file.write_text(str(int(self.t0 * 1000)))
                if ui:                                       # the cold open: on the first frame, before anything else exists
                    self.start_ui(ui)
                lst = self.playlist(first, last)
                (self.out / "clips.json").write_text(json.dumps(lst, indent=1))
                self.outer.spawn(["qs", "-p", str(env.COMP_DIR / "ui" / "clips.qml")], log_name="clips.log", extra_env={
                    "FILM_T0": str(int(self.t0 * 1000)), "FILM_CLIPS": str(self.out / "clips.json"), "HYPRBRO_ROOT": str(env.ROOT)})
                for _ in range(60):
                    self.clips_addr = next((c["address"] for c in self.outer.clients() if c.get("title") == "bro-showoff-clips"), "")
                    if self.clips_addr:
                        break
                    time.sleep(0.05)
                self.say(f"clip player: {self.clips_addr or 'did not map'}, {len(lst)} entries")
                if self.clips_addr and not opening and not ui:
                    self.do("clip", ())
                threading.Thread(target=self.stage_worker, args=(self.stage_tasks(first, last),), daemon=True).start()
            else:
                for name in need:                            # one at a time: each settles awake, then rests
                    if mem_available_mb() < 1800:
                        raise SystemExit(f"not enough memory for the {name} stage ({mem_available_mb()} MB available)")
                    self.start_deck(name)
                self.t0 = time.time() + 2.5 - (first - (1.5 if not opening else 0.0))
                # (film time `first` arrives 2.5 s from now, after a second and a half of run-up)
                self.clock_file.write_text(str(int(self.t0 * 1000)))
                if ui:
                    self.start_ui(ui)
                for d in self.decks.values():
                    if d.bar:
                        d.bar.play_spectrum(self.spectrum, self.t0)
            self.on_clock()
            if opening and opening in self.decks:
                self.decks[opening].rest(False)
                self.do("show", (opening,))
            elif opening:
                self.want = opening

            def drive() -> None:
                while not stop.is_set():
                    t = time.time() - self.t0
                    for d in list(self.decks.values()):
                        if d.ready and d.awake:
                            xy = d.pointer_at(t)
                            if not xy:
                                continue
                            x, y = xy
                            try:
                                d.st.dispatch(f"hl.dsp.cursor.move({{ x = {x:.1f}, y = {y:.1f} }})")
                            except OSError:
                                pass
                    time.sleep(1 / 120)
            threading.Thread(target=drive, daemon=True).start()

            if a.record:
                self.ended.wait(max(0.0, self.t0 + first - 1.5 - time.time()))
                rec_at = time.time()
                rec = self.outer.spawn(["wf-recorder", "-y", "-D", "-o", self.outer_output(), "-r", "60", "-c", "h264_vaapi",
                                        "-d", "/dev/dri/renderD128", "-p", "qp=18", "-f", str(self.out / "live.mkv")], log_name="record.log")
            self.mix("dump", str(self.out / "warmup.log"))
            for t, what, args in ev:
                if t < first - 1.0:
                    continue
                if self.ended.wait(max(0.0, self.t0 + t - time.time())):
                    break
                try:
                    self.do(what, args)
                except Exception as e:  # noqa: BLE001  one failed cue must not end the show
                    self.say(f"cue {what} {args} failed: {e}")
                mb = self.resident_mb()
                self.peak_mb = max(self.peak_mb, mb)
            self.ended.wait(max(0.0, self.t0 + last + 0.5 - time.time()))
            self.on_finish()
            if rec:
                os.killpg(rec.pid, signal.SIGINT)
                rec.wait(timeout=30)
            try:
                self.say("dump: " + self.mix("dump", str(self.out / "mixer.log")))
            except OSError:
                pass
            stop.set()
            self.ended.set()
            for d in list(self.decks.values()):
                if d.bar:
                    d.bar.stop()
            time.sleep(0.05)
        (self.out / "run.json").write_text(json.dumps({
            "t0": self.t0, "first": first, "last": last, "recorded_from": rec_at - self.t0 if rec_at else None,
            "both_live": a.both_live, "lazy": a.lazy, "phases": self.phases, "decks": need, "late": self.late,
            "peak_resident_mb": self.peak_mb,
            "wipes": [t for t, what, _ in ev if what == "wipe"],
            "events": [(round(t, 3), what, [x if isinstance(x, (str, float, int)) else "cue" for x in args]) for t, what, args in ev]}, indent=1))
        self.summary({"out": str(self.out), "decks": need, "seconds": round(last - first, 1), "late": self.late,
                      "peak_resident_mb": self.peak_mb})
        return 0

    def summary(self, d: dict) -> None:
        print(json.dumps(d))

    def outer_output(self) -> str:
        return stagemod.OUTPUT

    def resident_mb(self) -> int:
        try:
            return int(self.memory().rsplit("sum ", 1)[1].split()[0])
        except (IndexError, ValueError):
            return 0

    def memory(self) -> str:
        """Resident memory of everything on the rig, per stage (MB)."""
        try:
            rows = subprocess.run(["ps", "-eo", "rss=,args="], capture_output=True, text=True, timeout=5).stdout.splitlines()
        except (OSError, subprocess.SubprocessError):
            return "?"
        total = {}
        for r in rows:
            rss, _, args = r.strip().partition(" ")
            if str(self.out) in args or "stage-deck-" in args or "stage-outer" in args:
                key = next((n for n in list(self.decks) + ["outer"] if f"deck-{n}" in args or (n == "outer" and "/outer/" in args)), "other")
                total[key] = total.get(key, 0) + int(rss) // 1024
        return json.dumps(total) + f" sum {sum(total.values())} MB"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("out", type=Path)
    ap.add_argument("--plugin", type=Path, required=True)
    ap.add_argument("--score", type=Path, required=True, help="a directory with spectrum.json (film/score.py)")
    ap.add_argument("--bars", default="", help="only this range, e.g. 7-30")
    ap.add_argument("--icons", type=Path, help="a directory holding the installed cursor themes (HyprBro-Rainbow, HyprBro-Brimstone)")
    ap.add_argument("--fx", type=Path, help="a directory with matched builds of the mouse effects (outline/hypr-outline.so, fluid/cursor-fluid)")
    ap.add_argument("--cursors", type=Path, help="a directory holding the show's built cursor themes (Film-<deck>)")
    ap.add_argument("--toast-speed", type=float, default=0.4, help="Prism formation speed (1.0 = 960 ms; the product default is 0.25)")
    ap.add_argument("--fixclock", type=Path, help="film/clips/fixclock.c built as a preload: the lock screen's clock reads the show's time")
    ap.add_argument("--record", action="store_true")
    ap.add_argument("--both-live", action="store_true", help="keep the leaving deck running through its wipe")
    ap.add_argument("--no-bar", action="store_true")
    ap.add_argument("--no", default="", help="Little Bro's pieces to leave out, comma-separated: pass,campfire,roulette")
    ap.add_argument("--lazy", action="store_true", help="the live show: clips played live (--clips DIR), stages started ahead of "
                    "their cues and retired after them, the roulette from its clip")
    ap.add_argument("--clips", type=Path, help="the directory of clips the live show plays (NAME.mp4)")
    ap.add_argument("--shoot-clips", action="store_true", help="run desk shots marked as_clip live (to shoot the clip they are played from)")
    return Show(ap.parse_args()).run()


if __name__ == "__main__":
    sys.exit(main())
