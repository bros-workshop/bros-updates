/* plyshot — run a Plymouth theme through the *installed* Plymouth splash engine (libply-splash-core +
 * /usr/lib/plymouth/<module>.so) with an in-process headless renderer, drive it with a timeline of boot events
 * and dump frames. No devices are opened: the only renderer is the one compiled into this program (libply's
 * dlopen of "renderers/x11.so" is interposed and answered with this executable).
 *
 * usage: plyshot THEME.plymouth OUTDIR [options] [EVENT...]
 *   -s WxH        head size (default 1920x1080)
 *   -m MODE       boot|shutdown|reboot|updates|system-upgrade|firmware-upgrade (default boot)
 *   -f FPS        capture rate (default 25)
 *   -t SECONDS    run time (default 8)
 *   -r ROTATION   unused
 * events: "T:password:PROMPT:N"  "T:question:PROMPT:ENTRY"  "T:normal"  "T:message:TEXT"  "T:hide-message:TEXT"
 *         "T:status:TEXT"  "T:update:PERCENT"  "T:root-mounted"  "T:progress:FRACTION"  "T:quit"  "T:quit-retain"
 * output: OUTDIR/frames.rgba (BGRA little-endian ARGB32 frames, W*H*4 each), OUTDIR/frames.txt (index time),
 *         OUTDIR/stats.txt (frame timing: refresh CPU cost).
 * MIT license (HyprBro).
 */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/resource.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

#include <ply-buffer.h>
#include <ply-event-loop.h>
#include <ply-list.h>
#include <ply-logger.h>
#include <ply-progress.h>
#include <ply-rectangle.h>
#include <ply-region.h>
#include <ply-utils.h>
#include <ply-boot-splash.h>
#include <ply-pixel-buffer.h>
#include <ply-pixel-display.h>
#include <ply-renderer.h>
#include <ply-renderer-plugin.h>

/* ---------------------------------------------------------------- dlopen interposition */
void *dlopen(const char *file, int mode)
{
    static void *(*real_dlopen)(const char *, int);
    if (!real_dlopen) real_dlopen = (void *(*)(const char *, int))dlsym(RTLD_NEXT, "dlopen");
    /* the initramfs only carries label-freetype.so: render text the same way here */
    if (file && strstr(file, "label-pango.so") && !getenv("PLYSHOT_PANGO")) return NULL;
    if (file && strstr(file, "/renderers/")) {
        if (!strstr(file, "/renderers/x11.so")) return NULL; /* never load a real device renderer */
        return real_dlopen(NULL, mode);
    }
    return real_dlopen(file, mode);
}

/* ---------------------------------------------------------------- headless renderer backend */
struct _ply_renderer_head { ply_pixel_buffer_t *pixel_buffer; ply_rectangle_t area; };
struct _ply_renderer_input_source { int dummy; };
struct _ply_renderer_backend {
    ply_renderer_head_t head;
    ply_list_t *heads;
    ply_renderer_input_source_t input;
    unsigned long flushes;
};

static unsigned long g_w = 1920, g_h = 1080;
static ply_renderer_backend_t *g_backend;

static ply_renderer_backend_t *create_backend(const char *d, ply_terminal_t *t, ply_terminal_t *l)
{
    (void)d; (void)t; (void)l;
    ply_renderer_backend_t *b = calloc(1, sizeof *b);
    b->heads = ply_list_new();
    g_backend = b;
    return b;
}
static void destroy_backend(ply_renderer_backend_t *b) { ply_list_free(b->heads); free(b); }
static bool open_device(ply_renderer_backend_t *b) { (void)b; return true; }
static void close_device(ply_renderer_backend_t *b) { (void)b; }
static bool query_device(ply_renderer_backend_t *b, bool force)
{
    (void)force;
    if (ply_list_get_length(b->heads) == 0) {
        b->head.area.x = 0; b->head.area.y = 0;
        b->head.area.width = g_w; b->head.area.height = g_h;
        b->head.pixel_buffer = ply_pixel_buffer_new(g_w, g_h);
        ply_pixel_buffer_fill_with_color(b->head.pixel_buffer, NULL, 0, 0, 0, 1.0);
        ply_list_append_data(b->heads, &b->head);
    }
    return true;
}
static bool map_to_device(ply_renderer_backend_t *b) { (void)b; return true; }
static void unmap_from_device(ply_renderer_backend_t *b) { (void)b; }
static void activate(ply_renderer_backend_t *b) { (void)b; }
static void deactivate(ply_renderer_backend_t *b) { (void)b; }
static void flush_head(ply_renderer_backend_t *b, ply_renderer_head_t *h)
{
    ply_region_t *r = ply_pixel_buffer_get_updated_areas(h->pixel_buffer);
    ply_region_clear(r);
    b->flushes++;
}
static ply_list_t *get_heads(ply_renderer_backend_t *b) { return b->heads; }
static ply_pixel_buffer_t *get_buffer_for_head(ply_renderer_backend_t *b, ply_renderer_head_t *h)
{ (void)b; return h->pixel_buffer; }
static ply_renderer_input_source_t *get_input_source(ply_renderer_backend_t *b) { return &b->input; }
static bool open_input_source(ply_renderer_backend_t *b, ply_renderer_input_source_t *s) { (void)b; (void)s; return true; }
static void set_handler_for_input_source(ply_renderer_backend_t *b, ply_renderer_input_source_t *s,
                                         ply_renderer_input_source_handler_t h, void *u)
{ (void)b; (void)s; (void)h; (void)u; }
static void close_input_source(ply_renderer_backend_t *b, ply_renderer_input_source_t *s) { (void)b; (void)s; }
static const char *get_device_name(ply_renderer_backend_t *b) { (void)b; return "plyshot"; }
static bool get_capslock_state(ply_renderer_backend_t *b) { (void)b; return false; }
static const char *get_keymap(ply_renderer_backend_t *b) { (void)b; return "us"; }

__attribute__((visibility("default"))) ply_renderer_plugin_interface_t *ply_renderer_backend_get_interface(void)
{
    static ply_renderer_plugin_interface_t i = {
        .create_backend = create_backend, .destroy_backend = destroy_backend,
        .open_device = open_device, .close_device = close_device, .query_device = query_device,
        .map_to_device = map_to_device, .unmap_from_device = unmap_from_device,
        .activate = activate, .deactivate = deactivate, .flush_head = flush_head,
        .get_heads = get_heads, .get_buffer_for_head = get_buffer_for_head,
        .get_input_source = get_input_source, .open_input_source = open_input_source,
        .set_handler_for_input_source = set_handler_for_input_source,
        .close_input_source = close_input_source, .get_device_name = get_device_name,
        .get_capslock_state = get_capslock_state, .get_keymap = get_keymap,
    };
    return &i;
}

/* ---------------------------------------------------------------- driver */
typedef struct { double t; char *kind, *a, *b; } event_t;

static ply_event_loop_t *loop;
static ply_boot_splash_t *splash;
static ply_progress_t *progress;
static FILE *frames, *index_f;
static double t0, run_time = 8.0, fps = 25.0;
static unsigned long nframes;
static ply_renderer_head_t *g_head;

static double now(void) { struct timespec ts; clock_gettime(CLOCK_MONOTONIC, &ts); return ts.tv_sec + ts.tv_nsec / 1e9; }

static void capture(void *u, ply_event_loop_t *l)
{
    (void)u;
    uint32_t *px = ply_pixel_buffer_get_argb32_data(g_head->pixel_buffer);
    fwrite(px, 4, g_w * g_h, frames);
    fprintf(index_f, "%lu %.3f\n", nframes, now() - t0);
    nframes++;
    double next = t0 + nframes / fps;
    double d = next - now();
    if (d < 0.001) d = 0.001;
    if (now() - t0 < run_time) ply_event_loop_watch_for_timeout(l, d, capture, NULL);
    else ply_event_loop_exit(l, 0);
}

static void fire(void *u, ply_event_loop_t *l)
{
    (void)l;
    event_t *e = u;
    fprintf(stderr, "plyshot: %.2f %s %s %s\n", now() - t0, e->kind, e->a ? e->a : "", e->b ? e->b : "");
    if (!splash) return;
    if (!strcmp(e->kind, "password")) ply_boot_splash_display_password(splash, e->a, e->b ? atoi(e->b) : 0);
    else if (!strcmp(e->kind, "question")) ply_boot_splash_display_question(splash, e->a, e->b ? e->b : "");
    else if (!strcmp(e->kind, "normal")) ply_boot_splash_display_normal(splash);
    else if (!strcmp(e->kind, "message")) ply_boot_splash_display_message(splash, e->a);
    else if (!strcmp(e->kind, "hide-message")) ply_boot_splash_hide_message(splash, e->a);
    else if (!strcmp(e->kind, "status")) ply_boot_splash_update_status(splash, e->a);
    else if (!strcmp(e->kind, "update")) ply_boot_splash_system_update(splash, atoi(e->a));
    else if (!strcmp(e->kind, "root-mounted")) ply_boot_splash_root_mounted(splash);
    else if (!strcmp(e->kind, "progress")) ply_progress_set_percentage(progress, atof(e->a));
    else if (!strcmp(e->kind, "quit")) ply_boot_splash_hide(splash);
    else if (!strcmp(e->kind, "quit-retain")) {
        /* plymouthd with --retain-splash: the splash is freed without being hidden; the buffer keeps
         * the last drawn frame */
        /* emulate by ending the run right after this frame (the screen keeps showing it) */
        run_time = now() - t0;
    }
    else fprintf(stderr, "plyshot: unknown event %s\n", e->kind);
}

static ply_boot_splash_mode_t parse_mode(const char *m)
{
    if (!strcmp(m, "shutdown")) return PLY_BOOT_SPLASH_MODE_SHUTDOWN;
    if (!strcmp(m, "reboot")) return PLY_BOOT_SPLASH_MODE_REBOOT;
    if (!strcmp(m, "updates")) return PLY_BOOT_SPLASH_MODE_UPDATES;
    if (!strcmp(m, "system-upgrade")) return PLY_BOOT_SPLASH_MODE_SYSTEM_UPGRADE;
    if (!strcmp(m, "firmware-upgrade")) return PLY_BOOT_SPLASH_MODE_FIRMWARE_UPGRADE;
    return PLY_BOOT_SPLASH_MODE_BOOT_UP;
}

int main(int argc, char **argv)
{
    const char *mode = "boot";
    int opt;
    while ((opt = getopt(argc, argv, "s:m:f:t:v")) != -1) {
        switch (opt) {
        case 's': sscanf(optarg, "%lux%lu", &g_w, &g_h); break;
        case 'm': mode = optarg; break;
        case 'f': fps = atof(optarg); break;
        case 't': run_time = atof(optarg); break;
        case 'v': ply_logger_toggle_tracing(ply_logger_get_error_default()); break;
        default: return 64;
        }
    }
    if (argc - optind < 2) { fprintf(stderr, "usage: plyshot THEME.plymouth OUTDIR [-s WxH] [-m MODE] [-f FPS] [-t S] [EVENT...]\n"); return 64; }
    const char *theme = argv[optind], *outdir = argv[optind + 1];
    mkdir(outdir, 0755);
    char path[4096];
    snprintf(path, sizeof path, "%s/frames.rgba", outdir); frames = fopen(path, "wb");
    snprintf(path, sizeof path, "%s/frames.txt", outdir); index_f = fopen(path, "w");
    if (!frames || !index_f) { perror("plyshot: output"); return 1; }

    loop = ply_event_loop_get_default();
    ply_renderer_t *renderer = ply_renderer_new(PLY_RENDERER_TYPE_X11, NULL, NULL, NULL);
    if (!ply_renderer_open(renderer, true)) { fprintf(stderr, "plyshot: renderer open failed\n"); return 1; }
    ply_list_t *heads = ply_renderer_get_heads(renderer);
    g_head = ply_list_node_get_data(ply_list_get_first_node(heads));
    ply_pixel_display_t *display = ply_pixel_display_new(renderer, g_head);

    ply_buffer_t *boot_buffer = ply_buffer_new();
    splash = ply_boot_splash_new(theme, "/usr/lib/plymouth/", boot_buffer);
    if (!ply_boot_splash_load(splash)) { fprintf(stderr, "plyshot: splash load failed (%s)\n", theme); return 2; }
    ply_boot_splash_attach_to_event_loop(splash, loop);
    progress = ply_progress_new();
    ply_boot_splash_attach_progress(splash, progress);
    ply_boot_splash_add_pixel_display(splash, display);

    t0 = now();
    if (!ply_boot_splash_show(splash, parse_mode(mode))) { fprintf(stderr, "plyshot: show failed\n"); return 3; }

    for (int i = optind + 2; i < argc; i++) {
        event_t *e = calloc(1, sizeof *e);
        char *s = strdup(argv[i]);
        char *tok = strsep(&s, ":"); e->t = atof(tok);
        e->kind = strsep(&s, ":");
        if (!strcmp(e->kind, "password") || !strcmp(e->kind, "question")) {
            /* PROMPT may contain ':'; the last field is the bullet count / entry text */
            char *last = s ? strrchr(s, ':') : NULL;
            if (last) { *last = 0; e->a = s; e->b = last + 1; } else { e->a = s; e->b = NULL; }
        } else {
            e->a = s;  /* everything after KIND (may contain ':') */
            e->b = NULL;
        }
        if (!e->kind) continue;
        ply_event_loop_watch_for_timeout(loop, e->t > 0 ? e->t : 0.001, fire, e);
    }
    ply_event_loop_watch_for_timeout(loop, 0.001, capture, NULL);
    ply_event_loop_run(loop);
    fflush(frames); fclose(frames); fclose(index_f);
    struct rusage ru; getrusage(RUSAGE_SELF, &ru);
    fprintf(stderr, "plyshot: %lu frames captured, %lu flushes in %.2f s, cpu %.2f user %.2f sys (includes capture), maxrss %ld KB\n",
            nframes, g_backend ? g_backend->flushes : 0, now() - t0,
            ru.ru_utime.tv_sec + ru.ru_utime.tv_usec / 1e6, ru.ru_stime.tv_sec + ru.ru_stime.tv_usec / 1e6, ru.ru_maxrss);
    _exit(0); /* skip teardown: the splash plugin may want a terminal on unload */
}
