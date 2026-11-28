#!/usr/bin/env python3
"""reload_counter.py DIR OUT — count the config reloads Hyprland 0.57.2 would do because of DIR.

Hyprland's ConfigWatcher watches a tracked directory with IN_CLOSE_WRITE|IN_DONT_FOLLOW|IN_CREATE|IN_DELETE|
IN_MOVED_TO|IN_MOVED_FROM and calls reload() once per event it reads, without debounce (src/config/shared/
inotify/ConfigWatcher.cpp). This does the same watch and writes the running count to OUT after every event.
Stops when OUT.stop appears. Prints "ready" once the watch is armed.
"""
import ctypes
import os
import struct
import sys
import time

IN_CLOSE_WRITE, IN_MOVED_FROM, IN_MOVED_TO, IN_CREATE, IN_DELETE, IN_DONT_FOLLOW = 0x8, 0x40, 0x80, 0x100, 0x200, 0x02000000
IN_NONBLOCK = 0o4000
libc = ctypes.CDLL(None, use_errno=True)
d, out = sys.argv[1], sys.argv[2]
fd = libc.inotify_init1(IN_NONBLOCK)
mask = IN_CLOSE_WRITE | IN_DONT_FOLLOW | IN_CREATE | IN_DELETE | IN_MOVED_TO | IN_MOVED_FROM
if libc.inotify_add_watch(fd, d.encode(), mask) < 0:
    sys.exit("inotify_add_watch failed for %s" % d)
count, names = 0, []
open(out, "w").write("0\n")
print("ready", flush=True)
while not os.path.exists(out + ".stop"):
    try:
        buf = os.read(fd, 65536)
    except BlockingIOError:
        time.sleep(0.01)
        continue
    i = 0
    while i < len(buf):
        wd, m, cookie, ln = struct.unpack_from("iIII", buf, i)
        name = buf[i + 16:i + 16 + ln].rstrip(b"\0").decode()
        i += 16 + ln
        count += 1
        names.append("%s:%x" % (name, m))
    with open(out, "w") as f:
        f.write("%d\n%s\n" % (count, " ".join(names)))
