// BrOS Arcade renderer: instanced SDF shapes, pango text, HDR scene + bloom + house CRT composite.
// SPDX-License-Identifier: MIT
#pragma once
#include <stdint.h>
#include <stdbool.h>

typedef struct { float r, g, b, a; } Col;

static inline Col col(float r, float g, float b, float a) { return (Col){r, g, b, a}; }
static inline Col col_a(Col c, float a) { c.a = a; return c; }
static inline Col col_k(Col c, float k) { return (Col){c.r * k, c.g * k, c.b * k, c.a}; }
static inline Col col_mix(Col a, Col b, float t) {
    return (Col){a.r + (b.r - a.r) * t, a.g + (b.g - a.g) * t, a.b + (b.b - a.b) * t, a.a + (b.a - a.a) * t};
}
Col col_hex(uint32_t rgb);
Col col_white_hot(Col c, float t);   // toward white, keeping a hint of hue

// ---- palette (from the deck) ----
#define PAL_MAX 8
typedef struct {
    Col rainbow[PAL_MAX];
    int n;
    Col accent, accent2, bg, surface, fg, muted, good, warn, bad;
    char deck_title[64];
} Palette;
Col pal_rainbow(const Palette *p, float t);      // cyclic, t in turns
Col pal_stop(const Palette *p, int i);           // stop i (cyclic)

// ---- shapes ----
enum {
    SH_BOX = 0,      // chamfered box: p1 = chamfer (px)
    SH_CIRCLE = 1,   // radius hx
    SH_CAPSULE = 2,  // along local x, half length hx (incl. radius), radius hy
    SH_HEX = 3,      // flat-top hexagon, inradius hy (hx = circumradius)
    SH_GEM = 4,      // faceted pointy-top hex gem, circumradius hx
    SH_KITE = 5,     // arrow/kite pointing +x, size hx
    SH_RING = 6,     // ring radius p1, thickness ew
    SH_TRI = 7,      // equilateral triangle pointing +x, size hx
    SH_DIAMOND = 8,  // rhombus hx, hy
    SH_OCT = 9,      // regular octagon, inradius hx
    SH_OVAL = 10,    // radii hx, hy, optional top lid at p1 in normalized units
    SH_TUBE = 11,    // rounded limb with cylindrical lighting
};
enum {             // flags (bit field, stored as type + 16*flags)
    SF_CONIC = 1,    // edge color = deck rainbow by angle (+ extra[0] phase)
    SF_ADD = 2,      // pure light: added, never covers
    SF_GRAD = 4,     // fill = deck rainbow along local x: t = extra[0] + u*extra[1]
    SF_HOLLOW = 8,   // no fill
    SF_SCAN = 16,    // inner scan pattern on the fill (lit glass)
};
typedef struct {
    float cx, cy, hx, hy;
    float rc, rs;
    float type, p1, ew, glow;
    Col fill;            // straight alpha (premultiplied on upload)
    Col edge;            // rgb, a = intensity (can exceed 1 for white-hot)
    float extra[4];
} Shape;

static inline Shape shape(int type, float cx, float cy, float hx, float hy) {
    Shape s = {0};
    s.cx = cx; s.cy = cy; s.hx = hx; s.hy = hy; s.rc = 1; s.rs = 0; s.type = (float)type;
    return s;
}

// ---- fonts ----
enum { FONT_DISPLAY = 0, FONT_DISPLAY_LIGHT, FONT_UI, FONT_UI_BOLD, FONT_MONO, FONT_MONO_BOLD, FONT_COUNT };
enum { AL_LEFT = 0, AL_CENTER = 1, AL_RIGHT = 2 };

// ---- post ----
typedef struct {
    float scan, mask, curve, vignette, aberr;  // CRT (Bouncer's table: subtle/medium/full)
    float bloom;                               // bloom strength
    int bloom_levels;                          // 0..6
    float shake_x, shake_y;                    // px
    float kick;                                // 0..1 brief aberration kick
    float open;                                // CRT warm-up progress 0..1 (1 = fully open)
    float close;                               // CRT switch-off progress 0..1 (0 = none)
    float dim;                                 // 0..1 darken scene (pause overlays)
    float desat;                               // 0..1
    float edge_fade;                           // px, fade moving cards into the backdrop
} Post;

typedef struct Gfx Gfx;
Gfx *gfx_create(const char *font_dir);
void gfx_destroy(Gfx *g);
void gfx_set_palette(Gfx *g, const Palette *p);
const Palette *gfx_palette(Gfx *g);

void gfx_begin(Gfx *g, int w, int h, float density, double time);   // binds the HDR scene
int gfx_w(Gfx *g);
int gfx_h(Gfx *g);
float gfx_density(Gfx *g);
double gfx_time(Gfx *g);

void gfx_push(Gfx *g, const Shape *s);
void gfx_flush(Gfx *g);
void gfx_set_pet_style(Gfx *g, int style);
int gfx_pet_style(Gfx *g);
enum { PET_FULL, PET_BACK, PET_FRONT };
void gfx_pet_head(Gfx *g, float x, float y, float radius, float facing, bool calm, int plane,
                  const float pose[22][4]);
void gfx_clip(Gfx *g, float x, float y, float w, float h);   // scissor (pixels, top-left origin); w<=0 = off
void gfx_outer_clip(Gfx *g, float x, float y, float w, float h); // a clip every gfx_clip stays inside

// convenience
void gfx_box(Gfx *g, float x, float y, float w, float h, float chamfer, Col fill, Col edge, float ew, float glow);
void gfx_line(Gfx *g, float x0, float y0, float x1, float y1, float r, Col fill, float glow);
void gfx_glow(Gfx *g, float cx, float cy, float r, Col c);    // soft additive light blob

// background: smoked deep gradient with deck-colored light pools; amount 0..1, drift = animate
void gfx_background(Gfx *g, float amount, bool drift);

// maze walls from an occupancy grid (w*h bytes, 1 = wall). Drawn into rect (x,y,cell). tint rgb.
void gfx_walls(Gfx *g, const uint8_t *grid, int gw, int gh, float x, float y, float cell, Col tint, Col fill, float thick, float pulse);
// faint arena floor: grid dots in rect
void gfx_floor(Gfx *g, float x, float y, float w, float h, float cell, Col tint, float amount);

// text: draws at x (aligned), y = baseline-ish top of the line box. track = letter spacing in em.
float gfx_text(Gfx *g, int font, float px, const char *s, float x, float y, int align, Col c, float track);
float gfx_text_w(Gfx *g, int font, float px, const char *s, float track);

// offscreen layer (used for the maze flip): begin renders into a layer of size w,h; end returns to scene.
void gfx_layer_begin(Gfx *g, int w, int h);
void gfx_layer_end(Gfx *g);
// draw the layer as a card rotated about its vertical axis (angle radians), centered at cx,cy, size w,h.
void gfx_layer_draw(Gfx *g, float cx, float cy, float w, float h, float angle, float alpha, float cut);

// bloom + composite + CRT to the window; afterwards draws go straight to the window (HUD layer).
void gfx_finish(Gfx *g, const Post *post);
void gfx_handheld(Gfx *g, const uint32_t *pixels, int w, int h, int stride, Post post);
// icon mode: begin a transparent scene; save it (with alpha) as PNG
void gfx_begin_icon(Gfx *g, int w, int h, float density);
bool gfx_save_scene_png(Gfx *g, const char *path);
// dump the window framebuffer to PNG
bool gfx_save_png(Gfx *g, const char *path);
// read pixels of the current window framebuffer (RGBA, top-down) into buf (w*h*4)
void gfx_read(Gfx *g, uint8_t *buf);

// GPU timer (ms of the last measured frame), -1 if unsupported
double gfx_gpu_ms(Gfx *g);
