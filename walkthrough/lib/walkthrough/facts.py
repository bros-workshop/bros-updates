"""Facts about this machine, read at the moment the tutorial plays: cheap reads only (no du, no network, no root).

Every fact is a string ("" when unknown). `{name}` in a chapter's text is filled from here; a beat that
`needs = { fact = "name" }` is dropped when the fact is empty. HYPRBRO_WALK_FS (tests) points the reads at a
fake root."""
from __future__ import annotations

import os
import pwd
import re
import socket
from pathlib import Path

from . import env

FS = Path(os.environ.get("HYPRBRO_WALK_FS", "/"))


def _p(path: str) -> Path:
    return FS / path.lstrip("/")


def _read(path: str, limit: int = 65536) -> str:
    try:
        with open(_p(path), errors="replace") as f:
            return f.read(limit)
    except OSError:
        return ""


def _count(path: str, pred=None) -> int:
    try:
        names = os.listdir(_p(path))
    except OSError:
        return 0
    return sum(1 for n in names if pred is None or pred(n))


def mounts() -> list[tuple[str, str, str]]:
    out = []
    for line in _read("/proc/mounts", 1 << 20).splitlines():
        parts = line.split()
        if len(parts) >= 3:
            out.append((parts[0], parts[1].replace("\\040", " "), parts[2]))
    return out


def fstype(target: str) -> str:
    best, typ = "", ""
    for _src, mnt, t in mounts():
        if (target == mnt or target.startswith(mnt.rstrip("/") + "/")) and len(mnt) >= len(best):
            best, typ = mnt, t
    return typ


def root_disk() -> tuple[str, list[str]]:
    """The disk that holds / (e.g. nvme0n1) and its partitions, from /proc/mounts and /sys/class/block."""
    src = ""
    for s, mnt, _t in mounts():
        if mnt == "/" and s.startswith("/dev/"):
            src = s
    name = os.path.basename(src)
    m = re.match(r"(nvme\d+n\d+|mmcblk\d+|[shv]d[a-z]+)", name)
    if src.startswith("/dev/mapper/") or not m:
        # encrypted or LVM: fall back to the first real disk
        try:
            disks = sorted(d for d in os.listdir(_p("/sys/block")) if re.match(r"(nvme\d+n\d+|mmcblk\d+|[shv]d[a-z]+)$", d))
        except OSError:
            disks = []
        if not disks:
            return "", []
        disk = disks[0]
    else:
        disk = m.group(1)
    try:
        parts = sorted((d for d in os.listdir(_p(f"/sys/block/{disk}")) if d.startswith(disk)),
                       key=lambda s: int(re.sub(r"\D", "", s[len(disk):]) or 0))
    except OSError:
        parts = []
    return disk, parts


def battery_dir() -> str:
    base = "/sys/class/power_supply"
    try:
        names = sorted(os.listdir(_p(base)))
    except OSError:
        return ""
    for n in names:
        if n.startswith("BAT") and _read(f"{base}/{n}/capacity").strip().isdigit():
            return f"{base}/{n}"
    return ""


def steam_dir() -> str:
    h = env.home()
    for cand in (h / ".local/share/Steam", h / ".var/app/com.valvesoftware.Steam/.local/share/Steam", h / ".steam/steam"):
        try:
            if (cand / "steamapps").is_dir():
                return str(cand.resolve()) if cand.name == "steam" else str(cand)
        except OSError:
            continue
    return ""


def login_shell() -> str:
    try:
        sh = pwd.getpwuid(os.getuid()).pw_shell
    except KeyError:
        sh = ""
    if not sh or os.path.basename(sh) in ("nologin", "false"):
        sh = os.environ.get("SHELL", "/bin/bash")
    return sh


def collect() -> dict:
    f: dict[str, str] = {}
    h = env.home()
    try:
        user = pwd.getpwuid(os.getuid()).pw_name
    except KeyError:
        user = os.environ.get("USER", "you")
    f["user"] = user
    f["home"] = str(h)
    f["hostname"] = _read("/etc/hostname").strip() or socket.gethostname()
    n = _count("/usr/bin")
    f["usr_bin"] = f"{n:,}" if n else ""
    n = _count("/proc", str.isdigit)
    f["proc_count"] = f"{n:,}" if n else ""
    n = _count("/var/lib/pacman/local", lambda s: s != "ALPM_DB_VERSION")
    f["pkg_count"] = f"{n:,}" if n else ""
    t = fstype("/tmp")
    f["tmp_kind"] = ("Here it lives in memory, not on the drive, so it's fast too." if t == "tmpfs"
                     else "")
    disk, parts = root_disk()
    f["disk"] = disk
    if parts:
        f["parts"] = (", ".join(parts[:2]) + (f" and {len(parts) - 2} more" if len(parts) > 2 else "")
                      if len(parts) > 1 else parts[0])
    else:
        f["parts"] = "numbered after it"
    b = battery_dir()
    f["battery_dir"] = b
    f["battery_tilde"] = b
    f["battery"] = (_read(f"{b}/capacity").strip() + "%") if b else ""
    s = steam_dir()
    f["steam"] = s
    f["steam_tilde"] = env.tilde(s) if s else ""
    sh = login_shell()
    f["shell_path"] = sh
    f["shell"] = os.path.basename(sh)
    f["top"] = "btop" if env.which("btop") else ("htop" if env.which("htop") else "top")
    osr = _read("/etc/os-release")
    m = re.search(r'^PRETTY_NAME="?([^"\n]*)', osr, re.M)
    f["os_name"] = m.group(1) if m else "Linux"
    return f


_FIELD = re.compile(r"\{(\w+)\}")


def fill(text, facts: dict):
    """`{name}` -> the fact; unknown names stay as they are (commands may contain braces of their own)."""
    if isinstance(text, str):
        return _FIELD.sub(lambda m: facts[m.group(1)] if m.group(1) in facts else m.group(0), text)
    if isinstance(text, list):
        return [fill(t, facts) for t in text]
    if isinstance(text, dict):
        return {fill(k, facts): fill(v, facts) for k, v in text.items()}
    return text
