// bouncer.h - shared declarations for the HyprBro lock screen ("Bouncer").
// SPDX-License-Identifier: MIT
#pragma once
#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif
#include <limits.h>
#include <stdbool.h>
#include <stdio.h>
#include <stddef.h>
#include <stdint.h>
#include <sys/types.h>
#include <time.h>

#define BOUNCER_VERSION "0.1.0"

// Exit codes shared by the locker, the supervisor and bro-lock (documented in README).
enum {
    EXIT_UNLOCKED = 0,     // authenticated and unlocked
    EXIT_FAIL = 1,         // could not lock (nothing is locked)
    EXIT_INIT = 2,         // locker failed before locking (supervisor retries in plain mode)
    EXIT_ALREADY = 3,      // already locked (by us or by another locker)
    EXIT_USAGE = 64,
    EXIT_LOST = 5,         // compositor took the lock away after we had it (do not relaunch)
};

// ------------------------------------------------------------------------------------------ util.c
double now_s(void);                       // CLOCK_MONOTONIC seconds
double boot_s(void);                      // CLOCK_BOOTTIME seconds: runs through sleep, as now_s() does not
double wall_s(void);                      // CLOCK_REALTIME seconds
void log_open(const char *tag);           // stderr + $HYPRBRO_STATE/bouncer/bouncer.log (size-capped)
void log_msg(char lvl, const char *fmt, ...) __attribute__((format(printf, 2, 3)));
#define LOGE(...) log_msg('E', __VA_ARGS__)
#define LOGW(...) log_msg('W', __VA_ARGS__)
#define LOGI(...) log_msg('I', __VA_ARGS__)
#define LOGD(...) log_msg('D', __VA_ARGS__)
extern bool log_verbose;
const char *bro_runtime_dir(void);        // $XDG_RUNTIME_DIR/hyprbro, created 0700
bool private_read(const char *kind, const char *name, char *body, size_t max);   // ~/.config/hyprbro/NAME, this account's own
bool private_write(const char *kind, const char *name, const char *body);        // NULL body: remove it
bool swipe_enabled(void);
bool set_swipe(bool enable);
const char *bro_state_dir(void);          // $HYPRBRO_STATE or ~/.local/state/hyprbro
const char *bro_cache_dir(void);          // ~/.cache/hyprbro/bouncer
char *read_file(const char *path, size_t max, size_t *len_out);  // NUL-terminated, malloc'd
bool bro_discover_session(bool quiet);  // no WAYLAND_DISPLAY (systemd unit, TTY)? find the live Hyprland
bool write_full(int fd, const void *buf, size_t len);
ssize_t read_full(int fd, void *buf, size_t len);  // until len or EOF; -1 on error
int set_cloexec(int fd);
int set_nonblock(int fd);
const char *self_exe(void);               // "/proc/self/exe" (works even if the file was replaced)
float clampf(float v, float lo, float hi);
float mixf(float a, float b, float t);
float smoothstepf(float e0, float e1, float x);
float ease_out_cubic(float t);
float ease_in_cubic(float t);
float ease_in_out_cubic(float t);
float ease_out_back(float t, float s);
float ease_out_expo(float t);
void secure_wipe(void *p, size_t n);

// ------------------------------------------------------------------------------------------ config.c
typedef struct { float r, g, b, a; } rgba;

enum style { STYLE_CRT = 0, STYLE_GLASS, STYLE_PLAIN };   // lock/unlock transition (plain = no GPU at all)
enum send_level { SEND_FULL = 0, SEND_CHILL, SEND_LOCKED_IN };
enum others { OTHERS_CLOCK = 0, OTHERS_FULL, OTHERS_BLANK };
enum motif { MOTIF_RING = 0, MOTIF_STAR, MOTIF_FLAME, MOTIF_GRID, MOTIF_BLOSSOM, MOTIF_ECLIPSE, MOTIF_MOTH };
enum clockfmt { CLOCK_AUTO = 0, CLOCK_24H, CLOCK_12H };
enum dots { DOTS_GEMS = 0, DOTS_DOTS, DOTS_DIAMONDS };  // password glyphs
enum slider { SLIDER_NEON = 0, SLIDER_CLASSIC };       // neon glass (house style) or the iOS-6 knob
enum bands { BANDS_SCANLINES = 0, BANDS_GLASS, BANDS_CLASSIC, BANDS_NONE };
enum clockstyle { CLK_NEON = 0, CLK_CLASSIC, CLK_GLITCH };
enum emblem { EMBLEM_LOCK = 0, EMBLEM_KEY, EMBLEM_NONE };
enum crtlevel { CRT_OFF = 0, CRT_SUBTLE, CRT_MEDIUM, CRT_FULL };
enum labelcase { CASE_UPPER = 0, CASE_AS_WRITTEN };  // the HUD's labels (date, slide text, prompt, subtext)
enum widgetpos { WP_OFF = 0, WP_CENTER, WP_BOTTOM, WP_TOP, WP_TOP_LEFT, WP_TOP_RIGHT };
// the opt-in arrival glint beside the count (never contents): off | glint | urgent (also a facet for critical)
enum notify_glint { NG_OFF = 0, NG_GLINT, NG_URGENT };
enum bgkind { BG_AUTO = 0, BG_WALLPAPER, BG_IMAGE, BG_MOTIF, BG_SCENE };
enum ambkind { AMB_AUTO = 0, AMB_SCENE, AMB_MIRROR, AMB_STATIC, AMB_OFF };
enum crt_fx { CRT_ABERRATION = 0, CRT_SCANLINES, CRT_MASK, CRT_CURVATURE, CRT_VIGNETTE, CRT_FLICKER, CRT_HUMBAR, CRT_BLOOM, CRT_NFX };

// The words on the lock screen ([text] in bouncer.toml). A copy preset fills every one that isn't set.
enum text_id { TX_PROMPT = 0, TX_SUBTEXT, TX_CHECKING, TX_EMPTY, TX_WRONG, TX_TRIES, TX_COOLDOWN, TX_CAPS, TX_SUCCESS, TX_COUNT };
#define TEXT_MAX 192
extern const char *const TEXT_KEYS[TX_COUNT];   // "prompt", "subtext", ... (text.<key>)

struct palette {
    rgba rainbow[8];
    int n_rainbow;
    rgba accent, accent2, bg, surface, fg, muted, good, warn, bad;
};

#define MAX_OUTPUT_CFG 8
struct output_cfg {          // [outputs.NAME] in bouncer.toml
    char name[32];
    enum bgkind bg;          // BG_AUTO = not set for this output
    char scene[24];          // BG_SCENE
    char image[512];         // BG_IMAGE
    enum ambkind amb;        // AMB_AUTO = not set
    char amb_scene[24];
};

// Prism's mesh budget fits the GLES 3 fragment uniform minimum (three vec4s per face).
#define PRISM_MAX_FACES 48
enum prism_cut { PRISM_CRYSTAL, PRISM_D20, PRISM_MESH, PRISM_D6, PRISM_D8 };
struct prism_mesh {
    int faces;
    float vertices[PRISM_MAX_FACES * 3][4];
};
bool prism_mesh_load(const char *path, struct prism_mesh *mesh);

struct config {
    char preset[24];         // the preset the options started from ("neon" by default)
    enum style style;
    enum send_level send;
    enum others others;
    enum motif motif;
    enum clockfmt clock;     // 12/24 h
    enum clockstyle clock_style;
    bool seconds;            // live seconds (full-send only)
    bool clock_center;       // clock in the middle of the screen instead of the top bar
    bool date;
    enum dots dots;
    enum slider slider;
    enum bands bands;
    enum emblem emblem;
    char label[TEXT_MAX];    // slide-to-unlock text
    int copy;                // copy preset (index into the copy presets; 0 = bro)
    char text[TX_COUNT][TEXT_MAX];  // the words, resolved (copy preset unless set)
    bool text_set[TX_COUNT];
    enum labelcase label_case;
    bool no_anim;            // instant lock and unlock
    bool media;              // show now playing (widget position below)
    enum widgetpos media_pos, battery_pos, notif_pos;
    bool artwork;
    bool media_controls;     // play/pause/skip work while locked
    bool battery;
    bool notifications;      // count only, never contents
    enum notify_glint notify_glint;  // arrival glint (default off): reads the arrival and the urgency byte only
    bool fetch_art;          // download http(s) album art (curl, size/time capped)
    bool bailed;             // HyprBro bail active: plain safe path
    bool slide_zalgo, less_motion;
    int shimmer_seconds;     // idle animation stops after this long without input
    int password_seconds;    // password field folds back to the slider after this long idle
    char font[96];           // UI font family
    char font_clock[96];     // clock font family
    char wallpaper[PATH_MAX];
    char bg_image[PATH_MAX];  // path selected directly by background.scene
    char pam_service[64];
    char main_output[64];    // connector that always gets the full scene ("" = the focused one)
    // background
    enum bgkind bg;          // what the main output shows
    char bg_scene[24];       // BG_SCENE (or the resolved auto choice)
    float bg_blur, bg_dim;   // wallpaper/image treatment (1 = the default blur; 0..1 dim)
    int bg_quality;          // -1 auto, 0 low, 1 medium, 2 high, 3 static frame
    int bg_fps;              // cap
    enum prism_cut prism_cut;
    char prism_path[PATH_MAX];
    struct prism_mesh prism_mesh;
    bool nightmarket_walk, nightmarket_props;
    enum ambkind amb;        // what the other outputs show
    char amb_scene[24];
    struct output_cfg outs[MAX_OUTPUT_CFG];
    int n_outs;
    // CRT post stack
    enum crtlevel crt;
    float crt_fx[CRT_NFX];   // strengths 0..1 (resolved from the level unless set)
    bool crt_set[CRT_NFX];   // set explicitly
    bool crt_kicks;          // event kicks (key press, wrong password, unlock)
    struct palette pal;
    bool safe;               // --safe: compiled defaults only (a config made a locker crash)
};

// CRT overscan: with tube curvature on, the post stack's barrel reads past the edges of the frame (most in
// the corners). The scene, the wallpaper and the bands are drawn this far beyond each edge (physical px) so
// the curved picture still covers the whole glass; 0 when the curvature is off. Matches FS_POST's barrel.
void crt_overscan(const struct config *c, int pw, int ph, int *mx, int *my);

#define CONFIG_MAX_PROBLEMS 24
struct config_report {
    int n;
    char msg[CONFIG_MAX_PROBLEMS][200];
    char file[PATH_MAX];     // the user file that was read ("" = none)
    bool file_read;
};
extern struct config_report config_problems;

void config_defaults(struct config *c);
void config_load(struct config *c);            // defaults < deck < ~/.config/hyprbro/bouncer.toml < env
const char *config_background(const struct config *c);
int config_check_scene(const char *value);
const char *config_scene_notice(const struct config *c);
void config_load_safe(struct config *c);       // compiled defaults + send level + bail, nothing user-written
const char *config_user_path(void);            // $BOUNCER_CONFIG, else $HYPRBRO_CONFIG/bouncer.toml
bool config_apply_cli(struct config *c, const char *key, const char *value);  // `--bands glass` etc. (preview)
void config_finish(struct config *c);          // derived values (after every layer)
void config_dump(const struct config *c, FILE *f);  // effective values, TOML (bro lock config)
const char *config_template(void);             // commented template for bouncer.toml
const char *style_name(enum style s);
const char *send_name(enum send_level s);
const char *config_glint_name(enum notify_glint g);
bool parse_color(const char *s, rgba *out);
const char *pam_service_resolve(const char *wanted, char *buf, size_t n);  // NULL if none usable
int config_copy_count(void);
const char *config_copy_name(int i);
const char *config_copy_text(int copy, int id);   // a copy preset's string
int config_font_pair_count(void);
const char *config_font_pair_name(int i);
// "{n}", "{tries}" ("2 tries"), "{time}" ("0:30") filled in; never a printf format
void text_expand(const char *tmpl, char *out, size_t n, int tries_left, int seconds);
void config_motif(struct config *c, const char *name);  // a Deck's shape by its name
const char *config_canonical_key(const char *key); // deck/CLI name -> canonical, NULL if unknown
const char *config_deck_name(const char *canon);   // canonical -> the deck's name for it (bro lock set)
int config_preset_count(void);
const char *config_preset_name(int i);
const char *config_preset_title(int i);

// ------------------------------------------------------------------------------------------ main modes
bool session_locked(void);  // one-shot compositor query, independent of the lock client
int supervisor_main(int argc, char **argv);    // `bouncer lock ...`
int locker_main(int argc, char **argv);        // `bouncer locker ...` (spawned by the supervisor)
int watch_main(int argc, char **argv);         // `bouncer watch`
int rendertest_main(int argc, char **argv);    // `bouncer render-test ...`
int auth_helper_main(int argc, char **argv);   // `bouncer auth-helper` (exec'd per attempt)
int image_helper_main(int argc, char **argv);  // `bouncer image-helper PATH MAXW MAXH`
int doctor_main(int argc, char **argv);        // `bouncer doctor`
bool is_test_build(void);

// ------------------------------------------------------------------------------------------ auth.c
// One authentication attempt runs in a freshly exec'd helper (`bouncer auth-helper`): the password goes
// through a pipe, the result comes back as one line "OK", "FAIL <msg>", "ERR <msg>" (+ "INFO <msg>" lines).
struct auth {
    pid_t pid;
    int fd;                  // read end of the result pipe, -1 when idle
    char buf[512];
    size_t len;
    double started;
};
enum auth_result { AUTH_PENDING = 0, AUTH_OK, AUTH_FAIL, AUTH_DENIED, AUTH_ERROR };
bool auth_start(struct auth *a, const char *service, const char *password, size_t len);
// Reads what is available; returns AUTH_PENDING until the helper finished. msg gets PAM's last message.
enum auth_result auth_poll(struct auth *a, char *msg, size_t msgsz);
void auth_cancel(struct auth *a);
// the same, plus when a lockout ends (wall clock; 0 = not locked out or unknown, -1 = only an admin can reset it)
int faillock_status(const char *service, time_t *locked_until);

// ------------------------------------------------------------------------------------------ image.c
struct image {
    int w, h;
    uint8_t *rgba;           // straight alpha, row-major, w*h*4
};
// Decode in an exec'd helper (untrusted files: album art). Blocking with a timeout.
bool image_load(const char *path_or_url, int maxw, int maxh, bool allow_net, struct image *out, int timeout_ms);
void image_free(struct image *img);
bool image_decode_file(const char *path, int maxw, int maxh, struct image *out);  // in-process (helper side)

// ------------------------------------------------------------------------------------------ ctl.c
// Control socket $XDG_RUNTIME_DIR/hyprbro/bouncer.sock (dir 0700). Commands never unlock.
const char *ctl_socket_path(void);
int ctl_listen(void);                                     // locker side, -1 on error
int ctl_request(const char *cmd, char *reply, size_t n, int timeout_ms);  // client side, -1 on error
