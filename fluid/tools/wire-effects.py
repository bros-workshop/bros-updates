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
EFFECTS = (("dryice", "fog"), ("hellfire", "fire"), ("adhd", "sun"), ("zalgo", "glitch"), ("fairydust", "fairy dust"),
           ("blackhole", "black hole"))
MARK = "# ---- Dry Ice and Hellfire (generated"


def q(value):
    return json.dumps(value, ensure_ascii=False)


def page():
    path = FLUID / "customize" / "mouse.json"
    raw = path.read_text()
    data = json.loads(raw)
    effect = data["sections"][0]["options"][0]
    choices, sections = effect["choices"], data["sections"]
    for name, _ in EFFECTS:
        snippet = json.loads((FLUID / "patches" / f"{name}-studio.json").read_text())
        # Preserve the position of every hand-maintained effect, including Sakura.
        for i, choice in enumerate(choices):
            if choice["value"] == name:
                choices[i] = snippet["effect_choice"]
                break
        else:
            choices.insert(len(choices) - 1, snippet["effect_choice"])

        def belongs(section):
            return any(o.get("key", "").startswith(name + ".") for o in section["options"])

        slot = next((i for i, s in enumerate(sections) if belongs(s)), len(sections))
        sections[:] = [s for s in sections if not belongs(s)]
        sections[slot:slot] = snippet.get("sections") or [snippet["section"]]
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
                row += f'schema = {{ type = "string", default = {q(param["default"])} }}\n'
                for value in values:
                    say = [f"set the {noun}'s {low} to {value}", f"{title.lower()} {low} {value}"]
                    if name == "adhd" and param["name"] == "cap":
                        say.append(f"adhd cap {value}")  # earlier name for Top half
                    phrases.append((say, f"mouse set {key} {value}"))
            settings.append(row)
        presets = [p["name"] for p in manifest.get("preset", [])]
        if presets:
            default = next((p["name"] for p in manifest["preset"] if p.get("pick")), presets[0])
            args.append([f"{name}.preset", f"Choose a starting point for all {title} settings."])
            settings.append(f'[[setting]]\nkey = "mouse.{name}.preset"\ncommand = "mouse set {name}.preset"\n'
                            f'summary = "{title}: a named starting point that sets every slider in one go"\nvalues = {q(presets)}\n'
                            f'schema = {{ type = "string", default = {q(default)} }}\n')
            for p in manifest["preset"]:
                preset = p["name"]
                say = [f"{title.lower()} preset {preset}", f"use the {preset} {noun}", f"give me the {preset} {noun}"]
                label = p.get("label", preset).lower()
                if label != preset:
                    say = [f"{title.lower()} preset {label}", f"use the {label} {noun}", f"give me the {label} {noun}"] + say
                phrases.append((say, f"mouse set {name}.preset {preset}"))
    # Replace generated entries where they are, even if another effect follows Hackerman.
    names = "|".join(name for name, _ in EFFECTS)
    generated = re.compile(r', \["(?:' + names + r')\.[^"]+", "(?:[^"\\]|\\.)*"\]')
    fresh = "".join(", " + q(a) for a in args)

    def replace_values(match):
        old = match.group(0)
        start = generated.search(old)
        if not start:
            raise ValueError("cannot find the generated mouse arguments")
        return old[:start.start()] + fresh + generated.sub("", old[start.start():])

    text, count = re.subn(r'^args = \[\{ name = "(?:WHAT|KEY)".*"hackerman\.glyphs".*$', replace_values, text, flags=re.M)
    if count != 2:
        raise ValueError("expected mouse get and set argument lists")
    block = MARK + " by fluid/tools/wire-effects.py from fluid/effects/*.toml; edit there)\n" + "\n".join(settings) + "\n"
    block += ('[[phrase]]\nsay = ["dry ice mode", "make the mouse smoke", "fog from the mouse", "make the mouse foggy"]\n'
              'run = "mouse set effect dryice"\ntheme = "the look"\n\n'
              '[[phrase]]\nsay = ["hellfire mode", "set the mouse on fire", "light the mouse on fire", "burn the pointer"]\n'
              'run = "mouse set effect hellfire"\ntheme = "the look"\n\n'
              '[[phrase]]\nsay = ["adhd mode", "put a sunset on the mouse", "make the mouse a sunset", "give the mouse a sun"]\n'
              'run = "mouse set effect adhd"\ntheme = "the look"\n\n'
              '[[phrase]]\nsay = ["zalgo mode", "glitch the mouse", "make the mouse glitch", "break the screen around the mouse"]\n'
              'run = "mouse set effect zalgo"\ntheme = "the look"\n\n'
              '[[phrase]]\nsay = ["fairy dust mode", "gold dust on the mouse", "sprinkle fairy dust from the mouse", "make the pointer shed gold powder"]\n'
              'run = "mouse set effect fairydust"\ntheme = "the look"\n\n'
              '[[phrase]]\nsay = ["black hole mode", "put a black hole on the mouse", "bend the screen around the mouse", "give the mouse gravity"]\n'
              'run = "mouse set effect blackhole"\ntheme = "the look"\n\n'
              '[[phrase]]\nsay = ["keep the black hole off my windows", "black hole on the desktop only", "no black hole over windows"]\n'
              'run = "mouse set blackhole.windows off"\ntheme = "the look"\n\n'
              '[[phrase]]\nsay = ["let the black hole over my windows", "black hole over windows", "bring the black hole over my windows"]\n'
              'run = "mouse set blackhole.windows on"\ntheme = "the look"\n\n'
              '[[phrase]]\nsay = ["make the black hole bigger", "bigger black hole", "a larger black hole"]\n'
              'run = "mouse set blackhole.size more"\ntheme = "the look"\n\n'
              '[[phrase]]\nsay = ["make the black hole smaller", "smaller black hole", "a tiny black hole"]\n'
              'run = "mouse set blackhole.size less"\ntheme = "the look"\n\n'
              '[[phrase]]\nsay = ["no gravity on the black hole", "take the gravity out of the black hole", "stop the black hole bending things"]\n'
              'run = "mouse set blackhole.gravity 0"\ntheme = "the look"\n\n'
              '[[phrase]]\nsay = ["turn off the black hole", "no black hole", "take the black hole off my mouse"]\n'
              'run = "mouse set effect none"\ntheme = "the look"\n\n')
    for say, run in phrases:
        block += f'[[phrase]]\nsay = {q(say)}\nrun = "{run}"\ntheme = "the look"\n\n'
    path.write_text(text.rstrip("\n") + "\n\n" + block.rstrip("\n") + "\n")
    print(f"{len(settings)} settings, {len(phrases)} sentences")


if __name__ == "__main__":
    page()
    catalog()
