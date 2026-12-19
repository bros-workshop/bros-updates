"""Window looks expressed entirely as existing deck values."""

PRESETS = {
    "shape": {
        "sharp": {"rounding": 0, "rounding_power": 2, "gaps_in": 2, "gaps_out": 4, "border": 1},
        "soft": {"rounding": 14, "rounding_power": 4, "gaps_in": 3, "gaps_out": 8, "border": 2},
        "pill": {"rounding": 52, "rounding_power": 2, "gaps_in": 12, "gaps_out": 24, "border": 3},
    },
    "glow": {
        "off": {"glow": False},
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


def selected(window: object) -> dict:
    if not isinstance(window, dict):
        return {}
    return {
        group: next((name for name, values in presets.items()
                     if all(window.get(key) == value for key, value in values.items())), None)
        for group, presets in PRESETS.items()
    }
