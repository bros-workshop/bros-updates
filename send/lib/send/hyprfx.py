"""Send's own Hyprland knobs: blur, glow, shadows, motion blur, wobble, opacity, animation set and the
hypr-pacer border, scaled per level FROM THE DECK (precedence: deck sets the look, the level scales it,
send.toml [<level>.hypr] has the last word, Bail beats all).

The fragment ~/.config/hypr/hyprbro/80-send.lua always writes every knob (at full-send: the deck's own
values), so a live `hyprctl eval dofile(...)` of it alone restores a level completely, and it loads
after LongBoard's 20-longboard.lua on every config parse.
"""
import json
import os
import shutil
import subprocess
from pathlib import Path

from . import config as configmod, env

FRAGMENT_NAME = "80-send.lua"

BLUR_VARIANTS = {"kawase": 0, "frost": 1, "ripple": 2, "drops": 3, "water": 4, "fluid_jar": 5,
                 "prism": 6, "heat_shimmer": 7, "acrylic": 8, "aurora": 9, "haze": 10}

# (op, value): min = never above value; set = exactly value; nocost = keep the deck's unless it costs every frame.
# chill is built from measurements (docs/perf/send-knobs.md, nested, fdinfo GPU ms/s vs full-send): only knobs
# with a measured saving (or a cost visible in Hyprland's source) change; the rest of the candy stays.
POLICY = {
    "full-send": {},
    "chill": {
        "blur_passes": ("min", 3),            # golden-era 5x4 -> 5x3; decks at <= 3 passes keep their blur
        "blur_variant": ("nocost", "kawase"),  # static variants (frost/haze/prism) stay; animated/live ones -> kawase
        "blur_special": ("set", False),
        "blur_popups": ("set", False),
        "animations": ("set", "trimmed"),
    },
    "locked-in": {
        "blur": ("set", False), "glow": ("set", False), "shadow": ("set", False),
        "motion_blur": ("set", False), "wobble": ("set", False),
        "opacity_active": ("set", 1.0), "opacity_inactive": ("set", 1.0),
        "animations": ("set", "off"), "border_period": ("set", 0.0),
    },
}

# blur variants that cost on every frame: animated (they redraw continuously) or live blur (no pre-blur cache);
# Hyprland 0.57 src/render/gl/blur/*.cpp (Acrylic, FluidJar: requirements().liveBlur; the rest animate)
COSTLY_VARIANTS = {"ripple", "drops", "water", "fluid_jar", "heat_shimmer", "acrylic", "aurora"}

# what each chill change buys (shown by `bro send why` and in README); numbers are fdinfo GPU ms/s vs full-send from
# docs/perf/send-knobs.md (median of 4 rounds, nested, golden-era); 100 ms/s of GPU busy ~ 0.65 W at busy clocks
CHILL_WHY = {
    "blur_passes": "5×3 alone: plasma taps −36 ms/s, window drag −74; whole chill level: taps −51, drag −90, "
                   "opens −111 (still frosted)",
    "blur_variant": "animated / live-blur variants redraw every frame (Hyprland source, not measured); "
                    "static ones (frost, haze, prism) stay",
    "blur_special": "blur behind the special workspace: not measured, send-knobs keeps it off",
    "blur_popups": "blur behind popups: not measured, send-knobs keeps it off",
    "animations": "window open/close bursts −79 ms/s (frames 37 → 27/s): same styles, no springs, ≤ 250 ms",
}
# measured to save nothing above noise in chill (send-knobs): kept at the deck's values on purpose
CHILL_KEEPS = {
    "blur size": "size barely changes cost at a fixed pass count; it is the look",
    "glow + range": "within noise (sweep −15, drag +8…+29 ms/s) and a visible edge change",
    "shadow": "shadow off: within noise",
    "motion blur": "no measured saving (−19 ms/s, range −62…+77): a look-only choice",
    "wobble": "drag damage −26 %, GPU noisy; only while a window moves",
    "opacity": "the deck's glass; opaque windows only while locked-in",
}

HYPR_KEYS = {
    "blur": "decoration.blur.enabled", "blur_passes": "decoration.blur.passes", "blur_size": "decoration.blur.size",
    "blur_variant": "decoration.blur.variant", "blur_special": "decoration.blur.special",
    "blur_popups": "decoration.blur.popups", "glow": "decoration.glow.enabled", "glow_range": "decoration.glow.range",
    "shadow": "decoration.shadow.enabled", "shadow_range": "decoration.shadow.range",
    "motion_blur": "decoration.motion_blur.enabled", "wobble": "decoration.wobble.enabled",
    "opacity_active": "decoration.active_opacity", "opacity_inactive": "decoration.inactive_opacity",
    "border_period": "plugin.pacer.border_period",
}

# what a knob's value must look like (user overrides are checked against this)
KNOB_TYPES = {
    "blur": bool, "blur_passes": (0, 10), "blur_size": (0, 100), "blur_variant": tuple(BLUR_VARIANTS),
    "blur_special": bool, "blur_popups": bool, "glow": bool, "glow_range": (0, 100), "shadow": bool,
    "shadow_range": (0, 100), "motion_blur": bool, "wobble": bool, "opacity_active": (0.1, 1.0),
    "opacity_inactive": (0.1, 1.0), "animations": ("deck", "trimmed", "off"),
    "border_period": (0, 600),
}

FALLBACK_WINDOW = {  # golden-era, used only when neither a deck nor LongBoard is around
    "blur": True, "blur_passes": 4, "blur_size": 5, "blur_variant": "kawase", "blur_special": True,
    "blur_popups": False, "glow": True, "glow_range": 14, "shadow": True, "shadow_range": 4,
    "motion_blur": True, "wobble": True, "opacity_active": 0.70, "opacity_inactive": 0.50,
    "border_period": 8.0,
}


def load_deck() -> dict:
    p = env.deck_file()
    try:
        d = json.loads(p.read_text())
        if isinstance(d, dict):
            return d
    except (OSError, ValueError):
        pass
    if env.longboard_lib():
        from longboard import schema as lbschema  # noqa: E402
        return lbschema.defaults()
    return {"name": "(none)", "window": dict(FALLBACK_WINDOW)}


def deck_values(deck: dict) -> dict:
    w = dict(FALLBACK_WINDOW)
    w.update({k: v for k, v in (deck.get("window") or {}).items() if k in FALLBACK_WINDOW})
    w["animations"] = "deck"
    return w


def level_diff(deck: dict, level: str, cfg: dict) -> list[tuple[str, object, object, str]]:
    """What `level` changes on this deck vs full-send: [(knob, full-send value, level value, why)]."""
    full, _ = values(deck, "full-send", cfg)
    lv, _ = values(deck, level, cfg)
    out = []
    for k in KNOB_TYPES:
        if full.get(k) != lv.get(k):
            out.append((k, full.get(k), lv.get(k), CHILL_WHY.get(k, "") if level == "chill" else ""))
    return out


def blur_width(size, passes) -> float:
    """Effective blur width sigma in px, fitted in send-knobs.md: ~1.07 * size * 2^(passes-1)."""
    return 1.07 * float(size) * 2 ** (int(passes) - 1) if passes else 0.0


def check_value(knob: str, v):
    t = KNOB_TYPES[knob]
    if t is bool:
        return v if isinstance(v, bool) else None
    if isinstance(t, tuple) and t and isinstance(t[0], str):
        return v if v in t else None
    lo, hi = t
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not lo <= v <= hi:
        return None
    return v


def values(deck: dict, level: str, cfg: dict) -> tuple[dict, list[str]]:
    """Knob values for this level: policy applied to the deck, then the user's [<level>.hypr]."""
    base = deck_values(deck)
    out = dict(base)
    notes = []
    for knob, (op, v) in POLICY.get(level, {}).items():
        if op == "min" and isinstance(out.get(knob), (int, float)):
            out[knob] = min(out[knob], v)
        elif op == "set":
            out[knob] = v
        elif op == "nocost" and out.get(knob) in COSTLY_VARIANTS:
            out[knob] = v
    for knob, v in (cfg.get(level, {}).get("hypr") or {}).items():
        if knob not in KNOB_TYPES:
            continue
        if v == "keep":
            out[knob] = base[knob]
            notes.append(f"{knob}: kept at the deck's {base[knob]!r} (send.toml)")
        else:
            ok = check_value(knob, v)
            if ok is None:
                notes.append(f"{knob}: ignoring bad value {v!r} from send.toml")
            else:
                out[knob] = ok
                notes.append(f"{knob}: {ok!r} (send.toml)")
    return out, notes


# ------------------------------------------------------------------------------------- Lua
def _lua(v) -> str:
    if env.longboard_lib():
        from longboard.hypr import lua  # noqa: E402
        return lua(v)
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return repr(v)
    if isinstance(v, str):
        return json.dumps(v)
    raise TypeError(type(v))


def animation_lines(deck: dict, mode: str) -> list[str]:
    if mode == "off":
        return []
    if not env.longboard_lib():
        return []
    from longboard import hypr as lbhypr  # noqa: E402
    curves, anims = lbhypr.animations(deck)
    if mode == "trimmed":
        trimmed = []
        for a in anims:
            a = dict(a)
            if "spring" in a:
                a.pop("spring")
                a["bezier"] = "bro_quick"
            a["speed"] = round(min(a["speed"], 2.5), 3)
            trimmed.append(a)
        anims = trimmed
        curves = {k: v for k, v in curves.items() if any(a.get("bezier") == k for a in anims)}
        curves["bro_quick"] = lbhypr.CURVES["bro_quick"]
    lines = [f"hl.curve({lbhypr.lua_str(n)}, {lbhypr.lua(curves[n])})" for n in sorted(curves)]
    lines += [f"hl.animation({lbhypr.lua(a)})" for a in anims]
    return lines


def fragment(deck: dict, level: str, cfg: dict) -> str:
    vals, notes = values(deck, level, cfg)
    want = []
    for knob, key in HYPR_KEYS.items():
        v = vals[knob]
        if knob == "blur_variant":
            v = BLUR_VARIANTS.get(v, 0)
        if isinstance(v, int) and knob in ("opacity_active", "opacity_inactive", "border_period"):
            v = float(v)
        want.append((key, v))
    want.append(("animations.enabled", vals["animations"] != "off"))
    lines = [
        f"-- HyprBro Send: level {json.dumps(level)} on deck {json.dumps(deck.get('name', '?'))}.",
        "-- Generated by bro send / bro-sendd (edits are overwritten); tune levels in ~/.config/hyprbro/send.toml.",
        "-- Loads after 20-longboard.lua: the deck sets the look, this scales it. Unknown keys are skipped.",
    ]
    lines += [f"-- {n}" for n in notes]
    lines.append("local want = {")
    lines += [f"    {{ {_lua(k)}, {_lua(v)} }}," for k, v in want]
    lines += [
        "}",
        "local cfg = {}",
        "for _, kv in ipairs(want) do",
        "    if hl.get_config(kv[1]) ~= nil then cfg[kv[1]] = kv[2] end",
        "end",
        "hl.config(cfg)",
    ]
    anim = animation_lines(deck, vals["animations"])
    if anim:
        lines.append(f"-- animations: {vals['animations']}")
        lines += anim
    return "\n".join(lines) + "\n"


def fragment_path() -> Path:
    return env.fragments_dir() / FRAGMENT_NAME


def write_if_changed(deck: dict, level: str, cfg: dict) -> tuple[Path, bool]:
    """Write the fragment only when its content changes. -> (path, changed)."""
    p = fragment_path()
    text = fragment(deck, level, cfg)
    try:
        if p.read_text() == text:
            return p, False
    except OSError:
        pass
    apply.created = not p.exists()
    env.atomic_write(p, text)
    return p, True


def write(deck: dict, level: str, cfg: dict) -> Path:
    return write_if_changed(deck, level, cfg)[0]


def queue_eval(path: Path) -> None:
    """Inside a hook batch (HYPRBRO_BATCH set by `bro hooks run` / send's own loop): don't eval now. core's
    bro_reload_commit at the end of the batch drops the queue when the batch reloads Hyprland anyway (the
    reload runs this fragment too), else evaluates each queued fragment once. One level change = one reload
    or one eval, never both (docs/COMPONENTS.md "Reload batching")."""
    q = env.state_dir() / "reload.evals"
    q.parent.mkdir(parents=True, exist_ok=True)
    with open(q, "a") as f:
        f.write(str(path) + "\n")


def luac_check(path: Path) -> str | None:
    luac = shutil.which("luac5.5") or shutil.which("luac")
    if not luac:
        return None
    r = subprocess.run([luac, "-p", str(path)], capture_output=True, text=True)
    return None if r.returncode == 0 else (r.stderr or r.stdout).strip()


def target_sig() -> str | None:
    return os.environ.get("HYPRBRO_HYPR_SIG") or os.environ.get("HYPRLAND_INSTANCE_SIGNATURE") or None


def eval_file(path: Path, sig: str | None = None, timeout: float = 5.0) -> tuple[bool, str]:
    if not env.live_allowed():
        return False, "live apply skipped (sandbox HOME or HYPRBRO_NO_LIVE=1)"
    sig = sig or target_sig()
    if not sig:
        return False, "no Hyprland instance; the fragment applies at next login"
    exe = os.environ.get("HYPRBRO_HYPRCTL") or shutil.which("hyprctl") or "hyprctl"
    code = "dofile(" + json.dumps(str(path)) + ")"
    try:
        r = subprocess.run([exe, "-i", sig, "eval", code], capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as e:
        return False, f"hyprctl failed: {e}"
    out = (r.stdout + r.stderr).strip()
    if r.returncode != 0 or (out and out != "ok"):
        return False, f"hyprctl eval: {out or r.returncode}"
    return True, "applied live"


def apply(level: str, deck: dict | None = None, cfg: dict | None = None, live: bool = True) -> tuple[int, str]:
    deck = deck if deck is not None else load_deck()
    cfg = cfg if cfg is not None else configmod.load()[0]
    apply.created = False
    p, changed = write_if_changed(deck, level, cfg)
    err = luac_check(p)
    if err:
        return 1, f"fragment does not parse: {err}"
    if apply.created:
        # new file: core's loader lists fragments from an index that only a reload request refreshes
        env.core("bro_reload_request")
        return 0, f"{p.name}: new fragment, reload requested"
    if env.bailed():
        return 0, f"wrote {p.name} (bailed: not applied live)"
    if not live:
        return 0, f"wrote {p.name}"
    if os.environ.get("HYPRBRO_BATCH"):
        if not changed:
            return 0, f"{p.name}: unchanged"
        queue_eval(p)
        return 0, f"{p.name}: queued (applied once when the batch ends)"
    ok, msg = eval_file(p)
    return (0 if ok or not msg.startswith("hyprctl eval:") else 1), f"{p.name}: {msg}"
