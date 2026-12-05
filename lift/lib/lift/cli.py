"""bro lift — the benchmark. See `bro lift --help` and lift/README.md."""
import argparse
import json
import os
import queue
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

from . import VERSION
from . import env as E
from . import gains as G
from . import probes as P
from . import recommend as R
from . import report as RP
from . import scenarios as SC
from .meter import Abort, Meter
from .runner import Config, Runner
from .target import Live, instance_info, live_signature, lua_value, stop_proc

USAGE = """bro lift — do you even lift? Watts per effect, measured honestly ("gains").

  bro lift                    the full set on your live session (hands off; asks first)
  bro lift quick              the short set (~3 min) — what the installer offers
  bro lift mouse              mouse effects and frosted glass
  bro lift SCENARIO...        just these (bro lift list shows them)
  bro lift --nested [quick|SCENARIO...]   in an invisible nested Hyprland (development; provisional)
  bro lift report [--json|--md] [last|ref|RUN|FILE]
  bro lift recommend [--write] [--yes] [--json]
  bro lift compare A B        A/B = last | ref | ref:<fingerprint> | <run id> | <file>
  bro lift list | probes | estimate [quick|SCENARIO...] | restore | ship [--force] | setup-rapl

Run options: --yes (don't ask)  --force (run on a busy machine; results provisional)  --monitor NAME
             --level chill  --rounds N  --window S  --profile quick|full|dev  --no-overlay
             --wait-idle MIN  unattended: start after MIN minutes without input on a quiet machine; an
                              interruption restores everything, waits again and resumes (--deadline-h 12)
While it runs: touch anything (mouse, keys, touchpad) and it stops and puts everything back.
"""

SUBS = {"doctor", "report", "recommend", "compare", "list", "probes", "estimate", "restore", "ship", "setup-rapl", "quick", "help", "version"}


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


def quiet_check(ps, t, seconds=5.0):
    m = Meter(ps)
    r = m.window(seconds, groups=lambda: {"compositor": {t.pid}})
    return r


def busy_text(q):
    m = q["metrics"]
    tops = ", ".join(f"{x['comm']} {x['cpu_pct']}%" for x in q["top_cpu"][:4])
    topg = ", ".join(f"{x['comm']} {x['gpu_ms_s']} ms/s" for x in q["top_gpu"][:3])
    return (f"other processes use {m.get('other_cpu_pct', 0):.0f}% CPU ({tops or '—'}) and "
            f"{m.get('other_gpu_ms', 0):.1f} ms/s GPU ({topg or '—'})")


def is_busy(q, cfg):
    m = q["metrics"]
    return m.get("other_cpu_pct", 0) > cfg.limit_cpu or m.get("other_gpu_ms", 0) > cfg.limit_gpu


def wait_unattended(t, helper, minutes, ps, cfg, deadline, force=False, why=None):
    """Block until nobody touched the machine for `minutes` and the background is quiet. False at the deadline."""
    while time.time() < deadline:
        w = t.spawn([helper, "idle-watch", "--idle-ms", str(int(minutes * 60000)), "--no-abort"], stdout=subprocess.PIPE, text=True)
        t.children.remove(w)
        watch = Watch(w)
        log(f"bro lift: waiting until nobody has touched the machine for {minutes:g} min ...")
        while time.time() < deadline and not watch.seen_idle.wait(5):
            if w.poll() is not None:
                break
        stop_proc(w)
        if not watch.seen_idle.is_set():
            continue
        q = quiet_check(ps, t)
        if not is_busy(q, cfg):
            return True
        if force:
            log(f"bro lift: idle, but the machine isn't quiet ({busy_text(q)}) — going anyway (--force), results provisional")
            if why is not None:
                why.append("started on a busy machine (--force)")
            return True
        log(f"bro lift: idle, but the machine isn't quiet ({busy_text(q)}); checking again in a minute")
        time.sleep(60)
    return False


def run_live(args):
    E.require_sane_env()
    if os.environ.get("HYPRBRO_NO_LIVE") == "1":
        log("bro lift: HYPRBRO_NO_LIVE=1 (a test or the dry-run jail): not touching a live session. Use --nested.")
        return 1
    if E.restore_file().exists():
        log(f"bro lift: an earlier run didn't finish cleanly ({E.restore_file()}). Run: bro lift restore")
        return 1
    if (E.state_dir() / "bailed").exists():
        log("bro lift: bailed — nothing to measure. bro unbail first.")
        return 1
    if send_level() == "locked-in":
        log("bro lift: Send says locked-in (a game is running). Not now, bro.")
        return 1
    sig = args.instance or live_signature()
    if not sig:
        log("bro lift: no running Hyprland found")
        return 1
    info = instance_info(sig)
    if args.instance and not info:
        log(f"bro lift: no Hyprland instance {args.instance}")
        return 1
    mons = json.loads(subprocess.run(["hyprctl", "--instance", sig, "monitors", "-j"], capture_output=True, text=True).stdout or "[]")
    focused_mon = next((m["name"] for m in mons if m.get("focused")), None)
    mon = args.monitor or focused_mon or (mons[0]["name"] if mons else None)
    workspace = next((m.get("activeWorkspace") for m in mons if m.get("name") == mon), None)
    prev_ws = None
    if workspace:
        prev_ws = f'name:{workspace["name"]}' if workspace["id"] < 0 else str(workspace["id"])
    wl = info.get("wl_socket") if args.instance else (os.environ.get("WAYLAND_DISPLAY") or info.get("wl_socket"))
    t = Live(sig, wl=wl, pid=int(info.get("pid") or 0) or None, monitor=mon)
    # --instance (tests: the live code path against a nested instance): never touch user services, they
    # belong to the real session
    t.manage_services = not args.instance
    profile = args.profile or ("quick" if args.quick else "full")
    reg, problems = SC.registry(log)
    ids = ensure_null(scenario_list(args, profile, reg))
    mouse = set(SC.groups(reg)["mouse"])
    cfg = make_config(args, profile)
    host = P.Host()
    rig = G.read_rig()
    ps = P.ProbeSet(host, rig)
    found = ps.detect()
    watts_src = [p for p in ps.active if p.name in ("rapl", "hwmon", "nvidia", "battery")]
    if not watts_src and not found.get("fdinfo", {}).get("available"):
        log("bro lift: this machine exposes no power or GPU-time counter lift can read:")
        for k, v in found.items():
            log(f"  {k}: {v.get('why') or 'ok'}")
        return 1
    if not watts_src:
        log("bro lift: heads up: no watts source (" + "; ".join(f"{k}: {v.get('why')}" for k, v in found.items()
                                                       if k in ("rapl", "battery") and not v.get("available")) +
            ") — only GPU time and frames will be measured.")
    for p in problems:
        log(f"lift: {p}")
    helper = helper_path()
    unattended = args.wait_idle is not None
    why = []
    est = estimate(cfg, ids, reg) + 20
    if unattended:
        if not helper:
            log("bro lift: --wait-idle needs lift-helper (make -C lift)")
            return 1
        deadline = time.time() + float(args.deadline_h or 12) * 3600
        log(f"bro lift: unattended reference run: {len(ids)} scenarios on {mon}, ~{est / 60:.0f} min once idle. "
            f"Starts after {args.wait_idle:g} min without input; any input stops the current scenario, puts "
            f"everything back and waits again. Gives up after {args.deadline_h or 12:g} h.")
    else:
        q = quiet_check(ps, t)
        if is_busy(q, cfg):
            if not args.force:
                log(f"bro lift: the machine isn't quiet: {busy_text(q)}.\n"
                    "  Close them and try again, --force (results get marked provisional), or --wait-idle MIN to let lift wait.")
                return 4
            why.append("started on a busy machine (--force)")
            log(f"bro lift: the machine isn't quiet: {busy_text(q)} — going anyway (--force), results provisional")
        until = time.strftime("%H:%M", time.localtime(time.time() + est))
        log(f"bro lift: {len(ids)} scenarios on {mon}, about {est / 60:.0f} min (done around {until}). "
            f"Hands off the whole time: touching anything stops it.")
        if not args.yes:
            if not sys.stdin.isatty():
                log("bro lift: not a terminal and no --yes: not starting")
                return 64
            if input("Ready? Put the mouse down, then press Enter to start (or type n): ").strip().lower().startswith("n"):
                return 0
        if not helper:
            log("bro lift: heads up: lift-helper isn't built: no overlay and no input watch (Ctrl+C stops it)")
    import signal

    def _term(*_):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, _term)
    pidf = E.runs_dir() / "running.pid"
    E.atomic_write(pidf, f"{os.getpid()}\n")
    hw = G.hardware(rig)
    run = G.new_run(profile if not args.scenarios else "scenarios", "live", rig, hw, conditions(host, t),
                    {"headline": "", "probes": found}, cfg.as_dict(), False, [], G.display(rig, t))
    results, floor, null_abs, headline = {}, {}, None, None
    remaining = list(ids)
    aborts, rc = 0, 0
    try:
        while remaining:
            if unattended and not wait_unattended(t, helper, args.wait_idle, ps, cfg, deadline, args.force, why):
                why.append("deadline reached before every scenario ran")
                rc = 3
                break
            left = estimate(cfg, remaining, reg) + 20
            until = time.strftime("%H:%M", time.localtime(time.time() + left))
            ov = None
            if helper:
                mode = "idle-watch" if args.no_overlay else "overlay"
                ov = t.spawn([helper, mode, "--until", until, "--idle-ms", "1500"], stdout=subprocess.PIPE, text=True)
                t.children.remove(ov)  # outlives scene cleanups; stopped after each session
            watch = Watch(ov, host)
            if ov:
                if not watch.ready.wait(5):
                    log("bro lift: the overlay didn't come up")
                log("bro lift: waiting for you to let go (no input for 1.5 s)...")
                if not watch.seen_idle.wait(30):
                    stop_proc(ov)
                    if unattended:
                        continue
                    log("bro lift: you kept touching things for 30 s; not starting")
                    rc = 3
                    break
            t.restore_path = str(E.restore_file())
            E.write_json(E.restore_file(), {"sig": sig, "options": {}, "workspace": prev_ws, "monitor": mon,
                                            "focused_monitor": focused_mon if focused_mon != mon else None,
                                            "wayland": wl, "test_instance": bool(args.instance), "time": time.strftime("%Y-%m-%dT%H:%M:%S%z")})
            ctx = SC.Ctx(t, helper=helper, deck=deck_json(), log=log, state_dir=E.runs_dir() / "scn", level=args.level)
            rr = Runner(t, ps, cfg, reg, ctx, log=log, abort=watch.abort)
            rr.floor, rr.null_abs, rr.results = dict(floor), null_abs, dict(results)
            stopped = None
            try:
                if mon and mouse.intersection(remaining):
                    # Move focus to the measured workspace without moving the real pointer.
                    t.set({"cursor.no_warps": True})
                    t.baseline["cursor.no_warps"] = True
                    if focused_mon != mon and t.getoption("cursor.no_warps")[0]:
                        t.dispatch(f'hl.dsp.focus({{ monitor = {lua_value(mon)} }})')
                t.dispatch('hl.dsp.focus({ workspace = "name:lift", on_current_monitor = true })')
                SC.run_setup(ctx, remaining)
                rr.run(remaining)
            except Abort as e:
                stopped = str(e)
            except KeyboardInterrupt:
                stopped = "Ctrl+C"
            finally:
                ctx.clear()
                probs = SC.restore_hooks(ctx)
                restore_focus(t, prev_ws, focused_mon if focused_mon != mon else None)
                probs += t.restore()
                if ov:
                    stop_proc(ov)
                if probs:
                    log("bro lift: couldn't restore: " + "; ".join(probs) + " — run: bro lift restore")
                    rc = 1
                else:
                    try:
                        E.restore_file().unlink()
                    except OSError:
                        pass
            results, floor, null_abs = rr.results, rr.floor, rr.null_abs
            headline = headline or rr.headline_method
            remaining = [s for s in remaining if rr.key(s) not in results]
            if stopped is None or probs:
                break
            log(f"bro lift: stopped: {stopped}")
            if stopped in ("Ctrl+C", "Bail is active") or not unattended:
                why.append(f"aborted: {stopped}")
                rc = 3
                break
            aborts += 1
            if aborts >= int(args.max_aborts or 10):
                why.append(f"gave up after {aborts} interruptions")
                rc = 3
                break
            log(f"bro lift: {len(remaining)} scenario(s) left; waiting for the next quiet moment")
    finally:
        try:
            pidf.unlink()
        except OSError:
            pass
    if results:
        run["sources"]["headline"] = headline
        if aborts:
            run["interruptions"] = aborts
        finish(run, results, cfg, t, host, why)
    return rc


def restore_focus(t, workspace, monitor):
    if workspace:
        t.dispatch(f'hl.dsp.focus({{ workspace = {lua_value(workspace)} }})')
    if monitor:
        t.dispatch(f'hl.dsp.focus({{ monitor = {lua_value(monitor)} }})')


def cmd_restore(args):
    E.require_sane_env()
    js = E.read_json(E.restore_file())
    if not js:
        log("bro lift: nothing to restore")
        return 0
    sig = js.get("sig")
    pidf = E.runs_dir() / "running.pid"
    try:
        pid = int(pidf.read_text())
        running = b"lift.cli" in Path(f"/proc/{pid}/cmdline").read_bytes()
    except (OSError, ValueError):
        running = False
    if running:
        log("bro lift: a run is still in progress")
        return 1
    gone = not sig or not (E.runtime_dir() / "hypr" / sig).is_dir()
    if os.environ.get("HYPRBRO_NO_LIVE") == "1" and not gone and not js.get("test_instance"):
        log("bro lift: live interaction is disabled")
        return 1
    t = Live(sig or "", wl=js.get("wayland"), monitor=js.get("monitor"))
    t.pending_hooks = list(js.get("hooks") or [])
    ctx = SC.Ctx(t, state_dir=E.runs_dir() / "scn")
    probs = SC.restore_hooks(ctx)
    if not gone:
        t.saved = dict(js.get("options") or {})
        t.services = list(js.get("services") or [])
        t.saved_cursor = js.get("cursor")
        for cls in ("lift-load", "lift-static", "lift-static2", "lift-glass", "lift-fx", "lift-mouse-tile"):
            t.dispatch(f'hl.dsp.window.close({{ window = "class:^({cls})$" }})')
        restore_focus(t, js.get("workspace"), js.get("focused_monitor"))
        probs += t.restore()
    if probs:
        log("bro lift: some settings didn't come back: " + "; ".join(probs))
        return 1
    if gone:
        log("bro lift: that Hyprland session is gone; cleared its restore state")
    try:
        E.restore_file().unlink()
    except OSError:
        pass
    log(f"bro lift: restored {len(js.get('options') or {})} option(s)")
    return 0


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
    profile = args.profile or ("quick" if args.quick else ("dev" if args.nested else "full"))
    reg, _ = SC.registry(lambda m: None)
    if bad := unknown_scenarios(args.scenarios, reg):
        return bad
    ids = ensure_null(scenario_list(args, profile, reg))
    cfg = make_config(args, profile)
    low, high = (estimate(cfg, ids, reg, max_rounds=more) / 60 for more in (False, True))
    print(f"{profile}: {len(ids)} scenarios ({', '.join(ids)}), about {low:.1f} min "
          f"of hands-off time (up to {high:.1f} min with adaptive rounds, plus any busy retries)")
    return 0


def cmd_report(args):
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
            log("bro lift recommend: no gains yet and no shipped reference for this rig — run: bro lift quick")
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
        print("lift: no gains yet — `bro lift quick` (~3 min, hands off) measures what your rig's effects cost")
        return 0
    rig = G.read_rig()
    tier = rig.get("tier") or (g.get("rig") or {}).get("tier") or "solid"
    if (g.get("rig") or {}).get("fingerprint") != G.fingerprint(G.hardware(rig)):
        print("lift: the gains were measured on different hardware — run: bro lift quick")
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
    ap = argparse.ArgumentParser(prog="bro lift", add_help=False)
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
    sub = w[0] if w else None
    args.scenarios, args.spec, args.a, args.b = [], None, None, None
    if sub == "version":
        print(f"lift {VERSION}")
        return 0
    if sub == "quick":
        args.quick = True
        w = w[1:]
        sub = None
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
            args.scenarios = [x for x in rest if x != "quick"]
            args.quick = args.quick or "quick" in rest
            return cmd_estimate(args)
        return {"doctor": cmd_doctor, "list": cmd_list, "probes": cmd_probes, "restore": cmd_restore, "ship": cmd_ship,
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
    return run_live(args)
