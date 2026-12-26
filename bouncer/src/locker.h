// locker.h - the lock client: outputs, surfaces, input, UI state, render backends.
// SPDX-License-Identifier: MIT
#pragma once
#include "bouncer.h"
#include "scene.h"
#include "gems.h"
#include "glint.h"
#include "homebase.h"
#include "image.h"

#include <cairo.h>
#include <wayland-client.h>
#include <xkbcommon/xkbcommon.h>

struct locker;
struct gl_ctx;
struct services;
struct frame;

#define PW_MAX 1024

// A cairo-drawn piece of UI, uploaded to a GL texture on demand (GL backend) or painted directly (plain).
struct sprite {
    cairo_surface_t *surf;
    unsigned tex;            // GL texture, 0 = not uploaded
    bool tex_stale;
    int w, h;                // pixels
    float x, y;              // pixels, top-left on the output
};

struct shm_buffer {
    struct wl_buffer *buffer;
    void *data;
    size_t size;
    int w, h, stride;
    uint32_t format;
    bool busy;
    cairo_surface_t *cairo;
};

enum cap_state { CAP_NONE = 0, CAP_PENDING, CAP_READY, CAP_FAILED };

enum message_kind { MSG_HINT, MSG_ERROR, MSG_INFO, MSG_LOCKOUT, MSG_TRY_AGAIN };

struct output {
    struct wl_list link;
    struct locker *L;
    uint32_t global_name;
    struct wl_output *wl_output;
    char name[64];
    int32_t int_scale;
    int mode_w, mode_h;              // current mode, pixels
    bool power_off;
    struct zwlr_output_power_v1 *power;
    bool main;                       // full scene here; others get clock-only / blank

    // lock surface
    struct wl_surface *surface;
    struct ext_session_lock_surface_v1 *lock_surface;
    struct wp_viewport *viewport;
    struct wp_fractional_scale_v1 *fscale;
    double scale;                    // preferred (fractional) scale
    int lw, lh, pw, ph;              // logical / pixel size
    bool configured, needs_resize;
    struct wl_callback *frame_cb;
    bool dirty;                      // full redraw needed
    bool word_settled;
    bool shimmer_due;                // only the shimmer moved: partial redraw of the slider text
    bool clock_due;                  // only the clock changed (a second, a glitch frame): partial redraw of it
    struct { bool full; int x, y, w, h; } dmg[4];  // damage of the last frames (newest first), buffer age
    float sweep_x0, sweep_x1;        // neon: px span the energy sweep lit in the last rendered frame (x1 <= x0: none)

    bool committed;                  // a buffer has been committed (mapped)
    bool presented;                  // a frame callback came back after `locked`
    bool sleep_frame;                // a frame drawn after a "sleep" request awaits its callback
    bool sleep_shown;                // ...and came back: this output shows the static scene
    double last_render;
    struct wl_egl_window *egl_window;
    void *egl_surface;
    struct shm_buffer plain[2];
    struct shm_buffer black;         // 1x1 opaque black, scaled: the instant first frame

    // desktop capture (wlr-screencopy) for the lock animation; freed when the animation ends
    struct zwlr_screencopy_frame_v1 *cap_frame;
    struct shm_buffer cap;
    uint32_t cap_format;
    bool cap_yinvert;
    enum cap_state cap_state;
    unsigned cap_tex, cap_blur_tex;
    unsigned post_fbo, post_tex;     // CRT post stack: the frame is drawn here first
    int post_w, post_h;

    // unlock overlay (layer-shell, namespace "hyprbro-bouncer"): mapped black while locked, animated after
    struct wl_surface *ov_surface;
    struct zwlr_layer_surface_v1 *ov_layer;
    struct wp_viewport *ov_viewport;
    struct wp_fractional_scale_v1 *ov_fscale;
    struct shm_buffer ov_black;
    struct shm_buffer ov_first;      // glass/chill: the scene as the overlay's first unlocked frame (shm)
    struct wl_egl_window *ov_egl_window;
    void *ov_egl_surface;
    struct wl_callback *ov_frame_cb;
    bool ov_configured, ov_dirty, ov_live;
    int ov_lw, ov_lh;

    struct scene_rt scn;             // background scene on this output (scn.def NULL = wallpaper)

    // per-output sprites (rendered at this output's scale)
    struct output_sprites *spr;
    unsigned bg_tex;                 // blurred wallpaper for this output size (GL)
    cairo_surface_t *bg_surf;        // plain backend background
    int bg_w, bg_h;
    int bg_mx, bg_my;                // CRT overscan margin baked into bg_surf (crt_overscan)
    bool bg_valid, bg_dark;
};

enum lstate { LS_INIT = 0, LS_CAPTURING, LS_LOCKING, LS_LOCKED, LS_UNLOCKING, LS_REVEAL, LS_DONE };
enum umode { UM_SLIDE = 0, UM_PASSWORD };

struct media_info {
    bool present, playing, can_prev, can_next, can_play;
    char player[128];                // bus name (not shown)
    char title[256], artist[256], art_url[1024];
    struct image art;                // decoded art (may be empty)
    uint32_t version;
};

struct ui {
    enum umode mode;
    float mode_t;                    // animated 0 slide .. 1 password
    float knob;                      // slider position, logical px from the left end
    float knob_max;                  // travel in logical px (set by layout)
    float knob_v;                    // spring velocity
    bool dragging, sliding_axis;
    unsigned axis_steps;             // one wheel tick cannot authorize a swipe
    double drag_x0;
    float knob0;
    double axis_last;
    double slide_done_at;            // when the knob reached the end
    double shake_t0;                 // wrong password shake start, <0 = none
    double success_t0;
    double snap_t0;                  // neon: the knob reached the end (charged snap flash)
    float spark;                     // neon: drag energy, decays
    double spark_t;
    bool authenticating;
    char message[256];
    enum message_kind msg_kind;
    double msg_t0;
    double note_until;               // a passing note (the power key while something holds sleep) goes away by itself
    bool caps, num;
    char layout[24];
    int n_layouts;
    int pw_chars;
    struct gemrow gems;              // animated password glyphs (cosmetic; count == what dots would show)
    int tries_left;                  // faillock hint, -1 unknown
    time_t cooldown_until;           // faillock lockout ends (wall clock); 0 none, -1 only an admin can reset it
    time_t cooldown_checked;         // wall-clock second of the last refresh, 0 forces a refresh
    double last_input;
    bool word_canceled;
    double word_start;               // first usable presentation
    double lock_t0;                  // lock animation start
    double unlock_t0;
    double reveal_t0;
    // services
    struct media_info media;
    bool bat_present, bat_charging, bat_full;
    float bat_pct;
    int notif_count;
    const char *reminder;            // “Reminder”, “Alarm” or “Timer” once one came due. Never what it is about
    struct glint glint;              // the opt-in arrival glint (never contents)
    uint32_t status_version, media_version, msg_version, dots_version, clock_version;
    int hover_btn;                   // media button being pressed, -1 none
    int hot_btn;                     // media button under the pointer, -1 none
};

#define RIG_MAX_DL 8
struct rig {
    int tier;                        // 0 potato, 1 solid, 2 beast (rig.json; solid without one)
    bool on_ac;
    char dl[RIG_MAX_DL][32];         // DisplayLink (evdi) connectors, now or remembered
    int n_dl;
    bool loaded;
};

struct xdg_wm_base;
struct xdg_surface;
struct xdg_toplevel;
// What a setting about passwords looks like: the field, a swipe that opens, a row of misses, the wait after them.
enum moment { MOMENT_NONE, MOMENT_FIELD, MOMENT_SWIPE, MOMENT_GUESS, MOMENT_WAIT };

struct locker {
    struct config cfg;
    struct rig rig;
    // `bouncer preview`: a window, never a lock (no session-lock manager bound, no PAM, no control socket)
    bool swipe;                      // opt-in at lock time, verified again on each deliberate gesture
    struct home_base home;           // Home Base networks picked before this lock; asked about at each gesture
    struct home_job asking;          // that question, while it is out
    double woke;                     // boot clock when the PC last woke behind this lock, 0 = it has not
    double boot_seen, boot_ahead;    // the boot clock at the last look, and how far it was ahead of now_s()
    bool preview;
    bool tour;                       // preview --tour: every hero scene in turn (arrows step)
    int tour_i;
    double tour_next;
    double preview_auth_at;
    bool preview_fail;
    int preview_tries;
    double preview_reveal_t0;        // the preview's stand-in for the unlock reveal (with the success line)               // the preview acts out faillock: 3 misses, then a 30 s lockout
    int inotify_fd;
    int preview_w, preview_h;
    // preview --follow: Studio hosts the window and says on stdin which option to show, with which value.
    bool follow;
    char show[128], show_value[1024]; // one override on top of the saved look
    char show_motif[16];             // the Deck's own shape, which is no option of the lock screen
    enum moment moment;              // or a moment to show (preview_moment), never set outside a preview
    int moment_n;                    // the misses it allows, 0 = no limit; or the seconds to wait, 0 = for good
    char follow_in[4096];
    size_t follow_len;
    int act, act_step;               // enum follow_act: what the screen does by itself to show that option
    double act_at;                   // next step, 0 = it stands still
    struct xdg_wm_base *wm_base;
    struct xdg_surface *xsurf;
    struct xdg_toplevel *xtop;
    int n_cli;
    const char *cli_k[64], *cli_v[64];
    // background scenes (stage.c)
    struct output *hero_hint;        // the output that gets the hero scene (the main one)
    char auto_scene[24];             // what background = "auto" means on a capable rig
    bool scenes_broken;              // a scene failed this lock: wallpaper everywhere
    struct scene_inputs scene_in;
    float ptr_target[2];
    double ptr_moved, trail_last, inputs_t, energy_t, alarm_t;
    double trail_t[SCENE_TRAIL];
    float trail_xy[SCENE_TRAIL][2];
    float post_kick;                 // CRT post stack event kick (0..1), decays
    double post_kick_t;
    float scene_seed;
    double wall_base, wall_mono;     // render-test: a fixed wall clock (0 = the real one)
    double next_second;
    char pam_service[64];
    const char *argv0;
    bool recover, plain_forced, sleep_mode, test;
    int status_fd;

    struct wl_display *display;
    struct wl_registry *registry;
    struct wl_compositor *compositor;
    struct wl_shm *shm;
    struct wl_seat *seat;
    struct ext_session_lock_manager_v1 *lock_mgr;
    struct ext_session_lock_v1 *lock;
    struct zwlr_screencopy_manager_v1 *screencopy;
    struct zwlr_layer_shell_v1 *layer_shell;
    struct wp_viewporter *viewporter;
    struct wp_fractional_scale_manager_v1 *fractional;
    struct wp_cursor_shape_manager_v1 *cursor_shape_mgr;
    struct wp_cursor_shape_device_v1 *cursor_shape;
    struct zwlr_output_power_manager_v1 *power_mgr;
    struct hyprland_lock_notifier_v1 *lock_notifier;
    struct hyprland_lock_notification_v1 *lock_notif;
    bool already_locked;
    struct wl_list outputs;
    int n_outputs;

    struct wl_keyboard *keyboard;
    struct wl_pointer *pointer;
    struct wl_touch *touch;
    struct xkb_context *xkb;
    struct xkb_keymap *keymap;
    struct xkb_state *xkb_state;
    int32_t repeat_rate, repeat_delay;
    uint32_t repeat_key;
    double repeat_next;
    struct output *pointer_output;
    double px, py;
    uint32_t pointer_serial, pointer_enter_serial;
    bool pointer_down;
    struct output *touch_output;
    int32_t touch_id;
    double tx, ty;
    double axis_dx;

    enum lstate state;
    bool locked_event, finished_event;
    double t_lock_requested, t_locked;
    double unlock_at;                // glass/chill: unlock once the primed overlay had a frame to land
    int exit_code;
    bool want_exit;
    bool reported_locked, reported_ready;
    double sleep_requested;          // >0: a "sleep" control request waits for a presented static frame
    int sleep_client_fd;

    struct ui ui;
    char *pw;                        // PW_MAX+1, mlock'ed
    size_t pw_len;
    struct auth auth;
    int consecutive_fails;

    struct services *svc;
    struct image wallpaper;
    struct image_job wp_job, art_job;
    bool wp_loaded;

    bool use_gl;
    struct gl_ctx *gl;
    int ctl_fd;

    double next_minute;              // wall-clock time of the next clock tick
    int anim_fps, idle_fps;
};

// ---- wl.c
bool wl_setup(struct locker *L);                 // connect, bind globals, roundtrips
void wl_teardown(struct locker *L);
void wl_disconnect(struct locker *L);
bool wl_capture_all(struct locker *L, int timeout_ms);
bool wl_lock(struct locker *L);                  // ext_session_lock + surfaces for every output
void wl_create_lock_surface(struct locker *L, struct output *o);
void wl_create_overlay(struct locker *L, struct output *o);
void wl_overlay_destroy(struct output *o);
bool wl_unlock(struct locker *L);
void wl_request_frame(struct output *o);
void wl_request_ov_frame(struct output *o);
void wl_set_cursor(struct locker *L, uint32_t shape);
bool shm_buffer_create(struct locker *L, struct shm_buffer *b, int w, int h, int stride, uint32_t format);
void shm_buffer_destroy(struct shm_buffer *b);
void output_free_capture(struct locker *L, struct output *o);
void output_destroy(struct locker *L, struct output *o);

// ---- locker.c (callbacks from wl.c)
void lk_output_added(struct locker *L, struct output *o);
void lk_output_removed(struct locker *L, struct output *o);
void lk_output_configured(struct locker *L, struct output *o);
void lk_frame_done(struct locker *L, struct output *o);
void lk_ov_frame_done(struct locker *L, struct output *o);
bool lk_overlay_map_scene(struct locker *L, struct output *o);
void lk_locked(struct locker *L);
void lk_finished(struct locker *L);
void lk_key(struct locker *L, uint32_t key, bool pressed);
void lk_modifiers(struct locker *L);
void lk_pointer_motion(struct locker *L, struct output *o, double x, double y);
void lk_pointer_button(struct locker *L, uint32_t button, bool pressed);
void lk_pointer_axis(struct locker *L, uint32_t axis, double value, bool stop);
void lk_touch(struct locker *L, struct output *o, int kind, int32_t id, double x, double y);  // kind 0 down 1 motion 2 up 3 cancel
void lk_dirty_all(struct locker *L);
struct output *wl_create_preview_window(struct locker *L, int w, int h);
int preview_main(int argc, char **argv);
extern bool auth_forbidden;
// stage.c
void stage_load_rig(struct locker *L);
void stage_plan(struct locker *L);
bool stage_dark(const struct locker *L, const struct output *o);
void stage_pointer(struct locker *L, struct output *o, double x, double y);
void stage_kick(struct locker *L, float energy, float alarm);
void stage_inputs(struct locker *L, double now, struct scene_inputs *out);
bool stage_due(struct locker *L, struct output *o, double now, double *wait);
void stage_render(struct locker *L, struct output *o, double now, float scene_alpha);
struct output *lk_main_output(struct locker *L);

// ---- ui.c: layout + sprites (cairo/pango), shared by both backends
struct layout {
    float s;                         // pixel scale (fractional)
    int pw, ph;                      // pixels
    float lw, lh;                    // logical
    float u;                         // UI unit (logical px)
    // rectangles in pixels: x, y, w, h
    float top_band[4], bot_band[4], status[4], clock[4], date[4];
    float track[4], knob[4], slider_text[4];
    float field[4], hint[4], message[4], layout_pill[4], caps[4];
    float art[4], title[4], artist[4], controls[4], btn[3][4], notif[4];
    float knob_travel;               // pixels
    // the neon HUD (every band style but classic): band contours in pixels
    bool hud;
    float top_hs, top_ht, top_x0, top_x1;   // top band: depth at the sides, depth of the tab, tab span
    float bot_hs, bot_ht, bot_x0, bot_x1;   // bottom band, the same
    float emblem[4];
    // the arrival glint's facet (px): left, top, height (the 45-degree lean), stroke width; [2] = 0 none
    float glint[4];
};
#define CLOCK_GLYPHS 24
struct clock_atlas {                 // the clock's glyphs for the neon/glitch clocks (sprite SPR_ATLAS)
    int n;
    char ch[CLOCK_GLYPHS];
    float u0[CLOCK_GLYPHS], u1[CLOCK_GLYPHS];   // texture x range of each cell
    float adv[CLOCK_GLYPHS];                    // advance (px)
    float cell_w[CLOCK_GLYPHS];                 // cell width incl. padding (px)
    float cell_h, pad, size;                    // px
    char font[96];
    bool ok;
};
enum spr_id {
    SPR_TOP_BAND = 0, SPR_BOT_BAND, SPR_STATUS_L, SPR_STATUS_C, SPR_STATUS_R, SPR_CLOCK, SPR_DATE,
    SPR_TRACK, SPR_KNOB, SPR_SLIDER_TEXT, SPR_FIELD, SPR_DOTS, SPR_HINT, SPR_MESSAGE, SPR_LAYOUT, SPR_CAPS,
    SPR_NOTIF, SPR_ART, SPR_TITLE, SPR_ARTIST, SPR_BTN_PREV, SPR_BTN_PLAY, SPR_BTN_NEXT, SPR_BANNER,
    SPR_ATLAS, SPR_EMBLEM, SPR_AMPM, SPR_BTN_HALO, SPR_SUCCESS,
    SPR_WORD_CLEAN, SPR_WORD_MARKED, SPR_SLIDE_SUFFIX, SPR_GLINT,
    SPR_COUNT
};
struct output_sprites {
    struct layout lay;
    struct sprite s[SPR_COUNT];
    uint32_t built_status, built_media, built_msg, built_dots, built_clock;
    int built_mode;
    bool built_static;
    float built_scale;
    int built_pw, built_ph;
    bool clock_only;
    struct clock_atlas atlas;
    bool emblem_holo;                // SPR_EMBLEM is a facet map (key) drawn by FS_EMBLEM
};
void ui_layout(struct layout *lay, const struct config *cfg, int lw, int lh, float scale, bool clock_only, bool media);
void ui_update_sprites(struct locker *L, struct output *o, double now);   // (re)draws what changed
void ui_free_sprites(struct output_sprites *sp);
cairo_surface_t *ui_render_background(const struct config *cfg, const struct image *wall, int pw, int ph, bool blur);
void ui_prewarm(const struct config *cfg);
void ui_fonts_init(void);
bool ui_font_available(const char *family, char *actual, size_t n);
void ui_check_fonts(const struct config *c);
int ui_gem_slots(const struct layout *lay, const struct config *cfg);
void ui_gem_geometry(const struct layout *lay, const struct config *cfg, float *x0, float *step, float *radius);
void ui_paint_gems_static(cairo_t *cr, const struct locker *L, const struct layout *lay, float dx, float dy, float alpha);
void ui_paint_neon_static(cairo_t *cr, const struct locker *L, const struct layout *ly, int mode, float knob_px, float dx, float dy, float alpha);

// ---- gl.c
struct gl_ctx *gl_init(struct wl_display *display);   // NULL on failure (=> plain backend)
struct gl_ctx *gl_init_offscreen(void);
void gl_destroy(struct gl_ctx *g);
bool gl_output_surface(struct gl_ctx *g, struct output *o);
bool gl_overlay_surface(struct gl_ctx *g, struct output *o);
void gl_output_release(struct gl_ctx *g, struct output *o);
bool gl_render_output(struct locker *L, struct output *o, const struct frame *f);
bool gl_render_overlay(struct locker *L, struct output *o, const struct frame *f);
unsigned gl_upload_capture(struct gl_ctx *g, struct output *o);
unsigned gl_blur_capture(struct gl_ctx *g, struct output *o, int w, int h);
bool gl_software(void);
void gl_delete_texture(struct gl_ctx *g, unsigned *tex);

// ---- plain.c
struct frame;
bool plain_render_output(struct locker *L, struct output *o, const struct frame *f);

// ---- per-frame parameters (computed by locker.c from the state + time, drawn by gl.c / plain.c)
enum fkind { FK_SCENE = 0, FK_CRT_OFF, FK_FROST, FK_XFADE, FK_CRT_ON, FK_GLASS_OUT, FK_BLACK };
struct frame {
    bool plate;              // the greeter kit's plate: scene, bands and the empty field only (no text, no status)
    enum fkind kind;         // effect under the scene
    float t;                 // seconds into the effect (CRT shaders)
    float k;                 // 0..1 progress (frost / crossfade)
    float scene_alpha;       // scene drawn over the effect
    float scene_zoom;
    float slider_alpha, pw_alpha, pw_dy;
    float shake_dx;          // pixels
    float knob_px;           // pixels from the left end
    float slider_text_alpha;
    bool defer_word;                 // composite after CRT bloom to keep the tear inside its slot
    float word_time;                 // negative uses the normal label
    float shimmer_amount, shimmer_time;
    float dots_alpha, msg_alpha, media_alpha;
    bool lockout_notice;
    float btn_alpha[3];
    int btn_glow_i;          // media button lit white-hot (hover / press), -1 none
    float btn_glow;          // its strength (hover 0.55, press 1)
    float success_alpha;     // the success line ([text] success) over the reveal
    bool caps_line;          // caps lock: the line under the field says so instead of the subtext
    bool static_only;        // nothing moves: draw once, no further frames needed
    double now;              // frame time (gem animations)
    bool partial;            // redraw only rect (pixels, top-left origin) if the buffer age allows it
    int px, py, pw, ph;
    // neon slider
    float fill;              // 0..1 slide progress
    float snap;              // 0..1 snap flash progress, -1 none
    float spark;             // drag energy 0..1
    float head_px, band_px;  // energy sweep head (px; < -1e8 none) and width
    // the neon / glitch clock: what to draw this frame (atlas glyph per position) and each glyph's glitch
    int clk_n;
    signed char clk_idx[10];
    float clk_glitch[10], clk_flash[10];
    float clk_seed;
    float band_drift;        // scanline bands: slow drift phase (0 = still)
    float emblem_phase[2];   // holographic emblem: foil shift (pointer / time)
    float glint_k;           // arrival glint: 0..1 through the light, -1 none
    bool glint_discrete;     // reduced motion: the facet is lit whole, no travel
};
void lk_frame_params(struct locker *L, struct output *o, double now, bool overlay, struct frame *f);

// ---- customize.c + rendertest.c: thumbnails for HyprBro Customize (one per choice)
struct thumb_job {
    char file[96];           // name in the thumbnail dir (.jpg)
    const char *key, *value; // the one option it shows (on top of the deck's look)
    bool idle;
};
double gl_crt_preview_time(const struct locker *L, double now, bool hum);
bool preview_moment(struct locker *L, const char *key, const char *value);
int preview_wait(void);
#define LOCKED_FOR_GOOD "Too many attempts. Ask an administrator to reset the lockout."
enum preview_pose { POSE_IDLE, POSE_PLAYING, POSE_NOTIFICATIONS, POSE_PASSWORD, POSE_WRONG, POSE_GLINT, POSE_GLINT_SETTLED };
int render_preview_shot(struct locker *L, const char *path, int w, int h, enum preview_pose pose);
enum preview_pose preview_pose_for(const char *key);
void preview_stage(struct locker *L, const char *selected, enum preview_pose pose, double now);
bool preview_typed(const struct locker *L, const char *selected, enum preview_pose pose);
bool preview_desktop(struct locker *L, struct output *o);
const char *preview_overrides(struct locker *L);
void lk_wallpaper_path(const struct config *cfg, char path[PATH_MAX]);
int rendertest_thumbs(const char *dir, const struct thumb_job *jobs, int n);
int rendertest_greeter_kit(const char *dir, int n, const int *ws, const int *hs, const float *scales);
int customize_main(int argc, char **argv);
double lk_word_wait(struct locker *L, struct output *o, double now);
double lk_frame_interval(struct locker *L, double now);
bool lk_shimmer_damage(struct locker *L, struct output *o, struct frame *f);
void lk_frame_rendered(struct locker *L, struct output *o, const struct frame *f);
bool lk_animating(struct locker *L, double now);
double lk_wall(const struct locker *L, double now);
bool lk_seconds(const struct locker *L);
bool lk_clock_animating(const struct locker *L, double now);
int ui_atlas_index(const struct clock_atlas *a, char c);
bool ui_clock_24h(const struct config *cfg);
double lk_lock_anim_len(const struct locker *L);
double lk_reveal_len(const struct locker *L);
void gl_overlay_release(struct gl_ctx *g, struct output *o);
bool gl_render_to_shm(struct locker *L, struct output *o, const struct frame *f, struct shm_buffer *dst);
void gl_draw(struct locker *L, struct output *o, const struct frame *f, int fbw, int fbh);
void gl_draw_scene_only(struct locker *L, struct output *o, double now, int fbw, int fbh);
void gl_draw_post(struct locker *L, struct output *o, const struct frame *f, unsigned tex, int fbw, int fbh);
bool gl_draw_final(struct locker *L, struct output *o, const struct frame *f, unsigned target, int fbw, int fbh);
void gl_draw_scissored(struct locker *L, struct output *o, const struct frame *f, int fbw, int fbh, const int sc[4]);
void gl_upload_sprites(struct gl_ctx *g, struct output *o);
bool gl_upload_background(struct gl_ctx *g, struct output *o);
