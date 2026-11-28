"""Fake sysfs + proc trees for lift's probe tests: hardware we don't have, exactly as the kernel shows it.

build(name, root) -> {"sys": path, "proc": path, "bin": path}. Energy/power files can be bumped with
set(root, relpath, value) between begin() and end() of a probe.
"""
import os
from pathlib import Path


def w(root: Path, rel: str, val, mode=None):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(f"{val}\n")
    if mode is not None:
        os.chmod(p, mode)
    return p


def link(root: Path, rel: str, target: str):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    if p.is_symlink() or p.exists():
        p.unlink()
    os.symlink(target, p)


def rapl(sysr, idx, name, uj, sub=None, mode=None, mmio=False):
    d = f"class/powercap/intel-rapl{'-mmio' if mmio else ''}:{idx}" + (f":{sub}" if sub is not None else "")
    w(sysr, f"{d}/name", name)
    w(sysr, f"{d}/energy_uj", uj, mode)
    w(sysr, f"{d}/max_energy_range_uj", 262143328850)
    w(sysr, f"{d}/enabled", 1)


def supply(sysr, name, typ, **kv):
    d = f"class/power_supply/{name}"
    w(sysr, f"{d}/type", typ)
    for k, v in kv.items():
        w(sysr, f"{d}/{k}", v)


def pci_gpu(sysr, slot, vendor, device, driver, boot_vga=None, vram=None, card="card1"):
    dev = f"devices/pci0000:00/{slot}"
    w(sysr, f"{dev}/vendor", vendor)
    w(sysr, f"{dev}/device", device)
    w(sysr, f"{dev}/class", "0x030000")
    (sysr / f"{dev}/drm/{card}").mkdir(parents=True, exist_ok=True)
    (sysr / f"bus/drivers/{driver}").mkdir(parents=True, exist_ok=True)
    link(sysr, f"{dev}/driver", f"../../../bus/drivers/{driver}")
    if boot_vga is not None:
        w(sysr, f"{dev}/boot_vga", boot_vga)
    if vram is not None:
        w(sysr, f"{dev}/mem_info_vram_total", vram)
    link(sysr, f"bus/pci/devices/{slot}", f"../../../{dev}")
    (sysr / "class/drm").mkdir(parents=True, exist_ok=True)
    link(sysr, f"class/drm/{card}", f"../../{dev}/drm/{card}")
    link(sysr, f"{dev}/drm/{card}/device", f"../..")
    return dev


def hwmon(sysr, n, name, device_rel=None, **files):
    d = f"class/hwmon/hwmon{n}"
    w(sysr, f"{d}/name", name)
    if device_rel:
        link(sysr, f"{d}/device", "../../../" + device_rel)
    for k, v in files.items():
        w(sysr, f"{d}/{k}", v)


def proc_basics(procr, user_jiffies=1000, idle=9000, load="0.10 0.20 0.30 1/200 1234"):
    w(procr, "stat", f"cpu  {user_jiffies} 0 100 {idle} 10 0 5 0 0 0\ncpu0 1 0 0 1 0 0 0 0 0 0")
    w(procr, "loadavg", load)


def drm_client(procr, pid, comm, driver, fd=3, client_id=7, pdev="0000:00:02.0", **engines):
    w(procr, f"{pid}/comm", comm)
    w(procr, f"{pid}/stat", f"{pid} ({comm}) S 1 1 1 0 -1 0 0 0 0 0 100 50 0 0 20 0 1 0 0 0 0")
    (procr / f"{pid}/fd").mkdir(parents=True, exist_ok=True)
    link(procr, f"{pid}/fd/{fd}", "/dev/dri/renderD128")
    lines = [f"pos:\t0", f"drm-driver:\t{driver}", f"drm-client-id:\t{client_id}", f"drm-pdev:\t{pdev}"]
    for k, v in engines.items():
        key = k.replace("__", "-")
        lines.append(f"{key}:\t{v} ns" if key.startswith("drm-engine-") else f"{key}:\t{v}")
    (procr / f"{pid}/fdinfo").mkdir(parents=True, exist_ok=True)
    (procr / f"{pid}/fdinfo/{fd}").write_text("\n".join(lines) + "\n")


def fake_smi(binr: Path, watts_by_bus: dict):
    """nvidia-smi stand-in: prints one CSV line per GPU every 'interval' until killed."""
    binr.mkdir(parents=True, exist_ok=True)
    p = binr / "nvidia-smi"
    body = "".join(f'echo "{bus}, {wv}"\n' for bus, wv in watts_by_bus.items())
    p.write_text("#!/bin/sh\n# fake nvidia-smi for lift tests\nwhile :; do\n" + body + "sleep 0.05\ndone\n")
    os.chmod(p, 0o755)
    return p


def build(name: str, root) -> dict:
    root = Path(root)
    sysr, procr, binr = root / "sys", root / "proc", root / "bin"
    sysr.mkdir(parents=True, exist_ok=True)
    procr.mkdir(parents=True, exist_ok=True)
    proc_basics(procr)
    if name == "intel-laptop":  # Iris Xe, RAPL readable via udev rule, on AC charging
        rapl(sysr, 0, "package-0", 1_000_000)
        rapl(sysr, 0, "core", 500_000, sub=0)
        rapl(sysr, 0, "uncore", 100_000, sub=1)
        rapl(sysr, 0, "package-0", 1_000_000, mmio=True)
        supply(sysr, "ADP0", "Mains", online=1)
        supply(sysr, "BAT0", "Battery", status="Charging", power_now=7794000, capacity=21)
        w(sysr, "class/backlight/intel_backlight/brightness", 21333)
        w(sysr, "class/backlight/intel_backlight/max_brightness", 21333)
        pci_gpu(sysr, "0000:00:02.0", "0x8086", "0x9a49", "i915", boot_vga=1)
        w(sysr, "class/drm/card1/gt/gt0/throttle_reason_status", 0)
        drm_client(procr, 890, "Hyprland", "i915", drm__engine__render=1_000_000_000, drm__engine__copy=0)
        drm_client(procr, 929, "noctalia", "i915", client_id=8, drm__engine__render=5_000_000)
    elif name == "oz-hybrid":  # Intel iGPU renders, NVIDIA dGPU asleep, stock kernel (RAPL root-only), on battery
        rapl(sysr, 0, "package-0", 1_000_000, mode=0o000)
        rapl(sysr, 0, "uncore", 100_000, sub=1, mode=0o000)
        supply(sysr, "AC", "Mains", online=0)
        supply(sysr, "BAT0", "Battery", status="Discharging", power_now=18_500_000, voltage_now=15_400_000, capacity=80)
        pci_gpu(sysr, "0000:00:02.0", "0x8086", "0xa7a0", "i915", boot_vga=1, card="card1")
        dev = pci_gpu(sysr, "0000:01:00.0", "0x10de", "0x2860", "nvidia", boot_vga=0, card="card0")
        w(sysr, f"{dev}/power/runtime_status", "suspended")
        w(sysr, f"{dev}/power/runtime_active_time", 1000)
        fake_smi(binr, {"00000000:01:00.0": "11.20"})
        drm_client(procr, 890, "Hyprland", "i915", drm__engine__render=2_000_000_000)
    elif name == "amd-desktop":  # Ryzen + discrete Radeon, RAPL via intel_rapl_msr, no battery
        rapl(sysr, 0, "package-0", 5_000_000)
        rapl(sysr, 0, "core", 4_000_000, sub=0)
        dev = pci_gpu(sysr, "0000:03:00.0", "0x1002", "0x744c", "amdgpu", boot_vga=1, vram=17_163_091_968, card="card0")
        hwmon(sysr, 2, "amdgpu", dev, power1_average=45_000_000, power1_cap=250_000_000)
        hwmon(sysr, 3, "k10temp", None, temp1_input=45000)
        drm_client(procr, 890, "Hyprland", "amdgpu", pdev="0000:03:00.0", drm__engine__gfx=3_000_000_000, drm__engine__compute=0)
    elif name == "amd-apu":  # Ryzen laptop, Radeon iGPU: its hwmon is part of the package, never added on top
        rapl(sysr, 0, "package-0", 2_000_000)
        dev = pci_gpu(sysr, "0000:04:00.0", "0x1002", "0x15bf", "amdgpu", boot_vga=1, vram=536_870_912, card="card0")
        hwmon(sysr, 1, "amdgpu", dev, power1_input=6_000_000)
        supply(sysr, "ACAD", "Mains", online=1)
        supply(sysr, "BAT1", "Battery", status="Full", capacity=100)
        drm_client(procr, 890, "Hyprland", "amdgpu", pdev="0000:04:00.0", drm__engine__gfx=1_000_000_000)
    elif name == "intel-xe":  # Lunar Lake style: xe driver, cycle-based fdinfo
        rapl(sysr, 0, "package-0", 1_000_000)
        pci_gpu(sysr, "0000:00:02.0", "0x8086", "0x64a0", "xe", boot_vga=1)
        drm_client(procr, 890, "Hyprland", "xe", drm__cycles__rcs=1000, drm__total__cycles__rcs=100000)
    elif name == "zen-energy":  # stock kernel AMD box with the zenergy module instead of readable RAPL
        rapl(sysr, 0, "package-0", 1, mode=0o000)
        hwmon(sysr, 0, "zenergy", None, energy1_input=10_000_000, energy1_label="Esocket0")
    elif name == "vm":
        pass
    else:
        raise ValueError(name)
    return {"sys": str(sysr), "proc": str(procr), "bin": str(binr)}


def bump(root, rel, value):
    p = Path(root) / rel
    os.chmod(p, 0o644) if not os.access(p, os.W_OK) else None
    p.write_text(f"{value}\n")


NAMES = ["intel-laptop", "oz-hybrid", "amd-desktop", "amd-apu", "intel-xe", "zen-energy", "vm"]
