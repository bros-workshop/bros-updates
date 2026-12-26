"""Level decisions (pure functions, unit-tested with fake inputs).

Precedence for the global level:
  1. pin (bro send full-send|chill|locked-in) — until `bro send auto`
  2. a game is running            -> auto.gaming       (locked-in)
  3. on battery                   -> auto.on_battery   (chill)
  4. PPD profile "power-saver"    -> auto.power_saver  (chill), when power.follow_ppd
  5. otherwise                    -> auto.on_ac        (full-send)
Per component, the user's `keep` lists relax the level (see level_for).
"""
from . import config as configmod
from .env import LEVELS


# What each component's hooks/send does at chill and at locked-in, for the Energy page. At full-send all of them are full.
# LongBoard and the rest are not here because no level changes them.
STEPS = {
    "drip": ("Window effects", "lighter", "paused"),
    "kickflip": ("Workspace cube", "lighter", "paused"),
    "fluid": ("Cursor plasma", "lighter", "paused"),
    "rain": ("Live wallpaper", "paused", "paused"),
    "hypr": ("Desktop effects", "lighter", "paused"),
    "topshelf": ("Top bar", "lighter", "paused"),
    "zone": ("Screensaver", "lighter", "paused"),
    "pacer": ("Borders", "lighter", "lighter"),
    "fit": ("Moving cursor", "lighter", "paused"),
    "bouncer": ("Lock screen", "lighter", "paused"),
    "peaceout": ("Power menu", "lighter", "paused"),
    "boombox": ("Sounds", "full", "paused"),
}


def effects(cfg: dict, plevel: str, skip_saver: bool = False) -> list[dict]:
    """Every effect a level changes: what it does at each level now, and what it would do without a keep rule."""
    def step(comp, level):
        if comp == "zone" and level == "chill" and skip_saver:
            return "paused"
        return ("full", *STEPS[comp][1:])[LEVELS.index(level)]
    return [{"key": comp, "name": STEPS[comp][0],
             "at": {level: {"now": step(comp, level_for(cfg, comp, level, plevel)), "plain": step(comp, level),
                            "kept": configmod.keeps(cfg, level, comp)} for level in LEVELS}} for comp in STEPS]


def power_level(cfg: dict, on_ac: bool | None, ppd: str | None) -> tuple[str, list[str]]:
    auto = cfg["auto"]
    why = []
    if on_ac is False:
        why.append("on battery")
        return auto["on_battery"], why
    if on_ac is None:
        why.append("power source unknown (treated as AC)")
    else:
        why.append("on AC power")
    if ppd == "power-saver" and cfg["power"].get("follow_ppd", True) and auto.get("power_saver"):
        why.append("power profile is power-saver")
        return auto["power_saver"], why
    return auto["on_ac"], why


def decide(cfg: dict, inputs: dict, pin: str | None = None) -> dict:
    """inputs: {on_ac: bool|None, ppd: str|None, games: [ {class, title, reason} ], gamemode: int}
    -> {level, power_level, mode, reasons}"""
    plevel, why = power_level(cfg, inputs.get("on_ac"), inputs.get("ppd"))
    games = inputs.get("games") or []
    if pin in LEVELS:
        return {"level": pin, "power_level": plevel, "mode": "pinned",
                "reasons": [f"pinned with `bro send {pin}` (undo: bro send auto)"] + why}
    if games:
        g = games[0]
        more = f" (+{len(games) - 1} more)" if len(games) > 1 else ""
        return {"level": cfg["auto"]["gaming"], "power_level": plevel, "mode": "auto",
                "reasons": [f"game running: {g.get('class') or '?'} — {g.get('reason')}{more}"] + why}
    hot = inputs.get("hot")
    th = cfg.get("thermal") or {}
    if hot and th.get("enabled") and LEVELS.index(th.get("step", "chill")) > LEVELS.index(plevel):
        temp = inputs.get("temp_c")
        current = f"CPU {temp:.0f} °C" if temp is not None else "CPU temperature unavailable"
        reason = (f"{current} (heat rule active: ≥ {th['hot_c']:.0f} °C for {th['hold_s']:.0f} s, "
                  f"back below {th['cool_c']:.0f} °C)")
        return {"level": th["step"], "power_level": plevel, "mode": "auto", "reasons": [reason] + why}
    return {"level": plevel, "power_level": plevel, "mode": "auto", "reasons": why}


def level_for(cfg: dict, comp: str, level: str, plevel: str) -> str:
    """Effective level for one component: `keep` in locked-in falls back to the power level,
    `keep` in chill falls back to full-send."""
    if level == "locked-in" and configmod.keeps(cfg, "locked-in", comp):
        level = plevel if plevel != "locked-in" else "full-send"
    if level == "chill" and configmod.keeps(cfg, "chill", comp):
        level = "full-send"
    return level
