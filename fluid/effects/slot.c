// fluid/effects/slot.c — the mouse-effect slot (HyprBro). Included by cursor-fluid.c just before render_output().
// See fluid/EFFECTS.md for the interface and fx.h for the types.
//
// The slot reuses everything the plasma already does: the layer surface between wallpaper and windows, Hyprland's
// global pointer, per-output pacing and frame callbacks, the 85% coverage / opacity levels (top_fps), the pause
// rules (fullscreen, games, Send's locked-in, opaque fullscreen hides an output), DisplayLink-friendly damage,
// SIGHUP reload, Send's chill overlay. An effect only advances its state and draws.

// ------------------------------------------------------------------------------------------------ registry
#include "probe.c"
#include "hellfire.c"
#include "hackerman.c"
#include "dryice.c"
#include "adhd.c"
#include "zalgo.c"
#include "sakura.c"
#include "sparkles.c"
#include "fairydust.c"
#include "blackhole.c"

static const struct fx_effect *const fx_registry[] = {&fx_probe, &fx_hackerman, &fx_hellfire, &fx_dryice, &fx_adhd, &fx_zalgo, &fx_sakura, &fx_sparkles, &fx_fairydust, &fx_blackhole};
#define FX_N ((int)(sizeof fx_registry / sizeof fx_registry[0]))
// Effects that exist in the catalog (fluid/effects/*.toml) but may not be compiled into this build yet: their keys
// are accepted quietly, and picking one falls back to the plasma until a build has it.
static const char *const fx_reserved[] = {"plasma", "none", "hellfire"};

static bool fx_front_cfg = true;               // `front_layer = on|off`: flames in front of the cursor (needs Outline)
static char fx_name[32] = "plasma";
static const struct fx_effect *fx_cur = NULL;  // NULL = plasma (or none)
static const struct fx_effect *fx_prev = NULL;
static bool fx_prev_disabled = false, fx_chill = false;
static float fx_vals[FX_N][FX_MAX_PARAMS];
static struct fx_colors fx_cols[FX_N][4];
static char fx_data_dir[512] = "";             // `fx_data = DIR` / CF_FX_DATA; default: next to the executable

static int fx_index(const struct fx_effect *e) {
    for (int i = 0; i < FX_N; i++)
        if (fx_registry[i] == e) return i;
    return -1;
}

enum { GLASS_AUTO, GLASS_EVERY, GLASS_PACED, GLASS_HELD };
static int fx_glass_updates;
static int fx_glass_quiet_ms;
static int fx_glass_idle_fps;

static void fx_config_reset(void) {
    fx_glass_updates = GLASS_AUTO;
    fx_glass_quiet_ms = 350;
    fx_glass_idle_fps = 2;
    snprintf(fx_name, sizeof fx_name, "plasma");
    fx_cur = NULL;
    fx_chill = false;
    fx_front_cfg = true;
    for (int i = 0; i < FX_N; i++) {
        const struct fx_effect *e = fx_registry[i];
        for (int j = 0; j < e->nparams && j < FX_MAX_PARAMS; j++) fx_vals[i][j] = e->params[j].def;
        memset(fx_cols[i], 0, sizeof fx_cols[i]);
    }
}

static int fx_choice_index(const char *choices, const char *word) {
    int idx = 0;
    const char *p = choices;
    size_t n = strlen(word);
    while (*p) {
        const char *bar = strchr(p, '|');
        size_t len = bar ? (size_t)(bar - p) : strlen(p);
        if (len == n && !strncasecmp(p, word, n)) return idx;
        idx++;
        if (!bar) break;
        p = bar + 1;
    }
    return -1;
}

static int fx_parse_colors(const char *v, struct fx_colors *c) {
    c->n = 0;
    const char *p = v;
    while (*p && c->n < FX_MAX_COLORS) {
        while (*p && (isspace((unsigned char)*p) || *p == ',')) p++;
        if (!*p) break;
        unsigned rgb;
        int used = 0;
        if (sscanf(p, "%6x%n", &rgb, &used) != 1 || used != 6) return -1;
        c->rgb[c->n][0] = ((rgb >> 16) & 255) / 255.0f;
        c->rgb[c->n][1] = ((rgb >> 8) & 255) / 255.0f;
        c->rgb[c->n][2] = (rgb & 255) / 255.0f;
        c->n++;
        p += used;
    }
    return c->n;
}

static bool fx_config_key(const char *k, const char *v) {
    if (!strcmp(k, "glass_updates")) {
        const int mode = fx_choice_index("auto|every|paced|held", v);
        if (mode >= 0) fx_glass_updates = mode;
        else fprintf(stderr, "cursor-fluid: glass_updates expects auto, every, paced, or held\n");
        return true;
    }
    if (!strcmp(k, "glass_quiet_seconds")) {
        char *end;
        const double seconds = strtod(v, &end);
        if (end != v && !*end && isfinite(seconds) && seconds >= 0.05 && seconds <= 5.0)
            fx_glass_quiet_ms = (int)lround(seconds * 1000);
        else
            fprintf(stderr, "cursor-fluid: glass_quiet_seconds expects 0.05 to 5 seconds\n");
        return true;
    }
    if (!strcmp(k, "glass_idle_fps")) {
        char *end;
        const long fps = strtol(v, &end, 10);
        if (end != v && !*end && fps >= 0 && fps <= 30)
            fx_glass_idle_fps = (int)fps;
        else
            fprintf(stderr, "cursor-fluid: glass_idle_fps expects an integer from 0 to 30\n");
        return true;
    }
    if (!strcmp(k, "front_layer")) {
        fx_front_cfg = strcmp(v, "off") && strcmp(v, "0") && strcmp(v, "false");
        return true;
    }
    if (!strcmp(k, "effect")) {
        if (!strcmp(v, "petals")) v = "sakura";
        snprintf(fx_name, sizeof fx_name, "%s", v);
        fx_cur = NULL;
        for (int i = 0; i < FX_N; i++)
            if (!strcmp(fx_registry[i]->name, v)) fx_cur = fx_registry[i];
        if (!fx_cur) {
            bool known = false;
            for (size_t i = 0; i < sizeof fx_reserved / sizeof fx_reserved[0]; i++) known |= !strcmp(fx_reserved[i], v);
            if (!known || (strcmp(v, "plasma") && strcmp(v, "none")))
                fprintf(stderr, "cursor-fluid: effect '%s' is not in this build; drawing the plasma\n", v);
            if (strcmp(v, "none")) snprintf(fx_name, sizeof fx_name, "plasma");
        }
        return true;
    }
    if (!strcmp(k, "send_level")) {
        fx_chill = !strcasecmp(v, "chill");
        return true;
    }
    if (!strcmp(k, "fx_data")) {
        snprintf(fx_data_dir, sizeof fx_data_dir, "%s", v);
        return true;
    }
    if (!strcmp(k, "petals.amount")) k = "sakura.amount";
    const char *dot = strchr(k, '.');
    if (!dot) return false;
    size_t plen = (size_t)(dot - k);
    for (int i = 0; i < FX_N; i++) {
        const struct fx_effect *e = fx_registry[i];
        if (strlen(e->name) != plen || strncmp(e->name, k, plen)) continue;
        int ci = 0;
        for (int j = 0; j < e->nparams && j < FX_MAX_PARAMS; j++) {
            const struct fx_param *pm = &e->params[j];
            if (strcmp(pm->name, dot + 1)) {
                if (pm->type == FX_COLORS) ci++;
                continue;
            }
            if (pm->type == FX_NUM) {
                char *end;
                float x = strtof(v, &end);
                if (end == v || !isfinite(x)) break;
                fx_vals[i][j] = fminf(fmaxf(x, pm->lo), pm->hi);
            } else if (pm->type == FX_CHOICE) {
                int idx = fx_choice_index(pm->choices, v);
                if (idx < 0) break;
                fx_vals[i][j] = (float)idx;
            } else if (ci < 4 && fx_parse_colors(v, &fx_cols[i][ci]) < 0) {
                fx_cols[i][ci].n = 0;
                break;
            }
            return true;
        }
        bool known = false;
        for (int j = 0; j < e->nparams; j++) known |= !strcmp(e->params[j].name, dot + 1);
        if (!known) return false;  // not a setting of this effect: the caller reports an unknown key
        fprintf(stderr, "cursor-fluid: bad value for %s: '%s'\n", k, v);
        return true;
    }
    for (size_t i = 0; i < sizeof fx_reserved / sizeof fx_reserved[0]; i++)
        if (strlen(fx_reserved[i]) == plen && !strncmp(fx_reserved[i], k, plen)) return true;  // not built yet
    return false;
}

static bool fx_on(void) { return fx_cur != NULL; }
static bool fx_disabled(void) { return !strcmp(fx_name, "none"); }

// A data file shipped next to the binary (e.g. hackerman-glyphs.bin), or in fx_data / $CF_FX_DATA.
__attribute__((unused)) static bool fx_data_path(const char *file, char *out, size_t outsz) {
    const char *dir = fx_data_dir[0] ? fx_data_dir : getenv("CF_FX_DATA");
    if (dir && *dir) {
        snprintf(out, outsz, "%s/%s", dir, file);
        return access(out, R_OK) == 0;
    }
    char exe[512];
    ssize_t n = readlink("/proc/self/exe", exe, sizeof exe - 1);
    if (n <= 0) return false;
    exe[n] = 0;
    char *slash = strrchr(exe, '/');
    if (slash) *slash = 0;
    snprintf(out, outsz, "%s/%s", exe, file);
    return access(out, R_OK) == 0;
}

// Linked programs stay for the daemon's life: an effect is created again on every wake, and compiling its shaders
// each time cost up to 36 ms before the first frame. The key is the address of the two sources. Set every uniform
// that can differ between two lives of the effect before each use, and never delete a kept program.
#define FX_KEPT_MAX 64
static struct { const char *vs, *fs; GLuint program; } fx_kept[FX_KEPT_MAX];
static GLuint fx_program_kept(const char *vs_src, const char *fs_src) {
    for (int i = 0; i < FX_KEPT_MAX && fx_kept[i].program; i++)
        if (fx_kept[i].vs == vs_src && fx_kept[i].fs == fs_src) return fx_kept[i].program;
    return 0;
}
static GLuint fx_program_keep(const char *vs_src, const char *fs_src, GLuint p) {
    for (int i = 0; i < FX_KEPT_MAX; i++)
        if (!fx_kept[i].program) {
            fx_kept[i].vs = vs_src;
            fx_kept[i].fs = fs_src;
            fx_kept[i].program = p;
            break;
        }
    return p;
}

// Compile a program for an effect (exits with the GL log on a shader error, like the plasma's own).
__attribute__((unused)) static GLuint fx_program(const char *vs_src, const char *fs_src) {
    GLuint p = fx_program_kept(vs_src, fs_src);
    if (p) return p;
    GLuint vs = compile(GL_VERTEX_SHADER, vs_src);
    p = link_program(vs, fs_src);
    glDeleteShader(vs);
    return fx_program_keep(vs_src, fs_src, p);
}

__attribute__((unused)) static void fx_hex(unsigned rgb, float out[3]) {
    out[0] = ((rgb >> 16) & 255) / 255.0f;
    out[1] = ((rgb >> 8) & 255) / 255.0f;
    out[2] = (rgb & 255) / 255.0f;
}

// ------------------------------------------------------------------------------------------------ per output
static void fx_buffer_size(const struct output *o, int *bw, int *bh) {
    double sc = o->hb_scale > 0 ? o->hb_scale : 1.0;
    *bw = (int)lround(o->width * sc);
    *bh = (int)lround(o->height * sc);
    if (*bw < 16) *bw = 16;
    if (*bh < 16) *bh = 16;
}

static void fx_release(struct output *o) {
    if (o->fx_state && o->fx_owner) ((const struct fx_effect *)o->fx_owner)->destroy(o->fx_state);
    o->fx_state = NULL;
    o->fx_owner = NULL;
    o->fx_t = 0;
}

static void fx_boot(void) {
    fx_prev = fx_cur;
    fx_prev_disabled = fx_disabled();
}

// SIGHUP: another effect (or none <-> something) takes over: remove what is on screen; the next motion brings the
// new one up on fresh surfaces. Parameter changes alone apply on the next frame, nothing is removed.
static void fx_reloaded(void) {
    fx_pass_write();
    if (fx_cur == fx_prev && fx_disabled() == fx_prev_disabled) return;
    fx_prev = fx_cur;
    fx_prev_disabled = fx_disabled();
    struct output *o;
    wl_list_for_each(o, &outputs, link) {
        if (o->surface) destroy_surface(o);
        o->active = false;
        o->has_last = false;
        o->cur_fps = cfg.fps;
    }
}

// ------------------------------------------------------------------------------------------------ the real cursor
// Outline's plugin publishes the cursor Hyprland is showing to $XDG_RUNTIME_DIR/hyprbro/cursor-shape.<signature>
// (temp file + rename). One stat per frame while an effect draws; the record is re-read when the file changed.
// CF_CURSOR_SHAPE=FILE overrides the path (fxbook, tests).
#define FX_CURSOR_MAX 256
static struct fx_cursor fx_cursor_rec;
static unsigned char *fx_cursor_px = NULL;
static bool fx_cursor_ok = false;
static uint32_t fx_cursor_flags;
static struct timespec fx_cursor_mtime;
static ino_t fx_cursor_ino;

static const struct fx_cursor *fx_cursor_poll(void) {
    static char path[600] = "";
    static bool resolved = false;
    if (!resolved) {
        resolved = true;
        const char *over = getenv("CF_CURSOR_SHAPE"), *rt = getenv("XDG_RUNTIME_DIR"), *sig = getenv("HYPRLAND_INSTANCE_SIGNATURE");
        if (over && *over) snprintf(path, sizeof path, "%s", over);
        else if (rt && sig && *rt && *sig) snprintf(path, sizeof path, "%s/hyprbro/cursor-shape.%s", rt, sig);
    }
    if (!path[0]) return NULL;
    struct stat st;
    if (stat(path, &st) != 0) {
        fx_cursor_ok = false;
        return NULL;
    }
    if (fx_cursor_ok && st.st_ino == fx_cursor_ino && st.st_mtim.tv_sec == fx_cursor_mtime.tv_sec &&
        st.st_mtim.tv_nsec == fx_cursor_mtime.tv_nsec)
        return &fx_cursor_rec;
    struct { char magic[8]; uint32_t serial, flags, w, h; float hot_x, hot_y, scale, lw, lh; } hd;
    fx_cursor_ok = false;
    int fd = open(path, O_RDONLY | O_CLOEXEC);
    if (fd < 0) return NULL;
    bool good = read(fd, &hd, sizeof hd) == (ssize_t)sizeof hd && !memcmp(hd.magic, "BROSCUR1", 8);
    bool pixels = good && (hd.flags & 2);
    if (pixels && (hd.w < 1 || hd.h < 1 || hd.w > FX_CURSOR_MAX || hd.h > FX_CURSOR_MAX)) good = false;
    if (good && pixels) {
        size_t n = (size_t)hd.w * hd.h * 4;
        unsigned char *px = malloc(n);
        if (px && read(fd, px, n) == (ssize_t)n) {
            free(fx_cursor_px);
            fx_cursor_px = px;
        } else {
            free(px);
            good = false;
        }
    }
    close(fd);
    if (!good) return NULL;
    fx_cursor_rec = (struct fx_cursor){
        .serial = hd.serial, .visible = hd.flags & 1, .has_pixels = pixels, .w = pixels ? (int)hd.w : 0,
        .h = pixels ? (int)hd.h : 0, .hot_x = hd.hot_x, .hot_y = hd.hot_y, .scale = hd.scale > 0 ? hd.scale : 1,
        .logical_w = hd.lw, .logical_h = hd.lh, .rgba = pixels ? fx_cursor_px : NULL};
    fx_cursor_mtime = st.st_mtim;
    fx_cursor_ino = st.st_ino;
    fx_cursor_flags = hd.flags;
    fx_cursor_ok = true;
    if (getenv("CF_DEBUG"))
        fprintf(stderr, "cursor-fluid: cursor shape serial %u: %s, %dx%d px, hotspot %.1f,%.1f, scale %.2f\n", hd.serial,
                !fx_cursor_rec.visible ? "hidden" : pixels ? "image" : "size only", fx_cursor_rec.w, fx_cursor_rec.h,
                hd.hot_x, hd.hot_y, fx_cursor_rec.scale);
    return &fx_cursor_rec;
}

static bool fx_subsurface_supported(void) {
    return fx_cursor_poll() && (fx_cursor_flags & 4);
}

static bool fx_blur_pacing_supported(void) {
    return fx_cursor_ok && (fx_cursor_flags & 8);
}

// Visible windows, as refresh_clients() last saw them (global logical coordinates), for fx_input.over_window.
#define FX_WINS_MAX 128
static struct { int mon; float x, y, w, h; } fx_wins[FX_WINS_MAX];
static int fx_nwins = 0;
// What the effect says about its pass (fx.h "The pass"), told to Outline's plugin through
// $XDG_RUNTIME_DIR/hyprbro/fx-pass.<signature>: a few lines of text, rewritten only when something changed.
static struct fx_pass fx_pass_now;
static float fx_pass_redraw = 0;   // fx_heat_redraw()
static bool fx_pass_dirty = true;  // differs from the file
static void fx_pass_defaults(struct fx_pass *p) {
    memset(p, 0, sizeof *p);
    p->reach = 512;
    p->offset_smooth = FX_DISTORT_MAX;
    p->offset_hard = 64;
    p->split_smooth = 16;
    p->split_hard = 64;
    p->bleed = -1;
}
static bool fx_pass_offline = false;  // fxbook: never tell a running compositor
static bool fx_fine_supported(void) { return fx_pass_offline || (fx_cursor_ok && (fx_cursor_flags & 16)); }
static void fx_pass_write(void) {
    static int written_blur_fps = -1, written_glass = -1, written_quiet_ms = -1, written_idle_fps = -1;
    if (fx_pass_offline) return;
    // unset (auto) is paced at every level: chill already paces slower through its covered_fps. Holding the
    // glass until the pointer stops is only ever somebody's explicit choice.
    const int glass = fx_glass_updates == GLASS_AUTO ? GLASS_PACED : fx_glass_updates;
    const int blur_fps = glass != GLASS_EVERY && cfg.covered_fps < cfg.fps ? cfg.covered_fps : 0;
    int idle_fps = glass == GLASS_EVERY || !fx_on() ? 0 :
                   (int)fminf(fx_glass_idle_fps, fx_pass_now.idle_glass_fps);
    // The pass record is shared. A fading surface must not put another output's awake effect to sleep.
    if (idle_fps > 0) {
        int surfaces = 0;
        struct output *o;
        wl_list_for_each(o, &outputs, link)
            surfaces += o->surface && o->fx_state;
        if (surfaces > 1) idle_fps = 0;
    }
    if (!fx_pass_dirty && written_blur_fps == blur_fps && written_glass == glass &&
        written_quiet_ms == fx_glass_quiet_ms && written_idle_fps == idle_fps) return;
    const char *rt = getenv("XDG_RUNTIME_DIR"), *sig = getenv("HYPRLAND_INSTANCE_SIGNATURE");
    if (!rt || !sig || !*rt || !*sig) return;
    char path[600], tmp[620];
    snprintf(path, sizeof path, "%s/hyprbro/fx-pass.%s", rt, sig);
    snprintf(tmp, sizeof tmp, "%s.tmp", path);
    FILE *f = fopen(tmp, "w");
    if (!f) return;
    const struct fx_pass *p = &fx_pass_now;
    fprintf(f, "reach %g\nredraw %g\nrange %g %g %g %g\nstale %d\n", fminf(p->reach, FX_REACH_MAX),
            fmaxf(p->redraw, fx_pass_redraw), p->offset_smooth, p->offset_hard, p->split_smooth, p->split_hard, p->stale ? 1 : 0);
    fprintf(f, "blur_fps %d\nblur_hold %d\nblur_quiet_ms %d\n", blur_fps, glass == GLASS_HELD, fx_glass_quiet_ms);
    fprintf(f, "blur_idle_fps %d\n", idle_fps);
    if (p->bleed >= 0) fprintf(f, "bleed %g\n", p->bleed);
    if (p->fine > 0) fprintf(f, "fine %g\n", p->fine - 1);
    fprintf(f, "ramp");
    for (int i = 0; i < 15; i++) fprintf(f, " %.4f", p->ramp[i / 3][i % 3]);
    fprintf(f, "\nadd");
    for (int i = 0; i < 9; i++) fprintf(f, " %.4f", p->add[i / 3][i % 3]);
    fprintf(f, "\n");
    if (fclose(f) != 0 || rename(tmp, path) != 0) {
        unlink(tmp);
        return;
    }
    fx_pass_dirty = false;
    written_blur_fps = blur_fps;
    written_glass = glass;
    written_quiet_ms = fx_glass_quiet_ms;
    written_idle_fps = idle_fps;
}
static void fx_pass_describe(const struct fx_pass *p) {
    if (!memcmp(&fx_pass_now, p, sizeof *p)) return;
    fx_pass_now = *p;
    fx_pass_dirty = true;
}
static void fx_heat_redraw(float px) {
    float v = roundf(px < 0 ? 0 : px > 100000 ? 100000 : px);
    if (v == fx_pass_redraw) return;
    fx_pass_redraw = v;
    fx_pass_dirty = true;
}
// A new effect starts from the defaults (the last one's ranges and reach must not outlive it).
static void fx_pass_reset(void) {
    fx_pass_defaults(&fx_pass_now);
    fx_pass_redraw = 0;
    fx_pass_dirty = true;
}

// Outline's plugin publishes three moments (CLOCK_MONOTONIC seconds, the daemon's clock) on one line of
// $XDG_RUNTIME_DIR/hyprbro/pulse.<signature>: the last mouse button press, key press (the time only) and window
// opened. CF_PULSE names another file (tests; fxbook reads only that, on its scripted clock).
static double fx_pulse_clicks[16];  // fxbook --click: presses on its scripted clock
static int fx_pulse_nclicks = 0;
static void fx_pulse_poll(double out[3], double t) {
    static char path[600] = "";
    static bool resolved = false;
    static struct timespec seen;
    static double last[3];
    if (!resolved) {
        resolved = true;
        const char *over = getenv("CF_PULSE"), *rt = getenv("XDG_RUNTIME_DIR"), *sig = getenv("HYPRLAND_INSTANCE_SIGNATURE");
        if (over && *over) snprintf(path, sizeof path, "%s", over);
        else if (!fx_pass_offline && rt && sig && *rt && *sig) snprintf(path, sizeof path, "%s/hyprbro/pulse.%s", rt, sig);
    }
    struct stat st;
    if (path[0] && stat(path, &st) == 0 && (st.st_mtim.tv_sec != seen.tv_sec || st.st_mtim.tv_nsec != seen.tv_nsec)) {
        seen = st.st_mtim;
        FILE *f = fopen(path, "r");
        if (f) {
            double v[3];
            if (fscanf(f, "%lf %lf %lf", &v[0], &v[1], &v[2]) == 3) memcpy(last, v, sizeof last);
            fclose(f);
        }
    }
    memcpy(out, last, sizeof last);
    for (int i = 0; i < fx_pulse_nclicks; i++)
        if (fx_pulse_clicks[i] <= t && fx_pulse_clicks[i] > out[0]) out[0] = fx_pulse_clicks[i];
}

static void fx_note_windows(const struct winfo *w, int n) {
    fx_nwins = 0;
    for (int i = 0; i < n && fx_nwins < FX_WINS_MAX; i++) {
        fx_wins[fx_nwins].mon = w[i].mon;
        fx_wins[fx_nwins].x = (float)w[i].ax;
        fx_wins[fx_nwins].y = (float)w[i].ay;
        fx_wins[fx_nwins].w = (float)w[i].sw;
        fx_wins[fx_nwins].h = (float)w[i].sh;
        fx_nwins++;
    }
}

// The lights in the air, for a living wallpaper: $XDG_RUNTIME_DIR/hyprbro/mouse-lights.<signature>.<output>. "BROSLIT1",
// the time (CLOCK_MONOTONIC), how many, then x, y (0 to 1 across the output), glow and radius (of the output's height) of each. CF_LIGHTS names another file,
// and CF_LIGHTS_LOG keeps every record in it, one after the other.
static void fx_lights(const struct fx_input *in, const struct fx_light *lights, int n) {
    const char *over = getenv("CF_LIGHTS"), *rt = getenv("XDG_RUNTIME_DIR"), *sig = getenv("HYPRLAND_INSTANCE_SIGNATURE");
    char path[600];
    if (over && *over) snprintf(path, sizeof path, "%s", over);
    else if (!fx_pass_offline && rt && sig && *rt && *sig) snprintf(path, sizeof path, "%s/hyprbro/mouse-lights.%s.%s", rt, sig, in->output);
    else return;
    struct { char magic[8]; double t; uint32_t n, unused; float light[FX_LIGHTS_MAX][4]; } rec = {.t = in->t};
    memcpy(rec.magic, "BROSLIT1", 8);
    rec.n = (uint32_t)(n < FX_LIGHTS_MAX ? n : FX_LIGHTS_MAX);
    for (uint32_t i = 0; i < rec.n; i++) {
        rec.light[i][0] = lights[i].x / in->bw;
        rec.light[i][1] = lights[i].y / in->bh;
        rec.light[i][2] = lights[i].glow;
        rec.light[i][3] = lights[i].soft / in->bh;
    }
    const int log = getenv("CF_LIGHTS_LOG") ? O_APPEND : 0, fd = open(path, O_WRONLY | O_CREAT | O_CLOEXEC | log, 0600);
    if (fd < 0) return;
    // One write of one size: a reader never sees half a record from before and half from now for longer than a frame.
    if (pwrite(fd, &rec, sizeof rec, 0) != (ssize_t)sizeof rec) unlink(path);
    close(fd);
}

static bool fx_sun(const struct fx_input *in, float sun[3]) {
    char path[600], line[96] = "";
    const char *over = getenv("CF_SUN"), *rt = getenv("XDG_RUNTIME_DIR"), *sig = getenv("HYPRLAND_INSTANCE_SIGNATURE");
    int pid = 0;
    if (over) snprintf(line, sizeof line, "%s", over);
    else if (!fx_pass_offline && rt && sig) {
        snprintf(path, sizeof path, "%s/hyprbro/picture-sun.%s.%s", rt, sig, in->output);
        FILE *f = fopen(path, "re");
        if (!f) return false;
        if (!fgets(line, sizeof line, f)) line[0] = 0;
        fclose(f);
    }
    // The program that draws the picture leaves its number: a sun outlives it by nothing.
    return sscanf(line, "%f %f %f %d", &sun[0], &sun[1], &sun[2], &pid) >= 3 && sun[2] > 0 && sun[2] < 1 && (pid <= 0 || kill(pid, 0) == 0);
}

static void fx_edges(const struct fx_input *in, float edges[4]) {
    static char buf[65536];
    char name[96];
    const char *over = getenv("CF_EDGES");
    memset(edges, 0, 4 * sizeof *edges);
    if (over) sscanf(over, "%f %f %f %f", &edges[0], &edges[1], &edges[2], &edges[3]);
    if (fx_pass_offline || hypr_request("j/monitors", buf, sizeof buf) <= 0) return;
    snprintf(name, sizeof name, "\"name\": \"%s\"", in->output);
    const char *p = strstr(buf, name), *r = p ? strstr(p, "\"reserved\": [") : NULL;
    if (r) sscanf(r + 13, "%f, %f, %f, %f", &edges[0], &edges[1], &edges[2], &edges[3]);
}

static bool fx_front_pass = false;  // fxbook --front: render draw_front() instead of draw()
static GLuint fx_strip_fbo = 0;     // where fx_step stacks the strips: the window (0), or fxbook --pass's tall target

// ------------------------------------------------------------------------------------------------ in front of the cursor
// A layer surface cannot draw above the cursor. When the effect has a draw_front() and Outline's feed is there, the
// daemon makes its buffer two or three strips high. In buffer rows from the top: [draw_distort()], draw_front(),
// the frame. The frame stays the only part Hyprland shows (wp_viewport source). Outline's plugin draws the front
// strip above the cursor and bends what is under the effect with the distortion strip (outline/README.md). Without the plugin nothing changes: the feed is missing, so no front half.
// draw_front() renders into a texture first, so effects keep their own coordinates, then it is copied up.
// `front_layer = off` in the config (or CF_NO_FRONT=1) turns it off.
#define FX_FRONT_MAX 8
#define FX_AGES 4  // buffers EGL can rotate through
struct fx_front {
    const struct output *o;
    void *window;      // the EGL window the size was set on (a recreated surface starts single-height again)
    int on;            // strips in the buffer being drawn (1 = plain; the source rectangle is set when > 1)
    int want;          // strips last asked of EGL (-1 unknown)
    GLuint fbo, tex;
    int w, h;
    bool extra_known;
    struct fx_footprint front, pass;
    // Filling whole strips with "nothing" costs more than most effects, so a buffer that comes back is only cleaned
    // where it was used. used[k] = {front, pass} boxes (GL rows, x0 y0 x1 y1) of the frame k frames ago, 0 = being drawn.
    int age;           // EGL's age of the buffer being drawn: how many frames ago it was presented (0 = unknown)
    int nused;         // presented frames in used[]
    long frame_no;     // the output's frame count when used[] was last written
    int used[FX_AGES + 1][2][4];
};
static struct fx_front fx_fronts[FX_FRONT_MAX];
static struct fx_front *fx_front_now = NULL;  // set by fx_render_output for the fx_step it calls

static struct fx_front *fx_front_for(const struct output *o) {
    struct fx_front *spare = NULL;
    for (int i = 0; i < FX_FRONT_MAX; i++) {
        if (fx_fronts[i].o == o) return &fx_fronts[i];
        if (!fx_fronts[i].o && !spare) spare = &fx_fronts[i];
    }
    if (spare) spare->o = o;
    return spare;
}

// Strips the buffer needs, from the bottom of the window up: the frame, draw_front(), draw_distort(). Both extra
// parts need Outline's plugin to be shown, and its feed is the sign that it is loaded.
static int fx_front_wanted(void) {
    if (!fx_front_cfg || !fx_cur || getenv("CF_NO_FRONT") || fx_cursor_poll() == NULL) return 1;
    return fx_cur->draw_glitch ? 4 : fx_cur->draw_distort ? 3 : fx_cur->draw_front ? 2 : 1;
}

// An effect with a part in front of the cursor, or one that bends the picture, still shows over a fullscreen
// window: Outline's plugin draws those parts above it. Only draw() is hidden there. So such an effect keeps
// running where the plasma (which lives wholly under the windows) is switched off. Games still pause it.
static bool fx_over_fullscreen(void) { return fx_on() && fx_front_wanted() >= 2; }

static void fx_front_target(struct fx_front *f, int w, int h) {  // GL context current
    if (f->tex && f->w == w && f->h == h) return;
    if (!f->tex) {
        glGenTextures(1, &f->tex);
        glGenFramebuffers(1, &f->fbo);
    }
    glBindTexture(GL_TEXTURE_2D, f->tex);
    glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA8, w, h, 0, GL_RGBA, GL_UNSIGNED_BYTE, NULL);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_NEAREST);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_NEAREST);
    glBindFramebuffer(GL_FRAMEBUFFER, f->fbo);
    glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, f->tex, 0);
    glBindFramebuffer(GL_FRAMEBUFFER, 0);
    f->w = w;
    f->h = h;
}

static void fx_fill_input(struct fx_input *in, const struct output *o, double t, const struct fx_effect *E) {
    memset(in, 0, sizeof *in);
    int idx = fx_index(E);
    double pulse[3];
    fx_pulse_poll(pulse, t);
    // The list of windows is up to two seconds old. A press or a new window usually changes it: ask again then, and once
    // more a moment later, when the window is where it is going.
    if (!fx_pass_offline && fmax(pulse[0], fmax(pulse[1], pulse[2])) > last_game_query - .15 && now_s() - last_game_query > .3) refresh_clients();
    in->t = t;
    in->dt = o->fx_t > 0 ? t - o->fx_t : 0;
    in->still = t - o->last_motion;
    in->bw = o->bw;
    in->bh = o->bh;
    in->scale = o->width > 0 ? (float)o->bw / (float)o->width : 1.0f;
    in->has_pos = o->has_last;
    in->moved = o->pending && o->has_last;
    double ax = o->lx, ay = o->ly, bx = in->moved ? o->px : o->lx, by = in->moved ? o->py : o->ly;
    in->x0 = (float)(ax * in->scale);
    in->y0 = (float)(ay * in->scale);
    in->x1 = (float)(bx * in->scale);
    in->y1 = (float)(by * in->scale);
    in->covered = o->covered;
    static float here[FX_WINS_MAX][4];
    in->output = o->name;
    in->windows = here;
    for (int i = 0; i < fx_nwins; i++) {
        if (fx_wins[i].mon != o->mon_id) continue;
        float *w = here[in->nwindows++];
        w[0] = (float)(fx_wins[i].x - o->gx) * in->scale, w[1] = (float)(fx_wins[i].y - o->gy) * in->scale;
        w[2] = fx_wins[i].w * in->scale, w[3] = fx_wins[i].h * in->scale;
        in->over_window |= in->has_pos && in->x1 >= w[0] && in->x1 < w[0] + w[2] && in->y1 >= w[1] && in->y1 < w[1] + w[3];
    }
    in->chill = fx_chill;
    in->idle_seconds = cfg.idle_seconds;
    in->p = fx_vals[idx];
    in->c = fx_cols[idx];
    in->cursor = fx_cursor_poll();
    in->last_click = pulse[0];
    in->last_key = pulse[1];
    in->last_window = pulse[2];
}

// Empty one box of the bound framebuffer: transparent, or "no offset; no split, mode 0, no op" for the pass strips.
static void fx_clear_box(int x, int y, int w, int h, bool pass) {
    glEnable(GL_SCISSOR_TEST);
    glScissor(x, y, w, h);
    if (pass) glClearColor(128 / 255.0f, 128 / 255.0f, 0, 1);
    else glClearColor(0, 0, 0, 0);
    glClear(GL_COLOR_BUFFER_BIT);
    glDisable(GL_SCISSOR_TEST);
}

// The box around a footprint, in GL rows from the bottom. False: nothing of it is on the screen.
static bool fx_footprint_bounds(const struct output *o, const struct fx_footprint *p, int box[4]) {
    if (p->full) return true;
    int x0 = o->bw, y0 = o->bh, x1 = 0, y1 = 0;
    for (int i = 0; i < p->nrects; i++) {
        const int *q = p->rects[i];
        if (q[0] < x0) x0 = q[0];
        if (q[1] < y0) y0 = q[1];
        if (q[0] + q[2] > x1) x1 = q[0] + q[2];
        if (q[1] + q[3] > y1) y1 = q[1] + q[3];
    }
    if (x0 < 0) x0 = 0;
    if (y0 < 0) y0 = 0;
    if (x1 > o->bw) x1 = o->bw;
    if (y1 > o->bh) y1 = o->bh;
    if (x0 >= x1 || y0 >= y1) return false;
    box[0] = x0;
    box[1] = o->bh - y1;
    box[2] = x1;
    box[3] = o->bh - y0;
    return true;
}

// Empty an extra strip of the window: all of it, or only where the buffer's last frame used it.
static void fx_clean_strip(const struct output *o, const struct fx_front *f, int strip, int age) {
    const int base = strip * o->bh, part = strip == 1 ? 0 : 1;
    if (!age) {
        if (strip >= 2) fx_clear_box(0, base, o->bw, o->bh, true);  // strip 1 is transparent already
        return;
    }
    for (int k = 0; k <= age; k += age) {  // 0: a frame that was drawn here and never presented
        const int *q = f->used[k][part];
        if (q[0] >= q[2]) continue;
        const int x0 = q[0] > 2 ? q[0] - 2 : 0, y0 = q[1] > 2 ? q[1] - 2 : 0;
        const int x1 = q[2] + 2 < o->bw ? q[2] + 2 : o->bw, y1 = q[3] + 2 < o->bh ? q[3] + 2 : o->bh;
        fx_clear_box(x0, base + y0, x1 - x0, y1 - y0, strip >= 2);
    }
}

// One frame of the current effect into the bound framebuffer (shared by the daemon and tools/fxbook): advance,
// and draw unless the effect says nothing changed. Consumes the pending pointer motion like the plasma does.
// Returns false when the effect could not start.
static bool fx_step(struct output *o, double t, struct fx_result *r) {
    const struct fx_effect *E = fx_cur;
    struct fx_input in;
    fx_fill_input(&in, o, t, E);
    memset(r, 0, sizeof *r);
    if (!o->fx_state || o->fx_owner != E) {
        GLint draw_fb, read_fb;
        glGetIntegerv(GL_DRAW_FRAMEBUFFER_BINDING, &draw_fb);
        glGetIntegerv(GL_READ_FRAMEBUFFER_BINDING, &read_fb);
        fx_release(o);
        o->fx_state = E->create(&in);
        o->fx_owner = E;
        glBindFramebuffer(GL_DRAW_FRAMEBUFFER, draw_fb);
        glBindFramebuffer(GL_READ_FRAMEBUFFER, read_fb);
        if (!o->fx_state) return false;
        r->full = true;
        fx_pass_reset();
    }
    bool fresh = r->full;
    E->update(o->fx_state, &in, r);
    if (fresh) {
        r->full = true;
        // A new surface starts transparent. An effect that reports unchanged can wait until
        // it has something to show. fxbook still composes its background and cursor at frame 0.
        if (fx_pass_offline) r->unchanged = false;
    }
    if (!r->unchanged && !r->settled) {
        glViewport(0, 0, o->bw, o->bh);
        glDisable(GL_SCISSOR_TEST);
        glDisable(GL_BLEND);
        struct fx_front *f = fx_front_now;
        const bool extra = f && f->on >= 2 && E->extra_footprint;
        const int age = extra && f->age > 0 && f->age <= f->nused ? f->age : 0;
        if (age) fx_clear_box(0, 0, o->bw, o->bh, false);
        else {
            glClearColor(0, 0, 0, 0);
            glClear(GL_COLOR_BUFFER_BIT);
        }
        if (fx_front_pass && E->draw_front) E->draw_front(o->fx_state, &in);
        else if (!fx_front_pass) E->draw(o->fx_state, &in);
        if (!fx_front_pass && E->frame_damage) E->frame_damage(o->fx_state, &in, r);
        // Where the strips are not empty. An effect that knows needs its texture cleared and copied only there.
        if (extra && !E->direct_strips)
            r->extra_known = E->extra_footprint(o->fx_state, &in, &r->front, &r->pass);
        for (int strip = 1; f && strip < f->on; strip++) {
            void (*part)(void *, const struct fx_input *) = strip == 1 ? E->draw_front : strip == 2 ? E->draw_distort : E->draw_glitch;
            if (E->direct_strips) {
                // The initial transparent clear covered the front strip too. Only the
                // offset map needs a different neutral color. Avoid two full-screen blits.
                in.viewport_y = strip * o->bh;
                glViewport(0, in.viewport_y, o->bw, o->bh);
                glDisable(GL_BLEND);
                fx_clean_strip(o, f, strip, age);
                if (part) part(o->fx_state, &in);
                in.viewport_y = 0;
                glViewport(0, 0, o->bw, o->bh);
                continue;
            }
            int box[4] = {0, 0, o->bw, o->bh};  // x0, y0, x1, y1 from the bottom
            if (r->extra_known) {
                fx_clean_strip(o, f, strip, age);
                if (!fx_footprint_bounds(o, strip == 1 ? &r->front : &r->pass, box)) continue;
            }
            fx_front_target(f, o->bw, o->bh);
            glBindFramebuffer(GL_FRAMEBUFFER, f->fbo);
            glViewport(0, 0, o->bw, o->bh);
            glDisable(GL_BLEND);
            fx_clear_box(box[0], box[1], box[2] - box[0], box[3] - box[1], strip >= 2);
            if (part) part(o->fx_state, &in);
            glDisable(GL_SCISSOR_TEST);
            glBindFramebuffer(GL_READ_FRAMEBUFFER, f->fbo);
            glBindFramebuffer(GL_DRAW_FRAMEBUFFER, fx_strip_fbo);
            glBlitFramebuffer(box[0], box[1], box[2], box[3], box[0], strip * o->bh + box[1], box[2], strip * o->bh + box[3],
                              GL_COLOR_BUFFER_BIT, GL_NEAREST);
            glBindFramebuffer(GL_FRAMEBUFFER, fx_strip_fbo);
        }
        if (extra && E->direct_strips) r->extra_known = E->extra_footprint(o->fx_state, &in, &r->front, &r->pass);
        for (int part = 0; f && part < 2; part++) {
            int box[4] = {0, 0, o->bw, o->bh};
            if (r->extra_known && !fx_footprint_bounds(o, part ? &r->pass : &r->front, box)) box[2] = 0;
            memcpy(f->used[0][part], box, sizeof box);
        }
    }
    fx_pass_write();
    o->fx_t = t;
    if (o->pending) {
        o->lx = o->px;
        o->ly = o->py;
        o->has_last = true;
        o->pending = false;
    }
    return true;
}

static void fx_swap_rect(const struct output *o, EGLint *rects, int *n, const int rect[4], int strip) {
    int x = rect[0], y = rect[1], w = rect[2], h = rect[3];
    if (x < 0) { w += x; x = 0; }
    if (y < 0) { h += y; y = 0; }
    if (x + w > o->bw) w = o->bw - x;
    if (y + h > o->bh) h = o->bh - y;
    if (w <= 0 || h <= 0) return;
    EGLint *out = rects + 4 * (*n)++;
    out[0] = x;
    out[1] = (strip + 1) * o->bh - (y + h);  // EGL starts at the bottom, with the visible strip first.
    out[2] = w;
    out[3] = h;
}

static void fx_swap_part(const struct output *o, EGLint *rects, int *n, const struct fx_footprint *part, int strip) {
    if (part->full) {
        fx_swap_rect(o, rects, n, (int[4]){0, 0, o->bw, o->bh}, strip);
        return;
    }
    for (int i = 0; i < part->nrects; i++)
        fx_swap_rect(o, rects, n, part->rects[i], strip);
}

// Every damage rectangle costs the compositor a clipped redraw of the whole scene under it, and many small ones
// cost far more than a few boxes around them. Join the pair that grows least until `max` boxes are left.
static inline long fx_join_growth(const EGLint *a, const EGLint *b) {
    const long x0 = a[0] < b[0] ? a[0] : b[0], x1 = a[0] + a[2] > b[0] + b[2] ? a[0] + a[2] : b[0] + b[2];
    const long y0 = a[1] < b[1] ? a[1] : b[1], y1 = a[1] + a[3] > b[1] + b[3] ? a[1] + a[3] : b[1] + b[3];
    return (x1 - x0) * (y1 - y0) - (long)a[2] * a[3] - (long)b[2] * b[3];
}

static int fx_join_rects(EGLint *q, int n, int max) {
    enum { CAP = DAMAGE_MAX_RECTS > 2 * FX_MAX_RECTS ? DAMAGE_MAX_RECTS : 2 * FX_MAX_RECTS };
    int mate[CAP];   // the later box each one grows least with
    long grow[CAP];
    if (n > CAP) return n;
    for (int i = 0; i < n; i++) mate[i] = -1;
    while (n > 1) {
        int a = -1;
        for (int i = 0; i < n - 1; i++) {
            if (mate[i] < 0) {
                for (int j = i + 1; j < n; j++) {
                    const long g = fx_join_growth(q + 4 * i, q + 4 * j);
                    if (mate[i] < 0 || g < grow[i]) { mate[i] = j; grow[i] = g; }
                }
            }
            if (a < 0 || grow[i] < grow[a]) a = i;
        }
        if (n <= max && grow[a] > 0) break;
        const int b = mate[a];
        EGLint *r = q + 4 * a, *s = q + 4 * b;
        const EGLint x1 = r[0] + r[2] > s[0] + s[2] ? r[0] + r[2] : s[0] + s[2];
        const EGLint y1 = r[1] + r[3] > s[1] + s[3] ? r[1] + r[3] : s[1] + s[3];
        if (s[0] < r[0]) r[0] = s[0];
        if (s[1] < r[1]) r[1] = s[1];
        r[2] = x1 - r[0];
        r[3] = y1 - r[1];
        n--;
        if (b != n) memcpy(s, q + 4 * n, 4 * sizeof *q);
        mate[a] = mate[b] = -1;
        for (int i = 0; i < n; i++) {
            if (mate[i] == a || mate[i] == b || mate[i] == n) mate[i] = -1;
            for (int k = 0; k < 2 && mate[i] >= 0; k++) {  // a grew and b holds another box: either may be nearer now
                const int c = k ? b : a;
                if (c <= i || c >= n) continue;
                const long g = fx_join_growth(q + 4 * i, q + 4 * c);
                if (g < grow[i]) { mate[i] = c; grow[i] = g; }
            }
        }
    }
    return n;
}

// The frame being drawn is the last one now.
static void fx_front_presented(struct fx_front *f) {
    memmove(f->used[1], f->used[0], FX_AGES * sizeof f->used[0]);
    memset(f->used[0], 0, sizeof f->used[0]);
    if (f->nused < FX_AGES) f->nused++;
}

static void fx_present(struct output *o, struct fx_front *f, const struct fx_result *r, bool force_full) {
    bool ok = false;
    if (!force_full && !r->full && cfg.damage && swap_with_damage && !dbg_full_damage) {
        EGLint rects[(7 * FX_MAX_RECTS + 1) * 4];  // frame, old and new for each extra strip, report marker
        int n = 0;
        for (int i = 0; i < r->nrects && i < FX_MAX_RECTS; i++)
            fx_swap_rect(o, rects, &n, r->rects + 4 * i, 0);
        n = fx_join_rects(rects, n, FX_JOIN);
        if (f && f->on >= 2 && f->extra_known && r->extra_known) {
            const int visible = n;
            for (int strip = 1; strip < f->on; strip++) {
                fx_swap_part(o, rects, &n, strip == 1 ? &f->front : &f->pass, strip);
                fx_swap_part(o, rects, &n, strip == 1 ? &r->front : &r->pass, strip);
                // Outline uses a nonempty front report to distinguish known footprints
                // from legacy commits. Put a missing marker inside damage we already
                // owe, so the top-left corner never wakes up just for bookkeeping.
                if (strip == 1 && n == visible) {
                    int x = visible ? rects[0] : 0;
                    int y = visible ? o->bh - rects[1] - rects[3] : 0;
                    fx_swap_rect(o, rects, &n, (int[4]){x, y, 1, 1}, 1);
                }
            }
        }
        if (n == 0) {
            EGLint one[4] = {0, 0, 1, 1};
            ok = swap_with_damage(egl_display, o->egl_surface, one, 1);
        } else
            ok = swap_with_damage(egl_display, o->egl_surface, rects, n);
    }
    if (!ok) ok = eglSwapBuffers(egl_display, o->egl_surface);
    if (f) {
        if (ok) fx_front_presented(f);
        else f->nused = 0;
        f->extra_known = ok && r->extra_known;
        if (f->extra_known) {
            f->front = r->front;
            f->pass = r->pass;
        }
    }
    double frac = 1.0;  // --bench's damage summary: the reported share of the surface
    if (!force_full && !r->full) {
        double a = 0;
        for (int i = 0; i < r->nrects; i++) a += (double)r->rects[4 * i + 2] * r->rects[4 * i + 3];
        frac = fmin(1.0, a / ((double)o->bw * o->bh));
    }
    dstat.frames++;
    dstat.sum += frac;
    if (o->pending || o->fx_t - o->last_motion < 0.1) { dstat.moving_frames++; dstat.moving_sum += frac; }
    else { dstat.fade_frames++; dstat.fade_sum += frac; }
    if (force_full || r->full) dstat.full++;
}

static void fx_render_output(struct output *o, double t) {
    if (!ensure_egl(o)) return;
    if (!eglMakeCurrent(egl_display, o->egl_surface, o->egl_surface, egl_context)) return;
    int bw, bh;
    fx_buffer_size(o, &bw, &bh);
    bool resized = false;
    struct fx_front *f = fx_front_for(o);
    int front = f && o->viewport ? fx_front_wanted() : 1;
    // A new surface: single height, no source rectangle yet. Its window can get the address of the one before it, so the
    // frame count says it too: without this the parts in front and the lens were missing after a rest.
    if (f && (f->window != (void *)o->egl_window || o->frame_no == 0)) {
        f->window = (void *)o->egl_window;
        f->on = 1;
        f->want = 1;
    }
    if (bw != o->bw || bh != o->bh) {  // the monitor's scale changed
        fx_release(o);
        o->bw = bw;
        o->bh = bh;
        resized = true;
        if (f) f->want = -1;
    }
    glBindFramebuffer(GL_FRAMEBUFFER, 0);
    if (resized || (f && f->want != front)) {
        // EGL applies a resize when it next takes a buffer, which may be this frame or the one after. The source
        // rectangle must match the buffer of the same commit (a source outside the buffer is a protocol error),
        // so: ask for the size, touch the framebuffer so a buffer is taken, then go by the size it really has.
        wl_egl_window_resize(o->egl_window, bw, front * bh, 0, 0);
        if (f) f->want = front;
        resized = true;
    }
    if (f && (resized || f->on != front)) {
        glClearColor(0, 0, 0, 0);
        glClear(GL_COLOR_BUFFER_BIT);
        EGLint have = bh;
        eglQuerySurface(egl_display, o->egl_surface, EGL_HEIGHT, &have);
        int is = o->viewport && bh > 0 && have % bh == 0 && have / bh >= 1 && have / bh <= 4 ? have / bh : 1;
        if (is != f->on || resized) {
            // the frame is the lowest strip of the window: the LAST rows of the buffer
            if (is > 1) wp_viewport_set_source(o->viewport, 0, wl_fixed_from_int((is - 1) * bh), wl_fixed_from_int(bw), wl_fixed_from_int(bh));
            else if (o->viewport)
                wp_viewport_set_source(o->viewport, wl_fixed_from_int(-1), wl_fixed_from_int(-1), wl_fixed_from_int(-1), wl_fixed_from_int(-1));
            f->on = is;
            resized = true;
        }
    }
    if (f) {
        static int known = -1;  // EGL tells how old a buffer's content is
        if (known < 0) {
            const char *ext = eglQueryString(egl_display, EGL_EXTENSIONS);
            known = ext && strstr(ext, "EGL_EXT_buffer_age");
        }
        EGLint age = 0;
        if (resized || f->frame_no != o->frame_no) f->nused = 0;
        if (f->on >= 2 && f->nused && known) eglQuerySurface(egl_display, o->egl_surface, EGL_BUFFER_AGE_EXT, &age);
        f->age = age;
    }
    struct fx_result r;
    fx_front_now = f;
    bool started = fx_step(o, t, &r);
    fx_front_now = NULL;
    double still = t - o->last_motion;
    const struct fx_effect *E = fx_cur;
    if (!started) {  // e.g. its data file is missing: the plasma takes over until the next reload
        fprintf(stderr, "cursor-fluid: effect '%s' could not start; drawing the plasma until the next reload\n", E->name);
        destroy_surface(o);
        fx_cur = NULL;
        fx_prev = NULL;
        o->active = false;
        o->has_last = false;
        o->cur_fps = cfg.fps;
        return;
    }
    if (r.settled || still > cfg.idle_seconds + E->tail_grace) {
        destroy_surface(o);
        o->active = false;
        o->has_last = false;
        o->cur_fps = cfg.fps;
        return;
    }
    if (!r.unchanged) {
        struct wl_callback *cb = wl_surface_frame(o->surface);
        wl_callback_add_listener(cb, &frame_listener, o);
        o->frame_cb = cb;
        o->frame_pending = true;
        fx_present(o, f, &r, resized || o->frame_no == 0);
        o->frame_no++;
        if (f) f->frame_no = o->frame_no;
        bench_frames++;
    }
    int top = top_fps(o);
    o->cur_fps = r.fps > 0 && r.fps < top ? r.fps : top;
    static double last_log = 0;
    if (getenv("CF_DEBUG") && t - last_log > 0.25) {
        last_log = t;
        fprintf(stderr, "[%s] effect %s still %5.2fs fps %2d buffer %dx%d%s%s\n", o->name, E->name, still, o->cur_fps, o->bw,
                o->bh, o->covered ? " (covered)" : "", r.unchanged ? " (unchanged)" : "");
    }
}
