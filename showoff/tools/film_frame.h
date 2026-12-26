// Read-only film previews. Only the components' existing offscreen render
// commands opt in. One time request on stdin, one image reply on stdout.
// No file names from the caller, disk writes, or connection to a desktop.
#pragma once
#include <linux/memfd.h>
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/syscall.h>
#include <unistd.h>

#ifndef FILM_BUFFER_COUNT
#define FILM_BUFFER_COUNT 2
#endif

struct film_frame {
    int w, h, fd[FILM_BUFFER_COUNT], index;
    uint8_t *pixels;
};

static int film_open(struct film_frame *p, int w, int h) {
    if (w < 1 || h < 1 || w > 4096 || h > 4096) return 0;
    p->w = w;
    p->h = h;
    p->pixels = malloc(4 * w * h);
    if (!p->pixels) return 0;
    // Bottom-up, 32-bit BGRX. Qt ignores alpha for BI_RGB.
    uint8_t header[54] = {'B', 'M'};
    uint32_t size = 54 + 4 * w * h, fields[] = {54, 40, w, h, 1 | (32 << 16)};
    memcpy(header + 2, &size, 4);
    memcpy(header + 10, fields, sizeof fields);
    for (int i = 0; i < FILM_BUFFER_COUNT; ++i) {
        p->fd[i] = syscall(SYS_memfd_create, "film", MFD_CLOEXEC);
        if (p->fd[i] < 0 || write(p->fd[i], header, sizeof header) != sizeof header) return 0;
    }
    puts("ready");
    fflush(stdout);
    return 1;
}

static int film_time(double *t) {
    char line[64];
    return fgets(line, sizeof line, stdin) && sscanf(line, "%lf", t) == 1 && isfinite(*t) && *t >= 0 && *t <= 60;
}

static void film_publish(struct film_frame *p, const uint8_t *under) {
    int w = p->w, h = p->h;
    glReadPixels(0, 0, w, h, GL_RGBA, GL_UNSIGNED_BYTE, p->pixels);
    for (int y = 0; y < h; ++y) {
        uint8_t *row = p->pixels + 4*w*y;
        for (int x = 0; x < w; ++x) {
            uint8_t *s = row + 4*x;
            if (under && s[3] < 255) {
                const uint8_t *bg = under + 4*((h-1-y)*w+x);
                for (int k = 0; k < 3; ++k) {
                    int v = s[k] + (bg[k]*(255-s[3])+127)/255;
                    s[k] = v > 255 ? 255 : v;
                }
            }
            uint8_t r = s[0];
            s[0] = s[2];
            s[2] = r;
            s[3] = 255;
        }
    }
    int fd = p->fd[p->index = (p->index + 1) % FILM_BUFFER_COUNT];
    if (pwrite(fd, p->pixels, 4*w*h, 54) != 4*w*h) exit(1);
    printf("frame /proc/%d/fd/%d\n", getpid(), fd);
    fflush(stdout);
}
