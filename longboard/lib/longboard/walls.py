"""Per-workspace wallpapers: the state file other components read, the workspace -> panel rule, and
the Noctalia side (one `noctalia msg wallpaper-set <connector> <path>` per monitor whose panel changed).

Contract (also in SCHEMA.md): $HYPRBRO_STATE/wallpapers.json, written on every deck ride:
  {"version": 1, "deck": "golden-era", "mode": "single|continuation|variants", "rule": "cycle|first",
   "cycle": [abs paths, panel 1 first], "by_workspace": {"1": path, ... "10": path},
   "transition_ms": 300, "fallback": path}
Rule: workspace id k >= 1 shows cycle[(k-1) % N] ("first": cycle[0] beyond N); named/special workspaces
(id < 1) keep whatever their monitor shows. Each monitor follows its own active workspace, so with
Hyprland's usual workspaces-per-monitor layout (1-3 on the first, 4-6 on the second, …) every monitor runs
through the whole set.

Why Noctalia and not our own wallpaper layer: Noctalia already owns the background (its lock screen, backdrop
blur and panels sample it). Its `wallpaper-set` (src/config/config_overrides.cpp ConfigService::setWallpaperPath)
writes settings.toml but skips the echo of its own write, so a switch costs no config reload and no bar
rebuild; it triggers the wallpaper transition, the backdrop and lock-screen refresh, and a palette
regeneration ONLY when [theme] source = "wallpaper". So per-workspace mode always pins a static palette
(a 'frozen' wallpaper palette generated once from panel 1 with `noctalia theme`).
"""
import json
import os
import shutil
import subprocess
from pathlib import Path

from . import deck as deckmod, env

WORKSPACES = 10


def state_file() -> Path:
    return env.state_dir() / "wallpapers.json"


def build(deck: dict) -> dict:
    ws = deck.get("wallpapers") or {}
    mode = ws.get("mode", "single")
    cycle = [p for p in deckmod.wallpaper_set(deck) if p]
    if mode != "single" and not (ws.get(mode) or []):
        mode = "single"
    rule = ws.get("rule", "cycle")
    by = {}
    for k in range(1, WORKSPACES + 1):
        if cycle:
            by[str(k)] = cycle[(k - 1) % len(cycle)] if rule == "cycle" or k <= len(cycle) else cycle[0]
    return {"version": 1, "deck": deck.get("name"), "mode": mode, "rule": rule, "cycle": cycle,
            "by_workspace": by, "transition_ms": int(ws.get("transition_ms", 300)),
            "fallback": deck.get("wallpaper") or (cycle[0] if cycle else ""),
            "set_wallpaper": (deck.get("noctalia") or {}).get("set_wallpaper", True)}


def write_state(deck: dict, monitors: list[dict] | None = None) -> dict:
    st = build(deck)
    if st["mode"] != "single":
        mons = monitors if monitors is not None else hypr_monitors()
        disp = display_copies(st["cycle"], mons)
        if disp:
            st["display"] = disp
    env.write_if_changed(state_file(), json.dumps(st, indent=2) + "\n")
    return st


def target_size(monitors: list[dict]) -> tuple[int, int] | None:
    """Pixel size of the largest output (what Noctalia decodes each wallpaper down to)."""
    best = None
    for m in monitors:
        w, h = int(m.get("width") or 0), int(m.get("height") or 0)
        if (m.get("transform") or 0) % 2 == 1:
            w, h = h, w
        if w and h and (best is None or w * h > best[0] * best[1]):
            best = (w, h)
    return best


def display_copies(cycle: list[str], monitors: list[dict]) -> list[str] | None:
    """Copies of the panels at the largest output's size, in the wallpaper store (display/<hash>-<W>x<H>.jpg, by
    content, so they survive releases and cache cleaning). Measured in a nested session with Noctalia 5.6: a switch
    to a 4K JPEG costs Noctalia ~190 ms CPU (decode + downscale), to a 1080p copy ~32 ms. None = use the originals
    (no scaler, unknown outputs, or an output as large as the panels)."""
    from . import store
    size = target_size(monitors)
    if not size or not cycle:
        return None
    out = []
    for src in cycle:
        p = store.display(src, size)
        if p is None:
            return None
        out.append(str(p))
    store.flush()
    return out


def read_state() -> dict:
    try:
        d = json.loads(state_file().read_text())
        if not isinstance(d, dict):
            return {}
        if isinstance(d.get("deck"), str):  # a deck renamed since this was saved keeps its pictures
            from . import deck as _deck
            d["deck"] = _deck.canonical(d["deck"])
        return d
    except (OSError, ValueError):
        return {}


def panel_for(st: dict, workspace_id) -> str | None:
    """The image a workspace shows (None = leave that monitor alone); the output-sized copy when there is one."""
    try:
        k = int(workspace_id)
    except (TypeError, ValueError):
        return None
    cycle = st.get("display") or st.get("cycle") or []
    if st.get("display") and not all(os.path.isfile(p) for p in st["display"]):
        cycle = st.get("cycle") or []
    if k < 1 or not cycle:
        return None
    if st.get("rule", "cycle") == "first" and k > len(cycle):
        return cycle[0]
    return cycle[(k - 1) % len(cycle)]


def desired(st: dict, monitors: list[dict]) -> dict[str, str]:
    """{connector: image} for Hyprland's `j/monitors` list (only monitors on a numbered workspace)."""
    out = {}
    if st.get("mode", "single") == "single" or not st.get("set_wallpaper", True):
        return out
    for m in monitors:
        name = m.get("name")
        aw = (m.get("activeWorkspace") or {}).get("id")
        img = panel_for(st, aw)
        if name and img:
            out[name] = img
    return out


def noctalia_exe() -> str | None:
    return os.environ.get("HYPRBRO_NOCTALIA") or shutil.which("noctalia")


def set_wallpaper(connector: str | None, path: str, timeout: float = 3.0) -> bool:
    from . import noctalia
    exe = noctalia_exe()
    if not exe or not noctalia.ipc_ok()[0]:      # only OUR home's Noctalia (incident 2026-11-25, noctalia.py)
        return False
    args = [exe, "msg", "wallpaper-set"] + ([connector] if connector else []) + [path]
    try:
        return subprocess.run(args, capture_output=True, timeout=timeout).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


class Follower:
    """Keeps every monitor's wallpaper on its active workspace's panel. Driven by Hyprland events (hosted
    by bro-sendd's select loop; no thread, no timer): call sync(monitors) after workspace/monitor events."""

    def __init__(self):
        self.applied: dict[str, str] = {}
        self.st = read_state()
        self.mtime = self._mtime()

    @staticmethod
    def _mtime() -> float:
        try:
            return state_file().stat().st_mtime
        except OSError:
            return 0.0

    def reload(self) -> None:
        self.st = read_state()
        self.mtime = self._mtime()
        self.applied.clear()          # a new deck / mode: put every monitor right again

    def active(self) -> bool:
        m = self._mtime()
        if m != self.mtime:
            self.reload()
        return self.st.get("set_wallpaper", True) and self.st.get("mode", "single") != "single"

    @staticmethod
    def kickflip_draws(sig: str | None) -> bool:
        """Kickflip's `walls` draws the per-workspace wallpapers natively on this Hyprland instance (in the same frame
        the workspace becomes visible, through every transition). Then Noctalia's wallpaper is only the fallback under
        it: switching it on every workspace event would be invisible work, so the daemon parks it on the current panel
        a few seconds after the last switch instead (so a bail / unload / crash still shows the right picture).
        Contract: $HYPRBRO_STATE/kickflip/walls.json names the Hyprland instance while walls is active; kickflip removes
        it when walls turns off or the plugin unloads, and a stale file from another (crashed) instance never counts."""
        if not sig:
            return False
        try:
            d = json.loads((env.state_dir() / "kickflip" / "walls.json").read_text())
        except (OSError, ValueError):
            return False
        return isinstance(d, dict) and d.get("instance") == sig

    def sync(self, monitors: list[dict], log=None) -> list[tuple[str, str]]:
        from . import noctalia
        if not self.active() or noctalia.worn():     # what is tried on in Studio stays until it ends
            return []
        changed = []
        for conn, img in desired(self.st, monitors).items():
            if self.applied.get(conn) == img:
                continue
            if set_wallpaper(conn, img):
                self.applied[conn] = img
                changed.append((conn, img))
        if changed and log:
            log("wallpapers: " + ", ".join(f"{c} -> {Path(i).name}" for c, i in changed))
        return changed


def hypr_monitors(timeout: float = 2.0) -> list[dict]:
    """`hyprctl -j monitors` of the session (read-only)."""
    sig = os.environ.get("HYPRBRO_HYPR_SIG") or os.environ.get("HYPRLAND_INSTANCE_SIGNATURE")
    exe = os.environ.get("HYPRBRO_HYPRCTL") or shutil.which("hyprctl")
    if not exe or not sig:
        return []
    try:
        r = subprocess.run([exe, "-i", sig, "-j", "monitors"], capture_output=True, text=True, timeout=timeout)
        data = json.loads(r.stdout)
        return data if isinstance(data, list) else []
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return []


def nudge_follower() -> None:
    """Tell THIS home's bro-sendd that wallpapers.json changed. SIGHUP (reload config + pin + wallpapers) is
    handled by every daemon version; a sandbox HOME's daemon has its own pid file, so a test never reaches
    the live one (send/lib/send/daemon.py pid_name)."""
    import hashlib
    import signal
    name = "sendd.pid"
    if env.sandboxed():
        name = "sendd-" + hashlib.sha1(os.path.realpath(str(env.state_dir())).encode()).hexdigest()[:10] + ".pid"
    pidf = Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")) / "hyprbro" / name
    try:
        pid = int(pidf.read_text().strip())
        if b"sendd" in Path(f"/proc/{pid}/cmdline").read_bytes():
            os.kill(pid, signal.SIGHUP)
    except (OSError, ValueError):
        pass
