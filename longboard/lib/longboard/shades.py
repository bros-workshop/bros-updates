"""What a Deck's colors come to on the bar, in BrOS's windows and on notices, for Studio's DeckStage.qml.

`bro wallpaper choices shades` reads lines. Each is what is being looked at, {"KEY": VALUE, ...}, and each answer has the
colors of the Deck in use with that on top, one for every share of the pictures in customize/plates. Nothing is saved.
"""
import json
import sys

from . import colors, env, noctalia

sys.path.append(str(env.ROOT / "lingo/lib"))
from lingo import brot, term

ROLES = ("secondary", "surface", "on_surface", "surface_container", "on_surface_variant", "outline_variant")
NIGHT = "#111329"       # what a glass pill is filled with under light text (topshelf/plugin/lib/core.luau, glassFill)
STOPS = 7


def stops(rainbow: list) -> dict:
    """The Deck's rainbow at the seven places the pictures know."""
    found = [colors.parse(c)[:3] for c in rainbow] or [colors.parse("#ffffff")[:3]]
    out = {}
    for i in range(STOPS):
        at = i * (len(found) - 1) / (STOPS - 1)
        low = min(int(at), max(0, len(found) - 2))
        a, b = found[low], found[min(low + 1, len(found) - 1)]
        out[f"rainbow{i}"] = colors.fmt(*(x + (y - x) * (at - low) for x, y in zip(a, b)))
    return out


def source(deck: dict) -> tuple[str, str]:
    """-> where the shell's colors come from, and the name of the set."""
    chosen = deck.get("noctalia") or {}
    where = chosen.get("palette", "wallpaper")
    if where == "keep":
        ok, said = noctalia.msg("color-scheme-get", timeout=2.0)
        where, _, name = said.strip().partition(" ") if ok else ("wallpaper", "", "")
        return where, name.strip()
    return where, {"wallpaper": chosen.get("wallpaper_scheme", "m3-tonal-spot"),
                   "builtin": chosen.get("builtin", "Noctalia")}.get(where, "")


def shell(deck: dict, where: str, name: str) -> dict:
    """-> {"dark": roles, "light": roles}. One set of colors serves both when there is no light one."""
    if where == "builtin":
        table = json.loads((env.LONGBOARD_DIR / "customize/plates/builtin.json").read_text())
        return table.get(name) or table["Noctalia"]
    if where == "wallpaper":
        found = {mode: noctalia.picture_colors(deck.get("wallpaper") or "", name, mode) for mode in ("dark", "light")}
        if all(found.values()):
            return found
    if where == "custom" and name != noctalia.palette_name(deck):
        try:
            saved = json.loads((env.noctalia_config_dir() / "palettes" / (name + ".json")).read_text())
            return {"dark": saved["dark"], "light": saved.get("light") or saved["dark"]}
        except (OSError, ValueError, KeyError):
            pass
    own = noctalia.palette_json(deck)["dark"]
    return {"dark": own, "light": own}


def look(deck: dict) -> dict:
    palette = {k: colors.strip_alpha(v) if isinstance(v, str) else v for k, v in deck["palette"].items()}
    accents = {k: palette[k] for k in ("accent", "accent2", "good", "warn", "bad")} | stops(palette["rainbow"])
    where, name = source(deck)
    bar = {}
    for mode, roles in shell(deck, where, name).items():
        # Dark text means a light bar, and light glass on it.
        r, g, b, _ = colors.parse(roles["on_surface"])
        dark = 0.299 * r + 0.587 * g + 0.114 * b < 128 / 255
        bar[mode] = accents | {k: roles[k] for k in ROLES} | {
            "glass": roles.get("surface_container_high") or roles["surface_container"] if dark else NIGHT}
    mode = (deck.get("noctalia") or {}).get("mode", "dark")
    if mode == "keep":
        ok, said = noctalia.msg("theme-mode-get", timeout=2.0)
        mode = "light" if ok and said.strip() == "light" else "dark"
    basic = accents | {k: palette[k] for k in ("bg", "surface", "fg", "muted")}
    return {"bar": bar, "windows": basic, "mode": mode, "source": where, "same": bar["dark"] == bar["light"],
            "picture": deck.get("wallpaper") or "", "title": deck.get("title") or "",
            # what the terminal makes of the Deck where it names no color itself
            "terminal": brot.ansi16(term.load_palette(), {})}


def main() -> int:
    for line in sys.stdin:
        try:
            deck = json.loads(env.deck_file().read_text())
            for key, value in json.loads(line).items():
                *way, last = key.split(".")
                at = deck
                for step in way:
                    at = at.setdefault(step, {})
                at[last] = value
            answer = look(deck)
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
            answer = {"error": str(error)}
        print(json.dumps(answer), flush=True)
    return 0
