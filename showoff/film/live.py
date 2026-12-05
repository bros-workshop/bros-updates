"""The live show's core, measured: deck stages running one clock, mixed in the outer stage's own compositor.

    showoff/film/run.sh WORK python3 -I showoff/film/live.py OUTDIR --plugin hypr-showoff-mixer.so
                        --decks golden-era,hellfire --spectrum spectrum.json [--seconds 17] [--record] [--grabs]

Layout: an OUTER stage (a headless output here; the window on the monitor in a real show) holds one INNER stage
per deck, each a nested Hyprland with that deck, its mouse effect, its cursor and the same scene on the same clock.
The mixer plugin (showoff/plugin) is loaded into the outer stage only. It draws the deck on show over the monitor
and, on each bar line of the score, runs the Prism wipe to the next deck from both stages' live surface textures.

Writes OUTDIR/frames.json: intervals between frames the outer stage rendered and presented (from the plugin's own
log, inside the compositor), in and out of wipes, and how often each deck stage delivered a new frame.
"""
import argparse
import json
import os
import signal
import shutil
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "lib"))
import rig as rigmod  # noqa: E402
import take  # noqa: E402
from showoff import env, reel, stage as stagemod  # noqa: E402

W, H = take.W, take.H
CURSORS = {"hellfire": "HyprBro-Brimstone"}
STRETCH, K = 1.25, 3.5
CENTER_AT = 0.20668 * STRETCH            # s into a wipe at which the front crosses the middle (prism_wipe.front_time_for)
WIPE_S = 0.96 * STRETCH


def stats(d: list[float]) -> dict | None:
    if not d:
        return None
    s = sorted(d)

    def pct(p: float) -> float:
        return round(s[min(len(s) - 1, int(p * len(s)))], 2)
    return {"n": len(s), "mean": round(sum(s) / len(s), 2), "p50": pct(0.5), "p95": pct(0.95), "p99": pct(0.99),
            "max": round(s[-1], 2), "over_20ms": sum(1 for x in s if x > 20), "over_25ms": sum(1 for x in s if x > 25),
            "over_34ms": sum(1 for x in s if x > 34)}


def analyze(log: Path) -> dict:
    """Frame intervals from the mixer's log. kinds: s/w = a steady/wipe frame drawn, p = presented, c = a stage committed."""
    rows = [(l.split()[0], float(l.split()[1])) for l in log.read_text().splitlines() if l.strip()]
    drawn = [(k, t) for k, t in rows if k in "sw"]
    out: dict = {}
    for name, want in (("steady", "s"), ("wipe", "w")):
        out[f"drawn_{name}_ms"] = stats([t - drawn[i - 1][1] for i, (k, t) in enumerate(drawn)
                                         if i and k == want and drawn[i - 1][0] == want])
    pres = [t for k, t in rows if k == "p"]
    wipes = [t for k, t in drawn if k == "w"]
    spans = []                                   # [first, last] wipe-frame time of each wipe
    for t in wipes:
        if spans and t - spans[-1][1] < 200:
            spans[-1][1] = t
        else:
            spans.append([t, t])
    in_wipe = lambda t: any(a <= t <= b + 20 for a, b in spans)  # noqa: E731
    gaps = [(pres[i], pres[i] - pres[i - 1]) for i in range(1, len(pres))]
    out["presented_wipe_ms"] = stats([g for t, g in gaps if in_wipe(t)])
    out["presented_steady_ms"] = stats([g for t, g in gaps if not in_wipe(t)])
    out["wipes"] = [{"frames": sum(1 for t in wipes if a <= t <= b), "seconds": round((b - a) / 1000, 3)} for a, b in spans]
    full = [l.split() for l in log.read_text().splitlines() if l.strip()]
    commits: dict[int, list[float]] = {}
    for r in full:
        if r[0] == "c":
            commits.setdefault(int(float(r[2])), []).append(float(r[1]))
    # freshness: of the frames drawn during wipes, how many had a new frame from EVERY deck stage since the previous draw
    fresh = total = 0
    for i, (k, t) in enumerate(drawn):
        if i and k == "w" and drawn[i - 1][0] == "w":
            p = drawn[i - 1][1]
            total += 1
            fresh += len(commits) >= 2 and all(any(p < x <= t for x in c) for c in commits.values())
    out["wipe_frames_with_both_stages_fresh"] = f"{fresh}/{total}"
    return out


def stages(out: Path, runs: list[Path]) -> dict:
    """Each deck stage's own frames (the probe inside it), split by what was going on: on show alone, both stages awake
    (the run-up to a wipe and the wipe), and inside a wipe."""
    rows = [(l.split()[0], float(l.split()[1])) for l in (out / "mixer.log").read_text().splitlines() if l.strip()]
    wipes = [t for k, t in rows if k == "w"]
    spans: list[list[float]] = []
    for t in wipes:
        if spans and t - spans[-1][1] < 200:
            spans[-1][1] = t
        else:
            spans.append([t, t])
    phases = json.loads((out / "phases.json").read_text()) if (out / "phases.json").is_file() else []

    def awake(i: int, t: float) -> bool:
        on = True
        for at, what, who in phases:
            if who == i and at <= t:
                on = what == "wake"
        return on
    res = {}
    for i, run in enumerate(runs):
        rows = [(l.split()[0], float(l.split()[1])) for l in (run / "probe.log").read_text().splitlines() if l.strip()]
        f = [t for k, t in rows if k == "f"]
        solo, both, wipe = [], [], []
        for j in range(1, len(f)):
            t, d = f[j], f[j] - f[j - 1]
            if d > 400 or not awake(i, f[j - 1]) or not awake(i, t):
                continue
            others = any(awake(o, t) for o in range(len(runs)) if o != i)
            (both if others else solo).append(d)
            if any(a <= t <= b for a, b in spans):
                wipe.append(d)
        res[run.name] = {"on_show_alone_ms": stats(solo), "both_awake_ms": stats(both), "in_wipe_ms": stats(wipe)}
    return res


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("out", type=Path)
    ap.add_argument("--plugin", type=Path, required=True)
    ap.add_argument("--decks", default="golden-era,hellfire")
    ap.add_argument("--spectrum", type=Path, required=True)
    ap.add_argument("--seconds", type=float, default=17.0)
    ap.add_argument("--icons", type=Path)
    ap.add_argument("--record", action="store_true", help="also record the outer stage (the recorder itself costs frames)")
    ap.add_argument("--always-on", action="store_true", help="keep every deck stage rendering all the time (the costly way)")
    ap.add_argument("--freeze", action="store_true", help="rest the leaving deck the moment its wipe starts (it is wiped away as a still)")
    ap.add_argument("--lead", type=float, default=1.0, help="seconds before a wipe at which the arriving deck stage wakes")
    ap.add_argument("--plugins", default="", help="installed BrOS plugins to load into each deck stage, e.g. pacer")
    ap.add_argument("--fluid", default="", help="diagnosis: extra cursor-fluid config lines, ';' separated")
    ap.add_argument("--no-mouse", action="store_true", help="diagnosis: no mouse effect daemon on the deck stages")
    ap.add_argument("--no-ui", action="store_true", help="diagnosis: no scene on the deck stages (bare compositor and pointer)")
    ap.add_argument("--inner", default="", help="diagnosis: extra Lua for each deck stage after its deck fragment")
    ap.add_argument("--grabs", action="store_true", help="save screenshots around the first wipe (each one costs a frame or two)")
    a = ap.parse_args()
    out = a.out.resolve()
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    log = open(out / "live.log", "w")

    def say(msg: str) -> None:
        log.write(f"{time.monotonic():.2f} {msg}\n")
        log.flush()

    decks = a.decks.split(",")
    spec = json.loads(a.spectrum.read_text())
    rc = 1
    stop = threading.Event()
    with rigmod.Rig(out) as rig:
        outer = rig.stage("outer", size=(W, H), scale=1.0, log=say, extra={"HYPRBRO_SHOWOFF_STAGE": "1"})
        outer.start()
        say("mixer: " + outer.ctl("plugin", "load", str(a.plugin.resolve()))[:120])
        outer.eval('hl.config({ general = { border_size = 0, gaps_in = 0, gaps_out = 0 }, '
                   'decoration = { rounding = 0, shadow = { enabled = false }, blur = { enabled = false } }, '
                   'animations = { enabled = false }, cursor = { inactive_timeout = 1 } })')
        outer.eval('hl.window_rule({ name = "showoff-decks", match = { class = "^aquamarine$" }, float = true, '
                   'size = { "monitor_w", "monitor_h" }, move = { "0", "0" } })')
        inner, cards = [], []
        for i, name in enumerate(decks):
            card = reel.deck_card(name)
            theme = CURSORS.get(name, "HyprBro-Rainbow")
            st = rig.stage(f"deck-{i}-{name}", parent=outer, size=(W, H), scale=take.SCALE, log=say,
                           extra={"HYPRBRO_OUTLINE_FRONT": "on", "HYPRBRO_SHOWOFF_STAGE": "1", "XCURSOR_THEME": theme, "XCURSOR_SIZE": "48"})
            reel.write_assets({"decks": {name: card}, "motion": "full"}, st.run_dir)
            (st.run_dir / "card.json").write_text(json.dumps(card))
            rigmod.install_cursor(st, a.icons, theme)
            conf = st.home / "config" / "cursor-fluid"
            conf.mkdir(parents=True, exist_ok=True)
            for f in conf.glob("config*"):
                f.unlink()
            (conf / "config").write_text(take.mouse_conf(name) + "\n".join(a.fluid.split(";")) + "\n")
            st.start()
            if a.plugins:                        # before the deck: loading a plugin re-reads the stage's config
                st.load_plugins(tuple(a.plugins.split(",")))
            say(f"{name} probe: " + st.ctl("plugin", "load", str(a.plugin.resolve()))[:40])
            say(f"{name} outline: " + st.ctl("plugin", "load", str(env.ROOT / "outline" / "build" / "hypr-outline.so"))[:80])
            st.eval(f'dofile({stagemod.lua_str(card["fragment"])})')
            st.eval('hl.config({ cursor = { inactive_timeout = 0, hide_on_key_press = false, no_warps = true, '
                    'no_hardware_cursors = 1 }, general = { gaps_out = { top = 64, right = 96, bottom = 132, left = 96 } } })')
            say(f"{name} setcursor: " + st.ctl("setcursor", theme, "48")[:80])
            if a.inner:
                st.eval(a.inner)
            inner.append(st)
            cards.append(card)
        addr = {}
        for _ in range(60):
            for c in outer.clients():
                for i, st in enumerate(inner):
                    if c.get("pid") == st.proc.pid:
                        addr[i] = c["address"]
            if len(addr) == len(inner):
                break
            time.sleep(0.1)
        say(f"deck windows: {addr}")
        if len(addr) != len(inner):
            say("clients: " + json.dumps(outer.clients())[:800])
            raise SystemExit("the deck stages did not map on the outer stage")
        say("show: " + outer.ctl("showoffmix", "show", addr[0]))
        phases: list = []                        # (monotonic ms, "wake"|"rest", stage index)

        def rest(i: int, on: bool) -> None:
            """A resting deck stage sits on a workspace nobody sees: the outer stage sends it no frame callbacks, so it
            (and everything in it) stops drawing and costs nothing. Its last picture stays valid."""
            if a.always_on:
                return
            outer.dispatch('hl.dsp.window.move({ window = "address:%s", workspace = "%d", follow = false })' % (addr[i], 2 if on else 1))
            phases.append((time.clock_gettime(time.CLOCK_MONOTONIC) * 1000, "rest" if on else "wake", i))
        for i in range(1, len(inner)):
            rest(i, True)

        t0 = time.time() + 8.0
        for st, card in zip(inner, cards):
            if not a.no_ui:
                st.spawn(["qs", "-p", str(env.COMP_DIR / "ui" / "film.qml")], log_name="ui.log", extra_env={
                    "FILM_T0": str(int(t0 * 1000)), "FILM_DECK": str(st.run_dir / "card.json"),
                    "FILM_SPECTRUM": str(a.spectrum.resolve()), "HYPRBRO_ROOT": str(env.ROOT), "SHOWOFF_MOTION": "full"})
            if not a.no_mouse:
                st.spawn([str(env.ROOT / "fluid" / "cursor-fluid")], log_name="fluid.log")

        def drive() -> None:
            while not stop.is_set():
                x, y = take.pointer(time.time() - t0)
                for st in inner:
                    try:
                        st.dispatch(f"hl.dsp.cursor.move({{ x = {x:.1f}, y = {y:.1f} }})")
                    except OSError:
                        pass
                time.sleep(1 / 120)
        threading.Thread(target=drive, daemon=True).start()

        marks = [m["t"] for m in spec["marks"][1:] if m["t"] < a.seconds - WIPE_S] if len(inner) > 1 else []
        rec = None
        time.sleep(max(0.0, t0 - 1.0 - time.time()))
        outer.ctl("showoffmix", "dump", str(out / "warmup.log"))        # start the measured log at film time -1 s
        for st in inner:
            st.ctl("showoffmix", "dump", str(st.run_dir / "warmup.log"))
        if a.record:
            rec = outer.spawn(["wf-recorder", "-y", "-o", stagemod.OUTPUT, "-r", "60", "-c", "h264_vaapi", "-d", "/dev/dri/renderD128",
                               "-p", "qp=18", "-f", str(out / "live.mkv")], log_name="record.log")
        cur = 0
        for n, mark in enumerate(marks):
            nxt = (cur + 1) % len(inner)
            start = t0 + mark - CENTER_AT
            time.sleep(max(0.0, start - a.lead - time.time()))
            rest(nxt, False)
            time.sleep(max(0.0, start - 0.5 - time.time()))
            rb = [c.lstrip("#") for c in (cards[nxt]["palette"].get("rainbow") or [])][:8]
            say(f"wipe {n} to {decks[nxt]}: " + outer.ctl("showoffmix", "wipe", addr[nxt], f"{start * 1000:.1f}", str(STRETCH), str(K), *rb).strip())
            if a.grabs and n == 0:
                for at in (-0.6, CENTER_AT - 0.05, CENTER_AT + 0.2, 1.6):
                    time.sleep(max(0.0, start + at - time.time()))
                    outer.capture(out / f"grab-{mark + at - CENTER_AT:05.2f}.png")
            time.sleep(max(0.0, start + (0.0 if a.freeze else WIPE_S + 0.15) - time.time()))
            rest(cur, True)
            time.sleep(max(0.0, start + WIPE_S + 0.15 - time.time()))
            cur = nxt
        time.sleep(max(0.0, t0 + a.seconds - time.time()))
        if rec:
            os.killpg(rec.pid, signal.SIGINT)
            rec.wait(timeout=20)
        (out / "phases.json").write_text(json.dumps(phases))
        say("dump: " + outer.ctl("showoffmix", "dump", str(out / "mixer.log")).strip())
        for st in inner:
            st.ctl("showoffmix", "dump", str(st.run_dir / "probe.log"))
        say("status: " + outer.ctl("showoffmix", "status").strip())
        stop.set()
        time.sleep(0.05)
        rc = 0
    res = analyze(out / "mixer.log")
    res.update(stages(out, [st.run_dir for st in inner]))
    res["decks"] = decks
    res["recorded"] = bool(a.record)
    (out / "frames.json").write_text(json.dumps(res, indent=1))
    print(json.dumps(res, indent=1))
    return rc


if __name__ == "__main__":
    sys.exit(main())
