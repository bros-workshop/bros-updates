// Little Bro in head-radius units. The hands, feet, elbows and knees swing in depth.
// SPDX-License-Identifier: MIT
#include "survivors_art.h"
#include <stdlib.h>

#define INK col_hex(0x090923)
#define WHITE col_hex(0xffffff)

Col sv_light(SvHead head) {
    static const uint32_t color[] = {
        0x58faff, 0xff8136, 0x40ffdc, 0x00ff66, 0xff69ac, 0xff619f, 0xd0d0d0, 0xa89bff
    };
    return col_hex(color[head]);
}

typedef struct { Gfx *g; float x,y,r,c,s; } Rig;

static Shape part(Rig f, int type, float x, float y, float w, float h, float angle, Col color) {
    Shape s = shape(type, f.x+f.r*(x*f.c-y*f.s), f.y+f.r*(x*f.s+y*f.c), w*f.r, h*f.r);
    s.rc = f.c*cosf(angle)-f.s*sinf(angle);
    s.rs = f.s*cosf(angle)+f.c*sinf(angle);
    s.fill = color;
    return s;
}

static void oval(Rig f, float x, float y, float w, float h, float angle, Col c) {
    Shape s = part(f, SH_OVAL, x,y,w,h,angle,c);
    gfx_push(f.g,&s);
}

static void link(Rig f, float x, float y, float u, float v, float r, Col c) {
    Shape s = part(f, SH_TUBE, (x+u)/2,(y+v)/2,hypotf(u-x,v-y)/2+r,r,atan2f(v-y,u-x),c);
    gfx_push(f.g,&s);
}

// Only the artwork follows Studio. Combat still reads the run's SvHead.
static void face_layer(Gfx *g, float x, float y, float radius, SvPose p, int plane) {
    float t = p.calm ? 0 : p.time;
    float facing = p.dx < -.08f ? -1 : 1;
    float blink = smooth01(1-fabsf(fmodf(t+1,3.9f)-3.6f)/.085f);
    float roll = p.calm ? 0 : .09f*p.dx-.15f*p.cast+.22f*p.hurt+.15f*p.cheer;
    float height = (1-.88f*blink)*(1-.47f*p.fatigue)*(1+.19f*p.cheer+.25f*p.hurt);
    float pose[22][4] = {
        [0] = {t, p.calm ? 0 : p.speed, gfx_pet_style(g), radius/21.6f},
        [1] = {0, 0, 21.6f, 1+.38f*p.cast},
        [2] = {.11f+.29f*fabsf(p.dx), -roll*facing, -.14f*p.dy, height},
        [16] = {0, 0, 1, 0},
        [18] = {p.cheer, 0, 0, 0},
    };
    gfx_pet_head(g, x, y, radius, facing, p.calm, plane, pose);
}

void sv_face(Gfx *g, float x, float y, float radius, SvPose p) {
    face_layer(g, x, y, radius, p, PET_FULL);
}

void sv_actor(Gfx *g, float x, float y, float radius, SvPose p) {
    float run = p.calm ? 0 : p.speed;
    float stride = sinf(p.step)*run, lift = fabsf(stride)*.18f;
    float bend = p.calm ? 0 : p.hurt*.36f+.14f*p.cast-lift;
    float lean = p.dx*(.27f*run+.16f*p.cast)+.5f*p.search;
    bend+=.24f*p.search-.13f*p.shrug;
    bend+=.27f*p.fatigue;
    if (p.seated) bend+=.49f;
    float hip = p.seated?1.6f:.99f+bend*.6f, shoulder = .3f+bend;
    Rig f = {g,x,y,radius,1,0};
    if (!p.silhouette) oval(f,0,1.97f,1.04f,.26f,0,col(0,0,.04f,.66f));
    float head_x = x+lean*radius, head_y = y+radius*((-.61f+bend)*(1-p.tuck)+p.tuck*.65f);
    float hr = radius*(1+.06f*p.cast);
    // The trail uses the same articulated pose without re-running the head shader.
    bool ghost=p.silhouette>0 && p.silhouette<1;
    Col light=ghost?col_a(col_hex(0x3fffff),p.silhouette):col_hex(0xeeffff);
    if (!ghost) face_layer(g,head_x,head_y,hr,p,PET_BACK);
    if (p.tuck < .99f) {
        Rig b = f;
        b.r *= 1-p.tuck;
        for (int pass=ghost; pass<2; pass++) {
            for (int s=-1; s<=1; s+=2) {
                float z = s*stride;
                float thick = pass ? .158f+.022f*z : .23f;
                Col c = pass ? col_k(WHITE,1+.14f*z) : INK;
                if (p.silhouette && pass) c=light;
                float foot = s*.29f+z*(.51f+.14f*p.dx), fy = 1.81f-.43f*fmaxf(0,z);
                float knee = (s*.19f+foot)*.5f+.29f*p.dx*run;
                float ky=hip+.41f;
                if (p.seated) { knee=.56f*s; ky=1.24f; foot=.92f*s; }
                link(b,s*.15f,hip,knee,ky,thick,c);
                link(b,knee,ky,foot,fy,thick,c);
                oval(b,foot+.071f*p.dx,fy,thick*1.52f,thick, .26f*z,c);
                float elbow = s*(.67f+.15f*run)+lean;
                float hand = s*(.77f+.29f*p.cast)+lean-.32f*z;
                float hy = 1.03f+bend-.41f*z-.52f*p.cast-1.28f*p.cheer;
                if (p.seated) { hand=s*.51f; hy=1.12f; }
                float ey=.79f+bend-.54f*p.cheer-.23f*p.shrug;
                if (s>0) {
                    hand+=.94f*p.search;
                    hy-=1.06f*p.search;
                    elbow+=.55f*p.search;
                    hand+=1.17f*p.present;
                    elbow+=.49f*p.present;
                    hy-=1.69f*p.present;
                    ey-=.59f*p.present;
                }
                hand+=s*.67f*p.shrug;
                hy-=1.18f*p.shrug;
                elbow+=s*.15f*p.shrug;
                link(b,s*.27f+lean,shoulder,elbow,ey,thick*.92f,c);
                link(b,elbow,ey,hand,hy,thick*.92f,c);
                oval(b,hand,hy,thick*(1.25f+.52f*p.shrug),thick*(1.36f-.47f*p.shrug),-.29f*s,c);
            }
            link(b,0,hip,lean,shoulder,pass?.35f:.424f,pass?(p.silhouette?light:WHITE):INK);
        }
    }
    if (ghost) {
        Rig head={g,head_x,head_y,hr,1,0};
        oval(head,0,0,1,1,0,light);
    } else face_layer(g,head_x,head_y,hr,p,PET_FRONT);
}
