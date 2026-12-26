"""Inputs: power source (sysfs), games (Hyprland client list), Hyprland instance discovery + sockets.
Pure where possible so tests can feed fake sysfs trees and fake client lists."""
import json
import os
import re
import socket
from pathlib import Path

from . import env


# ------------------------------------------------------------------------------------- power
def sysfs_root() -> Path:
    return Path(os.environ.get("HYPRBRO_SEND_SYSFS", "/sys/class/power_supply"))


def _read(p: Path) -> str:
    try:
        return p.read_text().strip()
    except OSError:
        return ""


def sysfs_on_ac(root: Path | None = None) -> tuple[bool | None, str]:
    """True on AC, False on battery, None = can't tell (no supplies: a desktop -> caller treats as AC).
    A supply that powers the system (scope != Device) of type Mains/USB/Wireless with online=1 means AC;
    if none exists but a system battery is Discharging -> battery."""
    root = root or sysfs_root()
    try:
        entries = sorted(root.iterdir())
    except OSError:
        return None, f"no {root}"
    adapters, batteries = [], []
    for d in entries:
        typ, scope = _read(d / "type"), _read(d / "scope")
        if scope == "Device":
            continue
        if typ in ("Mains", "USB", "Wireless", "BrickID"):
            adapters.append((d.name, _read(d / "online") == "1"))
        elif typ == "Battery":
            batteries.append((d.name, _read(d / "status")))
    if any(on for _n, on in adapters):
        return True, "adapter " + ",".join(n for n, on in adapters if on) + " online"
    if adapters:
        return False, "adapter " + ",".join(n for n, _ in adapters) + " offline"
    if any(st == "Discharging" for _n, st in batteries):
        return False, "battery discharging (no adapter listed)"
    if batteries:
        return True, "battery not discharging"
    return None, "no power supplies (desktop?)"


def battery(root: Path | None = None) -> int | None:
    """How full this computer's batteries are, in percent. None without one."""
    root = root or sysfs_root()
    try:
        full = [int(_read(d / "capacity")) for d in sorted(root.iterdir())
                if _read(d / "type") == "Battery" and _read(d / "scope") != "Device" and _read(d / "capacity").isdigit()]
    except OSError:
        return None
    return round(sum(full) / len(full)) if full else None


# ------------------------------------------------------------------------------------- temperature
def cpu_temp_sensor(spec: str = "auto") -> Path | None:
    """The CPU package temperature file: the configured path, else the x86_pkg_temp / TCPU thermal zone,
    coretemp 'Package id 0', k10temp/zenpower 'Tctl'/'Tdie', a cpu_thermal zone. HYPRBRO_SEND_THERMAL = a
    fake file for tests."""
    fake = os.environ.get("HYPRBRO_SEND_THERMAL")
    if fake:
        return Path(fake)
    if spec and spec != "auto":
        return Path(spec)
    zones = Path("/sys/class/thermal")
    for want in ("x86_pkg_temp", "TCPU", "cpu_thermal", "cpu-thermal"):
        for z in sorted(zones.glob("thermal_zone*")):
            if _read(z / "type") == want and (z / "temp").exists():
                return z / "temp"
    for hw in sorted(Path("/sys/class/hwmon").glob("hwmon*")):
        name = _read(hw / "name")
        if name not in ("coretemp", "k10temp", "zenpower"):
            continue
        for lab in sorted(hw.glob("temp*_label")):
            if _read(lab) in ("Package id 0", "Tctl", "Tdie"):
                return lab.with_name(lab.name.replace("_label", "_input"))
    return None


def cpu_temp(sensor: Path | None) -> float | None:
    """Degrees C (sysfs gives millidegrees)."""
    if sensor is None:
        return None
    v = _read(sensor)
    try:
        x = float(v)
    except ValueError:
        return None
    return x / 1000.0 if x > 200 else x


# ------------------------------------------------------------------------------------- Hyprland
def hypr_dir() -> Path:
    return env.runtime_dir() / "hypr"


def _alive(sig: str) -> bool:
    lock = hypr_dir() / sig / "hyprland.lock"
    try:
        pid = lock.read_text().split()[0]
    except (OSError, IndexError):
        return False
    return _read(Path(f"/proc/{pid}/comm")) == "Hyprland" and (hypr_dir() / sig / ".socket2.sock").exists()


def _wl_socket(sig: str) -> str:
    try:
        lines = (hypr_dir() / sig / "hyprland.lock").read_text().split()
        return lines[1] if len(lines) > 1 else ""
    except OSError:
        return ""


def find_instance() -> str | None:
    """HYPRBRO_HYPR_SIG (tests) > live $HYPRLAND_INSTANCE_SIGNATURE > the instance on $WAYLAND_DISPLAY >
    newest live instance (after a Hyprland restart our environment holds a stale signature)."""
    forced = os.environ.get("HYPRBRO_HYPR_SIG")
    if forced:
        return forced if (hypr_dir() / forced / ".socket2.sock").exists() else None
    sig = os.environ.get("HYPRLAND_INSTANCE_SIGNATURE")
    if sig and _alive(sig):
        return sig
    try:
        cands = [d.name for d in hypr_dir().iterdir() if d.is_dir() and _alive(d.name)]
    except OSError:
        return None
    if not cands:
        return None
    wl = os.environ.get("WAYLAND_DISPLAY", "")
    same = [c for c in cands if wl and _wl_socket(c) == wl]
    pool = same or cands
    return max(pool, key=lambda c: (hypr_dir() / c / "hyprland.lock").stat().st_mtime)


def request(sig: str, cmd: str, timeout: float = 2.0) -> str:
    """One socket1 request (e.g. 'j/clients')."""
    path = hypr_dir() / sig / ".socket.sock"
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
        s.settimeout(timeout)
        s.connect(str(path))
        s.sendall(cmd.encode())
        chunks = []
        while True:
            b = s.recv(65536)
            if not b:
                break
            chunks.append(b)
    return b"".join(chunks).decode(errors="replace")


def clients(sig: str) -> list[dict]:
    try:
        data = json.loads(request(sig, "j/clients"))
        return data if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


# ------------------------------------------------------------------------------------- games
def steam_game_env(pid: int) -> bool:
    """Process launched by Steam as a game: SteamGameId (non-empty, not 0) in its environment."""
    try:
        with open(f"/proc/{pid}/environ", "rb") as f:
            data = f.read(262144)
    except OSError:
        return False
    for var in data.split(b"\0"):
        if var.startswith(b"SteamGameId="):
            v = var[12:]
            return bool(v) and v != b"0"
    return False


def find_games(cls_list: list[dict], gcfg: dict, env_check=steam_game_env, gamemode_clients: int = 0) -> list[dict]:
    """Windows that look like games -> [{class, title, reason, address}]. gcfg = config['games'].
    Zone asks the compositor whether one of these addresses is in front."""
    rx_game = [re.compile(r) for r in gcfg.get("classes") or []]
    rx_skip = [re.compile(r) for r in gcfg.get("ignore_classes") or []]
    ws_names = set(gcfg.get("workspaces") or [])
    fs_mode = gcfg.get("fullscreen", "tearing")
    out = []
    for c in cls_list:
        if not isinstance(c, dict) or c.get("mapped") is False:
            continue
        cls = str(c.get("class") or c.get("initialClass") or "")
        title = str(c.get("title") or "")[:60]
        if any(r.search(cls) for r in rx_skip):
            continue
        reason = None
        if any(r.search(cls) for r in rx_game):
            reason = "window class matches"
        elif gcfg.get("content_type", True) and c.get("contentType") == "game":
            reason = "content type 'game'"
        elif ws_names and ((c.get("workspace") or {}).get("name") in ws_names):
            reason = f"on workspace {(c.get('workspace') or {}).get('name')!r}"
        elif fs_mode != "off" and c.get("fullscreen") in (2, 3) and \
                (fs_mode == "any" or c.get("tearingHint") is True):
            reason = "fullscreen" + (" with tearing" if fs_mode == "tearing" else "")
        elif gcfg.get("steam_env", True) and isinstance(c.get("pid"), int) and c["pid"] > 0 and env_check(c["pid"]):
            reason = "started by Steam"
        if reason:
            out.append({"class": cls, "title": title, "reason": reason, "address": str(c.get("address") or "")})
    if gcfg.get("gamemode", True) and gamemode_clients > 0:
        out.append({"class": "(gamemode)", "title": "", "reason": f"{gamemode_clients} GameMode client(s)"})
    return out
