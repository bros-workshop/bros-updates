"""Get a local snapshot for an open Hardware window or an explicit device question.

No connection tests. The only Wi-Fi list we read is NetworkManager's cache.
Bluetooth and audio use their existing read-only verbs. The caller owns refresh.
"""
from dataclasses import replace
import json
import os
import re
import subprocess

from . import equipment
from .printing import PrintError


def _run(*args):
    try:
        answer = subprocess.run(args, timeout=3, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, env={**os.environ, "LC_ALL": "C"})
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return answer.stdout.decode("utf-8", errors="replace") if answer.returncode == 0 else ""


def _json(value):
    try:
        doc = json.loads(value)
    except (ValueError, RecursionError):
        return None
    return doc if isinstance(doc, dict) else None


def _fields(line):
    # nmcli -t quotes ':' and '\' with a backslash, including inside an SSID.
    items, part, escaped = [], [], False
    for char in line:
        if escaped:
            part.append(char)
            escaped = False
        elif char == "\\":
            escaped = True
        elif char == ":":
            items.append("".join(part))
            part = []
        else:
            part.append(char)
    return [] if escaped else [*items, "".join(part)]


def network_status(run=_run):
    """Ask only about device state and, when needed, the active wireless network."""
    status = run("nmcli", "-t", "-f", "DEVICE,TYPE,STATE", "device", "status")
    networks, wifi = {}, set()
    for line in status.splitlines():
        parts = _fields(line)
        if len(parts) != 3:
            continue
        name, kind, state = parts
        if kind not in ("ethernet", "wifi"):
            continue
        connected = True if state in ("connected", "connected (externally)") else (
            False if state in ("disconnected", "unavailable") else None)
        networks[name] = equipment.Network(connected)
        if kind == "wifi":
            wifi.add(name)
    if not wifi:
        return networks
    value = run("nmcli", "-t", "-f", "WIFI", "radio").strip()
    radio = {"enabled": True, "disabled": False}.get(value)
    for name in wifi:
        networks[name] = replace(networks[name], radio=radio)
    if radio is False or not any(networks[name].connected for name in wifi):
        return networks
    seen = set()
    for line in run("nmcli", "-t", "-f", "DEVICE,IN-USE,SSID,SIGNAL", "device", "wifi", "list",
                    "--rescan", "no").splitlines():
        parts = _fields(line)
        if len(parts) != 4:
            continue
        name, active, ssid, raw = parts
        if name not in wifi or active != "*" or not networks[name].connected:
            continue
        signal = int(raw) if re.fullmatch("[0-9]{1,3}", raw) and int(raw) <= 100 else None
        if name in seen:
            # Conflicting snapshots are not evidence for a particular access point.
            ssid, signal = None, None
        networks[name] = replace(networks[name], network=ssid, signal=signal)
        seen.add(name)
    return networks


def collect(inventory, *, run=_run, sys_root="/sys", udev="/run/udev/data",
            spot=None, desk=None, docks=None, dock_names=None):
    """Use already available services. Missing capabilities are never guessed or auto-installed."""
    equipment_rows = equipment.read(sys_root=sys_root, udev=udev, networks=network_status(run))
    # Never start or enable a Bluetooth service. Ask the shell only for an existing snapshot.
    bluetooth = _json(run("noctalia", "msg", "bluetooth-devices"))
    audio = _json(run("bro", "mixer", "state", "--json"))
    queues = []
    if desk is not None:
        try:
            for name in desk.names():
                try:
                    queues.append(desk.read(name))
                except PrintError:
                    continue
        except PrintError:
            pass
    return inventory.refresh(system=spot, equipment=equipment_rows, bluetooth=bluetooth, audio=audio,
                             queues=queues, docks=docks.attached() if docks is not None else (),
                             dock_names=dock_names)
