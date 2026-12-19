#!/usr/bin/env python3
"""Publish BrOS's cached update summary when the cache or channel changes."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

from gi.repository import Gio, GLib


def badge(status):
    if not isinstance(status, dict) or status.get("error"):
        return {}
    tag = status.get("tag")
    if status.get("available") is not True or status.get("channel") != "stable" or not isinstance(tag, str) or not tag.strip():
        return {}
    summary = status.get("summary")
    return {"tag": tag, "summary": summary if isinstance(summary, str) else ""}


def watch(state, config):
    env = dict(os.environ, HYPRBRO_STATE=str(state), HYPRBRO_CONFIG=str(config))
    bro = shutil.which("bro") or str(Path.home() / ".local/bin/bro")
    files = (state / "updates/status.json", config / "updates/config.json")
    monitors = {}
    pending = 0
    last = None

    def refresh():
        nonlocal pending, last
        pending = 0
        # Watch the nearest existing parent too, so first creation or wholesale replacement
        # of the updates directory re-arms its own monitor.
        paths = {}
        for path in files:
            for directory in path.parents:
                try:
                    stat = directory.stat()
                except OSError:
                    continue
                if directory.is_dir():
                    paths[directory] = (stat.st_dev, stat.st_ino)
                    if directory != path.parent:
                        break
        for path, (identity, monitor) in list(monitors.items()):
            if paths.get(path) != identity:
                monitor.cancel()
                del monitors[path]
        for path in paths.keys() - monitors.keys():
            try:
                monitor = Gio.File.new_for_path(str(path)).monitor_directory(Gio.FileMonitorFlags.WATCH_MOVES)
            except GLib.Error:
                continue
            monitor.connect("changed", changed)
            monitors[path] = (paths[path], monitor)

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
        return GLib.SOURCE_REMOVE

    def changed(_monitor, file, other, _event):
        nonlocal pending
        paths = {f.get_path() for f in (file, other) if f is not None}
        if not pending and any(str(p) in paths or any(str(d) in paths for d in p.parents) for p in files):
            pending = GLib.timeout_add(75, refresh)

    # The same GLib loop can sleep on Linux mount events. No polling,
    # drive access or backup process until the person has paired a volume.
    def offer(*_):
        if (state / "backpack.json").is_file() and env.get("HYPRBRO_NO_LIVE") != "1":
            try:
                Gio.Subprocess.new([bro, "backpack", "offer"], Gio.SubprocessFlags.STDOUT_SILENCE |
                                   Gio.SubprocessFlags.STDERR_SILENCE)
            except GLib.Error:
                pass
        return GLib.SOURCE_CONTINUE

    refresh()
    with open("/proc/self/mountinfo", "rb") as mounts:
        GLib.io_add_watch(mounts, GLib.PRIORITY_DEFAULT, GLib.IO_PRI, offer)
        offer()
        GLib.MainLoop().run()


if __name__ == "__main__":
    watch(Path(sys.argv[1]), Path(sys.argv[2]))
