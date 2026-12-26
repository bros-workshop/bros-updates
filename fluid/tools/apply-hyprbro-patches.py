#!/usr/bin/env python3
"""HyprBro's changes on top of upstream cursor-fluid.c, applied by anchor (idempotent; fails loudly when
an anchor moved upstream, so a re-sync never silently drops a change).

    apply-hyprbro-patches.py [cursor-fluid.c]

1. follow_send: while $XDG_STATE_HOME/hyprbro/send says "locked-in" the plasma is suppressed (Send's game
   detection, any launcher). Read at most every 2 s, while the cursor moves or the effect is active. `follow_send = false`
   turns it off, `send_file = PATH` moves it.
2. level overlay: after ~/.config/cursor-fluid/config, ~/.config/cursor-fluid/config.level is read too
   (same format). fluid/hooks/send writes it for `chill` (lower fps etc.) and removes it otherwise.
3. looks: a third file, config.look (written by `bro plasma set`), is read between the two: your config, then the
   look, then Send's level. New keys for the looks (fluid/looks.toml): palette, color_every, color_walk, tone,
   contrast, core, body, sheen, deep. All at their defaults = the original look, drawn by the original display shader
   (bit for bit: tools/lookbook renders compared against the unpatched build). The visibility/damage grid and the
   splat prediction scale by what the look can show per unit of dye (vis_opacity), so no look pops or under-damages.
4. reload + soft end: SIGHUP re-reads the three files (look and knobs change live; grid sizes, layer and the
   damage/scaling machinery keep their start values). Near the idle_seconds bound the plasma fades out over the
   last second instead of being cut (a lingering look, or chill's 5 s bound, would pop). Both report full damage
   while every pixel changes.
5. mouse effects: `effect = plasma|none|<name>` picks what follows the pointer (fluid/EFFECTS.md). A fourth file,
   config.effect (written by `bro set mouse ...`), is read after config.look and before config.level. Effects live in
   fluid/effects/ (included into this file: one translation unit) and reuse the layer surface, pointer tracking,
   pacing, coverage levels, pause rules and damage path. `effect = plasma` (the default) uses the original simulation,
   display shader, and frame pacing. `none` maps no surface at all.
6. windows for effects: refresh_clients() hands its list of visible windows to the slot (fx_note_windows), so an
   effect can know whether the pointer is over a window (fx_input.over_window).
7. over fullscreen: an effect with a part in front of the cursor (or a distortion) keeps running over a fullscreen
   window, where the plasma pauses and hides (fx_over_fullscreen() in effects/slot.c). Games still pause it.
8. effect presentation: keep the layer-shell parent static and put the EGL surface on a desynchronized
   subsurface. Hyprland can use the effect child's buffer damage without redrawing the parent's whole box.
9. cached blur pacing: with a compatible Outline, use covered_fps for cached blur and keep the effect at its own rate.
10. plasma presentation: use the static layer parent when Outline can refresh tiled-window and xray blur.
11. effect suppression: check for games while a stroke is active and remove its surface when it pauses.
12. pointer sampling: during a stroke ask Hyprland for the pointer once per frame, right before the frame is drawn, and
   not at all while the seat reports no input (only the window and game checks keep their turns).
13. damage bound: the same bound with running maxima instead of a search around every cell; the blur estimate is worked
   out only when something reads it. The boxes are joined (fx_join_rects() in effects/slot.c) before the swap.
14. programs and sleep: an effect links only the plasma programs it borrows. After half a minute asleep the daemon gives
   back the shader compiler's tables and an effect's spare buffers (tidy_asleep()).
15. start: until the pointer has been seen to move, look for it four times a second for half a minute. A program that
   moves it is no input and would not wake a sleeping daemon.
16. empty parent: tell Hyprland the layer parent shows nothing, so it is not blended over everything the effect touches.
17. trying on: while Studio's helper keeps a connection open, the settings it sends stand in for config.look and
   config.effect (effects/tryon.h). The wait also watches that socket, so it costs no turns of its own.
18. two-color dye: tone = pair keeps a two-color palette to those two colors where the dyes overlap.
"""
import sys

path = sys.argv[1] if len(sys.argv) > 1 else "cursor-fluid.c"
s = open(path).read()


def rep(old, new, what):
    global s
    n = s.count(old)
    if n != 1:
        sys.exit("apply-hyprbro-patches: anchor for %s found %d times (expected 1): %r" % (what, n, old[:70]))
    s = s.replace(old, new)


if "follow_send" not in s:
    rep("    bool damage;                 // v4: report only the changed region to the compositor\n",
        "    bool damage;                 // v4: report only the changed region to the compositor\n"
        "    bool follow_send;            // HyprBro: off while the Send level is locked-in (a game runs)\n"
        "    char send_file[512];         // HyprBro Send level file (\"\" = $XDG_STATE_HOME/hyprbro/send)\n",
        "follow_send fields")
    rep("    .damage = true,\n", "    .damage = true,\n    .follow_send = true,\n    .send_file = \"\",\n", "follow_send defaults")
    rep("B(pause_for_games); B(damage);", "B(pause_for_games); B(damage); B(follow_send);", "follow_send key")
    rep('        else if (!strcmp(k, "layer")) snprintf(cfg.layer, sizeof cfg.layer, "%s", v);\n',
        '        else if (!strcmp(k, "layer")) snprintf(cfg.layer, sizeof cfg.layer, "%s", v);\n'
        '        else if (!strcmp(k, "send_file")) snprintf(cfg.send_file, sizeof cfg.send_file, "%s", v);\n',
        "send_file key")
    rep("static bool game_open = false;\nstatic double last_game_query = -1e9;\n",
        "static bool game_open = false;\nstatic double last_game_query = -1e9;\n"
        "\n"
        "// HyprBro Send: the level file says \"locked-in\" while a game runs (Send's own detection, any launcher).\n"
        "// Read at most every 2 s and only while the cursor moves, so idle cost stays zero. Steam detection\n"
        "// below stays as the fallback for machines without Send.\n"
        "static bool send_locked_in = false;\n"
        "static double last_level_check = -1e9;\n"
        "\n"
        "static void refresh_level(void) {\n"
        "    last_level_check = now_s();\n"
        "    char path[600];\n"
        "    if (cfg.send_file[0]) snprintf(path, sizeof path, \"%s\", cfg.send_file);\n"
        "    else {\n"
        "        const char *xs = getenv(\"XDG_STATE_HOME\");\n"
        "        if (xs && *xs == '/') snprintf(path, sizeof path, \"%s/hyprbro/send\", xs);\n"
        "        else snprintf(path, sizeof path, \"%s/.local/state/hyprbro/send\", getenv(\"HOME\") ? getenv(\"HOME\") : \".\");\n"
        "    }\n"
        "    FILE *f = fopen(path, \"r\");\n"
        "    if (!f) { send_locked_in = false; return; }\n"
        "    char buf[32] = \"\";\n"
        "    if (!fgets(buf, sizeof buf, f)) buf[0] = 0;\n"
        "    fclose(f);\n"
        "    send_locked_in = !strncmp(buf, \"locked-in\", 9);\n"
        "}\n",
        "refresh_level()")
    rep("        cfg.pause_for_games = cfg.pause_in_fullscreen = false;\n        bench_t0 = now_s();",
        "        cfg.pause_for_games = cfg.pause_in_fullscreen = cfg.follow_send = false;\n        bench_t0 = now_s();",
        "bench mode")
    rep("                bool suppressed = (cfg.pause_in_fullscreen && fullscreen_now) || (cfg.pause_for_games && game_open);",
        "                if (moved && cfg.follow_send && t - last_level_check > 2.0) refresh_level();\n"
        "                bool suppressed = (cfg.pause_in_fullscreen && fullscreen_now) || (cfg.pause_for_games && game_open) ||\n"
        "                                  (cfg.follow_send && send_locked_in);",
        "suppression")

if "config.level" not in s:
    rep("    FILE *f = fopen(path, \"r\");\n    if (!f) return;\n    char line[256];\n    while (fgets(line, sizeof line, f)) {\n",
        "    // HyprBro: then the Send level overlay next to it (config.level, written by fluid/hooks/send for chill)\n"
        "    char level_path[600];\n"
        "    snprintf(level_path, sizeof level_path, \"%s.level\", path);\n"
        "    const char *paths[2] = {path, level_path};\n"
        "    for (int pi = 0; pi < 2; pi++) {\n"
        "    FILE *f = fopen(paths[pi], \"r\");\n"
        "    if (!f) continue;\n"
        "    char line[256];\n"
        "    while (fgets(line, sizeof line, f)) {\n",
        "level overlay (open)")
    rep("    fclose(f);\n    if (cfg.fps < 5) cfg.fps = 5;\n",
        "    fclose(f);\n    } // HyprBro: config, then config.level\n    if (cfg.fps < 5) cfg.fps = 5;\n",
        "level overlay (close)")

LOOK_FIELDS = r'''    // HyprBro looks (fluid/looks.toml). All at their defaults = the original look and display shader.
    char palette[256];           // "" or "rainbow" = random full-saturation hues; else "#rrggbb ..." brush colors
    double color_every;          // seconds between brush color changes (original: 0.1)
    float color_walk;            // 0 = random pick (original); > 0 = step this far along the palette per change
    bool tone_hue;               // tone = hue: piled-up color keeps its hue; clip (original): channels clip
    float contrast;              // >= 1: brightness falls off faster from the cores (thinner, sharper)
    float core;                  // 0..1: dye piled up past full strength burns white
    float body;                  // 0..1: smoked glass, the dye darkens what is behind it
    float sheen;                 // 0..1: neon light catching the fluid's folds
    float deep;                  // 0..1: dense dye goes dark (ink), its thin fringes keep their glow
'''

LOOK_HELPERS = r'''    if (cfg.color_every < 0.016) cfg.color_every = 0.016;  // HyprBro looks
    if (cfg.color_walk < 0.0f) cfg.color_walk = 0.0f;
    cfg.contrast = fminf(fmaxf(cfg.contrast, 1.0f), 4.0f);  // < 1 would show faint dye brighter than it is
    cfg.core = fminf(fmaxf(cfg.core, 0.0f), 1.0f);
    cfg.body = fminf(fmaxf(cfg.body, 0.0f), 1.0f);
    cfg.sheen = fminf(fmaxf(cfg.sheen, 0.0f), 1.0f);
    cfg.deep = fminf(fmaxf(cfg.deep, 0.0f), 1.0f);
}

// HyprBro looks: does the display need the look shader? (all defaults = the original shader, bit for bit)
static bool look_styled(void) {
    return cfg.tone_hue || cfg.contrast != 1.0f || cfg.core > 0.0f || cfg.body > 0.0f || cfg.sheen > 0.0f || cfg.deep > 0.0f;
}
// What the display can show per unit of dye (brightest channel or alpha), times opacity. The visibility /
// damage grid and the splat prediction use it: a look that shows faint dye more strongly (smoked-glass body:
// alpha <= 2 x dye; sheen: color <= (1 + sheen) x dye) keeps its surface and its damage until that dye is gone.
// tone, contrast >= 1, core and deep never show more than the dye. Exactly opacity for the original look.
static float vis_opacity(void) {
    if (!look_styled()) return cfg.opacity;
    float g = 1.0f + cfg.sheen, gb = 2.0f * cfg.body;
    return cfg.opacity * (g > gb ? g : gb);
}
static float display_fade = 1.0f;  // HyprBro: the soft end before idle_seconds scales the display (1 = none)
static long look_epoch = 0;        // HyprBro: bumped by every reload (a new look changes every pixel)
static typeof(cfg) cfg_boot;       // HyprBro: the compiled-in defaults, the base of every reload
'''

LOOK_SHADER = r'''// HyprBro looks: the display with tone and light. Same premultiplied output as display_src; used only when a
// look sets one of these (otherwise display_src draws, bit for bit):
//  tone = hue  piled-up color keeps its hue (scaled to fit) instead of each channel clipping to yellow/white
//  contrast    > 1: brightness falls off faster from the cores (thinner, sharper strokes)
//  core        dye piled up past full strength burns white (the hue stays at the edges)
//  body        smoked glass: the dye darkens what is behind it beyond its own glow (alpha <= 2 x dye)
//  sheen       neon light catching the fluid's folds (adds <= sheen x dye)
//  deep        dense dye goes dark, like ink: the thin fringes keep their glow (only darkens)
static const char *display_look_src = FRAG_HEADER
    "uniform sampler2D uTexture; uniform vec2 texelSize; uniform float shading; uniform float opacity;\n"
    "uniform float hueTone; uniform float contrast; uniform float core; uniform float body; uniform float sheen;\n"
    "uniform float deep;\n"
    "void main () {\n"
    "    vec3 C = texture(uTexture, vUv).rgb;\n"
    "    float m0 = max(C.r, max(C.g, C.b));\n"
    "    if (m0 <= 0.0) { fragColor = vec4(0.0); return; }\n"  // no dye: every term below is exactly 0
    "    vec3 n = vec3(0.0, 0.0, 1.0);\n"
    "    if (shading > 0.5 || sheen > 0.0) {\n"
    "        vec3 L = texture(uTexture, vL).rgb;\n"
    "        vec3 R = texture(uTexture, vR).rgb;\n"
    "        vec3 T = texture(uTexture, vT).rgb;\n"
    "        vec3 B = texture(uTexture, vB).rgb;\n"
    "        n = normalize(vec3(length(R) - length(L), length(T) - length(B), length(texelSize)));\n"
    "    }\n"
    "    if (shading > 0.5) C *= clamp(n.z + 0.7, 0.7, 1.0);\n"
    "    float m = max(C.r, max(C.g, C.b));\n"
    "    C = hueTone > 0.5 ? C / max(1.0, m) : clamp(C, 0.0, 1.0);\n"
    "    m = max(C.r, max(C.g, C.b));\n"
    "    if (contrast != 1.0) { C *= pow(max(m, 1e-6), contrast - 1.0); m = pow(max(m, 1e-6), contrast); }\n"
    "    C = mix(C, vec3(m), core * smoothstep(1.0, 3.0, m0));\n"
    "    vec3 S = vec3(0.0);\n"
    "    if (sheen > 0.0) {\n"
    "        float s = pow(max(dot(n, normalize(vec3(-0.45, 0.6, 0.66))), 0.0), 18.0);\n"
    "        vec3 hue = m > 1e-5 ? C / m : vec3(0.0);\n"
    "        S = sheen * s * m * mix(hue, vec3(1.0), 0.4);\n"
    "    }\n"
    "    C = C * (1.0 - deep * smoothstep(0.15, 0.9, m0)) + S;\n"
    "    C = clamp(C, 0.0, 1.0) * opacity;\n"
    "    float a = max(max(C.r, max(C.g, C.b)), body * clamp(2.0 * m0, 0.0, 1.0) * opacity);\n"
    "    fragColor = vec4(C, a);\n"
    "}\n";

'''

LOOK_DISPLAY = r'''    const bool styled = look_styled();  // HyprBro looks: the original shader unless the look needs more
    use(styled ? P_DISPLAY_LOOK : P_DISPLAY);
    glUniform2f(U("texelSize"), 1.0f / lw, 1.0f / lh);
    glUniform1i(U("uTexture"), attach(s->density.read.tex, 0));
    glUniform1f(U("shading"), cfg.shading ? 1.0f : 0.0f);
    glUniform1f(U("opacity"), cfg.opacity * display_fade);
    if (styled) {
        glUniform1f(U("hueTone"), cfg.tone_hue ? 1.0f : 0.0f);
        glUniform1f(U("contrast"), cfg.contrast);
        glUniform1f(U("core"), cfg.core);
        glUniform1f(U("body"), cfg.body);
        glUniform1f(U("sheen"), cfg.sheen);
        glUniform1f(U("deep"), cfg.deep);
    }
    blit(display_fb);
'''

LOOK_COLORS = r'''// HyprBro looks: palette = "#rrggbb ..." takes the brush colors from a list (each at full value, like the
// original's full-saturation hues); color_walk > 0 steps along the palette (or the hue circle) instead of jumping,
// so a stroke becomes a smooth gradient. The rainbow with color_walk = 0 is the original (same rand() calls).
static float pal[16][3];
static int pal_n = -1;  // -1: not parsed yet (or reloaded); 0: the rainbow
static float pal_pos = 0.0f;
static void parse_palette(void) {
    pal_n = 0;
    const char *p = cfg.palette;
    while (*p && pal_n < 16) {
        while (*p && (isspace((unsigned char)*p) || *p == ',' || *p == '#')) p++;
        unsigned v = 0;
        int len = 0;
        if (sscanf(p, "%6x%n", &v, &len) == 1 && len == 6) {
            float c[3] = {(v >> 16 & 255) / 255.0f, (v >> 8 & 255) / 255.0f, (v & 255) / 255.0f};
            float m = fmaxf(c[0], fmaxf(c[1], c[2]));
            if (m > 0.0f) {
                for (int i = 0; i < 3; i++) pal[pal_n][i] = c[i] / m;
                pal_n++;
            }
            p += len;
        } else {
            while (*p && !isspace((unsigned char)*p) && *p != ',') p++;  // "rainbow" (or anything else): skipped
        }
    }
    if (pal_n > 0 || cfg.color_walk > 0.0f) pal_pos = frand();
}

static void generate_color(float out[3]) {
    if (pal_n < 0) parse_palette();
    if (pal_n == 0 && cfg.color_walk <= 0.0f) {
        hsv_to_rgb(frand(), 1.0f, 1.0f, out);  // the original
    } else {
        pal_pos = cfg.color_walk > 0.0f ? fmodf(pal_pos + cfg.color_walk, 1.0f) : frand();
        if (pal_n == 0) {
            hsv_to_rgb(pal_pos, 1.0f, 1.0f, out);
        } else {
            float x = pal_pos * pal_n, f = cfg.color_walk > 0.0f ? x - floorf(x) : 0.0f, m = 0.0f;
            int i = (int)x % pal_n, j = (i + 1) % pal_n;
            for (int k = 0; k < 3; k++) {
                out[k] = pal[i][k] + (pal[j][k] - pal[i][k]) * f;
                m = fmaxf(m, out[k]);
            }
            for (int k = 0; k < 3; k++) out[k] /= m > 0.0f ? m : 1.0f;
        }
    }
    for (int i = 0; i < 3; i++) out[i] *= cfg.color_intensity;
}
'''

if "HyprBro looks" not in s:
    rep('    char app_opacity[512];       // v5: "Class:0.8 Other:0.9": apps that draw their own translucent background\n',
        '    char app_opacity[512];       // v5: "Class:0.8 Other:0.9": apps that draw their own translucent background\n'
        + LOOK_FIELDS, "look fields")
    rep('    .app_opacity = "",\n',
        '    .app_opacity = "",\n'
        '    .palette = "",\n    .color_every = 0.1,\n    .color_walk = 0.0f,\n    .tone_hue = false,\n'
        '    .contrast = 1.0f,\n    .core = 0.0f,\n    .body = 0.0f,\n    .sheen = 0.0f,\n    .deep = 0.0f,\n',
        "look defaults")
    rep('        else if (!strcmp(k, "app_opacity")) snprintf(cfg.app_opacity, sizeof cfg.app_opacity, "%s", v);\n',
        '        else if (!strcmp(k, "app_opacity")) snprintf(cfg.app_opacity, sizeof cfg.app_opacity, "%s", v);\n'
        '        else if (!strcmp(k, "palette")) snprintf(cfg.palette, sizeof cfg.palette, "%s", v);  // HyprBro looks\n'
        '        else if (!strcmp(k, "tone")) cfg.tone_hue = !strcasecmp(v, "hue");\n'
        '        else if (!strcmp(k, "color_every")) cfg.color_every = strtod(v, NULL);\n'
        '        F(color_walk); F(contrast); F(core); F(body); F(sheen); F(deep);\n',
        "look keys")
    rep('    char level_path[600];\n'
        '    snprintf(level_path, sizeof level_path, "%s.level", path);\n'
        '    const char *paths[2] = {path, level_path};\n'
        '    for (int pi = 0; pi < 2; pi++) {\n',
        '    // HyprBro looks: between the two, the look `bro plasma set` writes (config.look)\n'
        '    char level_path[600], look_path[600];\n'
        '    snprintf(level_path, sizeof level_path, "%s.level", path);\n'
        '    snprintf(look_path, sizeof look_path, "%s.look", path);\n'
        '    const char *paths[3] = {path, look_path, level_path};\n'
        '    for (int pi = 0; pi < 3; pi++) {\n',
        "look overlay")
    rep('    if (cfg.pressure_iterations < 1) cfg.pressure_iterations = 1;\n}\n',
        '    if (cfg.pressure_iterations < 1) cfg.pressure_iterations = 1;\n' + LOOK_HELPERS, "look helpers")
    rep('// Visibility/speed grid: each texel of a small target is the maximum over one screen cell of the\n',
        LOOK_SHADER + '// Visibility/speed grid: each texel of a small target is the maximum over one screen cell of the\n',
        "look display shader")
    rep('P_GRADIENT4, P_COUNT };', 'P_GRADIENT4, P_DISPLAY_LOOK, P_COUNT };', "look program id")
    rep('                                 gradient4_src};', '                                 gradient4_src, display_look_src};',
        "look program source")
    rep('    use(P_DISPLAY);\n'
        '    glUniform2f(U("texelSize"), 1.0f / lw, 1.0f / lh);\n'
        '    glUniform1i(U("uTexture"), attach(s->density.read.tex, 0));\n'
        '    glUniform1f(U("shading"), cfg.shading ? 1.0f : 0.0f);\n'
        '    glUniform1f(U("opacity"), cfg.opacity);\n'
        '    blit(display_fb);\n', LOOK_DISPLAY, "look display")
    rep('        glUniform1i(U("uDye"), attach(s->density.read.tex, 0));\n        glUniform1f(U("opacity"), cfg.opacity);\n',
        '        glUniform1i(U("uDye"), attach(s->density.read.tex, 0));\n'
        '        glUniform1f(U("opacity"), vis_opacity());  // HyprBro looks\n', "look block bound")
    rep('    glUniform1i(U("blk"), BLK_N);\n    glUniform1f(U("opacity"), cfg.opacity);\n',
        '    glUniform1i(U("blk"), BLK_N);\n    glUniform1f(U("opacity"), vis_opacity());  // HyprBro looks\n',
        "look visibility")
    rep('    const double peak = cfg.color_intensity * cfg.opacity;\n',
        '    const double peak = cfg.color_intensity * vis_opacity();  // HyprBro looks\n', "look splat prediction")
    rep('static void generate_color(float out[3]) {\n'
        '    hsv_to_rgb(frand(), 1.0f, 1.0f, out);\n'
        '    for (int i = 0; i < 3; i++) out[i] *= cfg.color_intensity;\n'
        '}\n', LOOK_COLORS, "look colors")
    rep('    if (t - o->last_color_change > 0.1) {  // original changes the pointer color every 100 ms\n',
        '    if (t - o->last_color_change > cfg.color_every) {  // original: every 100 ms (HyprBro looks: color_every)\n',
        "look color rate")

RELOAD_FN = r'''// HyprBro: SIGHUP (bro plasma set ...) re-reads config, config.look and config.level, so a new look or knob
// applies at once. Grid sizes, the layer and the damage/scaling machinery keep their start values (they need
// new textures or surfaces): changing those still takes a restart.
static void reload_config(void) {
    typeof(cfg) old = cfg;
    cfg = cfg_boot;
    load_config();
    cfg.sim_resolution = old.sim_resolution;
    cfg.dye_resolution = old.dye_resolution;
    cfg.pressure_iterations = old.pressure_iterations;
    cfg.render_scale = old.render_scale;
    cfg.damage = old.damage;
    cfg.opacity_scaling = old.opacity_scaling;
    memcpy(cfg.layer, old.layer, sizeof cfg.layer);
    if (bench_mode) cfg.pause_for_games = cfg.pause_in_fullscreen = cfg.follow_send = false;
    pal_n = -1;
    look_epoch++;
    fprintf(stderr, "cursor-fluid: config reloaded (looks and knobs apply now; grid sizes and layer at the next start)\n");
}

int main(int argc, char **argv) {
    cfg_boot = cfg;  // HyprBro: the compiled-in defaults, the base of every reload
    load_config();
'''

SOFT_END = r'''    // HyprBro: near the idle_seconds bound, fade out over the last second instead of cutting (a lingering look,
    // or chill's 5 s bound, would pop); a reloaded look changes every pixel: full damage until new grids exist
    o->end_fade = still > cfg.idle_seconds - 1.0 ? (float)fmax(0.0, fmin(1.0, cfg.idle_seconds - still)) : 1.0f;
    if (o->look_seen != look_epoch) {
        o->look_seen = look_epoch;
        o->look_full = 4;
    }
    if ((o->end_fade < 1.0f || o->prev_end_fade < 1.0f) && o->look_full < 1) o->look_full = 1;
    display_fade = o->end_fade;
    sim_display(&o->sim, o->bw, o->bh, (float)o->width, (float)o->height);
    display_fade = 1.0f;
'''

if "on_hup" not in s:
    rep('static void on_signal(int sig) { (void)sig; running = 0; }\n',
        'static void on_signal(int sig) { (void)sig; running = 0; }\n'
        'static volatile sig_atomic_t reload_pending = 0;  // HyprBro: SIGHUP = re-read the config files\n'
        'static void on_hup(int sig) { (void)sig; reload_pending = 1; }\n', "reload signal")
    rep('    int prev_bw, prev_bh; // buffer size of the previous presented frame\n',
        '    int prev_bw, prev_bh; // buffer size of the previous presented frame\n'
        '    float end_fade, prev_end_fade; // HyprBro: display fade over the last second before idle_seconds (1 = none)\n'
        '    long look_seen;       // HyprBro: the look_epoch this output last drew with\n'
        '    int look_full;        // HyprBro: frames that still report full damage (look reloaded, soft end)\n',
        "reload output fields")
    rep('        dbg_full_damage || !damage_bound(o, o->steps_done, d->mask)',
        '        dbg_full_damage || o->look_full > 0 || !damage_bound(o, o->steps_done, d->mask)', "reload full damage")
    rep('    o->prev_bh = o->bh;\n',
        '    o->prev_bh = o->bh;\n    o->prev_end_fade = o->end_fade;  // HyprBro\n    if (o->look_full > 0) o->look_full--;\n',
        "reload damage countdown")
    rep('    sim_display(&o->sim, o->bw, o->bh, (float)o->width, (float)o->height);\n', SOFT_END, "soft end")
    rep('int main(int argc, char **argv) {\n    load_config();\n', RELOAD_FN, "reload function")
    rep('    signal(SIGPIPE, SIG_IGN);\n', '    signal(SIGPIPE, SIG_IGN);\n    signal(SIGHUP, on_hup);  // HyprBro: reload\n',
        "reload handler")
    rep('    while (running) {\n        double t = now_s();\n',
        '    while (running) {\n'
        '        if (reload_pending) {  // HyprBro\n'
        '            reload_pending = 0;\n'
        '            reload_config();\n'
        '        }\n'
        '        double t = now_s();\n', "reload in the loop")


# The standalone diagnostics draw into an FBO and can initialize EGL before Wayland.
if "static void init_egl(bool headless)" not in s:
    rep("static void init_egl(void) {\n    egl_display = eglGetDisplay((EGLNativeDisplayType)display);",
        "static void init_egl(bool headless) {\n"
        "    egl_display = headless ? eglGetPlatformDisplay(EGL_PLATFORM_SURFACELESS_MESA, EGL_DEFAULT_DISPLAY, NULL)\n"
        "                           : eglGetDisplay((EGLNativeDisplayType)display);", "diagnostic EGL display")
    rep("const EGLint attrs[] = {EGL_SURFACE_TYPE, EGL_WINDOW_BIT,",
        "const EGLint attrs[] = {EGL_SURFACE_TYPE, headless ? EGL_PBUFFER_BIT : EGL_WINDOW_BIT,", "diagnostic EGL config")
    dispatch = ('    if (argc > 2 && !strcmp(argv[1], "--selftest")) return selftest(argv[2], argc > 3 ? atoi(argv[3]) : 20, false);\n'
                '    if (argc > 1 && !strcmp(argv[1], "--profile")) return selftest("/dev/null", 0, true);\n')
    rep("    init_egl();\n" + dispatch, "    init_egl(false);\n", "Wayland EGL startup")
    anchor = '    if (!getenv("HYPRLAND_INSTANCE_SIGNATURE")) {\n'
    rep(anchor, '    bool profile = argc > 1 && !strcmp(argv[1], "--profile");\n'
        '    if (profile || (argc > 2 && !strcmp(argv[1], "--selftest"))) {\n'
        '        init_egl(true);\n'
        '        return selftest(profile ? "/dev/null" : argv[2], profile ? 0 : (argc > 3 ? atoi(argv[3]) : 20), profile);\n'
        '    }\n\n' + anchor, "headless diagnostic startup")


# 5. mouse effects (fluid/EFFECTS.md)
if "effects/fx.h" not in s:
    rep("static void trim(char *s) {\n", '#include "effects/fx.h"  // HyprBro mouse effects (fluid/EFFECTS.md)\n\nstatic void trim(char *s) {\n',
        "effects header")
    rep("static void load_config(void) {\n    char path[512];\n",
        "static void load_config(void) {\n    fx_config_reset();  // HyprBro effects\n    char path[512];\n", "effects config reset")
    rep('    char level_path[600], look_path[600];\n'
        '    snprintf(level_path, sizeof level_path, "%s.level", path);\n'
        '    snprintf(look_path, sizeof look_path, "%s.look", path);\n'
        '    const char *paths[3] = {path, look_path, level_path};\n'
        '    for (int pi = 0; pi < 3; pi++) {\n',
        '    char level_path[600], look_path[600], effect_path[600];\n'
        '    snprintf(level_path, sizeof level_path, "%s.level", path);\n'
        '    snprintf(look_path, sizeof look_path, "%s.look", path);\n'
        '    snprintf(effect_path, sizeof effect_path, "%s.effect", path);  // HyprBro effects: bro set mouse ...\n'
        '    const char *paths[4] = {path, look_path, effect_path, level_path};\n'
        '    for (int pi = 0; pi < 4; pi++) {\n', "effects config file")
    rep('        else fprintf(stderr, "cursor-fluid: unknown config key \'%s\'\\n", k);\n',
        '        else if (fx_config_key(k, v)) {}  // HyprBro effects: effect, send_level, <effect>.<param>\n'
        '        else fprintf(stderr, "cursor-fluid: unknown config key \'%s\'\\n", k);\n', "effects config keys")
    rep('    int look_full;        // HyprBro: frames that still report full damage (look reloaded, soft end)\n',
        '    int look_full;        // HyprBro: frames that still report full damage (look reloaded, soft end)\n'
        '    double hb_scale;      // HyprBro effects: the monitor\'s scale (effects draw at native resolution)\n'
        '    void *fx_state;       // HyprBro effects: the effect\'s per-output state (NULL: none yet)\n'
        '    const void *fx_owner; // HyprBro effects: the effect that owns fx_state\n'
        '    double fx_t;          // HyprBro effects: time of the previous effect frame\n', "effects output fields")
    rep('                        o->mon_id = (int)id;\n',
        '                        o->mon_id = (int)id;\n                        o->hb_scale = scale;  // HyprBro effects\n', "effects scale")
    rep('        if ((o->sim.ready || o->rb.ready) && eglMakeCurrent(egl_display, o->egl_surface, o->egl_surface, egl_context)) {\n'
        '            sim_free(&o->sim);\n',
        '        if ((o->sim.ready || o->rb.ready || o->fx_state) && eglMakeCurrent(egl_display, o->egl_surface, o->egl_surface, egl_context)) {\n'
        '            fx_release(o);  // HyprBro effects\n'
        '            sim_free(&o->sim);\n', "effects release")
    rep('    display_size(o->width, o->height, o->covered, output_dye(o), &bw, &bh);\n    if (!o->egl_window) {\n',
        '    if (fx_on()) fx_buffer_size(o, &bw, &bh);  // HyprBro effects: native resolution\n'
        '    else display_size(o->width, o->height, o->covered, output_dye(o), &bw, &bh);\n    if (!o->egl_window) {\n',
        "effects buffer size")
    rep('    sim_init_dye(&o->sim, o->width, o->height, output_dye(o));\n    readback_init(&o->rb, &o->sim);\n',
        '    if (!fx_on()) {  // HyprBro effects: an effect has no simulation grids\n'
        '        sim_init_dye(&o->sim, o->width, o->height, output_dye(o));\n'
        '        readback_init(&o->rb, &o->sim);\n    }\n', "effects skip sim")
    rep('static void render_output(struct output *o, double t) {\n',
        '#include "effects/slot.c"  // HyprBro mouse effects\n\n'
        'static void render_output(struct output *o, double t) {\n'
        '    if (fx_on()) {  // HyprBro effects: another effect follows the pointer\n'
        '        fx_render_output(o, t);\n'
        '        return;\n'
        '    }\n', "effects dispatch")
    rep('    look_epoch++;\n', '    look_epoch++;\n    fx_reloaded();  // HyprBro effects\n', "effects reload")
    rep('    cfg_boot = cfg;  // HyprBro: the compiled-in defaults, the base of every reload\n    load_config();\n',
        '    cfg_boot = cfg;  // HyprBro: the compiled-in defaults, the base of every reload\n    load_config();\n'
        '    fx_boot();  // HyprBro effects\n', "effects boot")
    rep('                                  (cfg.follow_send && send_locked_in);\n',
        '                                  (cfg.follow_send && send_locked_in) || fx_disabled();  // HyprBro effects: none\n',
        "effects none")

rep("    if (cfg.opacity_scaling) window_alphas(wins, nw);\n",
    "    if (cfg.opacity_scaling) window_alphas(wins, nw);\n"
    "    fx_note_windows(wins, nw);  // HyprBro effects: is the pointer over a window? (effects/slot.c)\n",
    "windows for effects") if "fx_note_windows(wins, nw)" not in s else None
if "fx_over_fullscreen()" not in s:  # 7. effects with a front part keep running over a fullscreen window
    rep('                bool suppressed = (cfg.pause_in_fullscreen && fullscreen_now) || (cfg.pause_for_games && game_open) ||\n',
        '                bool suppressed = (cfg.pause_in_fullscreen && fullscreen_now && !fx_over_fullscreen()) || (cfg.pause_for_games && game_open) ||\n',
        "over fullscreen 1")
    rep('                    if (o->hidden && o->active) {  // v5: an opaque fullscreen window hides all of it\n',
        '                    if (o->hidden && o->active && !fx_over_fullscreen()) {  // v5: an opaque fullscreen window hides all of it\n',
        "over fullscreen 2")
    rep('                    if (!inside || o->hidden) {\n',
        '                    if (!inside || (o->hidden && !fx_over_fullscreen())) {\n',
        "over fullscreen 3")
if "static void create_effect_child(" not in s:  # 8. effect presentation
    rep('#include <sys/socket.h>\n', '#include <sys/socket.h>\n#include <sys/mman.h>\n', "subsurface shm")
    rep('static struct wp_viewporter *viewporter;\n',
        'static struct wp_viewporter *viewporter;\n'
        'static struct wl_subcompositor *subcompositor;\n'
        'static struct wl_shm *shm;\n', "subsurface globals")
    rep('    struct wl_surface *surface;\n',
        """    struct wl_surface *surface;  // EGL, frame callbacks and damage
    struct wl_surface *layer_parent;
    struct wl_subsurface *subsurface;
    struct wp_viewport *parent_viewport;
    struct wl_buffer *parent_buffer;
    int parent_width, parent_height;
""", "output subsurface")
    rep('    o->surface = NULL;\n    o->configured',
        """    o->surface = NULL;
    if (o->parent_viewport) wp_viewport_destroy(o->parent_viewport);
    if (o->layer_parent) wl_surface_destroy(o->layer_parent);
    if (o->parent_buffer) wl_buffer_destroy(o->parent_buffer);
    o->parent_viewport = NULL;
    o->layer_parent = NULL;
    o->parent_buffer = NULL;
    o->parent_width = o->parent_height = 0;
    o->configured""", "destroy static parent")
    rep('    if (o->surface) wl_surface_destroy(o->surface);\n',
        '    if (o->subsurface) wl_subsurface_destroy(o->subsurface);\n'
        '    o->subsurface = NULL;\n'
        '    if (o->surface) wl_surface_destroy(o->surface);\n', "destroy subsurface role")
    rep('static void create_surface(struct output *o) {\n',
        """// A zero-filled, 1×1 SHM buffer keeps the layer mapped. Only the child commits animated pixels.
static void create_effect_child(struct output *o, struct wl_region *empty) {
    if (!fx_on() || !subcompositor || !shm || !viewporter || !fx_subsurface_supported()) return;
    int fd = memfd_create("cursor-fluid-parent", MFD_CLOEXEC);
    if (fd < 0) return;
    if (ftruncate(fd, 4) < 0) {
        close(fd);
        return;
    }
    struct wl_shm_pool *pool = wl_shm_create_pool(shm, fd, 4);
    close(fd);
    if (!pool) return;
    struct wl_buffer *pixel = wl_shm_pool_create_buffer(pool, 0, 1, 1, 4, WL_SHM_FORMAT_ARGB8888);
    wl_shm_pool_destroy(pool);
    if (!pixel) return;

    struct wl_surface *child = wl_compositor_create_surface(compositor);
    if (!child) {
        wl_buffer_destroy(pixel);
        return;
    }
    struct wp_viewport *parent_viewport = wp_viewporter_get_viewport(viewporter, o->surface);
    if (!parent_viewport) {
        wl_surface_destroy(child);
        wl_buffer_destroy(pixel);
        return;
    }
    struct wl_subsurface *role = wl_subcompositor_get_subsurface(subcompositor, child, o->surface);
    if (!role) {
        wp_viewport_destroy(parent_viewport);
        wl_surface_destroy(child);
        wl_buffer_destroy(pixel);
        return;
    }
    wl_subsurface_set_desync(role);
    wl_surface_set_input_region(child, empty);
    o->layer_parent = o->surface;
    o->parent_viewport = parent_viewport;
    o->parent_buffer = pixel;
    o->surface = child;
    o->subsurface = role;
}

static void create_surface(struct output *o) {
""", "create desynchronized effect child")
    rep('    wl_region_destroy(empty);\n    uint32_t layer',
        '    struct wl_surface *parent = o->surface;\n'
        '    create_effect_child(o, empty);\n'
        '    wl_region_destroy(empty);\n    uint32_t layer', "effect child role")
    rep('get_layer_surface(layer_shell, o->surface, o->wl_output', 'get_layer_surface(layer_shell, parent, o->wl_output', "static layer role")
    rep('    wl_surface_commit(o->surface);\n    o->surface_dead',
        '    wl_surface_commit(parent);\n    o->surface_dead', "initial layer configure")
    rep('    if (o->width <= 0 || o->height <= 0) return false;\n    int bw, bh;',
        """    if (o->width <= 0 || o->height <= 0) return false;
    if (o->layer_parent && (o->parent_width != o->width || o->parent_height != o->height)) {
        wp_viewport_set_destination(o->parent_viewport, o->width, o->height);
        if (!o->parent_width) wl_surface_attach(o->layer_parent, o->parent_buffer, 0, 0);
        wl_surface_commit(o->layer_parent);
        o->parent_width = o->width;
        o->parent_height = o->height;
    }
    int bw, bh;""", "map static parent after configure")
    rep('    } else if (!strcmp(iface, wp_viewporter_interface.name)) {\n',
        '    } else if (!strcmp(iface, wl_subcompositor_interface.name)) {\n'
        '        subcompositor = wl_registry_bind(r, name, &wl_subcompositor_interface, 1);\n'
        '    } else if (!strcmp(iface, wl_shm_interface.name)) {\n'
        '        shm = wl_registry_bind(r, name, &wl_shm_interface, 1);\n'
        '    } else if (!strcmp(iface, wp_viewporter_interface.name)) {\n', "bind subsurface protocols")
if "o->subsurface && fx_on() && fx_blur_pacing_supported()" not in s:  # 9. cached blur pacing
    rep('    if (!o->covered) return cfg.fps;\n',
        '    if (!o->covered || (o->subsurface && fx_on() && fx_blur_pacing_supported())) return cfg.fps;\n',
        "pace cached blur separately from effects")
if "if (!fx_on() && !fx_blur_pacing_supported()) return;" not in s:  # 10. plasma presentation
    rep('    if (!fx_on() || !subcompositor || !shm || !viewporter || !fx_subsurface_supported()) return;\n',
        '    if (!subcompositor || !shm || !viewporter || !fx_subsurface_supported()) return;\n'
        '    if (!fx_on() && !fx_blur_pacing_supported()) return;\n', "plasma subsurface capability")
    rep('    o->subsurface = role;\n', '    o->subsurface = role;\n'
        '    if (!fx_on()) fx_pass_write();  // the plasma does its own pacing\n', "plasma blur policy")
if "static void pause_output(" not in s:  # 11. stop rendering when suppression begins
    rep("// Read at most every 2 s and only while the cursor moves, so idle cost stays zero. Steam detection",
        "// Read at most every 2 s, while the cursor moves or an effect is active. Steam detection", "Send polling comment")
    rep('static void frame_done(', '''static void pause_output(struct output *o) {
    if (o->active) destroy_surface(o);
    o->has_last = o->pending = false;
    o->cur_fps = cfg.fps;
}

static void frame_done(''', "pause an output and discard its previous pointer position")
    rep(r'''                bool moved = !isnan(last_gx) && (gx != last_gx || gy != last_gy);
                if (moved && cfg.pause_in_fullscreen && t - last_fullscreen_query > 0.5) refresh_fullscreen();
                // v5: re-check every 0.5 s while an output is hidden or runs a lowered dye grid (a window
                // closing there must bring full quality back quickly), else every 2 s as before
                bool fast = false;
                wl_list_for_each(o, &outputs, link) fast |= o->hidden || o->hide_seen > 0 || (o->active && o->level >= 2);
                double every = fast ? 0.5 : 2.0;
                if (moved && (cfg.pause_for_games || cfg.render_scale == -2.0f || cfg.opacity_scaling) && t - last_game_query > every)
                    refresh_clients();
                // v5: while the colors fade (no motion), windows can still move, close or change focus
                else if (!moved && any_active && cfg.opacity_scaling && t - last_game_query > every)
                    refresh_clients();
                if (moved && cfg.follow_send && t - last_level_check > 2.0) refresh_level();
                bool suppressed = (cfg.pause_in_fullscreen && fullscreen_now && !fx_over_fullscreen()) || (cfg.pause_for_games && game_open) ||
                                  (cfg.follow_send && send_locked_in) || fx_disabled();  // HyprBro effects: none
                wl_list_for_each(o, &outputs, link) {
                    bool inside = o->have_geom && gx >= o->gx && gy >= o->gy && gx < o->gx + o->gw && gy < o->gy + o->gh;
                    if (o->hidden && o->active && !fx_over_fullscreen()) {  // v5: an opaque fullscreen window hides all of it
                        destroy_surface(o);
                        o->active = false;
                        o->has_last = false;
                        o->cur_fps = cfg.fps;
                        if (getenv("CF_DEBUG")) fprintf(stderr, "[%s] hidden by an opaque fullscreen window: surface removed\n", o->name);
                    }
                    if (!inside || (o->hidden && !fx_over_fullscreen())) {
                        o->has_last = false;  // re-entering must not create a jump splat
                        o->pending = false;
                        continue;
                    }
                    // Map from Hyprland logical coordinates to the surface's canvas coordinates.
                    double lx = (gx - o->gx) * (o->width > 0 ? o->width / o->gw : 1.0);
                    double ly = (gy - o->gy) * (o->height > 0 ? o->height / o->gh : 1.0);
                    if (moved && !suppressed) {
''',
        r'''                bool moved = !isnan(last_gx) && (gx != last_gx || gy != last_gy);
                bool tracking = moved || any_active;
                if (tracking && cfg.pause_in_fullscreen && t - last_fullscreen_query > 0.5) refresh_fullscreen();
                // v5: re-check every 0.5 s while an output is hidden or runs a lowered dye grid (a window
                // closing there must bring full quality back quickly), else every 2 s as before
                bool fast = false;
                wl_list_for_each(o, &outputs, link) fast |= o->hidden || o->hide_seen > 0 || (o->active && o->level >= 2);
                double every = fast ? 0.5 : 2.0;
                // A game can appear or take focus while the pointer is stationary.
                if (((tracking && (cfg.pause_for_games || cfg.opacity_scaling)) ||
                     (moved && cfg.render_scale == -2.0f)) && t - last_game_query > every)
                    refresh_clients();
                if (tracking && cfg.follow_send && t - last_level_check > 2.0) refresh_level();
                bool suppressed = (cfg.pause_in_fullscreen && fullscreen_now && !fx_over_fullscreen()) || (cfg.pause_for_games && game_open) ||
                                  (cfg.follow_send && send_locked_in) || fx_disabled();  // HyprBro effects: none
                any_active = false;
                wl_list_for_each(o, &outputs, link) {
                    bool inside = o->have_geom && gx >= o->gx && gy >= o->gy && gx < o->gx + o->gw && gy < o->gy + o->gh;
                    if (suppressed || (o->hidden && !fx_over_fullscreen())) {
                        if (o->active && getenv("CF_DEBUG"))
                            fprintf(stderr, "[%s] effect paused: surface removed\n", o->name);
                        pause_output(o);
                        continue;
                    }
                    any_active |= o->active;
                    if (!inside) {
                        o->has_last = false;  // re-entering must not create a jump splat
                        o->pending = false;
                        continue;
                    }
                    // Map from Hyprland logical coordinates to the surface's canvas coordinates.
                    double lx = (gx - o->gx) * (o->width > 0 ? o->width / o->gw : 1.0);
                    double ly = (gy - o->gy) * (o->height > 0 ? o->height / o->gh : 1.0);
                    if (moved) {
''', "apply existing suppression to active effects")
if "static bool input_idle" not in s:  # 12. sleep while the pointer is parked
    rep('#include "viewporter-client-protocol.h"',
        r'''#include "ext-idle-notify-v1-client-protocol.h"
#include "viewporter-client-protocol.h"''', "parked pointer")
    rep('static bool geometry_dirty = true;',
        r'''static bool geometry_dirty = true;

// The compositor knows about input even when our last surface is gone.
// v2 ignores video inhibitors. On older compositors keep the old poll.
static struct wl_seat *idle_seat;
static struct ext_idle_notifier_v1 *idle_notifier;
static struct ext_idle_notification_v1 *idle_watch;
static uint32_t seat_name, notifier_name;
static bool input_idle, sample_now;

static void input_stopped(void *data, struct ext_idle_notification_v1 *watch) {
    input_idle = true;
    sample_now = true;  // take the final sample before parking
}

static void input_resumed(void *data, struct ext_idle_notification_v1 *watch) {
    input_idle = false;
    sample_now = true;
}

static const struct ext_idle_notification_v1_listener input_listener = {
    .idled = input_stopped, .resumed = input_resumed,
};''', "parked pointer")
    rep('    if (!strcmp(iface, wl_compositor_interface.name)) {',
        r'''    if (!idle_seat && !strcmp(iface, wl_seat_interface.name)) {
        seat_name = name;
        idle_seat = wl_registry_bind(r, name, &wl_seat_interface, 1);
    } else if (!idle_notifier && version >= 2 && !strcmp(iface, ext_idle_notifier_v1_interface.name)) {
        notifier_name = name;
        idle_notifier = wl_registry_bind(r, name, &ext_idle_notifier_v1_interface, 2);
    } else if (!strcmp(iface, wl_compositor_interface.name)) {''', "parked pointer")
    rep(r'''    }
}

static void registry_remove(void *data, struct wl_registry *r, uint32_t name) {''',
        r'''    }
    if (!idle_watch && idle_seat && idle_notifier) {
        idle_watch = ext_idle_notifier_v1_get_input_idle_notification(idle_notifier, 150, idle_seat);
        ext_idle_notification_v1_add_listener(idle_watch, &input_listener, NULL);
    }
}

static void registry_remove(void *data, struct wl_registry *r, uint32_t name) {
    if (name == seat_name || name == notifier_name) {
        if (idle_watch) ext_idle_notification_v1_destroy(idle_watch);
        idle_watch = NULL;
        input_idle = false;
        if (name == seat_name) {
            wl_seat_destroy(idle_seat);
            idle_seat = NULL;
            seat_name = 0;
        } else {
            ext_idle_notifier_v1_destroy(idle_notifier);
            idle_notifier = NULL;
            notifier_name = 0;
        }
    }''', "parked pointer")
    rep('    display = wl_display_connect(NULL);',
        r'''    // Block before EGL creates workers. ppoll releases the mask atomically
    // so a reload or stop just before an indefinite wait cannot be lost.
    sigset_t blocked, previous;
    sigemptyset(&blocked);
    sigaddset(&blocked, SIGTERM);
    sigaddset(&blocked, SIGINT);
    sigaddset(&blocked, SIGHUP);
    if (sigprocmask(SIG_BLOCK, &blocked, &previous)) return 1;
    display = wl_display_connect(NULL);''', "parked pointer")
    rep('        if (t >= next_poll) {',
        r'''        bool sampled = false;
        if (sample_now || t >= next_poll) {
            sample_now = false;''', "parked pointer")
    rep('            if (cursor_pos(&gx, &gy)) {',
        r'''            if (cursor_pos(&gx, &gy)) {
                sampled = true;''', "parked pointer")
    rep(r'''                            o->cur_fps = top_fps(o);
                        } else if (o->cur_fps != top_fps(o)) {''',
        r'''                            o->cur_fps = top_fps(o);
                            if (!o->surface && o->name[0]) create_surface(o);
                        } else if (o->cur_fps != top_fps(o)) {''', "parked pointer")
    rep(r'''        while (wl_display_prepare_read(display) != 0) wl_display_dispatch_pending(display);
        wl_display_flush(display);
        struct pollfd pfd = {.fd = wl_fd, .events = POLLIN};
        int r = poll(&pfd, 1, timeout);''',
        r'''        if (wl_display_prepare_read(display) != 0) {
            if (wl_display_dispatch_pending(display) < 0) break;
            continue;
        }
        struct pollfd pfd = {.fd = wl_fd, .events = POLLIN};
        if (wl_display_flush(display) < 0) {
            if (errno != EAGAIN) {
                wl_display_cancel_read(display);
                break;
            }
            pfd.events |= POLLOUT;
        }
        bool park = input_idle && !bench_mode && !any_active && sampled && !geometry_dirty;
        struct timespec wait = {.tv_sec = timeout / 1000, .tv_nsec = (timeout % 1000) * 1000000L};
        int r = ppoll(&pfd, 1, park ? NULL : &wait, &previous);''', "parked pointer")
    rep(r'''    wl_display_disconnect(display);
    return 0;''',
        r'''    if (idle_watch) ext_idle_notification_v1_destroy(idle_watch);
    if (idle_notifier) ext_idle_notifier_v1_destroy(idle_notifier);
    if (idle_seat) wl_seat_destroy(idle_seat);
    wl_display_disconnect(display);
    // Restart=on-failure should reconnect after a compositor replacement.
    return running && !bench_mode ? 1 : 0;''', "parked pointer")
if 'bool stroking = false;' not in s:
    rep(r'''    double next_poll = 0;
''',
        r'''    double next_poll = 0;
    double windows_every = 2.0;
    bool stroking = false;  // the pointer moved between the last two samples
''', 'pointer sampling')
    rep(r'''        bool sampled = false;
        if (sample_now || t >= next_poll) {
            sample_now = false;
''',
        r'''        // A stroke needs the pointer once per frame, right before it draws.
        bool frame_due = false;
        if (stroking)
            wl_list_for_each(o, &outputs, link)
                frame_due |= o->active && o->configured && !o->frame_pending && o->surface && t >= o->next_frame;

        bool sampled = false;
        if (sample_now || frame_due || t >= next_poll) {
            sample_now = stroking = false;
''', 'pointer sampling')
    rep(r'''                bool tracking = moved || any_active;
''',
        r'''                bool tracking = moved || any_active;
                stroking = moved && !bench_mode;
''', 'pointer sampling')
    rep(r'''                double every = fast ? 0.5 : 2.0;
''',
        r'''                double every = windows_every = fast ? 0.5 : 2.0;
''', 'pointer sampling')
    rep(r'''            next_poll = t + (any_active ? 1.0 / cfg.fps : 1.0 / cfg.idle_poll_hz);
''',
        r'''            // Between frames of a stroke nothing reads the pointer. With no input at all it cannot move: only the
            // window and game checks above still need a turn, and the next input wakes the loop at once.
            next_poll = t + (!any_active ? 1.0 / cfg.idle_poll_hz : stroking ? 0.05 : 1.0 / cfg.fps);
            if (any_active && input_idle && !bench_mode) {
                double check = t + 1.0;
                if (cfg.pause_in_fullscreen) check = fmin(check, last_fullscreen_query + 0.501);
                if (cfg.pause_for_games || cfg.opacity_scaling) check = fmin(check, last_game_query + windows_every + 0.001);
                if (cfg.follow_send) check = fmin(check, last_level_check + 2.001);
                next_poll = fmax(next_poll, check);
            }
''', 'pointer sampling')
if 'static void window_max(' not in s:
    rep(r'''static bool dbg_full_damage, dbg_check, dbg_rects;  // CF_FULL_DAMAGE, CF_DAMAGE_CHECK, CF_DEBUG_RECTS (read once)
''',
        r'''static bool dbg_full_damage, dbg_check, dbg_rects;  // CF_FULL_DAMAGE, CF_DAMAGE_CHECK, CF_DEBUG_RECTS (read once)
static bool dbg_stats;                              // someone reads the damage statistics: --bench, CF_DEBUG, CF_DAMAGE_LOG
''', 'damage bound')
    rep(r'''            if (v) dst[y * gw + x] = 1;
        }
''',
        r'''            if (v) dst[y * gw + x] = 1;
        }
}

// Maximum over the (2R + 1)^2 cells around each one, clipped to the grid, in time that does not depend on R:
// running maxima of blocks of 2R + 1 from both sides, along the rows and then over whole rows at once.
static void window_max(float *v, int gw, int gh, int R) {
    static float fwd[GRID_W * GRID_MAX_H], back[GRID_W * GRID_MAX_H];
    const int k = 2 * R + 1;
#define MAX2(a, b) ((a) > (b) ? (a) : (b))
    for (int y = 0; y < gh; y++) {
        float *in = v + y * gw, f[GRID_W], b[GRID_W];
        for (int i = 0; i < gw; i++) f[i] = i % k ? MAX2(f[i - 1], in[i]) : in[i];
        for (int i = gw - 1; i >= 0; i--) b[i] = i == gw - 1 || (i + 1) % k == 0 ? in[i] : MAX2(b[i + 1], in[i]);
        for (int i = 0; i < gw; i++) {
            // the window spans at most one block edge; a clipped one can lie inside a single block
            const int lo = i > R ? i - R : 0, hi = i + R < gw ? i + R : gw - 1;
            in[i] = lo / k != hi / k ? MAX2(b[lo], f[hi]) : lo % k == 0 ? f[hi] : b[lo];
        }
    }
    for (int y = 0; y < gh; y++) {
        const float *in = v + y * gw;
        float *f = fwd + y * gw;
        if (y % k == 0) memcpy(f, in, gw * sizeof *f);
        else for (int x = 0; x < gw; x++) f[x] = MAX2(f[x - gw], in[x]);
    }
    for (int y = gh - 1; y >= 0; y--) {
        const float *in = v + y * gw;
        float *b = back + y * gw;
        if (y == gh - 1 || (y + 1) % k == 0) memcpy(b, in, gw * sizeof *b);
        else for (int x = 0; x < gw; x++) b[x] = MAX2(b[x + gw], in[x]);
    }
    for (int y = 0; y < gh; y++) {
        const int lo = y > R ? y - R : 0, hi = y + R < gh ? y + R : gh - 1;
        const float *f = fwd + hi * gw, *b = back + lo * gw;
        if (lo / k != hi / k) for (int x = 0; x < gw; x++) v[y * gw + x] = MAX2(b[x], f[x]);
        else memcpy(v + y * gw, lo % k == 0 ? f : b, gw * sizeof *v);
    }
#undef MAX2
''', 'damage bound')
    rep(r'''    static float spd[GRID_W * GRID_MAX_H], vl[GRID_W * GRID_MAX_H], tmp[GRID_W * GRID_MAX_H];
    static unsigned char faint[GRID_W * GRID_MAX_H], ftmp[GRID_W * GRID_MAX_H];
''',
        r'''    static float vl[GRID_W * GRID_MAX_H], faint[GRID_W * GRID_MAX_H];
''', 'damage bound')
    rep(r'''    float smax = 0;
    for (int y = 0; y < gh; y++)
        for (int x = 0; x < gw; x++) {
            float v = g->spd[y * gw + x] / 255.0f * 4.0f * SPEED_RANGE + 0.5f;
            for (int j = 0; j < nspl; j++) {
                const typeof(o->splats[0]) *sp = &o->splats[idx[j]];
                double dd;
                CELL_DIST(x, y, sp->x, o->height - sp->y, dd);
                if (dd <= hqv) v += sp->speed * (float)exp(-dd * dd / rpx2);
            }
            spd[y * gw + x] = v;
            if (v > smax) smax = v;
        }
    // Any dye reaching a cell traveled at most CARRY_SAFETY * smax * n px, so a box max of the local
    // speeds over that reach bounds the speed along its way.
    int R = (int)ceil(CARRY_SAFETY * smax * n / cs) + 1;
    for (int y = 0; y < gh; y++)
        for (int x = 0; x < gw; x++) {
            float m = 0;
            for (int i = x - R < 0 ? 0 : x - R, e = x + R >= gw ? gw - 1 : x + R; i <= e; i++) m = fmaxf(m, spd[y * gw + i]);
            tmp[y * gw + x] = m;
        }
    for (int y = 0; y < gh; y++)
        for (int x = 0; x < gw; x++) {
            float m = 0;
            for (int j = y - R < 0 ? 0 : y - R, e = y + R >= gh ? gh - 1 : y + R; j <= e; j++) m = fmaxf(m, tmp[j * gw + x]);
            vl[y * gw + x] = m;
        }
    // Chebyshev distance (cells) to the nearest visible cell, two passes
    const int BIG = 1 << 20;
    for (int k = 0; k < N; k++) dist[k] = g->vis[k] >= VIS_ON ? 0 : BIG;
    for (int y = 0; y < gh; y++)
        for (int x = 0; x < gw; x++) {
            int *d = &dist[y * gw + x];
            for (int dy = -1; dy <= 0; dy++)
                for (int dx = -1; dx <= 1; dx++) {
                    if (dy == 0 && dx >= 0) continue;
                    int xx = x + dx, yy = y + dy;
                    if (xx < 0 || yy < 0 || xx >= gw) continue;
                    if (dist[yy * gw + xx] + 1 < *d) *d = dist[yy * gw + xx] + 1;
                }
        }
    for (int y = gh - 1; y >= 0; y--)
        for (int x = gw - 1; x >= 0; x--) {
            int *d = &dist[y * gw + x];
            for (int dy = 0; dy <= 1; dy++)
                for (int dx = -1; dx <= 1; dx++) {
                    if (dy == 0 && dx <= 0) continue;
                    int xx = x + dx, yy = y + dy;
                    if (xx < 0 || yy >= gh || xx >= gw) continue;
                    if (dist[yy * gw + xx] + 1 < *d) *d = dist[yy * gw + xx] + 1;
                }
        }
    // faint dye (below 0.5/255) that may sit there by S: box max over the reach
    for (int y = 0; y < gh; y++)
        for (int x = 0; x < gw; x++) {
            unsigned char m = 0;
            for (int i = x - R < 0 ? 0 : x - R, e = x + R >= gw ? gw - 1 : x + R; i <= e; i++) if (g->vis[y * gw + i] > m) m = g->vis[y * gw + i];
            ftmp[y * gw + x] = m;
        }
    for (int y = 0; y < gh; y++)
        for (int x = 0; x < gw; x++) {
            unsigned char m = 0;
            for (int j = y - R < 0 ? 0 : y - R, e = y + R >= gh ? gh - 1 : y + R; j <= e; j++) if (ftmp[j * gw + x] > m) m = ftmp[j * gw + x];
            faint[y * gw + x] = m;
        }
    for (int y = 0; y < gh; y++)
        for (int x = 0; x < gw; x++) {
            const int k = y * gw + x;
''',
        r'''    for (int k = 0; k < N; k++) {
        vl[k] = g->spd[k] / 255.0f * 4.0f * SPEED_RANGE + 0.5f;
        faint[k] = g->vis[k];
    }
    for (int j = 0; j < nspl; j++) {
        const typeof(o->splats[0]) *sp = &o->splats[idx[j]];
        const double py = o->height - sp->y;
        // only the cells its quad can touch
        const int x0 = (int)fmax(0, floor((sp->x - hqv) / cw) - 1), x1 = (int)fmin(gw - 1, floor((sp->x + hqv) / cw) + 1);
        const int y0 = (int)fmax(0, floor((py - hqv) / ch) - 1), y1 = (int)fmin(gh - 1, floor((py + hqv) / ch) + 1);
        for (int y = y0; y <= y1; y++)
            for (int x = x0; x <= x1; x++) {
                double dd;
                CELL_DIST(x, y, sp->x, py, dd);
                if (dd <= hqv) vl[y * gw + x] += sp->speed * (float)exp(-dd * dd / rpx2);
            }
    }
    float smax = 0;
    for (int k = 0; k < N; k++) smax = vl[k] > smax ? vl[k] : smax;
    // Any dye reaching a cell traveled at most CARRY_SAFETY * smax * n px, so a box max of the local
    // speeds over that reach bounds the speed along its way. Likewise the faint dye (below 0.5/255) that
    // may sit there by S.
    const int R = (int)ceil(CARRY_SAFETY * smax * n / cs) + 1;
    window_max(vl, gw, gh, R);
    if (nspl) window_max(faint, gw, gh, R);
    // Chebyshev distance (cells) to the nearest visible cell, two passes
    const int BIG = 1 << 20;
    for (int k = 0; k < N; k++) dist[k] = g->vis[k] >= VIS_ON ? 0 : BIG;
    for (int y = 0; y < gh; y++) {
        int *d = dist + y * gw;
        for (int x = 0; x < gw && y; x++) {
            const int *up = d - gw;
            int m = up[x];
            if (x && up[x - 1] < m) m = up[x - 1];
            if (x + 1 < gw && up[x + 1] < m) m = up[x + 1];
            if (m + 1 < d[x]) d[x] = m + 1;
        }
        for (int x = 1; x < gw; x++) if (d[x - 1] + 1 < d[x]) d[x] = d[x - 1] + 1;
    }
    for (int y = gh - 1; y >= 0; y--) {
        int *d = dist + y * gw;
        for (int x = 0; x < gw && y + 1 < gh; x++) {
            const int *up = d + gw;
            int m = up[x];
            if (x && up[x - 1] < m) m = up[x - 1];
            if (x + 1 < gw && up[x + 1] < m) m = up[x + 1];
            if (m + 1 < d[x]) d[x] = m + 1;
        }
        for (int x = gw - 2; x >= 0; x--) if (d[x + 1] + 1 < d[x]) d[x] = d[x + 1] + 1;
    }
    for (int y = 0; y < gh; y++)
        for (int x = 0; x < gw; x++) {
            const int k = y * gw + x;
            if (mask[k]) continue;  // the other step already shows here
''', 'damage bound')
    rep(r'''    static unsigned char ex[GRID_W * GRID_MAX_H];
    memset(ex, 0, sizeof ex);
    dilate_cells(d->mask, ex, gw, gh, (int)ceil(blur_expand_px / ((double)o->width / gw)),
                 (int)ceil(blur_expand_px / ((double)o->height / gh)));
    int ne = 0;
    for (int k = 0; k < gw * gh; k++) ne += ex[k];
    d->frac_blur = (double)ne / (gw * gh);
''',
        r'''    d->frac_blur = 0;
    if (dbg_stats) {
        static unsigned char ex[GRID_W * GRID_MAX_H];
        memset(ex, 0, sizeof ex);
        dilate_cells(d->mask, ex, gw, gh, (int)ceil(blur_expand_px / ((double)o->width / gw)),
                     (int)ceil(blur_expand_px / ((double)o->height / gh)));
        int ne = 0;
        for (int k = 0; k < gw * gh; k++) ne += ex[k];
        d->frac_blur = (double)ne / (gw * gh);
    }
''', 'damage bound')
    rep(r'''            ok = swap_with_damage(egl_display, o->egl_surface, d.rects, d.nrects);
''',
        r'''            ok = swap_with_damage(egl_display, o->egl_surface, d.rects, fx_join_rects(d.rects, d.nrects, FX_JOIN));
''', 'damage bound')
    rep(r'''    dbg_rects = getenv("CF_DEBUG_RECTS") != NULL;
''',
        r'''    dbg_rects = getenv("CF_DEBUG_RECTS") != NULL;
    dbg_stats = bench_mode || damage_log || getenv("CF_DEBUG");
''', 'damage bound')
if 'static GLuint plasma_program(' not in s:
    rep(r'''#include <EGL/eglext.h>
''',
        r'''#include <EGL/eglext.h>
#include <malloc.h>
''', 'programs and sleep')
    rep(r'''    return p;
}

''',
        r'''    return p;
}

static GLuint plasma_program(int i) {
    if (!programs[i]) {
        const char *srcs[P_COUNT] = {clear_src, splat_src, advection_src, divergence_src, curl_src,
                                     vorticity_src, pressure_src, gradient_subtract_src, display_src, reduce_src, block_max_src,
                                     divergence2_src, pressure2_src, gradient2_src, divergence4_src, pressure4_src,
                                     gradient4_src, display_look_src};
        GLuint vs = compile(GL_VERTEX_SHADER, i == P_SPLAT ? splat_vertex_src : vertex_src);
        programs[i] = link_program(vs, srcs[i]);
        glDeleteShader(vs);
    }
    return programs[i];
}

''', 'programs and sleep')
    rep(r'''    GLuint vs = compile(GL_VERTEX_SHADER, vertex_src);
    GLuint splat_vs = compile(GL_VERTEX_SHADER, splat_vertex_src);
    const char *srcs[P_COUNT] = {clear_src, splat_src, advection_src, divergence_src, curl_src,
                                 vorticity_src, pressure_src, gradient_subtract_src, display_src, reduce_src, block_max_src,
                                 divergence2_src, pressure2_src, gradient2_src, divergence4_src, pressure4_src,
                                 gradient4_src, display_look_src};
    for (int i = 0; i < P_COUNT; i++) programs[i] = link_program(i == P_SPLAT ? splat_vs : vs, srcs[i]);
    glDeleteShader(vs);
    glDeleteShader(splat_vs);
''',
        r'''    // The plasma needs its programs at once. An effect links the few it borrows when it first uses them.
    for (int i = 0; i < P_COUNT && !fx_on(); i++) plasma_program(i);
''', 'programs and sleep')
    rep(r'''    cur_prog = programs[p];
''',
        r'''    cur_prog = plasma_program(p);
''', 'programs and sleep')
    rep(r'''    fprintf(stderr, "cursor-fluid: config reloaded (looks and knobs apply now; grid sizes and layer at the next start)\n");
}

''',
        r'''    fprintf(stderr, "cursor-fluid: config reloaded (looks and knobs apply now; grid sizes and layer at the next start)\n");
}

// Asleep for half a minute with every surface gone: give back what a first frame does not need. The driver lets go
// of buffers it keeps for reuse only when it draws and frees again later, so an effect's go in three small steps.
// The plasma keeps them, it would wait for them on waking. The compiler's tables are only needed to compile.
#define TIDY_STEPS 3
static void tidy_asleep(int left) {
    if (!eglMakeCurrent(egl_display, EGL_NO_SURFACE, EGL_NO_SURFACE, egl_context)) return;
    if (fx_on() && gl_ready) {
        GLuint tex, fb = make_rgba8_target(256, 256, &tex);
        glDisable(GL_SCISSOR_TEST);
        glDisable(GL_BLEND);
        glViewport(0, 0, 256, 256);
        use(P_CLEAR);
        blit(fb);
        glFinish();
        glBindFramebuffer(GL_FRAMEBUFFER, 0);
        glDeleteFramebuffers(1, &fb);
        glDeleteTextures(1, &tex);
        glFinish();
    }
    if (left == 1) glReleaseShaderCompiler();
    eglMakeCurrent(egl_display, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
    if (left == 1) malloc_trim(0);
}

''', 'programs and sleep')
    rep(r'''    bool stroking = false;  // the pointer moved between the last two samples
''',
        r'''    bool stroking = false;  // the pointer moved between the last two samples
    int tidy_left = 0;      // steps of tidy_asleep() owed since something was last drawn
''', 'programs and sleep')
    rep(r'''        struct timespec wait = {.tv_sec = timeout / 1000, .tv_nsec = (timeout % 1000) * 1000000L};
        int r = ppoll(&pfd, 1, park ? NULL : &wait, &previous);
''',
        r'''        if (any_active) tidy_left = TIDY_STEPS;
        if (park && tidy_left) timeout = tidy_left == TIDY_STEPS ? 30000 : 2000;
        struct timespec wait = {.tv_sec = timeout / 1000, .tv_nsec = (timeout % 1000) * 1000000L};
        int r = ppoll(&pfd, 1, park && !tidy_left ? NULL : &wait, &previous);
        if (park && tidy_left && r == 0) tidy_asleep(tidy_left--);
''', 'programs and sleep')
if "double look_until" not in s:  # 15. a pointer moved by a program right after the start
    rep(r'''    int wl_fd = wl_display_get_fd(display);

    while (running) {''',
        r'''    int wl_fd = wl_display_get_fd(display);
    // A pointer moved by a program is no input and wakes nobody. Sleeping before it was seen to move once would miss
    // it altogether, so keep looking, four times a second, until it moves or half a minute has passed.
    double look_until = now_s() + 30.0;

    while (running) {''', 'start')
    rep(r'''                    if (moved) {
                        if (!o->has_last) {''',
        r'''                    if (moved) {
                        look_until = 0;
                        if (!o->has_last) {''', 'start')
    rep(r'''        bool park = input_idle && !bench_mode && !any_active && sampled && !geometry_dirty;
''',
        r'''        bool park = input_idle && !bench_mode && !any_active && sampled && !geometry_dirty;
        if (park && now_s() < look_until) {
            park = false;
            next_poll = now_s() + 0.25;
            timeout = 250;
        }
''', 'start')
if "hyprland_surface_manager_v1 *hypr" not in s:  # 16. the empty parent is not drawn
    rep(r'''#include "viewporter-client-protocol.h"
''',
        r'''#include "viewporter-client-protocol.h"
#include "hyprland-surface-v1-client-protocol.h"
''', 'empty parent')
    rep(r'''static struct wp_viewporter *viewporter;
''',
        r'''static struct wp_viewporter *viewporter;
static struct hyprland_surface_manager_v1 *hypr_surfaces;
''', 'empty parent')
    rep(r'''    struct wl_surface *layer_parent;
''',
        r'''    struct wl_surface *layer_parent;
    struct hyprland_surface_v1 *parent_hint;
''', 'empty parent')
    rep(r'''    if (o->parent_viewport) wp_viewport_destroy(o->parent_viewport);
    if (o->layer_parent)''',
        r'''    if (o->parent_viewport) wp_viewport_destroy(o->parent_viewport);
    if (o->parent_hint) hyprland_surface_v1_destroy(o->parent_hint);
    if (o->layer_parent)''', 'empty parent')
    rep(r'''    o->parent_viewport = NULL;
    o->layer_parent = NULL;
''',
        r'''    o->parent_viewport = NULL;
    o->parent_hint = NULL;
    o->layer_parent = NULL;
''', 'empty parent')
    rep(r'''    o->surface = child;
    o->subsurface = role;
''',
        r'''    o->surface = child;
    o->subsurface = role;
    // The parent has nothing to show, yet Hyprland blends it over everything the effect touches. Say that all its
    // visible pixels lie outside its one-pixel buffer (an empty region would mean "not known"), and it is left out.
    if (hypr_surfaces) {
        struct wl_region *outside = wl_compositor_create_region(compositor);
        wl_region_add(outside, 1, 1, 1, 1);
        o->parent_hint = hyprland_surface_manager_v1_get_hyprland_surface(hypr_surfaces, o->layer_parent);
        hyprland_surface_v1_set_visible_region(o->parent_hint, outside);
        wl_region_destroy(outside);
    }
''', 'empty parent')
    rep(r'''        viewporter = wl_registry_bind(r, name, &wp_viewporter_interface, 1);
''',
        r'''        viewporter = wl_registry_bind(r, name, &wp_viewporter_interface, 1);
    } else if (version >= 2 && !strcmp(iface, hyprland_surface_manager_v1_interface.name)) {
        hypr_surfaces = wl_registry_bind(r, name, &hyprland_surface_manager_v1_interface, 2);
''', 'empty parent')
# 17. trying on (effects/tryon.h)
if 'effects/tryon.h' not in s:
    rep('#include "effects/fx.h"  // HyprBro mouse effects (fluid/EFFECTS.md)\n',
        '#include "effects/fx.h"  // HyprBro mouse effects (fluid/EFFECTS.md)\n'
        '#include "effects/tryon.h"  // HyprBro: what Studio is trying on\n', 'trying on')
    rep('    FILE *f = fopen(paths[pi], "r");\n',
        '    FILE *f = tryon_open(pi, paths[pi]);\n', 'trying on')
    rep('    fprintf(stderr, "cursor-fluid: config reloaded (looks and knobs apply now; grid sizes and layer at the next start)\\n");\n',
        '    if (!tryon.worn)  // a drag reloads many times a second\n'
        '        fprintf(stderr, "cursor-fluid: config reloaded (looks and knobs apply now; grid sizes and layer at the next start)\\n");\n', 'trying on')
    rep('    if (getenv("CF_BENCH_SPEED")) bench_speed = atof(getenv("CF_BENCH_SPEED"));\n',
        '    if (getenv("CF_BENCH_SPEED")) bench_speed = atof(getenv("CF_BENCH_SPEED"));\n'
        '    if (!bench_mode) tryon_listen();\n', 'trying on')
    rep('''        if (reload_pending) {  // HyprBro
            reload_pending = 0;
            reload_config();
        }
''',
        '''        bool hup = reload_pending;  // HyprBro
        if (hup) reload_pending = 0;
        if (tryon_due(hup)) {
            reload_config();
            tryon_shown();
        }
''', 'trying on')
    rep('''        int r = ppoll(&pfd, 1, park && !tidy_left ? NULL : &wait, &previous);
''',
        '''        struct pollfd fds[3] = {pfd, {.fd = tryon.door, .events = POLLIN}, {.fd = tryon.hand, .events = POLLIN}};
        int r = ppoll(fds, 3, park && !tidy_left ? NULL : &wait, &previous);
        pfd = fds[0];
        if (r > 0) tryon_tend(fds[1].revents, fds[2].revents);
''', 'trying on')
    rep('''    if (!idle_watch && idle_seat && idle_notifier) {
''',
        '''    // Show Off moves its private cursor through compositor dispatch.
    // These warps never resume an input-idle seat. Keep sampling them.
    if (!idle_watch && idle_seat && idle_notifier && !getenv("HYPRBRO_SHOWOFF_STAGE")) {
''', 'show off')
# 18. tone = pair: a two-color palette stays two colors where the dyes overlap (the Two-Tone pointer's trail)
if 'tone_pair' not in s:
    rep('''    bool tone_hue;               // tone = hue: piled-up color keeps its hue; clip (original): channels clip
''',
        '''    bool tone_hue;               // tone = hue: piled-up color keeps its hue; clip (original): channels clip
    bool tone_pair;              // tone = pair: hue, and where two palette colors overlap the stronger one shows
''', 'two-color dye')
    rep('''cfg.tone_hue = !strcasecmp(v, "hue");
''',
        '''cfg.tone_pair = !strcasecmp(v, "pair"), cfg.tone_hue = cfg.tone_pair || !strcasecmp(v, "hue");
''', 'two-color dye')
    rep('''    "uniform float deep;\\n"
    "void main () {\\n"
    "    vec3 C = texture(uTexture, vUv).rgb;\\n"
''',
        '''    "uniform float deep; uniform float pairTone; uniform vec3 pairA; uniform vec3 pairB;\\n"
    "void main () {\\n"
    "    vec3 C = texture(uTexture, vUv).rgb;\\n"
''', 'two-color dye')
    rep('''    "    m = max(C.r, max(C.g, C.b));\\n"
    "    if (contrast != 1.0)''',
        '''    "    m = max(C.r, max(C.g, C.b));\\n"
    // Two dyes add up to a third color. How much of each is here says which one shows, with a dark fold between them.
    "    if (pairTone > 0.5) {\\n"
    "        float aa = dot(pairA, pairA), bb = dot(pairB, pairB), ab = dot(pairA, pairB);\\n"
    "        float ca = dot(C, pairA), cb = dot(C, pairB);\\n"
    "        float a = max(ca * bb - cb * ab, 0.0), b = max(cb * aa - ca * ab, 0.0);\\n"
    "        float s = smoothstep(0.40, 0.60, b / max(a + b, 1e-6));\\n"
    "        C = mix(pairA, pairB, s) * m * (1.0 - 2.2 * s * (1.0 - s));\\n"
    "        m = max(C.r, max(C.g, C.b));\\n"
    "    }\\n"
    "    if (contrast != 1.0)''', 'two-color dye')
    rep('''static GLuint display_fb = 0;  // 0 = the window''',
        '''static float pal[16][3];  // HyprBro looks: the brush colors (parse_palette)
static int pal_n;
static void parse_palette(void);
static GLuint display_fb = 0;  // 0 = the window''', 'two-color dye')
    rep('''        glUniform1f(U("hueTone"), cfg.tone_hue ? 1.0f : 0.0f);
''',
        '''        glUniform1f(U("hueTone"), cfg.tone_hue ? 1.0f : 0.0f);
        if (cfg.tone_pair && pal_n < 0) parse_palette();
        const bool pair = cfg.tone_pair && pal_n == 2;
        glUniform1f(U("pairTone"), pair ? 1.0f : 0.0f);
        if (pair) glUniform3fv(U("pairA"), 1, pal[0]), glUniform3fv(U("pairB"), 1, pal[1]);
''', 'two-color dye')
open(path, "w").write(s)
print("apply-hyprbro-patches: follow_send, level overlay, looks, reload in place, mouse effects, trying on, two-color dye")
