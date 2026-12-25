#!/usr/bin/env python3
"""Publish BrOS's cached update summary when the cache or channel changes.

This runs all day, so it stays on the standard library: GLib's Python bindings cost 8 MB."""
import ctypes
import json
import os
from pathlib import Path
import select
import shutil
import signal
import subprocess
import sys
import time

# linux/inotify.h
CLOSE_WRITE, MOVED_FROM, MOVED_TO, CREATE, DELETE, DELETE_SELF, MOVE_SELF, ONLYDIR = (
    0x8, 0x40, 0x80, 0x100, 0x200, 0x400, 0x800, 0x1000000)
MASK = CLOSE_WRITE | MOVED_FROM | MOVED_TO | CREATE | DELETE | DELETE_SELF | MOVE_SELF | ONLYDIR
SETTLE = .075


def badge(status):
    if not isinstance(status, dict) or status.get("error"):
        return {}
    tag = status.get("tag")
    if status.get("available") is not True or status.get("channel") != "stable" or not isinstance(tag, str) or not tag.strip():
        return {}
    summary = status.get("summary")
    return {"tag": tag, "summary": summary if isinstance(summary, str) else ""}


class Directories:
    """The directory each file lives in, or its nearest existing parent until that exists."""
    def __init__(self, files):
        self.files = files
        self.libc = ctypes.CDLL(None, use_errno=True)
        self.libc.inotify_add_watch.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_uint32]
        self.fd = self.libc.inotify_init1(os.O_NONBLOCK | os.O_CLOEXEC)
        if self.fd < 0:
            raise OSError(ctypes.get_errno(), "inotify_init1")
        self.watches = {}

    def nearest(self):
        return {next(d for d in path.parents if d.is_dir()) for path in self.files}

    def arm(self):
        while True:
            wanted = self.nearest()
            # The kernel returns the same number for a directory it already watches.
            armed = {self.libc.inotify_add_watch(self.fd, os.fsencode(d), MASK): d for d in wanted}
            for old in self.watches.keys() - armed.keys():
                self.libc.inotify_rm_watch(self.fd, old)
            armed.pop(-1, None)
            self.watches = armed
            # A directory made between the look and the watch has no event left to give.
            if self.nearest() == wanted:
                return

    def changed(self):
        """Whether anything that can move one of the files happened."""
        try:
            data = os.read(self.fd, 65536)
        except BlockingIOError:
            return False
        hit, at = False, 0
        while at < len(data):
            number, mask, _, size = (int.from_bytes(data[at + i:at + i + 4], "little") for i in (0, 4, 8, 12))
            name = os.fsdecode(data[at + 16:at + 16 + size].rstrip(b"\0"))
            at += 16 + size
            directory = self.watches.get(number)
            if directory is not None:
                child = directory / name if name else directory
                hit |= mask & (DELETE_SELF | MOVE_SELF) != 0 or any(
                    child == path or child in path.parents for path in self.files)
        return hit


def watch(state, config):
    env = dict(os.environ, HYPRBRO_STATE=str(state), HYPRBRO_CONFIG=str(config))
    bro = shutil.which("bro") or str(Path.home() / ".local/bin/bro")
    files = (state / "updates/status.json", config / "updates/config.json")
    offers = []
    last = None

    def refresh():
        nonlocal last
        directories.arm()
        result = {}
        if files[0].is_file():
            try:
                raw = subprocess.check_output([bro, "update", "status", "--json"], env=env, text=True,
                                              stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)
                result = badge(json.loads(raw))
            except (OSError, ValueError, subprocess.SubprocessError):
                pass
        if result != last:
            print(json.dumps(result), flush=True)
            last = result

    # No polling, drive access or backup process until the person has paired a volume.
    def offer():
        if (state / "backpack.json").is_file() and env.get("HYPRBRO_NO_LIVE") != "1":
            try:
                offers.append(subprocess.Popen([bro, "backpack", "offer"], stdin=subprocess.DEVNULL,
                                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
            except OSError:
                pass

    def reap(*_):
        offers[:] = [child for child in offers if child.poll() is None]

    signal.signal(signal.SIGCHLD, reap)
    directories = Directories(files)
    refresh()
    with open("/proc/self/mountinfo", "rb") as mounts:
        events = select.poll()
        events.register(directories.fd, select.POLLIN)
        # Linux raises these two when the mount table changes.
        events.register(mounts, select.POLLPRI)
        offer()
        due = None
        while True:
            wait = None if due is None else max(0, due - time.monotonic()) * 1000
            for fd, _ in events.poll(wait):
                if fd == mounts.fileno():
                    offer()
                elif directories.changed() and due is None:
                    due = time.monotonic() + SETTLE
            if due is not None and time.monotonic() >= due:
                due = None
                refresh()


if __name__ == "__main__":
    watch(Path(sys.argv[1]), Path(sys.argv[2]))
