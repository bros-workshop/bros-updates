// Load a small, closed, consistently wound Wavefront OBJ for Prism.
// SPDX-License-Identifier: MIT
#include "bouncer.h"

#include <errno.h>
#include <fcntl.h>
#include <math.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

#define MAX_VERTICES (PRISM_MAX_FACES * 3)
#define MAX_BYTES (32 * 1024)

static int vertex_index(const char *token, int count) {
    char *end;
    long i = strtol(token, &end, 10);
    if (end == token || (*end && *end != '/') || i == 0 || i < -count || i > count) return -1;
    return i < 0 ? count + (int)i : (int)i - 1;
}

bool prism_mesh_load(const char *path, struct prism_mesh *mesh) {
    int fd = open(path, O_RDONLY | O_CLOEXEC | O_NONBLOCK);
    if (fd < 0) return false;
    struct stat st;
    char src[MAX_BYTES + 1];
    ssize_t size = fstat(fd, &st) == 0 && S_ISREG(st.st_mode) && st.st_size <= MAX_BYTES
        ? read_full(fd, src, sizeof src) : -1;
    close(fd);
    if (size <= 0 || size > MAX_BYTES || memchr(src, 0, (size_t)size)) return false;
    src[size] = 0;

    float v[MAX_VERTICES][3];
    int f[PRISM_MAX_FACES][3];
    int nv = 0, nf = 0;
    char *lines;
    for (char *line = strtok_r(src, "\r\n", &lines); line; line = strtok_r(NULL, "\r\n", &lines)) {
        char *comment = strchr(line, '#');
        if (comment) *comment = 0;
        char *fields;
        char *kind = strtok_r(line, " \t", &fields);
        if (!kind) continue;
        if (!strcmp(kind, "v")) {
            if (nv == MAX_VERTICES) return false;
            for (int j = 0; j < 3; j++) {
                char *word = strtok_r(NULL, " \t", &fields), *end;
                if (!word) return false;
                errno = 0;
                float x = strtof(word, &end);
                if (errno || end == word || *end || !isfinite(x) || fabsf(x) > 1.e9f) return false;
                v[nv][j] = x;
            }
            if (strtok_r(NULL, " \t", &fields)) return false;
            nv++;
        } else if (!strcmp(kind, "f")) {
            if (nf == PRISM_MAX_FACES) return false;
            for (int j = 0; j < 3; j++) {
                char *word = strtok_r(NULL, " \t", &fields);
                if (!word || (f[nf][j] = vertex_index(word, nv)) < 0) return false;
            }
            if (strtok_r(NULL, " \t", &fields)) return false;
            nf++;
        }
    }
    if (nf < 4 || nv < 4) return false;

    // Every edge must have exactly one reversed mate. Use only vertices referenced by faces.
    float lo[3] = {INFINITY, INFINITY, INFINITY}, hi[3] = {-INFINITY, -INFINITY, -INFINITY};
    for (int i = 0; i < nf; i++) {
        for (int j = 0; j < 3; j++) {
            int a = f[i][j], b = f[i][(j + 1) % 3];
            if (a == b) return false;
            int same = 0, opposite = 0;
            for (int k = 0; k < nf; k++) {
                for (int l = 0; l < 3; l++) {
                    int c = f[k][l], d = f[k][(l + 1) % 3];
                    same += a == c && b == d;
                    opposite += a == d && b == c;
                }
            }
            if (same != 1 || opposite != 1) return false;
            for (int k = 0; k < 3; k++) {
                lo[k] = fminf(lo[k], v[a][k]);
                hi[k] = fmaxf(hi[k], v[a][k]);
            }
        }
    }
    float mid[3];
    for (int j = 0; j < 3; j++) mid[j] = lo[j] + (hi[j] - lo[j]) * .5f;
    float r2 = 0;
    for (int i = 0; i < nf; i++) {
        for (int j = 0; j < 3; j++) {
            const float *p = v[f[i][j]];
            float x = p[0] - mid[0], y = p[1] - mid[1], z = p[2] - mid[2];
            r2 = fmaxf(r2, x*x + y*y + z*z);
        }
    }
    if (r2 < 1.e-18f) return false;
    float scale = .86f / sqrtf(r2);
    struct prism_mesh result = {.faces = nf};
    float volume = 0;
    for (int i = 0; i < nf; i++) {
        for (int j = 0; j < 3; j++)
            for (int k = 0; k < 3; k++)
                result.vertices[i * 3 + j][k] = (v[f[i][j]][k] - mid[k]) * scale;
        const float *a = result.vertices[i * 3], *b = result.vertices[i * 3 + 1], *c = result.vertices[i * 3 + 2];
        float x = (b[1]-a[1])*(c[2]-a[2]) - (b[2]-a[2])*(c[1]-a[1]);
        float y = (b[2]-a[2])*(c[0]-a[0]) - (b[0]-a[0])*(c[2]-a[2]);
        float z = (b[0]-a[0])*(c[1]-a[1]) - (b[1]-a[1])*(c[0]-a[0]);
        if (x*x + y*y + z*z < 1.e-10f) return false;
        volume += a[0]*x + a[1]*y + a[2]*z;
    }
    if (fabsf(volume) < 1.e-6f) return false;
    if (volume < 0) {
        for (int i = 0; i < nf; i++) {
            float tmp[4];
            float *a = result.vertices[i * 3 + 1], *b = result.vertices[i * 3 + 2];
            memcpy(tmp, a, sizeof tmp);
            memcpy(a, b, sizeof tmp);
            memcpy(b, tmp, sizeof tmp);
        }
    }
    *mesh = result;
    return true;
}
