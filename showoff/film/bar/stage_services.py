"""Private stand-ins for the two services behind the bar's Wi-Fi and sound icons, one set per film stage.

    svc = stage_services.Services(stage, run_dir, log)
    shell_env = svc.start(network=True, sound=True, volume=0.70, ssid="BrOS")   # extra environment for the SHELL only
    svc.memory()
    svc.stop()

Network: a private "system" bus (no service files, nothing can be activated on it) with mock_nm.py on it.
Sound: a private PipeWire core holding one null sink, the default, unmuted. No session manager, and no ALSA, BlueZ,
camera, network or D-Bus module is loaded: there is no device it could open and nowhere a sample could go.
All stages of one rig share a runtime directory, so every socket name carries the stage's own Wayland socket name.
Only bar.py uses this, inside showoff/film/run.sh.
"""
from __future__ import annotations

import os
import select
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
SINK = "bros-film-sink"
NOWHERE = "unix:path=/nonexistent"
SETPRIV = "/usr/bin/setpriv"

BUS_CONF = """<!DOCTYPE busconfig PUBLIC "-//freedesktop//DTD D-Bus Bus Configuration 1.0//EN"
 "http://www.freedesktop.org/standards/dbus/1.0/busconfig.dtd">
<busconfig><listen>unix:path={socket}</listen><auth>EXTERNAL</auth>
<policy context="default"><allow send_destination="*" eavesdrop="true"/><allow eavesdrop="true"/>
<allow own="org.freedesktop.NetworkManager"/></policy></busconfig>
"""

PIPEWIRE_CONF = """# showoff/film/bar/stage_services.py: one private core for one film stage. No device, network or D-Bus module.
context.properties = {{ core.daemon = true  core.name = {remote}  support.dbus = false  log.level = 2 }}
context.spa-libs = {{ audio.convert.* = audioconvert/libspa-audioconvert  support.* = support/libspa-support }}
context.modules = [
    {{ name = libpipewire-module-protocol-native }}
    {{ name = libpipewire-module-access }}
    {{ name = libpipewire-module-metadata }}
    {{ name = libpipewire-module-spa-node-factory }}
    {{ name = libpipewire-module-client-node }}
    {{ name = libpipewire-module-adapter }}
    {{ name = libpipewire-module-link-factory }}
]
context.objects = [
    {{ factory = metadata  args = {{ metadata.name = default
        metadata.values = [ {{ key = default.audio.sink  type = "Spa:String:JSON"  value = {{ "name": "{sink}" }} }} ] }} }}
    {{ factory = adapter  args = {{ factory.name = support.null-audio-sink  node.name = {sink}
        node.description = "BrOS speakers"  media.class = Audio/Sink  audio.position = [ FL FR ]
        node.param.Props = {{ channelVolumes = [ {linear:.6f} {linear:.6f} ]  mute = false }} }} }}
]
"""


class ServiceError(RuntimeError):
    pass


def memory_kb(pid: int) -> dict:
    """{rss, pss, private} of one process, kB. pss charges shared libraries by the share; private is its own."""
    v = {}
    for line in Path(f"/proc/{pid}/smaps_rollup").read_text().splitlines()[1:]:
        key, _, rest = line.partition(":")
        v[key] = int(rest.split()[0])
    return {"rss": v["Rss"], "pss": v["Pss"], "private": v["Private_Clean"] + v["Private_Dirty"]}


class Services:
    def __init__(self, stage, run_dir: Path, log=None):
        self.stage = stage
        self.run_dir = Path(run_dir).resolve()
        self.log = log or (lambda *_: None)
        self.runtime = Path(stage.runtime)
        if str(self.runtime.resolve()).startswith(("/run/", "/var/run/")):
            raise ServiceError(f"{self.runtime} is a real session's runtime directory")
        self.bus_socket = self.runtime / f"bar-sys-{stage.wl}"
        self.remote = f"bar-pw-{stage.wl}"
        self.procs: dict[str, subprocess.Popen] = {}
        # what the SHELL gets: with a service off, an address or remote that nothing listens on
        self.env = {"DBUS_SYSTEM_BUS_ADDRESS": NOWHERE, "PIPEWIRE_RUNTIME_DIR": str(self.runtime),
                    "PIPEWIRE_REMOTE": f"{self.remote}-off"}

    # ------------------------------------------------------------------ processes
    def _own_env(self) -> dict:
        """For the services themselves: the stage's sandbox home and runtime dir, and no bus at all."""
        home = Path(self.stage.home)
        return {"HOME": str(home), "PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "HYPRBRO_NO_LIVE": "1",
                "XDG_RUNTIME_DIR": str(self.runtime), "PIPEWIRE_RUNTIME_DIR": str(self.runtime),
                "XDG_CONFIG_HOME": str(home / "config"), "XDG_DATA_HOME": str(home / "share"),
                "XDG_STATE_HOME": str(home / "state"), "XDG_CACHE_HOME": str(home / "cache"),
                "DBUS_SESSION_BUS_ADDRESS": NOWHERE, "DBUS_SYSTEM_BUS_ADDRESS": NOWHERE, "PIPEWIRE_LOG_SYSTEMD": "false"}

    def _spawn(self, name: str, argv: list[str], env: dict, pipe: bool = False) -> subprocess.Popen:
        # a director that dies without cleaning up takes these with it (the signal follows the spawning THREAD, so
        # only from the main one: a short-lived worker thread must not take its services away when it returns)
        if threading.current_thread() is threading.main_thread() and os.access(SETPRIV, os.X_OK):
            argv = [SETPRIV, "--pdeathsig", "TERM", "--", *argv]
        with open(self.run_dir / f"{name}.log", "w") as f:
            p = subprocess.Popen(argv, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE if pipe else f,
                                 stderr=f, start_new_session=True)
        self.procs[name] = p
        self.stage.children.append(p)           # the stage ends it too, if nobody calls stop()
        return p

    def _wait_socket(self, name: str, path: Path, timeout: float = 8.0) -> None:
        deadline = time.monotonic() + timeout
        while not path.is_socket():
            if self.procs[name].poll() is not None or time.monotonic() > deadline:
                raise ServiceError(f"{name} did not come up (log: {self.run_dir / (name + '.log')})")
            time.sleep(0.01)

    # ------------------------------------------------------------------ up
    def start(self, *, network: bool = True, sound: bool = True, volume: float = 0.70, ssid: str = "BrOS") -> dict:
        """Start what is asked for, check it answers, return the shell's extra environment."""
        t0 = time.monotonic()
        d = self.run_dir / "services"
        d.mkdir(parents=True, exist_ok=True)
        pw_env = self._own_env() | {"PIPEWIRE_REMOTE": self.remote}
        if sound:
            if not 0 < volume <= 1:
                raise ServiceError(f"volume {volume}: the shell shows the muted glyph at 0; use 0..1")
            for suffix in ("", "-manager"):
                (self.runtime / (self.remote + suffix)).unlink(missing_ok=True)
            conf = d / "bros-film-pipewire.conf"
            conf.write_text(PIPEWIRE_CONF.format(remote=self.remote, sink=SINK, linear=volume ** 3))   # cubic scale
            self._spawn("pipewire", ["/usr/bin/pipewire", "-c", str(conf)], pw_env)
        if network:
            self.bus_socket.unlink(missing_ok=True)
            conf = d / "system-bus.conf"
            conf.write_text(BUS_CONF.format(socket=self.bus_socket))
            self._spawn("system-bus", ["/usr/bin/dbus-daemon", f"--config-file={conf}", "--nofork"], self._own_env())
            self._wait_socket("system-bus", self.bus_socket)
            address = f"unix:path={self.bus_socket}"
            p = self._spawn("mock-nm", [sys.executable, "-I", "-B", str(HERE / "mock_nm.py"), address, "--ssid", ssid],
                            self._own_env(), pipe=True)
            if not select.select([p.stdout], [], [], 10)[0] or p.stdout.readline().strip() != b"ready":
                raise ServiceError(f"the mock NetworkManager did not come up (log: {self.run_dir / 'mock-nm.log'})")
            p.stdout.close()
            self.env["DBUS_SYSTEM_BUS_ADDRESS"] = address
        if sound:
            self._wait_socket("pipewire", self.runtime / self.remote)
            r = subprocess.run(["/usr/bin/wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@"], env=pw_env,
                               capture_output=True, text=True, timeout=8)
            if r.stdout.strip() != f"Volume: {volume:.2f}":
                raise ServiceError(f"the private sink does not read {volume:.2f}: {(r.stdout + r.stderr).strip()[:200]}")
            self.env["PIPEWIRE_REMOTE"] = self.remote
        if network or sound:
            self.log(f"bar: private {' and '.join(n for n, on in (('network', network), ('sound', sound)) if on)} "
                     f"up in {time.monotonic() - t0:.2f} s")
        return dict(self.env)

    # ------------------------------------------------------------------ looking, and down
    def pids(self) -> dict:
        return {name: p.pid for name, p in self.procs.items()}

    def memory(self) -> dict:
        return {name: memory_kb(p.pid) for name, p in self.procs.items() if p.poll() is None}

    def stop(self) -> None:
        for p in reversed(list(self.procs.values())):
            if p.poll() is None:
                try:
                    os.killpg(p.pid, signal.SIGTERM)        # each started in its own session: this pid's group only
                    p.wait(timeout=3)
                except ProcessLookupError:
                    pass
                except subprocess.TimeoutExpired:
                    os.killpg(p.pid, signal.SIGKILL)
                    p.wait(timeout=3)
            if p.stdout:
                p.stdout.close()
            if p in self.stage.children:
                self.stage.children.remove(p)
        self.procs.clear()
        for path in (self.bus_socket, *(self.runtime / (self.remote + s)
                                        for s in ("", ".lock", "-manager", "-manager.lock"))):
            path.unlink(missing_ok=True)
