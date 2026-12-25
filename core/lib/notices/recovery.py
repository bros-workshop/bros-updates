"""Recover live desktop options only. Never load a saved program or write a user's Lua."""
import json
import math
import os
from pathlib import Path
import re
import tempfile

# These namespaces hold ordinary settings. In particular never replay
# executable hooks, paths to shaders, plugin configuration or permissions.
KEY = re.compile(r"(?:general|decoration|animations|input|cursor|misc|group|dwindle|master|gestures|binds|layouts|xwayland)\.[a-zA-Z0-9_.]+")
TYPES = ("bool", "int", "float", "str", "css", "gradient", "font_weight", "vec2")


def literal(value):
    if type(value) in (int, bool) or type(value) is float and math.isfinite(value):
        return json.dumps(value)
    if isinstance(value, str) and len(value) <= 1024 and value.isprintable():
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, list) and len(value) == 2 and all(type(v) in (float, int) and math.isfinite(v) for v in value):
        return "{" + ",".join(map(str, value)) + "}"
    raise ValueError("unsupported value")


class Settings:
    def __init__(self, state, command):
        self.path = state / "desktop-settings.json"
        self.command = command
        self.names = []

    async def read(self):
        if not self.names:
            # descriptions reports defaults on Lua builds. Only use its names.
            data = await self.command("hyprctl", "descriptions", timeout=1)
            names = re.findall(r'^\s*"name": "([\w.:]+)",', data or "", re.M)
            self.names = sorted({n.replace(":", ".") for n in names if KEY.fullmatch(n.replace(":", "."))
                                 and "shader" not in n and "exec" not in n})
        if not self.names:
            return None
        result = {}
        for start in range(0, len(self.names), 60):
            names = self.names[start:start+60]
            raw = await self.command("hyprctl", "-j", "--batch", ";".join("getoption " + n for n in names), timeout=1)
            rows = (raw or "").strip().split("\n\n\n")
            if len(rows) != len(names):
                return None
            for name, row in zip(names, rows):
                try:
                    entry = json.loads(row)
                    if not isinstance(entry, dict) or entry.get("option") != name:
                        continue
                    kind = next(k for k in TYPES if k in entry)
                    literal(entry[kind])
                    result[name] = [kind, entry[kind]]
                except (ValueError, StopIteration, OverflowError):
                    continue
        return result or None

    async def update(self, errors):
        try:
            current = await self.read()
            if not current or (await self.command("hyprctl", "-j", "configerrors")) != errors:
                return False  # another reload won the race
            if not any(json.loads(errors)):  # without a mistake: one empty line
                self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                with tempfile.NamedTemporaryFile(mode="w", dir=self.path.parent, delete=False) as f:
                    try:
                        json.dump(current, f)
                        f.flush()
                        os.replace(f.name, self.path)
                    finally:
                        Path(f.name).unlink(missing_ok=True)
                return False
            old = json.loads(self.path.read_text())
            if not isinstance(old, dict) or old.keys() != current.keys():
                return False
            delta = []
            for name, pair in current.items():
                kind, value = old[name]
                if kind != pair[0] or type(value) is not type(pair[1]):
                    return False
                if pair != old[name]:
                    if kind == "int" and (".col." in name or name.endswith("_color")):
                        value = f"0x{value & 0xffffffff:08x}"
                    delta.append(f'["{name}"]={literal(value)}')
            if not delta:
                return False
            code = 'hl.config({' + ','.join(delta) + '})'
            answer = await self.command("hyprctl", "eval", code, timeout=1)
            return (answer or "").strip() == "ok" and await self.read() == old
        except (OSError, ValueError, TypeError, KeyError, OverflowError):
            return False
