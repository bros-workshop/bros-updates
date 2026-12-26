"""Noctalia 5.6 side of a deck: color palette, theme source, wallpaper, night light.

Two layers, reconciled on each ride:
1. Baseline: ~/.config/noctalia/hyprbro.toml. Noctalia merges every *.toml in its config dir in name
   order, so it wins over config.toml. It is what a fresh install (empty settings.toml) shows.
2. Live: when Noctalia runs, `noctalia msg` (color-scheme-set / theme-mode-set / wallpaper-set /
   config-set). Those persist in ~/.local/state/noctalia/settings.toml, which beats every config file,
   exactly as if the user had clicked them in Noctalia's settings.
A custom palette is ~/.config/noctalia/palettes/hyprbro-<deck>.json (palette format version 2).
"""
import fcntl
import hashlib
import json
import math
import os
import shutil
import socket
import subprocess
import tempfile
from pathlib import Path

from . import colors, env

DROPIN = "hyprbro.toml"

# target hues (OKLCH degrees) for ANSI colors
TRANSITIONS = ("fade", "wipe", "disc", "stripes", "zoom", "honeycomb", "vortex", "pixel",
               "diamond", "golden", "melt", "crt")
ANSI_ORDER = ("black", "red", "green", "yellow", "blue", "magenta", "cyan", "white")
ANSI_HUES = {"red": 25, "green": 145, "yellow": 95, "blue": 255, "magenta": 330, "cyan": 200}


def palette_name(deck: dict) -> str:
    return "hyprbro-" + deck["name"]


def _hue(c: str) -> float:
    _, a, b = colors.to_oklab(c)
    return math.degrees(math.atan2(b, a)) % 360


def _oklch(L: float, C: float, h: float) -> str:
    return colors.from_oklab(L, C * math.cos(math.radians(h)), C * math.sin(math.radians(h)))


def terminal(deck: dict) -> dict:
    """16 ANSI colors: palette colors where one sits near the target hue, else synthesized at that hue
    (so a monochrome deck still gets a readable red for errors)."""
    pal = deck["palette"]
    pool = list(dict.fromkeys(pal["rainbow"] + [pal["accent"], pal["accent2"], pal["good"], pal["warn"], pal["bad"]]))
    pool = [c for c in pool if colors.chroma(c) > 0.06 and 0.45 < colors.lightness(c) < 0.95]
    want = (pal.get("terminal") or {})
    normal, bright = {}, {}
    for name, h in ANSI_HUES.items():
        best = min(pool, key=lambda c: min(abs(_hue(c) - h), 360 - abs(_hue(c) - h)), default=None)
        if best is not None and min(abs(_hue(best) - h), 360 - abs(_hue(best) - h)) <= 28:
            base = best
        else:
            base = _oklch(0.72, 0.13, h)
        normal[name] = colors.set_lightness(base, min(max(colors.lightness(base), 0.62), 0.78))
        bright[name] = colors.set_lightness(base, min(colors.lightness(normal[name]) + 0.1, 0.9))
    normal["black"] = colors.mix(pal["bg"], pal["fg"], 0.18)
    bright["black"] = colors.mix(pal["bg"], pal["fg"], 0.38)
    normal["white"] = colors.mix(pal["fg"], pal["bg"], 0.18)
    bright["white"] = pal["fg"]
    normal.update((want.get("normal") or {}))
    bright.update((want.get("bright") or {}))
    return {
        "background": pal["bg"], "foreground": pal["fg"],
        "cursor": pal["accent"], "cursor_text": pal["bg"],
        "selection_bg": colors.mix(pal["bg"], pal["accent"], 0.35), "selection_fg": pal["fg"],
        "normal": {k: colors.strip_alpha(normal[k]) for k in ANSI_ORDER},
        "bright": {k: colors.strip_alpha(bright[k]) for k in ANSI_ORDER},
    }


def palette_json(deck: dict) -> dict:
    pal = {k: (colors.strip_alpha(v) if isinstance(v, str) and v.startswith("#") else v) for k, v in deck["palette"].items()}
    rb = [colors.strip_alpha(c) for c in pal["rainbow"]]
    # tertiary: the rainbow color farthest (in hue) from primary and secondary
    def dist(c):
        hs = [_hue(pal["accent"]), _hue(pal["accent2"])]
        return min(min(abs(_hue(c) - h), 360 - abs(_hue(c) - h)) for h in hs) + colors.chroma(c) * 50
    tert = max(rb, key=dist) if len(rb) > 1 else colors.mix(pal["accent"], pal["fg"], 0.4)
    dark = {
        "primary": pal["accent"], "on_primary": colors.on_color(pal["accent"], pal["bg"], "#ffffff"),
        "secondary": pal["accent2"], "on_secondary": colors.on_color(pal["accent2"], pal["bg"], "#ffffff"),
        "tertiary": tert, "on_tertiary": colors.on_color(tert, pal["bg"], "#ffffff"),
        "error": pal["bad"], "on_error": colors.on_color(pal["bad"], pal["bg"], "#ffffff"),
        "surface": pal["bg"], "on_surface": pal["fg"],
        "surface_container": pal["surface"], "on_surface_variant": pal["muted"],
        "outline_variant": colors.mix(pal["surface"], pal["fg"], 0.18),
        "shadow": "#000000",
        "hover": colors.mix(pal["surface"], pal["accent"], 0.22), "on_hover": pal["fg"],
        "terminal": terminal(deck),
    }
    return {"version": 2, "base": "HyprBro", "dark": dark}


# ------------------------------------------------------------------------------------- TOML out
def _toml_str(s: str) -> str:
    return json.dumps(s, ensure_ascii=False)  # JSON strings are valid TOML basic strings


def _toml_val(v) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return repr(v)
    if isinstance(v, str):
        return _toml_str(v)
    if isinstance(v, list):
        return "[ " + ", ".join(_toml_val(x) for x in v) + " ]"
    raise TypeError(type(v))


def multi(deck: dict) -> bool:
    """Per-workspace wallpapers in use (wallpapers.mode continuation|variants with a set)."""
    from . import deck as deckmod
    ws = deck.get("wallpapers") or {}
    return ws.get("mode", "single") != "single" and len(deckmod.wallpaper_set(deck)) > 1


def frozen_name(deck: dict) -> str:
    return "hyprbro-" + deck["name"] + "-frozen"


def wanted(deck: dict) -> dict:
    """What the deck asks Noctalia for: {'theme': {...}, 'wallpaper': {...}, 'wallpaper.default': {...},
    'nightlight': {...}} (only keys the deck actually sets)."""
    n = deck.get("noctalia") or {}
    out: dict[str, dict] = {}
    th = {}
    src = n.get("palette", "wallpaper")
    switching = n.get("set_wallpaper", True) and multi(deck)
    if src == "wallpaper" and switching:
        # a wallpaper-derived palette would be regenerated (and the whole shell re-colored) on every
        # workspace switch: freeze it once from panel 1 instead
        th.update(source="custom", custom_palette=frozen_name(deck))
    elif src == "deck":
        th.update(source="custom", custom_palette=palette_name(deck))
    elif src == "wallpaper":
        th.update(source="wallpaper", wallpaper_scheme=n.get("wallpaper_scheme", "m3-tonal-spot"))
    elif src == "builtin":
        th.update(source="builtin", builtin=n.get("builtin", "Noctalia"))
    if n.get("mode", "dark") != "keep":
        th["mode"] = n.get("mode", "dark")
    th["sync_color_scheme"] = False     # Fit sets it, from light or dark mode; the shell would put its own back
    out["theme"] = th
    wp = {}
    if n.get("wallpaper_fill", "keep") != "keep":
        wp["fill_mode"] = n["wallpaper_fill"]
    if n.get("wallpaper_transition"):
        wp["transition"] = list(n["wallpaper_transition"])
    if switching:
        ms = int((deck.get("wallpapers") or {}).get("transition_ms", 300))
        wp["transition"] = ["fade"]
        wp["transition_duration"] = float(ms)
    if wp:
        out["wallpaper"] = wp
    from . import deck as deckmod
    path = (deckmod.wallpaper_set(deck) or [""])[0] if multi(deck) else (deck.get("wallpaper") or "")
    if n.get("set_wallpaper", True) and path and Path(path).is_file():
        out["wallpaper.default"] = {"path": path}
    if n.get("nightlight", "keep") != "keep":
        out["nightlight"] = {"held_by": deck.get("title") or deck["name"], "held_mode": n["nightlight"]}
    return out


def dropin_text(deck: dict) -> str:
    lines = [
        "# HyprBro LongBoard: bar settings of deck " + _toml_str(deck["name"]) + ".",
        "# Generated by `bro deck ride` (edits are overwritten). The bar reads every *.toml here in",
        "# name order, so this file beats config.toml; choices saved in",
        "# ~/.local/state/noctalia/settings.toml still beat this file.",
    ]
    for sec, kv in wanted(deck).items():
        lines.append("")
        lines.append(f"[{sec}]")
        for k, v in kv.items():
            lines.append(f"{k} = {_toml_val(v)}")
    return "\n".join(lines) + "\n"


# ------------------------------------------------------------------------------------- IPC guard
# Noctalia selects its socket via XDG_RUNTIME_DIR and WAYLAND_DISPLAY independently of HOME. A nested test
# can therefore find the live shell. The socket is $XDG_RUNTIME_DIR/noctalia-$WAYLAND_DISPLAY.sock;
# every message now goes only to a Noctalia that belongs to OUR home: the process listening on that socket must
# have HOME == our HOME. A sandbox can therefore reach only a Noctalia it started itself; the jail and tests that
# run with the real HOME reach none.
_GUARD_CACHE: dict = {}


def ipc_socket() -> Path | None:
    disp = os.environ.get("WAYLAND_DISPLAY") or ""
    if not disp or "/" in disp:
        return None
    rt = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    return Path(rt) / f"noctalia-{disp}.sock"


def socket_owner(sock: Path) -> int | None:
    """pid of the noctalia process listening on `sock` (/proc/net/unix inode -> /proc/<pid>/fd), None if unknown."""
    inode = None
    try:
        with open("/proc/net/unix") as f:
            next(f, None)
            for line in f:
                parts = line.split()
                if len(parts) >= 8 and parts[7] == str(sock) and int(parts[3], 16) & 0x10000:   # __SO_ACCEPTCON
                    inode = parts[6]
                    break
    except OSError:
        return None
    if not inode:
        return None
    target = f"socket:[{inode}]"
    for pid in os.listdir("/proc"):
        if not pid.isdigit():
            continue
        try:
            with open(f"/proc/{pid}/comm") as f:
                if f.read().strip() != "noctalia":
                    continue
            for fd in os.listdir(f"/proc/{pid}/fd"):
                if os.readlink(f"/proc/{pid}/fd/{fd}") == target:
                    return int(pid)
        except OSError:
            continue
    return None


def process_home(pid: int) -> str | None:
    try:
        for kv in Path(f"/proc/{pid}/environ").read_bytes().split(b"\0"):
            if kv.startswith(b"HOME="):
                return os.path.realpath(kv[5:].decode(errors="replace"))
    except OSError:
        pass
    return None


def _stand_in(exe: str) -> bool:
    """HYPRBRO_NOCTALIA pointing at something other than the real client = a test double (records calls)."""
    real = shutil.which("noctalia")
    return bool(os.environ.get("HYPRBRO_NOCTALIA")) and (not real or os.path.realpath(exe) != os.path.realpath(real))


def ipc_ok() -> tuple[bool, str]:
    """May a `noctalia msg` go out from this process? (allowed, why)."""
    if os.environ.get("HYPRBRO_IN_JAIL"):
        return False, "in core's jail"
    exe = noctalia_bin()
    if not exe:
        return False, "noctalia not installed"
    if _stand_in(exe):
        return True, "test stand-in"            # a recording double reaches nothing
    if os.environ.get("HYPRBRO_NO_LIVE") == "1":
        return False, "HYPRBRO_NO_LIVE=1"
    if env.sandboxed() and not env.live_allowed():
        return False, "sandbox HOME without a test compositor"
    sock = ipc_socket()
    if sock is None:
        return False, "no WAYLAND_DISPLAY (or an absolute one)"
    try:
        st = sock.stat()
    except OSError:
        return False, f"no bar on {sock}"
    home = os.path.realpath(str(env.home()))
    key = (str(sock), st.st_ino, st.st_mtime_ns, home)
    if key in _GUARD_CACHE:
        return _GUARD_CACHE[key]
    pid = socket_owner(sock)
    owner = process_home(pid) if pid else None
    testing = bool(os.environ.get("HYPRBRO_TEST"))
    if owner is None:
        # can't tell whose it is: fine for you in your own session, never from a sandbox or a test
        res = (False, f"can't tell whose bar is on {sock}") if (env.sandboxed() or testing) else (True, "own session (unverified)")
    elif owner != home:
        res = (False, f"the bar on {sock} belongs to HOME={owner}, not {home}")
    elif testing and not env.sandboxed():
        res = (False, "a test with the real HOME must not talk to the session's bar")
    else:
        res = (True, f"pid {pid}")
    _GUARD_CACHE[key] = res
    return res


# ------------------------------------------------------------------------------------- applying
def noctalia_bin() -> str | None:
    return os.environ.get("HYPRBRO_NOCTALIA") or shutil.which("noctalia")


PATIENCE = 0.0      # a helper nobody waits for sets its own: a busy shell is slow, not gone


def msg(*args: str, timeout: float = 4.0) -> tuple[bool, str]:
    exe = noctalia_bin()
    if not exe:
        return False, "noctalia not installed"
    ok, why = ipc_ok()
    if not ok:
        return False, f"not sent ({why})"
    try:
        r = subprocess.run([exe, "msg", *args], capture_output=True, text=True, timeout=max(timeout, PATIENCE))
    except (OSError, subprocess.TimeoutExpired) as e:
        return False, str(e)
    return r.returncode == 0, (r.stdout + r.stderr).strip()


def running() -> bool:
    if not env.live_allowed():
        return False
    ok, out = msg("status", timeout=2.0)
    return ok and out.lstrip().startswith("{")


def nightlight_state_file() -> Path:
    return env.state_dir() / "longboard" / "nightlight-before"


def sync_afterglow(hold: dict | None, notes: list[str]) -> bool:
    """Deck holds live only in the drop-in. Retire a pre-Afterglow save after verified restoration."""
    saved = nightlight_state_file()

    def command(*args):
        ok, out = msg(*args)
        return out.strip() if ok and not out.startswith("error:") else None

    def set_schedule(value):
        if command("config-set", "nightlight.enabled", value) != "ok":
            return False
        return command("config-get", "nightlight.enabled") == value

    ok, reply = msg("afterglow-status")
    if "unknown command" in reply.lower() and (not ok or reply.startswith("error:")):
        # An older running shell still needs the old live setting. A timeout
        # or an unreadable reply must never be mistaken for that version.
        if hold:
            if not saved.exists():
                before = command("config-get", "nightlight.enabled")
                if before not in ("true", "false"):
                    return False
                env.atomic_write(saved, before + "\n")
            return set_schedule(_toml_val(hold["held_mode"] == "on"))
    else:
        try:
            status = json.loads(reply)
        except ValueError:
            return False
        if not ok or not isinstance(status, dict) or not isinstance(status.get("held_by"), str):
            return False
        if hold or status["held_by"]:
            # Inotify may not have seen the newly renamed drop-in yet. Do
            # not persist a Deck's hold as a personal settings override.
            if command("config-reload") != "ok":
                return False
            try:
                current = json.loads(command("afterglow-status") or "")
            except ValueError:
                return False
            if not isinstance(current, dict) or current.get("held_by") != (hold or {}).get("held_by", ""):
                return False
    if saved.exists():
        previous = saved.read_text().strip()
        if previous not in ("true", "false"):
            notes.append("The old night light setting is unreadable. Left it alone.")
            return False
        if not set_schedule(previous):
            return False
        saved.unlink(missing_ok=True)
        notes.append("Restored the schedule from before the old night light override.")
    return True


def picture_colors(image: str, scheme: str, mode: str = "dark") -> dict | None:
    """Every color the shell makes out of `image`, asked of its own tool once (`noctalia theme`).
    None when noctalia is missing or fails."""
    exe = noctalia_bin()
    if not exe or not Path(image).is_file():
        return None
    # Multiple Decks and workspaces can use one picture. Cache successful
    # output by image, scheme and generator, including for private stages.
    try:
        stat = Path(image).stat()
        binary = Path(shutil.which(exe) or exe).stat()
        key = (image, stat.st_ino, stat.st_size, stat.st_mtime_ns, scheme,
               exe, binary.st_ino, binary.st_mtime_ns) + ((mode,) if mode != "dark" else ())
        path = env.cache_dir() / "palettes" / (hashlib.sha256(repr(key).encode()).hexdigest() + ".json")
        try:
            t = json.loads(path.read_text())
            if not isinstance(t, dict) or "primary" not in t:
                raise ValueError
        except (OSError, ValueError):
            path.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
                out = Path(tmp) / "palette.json"
                r = subprocess.run([exe, "theme", image, "--scheme", scheme, "--" + mode, "-o", str(out)],
                                   capture_output=True, text=True, timeout=30)
                t = json.loads(out.read_text()) if r.returncode == 0 else None
                if isinstance(t, dict) and "primary" in t:
                    out.replace(path)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None
    if not isinstance(t, dict) or "primary" not in t:
        return None
    return t.get(mode, t)


def frozen_palette(image: str, scheme: str) -> dict | None:
    """Noctalia's own wallpaper palette for `image`, as a palette file (format 2)."""
    t = picture_colors(image, scheme)
    if t is None:
        return None
    roles = ("primary", "on_primary", "secondary", "on_secondary", "tertiary", "on_tertiary", "error", "on_error",
             "surface", "on_surface", "surface_container", "on_surface_variant", "outline_variant", "shadow", "hover", "on_hover")
    dark = {k: t[k] for k in roles if k in t}
    names = ("black", "red", "green", "yellow", "blue", "magenta", "cyan", "white")
    term = {k[len("terminal_"):]: t[k] for k in ("terminal_background", "terminal_foreground", "terminal_cursor",
                                                  "terminal_cursor_text", "terminal_selection_bg", "terminal_selection_fg") if k in t}
    term["normal"] = {c: t[f"terminal_normal_{c}"] for c in names if f"terminal_normal_{c}" in t}
    term["bright"] = {c: t[f"terminal_bright_{c}"] for c in names if f"terminal_bright_{c}" in t}
    dark["terminal"] = term
    return {"version": 2, "base": "HyprBro", "dark": dark}


def wallpaper_preferences(wanted: dict) -> tuple[list[tuple[str, ...]], dict, Path]:
    """Remember preferences before overriding them and restore them when the deck lets go."""
    state = env.state_dir() / "longboard"
    saved = state / "wallpaper-preferences-before"
    legacy = state / "transition-before"
    try:
        previous = json.loads(saved.read_text())
    except (OSError, ValueError):
        previous = {}
    if not isinstance(previous, dict):
        previous = {}
    if legacy.is_file():
        try:
            old = json.loads(legacy.read_text())
            previous.setdefault("transition", old["transition"])
            previous.setdefault("transition_duration", old["duration"])
        except (OSError, ValueError, TypeError, KeyError):
            pass
    from . import library
    if chosen := library.crossfade():
        # a Deck with a picture per desktop has a fade of its own; this is what it gives back
        previous["transition_duration"] = _toml_val(float(library.CROSSFADES[chosen]))
    calls = []
    for key in ("fill_mode", "transition", "transition_duration"):
        setting = f"wallpaper.{key}"
        if key in wanted:
            if key not in previous:
                ok, value = msg("config-get", setting)
                if ok and value.strip():
                    previous[key] = value.strip()
            calls.append(("config-set", setting, _toml_val(wanted[key])))
        elif isinstance(previous.get(key), str):
            calls.append(("config-set", setting, previous[key]))
    if previous:
        env.write_if_changed(saved, json.dumps(previous) + "\n")
    else:
        saved.unlink(missing_ok=True)
    legacy.unlink(missing_ok=True)
    return calls, previous, saved


def apply(deck: dict, log=print, *, incremental=False, part="all") -> list[str]:
    """Write palette + drop-in; push the change to a running Noctalia. Returns a list of notes.

    New colors keep the shell busy for a few hundred ms, and it answers nothing meanwhile. So a ride asks for the
    picture and the colors without waiting for them (part="paint") and leaves what nobody sees change for later
    (part="finish"). part="files": only the files, because the ride itself tells the shell (moment.py)."""
    notes = []
    if part in ("paint", "finish"):
        _in_turn()
    if part == "finish" and not missed():
        while _TURN:   # what is left runs when the machine is idle; the next ride must not wait for it
            _TURN.pop().close()
        if running():
            return _apply_rest(deck, notes, alone=False)
        if not missed():
            _remember_pending("later")
        return notes
    cfg = env.noctalia_config_dir()
    palette_changed = False
    n = deck.get("noctalia") or {}
    if n.get("palette") == "deck":
        p = cfg / "palettes" / (palette_name(deck) + ".json")
        palette_changed = env.write_if_changed(p, json.dumps(palette_json(deck), indent=2) + "\n")
        notes.append(f"palette {p}")
    if n.get("palette", "wallpaper") == "wallpaper" and n.get("set_wallpaper", True) and multi(deck):
        from . import deck as deckmod
        # colors from YOUR picture: the deck's single wallpaper (your pick, e.g. a photo of yours, or the deck's own
        # = panel 1 of its set), frozen once so switching workspaces never re-colors the shell
        panel1 = deck.get("wallpaper") if deck.get("wallpaper") and Path(deck["wallpaper"]).is_file() else deckmod.wallpaper_set(deck)[0]
        p = cfg / "palettes" / (frozen_name(deck) + ".json")
        pal = frozen_palette(panel1, n.get("wallpaper_scheme", "m3-tonal-spot"))
        if pal is None:
            pal = palette_json(deck)       # no noctalia binary: the deck's own palette, still static
        palette_changed = env.write_if_changed(p, json.dumps(pal, indent=2) + "\n")
        notes.append(f"frozen palette {p}")
    changed = env.write_if_changed(cfg / DROPIN, dropin_text(deck))
    notes.append(f"baseline {cfg / DROPIN}")

    if part == "files":   # moment.py tells the shell. Until it has, the shell has not heard of this Deck.
        _remember_pending("missed")
        return notes
    if incremental and not changed and not palette_changed and not pending() and not held():
        return notes + ["unchanged"]
    # The first message of a ride finds out as well.
    if not (part == "paint" and env.live_allowed() and ipc_ok()[0]) and not running():
        why = ipc_ok()[1] if env.live_allowed() else "no live session from here"
        notes.append(f"bar not reachable ({why}): baseline only (applies when the bar starts; "
                     "settings saved there still win)")
        # A running shell can receive the change immediately. Hiding its IPC
        # socket in a preview must not invent a next-login replay.
        if not (os.environ.get("HYPRBRO_IN_JAIL") and os.environ.get("HYPRBRO_DRY_NOCTALIA_ACTIVE") == "1"):
            _remember_pending("later")
        return notes
    pictures, recolor = _messages(deck, notes)
    failed = not all([_send(c, notes) for c in pictures])
    if part == "paint":
        _remember_pending("missed" if failed else "later")
        if recolor:
            _send_along(recolor)
        return notes
    failed |= not all([_send(c, notes) for c in recolor])
    return _apply_rest(deck, notes, failed)


def messages(deck: dict) -> list[tuple[str, ...]]:
    """What a running shell is told about this Deck's look."""
    pictures, recolor = _messages(deck, [])
    return pictures + recolor


def _messages(deck: dict, notes: list[str]) -> tuple[list[tuple[str, ...]], list[tuple[str, ...]]]:
    from . import walls
    n = deck.get("noctalia") or {}
    want = wanted(deck)
    th = want.get("theme", {})
    # the wallpaper comes before the colors, which hold up everything after them
    calls: list[tuple[str, ...]] = []
    recolor: list[tuple[str, ...]] = []
    if "wallpaper.default" in want:
        calls.append(("wallpaper-set", want["wallpaper.default"]["path"]))
    if n.get("set_wallpaper", True) and multi(deck):
        # each monitor straight to its active workspace's panel (bro-sendd keeps it so afterwards)
        st = walls.read_state()
        if st.get("deck") != deck.get("name"):
            st = walls.build(deck)
        calls.extend(("wallpaper-set", conn, img) for conn, img in walls.desired(st, walls.hypr_monitors()).items())
    if held():
        # a preview session (bro wallpaper try): the shell keeps the colors it had until `keep` or `undo`
        notes.append("colors held for the preview (bro wallpaper keep / undo)")
    else:
        if "mode" in th:
            recolor.append(("theme-mode-set", th["mode"]))
        if th.get("source") == "custom":
            recolor.append(("color-scheme-set", "custom", th["custom_palette"]))
        elif th.get("source") == "wallpaper":
            recolor.append(("color-scheme-set", "wallpaper", th["wallpaper_scheme"]))
        elif th.get("source") == "builtin":
            recolor.append(("color-scheme-set", "builtin", th["builtin"]))
    return calls, recolor


def _send(call: tuple[str, ...], notes: list[str]) -> bool:
    ok, out = msg(*call)
    notes.append(f"noctalia msg {' '.join(call)}: {'ok' if ok else 'FAILED ' + out}")
    return ok


def ask(command: str, calls: list[tuple[str, ...]], timeout: float = 4.0) -> tuple[bool, str]:
    """One message about several others, straight over the shell's socket: a ride has no time for a program each.
    For after ipc_ok. A test's stand-in has no socket, so it hears the others one by one."""
    sock = ipc_socket()
    if sock is None or _stand_in(noctalia_bin() or ""):
        return False, "no socket"
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(timeout)
            s.connect(str(sock))
            s.sendall((command + " " + "\n".join(" ".join(c) for c in calls)).encode())
            s.shutdown(socket.SHUT_WR)
            said = b""
            while part := s.recv(4096):
                said += part
    except OSError as e:
        return False, str(e)
    return not said.startswith(b"error"), said.decode(errors="replace").strip()


def turn():
    """Wait for the colors of the ride before this one. -> the lock, held until it is closed."""
    path = _pending_file().with_name("recolor.lock")
    path.parent.mkdir(parents=True, exist_ok=True)
    lock = open(path, "w")
    fcntl.flock(lock, fcntl.LOCK_EX)
    return lock


_TURN = []


def _in_turn() -> None:
    """The same for a hook: held until this process and what it sent along are done."""
    _TURN.append(turn())


def _send_along(calls: list[tuple[str, ...]]) -> None:
    """Send these in order from a process of their own, which leaves word when the shell did not take one."""
    if os.fork():
        return
    try:
        os.setsid()
        quiet = os.open(os.devnull, os.O_RDWR)
        for fd in range(3):
            os.dup2(quiet, fd)
        if not all([_send(c, []) for c in calls]):
            _remember_pending("missed")
    finally:
        os._exit(0)


def _apply_rest(deck: dict, notes: list[str], failed=False, *, alone=True) -> list[str]:
    """How the next picture comes in, and the Deck's hold on Afterglow. alone=False: another ride may begin meanwhile,
    and "missed" is then its word."""
    want = wanted(deck)
    failed |= not _apply_preferences(want.get("wallpaper", {}), notes)
    synced = sync_afterglow(want.get("nightlight"), notes)
    if not synced:
        notes.append("Could not confirm Afterglow. LongBoard will try again at sign-in.")
    if alone or not missed():
        _remember_pending("missed" if failed else "" if synced else "later")
    return notes


def _apply_preferences(wallpaper_want: dict, notes: list[str]) -> bool:
    """Send how pictures come in and keep what the Deck borrowed. True when the shell took all of it."""
    failed = False
    preferences, previous, preference_path = wallpaper_preferences(wallpaper_want)
    for c in preferences:
        ok = _send(c, notes)
        failed |= not ok
        key = c[1].removeprefix("wallpaper.")
        if ok and key not in wallpaper_want:
            previous.pop(key, None)
    if previous:
        env.write_if_changed(preference_path, json.dumps(previous) + "\n")
    else:
        preference_path.unlink(missing_ok=True)
    return not failed


def borrowed() -> dict:
    """What the shell had before a Deck, or a try, set how pictures come in and sit: raw values by key."""
    try:
        found = json.loads((env.state_dir() / "longboard" / "wallpaper-preferences-before").read_text())
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def borrow(key: str, value: str | None) -> None:
    """Note one of them (None = forget it), so that whoever applies the next Deck gives it back."""
    previous = borrowed()
    if value is None:
        previous.pop(key, None)
    else:
        previous.setdefault(key, value)
    path = env.state_dir() / "longboard" / "wallpaper-preferences-before"
    if previous:
        env.write_if_changed(path, json.dumps(previous) + "\n")
    else:
        path.unlink(missing_ok=True)


def apply_crossfade(deck: dict, ms: int) -> bool:
    """A new fade time, with the picture and the colors left alone. False: the shell gets it at sign-in."""
    path = env.state_dir() / "longboard" / "wallpaper-preferences-before"
    try:
        previous = json.loads(path.read_text())
    except (OSError, ValueError):
        previous = {}
    if not isinstance(previous, dict):
        previous = {}
    previous["transition_duration"] = _toml_val(float(ms))
    env.write_if_changed(path, json.dumps(previous) + "\n")
    if running() and _apply_preferences(wanted(deck).get("wallpaper", {}), []):
        return True
    if not pending():
        _remember_pending("later")
    return False


def _pending_file() -> Path:
    return env.state_dir() / "longboard" / "noctalia-pending"


def _remember_pending(what: str) -> None:
    """what: "missed" when the shell did not take the picture or colors, "later" for anything else, "" when done."""
    if what:
        env.write_if_changed(_pending_file(), what + "\n")
    else:
        _pending_file().unlink(missing_ok=True)


def pending() -> bool:
    return _pending_file().exists()


def unheard() -> str:
    """The word that was left, "" for none."""
    try:
        return _pending_file().read_text().strip()
    except OSError:
        return ""


def missed() -> bool:
    return unheard() == "missed"


# ------------------------------------------------------------------------------------- preview: hold the colors
HOLD_PALETTE = "hyprbro-hold"


def hold_file() -> Path:
    return env.state_dir() / "longboard" / "colors-held"


def _alive(pid: int) -> str:
    """When this process started, so a later one with the same number is not taken for it. "" = gone."""
    try:
        stat = Path(f"/proc/{pid}/stat").read_text()
    except OSError:
        return ""
    fields = stat[stat.rindex(")") + 2:].split()
    return "" if fields[0] in "ZX" else fields[19]


def _hold() -> dict | None:
    """The hold, or None. One that belongs to a process (Studio's try-on) ends with it."""
    try:
        hold = json.loads(hold_file().read_text() or "{}")
    except OSError:
        return None
    except ValueError:
        hold = {}
    hold = hold if isinstance(hold, dict) else {}
    if "keeper" in hold and _alive(hold["keeper"]) != hold.get("born"):
        return None
    return hold


def held() -> bool:
    return _hold() is not None


def worn() -> bool:
    """A wallpaper is being tried on in Studio: what is on the screen is not what is saved."""
    return "keeper" in (_hold() or {})


def hold_colors(keeper: int | None = None) -> str:
    """Keep the shell's colors while pictures are previewed: with colors from the wallpaper, Noctalia regenerates
    the whole palette on every wallpaper-set (the shell flashes through a new color scheme per click). Freeze the
    current colors (Noctalia's own generator run offline on the picture showing now) and select them; release()
    gives the source back. Idempotent. Returns a note."""
    if held():
        return "colors already held"
    whose = {"keeper": keeper, "born": _alive(keeper)} if keeper else {}
    ok, cur = msg("color-scheme-get", timeout=2.0)
    if not ok:
        env.atomic_write(hold_file(), json.dumps(whose) + "\n")
        return "colors held (bar not reachable)"
    src, _, name = cur.strip().partition(" ")
    env.atomic_write(hold_file(), json.dumps({"source": src, "name": name.strip()} | whose) + "\n")
    if src != "wallpaper":
        return f"colors are {src} {name.strip()}: nothing to hold"
    ok, img = msg("wallpaper-get", timeout=2.0)
    pal = frozen_palette(img.strip(), name.strip() or "m3-tonal-spot") if ok else None
    if pal is None:
        return "colors held (could not freeze them: they may follow the preview)"
    env.write_if_changed(env.noctalia_config_dir() / "palettes" / (HOLD_PALETTE + ".json"), json.dumps(pal, indent=2) + "\n")
    ok, out = msg("color-scheme-set", "custom", HOLD_PALETTE)
    return "colors held" if ok else f"colors not held: {out}"


def release_colors() -> dict:
    """End the hold; the caller re-applies the deck (which sets the color source it wants). -> what was held."""
    try:
        prev = json.loads(hold_file().read_text() or "{}")
    except (OSError, ValueError):
        prev = {}
    hold_file().unlink(missing_ok=True)
    return prev if isinstance(prev, dict) else {}
