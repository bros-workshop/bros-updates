"""kitty watcher for the HyprBro terminal: switches the rainbow `bro` marker on in every window, once.
(kitty has no config option that enables a marker at start; a watcher's per-window callbacks can.)"""
import os
import runpy

_MARKER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "kitty_marker.py")


_off = set()
_gradients = {}


def _ensure(window):
    try:
        if os.environ.get("LINGO_NO_MARKER") == "1" or "NO_COLOR" in os.environ or window.id in _off:
            return
        if getattr(window, "current_marker_spec", None) is None:
            window.set_marker(f"function {_MARKER}")
    except Exception:
        pass


def on_resize(boss, window, data):
    _ensure(window)


def on_focus_change(boss, window, data):
    _ensure(window)


def on_close(boss, window, data):
    _off.discard(window.id)
    _gradients.pop(window.id, None)


def on_cmd_startstop(boss, window, data):
    gradient = _gradients.get(window.id)
    if gradient:
        gradient.saved.clear()
        gradient.signature = None
        if not data.get("is_start"):
            gradient.refresh()


def on_set_user_var(boss, window, data):
    """Zsh colors its own input. Fish opts into Kitty's cell gradient."""
    try:
        key, value = data.get("key"), data.get("value")
        if key == "lingo_marker":
            if value == "off":
                _off.add(window.id)
                _gradients.pop(window.id, None)
                window.remove_marker()
            elif isinstance(value, str) and value.startswith("gradient") and window.id not in _gradients and "NO_COLOR" not in os.environ:
                if os.environ.get("LINGO_NO_MARKER") == "1":
                    return
                if not all(hasattr(window.screen, name) for name in ("cursor_at_prompt", "cursor_prompt_line", "mark_as_dirty")):
                    _ensure(window)
                    return
                if window.current_marker_spec not in (None, ("function", _MARKER)):
                    return
                from kitty.marks import marker_from_function
                gradient = runpy.run_path(_MARKER)["PromptGradient"](window, value.removeprefix("gradient"))
                window.screen.set_marker(marker_from_function(gradient.observe))
                window.current_marker_spec = ("function", _MARKER)
                _gradients[window.id] = gradient
        elif key == "lingo_shimmer" and window.id not in _off:
            _shimmer(window)
    except Exception:
        pass


# ---- the shimmer. fish and bash line editors have no timer to animate with; kitty does. The window's three
# mark colors (the rainbow `bro`) rotate through the deck's rainbow for ~0.3 s, then the configured ones come
# back and nothing runs any more. full-send only; any kitty API change just means no shimmer.
_LIB = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "lib")
_sh = {"t": 0.0, "pal": None}


def _moves():
    """Full-send, with the terminal's Motion on."""
    try:
        import sys
        if _LIB not in sys.path:
            sys.path.insert(0, _LIB)
        from lingo import env, prefs
        return (not (env.state_dir() / "bailed").exists() and (env.state_dir() / "send").read_text().strip() == "full-send"
                and prefs.value("motion"))
    except Exception:  # noqa: BLE001
        return False


def _shimmer(w):
    import time
    now = time.monotonic()
    if now - _sh["t"] < 0.8 or os.environ.get("LINGO_NO_ANIM") == "1" or not _moves():
        return
    _sh["t"] = now
    gradient = _gradients.get(w.id)
    if gradient:
        gradient.shimmer()
        return
    from kitty.colors import patch_colors
    from kitty.fast_data_types import add_timer, get_options, remove_timer
    from kitty.utils import color_as_int
    if _sh["pal"] is None:
        from lingo import term
        _sh["pal"] = [int(c[1:7], 16) for c in term.load_palette()["text"]] or [0xFFFFFF]
    pal = _sh["pal"]
    opts = get_options()
    base = {f"mark{k}_foreground": color_as_int(getattr(opts, f"mark{k}_foreground")) for k in (1, 2, 3)}
    n, frames = len(pal), 8
    st = {"i": 0}

    def tick(timer_id):
        i = st["i"]
        st["i"] += 1
        try:
            if i >= frames:
                remove_timer(timer_id)
                patch_colors(dict(base), None, False, windows=[w])
                return
            spec = {}
            lift = 0.4 * (1 - abs(i - frames / 2) / (frames / 2))  # brightest half-way
            for k in (1, 2, 3):
                c = pal[(i + (k - 1) * max(1, n // 3)) % n]
                r, g, b = ((c >> 16) & 255, (c >> 8) & 255, c & 255)
                r, g, b = (int(v + (255 - v) * lift) for v in (r, g, b))
                spec[f"mark{k}_foreground"] = (r << 16) | (g << 8) | b
            patch_colors(spec, None, False, windows=[w])
        except Exception:  # noqa: BLE001
            try:
                remove_timer(timer_id)
            except Exception:  # noqa: BLE001
                pass
    add_timer(tick, 0.04, True)
