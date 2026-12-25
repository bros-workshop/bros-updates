#!/usr/bin/env python3
"""Make the shader of Studio's Wallpapers page out of the shell's own (qoopa/src/shell/render/programs).

    wallpaper-shader.py [--check]

The page plays the shell's twelve transitions and six picture fits with the shell's code. Only what Qt wants said
differently changes: one uniform block, and one program that picks the transition by its number. Run this after an edit
of either source; --check fails when the page is behind. Needs `qsb` (qt6-shadertools)."""
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SHELL = ROOT / "qoopa/src/shell/render/programs"
OUT = ROOT / "longboard/customize/wallpaper.frag"
# The order of `effects` in WallpaperStage.qml.
EFFECTS = "fade wipe disc stripes zoom honeycomb vortex pixel diamond golden melt crt".split()


def swap(text, old, new):
    if text.count(old) != 1:
        sys.exit(f"wallpaper-shader: the shell's shader no longer has exactly one: {old}")
    return text.replace(old, new)


def build():
    code = (SHELL / "wallpaper_program.cpp").read_text()
    parts = dict(re.findall(r'constexpr char k(\w+)\[\] = R"\((.*?)\)";', code, re.S))
    sampling = re.search(r'kSamplingSource = R"\((.*?)\)";', (SHELL / "wallpaper_sampling_glsl.h").read_text(), re.S)[1]
    # A Qt texture does not repeat by itself, and fract() alone picks the smallest copy of the picture at each seam.
    suffix = swap(parts["CommonSuffix"], "return texture2D(tex, transformedUV);\n    }\n\n    if (wallpaperUVOutside",
                  "return textureGrad(tex, fract(transformedUV), dFdx(transformedUV), dFdy(transformedUV));\n    }\n\n    if (wallpaperUVOutside")
    body = parts["CommonPrefix"] + sampling + suffix
    for name in EFFECTS:
        body += swap(parts[name.capitalize() + "Fragment"], "void main()", f"void {name}()")
    uniforms = dict(reversed(m) for m in re.findall(r"^uniform (float|vec2|vec4) (\w+);\n", body, re.M))
    body = re.sub(r"^(uniform|varying|precision) .*;\n", "", body, flags=re.M)
    body = body.replace("texture2D(", "texture(").replace("gl_FragColor", "color").replace("v_texcoord", "qt_TexCoord0")
    cases = "".join(f"    {'else ' if i else ''}if (effect < {i}.5) {name}();\n" for i, name in enumerate(EFFECTS))
    return f"""#version 440
// Made by longboard/tools/wallpaper-shader.py from the shell's own wallpaper shader. Edit that one.
layout(location = 0) in vec2 qt_TexCoord0;
layout(location = 0) out vec4 fragColor;
layout(binding = 1) uniform sampler2D u_source1;
layout(binding = 2) uniform sampler2D u_source2;
layout(std140, binding = 0) uniform buf {{
    mat4 qt_Matrix;
    float qt_Opacity;
    float effect;
{"".join(f"    {kind} {name};" + chr(10) for name, kind in uniforms.items())}}};
vec4 color;
{re.sub(chr(10) + "{3,}", chr(10) * 2, body)}
void main() {{
{cases}    fragColor = color * qt_Opacity;
}}
"""


if __name__ == "__main__":
    made = build()
    if "--check" in sys.argv:
        sys.exit(0 if OUT.read_text() == made else f"{OUT.name} is behind the shell: run longboard/tools/wallpaper-shader.py")
    OUT.write_text(made)
    subprocess.run(["/usr/lib/qt6/bin/qsb", "--glsl", "100 es,120,150,300 es", "-O", "-o", f"{OUT}.qsb", str(OUT)], check=True)
