"""bro plasma set/unset/get/looks: the plasma's looks and knobs.

Your own settings stay in ~/.config/cursor-fluid/config, untouched. A look (fluid/looks.toml) and any knob you turn
on top of it go to config.look next to it; cursor-fluid reads config, then config.look, then Send's config.level
(so chill still trims frames on every look). classic with no knobs turned = no config.look = your file as it is.

    plasma.py looks                       the looks, one line each (* = the one you ride)
    plasma.py get [look|KNOB]             everything, or one value (bare, for scripts: `get look` -> silk)
    plasma.py set look NAME               a look (resets the knobs to the look's own values)
    plasma.py unset look|KNOB             reset the base or just one adjustment
    plasma.py set KNOB VALUE|more|less    brush, swirl, linger, brightness on top of the look
    plasma.py deck-sync                   (fluid/hooks/deck) re-color a deck-following look after a deck ride

Changes apply live: a HyprBro cursor-fluid re-reads its files on SIGHUP (no restart, the plasma on screen keeps
flowing); an older build is restarted cleanly instead (only if it is running). Nothing live with HYPRBRO_NO_LIVE=1
or a sandbox HOME (same rule as core's bro_live_ok)."""
from __future__ import annotations

import contextlib
import json
import math
import os
import pwd
import re
import signal
import socket
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    import effect_store
finally:
    sys.path.pop(0)

HERE = Path(__file__).resolve().parents[1]                 # the fluid component dir
LOOKS_FILE = HERE / "looks.toml"
RELOAD_MARK = b"cursor-fluid: config reloaded"             # a build that reloads on SIGHUP contains this string
UNIT = "cursor-fluid.service"
GOLDEN_ERA = ["#ff4545", "#ff922b", "#ffdf44", "#45da72", "#38d9de", "#5185ff", "#b669ff"]  # LongBoard's default rainbow

# cursor-fluid's compiled-in defaults for the keys the knobs read
BUILTIN = {"splat_radius": 1.0, "curl": 50.0, "density_dissipation": 0.986, "color_intensity": 0.15,
           "idle_seconds": 9.0}
FADE_FROM = 1.0 / 255.0                                    # "gone" = below one step of an 8-bit screen
CLASSIC_INTENSITY = 0.15                                   # brightness 100 %


class Problem(Exception):
    pass


# ------------------------------------------------------------------------------------------------ knobs
def linger_to_diss(seconds: float) -> float:
    """Seconds for a full-strength color to fade below 1/255 at 60 steps/s -> per-step density_dissipation."""
    return math.exp(math.log(FADE_FROM) / (60.0 * seconds))


def diss_to_linger(d: float) -> float:
    return math.log(FADE_FROM) / (60.0 * math.log(d)) if 0.0 < d < 1.0 else float("inf")


KNOBS = {
    # name: key, user unit <-> config value, range (user unit), step for more/less, words
    "brush": {"key": "splat_radius", "lo": 0.1, "hi": 3.0, "step": ("mul", 1.3), "unit": "",
              "to": lambda v: v, "from": lambda c: c, "fmt": "{:.2f}",
              "more": ("more", "bigger", "up", "wider", "thicker"), "less": ("less", "smaller", "down", "thinner"),
              "about": "brush size around the cursor (classic 1.0)"},
    "swirl": {"key": "curl", "lo": 0.0, "hi": 120.0, "step": ("add", 15.0), "unit": "",
              "to": lambda v: v, "from": lambda c: c, "fmt": "{:.0f}",
              "more": ("more", "up", "harder", "wilder"), "less": ("less", "down", "calmer", "softer"),
              "about": "swirliness, vorticity (classic 50)"},
    "linger": {"key": "density_dissipation", "lo": 1.5, "hi": 15.0, "step": ("add", 1.5), "unit": " s",
               "to": linger_to_diss, "from": diss_to_linger, "fmt": "{:.1f}",
               "more": ("more", "longer", "up"), "less": ("less", "shorter", "down", "quicker"),
               "about": "seconds a fresh color takes to fade out (classic 6.6)"},
    "brightness": {"key": "color_intensity", "lo": 30.0, "hi": 300.0, "step": ("mul", 1.25), "unit": " %",
                   "to": lambda v: v / 100.0 * CLASSIC_INTENSITY, "from": lambda c: c / CLASSIC_INTENSITY * 100.0,
                   "fmt": "{:.0f}", "more": ("more", "brighter", "up"), "less": ("less", "dimmer", "down", "darker"),
                   "about": "how bright each new color is, % of classic"},
}
KNOB_ALIASES = {"size": "brush", "brush_size": "brush", "splat": "brush", "curl": "swirl", "vorticity": "swirl",
                "fade": "linger", "trail": "linger", "intensity": "brightness", "glow": "brightness"}


def knob_name(word: str) -> str:
    w = word.strip().lower().replace("-", "_")
    w = KNOB_ALIASES.get(w, w)
    if w not in KNOBS:
        raise Problem(f"no knob '{word}' (knobs: {', '.join(KNOBS)})")
    return w


def fmt_knob(name: str, value: float) -> str:
    k = KNOBS[name]
    return k["fmt"].format(value)


def knob_value(name: str, word: str, current: float) -> float:
    """VALUE, VALUE%, VALUEs, or more/less (and the knob's own words) -> a value in range, in the knob's unit."""
    k = KNOBS[name]
    w = word.strip().lower()
    if w in k["more"] or w in k["less"]:
        op, amount = k["step"]
        up = w in k["more"]
        v = (current * amount if up else current / amount) if op == "mul" else (current + amount if up else current - amount)
        v = min(max(v, k["lo"]), k["hi"])
        if abs(v - current) < 1e-9:
            raise Problem(f"{name} is already at its {'top' if up else 'bottom'} ({fmt_knob(name, current)}{k['unit']})")
        return v
    m = re.fullmatch(r"([0-9]+(?:\.[0-9]+)?|\.[0-9]+)\s*(%|s|sec|seconds)?", w)
    if not m:
        raise Problem(f"{name} takes a number ({k['lo']:g}-{k['hi']:g}{k['unit']}) or "
                      f"{'/'.join(k['more'][:2])}/{'/'.join(k['less'][:2])}")
    v = float(m[1])
    if not k["lo"] <= v <= k["hi"]:
        raise Problem(f"{name} goes from {k['lo']:g} to {k['hi']:g}{k['unit']} ({k['about']})")
    return v


# ------------------------------------------------------------------------------------------------ files
def home() -> Path:
    return Path(os.environ.get("HOME") or pwd.getpwuid(os.getuid()).pw_dir)


def conf_dir() -> Path:
    x = os.environ.get("XDG_CONFIG_HOME") or ""
    return (Path(x) if x.startswith("/") else home() / ".config") / "cursor-fluid"


def state_dir() -> Path:
    if os.environ.get("HYPRBRO_STATE"):
        return Path(os.environ["HYPRBRO_STATE"])
    x = os.environ.get("XDG_STATE_HOME") or ""
    return (Path(x) if x.startswith("/") else home() / ".local" / "state") / "hyprbro"


def read_keys(path: Path) -> dict[str, str]:
    """cursor-fluid's own format: key = value, '#' starts a comment, later lines win."""
    out: dict[str, str] = {}
    try:
        text = path.read_text(errors="replace")
    except OSError:
        return out
    for line in text.splitlines():
        line = line.split("#", 1)[0]
        if "=" in line:
            k, v = line.split("=", 1)
            if k.strip():
                out[k.strip()] = v.strip()
    return out


def load_looks() -> dict:
    data = tomllib.loads(LOOKS_FILE.read_text())
    looks = {k: v for k, v in data.items() if isinstance(v, dict) and "title" in v}
    if "classic" not in looks:
        raise Problem("looks.toml has no classic look")
    return looks


def deck_colors() -> tuple[list[str], str]:
    """The ridden deck's palette.rainbow (LongBoard), else the default deck's."""
    p = Path(os.environ.get("HYPRBRO_DECK") or state_dir() / "deck.json")
    try:
        d = json.loads(p.read_text())
        cols = [c for c in (d.get("palette") or {}).get("rainbow") or [] if re.fullmatch(r"#?[0-9a-fA-F]{6}", str(c))]
        if cols:
            return [c if c.startswith("#") else "#" + c for c in cols], str(d.get("name") or d.get("id") or p.stem)
    except (OSError, ValueError, AttributeError):
        pass
    return list(GOLDEN_ERA), "golden-era (default)"


def pointer_colors() -> list[str]:
    """The Deck's two pointer colors when its trail matches its pointer (`plasma.palette` = pointer), else []. They are
    the Two-Tone look's (fit/lib/fitdeck.py pointer_colors): `cursor.colors`, else the two accents."""
    try:
        d = json.loads(Path(os.environ.get("HYPRBRO_DECK") or state_dir() / "deck.json").read_text())
        if (d.get("plasma") or {}).get("palette") != "pointer":
            return []
        colors = d["palette"]
        for pair in ((d.get("cursor") or {}).get("colors"), [colors.get("accent"), colors.get("accent2")]):
            if isinstance(pair, list) and len(pair) == 2 and all(re.fullmatch(r"#[0-9a-fA-F]{6}", str(c)) for c in pair):
                return pair
    except (OSError, ValueError, AttributeError, KeyError, TypeError):
        pass
    return []


PAIRED = {"color_intensity": 0.09, "contrast": 1.4, "core": 0.6, "sheen": 0.5}   # classic's own numbers in two colors


def matched(look: str, looks: dict) -> list[str]:
    """The pointer's two colors for this look, or [] when the look has its own. Storm stays electric blue."""
    own = (looks[look].get("keys") or {}).get("palette", "rainbow")
    return pointer_colors() if own in ("rainbow", "deck") else []


class State:
    """What config.look says now: the look, the knobs turned on top of it."""

    def __init__(self):
        self.path = conf_dir() / "config.look"
        self.look = "classic"
        self.tweaks: dict[str, float] = {}
        try:
            text = self.path.read_text(errors="replace")
        except OSError:
            return
        for line in text.splitlines():
            if m := re.fullmatch(r"#\s*look\s*=\s*([a-z0-9_-]+)\s*", line):
                self.look = m[1]
            elif m := re.fullmatch(r"#\s*knob\s+([a-z_]+)\s*=\s*([0-9.]+)\s*", line):
                if m[1] in KNOBS:
                    self.tweaks[m[1]] = float(m[2])


def render(look: str, tweaks: dict[str, float], looks: dict) -> str | None:
    """The config.look text for a look + knobs (None = no file needed: classic with nothing turned)."""
    spec = looks[look]
    keys = dict(spec.get("keys") or {})
    pair = matched(look, looks)
    if not keys and not tweaks and not pair:
        return None
    lines = ["# Written by HyprBro (bro plasma set). Your own settings stay in ./config; this goes on top of them,",
             "# Send's config.level (chill) on top of this. Don't edit: bro plasma set rewrites it;",
             "# bro plasma set look classic removes it.",
             f"# look = {look}"]
    for name, v in sorted(tweaks.items()):
        lines.append(f"# knob {name} = {fmt_knob(name, v)}")
    pal = keys.get("palette")
    vivid = float(spec.get("vivid", 0.0))
    if pair:
        keys["palette"] = " ".join(c.lstrip("#").lower() for c in pair)
        keys["tone"] = "pair"            # where the two dyes overlap the stronger one shows: added up they turn pink
        lines.append("# palette = the pointer's two colors")
        if look == "classic":            # two colors pile up into a flat disc where six would mix: less of each, and light on the folds
            keys.update(PAIRED)
    elif pal == "deck":
        cols, deck = deck_colors()
        keys["palette"] = " ".join(saturate(c, vivid) for c in cols)   # bare hex: cursor-fluid cuts lines at '#'
        lines.append(f"# palette = deck ({deck})" + (f", vivid {vivid:g}" if vivid else ""))
    elif isinstance(pal, str) and pal != "rainbow":
        keys["palette"] = " ".join(saturate(c, vivid) for c in pal.replace(",", " ").split())
    if keys:
        lines.append(f"# the {spec['title']} look (fluid/looks.toml)")
    for k, v in keys.items():
        lines.append(f"{k} = {fmt_value(v)}")
    if tweaks:
        lines.append("# your knobs")
        for name, v in sorted(tweaks.items()):
            kn = KNOBS[name]
            lines.append(f"{kn['key']} = {fmt_value(kn['to'](v))}")
            if name == "linger" and v + 1.5 > BUILTIN["idle_seconds"]:
                lines.append(f"idle_seconds = {v + 1.5:.1f}")   # the surface's upper bound follows a longer linger
    return "\n".join(lines) + "\n"


def saturate(color: str, vivid: float) -> str:
    """#rrggbb -> bare rrggbb, saturation pushed toward full by `vivid` (0 = as is), hue and value kept.
    A deck's light tints (lavender, mint) become their candy versions; gray stays gray."""
    import colorsys
    c = color.lstrip("#").lower()
    if not vivid:
        return c
    r, g, b = (int(c[i:i + 2], 16) / 255.0 for i in (0, 2, 4))
    h, s_, v = colorsys.rgb_to_hsv(r, g, b)
    if s_ > 0.05:
        s_ = s_ + (1.0 - s_) * min(max(vivid, 0.0), 1.0)
    r, g, b = colorsys.hsv_to_rgb(h, s_, v)
    return "".join(f"{round(x * 255):02x}" for x in (r, g, b))


def fmt_value(v) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, float):
        return f"{v:.5f}".rstrip("0").rstrip(".") if v != int(v) else f"{v:.1f}"
    return str(v)


def base_values(looks: dict, st: State) -> dict[str, float]:
    """Values under the knobs, including the user's config under the selected look."""
    keys = {k: float(v) for k, v in BUILTIN.items()}
    for k, v in read_keys(conf_dir() / "config").items():
        if k in keys:
            try:
                keys[k] = float(v)
            except ValueError:
                pass
    for k, v in (looks.get(st.look, {}).get("keys") or {}).items():
        if k in keys and isinstance(v, (int, float)):
            keys[k] = float(v)
    return {name: kn["from"](keys[kn["key"]]) for name, kn in KNOBS.items()}


def effective(looks: dict, st: State) -> dict[str, float]:
    return base_values(looks, st) | st.tweaks


def env_ok_for_writes():
    """Charter incident rule: refuse to write when XDG_CONFIG_HOME points outside $HOME (half-sandboxed shell)."""
    if os.environ.get("HYPRBRO_IN_JAIL") or os.environ.get("HYPRBRO_ALLOW_SPLIT_HOME") == "1":
        return
    x = os.environ.get("XDG_CONFIG_HOME") or ""
    if x.startswith("/"):
        h = os.path.realpath(home())
        if os.path.commonpath([os.path.realpath(x), h]) != h:
            raise Problem(f"XDG_CONFIG_HOME ({x}) is not under HOME ({home()}): refusing to write "
                          "(set HOME and every XDG_* dir to the same place)")


def write(st: State, text: str | None) -> bool:
    """Write (or remove) config.look atomically. True if it changed."""
    env_ok_for_writes()
    old = None
    try:
        old = st.path.read_text()
    except OSError:
        pass
    if text == old or (text is None and old is None):
        return False
    if text is None:
        st.path.unlink(missing_ok=True)
        return True
    st.path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=st.path.parent, prefix=".config.look.")
    try:
        with os.fdopen(fd, "w") as f:
            f.write(text)
        os.chmod(tmp, 0o644)
        os.replace(tmp, st.path)
    finally:
        Path(tmp).unlink(missing_ok=True)
    return True


# ------------------------------------------------------------------------------------------------ live
def trial_doors() -> list[Path]:
    """Where cursor-fluid listens for something being tried on (fluid/effects/tryon.h): this session's, else any."""
    folder = Path(os.environ.get("XDG_RUNTIME_DIR") or "/nonexistent") / "hyprbro"
    sig = os.environ.get("HYPRBRO_HYPR_SIG") or os.environ.get("HYPRLAND_INSTANCE_SIGNATURE")
    return [folder / ("fluid-try." + sig)] if sig else sorted(folder.glob("fluid-try.*"))


def end_trial() -> None:
    """A save, or a Deck change, that left cursor-fluid's files alone still takes off what Studio was trying on."""
    if not live_allowed():
        return
    for door in trial_doors():
        with contextlib.suppress(OSError), socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as s:
            s.connect(str(door))


def build_has_looks() -> bool | None:
    """Does the installed cursor-fluid read config.look (and reload on SIGHUP)? None = not installed here."""
    lib = Path(os.environ.get("HYPRBRO_LIB") or home() / ".local" / "lib" / "hyprbro") / "fluid" / "cursor-fluid"
    try:
        return RELOAD_MARK in lib.read_bytes()
    except OSError:
        return None


def live_allowed() -> bool:
    """core's bro_live_ok: never with HYPRBRO_NO_LIVE=1; a sandbox HOME only when HYPRBRO_HYPR_SIG names a target."""
    if os.environ.get("HYPRBRO_NO_LIVE") == "1":
        return False
    if os.environ.get("HYPRBRO_HYPR_SIG"):
        return True
    try:
        real = pwd.getpwuid(os.getuid()).pw_dir
    except KeyError:
        return False
    return os.path.realpath(home()) == os.path.realpath(real)


def apply_live() -> str:
    return effect_store.reread(sys.modules[__name__], _apply_live)


def _apply_live() -> str:
    """Make the running plasma use the files now. Returns a short sentence for the user."""
    if not live_allowed():
        return "saved (not applied live here: test sandbox)"
    if (state_dir() / "bailed").exists():
        return "saved; you're bailed, so the plasma is off until bro unbail"
    try:
        # keyed output: systemd prints properties in its own order, not the order asked for
        r = subprocess.run(["systemctl", "--user", "show", "-p", "MainPID", "-p", "ActiveState", UNIT],
                           capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return "saved; couldn't ask systemd about the plasma, it uses this from its next start"
    props = dict(line.split("=", 1) for line in r.stdout.splitlines() if "=" in line)
    pid = int(props["MainPID"]) if props.get("MainPID", "").isdigit() else 0
    active = props.get("ActiveState") == "active"
    if not active or pid <= 0:
        return "saved; the plasma isn't running right now, it uses this when it starts"
    try:
        with open(f"/proc/{pid}/exe", "rb") as f:
            reloads = RELOAD_MARK in f.read()
    except OSError:
        reloads = False
    if reloads:
        try:
            os.kill(pid, signal.SIGHUP)
            return "live now (the plasma re-read its settings, no restart)"
        except OSError as e:
            return f"saved, but the live reload failed ({e}); systemctl --user restart {UNIT}"
    rr = subprocess.run(["systemctl", "--user", "try-restart", UNIT], capture_output=True, text=True, timeout=30)
    if rr.returncode == 0:
        return "live now (restarted the plasma: this build can't reload; bro plasma rebuild --restart gets one that can)"
    return f"saved, but the restart failed: {(rr.stderr or rr.stdout).strip()}"


# ------------------------------------------------------------------------------------------------ moves
def cmd_looks(looks: dict, st: State, as_json: bool = False) -> int:
    if as_json:   # for HyprBro Customize (Top Shelf's choices_from): one item per look, its Fluid-rendered still
        root = Path(os.environ["HYPRBRO_ROOT"]) / "fluid" if os.environ.get("HYPRBRO_ROOT") else HERE
        print(json.dumps([{"name": name, "title": spec.get("title") or name.title(), "blurb": spec.get("blurb", ""),
                           "image": str(root / "previews" / f"{name}.jpg"), "default": bool(spec.get("default")),
                           "current": name == st.look} for name, spec in looks.items()]))
        return 0
    for name, spec in looks.items():
        mark = "*" if name == st.look else " "
        tag = " (default)" if spec.get("default") else ""
        print(f"{mark} {name:<8} {spec['blurb']}{tag}")
    print("Pick one: bro plasma set look NAME   (or say it: bro make the plasma silk)")
    return 0


def settings_snapshot(looks: dict, st: State) -> dict:
    # Distinguish a saved number (even one equal to the look) from inheritance.
    # A hand-written config may have no decay. JSON cannot represent infinite linger.
    base = {k: json.loads(fmt_knob(k, v)) if math.isfinite(v) else None
            for k, v in base_values(looks, st).items()}
    knobs = {k: json.loads(fmt_knob(k, v)) for k, v in st.tweaks.items()}
    return {"look": st.look, "_base": base, "_knobs": knobs} | base | knobs


def cmd_get(looks: dict, st: State, what: str | None) -> int:
    if what == "--json":
        print(json.dumps(settings_snapshot(looks, st)))
        return 0
    eff = effective(looks, st)
    if what is None:
        tweaked = f" (knobs turned: {', '.join(sorted(st.tweaks))})" if st.tweaks else ""
        print(f"look        {st.look}{tweaked}  ·  {looks.get(st.look, {}).get('blurb', '?')}")
        for name, kn in KNOBS.items():
            v = eff[name]
            print(f"{name:<11} {fmt_knob(name, v)}{kn['unit']:<4}  {'(turned) ' if name in st.tweaks else ''}{kn['about']}")
        return 0
    w = what.strip().lower()
    if w in ("look", "style"):
        print(st.look)
        return 0
    name = knob_name(w)
    print(fmt_knob(name, eff[name]))
    return 0


def saved_knobs(raw: str) -> dict[str, float]:
    """Studio restores a previous look and just its explicit knobs in one write."""
    try:
        values = json.loads(raw)
    except (ValueError, RecursionError):
        raise Problem("Expected the saved plasma knobs as a JSON object.") from None
    if not isinstance(values, dict) or not values.keys() <= KNOBS.keys():
        raise Problem("Expected only the saved plasma knobs.")
    result = {}
    for name, value in values.items():
        if type(value) not in (int, float):
            raise Problem(f"Expected a number for {name}.")
        result[name] = float(fmt_knob(name, knob_value(name, str(value), 0)))
    return result


def cmd_set(looks: dict, st: State, what: str, value: str, *, knobs: dict | None = None) -> int:
    w = what.strip().lower()
    if w in ("look", "style"):
        name = value.strip().lower()
        if name not in looks:
            raise Problem(f"no look '{value}' (looks: {', '.join(looks)})")
        changed = write(st, render(name, knobs or {}, looks))
        spec = looks[name]
        if not changed:
            print(f"plasma: already {name}")
            return 0
        print(f"plasma: {name} — {spec['blurb']}")
        if spec.get("cost"):
            print(f"  cost: {spec['cost']}")
    else:
        kn = knob_name(w)
        cur = effective(looks, st)[kn]
        v = knob_value(kn, value, cur)
        tweaks = dict(st.tweaks)
        tweaks[kn] = float(fmt_knob(kn, v))
        if not write(st, render(st.look, tweaks, looks)):
            print(f"plasma: {kn} already {fmt_knob(kn, v)}{KNOBS[kn]['unit']}")
            return 0
        print(f"plasma: {kn} {fmt_knob(kn, cur)} -> {fmt_knob(kn, v)}{KNOBS[kn]['unit']} on {st.look}"
              f"  (bro reset plasma {kn} restores {st.look}'s value)")
    return publish(looks)


def turned(looks: dict, look: str, tweaks: dict, what: str, value) -> tuple[str, dict]:
    """The look and knobs after one change, unsaved. None = back to classic, or to the look's own value."""
    if what == "look":
        name = "classic" if value is None else str(value).strip().lower()
        if name not in looks:
            raise Problem(f"no look '{value}' (looks: {', '.join(looks)})")
        return name, dict(tweaks) if value is None else {}
    kn = knob_name(what)
    rest = {k: v for k, v in tweaks.items() if k != kn}
    if value is None:
        return look, rest
    return look, rest | {kn: float(fmt_knob(kn, knob_value(kn, str(value), 0)))}


def cmd_unset(looks: dict, st: State, what: str) -> int:
    if what.strip().lower() in ("look", "style"):
        return cmd_set(looks, st, "look", "classic", knobs=st.tweaks)
    kn = knob_name(what)
    if kn not in st.tweaks:
        print(f"plasma: {kn} already follows {st.look}")
        return 0
    remaining = dict(st.tweaks)
    del remaining[kn]
    write(st, render(st.look, remaining, looks))
    value = fmt_knob(kn, base_values(looks, st)[kn])
    print(f"plasma: {kn} now follows {st.look} ({value}{KNOBS[kn]['unit']})")
    return publish(looks)


def publish(looks: dict) -> int:
    mirror(looks)
    if build_has_looks() is False:
        print("  saved, but your plasma build predates looks (it ignores them): "
              "bro plasma rebuild --restart puts in the one that shows them")
        return 0
    print("  " + apply_live())
    return 0


def mirror(looks: dict) -> None:
    """$HYPRBRO_STATE/fluid/plasma.json: the look and every knob's value, as JSON, for HyprBro Customize's Plasma page
    (its `store.local`; config.look stays the source of truth). Best effort: a failure here never fails a set."""
    try:
        d = settings_snapshot(looks, State())
        p = state_dir() / "fluid" / "plasma.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(d) + "\n")
        tmp.replace(p)
    except (OSError, ValueError, KeyError, Problem):
        pass


def cmd_deck_sync(looks: dict, st: State) -> int:
    """After a deck ride: a look with palette = deck, or a Deck whose trail matches its pointer, gets the new deck's colors (quietly; nothing if unchanged)."""
    try:
        paired = "# palette = the pointer's two colors" in st.path.read_text(errors="replace")
    except OSError:
        paired = False
    if st.look not in looks or not (paired or matched(st.look, looks)
                                    or (looks[st.look].get("keys") or {}).get("palette") == "deck"):
        return 0
    if write(st, render(st.look, st.tweaks, looks)) and build_has_looks() is not False:
        print("fluid: plasma colors follow the deck — " + apply_live())
    return 0


def main(argv: list[str]) -> int:
    # Serialize the read, per-key edit, snapshot and reload with other Fluid writes.
    if argv and argv[0] in ("set", "unset", "deck-sync"):
        with effect_store.locked(sys.modules[__name__]):
            try:
                return dispatch(argv)
            finally:
                end_trial()
    return dispatch(argv)


def dispatch(argv: list[str]) -> int:
    looks = load_looks()
    st = State()
    if st.look not in looks:
        st.look = "classic"   # a look that no longer exists: shown as classic, the file is rewritten on the next set
    move = argv[0] if argv else "get"
    if move == "looks":
        return cmd_looks(looks, st, "--json" in argv[1:])
    if move == "get":
        if len(argv) > 2:
            raise Problem("usage: bro plasma get [look|brush|swirl|linger|brightness]")
        return cmd_get(looks, st, argv[1] if len(argv) > 1 else None)
    if move == "set":
        if len(argv) == 5 and argv[1] == "look" and argv[3] == "--knobs":
            return cmd_set(looks, st, "look", argv[2], knobs=saved_knobs(argv[4]))
        if len(argv) != 3:
            raise Problem("usage: bro plasma set look NAME | bro plasma set KNOB VALUE|more|less "
                          f"(knobs: {', '.join(KNOBS)})")
        return cmd_set(looks, st, argv[1], argv[2])
    if move == "unset":
        if len(argv) != 2:
            raise Problem("usage: bro plasma unset look|brush|swirl|linger|brightness")
        return cmd_unset(looks, st, argv[1])
    if move == "deck-sync":
        return cmd_deck_sync(looks, st)
    raise Problem(f"unknown move '{move}'")


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except Problem as e:
        sys.exit(f"bro plasma: {e}")
