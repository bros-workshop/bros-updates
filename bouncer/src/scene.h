// scene.h - real-time background scenes (shaders/scene_*.glsl): registry, inputs, rendering.
// SPDX-License-Identifier: MIT
#pragma once
#include <stdbool.h>

struct config;

struct scene_def {
    char name[24];
    char kind[12];           // "hero", "ambient" or "test" (test = never offered to users)
    char title[120];
    char pairs[24];          // ambient companion for the other monitors
    int fps;                 // designed frame rate
    float scale[3];          // render scale per quality 0/1/2
    bool feedback;           // has a state pass: scene_state() reads its own previous state (u_prev)
    const char *src;
};
int scene_count(void);
const struct scene_def *scene_at(int i);
const struct scene_def *scene_find(const char *name);  // any kind; NULL if unknown

#define SCENE_TRAIL 16
struct scene_inputs {
    float pointer[2], pointer_v[2];   // -1..1, +y up; per second
    float trail[SCENE_TRAIL][4];      // xy, age (s, <0 unused), speed
    float energy, alarm, seed;
};

// One per output that shows a scene.
struct scene_rt {
    const struct scene_def *def;
    int quality;             // 0..2
    bool ambient;
    float market_yaw;        // optional camera turn in radians, zero for the normal walk
    float fps;               // pacing chosen by the locker (<= def->fps)
    unsigned fbo, tex;       // render target (GL names)
    int w, h;
    double t0;               // scene clock origin
    double intro_t0;         // entrance start (now_s); <= 0: entrance already done
    double last;             // last render (now_s)
    bool failed;             // shader failed: the output shows the wallpaper instead
    bool frozen;             // render once and keep it (static frame)
    bool have_frame;
    unsigned st_fbo[2], st_tex[2];  // feedback scenes: ping-pong state (half float when available)
    unsigned reflection_fbo, reflection_tex;
    int reflection_w, reflection_h;
    int st_cur;
    unsigned frame;          // state steps taken
};

// Renders one frame into rt's target (created/resized for out_w x out_h at the quality's scale).
// Saves and restores the caller's framebuffer and viewport. False (and rt->failed) if the shader failed.
bool scene_render(struct scene_rt *rt, int out_w, int out_h, double now, const struct scene_inputs *in, const struct config *cfg);
void scene_release(struct scene_rt *rt);     // GL objects (context must be current)
// Compiles every registered scene; calls report() for each. Returns the number of failures.
int scene_check_all(void (*report)(const struct scene_def *d, bool ok, const char *log));
float scene_intro(const struct scene_rt *rt, double now);
