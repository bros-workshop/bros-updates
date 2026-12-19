"""Noctalia 5.6 side of a deck: color palette, theme source, wallpaper, night light.

Two layers, both written on every ride:
1. Baseline: ~/.config/noctalia/hyprbro.toml. Noctalia merges every *.toml in its config dir in name
   order, so it wins over config.toml. It is what a fresh install (empty settings.toml) shows.
2. Live: when Noctalia runs, `noctalia msg` (color-scheme-set / theme-mode-set / wallpaper-set /
   config-set). Those persist in ~/.local/state/noctalia/settings.toml, which beats every config file,
   exactly as if the user had clicked them in Noctalia's settings.
A custom palette is ~/.config/noctalia/palettes/hyprbro-<deck>.json (palette format version 2).
"""
import json
import math
import os
import shutil
import subprocess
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
    if th:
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
        "# HyprBro LongBoard: Noctalia settings of deck " + _toml_str(deck["name"]) + ".",
        "# Generated by `bro deck ride` (edits are overwritten). Noctalia merges every *.toml here in",
        "# name order, so this file beats config.toml; choices made in Noctalia's settings UI",
        "# (~/.local/state/noctalia/settings.toml) still beat this file.",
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
        return False, f"no Noctalia on {sock}"
    home = os.path.realpath(str(env.home()))
    key = (str(sock), st.st_ino, st.st_mtime_ns, home)
    if key in _GUARD_CACHE:
        return _GUARD_CACHE[key]
    pid = socket_owner(sock)
    owner = process_home(pid) if pid else None
    testing = bool(os.environ.get("HYPRBRO_TEST"))
    if owner is None:
        # can't tell whose it is: fine for you in your own session, never from a sandbox or a test
        res = (False, f"can't tell whose Noctalia is on {sock}") if (env.sandboxed() or testing) else (True, "own session (unverified)")
    elif owner != home:
        res = (False, f"the Noctalia on {sock} belongs to HOME={owner}, not {home}")
    elif testing and not env.sandboxed():
        res = (False, "a test with the real HOME must not talk to the session's Noctalia")
    else:
        res = (True, f"pid {pid}")
    _GUARD_CACHE[key] = res
    return res


# ------------------------------------------------------------------------------------- applying
def noctalia_bin() -> str | None:
    return os.environ.get("HYPRBRO_NOCTALIA") or shutil.which("noctalia")


def msg(*args: str, timeout: float = 4.0) -> tuple[bool, str]:
    exe = noctalia_bin()
    if not exe:
        return False, "noctalia not installed"
    ok, why = ipc_ok()
    if not ok:
        return False, f"not sent ({why})"
    try:
        r = subprocess.run([exe, "msg", *args], capture_output=True, text=True, timeout=timeout)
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


def frozen_palette(image: str, scheme: str) -> dict | None:
    """Noctalia's own wallpaper palette for `image`, generated offline once (`noctalia theme`), as a
    palette file (format 2). None when noctalia is missing or fails."""
    exe = noctalia_bin()
    if not exe or not Path(image).is_file():
        return None
    out = env.cache_dir() / "frozen.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    try:
        r = subprocess.run([exe, "theme", image, "--scheme", scheme, "--dark", "-o", str(out)],
                           capture_output=True, text=True, timeout=30)
        t = json.loads(out.read_text()) if r.returncode == 0 else None
    except (OSError, ValueError, subprocess.TimeoutExpired):
        t = None
    if not isinstance(t, dict) or "primary" not in t:
        return None
    t = t.get("dark", t)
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


def apply(deck: dict, log=print) -> list[str]:
    """Write palette + drop-in; push the change to a running Noctalia. Returns a list of notes."""
    from . import walls
    notes = []
    cfg = env.noctalia_config_dir()
    n = deck.get("noctalia") or {}
    if n.get("palette") == "deck":
        p = cfg / "palettes" / (palette_name(deck) + ".json")
        env.write_if_changed(p, json.dumps(palette_json(deck), indent=2) + "\n")
        notes.append(f"palette {p}")
    if n.get("palette", "wallpaper") == "wallpaper" and n.get("set_wallpaper", True) and multi(deck):
        from . import deck as deckmod
        # colors from YOUR picture: the deck's single wallpaper (your pick, e.g. a photo of yours, or the deck's own
        # = panel 1 of its set), frozen once so switching workspaces never re-colors the shell
        panel1 = deck.get("wallpaper") if deck.get("wallpaper") and Path(deck["wallpaper"]).is_file() else deckmod.wallpaper_set(deck)[0]
        p = cfg / "palettes" / (frozen_name(deck) + ".json")
        stamp = env.state_dir() / "longboard" / "frozen-source"
        key = f"{panel1} {n.get('wallpaper_scheme', 'm3-tonal-spot')}"
        have = stamp.read_text().strip() if stamp.exists() else ""
        if not p.exists() or have != key:
            pal = frozen_palette(panel1, n.get("wallpaper_scheme", "m3-tonal-spot"))
            if pal is None:
                pal = palette_json(deck)       # no noctalia binary: the deck's own palette, still static
            env.write_if_changed(p, json.dumps(pal, indent=2) + "\n")
            env.atomic_write(stamp, key + "\n")
        notes.append(f"frozen palette {p}")
    env.atomic_write(cfg / DROPIN, dropin_text(deck))
    notes.append(f"baseline {cfg / DROPIN}")

    if not running():
        why = ipc_ok()[1] if env.live_allowed() else "no live session from here"
        notes.append(f"Noctalia not reachable ({why}): baseline only (applies when Noctalia starts; "
                     "settings made in its UI still win)")
        # A running shell can receive the change immediately. Hiding its IPC
        # socket in a preview must not invent a next-login replay.
        if not (os.environ.get("HYPRBRO_IN_JAIL") and os.environ.get("HYPRBRO_DRY_NOCTALIA_ACTIVE") == "1"):
            _remember_pending(True)
        return notes
    want = wanted(deck)
    th = want.get("theme", {})
    calls: list[tuple[str, ...]] = []
    if th.get("source") == "custom":
        calls.append(("color-scheme-set", "custom", th["custom_palette"]))
    elif th.get("source") == "wallpaper":
        calls.append(("color-scheme-set", "wallpaper", th["wallpaper_scheme"]))
    elif th.get("source") == "builtin":
        calls.append(("color-scheme-set", "builtin", th["builtin"]))
    if "mode" in th:
        calls.append(("theme-mode-set", th["mode"]))
    wallpaper_want = want.get("wallpaper", {})
    preferences, previous, preference_path = wallpaper_preferences(wallpaper_want)
    calls.extend(preferences)
    # the wallpaper goes after the color source: with source=wallpaper Noctalia re-derives from it
    if "wallpaper.default" in want:
        calls.insert(0, ("wallpaper-set", want["wallpaper.default"]["path"]))
    if held():
        # a preview session (bro wallpaper try): the shell keeps the colors it had until `keep` or `undo`
        calls = [c for c in calls if c[0] not in ("color-scheme-set", "theme-mode-set")]
        notes.append("colors held for the preview (bro wallpaper keep / undo)")
    for c in calls:
        ok, out = msg(*c)
        notes.append(f"noctalia msg {' '.join(c)}: {'ok' if ok else 'FAILED ' + out}")
        if ok and c in preferences:
            key = c[1].removeprefix("wallpaper.")
            if key not in wallpaper_want:
                previous.pop(key, None)
    if previous:
        env.write_if_changed(preference_path, json.dumps(previous) + "\n")
    else:
        preference_path.unlink(missing_ok=True)
    if n.get("set_wallpaper", True) and multi(deck):
        # each monitor straight to its active workspace's panel (bro-sendd keeps it so afterwards)
        st = walls.read_state() if walls.read_state().get("deck") == deck.get("name") else walls.build(deck)
        for conn, img in walls.desired(st, walls.hypr_monitors()).items():
            ok, out = msg("wallpaper-set", conn, img)
            notes.append(f"noctalia msg wallpaper-set {conn} {Path(img).name}: {'ok' if ok else 'FAILED ' + out}")
    synced = sync_afterglow(want.get("nightlight"), notes)
    if not synced:
        notes.append("Could not confirm Afterglow. LongBoard will try again at sign-in.")
    _remember_pending(not synced)
    return notes


def _remember_pending(pending: bool) -> None:
    f = env.state_dir() / "longboard" / "noctalia-pending"
    if pending:
        env.atomic_write(f, "1\n")
    else:
        f.unlink(missing_ok=True)


def pending() -> bool:
    return (env.state_dir() / "longboard" / "noctalia-pending").exists()


# ------------------------------------------------------------------------------------- preview: hold the colors
HOLD_PALETTE = "hyprbro-hold"


def hold_file() -> Path:
    return env.state_dir() / "longboard" / "colors-held"


def held() -> bool:
    return hold_file().exists()


def hold_colors() -> str:
    """Keep the shell's colors while pictures are previewed: with colors from the wallpaper, Noctalia regenerates
    the whole palette on every wallpaper-set (the shell flashes through a new color scheme per click). Freeze the
    current colors (Noctalia's own generator run offline on the picture showing now) and select them; release()
    gives the source back. Idempotent. Returns a note."""
    if held():
        return "colors already held"
    ok, cur = msg("color-scheme-get", timeout=2.0)
    if not ok:
        env.atomic_write(hold_file(), "\n")
        return "colors held (Noctalia not reachable)"
    src, _, name = cur.strip().partition(" ")
    env.atomic_write(hold_file(), json.dumps({"source": src, "name": name.strip()}) + "\n")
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
