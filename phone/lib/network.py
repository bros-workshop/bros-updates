"""Which address a phone can reach, and what kind of Wi-Fi it's on. Only reads: nothing is scanned or sent."""
import asyncio
import errno
import ipaddress
import json
import os
from pathlib import Path
import socket
import subprocess
import time

PORT = 2767   # B-R-O-S on a phone's keypad


def run(*command):
    try:
        done = subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              text=True, timeout=4, env={"PATH": "/usr/bin", "LC_ALL": "C"})
    except (OSError, subprocess.SubprocessError):
        return ""
    return done.stdout if done.returncode == 0 else ""


def fields(line):
    """nmcli -t puts a backslash before a colon that belongs to the text."""
    parts, last, skip = [], "", False
    for letter in line:
        if skip:
            last, skip = last + letter, False
        elif letter == "\\":
            skip = True
        elif letter == ":":
            parts.append(last)
            last = ""
        else:
            last += letter
    return parts + [last]


def wifi(interface, run=run):
    for line in run("nmcli", "-t", "-f", "IN-USE,DEVICE,SECURITY,SSID", "device", "wifi", "list", "--rescan", "no").splitlines():
        parts = fields(line)
        if len(parts) >= 4 and parts[0] == "*" and parts[1] == interface:
            return {"name": parts[3], "open": parts[2] in ("", "--") or "OWE" in parts[2]}
    return {"name": "", "open": False}


ADAPTERS = ("r8152", "ax88179_178a", "asix", "aqc111", "lan78xx", "smsc95xx", "smsc75xx")
HOMES = [ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")]


def real(card):
    """A Wi-Fi or cable card, by the same rule as the firewall helper (door/phone-door.c). Never a phone on a USB cable."""
    end = lambda name: (card / name).readlink().name if (card / name).is_symlink() else ""
    return bool(end("device/driver")) and (end("device/subsystem") != "usb" or (card / "wireless").exists() or end("device/driver") in ADAPTERS)


def find(run=run, sys=Path("/sys/class/net")):
    """The Wi-Fi or cable address phones can reach, or None. A tunnel or a virtual PC's network never counts."""
    try:
        links = json.loads(run("ip", "-j", "-4", "address", "show", "up") or "[]")
        routes = json.loads(run("ip", "-j", "-4", "route", "show", "default") or "[]")
    except ValueError:
        return None
    order = {route.get("dev"): route.get("metric", 0) for route in reversed(routes)}
    best = None
    for link in links:
        name = link.get("ifname", "")
        if not real(sys / name):
            continue
        for item in link.get("addr_info", []):
            if item.get("scope") != "global":
                continue
            net = ipaddress.ip_interface(f"{item['local']}/{item['prefixlen']}")
            if not any(net.ip in home for home in HOMES) or not 16 <= net.network.prefixlen <= 30:
                continue  # An address the whole internet could reach is no place to listen.
            rank = (name not in order, order.get(name, 0))
            if best is None or rank < best[0]:
                best = rank, {"interface": name, "address": str(net.ip), "network": str(net.network),
                              "wireless": (sys / name / "wireless").exists()}
    if not best:
        return None
    place = best[1]
    place.update(wifi(place["interface"], run) if place["wireless"] else {"name": "", "open": False})
    return place


def listeners(port):
    """How many sockets of this PC listen on a port, whoever's they are."""
    rows = [line.split() for name in ("tcp", "tcp6") if (file := Path("/proc/net", name)).exists() for line in file.read_text().splitlines()[1:]]
    return sum(row[3] == "0A" and int(row[1].rpartition(":")[2], 16) == port for row in rows)


def claim(address, port):
    """The socket Phone listens on, and two that never listen and only keep everybody else off the port. OSError when they can't.

    Phone listens on one address. The firewall helper opens the port for every home network this PC is on, so another program
    could be reached on the others. It can't be while these two are held, on any address, not even on one the PC gets later.
    """
    door, rest, six = socks = [socket.socket(), socket.socket(), None]
    try:
        for one, where in ((rest, ""), (door, address)):
            one.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)    # Beside each other, and beside what's left of the last time.
            one.bind((where, port))
            port = one.getsockname()[1]
        door.listen(32)
        rest.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 0)       # Nobody else gets in beside it from here on.
        try:
            socks[2] = six = socket.socket(socket.AF_INET6)
        except OSError as error:
            if error.errno != errno.EAFNOSUPPORT:                        # A PC without IPv6 has no such port to keep.
                raise
        if six:   # Its bind also makes the kernel look again at whoever slipped in a moment ago and would listen later.
            six.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
            six.bind(("::", port))
        if listeners(port) != 1:                                         # Somebody slipped in and listens already.
            raise OSError(errno.EADDRINUSE, "somebody else listens here")
        return door, [one for one in (rest, six) if one]
    except BaseException:
        for one in filter(None, socks):
            one.close()
        raise


async def goodbye(line, most=1):
    """Hang up on the firewall helper, and wait until it has hung up too, a second at most. Its door is shut then."""
    door, end = b" " + os.fsencode(line.getpeername()), time.monotonic() + most
    line.shutdown(socket.SHUT_RD)      # What the helper waits for.
    # Its end of the line has the door's name, and is on the kernel's list as connected (03) for as long as it's there.
    while time.monotonic() < end and any(row.endswith(door) and row.split()[5] == b"03" for row in Path("/proc/net/unix").read_bytes().splitlines()):
        await asyncio.sleep(.005)


def firewall(path=Path("/etc/ufw/ufw.conf")):
    """Whether ufw stands in front of this PC. Its rules are root's to read, its switch isn't."""
    try:
        return "ENABLED=yes" in path.read_text().replace('"', "")
    except OSError:
        return False
