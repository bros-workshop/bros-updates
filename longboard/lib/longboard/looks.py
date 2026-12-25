"""Window looks expressed entirely as existing deck values."""

PRESETS = {
    "shape": {
        "sharp": {"rounding": 0, "rounding_power": 2, "gaps_in": 2, "gaps_out": 4, "border": 1},
        "soft": {"rounding": 14, "rounding_power": 4, "gaps_in": 3, "gaps_out": 8, "border": 2},
        "pill": {"rounding": 52, "rounding_power": 2, "gaps_in": 12, "gaps_out": 24, "border": 3},
        "flush": {"rounding": 0, "rounding_power": 2, "gaps_in": 0, "gaps_out": 0, "border": 1},
    },
    # Colors only. How wide the border is and whether it turns stay as they are. "deck" = as if never set.
    "borders": {
        "deck": {},
        "rainbow": {"border_colors": ["#ff4545", "#ff922b", "#ffdf44", "#45da72", "#38d9de", "#5185ff", "#b669ff"]},
        "hellfire": {"border_colors": ["#d0101e", "#ff3b1f", "#ffb347", "#fff1d0", "#ffb347", "#ff3b1f"]},
        "dryice": {"border_colors": ["#e6fbff", "#8fe3ff", "#4ab8ff", "#6f7dff", "#b2a4ff"]},
        "hackerman": {"border_colors": ["#00ff41", "#8bffb5", "#00c040", "#07331a"]},
        "sunset": {"border_colors": ["#ffb36b", "#ff71ce", "#ffe3f6", "#b967ff", "#01cdfe"]},
        "sakura": {"border_colors": ["#ff7ab8", "#ffd3e8", "#ffffff", "#ffb0d3", "#d9568f"]},
        "chrome": {"border_colors": ["#4c555f", "#f6fafd", "#7f8b97", "#ffffff", "#5b656f", "#c5ced6"]},
    },
    "glow": {
        "off": {"glow": False},
        "edge": {"glow": True, "glow_range": 6, "glow_power": 3, "glow_colors": None},
        "halo": {"glow": True, "glow_range": 14, "glow_power": 2, "glow_colors": None},
        "neon": {"glow": True, "glow_range": 42, "glow_power": 1, "glow_colors": None},
    },
    "glass": {
        "clear": {"opacity_active": 0.45, "opacity_inactive": 0.30, "blur": False},
        "frosted": {"opacity_active": 0.57, "opacity_inactive": 0.45, "blur": True,
                    "blur_size": 8, "blur_passes": 4, "blur_variant": "frost"},
        "smoked": {"opacity_active": 0.70, "opacity_inactive": 0.50, "blur": True,
                   "blur_size": 5, "blur_passes": 4, "blur_variant": "kawase"},
        "solid": {"opacity_active": 1.0, "opacity_inactive": 1.0, "blur": False},
    },
    "wobble": {
        "off": {"wobble": False},
        "subtle": {"wobble": True, "wobble_intensity": 0.20, "wobble_stiffness": 200, "wobble_damping": 12},
        "jelly": {"wobble": True, "wobble_intensity": 0.45, "wobble_stiffness": 140, "wobble_damping": 8},
    },
}


def fields(group: str) -> set[str]:
    """Some presets touch fewer fields than others, such as glow off."""
    return {key for preset in PRESETS[group].values() for key in preset}


def saved(group: str, layer: dict) -> dict:
    """Only personal entries on this Deck, including an explicit null."""
    window = layer.get("window") if isinstance(layer, dict) else None
    if not isinstance(window, dict):
        return {}
    return {key: window[key] for key in sorted(fields(group)) if key in window}


def selected(window: object, personal=()) -> dict:
    """The preset each group is on, or None. `personal`: the layers with a person's own settings."""
    if not isinstance(window, dict):
        return {}
    found = {
        group: next((name for name, values in presets.items()
                     if values and all(window.get(key) == value for key, value in values.items())), None)
        for group, presets in PRESETS.items()
    }
    if not any(saved("borders", layer) for layer in personal):
        found["borders"] = "deck"
    return found
