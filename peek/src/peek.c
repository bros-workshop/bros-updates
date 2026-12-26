// peek.c - hyprbro-peek: Space on a file, and it stands there. Starts, shows, ends; nothing of it waits in the background.
//
//   hyprbro-peek FILE...              arrows go through the list (--at N starts further in)
//   hyprbro-peek --files PID          a file list drives it over standard input (Dolphin's plugin, dolphin/peekplugin.cpp)
//   hyprbro-peek --render DIR ...     the same drawn into pictures, for looking at it without a desktop
//
// The words on that line: fields end with a zero byte, a message with one more.
//   in   show INDEX COUNT X,Y,W,H PATH NEXT BEFORE     - for what there isn't; the rectangle is the icon's, inside the window
//        close
//   out  key left|right|up|down|home|end               one line each; it answers with "show"
//        open
// SPDX-License-Identifier: MIT
#include "peek.h"

#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <json-c/json.h>
#include <linux/input-event-codes.h>
#include <math.h>
#include <poll.h>
#include <pthread.h>
#include <signal.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <unistd.h>
#include <xkbcommon/xkbcommon-keysyms.h>

static struct bro_deck deck;
static struct room room;
static int room_lw, room_lh;               // the screen it was measured for
static struct view *cur, *ahead, *behind, *leaving;
static char *want_next, *want_before;      // the neighbors, as told
static char **list;                        // our own list, when nobody drives us
static int nlist, at, count = 1;
static bool driven;                        // a file manager is on standard input
static int driver_pid;
static struct rect icon;                   // where the file lies on this screen, w 0 when unknown
static double win_x, win_y;                // that window's corner on this screen
static bool win_known;
static int events = -1;                    // Halfpipe's news, to notice a change of workspace

static double now, t_start, t_open = -1, t_close = -1, t_swap = -1, t_pic = -1;
static bool ending, want_open, dirty = true, bar_dirty, held_space;
static bool rendering;
static struct own glass[2], card_px, scrim_px;
static int glass_up = -1, side;            // side: which of the two picture sheets is the one in front
static struct rect panel, pic, from, seat;  // seat: the panel's place before a swap
static double glass_w, glass_h, glass_pw, glass_ph;
static int hot;
static const void *shown_pic;
static double since_go = -1;

// ------------------------------------------------------------------------------------------ Halfpipe
static int hypr(const char *name) {
    const char *run = getenv("XDG_RUNTIME_DIR"), *sig = getenv("HYPRLAND_INSTANCE_SIGNATURE");
    if (!run || !sig) return -1;
    struct sockaddr_un a = {.sun_family = AF_UNIX};
    if (snprintf(a.sun_path, sizeof a.sun_path, "%s/hypr/%s/%s", run, sig, name) >= (int)sizeof a.sun_path) return -1;
    int s = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0);
    struct timeval t = {.tv_usec = 80000};
    setsockopt(s, SOL_SOCKET, SO_RCVTIMEO, &t, sizeof t);
    setsockopt(s, SOL_SOCKET, SO_SNDTIMEO, &t, sizeof t);
    if (connect(s, (struct sockaddr *)&a, sizeof a) < 0) {
        close(s);
        return -1;
    }
    return s;
}
static struct json_object *hypr_ask(const char *what) {
    int s = hypr(".socket.sock");
    if (s < 0) return NULL;
    size_t n = 0, room_for = 1 << 16;
    char *b = malloc(room_for);
    if (b && write(s, what, strlen(what)) > 0)
        for (ssize_t r; (r = read(s, b + n, room_for - n - 1)) > 0;) {
            n += (size_t)r;
            if (room_for - n < 4096 && !(b = realloc(b, room_for *= 2))) break;
        }
    close(s);
    struct json_object *j = NULL;
    if (b) b[n] = 0, j = json_tokener_parse(b);
    free(b);
    return j;
}
static double num(struct json_object *o, const char *k) {
    struct json_object *v;
    return json_object_object_get_ex(o, k, &v) ? json_object_get_double(v) : 0;
}
// the screen it will come up on, before the compositor says so: the box can start on the right size at once
static void look_around(void) {
    struct json_object *m = hypr_ask("j/monitors"), *v;
    double mx = 0, my = 0;
    for (size_t i = 0; m && i < json_object_array_length(m); i++) {
        struct json_object *o = json_object_array_get_idx(m, i);
        if (!json_object_object_get_ex(o, "focused", &v) || !json_object_get_boolean(v)) continue;
        S.scale = num(o, "scale");
        if (!(S.scale > .4 && S.scale < 5)) S.scale = 1;
        double w = num(o, "width") / S.scale, h = num(o, "height") / S.scale;
        bool lying = (int)num(o, "transform") & 1;
        S.lw = (int)(lying ? h : w), S.lh = (int)(lying ? w : h);
        mx = num(o, "x"), my = num(o, "y");
    }
    json_object_put(m);
    if (!driven) return;
    struct json_object *w = hypr_ask("j/activewindow"), *p;
    if (w && (int)num(w, "pid") == driver_pid && json_object_object_get_ex(w, "at", &p) && json_object_array_length(p) == 2) {
        win_x = json_object_get_double(json_object_array_get_idx(p, 0)) - mx;
        win_y = json_object_get_double(json_object_array_get_idx(p, 1)) - my;
        win_known = true;
    }
    json_object_put(w);
}

// ------------------------------------------------------------------------------------------ sound: played here, read in the box
static struct { pthread_t t; atomic_bool on; int fd; bool live; } snd;
static void *play(void *x) {
    void *lib = dlopen("libpulse-simple.so.0", RTLD_NOW | RTLD_LOCAL);
    if (!lib) return NULL;
    struct spec { int format; uint32_t rate; uint8_t channels; } spec = {3, RATE, 2};      // PA_SAMPLE_S16LE
    struct attr { uint32_t max, target, pre, min, frag; } attr = {UINT32_MAX, RATE * 4 / 16, UINT32_MAX, UINT32_MAX, UINT32_MAX};
    void *(*open_it)(const char *, const char *, int, const char *, const char *, const void *, const void *, const void *, int *) =
        (void *(*)(const char *, const char *, int, const char *, const char *, const void *, const void *, const void *, int *))dlsym(lib, "pa_simple_new");
    int (*put)(void *, const void *, size_t, int *) = (int (*)(void *, const void *, size_t, int *))dlsym(lib, "pa_simple_write");
    void (*end)(void *) = (void (*)(void *))dlsym(lib, "pa_simple_free");
    int e = 0;
    void *p = open_it && put && end ? open_it(NULL, "Quick Peek", 1, NULL, "Quick Peek", &spec, NULL, &attr, &e) : NULL;
    char b[4096];
    size_t have = 0;
    while (p && snd.on) {
        struct pollfd f = {.fd = snd.fd, .events = POLLIN};
        if (poll(&f, 1, 60) <= 0) continue;
        ssize_t n = read(snd.fd, b + have, sizeof b - have);
        if (n <= 0) break;
        have += (size_t)n;
        size_t whole = have & ~(size_t)3;
        if (whole && put(p, b, whole, &e) < 0) break;
        memmove(b, b + whole, have - whole);
        have -= whole;
    }
    if (p) end(p);
    return NULL;
}
void view_sound(struct view *v, bool on) {
    if (v->sound == on) return;
    v->sound = on;
    if (!on) {
        view_say(v, P_SOUND, 0, 0, 0);
        snd.on = false;
        if (snd.live) pthread_join(snd.t, NULL);
        snd.live = false;
        if (v->sound_fd >= 0) {     // what was on its way would be old news next time
            char b[4096];
            fcntl(v->sound_fd, F_SETFL, O_NONBLOCK);
            while (read(v->sound_fd, b, sizeof b) > 0) {}
            fcntl(v->sound_fd, F_SETFL, 0);
        }
        return;
    }
    if (rendering || v->sound_fd < 0) return;
    snd.fd = v->sound_fd;
    snd.on = true;
    snd.live = pthread_create(&snd.t, NULL, play, NULL) == 0;
    view_say(v, P_SOUND, 1, 0, 0);
}

// ------------------------------------------------------------------------------------------ which files
static bool same(const char *a, const char *b) { return a && b && !strcmp(a, b); }
static void keep_word(char **to, const char *w) {
    char *n = w && *w == '/' ? strdup(w) : NULL;
    free(*to);
    *to = n;
}
static void drop(struct view **v) {
    if (*v) view_close(*v);
    *v = NULL;
}
static void quiet(struct view *v) {
    if (!v) return;
    view_sound(v, false);
    if (v->flags & F_PLAYS) view_say(v, P_PLAY, 0, 0, 0);
    v->on = false;
}
// Bring up a file: from the ones read ahead when it's there.
static void show(const char *path) {
    if (cur && same(cur->path, path)) return;
    drop(&leaving);
    struct view *old = cur, *hit = NULL;
    if (ahead && same(ahead->path, path)) hit = ahead, ahead = NULL;
    else if (behind && same(behind->path, path)) hit = behind, behind = NULL;
    cur = hit ? hit : view_open(path, &room, &deck);
    if (old) {
        quiet(old);
        leaving = old;
        since_go = now;
    }
    dirty = true;
}
// The neighbors, once the one being looked at is up. Files that play are cheap to have open: they wait on their first picture.
static void read_ahead(void) {
    if (ending || !cur || cur->state < V_SHARP || (t_swap >= 0 && now - t_swap < .2)) return;
    if (leaving && (t_swap < 0 || now - t_swap > .2)) {
        struct view *l = leaving;
        leaving = NULL;
        if (same(l->path, want_before) && !behind) behind = l;
        else if (same(l->path, want_next) && !ahead) ahead = l;
        else view_close(l);
    }
    if (ahead && !same(ahead->path, want_next)) drop(&ahead);
    if (behind && !same(behind->path, want_before)) drop(&behind);
    if (!ahead && want_next && !same(want_next, cur->path)) ahead = view_open(want_next, &room, &deck);
}
static const char *icons;                  // --render: where each file lies, "x,y,w,h;..."
static void own_at(int i) {
    if (i < 0 || i >= nlist) return;
    at = i, count = nlist;
    const char *p = icons;
    for (int k = 0; p && k < i; k++) p = strchr(p, ';') ? strchr(p, ';') + 1 : NULL;
    if (p) sscanf(p, "%lf,%lf,%lf,%lf", &icon.x, &icon.y, &icon.w, &icon.h);
    keep_word(&want_next, i + 1 < nlist ? list[i + 1] : NULL);
    keep_word(&want_before, i ? list[i - 1] : NULL);
    show(list[i]);
}
static void tell(const char *what) {
    if (write(STDIN_FILENO, what, strlen(what)) < 0) {}
}
static void go(const char *where) {
    if (driven) {
        char s[24];
        snprintf(s, sizeof s, "key %s\n", where);
        tell(s);
    } else if (!strcmp(where, "right") || !strcmp(where, "down")) own_at(at + 1);
    else if (!strcmp(where, "left") || !strcmp(where, "up")) own_at(at - 1);
    else own_at(!strcmp(where, "home") ? 0 : nlist - 1);
}

static char inbox[1 << 16];
static size_t ninbox;
static void take(char **f, int n) {
    if (n >= 1 && !strcmp(f[0], "close")) ending = true;
    if (n < 7 || strcmp(f[0], "show")) return;
    at = atoi(f[1]), count = atoi(f[2]);
    double x, y, w, h;
    icon.w = 0;
    if (win_known && sscanf(f[3], "%lf,%lf,%lf,%lf", &x, &y, &w, &h) == 4 && w > 4 && h > 4) icon = (struct rect){win_x + x, win_y + y, w, h};
    keep_word(&want_next, f[5]);
    keep_word(&want_before, f[6]);
    if (f[4][0] == '/') show(f[4]);
}
static bool read_driver(void) {
    ssize_t n = read(STDIN_FILENO, inbox + ninbox, sizeof inbox - ninbox);
    if (n < 0 && (errno == EAGAIN || errno == EINTR)) return true;
    if (n <= 0) return false;
    ninbox += (size_t)n;
    for (size_t i = 1; i < ninbox; i++) {
        if (inbox[i] || inbox[i - 1]) continue;
        char *f[8];
        int k = 0;
        for (size_t p = 0; p < i && k < 8; p += strlen(inbox + p) + 1) f[k++] = inbox + p;
        take(f, k);
        memmove(inbox, inbox + i + 1, ninbox - i - 1);
        ninbox -= i + 1;
        i = 0;
    }
    return ninbox < sizeof inbox;
}

// ------------------------------------------------------------------------------------------ where things stand
static double ease(double t, double len) {      // quick away, soft in, a hair past and back
    if (t <= 0) return 0;
    double w = 6.4 / len, z = .8, d = w * sqrt(1 - z * z);
    return t > len * 1.6 ? 1 : 1 - exp(-z * w * t) * (cos(d * t) + z * w / d * sin(d * t));
}
static double part(double t, double len) { return fmin(fmax(t / len, 0), 1); }
static struct rect between(struct rect a, struct rect b, double k) {
    return (struct rect){a.x + (b.x - a.x) * k, a.y + (b.y - a.y) * k, fmax(1, a.w + (b.w - a.w) * k), fmax(1, a.h + (b.h - a.h) * k)};
}
static struct rect inside(struct rect outer, struct rect was, struct rect part_) {     // part_ of was, carried along to outer
    double kx = outer.w / was.w, ky = outer.h / was.h;
    return (struct rect){outer.x + (part_.x - was.x) * kx, outer.y + (part_.y - was.y) * ky, part_.w * kx, part_.h * ky};
}
static void measure(void) {
    room.scale = S.scale, room_lw = S.lw, room_lh = S.lh;
    room.w = (int)fmin(floor(S.lw * .90 - 2 * PAD) * S.scale, MAX_W);
    room.h = (int)fmin(floor(S.lh * .90 - PAD - BAR - METER) * S.scale, MAX_H);
}
// It came up on another screen than we took it for (Halfpipe was too busy to say, or it changed): read the file again, at that size.
static void fit_again(void) {
    if (abs(S.lw - room_lw) < 3 && abs(S.lh - room_lh) < 3 && fabs(S.scale - room.scale) < .01) return;
    measure();
    if (!cur) return;
    struct view *old = cur;
    drop(&ahead), drop(&behind), drop(&leaving);
    cur = view_open(old->path, &room, &deck);
    if (t_open < 0) view_close(old);
    else quiet(old), leaving = old, since_go = now;
    glass_up = -1, dirty = true;
}
static bool plays(void) { return cur->flags & F_PLAYS && cur->len > 0; }
static bool stands_in;                     // a small picture is up for the one that's coming
static void lay_out(void) {
    double w = CARD_W, h = CARD_H;
    if (cur->nw > 0) w = lround(cur->nw / S.scale), h = lround(cur->nh / S.scale);
    else if (stands_in) {
        // not told yet: as large as there's room for, or as it is when it was small to begin with
        double k = fmin((double)room.w / cur->small.w, (double)room.h / cur->small.h);
        if (cur->small_is_all) k = fmin(k, 1);
        w = lround(cur->small.w * k / S.scale), h = lround(cur->small.h * k / S.scale);
    }
    double pw = fmax(w, NARROW) + 2 * PAD, ph = h + PAD + bar_height(plays());
    panel = (struct rect){floor((S.lw - pw) / 2), floor((S.lh - ph) / 2), pw, ph};
    pic = (struct rect){panel.x + floor((pw - w) / 2), panel.y + PAD, w, h};
}

static atomic_bool fonts_up;
static bool worded;                        // the glass has its words
static void *wake(void *x) {
    draw_wake(&(struct look){&deck, 1});
    atomic_store(&fonts_up, true);
    return NULL;
}
static void paint_bar(cairo_t *cr, bool only_bar) {
    worded = atomic_load(&fonts_up);
    char line[512], place[48] = "";
    view_line(cur, line, sizeof line);
    if (count > 1) snprintf(place, sizeof place, "%d of %d", at + 1, count);
    double t = cur->pos + (cur->playing ? (now - cur->pos_at) * 1000 : 0);
    struct bar b = {.name = cur->nw <= 0 && cur->slot < 0 && !stands_in ? "" : cur->title[0] ? cur->title : cur->name,      // the card has the name
         .facts = line, .place = place, .hot = hot, .plays = plays(), .sound = cur->sound, .words = worded,
        .has_sound = cur->flags & F_SOUND, .pos = cur->len > 0 ? fmin(fmax(t / cur->len, 0), 1) : 0};
    if (cur->flags & F_SCROLLS && cur->total > cur->seen && cur->seen > 0) b.thumb = (double)cur->top / cur->total, b.thumb_len = (double)cur->seen / cur->total;
    draw_glass(cr, &(struct look){&deck, S.scale}, glass_w, glass_h, glass_pw, glass_ph, &b, only_bar);
}
static cairo_t *canvas(uint8_t *px, int w, int h) {
    cairo_surface_t *s = cairo_image_surface_create_for_data(px, CAIRO_FORMAT_ARGB32, w, h, w * 4);
    cairo_t *cr = cairo_create(s);
    cairo_surface_destroy(s);
    return cr;
}
static bool glass_new;
static void paint_glass(void) {
    int w = (int)ceil((panel.w + 2 * HALO) * S.scale), h = (int)ceil((panel.h + 2 * HALO) * S.scale);
    glass_w = panel.w, glass_h = panel.h, glass_pw = pic.w, glass_ph = pic.h;
    int i = glass_up == 0 ? 1 : 0;
    if (!own_make(&glass[i], w, h)) return;
    cairo_t *cr = canvas(glass[i].px, w, h);
    paint_bar(cr, false);
    cairo_destroy(cr);
    glass_up = i;
    glass_new = true;
    bar_dirty = false;
}
static void paint_card(void) {
    int w = (int)lround(pic.w * S.scale), h = (int)lround(pic.h * S.scale);
    if (!own_make(&card_px, w, h)) return;
    cairo_t *cr = canvas(card_px.px, w, h);
    draw_card(cr, &(struct look){&deck, S.scale}, pic.w, pic.h, cur);
    cairo_surface_flush(cairo_get_target(cr));
    cairo_destroy(cr);
}
// where the closed peek is: the icon, or with none in sight a line across the middle, like the lock screen's
static struct rect shut_at(void) {
    if (icon.w > 0) return icon;
    return (struct rect){panel.x + panel.w * .08, panel.y + panel.h / 2 - 1, panel.w * .84, 2};
}

static const struct rect *bar_damage(void) {
    static struct rect r;
    double s = S.scale, y = (HALO + PAD + glass_ph) * s;
    r = (struct rect){HALO * s, floor(y), ceil(glass_w * s), ceil((glass_h - PAD - glass_ph) * s) + 1};
    if (cur->flags & F_SCROLLS) r = (struct rect){0, 0, ceil((glass_w + 2 * HALO) * s), ceil((glass_h + 2 * HALO) * s)};
    return &r;
}

// One picture of the whole thing at `now`. Returns true while something moves.
static bool compose(void) {
    if (!cur) return false;
    // ---- what's in front changed
    const void *pic_now = cur->slot >= 0 ? view_buffer(cur) : NULL;
    bool large = pic_now != NULL, stood = stands_in;
    stands_in = !large && view_small(cur) && (cur->nw > 0 || now - (since_go >= 0 ? since_go : t_start) > .05);
    if (stands_in) pic_now = cur->small.wb;
    if (stands_in != stood && t_open >= 0) dirty = true;
    bool have = pic_now != NULL, known = have || cur->nw > 0 || cur->state == V_CARD;
    if (t_open < 0) {
        // Wait a moment for the file to say its shape: better one move than two.
        if (!known && now - cur->born < .06 && !ending) return true;
        t_open = now;
    }
    bool swap = leaving && since_go >= 0;
    if (swap && !have && cur->state != V_CARD && now - since_go < .12) return true;       // the old one stays up until the new one is there
    struct rect was = panel;
    static int last_kind;
    static const struct view *last_cur;
    if (dirty) {
        lay_out();
        bool card = !have;
        if (panel.w != glass_w || panel.h != glass_h || pic.w != glass_pw || pic.h != glass_ph || glass_up < 0) paint_glass();
        else bar_dirty = true;
        if (card) {
            // a file whose size is known gets an empty seat until its picture lands; anything else, the card
            paint_card();
            pic_now = card_px.wb;
        }
        if (last_cur && (last_cur != cur || last_kind != card)) {
            side ^= 1;
            t_pic = now;
        }
        if (last_cur && (was.w != panel.w || was.h != panel.h)) seat = was, t_swap = now;
        else if (last_cur && last_cur != cur) seat = panel, t_swap = now;
        if (last_cur != cur || swap) since_go = -1;
        last_cur = cur, last_kind = card;
        dirty = false;
    } else if (!have) pic_now = card_px.wb;
    if (!worded && atomic_load(&fonts_up)) bar_dirty = true;
    if (bar_dirty && glass_up >= 0 && !glass[glass_up].busy) {
        cairo_t *cr = canvas(glass[glass_up].px, glass[glass_up].w, glass[glass_up].h);
        paint_bar(cr, true);
        cairo_surface_flush(cairo_get_target(cr));
        cairo_destroy(cr);
    } else if (bar_dirty) return true;
    // ---- where it is
    bool moving = false;
    struct rect p = panel;
    double a = 1, dim = 1;
    if (t_swap >= 0) {
        double t = now - t_swap;
        if (t < .30) moving = true;
        p = between(seat, panel, ease(t, .19));
    }
    double t = now - t_open;
    if (t < .42) {
        moving = true;
        if (icon.w > 0) p = between(from, p, ease(t, .24));
        else {
            // a line first, then the picture opens out of it
            double k = ease(t - .05, .20), x = ease(t, .10);
            p = (struct rect){p.x + p.w * .5 * (1 - x), p.y + p.h / 2 - fmax(1, p.h / 2 * k), fmax(1, p.w * x), fmax(2, p.h * k)};
        }
        a = part(t, icon.w > 0 ? .07 : .03);
        dim = part(t, .16);
    }
    if (ending) {
        if (t_close < 0) t_close = now, from = p;
        double u = part(now - t_close, .15), k = u * u * (3 - 2 * u);
        struct rect z = shut_at();
        if (icon.w > 0) p = between(from, z, k), a = 1 - part(u - .55, .45);
        else {
            double v = part(now - t_close, .09), q = part(now - t_close - .08, .07);
            v = v * v;
            p = (struct rect){from.x + from.w / 2 * q, from.y + from.h / 2 - fmax(1, from.h / 2 * (1 - v)), fmax(1, from.w * (1 - q)), fmax(2, from.h * (1 - v))};
            a = 1 - q * q;
        }
        dim = 1 - u;
        moving = true;
        if (u >= 1) return false;
    }
    // ---- and out it goes
    struct rect g = {panel.x - HALO, panel.y - HALO, glass[glass_up].w / S.scale, glass[glass_up].h / S.scale};
    sheet_put(&S.scrim, scrim_px.wb, 1, 1, (struct rect){0, 0, S.lw, S.lh}, dim, false, NULL);
    if (sheet_put(&S.glass, glass[glass_up].wb, glass[glass_up].w, glass[glass_up].h, inside(p, panel, g), a, glass_new || bar_dirty, glass_new ? NULL : bar_damage()))
        glass[glass_up].busy = true;
    glass_new = bar_dirty = false;
    double fade = t_pic >= 0 ? part(now - t_pic, .11) : 1;
    if (fade < 1) moving = true;
    int bw = large ? cur->w : have ? cur->small.w : card_px.w, bh = large ? cur->h : have ? cur->small.h : card_px.h;
    bool fresh = pic_now != shown_pic || cur->fresh;
    sheet_put(&S.pic[side], (void *)pic_now, bw, bh, inside(p, panel, pic), a * fade, fresh, NULL);
    shown_pic = pic_now;
    struct sheet *old = &S.pic[side ^ 1];
    if (old->up) {
        if (fade >= 1) sheet_off(old);
        else sheet_put(old, NULL, old->bw, old->bh, inside(p, panel, pic), a * (1 - fade), false, NULL);
    }
    cur->fresh = 0;
    if (!cur->on && large) {
        cur->on = true;
        view_say(cur, P_GO, 0, 0, 0);
        if (cur->flags & F_PLAYS && !(cur->flags & F_MUSIC)) view_say(cur, P_PLAY, 1, 0, 0);
    }
    if (rendering) S.frame_due = false;
    else wl_present();
    return moving;
}

// ------------------------------------------------------------------------------------------ hands
static bool in(struct rect r, double x, double y) { return x >= r.x && y >= r.y && x < r.x + r.w && y < r.y + r.h; }
static int under(double x, double y) {
    if (!cur || !in(panel, x, y)) return H_NONE;
    if (in(pic, x, y)) return H_PIC;
    x -= panel.x, y -= panel.y;
    if (in(bar_open(panel.w, panel.h), x, y)) return H_OPEN;
    if (cur->flags & F_SOUND && in(bar_sound(panel.w, panel.h), x, y)) return H_SOUND;
    if (plays() && in((struct rect){pic.x - panel.x, PAD + pic.h + 1, pic.w, 20}, x, y)) return H_METER;
    return H_GLASS;
}
static void sound_or_play(void) {
    if (!(cur->flags & F_PLAYS)) return;
    if (cur->flags & F_MUSIC) {
        bool on = !cur->playing;
        view_sound(cur, on);
        view_say(cur, P_PLAY, on, 0, 0);
        cur->playing = on, cur->pos_at = now;
    } else if (cur->flags & F_SOUND) view_sound(cur, !cur->sound);
    bar_dirty = true;
}
static void on_point(int what, double v) {
    if (!cur || ending) return;
    int h = what == 3 ? H_NONE : under(S.px, S.py);
    if (h != hot && !(what == 2)) {
        if (h == H_OPEN || hot == H_OPEN || h == H_SOUND || hot == H_SOUND || h == H_METER || hot == H_METER) bar_dirty = true;
        hot = h;
        wl_hand(h == H_OPEN || h == H_SOUND || h == H_METER || (h == H_PIC && cur->flags & F_SOUND));
    }
    if (what == 2 && cur->flags & F_SCROLLS) view_say(cur, P_SCROLL, (int)lround(v * 5 * S.scale), 0, 0);
    if (what != 1 || (int)v != BTN_LEFT) return;
    if (h == H_NONE) ending = true;
    else if (h == H_OPEN) want_open = ending = true;
    else if (h == H_SOUND || h == H_PIC) sound_or_play();
    else if (h == H_METER) view_say(cur, P_SEEK, (int)((S.px - pic.x) / pic.w * 10000), 0, 0);
}
static void on_key(uint32_t sym, uint32_t mods, int how) {
    if (how == K_UP) {
        // held down to glance: letting go closes it
        if (held_space && sym == XKB_KEY_space) {
            held_space = false;
            if (bro_now() - t_start > .45) ending = true;
        }
        return;
    }
    if (!cur || ending || mods & 8) return;
    bool again = how == K_AGAIN;
    int page = (int)(pic.h * .86 * S.scale);
    switch (sym) {
    case XKB_KEY_space: if (!again) ending = true; break;
    case XKB_KEY_Escape: ending = true; break;
    case XKB_KEY_Return: case XKB_KEY_KP_Enter: if (!again) want_open = ending = true; break;
    case XKB_KEY_Right: go("right"); break;
    case XKB_KEY_Left: go("left"); break;
    case XKB_KEY_Down: go("down"); break;
    case XKB_KEY_Up: go("up"); break;
    case XKB_KEY_Page_Down: view_say(cur, P_SCROLL, page, 0, 0); break;
    case XKB_KEY_Page_Up: view_say(cur, P_SCROLL, -page, 0, 0); break;
    case XKB_KEY_Home: if (cur->flags & F_SCROLLS) view_say(cur, P_JUMP, -1, 0, 0); else go("home"); break;
    case XKB_KEY_End: if (cur->flags & F_SCROLLS) view_say(cur, P_JUMP, 1, 0, 0); else go("end"); break;
    case XKB_KEY_m: case XKB_KEY_M: if (!again) sound_or_play(); break;
    }
}
static void on_held(uint32_t code) {
    if (code == KEY_SPACE) held_space = true;
}

static void open_it(void) {
    if (driven) {
        tell("open\n");
        return;
    }
    if (rendering || fork()) return;
    setsid();
    signal(SIGCHLD, SIG_DFL);
    int null = open("/dev/null", O_RDWR);
    for (int i = 0; i < 3; i++) dup2(null, i);
    execlp("xdg-open", "xdg-open", cur->path, (char *)NULL);
    _exit(1);
}

static bool listen_all(void) {
    struct view *v[] = {cur, ahead, behind, leaving};
    for (int i = 0; i < 4; i++) {
        if (!v[i]) continue;
        int w = v[i]->nw, h = v[i]->nh, st = v[i]->state;
        bool played = plays() && v[i] == cur;
        view_hear(v[i], now);
        if (v[i] != cur) continue;
        if (w != cur->nw || h != cur->nh || (st < V_CARD && cur->state == V_CARD) || played != plays()) dirty = true;
        if (cur->fresh) {
            bar_dirty = true;
            if (cur->slot < 0 || shown_pic == card_px.wb) dirty = true;      // the card has something new to say, or its picture is here
        }
    }
    return cur && (cur->fresh || dirty || bar_dirty);
}

static volatile sig_atomic_t told;
static void on_stop(int s) { told = 1; }

static bool begin(void) {
    pthread_t t;
    if (pthread_create(&t, NULL, wake, NULL)) atomic_store(&fonts_up, true);
    else pthread_detach(t);
    if (!own_make(&scrim_px, 1, 1)) return false;
    ((uint32_t *)(void *)scrim_px.px)[0] = 0x6b000000;      // under half, so Halfpipe leaves the desktop behind it sharp
    from = icon.w > 0 ? icon : (struct rect){0};
    return true;
}

static int live(void) {
    if (!wl_open()) {
        fprintf(stderr, "Quick Peek needs the desktop.\n");
        return 1;
    }
    S.key = on_key, S.point = on_point, S.held = on_held;
    if (!begin()) return 1;
    events = hypr(".socket2.sock");
    bool moving = true;
    double tick = 0;
    for (;;) {
        now = bro_now();
        if (told) ending = true;
        if (listen_all()) moving = true;
        if (plays() && cur->playing && now - tick > .1) tick = now, bar_dirty = true, moving = true;
        if (S.ready && !S.frame_due && (moving || dirty || bar_dirty || ending)) {
            fit_again();
            moving = compose();
            if (ending && !moving) break;
        }
        read_ahead();
        if (!wl_pump(false)) break;
        struct view *v[] = {cur, ahead, behind, leaving};
        struct pollfd f[7] = {{.fd = wl_file(), .events = POLLIN}, {.fd = driven ? STDIN_FILENO : -1, .events = POLLIN}, {.fd = events, .events = POLLIN}};
        for (int i = 0; i < 4; i++) f[3 + i] = (struct pollfd){.fd = v[i] ? v[i]->sock : -1, .events = POLLIN};
        double wait = 1;
        if (moving && !S.frame_due) wait = .008;
        if (cur && cur->playing) wait = fmin(wait, .1);
        if (cur && (cur->state == V_READING || leaving)) wait = fmin(wait, .1);
        double again = wl_again_in();
        if (again >= 0) wait = fmin(wait, again);
        bool idle = !moving && again < 0 && cur && cur->state >= V_SHARP && !cur->playing && !leaving && (!ahead || ahead->state >= V_SHARP);
        poll(f, 7, idle ? -1 : (int)(wait * 1000 + .999));
        now = bro_now();
        if (f[0].revents && !wl_pump(true)) break;
        if (f[1].revents && !read_driver()) ending = true, driven = false;      // its window closed
        if (f[2].revents) {
            char b[4096];
            ssize_t n = read(events, b, sizeof b - 1);
            if (n <= 0) close(events), events = -1;
            else {
                b[n] = 0;
                if (strstr(b, "workspace>>") || strstr(b, "activespecial>>")) ending = true;
            }
        }
        if (!f[0].revents) wl_again();      // on a busy PC the key may have been let go long ago: hear that first, or one tap skips a file
    }
    if (want_open && cur && !S.gone) open_it();
    wl_shut();
    return 0;
}

// ------------------------------------------------------------------------------------------ drawn into pictures, for looking at
static cairo_surface_t *wall, *wall_soft;
static void soften(cairo_surface_t *s, int r) {
    int w = cairo_image_surface_get_width(s), h = cairo_image_surface_get_height(s), st = cairo_image_surface_get_stride(s);
    uint8_t *p = cairo_image_surface_get_data(s), *t = malloc((size_t)MAX_W * 4);
    for (int pass = 0; pass < 6; pass++) {
        bool across = pass < 3;
        int len = across ? w : h, other = across ? h : w, step = across ? 4 : st;
        for (int o = 0; o < other; o++) {
            uint8_t *q = p + (across ? (size_t)o * st : (size_t)o * 4);
            for (int c = 0; c < 4; c++) {
                int sum = 0;
                for (int i = -r; i <= r; i++) sum += q[(size_t)(i < 0 ? 0 : i >= len ? len - 1 : i) * step + c];
                for (int i = 0; i < len; i++) {
                    t[i] = (uint8_t)(sum / (2 * r + 1));
                    sum += q[(size_t)(i + r + 1 >= len ? len - 1 : i + r + 1) * step + c] - q[(size_t)(i - r < 0 ? 0 : i - r) * step + c];
                }
                for (int i = 0; i < len; i++) q[(size_t)i * step + c] = t[i];
            }
        }
    }
    free(t);
    cairo_surface_mark_dirty(s);
}
static void lay(cairo_t *cr, const struct sheet *s, bool frosted) {
    if (!s->up || s->a <= 0) return;
    double k = S.scale, w = round(s->at.w * k), h = round(s->at.h * k), x = round(s->at.x * k), y = round(s->at.y * k);
    cairo_surface_t *im = cairo_image_surface_create_for_data((uint8_t *)s->up, frosted || s == &S.scrim ? CAIRO_FORMAT_ARGB32 : CAIRO_FORMAT_RGB24, s->bw, s->bh, s->bw * 4);
    if (frosted) {
        // what Halfpipe does behind glass thicker than half
        double mx = HALO * w / s->bw * k, my = HALO * h / s->bh * k;
        double cx = CUT * w / s->bw * k, cy = CUT * h / s->bh * k, X = x + w - mx, Y = y + h - my;
        cairo_save(cr);
        cairo_move_to(cr, x + mx + cx, y + my), cairo_line_to(cr, X, y + my), cairo_line_to(cr, X, Y - cy), cairo_line_to(cr, X - cx, Y);
        cairo_line_to(cr, x + mx, Y), cairo_line_to(cr, x + mx, y + my + cy);
        cairo_clip(cr);
        cairo_set_source_surface(cr, wall_soft, 0, 0);
        cairo_paint_with_alpha(cr, s->a);
        cairo_restore(cr);
    }
    cairo_save(cr);
    cairo_translate(cr, x, y);
    cairo_scale(cr, w / s->bw, h / s->bh);
    cairo_set_source_surface(cr, im, 0, 0);
    cairo_pattern_set_filter(cairo_get_source(cr), w == s->bw && h == s->bh ? CAIRO_FILTER_NEAREST : CAIRO_FILTER_BILINEAR);
    cairo_pattern_set_extend(cairo_get_source(cr), CAIRO_EXTEND_PAD);
    cairo_rectangle(cr, 0, 0, s->bw, s->bh);
    cairo_clip(cr);
    cairo_paint_with_alpha(cr, s->a);
    cairo_restore(cr);
    cairo_surface_destroy(im);
}
static void picture(const char *dir, int n) {
    int w = (int)lround(S.lw * S.scale), h = (int)lround(S.lh * S.scale);
    cairo_surface_t *s = cairo_image_surface_create(CAIRO_FORMAT_RGB24, w, h);
    cairo_t *cr = cairo_create(s);
    cairo_set_source_surface(cr, wall, 0, 0);
    cairo_paint(cr);
    if (!(ending && t_close >= 0 && now - t_close >= .15)) {
        lay(cr, &S.scrim, false);
        lay(cr, &S.glass, true);
        const struct sheet *front = &S.pic[side], *back = &S.pic[side ^ 1];
        lay(cr, back, false), lay(cr, front, false);
    }
    cairo_destroy(cr);
    if (!strcmp(dir, "-")) {
        // straight to ffmpeg: -f rawvideo -pix_fmt bgr0
        cairo_surface_flush(s);
        for (int y = 0; y < h; y++) fwrite(cairo_image_surface_get_data(s) + (size_t)y * (size_t)cairo_image_surface_get_stride(s), 4, (size_t)w, stdout);
    } else {
        char f[1200];
        snprintf(f, sizeof f, "%s/%04d.png", dir, n);
        cairo_surface_write_to_png(s, f);
    }
    cairo_surface_destroy(s);
}
static double worked(void) {           // ms of processor time so far
    struct timespec t;
    clock_gettime(CLOCK_THREAD_CPUTIME_ID, &t);
    return (double)t.tv_sec * 1000 + (double)t.tv_nsec / 1e6;
}
// --render DIR WxH SCALE BACKDROP.png X,Y,W,H;... SCRIPT FILE...   DIR "-": raw pictures on standard output. SCRIPT: words with commas:
// at:N (which file first), settle, shot, 0.4 (seconds filmed at 30 a second), clock, right, left, up, down, open, close, sound, scroll:N, hot, wall:BACKDROP.png
static bool behind_it(const char *png) {
    wall = cairo_image_surface_create_from_png(png);
    if (cairo_surface_status(wall)) return false;
    wall_soft = cairo_image_surface_create(CAIRO_FORMAT_RGB24, cairo_image_surface_get_width(wall), cairo_image_surface_get_height(wall));
    cairo_t *cr = cairo_create(wall_soft);
    cairo_set_source_surface(cr, wall, 0, 0);
    cairo_paint(cr);
    cairo_destroy(cr);
    cairo_surface_flush(wall_soft);
    soften(wall_soft, (int)(14 * S.scale));
    return true;
}
static int render(int argc, char **argv) {
    rendering = true;
    if (argc < 9) return 64;
    const char *dir = argv[2];
    int w, h;
    if (sscanf(argv[3], "%dx%d", &w, &h) != 2) return 64;
    S.scale = atof(argv[4]);
    S.lw = (int)(w / S.scale), S.lh = (int)(h / S.scale);
    S.ready = true;
    if (!behind_it(argv[5])) return 65;
    if (strchr(argv[6], ',')) {
        icons = argv[6];
        sscanf(icons, "%lf,%lf,%lf,%lf", &icon.x, &icon.y, &icon.w, &icon.h);
    }
    measure();
    list = argv + 8, nlist = argc - 8;
    now = t_start = bro_now();
    double work0 = worked(), slow = getenv("PEEK_SLOW") ? fmax(1, atof(getenv("PEEK_SLOW"))) : 1;
    if (!begin()) return 1;
    char *word = strtok(argv[7], ",");
    own_at(word && !strncmp(word, "at:", 3) ? atoi(word + 3) : 0);
    int n = 0;
    for (; word; word = strtok(NULL, ",")) {
        double secs = strncmp(word, "at:", 3) ? atof(word) : 0;
        if (!strncmp(word, "at:", 3)) continue;
        if (!strcmp(word, "settle") || !strcmp(word, "shot")) {
            double end = bro_now() + 12;
            while (bro_now() < end && !(cur->state >= V_SHARP && !cur->fresh && !dirty)) {
                usleep(3000);
                double keep = now;
                now = bro_now();
                listen_all();
                now = fmax(keep, now);
                compose();
            }
            if (!strcmp(word, "shot")) {
                for (int i = 0; i < 30; i++) usleep(10000), now = bro_now(), listen_all(), compose();
                picture(dir, n++);
            }
        } else if (!strcmp(word, "clock")) {
            // from the start of this program to something real, and to the sharp picture
            double real = 0, sharp = 0, work = 0;
            while (!sharp && (now = bro_now()) < t_start + 20) {
                listen_all();
                compose();
                if (!real && (stands_in || cur->slot >= 0 || cur->state == V_CARD)) {
                    real = bro_now() - t_start, work = worked() - work0;
                }
                if (cur->state >= V_SHARP) sharp = bro_now() - t_start;
                struct pollfd f = {.fd = cur->sock, .events = POLLIN};
                poll(&f, 1, 4);
            }
            printf("real %.0f ms (%.0f of its own work), sharp %.0f ms, %s %d x %d, %s\n", real * 1000, work, sharp * 1000,
                   cur->state == V_SHARP ? "picture" : cur->state == V_CARD ? "card" : "nothing", cur->nw, cur->nh, cur->why[0] ? cur->why : cur->facts);
            fflush(stdout);
        } else if (secs > 0) {
            double t0 = bro_now(), v0 = slow > 1 && t_open >= 0 ? now : t0;
            now = v0;
            if (n == 0 && t_open < 0) t_start = now;
            for (int i = 0; i < (int)(secs * 30 + .5); i++) {
                double due = t0 + i * slow / 30.0, real = bro_now();
                if (real < due) usleep((unsigned)((due - real) * 1e6));
                now = v0 + i / 30.0;
                listen_all();
                if (plays() && cur->playing) bar_dirty = true;
                if (!ending || t_close < 0 || now - t_close < .15) compose();
                read_ahead();
                picture(dir, n++);
            }
        } else if (!strcmp(word, "close")) ending = true;
        else if (!strncmp(word, "wall:", 5)) behind_it(word + 5);
        else if (!strcmp(word, "sound")) sound_or_play();
        else if (!strcmp(word, "hot")) hot = H_OPEN, bar_dirty = true;
        else if (!strncmp(word, "scroll:", 7)) view_say(cur, P_SCROLL, (int)(atoi(word + 7) * S.scale), 0, 0), usleep(150000);
        else go(word);
    }
    return 0;
}

int main(int argc, char **argv) {
    now = t_start = bro_now();
    bro_log_init("peek");
    signal(SIGPIPE, SIG_IGN);
    signal(SIGCHLD, SIG_IGN);      // the boxes are never waited for
    signal(SIGTERM, on_stop), signal(SIGINT, on_stop);
    if (argc < 2 || !strcmp(argv[1], "--help")) {
        fprintf(argc < 2 ? stderr : stdout, "Pick a file in Files and press Space, or say: bro peek at FILE\n");
        return argc < 2 ? 64 : 0;
    }
    bro_deck_load(&deck, NULL);
    if (!strcmp(argv[1], "--render")) return render(argc, argv);
    int first = 1;
    if (!strcmp(argv[1], "--files") && argc == 3) driven = true, driver_pid = atoi(argv[2]);
    else if (!strcmp(argv[1], "--at") && argc > 3) at = atoi(argv[2]), first = 3;
    look_around();
    if (S.lw > 0) measure();
    else S.lw = 1600, S.lh = 900, measure(), S.lw = S.lh = 0;
    if (driven) {
        fcntl(STDIN_FILENO, F_SETFL, O_NONBLOCK);
        double end = now + 2;
        while (!cur && bro_now() < end) {
            struct pollfd p = {.fd = STDIN_FILENO, .events = POLLIN};
            if (poll(&p, 1, 200) > 0 && !read_driver()) return 0;
        }
        if (!cur) return 0;
    } else {
        list = calloc((size_t)(argc - first), sizeof *list);
        for (int i = first; i < argc; i++) {
            char *full = argv[i][0] == '/' ? strdup(argv[i]) : NULL;
            char here[4096];
            if (!full && getcwd(here, sizeof here) && asprintf(&full, "%s/%s", here, argv[i]) < 0) full = NULL;
            if (full) list[nlist++] = full;
        }
        own_at(at >= 0 && at < nlist ? at : 0);
        if (!cur) return 64;
    }
    int rc = live();
    drop(&cur), drop(&ahead), drop(&behind), drop(&leaving);
    return rc;
}
