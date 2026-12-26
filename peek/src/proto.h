// proto.h - what the peek and its box say to each other. The box is where a stranger's file is read, so the peek
// checks every number it gets from here (boxes.c) and never looks at the file itself.
// SPDX-License-Identifier: MIT
#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

// file numbers the box starts with
#define FD_FILE 3    // the file, open for reading (a folder: -1, it is mounted at /folder)
#define FD_SOCK 4    // struct msg both ways, one per packet
#define FD_MEM 5     // SLOTS pictures of SLOT_BYTES each; its size is sealed
#define FD_SOUND 6   // 48 kHz stereo s16 while the sound is on

#define SLOTS 3
#define MAX_W 3840
#define MAX_H 2400
#define SLOT_BYTES ((size_t)MAX_W * MAX_H * 4)
#define RATE 48000

enum {
    // box -> peek
    B_STAT = 1,   // a: 1 file 2 folder 3 something else 0 gone, size in b (low) c (high), mtime in d (low) e (high)
    B_SIZE,       // a, b: how large it will be shown (px); c: F_*
    B_FRAME,      // a slot, b w, c h (px), d: 0 a first rough picture, 1 the real one
    B_FACTS,      // the fact this kind of file leads with ("4032 × 3024")
    B_WHEN,       // the date inside the file (seconds, d low e high) when it beats the file's own
    B_TITLE,      // a better name than the file's (a song's)
    B_SCROLL,     // a first visible px, b visible px, c total px
    B_TIME,       // a position ms, b length ms, c playing
    B_FAIL,       // can't show it; text says why in a word or two, or nothing
    // peek -> box
    P_FIT = 32,   // a, b: the most it may take (px), c: scale in 120ths
    P_GO,         // it is on the screen now (a file read ahead waits for this before it plays)
    P_FREE,       // a: this slot may be painted again
    P_SCROLL,     // a px down
    P_JUMP,       // a: -1 the start, 1 the end
    P_PLAY,       // a: 0 or 1
    P_SOUND,      // a: 0 or 1
    P_SEEK,       // a: ten-thousandths of the length
};
enum { F_SCROLLS = 1, F_PLAYS = 2, F_SOUND = 4, F_MUSIC = 8, F_PAGES = 16 };

struct msg {
    uint32_t type;
    int32_t a, b, c, d, e, f;
    char text[228];
};
_Static_assert(sizeof(struct msg) == 256, "one packet");
