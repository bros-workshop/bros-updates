"""Shell cues with observable output-side events."""

import ast
import json
import os
import re
import shutil
import subprocess
import threading
import time
import tomllib
from pathlib import Path

from desktop import Gio, GLib, noctalia_query

SINK_EVENT = re.compile(r"Event '(?:new|change|remove)' on sink #(\d+)")
SHOT_NAME = re.compile(r"screenshot_(\d{8}_\d{6})(?:-(?:region|annotated|window|desktop))?\.png")


def pulse(*args):
    return subprocess.check_output(["pactl", *args], timeout=.18, stderr=subprocess.DEVNULL, text=True)


def default_sink():
    try:
        name = pulse("get-default-sink").strip()
        sinks = json.loads(pulse("--format=json", "list", "sinks"))
        return next((item["index"], item["name"], item["mute"],
                     tuple(channel["value"] for channel in item["volume"].values()))
                    for item in sinks if item["name"] == name)
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, StopIteration):
        return None


def volume_changed(previous, current):
    return (previous is not None and current is not None and previous[:2] == current[:2]
            and not current[2] and previous[3] != current[3])


class Volume:
    def __init__(self, play):
        self.play = play
        self.child = None
        self.pending = None
        self.last = None
        self.retries = 10
        self.retry = None
        if shutil.which("pactl"):
            self.start()

    def start(self):
        self.retry = None
        cmd = Gio.SubprocessLauncher.new(Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_SILENCE)
        cmd.setenv("LC_ALL", "C", True)
        try:
            self.child = cmd.spawnv(["pactl", "subscribe"])
            self.stream = Gio.DataInputStream.new(self.child.get_stdout_pipe())
            self.last = default_sink()
            if self.last is not None:
                self.retries = 10
            self.read()
        except GLib.Error:
            self.retry_start()
        return GLib.SOURCE_REMOVE

    def retry_start(self):
        if self.retries:
            self.retries -= 1
            self.retry = GLib.timeout_add(500, self.start)

    def read(self):
        self.stream.read_line_async(GLib.PRIORITY_DEFAULT, None, self.line)

    def line(self, stream, result):
        try:
            text, _ = stream.read_line_finish_utf8(result)
        except GLib.Error:
            text = None
        if text is None:
            self.retry_start()
            return
        self.retries = 10
        match = SINK_EVENT.fullmatch(text)
        if text.endswith(" on server") or (match and (self.last is None or int(match[1]) == self.last[0])):
            if self.pending is None:
                self.pending = GLib.timeout_add(45, self.refresh)
        self.read()

    def refresh(self):
        self.pending = None
        current = default_sink()
        if volume_changed(self.last, current):
            self.play("volume-tick")
        self.last = current
        return GLib.SOURCE_REMOVE

    def stop(self):
        if self.retry is not None:
            GLib.source_remove(self.retry)
        if self.pending is not None:
            GLib.source_remove(self.pending)
        if self.child is not None:
            self.child.force_exit()


def config(directory, key):
    raw = noctalia_query(directory, f"config-get {key}".encode("ascii"), 4096)
    try:
        return tomllib.loads("v = " + raw.decode())["v"] if raw is not None else None
    except (UnicodeError, ValueError, KeyError):
        return None


def pictures():
    override = os.environ.get("XDG_PICTURES_DIR")
    if override and Path(override).is_absolute():
        return Path(override)
    file = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "user-dirs.dirs"
    try:
        for line in file.read_text().splitlines():
            if line.startswith("XDG_PICTURES_DIR="):
                path = ast.literal_eval(line.partition("=")[2]).replace("$HOME", str(Path.home()))
                if Path(path).is_absolute():
                    return Path(path)
    except (OSError, ValueError, SyntaxError, AttributeError):
        pass
    return Path.home() / "Pictures"


def recent_screenshot(path, now):
    match = SHOT_NAME.fullmatch(path.name)
    if not match:
        return False
    try:
        stamp = time.mktime(time.strptime(match[1], "%Y%m%d_%H%M%S"))
        if not -2 <= now - stamp <= 12 or path.is_symlink() or not path.is_file():
            return False
        with path.open("rb") as file:
            return file.read(8) == b"\x89PNG\r\n\x1a\n"
    except (OSError, ValueError, OverflowError):
        return False


class Screenshots:
    def __init__(self, directory, play):
        self.directory = directory
        self.play = play
        self.monitor = None
        self.last_path = None
        self.last_signal = 0
        self.checking_shell = False
        self.retries = 12
        self.timer = GLib.idle_add(self.start)

    def start(self):
        self.timer = None
        folder = config(self.directory, "shell.screenshot.directory")
        if folder is None and self.retries:
            self.retries -= 1
            self.timer = GLib.timeout_add(250, self.start)
        if (not isinstance(folder, str) or config(self.directory, "shell.screenshot.filename_pattern") != ""
                or config(self.directory, "shell.screenshot.format") != "png"):
            return GLib.SOURCE_REMOVE
        path = Path(folder).expanduser() if folder else pictures()
        if path.is_absolute() and path.is_dir():
            try:
                self.monitor = Gio.File.new_for_path(str(path)).monitor_directory(Gio.FileMonitorFlags.WATCH_MOVES, None)
                self.monitor.connect("changed", self.changed)
            except GLib.Error:
                pass
        return GLib.SOURCE_REMOVE

    def changed(self, _monitor, file, other, event):
        if event not in (Gio.FileMonitorEvent.CHANGES_DONE_HINT, Gio.FileMonitorEvent.MOVED_IN,
                          Gio.FileMonitorEvent.RENAMED):
            return
        path = Path((other if other else file).get_path())
        now = time.time()
        if (self.last_path == path and now - self.last_signal < 1) or not recent_screenshot(path, now):
            return
        if self.checking_shell:
            return
        self.last_path, self.last_signal = path, now
        self.checking_shell = True
        # The shell can be waiting for a cue claim while this file event arrives.
        threading.Thread(target=self.check_shell, daemon=True).start()

    def check_shell(self):
        raw = noctalia_query(self.directory, b"status", 64 * 1024)
        try:
            status = json.loads(raw) if raw else None
        except ValueError:
            status = None
        legacy = isinstance(status, dict) and status.get("bros_cue_hooks", 0) == 0
        GLib.idle_add(self.finish_check, legacy)

    def finish_check(self, legacy):
        self.checking_shell = False
        if self.monitor is not None and legacy:
            self.play("screenshot")
        return GLib.SOURCE_REMOVE

    def stop(self):
        if self.timer is not None:
            GLib.source_remove(self.timer)
        if self.monitor is not None:
            self.monitor.cancel()
            self.monitor = None


class Updates:
    """Watch Core's completed update checks without launching a network request."""

    def __init__(self, state, play):
        self.status = state / "updates/status.json"
        self.play = play
        self.last = self.candidate()
        self.folder = None
        self.parent = Gio.File.new_for_path(str(state)).monitor_directory(Gio.FileMonitorFlags.WATCH_MOVES)
        self.parent.connect("changed", self.changed)
        self.watch_folder()

    def candidate(self):
        try:
            data = json.loads(self.status.read_text())
            if data.get("available") is True and not data.get("error"):
                tag = data.get("tag") or data.get("commit")
                return tag if isinstance(tag, str) and tag else None
        except (OSError, ValueError, AttributeError):
            pass
        return None

    def watch_folder(self):
        if self.folder is not None:
            self.folder.cancel()
            self.folder = None
        if self.status.parent.is_dir():
            try:
                self.folder = Gio.File.new_for_path(str(self.status.parent)).monitor_directory(
                    Gio.FileMonitorFlags.WATCH_MOVES)
                self.folder.connect("changed", self.changed)
            except GLib.Error:
                pass

    def changed(self, _monitor, file, other, event):
        paths = {item.get_path() for item in (file, other) if item is not None}
        folder_changed = str(self.status.parent) in paths
        if folder_changed:
            self.watch_folder()
        if not folder_changed and str(self.status) not in paths:
            return
        if event not in (Gio.FileMonitorEvent.CHANGES_DONE_HINT, Gio.FileMonitorEvent.CREATED,
                         Gio.FileMonitorEvent.MOVED_IN, Gio.FileMonitorEvent.RENAMED):
            return
        candidate = self.candidate()
        if candidate and candidate != self.last:
            self.last = candidate
            self.play("update-available")

    def stop(self):
        self.parent.cancel()
        if self.folder is not None:
            self.folder.cancel()
