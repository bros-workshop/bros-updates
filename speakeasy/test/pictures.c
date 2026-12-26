// pictures.c - every state of the sign as a PNG on a see-through ground, at the scale given. No desktop needed.
//   pictures DECK SCALE FOLDER            the states
//   pictures DECK SCALE FOLDER film       numbered frames of one use, 30 a second
#include "../src/sign.h"
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static struct sign_theme theme;
static double scale;

static void save(struct sign *s, const char *folder, const char *name) {
    char path[4096];
    cairo_surface_t *to = cairo_image_surface_create(CAIRO_FORMAT_ARGB32, SIGN_W * scale, SIGN_H * scale);
    cairo_t *cr = cairo_create(to);
    cairo_scale(cr, scale, scale);
    sign_draw(cr, s, &theme);
    cairo_destroy(cr);
    snprintf(path, sizeof path, "%s/%s.png", folder, name);
    if (cairo_surface_write_to_png(to, path)) fprintf(stderr, "%s: not written\n", path), exit(1);
    cairo_surface_destroy(to);
}
static double voice(double t) {
    double v = fabs(sin(t * 7.3) * sin(t * 2.1 + .6)) + .25 * fabs(sin(t * 19));
    return fmin(1, v * (sin(t * 1.35) > -.75 ? 1 : .08));
}
static void film(const char *folder) {
    static const char *said[] = {"Hey,", "Hey, are we still on", "Hey, are we still on for tonight?", "Hey, are we still on for tonight? I can bring",
                                 "Hey, are we still on for tonight? I can bring the good headset."};
    static const double when[] = {1.3, 2.1, 2.9, 3.9, 4.8};
    struct sign s = {.left = SIGN_PAD, .tall = SIGN_ROW, .wide = 34};
    for (int f = 0; f < 200; f++) {
        double t = f / 30.;
        s.state = t < .5 ? SIGN_READY : t < 5.2 ? SIGN_OPEN : t < 5.75 ? SIGN_WORKING : SIGN_DONE;
        s.say = t < .5 ? NULL : "Listening…", s.words = NULL;
        for (int i = 0; i < 5; i++) if (t > when[i]) s.words = said[i];
        s.shown = fmin(1, t / .12) * fmax(0, fmin(1, (6 - t) / .18));
        s.lit += ((s.state == SIGN_OPEN ? 1 : s.state == SIGN_READY ? 0 : .7) - s.lit) * .35;
        s.level += ((s.state == SIGN_OPEN && t > .9 ? voice(t) : 0) - s.level) * .45;
        memmove(s.trail + 1, s.trail, sizeof s.trail - sizeof *s.trail), s.trail[0] = s.level;
        s.wide += (sign_width(&s) - s.wide) * .32, s.sweep = fmod((t - 5.2) / .55, 1);
        char name[32];
        snprintf(name, sizeof name, "%04d", f), save(&s, folder, name);
    }
}
int main(int n, char **a) {
    if (n < 4) return 2;
    sign_theme_read(&theme, a[1]), scale = atof(a[2]);
    if (n > 4) return film(a[3]), 0;
    struct sign s = {.left = SIGN_PAD, .tall = SIGN_ROW, .shown = 1, .here = "Put it here", .toss = "Toss it", .why = "This is a different window.",
                     .here_key = "Super+E", .toss_key = "Esc"};
    for (int i = 0; i < SIGN_TRAIL; i++) s.trail[i] = voice(2.6 - i / 30.);
    s.state = SIGN_READY, s.say = "One second", s.wide = sign_width(&s), save(&s, a[3], "ready");
    s.state = SIGN_OPEN, s.lit = 1, s.level = .12, s.say = "Listening…", s.wide = sign_width(&s), save(&s, a[3], "open");
    s.words = "Hey, are we still on for tonight? I can bring", s.level = .85, s.wide = sign_width(&s), save(&s, a[3], "talking");
    s.words = "Hey, are we still on for tonight? I can bring the good headset, and somebody should tell Sam the server moved again", s.level = .5;
    s.wide = sign_width(&s), save(&s, a[3], "long");
    s.state = SIGN_WORKING, s.level = 0, s.lit = .7, s.sweep = .62, save(&s, a[3], "working");
    s.state = SIGN_ASKING, s.words = "Hey, are we still on for tonight?", s.tall = SIGN_ASK, s.wide = sign_width(&s), s.hover = 1, save(&s, a[3], "asking");
    s.state = SIGN_SORRY, s.words = NULL, s.tall = SIGN_ROW, s.lit = 0, s.say = "That’s a password box. Fingers only.", s.wide = sign_width(&s), save(&s, a[3], "sorry");
    s.above = true, s.state = SIGN_OPEN, s.lit = 1, s.say = "Listening…", s.wide = sign_width(&s), save(&s, a[3], "above");
}
