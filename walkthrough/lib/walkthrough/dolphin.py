"""Dolphin, driven: the tutorial's own Dolphin window, moved the way a person would move it.

- Its own process (`--new-window`), so its own D-Bus name `org.kde.dolphin-<pid>`; started floated at a rect.
- A guest profile: Dolphin's config files are copies, everything else in your config is linked, so it looks
  like your Dolphin and nothing it does is saved to yours.
- Going somewhere = the address bar's own "replace location" action, the path typed key by key into this
  window (send_shortcut), Enter. D-Bus `openDirectories` would add a tab per folder; it is only the fallback
  (non-US keyboard layouts), followed by closing the old tab.
- Selecting a file = typing its name into the view (Dolphin's type-ahead). Hidden files, split view and view
  modes are Dolphin's own actions over D-Bus."""
from __future__ import annotations

import os
import shutil
import subprocess
import time
from pathlib import Path
from urllib.parse import quote

from . import env, hypr

APP = "org.kde.dolphin"
COPY = {"kdeglobals", "dolphinrc", "dolphinstaterc", "kiorc", "kservicemenurc", "trashrc", "kxkbrc",
        "baloofilerc", "kactivitymanagerdrc", "ktrashrc", "user-dirs.dirs"}
SKIP = {"session", "dolphin", "plasma-localerc"}
TOUR_RC = {"General": {"ShowFullPath": "true", "RememberOpenedTabs": "false", "ConfirmClosingMultipleTabs": "false",
                       "ConfirmClosingTerminalRunningProgram": "false", "GlobalViewProps": "true",
                       "ShowStatusBar": "true", "BrowseThroughArchives": "false", "OpenExternallyCalledFolderInNewTab": "false",
                       "ShowFullPathInTitlebar": "true", "UseTabForSwitchingSplitView": "false"}}
# The tour's window layout (QMainWindow state): the Places panel shown; Folders, Information and Terminal hidden
# (a fresh Dolphin shows the Terminal panel, which says "Konsole is not installed" on BrOS).
TOUR_STATE = "AAAA/wAAAAD9AAAAAwAAAAAAAACdAAABZ/wCAAAAAvsAAAAWAGYAbwBsAGQAZQByAHMARABvAGMAawAAAAAA/////wAAAAAA////+wAAABQAcABsAGEAYwBlAHMARABvAGMAawEAAAAlAAABZwAAAEQA////AAAAAQAAAAAAAAAA/AIAAAAB+wAAABAAaQBuAGYAbwBEAG8AYwBrAAAAAAD/////AAAAAAD///8AAAADAAAAAAAAAAD8AQAAAAH7AAAAGAB0AGUAcgBtAGkAbgBhAGwARABvAGMAawAAAAAA/////wAAAAAA////AAAB3QAAAWcAAAAEAAAABAAAAAgAAAAI/AAAAAEAAAACAAAAAQAAABYAbQBhAGkAbgBUAG8AbwBsAEIAYQByAQAAAAD/////AAAAAAAAAAA="
CHARS = {"/": ("", "slash"), ".": ("", "period"), "-": ("", "minus"), "_": ("SHIFT", "minus"), "~": ("SHIFT", "grave"),
         " ": ("", "space"), ":": ("SHIFT", "semicolon"), "+": ("SHIFT", "equal"), "=": ("", "equal"),
         ",": ("", "comma")}


def _set_ini(text: str, values: dict) -> str:
    """Set key=value in [Group]s of a KDE ini file, keeping everything else."""
    lines = text.splitlines()
    for group, kv in values.items():
        hdr = f"[{group}]"
        if hdr not in lines:
            lines += ["", hdr]
        start = lines.index(hdr) + 1
        end = start
        while end < len(lines) and not lines[end].startswith("["):
            end += 1
        block = lines[start:end]
        for k, v in kv.items():
            for i, l in enumerate(block):
                if l.split("=", 1)[0].strip() == k:
                    block[i] = f"{k}={v}"
                    break
            else:
                while block and block[-1] == "":
                    block.pop()
                block.append(f"{k}={v}")
        lines[start:end] = block + [""]
    return "\n".join(lines).rstrip() + "\n"


def guest_profile(small: bool = False) -> dict:
    """Rebuild the guest profile and return the environment Dolphin starts with. `small`: the window is small (a
    scaled laptop panel gives ~700 logical pixels), so the icons are one size down and a folder shows ~25 items."""
    base = env.my_cache() / "dolphin"
    if base.exists():
        shutil.rmtree(base, ignore_errors=True)
    cfg, data, state = base / "config", base / "data", base / "state"
    for d in (cfg, data, state):
        d.mkdir(parents=True, exist_ok=True)
    real_cfg, real_data, real_state = env.config_home(), env.data_home(), env.state_home()
    try:
        names = os.listdir(real_cfg)
    except OSError:
        names = []
    for n in names:
        src = real_cfg / n
        if n in SKIP:
            continue
        try:
            if n in COPY and src.is_file():
                shutil.copy2(src, cfg / n)
            else:
                os.symlink(src, cfg / n)
        except OSError:
            pass
    rc = cfg / "dolphinrc"
    try:
        text = rc.read_text() if rc.exists() else ""
    except OSError:
        text = ""
    tour = dict(TOUR_RC)
    if small:
        tour["IconsMode"] = {"IconSize": "32", "PreviewSize": "32"}
    rc.write_text(_set_ini(text, tour))
    for rel in ("user-places.xbel",):
        if (real_data / rel).is_file():
            shutil.copy2(real_data / rel, data / rel)
    if (real_data / "kxmlgui5" / "dolphin").is_dir():
        shutil.copytree(real_data / "kxmlgui5" / "dolphin", data / "kxmlgui5" / "dolphin", dirs_exist_ok=True)
    try:
        st = (real_state / "dolphinstaterc").read_text()
    except OSError:
        st = ""
    (state / "dolphinstaterc").write_text(_set_ini(st, {"State": {"State": TOUR_STATE}}))
    dirs = os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share"
    return {"XDG_CONFIG_HOME": str(cfg), "XDG_DATA_HOME": str(data), "XDG_STATE_HOME": str(state),
            "XDG_DATA_DIRS": f"{real_data}:{dirs}"}


def url(path: str) -> str:
    return "file://" + quote(env.expand(path), safe="/._-~")


class Dolphin:
    def __init__(self, mon: dict, rect: tuple[int, int, int, int]):
        self.mon, self.rect = mon, rect
        self.address = ""
        self.pid = 0
        self.bus = ""
        self.typing = True
        self.hidden = False
        self.split = False
        self.cur = ""
        self.log = []

    # ------------------------------------------------------------------ start / stop
    def start(self, start: str = "/") -> bool:
        before = {c["address"] for c in hypr.clients() if c.get("class") == APP}
        prof = guest_profile(small=self.rect[2] < 900)
        envs = " ".join(f"{k}={v}" for k, v in prof.items())
        cmd = f"env {envs} dolphin --new-window {url(start)}"
        if not hypr.exec_floating(cmd, self.mon, self.rect):
            return False
        c = hypr.wait_window(lambda c: c.get("class") == APP and c["address"] not in before, timeout=15)
        if not c:
            return False
        self.address, self.pid = c["address"], int(c.get("pid") or 0)
        self.bus = self._bus_of(self.pid)
        lay = hypr.keyboard_layout()
        self.typing = os.environ.get("HYPRBRO_WALK_TYPING", "1") != "0" and (lay.split(":")[0] in ("us", "") and
                                                                              lay.split(":")[1] in ("", "basic"))
        for _ in range(60):
            if self._call("org.freedesktop.DBus.Peer.Ping", path="/dolphin/Dolphin_1") is not None:
                break
            time.sleep(0.1)
        self.cur = env.expand(start)
        return True

    def _bus_of(self, pid: int) -> str:
        try:
            raw = Path(f"/proc/{pid}/environ").read_bytes()
        except OSError:
            return os.environ.get("DBUS_SESSION_BUS_ADDRESS", "")
        for kv in raw.split(b"\0"):
            if kv.startswith(b"DBUS_SESSION_BUS_ADDRESS="):
                return kv.split(b"=", 1)[1].decode()
        return os.environ.get("DBUS_SESSION_BUS_ADDRESS", "")

    def alive(self) -> bool:
        return bool(self.address) and any(c["address"] == self.address for c in hypr.clients())

    def geometry(self) -> tuple[int, int, int, int] | None:
        for c in hypr.clients():
            if c["address"] == self.address:
                (x, y), (w, h) = c["at"], c["size"]
                return x - self.mon.get("x", 0), y - self.mon.get("y", 0), w, h
        return None

    def stop(self) -> None:
        if self.address:
            self._call("org.kde.dolphin.MainWindow.quit", path="/dolphin/Dolphin_1")
            end = time.monotonic() + 2.5
            while time.monotonic() < end and self.alive():
                time.sleep(0.1)
            if self.alive():
                hypr.close_window(self.address)
        self.address = ""

    # ------------------------------------------------------------------ D-Bus
    def _call(self, method: str, *args: str, path: str = "/dolphin/Dolphin_1") -> str | None:
        if not self.pid:
            return None
        cmd = ["gdbus", "call", "--session", "--dest", f"{APP}-{self.pid}", "--object-path", path,
               "--method", method, *args]
        e = dict(os.environ)
        if self.bus:
            e["DBUS_SESSION_BUS_ADDRESS"] = self.bus
        try:
            p = subprocess.run(cmd, capture_output=True, text=True, timeout=4, env=e)
        except (OSError, subprocess.TimeoutExpired):
            return None
        return p.stdout.strip() if p.returncode == 0 else None

    def action(self, name: str) -> bool:
        ok = self._call("org.qtproject.Qt.QAction.trigger", path=f"/dolphin/Dolphin_1/actions/{name}") is not None
        if ok and name == "show_hidden_files":
            self.hidden = not self.hidden
        if ok and name == "split_view":
            self.split = not self.split
        return ok

    def is_open(self, path: str) -> bool:
        r = self._call("org.kde.dolphin.MainWindow.isUrlOpen", url(path))
        return bool(r and "true" in r)

    # ------------------------------------------------------------------ typing
    def key(self, key: str, mods: str = "") -> bool:
        return hypr.send_key(self.address, key, mods)

    def type_text(self, text: str, delay: float = 0.055):
        """A generator: one key per step, yielding the pause before the next one."""
        for ch in text:
            if ch.isalpha() and ch.isupper():
                self.key(ch.lower(), "SHIFT")
            elif ch.isalnum():
                self.key(ch)
            elif ch in CHARS:
                mods, k = CHARS[ch]
                self.key(k, mods)
            yield delay

    def go(self, path: str, delay: float = 0.055):
        """A generator: type the path into the address bar and press Enter; D-Bus fallback."""
        target = env.expand(path)
        shown = path if path.startswith("~") else target
        if self.typing:
            self.action("replace_location")
            yield 0.25
            yield from self.type_text(shown, delay)
            yield 0.15
            self.key("Return")
            yield 0.45
            for _ in range(10):
                if self.is_open(target):
                    break
                yield 0.1
            else:
                self.log.append(f"typed {shown!r} but Dolphin is not there; using D-Bus")
                self.typing = False
        if not self.typing and not self.split:
            self._call("org.kde.dolphin.MainWindow.openDirectories", f"['{url(target)}']", "false")
            yield 0.35
            if self.action("activate_prev_tab"):
                self.action("file_close")
            yield 0.2
        self.cur = target

    def select(self, name: str, delay: float = 0.07):
        """A generator: type-ahead the name in the view, so Dolphin's own selection points at it."""
        yield from self.type_text(name, delay)
        yield 0.3
