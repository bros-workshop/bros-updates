"""`bro welcome` — the guided first run of BrOS.

    bro welcome [--chapter ID] [--route full|quick|mike|skip] [--guide GUIDE|plain]   open (resume)
    bro welcome --restart          start over from the hello screen (your settings stay)
    bro welcome --first-login      what the session start runs: opens once ever, then only if "don't show this
                                   again" was unchecked
    bro welcome autostart [on|off] open it at every login (on), or never by itself again (off; the default
                                   after the first time)
    bro welcome --text             a plain walk-through in the terminal (no Quickshell needed)
    bro welcome get [KEY] | set KEY VALUE | unset [KEY]  preferences for a later tour
    bro welcome status [--json]    where you are, what's done, what changed
    bro welcome undo CHAPTER|all   put one chapter back, or everything Welcome changed
    bro welcome picks [--json]     the BrOS picks (recommended choices: the rainbow star)
    bro welcome picks apply        use BrOS picks: every BrOS pick (undo: bro welcome undo all)
    bro welcome apps [catalog|status|queue ID…|cancel ID] [--json]
    bro welcome check [--json]     every option maps to a real command (fails on drift)
    bro welcome quit               close a running Welcome
"""
from __future__ import annotations

import argparse
import fcntl
import json
import os
import signal
import subprocess
import sys
import time

from . import env, runner, state


sys.path.insert(0, str(env.WELCOME_DIR.parent / "core/lib"))
from product_names import TUTORIAL_GUIDE, guide_value
from quick_args import Parser


def _say(s: str = "") -> None:
    print(s)


def build_parser() -> argparse.ArgumentParser:
    p = Parser(prog="bro welcome", description="Welcome: the guided first run of BrOS")
    p.add_argument("--chapter", help="open at this chapter (deck, glass, cube, lock, apps, moves…)")
    p.add_argument("--route", choices=state.PREFERENCES["route"], help="which tour")
    p.add_argument("--guide", type=guide_value, choices=state.PREFERENCES["guide"], metavar="GUIDE",
                   help=f"{TUTORIAL_GUIDE}, or plain for just the facts")
    p.add_argument("--restart", action="store_true", help="start over from the hello screen (settings stay)")
    p.add_argument("--first-login", action="store_true", help="session start: open once ever, then only if asked to come back")
    p.add_argument("--text", action="store_true", help="walk through it in the terminal instead")
    sp = p.add_subparsers(dest="cmd")
    s = sp.add_parser("status", help="where you are and what changed")
    s.add_argument("--json", action="store_true")
    s = sp.add_parser("undo", help="put a chapter back, or everything (all)")
    s.add_argument("what")
    s = sp.add_parser("picks", help="the BrOS picks")
    s.add_argument("action", nargs="?", choices=["apply"])
    s.add_argument("--json", action="store_true")
    s = sp.add_parser("apps", help="the app bundles and the install queue")
    s.add_argument("action", nargs="?", default="catalog", choices=["catalog", "status", "queue", "cancel"])
    s.add_argument("ids", nargs="*")
    s.add_argument("--json", action="store_true")
    s = sp.add_parser("check", help="validate the option model against the real commands")
    s.add_argument("--json", action="store_true")
    sp.add_parser("get", help="read all Welcome preferences as JSON, or one value").add_argument(
        "key", choices=state.PREFERENCES, nargs="?")
    setting = sp.add_parser("set", help="save a preference for the next or resumed tour")
    setting.add_argument("key", choices=state.PREFERENCES)
    setting.add_argument("value")
    sp.add_parser("unset", help="restore one or all Welcome preferences to their initial values").add_argument(
        "key", choices=state.PREFERENCES, nargs="?")
    sp.add_parser("wordcraft", help="open WordCraft or the Pad")
    sp.add_parser("quit", help="close a running Welcome")
    s = sp.add_parser("autostart", help="open at every login (on) or not by itself again (off)")
    s.add_argument("onoff", nargs="?", choices=["on", "off"])
    sp.add_parser("serve", help=argparse.SUPPRESS)
    s = sp.add_parser("janitor", help=argparse.SUPPRESS)
    s.add_argument("fd", type=int)
    return p


def main(argv: list[str] | None = None) -> int:
    a = build_parser().parse_args(argv)
    if a.cmd == "wordcraft":
        from . import apps
        return apps.open_wordcraft()
    if a.cmd == "serve":
        from . import serve
        return serve.main()
    if a.cmd == "janitor":
        from . import owned
        return owned.janitor_main(a.fd)
    if a.cmd == "check":
        return cmd_check(a)
    if a.cmd == "picks":
        return cmd_picks(a)
    if a.cmd == "apps":
        return cmd_apps(a)
    if a.cmd == "status":
        return cmd_status(a)
    if a.cmd == "undo":
        return cmd_undo(a)
    if a.cmd == "get":
        st = state.load()
        _say(st[a.key] if a.key else json.dumps({k: st[k] for k in state.PREFERENCES}))
        return 0
    if a.cmd in ("set", "unset"):
        try:
            if a.cmd == "set":
                state.set_preferences({a.key: guide_value(a.value) if a.key == "guide" else a.value})
            else:
                initial = state.fresh()
                state.set_preferences({k: initial[k] for k in ([a.key] if a.key else state.PREFERENCES)})
            if a.key in ("route", None) and ui_pid():
                env.write_json(env.wstate() / "request.json", {"route": state.load()["route"], "at": time.time()})
        except (ValueError, OSError) as exc:
            print(f"welcome: {exc}", file=sys.stderr)
            return 1
        return 0
    if a.cmd == "quit":
        return cmd_quit()
    if a.cmd == "autostart":
        return cmd_autostart(a)
    return cmd_open(a)


# ------------------------------------------------------------------------------------------------ open
def ui_pid() -> int | None:
    """The open window's process. The file outlives it, and after a restart its number can be any other program's."""
    try:
        pid = int((env.wstate() / "ui.pid").read_text().strip())
        with open(f"/proc/{pid}/cmdline", "rb") as cmd:
            return pid if b"/welcome/" in cmd.read() else None
    except (OSError, ValueError):
        return None


def cmd_open(a) -> int:
    ok, why = env.sane()
    if not ok:
        _say(f"welcome: refusing to run: {why}")
        return 3
    if a.first_login:
        if not state.should_autostart():
            return 0                                   # shown once and "don't show this again" stayed checked
        if env.bailed() or env.send_level() == "locked-in" or os.environ.get("HYPRBRO_WELCOME") == "off" \
                or (env.hb_config() / "welcome.off").exists():
            return 0
        if not os.environ.get("WAYLAND_DISPLAY"):
            return 0
    first = a.first_login and not state.exists()
    st = state.load()
    panic = env.wstate() / "lesson-panic-done"
    if panic.exists():                                 # Bail ended the panic-key lesson: that's a pass
        st.setdefault("moves", {})["panic"] = "done"
        panic.unlink(missing_ok=True)
    if a.restart:
        st["chapter"] = "hello"
        st.pop("follow_remaining", None)
        st.pop("quick_covered", None)
        st["chapters"] = {}
        st["moves"] = {}
        st["finished"] = None
    if a.route:
        if a.route != st["route"]:
            st["follow_remaining"] = st["chapter"] != "hello"
        st["route"] = a.route
    if a.guide:
        st["guide"] = a.guide
    if a.chapter:
        from . import model
        data = model.chapters()
        try:
            model.chapter(a.chapter, data)
        except KeyError:
            _say(f"welcome: no chapter '{a.chapter}'. chapters: " + ", ".join(c["id"] for c in data["chapters"]))
            return 64
        st["chapter"] = a.chapter
    explicit = {k: getattr(a, k) for k in ("route", "guide") if getattr(a, k)}
    if explicit:
        state.set_preferences(explicit)
    st["launches"] = int(st.get("launches") or 0) + 1
    if a.first_login:
        st["auto_opened"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    state.save(st)                                     # before anything shows: a crash counts as "seen"
    pid = ui_pid()
    if pid:
        env.write_json(env.wstate() / "request.json", {"chapter": st["chapter"], "route": a.route, "at": time.time()})
        _say("welcome: already open — it jumped there")
        return 0
    if a.text:
        from . import text
        return text.main(st)
    qs = runner.which("qs") or runner.which("quickshell")
    if not qs or not os.environ.get("WAYLAND_DISPLAY"):
        if sys.stdin.isatty() and sys.stdout.isatty():
            _say("welcome: no window can open here — here's the walk-through in the terminal.")
            from . import text
            return text.main(st)
        _say("welcome: the window needs a BrOS desktop session. Open it in the terminal with `bro welcome --text`.")
        return 2
    lock = open(env.wstate() / "ui.lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        _say("welcome: already open")
        return 0
    os.set_inheritable(lock.fileno(), True)
    engine = [sys.executable, "-I", str(env.WELCOME_DIR / "lib" / "welcome" / "__main__.py"), "serve"]
    e = dict(os.environ)
    e["WELCOME_FIRST_FRAME"] = "1" if first else "0"
    e.update({"WELCOME_ENGINE_ARGV": json.dumps(engine), "WELCOME_DIR": str(env.WELCOME_DIR),
              "WELCOME_CHAPTER": st["chapter"], "WELCOME_STATE": str(env.wstate()),
              "QT_QPA_PLATFORM": "wayland", "QSG_RENDER_LOOP": e.get("QSG_RENDER_LOOP", "basic")})
    env.write_json(env.wstate() / "request.json", {})  # watch an existing file, never replay an old jump
    (env.wstate() / "ui.pid").write_text(f"{os.getpid()}\n")
    # Seed the same combined palette observation that future deck and Send hooks compare.
    subprocess.run([str(env.WELCOME_DIR / "hooks/deck"), str(env.deck_file())], check=False,
                   env=dict(e, HYPRBRO_ROOT=str(env.ROOT)))
    argv = [qs, "-p", str(env.UI / "shell.qml")]
    runner.log("open " + " ".join(argv) + f" at {st['chapter']}")
    _quiet_shell(env.wstate() / "ui.log")
    os.execve(qs, argv, e)
    return 0


def _quiet_shell(path) -> None:
    """The window's own log goes to a file, not to the terminal `bro take the tour` was typed in: Quickshell
    prints its toolkit notes there (a Qt build-version notice on every start, on a frozen package set). The pid
    stays the window's, so this is a redirect before the exec, not a wrapper."""
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    except OSError:
        fd = os.open(os.devnull, os.O_WRONLY)
    sys.stdout.flush()
    sys.stderr.flush()
    os.dup2(fd, 1)
    os.dup2(fd, 2)
    os.close(fd)


def cmd_autostart(a) -> int:
    ok, why = env.sane()
    if not ok:
        _say(f"welcome: refusing: {why}")
        return 3
    st = state.load()
    if a.onoff:
        st["show_again"] = a.onoff == "on"
        st.setdefault("auto_opened", None)
        state.save(st)
    on = state.should_autostart(st) if state.exists() else True
    _say("welcome: " + ("opens at the next login" if on else "doesn't open by itself (bro welcome any time)")
         + ("" if a.onoff else "   (bro welcome autostart on|off)"))
    return 0


def cmd_quit() -> int:
    pid = ui_pid()
    if not pid:
        _say("welcome: not open")
        return 0
    os.kill(pid, signal.SIGTERM)
    _say("welcome: closed (bro welcome picks up where you left off)")
    return 0


# ------------------------------------------------------------------------------------------------ status/undo
def cmd_status(a) -> int:
    from . import journal, model
    st = state.load()
    data = model.chapters()
    j = journal.load()
    pr = state.progress(st, data)
    out = {"started": state.exists(), "progress": pr, "changed": journal.changed_chapters(j), "open": bool(ui_pid()),
           "guide": st.get("guide"), "moves": st.get("moves", {})}
    if a.json:
        print(json.dumps(out, indent=1))
        return 0
    if not state.exists():
        _say("welcome: not started yet — `bro welcome` opens it")
        return 0
    marks = {"done": "◆", "seen": "◇", "skipped": "·", "todo": " "}
    _say(f"welcome: {pr['done']}/{pr['total']} chapters done ({pr['route']} tour)" + (" · finished" if pr["finished"] else "") +
         (" · open now" if out["open"] else ""))
    _say("  " + " ".join(f"{marks[pr['status'][c]]}{c}" for c in pr["chapters"]))
    if out["changed"]:
        _say("  changed: " + ", ".join(out["changed"]) + "   (bro welcome undo CHAPTER | all)")
    return 0


def cmd_undo(a) -> int:
    from . import journal
    ok, why = env.sane()
    if not ok:
        _say(f"welcome: refusing: {why}")
        return 3
    j = journal.load()
    if a.what == "all":
        res = journal.undo_all(j)
    else:
        if a.what not in j["chapters"]:
            _say(f"welcome: nothing to put back in '{a.what}' (changed: {', '.join(journal.changed_chapters(j)) or 'nothing'})")
            return 0
        res = journal.undo_chapter(j, a.what)
    journal.save(j)
    bad = [(c, e) for c, rc, e in res if rc]
    _say(f"welcome: put back ({len(res)} step{'s' if len(res) != 1 else ''})" + (f", {len(bad)} failed" if bad else ""))
    for c, e in bad:
        _say(f"  {' '.join(c)}: {e}")
    return 1 if bad else 0


# ------------------------------------------------------------------------------------------------ picks/apps/check
def cmd_picks(a) -> int:
    from . import picks
    if a.action == "apply":
        from . import serve
        eng = serve.Engine()
        res = eng.do_picks_apply({})
        _say(f"welcome: applied the recommendations ({len(res['applied'])} picks)" + (f"; {len(res['problems'])} problems" if res["problems"] else ""))
        for p in res["problems"]:
            _say("  " + p)
        return 1 if res["problems"] else 0
    m = picks.merged()
    if a.json:
        print(json.dumps(m, indent=1))
        return 0
    _say(f"★ BrOS picks ({m['by']}, read {m['read_at']})")
    for k, v in m["picks"].items():
        _say(f"  {k:24} {json.dumps(v)}")
    return 0


def cmd_apps(a) -> int:
    from . import apps
    if a.action == "queue":
        res = apps.queue(a.ids)
    elif a.action == "cancel":
        res = apps.cancel(a.ids[0]) if a.ids else apps.status()
    elif a.action == "status":
        res = apps.status()
    else:
        res = apps.catalog()
    if a.json or a.action != "catalog":
        print(json.dumps(res, indent=1))
        return 0
    for b in res["bundles"]:
        _say(f"{b['title']}  — {b.get('blurb', '')}")
        for it in b["items"]:
            star = "★" if it.get("pick") else " "
            inst = "installed" if it["installed"] else f"{it['size_mb']} MB, {it['where']}" if "size_mb" in it else it["where"]
            _say(f"  {star} {it['id']:14} {it['name']:20} {inst}")
    _say(f"(backend: {res['backend']})")
    return 0


def cmd_check(a) -> int:
    from . import check
    probs = check.validate_model() + check.apps_problems() + check.contribution_problems()
    wait = check.waiting()
    if a.json:
        print(json.dumps({"problems": probs, "waiting": wait}, indent=1))
    else:
        for p in probs:
            _say("✗ " + p)
        for w in wait:
            _say("… " + w)
        _say("welcome check: " + ("ok" if not probs else f"{len(probs)} problem(s)") + (f", {len(wait)} option(s) waiting for an owner" if wait else ""))
    return 1 if probs else 0
