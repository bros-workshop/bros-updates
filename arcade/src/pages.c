// SPDX-License-Identifier: MIT
#include "pages.h"
#include <math.h>

void pages_select(Pages *p, int page, double now) {
    p->distance = 0;
    p->target = page;
    if (p->position == page) p->velocity = 0;
    p->held = p->wheel = p->dragged = false;
    p->changed = now;
}

void pages_begin(Pages *p, float x, double now) {
    p->held = true;
    p->wheel = p->dragged = false;
    p->velocity = p->distance = 0;
    p->anchor = x;
    p->last = now;
}

void pages_drag(Pages *p, float x, double now) {
    float delta = p->anchor - x;
    if (!p->held || (!p->dragged && fabsf(delta)<.005f)) return;
    p->dragged = true;
    float dt = fmaxf(now-p->last, .004f);
    float rate = fminf(4, fmaxf(-4, delta/dt));
    p->velocity = dt>.09f ? rate : .6f*rate + .4f*p->velocity;
    p->distance = fminf(1-p->position, fmaxf(-p->position, p->distance+delta));
    p->anchor = x;
    p->last = now;
}

void pages_scroll(Pages *p, float delta, double now) {
    if (!p->wheel) {
        pages_begin(p, 0, now);
        p->wheel = p->dragged = true;
    }
    pages_drag(p, p->anchor-delta, now);
}

bool pages_release(Pages *p, double now, bool reduced) {
    if (!p->held) return false;
    bool click = !p->dragged;
    if (now-p->last > (p->wheel ? .18 : .09)) p->velocity = 0;
    float projected = p->position+p->distance + .14f*p->velocity;
    int page = click ? p->target : projected > (p->target ? .68f : .32f);
    if (!reduced) p->position += p->distance;
    p->distance = 0;
    pages_select(p, page, now);
    return click;
}

void pages_tick(Pages *p, double dt, double now, bool reduced) {
    if (p->wheel && now-p->last > .085) pages_release(p, now, reduced);
    if (p->held) return;
    if (reduced) {
        float step = 7.5f*dt;
        p->position += fminf(step, fmaxf(-step, p->target-p->position));
        p->velocity = 0;
        return;
    }
    // Closed-form critically damped spring. A flick continues at its release speed.
    const float w = 20;
    float y = p->position-p->target, h = (p->velocity+w*y)*dt, e = expf(-w*dt);
    p->position = fminf(1,fmaxf(0,p->target+(y+h)*e));
    p->velocity = (p->velocity-w*h)*e;
    if (fabsf(p->position-p->target)<.0003f) {
        p->position = p->target;
        p->velocity = 0;
    }
}

float pages_offset(const Pages *p, bool reduced) {
    if (reduced) return roundf(p->position);
    return p->position + p->distance;
}

float pages_fade(const Pages *p, bool reduced) {
    return reduced ? 1-fabsf(2*p->position-1) : 0;
}
