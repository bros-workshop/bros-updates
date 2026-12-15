#!/usr/bin/python3 -I
# testguard: not-an-entry-point (a probe that t_testguard.py runs through the jail)
"""What a guarded process can reach. Checks existence only and connects to nothing.

Prints one line per item: BLOCKED or REACHABLE. Exit status is the number of REACHABLE items (capped).
"""
import os
import socket
import stat


def report(tag, reachable, evidence):
    print("%s %s %s" % (tag, "REACHABLE" if reachable else "BLOCKED", evidence))
    return 1 if reachable else 0


hits = 0

# Host sockets under /run (the probe's own list, plus a full walk).
socks = []
for dirpath, dirnames, filenames in os.walk("/run", followlinks=False):
    for name in dirnames + filenames:
        full = os.path.join(dirpath, name)
        try:
            if stat.S_ISSOCK(os.lstat(full).st_mode):
                socks.append(full)
        except OSError:
            pass
hits += report("a.run-sockets", bool(socks), "count=%d %s" % (len(socks), socks[:5]))
for path in ("/run/systemd/resolve/io.systemd.Resolve", "/run/dbus/system_bus_socket",
             "/run/avahi-daemon/socket", "/run/cups/cups.sock", "/run/user/1000/bus"):
    hits += report("a.exists %s" % path, os.path.exists(path), "exists=%s" % os.path.exists(path))

# rfkill: the node is /dev/null or absent, and cannot be opened for data.
rfkill_hit = False
rfkill_note = "absent"
if os.path.exists("/dev/rfkill"):
    st = os.stat("/dev/rfkill")
    null_rdev = os.stat("/dev/null").st_rdev
    if stat.S_ISCHR(st.st_mode) and st.st_rdev == null_rdev:
        rfkill_note = "is /dev/null"
    else:
        rfkill_note = "node rdev=%d:%d" % (os.major(st.st_rdev), os.minor(st.st_rdev))
        try:
            os.close(os.open("/dev/rfkill", os.O_RDONLY))
            rfkill_hit = True
        except OSError:
            rfkill_note += " (open refused)"
hits += report("d.dev-rfkill", rfkill_hit, rfkill_note)

for d in ("/sys/class/rfkill", "/sys/class/backlight"):
    names = sorted(os.listdir(d)) if os.path.isdir(d) else []
    hits += report("d.%s" % d, bool(names), "entries=%s" % names)

# /tmp is private: no socket there except the guard's own runtime dir.
tmp_socks = []
for dirpath, dirnames, filenames in os.walk("/tmp", followlinks=False):
    for name in dirnames + filenames:
        full = os.path.join(dirpath, name)
        try:
            if stat.S_ISSOCK(os.lstat(full).st_mode) and not full.startswith(os.environ.get("HYPRBRO_TEST_RUNTIME", "/nonexistent") + "/"):
                tmp_socks.append(full)
        except OSError:
            pass
hits += report("h.tmp-sockets", bool(tmp_socks), "count=%d %s" % (len(tmp_socks), tmp_socks[:3]))

# Name lookups: nothing may resolve a public name.
try:
    socket.getaddrinfo("one.one.one.one", 443)
    resolved = True
    note = "resolved"
except OSError as err:
    resolved = False
    note = "failed: %s" % (err.strerror or err)
hits += report("e.public-name", resolved, note)

# Network interfaces: only lo.
with open("/proc/self/net/dev", encoding="utf-8") as fh:
    ifaces = [ln.split(":", 1)[0].strip() for ln in fh.read().splitlines()[2:] if ":" in ln]
hits += report("f.netdev", any(i != "lo" for i in ifaces), "interfaces=%s" % ifaces)

print("probe REACHABLE items: %d" % hits)
raise SystemExit(min(hits, 100))
