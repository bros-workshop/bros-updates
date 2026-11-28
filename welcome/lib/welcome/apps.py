"""Apps: the catalog (welcome/data/apps.json) + the install backend.

Interface (what the UI and the real backend share):
    catalog()              bundles with items: installed?, size (exact on this machine when pacman can say),
                           where it comes from (on the stick / needs internet), BrOS pick
    queue(ids)             add items to the install queue (returns the queue)
    status()               {"items": {id: {"state": queued|downloading|installing|done|failed|canceled,
                           "progress": 0..1, "why": str}}, "backend": "stub"|"real", "steam": {...}}
    cancel(id)

Two backends behind one interface:
- **real**: the BrOS installer's `/usr/lib/bros-install/app-queue` (installer/apps/: per-user systemd jobs, pkexec for
  the signed package closure, the stick's cache first, Craft from the stick, Steam's `-silent` pre-warm on a hidden
  special workspace, `sign-in` = Steam's own window brought forward). Used whenever it is installed.
- **stub**: everywhere else (a dev machine, tests): simulates progress from each item's size, labeled "demo", installs
  nothing. `WELCOME_APPS_BACKEND=stub|real` forces one; `WELCOME_APP_QUEUE` points the tests at a stand-in.

Steam sign-in is Steam's: Welcome only brings Steam's own login window forward (`app-queue sign-in`, or `steam` on a
machine without the backend). It never shows a password field, never sees, stores or logs a Steam credential."""
from __future__ import annotations

import json
import os
import subprocess
import time
from pathlib import Path

from . import env, picks as pickdata, runner

APP_QUEUE = "/usr/lib/bros-install/app-queue"

STUB_MBPS = 18.0          # simulated download speed
STUB_INSTALL_S = 1.5      # simulated install time per item


def catalog_data() -> dict:
    return json.loads((env.DATA / "apps.json").read_text())


def _installed_packages(names: list[str]) -> set[str]:
    if not names or not runner.which("pacman"):
        return set()
    try:
        p = subprocess.run(["pacman", "-Qq", *names], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return set()
    return set(p.stdout.split())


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
    return all((Path("/usr/local/bin") / f).exists() or (bindir / f).exists() for f in it.get("files", []))


def stick_dir() -> Path | None:
    """The BrOS stick's payload dir when it is mounted (first-boot mounts it read-only)."""
    for base in (os.environ.get("BROS_STICK"), f"/run/media/{os.environ.get('USER', '')}/BrOS"):
        if base and Path(base, "bros").is_dir():
            return Path(base, "bros")
    media = Path("/var/lib/bros-install/media")
    return media if media.is_dir() and not os.environ.get("HYPRBRO_TEST") else None


def catalog() -> dict:
    data = catalog_data()
    pkgs = [p for b in data["bundles"] for it in b["items"] for p in it.get("packages", [])]
    have = _installed_packages(pkgs)
    stick = stick_dir()
    picks = set(pickdata.value(pickdata.load(), "apps", "items") or data.get("picks", []))
    real = {}
    if backend_name() == "real":
        try:
            real = _aq("catalog")
        except (RuntimeError, ValueError):
            real = {}
    out = []
    for b in data["bundles"]:
        items = []
        for it in b["items"]:
            if it.get("source") == "stick":
                inst = _craft_installed(it)
                where = "stick" if stick else "stick-missing"
            else:
                inst = bool(it.get("packages")) and all(p in have for p in it["packages"])
                where = "network" if it.get("network_only") else ("stick" if stick and _in_cache(stick, it) else "network")
            items.append({**it, "installed": inst, "where": where, "pick": it["id"] in picks, **real.get(it["id"], {})})
        out.append({**{k: v for k, v in b.items() if k != "items"}, "items": items})
    return {"bundles": out, "backend": backend_name(), "stick": str(stick) if stick else None}


def _in_cache(stick: Path, it: dict) -> bool:
    lst = stick / "offline-packages.list"
    try:
        names = set(lst.read_text().split())
    except OSError:
        return False
    return all(p in names for p in it.get("packages", []))


def backend_name() -> str:
    forced = os.environ.get("WELCOME_APPS_BACKEND")
    if forced in ("real", "stub"):
        return forced
    return "real" if Path(app_queue()).is_file() and os.access(app_queue(), os.X_OK) else "stub"


def _qfile() -> Path:
    return env.wstate() / "apps-queue.json"


def _load() -> dict:
    return env.read_json(_qfile(), {"items": {}, "order": []}) or {"items": {}, "order": []}


def _items_by_id() -> dict:
    return {it["id"]: it for b in catalog_data()["bundles"] for it in b["items"]}


def queue(ids: list[str]) -> dict:
    if backend_name() == "real":
        return with_signin(_aq("queue", *ids))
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
    q["order"].sort(key=lambda x: (0 if known.get(x, {}).get("steam") else 1 if known.get(x, {}).get("default_with") == "steam" else 2))
    env.write_json(_qfile(), q)
    runner.log("apps queue " + " ".join(ids))
    return status()


def cancel(i: str) -> dict:
    if backend_name() == "real":
        return with_signin(_aq("cancel", i))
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


def steam_installed() -> bool:
    return bool(runner.which("steam"))


def with_signin(st: dict) -> dict:
    steam = dict(st.get("steam") or {})
    steam["signed_in"] = steam_signed_in()
    steam["installed"] = steam_installed() or (st.get("items", {}).get("steam", {}).get("state") == "done")
    st["steam"] = steam
    return st


def sign_in() -> dict:
    """Bring Steam's own sign-in window forward. Steam takes the username and password; Welcome never does."""
    if backend_name() == "real":
        p = subprocess.run([app_queue(), "sign-in"], capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
        if p.returncode:
            raise RuntimeError("Couldn't open Steam: " + ((p.stderr or "").strip().splitlines() or ["the app installer said no"])[-1])
        return {"opened": "app-queue"}
    if steam_installed():
        if not env.live_allowed():
            return {"opened": "dry"}
        pid = runner.spawn(["systemd-run", "--user", "--quiet", "--collect", "steam"] if runner.which("systemd-run") else ["steam"])
        return {"opened": "steam", "pid": pid}
    raise RuntimeError("Install Steam first (Gaming, above).")


def status() -> dict:
    if backend_name() == "real":
        return with_signin(_aq("status"))
    return with_signin(_stub_status())


def _stub_status() -> dict:
    """Stub: progress simulated from size and time, one item at a time, in queue order."""
    q = _load()
    t0 = None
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
        t0 = t0 or start
    total = len([v for v in out.values() if v["state"] != "canceled"])
    done = len([v for v in out.values() if v["state"] == "done"])
    steam = {"sign_in": "steam-client"}
    if "steam" in out:
        s = out["steam"]
        steam["package"] = s["state"]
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
