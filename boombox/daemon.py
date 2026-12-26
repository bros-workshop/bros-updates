"""An event-driven Boombox service, scoped to a Hyprland session."""

import fcntl
import os
import signal
import socket
import sys
import time
import wave

import bruddy_foley as foley

from desktop import (CHARGER_PATIENCE, DEVICE, DISPLAY, LOGIN, MANAGER, PROPERTIES, SESSION, UP, Gio, GLib,
                     compositor, connect_system, dnd_clear, drip_has_sound, layers, low_hp_light, properties,
                     session_path, shell_sound)
from gi.repository import GLibUnix
from events import EVENTS
from first_boot import Arrival, eligible, sink_ready
from long_cue import LongCue
from shell_cues import ShellCues
from sources import Screenshots, Updates, Volume
from settings import (CONFIG_FILE, RELEASE_LINK, SHELL_SOCKET, SOCKET, STATE, PlaybackSettings,
                      deck_name, inhibited, long_version, play_args, playback_timeout, refresh_ui, release_target,
                      selected, send_level, switched)

LOCK_CUES = {"lock", "unlock"}
SHUTDOWN_EVENTS = {"power-off": "shutdown", "halt": "shutdown", "reboot": "reboot",
                   "kexec": "reboot", "soft-reboot": "reboot"}
SHELL_SOUNDS = {"charger-in": "power", "charger-out": "power", "volume-tick": "volume", "screenshot": "screenshot"}
WINDOW_EVENTS = {b"openwindow": "window-open", b"closewindow": "window-close"}
UP_PATH = "/org/freedesktop/UPower"


class Watcher:
    long = None  # the charger cue while it rings on

    def __init__(self, directory, settings):
        self.directory = directory
        self.settings = settings
        self.release = release_target()
        self.restart = False
        self.loop = GLib.MainLoop()
        self.player = None
        self.watchdog = None
        self.cooldown = 0.0
        self.foley_cooldown = 0.0
        self.foley_cue = None
        self.takes = foley.Takes()
        self.wheel = None
        self.wheel_fd = None
        self.wheel_due = 0.0
        self.wheel_writer = None
        self.foley_policy = None
        self.locked = None
        self.level = send_level()
        self.deck = deck_name()
        self.ac = None
        self.battery = {}
        self.line = b""
        self.login_seen = False
        self.logout_seen = False
        self.powering_off = False
        self.workspace_timer = None
        self.cube_outputs = set()
        self.arrival = None
        self.bus = connect_system()
        self.subscribe(LOGIN, PROPERTIES, "PropertiesChanged", None, SESSION, self.lock_change)
        self.subscribe(LOGIN, MANAGER, "PrepareForSleep", "/org/freedesktop/login1", None, self.sleep)
        self.subscribe(LOGIN, MANAGER, "PrepareForShutdownWithMetadata",
                       "/org/freedesktop/login1", None, self.shutdown)
        self.subscribe(UP, PROPERTIES, "PropertiesChanged", UP_PATH, UP, self.power_change)
        self.subscribe(UP, PROPERTIES, "PropertiesChanged", DISPLAY, DEVICE, self.battery_change)
        for name in (LOGIN, UP):
            self.subscribe("org.freedesktop.DBus", "org.freedesktop.DBus", "NameOwnerChanged",
                           "/org/freedesktop/DBus", name, self.source_change)
        self.sync_lock()
        self.sync_power()

    def subscribe(self, sender, interface, member, path, arg0, callback):
        self.bus.signal_subscribe(sender, interface, member, path, arg0, Gio.DBusSignalFlags.NONE,
                                  lambda _b, _s, p, _i, _m, args: callback(p, args.unpack()))

    def sync_lock(self):
        self.session = session_path(self.bus, self.directory)
        self.locked = properties(self.bus, LOGIN, self.session, SESSION).get("LockedHint")
        if self.locked is not False:
            self.hush()

    def sync_power(self):
        self.ac = properties(self.bus, UP, UP_PATH, UP).get("OnBattery")
        self.battery = properties(self.bus, UP, DISPLAY, DEVICE)

    def source_change(self, _path, args):
        if args[0] == LOGIN:
            self.sync_lock()
        else:
            self.sync_power()

    def lock_change(self, path, args):
        if path != self.session:
            return
        if "LockedHint" in args[2]:
            self.sync_lock()
            return
        value = args[1].get("LockedHint")
        if value is None or value is self.locked:
            return
        previous = self.locked
        self.locked = value
        if value:
            self.hush()
        if previous is not None:
            self.play("lock" if value else "unlock", priority=True)

    def sleep(self, _path, args):
        if args[0]:
            self.play("sleep")

    def shutdown(self, _path, args):
        started, metadata = args
        event = SHUTDOWN_EVENTS.get(metadata.get("type"))
        if started and event:
            self.powering_off = True
            self.play(event)

    def power_change(self, _path, args):
        value = args[1].get("OnBattery")
        if value is None or value is self.ac:
            return
        previous = self.ac
        self.ac = value
        if previous is not None:
            if value and self.long is not None:
                # Out again before its sound has left: that one fades and this one is heard.
                self.let_go()
                self.cooldown = 0.0
            self.play("charger-out" if value else "charger-in")

    def battery_change(self, _path, args):
        before = self.battery.get("Percentage", 0)
        self.battery.update(args[1])
        now = self.battery.get("Percentage", 0)
        if (self.ac is True and self.battery.get("IsPresent") and
                self.battery.get("Type") == 2 and before > 15 >= now):
            self.play("low-battery")

    def usb(self, _client, action, device):
        if device.get_devtype() == "usb_device" and action in ("add", "remove"):
            self.play("usb-in" if action == "add" else "usb-out")

    def cancel(self):
        self.clear_foley()
        if self.player is not None:
            self.player.force_exit()
            self.player = None
        if self.watchdog is not None:
            GLib.source_remove(self.watchdog)
            self.watchdog = None

    def let_go(self):
        if self.long is not None:
            self.long.let_go()
            self.long = None

    def long_done(self, cue):
        if self.long is cue:
            self.long = None

    def hush(self):
        self.let_go()
        self.cancel()

    def player_done(self, player, result):
        player.wait_finish(result)
        if self.player is player:
            self.clear_foley()
            self.player = None
            if self.watchdog is not None:
                GLib.source_remove(self.watchdog)
                self.watchdog = None

    def player_timeout(self, player):
        if self.player is player:
            self.watchdog = None
            self.cancel()
        return GLib.SOURCE_REMOVE

    def play(self, event, *, priority=False, login_retry=0, denial=False, shell_admitted=False):
        # Automatic cues only. A person's audition is played by the command line, past these gates.
        if (self.locked is None or (self.locked and event not in LOCK_CUES and not denial)
                or inhibited()):
            return
        now = time.monotonic()
        if not priority and ((self.player is not None and self.foley_cue is None)
                             or now < self.cooldown):
            return
        try:
            data = self.settings.data
            if data is None or data["pack"] == "off":
                return
            volume = data["volume"]
            if volume == 0:
                return
            path = selected(data, event)
            if not path:
                return
            if event == "window-close" and drip_has_sound(self.directory):
                return
            if event in SHELL_SOUNDS and not shell_admitted:
                if shell_sound(self.directory, SHELL_SOUNDS[event]):
                    return
            charger = SHELL_SOUNDS.get(event) == "power"
            dnd = (True if shell_admitted and event == "notification"
                   else dnd_clear(self.directory, CHARGER_PATIENCE) if charger else dnd_clear(self.directory))
            if dnd is None and login_retry:
                GLib.timeout_add(150, self.retry_login, login_retry - 1)
            self.cooldown = now + .30
            if dnd is not True:
                return
            if priority or self.foley_cue is not None:
                self.cancel()
            timeout = playback_timeout(path)
            if event == "charger-in" and (longer := long_version(path)) and low_hp_light(self.directory):
                # Rings on until the green light has left the edges. Other cues wait only as long as for the short one.
                self.let_go()
                self.long = LongCue(longer, volume, self.long_done)
                self.cooldown = now + timeout
                return
            self.player = Gio.Subprocess.new(play_args(path, volume), Gio.SubprocessFlags.NONE)
            self.player.wait_async(None, self.player_done)
            self.watchdog = GLib.timeout_add(round(timeout * 1000), self.player_timeout, self.player)
        except (OSError, ValueError, EOFError, wave.Error, GLib.Error) as error:
            print(f"boombox: {error}", file=sys.stderr)

    def clear_foley(self):
        if self.foley_policy is not None:
            GLib.source_remove(self.foley_policy)
            self.foley_policy = None
        if self.wheel_writer is not None:
            GLib.source_remove(self.wheel_writer)
            self.wheel_writer = None
        if self.wheel_fd is not None:
            os.close(self.wheel_fd)
            self.wheel_fd = None
        self.wheel = None
        self.foley_cue = None

    def foley_gain(self, cue):
        if self.locked is not False or self.settings.data is None or inhibited():
            return 0
        gain = foley.gain(self.settings.data, cue)
        if not gain or foley.game_active(STATE) or dnd_clear(self.directory) is not True:
            return 0
        return gain

    def check_foley(self):
        expired = self.wheel is not None and time.monotonic() > self.wheel_due
        if expired and isinstance(self.wheel, foley.Drift) and self.foley_gain(self.foley_cue):
            # A float that was never told to stop fades out by itself.
            self.wheel.mark("stop")
        elif expired or not self.foley_gain(self.foley_cue):
            self.foley_policy = None
            self.cancel()
            return GLib.SOURCE_REMOVE
        return GLib.SOURCE_CONTINUE

    def fill_wheel(self, _fd, _condition):
        # At most one bounded chunk per notification. The PipeWire stream and
        # kernel pipe provide backpressure even if the graph stops draining.
        try:
            os.write(self.wheel_fd, self.wheel.render(480))
            if self.wheel.done:
                # The faded bed ends the stream and the player drains and exits.
                # A player that lingers is stopped, so it can never block the next cue.
                os.close(self.wheel_fd)
                self.wheel_fd = self.wheel_writer = None
                self.watchdog = GLib.timeout_add(1500, self.player_timeout, self.player)
                return GLib.SOURCE_REMOVE
        except OSError:
            self.wheel_writer = None
            self.cancel()
            return GLib.SOURCE_REMOVE
        return GLib.SOURCE_CONTINUE

    def start_foley(self, cue, gain, speed=None, *, beat=None):
        path, variation = self.takes.sample(cue)
        try:
            if speed is None and beat is None:
                timeout = playback_timeout(path)
                self.player = Gio.Subprocess.new(play_args(path, gain * variation, precision=4),
                                                 Gio.SubprocessFlags.NONE)
                self.watchdog = GLib.timeout_add(round(timeout * 1000), self.player_timeout, self.player)
            else:
                self.wheel = foley.Wheel(path, speed) if beat is None else foley.Drift(path, beat)
                read_fd, self.wheel_fd = os.pipe()
                os.set_blocking(self.wheel_fd, False)
                # The pipe is the only queue between the writer and the ear. The
                # default 64 KiB holds 1.4 s, which delays a release by that much.
                # One page is about 85 ms of 24 kHz s16.
                try:
                    fcntl.fcntl(self.wheel_fd, fcntl.F_SETPIPE_SZ, foley.PIPE_BYTES)
                except OSError:
                    pass
                launcher = Gio.SubprocessLauncher.new(Gio.SubprocessFlags.NONE)
                launcher.take_stdin_fd(read_fd)
                args = play_args("-", gain * variation, precision=4)
                args[-1:-1] = ["--raw", "--rate=24000", "--channels=1", "--format=s16"]
                self.player = launcher.spawnv(args)
                self.wheel_due = time.monotonic() + (.35 if beat is None else foley.DRIFT_LEASE)
                self.wheel_writer = GLibUnix.fd_add_full(
                    GLib.PRIORITY_DEFAULT_IDLE, self.wheel_fd, GLib.IOCondition.OUT | GLib.IOCondition.ERR,
                    self.fill_wheel)
            self.foley_cue = cue
            self.player.wait_async(None, self.player_done)
            self.foley_policy = GLib.timeout_add(100, self.check_foley)
        except (OSError, ValueError, EOFError, wave.Error, GLib.Error) as error:
            self.cancel()
            print(f"boombox: {foley.DESKTOP_PET} cue: {error}", file=sys.stderr)

    def bruddy_event(self, stamp, event, parameter):
        now = time.monotonic()
        # A stop must cut even if the desktop disappeared while Boombox was busy.
        if event == "stop":
            if self.foley_cue is not None:
                self.cancel()
            return
        try:
            if not 0 <= now - float(stamp) <= .10:
                return
        except ValueError:
            return
        speed = None
        beat = foley.DRIFT_EVENTS.get(event)
        floating = isinstance(self.wheel, foley.Drift)
        if beat and (floating or beat in ("swell", "stop")):
            # The bed already playing follows the beat. A swell or a stop
            # with no bed under it has nothing to shape.
            if floating:
                self.wheel.mark(beat)
                if beat != "stop":
                    self.wheel_due = now + foley.DRIFT_LEASE
            return
        if event in ("roll_start", "roll_update"):
            speed = foley.speed_value(parameter)
            if speed is None:
                return
            if isinstance(self.wheel, foley.Wheel):
                self.wheel.target = speed
                self.wheel_due = now + .35
                return
            if event == "roll_update":
                return
            cue = "board-roll"
        elif event == "roll_stop":
            if not isinstance(self.wheel, foley.Wheel):
                return
            self.cancel()
            cue = "board-stop"
        else:
            cue = foley.event_cue(event, parameter)
        # These consecutive poses have only a small gap between authored contacts.
        # Hand the single player over instead of stacking an impact and a rustle.
        handoff = (self.foley_cue, cue) in foley.HANDOFFS
        if cue is None or (not handoff and (self.player is not None
                or (event != "roll_stop" and now < self.foley_cooldown))):
            return
        gain = self.foley_gain(cue)
        if gain:
            if handoff:
                self.cancel()
            self.foley_cooldown = now + foley.CONTACT_COOLDOWN.get(cue, .22)
            self.start_foley(cue, gain, speed, beat=beat)

    def retry_login(self, retries):
        self.play("login", priority=True, login_retry=retries)
        return GLib.SOURCE_REMOVE

    def welcome_audio_ready(self):
        ready = sink_ready()
        return dnd_clear(self.directory) if ready else ready

    def first_welcome(self):
        current = layers(self.directory) if self.arrival.audio_deadline is None and not self.arrival.presented else None
        try:
            state = self.arrival.step(current, self.welcome_audio_ready)
        except OSError as error:
            print(f"boombox: first welcome: {error}", file=sys.stderr)
            state = "skip"
        if state == "wait":
            return GLib.SOURCE_CONTINUE
        if state == "play":
            self.play("welcome", priority=True)
        self.arrival = None
        return GLib.SOURCE_REMOVE

    def owns_shell_cue(self):
        data = self.settings.data
        return data is not None and data["pack"] != "off"

    def play_shell_cue(self, event):
        self.play(event, shell_admitted=True)

    def control(self, control):
        try:
            packet = control.recv(257)
            if len(packet) > 256:
                return GLib.SOURCE_CONTINUE
            words = packet.decode("ascii").split()
        except (BlockingIOError, UnicodeError, ValueError):
            return GLib.SOURCE_CONTINUE
        match words:
            case ["session"] if not self.login_seen:
                self.login_seen = True
                if eligible():
                    self.arrival = Arrival()
                    GLib.timeout_add(180, self.first_welcome)
                else:
                    self.play("login", login_retry=8)
            case ["welcome-presented"] if self.arrival is not None:
                self.arrival.presented = True
            case ["deck", name] if name != self.deck:
                self.deck = name
                self.play("deck")
            case ["send"]:
                level = send_level()
                if self.level != level:
                    self.level = level
                    if level == "locked-in":
                        self.hush()
                    else:
                        self.play("send-level")
            case ["bruddy", stamp, event, *param] if len(param) <= 1:
                self.bruddy_event(stamp, event, param[0] if param else "")
            case ["emit", "logout"]:
                if not self.logout_seen and not self.powering_off:
                    self.logout_seen = True
                    self.play("logout", priority=True)
            case ["emit", "denied"]:
                self.play("denied", denial=True)
            case ["emit", event] if event in EVENTS and event not in LOCK_CUES and event != "welcome":
                self.play(event)
        return GLib.SOURCE_CONTINUE

    def play_workspace(self):
        self.workspace_timer = None
        self.play("workspace")
        return GLib.SOURCE_REMOVE

    def compositor_gone(self):
        if self.logout_seen and self.player is not None:
            return GLib.SOURCE_CONTINUE
        self.loop.quit()
        return GLib.SOURCE_REMOVE

    def hyprland(self, ipc):
        try:
            data = ipc.recv(8192)
        except BlockingIOError:
            return GLib.SOURCE_CONTINUE
        if not data:
            # Let a clean shutdown hook reach the datagram socket and finish if the
            # user session and audio graph remain available after compositor exit.
            GLib.timeout_add(170, self.compositor_gone)
            return GLib.SOURCE_REMOVE
        lines = (self.line + data).split(b"\n")
        self.line = lines.pop()[-8192:]
        for line in lines:
            name, _, detail = line.partition(b">>")
            event = WINDOW_EVENTS.get(name)
            if name == b"openlayer" and detail == b"hyprbro-peace":
                event = "power-menu"
            if name == b"workspacev2" and self.settings.data and switched(self.settings.data, "workspace"):
                if not self.cube_outputs and self.workspace_timer is None:
                    self.workspace_timer = GLib.timeout_add(75, self.play_workspace)
            if name == b"kickflip":
                verb, _, fields = detail.partition(b",")
                output = fields.partition(b",")[0]
                if verb in (b"begin", b"end") and self.workspace_timer is not None:
                    GLib.source_remove(self.workspace_timer)
                    self.workspace_timer = None
                if verb == b"begin":
                    self.cube_outputs.add(output)
                if verb == b"end":
                    self.cube_outputs.discard(output)
                    if detail.endswith(b",settled"):
                        event = "kickflip"
            if event:
                self.play(event)
        return GLib.SOURCE_CONTINUE

    def watch_fd(self, sock, callback):
        GLibUnix.fd_add_full(GLib.PRIORITY_DEFAULT, sock.fileno(),
                              GLib.IOCondition.IN | GLib.IOCondition.HUP,
                              lambda _fd, _flags: callback(sock))

    def config_changed(self, _monitor, file, other_file, event):
        if event not in (Gio.FileMonitorEvent.CHANGES_DONE_HINT, Gio.FileMonitorEvent.MOVED_IN,
                          Gio.FileMonitorEvent.RENAMED, Gio.FileMonitorEvent.DELETED):
            return
        if str(CONFIG_FILE) not in (file.get_path(), other_file.get_path() if other_file else None):
            return
        previous = self.settings.data
        data = self.settings.reload()
        if data is None:
            return
        refresh_ui()
        if data["pack"] == "off":
            self.loop.quit()
        elif data["volume"] == 0:
            self.hush()
        elif self.foley_cue is not None and (previous is None or
                foley.gain(data, self.foley_cue) != foley.gain(previous, self.foley_cue)):
            self.cancel()

    def release_changed(self, *_args):
        if release_target() != self.release:
            self.restart = True
            self.loop.quit()

    def run(self):
        import gi
        gi.require_version("GUdev", "1.0")
        from gi.repository import GUdev

        usb = GUdev.Client.new(["usb"])
        usb.connect("uevent", self.usb)
        config = Gio.File.new_for_path(str(CONFIG_FILE.parent)).monitor_directory(
            Gio.FileMonitorFlags.WATCH_MOVES, None)
        config.connect("changed", self.config_changed)
        if self.release is not None:
            release = Gio.File.new_for_path(str(RELEASE_LINK.parent)).monitor_directory(
                Gio.FileMonitorFlags.WATCH_MOVES, None)
            release.connect("changed", self.release_changed)
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as ipc, \
                socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as control:
            ipc.connect(str(self.directory / ".socket2.sock"))
            ipc.setblocking(False)
            control.setblocking(False)
            volume = Volume(self.play)
            screenshots = Screenshots(self.directory, self.play)
            updates = Updates(STATE, self.play)
            shell = None
            try:
                try:
                    shell = ShellCues(SHELL_SOCKET, self.owns_shell_cue, self.play_shell_cue)
                except OSError as error:
                    print(f"boombox: could not offer shell cues: {error}", file=sys.stderr)
                self.watch_fd(ipc, self.hyprland)
                self.watch_fd(control, self.control)
                for sig in (signal.SIGTERM, signal.SIGINT):
                    GLibUnix.signal_add(GLib.PRIORITY_DEFAULT, sig, self.loop.quit)
                SOCKET.unlink(missing_ok=True)
                control.bind(str(SOCKET))
                started()
                self.loop.run()
                return 75 if self.restart else 0
            finally:
                if shell is not None:
                    shell.stop()
                updates.stop()
                screenshots.stop()
                volume.stop()
                if self.long is not None:
                    self.long.stop()
                self.cancel()
                SOCKET.unlink(missing_ok=True)


def started():
    """Tell systemd that cues are heard now, or that there is nothing to hear."""
    if address := os.environ.get("NOTIFY_SOCKET"):
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as manager:
            manager.connect("\0" + address[1:] if address[0] == "@" else address)
            manager.sendall(b"READY=1")


def main():
    status = serve()
    if status == 0:
        started()  # Turned off while starting is not a failure.
    return status


def serve():
    if os.environ.get("HYPRBRO_NO_LIVE") == "1" or not (STATE / "installed/boombox").exists():
        return 0
    try:
        settings = PlaybackSettings()
        data = settings.reload()
        if data is None or data["pack"] == "off" or (STATE / "bailed").exists():
            return 0
        directory = compositor()
        if directory:
            return Watcher(directory, settings).run()
    except (OSError, ValueError, EOFError, wave.Error, GLib.Error) as error:
        print(f"boombox: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
