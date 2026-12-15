#!/usr/bin/env python3
"""Spotter: look at the rig, write rig.json. Read-only; Python stdlib only.

    spot.py [--root DIR] [--out FILE] [--no-live] [--pretty] [--history FILE]

--root DIR   read every system file below DIR instead of / (fixtures for hardware we don't have).
             Commands are replaced by files DIR/_cmd/<name> (e.g. _cmd/hyprctl-monitors.json).
--no-live    never ask a running Hyprland (implied by --root).
--history F  remembered monitors/touchpads (JSON, updated in place unless --root): caps.* describe what
             the machine CAN have (a dock unplugged right now still counts), now.* what is there this second.
Schema: core/RIG.md. Tier thresholds are in tier() below and documented there.
"""
import argparse
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib"))
import roles  # noqa: E402

SPOTTER_VERSION = "1"
ROOT = "/"
LIVE = True
EACCES = "@EACCES"  # fixture files with this content behave like "permission denied"

VENDORS = {"0x8086": "intel", "0x1002": "amd", "0x10de": "nvidia", "0x1af4": "virtio", "0x15ad": "vmware",
           "0x1234": "qemu-std", "0x1b36": "qxl", "0x80ee": "virtualbox"}
VIRTUAL_DRIVERS = {"virtio-gpu", "virtio_gpu", "qxl", "vmwgfx", "bochs-drm", "bochs", "cirrus", "vboxvideo", "simpledrm"}


# ------------------------------------------------------------------------------------------ io helpers
def P(path):
    """Map an absolute system path below ROOT."""
    return os.path.join(ROOT, path.lstrip("/")) if ROOT != "/" else path


def read(path, default=None):
    try:
        with open(P(path), "rb") as f:
            data = f.read()
    except OSError:
        return default
    text = data.decode("utf-8", "replace")
    if text.strip() == EACCES:
        return default
    return text


def read_bytes(path):
    try:
        with open(P(path), "rb") as f:
            return f.read()
    except OSError:
        return b""


def readable(path):
    try:
        with open(P(path), "rb") as f:
            head = f.read(64)
    except OSError:
        return False
    return head.strip() != EACCES.encode()


def first_line(path, default=""):
    t = read(path)
    return t.splitlines()[0].strip() if t and t.splitlines() else default


def link_base(path):
    try:
        return os.path.basename(os.readlink(P(path)).rstrip("/"))
    except OSError:
        return None


def ls(pattern):
    return sorted(glob.glob(P(pattern)))


def unroot(path):
    return "/" + os.path.relpath(path, ROOT) if ROOT != "/" else path


def command(name, argv, timeout=3):
    """Run a read-only command (live), or read DIR/_cmd/<name> (fixtures)."""
    if ROOT != "/":
        return read("/_cmd/" + name)
    if not LIVE or not shutil.which(argv[0]):
        return None
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return r.stdout if r.returncode == 0 else None


def kv_file(path):
    out = {}
    for line in (read(path) or "").splitlines():
        m = re.match(r'^([A-Za-z_][A-Za-z0-9_]*)=(.*)$', line.strip())
        if m:
            out[m.group(1)] = m.group(2).strip().strip('"')
    return out


def installed_full():
    """pacman's local database: {pkgname: (version, provides)}. Readable by every user."""
    pkgs = {}
    for d in ls("/var/lib/pacman/local/*/desc"):
        name = ver = None
        provides = []
        lines = (read(unroot(d)) or "").splitlines()
        section = None
        for i, line in enumerate(lines):
            if line == "%NAME%" and i + 1 < len(lines):
                name = lines[i + 1]
            elif line == "%VERSION%" and i + 1 < len(lines):
                ver = lines[i + 1]
            if line.startswith("%") and line.endswith("%"):
                section = line
            elif line.strip() and section == "%PROVIDES%":
                provides.append(line.strip())
        if name:
            pkgs[name] = (ver, tuple(provides))
    return pkgs


def installed():
    """pacman's local database: {pkgname: version}."""
    return {name: ver for name, (ver, _) in installed_full().items()}


# ------------------------------------------------------------------------------------------ EDID
def parse_edid(blob):
    """Name, manufacturer, physical size and refresh rates from a base EDID block (None if invalid)."""
    if len(blob) < 128 or blob[:8] != b"\x00\xff\xff\xff\xff\xff\xff\x00":
        return None
    m = (blob[8] << 8) | blob[9]
    mfr = "".join(chr(((m >> s) & 0x1F) + 64) for s in (10, 5, 0))
    e = {"manufacturer": mfr, "product": blob[10] | (blob[11] << 8), "size_mm": [blob[21] * 10, blob[22] * 10],
         "name": None, "preferred": None, "max_refresh_hz": None, "min_refresh_hz": None}
    for off in (54, 72, 90, 108):
        d = blob[off:off + 18]
        pclk = d[0] | (d[1] << 8)
        if pclk:  # detailed timing
            hact = d[2] | ((d[4] & 0xF0) << 4)
            hbl = d[3] | ((d[4] & 0x0F) << 8)
            vact = d[5] | ((d[7] & 0xF0) << 4)
            vbl = d[6] | ((d[7] & 0x0F) << 8)
            if hact and vact and off == 54:
                hz = pclk * 10000 / ((hact + hbl) * (vact + vbl))
                e["preferred"] = {"width": hact, "height": vact, "refresh_hz": round(hz, 2)}
                wmm, hmm = d[12] | ((d[14] & 0xF0) << 4), d[13] | ((d[14] & 0x0F) << 8)
                if wmm and hmm:
                    e["size_mm"] = [wmm, hmm]
        elif d[3] == 0xFC:
            e["name"] = d[5:18].split(b"\x0a")[0].decode("ascii", "replace").strip()
        elif d[3] == 0xFD:
            e["min_refresh_hz"], e["max_refresh_hz"] = d[5], d[6]
    return e


# ------------------------------------------------------------------------------------------ detectors
def detect_gpus():
    gpus = []
    for card in ls("/sys/class/drm/card[0-9]*"):
        name = os.path.basename(card)
        if "-" in name:
            continue
        dev = "/sys/class/drm/%s/device" % name
        driver = link_base(dev + "/driver") or ""
        try:
            pci = os.path.basename(os.path.realpath(P(dev)))
        except OSError:
            pci = None
        vid = first_line(dev + "/vendor").lower() or None
        did = first_line(dev + "/device").lower() or None
        g = {"card": name, "pci": pci, "vendor_id": vid, "device_id": did,
             "vendor": VENDORS.get(vid or "", "displaylink" if driver == "evdi" else "unknown"),
             "driver": driver or None, "boot_vga": first_line(dev + "/boot_vga") == "1",
             "displaylink": driver == "evdi" or (pci or "").startswith("evdi"), "kind": None, "vram_mib": None}
        vram = first_line(dev + "/mem_info_vram_total")
        if vram.isdigit():
            g["vram_mib"] = int(vram) // (1024 * 1024)
        gpus.append(g)

    cpu_vendor = cpu_info()["vendor"]
    for g in gpus:
        if g["displaylink"]:
            g["kind"] = "displaylink"
        elif g["driver"] in VIRTUAL_DRIVERS or g["vendor"] in ("virtio", "vmware", "qemu-std", "qxl", "virtualbox"):
            g["kind"] = "virtual"
        elif g["vendor"] == "intel":
            # Intel iGPUs sit on the root bus (00:02.0); Arc cards sit behind a bridge
            g["kind"] = "integrated" if (g["pci"] or "").endswith(":00:02.0") else "discrete"
        elif g["vendor"] == "amd":
            small = g["vram_mib"] is not None and g["vram_mib"] <= 2048
            g["kind"] = "integrated" if (small and cpu_vendor == "AuthenticAMD") else "discrete"
        elif g["vendor"] == "nvidia":
            g["kind"] = "discrete"
        else:
            g["kind"] = "unknown"
        if g["vendor"] == "nvidia":
            g["nvidia"] = nvidia_details(g)
    return gpus


def nvidia_details(g):
    drv = g["driver"]
    ver = first_line("/sys/module/nvidia/version") or None
    modeset = first_line("/sys/module/nvidia_drm/parameters/modeset") or None
    fbdev = first_line("/sys/module/nvidia_drm/parameters/fbdev") or None
    major = int(ver.split(".")[0]) if ver and ver.split(".")[0].isdigit() else None
    flavor = drv
    if drv == "nvidia":
        version_line = first_line("/proc/driver/nvidia/version")
        if version_line:
            is_open = "Open Kernel Module" in version_line
        else:
            is_open = any(p.startswith("nvidia-open") or p.endswith("-nvidia-open") for p in installed_cache())
        flavor = "open" if is_open else "proprietary"
    return {"driver_version": ver, "driver_major": major, "flavor": flavor,
            "modeset": modeset == "Y" if modeset else None, "fbdev": fbdev == "Y" if fbdev else None,
            "explicit_sync": bool(major and major >= 555)}


_PKG = None


_FULL = None


def installed_cache():
    global _PKG, _FULL
    if _PKG is None:
        _FULL = installed_full()
        _PKG = {name: ver for name, (ver, _) in _FULL.items()}
    return _PKG


def compositor():
    """roles.Provider for the compositor role from the (possibly --root) pacman DB, or None."""
    installed_cache()
    return roles.resolve("compositor", {n: (v or "", p) for n, (v, p) in _FULL.items()})


def cpu_info():
    text = read("/proc/cpuinfo") or ""
    model = re.search(r"^model name\s*:\s*(.+)$", text, re.M)
    vendor = re.search(r"^vendor_id\s*:\s*(\S+)", text, re.M)
    threads = len(re.findall(r"^processor\s*:", text, re.M))
    return {"model": model.group(1).strip() if model else None, "vendor": vendor.group(1) if vendor else None,
            "threads": threads or None, "hypervisor_flag": bool(re.search(r"^flags\s*:.*\bhypervisor\b", text, re.M))}


def memory():
    m = re.search(r"^MemTotal:\s+(\d+)\s+kB", read("/proc/meminfo") or "", re.M)
    return {"total_mib": int(m.group(1)) // 1024 if m else None}


def hyprctl_monitors():
    out = command("hyprctl-monitors.json", ["hyprctl", "monitors", "-j"])
    try:
        return {m["name"]: m for m in json.loads(out)} if out else {}
    except (ValueError, KeyError, TypeError):
        return {}


def suggested_scale(width_px, size_mm):
    if not width_px or not size_mm or not size_mm[0]:
        return 1.0
    dpi = width_px / (size_mm[0] / 25.4)
    for limit, scale in ((125, 1.0), (170, 1.25), (225, 1.5)):
        if dpi < limit:
            return scale
    return 2.0


def detect_monitors(gpus):
    by_card = {g["card"]: g for g in gpus}
    live = hyprctl_monitors()
    mons = []
    for conn in ls("/sys/class/drm/card[0-9]*-*"):
        base = os.path.basename(conn)
        card, connector = base.split("-", 1)
        status = first_line("/sys/class/drm/%s/status" % base)
        if status != "connected":
            continue
        g = by_card.get(card, {})
        modes = [l.strip() for l in (read("/sys/class/drm/%s/modes" % base) or "").splitlines() if l.strip()]
        edid = parse_edid(read_bytes("/sys/class/drm/%s/edid" % base)) or {}
        pref = edid.get("preferred") or {}
        m = {"connector": connector, "card": card, "gpu_kind": g.get("kind"),
             "internal": bool(re.match(r"^(eDP|LVDS|DSI)-", connector)),
             "displaylink": bool(g.get("displaylink")), "vblank": not g.get("displaylink"),
             "name": edid.get("name"), "manufacturer": edid.get("manufacturer"),
             "preferred_mode": modes[0] if modes else (("%dx%d" % (pref["width"], pref["height"])) if pref else None),
             "refresh_hz": pref.get("refresh_hz"), "max_refresh_hz": edid.get("max_refresh_hz") or pref.get("refresh_hz"),
             "size_mm": edid.get("size_mm"), "scale": None, "vrr_capable": None, "active": None}
        mm = re.match(r"^(\d+)x(\d+)", m["preferred_mode"] or "")
        width = int(mm.group(1)) if mm else pref.get("width")
        m["suggested_scale"] = suggested_scale(width, m["size_mm"]) if m["internal"] or (m["size_mm"] and m["size_mm"][0] < 400) else 1.0
        if edid.get("min_refresh_hz") and edid.get("max_refresh_hz"):
            m["vrr_capable"] = edid["max_refresh_hz"] - edid["min_refresh_hz"] >= 20
        lv = live.get(connector)
        if lv:
            m["active"] = not lv.get("disabled", False)
            m["refresh_hz"] = round(float(lv.get("refreshRate", 0) or 0), 2) or m["refresh_hz"]
            m["scale"] = lv.get("scale")
            m["description"] = lv.get("description")
            modes_live = [float(x.split("@")[1].rstrip("Hz")) for x in lv.get("availableModes", []) if "@" in x]
            if modes_live:
                m["max_refresh_hz"] = round(max(*modes_live, m["max_refresh_hz"] or 0), 2)
        if m["max_refresh_hz"] is not None:
            m["max_refresh_hz"] = round(float(m["max_refresh_hz"]), 2)
        mons.append(m)
    mons.sort(key=lambda x: (not x["internal"], x["card"], x["connector"]))
    return mons


def detect_power():
    bats, ac, ac_online = [], False, None
    for d in ls("/sys/class/power_supply/*"):
        n = os.path.basename(d)
        typ = first_line("/sys/class/power_supply/%s/type" % n)
        scope = first_line("/sys/class/power_supply/%s/scope" % n)
        if typ == "Battery" and scope != "Device":
            bats.append(n)
        elif typ == "Mains":
            ac = True
            ac_online = first_line("/sys/class/power_supply/%s/online" % n) == "1" or ac_online is True
    return {"battery": bool(bats), "batteries": bats, "ac": ac, "ac_online": ac_online}


def detect_input():
    pads = []
    for f in ls("/run/udev/data/c13:*"):
        t = read(unroot(f)) or ""
        if "E:ID_INPUT_TOUCHPAD=1" in t:
            minor = int(os.path.basename(f).split(":")[1])
            node = "event%d" % (minor - 64) if minor >= 64 else "mouse%d" % (minor - 32)
            name = first_line("/sys/class/input/%s/device/name" % node)
            pads.append(name or node)
    if not pads:
        for block in (read("/proc/bus/input/devices") or "").split("\n\n"):
            m = re.search(r'^N: Name="([^"]+)"', block, re.M)
            if m and re.search(r"touchpad|trackpad|glidepoint", m.group(1), re.I):
                pads.append(m.group(1))
    return {"touchpad": bool(pads), "touchpads": sorted(set(pads))}


def detect_rapl():
    domains = {}
    for d in ls("/sys/class/powercap/intel-rapl:*"):
        n = os.path.basename(d)
        nm = first_line("/sys/class/powercap/%s/name" % n)
        if nm:
            domains[nm if nm not in domains else n] = {"path": "/sys/class/powercap/" + n,
                                                         "readable": readable("/sys/class/powercap/%s/energy_uj" % n)}
    pkg = domains.get("package-0")
    return {"present": bool(domains), "readable": bool(pkg and pkg["readable"]), "domains": domains}


def detect_os():
    o = kv_file("/etc/os-release")
    like = (o.get("ID_LIKE") or "").split()
    rel = first_line("/proc/sys/kernel/osrelease") or None
    return {"id": o.get("ID"), "name": o.get("PRETTY_NAME") or o.get("NAME"), "like": like,
            "arch_family": o.get("ID") == "arch" or "arch" in like, "kernel": rel}


def efivar(name):
    for f in ls("/sys/firmware/efi/efivars/%s-*" % name):
        b = read_bytes(unroot(f))[4:]
        try:
            return b.decode("utf-16-le").rstrip("\x00").strip() or None
        except UnicodeDecodeError:
            return None
    return None


def detect_boot(pk):
    uefi = os.path.isdir(P("/sys/firmware/efi"))
    info = efivar("LoaderInfo") if uefi else None
    loader = None
    if info:
        low = info.lower()
        loader = "limine" if "limine" in low else "systemd-boot" if "systemd-boot" in low else low.split()[0]
    elif "limine" in pk and (os.path.exists(P("/etc/default/limine")) or os.path.exists(P("/boot/limine.conf"))):
        loader = "limine"
    elif "grub" in pk and (os.path.exists(P("/etc/default/grub")) or os.path.isdir(P("/boot/grub"))):
        loader = "grub"
    elif "refind" in pk:
        loader = "refind"
    elif "limine" in pk:
        loader = "limine"
    elif "grub" in pk:
        loader = "grub"
    initramfs = next((t for t in ("mkinitcpio", "dracut", "booster") if t in pk), None)
    # the ESP: a vfat mount at one of the standard places (a vfat USB stick elsewhere doesn't count)
    esp = None
    for line in (read("/proc/mounts") or "").splitlines():
        f = line.split()
        if len(f) >= 3 and f[2] == "vfat" and f[1] in ("/efi", "/boot", "/boot/efi"):
            esp = f[1] if esp is None or f[1] == "/efi" else esp
    sb = None
    for path in ls("/sys/firmware/efi/efivars/SecureBoot-*"):
        b = read_bytes(unroot(path))
        if len(b) >= 5:
            sb = b[4] == 1
    return {"uefi": uefi, "loader": loader or "unknown", "loader_info": info, "initramfs": initramfs,
            "esp": esp, "secure_boot": sb,
            "plymouth": "plymouth" in pk, "limine_mkinitcpio_hook": "limine-mkinitcpio-hook" in pk}


def detect_session(pk):
    comp = compositor()
    dm = link_base("/etc/systemd/system/display-manager.service")
    dm = dm[:-len(".service")] if dm and dm.endswith(".service") else dm
    audio = None
    if "pipewire-pulse" in pk or "pipewire" in pk:
        audio = "pipewire"
    elif "pulseaudio" in pk:
        audio = "pulseaudio"
    return {"display_manager": dm, "uwsm": "uwsm" in pk, "audio": audio,
            "hyprland": (comp.provided if comp else "").split("-")[0] or None,
            "compositor_package": comp.name if comp else None,
            "noctalia": (pk.get("noctalia") or "").split("-")[0] or None,
            "quickshell": (pk.get("quickshell") or "").split("-")[0] or None}


def detect_displaylink(pk, gpus):
    """DisplayLink as a capability: the driver is installed even when no dock is plugged in."""
    ev = []
    dl_pkgs = sorted(p for p in pk if p in ("displaylink", "evdi", "evdi-dkms", "evdi-git", "evdi-compat-git") or p.startswith("displaylink-"))
    if dl_pkgs:
        ev.append("packages " + " ".join(dl_pkgs))
    if os.path.isdir(P("/sys/module/evdi")):
        ev.append("evdi module loaded")
    rel = first_line("/proc/sys/kernel/osrelease")
    if rel and ls("/usr/lib/modules/%s/**/evdi.ko*" % rel) + ls("/usr/lib/modules/%s/*/*/evdi.ko*" % rel):
        ev.append("evdi module built for the running kernel")
    for unit in ("/usr/lib/systemd/system/displaylink.service", "/etc/systemd/system/displaylink.service"):
        if os.path.exists(P(unit)):
            ev.append("displaylink.service")
            break
    connected = any(g["displaylink"] for g in gpus)
    return {"installed": bool(ev), "connected": connected, "evidence": ev}


def monitor_key(m):
    return "|".join(str(m.get(k) or "") for k in ("manufacturer", "name", "size_mm", "displaylink"))


def merge_history(hist, mons, inp, now_ts):
    """Remember every monitor/touchpad ever seen; returns the updated history."""
    hist = dict(hist or {})
    seen = dict(hist.get("monitors") or {})
    for m in mons:
        k = monitor_key(m)
        previous = seen.get(k)
        # Older history rows omitted size_mm and were serialized under an incomplete key.
        if previous is None:
            legacy = dict(m, size_mm=None)
            legacy_key = monitor_key(legacy)
            candidate = seen.get(legacy_key, {})
            if legacy_key != k and candidate.get("connector") == m["connector"] and "size_mm" not in candidate:
                previous = seen.pop(legacy_key)
        e = dict(previous or {"first_seen": now_ts})
        e.update({"connector": m["connector"], "name": m.get("name"), "manufacturer": m.get("manufacturer"),
                  "displaylink": m["displaylink"], "internal": m["internal"], "max_refresh_hz": m.get("max_refresh_hz"),
                  "vrr_capable": m.get("vrr_capable"), "suggested_scale": m.get("suggested_scale"), "size_mm": m.get("size_mm")})
        if e != previous or os.environ.get("HYPRBRO_SPOT_INSTALL") != "1":
            e["last_seen"] = now_ts
        seen[k] = e
    hist["monitors"] = seen
    hist["max_simultaneous"] = max(int(hist.get("max_simultaneous") or 0), len(mons))
    hist["touchpads"] = sorted(set(hist.get("touchpads") or []) | set(inp["touchpads"]))
    return hist


def detect_machine(cpu, gpus):
    vendor = first_line("/sys/class/dmi/id/sys_vendor") or None
    product = first_line("/sys/class/dmi/id/product_name") or None
    chassis = first_line("/sys/class/dmi/id/chassis_type")
    virt = None
    blob = " ".join(x or "" for x in (vendor, product)).lower()
    for key, name in (("qemu", "qemu"), ("kvm", "kvm"), ("virtualbox", "virtualbox"), ("innotek", "virtualbox"),
                      ("vmware", "vmware"), ("microsoft corporation virtual", "hyperv"), ("bochs", "qemu")):
        if key in blob:
            virt = name
    if virt is None and (cpu["hypervisor_flag"] or any(g["kind"] == "virtual" for g in gpus)):
        virt = "unknown"
    kind = {"8": "laptop", "9": "laptop", "10": "laptop", "14": "laptop", "31": "laptop", "32": "laptop",
            "3": "desktop", "4": "desktop", "6": "desktop", "7": "desktop", "13": "desktop", "35": "desktop",
            "1": "vm" if virt else "other"}.get(chassis, "unknown")
    return {"vendor": vendor, "product": product, "chassis": kind, "vm": virt is not None, "virt": virt}


# ------------------------------------------------------------------------------------------ verdicts
def gpu_summary(gpus, mons):
    real = [g for g in gpus if g["kind"] in ("integrated", "discrete")]
    igpu = next((g for g in real if g["kind"] == "integrated"), None)
    dgpu = next((g for g in real if g["kind"] == "discrete"), None)
    hybrid = bool(igpu and dgpu)
    nv = next((g for g in real if g["vendor"] == "nvidia"), None)
    primary = igpu or dgpu or (gpus[0] if gpus else None)
    env, caveats = {}, []
    if nv:
        d = nv.get("nvidia") or {}
        if d.get("flavor") == "nouveau":
            caveats.append("NVIDIA on nouveau: slow and no reclocking; install nvidia-open (Turing or newer) for a good time.")
        else:
            if d.get("modeset") is False:
                caveats.append("nvidia_drm.modeset is off: Hyprland needs it. Add nvidia_drm.modeset=1 to the kernel command line.")
            if d.get("fbdev") is False:
                caveats.append("nvidia_drm.fbdev is off: set nvidia_drm.fbdev=1 for a clean TTY/boot handoff.")
            if not d.get("explicit_sync"):
                caveats.append("NVIDIA driver %s: older than 555, no explicit sync; expect flicker in Xwayland games. Update the driver."
                               % (d.get("driver_version") or "?"))
            if not hybrid:  # the NVIDIA card renders the desktop
                env.update({"LIBVA_DRIVER_NAME": "nvidia", "__GLX_VENDOR_LIBRARY_NAME": "nvidia", "NVD_BACKEND": "direct"})
    if hybrid:
        caveats.append("Hybrid graphics: the desktop renders on the %s iGPU (battery-friendly). Monitors wired to the %s "
                       "card still work but cost more. To render on the dGPU, set AQ_DRM_DEVICES in ~/.config/uwsm/env-hyprland "
                       "(must be set before Hyprland starts)." % (igpu["vendor"], dgpu["vendor"]))
        on_dgpu = [m["connector"] for m in mons if m["card"] == dgpu["card"]]
        if on_dgpu:
            caveats.append("Outputs on the dGPU: %s (copying frames across GPUs adds a little latency)." % ", ".join(on_dgpu))
    if any(m["displaylink"] for m in mons):
        caveats.append("DisplayLink/evdi outputs have no vblank pacing: Hyprland would redraw them hundreds of times a "
                       "second. The Pacer plugin caps that (caps.pacer_needed).")
    if any(g["kind"] == "virtual" for g in gpus):
        caveats.append("Virtual GPU: effects run in software or barely accelerated; HyprBro uses the potato tier.")
    return {"primary": primary["card"] if primary else None, "hybrid": hybrid, "integrated": igpu["card"] if igpu else None,
            "discrete": dgpu["card"] if dgpu else None, "nvidia": bool(nv), "hyprland_env": env, "caveats": caveats}


def tier(machine, cpu, mem, gpus, gpu):
    """potato / solid / beast. Thresholds (documented in core/RIG.md):
    potato: a VM, a virtual/unknown GPU only, < 6 GiB RAM, or < 4 threads.
    beast:  a usable discrete GPU (amdgpu, NVIDIA proprietary/open with modeset on, Intel Arc)
            + >= 8 threads + >= 15 GiB RAM.
    solid:  everything else (e.g. Intel Iris Xe / AMD APU laptops)."""
    ram = mem["total_mib"] or 0
    threads = cpu["threads"] or 0
    real = [g for g in gpus if g["kind"] in ("integrated", "discrete")]
    if machine["vm"] or not real:
        return "potato", "virtual machine or no real GPU"
    if ram < 6 * 1024:
        return "potato", "less than 6 GiB RAM"
    if threads < 4:
        return "potato", "fewer than 4 CPU threads"
    for g in real:
        if g["kind"] != "discrete":
            continue
        nv = g.get("nvidia") or {}
        usable = g["vendor"] in ("amd", "intel") or (g["vendor"] == "nvidia" and nv.get("flavor") != "nouveau"
                                                     and nv.get("modeset") is not False)
        if usable and threads >= 8 and ram >= 15 * 1024:
            return "beast", "discrete %s GPU, %d threads, %d GiB RAM" % (g["vendor"], threads, round(ram / 1024))
    return "solid", "%s GPU, %d threads, %d GiB RAM" % (
        "+".join(sorted({g["kind"] for g in real})), threads, round(ram / 1024))


def spot():
    pk = installed_cache()
    cpu, mem = cpu_info(), memory()
    gpus = detect_gpus()
    mons = detect_monitors(gpus)
    machine = detect_machine(cpu, gpus)
    gpu = gpu_summary(gpus, mons)
    power, inp, rapl = detect_power(), detect_input(), detect_rapl()
    t, why = tier(machine, cpu, mem, gpus, gpu)
    nv = next((g.get("nvidia") for g in gpus if g.get("nvidia")), None)
    dl = detect_displaylink(pk, gpus)
    hist = merge_history(HISTORY, mons, inp, time.strftime("%Y-%m-%dT%H:%M:%S"))
    remembered = list(hist["monitors"].values())
    now = {
        "monitors": len(mons),
        "displaylink": any(m["displaylink"] for m in mons),
        "pacer_needed": any(m["displaylink"] for m in mons),
        "multi_monitor": len(mons) > 1,
        "high_refresh": any((m.get("max_refresh_hz") or 0) >= 100 for m in mons),
        "touchpad": inp["touchpad"],
        "on_ac": power["ac_online"],
    }
    # caps = what this machine can have ("ever"): hardware + installed drivers + everything remembered
    caps = {
        "pacer_needed": now["pacer_needed"] or dl["installed"] or any(m.get("displaylink") for m in remembered),
        "displaylink": dl["installed"] or dl["connected"] or any(m.get("displaylink") for m in remembered),
        "gestures": inp["touchpad"] or bool(hist["touchpads"]),
        "rapl": rapl["readable"],
        "hybrid_gpu": gpu["hybrid"],
        "nvidia": gpu["nvidia"],
        "explicit_sync": (nv or {}).get("explicit_sync", True) if gpu["nvidia"] else True,
        "battery": power["battery"],
        "vrr": any(m.get("vrr_capable") for m in mons + remembered),
        "high_refresh": any((m.get("max_refresh_hz") or 0) >= 100 for m in mons + remembered),
        "hidpi": any((m.get("suggested_scale") or 1) > 1.0 or (m.get("scale") or 1) > 1.0 for m in mons + remembered),
        "multi_monitor": now["multi_monitor"] or int(hist.get("max_simultaneous") or 0) > 1,
        "vm": machine["vm"],
        "plymouth": "plymouth" in pk,
    }
    return {
        "schema": 1, "spotter": SPOTTER_VERSION, "generated": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "tier": t, "tier_why": why, "caps": caps, "now": now, "displaylink": dl,
        "remembered_monitors": sorted(remembered, key=lambda m: (not m.get("internal"), m.get("connector") or "")),
        "machine": machine, "cpu": {k: v for k, v in cpu.items() if k != "hypervisor_flag"}, "memory": mem,
        "gpus": gpus, "gpu": gpu, "monitors": mons, "power": power, "input": inp, "rapl": rapl,
        "os": detect_os(), "boot": detect_boot(pk), "session": detect_session(pk),
    }


HISTORY = {}
NEW_HISTORY = None


def merge(base, over):
    for k, v in over.items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            merge(base[k], v)
        else:
            base[k] = v
    return base


def main():
    global ROOT, LIVE
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", default="/")
    ap.add_argument("--out")
    ap.add_argument("--no-live", action="store_true")
    ap.add_argument("--overrides", help="JSON merged over the result (default: $HYPRBRO_CONFIG/rig-overrides.json)")
    ap.add_argument("--pretty", action="store_true")
    ap.add_argument("--history")
    a = ap.parse_args()
    ROOT = os.path.abspath(a.root)
    LIVE = not a.no_live and ROOT == "/"
    global HISTORY
    if a.history and os.path.isfile(a.history):
        try:
            with open(a.history) as f:
                HISTORY = json.load(f)
        except (OSError, ValueError):
            HISTORY = {}
    rig = spot()
    if a.history:
        hist = {"monitors": {monitor_key(m): m for m in rig["remembered_monitors"]},
                "max_simultaneous": max(int(HISTORY.get("max_simultaneous") or 0), rig["now"]["monitors"]),
                "touchpads": sorted(set(HISTORY.get("touchpads") or []) | set(rig["input"]["touchpads"]))}
        os.makedirs(os.path.dirname(os.path.abspath(a.history)), exist_ok=True)
        with open(a.history + ".tmp", "w") as f:
            json.dump(hist, f, indent=1)
        os.replace(a.history + ".tmp", a.history)
    ov = a.overrides
    if ov is None and os.environ.get("HYPRBRO_CONFIG"):
        ov = os.path.join(os.environ["HYPRBRO_CONFIG"], "rig-overrides.json")
    if ov and os.path.isfile(ov):
        try:
            with open(ov) as f:
                merge(rig, json.load(f))
            rig["overridden"] = True
        except (OSError, ValueError) as e:
            print("spot: ignoring %s: %s" % (ov, e), file=sys.stderr)
    text = json.dumps(rig, indent=2 if a.pretty or a.out else None, sort_keys=False) + "\n"
    if a.out:
        os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
        tmp = a.out + ".tmp"
        with open(tmp, "w") as f:
            f.write(text)
        os.replace(tmp, a.out)
    else:
        sys.stdout.write(text)


if __name__ == "__main__":
    main()
