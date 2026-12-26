// The seeded SDL game runs in the resting Deck. Park it after its first
// rendered frame, then remap the same window on cue for Drip's portal.
// Only the film's private Arcade process loads this adapter.
#define _GNU_SOURCE
#include <dlfcn.h>
#include <stdbool.h>
#include <errno.h>
#include <time.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>

typedef struct SDL_Window SDL_Window;
typedef bool (*WindowCall)(SDL_Window *);

bool SDL_GL_SwapWindow(SDL_Window *win) {
    static WindowCall swap;
    static bool primed;
    if (!swap)
        swap = (WindowCall)dlsym(RTLD_NEXT, "SDL_GL_SwapWindow");
    if (!swap || !swap(win))
        return false;
    const char *gate = getenv("FILM_ATTRACT_GATE");
    if (primed || !gate)
        return true;
    primed = true;
    WindowCall hide = (WindowCall)dlsym(RTLD_NEXT, "SDL_HideWindow");
    WindowCall show = (WindowCall)dlsym(RTLD_NEXT, "SDL_ShowWindow");
    if (!hide || !show || !hide(win))
        return false;
    fprintf(stderr, "FILM Survivors painted\n");
    // Keep dispatching display events, without advancing gameplay.
    void (*pump)(void) = (void (*)(void))dlsym(RTLD_NEXT, "SDL_PumpEvents");
    for (int i = 0; i < 15000; ++i) {
        if (access(gate, F_OK) == 0) {
            FILE *file = fopen(gate, "r");
            long long ns = 0;
            if (file) {
                if (fscanf(file, "%lld", &ns) != 1) ns = 0;
                fclose(file);
            }
            if (ns > 0) {
                struct timespec at = {ns / 1000000000, ns % 1000000000}, now;
                while (clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME, &at, NULL) == EINTR) {}
                clock_gettime(CLOCK_MONOTONIC, &now);
                fprintf(stderr, "FILM Survivors show delta=%+.2fms\n",
                        (now.tv_sec-at.tv_sec)*1000. + (now.tv_nsec-at.tv_nsec)/1e6);
            }
            return show(win);
        }
        if (pump)
            pump();
        usleep(3000);
    }
    _exit(0);
}
