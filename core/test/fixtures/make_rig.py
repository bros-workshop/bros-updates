#!/usr/bin/env python3
"""Build a fake system root (sysfs/procfs/etc) from a readable rig spec, for Spotter tests.

    make_rig.py SPEC.json OUTDIR

Specs live in core/test/fixtures/rigs/*.json; "expect" in a spec is checked by core/test/t_spot.sh.
EDIDs are generated (header, manufacturer, size, one detailed timing, optional name + range descriptors).
"""
import json
import os
import sys


def w(root, path, data, mode="w"):
    p = os.path.join(root, path.lstrip("/"))
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, mode) as f:
        f.write(data)


def link(root, path, target):
    p = os.path.join(root, path.lstrip("/"))
    os.makedirs(os.path.dirname(p), exist_ok=True)
    if os.path.lexists(p):
        os.remove(p)
    os.symlink(target, p)


def edid(spec):
    b = bytearray(128)
    b[0:8] = b"\x00\xff\xff\xff\xff\xff\xff\x00"
    m = spec.get("mfr", "XYZ")
    code = ((ord(m[0]) - 64) << 10) | ((ord(m[1]) - 64) << 5) | (ord(m[2]) - 64)
    b[8], b[9] = code >> 8, code & 0xFF
    b[10], b[11] = spec.get("product", 1) & 0xFF, (spec.get("product", 1) >> 8) & 0xFF
    b[18], b[19] = 1, 4
    mm = spec.get("mm", [0, 0])
    b[21], b[22] = mm[0] // 10, mm[1] // 10
    wpx, hpx, hz = spec["w"], spec["h"], spec["hz"]
    hbl, vbl = 160, max(8, round(hpx * 0.03))
    pclk = round(hz * (wpx + hbl) * (hpx + vbl) / 10000)
    if pclk > 0xFFFF:  # too fast for a base-block timing: real panels put a 60 Hz mode here (+ DisplayID)
        pclk = round(60 * (wpx + hbl) * (hpx + vbl) / 10000)
    d = bytearray(18)
    d[0], d[1] = pclk & 0xFF, pclk >> 8
    d[2], d[3], d[4] = wpx & 0xFF, hbl & 0xFF, ((wpx >> 8) << 4) | (hbl >> 8)
    d[5], d[6], d[7] = hpx & 0xFF, vbl & 0xFF, ((hpx >> 8) << 4) | (vbl >> 8)
    d[12], d[13], d[14] = mm[0] & 0xFF, mm[1] & 0xFF, ((mm[0] >> 8) << 4) | (mm[1] >> 8)
    b[54:72] = d
    off = 72
    if spec.get("name"):
        n = spec["name"].encode()[:13]
        n = n + (b"\x0a" + b" " * 12)[: 13 - len(n)] if len(n) < 13 else n
        b[off:off + 18] = b"\x00\x00\x00\xfc\x00" + n
        off += 18
    if spec.get("range"):
        lo, hi = spec["range"]
        b[off:off + 18] = bytes([0, 0, 0, 0xFD, 0, lo, hi, 30, 160, 60, 0, 0x0a] + [0x20] * 6)
        off += 18
    b[127] = (256 - sum(b[:127]) % 256) % 256
    return bytes(b)


def stat_meminfo(mib):
    return "MemTotal:       %d kB\nMemFree:        1000 kB\n" % (mib * 1024)


def build(spec, root):
    cpu = spec["cpu"]
    flags = "fpu vme sse2" + (" hypervisor" if cpu.get("hypervisor") else "")
    w(root, "/proc/cpuinfo", "".join(
        "processor\t: %d\nvendor_id\t: %s\nmodel name\t: %s\nflags\t\t: %s\n\n" % (i, cpu["vendor"], cpu["model"], flags)
        for i in range(cpu["threads"])))
    w(root, "/proc/meminfo", stat_meminfo(spec["mem_mib"]))
    w(root, "/proc/sys/kernel/osrelease", spec.get("kernel", "6.12.0-1-cachyos") + "\n")
    for k, v in spec.get("dmi", {}).items():
        w(root, "/sys/class/dmi/id/" + k, v + "\n")
    for g in spec.get("gpus", []):
        dev = "/sys/devices/%s" % (("pci0000:00/" + g["pci"]) if g["pci"].startswith("0000") else ("platform/" + g["pci"]))
        if "vendor" in g:
            w(root, dev + "/vendor", g["vendor"] + "\n")
            w(root, dev + "/device", g["device"] + "\n")
            # The installer reads display controllers from the PCI bus, not from DRM.
            w(root, dev + "/class", g.get("class", "0x030000") + "\n")
            for k in ("subsystem_vendor", "subsystem_device"):
                if k in g:
                    w(root, dev + "/" + k, g[k] + "\n")
            if g["pci"].startswith("0000"):
                link(root, "/sys/bus/pci/devices/" + g["pci"], "../../../devices/pci0000:00/" + g["pci"])
        if "boot_vga" in g:
            w(root, dev + "/boot_vga", "%d\n" % g["boot_vga"])
        if "vram_mib" in g:
            w(root, dev + "/mem_info_vram_total", "%d\n" % (g["vram_mib"] * 1024 * 1024))
        link(root, dev + "/driver", "../../../bus/pci/drivers/" + g["driver"])
        os.makedirs(os.path.join(root, "sys/class/drm", g["card"]), exist_ok=True)
        link(root, "/sys/class/drm/%s/device" % g["card"], os.path.join(root, dev.lstrip("/")))
    for k, v in spec.get("modules", {}).items():
        w(root, "/sys/module/" + k, v + "\n")
    for c in spec.get("connectors", []):
        base = "/sys/class/drm/" + c["name"]
        w(root, base + "/status", c.get("status", "connected") + "\n")
        w(root, base + "/enabled", "enabled\n" if c.get("status", "connected") == "connected" else "disabled\n")
        w(root, base + "/modes", "".join(m + "\n" for m in c.get("modes", [])))
        w(root, base + "/edid", edid(c["edid"]) if c.get("edid") else b"", "wb")
    for p in spec.get("power", []):
        base = "/sys/class/power_supply/" + p["name"]
        w(root, base + "/type", p["type"] + "\n")
        if "scope" in p:
            w(root, base + "/scope", p["scope"] + "\n")
        if "online" in p:
            w(root, base + "/online", p["online"] + "\n")
    for i, name in enumerate(spec.get("touchpads", [])):
        ev = 10 + i
        w(root, "/run/udev/data/c13:%d" % (64 + ev), "E:ID_INPUT=1\nE:ID_INPUT_TOUCHPAD=1\n")
        w(root, "/sys/class/input/event%d/device/name" % ev, name + "\n")
    w(root, "/run/udev/data/c13:65", "E:ID_INPUT=1\nE:ID_INPUT_KEYBOARD=1\n")
    for i, (name, content) in enumerate(spec.get("rapl", {}).items()):
        n = "intel-rapl:0" if name == "package-0" else "intel-rapl:0:%d" % (i - 1)
        w(root, "/sys/class/powercap/%s/name" % n, name + "\n")
        w(root, "/sys/class/powercap/%s/energy_uj" % n, content + "\n")
    w(root, "/etc/os-release", "".join('%s="%s"\n' % kv for kv in spec.get("os_release", {}).items()))
    for pkg, ver in spec.get("packages", {}).items():
        w(root, "/var/lib/pacman/local/%s-%s/desc" % (pkg, ver), "%%NAME%%\n%s\n\n%%VERSION%%\n%s\n" % (pkg, ver))
    if spec.get("uefi", True):
        os.makedirs(os.path.join(root, "sys/firmware/efi/efivars"), exist_ok=True)
    for k, v in spec.get("efivars", {}).items():
        w(root, "/sys/firmware/efi/efivars/%s-4a67b082-0a4c-41cf-b6c7-440b29bb8c4f" % k,
          b"\x06\x00\x00\x00" + (v + "\x00").encode("utf-16-le"), "wb")
    for k, data in spec.get("efivars_raw", {}).items():
        w(root, "/sys/firmware/efi/efivars/%s-8be4df61-93ca-11d2-aa0d-00e098032b8c" % k, b"\x06\x00\x00\x00" + bytes(data), "wb")
    if spec.get("display_manager"):
        link(root, "/etc/systemd/system/display-manager.service", "/usr/lib/systemd/system/" + spec["display_manager"])
    for k, v in spec.get("files", {}).items():
        w(root, k, v)
    if "hyprctl_monitors" in spec:
        w(root, "/_cmd/hyprctl-monitors.json", json.dumps(spec["hyprctl_monitors"]))


if __name__ == "__main__":
    with open(sys.argv[1]) as f:
        build(json.load(f), sys.argv[2])
