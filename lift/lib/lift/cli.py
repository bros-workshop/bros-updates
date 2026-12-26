"""bro lift — the benchmark. See `bro lift --help` and lift/README.md."""
import argparse
import fcntl
import json
import os
import queue
import shutil
import signal
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

from . import VERSION
from . import env as E
from . import gains as G
from . import probes as P
from . import presentation as UI
from . import recommend as R
from . import quiet as Q
from . import report as RP
from . import scenarios as SC
from .meter import Abort, Meter
from .runner import Config, Runner
from .target import Live, instance_info, live_signature, lua_value, stop_proc

sys.path.append(str(Path(__file__).resolve().parents[3] / "core/lib"))
from quick_args import Parser  # noqa: E402

USAGE = """Lift measures how much power BrOS effects use on this machine.

  bro lift                Measure the main effects in about 4 minutes.
  bro lift deep           Measure individual effects and variants. Allow about an hour.
  bro lift mouse          Measure mouse effects and frosted glass.
  bro lift resume         Continue a paused run.
  bro lift estimate       See how long Lift will take.
  bro lift report         See your measurements.
  bro lift recommend      Read advice from your measurements.
  bro lift list           List individual measurements.

Touch the mouse, touchpad, or keyboard to pause. Lift restores your desktop and saves your progress.
"""

SUBS = {"doctor", "report", "recommend", "compare", "list", "probes", "estimate", "restore", "ship",
        "setup-rapl", "quick", "deep", "resume", "open", "help", "version", "last"}
FRIENDLY_APPS = {"kitty": "Terminal", "alacritty": "Terminal", "foot": "Terminal", "konsole": "Konsole",
                 "firefox": "Firefox", "chromium": "Chromium", "chrome": "Chrome",
                 "baloo_file": "File indexer", "baloo_file_extr": "File indexer",
                 "tracker-miner-f": "File indexer", "obs": "OBS Studio", "steam": "Steam"}
RESUME_NOW = 75


def log(msg):
    print(msg, file=sys.stderr, flush=True)


def helper_path():
    for p in (os.environ.get("LIFT_HELPER"), str(E.lib_dir() / "lift/lift-helper"), str(E.lift_dir() / "build/lift-helper")):
        if p and os.access(p, os.X_OK):
            return p
    return None


def deck_json():
    p = os.environ.get("HYPRBRO_DECK") or str(E.state_dir() / "deck.json")
    return E.read_json(Path(p), {}) or {}


def send_level():
    v = os.environ.get("HYPRBRO_SEND")
    if v:
        return v
    try:
        return (E.state_dir() / "send").read_text().strip()
    except OSError:
        return None


def conditions(host, t=None):
    c = P.context(host)
    c["send_level"] = send_level()
    c["deck"] = deck_json().get("name")
    if t is not None:
        v = t.hyprctl("version", js=True) or {}
        c["hyprland"] = v.get("tag") or v.get("version")
        c["plugins"] = t.plugins()
    c["kernel"] = os.uname().release
    return c


# ------------------------------------------------------------------------------------------- abort watch
class Watch:
    """Reads the overlay / idle-watch helper's stdout; abort() returns a reason once input happened."""

    def __init__(self, proc=None, host=None):
        self.proc = proc
        self.q = queue.Queue()
        self.reason = None
        self.seen_idle = threading.Event()
        self.ready = threading.Event()
        self.host = host
        self.ac0 = P.context(host).get("ac") if host else None
        self._last_ac = time.monotonic()
        if proc is not None:
            threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        for line in self.proc.stdout:
            line = line.strip()
            if line == "ready":
                self.ready.set()
            elif line == "idle":
                self.seen_idle.set()
            elif line in ("input", "closed") or line.startswith("error"):
                self.q.put(line)

    def abort(self):
        if self.reason:
            return self.reason
        if (E.state_dir() / "bailed").exists():
            self.reason = "Bail is active"
            return self.reason
        try:
            ev = self.q.get_nowait()
            self.reason = {"input": "you touched something (input) — stopped and put everything back",
                           "closed": "the session went away"}.get(ev, ev)
            return self.reason
        except queue.Empty:
            pass
        if self.proc is not None and self.proc.poll() is not None and not self.reason:
            self.reason = "the overlay/input watch died"
            return self.reason
        if self.host is not None and time.monotonic() - self._last_ac > 2.0:
            self._last_ac = time.monotonic()
            ac = P.context(self.host).get("ac")
            if self.ac0 is not None and ac != self.ac0:
                self.reason = "the charger was plugged/unplugged mid-run"
                return self.reason
        return None


# ------------------------------------------------------------------------------------------- runs
def scenario_list(args, profile, reg):
    groups = SC.groups(reg)
    if args.scenarios:
        return list(dict.fromkeys(s for word in args.scenarios for s in groups.get(word, [word])))
    return list(groups["quick" if profile == "quick" else "full"])


def estimate(cfg, ids, reg, max_rounds=False):
    return cfg.estimate_s(ids, SC.periods(reg), SC.timings(reg), max_rounds=max_rounds)


def make_config(args, profile, dev=False):
    over = {}
    if args.rounds:
        over.update(min_rounds=args.rounds, max_rounds=args.rounds)
    if args.window:
        over["window_s"] = args.window
    if dev:
        over["dev"] = True
    return Config(profile, **over)


def ensure_null(ids):
    if any(s not in ("null", "idle") for s in ids) and "null" not in ids:
        return ["null"] + ids
    return ids


def finish(run, results, cfg, t, host, why):
    run["scenarios"] = results
    if any(f.startswith("busy-round") for r in results.values() for f in r.get("flags", [])):
        why.append("busy rounds kept (machine not quiet)")
    if cfg.dev:
        why.append("development profile (short)")
    run["provisional"] = bool(why)
    run["provisional_why"] = sorted(set(why))
    path = G.save_run(run)
    print(RP.table(E.read_json(E.gains_file())))
    log(f"lift: run saved: {path}")
    return 0


def run_nested(args):
    from .nested import NestedRun
    E.require_sane_env()
    profile = args.profile or ("quick" if args.quick else "dev")
    reg, problems = SC.registry(log)
    ids = ensure_null(scenario_list(args, profile, reg))
    cfg = make_config(args, profile, dev=True)
    host = P.Host()
    rig = G.read_rig()
    ps = P.ProbeSet(host, rig)
    found = ps.detect()
    log(f"lift: nested run ({profile}), {len(ids)} scenarios, about {estimate(cfg, ids, reg) / 60 + 0.5:.0f} min")
    default_plugins = "pacer,outline" if any(s in SC.groups(reg)["mouse"] for s in ids) else "pacer"
    plugins = tuple(x for x in (args.plugins or default_plugins).split(",") if x)
    n = NestedRun(deck=args.deck, plugins=plugins, log=log)
    t = n.start()
    try:
        live = live_signature()
        bg = {int(instance_info(live).get("pid"))} if live and instance_info(live).get("pid") else set()
        log(f"lift: nested instance up ({t.sig[-12:]}), waiting out the start-up transient")
        time.sleep(float(os.environ.get("LIFT_NESTED_WARMUP", "20")))
        for p in problems:
            log(f"lift: {p}")
        ctx = SC.Ctx(t, helper=helper_path(), deck=deck_json(), log=log, state_dir=n.dir / "scn", level=args.level, dev=True)
        hw = G.hardware(rig)
        run = G.new_run("nested-" + profile, "nested", rig, hw, conditions(host, t),
                        {"headline": "", "probes": found}, cfg.as_dict(), True, [], G.display(rig, t))
        r = Runner(t, ps, cfg, reg, ctx, log=log, background=bg)
        try:
            SC.run_setup(ctx, ids)
            results = r.run(ids)
        finally:
            ctx.clear()
            t.restore()
        run["sources"]["headline"] = r.headline_method
        return finish(run, results, cfg, t, host, ["nested compositor: GPU work only, no display pipeline (PSR, DisplayLink)"])
    finally:
        n.stop()


def quiet_check(ps, t, seconds=5.0, abort=None):
    m = Meter(ps)
    r = m.window(seconds, groups=lambda: {"compositor": {t.pid}, "clients": t.child_pids()}, abort=abort)
    return r


def busy_text(q, details=True):
    if not details:
        names = dict.fromkeys(FRIENDLY_APPS.get(app["comm"].casefold(), app["comm"])
                              for key in ("top_gpu", "top_cpu") for app in q[key][:3])
        return ", ".join(names)
    lines = []
    for label, key, unit in (("Graphics", "gpu", "gpu_ms_s"), ("CPU", "cpu", "cpu_pct")):
        apps = q[f"top_{key}"][:3]
        if apps:
            usage = " ms/s" if key == "gpu" else "%"
            names = [f"{x['comm']} {x[unit]:g}{usage}" for x in apps]
            lines.append(label + " · " + ", ".join(dict.fromkeys(names)))
    return "\n".join(lines)


def is_busy(q, cfg):
    m = q["metrics"]
    return m.get("other_cpu_pct", 0) > cfg.limit_cpu or m.get("other_gpu_ms", 0) > cfg.limit_gpu


def live_estimate(cfg, ids, reg, records=None):
    opts = {"recorded": records, "timings": SC.timings(reg), "periods": SC.periods(reg)}
    lo = cfg.estimate_s(ids, **opts) + 20
    hi = cfg.estimate_s(ids, **opts, max_rounds=True) + 20
    if hi < 60:
        return "Less than a minute"
    low, high = max(1, round(lo / 60)), max(1, round(hi / 60))
    if low == high:
        return "About 1 minute" if low == 1 else f"About {low} minutes"
    return f"About {low}–{high} minutes"


def live_ids(args, profile, reg):
    return [sid for sid in ensure_null(scenario_list(args, profile, reg)) if reg[sid]().live_ok]


def checkpoint_path():
    return E.runs_dir() / "unfinished.json"


def live_lock():
    E.runs_dir().mkdir(parents=True, exist_ok=True)
    return (E.runs_dir() / "takeover.lock").open("a")


def recover_guard():
    """Independent of the runner's signal handlers or terminal. EOF means its lease ended."""
    print("ready", flush=True)
    sys.stdin.read()
    with live_lock() as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        rc = recover_live()
        (E.runs_dir() / "running.pid").unlink(missing_ok=True)
        return rc


def start_guard():
    out = (E.runs_dir() / "recovery.log").open("a")
    with out:
        p = subprocess.Popen(
            [sys.executable, "-IB", "-c",
             "import sys; sys.path.insert(0, sys.argv[1]); from lift.cli import recover_guard; sys.exit(recover_guard())",
             str(E.lift_dir() / "lib")],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=out, start_new_session=True,
        )
    # No signal or option change can occur until the recovery worker has imported successfully.
    if p.stdout.readline().strip() != b"ready":
        p.stdin.close()
        raise RuntimeError("Lift could not start its desktop recovery worker.")
    return p


def dialog(t, title, body, action, cancel="Cancel"):
    p = t.spawn(["qs", "-p", str(E.lift_dir() / "ui/prompt.qml")],
                {"LIFT_TITLE": title, "LIFT_BODY": body, "LIFT_ACTION": action, "LIFT_CANCEL": cancel,
                 "LIFT_MONITOR": t.monitor or ""})
    try:
        return p.wait() == 0
    finally:
        stop_proc(p)
        t.children.remove(p)


def confirm(t, title, body, action, cancel="Cancel"):
    if sys.stdin.isatty():
        log(f"{title}\n{body}")
        return input(f"{action}? [y/N] ").strip().casefold() in ("y", "yes")
    return dialog(t, title, body, action, cancel)


def open_watch(t, helper, host):
    p = t.spawn([helper, "idle-watch", "--idle-ms", "1500"], stdout=subprocess.PIPE, text=True)
    t.children.remove(p)
    watch = Watch(p, host)
    if not watch.ready.wait(5) or not watch.seen_idle.wait(30):
        stop_proc(p)
        raise Abort("Lift could not start watching for input")
    return p, watch


def wait_unattended(t, helper, minutes, deadline):
    w = t.spawn([helper, "idle-watch", "--idle-ms", str(int(minutes * 60000)), "--no-abort"],
                stdout=subprocess.PIPE, text=True)
    try:
        watch = Watch(w)
        log(f"Lift is waiting for {minutes:g} minutes without input.")
        while time.time() < deadline and w.poll() is None:
            if watch.seen_idle.wait(min(1, max(0, deadline - time.time()))):
                return True
        return False
    finally:
        stop_proc(w)
        t.children.remove(w)


def run_live(args):
    E.require_sane_env()
    if os.environ.get("HYPRBRO_NO_LIVE") == "1":
        log("Lift needs a desktop session. Live interaction is disabled.")
        return 1
    guard = None
    term = signal.signal(signal.SIGTERM, lambda *_: signal.raise_signal(signal.SIGINT))
    try:
        with live_lock() as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                log("Lift is already running or restoring the desktop.")
                return 1
            if E.restore_file().exists() and recover_live():
                return 1
            guard = start_guard()
            pidf = E.runs_dir() / "running.pid"
            E.atomic_write(pidf, f"{os.getpid()}\n")
            try:
                while (rc := run_live_locked(args)) == RESUME_NOW:
                    args.resume = args.confirmed = True
                return rc
            finally:
                pidf.unlink(missing_ok=True)
    except KeyboardInterrupt:
        return 3
    except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
        log(f"Lift stopped. {exc}")
        return 1
    finally:
        signal.signal(signal.SIGTERM, term)
        if guard:
            guard.stdin.close()
            guard.stdout.close()


def run_live_locked(args):
    if (E.state_dir() / "bailed").exists() or send_level() == "locked-in":
        log("Lift is unavailable while Bail is active or a game is using Locked In.")
        return 1
    helper = helper_path()
    if not helper:
        log("Lift needs its input watcher to stop safely. The Lift helper is missing.")
        return 1
    sig = args.instance or live_signature()
    info = instance_info(sig) if sig else {}
    if not info or not info.get("pid"):
        log("Lift could not find the desktop session.")
        return 1
    t = Live(sig, wl=info.get("wl_socket"), pid=int(info["pid"]))
    t.manage_services = not args.instance
    old = E.read_json(checkpoint_path())
    saved = old if args.resume else None
    if args.resume and not saved:
        log("There is no paused Lift to resume.")
        if args.desktop:
            dialog(t, "No paused Lift", "Start Lift in Toggles to measure the main effects.", "Done", "")
        return 0
    mons = t.monitors()
    focused = next((m["name"] for m in mons if m.get("focused")), None)
    t.monitor = saved["monitor"] if saved else args.monitor or focused
    if not any(m["name"] == t.monitor for m in mons):
        log("Lift could not find the display for this run.")
        return 1
    profile = saved["profile"] if saved else args.profile or "quick"
    level = saved["level"] if saved else args.level
    reg, problems = SC.registry(log)
    ids = saved["ids"] if saved else live_ids(args, profile, reg)
    if not ids or any(sid not in reg or not reg[sid]().live_ok for sid in ids):
        log("The scenarios for this Lift are unavailable.")
        return 1
    cfg_values = dict(saved["run"]["config"]) if saved else {}
    cfg_values.pop("profile", None)
    cfg = Config(profile, **cfg_values) if saved else make_config(args, profile)
    host = P.Host()
    rig = G.read_rig()
    ps = P.ProbeSet(host, rig)
    found = ps.detect()
    if not any(p.name in ("rapl", "hwmon", "nvidia", "battery") for p in ps.active) and not found.get("fdinfo", {}).get("available"):
        log("Lift could not read power or graphics activity on this desktop.")
        return 1
    hw = G.hardware(rig)
    context = conditions(host, t)
    for key in ("plugins",):
        if key in context:
            context[key] = sorted(context[key])
    display = sorted(G.display(rig, t), key=lambda output: output["name"])
    if saved:
        run = saved["run"]
        if (run["rig"]["fingerprint"] != G.fingerprint(hw) or run["display"] != display
                or resume_context(run["conditions"]) != resume_context(context) or run["lift"] != VERSION
                or probe_capabilities(run["sources"]["probes"]) != probe_capabilities(found)
                or saved.get("deck") != deck_json()):
            log("This desktop’s display, power source, or settings changed. Start a new Lift to measure the current setup.")
            return 1
        state = saved
        state["why"] = [reason for reason in state["why"] if not reason.startswith("aborted:")]
    else:
        run = G.new_run(profile, "live", rig, hw, context, {"headline": "", "probes": found},
                        cfg.as_dict(), True, [], display)
        state = {"profile": profile, "level": level, "monitor": t.monitor, "ids": ids, "run": run,
                 "records": {}, "floor": {}, "null_abs": None, "why": [], "deck": deck_json()}
    records = state["records"]
    key = lambda sid: sid if sid == "null" or level == "full-send" else f"{sid}@{level}"
    def pending():
        return [sid for sid in ids if key(sid) not in run["scenarios"]]

    remaining = pending()
    duration = live_estimate(cfg, remaining, reg, records)
    title = "Resume Lift" if saved else ("Deep Lift" if profile == "full" else "Lift")
    log(f"{title}. {duration} hands off. Move the mouse or press a key to pause.")
    unattended = args.wait_idle is not None
    scope = "This checks the main effects. Deep Lift in Toggles measures individual effects and variants.\n\n" \
        if not saved and profile == "quick" and not args.scenarios else ""
    if not unattended and not args.yes and not args.confirmed and not confirm(t, title,
            f"{duration} hands off. {scope}Lift pauses BrOS effects and checks for busy apps before it measures.\n\n"
            "Move the mouse or press a key to pause. Lift puts your effects back and saves your progress.",
            "Resume" if saved else "Start"):
        return 0

    def save(rr=None):
        if rr is not None:
            run["scenarios"] = rr.results
            state["floor"] = rr.floor
            state["null_abs"] = rr.null_abs
            run["sources"]["headline"] = run["sources"]["headline"] or rr.headline_method
        run["noise_floor"] = G.floors_of(run)
        run["provisional"] = True
        run["provisional_why"] = sorted(set(state["why"] + ["Incomplete Lift"]))
        E.write_json(checkpoint_path(), state, durable=True)

    if old and not saved:
        archive_partial(old)
    save()
    sensor, nvidia = UI.graphics_visibility(found)
    detection = sensor + (" NVIDIA app activity is unavailable." if nvidia else "")
    show_keys = not args.yes and not unattended
    suite = "Deep Lift" if profile == "full" else "Standard Lift"
    screen = None
    board_power = ""
    deadline = time.time() + float(args.deadline_h or 12) * 3600

    def show_status(headline, work, *, mode="cover", current=None, sensors=""):
        if screen is None:
            return
        queued = pending()
        step = f"{len(ids) - len(queued)} / {len(ids)} finished"
        eta = live_estimate(cfg, queued, reg, records) if queued else "Complete"
        idle = UI.idle_for_display(state["null_abs"], run["scenarios"])
        quiet_draw = UI.ordinary_number(idle, "battery_w")
        energy = run.get("battery_remaining_wh")
        idle_text = f"{quiet_draw:.2f} W" if quiet_draw else ""
        hours = f"About {energy / quiet_draw:.1f} h at rest" if energy and quiet_draw and quiet_draw > 0 else ""
        rows = UI.rows_for(ids, reg, run["scenarios"], level, current, idle, energy)
        screen.show(mode, suite, step, eta, headline, work, sensors, board_power, idle_text, hours, rows)

    def close_screen():
        nonlocal screen
        if screen:
            screen.close()
            screen = None

    try:
        try:
            while remaining:
                if unattended and not wait_unattended(t, helper, args.wait_idle, deadline):
                    raise Abort("The idle wait ended")
                # Save focus just before the takeover, including after an unattended pause.
                mons = t.monitors()
                focused = next((m["name"] for m in mons if m.get("focused")), None)
                ws = next((m["activeWorkspace"] for m in mons if m["name"] == t.monitor), None)
                if not ws:
                    raise Abort("The measured display is unavailable")
                workspace = f'name:{ws["name"]}' if ws["id"] < 0 else str(ws["id"])
                restore_path = E.restore_file()
                E.write_json(restore_path, {"sig": sig, "options": {}, "workspace": workspace, "monitor": t.monitor,
                             "focused_monitor": focused, "wayland": t.wl, "test_instance": bool(args.instance),
                             "boot_id": Q.boot_id()}, durable=True)
                t.restore_path = str(restore_path)
                ctx = SC.Ctx(t, helper=helper, deck=state["deck"], log=log, state_dir=E.runs_dir() / "scn", level=level)
                input_proc = None
                stopped = None
                board_power = ""
                try:
                    input_proc, watch = open_watch(t, helper, host)
                    Q.pause(t)
                    if t.has_option("cursor.no_warps"):
                        t.set({"cursor.no_warps": True})
                        t.baseline["cursor.no_warps"] = True
                    t.dispatch(f'hl.dsp.focus({{ monitor = {lua_value(t.monitor)} }})')
                    t.dispatch('hl.dsp.focus({ workspace = "name:lift", on_current_monitor = true })')
                    if not args.no_overlay:
                        screen = UI.Console(t, helper)
                        show_status("Quieting the desktop", "Checking for apps still using the machine", sensors=detection)
                    run["battery_remaining_wh"] = P.Battery(ps.h).remaining_wh()
                    reading = quiet_check(ps, t, abort=watch.abort)
                    board_power = UI.current_board_power([reading])
                    if is_busy(reading, cfg):
                        activity = busy_text(reading)
                        log(f"Apps are still busy. {activity}")
                        if not args.force:
                            stop_proc(input_proc)
                            input_proc = None
                            if not show_keys or screen is None:
                                raise Abort("Apps are still busy")
                            names = busy_text(reading, details=False)
                            note = f"{sensor} {UI.GPU_NOTE}" if nvidia else sensor
                            show_status(f"{names} still working", "Busy apps can raise the power readings.",
                                        mode="busy", sensors=note)
                            if not screen.choose():
                                raise Abort("Paused at the busy app check")
                            show_status("Preparing to measure", "Continuing with approximate results")
                            input_proc, watch = open_watch(t, helper, host)
                        state["why"].append("Continued while other apps were busy")
                        save()
                    SC.run_setup(ctx, remaining)

                    def stage(sid, announce=True):
                        scenario = reg[sid]()
                        visible = scenario.kind not in ("null", "absolute")
                        detail = UI.scenario_display(scenario)
                        if screen and visible and announce:
                            show_status(*detail, current=sid)
                            time.sleep(.65)
                            if reason := watch.abort():
                                raise Abort(reason)
                        show_status(*detail, mode="scene" if visible else "cover", current=sid)

                    def save_and_show(rr):
                        nonlocal board_power
                        save(rr)
                        if rr.current is not None:
                            board_power = UI.current_board_power(records[rr.current][-1]["readings"])
                            stage(rr.current, announce=False)
                        else:
                            queued = pending()
                            show_status("Measurement saved", "Preparing the next stage" if queued else "Restoring the desktop")

                    rr = Runner(t, ps, cfg, reg, ctx, log=log, abort=watch.abort, recorded=records,
                                checkpoint=save_and_show, stage=stage)
                    rr.floor, rr.null_abs, rr.results = state["floor"], state["null_abs"], run["scenarios"]
                    rr.run(remaining)
                except Abort as exc:
                    stopped = str(exc)
                finally:
                    if input_proc:
                        stop_proc(input_proc)
                    try:
                        ctx.clear()
                    finally:
                        for child in t.children:
                            stop_proc(child)
                        t.children.clear()
                        if recover_live():
                            raise RuntimeError("Lift could not finish restoring the desktop. Its recovery worker will retry.")
                        t.saved.clear()
                        t.baseline.clear()
                        t.pending_hooks.clear()
                        t.services.clear()
                        t.paused_processes.clear()
                        t.hidden_bars.clear()
                remaining = pending()
                if stopped:
                    run["interruptions"] = run.get("interruptions", 0) + 1
                    if not unattended or run["interruptions"] >= int(args.max_aborts or 10) or stopped == "Bail is active":
                        raise Abort(stopped)
                    close_screen()
                    save()
                    log("Desktop restored. Lift is waiting for the next quiet moment.")
                    time.sleep(5)
        except (Abort, KeyboardInterrupt) as exc:
            state["why"].append(f"aborted: {exc or 'stopped'}")
            save()
            archive_partial(state)
            log("Lift paused. Provisional results saved. Resume with bro lift resume.")
            if (screen and screen.proc.poll() is None and show_keys and isinstance(exc, Abort)
                    and str(exc) not in ("Bail is active", "Paused at the busy app check")):
                show_status("Lift paused", "Your effects are back on. Completed measurements are saved.",
                            mode="paused", sensors="")
                if screen.choose():
                    return RESUME_NOW
            return 3
        rc = finish(run, run["scenarios"], cfg, t, host, state["why"])
        checkpoint_path().unlink(missing_ok=True)
        if screen and show_keys:
            show_status("Lift complete", UI.approximate_reason(run), mode="done", sensors="")
            screen.choose()
        return rc
    finally:
        close_screen()


def archive_partial(state):
    run = dict(state["run"], pending_samples=state["records"])
    E.write_json(E.runs_dir() / "runs" / f"{run['run']}.json", run, durable=True)


def resume_context(context):
    keys = ("ac", "brightness_pct", "platform_profile", "governor", "epp", "send_level", "deck",
            "hyprland", "plugins", "kernel")
    return {k: context.get(k) for k in keys}


def probe_capabilities(probes):
    # Diagnostics describe transient state such as an NVIDIA GPU waking up. A pause does not
    # change the hardware or the set of usable counter types.
    return {name: (bool(info.get("available")), bool(info.get("partial"))) for name, info in probes.items()}


def suggestions():
    """Advice from the finished measurements, and which of it this desktop doesn't have yet."""
    gains = E.read_json(E.gains_file())
    rec = R.recommend(gains, G.read_rig()) if gains else None
    return rec, R.waiting(rec, deck_json()) if rec else []


def open_desktop_report():
    sig = live_signature()
    info = instance_info(sig) if sig else {}
    if not info.get("wl_socket"):
        return 1
    partial = E.read_json(checkpoint_path())
    runs = sorted((E.runs_dir() / "runs").glob("*.json"))
    run = partial["run"] if partial else E.read_json(runs[-1], {}) if runs else E.read_json(E.gains_file(), {})
    screen = Live(sig, wl=info["wl_socket"])
    rec, changes = (None, []) if partial else suggestions()
    if not changes:
        dialog(screen, "Lift results", UI.desktop_report(run), "Done", "")
    elif dialog(screen, "Lift results", UI.suggested(changes) + UI.desktop_report(run), "Use Lift’s suggestions", "Done"):
        failed = R.write(rec | {"suggestions": changes}, log=log)
        dialog(screen, "Lift’s suggestions", "Some of them couldn’t be set." if failed else
               "They’re on now. Each one can be changed in Studio.", "Done", "")
    return 0


def restore_focus(t, workspace, monitor, focused):
    operations = []
    if monitor:
        operations.append(f'hl.dsp.focus({{ monitor = {lua_value(monitor)} }})')
    if workspace:
        operations.append(f'hl.dsp.focus({{ workspace = {lua_value(workspace)}, on_current_monitor = true }})')
    if focused and focused != monitor:
        operations.append(f'hl.dsp.focus({{ monitor = {lua_value(focused)} }})')
    return [result for command in operations if (result := t.dispatch(command)) != "ok"]


def recover_live():
    journal = E.restore_file()
    js = E.read_json(journal)
    if not js:
        return int(journal.exists())
    sig = js.get("sig")
    boot = Q.boot_id()
    same_boot = js.get("boot_id", boot) == boot
    gone = not same_boot or not sig or not (E.runtime_dir() / "hypr" / sig / ".socket.sock").is_socket()
    if os.environ.get("HYPRBRO_NO_LIVE") == "1" and not gone and not js.get("test_instance"):
        return 1
    t = Live(sig or "", wl=js.get("wayland"), monitor=js.get("monitor"))
    if same_boot:
        t.services = list(js.get("services") or [])
        t.paused_processes = list(js.get("processes") or [])
        t.hidden_bars = list(js.get("bars") or [])
    t.pending_hooks = list(js.get("hooks") or [])
    ctx = SC.Ctx(t, state_dir=E.runs_dir() / "scn")
    problems = SC.restore_hooks(ctx) if same_boot else []
    if not gone:
        t.saved = dict(js.get("options") or {})
        t.saved_cursor = js.get("cursor")
        problems += restore_focus(t, js.get("workspace"), js.get("monitor"), js.get("focused_monitor"))
    problems += t.restore()
    if problems:
        log("Lift could not restore everything. " + ", ".join(problems))
        return 1
    if gone:
        log("Lift's previous desktop session is gone.")
    journal.unlink(missing_ok=True)
    return 0


def cmd_restore(args):
    E.require_sane_env()
    with live_lock() as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            log("Lift is still running or restoring the desktop.")
            return 1
        return recover_live()


def cmd_list(args):
    reg, problems = SC.registry(log)
    rows = []
    memberships = SC.groups(reg)
    for sid, fac in reg.items():
        s = fac()
        where = "nested+live" if s.nested_ok and s.live_ok else ("nested" if s.nested_ok else "live")
        sets = ",".join(x for x, lst in memberships.items() if sid in lst)
        rows.append((sid, s.kind, s.component, s.source, where, sets, s.title))
    if args.json:
        print(json.dumps([dict(zip(("id", "kind", "component", "source", "where", "sets", "title"), r)) for r in rows], indent=1))
        return 0
    for r in rows:
        print(f"{r[0]:<14} {r[1]:<10} {r[2]:<9} {r[3]:<14} {r[4]:<11} {r[5]:<10} {r[6]}")
    for p in problems:
        print(f"problem: {p}")
    return 0


def cmd_probes(args):
    host = P.Host()
    ps = P.ProbeSet(host, G.read_rig())
    found = ps.detect()
    if args.json:
        print(json.dumps({"probes": found, "context": P.context(host)}, indent=1))
        return 0
    for k, v in found.items():
        state = "yes" if v.get("available") else "no "
        extra = v.get("domains") or v.get("sensors") or v.get("gpus") or v.get("drivers") or v.get("batteries") or ""
        print(f"{state} {k:<8} {v.get('why') or ''} {extra if extra else ''}".rstrip())
    c = P.context(host)
    print(f"context: AC {'yes' if c.get('ac') else 'no'}, brightness {c.get('brightness_pct')}%, governor {c.get('governor')}, "
          f"EPP {c.get('epp')}, profile {c.get('platform_profile')}, load {c.get('loadavg')}")
    return 0


def cmd_estimate(args):
    profile = args.profile or ("dev" if args.nested and not args.quick else "quick")
    reg, _ = SC.registry(lambda m: None)
    if bad := unknown_scenarios(args.scenarios, reg):
        return bad
    ids = ensure_null(scenario_list(args, profile, reg)) if args.nested else live_ids(args, profile, reg)
    cfg = make_config(args, profile)
    periods, timings = SC.periods(reg), SC.timings(reg)
    low, high, retries = ((cfg.estimate_s(ids, periods, timings, max_rounds=more, retries=retry) + 20) / 60
                          for more, retry in ((False, False), (True, False), (True, True)))
    duration = f"{low:.1f}" if low == high else f"{low:.1f}–{high:.1f}"
    print(f"{len(ids)} measurements · {duration} min hands off · up to {retries:.1f} min with busy retries")
    for sid in ids:
        a, b = (cfg.estimate_s([sid], periods, timings, max_rounds=more) for more in (False, True))
        seconds = f"{a:g} s" if a == b else f"{a:g}–{b:g} s"
        print(f"  {reg[sid]().title} · {seconds}")
    return 0


def cmd_report(args):
    if args.spec in (None, "last", "current") and (partial := E.read_json(checkpoint_path())):
        run = dict(partial["run"], pending_samples=partial["records"])
        if args.json:
            print(RP.as_json(run))
        else:
            print("PROVISIONAL · Lift saved an incomplete run.")
            if run["scenarios"]:
                render = RP.markdown if args.md else RP.table
                print(render(G.merge(None, run)))
        return 0
    rig = G.read_rig()
    label, g = G.load(args.spec or "last", G.fingerprint(G.hardware(rig)))
    if not g:
        if args.json:
            print("{}")
            return 1
        print(RP.table(None))
        return 1
    if args.json:
        print(RP.as_json(g))
    elif args.md:
        print(RP.markdown(g))
    else:
        print(RP.table(g))
    return 0


def cmd_recommend(args):
    rig = G.read_rig()
    g = E.read_json(E.gains_file())
    src = "your gains"
    if not g:
        what, g = G.best_reference(G.hardware(rig), rig.get("tier"))
        if not g:
            log("bro lift recommend: no gains yet and no shipped reference for this rig — run: bro lift")
            return 1
        src = f"shipped reference ({what})"
    rec = R.recommend(g, rig)
    rec["source"] = src
    if args.json:
        print(json.dumps(rec, indent=1))
    else:
        print(R.text(rec) + f"\n(from {src})")
    if args.write:
        if rec["provisional"] and not args.force:
            log("bro lift recommend: refusing to write from provisional gains (--force to do it anyway)")
            return 1
        actionable = [s for s in rec["suggestions"] if s["kind"] in ("deck", "rig")]
        if not actionable:
            log("bro lift recommend: nothing to write")
            return 0
        if not args.yes:
            if not sys.stdin.isatty():
                log("bro lift recommend: --write needs --yes when not on a terminal")
                return 64
            if not input(f"Apply {len(actionable)} change(s)? [y/N] ").strip().lower().startswith("y"):
                return 0
        return 1 if R.write(rec, log=log) else 0
    return 0


def cmd_compare(args):
    rig = G.read_rig()
    fp = G.fingerprint(G.hardware(rig))
    la, a = G.load(args.a, fp)
    lb, b = G.load(args.b, fp)
    print(RP.compare(la, a, lb, b))
    return 0 if a and b else 1


def cmd_doctor(args):
    """One line for `bro doctor` (lift/hooks/doctor)."""
    if E.restore_file().exists():
        print("lift: an interrupted benchmark left settings changed — run: bro lift restore")
        return 1
    g = E.read_json(E.gains_file())
    if not g or not g.get("scenarios"):
        print("lift: no gains yet — `bro lift` (about 4 min) measures what your rig's effects cost")
        return 0
    rig = G.read_rig()
    tier = rig.get("tier") or (g.get("rig") or {}).get("tier") or "solid"
    if (g.get("rig") or {}).get("fingerprint") != G.fingerprint(G.hardware(rig)):
        print("lift: the gains were measured on different hardware — run: bro lift")
        return 0
    status, rows = RP.budget_check(g, tier)
    over = [r for r in rows if r[4] == "over"]
    prov = " (provisional)" if g.get("provisional") else ""
    if over:
        print("lift: over the " + tier + " budget: " + ", ".join(f"{r[0]} {r[1]:.2f} {r[3]} > {r[2]} {r[3]}" for r in over)
              + prov + " — bro lift recommend")
        return 1
    near = [r for r in rows if r[4] == "near"]
    measured = [r for r in rows if r[5] == "measured" and r[4] == "ok"]
    worst = max(measured, key=lambda r: r[1] / r[2], default=None)
    w = f", biggest {worst[0]} {worst[1]:.2f} of {worst[2]} {worst[3]}" if worst else ""
    if near:
        w += "; near the limit (within noise): " + ", ".join(f"{r[0]} {r[1]:.2f} vs {r[2]} {r[3]}" for r in near)
    print(f"lift: {len(rows)} effect(s) within the {tier} budget{w}{prov}")
    return 0


def page():
    """What Lift's page in Toggles says at the top. Its needle is lit once there is something to read."""
    day = lambda stamp: datetime.fromisoformat(stamp).strftime("%b %-d, %Y")
    gains, stopped = E.read_json(E.gains_file()) or {}, E.read_json(checkpoint_path())
    count = sum("skipped" not in r for r in (gains.get("scenarios") or {}).values())
    off = {} if stopped else {"resume": "No measurement is paused."}
    if stopped:
        done = len(stopped["run"].get("scenarios") or {})
        title, detail = "Lift is paused", f"{done} measurement{'' if done == 1 else 's'} saved. Resume picks up from there."
    elif count:
        title, detail = "Last Lift " + day(gains["generated"]), f"{count} measurement{'' if count == 1 else 's'} on this computer"
    else:
        title, detail = "Not measured yet", "The short Lift takes about four minutes."
        off["report"] = "There are no results yet."
    return {"title": title, "detail": detail, "lamps": [1, int(bool(stopped or count))], "off": off}


def cmd_last(args):
    said = page()
    print(json.dumps({"page": said}) if args.json else f"{said['title']}. {said['detail']}")
    return 0


def cmd_ship(args):
    g = E.read_json(E.gains_file())
    if not g:
        log("bro lift ship: no gains to ship")
        return 1
    if g.get("provisional") and not args.force:
        log("bro lift ship: these gains are provisional (" + "; ".join(sorted({w for r in g.get('runs', {}).values() for w in r.get('provisional_why') or []})) +
            ") — run the reference on a quiet machine, or --force")
        return 1
    if any(r.get("target") != "live" for r in g.get("runs", {}).values()) and not args.force:
        log("bro lift ship: some results come from a nested run; ship live numbers only (or --force)")
        return 1
    dst = G.reference_for(g["rig"]["fingerprint"])
    E.write_json(dst, g)
    print(f"shipped: {dst}  (commit it: git add lift/gains && git commit -m 'lift: reference gains' -- lift/gains)")
    return 0


def cmd_setup_rapl(args):
    rule = E.lift_dir() / "system/99-hyprbro-rapl.rules"
    print(f"""RAPL energy counters (CPU package + Intel iGPU watts) are root-only on stock kernels since 5.10
(CVE-2020-8694, "PLATYPUS": an unprivileged process could use them as a power side channel). lift reads
them as you, so on such a machine it needs a udev rule that makes energy_uj readable:

  {rule}
  SUBSYSTEM=="powercap", KERNEL=="intel-rapl*", RUN+="/usr/bin/chmod a+r /sys%p/energy_uj"

It is opt-in: lift's root hook installs it only with HYPRBRO_LIFT_RAPL=1 (or the installer's yes):
  sudo env HYPRBRO_LIFT_RAPL=1 {E.lift_dir()}/hooks/install-root
  sudo {E.lift_dir()}/hooks/install-root --uninstall        # removes it again
Trade-off: any program you run can then read your CPU's power draw. On a single-user gaming laptop that
is usually fine; on a shared machine, or one that runs SGX enclaves, leave it off — lift then uses the
battery (while unplugged), NVIDIA/AMD GPU sensors and GPU time instead.""")
    return 0


def unknown_scenarios(words, reg):
    groups = SC.groups(reg)
    bad = [s for s in words if s not in reg and not groups.get(s)]
    if bad:
        log(f"bro lift: unknown scenario(s): {', '.join(bad)} (bro lift list)")
        return 64
    return 0


def main(argv):
    if argv and argv[0] in ("-h", "--help", "help"):
        print(USAGE)
        return 0
    ap = Parser(prog="bro lift", add_help=False)
    ap.add_argument("words", nargs="*")
    for f in ("--yes", "--force", "--nested", "--json", "--md", "--write", "--no-overlay", "--quick"):
        ap.add_argument(f, action="store_true")
    ap.add_argument("--monitor")
    ap.add_argument("--level", default="full-send", choices=("full-send", "chill"))
    ap.add_argument("--rounds", type=int)
    ap.add_argument("--window", type=float)
    ap.add_argument("--profile", choices=("quick", "full", "dev"))
    ap.add_argument("--deck", default="golden-era")
    ap.add_argument("--wait-idle", type=float, metavar="MIN")
    ap.add_argument("--instance", help=argparse.SUPPRESS)
    ap.add_argument("--deadline-h", type=float)
    ap.add_argument("--max-aborts", type=int)
    ap.add_argument("--plugins")
    ap.add_argument("-h", "--help", action="store_true")
    args = ap.parse_args(argv)
    if args.help:
        print(USAGE)
        return 0
    w = args.words
    args.resume, args.desktop, args.confirmed = False, False, False
    if w[:2] == ["setup", "rapl"]:
        w = ["setup-rapl", *w[2:]]
    if w and w[0] == "open":
        E.require_sane_env()
        if os.environ.get("HYPRBRO_NO_LIVE") == "1":
            return 1
        if w[1:] == ["results"]:
            return open_desktop_report()
        if w[1:] not in ([], ["deep"], ["resume"], ["report"]):
            return 64
        E.runs_dir().mkdir(parents=True, exist_ok=True)
        with (E.runs_dir() / "desktop.log").open("a") as out:
            child = ["open", "results"] if w[1:] == ["report"] else w[1:]
            subprocess.Popen([str(E.lift_dir() / "bin/bro-lift"), *child], stdin=subprocess.DEVNULL,
                             stdout=out, stderr=out, start_new_session=True)
        return 0
    sub = w[0] if w else None
    args.scenarios, args.spec, args.a, args.b = [], None, None, None
    if sub == "version":
        print(f"lift {VERSION}")
        return 0
    if sub == "quick":
        args.quick = True
        w = w[1:]
        sub = None
    if sub in ("deep", "full", "extended"):
        args.profile = args.profile or "full"
        w, sub = w[1:], None
    if sub in ("resume", "continue"):
        args.resume, w, sub = True, w[1:], None
    if sub in SUBS:
        rest = w[1:]
        if sub == "report":
            args.spec = rest[0] if rest else None
            return cmd_report(args)
        if sub == "recommend":
            return cmd_recommend(args)
        if sub == "compare":
            if len(rest) != 2:
                log("usage: bro lift compare A B   (last | ref | ref:<fingerprint> | <run id> | <file>)")
                return 64
            args.a, args.b = rest
            return cmd_compare(args)
        if sub == "estimate":
            if any(x in ("deep", "full", "extended") for x in rest):
                args.profile = args.profile or "full"
            args.scenarios = [x for x in rest if x not in ("quick", "deep", "full", "extended")]
            args.quick = args.quick or "quick" in rest
            return cmd_estimate(args)
        return {"doctor": cmd_doctor, "last": cmd_last, "list": cmd_list, "probes": cmd_probes, "restore": cmd_restore, "ship": cmd_ship,
                "setup-rapl": cmd_setup_rapl, "help": lambda a: print(USAGE) or 0}[sub](args)
    args.scenarios = [x for x in w if x != "quick"]
    if "quick" in w:
        args.quick = True
    if args.scenarios:
        reg, _ = SC.registry(lambda m: None)
        if bad := unknown_scenarios(args.scenarios, reg):
            return bad
    if args.nested:
        return run_nested(args)
    args.desktop = not args.yes and args.wait_idle is None and not sys.stdin.isatty()
    rc = run_live(args)
    if args.desktop and rc == 0 and suggestions()[1]:
        open_desktop_report()
    return rc
