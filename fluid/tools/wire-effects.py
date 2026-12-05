#!/usr/bin/env python3
"""Wire the manifest-driven effects into Studio's page and the lingo catalog (idempotent).

  python3 -I fluid/tools/wire-effects.py        # then: lingo/tools/compile-settings.py, bro lingo gen routes,
                                                #       lingo/tools/compile-rescue.py

- fluid/customize/mouse.json: each effect's tile and sections from fluid/patches/<effect>-studio.json.
- lingo/catalog/fluid.toml: the KEY/WHAT value lists and the generated block of [[setting]] rows and sentences
  after the marker line, from fluid/effects/<effect>.toml (settings, choices, presets).
Hackerman's entries are hand-written above the marker and are left alone.
"""
import json
import re
import tomllib
from pathlib import Path

FLUID = Path(__file__).resolve().parent.parent
REPO = FLUID.parent
EFFECTS = (("dryice", "fog"), ("hellfire", "fire"), ("adhd", "sun"), ("zalgo", "glitch"))
MARK = "# ---- Dry Ice and Hellfire (generated"


def q(value):
    return json.dumps(value, ensure_ascii=False)


def page():
    path = FLUID / "customize" / "mouse.json"
    raw = path.read_text()
    data = json.loads(raw)
    effect = data["sections"][0]["options"][0]
    names = [name for name, _ in EFFECTS]
    effect["choices"] = [c for c in effect["choices"] if c["value"] not in names]
    sections = [s for s in data["sections"] if not any(s.get("title", "").lower().replace(" ", "").startswith(n) for n in names)]
    for name in names:
        snippet = json.loads((FLUID / "patches" / f"{name}-studio.json").read_text())
        effect["choices"].insert(len(effect["choices"]) - 1, snippet["effect_choice"])
        sections += snippet.get("sections") or [snippet["section"]]
    data["sections"] = sections
    text = json.dumps(data, indent=2 if raw.startswith('{\n  "') else 1, ensure_ascii=False) + "\n"
    path.write_text(text.replace(" (needs `bro mouse set preset NAME`, see fluid/REQUESTS.md)", ""))


def catalog():
    path = REPO / "lingo" / "catalog" / "fluid.toml"
    text = path.read_text()
    if MARK in text:
        text = text[:text.index(MARK)].rstrip("\n") + "\n"
    args, settings, phrases = [], [], []
    for name, noun in EFFECTS:
        manifest = tomllib.loads((FLUID / "effects" / f"{name}.toml").read_text())
        title = manifest["title"]
        for param in manifest["param"]:
            if param.get("hidden") or param["type"] not in ("num", "choice"):
                continue
            key = f"{name}.{param['name']}"
            label = param.get("label", param["name"])
            low = label.lower()
            help_text = param.get("help", label)
            args.append([key, help_text])
            row = f'[[setting]]\nkey = "mouse.{key}"\ncommand = "mouse set {key}"\nsummary = {q(title + ": " + help_text)}\n'
            if param["type"] == "num":
                row += f'schema = {{ type = "number", minimum = {param["min"]}, maximum = {param["max"]}, default = {param["default"]} }}\n'
                phrases.append(([f"more {low} on the {noun}", f"turn up the {noun}'s {low}", f"raise the {title.lower()} {low}"], f"mouse set {key} more"))
                phrases.append(([f"less {low} on the {noun}", f"turn down the {noun}'s {low}", f"lower the {title.lower()} {low}"], f"mouse set {key} less"))
            else:
                values = [c if isinstance(c, str) else c[0] if isinstance(c, list) else c.get("value", c.get("name")) for c in param.get("choices", [])]
                row += f"values = {q(values)}\n"
                for value in values:
                    phrases.append(([f"set the {noun}'s {low} to {value}", f"{title.lower()} {low} {value}"], f"mouse set {key} {value}"))
            settings.append(row)
        presets = [p["name"] for p in manifest.get("preset", [])]
        if presets:
            settings.append(f'[[setting]]\nkey = "mouse.{name}.preset"\ncommand = "mouse set {name}.preset"\n'
                            f'summary = "{title}: a named starting point that sets every slider in one go"\nvalues = {q(presets)}\n')
            for preset in presets:
                phrases.append(([f"{title.lower()} preset {preset}", f"use the {preset} {noun}", f"give me the {preset} {noun}"], f"mouse set {name}.preset {preset}"))
    extra = ", ".join(q(a) for a in args)
    names = "|".join(name for name, _ in EFFECTS)
    text = re.sub(r'(\["hackerman\.glyphs", "Glyphs"\])(?:, \["(?:' + names + r')\.[^"]*", "(?:[^"\\]|\\.)*"\])*', lambda m: m.group(1) + ", " + extra, text)
    block = MARK + " by fluid/tools/wire-effects.py from fluid/effects/*.toml; edit there)\n" + "\n".join(settings) + "\n"
    block += ('[[phrase]]\nsay = ["dry ice mode", "make the mouse smoke", "fog from the mouse", "make the mouse foggy"]\n'
              'run = "mouse set effect dryice"\ntheme = "the look"\n\n'
              '[[phrase]]\nsay = ["hellfire mode", "set the mouse on fire", "light the mouse on fire", "burn the pointer"]\n'
              'run = "mouse set effect hellfire"\ntheme = "the look"\n\n'
              '[[phrase]]\nsay = ["adhd mode", "put a sunset on the mouse", "make the mouse a sunset", "give the mouse a sun"]\n'
              'run = "mouse set effect adhd"\ntheme = "the look"\n\n'
              '[[phrase]]\nsay = ["zalgo mode", "glitch the mouse", "make the mouse glitch", "break the screen around the mouse"]\n'
              'run = "mouse set effect zalgo"\ntheme = "the look"\n\n')
    for say, run in phrases:
        block += f'[[phrase]]\nsay = {q(say)}\nrun = "{run}"\ntheme = "the look"\n\n'
    path.write_text(text.rstrip("\n") + "\n\n" + block)
    print(f"{len(settings)} settings, {len(phrases)} sentences")


if __name__ == "__main__":
    page()
    catalog()
