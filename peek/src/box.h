// box.h - inside the box: one file, a place to paint, and a line to the peek.
// SPDX-License-Identifier: MIT
#pragma once
#include "proto.h"

struct rgb { float r, g, b; };
struct box {
    int file;                    // -1 for a folder
    int64_t size;
    const char *name, *ext;      // ext in lower case, "" without one
    uint8_t head[4096];          // the file's first bytes, zeros after
    int nhead;
    bool folder;
    uint8_t *mem;
    bool busy[SLOTS];
    int maxw, maxh;              // px
    double scale;                // px per logical px
    bool shown;                  // on the screen, not only read ahead
    struct rgb bg, surface, fg, muted, accent, accent2, good, warn, bad, rainbow[8];
    int nrainbow;
    char font[64];
};
#define EXPORT __attribute__((visibility("default")))
#define MIN(a, b) ((a) < (b) ? (a) : (b))
#define MAX(a, b) ((a) > (b) ? (a) : (b))

double now_s(void);
void say(uint32_t type, int a, int b, int c, int d, const char *text);
void facts(const char *fmt, ...) __attribute__((format(printf, 1, 2)));
_Noreturn void fail(const char *why);                 // can't show it
bool hear(struct box *b, struct msg *m, int ms);      // the next word from the peek; it takes care of P_FREE and P_GO, exits when the peek is gone
_Noreturn void rest(struct box *b);                   // a still picture is done: wait for the end
int slot_get(struct box *b);                          // a free slot; waits for one
uint8_t *slot_px(struct box *b, int slot);
void frame(struct box *b, int slot, int w, int h, int stage);

// The largest size of the same shape that fits, in px that land on whole logical px. grow: how much larger than w x h it may get.
void fit(struct box *b, double w, double h, double grow, int *ow, int *oh);
bool on_grid(struct box *b, int px);
int grid(struct box *b, double px);                   // the nearest such size, not larger

// pic.c: rows in (BGRA, premultiplied), a smaller or equal picture out
struct scaler;
struct scaler *scaler_new(int sw, int sh, int dw, int dh, uint8_t *dst, int dstride);
void scaler_row(struct scaler *s, const uint8_t *row);
void scaler_free(struct scaler *s);
void scale_pic(const uint8_t *src, int sw, int sh, int sstride, uint8_t *dst, int dw, int dh, bool pixels);
void backing(uint8_t *px, int w, int h);              // a see-through picture gets a ground it can be read on

typedef void run_fn(struct box *b);                   // peek_run in every module; never returns
