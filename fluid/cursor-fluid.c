// cursor-fluid: a native Wayland port of the "Colorful Fluid Animation" Wallpaper Engine
// wallpaper (itself based on Pavel Dobryakov's WebGL fluid simulation, MIT licensed; see
// reference/LICENSE). It draws a transparent layer between the wallpaper and the windows,
// follows Hyprland's global cursor position (so it keeps tracking while the cursor is over
// windows), and stops rendering entirely once the mouse is still and the dye has faded.
//
// v2 (2026-11-24): same look, less GPU, fewer frames for the compositor.
//  - Cursor splats are blended into the textures over a quad around the cursor, instead of
//    copying the whole velocity and dye textures twice per splat.
//  - The pressure fade pass is folded into the first Jacobi iteration (one full pass less).
//    (Fusing two Jacobi iterations per pass was tried: slower on Iris Xe, texture fetches dominate.)
//  - A tiny GPU reduction, read back asynchronously through pixel buffers (no stalls), reports how
//    bright the dye still is and how fast the visible dye moves. After the cursor stops, the frame
//    rate steps down to 30 and then 20 fps as the motion slows (the simulation keeps its 60 Hz
//    steps; in the dim, slow tail three steps are merged into one), and the surface is removed as
//    soon as nothing brighter than 1/255 is left, instead of after a fixed timeout.
//    This matters most: on a monitor with translucent blurred windows every frame makes Hyprland
//    re-blur and redraw the whole monitor, which costs several times more than the simulation.
//  - render_scale = adaptive: while windows cover a monitor the plasma is only seen through their
//    blur, so the final pass renders at the dye grid's resolution there and the compositor stretches
//    it (looks the same behind the glass, about a third less work); on an uncovered desktop it stays
//    at full resolution. render_scale = auto does that everywhere (the fine shading softens).
//  - covered_fps (v3): behind covering windows the plasma presents 30 frames per second instead of
//    60 (every sim step still runs; only every other one is shown, through the blur).
//  - --bench / --profile for measuring, CF_DEBUG=1 to log the frame-rate decisions.
//
// v4 (2026-11-24): same pixels, bit for bit.
//  - Damage: frames are still drawn in full, but only what can have changed since the previous
//    frame is reported (eglSwapBuffersWithDamage), bounded from the readback grid (see "damage").
//    Groundwork for a compositor plugin: stock Hyprland 0.57 damages the whole bottom layer anyway.
//  - Packed pressure solve: four cells per RGBA16F texel in divergence/pressure (6 fetches instead
//    of 20 per four cells in every Jacobi pass): simulation step 0.50 -> 0.35 ms on Iris Xe.
//
// v5 (2026-11-25): opacity_scaling (off unless set in the config).
//  - Behind windows the plasma is only seen through Hyprland's blur, at (1 - opacity) strength. Per
//    monitor, the lowest opacity among the covering windows (read from Hyprland: options, focus and
//    per-window getprop, one batched request) picks a level: fewer frames from 0.70, and from 0.85
//    a coarser dye grid as well (384/352/256). Levels were measured offscreen through a port of
//    Hyprland's Kawase shaders: at most 2 levels of 255 after compositing. An opaque fullscreen
//    window removes the surface. app_opacity names apps with their own translucent background.

#define _GNU_SOURCE
#include <EGL/egl.h>
#include <EGL/eglext.h>
#include <malloc.h>
#include <GLES3/gl3.h>
#include <GLES2/gl2ext.h>
#include <ctype.h>
#include <errno.h>
#include <math.h>
#include <poll.h>
#include <signal.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/mman.h>
#include <sys/time.h>
#include <sys/un.h>
#include <time.h>
#include <unistd.h>
#include <wayland-client.h>
#include <wayland-egl.h>

#include "ext-idle-notify-v1-client-protocol.h"
#include "viewporter-client-protocol.h"
#include "hyprland-surface-v1-client-protocol.h"
#include "wlr-layer-shell-unstable-v1-client-protocol.h"

// ---------------------------------------------------------------- configuration

static struct {
    int sim_resolution;          // velocity/pressure grid (short side)
    int dye_resolution;          // color grid (short side)
    float density_dissipation;   // per step; higher = colors linger longer
    float velocity_dissipation;  // per step; higher = motion carries further
    float pressure_dissipation;
    int pressure_iterations;
    float curl;                  // vorticity (swirliness)
    float splat_radius;          // size of the brush around the cursor
    float splat_force;           // how hard cursor motion pushes the fluid
    float color_intensity;       // brightness of each splat (original: 0.15)
    float opacity;               // overall opacity of the effect
    bool shading;
    int fps;                     // render rate while active (simulation always steps at ~60 Hz)
    int fade_fps;                // lowest render rate while the colors fade after the cursor stops
    int covered_fps;             // top render rate while windows cover the monitor (seen only through their blur)
    float render_scale;          // fraction of logical resolution; -1 = auto (dye grid), -2 = adaptive
    float idle_seconds;          // stop rendering this long after the last movement (upper bound)
    int idle_poll_hz;            // cursor polling rate while idle
    bool pause_in_fullscreen;
    bool pause_for_games;        // no effect while a Steam game window is open
    char layer[16];              // "bottom" (above wallpaper, below windows) or "background"
    bool damage;                 // v4: report only the changed region to the compositor
    bool follow_send;            // HyprBro: off while the Send level is locked-in (a game runs)
    char send_file[512];         // HyprBro Send level file ("" = $XDG_STATE_HOME/hyprbro/send)
    bool opacity_scaling;        // v5: behind windows, lower the dye/frame rate as far as their opacity hides it
    char app_opacity[512];       // v5: "Class:0.8 Other:0.9": apps that draw their own translucent background
    // HyprBro looks (fluid/looks.toml). All at their defaults = the original look and display shader.
    char palette[256];           // "" or "rainbow" = random full-saturation hues; else "#rrggbb ..." brush colors
    double color_every;          // seconds between brush color changes (original: 0.1)
    float color_walk;            // 0 = random pick (original); > 0 = step this far along the palette per change
    bool tone_hue;               // tone = hue: piled-up color keeps its hue; clip (original): channels clip
    bool tone_pair;              // tone = pair: hue, and where two palette colors overlap the stronger one shows
    float contrast;              // >= 1: brightness falls off faster from the cores (thinner, sharper)
    float core;                  // 0..1: dye piled up past full strength burns white
    float body;                  // 0..1: smoked glass, the dye darkens what is behind it
    float sheen;                 // 0..1: neon light catching the fluid's folds
    float deep;                  // 0..1: dense dye goes dark (ink), its thin fringes keep their glow
} cfg = {
    // Defaults = the user's Wallpaper Engine settings on Windows (Monitor0) on top of the
    // wallpaper's own defaults.
    .sim_resolution = 256,
    .dye_resolution = 512,
    .density_dissipation = 0.986f,
    .velocity_dissipation = 0.981f,
    .pressure_dissipation = 0.79f,
    .pressure_iterations = 20,
    .curl = 50.0f,
    .splat_radius = 1.0f,
    .splat_force = 5.0f,
    .color_intensity = 0.15f,
    .opacity = 1.0f,
    .shading = true,
    .fps = 60,
    .fade_fps = 20,
    .covered_fps = 30,
    .render_scale = 1.0f,
    .idle_seconds = 9.0f,
    .idle_poll_hz = 20,
    .pause_in_fullscreen = true,
    .pause_for_games = true,
    .layer = "bottom",
    .damage = true,
    .follow_send = true,
    .send_file = "",
    .opacity_scaling = false,
    .app_opacity = "",
    .palette = "",
    .color_every = 0.1,
    .color_walk = 0.0f,
    .tone_hue = false,
    .contrast = 1.0f,
    .core = 0.0f,
    .body = 0.0f,
    .sheen = 0.0f,
    .deep = 0.0f,
};

#include "effects/fx.h"  // HyprBro mouse effects (fluid/EFFECTS.md)
#include "effects/tryon.h"  // HyprBro: what Studio is trying on

static void trim(char *s) {
    char *e = s + strlen(s);
    while (e > s && isspace((unsigned char)e[-1])) *--e = 0;
    char *b = s;
    while (*b && isspace((unsigned char)*b)) b++;
    memmove(s, b, strlen(b) + 1);
}

static bool parse_bool(const char *v) {
    return !strcasecmp(v, "1") || !strcasecmp(v, "true") || !strcasecmp(v, "yes") || !strcasecmp(v, "on");
}

static void load_config(void) {
    fx_config_reset();  // HyprBro effects
    char path[512];
    const char *xdg = getenv("XDG_CONFIG_HOME");
    if (xdg && *xdg)
        snprintf(path, sizeof path, "%s/cursor-fluid/config", xdg);
    else
        snprintf(path, sizeof path, "%s/.config/cursor-fluid/config", getenv("HOME") ? getenv("HOME") : ".");
    // HyprBro: then the Send level overlay next to it (config.level, written by fluid/hooks/send for chill)
    // HyprBro looks: between the two, the look `bro plasma set` writes (config.look)
    char level_path[600], look_path[600], effect_path[600];
    snprintf(level_path, sizeof level_path, "%s.level", path);
    snprintf(look_path, sizeof look_path, "%s.look", path);
    snprintf(effect_path, sizeof effect_path, "%s.effect", path);  // HyprBro effects: bro set mouse ...
    const char *paths[4] = {path, look_path, effect_path, level_path};
    for (int pi = 0; pi < 4; pi++) {
    FILE *f = tryon_open(pi, paths[pi]);
    if (!f) continue;
    char line[256];
    while (fgets(line, sizeof line, f)) {
        char *hash = strchr(line, '#');
        if (hash) *hash = 0;
        char *eq = strchr(line, '=');
        if (!eq) continue;
        *eq = 0;
        char *k = line, *v = eq + 1;
        trim(k);
        trim(v);
        if (!*k) continue;
#define F(name) else if (!strcmp(k, #name)) cfg.name = strtof(v, NULL)
#define I(name) else if (!strcmp(k, #name)) cfg.name = atoi(v)
#define B(name) else if (!strcmp(k, #name)) cfg.name = parse_bool(v)
        if (0) {}
        I(sim_resolution); I(dye_resolution); F(density_dissipation); F(velocity_dissipation);
        F(pressure_dissipation); I(pressure_iterations); F(curl); F(splat_radius); F(splat_force);
        F(color_intensity); F(opacity); B(shading); I(fps); I(fade_fps); I(covered_fps); F(idle_seconds);
        I(idle_poll_hz); B(pause_in_fullscreen); B(pause_for_games); B(damage); B(follow_send); B(opacity_scaling);
        else if (!strcmp(k, "render_scale"))
            cfg.render_scale = !strcasecmp(v, "auto") ? -1.0f : !strcasecmp(v, "adaptive") ? -2.0f : strtof(v, NULL);
        else if (!strcmp(k, "layer")) snprintf(cfg.layer, sizeof cfg.layer, "%s", v);
        else if (!strcmp(k, "send_file")) snprintf(cfg.send_file, sizeof cfg.send_file, "%s", v);
        else if (!strcmp(k, "app_opacity")) snprintf(cfg.app_opacity, sizeof cfg.app_opacity, "%s", v);
        else if (!strcmp(k, "palette")) snprintf(cfg.palette, sizeof cfg.palette, "%s", v);  // HyprBro looks
        else if (!strcmp(k, "tone")) cfg.tone_pair = !strcasecmp(v, "pair"), cfg.tone_hue = cfg.tone_pair || !strcasecmp(v, "hue");
        else if (!strcmp(k, "color_every")) cfg.color_every = strtod(v, NULL);
        F(color_walk); F(contrast); F(core); F(body); F(sheen); F(deep);
        else if (fx_config_key(k, v)) {}  // HyprBro effects: effect, send_level, <effect>.<param>
        else fprintf(stderr, "cursor-fluid: unknown config key '%s'\n", k);
#undef F
#undef I
#undef B
    }
    fclose(f);
    } // HyprBro: config, then config.level
    if (cfg.fps < 5) cfg.fps = 5;
    if (cfg.fps > 240) cfg.fps = 240;
    if (cfg.render_scale > 0 && (cfg.render_scale < 0.2f || cfg.render_scale > 1.0f)) cfg.render_scale = 1.0f;
    if (cfg.render_scale <= 0 && cfg.render_scale != -1.0f && cfg.render_scale != -2.0f) cfg.render_scale = 1.0f;
    if (cfg.fade_fps < 10) cfg.fade_fps = 10;
    if (cfg.fade_fps > cfg.fps) cfg.fade_fps = cfg.fps;
    if (cfg.covered_fps <= 0 || cfg.covered_fps > cfg.fps) cfg.covered_fps = cfg.fps;
    if (cfg.covered_fps < 10) cfg.covered_fps = 10;
    if (cfg.idle_poll_hz < 1) cfg.idle_poll_hz = 1;
    if (cfg.pressure_iterations < 1) cfg.pressure_iterations = 1;
    if (cfg.color_every < 0.016) cfg.color_every = 0.016;  // HyprBro looks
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

// ---------------------------------------------------------------- small utilities

static double now_s(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts.tv_sec + ts.tv_nsec / 1e9;
}

static float frand(void) { return (float)rand() / (float)RAND_MAX; }

static volatile sig_atomic_t running = 1;
static void on_signal(int sig) { (void)sig; running = 0; }
static volatile sig_atomic_t reload_pending = 0;  // HyprBro: SIGHUP = re-read the config files
static void on_hup(int sig) { (void)sig; reload_pending = 1; }

// ---------------------------------------------------------------- Hyprland IPC

static int hypr_request(const char *req, char *out, size_t outsz) {
    const char *sig = getenv("HYPRLAND_INSTANCE_SIGNATURE");
    const char *rt = getenv("XDG_RUNTIME_DIR");
    if (!sig || !rt || outsz < 2) return -1;
    struct sockaddr_un addr = {.sun_family = AF_UNIX};
    if (snprintf(addr.sun_path, sizeof addr.sun_path, "%s/hypr/%s/.socket.sock", rt, sig) >= (int)sizeof addr.sun_path)
        return -1;
    int fd = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0);
    if (fd < 0) return -1;
    struct timeval tv = {.tv_sec = 0, .tv_usec = 200000};
    setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof tv);
    setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, &tv, sizeof tv);
    if (connect(fd, (struct sockaddr *)&addr, sizeof addr) != 0) {
        close(fd);
        return -1;
    }
    if (send(fd, req, strlen(req), MSG_NOSIGNAL) < 0) {
        close(fd);
        return -1;
    }
    shutdown(fd, SHUT_WR);
    size_t n = 0;
    ssize_t r;
    while (n < outsz - 1 && (r = recv(fd, out + n, outsz - 1 - n, 0)) > 0) n += (size_t)r;
    out[n] = 0;
    close(fd);
    return (int)n;
}

// Find the value of a key that sits directly inside the object starting at s (depth 1).
static const char *json_key(const char *s, const char *e, const char *key) {
    int depth = 0;
    size_t klen = strlen(key);
    for (const char *p = s; p < e; p++) {
        char c = *p;
        if (c == '"') {
            const char *ks = p + 1, *ke = ks;
            while (ke < e && *ke != '"') {
                if (*ke == '\\') ke++;
                ke++;
            }
            if (depth == 1) {
                const char *q = ke + 1;
                while (q < e && isspace((unsigned char)*q)) q++;
                if (q < e && *q == ':' && (size_t)(ke - ks) == klen && !strncmp(ks, key, klen)) {
                    q++;
                    while (q < e && isspace((unsigned char)*q)) q++;
                    return q;
                }
            }
            p = ke;
            continue;
        }
        if (c == '{' || c == '[') depth++;
        else if (c == '}' || c == ']') depth--;
    }
    return NULL;
}

static bool json_num(const char *s, const char *e, const char *key, double *out) {
    const char *v = json_key(s, e, key);
    if (!v) return false;
    char *end;
    double d = strtod(v, &end);
    if (end == v) return false;
    *out = d;
    return true;
}

static bool json_str(const char *s, const char *e, const char *key, char *out, size_t outsz) {
    const char *v = json_key(s, e, key);
    if (!v || *v != '"') return false;
    v++;
    size_t n = 0;
    while (v < e && *v != '"' && n + 1 < outsz) out[n++] = *v++;
    out[n] = 0;
    return true;
}

static bool json_bool(const char *s, const char *e, const char *key, bool *out) {
    const char *v = json_key(s, e, key);
    if (!v) return false;
    *out = !strncmp(v, "true", 4);
    return true;
}

// ---------------------------------------------------------------- GL programs

static const char *vertex_src =
    "#version 300 es\n"
    "precision highp float;\n"
    "layout(location = 0) in vec2 aPosition;\n"
    "out vec2 vUv; out vec2 vL; out vec2 vR; out vec2 vT; out vec2 vB;\n"
    "uniform vec2 texelSize;\n"
    "void main () {\n"
    "    vUv = aPosition * 0.5 + 0.5;\n"
    "    vL = vUv - vec2(texelSize.x, 0.0);\n"
    "    vR = vUv + vec2(texelSize.x, 0.0);\n"
    "    vT = vUv + vec2(0.0, texelSize.y);\n"
    "    vB = vUv - vec2(0.0, texelSize.y);\n"
    "    gl_Position = vec4(aPosition, 0.0, 1.0);\n"
    "}\n";

#define FRAG_HEADER                                                                                \
    "#version 300 es\nprecision highp float;\nprecision highp sampler2D;\n"                       \
    "in vec2 vUv; in vec2 vL; in vec2 vR; in vec2 vT; in vec2 vB;\nout vec4 fragColor;\n"

static const char *clear_src = FRAG_HEADER
    "uniform sampler2D uTexture; uniform float value;\n"
    "void main () { fragColor = value * texture(uTexture, vUv); }\n";

// Splats are drawn as a quad around the point and added to the target with blending, so the rest
// of the texture is no longer copied. The quad ends where the Gaussian has fallen to ~1e-6 of its
// peak, far below what a half-float next to real values (or an 8-bit screen) can show.
static const char *splat_vertex_src =
    "#version 300 es\n"
    "precision highp float;\n"
    "layout(location = 0) in vec2 aPosition;\n"
    "uniform vec4 rect;\n"
    "out vec2 vUv;\n"
    "void main () {\n"
    "    vUv = mix(rect.xy, rect.zw, aPosition * 0.5 + 0.5);\n"
    "    gl_Position = vec4(vUv * 2.0 - 1.0, 0.0, 1.0);\n"
    "}\n";

static const char *splat_src =
    "#version 300 es\nprecision highp float;\nin vec2 vUv;\nout vec4 fragColor;\n"
    "uniform float aspectRatio; uniform vec3 color; uniform vec2 point; uniform float radius;\n"
    "void main () {\n"
    "    vec2 p = vUv - point.xy;\n"
    "    p.x *= aspectRatio;\n"
    "    fragColor = vec4(exp(-dot(p, p) / radius) * color, 0.0);\n"
    "}\n";

static const char *advection_src = FRAG_HEADER
    "uniform sampler2D uVelocity; uniform sampler2D uSource; uniform vec2 texelSize;\n"
    "uniform float dt; uniform float dissipation;\n"
    "void main () {\n"
    "    vec2 coord = vUv - dt * texture(uVelocity, vUv).xy * texelSize;\n"
    "    fragColor = dissipation * texture(uSource, coord);\n"
    "    fragColor.a = 1.0;\n"
    "}\n";

static const char *divergence_src = FRAG_HEADER
    "uniform sampler2D uVelocity;\n"
    "void main () {\n"
    "    float L = texture(uVelocity, vL).x;\n"
    "    float R = texture(uVelocity, vR).x;\n"
    "    float T = texture(uVelocity, vT).y;\n"
    "    float B = texture(uVelocity, vB).y;\n"
    "    vec2 C = texture(uVelocity, vUv).xy;\n"
    "    if (vL.x < 0.0) { L = -C.x; }\n"
    "    if (vR.x > 1.0) { R = -C.x; }\n"
    "    if (vT.y > 1.0) { T = -C.y; }\n"
    "    if (vB.y < 0.0) { B = -C.y; }\n"
    "    float div = 0.5 * (R - L + T - B);\n"
    "    fragColor = vec4(div, 0.0, 0.0, 1.0);\n"
    "}\n";

static const char *curl_src = FRAG_HEADER
    "uniform sampler2D uVelocity;\n"
    "void main () {\n"
    "    float L = texture(uVelocity, vL).y;\n"
    "    float R = texture(uVelocity, vR).y;\n"
    "    float T = texture(uVelocity, vT).x;\n"
    "    float B = texture(uVelocity, vB).x;\n"
    "    float vorticity = R - L - T + B;\n"
    "    fragColor = vec4(0.5 * vorticity, 0.0, 0.0, 1.0);\n"
    "}\n";

static const char *vorticity_src = FRAG_HEADER
    "uniform sampler2D uVelocity; uniform sampler2D uCurl; uniform float curl; uniform float dt;\n"
    "void main () {\n"
    "    float L = texture(uCurl, vL).x;\n"
    "    float R = texture(uCurl, vR).x;\n"
    "    float T = texture(uCurl, vT).x;\n"
    "    float B = texture(uCurl, vB).x;\n"
    "    float C = texture(uCurl, vUv).x;\n"
    "    vec2 force = 0.5 * vec2(abs(T) - abs(B), abs(R) - abs(L));\n"
    "    force /= length(force) + 0.0001;\n"
    "    force *= curl * C;\n"
    "    force.y *= -1.0;\n"
    "    vec2 vel = texture(uVelocity, vUv).xy;\n"
    "    fragColor = vec4(vel + force * dt, 0.0, 1.0);\n"
    "}\n";

// 'scale' folds the original's separate pressure fade pass (pressure *= pressure_dissipation) into
// the first Jacobi iteration; it is 1.0 for the others.
static const char *pressure_src = FRAG_HEADER
    "uniform sampler2D uPressure; uniform sampler2D uDivergence; uniform float scale;\n"
    "void main () {\n"
    "    float L = texture(uPressure, vL).x;\n"
    "    float R = texture(uPressure, vR).x;\n"
    "    float T = texture(uPressure, vT).x;\n"
    "    float B = texture(uPressure, vB).x;\n"
    "    float divergence = texture(uDivergence, vUv).x;\n"
    "    float pressure = (scale * (L + R + B + T) - divergence) * 0.25;\n"
    "    fragColor = vec4(pressure, 0.0, 0.0, 1.0);\n"
    "}\n";

static const char *gradient_subtract_src = FRAG_HEADER
    "uniform sampler2D uPressure; uniform sampler2D uVelocity;\n"
    "void main () {\n"
    "    float L = texture(uPressure, vL).x;\n"
    "    float R = texture(uPressure, vR).x;\n"
    "    float T = texture(uPressure, vT).x;\n"
    "    float B = texture(uPressure, vB).x;\n"
    "    vec2 velocity = texture(uVelocity, vUv).xy;\n"
    "    velocity.xy -= vec2(R - L, T - B);\n"
    "    fragColor = vec4(velocity, 0.0, 1.0);\n"
    "}\n";

// Display: premultiplied output for a transparent surface (alpha = brightest channel), with the
// original's optional shading. 'opacity' scales the whole effect.
static const char *display_src = FRAG_HEADER
    "uniform sampler2D uTexture; uniform vec2 texelSize; uniform float shading; uniform float opacity;\n"
    "void main () {\n"
    "    vec3 C = texture(uTexture, vUv).rgb;\n"
    "    if (shading > 0.5) {\n"
    "        vec3 L = texture(uTexture, vL).rgb;\n"
    "        vec3 R = texture(uTexture, vR).rgb;\n"
    "        vec3 T = texture(uTexture, vT).rgb;\n"
    "        vec3 B = texture(uTexture, vB).rgb;\n"
    "        float dx = length(R) - length(L);\n"
    "        float dy = length(T) - length(B);\n"
    "        vec3 n = normalize(vec3(dx, dy, length(texelSize)));\n"
    "        float diffuse = clamp(dot(n, vec3(0.0, 0.0, 1.0)) + 0.7, 0.7, 1.0);\n"
    "        C *= diffuse;\n"
    "    }\n"
    "    C = clamp(C, 0.0, 1.0) * opacity;\n"
    "    float a = max(C.r, max(C.g, C.b));\n"
    "    fragColor = vec4(C, a);\n"
    "}\n";

// HyprBro looks: the display with tone and light. Same premultiplied output as display_src; used only when a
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
    "uniform float deep; uniform float pairTone; uniform vec3 pairA; uniform vec3 pairB;\n"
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
    // Two dyes add up to a third color. How much of each is here says which one shows, with a dark fold between them.
    "    if (pairTone > 0.5) {\n"
    "        float aa = dot(pairA, pairA), bb = dot(pairB, pairB), ab = dot(pairA, pairB);\n"
    "        float ca = dot(C, pairA), cb = dot(C, pairB);\n"
    "        float a = max(ca * bb - cb * ab, 0.0), b = max(cb * aa - ca * ab, 0.0);\n"
    "        float s = smoothstep(0.40, 0.60, b / max(a + b, 1e-6));\n"
    "        C = mix(pairA, pairB, s) * m * (1.0 - 2.2 * s * (1.0 - s));\n"
    "        m = max(C.r, max(C.g, C.b));\n"
    "    }\n"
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

// Visibility/speed grid: each texel of a small target is the maximum over one screen cell of the
// dye as displayed (brightest channel x opacity) and of the fluid speed, weighted by how bright the
// dye moving there is (full weight from 25% brightness up: motion of faint dye can't judder
// visibly). It is read back asynchronously (no stall) to pick the frame rate and to notice when
// everything has faded out.
static const char *reduce_src =
    "#version 300 es\nprecision highp float;\nprecision highp sampler2D;\nout vec4 fragColor;\n"
    "uniform sampler2D uDye; uniform sampler2D uVelocity; uniform vec2 cellUv; uniform int samples;\n"
    "uniform float opacity; uniform float speedScale; uniform ivec2 dyeSize; uniform ivec2 gridSize;\n"
    "uniform sampler2D uBlock; uniform int blk;\n"
    "void main () {\n"
    "    vec2 origin = floor(gl_FragCoord.xy) * cellUv;\n"
    "    float vis = 0.0, spd = 0.0, vmax = 0.0;\n"
    "    for (int j = 0; j < samples; j++) {\n"
    "        for (int i = 0; i < samples; i++) {\n"
    "            vec2 uv = origin + (vec2(float(i), float(j)) + 0.5) / float(samples) * cellUv;\n"
    "            vec3 c = texture(uDye, uv).rgb;\n"
    "            float b = max(c.r, max(c.g, c.b)) * opacity;\n"
    "            vis = max(vis, b);\n"
    "            float v = length(texture(uVelocity, uv).xy);\n"
    "            spd = max(spd, v * clamp(b * 4.0, 0.0, 1.0));\n"
    "            vmax = max(vmax, v);\n"
    "        }\n"
    "    }\n"
    // Damage (v4): B = the exact maximum over every dye texel the display can blend into a pixel of
    // this cell (the cell's texels plus a one-texel border; the display samples bilinearly and its
    // shading only darkens), x16 so that faint dye below 1/255 is still told apart; A = the fastest
    // fluid in the cell, unweighted, over a 4x wider range than G.
    // (two stages: uBlock holds a bound of that maximum, already x16 and quantized, per 4x4 dye
    // texels; the blocks that touch the cell's texels and border are combined here)
    "    ivec2 cell = ivec2(gl_FragCoord.xy);\n"
    "    ivec2 t0 = max(cell * dyeSize / gridSize - 1, ivec2(0)) / blk;\n"
    "    ivec2 t1 = min((cell + 1) * dyeSize / gridSize, dyeSize - 1) / blk;\n"
    "    float vex = 0.0;\n"
    "    if (dyeSize.x > 0)\n"
    "    for (int y = t0.y; y <= t1.y; y++)\n"
    "        for (int x = t0.x; x <= t1.x; x++) vex = max(vex, texelFetch(uBlock, ivec2(x, y), 0).r);\n"
    "    fragColor = vec4(clamp(vis, 0.0, 1.0), clamp(spd * speedScale, 0.0, 1.0), vex,\n"
    "                     clamp(vmax * speedScale * 0.25, 0.0, 1.0));\n"
    "}\n";

#define BLK_N 4
#define STR2(x) #x
#define STR1(x) STR2(x)
#define BLK_STR STR1(BLK_N)
// First stage of the damage grid: an upper bound of the displayed brightness (x16) over each 4x4
// block of dye texels. Reading every texel costs ~0.12 ms per frame on Iris Xe (fetch-bound); one
// bilinear fetch at the shared corner of 2x2 texels gives their mean, and the max of non-negative
// values is at most 4x their mean, for a quarter of the fetches (~0.04 ms over the old grid).
static const char *block_max_src =
    "#version 300 es\nprecision highp float;\nprecision highp sampler2D;\nout vec4 fragColor;\n"
    "#define BLK " BLK_STR "\n"
    "uniform sampler2D uDye; uniform float opacity;\n"
    "void main () {\n"
    "    ivec2 sz = textureSize(uDye, 0), b = ivec2(gl_FragCoord.xy) * BLK;\n"
    "    float m = 0.0;\n"
    // bilinear at the shared corner of 2x2 texels = their mean; the max of non-negative values is
    // at most 4x their mean
    "    vec2 inv = 1.0 / vec2(sz);\n"
    "    for (int y = 0; y < BLK; y += 2)\n"
    "        for (int x = 0; x < BLK; x += 2) {\n"
    "            vec3 c = 4.0 * texture(uDye, (vec2(b + ivec2(x, y)) + 1.0) * inv).rgb;\n"
    "            m = max(m, max(c.r, max(c.g, c.b)));\n"
    "        }\n"
    "    fragColor = vec4(clamp(m * opacity * 16.0, 0.0, 1.0), 0.0, 0.0, 1.0);\n"
    "}\n";

static const char *divergence2_src, *pressure2_src, *gradient2_src;  // packed pressure solve, below
static const char *divergence4_src, *pressure4_src, *gradient4_src;

enum { P_CLEAR, P_SPLAT, P_ADVECTION, P_DIVERGENCE, P_CURL, P_VORTICITY, P_PRESSURE, P_GRADIENT, P_DISPLAY, P_REDUCE,
       P_BLOCKMAX, P_DIVERGENCE2, P_PRESSURE2, P_GRADIENT2, P_DIVERGENCE4, P_PRESSURE4, P_GRADIENT4, P_DISPLAY_LOOK, P_COUNT };
static GLuint programs[P_COUNT];
static GLuint quad_vao, quad_vbo;
static bool gl_ready = false;

static GLuint compile(GLenum type, const char *src) {
    GLuint s = glCreateShader(type);
    glShaderSource(s, 1, &src, NULL);
    glCompileShader(s);
    GLint ok = 0;
    glGetShaderiv(s, GL_COMPILE_STATUS, &ok);
    if (!ok) {
        char log[2048];
        glGetShaderInfoLog(s, sizeof log, NULL, log);
        fprintf(stderr, "cursor-fluid: shader compile failed: %s\n", log);
        exit(1);
    }
    return s;
}

static GLuint link_program(GLuint vs, const char *fs_src) {
    GLuint fs = compile(GL_FRAGMENT_SHADER, fs_src);
    GLuint p = glCreateProgram();
    glAttachShader(p, vs);
    glAttachShader(p, fs);
    glLinkProgram(p);
    GLint ok = 0;
    glGetProgramiv(p, GL_LINK_STATUS, &ok);
    if (!ok) {
        char log[2048];
        glGetProgramInfoLog(p, sizeof log, NULL, log);
        fprintf(stderr, "cursor-fluid: program link failed: %s\n", log);
        exit(1);
    }
    glDeleteShader(fs);
    return p;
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

static void init_gl(void) {
    const char *ext = (const char *)glGetString(GL_EXTENSIONS);
    if (!ext || (!strstr(ext, "GL_EXT_color_buffer_half_float") && !strstr(ext, "GL_EXT_color_buffer_float"))) {
        fprintf(stderr, "cursor-fluid: GPU cannot render to half-float textures\n");
        exit(1);
    }
    // The plasma needs its programs at once. An effect links the few it borrows when it first uses them.
    for (int i = 0; i < P_COUNT && !fx_on(); i++) plasma_program(i);
    static const float quad[] = {-1, -1, 1, -1, -1, 1, 1, 1};
    glGenVertexArrays(1, &quad_vao);
    glBindVertexArray(quad_vao);
    glGenBuffers(1, &quad_vbo);
    glBindBuffer(GL_ARRAY_BUFFER, quad_vbo);
    glBufferData(GL_ARRAY_BUFFER, sizeof quad, quad, GL_STATIC_DRAW);
    glEnableVertexAttribArray(0);
    glVertexAttribPointer(0, 2, GL_FLOAT, GL_FALSE, 0, NULL);
    gl_ready = true;
}

static GLuint cur_prog;
static void use(int p) {
    cur_prog = plasma_program(p);
    glUseProgram(cur_prog);
}
static GLint U(const char *name) { return glGetUniformLocation(cur_prog, name); }

static void blit(GLuint fb) {
    glBindFramebuffer(GL_FRAMEBUFFER, fb);
    glBindVertexArray(quad_vao);
    glDrawArrays(GL_TRIANGLE_STRIP, 0, 4);
}

// ---------------------------------------------------------------- simulation

struct fbo {
    GLuint tex, fb;
    int w, h;
};
struct dfbo {
    struct fbo read, write;
};
struct sim {
    bool ready;
    int packed;   // v4: divergence and pressure hold this many horizontally adjacent cells per texel (0: off)
    int simW, simH, dyeW, dyeH;
    struct dfbo density, velocity, pressure;
    struct fbo divergence, curl;
};

static struct fbo make_fbo(int w, int h, GLenum ifmt, GLenum fmt, GLenum filter) {
    struct fbo f = {.w = w, .h = h};
    glGenTextures(1, &f.tex);
    glBindTexture(GL_TEXTURE_2D, f.tex);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, filter);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, filter);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
    glTexImage2D(GL_TEXTURE_2D, 0, ifmt, w, h, 0, fmt, GL_HALF_FLOAT, NULL);
    glGenFramebuffers(1, &f.fb);
    glBindFramebuffer(GL_FRAMEBUFFER, f.fb);
    glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, f.tex, 0);
    if (glCheckFramebufferStatus(GL_FRAMEBUFFER) != GL_FRAMEBUFFER_COMPLETE) {
        fprintf(stderr, "cursor-fluid: framebuffer incomplete\n");
        exit(1);
    }
    glViewport(0, 0, w, h);
    glClearColor(0, 0, 0, 0);
    glClear(GL_COLOR_BUFFER_BIT);
    return f;
}

static void free_fbo(struct fbo *f) {
    if (f->fb) glDeleteFramebuffers(1, &f->fb);
    if (f->tex) glDeleteTextures(1, &f->tex);
    memset(f, 0, sizeof *f);
}

static struct dfbo make_dfbo(int w, int h, GLenum ifmt, GLenum fmt, GLenum filter) {
    struct dfbo d = {make_fbo(w, h, ifmt, fmt, filter), make_fbo(w, h, ifmt, fmt, filter)};
    return d;
}
static void free_dfbo(struct dfbo *d) {
    free_fbo(&d->read);
    free_fbo(&d->write);
}
static void swap(struct dfbo *d) {
    struct fbo t = d->read;
    d->read = d->write;
    d->write = t;
}

static int attach(GLuint tex, int unit) {
    glActiveTexture(GL_TEXTURE0 + unit);
    glBindTexture(GL_TEXTURE_2D, tex);
    return unit;
}

static void resolution(int res, int bw, int bh, int *w, int *h) {
    double aspect = (double)bw / (double)bh;
    if (aspect < 1) aspect = 1.0 / aspect;
    int mx = (int)lround(res * aspect), mn = res;
    if (bw > bh) { *w = mx; *h = mn; }
    else { *w = mn; *h = mx; }
}

static void sim_free(struct sim *s) {
    if (!s->ready) return;
    free_dfbo(&s->density);
    free_dfbo(&s->velocity);
    free_dfbo(&s->pressure);
    free_fbo(&s->divergence);
    free_fbo(&s->curl);
    s->ready = false;
}

static void sim_init_dye(struct sim *s, int bw, int bh, int dye_res) {
    sim_free(s);
    resolution(cfg.sim_resolution, bw, bh, &s->simW, &s->simH);
    resolution(dye_res, bw, bh, &s->dyeW, &s->dyeH);
    s->density = make_dfbo(s->dyeW, s->dyeH, GL_RGBA16F, GL_RGBA, GL_LINEAR);
    s->velocity = make_dfbo(s->simW, s->simH, GL_RG16F, GL_RG, GL_LINEAR);
    s->divergence = make_fbo(s->simW, s->simH, GL_R16F, GL_RED, GL_NEAREST);
    s->curl = make_fbo(s->simW, s->simH, GL_R16F, GL_RED, GL_NEAREST);
    s->packed = getenv("CF_PACKED") ? atoi(getenv("CF_PACKED")) : 4;  // test knob: 0 = v3 layout
    if (s->packed != 2 && s->packed != 4) s->packed = 0;
    if (s->packed) {
        int pk = s->packed, pw = (s->simW + pk - 1) / pk;
        GLenum ifmt = pk == 4 ? GL_RGBA16F : GL_RG16F, fmt = pk == 4 ? GL_RGBA : GL_RG;
        s->divergence = (free_fbo(&s->divergence), make_fbo(pw, s->simH, ifmt, fmt, GL_NEAREST));
        s->pressure = make_dfbo(pw, s->simH, ifmt, fmt, GL_NEAREST);
    } else
        s->pressure = make_dfbo(s->simW, s->simH, GL_R16F, GL_RED, GL_NEAREST);
    s->ready = true;
}
static void sim_init(struct sim *s, int bw, int bh) { sim_init_dye(s, bw, bh, cfg.dye_resolution); }

// Packed pressure solve (v4). The Jacobi passes are bound by texture fetches, so divergence and
// pressure keep four horizontally adjacent cells in one RGBA16F texel (default; two in RG16F with
// CF_PACKED=2): one fragment updates four cells from 6 fetches instead of 20, with the same
// arithmetic on the same values, so the result is bit-identical (checked with --selftest against
// v3 at several sizes). The edges clamp exactly as CLAMP_TO_EDGE did. Simulation step on Iris Xe:
// 0.50 -> 0.35 ms.
static const char *divergence2_src = FRAG_HEADER
    "uniform sampler2D uVelocity; uniform vec2 texelSize; uniform int simW;\n"
    "float div (int x, int y) {\n"
    "    vec2 uv = (vec2(float(x), float(y)) + 0.5) * texelSize;\n"
    "    vec2 l = uv - vec2(texelSize.x, 0.0), r = uv + vec2(texelSize.x, 0.0);\n"
    "    vec2 t = uv + vec2(0.0, texelSize.y), b = uv - vec2(0.0, texelSize.y);\n"
    "    float L = texture(uVelocity, l).x;\n"
    "    float R = texture(uVelocity, r).x;\n"
    "    float T = texture(uVelocity, t).y;\n"
    "    float B = texture(uVelocity, b).y;\n"
    "    vec2 C = texture(uVelocity, uv).xy;\n"
    "    if (l.x < 0.0) { L = -C.x; }\n"
    "    if (r.x > 1.0) { R = -C.x; }\n"
    "    if (t.y > 1.0) { T = -C.y; }\n"
    "    if (b.y < 0.0) { B = -C.y; }\n"
    "    return 0.5 * (R - L + T - B);\n"
    "}\n"
    "void main () {\n"
    "    ivec2 p = ivec2(gl_FragCoord.xy);\n"
    "    int x0 = p.x * 2;\n"
    "    fragColor = vec4(div(x0, p.y), x0 + 1 < simW ? div(x0 + 1, p.y) : 0.0, 0.0, 1.0);\n"
    "}\n";

static const char *pressure2_src = FRAG_HEADER
    "uniform sampler2D uPressure; uniform sampler2D uDivergence; uniform float scale; uniform int simW;\n"
    "void main () {\n"
    "    vec2 C = texture(uPressure, vUv).xy;\n"
    "    vec2 Lt = texture(uPressure, vL).xy;\n"
    "    vec2 Rt = texture(uPressure, vR).xy;\n"
    "    vec2 T = texture(uPressure, vT).xy;\n"
    "    vec2 B = texture(uPressure, vB).xy;\n"
    "    vec2 divergence = texture(uDivergence, vUv).xy;\n"
    "    int x0 = int(gl_FragCoord.x) * 2;\n"
    "    float L0 = x0 == 0 ? C.x : Lt.y;\n"
    "    float R0 = x0 + 1 <= simW - 1 ? C.y : C.x;\n"
    "    float L1 = C.x;\n"
    "    float R1 = x0 + 2 <= simW - 1 ? Rt.x : C.y;\n"
    "    float p0 = (scale * (L0 + R0 + B.x + T.x) - divergence.x) * 0.25;\n"
    "    float p1 = (scale * (L1 + R1 + B.y + T.y) - divergence.y) * 0.25;\n"
    "    fragColor = vec4(p0, p1, 0.0, 1.0);\n"
    "}\n";

static const char *gradient2_src = FRAG_HEADER
    "uniform sampler2D uPressure; uniform sampler2D uVelocity; uniform int simW; uniform int simH;\n"
    "float P (int x, int y) {\n"
    "    x = clamp(x, 0, simW - 1); y = clamp(y, 0, simH - 1);\n"
    "    vec2 t = texelFetch(uPressure, ivec2(x / 2, y), 0).xy;\n"
    "    return (x & 1) == 0 ? t.x : t.y;\n"
    "}\n"
    "void main () {\n"
    "    ivec2 c = ivec2(gl_FragCoord.xy);\n"
    "    float L = P(c.x - 1, c.y);\n"
    "    float R = P(c.x + 1, c.y);\n"
    "    float T = P(c.x, c.y + 1);\n"
    "    float B = P(c.x, c.y - 1);\n"
    "    vec2 velocity = texture(uVelocity, vUv).xy;\n"
    "    velocity.xy -= vec2(R - L, T - B);\n"
    "    fragColor = vec4(velocity, 0.0, 1.0);\n"
    "}\n";

#define DIV_FN \
    "float div (int x, int y) {\n" \
    "    vec2 uv = (vec2(float(x), float(y)) + 0.5) * texelSize;\n" \
    "    vec2 l = uv - vec2(texelSize.x, 0.0), r = uv + vec2(texelSize.x, 0.0);\n" \
    "    vec2 t = uv + vec2(0.0, texelSize.y), b = uv - vec2(0.0, texelSize.y);\n" \
    "    float L = texture(uVelocity, l).x;\n" \
    "    float R = texture(uVelocity, r).x;\n" \
    "    float T = texture(uVelocity, t).y;\n" \
    "    float B = texture(uVelocity, b).y;\n" \
    "    vec2 C = texture(uVelocity, uv).xy;\n" \
    "    if (l.x < 0.0) { L = -C.x; }\n" \
    "    if (r.x > 1.0) { R = -C.x; }\n" \
    "    if (t.y > 1.0) { T = -C.y; }\n" \
    "    if (b.y < 0.0) { B = -C.y; }\n" \
    "    return 0.5 * (R - L + T - B);\n" \
    "}\n"
static const char *divergence4_src = FRAG_HEADER
    "uniform sampler2D uVelocity; uniform vec2 texelSize; uniform int simW;\n"
    DIV_FN
    "void main () {\n"
    "    ivec2 p = ivec2(gl_FragCoord.xy);\n"
    "    int x0 = p.x * 4;\n"
    "    vec4 d;\n"
    "    for (int k = 0; k < 4; k++) d[k] = x0 + k < simW ? div(x0 + k, p.y) : 0.0;\n"
    "    fragColor = d;\n"
    "}\n";
static const char *pressure4_src = FRAG_HEADER
    "uniform sampler2D uPressure; uniform sampler2D uDivergence; uniform float scale; uniform int simW;\n"
    "void main () {\n"
    "    vec4 C = texture(uPressure, vUv);\n"
    "    vec4 Lt = texture(uPressure, vL);\n"
    "    vec4 Rt = texture(uPressure, vR);\n"
    "    vec4 T = texture(uPressure, vT);\n"
    "    vec4 B = texture(uPressure, vB);\n"
    "    vec4 divergence = texture(uDivergence, vUv);\n"
    "    int x0 = int(gl_FragCoord.x) * 4;\n"
    "    vec4 L = vec4(x0 == 0 ? C.x : Lt.w, C.x, C.y, C.z);\n"
    "    vec4 R = vec4(x0 + 1 <= simW - 1 ? C.y : C.x, x0 + 2 <= simW - 1 ? C.z : C.y,\n"
    "                  x0 + 3 <= simW - 1 ? C.w : C.z, x0 + 4 <= simW - 1 ? Rt.x : C.w);\n"
    "    vec4 p;\n"
    "    for (int k = 0; k < 4; k++) p[k] = (scale * (L[k] + R[k] + B[k] + T[k]) - divergence[k]) * 0.25;\n"
    "    fragColor = p;\n"
    "}\n";
static const char *gradient4_src = FRAG_HEADER
    "uniform sampler2D uPressure; uniform sampler2D uVelocity; uniform int simW; uniform int simH;\n"
    "float P (int x, int y) {\n"
    "    x = clamp(x, 0, simW - 1); y = clamp(y, 0, simH - 1);\n"
    "    return texelFetch(uPressure, ivec2(x / 4, y), 0)[x & 3];\n"
    "}\n"
    "void main () {\n"
    "    ivec2 c = ivec2(gl_FragCoord.xy);\n"
    "    float L = P(c.x - 1, c.y);\n"
    "    float R = P(c.x + 1, c.y);\n"
    "    float T = P(c.x, c.y + 1);\n"
    "    float B = P(c.x, c.y - 1);\n"
    "    vec2 velocity = texture(uVelocity, vUv).xy;\n"
    "    velocity.xy -= vec2(R - L, T - B);\n"
    "    fragColor = vec4(velocity, 0.0, 1.0);\n"
    "}\n";

static void sim_pressure_packed(struct sim *s, float prs_diss) {
    const int pk = s->packed, pw = (s->simW + pk - 1) / pk;
    const float tx = 1.0f / s->simW, ty = 1.0f / s->simH;
    glViewport(0, 0, pw, s->simH);
    use(pk == 4 ? P_DIVERGENCE4 : P_DIVERGENCE2);
    glUniform2f(U("texelSize"), tx, ty);
    glUniform1i(U("simW"), s->simW);
    glUniform1i(U("uVelocity"), attach(s->velocity.read.tex, 0));
    blit(s->divergence.fb);

    use(pk == 4 ? P_PRESSURE4 : P_PRESSURE2);
    glUniform2f(U("texelSize"), 1.0f / pw, ty);
    glUniform1i(U("simW"), s->simW);
    glUniform1i(U("uDivergence"), attach(s->divergence.tex, 0));
    GLint up = U("uPressure"), us = U("scale");
    for (int i = 0; i < cfg.pressure_iterations; i++) {
        glUniform1i(up, attach(s->pressure.read.tex, 1));
        glUniform1f(us, i == 0 ? prs_diss : 1.0f);
        blit(s->pressure.write.fb);
        swap(&s->pressure);
    }

    glViewport(0, 0, s->simW, s->simH);
    use(pk == 4 ? P_GRADIENT4 : P_GRADIENT2);
    glUniform2f(U("texelSize"), tx, ty);
    glUniform1i(U("simW"), s->simW);
    glUniform1i(U("simH"), s->simH);
    glUniform1i(U("uPressure"), attach(s->pressure.read.tex, 0));
    glUniform1i(U("uVelocity"), attach(s->velocity.read.tex, 1));
    blit(s->velocity.write.fb);
    swap(&s->velocity);
}

// Advance the simulation by k of the original's 60 Hz steps at once (k = 1: exactly the original
// step). k > 1 is only used in the dim, slow end of a fade: one step of k*dt with the per-step
// dissipations raised to the k-th power keeps the same per-second fading and drift.
static void sim_step(struct sim *s, float dt, int k) {
    dt *= (float)k;
    float vel_diss = powf(cfg.velocity_dissipation, (float)k), dye_diss = powf(cfg.density_dissipation, (float)k);
    float prs_diss = powf(cfg.pressure_dissipation, (float)k);
    glDisable(GL_BLEND);
    glViewport(0, 0, s->simW, s->simH);
    float tx = 1.0f / s->simW, ty = 1.0f / s->simH;

    use(P_CURL);
    glUniform2f(U("texelSize"), tx, ty);
    glUniform1i(U("uVelocity"), attach(s->velocity.read.tex, 0));
    blit(s->curl.fb);

    use(P_VORTICITY);
    glUniform2f(U("texelSize"), tx, ty);
    glUniform1i(U("uVelocity"), attach(s->velocity.read.tex, 0));
    glUniform1i(U("uCurl"), attach(s->curl.tex, 1));
    glUniform1f(U("curl"), cfg.curl);
    glUniform1f(U("dt"), dt);
    blit(s->velocity.write.fb);
    swap(&s->velocity);

    if (!s->packed) {
        use(P_DIVERGENCE);
        glUniform2f(U("texelSize"), tx, ty);
        glUniform1i(U("uVelocity"), attach(s->velocity.read.tex, 0));
        blit(s->divergence.fb);
    }

    // Pressure solve: the original's Jacobi iterations. The first one also applies the pressure fade
    // (pressure *= pressure_dissipation), which the original did as a separate full pass.
    // (Fusing two iterations per pass was tried: it is slower on this GPU, texture fetches dominate.)
    if (s->packed) {
        sim_pressure_packed(s, prs_diss);
        goto advect;
    }
    use(P_PRESSURE);
    glUniform2f(U("texelSize"), tx, ty);
    glUniform1i(U("uDivergence"), attach(s->divergence.tex, 0));
    GLint up = U("uPressure"), us = U("scale");
    for (int i = 0; i < cfg.pressure_iterations; i++) {
        glUniform1i(up, attach(s->pressure.read.tex, 1));
        glUniform1f(us, i == 0 ? prs_diss : 1.0f);
        blit(s->pressure.write.fb);
        swap(&s->pressure);
    }

    use(P_GRADIENT);
    glUniform2f(U("texelSize"), tx, ty);
    glUniform1i(U("uPressure"), attach(s->pressure.read.tex, 0));
    glUniform1i(U("uVelocity"), attach(s->velocity.read.tex, 1));
    blit(s->velocity.write.fb);
    swap(&s->velocity);

advect:
    use(P_ADVECTION);
    glUniform2f(U("texelSize"), tx, ty);
    glUniform1i(U("uVelocity"), attach(s->velocity.read.tex, 0));
    glUniform1i(U("uSource"), attach(s->velocity.read.tex, 0));
    glUniform1f(U("dt"), dt);
    glUniform1f(U("dissipation"), vel_diss);
    blit(s->velocity.write.fb);
    swap(&s->velocity);

    glViewport(0, 0, s->dyeW, s->dyeH);
    glUniform1i(U("uVelocity"), attach(s->velocity.read.tex, 0));
    glUniform1i(U("uSource"), attach(s->density.read.tex, 1));
    glUniform1f(U("dissipation"), dye_diss);
    blit(s->density.write.fb);
    swap(&s->density);
}

// x, y in canvas (logical) pixels, origin top-left.
// The splat quad's half-height in uv: where exp(-d^2 / radius) has fallen to exp(-k).
static void splat_rect(float px, float py, float aspect, float k, float radius) {
    float hy = sqrtf(k * radius), hx = hy / aspect;
    glUniform4f(U("rect"), px - hx, py - hy, px + hx, py + hy);
}

static void sim_splat(struct sim *s, float canvas_w, float canvas_h, float x, float y, float dx, float dy,
                      const float color[3]) {
    float aspect = canvas_w / canvas_h, px = x / canvas_w, py = 1.0f - y / canvas_h;
    float radius = cfg.splat_radius / 100.0f;
    glEnable(GL_BLEND);
    glBlendFunc(GL_ONE, GL_ONE);  // target += splat, in place (no ping-pong copy)
    use(P_SPLAT);
    glUniform1f(U("aspectRatio"), aspect);
    glUniform2f(U("point"), px, py);
    glUniform1f(U("radius"), radius);

    glViewport(0, 0, s->simW, s->simH);
    glUniform3f(U("color"), dx, -dy, 1.0f);
    splat_rect(px, py, aspect, 16.0f, radius);  // velocity can be large: go further out (e^-16)
    blit(s->velocity.read.fb);

    glViewport(0, 0, s->dyeW, s->dyeH);
    glUniform3f(U("color"), color[0], color[1], color[2]);
    splat_rect(px, py, aspect, 12.0f, radius);  // dye peaks at color_intensity: e^-12 is ~1e-6
    blit(s->density.read.fb);
    glDisable(GL_BLEND);
}

// v5 (opacity_scaling): move the dye to another grid size, keeping the picture. The colors are
// resampled bilinearly (the velocity grid, which drives the motion, is never touched, so the
// motion continues exactly; only the dye's fine detail follows the new grid from here on).
// Returns true if the size changed.
static bool sim_set_dye(struct sim *s, int bw, int bh, int dye_res) {
    int w, h;
    resolution(dye_res, bw, bh, &w, &h);
    if (!s->ready || (w == s->dyeW && h == s->dyeH)) return false;
    struct dfbo d = make_dfbo(w, h, GL_RGBA16F, GL_RGBA, GL_LINEAR);
    glDisable(GL_BLEND);
    glViewport(0, 0, w, h);
    use(P_CLEAR);  // value * texture(uTexture, vUv): a plain bilinear resample with value 1
    glUniform2f(U("texelSize"), 1.0f / w, 1.0f / h);
    glUniform1i(U("uTexture"), attach(s->density.read.tex, 0));
    glUniform1f(U("value"), 1.0f);
    blit(d.read.fb);
    free_dfbo(&s->density);
    s->density = d;
    s->dyeW = w;
    s->dyeH = h;
    return true;
}

static float pal[16][3];  // HyprBro looks: the brush colors (parse_palette)
static int pal_n;
static void parse_palette(void);
static GLuint display_fb = 0;  // 0 = the window; the self-test renders into an offscreen buffer
// bw x bh = the buffer being drawn; lw x lh = the logical canvas the shading is defined on (the
// original rendered every logical pixel; its 3D shading takes neighbors one logical pixel apart).
static void sim_display(struct sim *s, int bw, int bh, float lw, float lh) {
    glDisable(GL_BLEND);
    glViewport(0, 0, bw, bh);
    glBindFramebuffer(GL_FRAMEBUFFER, display_fb);
    const bool styled = look_styled();  // HyprBro looks: the original shader unless the look needs more
    use(styled ? P_DISPLAY_LOOK : P_DISPLAY);
    glUniform2f(U("texelSize"), 1.0f / lw, 1.0f / lh);
    glUniform1i(U("uTexture"), attach(s->density.read.tex, 0));
    glUniform1f(U("shading"), cfg.shading ? 1.0f : 0.0f);
    glUniform1f(U("opacity"), cfg.opacity * display_fade);
    if (styled) {
        glUniform1f(U("hueTone"), cfg.tone_hue ? 1.0f : 0.0f);
        if (cfg.tone_pair && pal_n < 0) parse_palette();
        const bool pair = cfg.tone_pair && pal_n == 2;
        glUniform1f(U("pairTone"), pair ? 1.0f : 0.0f);
        if (pair) glUniform3fv(U("pairA"), 1, pal[0]), glUniform3fv(U("pairB"), 1, pal[1]);
        glUniform1f(U("contrast"), cfg.contrast);
        glUniform1f(U("core"), cfg.core);
        glUniform1f(U("body"), cfg.body);
        glUniform1f(U("sheen"), cfg.sheen);
        glUniform1f(U("deep"), cfg.deep);
    }
    blit(display_fb);
}

// ---------------------------------------------------------------- visibility / speed readback

// Every frame a 64-column grid of (max displayed brightness, max fluid speed) is rendered and read
// back through pixel buffers with fences, a frame or two later, so the CPU never waits on the GPU.
#define RB_SLOTS 3
#define SPEED_RANGE 32.0f  // logical px per simulation step that maps to 255
#define GRID_W 64
#define GRID_MAX_H 256
#define GRID_HIST 4        // received grids kept for the damage estimate (newest first)
struct grid_rec {
    long step;             // simulation step the grid was rendered at (= the frame shown at that step)
    float vmax;            // fastest fluid anywhere (unweighted), logical px per sim step
    unsigned char vis[GRID_W * GRID_MAX_H];  // exact max displayed brightness per cell x16 (8 = 0.5/255)
    unsigned char spd[GRID_W * GRID_MAX_H];  // fastest fluid per cell, 4 * SPEED_RANGE = 255
};
struct readback {
    bool ready;
    int gw, gh, samples;
    GLuint tex, fb;
    GLuint btex, bfb; int bw4, bh4;  // 4x4-block maxima of the dye (first stage)
    GLuint pbo[RB_SLOTS];
    GLsync fence[RB_SLOTS];
    long slot_step[RB_SLOTS], slot_frame[RB_SLOTS];
    int next;        // slot for the next request
    bool have;       // at least one result arrived
    float vis;       // brightest displayed value (0..1)
    float speed;     // fastest motion of visible dye (brightness-weighted), logical px per sim step
    int invisible;   // consecutive results in which nothing would show on screen
    int min_lag;     // test knob (CF_RB_LAG): consume a result only this many frames after its request
    int nhist;
    struct grid_rec hist[GRID_HIST];
};

static void readback_free(struct readback *r) {
    if (r->ready) {
        for (int i = 0; i < RB_SLOTS; i++)
            if (r->fence[i]) glDeleteSync(r->fence[i]);
        glDeleteBuffers(RB_SLOTS, r->pbo);
        glDeleteFramebuffers(1, &r->fb);
        glDeleteTextures(1, &r->tex);
        glDeleteFramebuffers(1, &r->bfb);
        glDeleteTextures(1, &r->btex);
    }
    memset(r, 0, sizeof *r);
}

static void readback_init(struct readback *r, const struct sim *s) {
    readback_free(r);
    r->gw = GRID_W;
    r->gh = (int)lround((double)GRID_W * s->dyeH / s->dyeW);
    if (r->gh < 1) r->gh = 1;
    if (r->gh > GRID_MAX_H) r->gh = GRID_MAX_H;
    r->min_lag = getenv("CF_RB_LAG") ? atoi(getenv("CF_RB_LAG")) : 0;
    int cell = (s->dyeW + r->gw - 1) / r->gw;  // dye texels per cell
    r->samples = (cell + 3) / 4;                // every 4th texel: the dye is smooth over tens of texels
    if (r->samples < 1) r->samples = 1;
    glGenTextures(1, &r->tex);
    glBindTexture(GL_TEXTURE_2D, r->tex);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_NEAREST);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_NEAREST);
    glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA8, r->gw, r->gh, 0, GL_RGBA, GL_UNSIGNED_BYTE, NULL);
    glGenFramebuffers(1, &r->fb);
    glBindFramebuffer(GL_FRAMEBUFFER, r->fb);
    glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, r->tex, 0);
    r->bw4 = (s->dyeW + BLK_N - 1) / BLK_N;
    r->bh4 = (s->dyeH + BLK_N - 1) / BLK_N;
    glGenTextures(1, &r->btex);
    glBindTexture(GL_TEXTURE_2D, r->btex);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_NEAREST);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_NEAREST);
    glTexImage2D(GL_TEXTURE_2D, 0, GL_R8, r->bw4, r->bh4, 0, GL_RED, GL_UNSIGNED_BYTE, NULL);
    glGenFramebuffers(1, &r->bfb);
    glBindFramebuffer(GL_FRAMEBUFFER, r->bfb);
    glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, r->btex, 0);
    glGenBuffers(RB_SLOTS, r->pbo);
    for (int i = 0; i < RB_SLOTS; i++) {
        glBindBuffer(GL_PIXEL_PACK_BUFFER, r->pbo[i]);
        glBufferData(GL_PIXEL_PACK_BUFFER, r->gw * r->gh * 4, NULL, GL_STREAM_READ);
    }
    glBindBuffer(GL_PIXEL_PACK_BUFFER, 0);
    r->ready = true;
}

// Consume finished results, oldest first.
static void readback_poll(struct readback *r, long frame) {
    if (!r->ready) return;
    for (int n = 0; n < RB_SLOTS; n++) {
        int i = (r->next + n) % RB_SLOTS;
        if (!r->fence[i]) continue;
        if (frame - r->slot_frame[i] < r->min_lag) break;
        GLenum st = glClientWaitSync(r->fence[i], 0, 0);
        if (st != GL_ALREADY_SIGNALED && st != GL_CONDITION_SATISFIED) break;
        glDeleteSync(r->fence[i]);
        r->fence[i] = 0;
        glBindBuffer(GL_PIXEL_PACK_BUFFER, r->pbo[i]);
        const unsigned char *px = glMapBufferRange(GL_PIXEL_PACK_BUFFER, 0, (GLsizeiptr)r->gw * r->gh * 4, GL_MAP_READ_BIT);
        if (px) {
            int vis = 0, spd = 0, vmax = 0;
            memmove(&r->hist[1], &r->hist[0], sizeof r->hist[0] * (GRID_HIST - 1));
            struct grid_rec *g = &r->hist[0];
            if (r->nhist < GRID_HIST) r->nhist++;
            g->step = r->slot_step[i];
            for (int k = 0; k < r->gw * r->gh; k++) {
                if (px[k * 4] > vis) vis = px[k * 4];
                if (px[k * 4 + 1] > spd) spd = px[k * 4 + 1];
                g->vis[k] = px[k * 4 + 2];
                g->spd[k] = px[k * 4 + 3];
                if (px[k * 4 + 3] > vmax) vmax = px[k * 4 + 3];
            }
            g->vmax = vmax / 255.0f * 4.0f * SPEED_RANGE;
            glUnmapBuffer(GL_PIXEL_PACK_BUFFER);
            r->have = true;
            r->vis = vis / 255.0f;
            r->speed = spd / 255.0f * SPEED_RANGE;
            r->invisible = vis <= 1 ? r->invisible + 1 : 0;  // nothing brighter than 1/255 anywhere
        }
        glBindBuffer(GL_PIXEL_PACK_BUFFER, 0);
    }
}

static void reduce_draw(struct readback *r, const struct sim *s, float logical_w) {
    static int no_exact = -1;
    if (no_exact < 0) no_exact = getenv("CF_NO_EXACT") != NULL || !cfg.damage;  // damage = false: not needed
    glDisable(GL_BLEND);
    if (!no_exact) {
        glViewport(0, 0, r->bw4, r->bh4);
        use(P_BLOCKMAX);
        glUniform1i(U("uDye"), attach(s->density.read.tex, 0));
        glUniform1f(U("opacity"), vis_opacity());  // HyprBro looks
        blit(r->bfb);
    }
    glViewport(0, 0, r->gw, r->gh);
    use(P_REDUCE);
    glUniform1i(U("uDye"), attach(s->density.read.tex, 0));
    glUniform1i(U("uVelocity"), attach(s->velocity.read.tex, 1));
    glUniform2f(U("cellUv"), 1.0f / r->gw, 1.0f / r->gh);
    glUniform1i(U("samples"), r->samples);
    glUniform2i(U("dyeSize"), no_exact ? 0 : s->dyeW, no_exact ? 0 : s->dyeH);
    glUniform2i(U("gridSize"), r->gw, r->gh);
    glUniform1i(U("uBlock"), attach(r->btex, 2));
    glUniform1i(U("blk"), BLK_N);
    glUniform1f(U("opacity"), vis_opacity());  // HyprBro looks
    // advection moves |v| * dt sim texels per step; in logical px that is |v| * dt * w / simW
    glUniform1f(U("speedScale"), 0.016f * (logical_w / s->simW) / SPEED_RANGE);
    blit(r->fb);
}

static void readback_request(struct readback *r, const struct sim *s, float logical_w, long step, long frame) {
    if (!r->ready) return;
    int i = r->next;
    if (r->fence[i]) return;  // GPU is more than RB_SLOTS frames behind; skip this one
    reduce_draw(r, s, logical_w);
    glBindBuffer(GL_PIXEL_PACK_BUFFER, r->pbo[i]);
    glReadPixels(0, 0, r->gw, r->gh, GL_RGBA, GL_UNSIGNED_BYTE, 0);
    glBindBuffer(GL_PIXEL_PACK_BUFFER, 0);
    r->fence[i] = glFenceSync(GL_SYNC_GPU_COMMANDS_COMPLETE, 0);
    r->slot_step[i] = step;
    r->slot_frame[i] = frame;
    r->next = (i + 1) % RB_SLOTS;
}

// Display buffer size for a logical canvas. render_scale > 0: that fraction of the logical size.
// auto: the dye grid's own resolution (the compositor stretches it; cheaper, but the fine shading
// "veins" soften). adaptive: auto while windows cover the monitor (the plasma is then only seen
// through their blur, where the difference is invisible), full resolution otherwise.
// v5: with opacity_scaling, behind covering windows the buffer follows the (possibly lowered) dye grid.
static void display_size(int lw, int lh, bool covered, int dye_res, int *bw, int *bh) {
    bool low = cfg.render_scale == -1.0f || (covered && (cfg.render_scale == -2.0f || cfg.opacity_scaling));
    if (!low) {
        float sc = cfg.render_scale > 0 ? cfg.render_scale : 1.0f;
        *bw = (int)lround(lw * sc);
        *bh = (int)lround(lh * sc);
    } else {
        resolution(dye_res, lw, lh, bw, bh);
        if (*bw > lw || *bh > lh) { *bw = lw; *bh = lh; }  // never above the original's resolution
    }
    if (*bw < 16) *bw = 16;
    if (*bh < 16) *bh = 16;
}

static void hsv_to_rgb(float h, float s, float v, float out[3]) {
    int i = (int)floorf(h * 6);
    float f = h * 6 - i, p = v * (1 - s), q = v * (1 - f * s), t = v * (1 - (1 - f) * s);
    switch (((i % 6) + 6) % 6) {
    case 0: out[0] = v; out[1] = t; out[2] = p; break;
    case 1: out[0] = q; out[1] = v; out[2] = p; break;
    case 2: out[0] = p; out[1] = v; out[2] = t; break;
    case 3: out[0] = p; out[1] = q; out[2] = v; break;
    case 4: out[0] = t; out[1] = p; out[2] = v; break;
    default: out[0] = v; out[1] = p; out[2] = q; break;
    }
}

// HyprBro looks: palette = "#rrggbb ..." takes the brush colors from a list (each at full value, like the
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

// ---------------------------------------------------------------- Wayland state

static struct wl_display *display;
static struct wl_registry *registry;
static struct wl_compositor *compositor;
static struct zwlr_layer_shell_v1 *layer_shell;
static struct wp_viewporter *viewporter;
static struct hyprland_surface_manager_v1 *hypr_surfaces;
static struct wl_subcompositor *subcompositor;
static struct wl_shm *shm;
static EGLDisplay egl_display = EGL_NO_DISPLAY;
static EGLContext egl_context = EGL_NO_CONTEXT;
static EGLConfig egl_config;

struct output {
    struct wl_list link;
    struct wl_output *wl_output;
    uint32_t global;
    char name[64];
    // Hyprland logical geometry
    bool have_geom;
    double gx, gy, gw, gh;
    int mon_id;           // Hyprland monitor id
    bool covered;         // visible windows cover >= 85% of the monitor (see refresh_clients)
    // v5 opacity_scaling (see refresh_clients / output_level)
    float min_alpha;      // lowest effective opacity among the windows covering it (0 = unknown / unblurred)
    bool hidden;          // an opaque fullscreen window covers it (confirmed twice): no plasma at all
    double hide_seen;     // when that window was first seen (0: not seen)
    int level;            // quality level in use (index into QLEVELS)
    // surface
    struct wl_surface *surface;  // EGL, frame callbacks and damage
    struct wl_surface *layer_parent;
    struct hyprland_surface_v1 *parent_hint;
    struct wl_subsurface *subsurface;
    struct wp_viewport *parent_viewport;
    struct wl_buffer *parent_buffer;
    int parent_width, parent_height;
    struct zwlr_layer_surface_v1 *layer;
    struct wp_viewport *viewport;
    struct wl_egl_window *egl_window;
    EGLSurface egl_surface;
    int width, height;   // logical size from configure
    int bw, bh;          // buffer size
    bool configured, frame_pending, needs_resize, surface_dead;
    struct wl_callback *frame_cb;  // pending frame callback, destroyed with the surface
    // simulation
    struct sim sim;
    struct readback rb;   // how visible / how fast the fluid still is
    int cur_fps;          // cfg.fps while the cursor moves, lower while the colors fade
    bool active;          // currently animating
    double last_motion;   // time of last cursor movement on this output
    double next_frame;
    // cursor tracking (local logical coordinates)
    bool has_last;
    double lx, ly;        // last cursor position used for a splat
    bool pending;         // movement waiting to be splatted
    double px, py;        // newest cursor position
    float color[3];
    double last_color_change;
    // damage (v4): what changed since the previous presented frame, estimated from the readback
    long steps_done;      // simulation steps advanced since the surface was created
    long frame_no;        // frames rendered since the surface was created
    long prev_step;       // steps_done at the previous presented frame (-1: none, report full damage)
    int prev_bw, prev_bh; // buffer size of the previous presented frame
    float end_fade, prev_end_fade; // HyprBro: display fade over the last second before idle_seconds (1 = none)
    long look_seen;       // HyprBro: the look_epoch this output last drew with
    int look_full;        // HyprBro: frames that still report full damage (look reloaded, soft end)
    double hb_scale;      // HyprBro effects: the monitor's scale (effects draw at native resolution)
    void *fx_state;       // HyprBro effects: the effect's per-output state (NULL: none yet)
    const void *fx_owner; // HyprBro effects: the effect that owns fx_state
    double fx_t;          // HyprBro effects: time of the previous effect frame
#define SPLAT_HIST 64
    struct { long step; float x, y, speed; } splats[SPLAT_HIST];  // ring, newest at splat_n - 1
    long splat_n;
};
static struct wl_list outputs;
static int output_level(const struct output *o);
static int output_dye(const struct output *o);

static void destroy_surface(struct output *o) {
    if (o->frame_cb) {  // never let a late frame event reach a freed output (monitor unplugged)
        wl_callback_destroy(o->frame_cb);
        o->frame_cb = NULL;
    }
    if (o->egl_surface != EGL_NO_SURFACE && o->egl_surface) {
        if ((o->sim.ready || o->rb.ready || o->fx_state) && eglMakeCurrent(egl_display, o->egl_surface, o->egl_surface, egl_context)) {
            fx_release(o);  // HyprBro effects
            sim_free(&o->sim);
            readback_free(&o->rb);
        }
        eglMakeCurrent(egl_display, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
        eglDestroySurface(egl_display, o->egl_surface);
    }
    o->egl_surface = EGL_NO_SURFACE;
    o->sim.ready = false;
    memset(&o->rb, 0, sizeof o->rb);
    if (o->egl_window) wl_egl_window_destroy(o->egl_window);
    o->egl_window = NULL;
    if (o->viewport) wp_viewport_destroy(o->viewport);
    o->viewport = NULL;
    if (o->layer) zwlr_layer_surface_v1_destroy(o->layer);
    o->layer = NULL;
    if (o->subsurface) wl_subsurface_destroy(o->subsurface);
    o->subsurface = NULL;
    if (o->surface) wl_surface_destroy(o->surface);
    o->surface = NULL;
    if (o->parent_viewport) wp_viewport_destroy(o->parent_viewport);
    if (o->parent_hint) hyprland_surface_v1_destroy(o->parent_hint);
    if (o->layer_parent) wl_surface_destroy(o->layer_parent);
    if (o->parent_buffer) wl_buffer_destroy(o->parent_buffer);
    o->parent_viewport = NULL;
    o->parent_hint = NULL;
    o->layer_parent = NULL;
    o->parent_buffer = NULL;
    o->parent_width = o->parent_height = 0;
    o->configured = o->frame_pending = false;
    o->active = false;
    o->steps_done = o->frame_no = o->splat_n = 0;
    o->prev_step = -1;
}

static void pause_output(struct output *o) {
    if (o->active) destroy_surface(o);
    o->has_last = o->pending = false;
    o->cur_fps = cfg.fps;
}

static void frame_done(void *data, struct wl_callback *cb, uint32_t t) {
    (void)t;
    struct output *o = data;
    o->frame_pending = false;
    o->frame_cb = NULL;
    wl_callback_destroy(cb);
}
static const struct wl_callback_listener frame_listener = {.done = frame_done};

static void layer_configure(void *data, struct zwlr_layer_surface_v1 *l, uint32_t serial, uint32_t w, uint32_t h) {
    struct output *o = data;
    zwlr_layer_surface_v1_ack_configure(l, serial);
    if ((int)w != o->width || (int)h != o->height || !o->configured) {
        o->width = (int)w;
        o->height = (int)h;
        o->needs_resize = true;
    }
    o->configured = true;
}
static void layer_closed(void *data, struct zwlr_layer_surface_v1 *l) {
    (void)l;
    struct output *o = data;
    o->surface_dead = true;
}
static const struct zwlr_layer_surface_v1_listener layer_listener = {.configure = layer_configure, .closed = layer_closed};

// A zero-filled, 1×1 SHM buffer keeps the layer mapped. Only the child commits animated pixels.
static void create_effect_child(struct output *o, struct wl_region *empty) {
    if (!subcompositor || !shm || !viewporter || !fx_subsurface_supported()) return;
    if (!fx_on() && !fx_blur_pacing_supported()) return;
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
    // The parent has nothing to show, yet Hyprland blends it over everything the effect touches. Say that all its
    // visible pixels lie outside its one-pixel buffer (an empty region would mean "not known"), and it is left out.
    if (hypr_surfaces) {
        struct wl_region *outside = wl_compositor_create_region(compositor);
        wl_region_add(outside, 1, 1, 1, 1);
        o->parent_hint = hyprland_surface_manager_v1_get_hyprland_surface(hypr_surfaces, o->layer_parent);
        hyprland_surface_v1_set_visible_region(o->parent_hint, outside);
        wl_region_destroy(outside);
    }
    if (!fx_on()) fx_pass_write();  // the plasma does its own pacing
}

static void create_surface(struct output *o) {
    o->surface = wl_compositor_create_surface(compositor);
    // Empty input region: clicks and hover go straight through to whatever is below/above.
    struct wl_region *empty = wl_compositor_create_region(compositor);
    wl_surface_set_input_region(o->surface, empty);
    struct wl_surface *parent = o->surface;
    create_effect_child(o, empty);
    wl_region_destroy(empty);
    uint32_t layer = !strcmp(cfg.layer, "background") ? ZWLR_LAYER_SHELL_V1_LAYER_BACKGROUND
                                                      : ZWLR_LAYER_SHELL_V1_LAYER_BOTTOM;
    o->layer = zwlr_layer_shell_v1_get_layer_surface(layer_shell, parent, o->wl_output, layer, "cursor-fluid");
    zwlr_layer_surface_v1_add_listener(o->layer, &layer_listener, o);
    zwlr_layer_surface_v1_set_anchor(o->layer, ZWLR_LAYER_SURFACE_V1_ANCHOR_TOP | ZWLR_LAYER_SURFACE_V1_ANCHOR_BOTTOM |
                                                   ZWLR_LAYER_SURFACE_V1_ANCHOR_LEFT | ZWLR_LAYER_SURFACE_V1_ANCHOR_RIGHT);
    zwlr_layer_surface_v1_set_size(o->layer, 0, 0);
    zwlr_layer_surface_v1_set_exclusive_zone(o->layer, -1);
    zwlr_layer_surface_v1_set_keyboard_interactivity(o->layer, 0);
    if (viewporter) o->viewport = wp_viewporter_get_viewport(viewporter, o->surface);
    wl_surface_commit(parent);
    o->surface_dead = false;
}

// Build or resize the EGL surface after a configure.
static bool ensure_egl(struct output *o) {
    if (!o->needs_resize && o->egl_surface != EGL_NO_SURFACE && o->egl_surface) return true;
    if (o->width <= 0 || o->height <= 0) return false;
    if (o->layer_parent && (o->parent_width != o->width || o->parent_height != o->height)) {
        wp_viewport_set_destination(o->parent_viewport, o->width, o->height);
        if (!o->parent_width) wl_surface_attach(o->layer_parent, o->parent_buffer, 0, 0);
        wl_surface_commit(o->layer_parent);
        o->parent_width = o->width;
        o->parent_height = o->height;
    }
    int bw, bh;
    o->level = output_level(o);
    if (fx_on()) fx_buffer_size(o, &bw, &bh);  // HyprBro effects: native resolution
    else display_size(o->width, o->height, o->covered, output_dye(o), &bw, &bh);
    if (!o->egl_window) {
        o->egl_window = wl_egl_window_create(o->surface, bw, bh);
        o->egl_surface = eglCreateWindowSurface(egl_display, egl_config, (EGLNativeWindowType)o->egl_window, NULL);
        if (o->egl_surface == EGL_NO_SURFACE) {
            fprintf(stderr, "cursor-fluid: eglCreateWindowSurface failed\n");
            return false;
        }
    } else {
        wl_egl_window_resize(o->egl_window, bw, bh, 0, 0);
    }
    if (o->viewport) wp_viewport_set_destination(o->viewport, o->width, o->height);
    o->bw = bw;
    o->bh = bh;
    if (!eglMakeCurrent(egl_display, o->egl_surface, o->egl_surface, egl_context)) return false;
    eglSwapInterval(egl_display, 0);
    if (!gl_ready) init_gl();
    if (!fx_on()) {  // HyprBro effects: an effect has no simulation grids
        sim_init_dye(&o->sim, o->width, o->height, output_dye(o));
        readback_init(&o->rb, &o->sim);
    }
    o->prev_step = -1;  // new simulation: the next frame reports full damage
    o->needs_resize = false;
    return true;
}

static void output_name(void *data, struct wl_output *wo, const char *name) {
    (void)wo;
    struct output *o = data;
    snprintf(o->name, sizeof o->name, "%s", name);
}
static void output_geometry(void *d, struct wl_output *w, int32_t x, int32_t y, int32_t pw, int32_t ph, int32_t sp,
                            const char *make, const char *model, int32_t t) {
    (void)d; (void)w; (void)x; (void)y; (void)pw; (void)ph; (void)sp; (void)make; (void)model; (void)t;
}
static void output_mode(void *d, struct wl_output *w, uint32_t f, int32_t wd, int32_t h, int32_t r) {
    (void)d; (void)w; (void)f; (void)wd; (void)h; (void)r;
}
static void output_done(void *d, struct wl_output *w) { (void)d; (void)w; }
static void output_scale(void *d, struct wl_output *w, int32_t s) { (void)d; (void)w; (void)s; }
static void output_description(void *d, struct wl_output *w, const char *s) { (void)d; (void)w; (void)s; }
static const struct wl_output_listener output_listener = {
    .geometry = output_geometry, .mode = output_mode, .done = output_done,
    .scale = output_scale, .name = output_name, .description = output_description,
};

static bool geometry_dirty = true;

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
};

static void registry_global(void *data, struct wl_registry *r, uint32_t name, const char *iface, uint32_t version) {
    (void)data;
    if (!idle_seat && !strcmp(iface, wl_seat_interface.name)) {
        seat_name = name;
        idle_seat = wl_registry_bind(r, name, &wl_seat_interface, 1);
    } else if (!idle_notifier && version >= 2 && !strcmp(iface, ext_idle_notifier_v1_interface.name)) {
        notifier_name = name;
        idle_notifier = wl_registry_bind(r, name, &ext_idle_notifier_v1_interface, 2);
    } else if (!strcmp(iface, wl_compositor_interface.name)) {
        compositor = wl_registry_bind(r, name, &wl_compositor_interface, version < 4 ? version : 4);
    } else if (!strcmp(iface, zwlr_layer_shell_v1_interface.name)) {
        layer_shell = wl_registry_bind(r, name, &zwlr_layer_shell_v1_interface, 1);
    } else if (!strcmp(iface, wl_subcompositor_interface.name)) {
        subcompositor = wl_registry_bind(r, name, &wl_subcompositor_interface, 1);
    } else if (!strcmp(iface, wl_shm_interface.name)) {
        shm = wl_registry_bind(r, name, &wl_shm_interface, 1);
    } else if (!strcmp(iface, wp_viewporter_interface.name)) {
        viewporter = wl_registry_bind(r, name, &wp_viewporter_interface, 1);
    } else if (version >= 2 && !strcmp(iface, hyprland_surface_manager_v1_interface.name)) {
        hypr_surfaces = wl_registry_bind(r, name, &hyprland_surface_manager_v1_interface, 2);
    } else if (!strcmp(iface, wl_output_interface.name)) {
        if (version < 4) {
            fprintf(stderr, "cursor-fluid: wl_output v4 required\n");
            return;
        }
        struct output *o = calloc(1, sizeof *o);
        o->global = name;
        o->egl_surface = EGL_NO_SURFACE;
        o->cur_fps = cfg.fps;
        o->wl_output = wl_registry_bind(r, name, &wl_output_interface, 4);
        wl_output_add_listener(o->wl_output, &output_listener, o);
        wl_list_insert(&outputs, &o->link);
        geometry_dirty = true;
    }
    // Show Off moves its private cursor through compositor dispatch.
    // These warps never resume an input-idle seat. Keep sampling them.
    if (!idle_watch && idle_seat && idle_notifier && !getenv("HYPRBRO_SHOWOFF_STAGE")) {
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
    }
    (void)data; (void)r;
    struct output *o, *tmp;
    wl_list_for_each_safe(o, tmp, &outputs, link) {
        if (o->global == name) {
            destroy_surface(o);
            wl_output_release(o->wl_output);
            wl_list_remove(&o->link);
            free(o);
        }
    }
    geometry_dirty = true;
}
static const struct wl_registry_listener registry_listener = {.global = registry_global, .global_remove = registry_remove};

// ---------------------------------------------------------------- Hyprland queries

static double last_geometry_query = -1e9;

static void refresh_geometry(void) {
    static char buf[65536];
    if (hypr_request("j/monitors", buf, sizeof buf) <= 0) return;
    struct output *o;
    wl_list_for_each(o, &outputs, link) o->have_geom = false;
    // Walk the top-level array and read each monitor object.
    int depth = 0;
    const char *start = NULL;
    for (const char *p = buf; *p; p++) {
        if (*p == '"') {
            p++;
            while (*p && *p != '"') {
                if (*p == '\\' && p[1]) p++;
                p++;
            }
            if (!*p) break;
            continue;
        }
        if (*p == '{') {
            if (depth == 1) start = p;
            depth++;
        } else if (*p == '}') {
            depth--;
            if (depth == 1 && start) {
                const char *end = p + 1;
                char name[64] = "";
                double x = 0, y = 0, w = 0, h = 0, scale = 1, transform = 0, id = -1;
                bool disabled = false;
                json_str(start, end, "name", name, sizeof name);
                json_num(start, end, "id", &id);
                json_num(start, end, "x", &x);
                json_num(start, end, "y", &y);
                json_num(start, end, "width", &w);
                json_num(start, end, "height", &h);
                json_num(start, end, "scale", &scale);
                json_num(start, end, "transform", &transform);
                json_bool(start, end, "disabled", &disabled);
                if (scale <= 0) scale = 1;
                if (((int)transform) % 2 == 1) {
                    double t = w;
                    w = h;
                    h = t;
                }
                wl_list_for_each(o, &outputs, link) {
                    if (!disabled && !strcmp(o->name, name)) {
                        o->have_geom = true;
                        o->gx = x;
                        o->gy = y;
                        o->gw = w / scale;
                        o->gh = h / scale;
                        o->mon_id = (int)id;
                        o->hb_scale = scale;  // HyprBro effects
                    }
                }
                start = NULL;
            }
        } else if (*p == '[') {
            depth++;
        } else if (*p == ']') {
            depth--;
        }
    }
    geometry_dirty = false;
    last_geometry_query = now_s();
}

static bool fullscreen_now = false;
static double last_fullscreen_query = -1e9;

static void refresh_fullscreen(void) {
    char buf[4096];
    last_fullscreen_query = now_s();
    if (hypr_request("j/activeworkspace", buf, sizeof buf) <= 0) return;
    bool fs = false;
    json_bool(buf, buf + strlen(buf), "hasfullscreen", &fs);
    fullscreen_now = fs;
}

static bool game_open = false;
static double last_game_query = -1e9;

// HyprBro Send: the level file says "locked-in" while a game runs (Send's own detection, any launcher).
// Read at most every 2 s, while the cursor moves or an effect is active. Steam detection
// below stays as the fallback for machines without Send.
static bool send_locked_in = false;
static double last_level_check = -1e9;

static void refresh_level(void) {
    last_level_check = now_s();
    char path[600];
    if (cfg.send_file[0]) snprintf(path, sizeof path, "%s", cfg.send_file);
    else {
        const char *xs = getenv("XDG_STATE_HOME");
        if (xs && *xs == '/') snprintf(path, sizeof path, "%s/hyprbro/send", xs);
        else snprintf(path, sizeof path, "%s/.local/state/hyprbro/send", getenv("HOME") ? getenv("HOME") : ".");
    }
    FILE *f = fopen(path, "r");
    if (!f) { send_locked_in = false; return; }
    char buf[32] = "";
    if (!fgets(buf, sizeof buf, f)) buf[0] = 0;
    fclose(f);
    send_locked_in = !strncmp(buf, "locked-in", 9);
}

static bool launched_by_steam(long pid) {
    char path[64];
    snprintf(path, sizeof path, "/proc/%ld/environ", pid);
    FILE *f = fopen(path, "rb");
    if (!f) return false;
    static char env[131072];
    size_t n = fread(env, 1, sizeof env, f);
    fclose(f);
    for (size_t i = 0; i + 12 <= n; i++)
        if ((i == 0 || env[i - 1] == 0) && !memcmp(env + i, "SteamGameId=", 12)) return true;
    return false;
}

static bool json_vec2(const char *s, const char *e, const char *key, double *a, double *b) {
    const char *v = json_key(s, e, key);
    if (!v || *v != '[') return false;
    char *end;
    *a = strtod(v + 1, &end);
    while (end < e && (*end == ',' || isspace((unsigned char)*end))) end++;
    *b = strtod(end, &end);
    return true;
}

// ---------------------------------------------------------------- v5: opacity_scaling
//
// Behind a window of opacity a, Hyprland shows a*window + (1-a)*blur(background) (blur
// ignore_opacity, the default), so the plasma is only seen through the blur, at (1-a) strength.
// Measured offscreen with Hyprland 0.57's own Kawase shaders (size 5, passes 4, default contrast,
// vibrancy and noise; agents/plasma2/REPORT.md): the cheapest settings whose difference to full
// quality stays at most 2 levels of 255 (and 1 level at the 99.9th percentile) after compositing,
// over four cursor paths. The frame rate keeps every presented jump no larger than what 30 fps
// shows behind a 0.5 window today. The simulation grid itself is never changed (any change there
// is far above the chaos baseline even after the blur).
// The monitor's level follows the lowest opacity among the windows covering it (>= 85% covered,
// as for render_scale = adaptive); anything else gets full quality.
struct qlevel { float min_alpha; float dye_frac; int fps; };
static const struct qlevel QLEVELS[] = {
    {0.00f, 1.0f, 30},     // v4 behavior (dye grid display, covered_fps)
    {0.70f, 1.0f, 20},     // active window 0.70: only fewer frames (dye 448 already shows ~2 levels)
    {0.85f, 0.75f, 15},    // dye 384
    {0.90f, 0.6875f, 15},  // dye 352
    {0.95f, 0.5f, 12},     // dye 256 (= the simulation grid)
};
#define NQLEVELS ((int)(sizeof QLEVELS / sizeof QLEVELS[0]))

static int output_level(const struct output *o) {
    if (!cfg.opacity_scaling || !o->covered) return 0;
    int l = 0;
    for (int i = 1; i < NQLEVELS; i++)
        if (o->min_alpha >= QLEVELS[i].min_alpha - 0.001f) l = i;
    return l;
}
static int output_dye(const struct output *o) {
    if (!cfg.opacity_scaling || !o->covered) return cfg.dye_resolution;
    int d = (int)lround(cfg.dye_resolution * QLEVELS[output_level(o)].dye_frac);
    return d < 16 ? 16 : d;
}

// app_opacity = "Alacritty:0.8 foot:0.9": the app's own background opacity (multiplies Hyprland's).
static float app_alpha(const char *cls) {
    const char *p = cfg.app_opacity;
    size_t cl = strlen(cls);
    while (*p) {
        while (*p == ' ' || *p == ',' || *p == '\t') p++;
        const char *c = strchr(p, ':');
        if (!c) break;
        float a = strtof(c + 1, NULL);
        if ((size_t)(c - p) == cl && !strncmp(p, cls, cl)) return a < 0 ? 0 : a > 1 ? 1 : a;
        while (*p && *p != ' ' && *p != ',' && *p != '\t') p++;
    }
    return 1.0f;
}

// Split the next reply off a batch answer (replies are separated by "\n\n\n").
static const char *batch_next(const char **cur, const char **end_out) {
    const char *s = *cur;
    if (!s) return NULL;
    const char *e = strstr(s, "\n\n\n");
    *end_out = e ? e : s + strlen(s);
    *cur = e ? e + 3 : NULL;
    return s;
}

#define MAX_WINS 96
struct winfo {
    char addr[24], cls[128];
    int mon, fs;
    double ax, ay, sw, sh;
    float alpha;  // effective opacity of what covers the plasma (0: unknown or unblurred)
};

// Effective opacity of every window, from one batched IPC request: the global active/inactive/
// fullscreen opacities, the focused window, and each window's rule values (getprop: value and
// override flag, no_blur, opaque). Unknown -> 0 (= full quality, like an uncovered monitor).
static void window_alphas(struct winfo *w, int n) {
    static char req[MAX_WINS * 512 + 512], buf[262144];
    for (int i = 0; i < n; i++) w[i].alpha = 0;
    if (!n) return;
    size_t len = (size_t)snprintf(req, sizeof req, "[[BATCH]]j/getoption decoration:active_opacity;j/getoption decoration:inactive_opacity;"
                                  "j/getoption decoration:fullscreen_opacity;j/getoption decoration:blur:enabled;"
                                  "j/getoption decoration:blur:size;j/getoption decoration:blur:passes;"
                                  "j/getoption decoration:blur:ignore_opacity;j/activewindow");
    static const char *props[] = {"opacity", "opacity_override", "opacity_inactive", "opacity_inactive_override",
                                  "opacity_fullscreen", "opacity_fullscreen_override", "no_blur", "opaque"};
    for (int i = 0; i < n; i++)
        for (int k = 0; k < 8; k++)
            len += (size_t)snprintf(req + len, sizeof req - len, ";j/getprop address:%s %s", w[i].addr, props[k]);
    if (len >= sizeof req - 1) return;
    if (hypr_request(req, buf, sizeof buf) <= 0) return;
    const char *cur = buf, *s, *e;
    double opt[7] = {0};
    for (int k = 0; k < 7; k++) {
        if (!(s = batch_next(&cur, &e))) return;
        bool b;
        if (!json_num(s, e, "float", &opt[k]) && !json_num(s, e, "int", &opt[k])) {
            if (!json_bool(s, e, "bool", &b)) return;
            opt[k] = b;
        }
    }
    // the measured levels assume a blur at least as strong as size 5 x passes 4, under every window
    if (opt[3] < 0.5 || opt[4] < 5 || opt[5] < 4 || opt[6] < 0.5) return;
    char focused[24] = "";
    if (!(s = batch_next(&cur, &e))) return;
    json_str(s, e, "address", focused, sizeof focused);
    for (int i = 0; i < n; i++) {
        double v[8] = {0};
        bool ok = true;
        for (int k = 0; k < 8; k++) {
            if (!(s = batch_next(&cur, &e))) return;
            bool b = false;
            if (k == 0 || k == 2 || k == 4) ok &= json_num(s, e, props[k], &v[k]);
            else { ok &= json_bool(s, e, props[k], &b); v[k] = b; }
        }
        if (!ok) continue;  // window gone meanwhile: stays 0
        int base = w[i].fs == 2 ? 4 : !strcmp(w[i].addr, focused) ? 0 : 2;  // Hyprland: fullscreen, active, inactive
        double a = v[base + 1] > 0.5 ? v[base] : v[base] * opt[base / 2];
        if (v[7] > 0.5) a = 1.0;                // opaque rule
        else a *= app_alpha(w[i].cls);          // the app's own translucent background
        if (v[6] > 0.5 && a < 0.999) a = 0;     // no_blur: the plasma shows unblurred through it
        w[i].alpha = (float)(a < 0 ? 0 : a > 1 ? 1 : a);
    }
}

// One pass over Hyprland's window list:
//  - a Steam game is open if any window's class is steam_app_* (Proton) or its process was started
//    by Steam (SteamGameId in its environment); same rule as ~/.local/bin/cursor-trail-auto;
//  - per monitor, how much of it visible windows cover (32x18 cells), for render_scale = adaptive;
//  - v5 (opacity_scaling): the lowest opacity among the covering windows, and whether an opaque
//    fullscreen window hides the monitor completely.
#define COVER_W 32
#define COVER_H 18
static void refresh_clients(void) {
    static char buf[524288];
    static float cells[16][COVER_H][COVER_W];  // lowest opacity covering the cell's center; 2 = uncovered
    static struct winfo wins[MAX_WINS];
    int nw = 0;
    double t_start = now_s();
    last_game_query = t_start;
    if (hypr_request("j/clients", buf, sizeof buf) <= 0) return;
    bool found = false;
    int depth = 0;
    const char *start = NULL;
    for (const char *p = buf; *p; p++) {
        if (*p == '"') {
            p++;
            while (*p && *p != '"') {
                if (*p == '\\' && p[1]) p++;
                p++;
            }
            if (!*p) break;
            continue;
        }
        if (*p == '{') {
            if (depth == 1) start = p;
            depth++;
        } else if (*p == '}') {
            depth--;
            if (depth == 1 && start) {
                char cls[128] = "";
                double pid = -1, mon = -1, ax, ay, sw, sh, fs = 0;
                bool visible = false;
                json_str(start, p + 1, "class", cls, sizeof cls);
                json_num(start, p + 1, "pid", &pid);
                if (!found) {
                    if (!strncmp(cls, "steam_app_", 10)) found = true;
                    else if (strcmp(cls, "steam") && pid > 0 && launched_by_steam((long)pid)) found = true;
                }
                json_bool(start, p + 1, "visible", &visible);
                json_num(start, p + 1, "monitor", &mon);
                json_num(start, p + 1, "fullscreen", &fs);
                if (visible && nw < MAX_WINS && mon >= 0 && mon < 16 && json_vec2(start, p + 1, "at", &ax, &ay) &&
                    json_vec2(start, p + 1, "size", &sw, &sh)) {
                    struct winfo *w = &wins[nw++];
                    json_str(start, p + 1, "address", w->addr, sizeof w->addr);
                    snprintf(w->cls, sizeof w->cls, "%s", cls);
                    w->mon = (int)mon;
                    w->fs = (int)fs;
                    w->ax = ax; w->ay = ay; w->sw = sw; w->sh = sh;
                    w->alpha = 0;
                }
                start = NULL;
            }
        } else if (*p == '[') {
            depth++;
        } else if (*p == ']') {
            depth--;
        }
    }
    game_open = found;
    if (cfg.opacity_scaling) window_alphas(wins, nw);
    fx_note_windows(wins, nw);  // HyprBro effects: is the pointer over a window? (effects/slot.c)
    for (int m = 0; m < 16; m++)
        for (int cy = 0; cy < COVER_H; cy++)
            for (int cx = 0; cx < COVER_W; cx++) cells[m][cy][cx] = 2.0f;
    for (int i = 0; i < nw; i++) {
        const struct winfo *w = &wins[i];
        struct output *o;
        wl_list_for_each(o, &outputs, link) {
            if (!o->have_geom || o->mon_id != w->mon) continue;
            // cells whose center lies inside the window
            for (int cy = 0; cy < COVER_H; cy++) {
                double y = o->gy + (cy + 0.5) * o->gh / COVER_H;
                if (y < w->ay || y >= w->ay + w->sh) continue;
                for (int cx = 0; cx < COVER_W; cx++) {
                    double x = o->gx + (cx + 0.5) * o->gw / COVER_W;
                    if (x >= w->ax && x < w->ax + w->sw && w->alpha < cells[w->mon][cy][cx]) cells[w->mon][cy][cx] = w->alpha;
                }
            }
        }
    }
    double t = now_s();
    struct output *o;
    wl_list_for_each(o, &outputs, link) {
        if (!o->have_geom || o->mon_id < 0 || o->mon_id >= 16) {
            o->covered = o->hidden = false;
            o->min_alpha = 0;
            o->hide_seen = 0;
            continue;
        }
        int n = 0;
        float mn = 1.0f;
        for (int cy = 0; cy < COVER_H; cy++)
            for (int cx = 0; cx < COVER_W; cx++) {
                float a = cells[o->mon_id][cy][cx];
                if (a <= 1.0f) { n++; if (a < mn) mn = a; }
            }
        o->covered = n >= 0.85 * COVER_W * COVER_H;
        o->min_alpha = n ? mn : 0;
        // Hidden: an opaque fullscreen window on this monitor (no gaps, no rounding, nothing of the
        // plasma can show). Confirmed by a second query >= 0.5 s later, so the plasma does not vanish
        // while the window is still growing into fullscreen.
        bool opaque_fs = false;
        for (int i = 0; i < nw; i++)
            if (cfg.opacity_scaling && wins[i].mon == o->mon_id && wins[i].fs == 2 && wins[i].alpha >= 0.999f) opaque_fs = true;
        if (!opaque_fs) { o->hide_seen = 0; o->hidden = false; }
        else if (o->hide_seen == 0) o->hide_seen = t;
        else if (t - o->hide_seen >= 0.5) o->hidden = true;
        if (getenv("CF_DEBUG"))
            fprintf(stderr, "[%s] clients: %d windows, %.2f ms, covered %d, min opacity %.2f, level %d%s\n", o->name, nw,
                    (now_s() - t_start) * 1000.0, o->covered, o->min_alpha, output_level(o), o->hidden ? ", hidden" : "");
    }
}

// --bench SECONDS [MONITOR] [sweep|bursts|taps]: drive a synthetic cursor path on one monitor (the
// real pointer is never moved) and report frames and this process's own GPU time. "sweep" moves all
// the time; "bursts" moves 1 s and rests 6 s; "taps" moves 0.4 s every 12 s (reading/typing).
static bool bench_mode = false, bench_bursts = false, bench_taps = false, bench_flicks = false;
static double bench_speed = 1.0;  // test knob: path speed multiplier (CF_BENCH_SPEED)
static double bench_t0, bench_secs;
static char bench_mon[64] = "DVI-I-1";
static long bench_frames = 0;

static double self_gpu_ns(void) {
    char path[64], buf[4096];
    for (int fd = 3; fd < 64; fd++) {
        snprintf(path, sizeof path, "/proc/self/fdinfo/%d", fd);
        FILE *f = fopen(path, "r");
        if (!f) continue;
        size_t n = fread(buf, 1, sizeof buf - 1, f);
        fclose(f);
        buf[n] = 0;
        char *r = strstr(buf, "drm-engine-render:");
        if (r) return strtod(r + 18, NULL);
    }
    return 0;
}

static bool cursor_pos(double *x, double *y) {
    if (bench_mode) {
        struct output *o;
        wl_list_for_each(o, &outputs, link) {
            if (o->have_geom && !strcmp(o->name, bench_mon)) {
                double t = now_s() - bench_t0;
                if (bench_flicks) t = floor(t / 3.0) * 0.3 + fmin(fmod(t, 3.0), 0.3);  // 0.3 s every 3 s
                t *= bench_speed;
                if (bench_bursts) t = floor(t / 7.0) + fmin(fmod(t, 7.0), 1.0);
                if (bench_taps) t = floor(t / 12.0) * 0.4 + fmin(fmod(t, 12.0), 0.4);  // 0.4 s move, rest  // move 1 s, rest 6 s
                *x = o->gx + o->gw * (0.5 + 0.33 * sin(t * 1.9));
                *y = o->gy + o->gh * (0.5 + 0.30 * sin(t * 2.7 + 0.6));
                return true;
            }
        }
        return false;
    }
    char buf[256];
    if (hypr_request("j/cursorpos", buf, sizeof buf) <= 0) return false;
    const char *e = buf + strlen(buf);
    return json_num(buf, e, "x", x) && json_num(buf, e, "y", y);
}


// ---------------------------------------------------------------- damage (v4)
//
// Every frame is still rendered in full (the plasma's own pass is cheap), but only the part of the
// surface that can have changed since the previous presented frame is reported to the compositor
// (eglSwapBuffersWithDamage). A pixel can only change if dye is visible there now or was in the
// previous frame. Both are bounded from the readback grids, which are a frame or more old:
//   D(S) = cells of the newest grid rendered at step k <= S whose exact max brightness is >= 1/255,
//          dilated by how far fluid can carry dye in S - k steps (1.5 x the fastest fluid in that
//          grid plus the velocity of every splat since, + one cell for the bilinear border),
//        + a box around every splat made after step k, as large as the splats since k can make
//          visible (summed Gaussians >= 1/4 of 1/255), dilated the same way for the steps since.
// damage = D(this frame) + D(previous frame). Full damage when nothing is known (new surface,
// buffer resized, no grid old enough).

static PFNEGLSWAPBUFFERSWITHDAMAGEKHRPROC swap_with_damage = NULL;
static bool dbg_full_damage, dbg_check, dbg_rects;  // CF_FULL_DAMAGE, CF_DAMAGE_CHECK, CF_DEBUG_RECTS (read once)
static bool dbg_stats;                              // someone reads the damage statistics: --bench, CF_DEBUG, CF_DAMAGE_LOG

#define DAMAGE_MAX_RECTS 192
struct damage {
    bool full;
    int nrects;
    EGLint rects[DAMAGE_MAX_RECTS * 4];  // buffer coordinates, origin bottom-left (EGL convention)
    double frac;                          // reported area / buffer area
    double frac_blur;                     // the same dilated by Hyprland's blur radius (estimate)
    unsigned char mask[GRID_W * GRID_MAX_H];
};

// Mark cells within (rx, ry) cells of every marked cell of src into dst.
static void dilate_cells(const unsigned char *src, unsigned char *dst, int gw, int gh, int rx, int ry) {
    static unsigned char tmp[GRID_W * GRID_MAX_H];
    for (int y = 0; y < gh; y++)
        for (int x = 0; x < gw; x++) {
            unsigned char v = 0;
            for (int i = x - rx < 0 ? 0 : x - rx, e = x + rx >= gw ? gw - 1 : x + rx; i <= e && !v; i++) v = src[y * gw + i];
            tmp[y * gw + x] = v;
        }
    for (int y = 0; y < gh; y++)
        for (int x = 0; x < gw; x++) {
            unsigned char v = 0;
            for (int j = y - ry < 0 ? 0 : y - ry, e = y + ry >= gh ? gh - 1 : y + ry; j <= e && !v; j++) v = tmp[j * gw + x];
            if (v) dst[y * gw + x] = 1;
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
}

// Visibility bound at step S into mask (OR). Returns false if no grid is old enough.
#define VIS_ON 8          // grid value of 0.5/255 (x16): a pixel can show
static double CARRY_SAFETY = 1.5;  // velocity can grow between the grid and S (vorticity); CF_CARRY tests it
static bool damage_bound(const struct output *o, long S, unsigned char *mask) {
    const struct readback *r = &o->rb;
    const struct grid_rec *g = NULL;
    for (int i = 0; i < r->nhist; i++)
        if (r->hist[i].step <= S) { g = &r->hist[i]; break; }
    if (!g) return false;
    const int gw = r->gw, gh = r->gh, N = gw * gh;
    const long n = S - g->step;
    const double cw = (double)o->width / gw, ch = (double)o->height / gh, cs = cw < ch ? cw : ch;
    const double sradius = cfg.splat_radius / 100.0;
    const double rpx2 = sradius * (double)o->height * o->height;   // Gaussian radius^2 in logical px^2
    const double hq = sqrt(12.0 * sradius) * o->height;            // half-size of a dye splat quad, px
    const double hqv = sqrt(16.0 * sradius) * o->height;           // ... of a velocity splat quad
    const double peak = cfg.color_intensity * vis_opacity();  // HyprBro looks
    // splats made after the grid and before S
    int idx[SPLAT_HIST], nspl = 0;
    long first = o->splat_n > SPLAT_HIST ? o->splat_n - SPLAT_HIST : 0;
    for (long i = first; i < o->splat_n; i++) {
        long st = o->splats[i % SPLAT_HIST].step;
        if (st >= g->step && st < S) idx[nspl++] = (int)(i % SPLAT_HIST);
    }
    if (first > 0 && o->splats[first % SPLAT_HIST].step >= g->step) return false;  // history overrun
    if (n == 0 && nspl == 0) {
        for (int k = 0; k < N; k++) if (g->vis[k] >= VIS_ON) mask[k] = 1;
        return true;
    }
    static float vl[GRID_W * GRID_MAX_H], faint[GRID_W * GRID_MAX_H];
    static int dist[GRID_W * GRID_MAX_H];
    // distance from a cell rect to a point, logical px (rows count from the bottom)
#define CELL_DIST(cx, cy, px, py, out)                                                                        \
    do {                                                                                                     \
        double ddx = fmax(fmax((cx) * cw - (px), (px) - ((cx) + 1) * cw), 0.0);                              \
        double ddy = fmax(fmax((cy) * ch - (py), (py) - ((cy) + 1) * ch), 0.0);                              \
        (out) = sqrt(ddx * ddx + ddy * ddy);                                                                 \
        (void)ddx;                                                                                           \
    } while (0)
    // local speed bound: the grid's plus the velocity the new splats add there
    for (int k = 0; k < N; k++) {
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
            const double carry = CARRY_SAFETY * vl[k] * n;
            if (dist[k] == 0 || (dist[k] < BIG && (dist[k] - 1) * cs < carry)) { mask[k] = 1; continue; }
            if (!nspl) continue;
            // new dye: the splats' summed Gaussians, moved by up to the carry since each was made,
            // against what the faint dye already there leaves to reach 0.5/255
            double have = (faint[k] >= VIS_ON ? VIS_ON - 0.5 : faint[k] + 0.5) / 16.0 / 255.0;
            double need = 0.5 / 255.0 - have, sum = 0;
            for (int j = 0; j < nspl && sum < need; j++) {
                const typeof(o->splats[0]) *sp = &o->splats[idx[j]];
                double c = CARRY_SAFETY * vl[k] * (double)(S - sp->step), dd;
                double py = o->height - sp->y;
                double bx = fmax(fmax(x * cw - (sp->x + hq), (sp->x - hq) - (x + 1) * cw), 0.0);
                double by = fmax(fmax(y * ch - (py + hq), (py - hq) - (y + 1) * ch), 0.0);
                if (sqrt(bx * bx + by * by) > c) continue;  // outside the quad it was drawn with, even after moving
                CELL_DIST(x, y, sp->x, py, dd);
                dd = fmax(dd - c, 0.0);
                sum += peak * exp(-dd * dd / rpx2);
            }
            if (sum >= need) mask[k] = 1;
        }
#undef CELL_DIST
    return true;
}

static double blur_expand_px = 100.0;  // Hyprland's blur damage radius in logical px (2*size*(2^passes-1)/scale)

static void compute_damage(const struct output *o, struct damage *d) {
    const int gw = o->rb.gw, gh = o->rb.gh;
    d->full = false;
    d->nrects = 0;
    memset(d->mask, 0, sizeof d->mask);
    if (!swap_with_damage || !cfg.damage || o->prev_step < 0 || o->bw != o->prev_bw || o->bh != o->prev_bh || !o->rb.ready ||
        dbg_full_damage || o->look_full > 0 || !damage_bound(o, o->steps_done, d->mask) || !damage_bound(o, o->prev_step, d->mask)) {
        d->full = true;
        d->frac = d->frac_blur = 1.0;
        return;
    }
    // area statistics
    int n = 0;
    for (int k = 0; k < gw * gh; k++) n += d->mask[k];
    d->frac = (double)n / (gw * gh);
    d->frac_blur = 0;
    if (dbg_stats) {
        static unsigned char ex[GRID_W * GRID_MAX_H];
        memset(ex, 0, sizeof ex);
        dilate_cells(d->mask, ex, gw, gh, (int)ceil(blur_expand_px / ((double)o->width / gw)),
                     (int)ceil(blur_expand_px / ((double)o->height / gh)));
        int ne = 0;
        for (int k = 0; k < gw * gh; k++) ne += ex[k];
        d->frac_blur = (double)ne / (gw * gh);
    }
    if (n == 0) return;  // nothing visible before or now: an empty damage
    // Rectangles: runs per row, merged with the row below when they span the same columns.
    int open_x0[GRID_W], open_x1[GRID_W], open_y0[GRID_W], nopen = 0;
    bool too_many = false;
    for (int y = 0; y <= gh; y++) {
        int runs_x0[GRID_W], runs_x1[GRID_W], nruns = 0;
        if (y < gh)
            for (int x = 0; x < gw; x++) {
                if (!d->mask[y * gw + x]) continue;
                int x0 = x;
                while (x < gw && d->mask[y * gw + x]) x++;
                runs_x0[nruns] = x0;
                runs_x1[nruns++] = x;
            }
        // close open rects that do not continue
        int keep_x0[GRID_W], keep_x1[GRID_W], keep_y0[GRID_W], nkeep = 0;
        bool used[GRID_W] = {0};
        for (int i = 0; i < nopen; i++) {
            int match = -1;
            for (int j = 0; j < nruns; j++)
                if (!used[j] && runs_x0[j] == open_x0[i] && runs_x1[j] == open_x1[i]) { match = j; break; }
            if (match >= 0) {
                used[match] = true;
                keep_x0[nkeep] = open_x0[i]; keep_x1[nkeep] = open_x1[i]; keep_y0[nkeep++] = open_y0[i];
            } else if (d->nrects < DAMAGE_MAX_RECTS) {
                // cell rect -> buffer rect, padded by one buffer pixel for the compositor's filtering
                int bx0 = (int)floor((double)open_x0[i] * o->bw / gw) - 1, bx1 = (int)ceil((double)open_x1[i] * o->bw / gw) + 1;
                int by0 = (int)floor((double)open_y0[i] * o->bh / gh) - 1, by1 = (int)ceil((double)y * o->bh / gh) + 1;
                if (bx0 < 0) bx0 = 0;
                if (by0 < 0) by0 = 0;
                if (bx1 > o->bw) bx1 = o->bw;
                if (by1 > o->bh) by1 = o->bh;
                EGLint *rc = &d->rects[d->nrects++ * 4];
                rc[0] = bx0; rc[1] = by0; rc[2] = bx1 - bx0; rc[3] = by1 - by0;
            } else too_many = true;
        }
        nopen = 0;
        for (int i = 0; i < nkeep; i++) { open_x0[nopen] = keep_x0[i]; open_x1[nopen] = keep_x1[i]; open_y0[nopen++] = keep_y0[i]; }
        for (int j = 0; j < nruns; j++)
            if (!used[j]) { open_x0[nopen] = runs_x0[j]; open_x1[nopen] = runs_x1[j]; open_y0[nopen++] = y; }
    }
    if (too_many) {  // far more fragmented than seen in practice: report the bounding box instead
        int x0 = gw, x1 = 0, y0 = gh, y1 = 0;
        for (int y = 0; y < gh; y++)
            for (int x = 0; x < gw; x++)
                if (d->mask[y * gw + x]) {
                    if (x < x0) x0 = x;
                    if (x + 1 > x1) x1 = x + 1;
                    if (y < y0) y0 = y;
                    if (y + 1 > y1) y1 = y + 1;
                }
        int bx0 = (int)floor((double)x0 * o->bw / gw) - 1, bx1 = (int)ceil((double)x1 * o->bw / gw) + 1;
        int by0 = (int)floor((double)y0 * o->bh / gh) - 1, by1 = (int)ceil((double)y1 * o->bh / gh) + 1;
        if (bx0 < 0) bx0 = 0;
        if (by0 < 0) by0 = 0;
        if (bx1 > o->bw) bx1 = o->bw;
        if (by1 > o->bh) by1 = o->bh;
        d->nrects = 1;
        d->rects[0] = bx0; d->rects[1] = by0; d->rects[2] = bx1 - bx0; d->rects[3] = by1 - by0;
    }
}

// Damage statistics (CF_DEBUG / --bench) and the pixel check (CF_DAMAGE_CHECK=1: reads back every
// frame before it is presented and counts changed pixels outside the reported damage; test only,
// it stalls the GPU).
static struct {
    long frames, full, moving_frames, fade_frames, empty;
    double sum, sum_blur, moving_sum, moving_blur, fade_sum, fade_blur;
    long check_frames, check_changed, check_outside;
    int check_maxdelta;
    double check_frac_changed, check_frac_visible, check_frac_cells, check_frac_viscells;
} dstat;
static double chk_changed, chk_visible, chk_cells, chk_viscells;  // last frame's check numbers (for the log)
static FILE *damage_log = NULL;

static void damage_check(struct output *o, const struct damage *d) {
    static unsigned char *prev = NULL, *cur = NULL, *inside = NULL;
    static int pw = 0, ph = 0;
    const int w = o->bw, h = o->bh;
    if (w != pw || h != ph) {
        free(prev); free(cur); free(inside);
        prev = calloc((size_t)w * h, 4);
        cur = calloc((size_t)w * h, 4);
        inside = calloc((size_t)w * h, 1);
        pw = w; ph = h;
        glReadPixels(0, 0, w, h, GL_RGBA, GL_UNSIGNED_BYTE, prev);
        return;
    }
    glReadPixels(0, 0, w, h, GL_RGBA, GL_UNSIGNED_BYTE, cur);
    if (!d->full) {
        memset(inside, 0, (size_t)w * h);
        for (int i = 0; i < d->nrects; i++) {
            const EGLint *rc = &d->rects[i * 4];
            for (int y = rc[1]; y < rc[1] + rc[3]; y++) memset(inside + (size_t)y * w + rc[0], 1, (size_t)rc[2]);
        }
        long changed = 0, outside = 0, visible = 0;
        static unsigned char cellchg[GRID_W * GRID_MAX_H];
        const int gw = o->rb.gw, gh = o->rb.gh;
        memset(cellchg, 0, sizeof cellchg);
        static unsigned char cellvis[GRID_W * GRID_MAX_H];
        memset(cellvis, 0, sizeof cellvis);
        for (size_t p = 0; p < (size_t)w * h; p++) {
            const unsigned char *a = prev + p * 4, *b = cur + p * 4;
            if (a[3] || b[3]) { visible++; cellvis[(int)((p / w) * gh / h) * gw + (int)((p % w) * gw / w)] = 1; }
            if (a[0] == b[0] && a[1] == b[1] && a[2] == b[2] && a[3] == b[3]) continue;
            changed++;
            cellchg[(int)((p / w) * gh / h) * gw + (int)((p % w) * gw / w)] = 1;
            if (inside[p]) continue;
            outside++;
            for (int c = 0; c < 4; c++) {
                int dd = abs((int)a[c] - (int)b[c]);
                if (dd > dstat.check_maxdelta) dstat.check_maxdelta = dd;
            }
        }
        dstat.check_frames++;
        dstat.check_changed += changed;
        dstat.check_outside += outside;
        int nc = 0;
        int nv = 0;
        for (int k = 0; k < gw * gh; k++) { nc += cellchg[k]; nv += cellvis[k]; }
        chk_viscells = (double)nv / (gw * gh);
        dstat.check_frac_viscells += chk_viscells;
        chk_changed = (double)changed / ((double)w * h);
        chk_visible = (double)visible / ((double)w * h);
        chk_cells = (double)nc / (gw * gh);
        dstat.check_frac_changed += chk_changed;
        dstat.check_frac_visible += chk_visible;
        dstat.check_frac_cells += chk_cells;
        if (outside && getenv("CF_DEBUG"))
            fprintf(stderr, "[%s] damage check: %ld changed px outside the damage (frame %ld)\n", o->name, outside, o->frame_no);
    }
    unsigned char *t = prev; prev = cur; cur = t;
}

static bool last_damage_full;
static double last_damage_frac, last_damage_blur;
static void present(struct output *o, double still, int fps, int steps) {
    static struct damage d;
    compute_damage(o, &d);
    last_damage_full = d.full;
    last_damage_frac = d.frac;
    last_damage_blur = d.frac_blur;
    if (dbg_check) damage_check(o, &d);
    dstat.frames++;
    if (d.full) dstat.full++;
    else if (d.frac == 0) dstat.empty++;
    dstat.sum += d.frac;
    dstat.sum_blur += d.frac_blur;
    if (still < 0.1) { dstat.moving_frames++; dstat.moving_sum += d.frac; dstat.moving_blur += d.frac_blur; }
    else { dstat.fade_frames++; dstat.fade_sum += d.frac; dstat.fade_blur += d.frac_blur; }
    if (damage_log)
        fprintf(damage_log, "%.4f %.3f %d %d %d %.4f %.4f %d %dx%d %.4f %.4f %.4f %.4f\n", now_s(), still, fps, steps, d.full ? 1 : 0, d.frac,
                d.frac_blur, d.nrects, o->bw, o->bh, chk_changed, chk_visible, chk_cells, chk_viscells);
    bool ok = false;
    if (!d.full && swap_with_damage) {
        if (d.nrects == 0) {  // nothing changed: still commit (frame callback pacing), with a 1 px damage
            EGLint one[4] = {0, 0, 1, 1};
            ok = swap_with_damage(egl_display, o->egl_surface, one, 1);
        } else {
            if (dbg_rects)
                fprintf(stderr, "rect0 (EGL, bottom-left) %d,%d %dx%d of %dx%d\n", d.rects[0], d.rects[1], d.rects[2], d.rects[3], o->bw, o->bh);
            ok = swap_with_damage(egl_display, o->egl_surface, d.rects, fx_join_rects(d.rects, d.nrects, FX_JOIN));
        }
    }
    if (!ok) eglSwapBuffers(egl_display, o->egl_surface);
    o->prev_step = o->steps_done;
    o->prev_bw = o->bw;
    o->prev_bh = o->bh;
    o->prev_end_fade = o->end_fade;  // HyprBro
    if (o->look_full > 0) o->look_full--;
}

// ---------------------------------------------------------------- frame

static const double STEP = 1.0 / 60.0;  // simulation step (the original runs step(0.016) per 60 Hz frame)

// While the colors fade out after the cursor stops, render only as often as the fluid's motion
// needs: visible dye may move at most this many logical px between two frames (the speed is
// weighted by brightness, see the reduction shader). The first 0.5 s after the cursor stops stays
// at the full rate: that is the fast swirl right behind the cursor.
#define FADE_MAX_PX_PER_FRAME 5.0f

// Top render rate for an output. Behind covering windows the plasma is only seen through their
// blur, so it presents at covered_fps (30): the simulation still takes every 60 Hz step and every
// splat sub-step, only every other result is shown. Each shown frame makes Hyprland re-blur and
// redraw the whole monitor, which costs several times more than the plasma itself.
// v5: with opacity_scaling the level of the covering windows' opacity lowers it further.
static int top_fps(const struct output *o) {
    if (!o->covered || (o->subsurface && fx_on() && fx_blur_pacing_supported())) return cfg.fps;
    int f = QLEVELS[output_level(o)].fps;
    return f < cfg.covered_fps ? f : cfg.covered_fps;
}

static int pick_fps(const struct output *o, double still) {
    const int top = top_fps(o);
    if (still < 0.5 || !o->rb.have) return top;
    static const int levels[] = {30, 20, 15, 12, 10};  // divide 60, so each frame is whole sim steps
    int best = top;
    for (size_t i = 0; i < sizeof levels / sizeof levels[0]; i++) {
        int f = levels[i];
        if (f >= top || f < (cfg.fade_fps < top ? cfg.fade_fps : top)) continue;
        if (o->rb.speed * (60 / f) <= FADE_MAX_PX_PER_FRAME) best = f;
    }
    return best;
}

#include "effects/slot.c"  // HyprBro mouse effects

static void render_output(struct output *o, double t) {
    if (fx_on()) {  // HyprBro effects: another effect follows the pointer
        fx_render_output(o, t);
        return;
    }
    if (!ensure_egl(o)) return;
    if (!eglMakeCurrent(egl_display, o->egl_surface, o->egl_surface, egl_context)) return;
    int want_w, want_h;
    o->level = output_level(o);
    // v5: the level's dye grid (resampled in place; the velocity grid is never touched)
    if (sim_set_dye(&o->sim, o->width, o->height, output_dye(o))) {
        readback_init(&o->rb, &o->sim);  // new block grid; damage is full until the next readback
        o->prev_step = -1;
    }
    display_size(o->width, o->height, o->covered, output_dye(o), &want_w, &want_h);
    if (want_w != o->bw || want_h != o->bh) {  // adaptive: windows came or went
        wl_egl_window_resize(o->egl_window, want_w, want_h, 0, 0);
        o->bw = want_w;
        o->bh = want_h;
    }

    if (t - o->last_color_change > cfg.color_every) {  // original: every 100 ms (HyprBro looks: color_every)
        generate_color(o->color);
        o->last_color_change = t;
    }

    // Spread this frame's cursor movement over the simulation sub-steps, so a lower frame rate
    // still produces a continuous stroke with the same force as the 60 Hz original.
    int fps = o->cur_fps > 0 ? o->cur_fps : top_fps(o);
    if (fps > top_fps(o)) fps = top_fps(o);  // windows just came over the monitor
    int steps = (int)lround((1.0 / fps) / STEP);
    if (steps < 1) steps = 1;
    double fx = o->lx, fy = o->ly;
    double tx = o->px, ty = o->py;
    bool splat = o->pending && o->has_last;
    // Dim, slow end of a fade (no new splats, visible dye moving <= ~3 px per frame): one step of
    // 'steps' x dt instead of 'steps' small ones. Compared offscreen against the original: closer
    // than the original is to itself with a 0.01 px nudge; merging more than 3 steps drifts.
    int merge = 1;
    if (!splat && steps > 1 && steps <= 3 && o->rb.have && o->rb.speed * steps <= 3.0f) merge = steps;
    for (int i = 0; i < steps; i += merge) {
        if (splat) {
            double a0 = (double)i / steps, a1 = (double)(i + 1) / steps;
            double x0 = fx + (tx - fx) * a0, y0 = fy + (ty - fy) * a0;
            double x1 = fx + (tx - fx) * a1, y1 = fy + (ty - fy) * a1;
            float dx = (float)((x1 - x0) * cfg.splat_force), dy = (float)((y1 - y0) * cfg.splat_force);
            if (dx != 0 || dy != 0) {
                sim_splat(&o->sim, (float)o->width, (float)o->height, (float)x1, (float)y1, dx, dy, o->color);
                typeof(o->splats[0]) *sp = &o->splats[o->splat_n++ % SPLAT_HIST];
                sp->step = o->steps_done + i;
                sp->x = (float)x1;
                sp->y = (float)y1;
                // the velocity it adds, in logical px per step (see speedScale in readback_request)
                sp->speed = sqrtf(dx * dx + dy * dy) * 0.016f * (float)o->width / (float)o->sim.simW;
            }
        }
        sim_step(&o->sim, 0.016f, merge);
    }
    o->steps_done += steps;
    o->frame_no++;
    if (o->pending) {
        o->lx = o->px;
        o->ly = o->py;
        o->has_last = true;
        o->pending = false;
    }

    readback_poll(&o->rb, o->frame_no);
    double still = t - o->last_motion;
    // Faded out (nothing visible for 3 readbacks in a row), or the idle_seconds upper bound: remove
    // the surface entirely so the compositor has nothing to draw or re-blur.
    if (still > cfg.idle_seconds || (still > 0.5 && o->rb.invisible >= 3)) {
        destroy_surface(o);
        o->active = false;
        o->has_last = false;
        o->cur_fps = cfg.fps;
        return;
    }
    readback_request(&o->rb, &o->sim, (float)o->width, o->steps_done, o->frame_no);
    // HyprBro: near the idle_seconds bound, fade out over the last second instead of cutting (a lingering look,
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
    struct wl_callback *cb = wl_surface_frame(o->surface);
    wl_callback_add_listener(cb, &frame_listener, o);
    o->frame_cb = cb;
    o->frame_pending = true;
    present(o, still, fps, steps);
    static double last_log = 0;
    if (getenv("CF_DEBUG") && t - last_log > 0.25) {
        last_log = t;
        fprintf(stderr, "[%s] still %5.2fs fps %2d vis %.3f speed %5.2f px/step invisible %d buffer %dx%d dye %dx%d%s level %d (min opacity %.2f) damage %s%.1f%% (blur-expanded %.1f%%)\n", o->name,
                still, fps, o->rb.vis, o->rb.speed, o->rb.invisible, o->bw, o->bh, o->sim.dyeW, o->sim.dyeH, o->covered ? " (covered)" : "", o->level, o->min_alpha,
                last_damage_full ? "full " : "", last_damage_frac * 100.0, last_damage_blur * 100.0);
    }

    bench_frames++;
    o->cur_fps = pick_fps(o, still);
}

static GLuint make_rgba8_target(int w, int h, GLuint *tex) {
    GLuint fb;
    glGenTextures(1, tex);
    glBindTexture(GL_TEXTURE_2D, *tex);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR);
    glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA8, w, h, 0, GL_RGBA, GL_UNSIGNED_BYTE, NULL);
    glGenFramebuffers(1, &fb);
    glBindFramebuffer(GL_FRAMEBUFFER, fb);
    glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, *tex, 0);
    return fb;
}

// --selftest OUT.rgba [EXTRA_STEPS]: run the simulation offscreen along a scripted cursor path (no
// window, no cursor movement) and write the final 1280x720 premultiplied RGBA frame as the screen
// would show it (display buffer stretched bilinearly, like the compositor does).
// --profile: the same path at 1920x1080 for 600 frames, timed on the GPU per stage.
static int selftest(const char *out_path, int extra_steps, bool profile) {
    int W = profile ? 1920 : 1280, H = profile ? 1080 : 720;
    if (getenv("CF_SELFTEST_SIZE")) sscanf(getenv("CF_SELFTEST_SIZE"), "%dx%d", &W, &H);  // test knob
    if (!eglMakeCurrent(egl_display, EGL_NO_SURFACE, EGL_NO_SURFACE, egl_context)) {
        fprintf(stderr, "selftest: surfaceless context unsupported\n");
        return 1;
    }
    srand(12345);  // the same colors every run, so runs can be compared
    if (getenv("CF_RENDER_SCALE")) cfg.render_scale = strtof(getenv("CF_RENDER_SCALE"), NULL);
    init_gl();
    GLuint tex, dtex = 0;
    GLuint fb = make_rgba8_target(W, H, &tex);
    int bw, bh;
    display_size(W, H, false, cfg.dye_resolution, &bw, &bh);
    GLuint dfb = (bw == W && bh == H) ? fb : make_rgba8_target(bw, bh, &dtex);
    display_fb = dfb;
    struct sim s = {0};
    sim_init(&s, W, H);
    struct readback rb = {0};
    readback_init(&rb, &s);

    PFNGLQUERYCOUNTEREXTPROC query_counter = (PFNGLQUERYCOUNTEREXTPROC)eglGetProcAddress("glQueryCounterEXT");
    PFNGLGETQUERYOBJECTUI64VEXTPROC query_u64 = (PFNGLGETQUERYOBJECTUI64VEXTPROC)eglGetProcAddress("glGetQueryObjectui64vEXT");
    enum { Q_START, Q_SPLAT, Q_STEP, Q_READBACK, Q_DISPLAY, Q_N };
    static const char *qname[Q_N] = {"", "splat", "simulation step", "readback grid", "display"};
    GLuint q[4][Q_N];
    double qsum[Q_N] = {0};
    int qcount = 0;
    if (getenv("CF_NOQUERY")) query_counter = NULL;
    if (profile && query_counter) for (int i = 0; i < 4; i++) glGenQueries(Q_N, q[i]);
#define MARK(i) do { if (profile && query_counter) query_counter(q[f % 4][i], GL_TIMESTAMP_EXT); } while (0)

    float color[3];
    double cx = W / 2.0, cy = H / 2.0, rx = W * 300.0 / 1280, ry = H * 200.0 / 720;
    double lx = cx + rx, ly = cy;
    int frames = profile ? 600 : 75;
    double t0 = now_s();
    for (int f = 0; f < frames; f++) {
        if (profile && query_counter && f >= 3) {  // results of 3 frames ago are ready by now
            GLuint64 v[Q_N];
            for (int i = 0; i < Q_N; i++) query_u64(q[(f - 3) % 4][i], GL_QUERY_RESULT_EXT, &v[i]);
            for (int i = 1; i < Q_N; i++) qsum[i] += (v[i] - v[i - 1]) / 1e6;
            qcount++;
        }
        MARK(Q_START);
        if (f % 6 == 0) generate_color(color);
        double a = f * 0.09;
        double x = cx + rx * cos(a), y = cy + ry * sin(a * 1.3);
        sim_splat(&s, W, H, (float)x, (float)y, (float)((x - lx) * cfg.splat_force), (float)((y - ly) * cfg.splat_force), color);
        MARK(Q_SPLAT);
        sim_step(&s, 0.016f, 1);
        MARK(Q_STEP);
        readback_poll(&rb, f);
        readback_request(&rb, &s, (float)W, f, f);
        MARK(Q_READBACK);
        if (profile) sim_display(&s, bw, bh, (float)W, (float)H);
        MARK(Q_DISPLAY);
        lx = x;
        ly = y;
    }
#undef MARK
    if (profile && !query_counter) {
        glFinish();
        printf("throughput: %.3f ms per frame (wall, GPU-bound)\n", (now_s() - t0) * 1000.0 / frames);
        return 0;
    }
    if (profile) {
        double total = 0;
        for (int i = 1; i < Q_N; i++) total += qsum[i] / qcount;
        printf("profile %dx%d (display %dx%d), GPU ms per frame:\n", W, H, bw, bh);
        for (int i = 1; i < Q_N; i++) printf("  %-16s %.3f\n", qname[i], qsum[i] / qcount);
        printf("  %-16s %.3f\n", "total", total);
        glFinish();
        readback_poll(&rb, 1L << 40);
        printf("readback: vis %.3f speed %.2f px/step\n", rb.vis, rb.speed);
        return 0;
    }
    if (getenv("CF_REDUCE_BENCH")) {  // time the readback grid alone: N passes, wall clock
        int n = atoi(getenv("CF_REDUCE_BENCH"));
        glFinish();
        double t1 = now_s();
        for (int i = 0; i < n; i++) reduce_draw(&rb, &s, (float)W);
        glFinish();
        printf("readback grid: %.4f ms per pass (wall, %d passes)\n", (now_s() - t1) * 1000.0 / n, n);
        return 0;
    }
    if (getenv("CF_STAGE_BENCH")) {  // wall-clock cost of each stage alone, GPU-bound, N repetitions
        int n = atoi(getenv("CF_STAGE_BENCH"));
        int sizes[3][2] = {{W, H}, {0, 0}, {0, 0}};
        resolution(cfg.dye_resolution, W, H, &sizes[1][0], &sizes[1][1]);
        GLuint t2, f2 = make_rgba8_target(sizes[1][0], sizes[1][1], &t2);
        for (int k = 0; k < 4; k++) {
            glFinish();
            double t1 = now_s();
            for (int i = 0; i < n; i++) {
                if (k == 0) sim_step(&s, 0.016f, 1);
                else if (k == 1) { display_fb = fb; sim_display(&s, W, H, (float)W, (float)H); }
                else if (k == 2) { display_fb = f2; sim_display(&s, sizes[1][0], sizes[1][1], (float)W, (float)H); }
                else reduce_draw(&rb, &s, (float)W);
            }
            glFinish();
            static const char *nm[] = {"simulation step", "display full res", "display dye res", "readback grid"};
            printf("%-18s %.4f ms (wall, %d reps)\n", nm[k], (now_s() - t1) * 1000.0 / n, n);
        }
        return 0;
    }
    for (int f = 0; f < extra_steps; f++) sim_step(&s, 0.016f, 1);  // let it swirl after the stroke
    sim_display(&s, bw, bh, (float)W, (float)H);
    if (dfb != fb) {  // stretch to the screen size the way the compositor does
        glBindFramebuffer(GL_READ_FRAMEBUFFER, dfb);
        glBindFramebuffer(GL_DRAW_FRAMEBUFFER, fb);
        glBlitFramebuffer(0, 0, bw, bh, 0, 0, W, H, GL_COLOR_BUFFER_BIT, GL_LINEAR);
    }
    glFinish();
    double ms = (now_s() - t0) * 1000.0 / (frames + extra_steps);
    unsigned char *px = malloc((size_t)W * H * 4);
    glBindFramebuffer(GL_FRAMEBUFFER, fb);
    glReadPixels(0, 0, W, H, GL_RGBA, GL_UNSIGNED_BYTE, px);
    FILE *fo = fopen(out_path, "wb");
    if (!fo) return 1;
    for (int y = H - 1; y >= 0; y--) fwrite(px + (size_t)y * W * 4, 1, (size_t)W * 4, fo);  // flip to top-down
    fclose(fo);
    free(px);
    glFinish();
    readback_poll(&rb, 1L << 40);
    printf("selftest: wrote %dx%d frame (display %dx%d), %.2f ms GPU+CPU per simulated frame, readback vis %.3f speed %.2f\n",
           W, H, bw, bh, ms, rb.vis, rb.speed);
    return 0;
}

// ---------------------------------------------------------------- main

static void init_egl(bool headless) {
    egl_display = headless ? eglGetPlatformDisplay(EGL_PLATFORM_SURFACELESS_MESA, EGL_DEFAULT_DISPLAY, NULL)
                           : eglGetDisplay((EGLNativeDisplayType)display);
    if (egl_display == EGL_NO_DISPLAY || !eglInitialize(egl_display, NULL, NULL)) {
        fprintf(stderr, "cursor-fluid: EGL init failed\n");
        exit(1);
    }
    eglBindAPI(EGL_OPENGL_ES_API);
    const EGLint attrs[] = {EGL_SURFACE_TYPE, headless ? EGL_PBUFFER_BIT : EGL_WINDOW_BIT, EGL_RENDERABLE_TYPE, EGL_OPENGL_ES3_BIT,
                            EGL_RED_SIZE, 8, EGL_GREEN_SIZE, 8, EGL_BLUE_SIZE, 8, EGL_ALPHA_SIZE, 8, EGL_NONE};
    EGLint n = 0;
    if (!eglChooseConfig(egl_display, attrs, &egl_config, 1, &n) || n < 1) {
        fprintf(stderr, "cursor-fluid: no suitable EGL config\n");
        exit(1);
    }
    const char *eext = eglQueryString(egl_display, EGL_EXTENSIONS);
    if (eext && strstr(eext, "EGL_KHR_swap_buffers_with_damage"))
        swap_with_damage = (PFNEGLSWAPBUFFERSWITHDAMAGEKHRPROC)eglGetProcAddress("eglSwapBuffersWithDamageKHR");
    else if (eext && strstr(eext, "EGL_EXT_swap_buffers_with_damage"))
        swap_with_damage = (PFNEGLSWAPBUFFERSWITHDAMAGEKHRPROC)eglGetProcAddress("eglSwapBuffersWithDamageEXT");
    if (getenv("CF_DEBUG")) fprintf(stderr, "cursor-fluid: swap with damage %s\n", swap_with_damage ? "supported" : "unsupported (full damage)");
    const EGLint ctx_attrs[] = {EGL_CONTEXT_MAJOR_VERSION, 3, EGL_CONTEXT_MINOR_VERSION, 0, EGL_NONE};
    egl_context = eglCreateContext(egl_display, egl_config, EGL_NO_CONTEXT, ctx_attrs);
    if (egl_context == EGL_NO_CONTEXT) {
        fprintf(stderr, "cursor-fluid: eglCreateContext failed\n");
        exit(1);
    }
}

// HyprBro: SIGHUP (bro plasma set ...) re-reads config, config.look and config.level, so a new look or knob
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
    fx_reloaded();  // HyprBro effects
    if (!tryon.worn)  // a drag reloads many times a second
        fprintf(stderr, "cursor-fluid: config reloaded (looks and knobs apply now; grid sizes and layer at the next start)\n");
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

int main(int argc, char **argv) {
    cfg_boot = cfg;  // HyprBro: the compiled-in defaults, the base of every reload
    load_config();
    fx_boot();  // HyprBro effects
    srand((unsigned)time(NULL) ^ (unsigned)getpid());
    signal(SIGINT, on_signal);
    signal(SIGTERM, on_signal);
    signal(SIGPIPE, SIG_IGN);
    signal(SIGHUP, on_hup);  // HyprBro: reload

    bool profile = argc > 1 && !strcmp(argv[1], "--profile");
    if (profile || (argc > 2 && !strcmp(argv[1], "--selftest"))) {
        init_egl(true);
        return selftest(profile ? "/dev/null" : argv[2], profile ? 0 : (argc > 3 ? atoi(argv[3]) : 20), profile);
    }

    if (!getenv("HYPRLAND_INSTANCE_SIGNATURE")) {
        fprintf(stderr, "cursor-fluid: needs Hyprland (HYPRLAND_INSTANCE_SIGNATURE not set)\n");
        return 1;
    }
    // Block before EGL creates workers. ppoll releases the mask atomically
    // so a reload or stop just before an indefinite wait cannot be lost.
    sigset_t blocked, previous;
    sigemptyset(&blocked);
    sigaddset(&blocked, SIGTERM);
    sigaddset(&blocked, SIGINT);
    sigaddset(&blocked, SIGHUP);
    if (sigprocmask(SIG_BLOCK, &blocked, &previous)) return 1;
    display = wl_display_connect(NULL);
    if (!display) {
        fprintf(stderr, "cursor-fluid: cannot connect to Wayland\n");
        return 1;
    }
    wl_list_init(&outputs);
    registry = wl_display_get_registry(display);
    wl_registry_add_listener(registry, &registry_listener, NULL);
    wl_display_roundtrip(display);
    wl_display_roundtrip(display);
    if (!compositor || !layer_shell) {
        fprintf(stderr, "cursor-fluid: compositor lacks wlr-layer-shell\n");
        return 1;
    }
    init_egl(false);
    if (argc > 2 && !strcmp(argv[1], "--bench")) {
        bench_mode = true;
        bench_secs = atof(argv[2]);
        if (argc > 3) snprintf(bench_mon, sizeof bench_mon, "%s", argv[3]);
        bench_bursts = argc > 4 && !strcmp(argv[4], "bursts");
        bench_taps = argc > 4 && !strcmp(argv[4], "taps");
        bench_flicks = argc > 4 && !strcmp(argv[4], "flicks");
        cfg.pause_for_games = cfg.pause_in_fullscreen = cfg.follow_send = false;
        bench_t0 = now_s();
    }
    double gpu0 = bench_mode ? self_gpu_ns() : 0;
    if (getenv("CF_DAMAGE_LOG")) damage_log = fopen(getenv("CF_DAMAGE_LOG"), "w");
    if (getenv("CF_BLUR_EXPAND")) blur_expand_px = atof(getenv("CF_BLUR_EXPAND"));
    if (getenv("CF_CARRY")) CARRY_SAFETY = atof(getenv("CF_CARRY"));
    dbg_full_damage = getenv("CF_FULL_DAMAGE") != NULL;
    dbg_check = getenv("CF_DAMAGE_CHECK") != NULL;
    dbg_rects = getenv("CF_DEBUG_RECTS") != NULL;
    dbg_stats = bench_mode || damage_log || getenv("CF_DEBUG");
    if (getenv("CF_BENCH_SPEED")) bench_speed = atof(getenv("CF_BENCH_SPEED"));
    if (!bench_mode) tryon_listen();

    double last_gx = NAN, last_gy = NAN;
    double next_poll = 0;
    double windows_every = 2.0;
    bool stroking = false;  // the pointer moved between the last two samples
    int tidy_left = 0;      // steps of tidy_asleep() owed since something was last drawn
    int wl_fd = wl_display_get_fd(display);
    // A pointer moved by a program is no input and wakes nobody. Sleeping before it was seen to move once would miss
    // it altogether, so keep looking, four times a second, until it moves or half a minute has passed.
    double look_until = now_s() + 30.0;

    while (running) {
        bool hup = reload_pending;  // HyprBro
        if (hup) reload_pending = 0;
        if (tryon_due(hup)) {
            reload_config();
            tryon_shown();
        }
        double t = now_s();
        if (bench_mode && t - bench_t0 > bench_secs) {
            double secs = t - bench_t0;
            printf("bench: %s %s %.1fs, %ld frames (%.1f fps avg), own GPU %.1f%%\n", bench_mon,
                   bench_bursts ? "bursts" : bench_taps ? "taps" : bench_flicks ? "flicks" : "sweep", secs, bench_frames, bench_frames / secs,
                   (self_gpu_ns() - gpu0) / 1e9 / secs * 100.0);
            printf("damage: %ld frames, %ld full, %ld empty; mean reported %.1f%% of the surface (blur-expanded %.1f%%); "
                   "moving %ld frames %.1f%% (%.1f%%); fade %ld frames %.1f%% (%.1f%%)\n",
                   dstat.frames, dstat.full, dstat.empty, 100.0 * dstat.sum / (dstat.frames ? dstat.frames : 1),
                   100.0 * dstat.sum_blur / (dstat.frames ? dstat.frames : 1), dstat.moving_frames,
                   100.0 * dstat.moving_sum / (dstat.moving_frames ? dstat.moving_frames : 1),
                   100.0 * dstat.moving_blur / (dstat.moving_frames ? dstat.moving_frames : 1), dstat.fade_frames,
                   100.0 * dstat.fade_sum / (dstat.fade_frames ? dstat.fade_frames : 1),
                   100.0 * dstat.fade_blur / (dstat.fade_frames ? dstat.fade_frames : 1));
            if (dstat.check_frames)
                printf("damage check: %ld frames compared, %ld changed px outside the damage (max delta %d); per frame: "
                       "%.1f%% of pixels changed, %.1f%% of cells hold a change, %.1f%% of pixels (%.1f%% of cells) non-zero now or before\n",
                       dstat.check_frames, dstat.check_outside, dstat.check_maxdelta,
                       100.0 * dstat.check_frac_changed / dstat.check_frames, 100.0 * dstat.check_frac_cells / dstat.check_frames,
                       100.0 * dstat.check_frac_visible / dstat.check_frames, 100.0 * dstat.check_frac_viscells / dstat.check_frames);
            break;
        }

        // Surfaces for new outputs (or outputs whose surface was closed).
        struct output *o;
        wl_list_for_each(o, &outputs, link) {
            if (o->surface_dead) destroy_surface(o);
            // Surfaces exist only while the effect is animating; idle = nothing mapped at all.
            if (o->active && !o->surface && o->name[0]) create_surface(o);
        }

        if (geometry_dirty || t - last_geometry_query > 3.0) refresh_geometry();

        bool any_active = false;
        wl_list_for_each(o, &outputs, link) any_active |= o->active;

        // A stroke needs the pointer once per frame, right before it draws.
        bool frame_due = false;
        if (stroking)
            wl_list_for_each(o, &outputs, link)
                frame_due |= o->active && o->configured && !o->frame_pending && o->surface && t >= o->next_frame;

        bool sampled = false;
        if (sample_now || frame_due || t >= next_poll) {
            sample_now = stroking = false;
            double gx, gy;
            if (cursor_pos(&gx, &gy)) {
                sampled = true;
                bool moved = !isnan(last_gx) && (gx != last_gx || gy != last_gy);
                bool tracking = moved || any_active;
                stroking = moved && !bench_mode;
                if (tracking && cfg.pause_in_fullscreen && t - last_fullscreen_query > 0.5) refresh_fullscreen();
                // v5: re-check every 0.5 s while an output is hidden or runs a lowered dye grid (a window
                // closing there must bring full quality back quickly), else every 2 s as before
                bool fast = false;
                wl_list_for_each(o, &outputs, link) fast |= o->hidden || o->hide_seen > 0 || (o->active && o->level >= 2);
                double every = windows_every = fast ? 0.5 : 2.0;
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
                        look_until = 0;
                        if (!o->has_last) {
                            o->lx = lx;
                            o->ly = ly;
                            o->has_last = true;
                        }
                        o->px = lx;
                        o->py = ly;
                        o->pending = true;
                        o->last_motion = t;
                        if (!o->active) {
                            o->active = true;
                            o->next_frame = t;
                            o->cur_fps = top_fps(o);
                            if (!o->surface && o->name[0]) create_surface(o);
                        } else if (o->cur_fps != top_fps(o)) {
                            o->cur_fps = top_fps(o);  // moving again: back to the top rate right away
                            if (o->next_frame > t) o->next_frame = t;
                        }
                        any_active = true;
                    } else if (!moved) {
                        if (!o->has_last) {
                            o->lx = lx;
                            o->ly = ly;
                            o->has_last = true;
                        }
                    }
                }
                last_gx = gx;
                last_gy = gy;
            }
            // Between frames of a stroke nothing reads the pointer. With no input at all it cannot move: only the
            // window and game checks above still need a turn, and the next input wakes the loop at once.
            next_poll = t + (!any_active ? 1.0 / cfg.idle_poll_hz : stroking ? 0.05 : 1.0 / cfg.fps);
            if (any_active && input_idle && !bench_mode) {
                double check = t + 1.0;
                if (cfg.pause_in_fullscreen) check = fmin(check, last_fullscreen_query + 0.501);
                if (cfg.pause_for_games || cfg.opacity_scaling) check = fmin(check, last_game_query + windows_every + 0.001);
                if (cfg.follow_send) check = fmin(check, last_level_check + 2.001);
                next_poll = fmax(next_poll, check);
            }
        }

        wl_list_for_each(o, &outputs, link) {
            if (!o->active || !o->configured || o->frame_pending || !o->surface) continue;
            if (t < o->next_frame) continue;
            render_output(o, t);
            double frame_interval = 1.0 / (o->cur_fps > 0 ? o->cur_fps : top_fps(o));
            o->next_frame = (t - o->next_frame < frame_interval) ? o->next_frame + frame_interval : t + frame_interval;
        }

        // Sleep until the next poll/frame or until Wayland has events.
        double wake = next_poll;
        wl_list_for_each(o, &outputs, link) {
            if (o->active && !o->frame_pending && o->next_frame < wake) wake = o->next_frame;
        }
        int timeout = (int)ceil((wake - now_s()) * 1000.0);
        if (timeout < 0) timeout = 0;
        if (timeout > 1000) timeout = 1000;

        if (wl_display_prepare_read(display) != 0) {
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
        if (park && now_s() < look_until) {
            park = false;
            next_poll = now_s() + 0.25;
            timeout = 250;
        }
        if (any_active) tidy_left = TIDY_STEPS;
        if (park && tidy_left) timeout = tidy_left == TIDY_STEPS ? 30000 : 2000;
        struct timespec wait = {.tv_sec = timeout / 1000, .tv_nsec = (timeout % 1000) * 1000000L};
        struct pollfd fds[3] = {pfd, {.fd = tryon.door, .events = POLLIN}, {.fd = tryon.hand, .events = POLLIN}};
        int r = ppoll(fds, 3, park && !tidy_left ? NULL : &wait, &previous);
        pfd = fds[0];
        if (r > 0) tryon_tend(fds[1].revents, fds[2].revents);
        if (park && tidy_left && r == 0) tidy_asleep(tidy_left--);
        if (r > 0 && (pfd.revents & POLLIN)) {
            if (wl_display_read_events(display) < 0) break;
        } else {
            wl_display_cancel_read(display);
        }
        if (r > 0 && (pfd.revents & (POLLERR | POLLHUP))) break;
        if (wl_display_dispatch_pending(display) < 0) break;
    }

    struct output *o, *tmp;
    wl_list_for_each_safe(o, tmp, &outputs, link) {
        destroy_surface(o);
        wl_list_remove(&o->link);
        free(o);
    }
    if (egl_context != EGL_NO_CONTEXT) eglDestroyContext(egl_display, egl_context);
    if (egl_display != EGL_NO_DISPLAY) eglTerminate(egl_display);
    if (idle_watch) ext_idle_notification_v1_destroy(idle_watch);
    if (idle_notifier) ext_idle_notifier_v1_destroy(idle_notifier);
    if (idle_seat) wl_seat_destroy(idle_seat);
    wl_display_disconnect(display);
    // Restart=on-failure should reconnect after a compositor replacement.
    return running && !bench_mode ? 1 : 0;
}
