#!/usr/bin/env python3
"""Make the shader of Studio's Boot page out of the desktop entrance's own (entrance/hyprbro-entrance.c).

    entrance-shader.py [--check]

The page plays the reveal with the entrance's code. Only what Qt wants said differently changes: one uniform block, a
color by its number, and where a pixel is. Run this after an edit of the entrance or of Bouncer's scanlines; --check fails
when the page is behind. Needs `qsb` (qt6-shadertools)."""
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "dropin/customize/entrance.frag"
# What the entrance never changes comes from its own table of defaults.
FIXED = {"ring_r": "ring_r", "ring_w": "ring_w", "glow_sigma": "glow_sigma", "bloom_sigma": "bloom_sigma",
         "key_bloom": "key_bloom", "u_glow": "glow_col"}


def build():
    code = (ROOT / "dropin/entrance/hyprbro-entrance.c").read_text()

    def swap(text, old, new):
        if text.count(old) != 1:
            sys.exit(f"entrance-shader: the entrance no longer has exactly one: {old}")
        return text.replace(old, new)

    source = re.search(r"static const char \*fs_src =\n(.*?);\n\nstatic GLuint prog", code, re.S)[1]
    body = "".join(part.replace("\\n", "\n") for part in re.findall(r'^\s*"(.*)"$', source, re.M))
    uniforms = {name.strip().split("[")[0]: kind for kind, names in re.findall(r"uniform (\w+) ([^;]+);", body) for name in names.split(",")}
    body = re.sub(r"uniform [^;]+; ?|out vec4 frag;\n", "", body)
    body = swap(body, "vec2 px = gl_FragCoord.xy; px.y = res.y - px.y;", "vec2 px = qt_TexCoord0 * res;")
    body = swap(body, "mix(stops[i], stops[(i + 1) % nstops], f)", "mix(stop(i), stop((i + 1) % nstops), f)")
    fixed = ""
    for name, field in FIXED.items():
        value = re.search(rf"\.{field} = (\{{[^}}]*\}}|[\d.]+f)", code)[1]
        if value.startswith("{"):
            value = "vec3(" + re.sub(r"0x(\w\w) / 255\.f", lambda m: f"{int(m[1], 16)}. / 255.", value.strip("{}")) + ")"
        fixed += f"const {uniforms.pop(name)} {name} = {value.removesuffix('f')};\n"
    uniforms.pop("stops"), uniforms.pop("wm")
    block = "".join(f"    {kind} {name};\n" for name, kind in uniforms.items()) + "".join(f"    vec3 stop{i};\n" for i in range(8))
    lines = (ROOT / "bouncer/shaders/scanlines.glsl").read_text()
    lines = lines[lines.index("float hb_scanline"):]
    pick = "".join(f"i == {i} ? stop{i} : " for i in range(7)) + "stop7"
    return f"""#version 440
// Made by dropin/tools/entrance-shader.py from the desktop entrance's own shader. Edit that one.
layout(location = 0) in vec2 qt_TexCoord0;
layout(location = 0) out vec4 fragColor;
layout(binding = 1) uniform sampler2D wm;
layout(std140, binding = 0) uniform buf {{
    mat4 qt_Matrix;
    float qt_Opacity;
{block}}};
{fixed}vec4 frag;
vec3 stop(int i) {{ return {pick}; }}
{lines}
{swap(body, "void main() {", "void reveal() {").rstrip()}
void main() {{
    reveal();
    fragColor = frag * qt_Opacity;
}}
"""


if __name__ == "__main__":
    made = build()
    if "--check" in sys.argv:
        sys.exit(0 if OUT.read_text() == made else f"{OUT.name} is behind the entrance: run dropin/tools/entrance-shader.py")
    OUT.write_text(made)
    subprocess.run(["/usr/lib/qt6/bin/qsb", "--glsl", "150,300 es", "-O", "-o", f"{OUT}.qsb", str(OUT)], check=True)
