#!/usr/bin/env python3
# testguard: not-an-entry-point. GUEST ONLY, run as root with BROS_GUEST_TEST=1
"""Disposable single-display BrOS VM with the new policy and Zone running.
Exercise real logind, substituting a marker for the final kernel sleep so the
guest cannot strand the runner. Allow 30s for logind's post-resume holdoff.
"""
from contextlib import ExitStack
from fcntl import ioctl
import os
from pathlib import Path
import struct
import subprocess
import time

if (os.getenv("BROS_GUEST_TEST") != "1" or os.geteuid() or
        subprocess.run(["systemd-detect-virt", "--vm", "--quiet"]).returncode):
    raise SystemExit("Refusing outside a disposable test VM as root with BROS_GUEST_TEST=1")

import dbus


def run(*cmd):
    subprocess.run(cmd, check=True)


def wait_for(predicate, reason, seconds=8):
    end = time.monotonic() + seconds
    while not predicate():
        if time.monotonic() >= end:
            raise RuntimeError(reason)
        time.sleep(.1)


def temporary(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x") as f:
        cleanup.callback(path.unlink)
        f.write(content)


def lid(closed):
    # input_event EV_SW / SW_LID, then SYN_REPORT on x86-64
    device.write(struct.pack("llHHi", 0, 0, 5, 0, int(closed)) + bytes(24))


def charger(online):
    (params / "ac_online").write_text("on" if online else "off")
    (params / "battery_status").write_text("charging" if online else "discharging")


bus = dbus.SystemBus()
manager = bus.get_object("org.freedesktop.login1", "/org/freedesktop/login1")
login = dbus.Interface(manager, "org.freedesktop.login1.Manager")
props = dbus.Interface(manager, "org.freedesktop.DBus.Properties")
params = Path("/sys/module/test_power/parameters")
marker = Path("/run/bros-guest-lid-suspend")
if params.exists() or marker.exists() or not Path("/etc/systemd/logind.conf.d/60-bros-lid.conf").is_file():
    raise SystemExit("Need a fresh guest with the BrOS lid policy installed")
if login.CanSuspend() != "yes":
    raise SystemExit("Guest needs suspend support")

with ExitStack() as cleanup:
    run("modprobe", "test_power", "ac_online=on", "usb_online=off", "battery_status=charging")
    cleanup.callback(run, "modprobe", "-r", "test_power")
    run("modprobe", "uinput")
    cleanup.callback(run, "systemctl", "daemon-reload")
    temporary(Path("/run/systemd/system/systemd-suspend.service.d/99-bros-lid-test.conf"),
              f"[Service]\nExecStart=\nExecStart=/usr/bin/touch {marker}\n")
    run("systemctl", "daemon-reload")
    cleanup.callback(marker.unlink, missing_ok=True)
    cleanup.callback(run, "udevadm", "control", "--reload")
    temporary(Path("/run/udev/rules.d/99-bros-lid-test.rules"),
              'SUBSYSTEM=="input", KERNEL=="event*", ATTRS{name}=="BrOS test lid", TAG+="power-switch"\n')
    run("udevadm", "control", "--reload")
    device = cleanup.enter_context(open("/dev/uinput", "wb", buffering=0))
    ioctl(device, 0x40045564, 5)  # UI_SET_EVBIT EV_SW
    ioctl(device, 0x4004556d, 0)  # UI_SET_SWBIT SW_LID
    device.write(struct.pack("80sHHHHI", b"BrOS test lid", 6, 1, 1, 1, 0) + bytes(4 * 64 * 4))
    ioctl(device, 0x5501)  # UI_DEV_CREATE
    cleanup.callback(lid, False)
    run("udevadm", "settle")
    inhibitor = login.Inhibit("sleep", "BrOS test", "Simulate an active agent", "block").take()
    cleanup.callback(os.close, inhibitor)
    time.sleep(32)
    lid(True)
    wait_for(lambda: props.Get(login.dbus_interface, "LidClosed"), "logind missed SW_LID")
    time.sleep(3)
    if marker.exists():
        raise RuntimeError("AC close requested suspend")
    print("PASS AC close stayed awake")
    charger(False)
    # No logind queries here. Let Zone and the ordinary system events wake it.
    wait_for(marker.exists, "unplug with lid closed did not request suspend")
    lid(False)
    print("PASS unplug requested suspend despite sleep inhibitor")
    time.sleep(32)
    marker.unlink()
    lid(True)
    wait_for(marker.exists, "battery close did not request suspend")
    lid(False)
    print("PASS battery close requested suspend despite sleep inhibitor")
