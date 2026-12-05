// fcmemo.c - LD_PRELOAD shim for offscreen Plymouth captures (plyshot). Plymouth's label-freetype plugin
// popen()s "/usr/bin/fc-match -f %{file} ..." for every Image.Text; forking a large process per label held
// the Terminal act to a few refreshes a second. The first call for each command runs the real popen and
// remembers fc-match's answer; repeats are served from memory through fmemopen. Answers are exactly what
// fc-match printed, so the fonts do not change. Every other popen passes through untouched.
// SPDX-License-Identifier: MIT
#define _GNU_SOURCE
#include <dlfcn.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define MAXC 32
static struct { char *cmd, *ans; size_t len; } memo[MAXC];
static int nmemo;
static FILE *mine[256];
static int nmine;

static FILE *(*real_popen)(const char *, const char *);
static int (*real_pclose)(FILE *);

static void init(void) {
    if (!real_popen) {
        real_popen = dlsym(RTLD_NEXT, "popen");
        real_pclose = dlsym(RTLD_NEXT, "pclose");
    }
}

FILE *popen(const char *cmd, const char *mode) {
    init();
    if (strncmp(cmd, "/usr/bin/fc-match ", 18) || mode[0] != 'r') return real_popen(cmd, mode);
    int i;
    for (i = 0; i < nmemo; i++)
        if (!strcmp(memo[i].cmd, cmd)) break;
    if (i == nmemo) {
        FILE *p = real_popen(cmd, mode);
        if (!p) return NULL;
        char *buf = NULL;
        size_t cap = 0, len = 0, n;
        char tmp[4096];
        while ((n = fread(tmp, 1, sizeof tmp, p)) > 0) {
            buf = realloc(buf, cap = len + n + 1);
            memcpy(buf + len, tmp, n);
            len += n;
        }
        real_pclose(p);
        if (nmemo == MAXC) {   // full: hand back a one-off answer
            FILE *f = fmemopen(buf ? buf : (char *)"", len, "r");
            return f;
        }
        memo[nmemo].cmd = strdup(cmd);
        memo[nmemo].ans = buf ? buf : strdup("");
        memo[nmemo].len = len;
        i = nmemo++;
    }
    FILE *f = fmemopen(memo[i].ans, memo[i].len ? memo[i].len : 1, "r");
    if (f && !memo[i].len) fgetc(f);   // an empty answer reads as EOF
    if (f && nmine < 256) mine[nmine++] = f;
    return f;
}

int pclose(FILE *f) {
    init();
    for (int i = 0; i < nmine; i++)
        if (mine[i] == f) {
            mine[i] = mine[--nmine];
            fclose(f);
            return 0;
        }
    return real_pclose(f);
}
