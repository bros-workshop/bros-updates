// bro.h - shared native code for HyprBro's Zone and Peace Out (wayland, layer-shell, EGL/GLES3,
// screencopy, deck + send state, text, png). Compiled into both binaries by their Makefiles.
// SPDX-License-Identifier: MIT
#pragma once
#define _GNU_SOURCE
#include <EGL/egl.h>
#include <EGL/eglext.h>
#include <GLES3/gl3.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <wayland-client.h>

#define BRO_MAX_OUT 8
#define BRO_MAX_STOPS 8

// ------------------------------------------------------------------------------------------ util
double bro_now(void);                       // CLOCK_MONOTONIC seconds
void bro_log_init(const char *prog);         // prefix; level from BRO_LOG=debug|info|warn
void bro_logf(int level, const char *fmt, ...) __attribute__((format(printf, 2, 3)));
#define LOGD(...) bro_logf(0, __VA_ARGS__)
#define LOGI(...) bro_logf(1, __VA_ARGS__)
#define LOGW(...) bro_logf(2, __VA_ARGS__)
#define LOGE(...) bro_logf(3, __VA_ARGS__)
const char *bro_state_dir(void);             // $HYPRBRO_STATE or $XDG_STATE_HOME/hyprbro or ~/.local/state/hyprbro
const char *bro_config_dir(void);            // $HYPRBRO_CONFIG or $XDG_CONFIG_HOME/hyprbro
const char *bro_runtime_dir(void);           // $XDG_RUNTIME_DIR/hyprbro (created 0700)
char *bro_read_file(const char *path, size_t *len);  // malloc'd, NUL-terminated, NULL on error
bool bro_write_file_atomic(const char *path, const char *data, size_t len);
float bro_clampf(float x, float a, float b);
double bro_smooth(double e0, double e1, double x);   // smoothstep
double bro_ease_io3(double x);                // cubic in-out on [0,1]

// ------------------------------------------------------------------------------------------ deck/state
typedef struct { float r, g, b; } bro_rgb;
struct bro_deck {
    char name[48];
    char title[64];
    bro_rgb rainbow[BRO_MAX_STOPS];
    int nrainbow;
    bro_rgb bg, surface, fg, muted, accent, accent2, good, warn, bad;
    char motif[16];          // ring star flame grid
    char saver[24];          // zone.saver
    char sendoff[24];        // peaceout.sendoff
    char font[96];           // family from fit.font_ui ("Inter 11" -> "Inter")
    char fire[24];           // drip.fire (inferno spirit hellfire palette)
    float rounding, rounding_power;
    char wallpaper[512];
};
void bro_deck_defaults(struct bro_deck *d);
bool bro_deck_load(struct bro_deck *d, const char *path);   // NULL = $HYPRBRO_DECK or state/deck.json
bool bro_parse_hex(const char *s, bro_rgb *out);

enum bro_level { BRO_FULL = 0, BRO_CHILL = 1, BRO_LOCKEDIN = 2 };
enum bro_level bro_send_level(const char *component);   // send.json .components.<c> > send file > full
const char *bro_level_name(enum bro_level l);
enum bro_level bro_level_parse(const char *s, enum bro_level def);
int bro_on_ac(void);              // 1 AC, 0 battery, -1 unknown (send.json inputs.on_ac, else sysfs)
bool bro_bailed(void);            // $HYPRBRO_STATE/bailed exists

// ------------------------------------------------------------------------------------------ wayland
struct bro_app;
struct bro_capture {
    int w, h, stride;
    uint32_t format;      // wl_shm format
    void *data;
    size_t size;
    int fd;
    struct wl_buffer *buf;
    struct zwlr_screencopy_frame_v1 *frame;
    bool ready, failed, y_invert, got_buffer;
};

struct bro_out {
    struct bro_app *app;
    int index;
    struct wl_output *wo;
    uint32_t gname;
    char name[64];
    int32_t scale;              // integer wl_output scale
    int32_t mode_w, mode_h, transform;
    bool done;
    // surface
    struct wl_surface *surf;
    struct zwlr_layer_surface_v1 *layer;
    struct xdg_surface *xsurf;
    struct xdg_toplevel *toplevel;
    struct wp_viewport *vp;
    struct wp_fractional_scale_v1 *frac;
    double pscale;              // preferred buffer scale (fractional if available)
    int lw, lh;                 // logical size (configure)
    int bw, bh;                 // buffer size actually allocated
    double rscale;              // render scale applied on top of pscale (0..1]
    struct wl_egl_window *ew;
    EGLSurface es;
    bool configured, closed, frame_pending, opaque_set;
    double last_frame;
    // screencopy
    struct bro_capture cap;
    // power
    struct zwlr_output_power_v1 *power;
    int power_mode;             // -1 unknown, 0 off, 1 on
    void *user;
};

enum bro_ptr_ev { BRO_PTR_ENTER, BRO_PTR_LEAVE, BRO_PTR_MOTION, BRO_PTR_BUTTON, BRO_PTR_AXIS };
struct bro_input_cb {
    void (*key)(struct bro_app *a, uint32_t keysym, uint32_t utf32, bool pressed, uint32_t mods, void *ud);
    void (*pointer)(struct bro_app *a, enum bro_ptr_ev ev, struct bro_out *o, double x, double y,
                    uint32_t button, bool pressed, void *ud);
    void (*any)(struct bro_app *a, const char *what, void *ud);   // any raw input (for dismiss)
    void *ud;
};

struct bro_app {
    struct wl_display *dpy;
    struct wl_registry *reg;
    struct wl_compositor *comp;
    struct wl_shm *shm;
    struct wl_seat *seat;
    struct zwlr_layer_shell_v1 *layer_shell;
    struct zwlr_screencopy_manager_v1 *screencopy;
    struct ext_idle_notifier_v1 *idle;
    uint32_t idle_version;
    struct hyprland_lock_notifier_v1 *lock_notifier;
    struct zwlr_output_power_manager_v1 *opower;
    struct wp_viewporter *viewporter;
    struct wp_fractional_scale_manager_v1 *fracmgr;
    struct wp_cursor_shape_manager_v1 *cursor_shape;
    struct xdg_wm_base *wm;
    struct wl_pointer *pointer;
    struct wl_keyboard *keyboard;
    struct wp_cursor_shape_device_v1 *cursor_dev;
    uint32_t pointer_serial;
    struct bro_out *ptr_out;
    bool hide_cursor;           // savers: hide the pointer on our surfaces
    struct bro_out outs[BRO_MAX_OUT];
    int nouts;
    bool reuse_outputs;         // long-lived watcher only, no surfaces referencing removed slots
    // xkb
    struct xkb_context *xkb;
    struct xkb_keymap *keymap;
    struct xkb_state *xkb_state;
    // egl
    EGLDisplay edpy;
    EGLConfig ecfg;
    EGLContext ectx;
    bool surfaceless;
    struct bro_input_cb in;
    // flags
    bool want_input;            // bind seat/pointer/keyboard
    bool follow;                // Studio hosts this window and speaks on stdin (follow.c)
};

enum bro_layer_kbd { BRO_KBD_NONE = 0, BRO_KBD_EXCLUSIVE = 1, BRO_KBD_ONDEMAND = 2 };

bool bro_wl_connect(struct bro_app *a, bool want_input);
void bro_wl_disconnect(struct bro_app *a);
int bro_wl_dispatch_timeout(struct bro_app *a, int ms);   // flush + poll + dispatch; returns <0 on error
// follow.c: a preview inside Studio's page
void bro_follow_start(struct bro_app *a);
int bro_follow_read(char *key, size_t nkey, char *value, size_t nvalue);   // 1 a new wish, 0 nothing, -1 the page is gone
bool bro_follow_desktop(struct bro_capture *c, const char *path, int w, int h);   // the wallpaper as the captured desktop
bool bro_gl_software(void);
bool bro_egl_init(struct bro_app *a, bool surfaceless);
void bro_egl_fini(struct bro_app *a);
// Create a full-output overlay layer surface. out may be NULL-output (compositor picks) when o->wo == NULL.
bool bro_layer_create(struct bro_app *a, struct bro_out *o, const char *ns, int layer, enum bro_layer_kbd kbd,
                      bool input);
bool bro_toplevel_create(struct bro_app *a, struct bro_out *o, const char *title, const char *app_id, int w, int h);
void bro_surface_destroy(struct bro_app *a, struct bro_out *o);
// make o's EGL surface current, (re)creating it at logical size * pscale * rscale. Returns false on error.
bool bro_out_begin(struct bro_app *a, struct bro_out *o);
void bro_out_end(struct bro_app *a, struct bro_out *o, bool request_frame);
void bro_out_set_opaque(struct bro_app *a, struct bro_out *o, bool opaque);
// screencopy every output (before mapping anything); returns number captured.
int bro_capture_all(struct bro_app *a, int timeout_ms);
bool bro_capture_request(struct bro_app *a, struct bro_out *o);   // async: o->cap.ready/failed later
void bro_capture_free(struct bro_capture *c);
// upload capture to a GL texture. *swizzle = true when the data is BGRA (sample .bgra).
GLuint bro_capture_texture(struct bro_capture *c, bool *swizzle, bool *yflip);
// DPMS
bool bro_power_set_all(struct bro_app *a, bool on);

// ------------------------------------------------------------------------------------------ GL
GLuint bro_gl_program(const char *vs, const char *fs, const char *what);
GLuint bro_gl_program2(const char *vs, const char *fs_head, const char *fs_body, const char *what);
extern const char *bro_glsl_fullscreen_vs;   // gl_VertexID triangle, out vec2 uv (0..1, y down = 0 top)
extern const char *bro_glsl_ring;            // rainbow(), tube(), bloom(), over() — Drop In keyframe math
struct bro_fbo { GLuint fb, tex; int w, h; };
bool bro_fbo_make(struct bro_fbo *f, int w, int h, GLenum ifmt, GLenum fmt, GLenum type, GLenum filter);
void bro_fbo_free(struct bro_fbo *f);
void bro_gl_ring_uniforms(GLuint prog, const struct bro_deck *d);   // stops[], nstops, bg, key geometry
// GPU timer (GL_EXT_disjoint_timer_query); no-ops when unsupported.
void bro_gpu_timer_init(void);
bool bro_gpu_timer_ok(void);
void bro_gpu_timer_begin(void);
void bro_gpu_timer_end(void);
double bro_gpu_timer_last_ms(void);   // most recent finished measurement, -1 if none
double bro_gpu_timer_avg_ms(void);    // average over everything collected
int bro_gpu_timer_count(void);
void bro_gpu_timer_reset(void);
bool bro_gl_has_ext(const char *name);

// ------------------------------------------------------------------------------------------ images/text
bool bro_png_write(const char *path, const uint8_t *rgba, int w, int h, bool flip_y);
uint8_t *bro_png_read(const char *path, int *w, int *h);    // RGBA8, straight alpha
// Render text with pango; returns premultiplied RGBA8 (malloc), size in *w,*h. font = "Family Weight Size".
uint8_t *bro_text_rgba(const char *text, const char *font, float px, bro_rgb col, float alpha, int *w, int *h,
                       int max_w);
GLuint bro_tex_rgba(const uint8_t *rgba, int w, int h, bool mipmap);
