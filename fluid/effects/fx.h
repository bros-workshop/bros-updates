// fluid/effects/fx.h — the mouse-effect slot inside cursor-fluid (HyprBro). Read fluid/EFFECTS.md first.
//
// cursor-fluid.c includes this file right after its config block (patch 5 in tools/apply-hyprbro-patches.py)
// and effects/slot.c just before render_output(), so everything is one translation unit: an effect sees the
// daemon's statics (cfg, compile(), link_program(), now_s(), frand(), quad_vao, top_fps(), ...).
// `effect = plasma` (the default) keeps the original simulation, display shader, and frame pacing.
#pragma once
#include <fcntl.h>
#include <stdint.h>
#include <sys/stat.h>

#define FX_MAX_PARAMS 40
#define FX_MAX_COLORS 12
#define FX_MAX_RECTS 64
#define FX_DISTORT_MAX 24.0f  // logical px at full red/green in draw_distort()

enum fx_ptype {
    FX_NUM,     // a number in [lo, hi]
    FX_CHOICE,  // one word of `choices` ("deck|classic|amber"); the value is its index
    FX_COLORS,  // a list of rrggbb (no '#': the config parser cuts lines at '#'), resolved by fluid/lib/mouse.py
};

struct fx_param {
    const char *name;     // config key `<effect>.<name>`; also the `bro set mouse <name> VALUE` word
    enum fx_ptype type;
    float def, lo, hi;    // FX_NUM: default and range (values outside are clamped); FX_CHOICE: def = index
    const char *choices;  // FX_CHOICE only: words separated by '|'
};

struct fx_colors {
    int n;                       // 0 = not given (use the effect's own fallback)
    float rgb[FX_MAX_COLORS][3]; // 0..1, sRGB as written
};

// The real cursor, as Hyprland shows it (published by the Outline component's plugin; outline/FORMAT.md). The
// slot re-reads it when it changes; `serial` goes up with every change, so an effect rebuilds its own textures
// only when the serial differs from the one it built from. An animated cursor republishes only when its
// silhouette, hotspot, size or visibility changes: `rgba` holds the colors of the frame that changed it.
struct fx_cursor {
    unsigned serial;
    bool visible;          // false: Hyprland hides the cursor (typing, idle timeout, a game): emit nothing new
    bool has_pixels;       // false: only the logical size is known (a GPU-only client cursor): use a stand-in
    int w, h;              // image size, pixels
    float hot_x, hot_y;    // hotspot, logical px from the image's top-left
    float scale;           // image pixels per logical px
    float logical_w, logical_h;
    const unsigned char *rgba;  // w*h*4, premultiplied RGBA8, row-major from the top-left (NULL without has_pixels)
};

// What the slot hands an effect each frame. Coordinates are buffer pixels, origin top-left, y down: one
// buffer pixel = one physical screen pixel (the buffer is the monitor's native size, so atlases sampled at
// integer offsets stay crisp at fractional scales).
struct fx_input {
    double t;            // seconds, monotonic (the daemon's now_s(); fxbook's scripted clock)
    double dt;           // seconds since this output's previous frame (0 on the first)
    double still;        // seconds since the pointer last moved on this output
    bool moved;          // the pointer moved since the previous frame
    bool has_pos;        // x1/y1 hold the pointer (false until it has been seen on this output)
    float x0, y0;        // where the pointer was at the previous frame (== x1/y1 when !moved)
    float x1, y1;        // where it is now
    int bw, bh;          // buffer size
    int viewport_y;      // GL origin when drawing an extra strip directly
    float scale;         // buffer px per logical px (the monitor's scale)
    bool covered;        // windows cover >= 85% of the monitor: the effect is seen only through their blur
    bool over_window;    // the pointer is over a visible window (from Hyprland's window list, refreshed every
                         // 0.5-2 s while the pointer moves; false when that list is not being read)
    bool chill;          // Send level chill: do less (fewer particles, shorter tails, lower rates)
    float idle_seconds;  // the slot removes the surface at the latest this long (+ tail_grace) after the last motion
    const float *p;      // the effect's parameters, in declaration order (FX_CHOICE: the index as a float)
    const struct fx_colors *c;  // per FX_COLORS parameter, in declaration order among the FX_COLORS params
    const struct fx_cursor *cursor;  // NULL: no feed (Outline not installed, or not Hyprland): use the effect's stand-in
    // Moments on the same clock as `t`, 0 = never or not known (no feed): the last mouse button press, the last key
    // press (the time only: never which key), and the last window that opened. For accents; never rely on them.
    double last_click, last_key, last_window;
    const char *output;  // this output's name
    // Visible windows on this output, buffer pixels, as old as over_window. For things that come to rest on an edge.
    const float (*windows)[4];
    int nwindows;
};

// A light an effect has in the air: buffer pixels from the top left, how bright (0 to 1), and its radius when it is a soft
// glow instead of a point (0).
struct fx_light { float x, y, glow, soft; };
#define FX_LIGHTS_MAX 64

// Support of the nontransparent front and nonneutral pass pixels for one drawn frame, in buffer
// pixels from the top left. The slot reports the union with the preceding frame to erase its trail.
struct fx_footprint {
    int nrects;
    int rects[FX_MAX_RECTS][4];
    bool full;
};

static inline void fx_footprint_add(struct fx_footprint *f, int x, int y, int w, int h) {
    if (w <= 0 || h <= 0 || f->full) return;
    if (f->nrects == FX_MAX_RECTS) {
        f->full = true;
        return;
    }
    int *rect = f->rects[f->nrects++];
    rect[0] = x; rect[1] = y; rect[2] = w; rect[3] = h;
}

struct fx_result {
    bool settled;        // nothing on screen and nothing will appear without new motion: the surface goes away
    bool unchanged;      // this frame would look exactly like the presented one: nothing drawn, nothing presented
    int fps;             // the rate wanted until the next frame (0 = the output's top rate; capped by it)
    bool full;           // damage = the whole buffer
    int nrects;          // else: changed rectangles {x, y, w, h}, buffer px, top-left origin (nrects 0 + !full +
    int rects[FX_MAX_RECTS * 4];  //   !unchanged = one pixel, for frame pacing only)
    bool extra_known;
    struct fx_footprint front, pass;
};

struct fx_effect {
    const char *name;    // the `effect =` word and `bro set mouse effect` value
    const char *title;   // Studio tile title
    bool hidden;         // tests only: not offered in bro/Studio
    float tail_grace;    // seconds past idle_seconds the slot still lets it finish (falling streams, embers)
    const struct fx_param *params;
    int nparams;
    // GL context current, default framebuffer bound to this output's buffer. Return per-output state (NULL = fail).
    void *(*create)(const struct fx_input *in);
    // Advance the state to in->t and fill out: settled / unchanged / fps / the region that will change.
    void (*update)(void *state, const struct fx_input *in, struct fx_result *out);
    // Unless update said unchanged: draw the WHOLE frame into the bound framebuffer (premultiplied RGBA, blending
    // up to the effect). The slot has set the viewport to bw x bh and cleared it to transparent.
    void (*draw)(void *state, const struct fx_input *in);
    void (*destroy)(void *state);  // GL context current
    // Optional (NULL = nothing in front). The part of this frame that belongs IN FRONT of the cursor, drawn after
    // draw() under the same rules into a second, cleared, transparent buffer of the same size. Keep it sparse: it
    // covers the pointer, so the cursor must stay readable through it. fxbook renders it alone with --front;
    // the daemon presents it above the cursor through Outline's plugin (EFFECTS.md "In front of the cursor").
    void (*draw_front)(void *state, const struct fx_input *in);
    // Optional (NULL = no distortion). How this frame bends what is UNDER the effect (wallpaper and lower layers;
    // never windows or the cursor): heat haze. Drawn after draw() into a third buffer of the same size, cleared to
    // "no offset". Red = x offset, green = y offset (y down), each (value * 255 - 128) / 127 * FX_DISTORT_MAX
    // logical px: where a pixel shows what lies that far away. Blue says what the offset bends: 0 = only what is
    // under the windows (wallpaper, lower layers); 0.5 = everything on screen (windows, bar) except the cursor
    // image, which stays crisp; 1 = the cursor too. Between 0 and 0.5 the offset is split between "under" and
    // "everything"; between 0.5 and 1 the cursor bends by that share. Alpha is ignored.
    void (*draw_distort)(void *state, const struct fx_input *in);
    // Optional (NULL = none). The glitch half of the pass ("The pass" below): drawn after draw_distort() into a
    // fourth buffer of the same size, cleared to "nothing" (red = green = 128/255, blue = 0).
    void (*draw_glitch)(void *state, const struct fx_input *in);
    // Optional support report: after drawing the strips when direct_strips, else before. Return false for the legacy reach
    // fallback. An empty footprint is valid. The pass region covers both distortion and glitch.
    bool (*extra_footprint)(void *state, const struct fx_input *in, struct fx_footprint *front, struct fx_footprint *pass);
    // Draw extra strips at viewport_y. Restore that origin after temporary FBOs.
    bool direct_strips;
    // Optional final damage report for effects that collect their bounds while drawing the frame.
    // Include the previous frame's support so pixels that disappeared get erased.
    void (*frame_damage)(void *state, const struct fx_input *in, struct fx_result *out);
};

// ------------------------------------------------------------------------------------------------------- The pass
// Outline's plugin reads draw_distort() and draw_glitch() in ONE pass over the finished frame, inside `reach` of
// the pointer. Per screen pixel p, with D = the draw_distort() texel and X = the draw_glitch() texel at p
// (alpha does not survive the trip in either buffer: never use it):
//
//   mode   = X.blue byte, bits 0-1   0 smooth: sample the live frame with filtering, fine ranges
//                                    1 hard:   sample the live frame at whole pixels, coarse ranges
//                                    2 stale:  as hard, but sample the pass's own previous output (datamosh drag)
//   op     = X.blue byte, bits 2-4   FX_OP_* below
//   planes = X.blue byte, bit 5      0 theme: red from +split, green from -split, blue = the brighter of both
//                                    1 rgb:   red from +split, green from the middle, blue from -split
//   arg    = X.blue byte, bits 6-7   the op's parameter, 0-3
//   offset = (D.red, D.green byte - 128) / 127 * (mode == 0 ? offset_smooth : offset_hard) logical px (y down)
//   split  = (X.red, X.green byte - 128) / 127 * (mode == 0 ? split_smooth : split_hard) logical px, per plane
//   who    = D.blue, as in draw_distort(): 0 = only what is under the windows, 0.5 = everything but the cursor
//            (the cursor stays crisp and live there, also over stale pixels), 1 = the cursor too
//
//   color(p) = op(planes(source(p + offset +- split)))
//
// Write the blue byte of draw_glitch() with blending off and exact values ((byte + 0.5) / 255.0 from a shader).
// An effect with only draw_distort() gets mode 0, no split, no op and FX_DISTORT_MAX: exactly the old heat haze.
#define FX_REACH_MAX 576.0f  // logical px: the farthest from the pointer the distortion and glitch passes can show
enum fx_op {
    FX_OP_NONE,       // 0
    FX_OP_PERMUTE,    // 1  arg 0 = GBR, 1 = BRG, 2 = BGR
    FX_OP_POSTERIZE,  // 2  levels = 2 + 2 * arg (2, 4, 6, 8)
    FX_OP_RAMP,       // 3  luma -> ramp[clamp(floor(l * 6 + 0.5), 0, 4)]
    FX_OP_BLOCKS,     // 4  the average of the aligned 16x16 logical-px block
    FX_OP_ADD,        // 5  + 0.8 * add[arg], arg 0-2
};
#define FX_PASS_BYTE(mode, op, rgb_planes, arg) ((mode) | (op) << 2 | ((rgb_planes) ? 32 : 0) | (arg) << 6)

// What an effect tells the plugin about its pass. Call fx_pass_describe() from update() whenever anything in it
// changes (it is cheap when nothing did); never calling it leaves the defaults below.
struct fx_pass {
    float reach;          // logical px around the pointer the pass may touch now (<= FX_REACH_MAX; default 512).
                          // Keep it honest and small at rest. Without an extra footprint, the plugin damages this box on each commit.
    float redraw;         // logical px around the pointer redrawn with every frame of anything else while the pass
                          // shows (0 = only what changed; >= 1000 = the whole screen; default 0). fx_heat_redraw() sets it.
    float offset_smooth;  // default FX_DISTORT_MAX
    float offset_hard;    // default 64
    float split_smooth;   // default 16
    float split_hard;     // default 64
    bool stale;           // some pixel uses mode 2 this frame or will next frame: the plugin keeps its last output
    float ramp[5][3];     // FX_OP_RAMP colors, dark to light, 0..1 sRGB as written
    float add[3][3];      // FX_OP_ADD colors
    float bleed;          // maximum source displacement along either axis, in logical px, per stage
                          // (including split and any block taps, excluding texture filtering).
                          // Default -1 uses the pass ranges. Zero means the pass reads only the same pixel.
    float fine;           // 0, or 1 + who when fx_fine_supported(): draw_distort() writes offsets of 12 bits an axis over the smooth
                          // range (round(off / range * 2047) + 2048: the high eight in red and green, the low four of x and of y in
                          // blue), and one `who` holds for all of them. For a bend that must keep a straight edge clean.
    int idle_glass_fps;   // maximum cached blur refresh rate while idling. Zero leaves the normal policy in charge.
};
__attribute__((unused)) static void fx_pass_defaults(struct fx_pass *p);
__attribute__((unused)) static void fx_pass_describe(const struct fx_pass *p);
__attribute__((unused)) static bool fx_fine_supported(void);  // Outline reads fx_pass.fine

// Slot entry points used by the patched cursor-fluid.c (defined in slot.c).
struct output;
#define FX_JOIN 3  // damage boxes handed to the compositor per frame, at most
static int fx_join_rects(EGLint *rects, int n, int max);
static void fx_config_reset(void);
static bool fx_config_key(const char *k, const char *v);
static bool fx_on(void);        // a non-plasma effect draws (plasma's code paths are skipped)
static bool fx_subsurface_supported(void);  // Outline can track strips and xray blur on a child surface
static bool fx_blur_pacing_supported(void);  // Outline can pace cached blur independently of the effect
static void fx_pass_write(void);  // publish the cache pacing policy for the current effect
static bool fx_disabled(void);  // effect = none: no surface at all
static void fx_buffer_size(const struct output *o, int *bw, int *bh);
static void fx_release(struct output *o);
static void fx_reloaded(void);
struct winfo;
static void fx_heat_redraw(float px);  // an effect with draw_distort says how far around the pointer Outline redraws with
                                       // every frame while its heat shows (0 = only the damage, >= 1000 = the whole screen)
static void fx_note_windows(const struct winfo *w, int n);  // called by refresh_clients()

// Helpers for effects (defined in slot.c).
// Tell a living wallpaper (rain/LIVING.md) where the lights are, so it can mirror them. Once a drawn frame; n = 0 at the end.
__attribute__((unused)) static void fx_lights(const struct fx_input *in, const struct fx_light *lights, int n);
// Where the sun in the living wallpaper on this output is, if it has one (rain/LIVING.md): x and y 0 to 1 across the output, the
// radius in heights of it. CF_SUN="X Y RADIUS" names one for fxbook.
__attribute__((unused)) static bool fx_sun(const struct fx_input *in, float sun[3]);
// What the bar and other panels keep for themselves at each edge, logical px: left, top, right, bottom. Asks Hyprland: once a wake.
__attribute__((unused)) static void fx_edges(const struct fx_input *in, float edges[4]);
__attribute__((unused)) static bool fx_data_path(const char *file, char *out, size_t outsz);  // data file next to the binary
__attribute__((unused)) static GLuint fx_program(const char *vs_src, const char *fs_src);       // compile + link (exits on error)
// Programs an effect links itself: kept for the daemon's life, by the address of the two sources (0 = not linked yet).
__attribute__((unused)) static GLuint fx_program_kept(const char *vs_src, const char *fs_src);
__attribute__((unused)) static GLuint fx_program_keep(const char *vs_src, const char *fs_src, GLuint program);
__attribute__((unused)) static void fx_hex(unsigned rgb, float out[3]);                         // 0xrrggbb -> 0..1
