// scanlines.h - HyprBro house-style CRT scanlines, copied whole from bouncer/shaders/scanlines.glsl (MIT, same
// project; "copy this file whole": these are the numbers the user approved). Regenerate if Bouncer changes them.
// SPDX-License-Identifier: MIT
#pragma once
static const char *bro_glsl_scanlines =
    "float hb_scanline(float y, float scale) {\n"
    "    return 0.5 + 0.5 * cos(y * 6.28318 / (3.0 * scale));\n"
    "}\n"
    "float hb_scan_tint(float sl, float amount) {\n"
    "    return mix(1.0, 0.70 + 0.30 * sl, amount);\n"
    "}\n"
    "float hb_scan_dark(float sl, float fx) {\n"
    "    return (1.0 - sl) * 0.5 * fx * fx;\n"
    "}\n"
    "vec3 hb_scan_bloom(float edge, float fx, float hide) {\n"
    "    return edge * vec3(0.88, 0.94, 1.0) * 0.34 * fx * fx * fx * (1.0 - hide);\n"
    "}\n";
