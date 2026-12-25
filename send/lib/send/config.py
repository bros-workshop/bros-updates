"""Send user config: ~/.config/hyprbro/send.toml (or send.json). Every key optional; defaults below.
`bro send set/unset/keep/unkeep/thermal` edit it in place (configedit.py).

    [auto]                      # which level each situation maps to
    on_ac = "full-send"
    on_battery = "chill"
    gaming = "locked-in"
    power_saver = "chill"       # power-profiles-daemon in "power-saver" (any power source); "" = ignore

    [chill]
    keep = ["drip"]             # components that stay at full-send in chill ("on battery keep the fire")
    [chill.hypr]                # Send's own Hyprland knobs: a value, or "keep" (= the deck's value)
    blur_passes = 2             # chill's own default is min(deck, 3), measured (send/README.md)
    blur_special = "keep"

    [locked-in]
    keep = []                   # components that keep the power level (full-send/chill) while gaming

    [games]
    classes = ['^steam_app_\\d+$', ...]   # window class regexes that count as a game
    ...
"""
import copy
import json
import re
from pathlib import Path

from . import env

KNOBS = ("blur", "blur_passes", "blur_size", "blur_variant", "blur_special", "blur_popups",
         "glow", "glow_range", "shadow", "shadow_range", "motion_blur", "wobble",
         "opacity_active", "opacity_inactive", "animations", "border_period")

DEFAULTS = {
    "auto": {"on_ac": "full-send", "on_battery": "chill", "gaming": "locked-in", "power_saver": "chill"},
    "full-send": {"keep": [], "hypr": {}},
    "chill": {"keep": [], "hypr": {}},
    "locked-in": {"keep": [], "hypr": {}},
    "games": {
        "classes": [r"^steam_app_\d+$", r"^gamescope$", r"\.exe$", r"^steam_proton$", r"^(osu!|osu)$",
                    r"^Minecraft\*?( [0-9.]+)?$", r"^(lutris-game|heroic-game)", r"^retroarch$", r"^org\.libretro\.RetroArch$"],
        "ignore_classes": [r"^steam$", r"^steamwebhelper$", r"^[Ss]team$", r"^net\.lutris\.Lutris$", r"^heroic$"],
        "content_type": True,          # Hyprland contentType "game" (wp_content_type / window rules)
        "steam_env": True,             # process started by Steam (SteamGameId in /proc/<pid>/environ)
        "fullscreen": "tearing",       # off | tearing (fullscreen + tearing hint) | any (any real fullscreen)
        "workspaces": [],              # workspace names whose windows count as games, e.g. ["gaming"]
        "gamemode": True,              # Feral GameMode clients registered (when gamemoded runs)
    },
    "thermal": {                       # opt-in: step full-send down when the CPU is cooking
        "enabled": False,
        "hot_c": 90.0,                 # at or above this ...
        "hold_s": 30.0,                # ... for this long -> step down
        "cool_c": 78.0,                # back up once at or below this (hysteresis)
        "step": "chill",               # the level a hot machine drops to (never raises a level)
        "check_s": 20.0,               # sampling period, only while enabled and at full-send or hot
        "sensor": "auto",              # auto (x86_pkg_temp / TCPU zone, coretemp Package, k10temp Tctl) | a *_input or thermal zone temp path
    },
    "power": {
        "source": "auto",              # auto (UPower when reachable, else sysfs) | upower | sysfs
        "follow_ppd": True,            # power-profiles-daemon's profile as an input
    },
    "timing": {
        "ac_debounce_s": 2.0,          # a plug/unplug must hold this long
        "game_settle_s": 0.3,          # coalesce bursts of window events
        "game_exit_s": 8.0,            # leave locked-in only after this long without a game
        "recheck_after_open_s": 3.0,   # look again after a window opens (content type / env arrive late)
        "min_dwell_s": 3.0,            # never switch levels more often than this
    },
}


class ConfigError(Exception):
    pass


def path() -> Path | None:
    d = env.config_dir()
    for n in ("send.toml", "send.json"):
        if (d / n).is_file():
            return d / n
    return None


def _merge(a: dict, b: dict) -> dict:
    out = copy.deepcopy(a)
    for k, v in b.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def load(strict: bool = False) -> tuple[dict, list[str]]:
    """-> (config, problems). Problems never stop Send: bad parts fall back to defaults."""
    cfg, problems, _ = load_with_overrides(strict)
    return cfg, problems


def load_with_overrides(strict: bool = False) -> tuple[dict, list[str], dict]:
    """Read the effective policy and the saved choices from one file snapshot."""
    problems: list[str] = []
    p = path()
    user: dict = {}
    if p:
        try:
            raw = p.read_bytes()
            if p.suffix == ".toml":
                import tomllib
                user = tomllib.loads(raw.decode())
            else:
                user = json.loads(raw)
        except (ValueError, OSError) as e:
            problems.append(f"{p}: {e} (using defaults)")
            user = {}
    cfg = _merge(DEFAULTS, user if isinstance(user, dict) else {})
    problems += validate(cfg)
    if problems and strict:
        raise ConfigError("; ".join(problems))
    # drop invalid regexes instead of failing
    for k in ("classes", "ignore_classes"):
        good = []
        for rx in cfg["games"].get(k) or []:
            try:
                re.compile(rx)
                good.append(rx)
            except (re.error, TypeError):
                pass
        cfg["games"][k] = good
    for lv in env.LEVELS:
        if not isinstance(cfg[lv].get("keep"), list):
            cfg[lv]["keep"] = []
        if not isinstance(cfg[lv].get("hypr"), dict):
            cfg[lv]["hypr"] = {}
    for k, v in list(cfg["auto"].items()):
        if v not in env.LEVELS and not (k == "power_saver" and v in ("", None)):
            cfg["auto"][k] = DEFAULTS["auto"].get(k, "full-send")
    return cfg, problems, user if isinstance(user, dict) else {}


def validate(cfg: dict) -> list[str]:
    out = []
    for k, v in cfg.get("auto", {}).items():
        if k not in DEFAULTS["auto"]:
            out.append(f"auto.{k}: unknown key")
        elif not (v in env.LEVELS or (k == "power_saver" and v in ("", None))):
            out.append(f"auto.{k}: {v!r} is not a level ({', '.join(env.LEVELS)})")
    for lv in env.LEVELS:
        sec = cfg.get(lv, {})
        if not isinstance(sec, dict):
            out.append(f"[{lv}] must be a table")
            continue
        if not isinstance(sec.get("keep", []), list) or not all(isinstance(x, str) for x in sec.get("keep", [])):
            out.append(f"{lv}.keep must be a list of component names")
        for k in (sec.get("hypr") or {}):
            if k not in KNOBS:
                out.append(f"{lv}.hypr.{k}: unknown knob (known: {', '.join(KNOBS)})")
    g = cfg.get("games", {})
    for k in ("classes", "ignore_classes"):
        for rx in g.get(k) or []:
            try:
                re.compile(rx)
            except (re.error, TypeError) as e:
                out.append(f"games.{k}: bad regex {rx!r}: {e}")
    if g.get("fullscreen") not in ("off", "tearing", "any"):
        out.append("games.fullscreen must be off, tearing or any")
    th = cfg.get("thermal") or {}
    if th.get("step") not in env.LEVELS:
        out.append("thermal.step must be a level")
    if not (isinstance(th.get("hot_c"), (int, float)) and isinstance(th.get("cool_c"), (int, float)) and th["cool_c"] < th["hot_c"]):
        out.append("thermal.cool_c must be below thermal.hot_c")
    if (cfg.get("power") or {}).get("source") not in ("auto", "upower", "sysfs"):
        out.append("power.source must be auto, upower or sysfs")
    for k, v in (cfg.get("timing") or {}).items():
        if k not in DEFAULTS["timing"] or not isinstance(v, (int, float)) or v < 0 or v > 600:
            out.append(f"timing.{k}: must be a known key with 0..600 seconds")
    return out


def keeps(cfg: dict, level: str, comp: str) -> bool:
    keep = cfg.get(level, {}).get("keep", [])
    names = {comp}
    if comp in ("send", "hypr"):
        names = {"send", "hypr"}
    return bool(names & set(keep)) or "*" in keep
