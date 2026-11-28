"""What Welcome opened itself, so it can put it away again: the windows a tutorial step asked for, the demo
processes a "try it" started (a lock screen preview…), the workspace a step moved away from, the shelf panel.

Each tutorial step releases the windows and processes it opened. Rules:
- A window is Welcome's only if it *appeared during a step* as that step's target (its address came in an
  `openwindow` event while the step was on) — never by class or title alone. Closing re-checks the address AND the
  pid AND the class Hyprland reported when it was recorded; anything else is left alone.
- A demo process is Welcome's only if Welcome started it (`spawn_demo`); it is stopped by its own process group,
  after checking /proc that the pid is still that process (start time recorded at spawn).
- Records live in `$HYPRBRO_STATE/welcome/owned.json`, so a crash or a kill -9 still gets cleaned: a janitor process
  (its own session, outlives the engine) waits on a pipe from the engine and releases whatever is left when the
  pipe closes; a fresh engine also releases stale records at start.
Scopes: "moves:<step>", "chapter:<id>". `release(prefix)` puts away everything under a prefix."""
from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

from . import env, model, runner

_LOCK = threading.RLock()
SHELF_CLOSE = [["bro", "shelf", "close"]]


def _file() -> Path:
    return env.wstate() / "owned.json"


def load() -> list[dict]:
    d = env.read_json(_file(), {}) or {}
    return list(d.get("items") or [])


def _save(items: list[dict]) -> None:
    ok, _why = env.sane()
    if not ok:
        return
    f = _file()
    if not items:
        f.unlink(missing_ok=True)
        return
    env.write_json(f, {"version": 1, "items": items})


def _add(rec: dict) -> dict:
    with _LOCK:
        items = load()
        items.append(rec)
        _save(items)
    return rec


# ------------------------------------------------------------------------------------------------ Hyprland
def _hyprctl_json(what: str):
    if not env.live_allowed():
        return None
    sig = env.hypr_sig()
    cmd = [os.environ.get("HYPRBRO_HYPRCTL", "hyprctl")] + (["-i", sig] if sig else []) + ["-j", what]
    r = runner.run(cmd, timeout=5, quiet=True)
    if not r.ok:
        return None
    try:
        return json.loads(r.out)
    except ValueError:
        return None


def norm_addr(a: str) -> str:
    a = str(a or "").strip().lower()
    return a if a.startswith("0x") else "0x" + a


def clients() -> list[dict]:
    return _hyprctl_json("clients") or []


def _monitor_rect(mid) -> tuple[float, float]:
    for m in _hyprctl_json("monitors") or []:
        if m.get("id") == mid:
            return float(m.get("x", 0)), float(m.get("y", 0))
    return 0.0, 0.0


def window(address: str) -> dict | None:
    a = norm_addr(address)
    for c in clients():
        if norm_addr(c.get("address")) == a:
            return c
    return None


def rect(c: dict) -> dict:
    """The window's box relative to its monitor (logical px), for the UI to dock around it."""
    mx, my = _monitor_rect(c.get("monitor"))
    at, size = c.get("at") or [0, 0], c.get("size") or [0, 0]
    return {"x": at[0] - mx, "y": at[1] - my, "w": size[0], "h": size[1], "fullscreen": bool(c.get("fullscreen"))}


# ------------------------------------------------------------------------------------------------ record
def own_window(address: str, scope: str, retries: int = 10) -> dict | None:
    """Record a window that appeared during `scope` (its address came from Hyprland's openwindow event)."""
    a = norm_addr(address)
    for _ in range(retries):
        c = window(a)
        if c:
            with _LOCK:
                if any(r.get("kind") == "window" and r.get("address") == a for r in load()):
                    return {"kind": "window", "address": a, "rect": rect(c), "dup": True}
            rec = _add({"kind": "window", "address": a, "pid": c.get("pid"), "class": c.get("class", ""),
                        "title": c.get("title", ""), "scope": scope, "at": time.time()})
            return dict(rec, rect=rect(c))
        time.sleep(0.1)
    return None


def own_shelf(scope: str) -> dict:
    return _add({"kind": "shelf", "scope": scope, "at": time.time()})


def own_workspace(ws_id, scope: str) -> dict | None:
    """The workspace to go back to when the step is put away (only a normal numbered one)."""
    try:
        n = int(ws_id)
    except (TypeError, ValueError):
        return None
    if n <= 0:
        return None
    with _LOCK:
        if any(r.get("kind") == "workspace" and r.get("scope") == scope for r in load()):
            return None
    return _add({"kind": "workspace", "id": n, "scope": scope, "at": time.time()})


def _proc_start(pid: int) -> str | None:
    try:
        stat = Path(f"/proc/{pid}/stat").read_text()
        return stat.rsplit(")", 1)[1].split()[19]                # field 22: starttime
    except (OSError, IndexError):
        return None


_DEMOS: dict[int, subprocess.Popen] = {}


def spawn_demo(argv: list[str], scope: str, on_exit=None) -> int:
    """Start a demo surface Welcome owns (a lock screen preview…). One per scope: the previous one goes first."""
    release(scope, kinds=("proc",))
    real = runner.resolve(argv)
    runner.log("demo " + " ".join(argv))
    d = env.wstate()
    try:
        d.mkdir(parents=True, exist_ok=True)
        out = open(d / "spawned.log", "a")
    except OSError:
        out = subprocess.DEVNULL
    try:
        p = subprocess.Popen(real, stdin=subprocess.DEVNULL, stdout=out, stderr=out, start_new_session=True)
    except OSError as e:
        runner.log(f"  -> demo failed: {e}")
        return -1
    finally:
        if out is not subprocess.DEVNULL:
            out.close()
    _add({"kind": "proc", "pid": p.pid, "start": _proc_start(p.pid), "argv": argv, "scope": scope, "at": time.time()})
    _DEMOS[p.pid] = p

    def wait():
        p.wait()
        _DEMOS.pop(p.pid, None)
        with _LOCK:
            _save([r for r in load() if not (r.get("kind") == "proc" and r.get("pid") == p.pid)])
        if on_exit:
            on_exit(p.pid, scope)
    threading.Thread(target=wait, daemon=True).start()
    return p.pid


def forget(kind: str, **match) -> None:
    with _LOCK:
        _save([r for r in load() if not (r.get("kind") == kind and all(r.get(k) == v for k, v in match.items()))])


# ------------------------------------------------------------------------------------------------ release
def _close_window(rec: dict) -> str:
    c = window(rec["address"])
    if not c:
        return "gone"
    if c.get("pid") != rec.get("pid") or c.get("class", "") != rec.get("class", ""):
        return "not ours any more (pid/class changed): left alone"
    r = runner.hypr_dispatch(f'hl.dsp.window.close({{ window = "address:{rec["address"]}" }})')
    return "closed" if r.ok else f"close failed: {r.line()}"


def _stop_proc(rec: dict) -> str:
    pid = int(rec.get("pid") or 0)
    if pid <= 0 or _proc_start(pid) is None:
        return "gone"
    if rec.get("start") and _proc_start(pid) != rec["start"]:
        return "pid reused: left alone"
    try:
        if os.getpgid(pid) == pid:
            os.killpg(pid, signal.SIGTERM)
        else:
            os.kill(pid, signal.SIGTERM)
    except OSError as e:
        return f"stop failed: {e}"
    for _ in range(20):
        if _proc_start(pid) is None:
            break
        p = _DEMOS.get(pid)
        if p is not None and p.poll() is not None:
            break
        time.sleep(0.05)
    return "stopped"


def shelf_close_argv() -> list[str] | None:
    """How to put the shelf panel away: Top Shelf's own command once it exists (REQUESTS.md), else Noctalia's
    panel IPC (the same channel Top Shelf's SUPER + X uses), never in a test world."""
    o = os.environ.get("WELCOME_SHELF_CLOSE")
    if o:
        try:
            return list(json.loads(o))
        except ValueError:
            return None
    if model.command_exists("shelf close"):
        return SHELF_CLOSE[0]
    if os.environ.get("HYPRBRO_TEST") or not env.live_allowed():
        return None
    nb = shutil.which("noctalia")
    return [nb, "msg", "panel-close", "hyprbro/topshelf:shelf"] if nb else None


def _close_shelf(rec: dict) -> str:
    argv = shelf_close_argv()
    if not argv:
        return "no way to close the shelf here"
    r = runner.run(argv, timeout=5, quiet=True)
    return "closed" if r.ok else f"close failed: {r.line()}"


def _restore_workspace(rec: dict) -> str:
    cur = _hyprctl_json("activeworkspace") or {}
    if cur.get("id") == rec["id"]:
        return "already there"
    r = runner.hypr_dispatch(f'hl.dsp.focus({{ workspace = {int(rec["id"])} }})')
    return "back" if r.ok else f"failed: {r.line()}"


_DO = {"window": _close_window, "proc": _stop_proc, "shelf": _close_shelf, "workspace": _restore_workspace}


def release(prefix: str = "", kinds: tuple[str, ...] | None = None) -> list[dict]:
    """Put away everything Welcome owns under `prefix` ("" = all). Returns what happened, per record."""
    with _LOCK:
        mine = [r for r in load() if str(r.get("scope", "")).startswith(prefix) and (kinds is None or r.get("kind") in kinds)]
    done = []
    # windows and demos first, the workspace last (closing a window can move focus). A record leaves the list only
    # once it was acted on, so a release cut short (the UI quitting kills the engine) is finished by the janitor.
    for rec in sorted(mine, key=lambda r: r.get("kind") == "workspace"):
        try:
            how = _DO[rec["kind"]](rec)
        except Exception as e:                           # noqa: BLE001 - cleanup must never stop halfway
            how = f"error: {e}"
        with _LOCK:
            _save([r for r in load() if r != rec])
        runner.log(f"put away {rec['kind']} {rec.get('address') or rec.get('pid') or rec.get('id') or ''} ({rec.get('scope')}): {how}")
        done.append(dict(rec, result=how))
    return done


def open_count(prefix: str) -> int:
    """How many owned windows/demos under `prefix` are still there."""
    n = 0
    for r in load():
        if not str(r.get("scope", "")).startswith(prefix):
            continue
        if r["kind"] == "window" and window(r["address"]):
            n += 1
        elif r["kind"] == "proc" and _proc_start(int(r.get("pid") or 0)):
            n += 1
    return n


# ------------------------------------------------------------------------------------------------ janitor
def start_janitor() -> int | None:
    """A watcher in its own session: when the engine goes away for any reason (quit, crash, SIGKILL of the UI and
    the engine), it releases whatever Welcome still owns. Returns the write end the engine keeps open."""
    if os.environ.get("WELCOME_NO_JANITOR") == "1":
        return None
    r, w = os.pipe()
    try:
        subprocess.Popen([sys.executable, "-I", str(env.WELCOME_DIR / "lib" / "welcome" / "__main__.py"), "janitor", str(r)],
                         pass_fds=(r,), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)
    except OSError:
        os.close(r)
        os.close(w)
        return None
    os.close(r)
    return w


def janitor_main(fd: int) -> int:
    signal.signal(signal.SIGTERM, signal.SIG_IGN)       # the UI's process group may be told to stop: we finish first
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    try:
        while os.read(fd, 64):
            pass
    except OSError:
        pass
    if load():
        release("")
    return 0
