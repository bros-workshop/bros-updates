"""Build the arcade's self-contained GLES head shader and Studio lookup tables."""
import json
from pathlib import Path
import runpy
import sys

root = Path(__file__).resolve().parents[2] / "bruddy/src/figure"
heads = runpy.run_path(str(root / "heads/__init__.py"))
materials = heads["MATERIALS"]
if sys.argv[1] == "shader":
    source = runpy.run_path(str(root / "source.py"))["shader"]().decode()
    version, body = source.split("\n", 1)
    assert version.startswith("#version")
    print('static const char *FS_HEAD = GLSL_HEAD "#define HEAD_ONLY 1\\n"')
    for line in body.splitlines():
        print(json.dumps(line + "\n"))
    print(";")
else:
    for name, choices in (("pet_styles", {k: k for k in materials}), ("deck_styles", heads["DECK_HEADS"])):
        print("static const struct PetStyle " + name + "[] = {")
        for key, value in choices.items():
            print(f"    {{{json.dumps(key)}, {materials[value].style}}},")
        print("    {NULL, 0}};")
    print(f'#define HOUSE_FIRE {materials["fire"].style}')
