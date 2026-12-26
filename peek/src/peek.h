// peek.h - hyprbro-peek: one file, large, over everything, for as long as you look at it.
// SPDX-License-Identifier: MIT
#pragma once
#include "bro.h"      // the Deck's colors, the clock and the log (zone/src/common/util.c)
#include "proto.h"

#include <cairo.h>
#include <sys/types.h>

// logical px
#define PAD 14          // glass around the picture
#define BAR 50          // the line of facts under it
#define METER 14        // more room there when something plays
#define CUT 22          // the house's cut corners: top left, bottom right
#define HALO 40         // glow outside the glass
#define NARROW 460      // the line of facts needs this much

struct rect { double x, y, w, h; };
struct own { void *wb; uint8_t *px; int w, h, fd; size_t size; bool busy; };   // a buffer the peek paints itself (wl.c)

// ------------------------------------------------------------------------------------------ boxes.c: one file, read in its box
enum { V_READING, V_ROUGH, V_SHARP, V_CARD };
struct view {
    char *path;
    const char *name;           // inside path
    int state;                  // V_CARD: there's no picture of it, only what it is
    pid_t pid;
    int sock, mem, sound_fd;
    uint8_t *px;                // the box's shared memory, read-only here
    void *pool, *bufs[SLOTS];   // the compositor's side of it (wl.c)
    int bw[SLOTS], bh[SLOTS];
    int slot, w, h;             // the picture up now, px
    int nw, nh;                 // the size announced, px (0: not yet)
    int fresh;                  // pictures since the last look
    int flags;
    int kind;                   // B_STAT's a
    int64_t size, mtime, when;
    char facts[228], title[228], why[228];
    int top, seen, total;       // scrolling, px
    int pos, len;               // ms
    double pos_at;              // when pos was true
    bool playing, sound, on;    // on: the box knows it is on the screen
    double born;
    struct own small;           // a file manager's picture of it (small.c)
    bool looked, small_is_all, small_picture;
};
struct room { int w, h; double scale; };                  // the most a picture may take, px
struct view *view_open(const char *path, const struct room *r, const struct bro_deck *d);
void view_close(struct view *v);
void view_hear(struct view *v, double now);               // take in what the box says
void view_say(struct view *v, uint32_t type, int a, int b, int c);
void view_sound(struct view *v, bool on);
bool view_small(struct view *v);                          // v->small can stand in for the picture that isn't here yet
void view_line(const struct view *v, char *out, size_t n);   // "4032 × 3024 · 3.1 MB · July 4"

// ------------------------------------------------------------------------------------------ draw.c
struct bar {                    // what the line under the picture says
    const char *name, *facts, *place;    // place: "3 of 48"
    int hot;                    // H_*: under the pointer
    bool plays, sound, has_sound, words;     // words: false while the fonts wake
    double pos;                 // 0..1
    double thumb, thumb_len;    // 0..1, thumb_len 0 when it all fits
};
enum { H_NONE, H_OPEN, H_SOUND, H_METER, H_PIC, H_GLASS };
struct look { const struct bro_deck *d; double scale; };
// The glass for a panel of w x h logical px, its HALO included, into px of w+2*HALO by h+2*HALO. only_bar: just the part that changes.
void draw_glass(cairo_t *cr, const struct look *l, double w, double h, double pic_w, double pic_h, const struct bar *b, bool only_bar);
struct rect bar_open(double w, double h);                 // where Open and the speaker are, inside the panel
struct rect bar_sound(double w, double h);
double bar_height(bool plays);
void draw_wake(const struct look *l);
void draw_card(cairo_t *cr, const struct look *l, double w, double h, const struct view *v);
#define CARD_W 470
#define CARD_H 210

// ------------------------------------------------------------------------------------------ wl.c
struct sheet { void *surf, *sub, *vp, *alpha; const void *up; bool lost; int bw, bh; struct rect at; double a; };   // lost: still shows up, which can't be sent again
enum { K_DOWN, K_UP, K_AGAIN };
struct screen {
    int lw, lh;
    double scale;
    bool ready, gone, frame_due;       // frame_due: the last picture isn't on the glass yet
    struct sheet scrim, glass, pic[2];
    double px, py;
    int hand;
    void (*key)(uint32_t sym, uint32_t mods, int how);
    void (*point)(int what, double v);        // 0 moved, 1 pressed, 2 wheel (px), 3 left
    void (*held)(uint32_t code);              // a key that was already down when we came up
};
extern struct screen S;
bool wl_open(void);
int wl_file(void);
bool wl_pump(bool ready);
void wl_flush(void);
double wl_again_in(void);              // seconds until a held key repeats, <0 when none
void wl_again(void);
bool own_make(struct own *o, int w, int h);
void own_free(struct own *o);
void *view_buffer(struct view *v);     // the picture up now
void view_forget(struct view *v);
bool sheet_put(struct sheet *s, void *buffer, int bw, int bh, struct rect at, double alpha, bool changed, const struct rect *damage);
void sheet_off(struct sheet *s);
void wl_present(void);
void wl_hand(bool hand);
void wl_shut(void);
