// SPDX-License-Identifier: MIT
#pragma once
#include <stdbool.h>

// Horizontal positions and velocities are measured in window widths.
typedef struct {
    int target;
    float position, velocity, anchor, distance;
    double last, changed;
    bool held, dragged, wheel;
} Pages;

void pages_begin(Pages *p, float x, double now);
void pages_drag(Pages *p, float x, double now);
void pages_scroll(Pages *p, float delta, double now);
bool pages_release(Pages *p, double now, bool reduced);
void pages_select(Pages *p, int page, double now);
void pages_tick(Pages *p, double dt, double now, bool reduced);
float pages_offset(const Pages *p, bool reduced);
float pages_fade(const Pages *p, bool reduced);
