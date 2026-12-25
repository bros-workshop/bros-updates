"""Hyprland side of a deck: the window look as a Lua fragment, applied live with `hyprctl eval dofile(...)`.

The fragment is the single source of truth: Hyprland's config loader (core: require("hyprbro")) runs it
on every parse, and a live apply runs exactly the same file through `hyprctl -i SIG eval`. Values set
through eval count as a dynamic parse in Hyprland 0.57 (CConfigManager::isDynamicParse), so each
option's refresh bits are scheduled and the change shows up without a reload.

Every key goes through `hl.get_config(key) ~= nil` first: a Hyprland build without wobble/glow/blur
variants (or without the hypr-pacer plugin) just skips those keys instead of reporting config errors.
"""
import json
import os
import shutil
import subprocess
from pathlib import Path

from . import colors, deck as deckmod, env

FRAGMENT_NAME = "20-longboard.lua"

BLUR_VARIANTS = {"kawase": 0, "frost": 1, "ripple": 2, "drops": 3, "water": 4, "fluid_jar": 5,
                 "prism": 6, "heat_shimmer": 7, "acrylic": 8, "aurora": 9, "haze": 10}

# Curves (name -> definition). Names are prefixed so user curves are never clobbered.
CURVES = {
    "bro_quick": {"type": "bezier", "points": [[0.15, 0], [0.1, 1]]},
    "bro_easy": {"type": "spring", "mass": 1, "stiffness": 500, "dampening": 35},
    "bro_pop": {"type": "spring", "mass": 1, "stiffness": 320, "dampening": 17},
    "bro_silk": {"type": "bezier", "points": [[0.22, 1], [0.36, 1]]},
    # Damped so it stops before it swings back. At 22 it swung back by a hair 0.74 s after a move, and a window
    # resting on half a pixel (scale 1.5) was drawn one pixel off for 2 or 3 frames: its text jumped.
    "bro_glide": {"type": "spring", "mass": 1, "stiffness": 180, "dampening": 23.5},
    "bro_snap": {"type": "bezier", "points": [[0.2, 0.9], [0.1, 1]]},
    "bro_slam": {"type": "bezier", "points": [[0.5, 0.9], [0.1, 1.1]]},
    "bro_kick": {"type": "spring", "mass": 1, "stiffness": 420, "dampening": 14},
    "bro_calm": {"type": "bezier", "points": [[0.25, 0.1], [0.25, 1]]},
}

# Animation presets: leaf -> (speed, curve, style). "golden" is the Golden Era timing
# (~/.config/hypr/config/animations.lua): springs for moves, pop-in launches, quick slides.
PRESETS = {
    "golden": {
        "global": (3, "bro_quick", None),
        "windows": (3, "bro_easy", "slide"),
        "windowsIn": (4, "bro_pop", "popin 70%"),
        "windowsOut": (3, "bro_quick", "popin 80%"),
        "workspaces": (5, "bro_quick", "slide"),
        "specialWorkspaceIn": (2, "bro_quick", "slide top"),
        "specialWorkspaceOut": (2, "bro_quick", "slide bottom"),
    },
    "silk": {
        "global": (4, "bro_silk", None),
        "windows": (4, "bro_glide", "slide"),
        "windowsIn": (5, "bro_silk", "popin 85%"),
        "windowsOut": (3, "bro_silk", "popin 90%"),
        "fade": (4, "bro_silk", None),
        "workspaces": (6, "bro_silk", "slidefade 20%"),
        "specialWorkspaceIn": (3, "bro_silk", "slidefadevert 20%"),
        "specialWorkspaceOut": (3, "bro_silk", "slidefadevert 20%"),
    },
    "snappy": {
        "global": (2, "bro_snap", None),
        "windows": (2, "bro_snap", "slide"),
        "windowsIn": (2, "bro_snap", "popin 90%"),
        "windowsOut": (2, "bro_snap", "popin 95%"),
        "workspaces": (3, "bro_snap", "slide"),
        "specialWorkspaceIn": (2, "bro_snap", "slidevert"),
        "specialWorkspaceOut": (2, "bro_snap", "slidevert"),
    },
    "slam": {
        "global": (3, "bro_quick", None),
        "windows": (3, "bro_kick", "slide"),
        "windowsIn": (3, "bro_slam", "popin 60%"),
        "windowsOut": (2, "bro_quick", "popin 85%"),
        "workspaces": (4, "bro_slam", "slide"),
        "specialWorkspaceIn": (2, "bro_slam", "slide top"),
        "specialWorkspaceOut": (2, "bro_quick", "slide bottom"),
    },
    "calm": {
        "global": (2, "bro_calm", None),
        "windows": (2, "bro_calm", "slide"),
        "windowsIn": (2, "bro_calm", "popin 95%"),
        "windowsOut": (1.5, "bro_calm", "popin 95%"),
        "workspaces": (2.5, "bro_calm", "slidefade 10%"),
        "specialWorkspaceIn": (2, "bro_calm", "fade"),
        "specialWorkspaceOut": (2, "bro_calm", "fade"),
    },
}


# ------------------------------------------------------------------------------------ Lua writing
def lua(v, indent: int = 0) -> str:
    if v is None:
        return "nil"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, int):
        return str(v)
    if isinstance(v, float):
        r = repr(round(v, 6))
        return r if r not in ("inf", "-inf", "nan") else "0"
    if isinstance(v, str):
        return lua_str(v)
    if isinstance(v, (list, tuple)):
        return "{ " + ", ".join(lua(x) for x in v) + " }"
    if isinstance(v, dict):
        items = []
        for k in sorted(v):
            key = k if k.isidentifier() else f"[{lua_str(k)}]"
            items.append(f"{key} = {lua(v[k])}")
        return "{ " + ", ".join(items) + " }"
    raise TypeError(f"cannot write {type(v).__name__} to Lua")


def lua_str(s: str) -> str:
    out = ['"']
    for ch in s:
        o = ord(ch)
        if ch in '"\\':
            out.append("\\" + ch)
        elif ch == "\n":
            out.append("\\n")
        elif o < 32 or o == 127:
            out.append(f"\\{o:03d}")
        else:
            out.append(ch)
    out.append('"')
    return "".join(out)


def gradient(cols: list[str], angle: float) -> dict | str:
    if len(cols) == 1:
        return colors.hypr(cols[0])
    return {"colors": [colors.hypr(c) for c in cols], "angle": round(float(angle), 3)}


# ------------------------------------------------------------------------------------ the look
def settings(deck: dict) -> list[tuple[str, object]]:
    """Flat (hyprland key, value) list for the deck's window look, in a stable order."""
    pal, w = deck["palette"], deck["window"]
    eff = deckmod.effective_colors(deck)
    border = gradient(eff["border"], w["border_angle"])
    glow = gradient(eff["glow"], w["border_angle"])
    inactive = colors.hypr(w["border_inactive"])
    gb = w.get("groupbar") or {}
    gba = gb.get("active", pal["accent"])
    gbi = gb.get("inactive", w["border_inactive"])
    gbla = gb.get("locked_active", pal["accent2"])
    gbli = gb.get("locked_inactive", w["border_inactive"])
    s = [
        ("misc.background_color", colors.hypr(pal["bg"])),
        ("general.gaps_in", w["gaps_in"]),
        ("general.gaps_out", w["gaps_out"]),
        ("general.border_size", w["border"]),
        ("general.col.active_border", border),
        ("general.col.inactive_border", inactive),
        ("group.col.border_active", border),
        ("group.col.border_inactive", inactive),
        ("group.col.border_locked_active", border),
        ("group.col.border_locked_inactive", inactive),
        ("group.groupbar.col.active", colors.hypr(gba)),
        ("group.groupbar.col.inactive", colors.hypr(gbi)),
        ("group.groupbar.col.locked_active", colors.hypr(gbla)),
        ("group.groupbar.col.locked_inactive", colors.hypr(gbli)),
        ("decoration.rounding", w["rounding"]),
        ("decoration.rounding_power", float(w["rounding_power"])),
        ("decoration.active_opacity", float(w["opacity_active"])),
        ("decoration.inactive_opacity", float(w["opacity_inactive"])),
        ("decoration.fullscreen_opacity", float(w["opacity_fullscreen"])),
        ("decoration.dim_inactive", bool(w["dim_inactive"])),
        ("decoration.dim_strength", float(w["dim_strength"])),
        ("decoration.dim_special", float(w["dim_special"])),
        ("decoration.glow.enabled", bool(w["glow"])),
        ("decoration.glow.range", w["glow_range"]),
        ("decoration.glow.render_power", w["glow_power"]),
        ("decoration.glow.color", glow),
        ("decoration.glow.color_inactive", colors.hypr(w["glow_inactive"])),
        ("decoration.shadow.enabled", bool(w["shadow"])),
        ("decoration.shadow.range", w["shadow_range"]),
        ("decoration.shadow.render_power", w["shadow_power"]),
        ("decoration.shadow.color", colors.hypr(w["shadow_color"])),
        ("decoration.blur.enabled", bool(w["blur"])),
        ("decoration.blur.size", w["blur_size"]),
        ("decoration.blur.passes", w["blur_passes"]),
        ("decoration.blur.variant", BLUR_VARIANTS.get(w["blur_variant"], 0)),
        ("decoration.blur.vibrancy", float(w["blur_vibrancy"])),
        ("decoration.blur.noise", float(w["blur_noise"])),
        ("decoration.blur.contrast", float(w["blur_contrast"])),
        ("decoration.blur.brightness", float(w["blur_brightness"])),
        ("decoration.blur.special", bool(w["blur_special"])),
        ("decoration.blur.popups", bool(w["blur_popups"])),
        ("decoration.wobble.enabled", bool(w["wobble"])),
        ("decoration.wobble.intensity", float(w["wobble_intensity"])),
        ("decoration.wobble.stiffness", float(w["wobble_stiffness"])),
        ("decoration.wobble.damping", float(w["wobble_damping"])),
        ("decoration.motion_blur.enabled", bool(w["motion_blur"])),
        ("decoration.motion_blur.samples", w["motion_blur_samples"]),
        ("animations.enabled", True),
        ("plugin.pacer.border_period", float(w["border_period"])),
    ]
    for group, kv in sorted((w.get("blur_tuning") or {}).items()):
        if not isinstance(kv, dict) or not group.replace("_", "").isalnum():
            continue
        for k, v in sorted(kv.items()):
            if not k.replace("_", "").isalnum():
                continue
            if isinstance(v, str):
                try:
                    v = colors.hypr(v)
                except ValueError:
                    continue
            s.append((f"decoration.blur.{group}.{k}", v))
    return s


def animations(deck: dict) -> tuple[dict, list[dict]]:
    """-> (curves used, hl.animation argument tables) for the deck's preset and speed."""
    a = deck.get("animations") or {}
    preset = PRESETS.get(a.get("preset", "golden"), PRESETS["golden"])
    mult = float(a.get("speed", 1.0) or 1.0)
    curves, anims = {}, []
    for leaf, (speed, curve, style) in preset.items():
        curves[curve] = CURVES[curve]
        arg = {"leaf": leaf, "enabled": True, "speed": round(max(0.1, speed * mult), 3)}
        arg["spring" if CURVES[curve]["type"] == "spring" else "bezier"] = curve
        if style:
            arg["style"] = style
        anims.append(arg)
    return curves, anims


def animation_lines(deck: dict) -> list[str]:
    curves, animations_args = animations(deck)
    return [
        *(f"hl.curve({lua_str(name)}, {lua(curves[name])})" for name in sorted(curves)),
        *(f"hl.animation({lua(arg)})" for arg in animations_args),
    ]


def fragment(deck: dict) -> str:
    name = deck.get("name", "?")
    lines = [
        f"-- HyprBro LongBoard: window look of deck {lua_str(name)[1:-1]!s}.",
        "-- Generated by `bro deck ride`; edits are overwritten. Change a deck with `bro deck set`.",
        "-- Applied live with: hyprctl eval 'dofile(\"<this file>\")'. Keys this Hyprland does not know",
        "-- (older build, plugin not loaded) are skipped. The send fragment (80-send.lua) scales some of",
        "-- these per power level and loads after this one.",
        "local want = {",
    ]
    for k, v in settings(deck):
        lines.append(f"    {{ {lua_str(k)}, {lua(v)} }},")
    lines += [
        "}",
        "local cfg = {}",
        "for _, kv in ipairs(want) do",
        "    if hl.get_config(kv[1]) ~= nil then cfg[kv[1]] = kv[2] end",
        "end",
        "hl.config(cfg)",
        "",
        "-- animation set " + lua_str((deck.get("animations") or {}).get("preset", "golden")),
    ]
    lines.extend(animation_lines(deck))
    lines.append("")
    return "\n".join(lines)


def fragment_path() -> Path:
    return env.fragments_dir() / FRAGMENT_NAME


def write_fragment_if_changed(deck: dict) -> tuple[Path, bool]:
    """Write only when the content changes. -> (path, changed)."""
    p, changed, _new = write_fragment_status(deck)
    return p, changed


def write_fragment_status(deck: dict) -> tuple[Path, bool, bool]:
    """-> (path, changed, created). A newly created fragment must reach core's fragment index
    (fragments.list), which only a reload request updates; a changed one only needs an eval."""
    p = fragment_path()
    text = fragment(deck)
    existed = p.exists()
    try:
        if p.read_text() == text:
            return p, False, False
    except OSError:
        pass
    env.atomic_write(p, text)
    return p, True, not existed


def write_fragment(deck: dict) -> Path:
    return write_fragment_if_changed(deck)[0]


def queue_eval(path: Path) -> None:
    """Inside a hook batch (HYPRBRO_BATCH, set by core's bro_run_hook): queue the live eval instead of running
    it. core's bro_reload_commit drops it when the batch reloads Hyprland anyway, else evaluates it once.
    A ride = one reload or one eval, never both (docs/COMPONENTS.md "Reload batching")."""
    q = env.state_dir() / "reload.evals"
    q.parent.mkdir(parents=True, exist_ok=True)
    with open(q, "a") as f:
        f.write(str(path) + "\n")


def luac_check(path: Path) -> str | None:
    """Syntax check with luac (Lua 5.5 on CachyOS). Returns an error string or None."""
    luac = shutil.which("luac5.5") or shutil.which("luac")
    if not luac:
        return None
    r = subprocess.run([luac, "-p", str(path)], capture_output=True, text=True)
    return None if r.returncode == 0 else (r.stderr or r.stdout).strip()


# ------------------------------------------------------------------------------------ live
def target_sig() -> str | None:
    return os.environ.get("HYPRBRO_HYPR_SIG") or os.environ.get("HYPRLAND_INSTANCE_SIGNATURE") or None


def hyprctl() -> str:
    return os.environ.get("HYPRBRO_HYPRCTL") or shutil.which("hyprctl") or "hyprctl"


def eval_file(path: Path, timeout: float = 5.0) -> tuple[bool, str]:
    """Run a fragment in the target Hyprland. -> (applied, message)."""
    if not env.live_allowed():
        return False, "live apply skipped (sandbox HOME or HYPRBRO_NO_LIVE=1)"
    sig = target_sig()
    if not sig:
        return False, "no Hyprland instance (HYPRLAND_INSTANCE_SIGNATURE unset); fragment applies at next login"
    code = f"dofile({lua_str(str(path))})"
    try:
        r = subprocess.run([hyprctl(), "-i", sig, "eval", code], capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as e:
        return False, f"hyprctl failed: {e}"
    out = (r.stdout + r.stderr).strip()
    if r.returncode != 0 or (out and out != "ok"):
        return False, f"hyprctl eval: {out or r.returncode}"
    return True, "applied live"


def dump(deck: dict) -> str:
    return json.dumps(settings(deck))
