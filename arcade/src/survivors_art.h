// SPDX-License-Identifier: MIT
#pragma once
#include "gfx.h"
#include "survivors_logic.h"

typedef struct {
    float time, step, speed, dx, dy, cast, hurt, tuck, cheer;
    bool calm, seated;
    float search, shrug, fatigue, present, silhouette;
} SvPose;

Col sv_light(SvHead head);
void sv_actor(Gfx *g, float x, float y, float radius, SvPose pose);
void sv_face(Gfx *g, float x, float y, float radius, SvPose pose);

#define SV_CREDITS_SECONDS 14.95
void sv_gallery(Gfx *g,float x,float y,float u,int known);
void sv_credits(Gfx *g, float time, bool calm);
