#!/usr/bin/env python3
"""Make the two shaders of Studio\x27s Low HP page out of the desktop shell\x27s own (low_battery_program.cpp).

    low-hp-shader.py [--check]

The page draws the edges with the code that draws the real ones. Only what Qt wants said differently changes. Run this
after an edit of the shell\x27s shader; --check fails when the page is behind. Needs `qsb` (qt6-shadertools)."""
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SHELL = ROOT / "qoopa/src/shell/render/programs/low_battery_program.cpp"
OUT = ROOT / "core/customize/low-hp"


def build(name):
    code = re.search(r"constexpr char k%sSource\[\] = R\"\((.*?)\)\";" % name, SHELL.read_text(), re.S)[1]
    uniforms = re.findall(r"^uniform (\w+) (\w+);.*\n", code, re.M)
    body = re.sub(r"^(uniform|varying|precision) .*\n", "", code, flags=re.M).replace("gl_FragColor", "fragColor")
    body = body.replace("* u_opacity;", "* qt_Opacity;").replace("v_local", "(qt_TexCoord0 * u_size)")
    lines = "".join(f"    {kind} {called};\n" for kind, called in uniforms if called != "u_opacity")
    return f"""#version 440
// Made by core/tools/low-hp-shader.py from the desktop shell\x27s own shader. Edit that one.
layout(location = 0) in vec2 qt_TexCoord0;
layout(location = 0) out vec4 fragColor;
layout(std140, binding = 0) uniform buf {{
    mat4 qt_Matrix;
    float qt_Opacity;
    vec2 u_size;
{lines}}};
{re.sub(chr(10) + "{3,}", chr(10) * 2, body).strip()}
"""


if __name__ == "__main__":
    for name in ("Wear", "Light"):
        made, out = build(name), OUT / f"{name.lower()}.frag"
        if "--check" in sys.argv:
            if out.read_text() != made:
                sys.exit(f"{out.name} is behind the shell: run core/tools/low-hp-shader.py")
            continue
        out.write_text(made)
        subprocess.run(["/usr/lib/qt6/bin/qsb", "--glsl", "100 es,120,150,300 es", "-O", "-o", f"{out}.qsb", str(out)], check=True)
