// showoff/film/clips/fixclock.c: a preload for the film's offscreen renders that holds the wall clock still, so a
// clock on screen (the lock screen's) reads the same on every frame however long the render takes. FILM_CLOCK is
// the epoch second to show. Only the realtime clock is fixed; monotonic time runs.
#define _GNU_SOURCE
#include <dlfcn.h>
#include <stdlib.h>
#include <sys/time.h>
#include <time.h>

static time_t fixed(void) {
    const char *s = getenv("FILM_CLOCK");
    return s ? (time_t)atoll(s) : 0;
}
time_t time(time_t *out) {
    time_t t = fixed();
    if (!t) t = ((time_t (*)(time_t *))dlsym(RTLD_NEXT, "time"))(NULL);
    if (out) *out = t;
    return t;
}
int clock_gettime(clockid_t id, struct timespec *ts) {
    int r = ((int (*)(clockid_t, struct timespec *))dlsym(RTLD_NEXT, "clock_gettime"))(id, ts);
    if (r == 0 && id == CLOCK_REALTIME && fixed()) {
        ts->tv_sec = fixed();
        ts->tv_nsec = 0;
    }
    return r;
}
int gettimeofday(struct timeval *tv, void *tz) {
    int r = ((int (*)(struct timeval *, void *))dlsym(RTLD_NEXT, "gettimeofday"))(tv, tz);
    if (r == 0 && tv && fixed()) {
        tv->tv_sec = fixed();
        tv->tv_usec = 0;
    }
    return r;
}
