"""bro-sendd: picks the Send level automatically. Event-driven, no polling:

  blocks in select() on   Hyprland socket2 (openwindow/closewindow/fullscreen/workspace/movewindow)
                          kernel uevents (NETLINK_KOBJECT_UEVENT, power_supply subsystem)
                          system D-Bus: UPower OnBattery, power-profiles-daemon ActiveProfile
                          session D-Bus: Feral GameMode (when gamemoded runs)
                          inotify on $XDG_RUNTIME_DIR/hypr (a restarted Hyprland shows up there)
                          a signal pipe (SIGHUP = reload config + pin, SIGUSR1 = re-check, SIGTERM)
  timers are one-shot and only exist right after an event (debounce, hysteresis, re-check).
  Idle = zero wakeups.

Hysteresis: a power change must hold ac_debounce_s; locked-in starts as soon as a game is seen (after a
game_settle_s burst window) and ends only after game_exit_s without one; levels never change more often
than min_dwell_s (except into locked-in).
"""
import ctypes
import errno
import heapq
import json
import os
import selectors
import signal
import socket
import struct
import subprocess
import sys
import time
from pathlib import Path

from . import choice, config as configmod, dbus, detect, env, state

HYPR_EVENTS = {b"openwindow", b"closewindow", b"fullscreen", b"workspacev2", b"movewindowv2",
               b"minimized", b"monitorremovedv2", b"monitoraddedv2", b"configreloaded"}
# per-workspace wallpapers (LongBoard's wallpapers.json): a monitor's active workspace changed
WALL_EVENTS = {b"workspacev2", b"focusedmonv2", b"moveworkspacev2", b"monitoraddedv2", b"monitorremovedv2",
               b"configreloaded"}
# a screen came, went or changed scale: Fit may have to draw the pointer at another size
SCREEN_EVENTS = {b"monitoraddedv2", b"monitorremovedv2", b"configreloaded"}
# with Kickflip's native walls active, Noctalia (the fallback under it) is parked this long after the last switch
WALLS_PARK_S = 3.0
UPOWER = ("org.freedesktop.UPower", "/org/freedesktop/UPower", "org.freedesktop.UPower")
PPD = [("org.freedesktop.UPower.PowerProfiles", "/org/freedesktop/UPower/PowerProfiles", "org.freedesktop.UPower.PowerProfiles"),
       ("net.hadess.PowerProfiles", "/net/hadess/PowerProfiles", "net.hadess.PowerProfiles")]
GAMEMODE = ("com.feralinteractive.GameMode", "/com/feralinteractive/GameMode", "com.feralinteractive.GameMode")

IN_CREATE, IN_MOVED_TO, IN_DELETE_SELF, IN_ONLYDIR, IN_ISDIR = 0x100, 0x80, 0x400, 0x01000000, 0x40000000


def log(msg: str) -> None:
    print(f"bro-sendd: {msg}", file=sys.stderr, flush=True)


class Inotify:
    def __init__(self):
        libc = ctypes.CDLL(None, use_errno=True)
        self._add = libc.inotify_add_watch
        self._add.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_uint32]
        self.fd = libc.inotify_init1(os.O_NONBLOCK | os.O_CLOEXEC)
        if self.fd < 0:
            raise OSError(ctypes.get_errno(), "inotify_init1")
        self.watches: dict[int, Path] = {}

    def watch(self, path: Path, mask: int) -> bool:
        if path in self.watches.values():
            return True
        wd = self._add(self.fd, str(path).encode(), mask)
        if wd < 0:
            return False
        self.watches[wd] = path
        return True

    def read(self) -> list[tuple[Path, str, int]]:
        out = []
        try:
            data = os.read(self.fd, 65536)
        except BlockingIOError:
            return out
        i = 0
        while i + 16 <= len(data):
            wd, mask, _cookie, ln = struct.unpack_from("iIII", data, i)
            name = data[i + 16:i + 16 + ln].split(b"\0", 1)[0].decode(errors="replace")
            i += 16 + ln
            if mask & IN_DELETE_SELF:
                self.watches.pop(wd, None)
            elif wd in self.watches:
                out.append((self.watches[wd], name, mask))
        return out


class Daemon:
    def __init__(self, dry_run: bool = False):
        self.dry = dry_run
        self.sel = selectors.DefaultSelector()
        self.timers: list[tuple[float, str]] = []
        self.timer_at: dict[str, float] = {}
        self.cfg, problems = configmod.load()
        for p in problems:
            log(f"config: {p}")
        self.until_fd = None
        self.until = 0
        self.by_fd = None
        self.by = None
        self.comps = state.components()
        self.sig = None
        self.s2 = None
        self.s2buf = b""
        self.desks = None
        self.on_ac = None
        self.ac_why = ""
        self._power_init = False
        self.ppd = None
        self.gamemode = 0
        self.games: list[dict] = []
        self.games_raw: list[dict] = []
        self.sysbus = None
        self.sesbus = None
        self.ino = None
        self.applied_level = state.read_level()
        self.hot = False
        self.hot_since = None
        self.temp = None
        self.sensor = detect.cpu_temp_sensor((self.cfg.get("thermal") or {}).get("sensor", "auto"))
        self.walls = None
        if env.longboard_lib() and (env.live_allowed() or os.environ.get("HYPRBRO_NOCTALIA")):
            from longboard import walls as lbwalls  # noqa: E402
            self.walls = lbwalls.Follower()
        self.last_switch = 0.0
        self.running = True
        self.events = 0

    # ---------------------------------------------------------------------------- timers
    def at(self, name: str, delay: float, keep_earlier: bool = True) -> None:
        when = time.monotonic() + max(0.0, delay)
        cur = self.timer_at.get(name)
        if cur is not None and keep_earlier and cur <= when:
            return
        self.timer_at[name] = when
        heapq.heappush(self.timers, (when, name))

    def cancel(self, name: str) -> None:
        self.timer_at.pop(name, None)

    def _timeout(self):
        while self.timers and self.timer_at.get(self.timers[0][1]) != self.timers[0][0]:
            heapq.heappop(self.timers)  # stale entry
        if not self.timers:
            return None
        return max(0.0, self.timers[0][0] - time.monotonic())

    def _fire_due(self) -> None:
        now = time.monotonic()
        while self.timers and self.timers[0][0] <= now:
            when, name = heapq.heappop(self.timers)
            if self.timer_at.get(name) != when:
                continue
            del self.timer_at[name]
            getattr(self, "on_timer_" + name.replace("-", "_"))()

    # ---------------------------------------------------------------------------- sources
    def setup(self) -> None:
        rfd, wfd = os.pipe2(os.O_NONBLOCK | os.O_CLOEXEC)
        signal.set_wakeup_fd(wfd)
        for s in (signal.SIGHUP, signal.SIGUSR1, signal.SIGUSR2, signal.SIGTERM, signal.SIGINT):
            signal.signal(s, lambda *_: None)
        self.sel.register(rfd, selectors.EVENT_READ, self.on_signal)
        self._setup_uevents()
        self._setup_dbus()
        try:
            self.ino = Inotify()
            self.sel.register(self.ino.fd, selectors.EVENT_READ, self.on_inotify)
            self._watch_hypr_dirs()
        except OSError as e:
            log(f"inotify unavailable ({e}); will retry Hyprland every 30 s while it is gone")
        self.read_power()
        self.connect_hypr()
        self.check_games(initial=True)
        self.evaluate(reason="start")

    def _setup_uevents(self) -> None:
        fake = os.environ.get("HYPRBRO_SEND_UEVENT")
        try:
            if fake:
                s = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
                Path(fake).unlink(missing_ok=True)
                s.bind(fake)
            else:
                s = socket.socket(socket.AF_NETLINK, socket.SOCK_DGRAM, 15)  # NETLINK_KOBJECT_UEVENT
                s.bind((0, 1))  # kernel multicast group
            s.setblocking(False)
            self.sel.register(s, selectors.EVENT_READ, self.on_uevent)
            self.uevent_sock = s
        except OSError as e:
            log(f"uevents unavailable ({e}); power changes come from UPower only")

    def _setup_dbus(self) -> None:
        if os.environ.get("HYPRBRO_SEND_DBUS", "1") == "0":
            return
        try:
            b = dbus.Bus(system=True)
            b.add_match(f"type='signal',sender='{UPOWER[0]}',path='{UPOWER[1]}',interface='org.freedesktop.DBus.Properties',member='PropertiesChanged'")
            for name, path, _i in PPD:
                b.add_match(f"type='signal',sender='{name}',path='{path}',interface='org.freedesktop.DBus.Properties',member='PropertiesChanged'")
            self.sysbus = b
            self.sel.register(b.fileno(), selectors.EVENT_READ, self.on_sysbus)
        except (OSError, dbus.DBusError) as e:
            log(f"system bus unavailable ({e}); power from sysfs only, no power profiles")
        if self.cfg["games"].get("gamemode", True):
            try:
                b = dbus.Bus(system=False)
                b.add_match(f"type='signal',interface='{GAMEMODE[2]}'")
                b.add_match(f"type='signal',sender='{GAMEMODE[0]}',interface='org.freedesktop.DBus.Properties'")
                b.add_match(f"type='signal',sender='org.freedesktop.DBus',member='NameOwnerChanged',arg0='{GAMEMODE[0]}'")
                self.sesbus = b
                self.sel.register(b.fileno(), selectors.EVENT_READ, self.on_sesbus)
                self.read_gamemode()
            except (OSError, dbus.DBusError) as e:
                log(f"session bus unavailable ({e}); GameMode not followed")

    def _watch_hypr_dirs(self) -> None:
        if not self.ino:
            return
        hd = detect.hypr_dir()
        if hd.is_dir():
            self.ino.watch(hd, IN_CREATE | IN_MOVED_TO | IN_ONLYDIR)
        else:
            self.ino.watch(env.runtime_dir(), IN_CREATE | IN_MOVED_TO | IN_ONLYDIR)
        forced = os.environ.get("HYPRBRO_HYPR_SIG")
        if forced and (hd / forced).is_dir():
            self.ino.watch(hd / forced, IN_CREATE | IN_MOVED_TO)

    # ---------------------------------------------------------------------------- power
    def read_power(self) -> tuple[bool | None, str]:
        src = self.cfg["power"].get("source", "auto")
        val, why = None, ""
        if src in ("auto", "upower") and self.sysbus:
            try:
                val = not bool(self.sysbus.get_property(*UPOWER, "OnBattery"))
                why = "UPower: " + ("on AC" if val else "on battery")
            except dbus.DBusError as e:
                why = f"UPower: {e}"
        if val is None and src != "upower":
            val, why2 = detect.sysfs_on_ac()
            why = f"sysfs: {why2}"
        if self.cfg["power"].get("follow_ppd", True) and self.sysbus:
            for name, path, iface in PPD:
                try:
                    self.ppd = str(self.sysbus.get_property(name, path, iface, "ActiveProfile"))
                    break
                except dbus.DBusError:
                    continue
        if not self._power_init:
            self.on_ac, self.ac_why, self._power_init = val, why, True  # first reading: no debounce
        return val, why

    def power_changed(self) -> None:
        val, why = self.read_power()
        if val != self.on_ac:
            self.at("ac", self.cfg["timing"]["ac_debounce_s"])
        else:
            self.cancel("ac")
            self.ac_why = why

    def on_timer_ac(self) -> None:
        val, why = self.read_power()
        if val != self.on_ac:
            log(f"power: {self.ac_why} -> {why}")
            self.on_ac, self.ac_why = val, why
            self.evaluate(reason="power")

    def on_uevent(self, sock) -> None:
        try:
            while True:
                data = sock.recv(16384)
                self.events += 1
                if b"SUBSYSTEM=power_supply" in data:
                    self.power_changed()
        except BlockingIOError:
            pass

    def on_sysbus(self, _fd) -> None:
        try:
            msgs = self.sysbus.feed()
        except dbus.DBusError as e:
            log(f"system bus lost ({e})")
            self.sel.unregister(self.sysbus.fileno())
            self.sysbus.close()
            self.sysbus = None
            return
        for m in msgs:
            self.events += 1
            if m["type"] != dbus.SIGNAL or m["member"] != "PropertiesChanged" or not m["body"]:
                continue
            iface, changed = m["body"][0], m["body"][1] if len(m["body"]) > 1 else {}
            if iface == UPOWER[2] and "OnBattery" in changed:
                self.power_changed()
            elif iface in (p[2] for p in PPD) and "ActiveProfile" in changed:
                new = str(changed["ActiveProfile"])
                if new != self.ppd:
                    log(f"power profile: {self.ppd} -> {new}")
                    self.ppd = new
                    self.evaluate(reason="ppd")

    # ---------------------------------------------------------------------------- gamemode
    def read_gamemode(self) -> None:
        try:
            if self.sesbus and self.sesbus.name_has_owner(GAMEMODE[0]):
                self.gamemode = int(self.sesbus.get_property(*GAMEMODE, "ClientCount"))
            else:
                self.gamemode = 0
        except (dbus.DBusError, ValueError, TypeError):
            self.gamemode = 0

    def on_sesbus(self, _fd) -> None:
        try:
            msgs = self.sesbus.feed()
        except dbus.DBusError as e:
            log(f"session bus lost ({e})")
            self.sel.unregister(self.sesbus.fileno())
            self.sesbus.close()
            self.sesbus = None
            return
        if any(m["type"] == dbus.SIGNAL for m in msgs):
            self.events += 1
            self.read_gamemode()
            self.at("games", self.cfg["timing"]["game_settle_s"])

    # ---------------------------------------------------------------------------- hyprland
    def connect_hypr(self) -> bool:
        sig = detect.find_instance()
        if not sig:
            if not self.ino:
                self.at("reconnect", 30.0)
            return False
        path = detect.hypr_dir() / sig / ".socket2.sock"
        try:
            s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            s.connect(str(path))
            s.setblocking(False)
        except OSError as e:
            log(f"cannot connect to Hyprland {sig[-12:]}: {e}")
            if not self.ino:
                self.at("reconnect", 30.0)
            return False
        self.sig, self.s2, self.s2buf = sig, s, b""
        self.sel.register(s, selectors.EVENT_READ, self.on_socket2)
        if self.ino:
            self.ino.watch(detect.hypr_dir() / sig, IN_CREATE | IN_MOVED_TO)
        log(f"following Hyprland {sig[-24:]}")
        if not self.dry and env.live_allowed() and not env.bailed():
            try:
                if str(env.ROOT) not in sys.path:
                    sys.path.append(str(env.ROOT))
                from hardware.lib.desk_events import Follower

                def audio():
                    if str(env.ROOT / "mixer") not in sys.path:
                        sys.path.insert(0, str(env.ROOT / "mixer"))
                    import mixer
                    return mixer
                self.desks = Follower(detect.hypr_dir() / sig, env.state_dir() / "controls",
                                      lambda cmd: detect.request(sig, cmd),
                                      lambda: self.sig == sig and env.live_allowed() and not env.bailed(), audio)
            except (ImportError, OSError, ValueError):
                pass
        if self.walls:
            self.walls.applied.clear()
            self.at("walls", 0.2)
        self.screens_changed(5.0)
        return True

    def drop_hypr(self) -> None:
        self.cancel("desks")
        if self.desks:
            self.desks.close()
            self.desks = None
        if self.s2:
            try:
                self.sel.unregister(self.s2)
            except (KeyError, ValueError):
                pass
            self.s2.close()
        self.s2, self.sig = None, None

    def on_socket2(self, sock) -> None:
        try:
            data = sock.recv(65536)
        except BlockingIOError:
            return
        except OSError:
            data = b""
        if not data:
            log("Hyprland went away; waiting for the next one")
            self.drop_hypr()
            self.games_raw = []
            self.check_games_result()
            if not self.ino:
                self.at("reconnect", 30.0)
            return
        self.s2buf += data
        *lines, self.s2buf = self.s2buf.split(b"\n")
        hit = opened = walls = False
        for line in lines:
            ev = line.split(b">>", 1)[0]
            if ev in HYPR_EVENTS:
                self.events += 1
                hit = True
                opened |= ev == b"openwindow"
            if ev in WALL_EVENTS:
                walls = True
            if ev in SCREEN_EVENTS:
                self.screens_changed(0.5)
            if self.desks and (ev in WALL_EVENTS or ev == b"destroyworkspacev2"):
                try:
                    if self.desks.event(line):
                        self.at("desks", 1.2, keep_earlier=False)
                except OSError:
                    self.desks.close()
                    self.desks = None
        if walls and self.walls and self.walls.active():
            if self.walls.kickflip_draws(self.sig):
                # kickflip draws them natively: only park Noctalia on the current panel once things are quiet
                self.at("walls", WALLS_PARK_S, keep_earlier=False)
            else:
                self.at("walls", 0.0)
        if hit:
            self.at("games", self.cfg["timing"]["game_settle_s"])
        if opened:
            self.at("recheck", self.cfg["timing"]["recheck_after_open_s"], keep_earlier=False)

    def on_inotify(self, _fd) -> None:
        evs = self.ino.read()
        for path, name, mask in evs:
            if path == env.runtime_dir() and name == "hypr":
                self._watch_hypr_dirs()
            elif path == detect.hypr_dir() and mask & (IN_CREATE | IN_MOVED_TO):
                self.ino.watch(path / name, IN_CREATE | IN_MOVED_TO)
        if evs and not self.s2:
            self.at("reconnect", 0.3, keep_earlier=False)

    def on_timer_reconnect(self) -> None:
        if not self.s2 and self.connect_hypr():
            self.check_games()

    def on_timer_desks(self) -> None:
        if self.desks:
            self.desks.settle()

    def on_timer_walls(self) -> None:
        if not (self.walls and self.sig):
            return
        try:
            mons = json.loads(detect.request(self.sig, "j/monitors"))
        except (OSError, ValueError):
            return
        if isinstance(mons, list):
            self.walls.sync(mons, log=log)

    def screens_changed(self, delay: float) -> None:
        if not self.dry and env.live_allowed() and (env.state_dir() / "installed" / "fit").exists():
            self.at("screens", delay, keep_earlier=False)

    def on_timer_screens(self) -> None:
        helper = env.ROOT / "fit" / "lib" / "cursor-screens"
        if not self.sig:
            return
        try:
            scales = {"%.4f" % (round(m["scale"] * 120) / 120) for m in json.loads(detect.request(self.sig, "j/monitors"))}
        except (OSError, ValueError, KeyError, TypeError):
            return
        try:   # Fit notes the scales it knows. Once a day is enough to say that one is still in use.
            seen = json.loads((env.state_dir() / "fit" / "screens.json").read_text())
            scales = scales if any(time.time() - seen.get(s, 0) > 86400 for s in scales) else set()
        except (OSError, ValueError, AttributeError, TypeError):
            pass
        if scales:
            # Its own scope: drawing needs more memory than this service may use.
            try:
                subprocess.run(["setsid", "-f", "systemd-run", "--user", "--scope", "--collect", "--quiet",
                                str(helper), *sorted(scales)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, timeout=5, check=False)
            except (OSError, subprocess.SubprocessError) as e:
                log(f"pointer sizes: {e}")

    def on_timer_games(self) -> None:
        self.check_games()

    def on_timer_recheck(self) -> None:
        self.check_games()

    def check_games(self, initial: bool = False) -> None:
        cls = detect.clients(self.sig) if self.sig else []
        self.games_raw = detect.find_games(cls, self.cfg["games"], gamemode_clients=self.gamemode)
        self.check_games_result(initial)

    def check_games_result(self, initial: bool = False) -> None:
        if self.games_raw:
            self.cancel("games-exit")
            # A launcher and its game can share a class, and Zone looks for the window itself.
            changed = [(g["class"], g.get("address")) for g in self.games_raw] != \
                [(g["class"], g.get("address")) for g in self.games]
            entering = not self.games
            self.games = self.games_raw
            if entering:
                log(f"game: {self.games[0]['class']} ({self.games[0]['reason']})")
            if changed and not initial:
                self.evaluate(reason="game", urgent=entering)
        elif self.games:
            if initial:
                self.games = []
            else:
                self.at("games-exit", self.cfg["timing"]["game_exit_s"])

    def on_timer_games_exit(self) -> None:
        cls = detect.clients(self.sig) if self.sig else []
        self.games_raw = detect.find_games(cls, self.cfg["games"], gamemode_clients=self.gamemode)
        if self.games_raw:
            self.games = self.games_raw
            return
        log("no game for a while: leaving locked-in")
        self.games = []
        self.evaluate(reason="game-exit")

    # ---------------------------------------------------------------------------- decisions
    def inputs(self) -> dict:
        d = {"on_ac": self.on_ac, "power": self.ac_why, "ppd": self.ppd, "games": self.games,
             "gamemode": self.gamemode, "hyprland": self.sig}
        if (self.cfg.get("thermal") or {}).get("enabled"):
            d.update(hot=self.hot, temp_c=self.temp)
        return d

    # ---------------------------------------------------------------------------- thermal (opt-in)
    def thermal_arm(self) -> None:
        """Sample only while it can matter: enabled, and at full-send (could step down) or hot (to step back up).
        The one periodic wakeup Send has, and only when the user turned the rule on."""
        th = self.cfg.get("thermal") or {}
        if th.get("enabled") and self.sensor and (self.applied_level == "full-send" or self.hot):
            self.at("thermal", float(th.get("check_s", 20.0)))
        else:
            self.cancel("thermal")

    def on_timer_thermal(self) -> None:
        th = self.cfg.get("thermal") or {}
        self.temp = detect.cpu_temp(self.sensor)
        now = time.monotonic()
        before = self.hot
        if self.temp is not None:
            if not self.hot:
                if self.temp >= th.get("hot_c", 90.0):
                    self.hot_since = self.hot_since or now
                    if now - self.hot_since >= th.get("hold_s", 30.0):
                        self.hot = True
                else:
                    self.hot_since = None
            elif self.temp <= th.get("cool_c", 78.0):
                self.hot, self.hot_since = False, None
        if self.hot != before:
            log(f"thermal: CPU {self.temp:.0f} °C -> {'hot' if self.hot else 'cooled down'}")
            self.evaluate(reason="thermal", urgent=True)
        self.thermal_arm()

    def set_deadline(self, until):
        # Use a wall-clock deadline so sleeping through it still ends the hold.
        if until == self.until:
            return
        if self.until_fd is not None:
            self.sel.unregister(self.until_fd)
            os.close(self.until_fd)
            self.until_fd = None
        self.until = 0
        if until:
            fd = os.timerfd_create(time.CLOCK_REALTIME, flags=os.TFD_NONBLOCK)
            try:
                os.timerfd_settime(fd, flags=os.TFD_TIMER_ABSTIME, initial=until)
                self.sel.register(fd, selectors.EVENT_READ, self.on_deadline)
            except Exception:
                os.close(fd)
                raise
            self.until_fd, self.until = fd, until

    def set_holder(self, by):
        """A trial ends with the program that holds it. The kernel says when, so nothing polls."""
        if by == self.by:
            return
        if self.by_fd is not None:
            self.sel.unregister(self.by_fd)
            os.close(self.by_fd)
        self.by_fd = self.by = None
        if by:
            fd = os.pidfd_open(by[0])
            self.sel.register(fd, selectors.EVENT_READ, self.on_holder)
            self.by_fd, self.by = fd, by

    def on_holder(self, fd):
        if fd == self.by_fd:
            self.set_holder(None)
            self.evaluate(reason="trial ended", urgent=True)

    def on_deadline(self, fd):
        if fd == self.until_fd:
            self.set_deadline(0)
            self.evaluate(reason="power timer", urgent=True)

    def evaluate(self, reason: str = "", urgent: bool = False) -> None:
        selected = choice.current()
        if not self.dry:
            try:
                self.set_deadline(selected.until)
                self.set_holder(selected.by)
            except (AttributeError, OSError) as error:
                log(f"cannot arm the power timer: {error}")
                selected = choice.Choice(selected.pin, selected.revision)
        d = selected.decide(self.cfg, self.inputs())
        now = time.monotonic()
        if d["level"] != self.applied_level and not urgent and not self.dry and selected.pin is None \
                and d["level"] != "locked-in" and (reason == "start" or "start" in self.timer_at):
            # Batteries can report nonsense while a PC wakes up. The first reading must hold like any later
            # one, or a login on AC pays for two full level switches while the desktop is still drawing.
            self.at("start", self.cfg["timing"]["ac_debounce_s"])
            return
        dwell = self.cfg["timing"]["min_dwell_s"]
        if d["level"] != self.applied_level and not urgent and d["level"] != "locked-in" and \
                now - self.last_switch < dwell and reason != "start":
            self.at("eval", dwell - (now - self.last_switch))
            return
        if self.dry:
            print(json.dumps({"decision": d, "inputs": self.inputs()}), flush=True)
            self.applied_level = d["level"]
            return
        st = state.apply(d, self.cfg, by="sendd", inputs=self.inputs(), log=log, comps_dirs=self.comps)
        choice.acknowledge(selected, st)
        if st["level"] != self.applied_level:
            log(f"level {self.applied_level} -> {st['level']} ({'; '.join(d['reasons'][:2])})")
            self.applied_level = st["level"]
            self.last_switch = now
        self.thermal_arm()

    def on_timer_start(self) -> None:
        self.on_ac, self.ac_why = self.read_power()
        self.evaluate(reason="settled")

    def on_timer_eval(self) -> None:
        self.evaluate(reason="dwell")

    def on_signal(self, fd) -> None:
        try:
            sigs = os.read(fd, 64)
        except BlockingIOError:
            return
        for s in sigs:
            if s in (signal.SIGTERM, signal.SIGINT):
                self.running = False
            elif s == signal.SIGHUP:
                self.cfg, problems = configmod.load()
                for p in problems:
                    log(f"config: {p}")
                self.comps = state.components()
                self.sensor = detect.cpu_temp_sensor((self.cfg.get("thermal") or {}).get("sensor", "auto"))
                if self.walls:
                    self.walls.reload()
                    self.at("walls", 0.0)
                log(f"reloaded (pin: {state.read_pin() or 'none'})")
                self.evaluate(reason="reload", urgent=True)
            elif s == signal.SIGUSR2 and self.walls:
                self.walls.reload()
                self.at("walls", 0.0)
            elif s == signal.SIGUSR1:
                self.read_power()
                self.check_games()
                self.evaluate(reason="recheck", urgent=True)

    # ---------------------------------------------------------------------------- loop
    def run(self) -> int:
        self.setup()
        pidf = pid_file()
        env.atomic_write(pidf, f"{os.getpid()}\n")
        notify_ready()
        try:
            while self.running:
                for key, _mask in self.sel.select(self._timeout()):
                    key.data(key.fileobj)
                self._fire_due()
        finally:
            self.drop_hypr()
            self.set_deadline(0)
            self.set_holder(None)
            try:
                if pidf.read_text().strip() == str(os.getpid()):
                    pidf.unlink()
            except OSError:
                pass
        return 0


def pid_file() -> Path:
    """The live session's daemon: $XDG_RUNTIME_DIR/hyprbro/sendd.pid. A daemon of a sandbox HOME (tests) gets
    its own file keyed by its state dir, so it can never see, signal or block the live one."""
    return env.runtime_dir() / "hyprbro" / pid_name()


def pid_name() -> str:
    if not env.sandboxed():
        return "sendd.pid"
    import hashlib
    return "sendd-" + hashlib.sha1(os.path.realpath(str(env.state_dir())).encode()).hexdigest()[:10] + ".pid"


def running_pid() -> int | None:
    if os.environ.get("HYPRBRO_IN_JAIL"):
        return None
    try:
        pid = int(pid_file().read_text().strip())
        os.kill(pid, 0)
        cmd = Path(f"/proc/{pid}/cmdline").read_bytes()
        return pid if b"sendd" in cmd else None
    except (OSError, ValueError):
        return None


def notify_ready() -> None:
    """sd_notify READY=1 (Type=notify), stdlib only."""
    addr = os.environ.get("NOTIFY_SOCKET")
    if not addr:
        return
    if addr.startswith("@"):
        addr = "\0" + addr[1:]
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as s:
            s.connect(addr)
            s.sendall(b"READY=1")
    except OSError:
        pass


def once(*, ignore_pin: bool = False) -> dict:
    """One-shot evaluation without the loop (bro send auto/why without a running daemon)."""
    d = Daemon(dry_run=True)
    selected = choice.Choice(None, "") if ignore_pin else choice.current()
    snapshot = os.environ.get("HYPRBRO_DRY_SEND_INPUTS")
    if os.environ.get("HYPRBRO_IN_JAIL") and snapshot:
        inputs = json.loads(Path(snapshot).read_text())["inputs"]
        return {"decision": selected.decide(d.cfg, inputs), "inputs": inputs, "cfg": d.cfg}
    if os.environ.get("HYPRBRO_SEND_DBUS", "1") != "0":
        try:
            d.sysbus = dbus.Bus(system=True)
        except (OSError, dbus.DBusError):
            d.sysbus = None
        if d.cfg["games"].get("gamemode", True):
            try:
                d.sesbus = dbus.Bus(system=False)
                d.read_gamemode()
            except (OSError, dbus.DBusError):
                d.sesbus = None
    d.read_power()
    if (d.cfg.get("thermal") or {}).get("enabled"):
        d.temp = detect.cpu_temp(d.sensor)
        prev = state.read_json().get("inputs") or {}
        d.hot = bool(prev.get("hot"))          # hysteresis state is the daemon's; `why` reports it
    d.sig = detect.find_instance()
    d.check_games(initial=True)
    d.games = d.games_raw
    inputs = d.inputs()
    for b in (d.sysbus, d.sesbus):
        if b:
            b.close()
    return {"decision": selected.decide(d.cfg, inputs), "inputs": inputs, "cfg": d.cfg}


def main(argv: list[str]) -> int:
    if argv:
        return options(argv)
    env.require_sane_env("bro-sendd")
    return serve()


def options(argv: list[str]) -> int:
    import argparse
    p = argparse.ArgumentParser(prog="bro-sendd", description="Send: automatic power levels (event-driven).")
    p.add_argument("--dry-run", action="store_true", help="print decisions as JSON lines, apply nothing")
    p.add_argument("--once", action="store_true", help="evaluate once, print JSON, exit")
    a = p.parse_args(argv)
    if not a.dry_run and not a.once:
        env.require_sane_env("bro-sendd")
    if a.once:
        r = once()
        print(json.dumps({"decision": r["decision"], "inputs": r["inputs"]}, indent=2))
        return 0
    return serve(a.dry_run)


def serve(dry_run: bool = False) -> int:
    other = running_pid()
    if other and other != os.getpid() and not dry_run:
        log(f"already running (pid {other})")
        return 0
    try:
        return Daemon(dry_run=dry_run).run()
    except KeyboardInterrupt:
        return 0
