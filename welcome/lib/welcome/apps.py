"""Welcome's release-provisioned Steam handoff and user-owned Craft installer."""
from __future__ import annotations

import json
import os
import subprocess
import time
from pathlib import Path

from . import env, from_windows, picks as pickdata, runner

APP_QUEUE = "/usr/lib/bros-install/app-queue"
CRAFT = {"wordcraft", "deckcraft", "gridcraft"}
STEAM_UNAVAILABLE = "Steam is unavailable on this BrOS installation."

STUB_MBPS = 18.0          # simulated download speed
STUB_INSTALL_S = 1.5      # simulated install time per item


def catalog_data() -> dict:
    return json.loads((env.DATA / "apps.json").read_text())


def app_queue() -> str:
    return os.environ.get("WELCOME_APP_QUEUE") or APP_QUEUE


def _aq(*args: str, timeout: float = 60):
    """Run the installer's app-queue and parse its JSON (raises RuntimeError with its own message)."""
    try:
        p = subprocess.run([app_queue(), *args], capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise RuntimeError(f"app installer: {e}")
    if p.returncode:
        raise RuntimeError((p.stderr or p.stdout or f"app installer exit {p.returncode}").strip().splitlines()[-1])
    return json.loads(p.stdout) if p.stdout.strip() else {}


def _craft_installed(it: dict) -> bool:
    bindir = env.home() / ".local" / "bin"
    return all((bindir / f).is_file() for f in it["files"])


def catalog() -> dict:
    data = catalog_data()
    backend = backend_name()
    picks = set(pickdata.value(pickdata.load(), "apps", "items") or data.get("picks", []))
    real = {}
    if backend == "real":
        try:
            real = _aq("catalog")
        except (RuntimeError, ValueError):
            pass
    out = from_windows.catalog()
    for bundle in data["bundles"]:
        items = []
        for it in bundle["items"]:
            app = it["id"]
            if app not in CRAFT | {"steam"}:
                continue
            entry = real.get(app, {})
            if app == "steam":
                installed = entry.get("installed") is True
                available = installed or backend == "stub"
                where = "release"
            else:
                installed = _craft_installed(it)
                where = entry.get("where", "stick" if backend == "stub" else "stick-missing")
                available = installed or where == "stick"
            items.append({**it, "installed": installed, "available": available, "where": where,
                          "pick": app in picks and available})
        if items:
            out.append({**bundle, "items": items})
    return {"bundles": out, "backend": backend}


def backend_name() -> str:
    forced = os.environ.get("WELCOME_APPS_BACKEND")
    if forced in ("real", "stub"):
        return forced
    return "real" if Path(app_queue()).is_file() and os.access(app_queue(), os.X_OK) else "unavailable"


def _qfile() -> Path:
    return env.wstate() / "apps-queue.json"


def _load() -> dict:
    value = env.read_json(_qfile(), {}) or {}
    known = CRAFT | {"steam"}
    items = {app: item for app, item in value.get("items", {}).items() if app in known}
    return {"items": items, "order": [app for app in value.get("order", []) if app in items]}


def _items_by_id() -> dict:
    return {it["id"]: it for b in catalog_data()["bundles"] for it in b["items"]}


def queue(ids: list[str]) -> dict:
    windows = [app for app in ids if app in from_windows.offered()]
    rest = [app for app in ids if app not in windows]
    if windows:
        if rest:
            queue(rest)   # says no before anything is downloaded
        from_windows.queue(windows)
        return status()
    backend = backend_name()
    if not set(ids) <= CRAFT | {"steam"}:
        raise ValueError("Open Apps to find and install more apps.")
    if "steam" in ids and backend != "stub":
        raise ValueError(STEAM_UNAVAILABLE if not status()["steam"]["installed"]
                         else "Use Steam’s sign-in button to open Steam.")
    if backend == "real":
        return with_signin(_aq("queue", *ids))
    if backend != "stub":
        raise ValueError("The Craft installer is unavailable on this BrOS installation.")
    q = _load()
    known = _items_by_id()
    now = time.time()
    for i in ids:
        if i not in known:
            raise ValueError(f"unknown app {i}")
        if i in q["items"] and q["items"][i]["state"] not in ("failed", "canceled"):
            continue
        q["items"][i] = {"state": "queued", "queued_at": now, "size_mb": known[i].get("size_mb", 50)}
        if i not in q["order"]:
            q["order"].append(i)
    # Steam first: its own first-run download is the slow part
    q["order"].sort(key=lambda app: app != "steam")
    env.write_json(_qfile(), q)
    runner.log("apps queue " + " ".join(ids))
    return status()


def cancel(i: str) -> dict:
    if i not in CRAFT | {"steam"}:
        raise ValueError("Open Apps to manage other apps.")
    if backend_name() == "real" and i in CRAFT:
        return with_signin(_aq("cancel", i))
    if backend_name() != "stub":
        return status()
    q = _load()
    if i in q["items"] and q["items"][i]["state"] in ("queued", "downloading"):
        q["items"][i]["state"] = "canceled"
        env.write_json(_qfile(), q)
    return status()


def steam_signed_in() -> bool:
    """Is any account remembered by the Steam client here? Read-only; only the yes/no leaves this function."""
    f = env.home() / ".local/share/Steam/config/loginusers.vdf"
    try:
        return '"AccountName"' in f.read_text(errors="replace")
    except OSError:
        return False


def with_signin(st: dict) -> dict:
    more = from_windows.status()
    if more:
        items = st["items"] = {**(st.get("items") or {}), **more}
        wanted = [item for item in items.values() if item["state"] != "canceled"]
        st.update(total=len(wanted), done=sum(item["state"] == "done" for item in wanted),
                  progress=round(sum(item.get("progress", 0) for item in wanted) / len(wanted), 3))
    steam = dict(st.get("steam") or {})
    steam["installed"] = steam.get("installed") is True
    steam["signed_in"] = steam["installed"] and not st.get("demo") and steam_signed_in()
    st["steam"] = steam
    return st


def sign_in() -> dict:
    """Steam itself opens its sign-in window."""
    backend = backend_name()
    if backend == "real":
        if not status()["steam"]["installed"]:
            raise RuntimeError(STEAM_UNAVAILABLE)
        _aq("sign-in")
        return {"opened": "app-queue"}
    if backend == "stub" and status()["steam"]["installed"]:
        return {"opened": "dry"}
    raise RuntimeError(STEAM_UNAVAILABLE)


def status() -> dict:
    backend = backend_name()
    if backend == "real":
        return with_signin(_aq("status"))
    if backend == "stub":
        return with_signin(_stub_status())
    return with_signin({"backend": backend, "items": {}, "total": 0, "done": 0, "progress": 0,
                        "steam": {"prewarm": "unavailable"}})


def _stub_status() -> dict:
    """Stub: progress simulated from size and time, one item at a time, in queue order."""
    q = _load()
    out = {}
    clock = None
    for i in q["order"]:
        it = q["items"].get(i)
        if not it or it["state"] == "canceled":
            out[i] = {"state": "canceled", "progress": 0, "why": ""}
            continue
        start = max(it["queued_at"], clock or it["queued_at"])
        dl = it["size_mb"] / STUB_MBPS
        dur = dl + STUB_INSTALL_S
        el = time.time() - start
        if el < 0:
            st, pr = "queued", 0.0
        elif el < dl:
            st, pr = "downloading", el / dur
        elif el < dur:
            st, pr = "installing", el / dur
        else:
            st, pr = "done", 1.0
        out[i] = {"state": st, "progress": round(pr, 3), "why": ""}
        clock = start + dur
    total = len([v for v in out.values() if v["state"] != "canceled"])
    done = len([v for v in out.values() if v["state"] == "done"])
    steam = {"sign_in": "steam-client"}
    if "steam" in out:
        s = out["steam"]
        steam.update(package=s["state"], installed=s["state"] == "done")
        if s["state"] == "done":
            # the demo walks through the real backend's phases so the card can be seen (nothing is started)
            since = time.time() - (q["items"]["steam"]["queued_at"] + q["items"]["steam"]["size_mb"] / STUB_MBPS + STUB_INSTALL_S)
            pct = min(100, int(since * 9))
            steam.update(prewarm="started", client_phase="ready" if pct >= 100 else "downloading", percent=pct)
        else:
            steam["prewarm"] = "waiting"
    return {"backend": backend_name(), "items": out, "total": total, "done": done,
            "progress": round(sum(v["progress"] for v in out.values() if v["state"] != "canceled") / total, 3) if total else 0,
            "steam": steam, "demo": backend_name() == "stub"}


def _offer_wordcraft(message, *, install=False):
    import gi
    gi.require_version("Gtk", "4.0")
    from gi.repository import GLib, Gtk
    loop = GLib.MainLoop()
    dialog = Gtk.AlertDialog(message=message, buttons=["Open Pad", "Add WordCraft"] if install else ["Open Pad"],
                             cancel_button=-1)
    choice = None

    def answered(source, result):
        nonlocal choice
        try:
            choice = source.choose_finish(result)
        except GLib.Error:
            pass  # Dismissed without choosing.
        loop.quit()

    dialog.choose(None, None, answered)
    loop.run()
    return choice


def open_wordcraft():
    """Use Welcome's offline queue only after an explicit choice."""
    import shutil
    local = env.home() / ".local/bin/wordcraft"
    executable = str(local) if local.is_file() and os.access(local, os.X_OK) else shutil.which("wordcraft")
    if executable:
        os.execl(executable, executable)
    try:
        available = backend_name() == "real" and _aq("catalog").get("wordcraft", {}).get("where") == "stick"
    except (RuntimeError, ValueError):
        available = False
    if available:
        choice = _offer_wordcraft("Add WordCraft from this computer and open it?", install=True)
        if choice == 1:
            try:
                item = _aq("queue", "wordcraft")
                deadline = time.monotonic() + 120
                while time.monotonic() < deadline:
                    state = item["items"]["wordcraft"]["state"]
                    if state == "done":
                        os.execl(local, str(local))
                    if state not in ("queued", "installing"):
                        break
                    time.sleep(.5)
                    item = _aq("status")
            except (OSError, RuntimeError, ValueError, KeyError):
                pass
            choice = _offer_wordcraft("WordCraft didn’t open. Check the installation in Welcome.")
        if choice != 0:
            return 0
    os.execlp("bro", "bro", "pad")
