"""The few things the tutorial asks of the compositor: where the focused monitor is, which windows are its own,
start an app floated at a given place, send one key to one window, close its own windows."""
from __future__ import annotations

import json
import os
import subprocess
import time

from . import env


def _hyprctl(*args, timeout: float = 4.0) -> tuple[int, str]:
    if not env.live_allowed():
        return 3, ""
    sig = env.hypr_sig()
    cmd = [os.environ.get("HYPRBRO_HYPRCTL", "hyprctl")] + (["-i", sig] if sig else []) + list(args)
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return p.returncode, p.stdout
    except (OSError, subprocess.TimeoutExpired):
        return 1, ""


def query(what: str):
    rc, out = _hyprctl("-j", what)
    if rc != 0:
        return None
    try:
        return json.loads(out)
    except ValueError:
        return None


def lua_str(s: str) -> str:
    eq = "="
    while f"]{eq}]" in s:
        eq += "="
    return f"[{eq}[{s}]{eq}]"


def dispatch(lua: str) -> bool:
    rc, out = _hyprctl("dispatch", lua)
    return rc == 0 and "error" not in out.lower()


def evaluate(lua: str) -> bool:
    rc, out = _hyprctl("eval", lua)
    return rc == 0 and "error" not in out.lower()


def focused_monitor() -> dict:
    mons = query("monitors") or []
    for m in mons:
        if m.get("focused"):
            break
    else:
        m = mons[0] if mons else {}
    scale = float(m.get("scale") or 1.0)
    return {"name": m.get("name", ""), "x": int(m.get("x", 0)), "y": int(m.get("y", 0)),
            "w": round(int(m.get("width", 1920)) / scale), "h": round(int(m.get("height", 1080)) / scale),
            "scale": scale}


def clients() -> list[dict]:
    return query("clients") or []


def keyboard_layout() -> str:
    dev = query("devices") or {}
    for k in dev.get("keyboards", []):
        if k.get("main"):
            return (k.get("layout") or "") + ":" + (k.get("variant") or "")
    ks = dev.get("keyboards", [])
    return ((ks[0].get("layout") or "") + ":" + (ks[0].get("variant") or "")) if ks else ""


def exec_floating(cmd: str, mon: dict, rect: tuple[int, int, int, int], focus: bool = True) -> bool:
    """Start cmd as a floating window at rect (logical px, relative to the monitor)."""
    x, y, w, h = rect
    # no_anim: the tutorial's windows appear in place, without the desktop's pop-in or Drip's open/close effects
    rules = ["float = true", "no_anim = true", f"size = {{ {w}, {h} }}", f"move = {{ {x}, {y} }}"]
    if mon.get("name"):
        rules.append(f"monitor = {lua_str(mon['name'])}")
    if not focus:
        rules.append("no_initial_focus = true")
    return evaluate(f"hl.exec_cmd({lua_str(cmd)}, {{ {', '.join(rules)} }})")


def wait_window(pred, timeout: float = 12.0, poll: float = 0.1) -> dict | None:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        for c in clients():
            if pred(c):
                return c
        time.sleep(poll)
    return None


def send_key(address: str, key: str, mods: str = "") -> bool:
    return dispatch(f'hl.dsp.send_shortcut({{ mods = {lua_str(mods)}, key = {lua_str(key)}, window = "address:{address}" }})')


def focus_window(address: str) -> bool:
    return dispatch(f'hl.dsp.focus({{ window = "address:{address}" }})')


def close_window(address: str) -> bool:
    return dispatch(f'hl.dsp.window.close({{ window = "address:{address}" }})')


def place_window(address: str, rect: tuple[int, int, int, int], mon: dict) -> None:
    x, y, w, h = rect
    dispatch(f'hl.dsp.window.resize({{ x = {w}, y = {h}, window = "address:{address}" }})')
    dispatch(f'hl.dsp.window.move({{ x = {mon.get("x", 0) + x}, y = {mon.get("y", 0) + y}, window = "address:{address}" }})')


LAYER_RULE = 'hl.layer_rule({ name = "bro-tutorial", match = { namespace = "^bro-tutorial$" }, no_anim = true })'


def quiet_overlay() -> bool:
    """The overlay appears without the desktop's layer animation (the installed fragment says the same; this covers a
    tutorial played before it is installed, for this session only)."""
    return evaluate(LAYER_RULE)
