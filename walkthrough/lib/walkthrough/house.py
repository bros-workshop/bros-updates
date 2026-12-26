"""Show Me Around: what the house tour knows and the state of its practice panels.

The panels (Studio, Toggles, Hardware, Mixer) are drawn by the overlay from `House.view()`. Nothing here starts a
program, writes a setting or talks to the sound server: trying on a Deck recolors the tour itself, and the headset
is a word in a list. The one real thing is Kickflip, which the director does (going to a workspace and back)."""
from __future__ import annotations

import json
import re

from . import env, hypr

# what the tour teaches -> the action's stable name in the shortcut registry (hypr/config/shortcuts.lua)
ACTIONS = {"next": "workspace.next", "previous": "workspace.previous", "studio": "studio.open",
           "toggles": "toggles.open", "hardware": "hardware.open", "browser": "apps.browser", "files": "apps.files",
           "wordcraft": "apps.wordcraft", "calculator": "apps.calculator", "overlay": "shortcuts.overlay"}
SUPER_SIDE = [("studio", "Studio"), ("toggles", "Toggles"), ("hardware", "Hardware")]
ALT_SIDE = [("browser", "Browser"), ("files", "Files"), ("wordcraft", "WordCraft"), ("calculator", "Calculator")]
TRY_ON = ["vaporwave", "hackerman", "hyperborea", "gamergirl"]     # no glitch decks: those are opt-in
DEVICES = [{"kind": "mouse", "name": "Travel mouse", "state": "Mouse · Detected"},
           {"kind": "input", "name": "Built-in microphone", "state": "Default input · Muted · 55%"},
           {"kind": "output", "name": "Speakers", "state": "Default output · 40%"},
           {"kind": "headset", "name": "Practice headset", "state": "Audio output · USB", "recent": True}]
OUTPUTS = [{"id": "speakers", "name": "Speakers"}, {"id": "headset", "name": "Practice headset"}]
MODS = {"SUPER": "Super", "CONTROL": "Ctrl", "CTRL": "Ctrl", "ALT": "Alt", "SHIFT": "Shift"}
NAMED = {"left": "Left", "right": "Right", "up": "Up", "down": "Down", "slash": "/", "return": "Enter",
         "space": "Space", "tab": "Tab", "comma": ",", "period": "."}


# ---------------------------------------------------------------- keys
def split(chord: str) -> tuple[frozenset, str]:
    parts = [p.strip() for p in (chord or "").split("+") if p.strip()]
    mods = frozenset(MODS[p.upper()] for p in parts if p.upper() in MODS)
    rest = [p for p in parts if p.upper() not in MODS]
    return mods, (rest[0].lower() if len(rest) == 1 else "")


def pressable(chord: str) -> bool:
    """A chord the overlay can recognize by name on any layout we promise (letters, F-keys, a few named keys)."""
    mods, key = split(chord)
    return bool(mods and re.fullmatch(r"[a-z]|f\d{1,2}", key) or mods and key in NAMED)


def pretty(chord: str) -> str:
    mods, key = split(chord)
    if not key:
        return ""
    return "+".join([m for m in ("Super", "Ctrl", "Alt", "Shift") if m in mods] + [NAMED.get(key, key.upper())])


def shipped_keys() -> dict:
    """The map a new BrOS starts on: the classic map with every edition's changes applied."""
    out = {}
    classic = env.read_json(env.ROOT / "hypr/config/shortcut-classic.json", {}) or {}
    for row in classic.get("slots", []):
        if isinstance(row, dict) and row.get("slot"):
            out[row["slot"]] = row.get("chord") or ""
    editions = env.read_json(env.ROOT / "hypr/config/shortcut-editions.json", {}) or {}
    for ed in sorted(editions.get("editions", []), key=lambda e: e.get("edition", 0)):
        for ch in ed.get("changes", []):
            out[ch["slot"]] = ch.get("to") or ""
    return out


def live_keys() -> dict:
    """This person's own keys, from the registry in the running session. {} when it can't say."""
    rc, out = hypr._hyprctl("repl", "return HyprShortcuts and HyprShortcuts.dump() or ''")
    try:
        rows = json.loads(out)["binds"] if rc == 0 else []
        return {r["slot"]: r["effective"] if r.get("live") and not r.get("disabled") else ""
                for r in rows if isinstance(r, dict) and r.get("slot") and isinstance(r.get("effective"), str)}
    except (ValueError, KeyError, TypeError):
        return {}


def keys() -> dict:
    # in a session that can't tell us its keys, teach none rather than guess
    table = live_keys() if env.live_allowed() else shipped_keys()
    return {name: table.get(slot, "") for name, slot in ACTIONS.items()}


def spaces() -> tuple[list[int], int]:
    """The workspaces on the focused monitor, and the one showing."""
    mons = hypr.query("monitors") or []
    mon = next((m for m in mons if m.get("focused")), mons[0] if mons else {})
    ids = sorted(w["id"] for w in hypr.query("workspaces") or []
                 if w.get("monitor") == mon.get("name") and w.get("id", 0) > 0)
    return ids, (mon.get("activeWorkspace") or {}).get("id", 0)


def facts(table: dict | None = None, sides: int | None = None) -> dict:
    """{key_studio} = the key as people say it, "" if there is none. {ask_studio} = what the turn asks for."""
    table = keys() if table is None else table
    if sides is None:
        sides = len(spaces()[0]) if env.live_allowed() else 3
    f = {}
    for name in ACTIONS:
        f["key_" + name] = pretty(table.get(name, ""))
        if name == "overlay" and f["key_" + name] == "Super+/":
            f["key_" + name] = "Super+?"
        f["ask_" + name] = "press " + (f["key_" + name] if pressable(table.get(name, "")) else "Enter")
    f["spaces"] = str(sides) if sides > 1 else ""
    # the rule is only taught to someone it is true for
    f["two_hands"] = "yes" if (all(split(table.get(n, ""))[0] >= {"Super"} for n, _ in SUPER_SIDE)
                               and all(split(table.get(n, ""))[0] == {"Alt"} for n, _ in ALT_SIDE)
                               and pressable(table.get("files", "")) and f["key_overlay"]) else ""
    f["overlay_line"] = f" {f['key_overlay']} shows every one." if f["key_overlay"] else ""
    return f


# ---------------------------------------------------------------- decks
def decks() -> list[dict]:
    """Yours first, then a few to try on: name, colors and picture only."""
    mine = env.read_json(env.deck_file(), {}) or {}
    # Only bundled art goes on the practice stage, never a personal wallpaper.
    did = mine.get("name")
    if did not in (*TRY_ON, "golden-era", "hellfire", "business", "totality", "abracadabro", "moonshine", "zalgo"):
        did = "golden-era"
    pic = env.ROOT / "longboard/decks" / did / "wallpaper.jpg"
    own = {"id": did, "name": mine.get("title") or "Your Deck", "palette": None, "picture": str(pic)}
    out = [own]
    for did in TRY_ON:
        d = env.read_json(env.ROOT / "longboard/decks" / did / "deck.json", None)
        pal = (d or {}).get("palette")
        if not pal or did == mine.get("name") or d.get("title") == mine.get("title"):
            continue
        pic = env.ROOT / "longboard/decks" / did / (d.get("wallpaper") or "wallpaper.jpg")
        out.append({"id": did, "name": d.get("title") or did, "picture": str(pic) if pic.is_file() else "",
                    "palette": {k: v for k, v in pal.items() if isinstance(v, (str, list))}})
    return out


class House:
    """The practice panels. Every beat sets the whole scene again, so going back never leaves a half-done one."""

    def __init__(self, table: dict | None = None):
        self.table = keys() if table is None else table
        self.decks = decks()
        self.ids, self.at = [], 0
        # Toggles has no card for a part that isn't on this PC, so the practice one hasn't either.
        self.missing = [name for name in ("highfive", "peek") if not (env.data_home() / f"hyprbro/customize/{name}.json").is_file()]
        self.enter_only = False     # the shortcuts can't be held here, so no turn asks for one
        self.set({})

    def set(self, b: dict) -> None:
        self.panel = b.get("panel", "")
        self.plugged = bool(b.get("plugged"))
        self.devices = [d for d in DEVICES if self.plugged or d["kind"] != "headset"]
        self.ask = b.get("press", "")
        self.pick = b.get("pick", "")
        self.sel = 0
        self.out = "speakers"
        self.lit = ""
        self.moved = False

    def chord(self) -> str:
        if self.enter_only and not self.ask.startswith("workspace."):
            return ""
        name = next((n for n, slot in ACTIONS.items() if slot == self.ask), "")
        return self.table.get(name, "")

    def rows(self) -> list:
        return {"deck": self.decks, "headset": self.devices, "output": OUTPUTS}.get(self.pick, [])

    def target(self) -> int:
        if self.pick == "headset":
            return next(i for i, d in enumerate(self.devices) if d["kind"] == "headset")
        return 1 if self.pick == "output" else min(2, len(self.decks) - 1)

    def move(self, step: int) -> None:
        if self.rows():
            self.sel = max(0, min(len(self.rows()) - 1, self.sel + step))
            self.moved = True

    def point(self, i: int) -> None:
        if self.rows():
            self.sel = max(0, min(len(self.rows()) - 1, i))
            self.moved = True

    def heard(self, chord: str) -> bool:
        want = self.chord()
        return bool(want) and pressable(want) and split(chord) == split(want)

    def accepts(self) -> bool:
        """Enter on the row under the cursor finishes the turn."""
        return self.moved if self.pick == "deck" else self.sel == self.target()

    def finish(self, b: dict) -> None:
        """The scene after the turn, whoever did it."""
        self.lit = b.get("lights", "")
        if self.pick == "output":
            self.out, self.sel = "headset", 1
        elif self.pick == "deck":
            self.sel = 0                      # your own Deck goes back on
        self.panel = b.get("opens") or self.panel
        self.ask = ""

    def view(self) -> dict:
        chord = self.chord()
        trying = self.decks[self.sel] if self.pick == "deck" else self.decks[0]
        caps = (pretty(chord).split("+") if pressable(chord) else ["Enter"]) if self.ask else []
        return {"panel": self.panel, "sel": self.sel, "out": self.out, "lit": self.lit, "asked": self.ask, "plugged": self.plugged, "missing": self.missing,
                "pick": self.pick, "ids": self.ids, "at": self.at, "palette": trying["palette"],
                "caps": caps if not self.panel else [], "devices": self.devices, "outputs": OUTPUTS,
                "decks": [{"name": d["name"], "picture": d["picture"],
                           "colors": ((d["palette"] or env.palette()).get("rainbow") or [])[:5]} for d in self.decks],
                "left": [{"name": t, "key": pretty(self.table.get(n, "")), "slot": ACTIONS[n]} for n, t in SUPER_SIDE],
                "right": [{"name": t, "key": pretty(self.table.get(n, "")), "slot": ACTIONS[n]} for n, t in ALT_SIDE]}
